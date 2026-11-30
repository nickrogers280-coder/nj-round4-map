"""Offline tests for the NJ Courts filings crawler."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
import crawl_courts as c  # noqa: E402

PAGE = (Path(__file__).resolve().parent / "fixtures" / "court_page.html").read_text()


def test_parse_county():
    rows = c.parse_county(PAGE, "Monmouth")
    towns = {r["court_name"] for r in rows}
    assert {"Allenhurst Boro", "Allentown Boro", "Asbury Park City", "Colts Neck Twp"} <= towns
    allen = [r for r in rows if r["court_name"] == "Allenhurst Boro"]
    assert [r["doc_type"] for r in allen] == ["Municipal Resolution", "HOUSING ELEMENT AND FAIR SHARE PLAN", "Order/Certificate Of Compliance"]
    assert allen[2]["posted"] == "2026-04-15" and allen[0]["posted"] == "2025-01-15"
    assert allen[1]["file_name"].endswith(".pdf") and "VersionId" in allen[1]["url"]


def test_town_status_rules():
    rows = c.parse_county(PAGE, "Monmouth")
    st = lambda n: c.town_status([r for r in rows if r["court_name"] == n])
    assert st("Allenhurst Boro")["court_status"] == "2025 plan, compliant"
    assert st("Allenhurst Boro")["compliance_posted"] == "2026-04-15"
    assert st("Colts Neck Twp")["court_status"] == "2025 plan, no compliance order yet"
    amended = [{"doc_type": "HOUSING ELEMENT AND FAIR SHARE PLAN", "posted": "2025-06-20", "file_name": "a.pdf", "url": "u1"},
               {"doc_type": "HOUSING ELEMENT AND FAIR SHARE PLAN", "posted": "2026-03-13", "file_name": "b.pdf", "url": "u2"}]
    s = c.town_status(amended)
    assert s["court_status"] == "2026 / amended plan" and s["plan_url"] == "u2" and s["base_plan_url"] == "u1"
    assert c.town_status([])["court_status"] == "No plan on NJ Courts"
    assert c.parse_date(" Sept. 30, 2026") == "2026-09-30"


def test_plan_parts_and_ordinances():
    docs = [{"doc_type": "HOUSING ELEMENT AND FAIR SHARE PLAN", "posted": "2025-06-19", "file_name": "ExBPt1.pdf", "url": "p1"},
            {"doc_type": "HOUSING ELEMENT AND FAIR SHARE PLAN", "posted": "2025-06-20", "file_name": "ExBPt2.pdf", "url": "p2"},
            {"doc_type": "IMPLEMENTING ORDINANCES & RESOLUTION", "posted": "2026-03-25", "file_name": "Ord1957.pdf", "url": "o1"},
            {"doc_type": "Order/Certificate Of Compliance", "posted": "2026-10-22", "file_name": "GR.pdf", "url": "c"}]
    s = c.town_status(docs)
    assert s["plan_part_urls"] == "p1 | p2" and s["ordinance_urls"] == "o1" and s["ordinance_count"] == 1
    assert s["court_status"] == "2025 plan, compliant" and s["newest_posted"] == "2026-10-22"
    import fetch_court_texts as f
    roles = [r for r, _, _ in f.docs_for({**s, "compliance_url": "c"})]
    assert roles == ["plan", "plan-2", "compliance", "ordinance-1"]


def test_stamp_only_text_is_not_readable():
    import fetch_court_texts as f
    stamps = "\n".join(f"CPM-L-000034-25 03/09/2026 8:54:17 AM Pg {i} of 49 Trans ID: LCV2026564474" for i in range(1, 50))
    assert f.real_chars(stamps) == 0 and not f.readable(stamps, 49)
    garbled = "      CUM-L-000093-25\n                      04/15/2026\n           6:10:02Pg\n   PM1 ofPg\n  10 ID:\n   LCV20261216034\n"
    assert f.real_chars(garbled) == 0
    page = "The Borough adopted an affordable housing overlay over Block 145 Lots 4.02 and 5 at 18 units per acre.\n" * 6
    assert f.readable((page + "CPM-L-000038-25 06/11/2025 Pg 1 of 1 Trans ID: LCV2025\n"), 1)
