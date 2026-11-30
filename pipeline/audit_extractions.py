"""List towns already on the map whose extraction may have missed documents (the Glen Rock problem):
plans filed in several parts where only one was read, implementing ordinances (overlay standards and
block/lots) never read, gaps the extractor itself logged, scans that needed OCR, and filings posted
after the town was extracted.

Writes data/audit_queue.csv (highest priority first). The site extractor re-extracts these towns,
reading every plan part and ordinance; a town drops off once it is re-extracted after the audit
started (AUDIT_FROM) and nothing new has been filed since.
usage: python pipeline/audit_extractions.py
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AUDIT_FROM = "2026-11-30"  # extractions before this date predate reading plan parts and ordinances
GAP = re.compile(r"part ?1|pt\.? ?1|not available|not on nj courts|re-extract|missing|cut off|stops (at|inside|partway)|"
                 r"not in the readable|garbled|not included|needs ocr|scanned|implying|newer|appendi", re.I)
FIELDS = ["priority", "county", "municipality", "mun_code", "extracted_on", "status", "court_status",
          "plan_parts", "ordinances", "reasons"]


def read(p: Path) -> list[dict]:
    return list(csv.DictReader(open(p, newline="", encoding="utf-8"))) if p.exists() else []


def main():
    log = read(ROOT / "data" / "extraction_log.csv")
    munis = {(r["county"], r["municipality"]): r["mun_code"] for r in read(ROOT / "data" / "municipalities.csv")}
    court = {r["mun_code"]: r for r in read(ROOT / "data" / "court_status.csv")}
    rows = []
    for l in log:
        code = munis.get((l["county"], l["municipality"]), "")
        c = court.get(code, {})
        parts = len([u for u in (c.get("plan_part_urls") or "").split(" | ") if u])
        ords = int(c.get("ordinance_count") or 0)
        before = (l.get("extracted_on") or "") < AUDIT_FROM
        reasons, score = [], 0
        if c.get("newest_posted") and c["newest_posted"] > (l.get("extracted_on") or ""):
            reasons.append(f"new court filing {c['newest_posted']}"); score += 3
        if before:
            if ords:
                reasons.append(f"{ords} implementing ordinance file(s) on NJ Courts not read"); score += 3
            if parts > 1:
                reasons.append(f"plan filed in {parts} parts"); score += 3
            if l.get("status") == "needs OCR":
                reasons.append("was a scan; check court-texts for OCR text"); score += 2
            elif l.get("status") == "partial":
                reasons.append("logged partial"); score += 1
            if GAP.search(l.get("notes") or ""):
                reasons.append("log notes a gap (e.g. appendices, newer ordinances or amendment not read)"); score += 2
            if c.get("court_status") == "2026 / amended plan" and (l.get("plan_adopted") or "") < "2025-12-01":
                reasons.append("court now has a 2026 / amended plan"); score += 4
        if reasons:
            rows.append({"priority": score, "county": l["county"], "municipality": l["municipality"], "mun_code": code,
                         "extracted_on": l.get("extracted_on", ""), "status": l.get("status", ""),
                         "court_status": c.get("court_status", ""), "plan_parts": parts, "ordinances": ords,
                         "reasons": "; ".join(reasons)})
    rows.sort(key=lambda r: (-r["priority"], r["county"], r["municipality"]))
    with open(ROOT / "data" / "audit_queue.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} of {len(log)} extracted towns need another pass")


if __name__ == "__main__":
    main()
