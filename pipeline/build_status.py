"""Per-town progress and accuracy for the public status dashboard (docs/status.html).

Writes docs/data/town_status.json: one row per municipality (all 564) with its stage in the pipeline
and accuracy measures:
  stage             Searching for plan / Plan found, queued / Mapped, re-check queued / Mapped, partial /
                    Mapped, complete / Needs OCR / No plan found
  plan_coverage     % of block/lots the plan's court texts mention that are on the map or reviewed
  parcel_match      % of listed block/lots found on the state parcel map
  confidence        High / Medium / Low, from the two measures and the extraction status
Runs hourly in the Court filings workflow. usage: python pipeline/build_status.py
"""
from __future__ import annotations

import csv
import json
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA, DOCS = ROOT / "data", ROOT / "docs" / "data"


def read(p: Path) -> list[dict]:
    return list(csv.DictReader(open(p, newline="", encoding="utf-8"))) if p.exists() else []


def main():
    munis = read(DATA / "municipalities.csv")
    log = {(r["county"], r["municipality"]): r for r in read(DATA / "extraction_log.csv")}
    court = {r["mun_code"]: r for r in read(DATA / "court_status.csv")}
    audit = {(r["county"], r["municipality"]): r for r in read(DATA / "audit_queue.csv")}
    qa = {(r["county"], r["municipality"]): r for r in read(DATA / "qa_towns.csv")}

    matched, unmatched, sites, unbuilt = defaultdict(set), defaultdict(int), defaultdict(set), defaultdict(set)
    geo = json.loads((DOCS / "sites.geojson").read_text()) if (DOCS / "sites.geojson").exists() else {"features": []}
    utot = defaultdict(dict)
    for f in geo["features"]:
        p = f["properties"]
        k = (p["county"], p["municipality"])
        if "units_total" in p:
            utot[k][p["site_id"]] = p["units_total"]
        matched[k].add((p["site_id"], p.get("block"), p.get("lot")))
        sites[k].add(p["site_id"])
        if p.get("build_status") in ("Not developed yet", "Approved, not built"):
            unbuilt[k].add(p["site_id"])
    for r in read(DOCS / "unmatched.csv"):
        # Only lots the plan lists that could not be found count against parcel match; a site whose plan
        # gives no block/lot (common for prior-round credits) is not a parcel-matching error.
        if r.get("reason", "").startswith("No block/lot"):
            continue
        unmatched[(r["county"], r["municipality"])] += 1
    for r in read(DATA / "sites.csv"):
        sites[(r["county"], r["municipality"])].add(r["site_id"])

    rows = []
    for m in munis:
        k = (m["county"], m["municipality"])
        l, c, a, q = log.get(k), court.get(m["mun_code"], {}), audit.get(k), qa.get(k, {})
        if l:
            st = l.get("status", "")
            stage = ("Needs OCR" if st == "needs OCR" else "No plan found" if st == "no plan"
                     else "Mapped, re-check queued" if a else "Mapped, complete" if st == "done" else "Mapped, partial")
        else:
            stage = "Plan found, queued" if c.get("plan_url") else "Searching for plan"
        nm, nu = len(matched[k]), unmatched[k]
        pm = round(100 * nm / (nm + nu)) if (nm + nu) else None
        cov = int(q["coverage_pct"]) if q.get("coverage_pct") not in (None, "") else None
        conf = None
        if l and stage not in ("Needs OCR", "No plan found"):
            score = min(x for x in (cov, pm, 100) if x is not None)
            conf = "High" if score >= 95 and l.get("status") == "done" and not a else "Medium" if score >= 80 else "Low"
        rows.append({
            "county": m["county"], "municipality": m["municipality"], "stage": stage, "confidence": conf,
            "plan_coverage": cov, "lots_mentioned": int(q["lots_mentioned"]) if q.get("lots_mentioned") else None,
            "parcel_match": pm, "lots_mapped": nm, "lots_not_found": nu,
            "sites": len(sites[k]), "unbuilt_sites": len(unbuilt[k]),
            "total_units": sum(v for v in utot[k].values() if v) or None,
            "totals_known": round(100 * sum(1 for v in utot[k].values() if v) / len(utot[k])) if utot[k] else None,
            "court_status": c.get("court_status", ""), "compliance_order": c.get("compliance_posted", ""),
            "plan_posted": c.get("plan_posted", ""), "plan_url": c.get("plan_url", ""),
            "extracted_on": (l or {}).get("extracted_on", ""), "log_status": (l or {}).get("status", ""),
            "recheck_reasons": (a or {}).get("reasons", ""), "notes": ((l or {}).get("notes") or "")[:600],
        })
    out = {"generated": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "towns": rows}
    (DOCS / "town_status.json").write_text(json.dumps(out, separators=(",", ":")))
    from collections import Counter
    print(len(rows), "towns:", dict(Counter(r["stage"] for r in rows)))


if __name__ == "__main__":
    main()
