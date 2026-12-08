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

import argparse
import csv
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lot_check  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
AUDIT_FROM = "2026-11-30"  # extractions before this date predate reading plan parts and ordinances
GAP = re.compile(r"part ?1|pt\.? ?1|not available|not on nj courts|re-extract|missing|cut off|stops (at|inside|partway)|"
                 r"not in the readable|garbled|not included|needs ocr|scanned|implying|newer|appendi", re.I)
QA_FIELDS = ["county", "municipality", "mun_code", "texts_read", "lots_mentioned", "lots_accounted", "coverage_pct",
             "unaccounted", "rdp_site_analysis", "bonus_credits_mentioned"]
RDP_TEXT = re.compile(r"not included as a proposed compliance mechanism|realistic development potential|vacant land (adjustment|analysis)", re.I)
BONUS_TEXT = re.compile(r"bonus credit", re.I)
FIELDS = ["priority", "county", "municipality", "mun_code", "extracted_on", "status", "court_status",
          "plan_parts", "ordinances", "reasons"]


def read(p: Path) -> list[dict]:
    return list(csv.DictReader(open(p, newline="", encoding="utf-8"))) if p.exists() else []


def qa(texts_dir: Path | None, log: list[dict], munis: dict) -> dict:
    """Per extracted town: how many block/lots its court texts mention vs. how many are on the map or reviewed."""
    out = {}
    if not texts_dir or not (texts_dir / "index.csv").exists():
        return out
    idx: dict[str, list[dict]] = {}
    for r in read(texts_dir / "index.csv"):
        if r.get("method") in ("text", "ocr") and r.get("role") != "compliance":
            idx.setdefault(r["mun_code"], []).append(r)
    for l in log:
        code = munis.get((l["county"], l["municipality"]), "")
        docs = idx.get(code, [])
        if not docs:
            continue
        texts = []
        for d in docs:
            p = texts_dir / d["text_path"]
            if p.exists():
                texts.append(p.read_text(errors="replace"))
        found = {}
        for t in texts:
            for k, v in lot_check.mentions(t).items():
                found.setdefault(k, v)
        done = lot_check.accounted(l["county"], l["municipality"])
        miss = sorted(k for k in found if k not in done)
        joined = "\n".join(texts)
        out[(l["county"], l["municipality"])] = {
            "county": l["county"], "municipality": l["municipality"], "mun_code": code, "texts_read": len(texts),
            "lots_mentioned": len(found), "lots_accounted": len(found) - len(miss),
            "coverage_pct": round(100 * (len(found) - len(miss)) / len(found)) if found else "",
            "unaccounted": "; ".join(f"{b}:{lt}" for b, lt in miss[:40]),
            "rdp_site_analysis": "yes" if RDP_TEXT.search(joined) else "",
            "bonus_credits_mentioned": "yes" if BONUS_TEXT.search(joined) else ""}
    return out


def missing_totals() -> dict:
    """Sites a developer would look at (Round 4, or not built yet) with no total units."""
    sys.path.insert(0, str(ROOT / "pipeline"))
    from units import total_units
    known = {}
    for path, key in ((ROOT / "docs" / "data" / "sites.geojson", "features"), (ROOT / "docs" / "data" / "unmapped.json", "items")):
        if path.exists():
            for f in json.loads(path.read_text()).get(key, []):
                p = f.get("properties", f)
                if "units_total" in p:
                    known[p["site_id"]] = p["units_total"]
    zones = {z["zone_id"]: z for z in read(ROOT / "data" / "zones.csv")}
    out = {}
    for r in read(ROOT / "data" / "sites.csv"):
        rec = {**r, "site_acres": r.get("acres"), "zone": zones.get(r.get("zone_id"))}
        n = known[r["site_id"]] if r["site_id"] in known else total_units(rec)["units_total"]
        built = re.search(r"\b(built|completed|occupied|constructed)\b", (r.get("site_status") or "") + " " + (r.get("existing_conditions") or ""), re.I)
        if n is None and (r.get("round") in ("4", "Round 4") or not built):
            out.setdefault((r["county"], r["municipality"]), []).append(r["site_name"][:50])
    return out


def missing_ordinances() -> dict:
    """Round 4 zoning sites with no ordinance tied to them. Only once the ordinance crawler has
    covered the town (it is on ecode360 and has rows, or the town is not on ecode360 at all)."""
    ords = read(ROOT / "data" / "ordinances.csv")
    if not ords:
        return {}
    linked = {sid for o in ords for sid in (o.get("site_ids") or "").split(" | ") if sid}
    crawled = {(o["county"], o["municipality"]) for o in ords}
    on_ecode = {(c["county"], c["municipality"]) for c in read(ROOT / "data" / "ecode_codes.csv")}
    out = {}
    for r in read(ROOT / "data" / "sites.csv"):
        k = (r["county"], r["municipality"])
        if r.get("round") != "4" or not re.search(r"Overlay|Inclusionary|Redevelopment", r.get("mechanism") or ""):
            continue
        if r["site_id"] in linked or (k in on_ecode and k not in crawled):
            continue
        out.setdefault(k, []).append(r["site_name"][:50])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--texts", help="checkout of the court-texts branch")
    a = ap.parse_args()
    log = read(ROOT / "data" / "extraction_log.csv")
    munis = {(r["county"], r["municipality"]): r["mun_code"] for r in read(ROOT / "data" / "municipalities.csv")}
    court = {r["mun_code"]: r for r in read(ROOT / "data" / "court_status.csv")}
    q = qa(Path(a.texts) if a.texts else None, log, munis)
    if q:
        with open(ROOT / "data" / "qa_towns.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=QA_FIELDS)
            w.writeheader()
            w.writerows(sorted(q.values(), key=lambda r: (r["county"], r["municipality"])))
    elif (ROOT / "data" / "qa_towns.csv").exists():
        q = {(r["county"], r["municipality"]): r for r in read(ROOT / "data" / "qa_towns.csv")}
    missing = missing_totals()
    no_ord = missing_ordinances()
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
        t = q.get((l["county"], l["municipality"]))
        if t and t.get("unaccounted"):
            n = int(t["lots_mentioned"]) - int(t["lots_accounted"])
            reasons.append(f"plan mentions {n} block/lot(s) not on the map or in lot_review.csv (e.g. {t['unaccounted'].split('; ')[0]})")
            score += 2 + min(n, 5)
        if t and t.get("bonus_credits_mentioned") and (l.get("extracted_on") or "") < "2026-12-08":
            reasons.append("plan discusses bonus credits; record them in bonus_credits.csv"); score += 1
        mo = no_ord.get((l["county"], l["municipality"]))
        if mo:
            reasons.append(f"{len(mo)} Round 4 zoning site(s) have no zoning ordinance linked (e.g. {mo[0]}); find it and add it to ordinances_web.csv")
            score += 1 + min(len(mo), 3)
        mt = missing.get((l["county"], l["municipality"]))
        if mt:
            reasons.append(f"{len(mt)} undeveloped/Round 4 site(s) have no total unit count (e.g. {mt[0]}); record the plan's total, or its density and acreage")
            score += 1 + min(len(mt), 4)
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
