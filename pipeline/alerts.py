"""Town update alerts.

Finds what changed for each town since the last run (new court filings, new zoning ordinances,
sites added to or dropped from the map data), records it in docs/data/updates.json (a public
feed of recent changes) and emails a digest to every account that ticked "Email me when towns are
updated" (Supabase table public.profiles, alerts = true; optional alert_counties filter).

State lives in data/alerts_state.json. The first run only records what exists, so nobody gets an
email listing every filing ever posted.

Environment (GitHub secrets):
  SUPABASE_URL, SUPABASE_SERVICE_KEY   read subscribers (service role key: server side only)
  ALERTS_SMTP_USER, ALERTS_SMTP_PASS   sending account, e.g. a Gmail address + app password
  ALERTS_SMTP_HOST (default smtp.gmail.com), ALERTS_SMTP_PORT (default 465), ALERTS_FROM (optional)
  SITE_URL (default https://nickrogers280-coder.github.io/nj-round4-map)
Missing secrets -> the changes are still recorded and printed; no email goes out.
"""
from __future__ import annotations

import csv
import html
import json
import os
import smtplib
import sys
import time
import urllib.request
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "data" / "alerts_state.json"
FEED = ROOT / "docs" / "data" / "updates.json"
SITE = os.environ.get("SITE_URL", "https://nickrogers280-coder.github.io/nj-round4-map").rstrip("/")
FEED_DAYS = 90


def town_key(county: str, mun: str) -> str:
    return f"{county}|{mun}"


def snapshot() -> dict:
    """Everything an alert can be about, keyed by town."""
    towns: dict[str, dict] = {}
    t = lambda k: towns.setdefault(k, {"filings": {}, "ords": {}, "sites": {}})

    docs = json.loads((ROOT / "docs" / "data" / "site_docs.json").read_text())
    for k, files in docs.get("towns", {}).items():
        for f in files:
            url = f.get("url", "")
            t(k)["filings"][url.split("?")[0]] = {"kind": f.get("kind", ""), "posted": f.get("posted", ""),
                                                  "name": f.get("name", ""), "url": url}
    for r in csv.DictReader(open(ROOT / "data" / "ordinances.csv", newline="", encoding="utf-8")):
        if r.get("zoning", "").lower() not in ("yes", "true", "1"):
            continue
        t(town_key(r["county"], r["municipality"]))["ords"][r.get("doc_id") or r.get("url")] = {
            "number": r.get("number", ""), "title": r.get("title", ""), "adopted": r.get("adopted", ""), "url": r.get("url", "")}
    for r in csv.DictReader(open(ROOT / "data" / "sites.csv", newline="", encoding="utf-8")):
        t(town_key(r["county"], r["municipality"]))["sites"][r["site_id"]] = {
            "name": r.get("site_name", ""), "round": r.get("round", ""), "units": r.get("total_units", "") or "",
            "affordable": r.get("affordable_units", "") or ""}
    return towns


def diff(old: dict, new: dict) -> dict:
    out = {}
    for k, n in new.items():
        o = old.get(k, {"filings": {}, "ords": {}, "sites": {}})
        ch = {
            "filings": [n["filings"][u] for u in n["filings"] if u not in o["filings"]],
            "ords": [n["ords"][i] for i in n["ords"] if i not in o["ords"]],
            "sites_added": [n["sites"][i] for i in n["sites"] if i not in o["sites"]],
            "sites_removed": [o["sites"][i] for i in o["sites"] if i not in n["sites"]],
        }
        if any(ch.values()):
            out[k] = ch
    return out


def subscribers() -> list[dict]:
    url, key = os.environ.get("SUPABASE_URL"), os.environ.get("SUPABASE_SERVICE_KEY")
    if not url or not key:
        print("No Supabase secrets: not reading subscribers.")
        return []
    req = urllib.request.Request(
        f"{url.rstrip('/')}/rest/v1/profiles?alerts=eq.true&select=email,name,alert_counties,unsub_token",
        headers={"apikey": key, "Authorization": f"Bearer {key}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def town_html(k: str, ch: dict) -> str:
    county, mun = k.split("|", 1)
    e = html.escape
    rows = []
    for f in sorted(ch["filings"], key=lambda f: f["posted"], reverse=True):
        rows.append(f'<li>{e(f["kind"])}: <a href="{e(f["url"])}">{e(f["name"] or "filing")}</a> (filed {e(f["posted"])})</li>')
    for o in ch["ords"]:
        rows.append(f'<li>Zoning ordinance {e(o["number"])}: <a href="{e(o["url"])}">{e(o["title"][:120])}</a>'
                    f'{" (adopted " + e(o["adopted"]) + ")" if o["adopted"] else ""}</li>')
    for s in ch["sites_added"]:
        u = f', {s["units"]} units' if s["units"] else ""
        rows.append(f'<li>New site on the map: {e(s["name"])} ({e(s["round"])}{e(u)})</li>')
    for s in ch["sites_removed"]:
        rows.append(f'<li>Site no longer in the data: {e(s["name"])}</li>')
    return f'<h3 style="margin:18px 0 6px;font-size:15px">{e(mun)}, {e(county)} County</h3><ul style="margin:0;padding-left:18px">{"".join(rows)}</ul>'


def town_text(k: str, ch: dict) -> str:
    county, mun = k.split("|", 1)
    lines = [f"{mun}, {county} County"]
    lines += [f"  - {f['kind']}: {f['name']} (filed {f['posted']}) {f['url']}" for f in ch["filings"]]
    lines += [f"  - Zoning ordinance {o['number']}: {o['title'][:120]} {o['url']}" for o in ch["ords"]]
    lines += [f"  - New site: {s['name']} ({s['round']})" for s in ch["sites_added"]]
    lines += [f"  - Site no longer in the data: {s['name']}" for s in ch["sites_removed"]]
    return "\n".join(lines)


def send(changes: dict, subs: list[dict]) -> int:
    # Gmail shows app passwords in groups of four; pasted spaces or a stray newline break the login.
    user = (os.environ.get("ALERTS_SMTP_USER") or "").strip()
    pw = "".join((os.environ.get("ALERTS_SMTP_PASS") or "").split())
    if not user or not pw:
        print("No SMTP secrets: not sending email.")
        return 0
    host = os.environ.get("ALERTS_SMTP_HOST") or "smtp.gmail.com"
    port = int(os.environ.get("ALERTS_SMTP_PORT") or "465")
    sender = os.environ.get("ALERTS_FROM") or f"NJ Fair Share Sites <{user}>"
    sent = 0
    with smtplib.SMTP_SSL(host, port, timeout=60) as smtp:
        try:
            smtp.login(user, pw)
        except (smtplib.SMTPException, OSError) as err:
            print(f"Gmail refused the login for the sending account ({type(err).__name__}: {err}). "
                  f"Check that ALERTS_SMTP_PASS is an app password made on the same account as ALERTS_SMTP_USER "
                  f"({len(pw)} characters received; Gmail app passwords are 16).", file=sys.stderr)
            raise
        for s in subs:
            counties = set(s.get("alert_counties") or [])
            mine = {k: v for k, v in changes.items() if not counties or k.split("|", 1)[0] in counties}
            if not mine:
                continue
            unsub = f"{SITE}/unsubscribe.html?t={s.get('unsub_token', '')}"
            n = len(mine)
            subject = f"{n} NJ town{'s' if n > 1 else ''} updated: " + ", ".join(k.split("|", 1)[1] for k in list(mine)[:3]) + ("…" if n > 3 else "")
            body_html = (f'<div style="font:14px/1.5 Arial,sans-serif;color:#1d2733;max-width:640px">'
                         f'<p>New Round 4 activity since the last update. Open the <a href="{SITE}/">map</a> or the '
                         f'<a href="{SITE}/status.html">town status page</a> for details.</p>'
                         + "".join(town_html(k, v) for k, v in sorted(mine.items()))
                         + f'<p style="margin-top:24px;font-size:12px;color:#6b7785">You get this because you ticked "Email me when towns are updated". '
                           f'<a href="{unsub}">Unsubscribe</a> or change counties from the account menu on the map.</p></div>')
            body_text = ("New Round 4 activity since the last update.\n\n" + "\n\n".join(town_text(k, v) for k, v in sorted(mine.items()))
                         + f"\n\nUnsubscribe: {unsub}\n")
            msg = MIMEMultipart("alternative")
            msg["Subject"], msg["From"], msg["To"] = subject, sender, s["email"]
            msg["List-Unsubscribe"] = f"<{unsub}>"
            msg.attach(MIMEText(body_text, "plain", "utf-8"))
            msg.attach(MIMEText(body_html, "html", "utf-8"))
            try:
                smtp.sendmail(user, [s["email"]], msg.as_string())
                sent += 1
            except smtplib.SMTPException as err:
                print(f"  could not send to {s['email']}: {err}", file=sys.stderr)
            time.sleep(1)
    return sent


def main() -> None:
    new = snapshot()
    if not STATE.exists():
        STATE.write_text(json.dumps(new, separators=(",", ":"), sort_keys=True))
        print(f"First run: recorded {len(new)} towns; no alerts sent.")
        return
    old = json.loads(STATE.read_text())
    changes = diff(old, new)
    print(f"{len(changes)} towns changed.")
    for k, v in sorted(changes.items()):
        print("  " + town_text(k, v).replace("\n", "\n  "))
    if changes:
        today = time.strftime("%Y-%m-%d")
        feed = json.loads(FEED.read_text()) if FEED.exists() else {"updates": []}
        feed["updates"] = [u for u in feed["updates"] if u["date"] >= time.strftime("%Y-%m-%d", time.gmtime(time.time() - FEED_DAYS * 86400))]
        for k, v in changes.items():
            county, mun = k.split("|", 1)
            feed["updates"].append({"date": today, "county": county, "municipality": mun, **v})
        feed["updated"] = today
        FEED.write_text(json.dumps(feed, separators=(",", ":")))
        subs = subscribers()
        print(f"{len(subs)} subscribers; sent {send(changes, subs)} emails.")
    STATE.write_text(json.dumps(new, separators=(",", ":"), sort_keys=True))


if __name__ == "__main__":
    main()
