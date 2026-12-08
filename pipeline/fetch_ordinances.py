"""Find the zoning ordinances behind each site (the layer under the plan).

A plan says "rezone Block 34 Lot 8"; the ordinance that does it (e.g. Aberdeen Ord. 4-2026,
Inclusionary Development District B) has the real standards: uses, density, tract size,
height, coverage, setbacks, set-aside. This script finds those ordinances and ties them to
sites.

Sources:
  1. ecode360 (General Code), which hosts most NJ towns' codes. Every adopted ordinance is
     posted on the town's "New Laws" page (https://ecode360.com/<code>/laws) as a PDF with
     its number, adoption date, subject and the chapters it changes.
  2. data/ordinances_web.csv: ordinances found on township websites, agendas or newspapers
     (added by the extractor agent for towns not on ecode360, or not posted there yet).

For each zoning/housing ordinance adopted since 2024-06 it downloads the PDF, extracts the
text (OCR for scans), and links it to the town's sites whose block/lot, address, zone code
or name it mentions, with the page that mentions the site most.

Usage (GitHub Actions; ecode360 is not reachable from the sandbox):
  python pipeline/fetch_ordinances.py --texts ct --minutes 40
Writes data/ecode_codes.csv, data/ordinances.csv and <texts>/ordinances/...
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
from mine_totals import anchors  # noqa: E402

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
LIBRARY = "https://www.generalcode.com/source-library/"
SINCE = "2024-06-01"
CODES_CSV = ROOT / "data" / "ecode_codes.csv"
ORD_CSV = ROOT / "data" / "ordinances.csv"
WEB_CSV = ROOT / "data" / "ordinances_web.csv"
FIELDS = ["county", "municipality", "mun_code", "source", "doc_id", "number", "title", "subject", "adopted",
          "chapters", "url", "zoning", "site_ids", "site_pages", "text_path", "pages", "chars", "method", "fetched"]
WEB_FIELDS = ["county", "municipality", "number", "title", "adopted", "status", "url", "site_ids", "found_on", "notes"]

ZONING = re.compile(r"zon(e|ing)|land (use|development)|development regulation|affordable|inclusionary|overlay|"
                    r"redevelop|fair share|housing|residential|mixed[- ]use|multi-?family|apartment|density|"
                    r"rehabilitation area|planned (unit|development)|\bAHO\b|set[- ]aside", re.I)


def get(url: str, binary=False, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
                return data if binary else data.decode("utf-8", errors="ignore")
        except Exception as exc:  # noqa: BLE001
            if i == tries - 1:
                print(f"  fetch failed {url}: {exc}", file=sys.stderr)
                return None
            time.sleep(3 * (i + 1))


def read(p: Path) -> list[dict]:
    if not p.exists():
        return []
    with open(p, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def write(p: Path, fields, rows):
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def core(name: str) -> str:
    n = name.lower().replace("&", "and")
    n = re.sub(r"\b(township|twp|borough|boro|city|town|village|of|the)\b", " ", n)
    n = re.sub(r"[^a-z0-9]+", " ", n)
    return " ".join(n.split())


def kind(name: str) -> str:
    m = re.search(r"\b(township|twp|borough|boro|city|town|village)\b", name.lower())
    return {"twp": "township", "boro": "borough"}.get(m.group(1), m.group(1)) if m else ""


def ecode_codes(munis: list[dict]) -> list[dict]:
    """Map our municipalities to ecode360 codes from General Code's library page."""
    h = get(LIBRARY)
    if not h:
        return read(CODES_CSV)
    i = h.find('class="state NJ"')
    j = h.find('class="state ', i + 20)
    sec = h[i: j if j > 0 else None]
    lib = [(c, html.unescape(n).strip(), cty) for c, n, cty in re.findall(
        r'href="https://ecode360\.com/([A-Z]{2}\d{4})"[^>]*>\s*([^<]+?)\s*</a>.*?codeCounty">\(([^)]*?) County\)', sec, re.S)]
    out = []
    for m in munis:
        cands = [x for x in lib if x[2].lower() == m["county"].lower() and core(x[1]) == core(m["municipality"])]
        if len(cands) > 1:  # e.g. Washington Township vs Washington Borough in one county
            k = kind(m["municipality"]) or "township"
            cands = [x for x in cands if kind(x[1]) == k] or cands[:1]
        if cands:
            out.append({"county": m["county"], "municipality": m["municipality"], "mun_code": m["mun_code"],
                        "ecode": cands[0][0], "ecode_name": cands[0][1]})
    print(f"ecode360: {len(lib)} NJ codes in the library; {len(out)} of {len(munis)} towns matched")
    return out


def laws(code: str) -> list[dict]:
    h = get(f"https://ecode360.com/{code}/laws")
    if not h:
        return []
    rows = []
    for m in re.finditer(r'<tr[^>]*data-document-id="(LF\d+)"(.*?)>', h, re.S):
        attrs = dict(re.findall(r'data-([a-z-]+)="([^"]*)"', m.group(2)))
        try:
            chapters = "; ".join(d.get("chapter", {}).get("name") or d.get("name", "")
                                 for d in json.loads(html.unescape(attrs.get("dispositions", "[]") or "[]")))
        except ValueError:
            chapters = ""
        rows.append({"doc_id": m.group(1), "number": html.unescape(attrs.get("title", "")),
                     "title": html.unescape(attrs.get("description", "")), "subject": html.unescape(attrs.get("subject", "")),
                     "adopted": attrs.get("adopted", ""), "chapters": chapters,
                     "type": attrs.get("legislation-type", ""),
                     "url": f"https://ecode360.com/{code}/laws/{m.group(1)}.pdf"})
    return rows


def pdf_text(pdf: Path, ocr_ok: bool) -> tuple[str, str]:
    txt = pdf.with_suffix(".txt")
    subprocess.run(["pdftotext", "-layout", str(pdf), str(txt)], capture_output=True)
    t = txt.read_text(encoding="utf-8", errors="ignore") if txt.exists() else ""
    if len(t.strip()) < 400 and ocr_ok:
        o = pdf.with_name(pdf.stem + ".ocr.pdf")
        r = subprocess.run(["ocrmypdf", "-q", "--force-ocr", str(pdf), str(o)], capture_output=True)
        if r.returncode == 0:
            subprocess.run(["pdftotext", "-layout", str(o), str(txt)], capture_output=True)
            o.unlink(missing_ok=True)
            return txt.read_text(encoding="utf-8", errors="ignore"), "ocr"
    return t, "text"


def site_patterns(sites: list[dict], zones: dict) -> dict[str, list[re.Pattern]]:
    out = {}
    for s in sites:
        pats = anchors(s)
        z = zones.get(s.get("zone_id") or "", {})
        zc = " ".join([z.get("zone_code", ""), s.get("zoning", "")])
        for code in re.findall(r"\b[A-Z]{1,5}-?\d{1,3}[A-Z]?\b", zc):
            pats.append(re.compile(rf"\b{re.escape(code)}\b(?!\s*(?:acres?|units?|%))"))
        zn = re.sub(r"\(.*?\)", "", z.get("zone_name") or "").strip()
        if len(zn) >= 12 and re.search(r"district|zone|overlay|redevelopment", zn, re.I):
            pats.append(re.compile(re.escape(zn).replace(r"\ ", r"\s+"), re.I))
        out[s["site_id"]] = pats
    return out


def link_sites(text: str, pats: dict[str, list[re.Pattern]]) -> tuple[list[str], list[str]]:
    pages = text.split("\f")
    ids, where = [], []
    for sid, ps in pats.items():
        best, bn = 0, 0
        for pn, page in enumerate(pages, 1):
            n = sum(len(p.findall(page)) for p in ps)
            if n > bn:
                best, bn = pn, n
        if bn:
            ids.append(sid)
            where.append(f"{sid}:{best}")
    return ids, where


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--texts", required=True, help="court-texts checkout; ordinance PDFs/texts go under ordinances/")
    ap.add_argument("--minutes", type=float, default=40)
    ap.add_argument("--ocr-max", type=int, default=10)
    ap.add_argument("--relink", action="store_true", help="re-match every saved text to sites (after sites.csv changes)")
    a = ap.parse_args()
    t0 = time.time()
    tdir = Path(a.texts)

    munis = read(ROOT / "data" / "municipalities.csv")
    sites = read(ROOT / "data" / "sites.csv")
    zones = {z["zone_id"]: z for z in read(ROOT / "data" / "zones.csv")}
    by_town: dict[tuple, list[dict]] = {}
    for s in sites:
        by_town.setdefault((s["county"], s["municipality"]), []).append(s)

    codes = ecode_codes(munis)
    if codes:
        write(CODES_CSV, ["county", "municipality", "mun_code", "ecode", "ecode_name"], codes)
    have = {(r["source"], r["doc_id"]): r for r in read(ORD_CSV)}
    out = dict(have)
    ocr_left = a.ocr_max

    def save(meta: dict, town: dict, source: str):
        nonlocal ocr_left
        key = (source, meta["doc_id"])
        old = out.get(key)
        pats = site_patterns(by_town.get((town["county"], town["municipality"]), []), zones)
        if old and old.get("text_path") and (tdir / old["text_path"]).exists():
            if a.relink:
                ids, where = link_sites((tdir / old["text_path"]).read_text(encoding="utf-8", errors="ignore"), pats)
                old.update(site_ids=" | ".join(ids), site_pages=" | ".join(where))
            return
        slug = re.sub(r"[^a-z0-9]+", "-", town["municipality"].lower()).strip("-")
        d = tdir / "ordinances" / town["county"].lower() / f"{town['mun_code']}-{slug}"
        d.mkdir(parents=True, exist_ok=True)
        stem = re.sub(r"[^A-Za-z0-9._-]+", "_", meta["doc_id"])[:80]
        txt = d / f"{stem}.txt"
        if txt.exists():  # text saved by an earlier run whose index did not get committed
            text = txt.read_text(encoding="utf-8", errors="ignore")
            ids, where = link_sites(text, pats)
            out[key] = {**meta, "county": town["county"], "municipality": town["municipality"], "mun_code": town["mun_code"],
                        "source": source, "zoning": "yes", "site_ids": " | ".join(ids), "site_pages": " | ".join(where),
                        "text_path": str(txt.relative_to(tdir)), "pages": text.count("\f") + 1, "chars": len(text),
                        "method": "cached", "fetched": time.strftime("%Y-%m-%d")}
            return
        data = get(meta["url"], binary=True)
        if not data or not data[:5] == b"%PDF-":
            print(f"  not a PDF: {meta['url']}", file=sys.stderr)
            return
        pdf = d / f"{stem}.pdf"
        pdf.write_bytes(data)
        text, method = pdf_text(pdf, ocr_left > 0)
        if method == "ocr":
            ocr_left -= 1
        pdf.unlink()  # keep the text only; the link points to the source
        txt.write_text(text, encoding="utf-8")
        ids, where = link_sites(text, pats)
        out[key] = {**meta, "county": town["county"], "municipality": town["municipality"], "mun_code": town["mun_code"],
                    "source": source, "zoning": "yes", "site_ids": " | ".join(ids), "site_pages": " | ".join(where),
                    "text_path": str(txt.relative_to(tdir)), "pages": text.count("\f") + 1, "chars": len(text),
                    "method": method, "fetched": time.strftime("%Y-%m-%d")}
        print(f"  {town['municipality']}: {meta.get('number') or meta['doc_id']} -> {len(ids)} site(s)")

    # Towns with sites first, then the rest; each pass picks up where the cache left off.
    codes.sort(key=lambda c: ((c["county"], c["municipality"]) not in by_town, c["county"], c["municipality"]))
    for c in codes:
        if time.time() - t0 > a.minutes * 60:
            print("time budget reached")
            break
        for law in laws(c["ecode"]):
            if law["adopted"] and law["adopted"] < SINCE:
                continue
            if not ZONING.search(" ".join([law["number"], law["title"], law["subject"], law["chapters"]])):
                continue
            save(law, c, "ecode360")
            if time.time() - t0 > a.minutes * 60:
                break
        time.sleep(1)

    mun_by = {(m["county"], m["municipality"]): m for m in munis}
    for w in read(WEB_CSV):  # ordinances found on township websites by the agent
        town = mun_by.get((w["county"], w["municipality"]))
        if town and w.get("url"):
            doc_id = "web-" + re.sub(r"[^A-Za-z0-9]+", "-", w["url"].split("?")[0].rsplit("/", 1)[-1])[:70]
            save({"doc_id": doc_id, "number": w.get("number", ""), "title": w.get("title", ""), "subject": w.get("status", ""),
                  "adopted": w.get("adopted", ""), "chapters": "", "url": w["url"]}, town, "web")
            r = out.get(("web", doc_id))
            if r and w.get("site_ids"):  # the agent's own links always count
                ids = [x for x in r["site_ids"].split(" | ") if x]
                for sid in [x.strip() for x in w["site_ids"].split("|") if x.strip()]:
                    if sid not in ids:
                        ids.append(sid)
                r["site_ids"] = " | ".join(ids)

    rows = sorted(out.values(), key=lambda r: (r["county"], r["municipality"], r.get("adopted", "")))
    write(ORD_CSV, FIELDS, rows)
    linked = sum(1 for r in rows if r.get("site_ids"))
    print(f"{len(rows)} zoning/housing ordinances on file; {linked} tied to sites; {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
