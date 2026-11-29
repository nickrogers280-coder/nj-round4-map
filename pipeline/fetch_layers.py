"""Build the map's reference layers: Opportunity Zones (1.0 and 2.0) and transit stops.

Writes into docs/data/:
  oz1.geojson          Opportunity Zones 1.0 (2018 designations, 2010 tracts) in NJ, from the CDFI Fund layer
  oz2.geojson          Opportunity Zones 2.0: the 130 tracts Gov. Sherrill nominated in 2026 (NJ DCA list),
                       2020 tract shapes from Census TIGERweb. Effective Jan 1, 2027 once certified.
  transit_rail.json    rail / light rail / PATH stations and ferry terminals
  transit_bus.json     NJ Transit bus stops
  layers_meta.json     sources and counts

Runs in GitHub Actions (.github/workflows/layers.yml). usage: python pipeline/fetch_layers.py
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "data"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36 nj-round4-map"
NJ_BBOX = "-75.6,38.9,-73.88,41.36"

OZ1 = "https://services.arcgis.com/VTyQ9soqVukalItT/ArcGIS/rest/services/Opportunity_Zones/FeatureServer/13"
OZ2_LIST = "https://www.nj.gov/dca/dlps/pdf/Opportunity_Zone_Selections.pdf"
OZ2_LAYER = "https://services2.arcgis.com/rwnOSbfKSwyTBcwN/ArcGIS/rest/services/Proposed_OZ_2_0_Map/FeatureServer/6"
TIGER_TRACTS = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/Tracts_Blocks/MapServer/10"  # Census 2020
RAIL = "https://services1.arcgis.com/ze0XBzU1FXj94DJq/ArcGIS/rest/services/Rail_Stations_of_NJT/FeatureServer/0"
LRT = "https://services1.arcgis.com/ze0XBzU1FXj94DJq/ArcGIS/rest/services/Light_Rail_Stations_of_NJT/FeatureServer/0"
BUS = "https://arcgis.dvrpc.org/portal/rest/services/transportation/NJTransit_TransitStops/FeatureServer/0"
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter",
            "https://overpass.private.coffee/api/interpreter"]


def http(url: str, data: bytes | None = None, timeout: int = 180) -> bytes:
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def arcgis_all(layer: str, where: str = "1=1", out_fields: str = "*", geometry: bool = True,
               extra: dict | None = None, page: int = 1000) -> list[dict]:
    """All features of an ArcGIS layer as GeoJSON features (paged)."""
    feats, offset = [], 0
    while True:
        q = {"where": where, "outFields": out_fields, "returnGeometry": str(geometry).lower(), "outSR": "4326",
             "f": "geojson", "resultOffset": offset, "resultRecordCount": page, **(extra or {})}
        d = json.loads(http(layer + "/query?" + urllib.parse.urlencode(q)))
        if "error" in d:
            raise RuntimeError(f"{layer}: {d['error']}")
        got = d.get("features", [])
        feats += got
        if len(got) < page and not d.get("properties", {}).get("exceededTransferLimit"):
            break
        offset += len(got)
        time.sleep(0.3)
    return feats


def rnd(geom: dict, nd: int = 5) -> dict:
    def r(c):
        return [round(c[0], nd), round(c[1], nd)] if isinstance(c[0], (int, float)) else [r(x) for x in c]
    return {"type": geom["type"], "coordinates": r(geom["coordinates"])}


def tract_props(p: dict) -> dict:
    up = {k.upper(): v for k, v in p.items()}
    geoid = str(up.get("GEOID") or up.get("GEOID10") or up.get("GEOID20") or up.get("TRACTCE") or up.get("TRACT") or "")
    return {"geoid": geoid}


def build_oz1() -> dict:
    feats = arcgis_all(OZ1, extra={"geometry": NJ_BBOX, "geometryType": "esriGeometryEnvelope", "inSR": "4326",
                                   "spatialRel": "esriSpatialRelIntersects", "maxAllowableOffset": "0.0001"})
    out = []
    for f in feats:
        p = tract_props(f["properties"])
        if p["geoid"] and not p["geoid"].startswith("34"):
            continue
        out.append({"type": "Feature", "properties": {**p, "oz": "1.0"}, "geometry": rnd(f["geometry"])})
    return {"type": "FeatureCollection", "features": out}


def oz2_geoids() -> tuple[list[str], str]:
    """The 130 nominated tracts from NJ DCA's PDF; falls back to the national OZ 2.0 nominations layer."""
    try:
        with tempfile.TemporaryDirectory() as td:
            pdf = Path(td) / "oz.pdf"
            pdf.write_bytes(http(OZ2_LIST))
            text = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True).stdout
        ids = sorted(set(re.findall(r"\b34\d{9}\b", text)))
        if len(ids) >= 100:
            return ids, OZ2_LIST
        print(f"DCA list gave {len(ids)} GEOIDs; trying the OZ 2.0 nominations layer", file=sys.stderr)
    except Exception as e:
        print("DCA list failed:", e, file=sys.stderr)
    feats = arcgis_all(OZ2_LAYER, extra={"geometry": NJ_BBOX, "geometryType": "esriGeometryEnvelope", "inSR": "4326"},
                       geometry=False)
    ids = sorted({tract_props(f["properties"])["geoid"] for f in feats} - {""})
    return [i for i in ids if i.startswith("34")], OZ2_LAYER


def build_oz2() -> tuple[dict, str]:
    ids, src = oz2_geoids()
    out = []
    for i in range(0, len(ids), 50):
        chunk = ids[i:i + 50]
        where = "GEOID IN (" + ",".join(f"'{g}'" for g in chunk) + ")"
        for f in arcgis_all(TIGER_TRACTS, where=where, out_fields="GEOID,NAME,BASENAME",
                            extra={"maxAllowableOffset": "0.0001"}):
            out.append({"type": "Feature", "properties": {"geoid": f["properties"].get("GEOID"), "oz": "2.0"},
                        "geometry": rnd(f["geometry"])})
    missing = sorted(set(ids) - {f["properties"]["geoid"] for f in out})
    if missing:
        print("OZ 2.0 tracts without a shape:", missing, file=sys.stderr)
    return {"type": "FeatureCollection", "features": out}, src


def overpass(query: str) -> list[dict]:
    for url in OVERPASS:
        try:
            d = json.loads(http(url, urllib.parse.urlencode({"data": query}).encode(), timeout=300))
            return d.get("elements", [])
        except Exception as e:
            print("overpass", url, e, file=sys.stderr)
            time.sleep(5)
    return []


def pt(lat, lng, kind, name, line=""):
    return [round(float(lat), 5), round(float(lng), 5), kind, (name or "").strip(), (line or "").strip()]


def build_transit() -> tuple[list, list, dict]:
    rail, notes = [], {}
    for f in arcgis_all(RAIL, out_fields="STATION_ID,RAIL_SERVICE,LINE_CODE,MUNICIPALITY"):
        p, c = f["properties"], f["geometry"]["coordinates"]
        rail.append(pt(c[1], c[0], "rail", p.get("STATION_ID"), p.get("RAIL_SERVICE") or p.get("LINE_CODE")))
    for f in arcgis_all(LRT, out_fields="STATION,LINE_CODE,MUNICIPALITY"):
        p, c = f["properties"], f["geometry"]["coordinates"]
        rail.append(pt(c[1], c[0], "lightrail", p.get("STATION"), p.get("LINE_CODE")))
    notes["njt_rail_lightrail"] = len(rail)
    # PATH stations, ferry terminals and anything rail-like NJ Transit's layers miss (Amtrak-only, PATCO, NYC subway near NJ)
    els = overpass('[out:json][timeout:240];'
                   '(area["ISO3166-2"="US-NJ"];area["ISO3166-2"="US-NY"]["admin_level"="4"];)->.a;'
                   '(nwr["amenity"="ferry_terminal"](40.45,-74.35,41.0,-73.9);'
                   'nwr["amenity"="ferry_terminal"](area.a)(38.9,-75.6,41.36,-73.88);'
                   'nwr["railway"="station"]["network"~"PATH|PATCO"](38.9,-75.6,41.36,-73.88);'
                   'nwr["railway"="station"]["operator"~"Port Authority Trans-Hudson|PATCO|Delaware River Port"](38.9,-75.6,41.36,-73.88);'
                   ');out center tags;')
    seen = set()
    for e in els:
        t = e.get("tags", {})
        lat, lng = (e.get("lat"), e.get("lon")) if "lat" in e else (e.get("center", {}).get("lat"), e.get("center", {}).get("lon"))
        if lat is None:
            continue
        net = (t.get("network", "") + " " + t.get("operator", "")).upper()
        kind = "ferry" if t.get("amenity") == "ferry_terminal" else "path" if "PATH" in net or "TRANS-HUDSON" in net else "rail"
        name = t.get("name") or ("Ferry terminal" if kind == "ferry" else "Station")
        key = (kind, name.lower(), round(lat, 3), round(lng, 3))
        if key in seen:
            continue
        seen.add(key)
        rail.append(pt(lat, lng, kind, name, t.get("network") or t.get("operator") or ""))
    notes["osm_path_ferry"] = len(seen)
    bus = []
    for f in arcgis_all(BUS, out_fields="description_bsl,line,stop_num,municipality", page=2000):
        p, c = f["properties"], f["geometry"]["coordinates"]
        bus.append(pt(c[1], c[0], "bus", p.get("description_bsl"), p.get("line")))
    notes["njt_bus_stops"] = len(bus)
    return rail, bus, notes


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    meta = {"built": time.strftime("%Y-%m-%d"), "sources": {
        "oz1": "CDFI Fund Opportunity Zones (2018 designations)", "oz2": "",
        "rail": "NJ Transit rail and light rail stations (NJGIN); PATH and ferry terminals from OpenStreetMap",
        "bus": "NJ Transit bus stops (DVRPC NJTransit_TransitStops)"}, "counts": {}}
    try:
        oz1 = build_oz1()
        (OUT / "oz1.geojson").write_text(json.dumps(oz1, separators=(",", ":")))
        meta["counts"]["oz1"] = len(oz1["features"])
    except Exception as e:
        print("OZ 1.0 failed:", e, file=sys.stderr)
    try:
        oz2, src = build_oz2()
        (OUT / "oz2.geojson").write_text(json.dumps(oz2, separators=(",", ":")))
        meta["counts"]["oz2"] = len(oz2["features"])
        meta["sources"]["oz2"] = f"Gov. Sherrill's 2026 nominations ({src}); 2020 tract shapes from Census TIGERweb"
    except Exception as e:
        print("OZ 2.0 failed:", e, file=sys.stderr)
    try:
        rail, bus, notes = build_transit()
        (OUT / "transit_rail.json").write_text(json.dumps(rail, separators=(",", ":")))
        (OUT / "transit_bus.json").write_text(json.dumps(bus, separators=(",", ":")))
        meta["counts"].update(notes)
    except Exception as e:
        print("Transit failed:", e, file=sys.stderr)
    (OUT / "layers_meta.json").write_text(json.dumps(meta, indent=1))
    print(json.dumps(meta, indent=1))


if __name__ == "__main__":
    main()
