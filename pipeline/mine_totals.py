"""Find each site's TOTAL unit count (market + affordable) in its town's court-filed
plan and ordinance texts, for sites whose row in data/sites.csv has no total.

For every such site it looks near the site's address, its block/lot and the
distinctive words of its name, and collects counts like "a 66-unit development",
"total of 120 units", "14 of 70 units", "120 units, 24 affordable". A count is
kept only when it is larger than the site's affordable units and fits the set-aside
(affordable is 5-60% of it). The most-supported count wins.

Usage:
  python pipeline/mine_totals.py --texts <court-texts checkout> [--apply]

Writes data/units_found.csv: one suggested total per site, with the quoted
sentence. Suggestions are NOT trusted on their own (a plan may give one total for
several sites, or a census count). Check each quote; set approved=yes on the ones
that are about that very site, then run with --apply to fill total_units (and a
blank affordable count, from the same sentence) in data/sites.csv.
"""
from __future__ import annotations

import argparse
import csv
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITES = ROOT / "data" / "sites.csv"
OUT = ROOT / "data" / "units_found.csv"

STOP = set("""the a an of and at on in to for by with site sites street st avenue ave road rd
route rt drive dr lane ln place pl court ct boulevard blvd way parkway pkwy highway hwy
north south east west n s e w block lot lots property properties area zone overlay district
redevelopment inclusionary affordable housing units unit project development township town
borough city village existing former new phase group home homes llc inc corp""".split())

NUM = r"(\d{1,4}(?:,\d{3})?)"
UNITWORDS = r"(?:total\s+|residential\s+|dwelling\s+|multi-?family\s+|apartment\s+|rental\s+|market[- ]rate\s+and\s+affordable\s+|new\s+){0,3}"
PATTERNS = [
    # "14 of 70 units", "14 affordable units out of 70"
    (re.compile(rf"\b{NUM}\s+(?:affordable\s+)?(?:units\s+)?(?:out\s+)?of\s+(?:the\s+|a\s+total\s+of\s+)?{NUM}\s+{UNITWORDS}units", re.I), "aff_of_total"),
    # "total of 120 units", "120 total units"
    (re.compile(rf"\btotal\s+of\s+{NUM}\s+{UNITWORDS}(?:units|apartments|dwellings)", re.I), "total"),
    (re.compile(rf"\b{NUM}\s+total\s+(?:residential\s+|dwelling\s+)?units", re.I), "total"),
    # "a 66-unit development / building / project"
    (re.compile(rf"\b{NUM}[- ]unit\s+(?:inclusionary\s+|multi-?family\s+|residential\s+|rental\s+|apartment\s+|mixed[- ]use\s+|age[- ]restricted\s+)*(?:development|project|building|complex|community|apartment)", re.I), "n_unit_dev"),
    # "120 units, including 24 affordable" / "120 units of which 24"
    (re.compile(rf"\b{NUM}\s+{UNITWORDS}units?\s*(?:,|\()?\s*(?:including|of\s+which|with|\w+\s+of\s+which)\s+{NUM}\s+(?:will\s+be\s+|are\s+|shall\s+be\s+)?(?:affordable|low|set)", re.I), "total_incl_aff"),
    # "up to 120 units", "maximum of 120 units"
    (re.compile(rf"\b(?:up\s+to|maximum\s+of|max\.?\s+of|not\s+to\s+exceed)\s+{NUM}\s+{UNITWORDS}(?:units|apartments|dwellings)", re.I), "max"),
]


def num(s: str) -> int:
    return int(s.replace(",", ""))


def to_int(s) -> int | None:
    try:
        return int(round(float(str(s).replace(",", ""))))
    except (TypeError, ValueError):
        return None


def anchors(site: dict) -> list[re.Pattern]:
    out = []
    addr = (site.get("address") or "").strip()
    m = re.match(r"\s*(\d+[A-Za-z-]*)\s+([A-Za-z][A-Za-z .']{2,})", addr)
    if m:
        street = m.group(2).split(",")[0].strip().split()
        if street:
            out.append(re.compile(rf"\b{re.escape(m.group(1))}\s+{re.escape(street[0])}", re.I))
    for b, l in re.findall(r"(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)", site.get("blocks_lots") or ""):
        out.append(re.compile(rf"block\s+{re.escape(b)}\b[^.]{{0,40}}?lots?\s+(?:[\d.,\s&and]*?\b)?{re.escape(l)}\b(?!\.\d)", re.I))
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z'&]{3,}", site.get("site_name") or "") if w.lower() not in STOP]
    if words:
        # The two most distinctive words of the name, together.
        if len(words) >= 2:
            out.append(re.compile(rf"\b{re.escape(words[0])}\W+(?:\w+\W+)?{re.escape(words[1])}", re.I))
        elif len(words[0]) >= 5:
            out.append(re.compile(rf"\b{re.escape(words[0])}\b", re.I))
    return out


def candidates(text: str, site: dict, aff: int | None) -> list[tuple[int, str, str]]:
    found = []
    for a in anchors(site):
        for m in a.finditer(text):
            lo, hi = max(0, m.start() - 350), min(len(text), m.end() + 450)
            win = text[lo:hi]
            for pat, kind in PATTERNS:
                for pm in pat.finditer(win):
                    g = [num(x) for x in pm.groups() if x]
                    if kind == "aff_of_total":
                        a_, t = g[0], g[1]
                        if aff and a_ != aff:
                            continue
                    elif kind == "total_incl_aff":
                        t, a_ = g[0], g[1]
                        if aff and a_ != aff:
                            continue
                    else:
                        t = g[0]
                    if t < 2 or t > 3000:
                        continue
                    after = win[pm.end(): pm.end() + 25].lower()
                    before = win[max(0, pm.start() - 70): pm.start()].lower()
                    if re.search(r"per\s+(gross\s+|net\s+)?acre|/\s*ac|du/a|bedroom", after) or \
                            re.search(r"=|obligation|round(ed)?\s+up|rdp|realistic|minimum\s+#|bonus|credits?\b", before + pm.group(0).lower()):
                        continue
                    # The site's own affordable count has to sit beside the total.
                    near = win[max(0, pm.start() - 220): pm.end() + 220]
                    if aff and kind not in ("aff_of_total", "total_incl_aff") and not re.search(rf"(?<![\d.,]){aff}(?![\d,])", near):
                        continue
                    if aff:
                        if t <= aff or not (0.05 <= aff / t <= 0.6):
                            continue
                    snippet = re.sub(r"\s+", " ", win[max(0, pm.start() - 140): pm.end() + 80]).strip()
                    found.append((t, kind, snippet))
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--texts", required=True)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    tdir = Path(a.texts)

    docs = defaultdict(list)
    with open(tdir / "index.csv", newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            p = tdir / r["text_path"]
            if p.exists():
                docs[(r["county"].strip().lower(), r["municipality"].strip().lower())].append((r, p))
    cache: dict[Path, str] = {}

    def town_docs(county, town):
        key = (county.lower(), town.lower())
        if key in docs:
            return docs[key]
        # Court names differ slightly ("Wall Twp" vs "Wall Township").
        core = re.sub(r"\b(township|twp|borough|boro|city|town|village)\b", "", town.lower()).strip()
        for (c, t), v in docs.items():
            if c == county.lower() and re.sub(r"\b(township|twp|borough|boro|city|town|village)\b", "", t).strip() == core:
                return v
        return []

    with open(SITES, newline="", encoding="utf-8") as fh:
        rd = csv.DictReader(fh)
        fields, rows = rd.fieldnames, list(rd)

    prior = {}
    if OUT.exists():
        with open(OUT, newline="", encoding="utf-8") as fh:
            prior = {r["site_id"]: r for r in csv.DictReader(fh)}
    by_id = {r["site_id"]: r for r in rows}

    filled = 0
    if a.apply:
        for sid, r in prior.items():
            row = by_id.get(sid)
            if r.get("approved") != "yes" or not row or (row.get("total_units") or "").strip():
                continue
            row["total_units"] = r["total_units"]
            if not (row.get("affordable_units") or "").strip() and r.get("affordable_in_quote"):
                row["affordable_units"] = r["affordable_in_quote"]
            note = f"Total units ({r['total_units']}) from the court-filed {r['document']}: \"{r['quote'][-160:].strip()}\""
            row["notes"] = (row["notes"].rstrip(" .") + ". " + note) if (row.get("notes") or "").strip() else note
            r["applied"] = "yes"
            filled += 1

    results = []
    for row in rows:
        if (row.get("total_units") or "").strip():
            if row["site_id"] in prior and prior[row["site_id"]].get("applied") == "yes":
                results.append(prior[row["site_id"]])
            continue
        aff = to_int(row.get("affordable_units"))
        mech = row.get("mechanism") or ""
        if aff and re.search(r"100% affordable|Supportive|Municipally sponsored|Existing / credit|Group home|Accessory", mech):
            continue  # every unit is affordable; the map uses the affordable count
        cands = []
        for r, p in town_docs(row["county"], row["municipality"]):
            if p not in cache:
                cache[p] = p.read_text(encoding="utf-8", errors="ignore")
            for t, kind, snip in candidates(cache[p], row, aff):
                cands.append((t, kind, snip, r["role"], r["file_name"]))
        if not cands:
            continue
        votes = Counter(c[0] for c in cands)
        rank = {"aff_of_total": 3, "total_incl_aff": 3, "total": 2, "n_unit_dev": 1, "max": 1}
        best = max(votes, key=lambda t: (votes[t] + max(rank[c[1]] for c in cands if c[0] == t), t))
        ev = next(c for c in sorted(cands, key=lambda c: -rank[c[1]]) if c[0] == best)
        m = re.search(r"(?:including|of which|with|set[- ]aside of)\s+(?:\w+\s+\()?(\d{1,3})\)?\s+(?:units\s+)?(?:will be\s+|are\s+)?(?:\w+\s+){0,3}affordab|(\d{1,3})\s+(?:units\s+)?(?:will be\s+)?(?:\w+\s+){0,2}affordable", ev[2], re.I)
        old = prior.get(row["site_id"], {})
        results.append({"site_id": row["site_id"], "county": row["county"], "municipality": row["municipality"],
                        "site_name": row["site_name"], "affordable_units": aff or "", "total_units": best,
                        "affordable_in_quote": (m.group(1) or m.group(2)) if m and not aff else "",
                        "kind": ev[1], "votes": votes[best],
                        "other_counts": " ".join(f"{t}x{v}" for t, v in votes.most_common(4) if t != best),
                        "approved": old.get("approved", "") if str(old.get("total_units")) == str(best) else "",
                        "applied": "", "document": f"{ev[3].split('-')[0]} ({ev[4]})", "quote": ev[2][:400]})

    with open(OUT, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(results[0].keys()) if results else ["site_id"])
        w.writeheader()
        w.writerows(results)
    if a.apply:
        with open(SITES, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)
    print(f"{len(results)} suggestions in {OUT.name}; {filled} approved totals written to sites.csv")


if __name__ == "__main__":
    main()
