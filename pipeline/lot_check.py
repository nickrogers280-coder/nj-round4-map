"""Make sure every block/lot a plan mentions is accounted for (the Montville rule).

A plan can discuss parcels that are not compliance mechanisms (e.g. Montville's 201 Changebridge
Road, Block 131.2 Lot 13, assigned a Fourth Round RDP). Every block/lot the documents mention must
end up either as a site in data/sites.csv or as a row in data/lot_review.csv saying why it is not
mapped (e.g. "constrained, no RDP assigned", "outside the municipality", "Third Round VLA table only").

Used by the extractors before every commit:
    python pipeline/lot_check.py --town "Montville" --county Morris FILE.txt [FILE.txt ...]
Exit code 1 and a list of unaccounted lots (with a snippet of context) if any remain.
Also used by audit_extractions.py on the court texts.
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from geocode_sites import norm_num, parse_blocks_lots  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
REVIEW_CSV = ROOT / "data" / "lot_review.csv"
REVIEW_FIELDS = ["county", "municipality", "block", "lot", "decision", "reason", "source"]

NUM = r"\d+(?:\.\d+)?[A-Z]?"
# "Block 131.2 Lot 13", "Block 59, Lots 13, 15, 17 and 19", "Block 131.2 Lots 6 & 7", "Blk. 40 Lot 48"
PAIR = re.compile(rf"\b(?:Block|Blk\.?|BLOCK)\s+({NUM})\s*,?\s*(?:Lots?|LOTS?|Lot\(s\)|L\.)\s+((?:{NUM}(?:\s*(?:,|&|and|-|–|to|through)\s*)?)+)")


def mentions(text: str) -> dict[tuple[str, str], str]:
    """{(block, lot): context snippet} for every explicit block/lot pair in the text."""
    out: dict[tuple[str, str], str] = {}
    for m in PAIR.finditer(text):
        block = norm_num(m.group(1))
        lots = re.findall(NUM, m.group(2))
        ctx = re.sub(r"\s+", " ", text[max(0, m.start() - 160): m.end() + 120]).strip()
        for lot in lots:
            key = (block, norm_num(lot))
            out.setdefault(key, ctx)
    return out


def accounted(county: str, town: str) -> set[tuple[str, str]]:
    keys: set[tuple[str, str]] = set()
    for r in csv.DictReader(open(ROOT / "data" / "sites.csv", newline="", encoding="utf-8")):
        if r["municipality"] == town and r["county"] == county:
            try:
                keys |= {(norm_num(b), norm_num(l)) for b, l, _ in parse_blocks_lots(r.get("blocks_lots") or "")}
            except ValueError:
                pass
    if REVIEW_CSV.exists():
        for r in csv.DictReader(open(REVIEW_CSV, newline="", encoding="utf-8")):
            if r["municipality"] == town and r["county"] == county:
                keys.add((norm_num(r["block"]), norm_num(r["lot"])))
    return keys


def unaccounted(county: str, town: str, texts: list[str]) -> dict[tuple[str, str], str]:
    found: dict[tuple[str, str], str] = {}
    for t in texts:
        for k, v in mentions(t).items():
            found.setdefault(k, v)
    done = accounted(county, town)
    return {k: v for k, v in found.items() if k not in done}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--town", required=True)
    ap.add_argument("--county", required=True)
    ap.add_argument("files", nargs="+")
    a = ap.parse_args()
    texts = [Path(f).read_text(errors="replace") for f in a.files]
    miss = unaccounted(a.county, a.town, texts)
    total = len({k for t in texts for k in mentions(t)})
    if not miss:
        print(f"OK: all {total} block/lots mentioned are on the map or in data/lot_review.csv")
        return
    print(f"{len(miss)} of {total} block/lots mentioned are not accounted for. For each, add it to a site in "
          f"data/sites.csv or add a row to data/lot_review.csv ({','.join(REVIEW_FIELDS)}):")
    for (b, l), ctx in sorted(miss.items(), key=lambda kv: (float(re.sub('[^0-9.]', '', kv[0][0]) or 0), kv[0][1])):
        print(f"  Block {b} Lot {l}: …{ctx}…")
    sys.exit(1)


if __name__ == "__main__":
    main()
