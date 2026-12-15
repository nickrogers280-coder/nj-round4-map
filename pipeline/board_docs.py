"""Read every council / planning board / zoning board agenda and minutes a town posts, and tie them to
its sites. Step two of the board-activity pipeline (the Jersey City tracker approach, statewide).

For towns on CivicPlus AgendaCenter (data/town_portals.csv, platform "civicplus"), it lists every
meeting since 2024 for the boards that matter, downloads each agenda and minutes PDF it has not read
before, and searches the text for each of the town's sites (address, block/lot, distinctive name
words, zone code). A hit becomes a row in data/site_activity.csv with a link straight to the page.
Housing items that name no site (fair share plan, overlay ordinance, affordable housing) become
town-wide rows.

Budgets keep each run inside the Actions limit: --towns per run (oldest-checked first) and
--docs per town. data/board_seen.json remembers every document read, so a run only reads what is new.

    python pipeline/board_docs.py --towns 40 --docs 60
    python pipeline/board_docs.py --town "Wall" --county Monmouth      # one town, for testing
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mine_totals import anchors  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PORTALS = ROOT / "data" / "town_portals.csv"
SITES = ROOT / "data" / "sites.csv"
ACT = ROOT / "data" / "site_activity.csv"
SEEN = ROOT / "data" / "board_seen.json"
TOWN_WORDS: set[str] = set()
ACT_FIELDS = ["site_id", "county", "municipality", "date", "body", "kind", "title", "url", "applicant", "status",
              "found_on", "notes"]
UA = {"User-Agent": "Mozilla/5.0 (nj-round4-map board tracker; +https://github.com/nickrogers280-coder/nj-round4-map)"}
SINCE = "01/01/2024"

BOARDS = re.compile(r"council|committee|commission|planning|zoning|adjustment|land use|redevelop|housing|"
                    r"mayor|governing|board of (?:health)?", re.I)
SKIP_BOARDS = re.compile(r"board of health|library|recreation|shade tree|environmental|historic|school|"
                         r"senior|youth|green team|beautification|tax appeal|rent", re.I)
HOUSING = re.compile(r"housing element|fair share|affordable housing|mount laurel|inclusionary|"
                     r"overlay zone|fourth round|4th round|builder'?s remedy|redevelopment plan", re.I)


def get(url: str, timeout=40, binary=False):
    req = urllib.request.Request(url, headers=UA)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = r.read(25_000_000)
                return data if binary else data.decode("utf-8", "replace")
        except Exception:
            time.sleep(2 + 3 * attempt)
    return None


def meetings(portal: str) -> list[dict]:
    """Every agenda / minutes file listed by a CivicPlus AgendaCenter since SINCE."""
    root = re.match(r"https?://[^/]+", portal).group(0)
    q = urllib.parse.urlencode({"term": "", "CIDs": "all", "startDate": SINCE,
                                "endDate": time.strftime("%m/%d/%Y", time.localtime(time.time() + 90 * 86400)),
                                "dateRange": "", "dateSelector": ""})
    html = get(f"{root}/AgendaCenter/Search/?{q}") or ""
    if "ViewFile" not in html:
        html = get(f"{root}/AgendaCenter") or ""
    heads = [(m.start(), re.sub(r"<[^>]+>|\s+", " ", m.group(1)).strip())
             for m in re.finditer(r"<h2[^>]*>(.*?)</h2>", html, re.S | re.I)]
    out, seen = [], set()
    for m in re.finditer(r"href=\"(/AgendaCenter/ViewFile/(Agenda|Minutes)/_?(\d{8})-(\d+)[^\"]*)\"", html, re.I):
        path, kind, mmddyyyy = m.group(1), m.group(2).title(), m.group(3)
        if path in seen:
            continue
        seen.add(path)
        body = ""
        for pos, name in heads:
            if pos < m.start():
                body = name
        tail = html[m.end(): m.end() + 400]
        title = re.sub(r"<[^>]+>|\s+", " ", (re.search(r">([^<]{3,160})<", tail) or [None, ""])[1]).strip()
        date = f"{mmddyyyy[4:]}-{mmddyyyy[:2]}-{mmddyyyy[2:4]}"
        out.append({"url": root + path.split("?")[0], "kind": kind, "date": date, "body": body, "title": title})
    return out


GENERIC = set("""county ocean monmouth bergen morris essex union hudson passaic middlesex somerset mercer burlington
camden gloucester atlantic cape salem cumberland sussex warren hunterdon township borough city town village
associates associate group partners company properties property holdings realty development developers llc inc
road avenue street highway route lane drive boulevard place court parkway pike turnpike way
north south east west upper lower new old main lake spring park hill hills river creek brook mill mills
veterans budget plaza center centre village square commons corner station site sites parcel parcels tract
lot lots block blocks area zone overlay district redevelopment inclusionary affordable housing senior family
apartments apartment homes home house residential estates gardens garden manor court woods meadows farm farms
the and for with prior round third fourth phase mixed use supportive special needs group habitat humanity
homes affordable units unit rental rentals sale market rate age restricted overlay""".split()) | set("""x""".split())


def site_anchors(site: dict, towns: set[str]) -> list[re.Pattern]:
    """Strong anchors only: block/lot, street address, and a site name of 2+ distinctive words.
    (Single words like "Veterans" or "Budget", and place names like "Spring Lake", match too much.)"""
    out = [rx for rx in anchors(site) if rx.pattern.startswith("block")]
    # Street address: the number and the first two street words ("1 Oak Ridge", "1550 Bergen Blvd").
    m = re.match(r"\s*(\d+[A-Za-z-]*)\s+([A-Za-z][A-Za-z.']+)(?:\s+([A-Za-z][A-Za-z.']+))?", site.get("address") or "")
    if m:
        num, w1, w2 = m.group(1), m.group(2), m.group(3)
        if w2 and w2.lower().rstrip(".") not in ("and", "&"):
            out.append(re.compile(rf"\b{re.escape(num)}\s+{re.escape(w1)}\s+{re.escape(w2[:1])}", re.I))
        elif len(w1) >= 5 and len(num) >= 2:
            out.append(re.compile(rf"\b{re.escape(num)}\s+{re.escape(w1)}\b", re.I))
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z'&]{2,}", site.get("site_name") or "")
             if w.lower() not in GENERIC and w.lower() not in towns]
    if len(words) >= 2:
        out.append(re.compile(rf"\b{re.escape(words[0])}\W+(?:\w+\W+)?{re.escape(words[1])}\b", re.I))
    return out


def pdf_pages(data: bytes) -> list[str]:
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(data)
        f.flush()
        try:
            txt = subprocess.run(["pdftotext", "-layout", f.name, "-"], capture_output=True, timeout=120).stdout
        except Exception:
            return []
    return txt.decode("utf-8", "replace").split("\f")


def classify(kind: str, ctx: str) -> str:
    c = ctx.lower()
    if re.search(r"ordinance", c) and re.search(r"introduc|first reading", c):
        return "Ordinance introduced"
    if re.search(r"resolution", c) and re.search(r"approv|grant", c):
        return "Approval"
    if re.search(r"site plan|subdivision|variance|application|applicant", c):
        return "Application" if kind == "Agenda" else "Hearing"
    if re.search(r"redevelop", c):
        return "Redevelopment"
    return kind


def applicant_of(ctx: str) -> str:
    m = re.search(r"(?:applicant|developer|redeveloper)\s*[:\-]?\s*([A-Z][\w&.,' -]{3,60}?(?:LLC|L\.L\.C\.|Inc\.?|Corp\.?|LP|Associates|Group|Partners|Company))",
                  ctx)
    return m.group(1).strip() if m else ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--towns", type=int, default=40)
    ap.add_argument("--docs", type=int, default=60)
    ap.add_argument("--town")
    ap.add_argument("--county")
    args = ap.parse_args()

    portals = [r for r in csv.DictReader(open(PORTALS, newline="", encoding="utf-8")) if r["platform"] == "civicplus"]
    if args.town:
        portals = [r for r in portals if r["municipality"] == args.town and (not args.county or r["county"] == args.county)]
    seen = json.loads(SEEN.read_text()) if SEEN.exists() else {"docs": {}, "towns": {}}
    portals.sort(key=lambda r: seen["towns"].get(r["mun_code"], ""))
    sites = defaultdict(list)
    for s in csv.DictReader(open(SITES, newline="", encoding="utf-8")):
        sites[(s["county"], s["municipality"])].append(s)
    act = list(csv.DictReader(open(ACT, newline="", encoding="utf-8"))) if ACT.exists() else []
    global TOWN_WORDS
    TOWN_WORDS = {w.lower() for r in csv.DictReader(open(ROOT / "data" / "municipalities.csv", newline="", encoding="utf-8"))
                  for w in re.findall(r"[A-Za-z]+", r["municipality"])}
    have = {(a["site_id"], a["url"]) for a in act}
    added = 0

    for t in portals[: args.towns]:
        key = (t["county"], t["municipality"])
        towns_sites = [(s, site_anchors(s, TOWN_WORDS)) for s in sites.get(key, [])]
        zone_rx = []
        for s in sites.get(key, []):
            z = (s.get("zone_id") or "").strip()
            if re.match(r"^[A-Z]{1,5}-?\d{0,3}[A-Z]?$", z) and len(z) >= 3:
                zone_rx.append((s, re.compile(rf"\b{re.escape(z)}\b")))
        ms = [m for m in meetings(t["portal_url"]) if BOARDS.search(m["body"] + " " + m["title"])
              and not SKIP_BOARDS.search(m["body"])]
        new = [m for m in ms if m["url"] not in seen["docs"]]
        new.sort(key=lambda m: m["date"], reverse=True)
        n_hits = 0
        for m in new[: args.docs]:
            data = get(m["url"], binary=True)
            hits = []
            if data and data[:4] == b"%PDF":
                for pno, page in enumerate(pdf_pages(data), 1):
                    flat = re.sub(r"\s+", " ", page)
                    for s, rxs in towns_sites + [(s, [rx]) for s, rx in zone_rx]:
                        for rx in rxs:
                            mm = rx.search(flat)
                            if not mm:
                                continue
                            ctx = flat[max(0, mm.start() - 500): mm.end() + 700]
                            hits.append((s["site_id"], pno, ctx, mm.group(0)))
                            break
                    if not any(h[1] == pno for h in hits) and HOUSING.search(flat):
                        hm = HOUSING.search(flat)
                        hits.append(("", pno, flat[max(0, hm.start() - 400): hm.end() + 600], hm.group(0)))
            seen["docs"][m["url"]] = m["date"]
            done = set()
            for sid, pno, ctx, what in hits:
                if (sid, m["url"]) in have or (sid, m["url"]) in done:
                    continue
                done.add((sid, m["url"]))
                act.append({"site_id": sid, "county": t["county"], "municipality": t["municipality"], "date": m["date"],
                            "body": m["body"], "kind": classify(m["kind"], ctx),
                            "title": f'{m["body"]} {m["kind"].lower()}, {m["date"]}' + (f' ({m["title"]})' if m["title"] else ""),
                            "url": f'{m["url"]}#page={pno}', "applicant": applicant_of(ctx), "status": "",
                            "found_on": t["portal_url"],
                            "notes": f'auto: matched "{what[:60]}" on p. {pno}'})
                n_hits += 1
        seen["towns"][t["mun_code"]] = time.strftime("%Y-%m-%d %H:%M")
        added += n_hits
        print(f"{t['municipality']} ({t['county']}): {len(ms)} meetings, read {min(len(new), args.docs)} new, {n_hits} items",
              flush=True)

    with open(ACT, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=ACT_FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(act)
    SEEN.write_text(json.dumps(seen, separators=(",", ":"), sort_keys=True))
    print(f"{added} activity items added")


if __name__ == "__main__":
    main()
