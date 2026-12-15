"""Find each town's official website and the meeting system it posts agendas and minutes on.

Step one of the board-activity pipeline (the Jersey City tracker approach, statewide): once we know
where a town posts Council / Planning Board / Zoning Board agendas, minutes and applications, a
scheduled job can read every new document and match it to the town's sites by address, block/lot,
zone and name.

Websites come from Wikidata (official website, P856, of each NJ municipality by its FIPS code);
each site is then probed for the common platforms:
  civicplus  /AgendaCenter (agendas + minutes, searchable)       -> fully automatic
  docs       /DocumentCenter only (CivicPlus without AgendaCenter)
  other      a known vendor link on the home page (eScribe, iCompass/Municode Meetings, BoardDocs,
             Granicus, PrimeGov, Laserfiche, Agenda Center on other hosts)
  unknown    nothing recognised: the activity tracker task searches these towns by hand

Writes data/town_portals.csv: county,municipality,mun_code,website,platform,portal_url,source,checked_on
Rows edited by hand (source = "manual") are kept.
"""
from __future__ import annotations

import csv
import json
import re
import ssl
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "town_portals.csv"
FIELDS = ["county", "municipality", "mun_code", "website", "platform", "portal_url", "source", "checked_on"]
UA = {"User-Agent": "Mozilla/5.0 (nj-round4-map; +https://github.com/nickrogers280-coder/nj-round4-map)"}

VENDORS = [
    ("escribe", re.compile(r"https?://[\w.-]*escribemeetings\.com[^\"'\s<>]*", re.I)),
    ("icompass", re.compile(r"https?://[\w.-]*\.(?:municipalcms|icompasscmssystem|civicweb)\.\w+[^\"'\s<>]*", re.I)),
    ("municode", re.compile(r"https?://meetings\.municode\.com[^\"'\s<>]*", re.I)),
    ("boarddocs", re.compile(r"https?://go\.boarddocs\.com[^\"'\s<>]*", re.I)),
    ("granicus", re.compile(r"https?://[\w.-]*\.granicus\.com[^\"'\s<>]*", re.I)),
    ("primegov", re.compile(r"https?://[\w.-]*\.primegov\.com[^\"'\s<>]*", re.I)),
    ("legistar", re.compile(r"https?://[\w.-]*\.legistar\.com[^\"'\s<>]*", re.I)),
    ("laserfiche", re.compile(r"https?://[\w./-]*(?:WebLink|weblink)[^\"'\s<>]*", re.I)),
]

SPARQL = """
SELECT ?item ?itemLabel ?countyLabel ?site WHERE {
  ?county wdt:P131 wd:Q1408; wdt:P31/wdt:P279* wd:Q47168 .
  ?item wdt:P131 ?county; wdt:P856 ?site .
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
}"""
TYPE = {"TOWNSHIP": "TWP", "BOROUGH": "BORO", "CITY": "CITY", "TOWN": "TOWN", "VILLAGE": "VILLAGE"}


def norm(name: str) -> tuple[str, str]:
    """('TOMS RIVER', 'TWP') from 'Toms River Township, New Jersey' or 'TOMS RIVER TWP'."""
    n = re.sub(r",.*$", "", name.upper()).replace("&", "AND")
    n = re.sub(r"[^A-Z0-9 ]", " ", n)
    words = n.split()
    kind = ""
    if words and (words[-1] in TYPE or words[-1] in TYPE.values()):
        kind = TYPE.get(words[-1], words[-1])
        words = words[:-1]
    if words[:2] == ["TOWNSHIP", "OF"] or words[:2] == ["BOROUGH", "OF"] or words[:2] == ["CITY", "OF"]:
        kind = TYPE.get(words[0], words[0]); words = words[2:]
    return " ".join(words).replace("SAINT ", "ST ").replace("MOUNT ", "MT "), kind


def get(url: str, timeout=20) -> tuple[int, str, str]:
    req = urllib.request.Request(url, headers=UA)
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            return r.status, r.geturl(), r.read(600_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, url, ""
    except Exception:
        return 0, url, ""


def wikidata_sites() -> dict[tuple, list[str]]:
    """(county, name, type) -> official websites, from Wikidata."""
    cache = ROOT / "data" / "wikidata_towns.json"   # Wikidata rate-limits hard; query once, keep the answer
    if cache.exists():
        data = json.loads(cache.read_text())
    else:
        url = "https://query.wikidata.org/sparql?" + urllib.parse.urlencode({"query": SPARQL, "format": "json"})
        req = urllib.request.Request(url, headers={**UA, "Accept": "application/sparql-results+json"})
        with urllib.request.urlopen(req, timeout=120) as r:
            data = json.load(r)
        cache.write_text(json.dumps(data))
    out: dict[tuple, list[str]] = {}
    for b in data["results"]["bindings"]:
        county = b["countyLabel"]["value"].replace(" County", "").strip()
        name, kind = norm(b["itemLabel"]["value"])
        out.setdefault((county, name, kind), []).append(b["site"]["value"].strip())
        out.setdefault((county, name, "*"), []).append(b["site"]["value"].strip())
    return out


def probe(website: str) -> tuple[str, str]:
    """(platform, portal_url) for a town website."""
    if not website:
        return "unknown", ""
    base = website.rstrip("/")
    st, final, html = get(base)
    if st == 0 and base.startswith("https://"):
        st, final, html = get("http://" + base[8:])
    root = re.match(r"https?://[^/]+", final or base).group(0)
    st2, f2, body = get(root + "/AgendaCenter")
    if st2 == 200 and "AgendaCenter" in (f2 + body[:20000]):
        return "civicplus", root + "/AgendaCenter"
    for name, rx in VENDORS:
        m = rx.search(html or "")
        if m:
            return name, m.group(0)
    m = re.search(r"href=[\"']([^\"']*(?:agendas?|minutes|meetings)[^\"']*)[\"']", html or "", re.I)
    if m:
        return "other", urllib.parse.urljoin(final or base, m.group(1))
    st3, _, _ = get(root + "/DocumentCenter")
    if st3 == 200:
        return "docs", root + "/DocumentCenter"
    return "unknown", ""


def main() -> None:
    towns = list(csv.DictReader(open(ROOT / "data" / "municipalities.csv", newline="", encoding="utf-8")))
    mod4 = {r["mun_code"].zfill(4): r["mod4_name"] for r in csv.DictReader(open(ROOT / "data" / "nj_municipalities_all.csv", newline="", encoding="utf-8"))}
    keep = {}
    if OUT.exists():
        for r in csv.DictReader(open(OUT, newline="", encoding="utf-8")):
            if r.get("source") == "manual":
                keep[r["mun_code"]] = r
    try:
        wd = wikidata_sites()
    except Exception as e:
        print("Wikidata query failed:", e, file=sys.stderr)
        wd = {}
    print(f"{len(wd)} Wikidata name keys with websites")

    def one(t):
        code = t["mun_code"].zfill(4)
        if code in keep:
            return keep[code]
        name, kind = norm(mod4.get(code, t["municipality"]))
        sites = (wd.get((t["county"], name, kind)) or wd.get((t["county"], name, "*"))
                 or wd.get((t["county"], norm(t["municipality"])[0], "*")) or [])
        site = sorted(sites, key=lambda s: (".gov" not in s, len(s)))[0] if sites else ""
        plat, portal = probe(site)
        return {"county": t["county"], "municipality": t["municipality"], "mun_code": code, "website": site,
                "platform": plat, "portal_url": portal, "source": "wikidata" if site else "",
                "checked_on": time.strftime("%Y-%m-%d")}

    with ThreadPoolExecutor(12) as ex:
        rows = list(ex.map(one, towns))
    with open(OUT, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    from collections import Counter
    print(Counter(r["platform"] for r in rows), sum(1 for r in rows if r["website"]), "with websites")


if __name__ == "__main__":
    main()
