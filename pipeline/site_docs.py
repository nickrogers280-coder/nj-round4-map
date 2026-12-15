"""Link each site to the court-filed documents that cover it, for the map's site panel.

For every town: all its NJ Courts filings (plan, plan parts, ordinances, resolutions,
compliance order), newest first. For every site: which of those documents mention it
(its block/lot, address, zone code or name) and the page that mentions it most, so the
link opens at that page (#page=N works in browser PDF viewers).

Usage: python pipeline/site_docs.py --texts <court-texts checkout>
Writes docs/data/site_docs.json.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
from mine_totals import anchors  # noqa: E402

KIND = [  # (pattern on the court's doc type / our role, short label)
    (r"compliance", "Compliance order"),
    (r"ordinance", "Ordinance"),
    (r"housing element|^plan|^base", "Plan"),
    (r"resolution", "Resolution"),
]


def kind_of(s: str) -> str:
    for pat, label in KIND:
        if re.search(pat, s or "", re.I):
            return label
    return "Filing"


def read(p: Path) -> list[dict]:
    if not p.exists():
        return []
    with open(p, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def nice_name(file_name: str) -> str:
    n = re.sub(r"\.pdf$", "", file_name or "", flags=re.I)
    n = re.sub(r"[_]+", " ", n)
    n = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", n)
    return re.sub(r"\s+", " ", n).strip()[:90]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--texts", help="court-texts checkout (optional: without it only town lists are written)")
    a = ap.parse_args()

    filings = read(ROOT / "data" / "court_filings.csv")
    munis = {r["mun_code"]: (r["county"], r["municipality"]) for r in read(ROOT / "data" / "municipalities.csv")}
    towns: dict[str, list[dict]] = defaultdict(list)
    url_idx: dict[str, tuple[str, int]] = {}
    for f in sorted(filings, key=lambda r: r.get("posted", ""), reverse=True):
        k = munis.get(f["mun_code"])
        if not k:
            continue
        key = f"{k[0]}|{k[1]}"
        url_idx[f["url"].split("?")[0]] = (key, len(towns[key]))
        towns[key].append({"kind": kind_of(f["doc_type"]), "type": f["doc_type"].title(), "posted": f.get("posted", ""),
                           "name": nice_name(f["file_name"]), "url": f["url"]})

    sites_out: dict[str, list] = {}
    if a.texts:
        tdir = Path(a.texts)
        texts = defaultdict(list)  # town key -> [(doc index, pages)]
        for r in read(tdir / "index.csv"):
            hit = url_idx.get(r["url"].split("?")[0])
            p = tdir / r["text_path"]
            if hit and p.exists():
                texts[hit[0]].append((hit[1], p.read_text(encoding="utf-8", errors="ignore").split("\f")))
        zones = {z["zone_id"]: z for z in read(ROOT / "data" / "zones.csv")}
        for s in read(ROOT / "data" / "sites.csv"):
            key = f"{s['county']}|{s['municipality']}"
            if key not in texts:
                continue
            pats = anchors(s)
            zc = (zones.get(s.get("zone_id") or "", {}).get("zone_code") or s.get("zoning") or "").strip()
            # Only distinctive zone codes ("AHO-1", "R-11", "MF-2"), not "R" or "Overlay".
            for code in re.findall(r"\b[A-Z]{1,5}-?\d{1,3}[A-Z]?\b", zc):
                if re.search(r"\d", code):
                    pats.append(re.compile(rf"\b{re.escape(code)}\b(?!\s*(?:acres?|units?|%))"))
            if not pats:
                continue
            found = []
            for idx, pages in texts[key]:
                # The page that mentions the site most (not a table of contents hit).
                best, bn = 0, 0
                for pn, page in enumerate(pages, 1):
                    n = sum(len(p.findall(page)) for p in pats)
                    if n > bn:
                        best, bn = pn, n
                if bn:
                    found.append([idx, best])
            if found:
                sites_out[s["site_id"]] = sorted(found)

    else:  # no texts here (e.g. the ordinance job): keep the court links already worked out
        prev = ROOT / "docs" / "data" / "site_docs.json"
        if prev.exists():
            sites_out = json.loads(prev.read_text()).get("sites", {})

    # Zoning ordinances (pipeline/fetch_ordinances.py): per town, and the sites each one names.
    zt: dict[str, list[dict]] = defaultdict(list)
    zs: dict[str, list] = defaultdict(list)
    ords = sorted(read(ROOT / "data" / "ordinances.csv"), key=lambda r: r.get("adopted", ""), reverse=True)
    for o in ords:
        key = f"{o['county']}|{o['municipality']}"
        i = len(zt[key])
        zt[key].append({"kind": "Zoning ordinance", "number": o.get("number", ""), "title": o.get("title", ""),
                        "subject": o.get("subject", ""), "posted": o.get("adopted", ""), "url": o["url"],
                        "source": o.get("source", "")})
        pages = dict(x.split(":", 1) for x in (o.get("site_pages") or "").split(" | ") if ":" in x)
        for sid in [x for x in (o.get("site_ids") or "").split(" | ") if x]:
            zs[sid].append([i, int(pages[sid]) if pages.get(sid, "").isdigit() else 0])

    # Board and council activity (data/site_activity.csv, filled by the activity tracker): agendas, minutes,
    # applications, site plans and resolutions for each site, newest first. Blank site_id = whole town.
    act: dict[str, list] = defaultdict(list)
    tact: dict[str, list] = defaultdict(list)
    path = ROOT / "data" / "site_activity.csv"
    for a in sorted(read(path) if path.exists() else [], key=lambda r: r.get("date", ""), reverse=True):
        if not a.get("url"):
            continue
        item = [a.get("date", ""), a.get("body", ""), a.get("kind", ""), a.get("title", ""), a["url"],
                a.get("applicant", ""), a.get("status", "")]
        for sid in [x.strip() for x in (a.get("site_id") or "").split("|") if x.strip()]:
            act[sid].append(item)
        if not (a.get("site_id") or "").strip():
            tact[f"{a['county']}|{a['municipality']}"].append(item)

    out = {"generated": time.strftime("%Y-%m-%d"), "towns": towns, "sites": sites_out, "zt": zt, "zs": zs,
           "act": act, "tact": tact}
    (ROOT / "docs" / "data" / "site_docs.json").write_text(json.dumps(out, separators=(",", ":")))
    print(f"{len(towns)} towns with filings; {len(sites_out)} sites linked to court documents; "
          f"{sum(len(v) for v in zt.values())} zoning ordinances, {len(zs)} sites linked to one")


if __name__ == "__main__":
    main()
