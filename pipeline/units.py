"""Total units (market + affordable) for a site: the headline number on the map.

One set of rules, used by the map build (geocode_sites.py), the status dashboard
and the audit queue, so every site in the data is handled the same way:

  1. The plan's or ordinance's own total               (total_units in sites.csv)
  2. The zone's maximum unit cap                       (max_units in zones.csv)
  3. Density x the plan's own site acreage             estimate
  4. Density x the lots' acreage, for a compact site   estimate (<= 6 lots, <= 25 acres;
     district-wide overlays are excluded because summed parcel areas overstate them)
  5. Every unit is affordable (100% affordable, supportive, group home, credits)
  6. Affordable units / the set-aside                  estimate
  7. Otherwise: not stated (queued for a plan re-read)

Estimates above 3,000 units are discarded as unreliable.
"""
from __future__ import annotations

import re

ALL_AFFORDABLE = re.compile(r"100% affordable|Supportive housing|Municipally sponsored|Existing / credit|Group home|Accessory", re.I)
CAP = 3000


def _n(v):
    try:
        f = float(str(v).replace(",", ""))
        return f if f > 0 else None
    except (TypeError, ValueError):
        return None


def total_units(rec: dict, parcel_acres: float | None = None, n_parcels: int = 0) -> dict:
    """rec is a site record (geocode_sites.site_record). Returns
    {"units_total": int|None, "units_basis": str, "units_estimate": bool}."""
    z = rec.get("zone") or {}
    aff = _n(rec.get("affordable_units"))
    dens = _n(rec.get("max_density_du_ac")) or _n(z.get("max_density_du_ac"))
    acres = _n(rec.get("site_acres"))

    def out(n, basis, est):
        return {"units_total": int(n) if n is not None else None, "units_basis": basis, "units_estimate": est}

    t = _n(rec.get("total_units"))
    if t:
        est = bool(re.search(r"estimat", rec.get("notes") or "", re.I))
        return out(round(t), "estimate in the plan data (density × acres)" if est else "from the plan", est)
    if _n(z.get("max_units")):
        return out(round(_n(z["max_units"])), "zone's maximum units", False)
    if dens and acres and dens * acres <= CAP:
        return out(int(dens * acres), f"estimate: {dens:g} du/ac × {acres:.2f} ac (plan acreage)", True)
    if dens and parcel_acres and 0 < n_parcels <= 6 and parcel_acres <= 25 and dens * parcel_acres <= CAP:
        return out(int(dens * parcel_acres), f"estimate: {dens:g} du/ac × {parcel_acres:.2f} ac (lot acreage)", True)
    if aff and ALL_AFFORDABLE.search(rec.get("mechanism") or ""):
        return out(round(aff), "all units affordable", False)
    m = re.search(r"(\d{1,2}(?:\.\d)?)\s*%", str(rec.get("set_aside") or z.get("set_aside") or ""))
    if aff and m and float(m.group(1)) > 0:
        return out(round(aff / (float(m.group(1)) / 100)), f"estimate: {aff:g} affordable at a {m.group(1)}% set-aside", True)
    return out(None, "total not stated in the plan", False)
