"""Download each town's operative plan (and base plan and compliance order) from NJ Courts
and save the text, so the site extractor can read plans without paging PDFs.

Input:  data/court_status.csv (from crawl_courts.py)
Output: <out>/texts/<county>/<mun_code>-<town>/<file>.txt and <out>/index.csv, where <out> is a
        checkout of the `court-texts` branch. Scanned PDFs are OCR'd (ocrmypdf) while time allows.

Runs in GitHub Actions (court-filings.yml). Needs poppler-utils, ocrmypdf.
usage: python pipeline/fetch_court_texts.py --out DIR [--minutes 45] [--ocr-max 40]
"""
from __future__ import annotations

import argparse
import csv
import re
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATUS = ROOT / "data" / "court_status.csv"
LOG = ROOT / "data" / "extraction_log.csv"
INDEX_FIELDS = ["mun_code", "county", "municipality", "role", "posted", "file_name", "url", "text_path",
                "pages", "chars", "method", "fetched"]
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36 nj-round4-map"
def docs_for(t: dict) -> list[tuple[str, str, str]]:
    """(role, url, posted) for every file the extractor needs: each part of the operative plan,
    each part of the base plan, the compliance order, and every implementing ordinance."""
    out = []
    parts = [u for u in (t.get("plan_part_urls") or t.get("plan_url") or "").split(" | ") if u]
    for i, u in enumerate(parts, 1):
        out.append(("plan" if i == 1 else f"plan-{i}", u, t.get("plan_posted", "")))
    bparts = [u for u in (t.get("base_part_urls") or t.get("base_plan_url") or "").split(" | ") if u]
    for i, u in enumerate(bparts, 1):
        out.append(("base" if i == 1 else f"base-{i}", u, t.get("base_plan_posted", "")))
    if t.get("compliance_url"):
        out.append(("compliance", t["compliance_url"], t.get("compliance_posted", "")))
    for i, u in enumerate([u for u in (t.get("ordinance_urls") or "").split(" | ") if u], 1):
        out.append((f"ordinance-{i}", u, ""))
    return out


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def run(cmd: list[str], timeout: int) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def pages_of(pdf: Path) -> int:
    try:
        m = re.search(r"Pages:\s+(\d+)", run(["pdfinfo", str(pdf)], 60).stdout)
        return int(m.group(1)) if m else 0
    except Exception:
        return 0


def to_text(pdf: Path) -> str:
    try:
        return run(["pdftotext", "-layout", str(pdf), "-"], 300).stdout
    except Exception:
        return ""


# NJ Courts e-filing adds a text stamp to every page ("CPM-L-000034-25 03/09/2026 8:54:17 AM Pg 3 of 49
# Trans ID: LCV2026564474"), so a scanned PDF still has a little text. Ignore those stamps (and their
# garbled overlaps) when deciding whether a file is really readable.
_STAMP = re.compile(r"[A-Z]{3}-L-\d{4,6}-\d{2}|Trans\s*ID|LCV\d{6,}|\bPg\s*\d|\bof\s*Pg|\d{1,2}:\d{2}:\d{2}|"
                    r"\b\d{2}/\d{2}/\d{4}\b|\bPM\d|\bAM\d|^(?:\W|\d|Trans|ID|of|Pg|PM|AM)*$", re.I)


def real_chars(text: str) -> int:
    """Letters and digits on lines that are not e-filing stamps."""
    n = 0
    for line in text.splitlines():
        if _STAMP.search(line):
            continue
        n += sum(ch.isalnum() for ch in line)
    return n


def readable(text: str, pages: int) -> bool:
    """True when a text has real content: at least ~100 non-stamp characters a page (min 400)."""
    return real_chars(text) >= max(400, 100 * max(pages, 1))


POSTED: dict[str, str] = {}


def main():
    filings = ROOT / "data" / "court_filings.csv"
    if filings.exists():
        POSTED.update({r["url"]: r["posted"] for r in csv.DictReader(open(filings, newline="", encoding="utf-8"))})
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--minutes", type=float, default=45)
    ap.add_argument("--ocr-max", type=int, default=40)
    a = ap.parse_args()
    out = Path(a.out)
    idx_path = out / "index.csv"
    index = {}
    if idx_path.exists():
        for r in csv.DictReader(open(idx_path, newline="", encoding="utf-8")):
            index[(r["mun_code"], r["role"])] = r
    extracted = set()
    if LOG.exists():
        # towns already extracted go last, unless the extractor is waiting on OCR or a partial plan
        extracted = {(r["county"], r["municipality"]) for r in csv.DictReader(open(LOG, newline="", encoding="utf-8"))
                     if r.get("status") not in ("needs OCR", "partial")}

    todo = []
    for t in csv.DictReader(open(STATUS, newline="", encoding="utf-8")):
        for role, url, posted in docs_for(t):
            old = index.get((t["mun_code"], role))
            needs_ocr = old and old["method"] == "needs_ocr"
            if old and old["method"] in ("text", "ocr") and not needs_ocr:
                # earlier runs called stamp-only scans "text"/"ocr"; re-check the saved text
                saved = out / old["text_path"]
                if saved.exists() and not readable(saved.read_text(encoding="utf-8", errors="ignore"),
                                                   int(old.get("pages") or 0)):
                    needs_ocr = True
            if old and old["url"] == url and not needs_ocr and old["method"] != "error":
                continue
            # towns not yet on the map first, then plans before compliance orders
            todo.append(((t["county"], t["municipality"]) in extracted, role.startswith("ordinance"), bool(needs_ocr),
                         t, role, url, posted))
    todo.sort(key=lambda x: x[:3])
    print(f"{len(todo)} documents to fetch")

    deadline = time.time() + a.minutes * 60
    ocr_left = a.ocr_max
    done = 0
    for *_, t, role, url, posted in todo:
        if not posted:  # ordinances: posted date from the filings index
            posted = POSTED.get(url, "")
        if time.time() > deadline:
            break
        fname = url.split("?")[0].rsplit("/", 1)[-1]
        rel = Path("texts") / slug(t["county"]) / f'{t["mun_code"]}-{slug(t["municipality"])}' / f"{role}-{Path(fname).stem}.txt"
        row = {"mun_code": t["mun_code"], "county": t["county"], "municipality": t["municipality"], "role": role,
               "posted": posted, "file_name": fname, "url": url, "text_path": rel.as_posix(),
               "fetched": time.strftime("%Y-%m-%d")}
        with tempfile.TemporaryDirectory() as td:
            pdf = Path(td) / "doc.pdf"
            try:
                req = urllib.request.Request(url, headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=300) as r:
                    pdf.write_bytes(r.read())
            except Exception as e:
                row.update(method="error", pages=0, chars=0)
                index[(t["mun_code"], role)] = row
                print("error", fname, e)
                continue
            pages = pages_of(pdf)
            text = to_text(pdf)
            method = "text"
            if not readable(text, pages):  # scanned / image PDF (maybe with e-filing stamps only)
                if ocr_left > 0 and time.time() + 60 < deadline:
                    ocr_left -= 1
                    ocrd = Path(td) / "ocr.pdf"
                    try:
                        # --force-ocr: the court's stamp text would make --skip-text skip every page
                        run(["ocrmypdf", "--force-ocr", "--jobs", "4", "-l", "eng", "--output-type", "pdf",
                             "--optimize", "0", str(pdf), str(ocrd)], int(max(120, deadline - time.time())))
                        text = to_text(ocrd) if ocrd.exists() else text
                        method = "ocr" if readable(text, pages) else "needs_ocr"
                    except Exception as e:
                        print("ocr failed", fname, e)
                        method = "needs_ocr"
                else:
                    method = "needs_ocr"
            dest = out / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(text, encoding="utf-8")
            row.update(method=method, pages=pages, chars=len(text))
            index[(t["mun_code"], role)] = row
            done += 1
            print(f"{method:9} {pages:4}p {len(text):8}c  {t['municipality']} / {role} / {fname}")
    rows = sorted(index.values(), key=lambda r: (r["county"], r["municipality"], r["role"]))
    with open(idx_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=INDEX_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    left = len(todo) - done
    print(f"fetched {done}; {left} left for the next run")


if __name__ == "__main__":
    main()
