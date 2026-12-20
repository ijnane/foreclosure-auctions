"""Pre-bid screen: find which upcoming sales are detached single-family houses and pull the
tax roll facts a bidder checks first.

For every scheduled sale we look the parcel up in the Florida Department of Revenue's
yearly tax roll (NAL file) for its county: by parcel ID, then by street address, then (for
Lake and Osceola, whose lists have no address) by the defendant's name as owner. From the
roll we take the state property-use code, just (market) value, homestead, size, year built,
last sale and the owner's mailing address, and we estimate:

- property type (house, townhome, condo, mobile home, vacant land, other)
- who is likely foreclosing (first mortgage vs. HOA/other), from the case and amounts
- a rough maximum bid: 70% of value minus repairs, eviction and closing costs

Everything here is an estimate from public records. Liens in official records, unpaid
taxes and code fines still need a manual check before bidding.

Usage: python -m scraper.prebid [--sales docs/auctions.json] [--out docs/prebid.json]
"""

from __future__ import annotations

import argparse
import json
import logging
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .addresses import owner_query_names
from .osceola_parcels import load_zip, rows_from_zip

log = logging.getLogger(__name__)
TZ = ZoneInfo("America/New_York")

COUNTIES = ["Orange", "Osceola", "Lake", "Polk", "Seminole"]
MAX_VALUE = 500_000

# Florida DOR use codes (first two digits of DOR_UC).
USE_CODES = {
    0: "vacant residential", 1: "single family", 2: "mobile home", 3: "multi-family 10+",
    4: "condominium", 5: "cooperative", 6: "retirement home", 7: "misc. residential",
    8: "multi-family 2-9", 9: "residential common area",
}
ATTACHED_WORDS = re.compile(r"\b(TOWN\s*HOMES?|TOWN\s*HOUSES?|TWNHM?S?|TWN HSE|DUPLEX|CONDO\w*)\b")
VILLA_WORDS = re.compile(r"\bVILLAS?\b")  # often attached villas, but also used in plain subdivision names
TIMESHARE_CASE = re.compile(r"\(\s*(COUNT|CT|COUNTS)\b", re.I)
SUFFIX_WORDS = {
    "ST", "STREET", "AVE", "AVENUE", "RD", "ROAD", "DR", "DRIVE", "LN", "LANE", "CT", "COURT", "CIR", "CIRCLE",
    "BLVD", "BOULEVARD", "WAY", "PL", "PLACE", "TER", "TERRACE", "TRL", "TRAIL", "LOOP", "PKWY", "RUN", "PT",
    "HWY", "CV", "COVE", "PATH", "XING", "SQ", "N", "S", "E", "W", "NE", "NW", "SE", "SW",
}


def _num(v) -> float | None:
    try:
        return float(str(v).strip()) if str(v).strip() else None
    except ValueError:
        return None


def norm_parcel(p: str) -> str:
    return re.sub(r"[^0-9A-Z]", "", (p or "").upper())


def addr_key(address: str, zip_code: str) -> tuple[str, str, str] | None:
    words = re.sub(r"[^A-Z0-9 ]", " ", (address or "").upper()).split()
    if len(words) < 2 or not words[0][0].isdigit():
        return None
    street = [w for w in words[1:] if w not in SUFFIX_WORDS] or words[1:]
    z = re.findall(r"\d{5}", zip_code or "")
    return (z[-1] if z else "", words[0], street[0])


def classify(r: dict) -> tuple[str, str]:
    """Return (type, reason) from the tax roll row."""
    n = _num(r.get("DOR_UC"))
    code = int(n) if n is not None else -1
    legal = (r.get("S_LEGAL") or "").upper()
    lot = _num(r.get("LND_SQFOOT")) or 0
    units = _num(r.get("NO_RES_UNTS")) or 0
    label = USE_CODES.get(code, f"use code {code}")
    if code == 1:
        if ATTACHED_WORDS.search(legal):
            return "townhome?", f"single-family use code, but legal description says '{ATTACHED_WORDS.search(legal).group(0)}'"
        if VILLA_WORDS.search(legal) and 0 < lot < 5000:
            return "townhome?", f"single-family use code, legal description says 'villa' and lot is {int(lot):,} sq ft"
        if 0 < lot < 3500:
            return "townhome?", f"single-family use code, but lot is only {int(lot):,} sq ft (typical of townhomes)"
        if units > 1:
            return "other", f"{int(units)} living units"
        return "house", "single-family use code (01)"
    if code == 4:
        return "condo", label
    if code == 2:
        return "mobile home", label
    if code in (0, 10, 40):
        return "vacant land", label
    if code in (8, 3):
        return "multi-family", label
    return "other", label


def summarize(r: dict) -> dict:
    jv = _num(r.get("JV"))
    homestead = (_num(r.get("JV_HMSTD")) or 0) > 0
    sale_yr, sale_mo, sale_prc = r.get("SALE_YR1", "").strip(), r.get("SALE_MO1", "").strip(), _num(r.get("SALE_PRC1"))
    own_addr = re.sub(r"\s+", " ", (r.get("OWN_ADDR1") or "").upper()).strip()
    phy_addr = re.sub(r"\s+", " ", (r.get("PHY_ADDR1") or "").upper()).strip()
    owner_lives_there = bool(own_addr) and own_addr.split()[:2] == phy_addr.split()[:2]
    kind, why = classify(r)
    return {
        "parcel_id": (r.get("PARCEL_ID") or "").strip(),
        "address": phy_addr,
        "city_zip": f"{(r.get('PHY_CITY') or '').strip()}, {(r.get('PHY_ZIPCD') or '').strip()}".strip(", "),
        "use_code": (r.get("DOR_UC") or "").strip(),
        "county_use_code": (r.get("PA_UC") or "").strip(),
        "type": kind,
        "type_reason": why,
        "just_value": jv,
        "homestead": homestead,
        "living_sqft": _num(r.get("TOT_LVG_AREA")),
        "lot_sqft": _num(r.get("LND_SQFOOT")),
        "year_built": (r.get("ACT_YR_BLT") or "").strip(),
        "last_sale": {"price": sale_prc, "year": sale_yr, "month": sale_mo} if sale_yr else None,
        "owner": (r.get("OWN_NAME") or "").strip(),
        "owner_mailing": " ".join(x for x in [own_addr, (r.get("OWN_CITY") or "").strip(), (r.get("OWN_STATE") or "").strip()] if x),
        "owner_mail_is_property": owner_lives_there,
        "roll_year": (r.get("ASMNT_YR") or "").strip(),
    }


def likely_plaintiff(sale: dict, roll: dict | None) -> tuple[str, str]:
    """Guess who is foreclosing: 'first mortgage', 'HOA/association', 'government', or 'unknown'."""
    from .flags import GOV_WORDS, HOA_WORDS, LENDER_WORDS

    plaintiff = (sale.get("plaintiff") or "").upper()
    if plaintiff:
        if HOA_WORDS.search(plaintiff):
            return "HOA/association", "confirmed from plaintiff name"
        if GOV_WORDS.search(plaintiff):
            return "government", "confirmed from plaintiff name"
        if LENDER_WORDS.search(plaintiff):
            return "first mortgage", "plaintiff is a lender (confirmed); lien position assumed first"
    case = sale.get("case_number", "").upper()
    if re.search(r"\bCC\b|-CC-|\dCC\d", case):
        return "HOA/association", "county-court case (under $50k claim), typical of HOA liens: estimated"
    judgment = sale.get("judgment_amount") or 0
    value = (roll or {}).get("just_value") or sale.get("assessed_value") or 0
    last = ((roll or {}).get("last_sale") or {}).get("price") or 0
    if judgment and judgment < 25_000:
        return "HOA/association", f"judgment only ${judgment:,.0f}: estimated"
    if judgment and (judgment >= 0.4 * max(value, 1) or (last and judgment >= 0.5 * last)):
        return "first mortgage", "judgment size fits a purchase/refi loan: estimated"
    if judgment:
        return "unknown", "judgment small vs value; could be a second mortgage or HOA"
    return "unknown", "no plaintiff name or judgment amount published"


def max_bid(value: float | None, occupied: bool | None, sqft: float | None, year: str) -> dict | None:
    if not value:
        return None
    age = 2026 - int(year) if year.isdigit() else 40
    per_sqft = 15 if age < 20 else 25 if age < 40 else 35  # light / medium / heavier rehab, unseen interior
    repairs = round((sqft or 1500) * per_sqft, -3)
    eviction = 5_000 if occupied in (True, None) else 0
    closing = round(0.03 * value, -2)  # doc stamps, title, recording, holding
    bid = 0.7 * value - repairs - eviction - closing
    return {"value_used": value, "repairs": repairs, "eviction": eviction, "closing": closing, "max_bid": round(max(bid, 0), -3)}


class Roll:
    """The tax roll rows for one county that could match its sales, by parcel, address and owner."""

    def __init__(self, county: str, rows, sales: list[dict]):
        self.county = county
        want_parcels = {norm_parcel(s.get("parcel_id", "")) for s in sales} - {""}
        want_addr = {k[1:] for s in sales if (k := addr_key(s.get("address", ""), s.get("city_zip", "")))}
        want_owner = tuple(p for s in sales if not s.get("address") and s.get("defendant")
                           for p in owner_query_names(s["defendant"]))
        self.by_parcel: dict[str, dict] = {}
        self.by_addr: dict[tuple, list[dict]] = {}
        self.rows: list[dict] = []
        self.total = 0
        for r in rows:
            if not (r.get("PHY_ADDR1") or "").strip():
                continue
            self.total += 1
            parcel = norm_parcel(r.get("PARCEL_ID", ""))
            k = addr_key(r.get("PHY_ADDR1", ""), r.get("PHY_ZIPCD", ""))
            owner = (r.get("OWN_NAME") or "").upper().strip()
            if not (parcel in want_parcels or (k and k[1:] in want_addr)
                    or (want_owner and any(owner == p or owner.startswith(p + " ") for p in want_owner))):
                continue
            keep = {f: r.get(f, "") for f in (
                "PARCEL_ID", "DOR_UC", "PA_UC", "JV", "JV_HMSTD", "LND_SQFOOT", "TOT_LVG_AREA", "ACT_YR_BLT",
                "NO_RES_UNTS", "SALE_PRC1", "SALE_YR1", "SALE_MO1", "OWN_NAME", "OWN_ADDR1", "OWN_CITY",
                "OWN_STATE", "PHY_ADDR1", "PHY_CITY", "PHY_ZIPCD", "S_LEGAL", "ASMNT_YR")}
            self.by_parcel[parcel] = keep
            if k:
                self.by_addr.setdefault(k, []).append(keep)
            self.rows.append(keep)

    def find(self, sale: dict) -> tuple[dict | None, str]:
        p = norm_parcel(sale.get("parcel_id", ""))
        if p and p in self.by_parcel:
            return self.by_parcel[p], "parcel ID"
        k = addr_key(sale.get("address", ""), sale.get("city_zip", ""))
        if k:
            hits = self.by_addr.get(k, [])
            if not hits and not k[0]:
                hits = [r for kk, rs in self.by_addr.items() if kk[1:] == k[1:] for r in rs]
            if len(hits) == 1:
                return hits[0], "address"
            full = [r for r in hits if r["PHY_ADDR1"].upper().split() == sale.get("address", "").upper().split()]
            if len(full) == 1:
                return full[0], "address"
        if not sale.get("address") and sale.get("defendant"):
            for prefix in owner_query_names(sale["defendant"]):
                hits = [r for r in self.rows if (r["OWN_NAME"] or "").upper().startswith(prefix + " ")
                        or (r["OWN_NAME"] or "").upper().strip() == prefix]
                if len(hits) == 1:
                    return hits[0], "owner name (estimated)"
                homes = [r for r in hits if (_num(r["JV_HMSTD"]) or 0) > 0]
                if len(homes) == 1:
                    return homes[0], "owner name, homestead parcel (estimated)"
                if hits:
                    return None, f"{len(hits)} parcels owned by {prefix}; not sure which"
        return None, "not found in tax roll"


def screen(sales: list[dict], rolls: dict[str, Roll]) -> list[dict]:
    out = []
    for s in sales:
        if s.get("status") != "Scheduled":
            continue
        item = {"id": s["id"], "county": s["county"], "sale_date": s["sale_date"], "case_number": s["case_number"]}
        if s["county"] == "Orange" and not s.get("address") and (TIMESHARE_CASE.search(s["case_number"]) or (s.get("judgment_amount") or 0) < 40_000):
            item.update(type="timeshare", type_reason="Orange sale with no street address and a multi-count case or small judgment (timeshare weeks)", qualifies=False)
            out.append(item)
            continue
        roll = rolls.get(s["county"])
        row, how = roll.find(s) if roll else (None, "tax roll not loaded")
        info = summarize(row) if row else None
        item["matched_by"] = how
        if info:
            item.update(info)
        else:
            item.update(type="unknown", type_reason=how)
        value = (info or {}).get("just_value") or s.get("assessed_value")
        item["value_source"] = "tax roll just value" if (info or {}).get("just_value") else ("sale list assessed value" if value else "")
        kind, basis = likely_plaintiff(s, info)
        item["plaintiff_type"] = kind
        item["plaintiff_basis"] = basis
        item["mortgage_survives"] = kind == "HOA/association"
        occupied = None
        if info:
            occupied = True if info["homestead"] or info["owner_mail_is_property"] else None
        item["occupancy_clue"] = (
            "homestead / owner mails to the property: likely owner-occupied" if occupied
            else "owner mails elsewhere: maybe vacant or rented" if info else "unknown"
        )
        item["estimate"] = max_bid(value, occupied, (info or {}).get("living_sqft"), (info or {}).get("year_built", ""))
        item["qualifies"] = item["type"] == "house" and bool(value) and value < MAX_VALUE
        if item["type"] == "townhome?" and value and value < MAX_VALUE:
            item["qualifies"] = "maybe"
        out.append(item)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sales", default="docs/auctions.json")
    ap.add_argument("--out", default="docs/prebid.json")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    data = json.loads(Path(args.sales).read_text())
    sales = data["sales"]
    rolls, errors = {}, {}
    for county in COUNTIES:
        if not any(s["county"] == county for s in sales):
            continue
        try:
            wanted = [s for s in sales if s["county"] == county and s.get("status") == "Scheduled"]
            rolls[county] = Roll(county, rows_from_zip(load_zip(county)), wanted)
            log.info("%s roll: %d parcels, %d candidates kept", county, rolls[county].total, len(rolls[county].rows))
        except Exception as exc:
            log.exception("%s tax roll failed", county)
            errors[county] = f"{type(exc).__name__}: {exc}"
    items = screen(sales, rolls)
    payload = {
        "generated_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "sales_generated_at": data.get("generated_at"),
        "roll_stats": {c: {"parcels": r.total, "kept": len(r.rows)} for c, r in rolls.items()},
        "rules": "Detached single-family houses with value under $500,000. Max bid = 70% of value - repairs - eviction - closing.",
        "errors": errors,
        "items": items,
    }
    Path(args.out).write_text(json.dumps(payload, indent=1))
    q = sum(1 for i in items if i.get("qualifies") is True)
    log.info("Wrote %d screened sales (%d qualifying houses) to %s", len(items), q, args.out)


if __name__ == "__main__":
    main()
