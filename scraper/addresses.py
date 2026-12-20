"""Fill in property addresses for counties whose sale lists have none.

Lake publishes only case numbers and party names, so we look up the first defendant
in the Lake County Property Appraiser's public parcel layer by owner name. A match is
used only when it is unambiguous; otherwise the candidates are kept for the dashboard.
"""

from __future__ import annotations

import logging
import re

from .common import Sale, get, new_session

log = logging.getLogger(__name__)

LAKE_LAYER = "https://gis.lakecountyfl.gov/lakegis/rest/services/PropertyAppraiser/FieldMap/MapServer/20/query"
LAKE_FIELDS = "OwnerName,PropertyAddress,OwnerAddress,OwnerCity,OwnerZip,ParcelNumber,Exemptions,TotalJustValue,PropertyLink"

ORG_WORDS = re.compile(r"\b(LLC|INC|CORP|CORPORATION|COMPANY|CO|TRUST|TRUSTEE|ASSOCIATION|ASSOC|BANK|LP|LLP|LTD|HOLDINGS|PROPERTIES)\b")
SUFFIXES = {"JR", "SR", "II", "III", "IV"}


def owner_query_names(defendant: str) -> list[str]:
    """Turn a defendant string into owner-name prefixes as the property appraiser writes them (LAST FIRST)."""
    name = defendant.upper()
    name = re.split(r";|\bET\s*AL\b|\bET\s*UX\b|\bET\s*VIR\b|\bAND\b|&", name)[0].strip(" ,")
    if re.search(r"UNKNOWN|HEIRS|ESTATE", name):
        # "THE UNKNOWN HEIRS ... OF JOHN DOE, DECEASED" -> look up "JOHN DOE"
        m = re.search(r"\bOF\s+(.+?)(?:,?\s*DECEASED)?$", name)
        return owner_query_names(m.group(1)) if m and not re.search(r"UNKNOWN|HEIRS", m.group(1)) else []
    name = re.sub(r"[^A-Z0-9,\s'-]", " ", name)
    name = re.sub(r"\s+", " ", name).strip(" ,")
    if not name or name.startswith("UNKNOWN"):
        return []
    if ORG_WORDS.search(name):
        return [name.replace(",", "")]
    if "," in name:  # already LAST, FIRST
        last, first = [p.strip() for p in name.split(",", 1)]
        firsts = first.split()
        return [f"{last} {firsts[0]}"] if firsts else [last]
    parts = [p for p in name.split() if p not in SUFFIXES]
    if len(parts) < 2:
        return []
    first, last = parts[0], parts[-1]
    names = [f"{last} {first}"]
    if len(parts) >= 3 and len(parts[-2]) > 1:  # two-word surnames, e.g. "ALMA OSVELIA RECINOS PALINE"
        names.append(f"{parts[-2]} {last} {first}")
    return names


def _sql_quote(text: str) -> str:
    return text.replace("'", "''")


def lake_candidates(session, defendant: str) -> list[dict]:
    for prefix in owner_query_names(defendant):
        params = {
            "where": f"OwnerName LIKE '{_sql_quote(prefix)}%'",
            "outFields": LAKE_FIELDS,
            "returnGeometry": "false",
            "resultRecordCount": "25",
            "f": "json",
        }
        feats = get(session, LAKE_LAYER, params=params).json().get("features", [])
        rows = [f["attributes"] for f in feats if (f["attributes"].get("PropertyAddress") or "").strip()]
        if rows:
            return rows
    return []


def pick(rows: list[dict]) -> dict | None:
    if len(rows) == 1:
        return rows[0]
    homesteads = [r for r in rows if (r.get("Exemptions") or "").strip()]
    if len(homesteads) == 1:  # the owner's home is the likeliest foreclosed property
        return homesteads[0]
    return None


def _describe(row: dict) -> tuple[str, str]:
    addr = (row.get("PropertyAddress") or "").strip()
    city = ""
    if row.get("City"):  # sources that publish the property's own city and zip
        city = ", ".join(x for x in [row["City"].strip(), str(row.get("Zip") or "").strip()[:5]] if x)
    elif addr and addr == (row.get("OwnerAddress") or "").strip():
        city = ", ".join(x for x in [(row.get("OwnerCity") or "").strip(), (row.get("OwnerZip") or "").strip()[:5]] if x)
    return addr, city


def fill_lake(sales: list[Sale]) -> None:
    session = new_session()
    _fill(sales, "Lake", lambda d: lake_candidates(session, d),
          "Matched by owner name at the Lake County Property Appraiser")


def fill_osceola(sales: list[Sale]) -> None:
    from . import osceola_parcels

    targets = [s for s in sales if s.county == "Osceola" and not s.address and s.defendant]
    if not targets:
        return
    wanted = {s.defendant: owner_query_names(s.defendant) for s in targets}
    found = osceola_parcels.find_owners({p for names in wanted.values() for p in names})

    def candidates(defendant: str) -> list[dict]:
        for prefix in wanted.get(defendant, []):
            if found.get(prefix):
                return found[prefix]
        return []

    _fill(sales, "Osceola", candidates,
          "Matched by owner name in the Florida Department of Revenue tax roll for Osceola")


def _fill(sales: list[Sale], county: str, lookup, source: str) -> None:
    cache: dict[str, list[dict]] = {}
    for sale in sales:
        if sale.county != county or sale.address or not sale.defendant:
            continue
        try:
            if sale.defendant not in cache:
                cache[sale.defendant] = lookup(sale.defendant)
            rows = cache[sale.defendant]
        except Exception:
            log.exception("%s address lookup failed for %s", county, sale.case_number)
            continue
        best = pick(rows)
        if best:
            sale.address, sale.city_zip = _describe(best)
            sale.parcel_id = (best.get("ParcelNumber") or "").strip()
            sale.parcel_url = (best.get("PropertyLink") or "").strip()
            if best.get("TotalJustValue"):
                sale.assessed_value = float(best["TotalJustValue"])
            sale.extra["address_source"] = source
        elif rows:
            sale.extra["address_candidates"] = [
                " ".join(x for x in _describe(r) if x) + f" ({(r.get('OwnerName') or '').strip()})" for r in rows[:5]
            ]
    found = sum(1 for s in sales if s.county == county and s.address)
    log.info("%s addresses: %d of %d sales matched", county, found, sum(1 for s in sales if s.county == county))
