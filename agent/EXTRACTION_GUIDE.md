# Site extraction guide

How to turn one town's Round 4 Housing Element & Fair Share Plan (HEFSP) into rows in
`data/sites.csv` and `data/zones.csv`. The scheduled "site extractor" follows this file;
a person adding rows by hand should too.

## 1. Which documents

Use the town's operative plan:

- the newest **adopted** amended plan (a plan dated 2026, or titled "Amended", is usually it), and
- the **2025 base plan** as well when the amendment only changes parts of it ("the remaining sections
  of the 2025 plan remain in effect").

A final 2026 copy whose only gap is a blank signature or adoption line (or "anticipated adoption"
date) counts as the operative plan: the content does not change at signing (Nick, 2026-11-23).
Extract it fully, take the adoption date from the Plan finder or a resolution if one is known, and
do not mark the town `partial` for that reason alone. A document still marked DRAFT or clearly
pre-settlement is different: prefer a later version if one exists, and say in `notes` which you used.

### NJ Courts is the authority (Nick, 2026-11-24)

The **Court filings** workflow indexes every town's filings on the NJ Courts affordable housing pages
(`https://www.njcourts.gov/courts/civil/affordable-housing/<county>`) into `data/court_status.csv`
(one row per town: `court_status`, newest plan `plan_url`/`plan_posted`, `base_plan_url`,
`compliance_url`/`compliance_posted`) and `data/court_filings.csv` (every document). It also saves
the text of each town's plan, base plan and compliance order on the `court-texts` branch:

- index: `https://raw.githubusercontent.com/nickrogers280-coder/nj-round4-map/court-texts/index.csv`
  (`mun_code, county, municipality, role, posted, file_name, url, text_path, pages, chars, method`)
- a text: `https://raw.githubusercontent.com/nickrogers280-coder/nj-round4-map/court-texts/<text_path>`
  (fetch with `curl -sL`; search it in Python like any long plan). `method` = `ocr` means the PDF was
  scanned and OCR'd: check numbers carefully. `needs_ocr` means no text yet.

How to choose, per `court_status`:

- `2026 / amended plan`: use the court's plan (and its base plan if the amendment supplements it).
- `2025 plan, compliant`: the 2025 plan has a court compliance order, so it is the operative plan.
  Cite the order (date) in `site_status`/`notes` where relevant.
- `2025 plan, no compliance order yet`: extract the 2025 plan, log `partial` with
  "no compliance order yet", and check Drive / the town website for a newer amended plan.
- `No plan on NJ Courts`: use Drive or the Plan finder's town-website link.

If Nick's Drive folder has a document **newer** than the court's (e.g. an amended plan adopted after
the court posting), use the newer one and say so in the log. Record the court URL in `plan_url`.

Where to find them, in order:

### Cross-reference every source; the newest wins (Nick 2026-12-14)

NJ Courts is not always current. Toms River's amended Fourth Round plan (Feb. 26, 2026) sat in Nick's
Drive but was never posted to NJ Courts, so the map missed two Round 4 sites (Beacon Estates on Route 70,
229 lots, and the Route 9 municipal site) and showed an old Third Round placeholder instead. For EVERY
town, check all four sources before deciding which documents are current:

1. **NJ Courts** (data/court_status.csv, court-texts branch): newest plan, amendments, compliance order,
   ordinances and resolutions.
2. **Nick's Drive** "HEFSP 2026 Project" (`1JtzRft5m9lTz2l_i4ibE1uGRpUO_CoL8`): search
   `'1JtzRft5m9lTz2l_i4ibE1uGRpUO_CoL8' in ancestors and title contains '<Town>'` (also try the short
   name, e.g. "Washington" for Washington Twp). Read the cover/date of every hit.
3. **The town's website**: Affordable Housing / Fourth Round / Planning Board / Council agendas and
   minutes. Look for an amended or 2026 HEFSP, adopting resolutions, and implementing ordinances
   (introduced or adopted), and any site added, dropped or renamed since the plan.
4. **Ordinances and resolutions**: ecode360 laws (data/ordinances.csv, data/ordinances_web.csv), the
   town site, and the court filings. Every Round 4 zone should have its ordinance.

Use the newest adopted document as the operative plan (a newer amendment supplements its base plan).
Compare its site list with the town's rows in data/sites.csv: add sites that are new, update units,
zoning, status and lots that changed, and mark dropped sites in site_status ("Removed in the Feb. 2026
amended plan"). Keep `plan_url` on the court copy when the court has the same document; otherwise use
the Drive or town-website link. Record what you checked in data/xref_log.csv (one row per town per check):
`county,municipality,checked_on,court_newest,drive_newest,website_newest,ordinances,operative_plan,result,changes`
where each *_newest is "YYYY-MM-DD title" or "none", result is `no change`, `updated` or `needs follow-up`,
and changes says plainly what was added or corrected.

### Account for every block/lot (Nick 2026-12-08)

Only map sites the plan uses to meet its obligation (compliance mechanisms) and prior-round sites.
Parcels a plan analyzes only for its RDP / vacant land math (e.g. Montville's 201 Changebridge Road:
"not included as a proposed compliance mechanism", no rezoning) are **not** sites; do not map them.

Every block/lot the documents mention must still be accounted for, so nothing real is missed. Before
each commit run `python pipeline/lot_check.py --town "<Town>" --county <County> <every text file you read>`.
It must print OK. For each lot it lists, either add it to a site, or add a row to `data/lot_review.csv`
(`county,municipality,block,lot,decision,reason,source`) saying why it is not mapped (e.g. "RDP analysis
only, not a compliance mechanism", "VLA table: preserved open space", "outside the municipality").
Never dismiss a lot the plan zones, rezones, or counts as a compliance mechanism or credit.
`data/qa_towns.csv` (built hourly from the court texts) shows each town's coverage; the status
dashboard (docs/status.html) publishes it.

### Total units come first (Nick 2026-12-08)

The headline number on the map is the **total units a developer can build**, not just the affordable
units. For every Round 4 and unbuilt site fill `total_units`: the plan's or ordinance's unit count or
cap if given; otherwise the ordinance's max density × the site acreage the plan gives (say "total_units
is an estimate: X du/ac × Y ac" in `notes`); otherwise leave it blank. Always fill `acres` and
`max_density_du_ac` when the plan or ordinance gives them, so the map can estimate.

This applies to **every site in the data**, not only new towns. When `audit_queue.csv` says a town has
sites with "no total unit count", read the plan and ordinances for each one: a built prior-round
project's size ("a 120-unit development with 24 affordable"), an approval ("approved for 91 total
units"), a zone cap, or the density and acreage. As a head start, run
`python pipeline/mine_totals.py --texts <court-texts checkout>`: it writes suggested totals with the
quoted sentence to `data/units_found.csv`. The suggestions are often wrong (one total for several
sites, census counts, another project nearby), so check each quote; set `approved=yes` only when the
sentence is about that very site, then run again with `--apply`. The map works the headline total out
in `pipeline/units.py`, in this order: plan total, zone cap, density × plan acreage, density × lot
acreage for compact sites (≤ 6 lots, ≤ 25 ac), all-affordable sites, affordable ÷ set-aside; never
type a guess into `total_units`.

### Bonus credits (Nick 2026-11-29)

When the plan claims Fourth Round (or Third Round rental) bonus credits for a site, add a row to
`data/bonus_credits.csv`: `site_id,category,units,bonus_credits,plan_page,notes`. `category` is one of
the statute's categories (N.J.S.A. 52:27D-311(k), P.L.2024 c.2): `Supportive / special needs`,
`Nonprofit partnership (ownership)`, `Transit (1/2 mile)`, `Age-restricted`, `Three-bedroom units`,
`Former retail / office / commercial`, `Extended controls (municipal funding)`,
`100% affordable with municipal contribution`, `Very low income above 13%`, `Market-to-affordable`,
`Prior-round rental bonus`, or `Other`. `units` = units the bonus applies to; `bonus_credits` = the
bonus credits claimed. The map adds its own "may qualify" screening; record only what the plan claims.

### Built or not (Nick 2026-12-08)

"Built" means the site has been developed with its affordable housing project (the multifamily /
inclusionary / 100% affordable development the plan counts), not that something is on the land. A
Round 4 overlay on an operating shopping center is "not developed yet". The map classifies each site as
Not developed yet / Approved, not built / Under construction / Developed (affordable built)
from `site_status`. Make `site_status` say it plainly: "Built 2019", "Approved, not built",
"Under construction", "Zoned, not built", "Overlay adopted; not built", "Vacant". Developers filter on it.

### Read every part, and the ordinances (the Glen Rock rule, Nick 2026-11-29)

Glen Rock was mapped from Part 1 of its plan only, and missed the overlay zones (AHO-2A, AHO-3,
AHO-4) its 2026 ordinances created. Never extract from one file when the town has more:

- **Every plan part.** Courts often post a plan as several files (Part 1/Part 2, exhibits, appendices).
  The court-texts index has them as roles `plan`, `plan-2`, `plan-3`… (and `base`, `base-2`… for the
  base plan). Read all of them; the site tables are often in one part and the ordinances in another.
- **Every implementing ordinance** (roles `ordinance-1`, `ordinance-2`…; doc type "IMPLEMENTING
  ORDINANCES & RESOLUTION"). The adopted ordinance is the final word on an overlay: its block/lots,
  density, unit caps, set-aside and bulk standards override the plan's summary. Ordinances often add
  zones or lots the plan only described; add them.
- **The compliance order.** Its conditions can add, drop or change sites; reflect them in `notes`.
- **Documents outside the court.** If the plan, an ordinance list, minutes or your own log mention a
  newer amendment or ordinance that is not on NJ Courts (as Glen Rock's Ords. 1956/1957 were), search
  the town website and its code on ecode360 / generalcode for it before marking the town `partial`.
- In the log's `plan_docs`, list every file you read (plan parts, base, ordinances, order).

`data/audit_queue.csv` lists towns extracted before this rule whose documents were incomplete
(highest `priority` first, with `reasons`). Re-extract them completely, replacing all their rows.

0. The `court-texts` branch above (fastest; no PDF reading).
1. Nick's newest Drive folder **"HEFSP 2026 Project"** (`1JtzRft5m9lTz2l_i4ibE1uGRpUO_CoL8`,
   county folders under its `hefsp` subfolder `18G6iDpVJMxssM-fO6rkp4KA-PSm0WNPz`). Check it first;
   when a town has a file here and in an older folder, prefer the newer/amended one per section 1.
   County folders: Bergen `1JqSEFIjpfBXbbpUXEjJ9tm_jOyPbSJVk`, Monmouth `1bEwAT1NRP9HC6Qq50SZ4LrT8SzN-9HYo`,
   Morris `14CpOJqsttaB3H5yJySdjFiuPAThKALjO`, Middlesex `1tnVRczaBd7n4O43AWp1OtELSwbFQHEJ3`
   (OPRA subfolder `106s3d-M13mmWct9JtwlP3uAOOhS4OsYt`), Essex `14dGI4IDBAzcogVz93wBIgoy2RvRJMKfp`,
   Somerset `1vJne5IgjBm_jTEQyW6ndj5FyyUe8Tna7`, Hunterdon `1cMjtBGYYXTVbXqdQeQJXvpkqiPXnGLPC`,
   Warren `1_qt_ZzaUXAt_64jWH4SQZjS-7FlAfF7A`, Ocean `1Ko3FD_rGKfV5WHRscM1zDQX_IFshVhF2`,
   Mercer `1CxN4zeqItYyesahykwg3XhBK7TAaX18Z`, Passaic `1GcxE2TFUOmik1fYMrLld8d7O_s3_tHUt`,
   Sussex `1eRxbGnVWsB50H4DbuBq8p14uDlxnjpPD`, Burlington `17nx1lUH-riROLblEKj7Klwf-125BVHBa`.
   Search all of it with `'1JtzRft5m9lTz2l_i4ibE1uGRpUO_CoL8' in ancestors`.
2. Nick's original Drive county folders (parent folder id `1x_xQ-FWCRvreZa9dVEE-pff3A4OXxeNs`;
   Bergen `19gV3828eIb1U5FikZPbNdUig-Wfn6VMu`, Monmouth `1BF-4-ADWLJPIxm6-T7mIZBZqCdhI8_qM`,
   Morris `1YgqGGp2efgeeNL3wQedIKmlO5SReiIk8`).
3. The links in the **Plan finder** tab of the Round 4 HEFSP Tracker sheet
   (https://claude.ai/artifact/2rNF11HemfXXkdcA5tUHtz): "Latest adopted plan" and "Base plan (2025)".

## 2. Reading a long plan

`read_file_content` on a Drive PDF returns the text; when it is too long it is saved to a file.
Load that file in Python (`json.loads(...)["fileContent"]` if it is JSON) and search it rather than
reading it front to back. Useful searches: `Block`, `Lot`, `overlay`, `inclusionary`, `redevelopment`,
`Fourth Round`, `Third Round`, `Prior Round`, `credit`, `group home`, `100%`, `units per acre`,
`du/ac`, `set-aside`, `height`, `setback`, `coverage`, `Appendix`, `Ordinance`.

The sections that matter are usually:

- the **Fair Share Plan** chapter (compliance mechanisms for the Fourth Round, remaining Third Round
  obligation, and the list of prior-round credits),
- tables of sites or credits (often "Table: Fourth Round Compliance Mechanisms", "Prior Round credits",
  "Third Round sites"),
- the **zoning ordinance appendices** (overlay zone text with permitted uses and bulk standards).

Drive's text can stop partway through a very long PDF, and scanned PDFs have no text at all.
Record either case in the extraction log (`text cut off` / `scanned, needs OCR`) and extract what you can.

**Missing zoning ordinances.** When a Round 4 zone's ordinance is not in the plan (not appended, cut off,
or scanned), look it up before leaving the bulk standards blank: search the town's eCode page
(`ecode360.com`, often `ecode360.com/<CODE>/laws` for recently adopted local laws), the town website's
ordinances / resolutions / agendas, and the court-library filing. Use the adopted (or introduced) ordinance
for the zone row's standards and blocks/lots, cite it in `ordinance_status` and `plan_doc`, and say in
the log which standards came from an ordinance rather than the plan. Developers care most about land
with new zoning that is not built yet, so these zones come first.

## 3. What to record

### zones.csv: one row per zone the plan creates or relies on

Overlay zones, inclusionary zones, redevelopment plans, and prior-round zones still in force.

| Column | What to put |
|---|---|
| `zone_id` | `<town-slug>-<zone-slug>`, lowercase with dashes, e.g. `waldwick-aho2`, `alpine-r3-tower` |
| `zone_code`, `zone_name` | As the plan writes them, e.g. `AHO-2`, `Affordable Housing Overlay Zone-2` |
| `round` | `4`, `3`, or `prior` (Rounds 1-2) |
| `mechanism` | One of: Overlay zone, Inclusionary zoning, Redevelopment, 100% affordable, Municipally sponsored, Supportive housing, Existing / credit, Other |
| `applies_to` | Where it applies, in the plan's words (districts, blocks, a described area) |
| `permitted_uses` | Uses allowed, briefly |
| `max_density_du_ac`, `max_units` | Numbers only. If an ordinance shows a change (old struck, new underlined), use the new value and note the change in `other_standards` |
| `set_aside` | e.g. `20% for-sale / 15% rental` |
| `min_lot_area`, `min_frontage`, `max_height`, `max_building_coverage`, `max_impervious_coverage`, `setbacks`, `parking` | As written, with units |
| `other_standards` | Anything else that matters to a developer (affordable bonus, phasing, age-restriction, unit caps per lot) |
| `ordinance_status` | e.g. `Adopted Ord. 2026-04`, `Draft ordinance in Appendix B` |
| `plan_doc`, `plan_page` | Which document and page the standards came from |

### sites.csv: one row per site

| Column | What to put |
|---|---|
| `site_id` | `<town-slug>-<site-slug>`; prior-round sites start `<town>-r3-` or `<town>-prior-` |
| `round` | `4` for Fourth Round mechanisms; `3` or `prior` for earlier rounds |
| `site_name` | The plan's name for the site, e.g. "Harrison Avenue Redevelopment" |
| `mechanism` | Same list as above |
| `zone_id` | The zone row this site sits in, if any |
| `blocks_lots` | `block:lot,lot;block:lot`, e.g. `107:1,3,5;109.02:6.04`. Qualifier after a slash: `12:4/C0002`. If the plan gives only an address, `addr:` plus a distinctive street fragment, e.g. `addr:CLOSTER DOCK` |
| `address`, `acres` | As the plan gives them |
| `total_units`, `affordable_units`, `max_density_du_ac` | Numbers only; for prior-round credits, `affordable_units` = credits or units. Always fill `total_units` (total homes allowed, market + affordable) when the plan or ordinance gives it, since developers look at it first. If only density and acreage are given, use density x acres rounded down and say "estimate" in `notes`. Credit tables often say "(2 of 15 units)": that means 2 of the project's 15 affordable units are credited to this round, **not** that the building has 15 units. Put the 15 in `affordable_units`, the credit split in `notes`, and leave `total_units` blank unless the plan states the building's total |
| `set_aside`, `zoning`, `site_status` | e.g. `Built 2019`, `Approved, not built`, `Overlay adopted`, `Proposed` |
| `existing_conditions` | **Required for prior-round sites**: what is there now, from the plan's description, e.g. "48-unit 100% affordable senior building, completed 2012", "Vacant wooded lot", "Group home with 4 bedrooms". For Round 4 sites, the current use if the plan says (e.g. "Driving range of the Montammy Golf Club") |
| `plan_doc`, `plan_url`, `plan_page` | Document name with adoption date, a link if there is one, and the page |
| `notes` | Short; caveats like "overlay covers only part of the lot" |

Rules:

- Use only what the documents say. Never invent block/lot numbers, unit counts or standards.
- One row per distinct site. A site made of several lots is one row with all its lots in `blocks_lots`.
- Rehabilitation programs, accessory apartment programs, market-to-affordable programs and
  development-fee ordinances are not sites. Skip them unless the plan ties them to specific lots.
- A town-wide mandatory set-aside ordinance is not a site either; it can be a zone row with
  `applies_to` = "Town-wide" if the plan gives standards.

## 4. Replacing a town

When a town is (re-)extracted, **delete every existing row for that town** in both CSVs and write the
new set. If a newer amended plan drops a site, it must disappear from the map. Mention what changed
from the previous extraction in the log's `notes`.

## 5. Log and checks

Add or replace the town's row in `data/extraction_log.csv`:
`county,municipality,extracted_on,plan_docs,plan_adopted,sites,zones,status,notes`
(`status`: `done`, `partial` (text cut off or some sites without lots), `needs OCR`, `no plan`).

Before committing, run:

```
python pipeline/validate_data.py
python -m pytest -q tests
```

Both must pass. Pushing to `main` starts the **Map sites** workflow, which matches lots and
updates the live map within a few minutes.

## 6. Track what wasn't found (Nick, 2026-11-29)

Every run adds to `data/not_found.csv`, one row per gap, and never deletes rows. When a gap is
fixed, update that row's `status` and `finding` instead.
Columns: `county,municipality,site_id,item_type,missing,tried,finding,status,next_step,updated_on`.

- `item_type`: `lot not on tax map`, `no block/lot`, `address ambiguous`, `standards not found`,
  `document unreadable`, `document not available`, `document not in index`, `date not found`, `verify`.
- `status`: `open`, `needs OCR`, or `resolved`.
- Log every site without a block/lot, every lot the Map sites workflow reports in
  `docs/data/unmatched.csv`, every scanned or unreadable court document (plan parts, ordinances,
  compliance orders), every missing plan part, and every Round 4 zone whose standards weren't found.
  Say what you tried, e.g. court text, web fetch of the court PDF, Drive, the town website or ecode360.
- Before adding a row, check whether the item is already in the file. Update the existing row
  rather than adding a duplicate.

**Lots missing from the current tax map.** Tax maps change after plans are written: lots get merged
or subdivided. For each "Lot not found on block" in `docs/data/unmatched.csv`, list that block's
current lots from the parcel layer, for example with a web fetch of
`https://services2.arcgis.com/XVOqAjTOJ5P6ngMu/arcgis/rest/services/Parcels_Composite_NJ_WM/FeatureServer/0/query?where=PCL_MUN='<mun_code>'+AND+PCLBLOCK='<block>'&outFields=*&f=json`
(keep the URL short; the fetch proxy rejects long ones).

- If the lot is gone but the lots around it still exist, it was probably merged. Drop it from
  `blocks_lots`, keep the site's other lots, and say so in `notes`. Then mark the row `resolved`.
- If the block has new suffixed lots, such as 8 and 8.01 where the plan says 8.02, it was probably
  subdivided or renumbered. Don't pick one: leave the row as written and mark it `open`.
- If the plan gives only an address and the tax map has exactly one lot with that exact address,
  use that lot and say so in `notes`. A likely parcel that no document confirms goes in `finding`
  only, not in `blocks_lots`.

### Zoning ordinances: the layer under the plan (Nick 2026-12-08)

The plan says what a site is for; the **zoning ordinance** says what can be built there (uses,
density, minimum tract, height, coverage, setbacks, parking, set-aside). Example: Aberdeen
Ord. 4-2026 creates Inclusionary Development District B (Code 25-4.20) and rezones Block 34 Lot 8.
Every Round 4 zoning site (overlay, inclusionary zoning, redevelopment) should link to its ordinance
or redevelopment plan, and `zones.csv` should carry its standards.

- `pipeline/fetch_ordinances.py` (GitHub Actions, every 2 hours) reads each town's ecode360
  "New Laws" page, keeps zoning/housing ordinances adopted since 2024-06, saves their text on the
  `ordinance-texts` branch (raw: `https://raw.githubusercontent.com/nickrogers280-coder/nj-round4-map/ordinance-texts/<text_path>`)
  and ties them to sites in `data/ordinances.csv` by block/lot, address, zone code or zone name.
  The site panel lists them under Documents.
- When `audit_queue.csv` says a site has **no zoning ordinance linked** (the town is not on
  ecode360, or ecode360 has not posted it yet): search the township website (Ordinances page,
  Clerk, Council/Committee agendas and packets, Planning Board), the redevelopment plan for
  redevelopment sites, and legal notices. Add one row per document to `data/ordinances_web.csv`:
  `county,municipality,number,title,adopted,status,url,site_ids,found_on,notes` (`status`:
  introduced / adopted / draft in plan appendix; `site_ids` separated by `|`). The workflow
  downloads it, saves the text and links it.
- When an ordinance is linked but the zone's standards are blank, read it and fill `zones.csv`
  (`permitted_uses`, `max_density_du_ac`, `max_units`, `set_aside`, `min_lot_area`, `min_frontage`,
  `max_height`, `max_building_coverage`, `max_impervious_coverage`, `setbacks`, `parking`,
  `other_standards`, and `ordinance_status` with its number and adoption date).

## 7. Board and council activity (Nick 2026-12-14)

A Round 4 site with no adopted zoning ordinance is usually still being negotiated at the council,
planning board, zoning board or redevelopment agency. Track it there, and link every document an
applicant has filed (applications, site plans, architectural plans, traffic studies, resolutions of
approval) so a user can open them from the site panel.

Record each item as one row in `data/site_activity.csv`:
`site_id,county,municipality,date,body,kind,title,url,applicant,status,found_on,notes`

- `site_id`: the site it concerns (several joined with ` | `); blank for a town-wide item (e.g. a council
  agenda adopting the HEFSP or introducing the overlay ordinance for several sites).
- `date`: YYYY-MM-DD of the meeting, filing or approval. `body`: "Township Council", "Planning Board",
  "Zoning Board", "Redevelopment Agency", "Land Use Board".
- `kind`: one of Application, Site plan, Hearing, Approval, Resolution, Ordinance introduced, Agenda,
  Minutes, Redevelopment.
- `title`: plain words, e.g. "PB #2025-14 preliminary and final major site plan, 240 units".
- `url`: a direct link to the document (PDF) or the posting page. `applicant`: the applicant or
  redeveloper named. `status`: e.g. "Carried to Jan. 8, 2026", "Approved with conditions", "Introduced
  first reading", "Adopted". `found_on`: the page where you found it.

An ordinance introduced or adopted for a site also goes in `data/ordinances_web.csv` so it joins the
zoning layer. Never guess: only record items whose documents or agenda text name the site (address,
block/lot, owner/applicant or the plan's site name).
