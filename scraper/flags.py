"""Risk flags for each sale, built only from what the public sources show.

Each flag says whether it is "confirmed" (read straight from the source, such as the
plaintiff's name) or "estimated" (inferred, such as from judgment vs. assessed value).
"""

from __future__ import annotations

import re

from .common import Sale

HOA_WORDS = re.compile(
    r"\b(HOMEOWNERS?|HOME OWNERS|HOA|CONDOMINIUM|CONDO|COMMUNITY ASSOCIATION|PROPERTY OWNERS|"
    r"MASTER ASSOC\w*|OWNERS ASSOC\w*|CLUB|VILLAGES? ASSOC\w*|RESORT)\b"
)
GOV_WORDS = re.compile(r"\b(CITY OF|TOWN OF|VILLAGE OF|COUNTY|BOARD OF COUNTY COMMISSIONERS|STATE OF FLORIDA)\b")
LENDER_WORDS = re.compile(
    r"\b(BANK|MORTGAGE|LOAN|LENDING|FINANCIAL|FUNDING|CREDIT UNION|SAVINGS|FEDERAL|SERVICING|TRUST COMPANY|"
    r"NEWREZ|NATIONSTAR|FREEDOM|ROCKET|PENNYMAC|CARRINGTON|SHELLPOINT|SELENE|FANNIE|FREDDIE|HUD|SECRETARY OF)\b"
)
HEIRS_WORDS = re.compile(r"\b(UNKNOWN HEIRS|HEIRS|DEVISEES|ESTATE OF|DECEASED)\b")

# Where to check liens and case documents by hand (official records / court records).
RECORDS_SEARCH = {
    "Orange": "https://selfservice.or.occompt.com/ssweb/",
    "Polk": "https://apps.polkcountyclerk.net/browserviewor/",
    "Osceola": "https://courts.osceolaclerk.com/BenchmarkWeb/Home.aspx/Search",
}


def _flag(level: str, text: str, basis: str) -> dict:
    return {"level": level, "text": text, "basis": basis}


def flags_for(sale: Sale) -> tuple[list[dict], list[str]]:
    flags: list[dict] = []
    missing: list[str] = []
    plaintiff = (sale.plaintiff or "").upper()
    defendant = (sale.defendant or "").upper()

    # Who is foreclosing.
    if plaintiff:
        if HOA_WORDS.search(plaintiff) and not LENDER_WORDS.search(plaintiff):
            flags.append(_flag("warn", "HOA or condo association is foreclosing. A first mortgage likely survives the sale.", "confirmed"))
        elif GOV_WORDS.search(plaintiff) and not LENDER_WORDS.search(plaintiff):
            flags.append(_flag("warn", "A city or county is foreclosing, likely on a code enforcement or other lien. Mortgages may survive.", "confirmed"))
        elif LENDER_WORDS.search(plaintiff):
            flags.append(_flag("info", "Mortgage lender is foreclosing.", "confirmed"))
    else:
        missing.append("plaintiff")

    if HEIRS_WORDS.search(defendant):
        flags.append(_flag("warn", "Owner appears to be deceased (heirs named). Title can be messier.", "confirmed"))

    # Judgment vs. value.
    j, v = sale.judgment_amount, sale.assessed_value
    if j is None:
        missing.append("judgment amount")
    if v is None:
        missing.append("assessed value")
    if j is not None and v:
        ratio = j / v
        small = j < 25000 or ratio < 0.10
        if small and not (plaintiff and LENDER_WORDS.search(plaintiff)):
            flags.append(_flag("warn", "Judgment is small for the property's value. This may be an HOA, condo or lien foreclosure where a mortgage survives.", "estimated"))
        elif ratio > 1.05:
            flags.append(_flag("info", f"Judgment is {ratio:.0%} of assessed value, so likely little equity (assessed value often runs below market).", "estimated"))
        elif ratio < 0.6:
            flags.append(_flag("ok", f"Judgment is {ratio:.0%} of assessed value, so possible equity.", "estimated"))

    if not sale.address:
        missing.append("address")
    if not sale.case_url:
        missing.append("case link")
    missing.append("liens (code enforcement, taxes) not checked")
    return flags, missing


def apply(sales: list[Sale]) -> None:
    for sale in sales:
        flags, missing = flags_for(sale)
        sale.extra["flags"] = flags
        sale.extra["missing"] = missing
        if sale.county in RECORDS_SEARCH:
            sale.extra["records_search_url"] = RECORDS_SEARCH[sale.county]
