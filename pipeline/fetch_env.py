"""Sewer service, wetlands and NJDEP environmental records for every mapped lot.

For each parcel in docs/data/sites.geojson it records:
  - sewer: whether the lot is in an NJDEP Sewer Service Area, and the treatment plant
    (Utilities/MapServer/8, the adopted Water Quality Management Plan areas)
  - wetlands: acres and share of the lot mapped as wetlands (NJDEP Land Use/Land Cover 2020,
    TYPE20 = WETLANDS). Mapped wetlands are a screen, not a
    delineation; an NJDEP Letter of Interpretation decides the real line.
  - NJDEP records on or touching the lot:
      Known Contaminated Sites List (open cases)       Environmental_NJEMS/0
      Site Remediation cases (open and closed, USTs)    Environmental_NJEMS/24
      Groundwater Contamination Areas (CEA)             Environmental_mon_gw/11
      Deed Notice Areas                                 Environmental/40
      Chromate waste sites                              Environmental_mon/2
      Solid waste landfills                             Utilities/29
      Brownfield Development Areas                      Environmental/37
    Points count when inside the lot or within 100 ft of it (NJDEP points sit on the
    address, not always inside the parcel); other KCSL sites within 500 ft are listed as nearby.

Runs on GitHub Actions (mapsdep.nj.gov is not reachable from the sandbox).
Writes docs/data/env.json: {"meta": ..., "lots": {pams_pin: {...}}}.
"""
from __future__ import annotations

import json
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pyproj import Transformer
from shapely.geometry import Point, box, shape
from shapely.ops import transform, unary_union
from shapely.strtree import STRtree

ROOT = Path(__file__).resolve().parents[1]
DEP = "https://mapsdep.nj.gov/arcgis/rest/services/Features"
UA = {"User-Agent": "nj-round4-map (github.com/nickrogers280-coder/nj-round4-map)"}
FT = Transformer.from_crs(4326, 3424, always_xy=True).transform  # NJ State Plane, US feet
SQFT_AC = 43560.0

POLY_LAYERS = {
    "cea": (f"{DEP}/Environmental_mon_gw/MapServer/11", "Groundwater contamination area (CEA)"),
    "deed": (f"{DEP}/Environmental/MapServer/40", "Deed notice area"),
    "chromate": (f"{DEP}/Environmental_mon/MapServer/2", "Chromate waste site"),
    "landfill": (f"{DEP}/Utilities/MapServer/29", "Solid waste landfill"),
    "bda": (f"{DEP}/Environmental/MapServer/37", "Brownfield Development Area"),
}
SEWER = f"{DEP}/Utilities/MapServer/8"
KCSL = f"{DEP}/Environmental_NJEMS/MapServer/0"
SRP = f"{DEP}/Environmental_NJEMS/MapServer/24"
# Land Use/Land Cover 2020 (NJDEP, hosted on NJGIN); TYPE20 = WETLANDS
WET = "https://services1.arcgis.com/ze0XBzU1FXj94DJq/ArcGIS/rest/services/NJ_Land_Use_Land_Cover_2020/FeatureServer/0"


def call(url: str, params: dict, tries=4):
    q = urllib.parse.urlencode({**params, "f": "json"}).encode()
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url + "/query", data=q, headers=UA), timeout=120) as r:
                d = json.load(r)
            if "error" in d:
                raise RuntimeError(d["error"])
            return d
        except Exception as exc:  # noqa: BLE001
            if i == tries - 1:
                print(f"  query failed {url}: {exc}", file=sys.stderr)
                return {}
            time.sleep(4 * (i + 1))


def esri_geom(g: dict, gtype: str):
    if not g:
        return None
    if "x" in g:
        return Point(g["x"], g["y"])
    if "rings" in g:
        # Rings: outer clockwise, holes counter-clockwise; union of polygons is close enough here.
        from shapely.geometry import Polygon
        polys = [Polygon(r) for r in g["rings"] if len(r) >= 4]
        try:
            return unary_union([p.buffer(0) for p in polys]) if polys else None
        except Exception:  # noqa: BLE001
            return None
    return None


def fetch_all(url: str, fields: str, where="1=1", offset=5.0, chunk=250) -> list[tuple]:
    """Every feature of a layer, as (attributes, geometry in State Plane feet).

    Falls back to outFields=* if the named fields are rejected, and gives up on a layer after
    five chunks in a row fail, so one bad service can't eat the whole run."""
    ids = sorted(call(url, {"where": where, "returnIdsOnly": "true"}).get("objectIds") or [])
    out, fails = [], 0
    for i in range(0, len(ids), chunk):
        part = ",".join(map(str, ids[i:i + chunk]))
        q = {"objectIds": part, "outFields": fields, "outSR": 3424, "returnGeometry": "true", "maxAllowableOffset": offset}
        d = call(url, q, tries=2)
        if not d and fields != "*":
            fields = q["outFields"] = "*"
            d = call(url, q, tries=2)
        if not d:
            fails += 1
            if fails >= 5:
                print(f"  giving up on {url} after {i // chunk + 1} chunks", flush=True)
                break
            continue
        fails = 0
        for f in d.get("features", []):
            g = esri_geom(f.get("geometry"), d.get("geometryType", ""))
            if g is not None and not g.is_empty:
                out.append((f["attributes"], g))
    print(f"  {url.split('/rest/services/')[1]}: {len(out)} of {len(ids)} features", flush=True)
    if out:
        print(f"    fields: {', '.join(list(out[0][0])[:40])}", flush=True)
    return out


def ymd(v) -> str:
    """ArcGIS date (epoch ms) or string -> YYYY-MM-DD."""
    if isinstance(v, (int, float)) and v > 0:
        return time.strftime("%Y-%m-%d", time.gmtime(v / 1000))
    return str(v or "")[:10]


def pick(a: dict, *keys) -> str:
    """First non-empty attribute among alternate field names."""
    for k in keys:
        v = a.get(k)
        if v not in (None, "", " "):
            return str(v).strip()
    return ""


def main():
    t0 = time.time()
    geo = json.loads((ROOT / "docs" / "data" / "sites.geojson").read_text())
    lots = {}
    for f in geo["features"]:
        p = f["properties"]
        pin = p.get("pams_pin")
        if not pin or pin in lots or not f.get("geometry"):
            continue
        g = shape(f["geometry"])
        if g.geom_type not in ("Polygon", "MultiPolygon"):
            continue
        lots[pin] = transform(FT, g).buffer(0)
    print(f"{len(lots)} lots")
    pins = list(lots)
    tree = STRtree([lots[p] for p in pins])

    def touching(geom, dist=0.0):
        return [pins[i] for i in tree.query(geom.buffer(dist) if dist else geom)
                if lots[pins[i]].distance(geom) <= dist]

    res = {pin: {"sewer": None, "wet_ac": 0.0, "wet_pct": 0, "env": [], "near": []} for pin in pins}

    # Sewer service areas
    for a, g in fetch_all(SEWER, "WMP,TYPE,FACNAME,WMPAGCY,NJPDES", offset=10):
        for pin in touching(g):
            share = lots[pin].intersection(g).area / max(lots[pin].area, 1)
            cur = res[pin]["sewer"]
            if share > 0.05 and (not cur or share > cur["pct"] / 100):
                res[pin]["sewer"] = {"pct": round(share * 100), "plant": (a.get("FACNAME") or "").strip(),
                                     "type": (a.get("TYPE") or "").strip(), "wmp": (a.get("WMP") or "").strip()}

    # Polygon records
    for kind, (url, label) in POLY_LAYERS.items():
        for a, g in fetch_all(url, "*", offset=2):
            name = next((str(a[k]).strip() for k in ("SITE_NAME", "PI_NAME", "NAME", "FACILITY_NAME", "BDA_NAME", "SITENAME", "FAC_NAME") if a.get(k)), "")
            pi = next((str(a[k]) for k in ("PI_NUMBER", "PREF_ID", "PREF_ID_NUM", "PREF_ID_NU", "PREFERRED_ID", "PI_ID", "SITE_ID") if a.get(k)), "")
            item = {"kind": kind, "label": label, "name": name[:80], "id": pi}
            d = ymd(next((a[k] for k in ("ESTABLISHED_DATE", "FILED_DATE", "START_DATE") if a.get(k)), None))
            if d:
                item["since"] = d
            for pin in touching(g):
                if item not in res[pin]["env"]:
                    res[pin]["env"].append(item)

    # Site Remediation cases first: they carry the date remediation began, which KCSL lacks.
    srp = fetch_all(SRP, "PREFERRED_ID,PI_NAME,ADDRESS,CASE_STATUS,CLOSED_DATE,DATE_REMEDIATION_INITIATED,KCSL,CONFIRMED_CONTAMINATION,CEA,DEED_NOTICE,"
                         "ENG_CONTROL,REGULATED_UST,NON_REGULATED_UST,UHOT,NPL,REMEDIAL_LEVEL,CEA_DATE,DN_DATE,EC_DATE")
    since = {}
    for a, _ in srp:
        pid, d = pick(a, "PREFERRED_ID"), ymd(a.get("DATE_REMEDIATION_INITIATED"))
        if pid and d and (pid not in since or d < since[pid]):
            since[pid] = d

    # Known Contaminated Sites (open cases)
    kcsl = fetch_all(KCSL, "SITE_ID,PI_NAME,ADDRESS,PI_NUMBER,STATUS,REMEDIAL_L,CEA_STATUS,DN_STATUS,EC_STATUS,NPL_STATUS,CATEGORY,STATUS_DT,CEA_DATE,DN_DATE,EC_DATE")
    for a, g in kcsl:
        flags = [lbl for k, lbl in (("CEA_STATUS", "CEA"), ("DN_STATUS", "deed notice"), ("EC_STATUS", "engineering control"), ("NPL_STATUS", "Superfund")) if (a.get(k) or "").strip()]
        item = {"kind": "kcsl", "label": "Known Contaminated Site", "name": (a.get("PI_NAME") or "")[:80], "id": str(a.get("PI_NUMBER") or ""),
                "status": (a.get("STATUS") or "").strip(), "level": (a.get("REMEDIAL_L") or "").strip(), "flags": flags,
                "address": (a.get("ADDRESS") or "").strip()}
        if since.get(item["id"]):
            item["since"] = since[item["id"]]
        if ymd(a.get("STATUS_DT")):
            item["status_dt"] = ymd(a["STATUS_DT"])
        for k, lbl in (("CEA_DATE", "CEA"), ("DN_DATE", "deed notice"), ("EC_DATE", "engineering control")):
            if a.get(k):
                item.setdefault("dates", {})[lbl] = ymd(a[k])
        on = set(touching(g, 100))
        for pin in on:
            res[pin]["env"].append(item)
        for pin in set(touching(g, 500)) - on:
            res[pin]["near"].append({**item, "ft": round(lots[pin].distance(g))})
    for a, g in srp:
        on = touching(g, 100)
        if not on:
            continue
        yes = lambda k: str(a.get(k) or "").strip().upper() in ("Y", "YES", "TRUE", "1")  # noqa: E731
        flags = [lbl for k, lbl in (("CONFIRMED_CONTAMINATION", "confirmed contamination"), ("CEA", "CEA"), ("DEED_NOTICE", "deed notice"),
                                    ("ENG_CONTROL", "engineering control"), ("REGULATED_UST", "regulated UST"), ("NON_REGULATED_UST", "UST"),
                                    ("UHOT", "home heating oil tank"), ("NPL", "Superfund")) if yes(k)]
        item = {"kind": "srp", "label": "Site Remediation case", "name": pick(a, "PI_NAME", "SITE_NAME", "NAME")[:80], "id": pick(a, "PREFERRED_ID", "PREF_ID", "PI_NUMBER"),
                "status": pick(a, "CASE_STATUS", "STATUS"), "closed": str(a.get("CLOSED_DATE") or "")[:10] if a.get("CLOSED_DATE") else "",
                "flags": flags, "address": pick(a, "ADDRESS", "SITE_ADDRESS", "STREET")}
        if ymd(a.get("DATE_REMEDIATION_INITIATED")):
            item["since"] = ymd(a["DATE_REMEDIATION_INITIATED"])
        if isinstance(a.get("CLOSED_DATE"), (int, float)):
            item["closed"] = time.strftime("%Y-%m-%d", time.gmtime(a["CLOSED_DATE"] / 1000))
        for pin in on:
            if not any(e["kind"] == "kcsl" and e["id"] == item["id"] for e in res[pin]["env"]):
                res[pin]["env"].append(item)

    # Wetlands: query per group of nearby lots (the layer has ~600k polygons statewide).
    groups, cell = {}, 3000.0  # 3,000 ft grid cells
    for pin in pins:
        c = lots[pin].centroid
        groups.setdefault((int(c.x // cell), int(c.y // cell)), []).append(pin)

    def wet(group):
        env = unary_union([lots[p] for p in group]).envelope
        x0, y0, x1, y1 = env.bounds
        d = call(WET, {"where": "TYPE20='WETLANDS'", "geometry": f"{x0},{y0},{x1},{y1}", "geometryType": "esriGeometryEnvelope",
                       "inSR": 3424, "outSR": 3424, "spatialRel": "esriSpatialRelIntersects", "outFields": "LABEL20",
                       "returnGeometry": "true", "maxAllowableOffset": 2})
        polys = [esri_geom(f["geometry"], "") for f in d.get("features", [])]
        polys = [p for p in polys if p is not None]
        if not polys:
            return {}
        w = unary_union(polys)
        out = {}
        for p in group:
            a = lots[p].intersection(w).area
            if a > 0:
                out[p] = (a / SQFT_AC, a / max(lots[p].area, 1))
        return out

    with ThreadPoolExecutor(6) as ex:
        for out in ex.map(wet, groups.values()):
            for p, (ac, share) in out.items():
                res[p]["wet_ac"] = round(ac, 2)
                res[p]["wet_pct"] = round(share * 100)
    print(f"  wetlands: {len(groups)} area queries")

    for r in res.values():
        r["near"] = sorted(r["near"], key=lambda x: x["ft"])[:5]
        if r["sewer"] is None:
            r["sewer"] = {"pct": 0}
    plants: list[str] = []
    compact = {}
    for pin, r in res.items():
        c = {}
        if r["sewer"]["pct"]:
            nm = r["sewer"].get("plant") or r["sewer"].get("wmp") or "Sewer service area"
            if nm not in plants:
                plants.append(nm)
            c["sw"] = [r["sewer"]["pct"], plants.index(nm)]
        if r["wet_pct"]:
            c["wt"] = [r["wet_pct"], r["wet_ac"]]
        if r["env"]:
            c["env"] = r["env"]
        if r["near"]:
            c["near"] = r["near"]
        compact[pin] = c
    out = {"meta": {"generated": time.strftime("%Y-%m-%d"), "lots": len(res),
                    "sources": {"sewer": SEWER, "wetlands": WET + " (LU/LC 2020, TYPE20=WETLANDS)", "kcsl": KCSL, "srp": SRP,
                                **{k: v[0] for k, v in POLY_LAYERS.items()}}},
           "plants": plants, "lots": compact}
    (ROOT / "docs" / "data" / "env.json").write_text(json.dumps(out, separators=(",", ":")))
    n_sewer = sum(1 for r in res.values() if r["sewer"]["pct"])
    n_wet = sum(1 for r in res.values() if r["wet_pct"] >= 10)
    n_env = sum(1 for r in res.values() if r["env"])
    print(f"{len(res)} lots: {n_sewer} in a sewer service area, {n_wet} with 10%+ mapped wetlands, "
          f"{n_env} with an NJDEP record on the lot; {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
