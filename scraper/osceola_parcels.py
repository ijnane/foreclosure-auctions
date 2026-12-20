"""Osceola parcel owners from the Florida Department of Revenue's public tax roll (NAL file).

Osceola's property appraiser site blocks automated lookups, so we use the state's yearly
name-address-legal file instead. Owners are as of January 1 of the roll year, which is
fine for foreclosures because the defendant is usually still the owner of record.
"""

from __future__ import annotations

import csv
import io
import logging
import os
import zipfile
from pathlib import Path
from urllib.parse import quote

from .common import get, new_session

log = logging.getLogger(__name__)

SITE = "https://floridarevenue.com"
FOLDER = "/property/dataportal/Documents/PTO Data Portal/Tax Roll Data Files/NAL"
API = SITE + "/property/dataportal/_api/web/GetFolderByServerRelativeUrl('{}')/{}"
CACHE_DIR = Path(os.environ.get("NAL_CACHE_DIR", ".cache/nal"))


def latest_file_url(session, county: str = "Osceola") -> tuple[str, str]:
    headers = {"Accept": "application/json;odata=nometadata"}
    folders = get(session, API.format(quote(FOLDER), "Folders"), headers=headers).json()["value"]
    # Folder names look like 2026F (final) or 2026P (preliminary); prefer the newest final roll.
    names = sorted((f["Name"] for f in folders if f["Name"][:4].isdigit()), key=lambda n: (n[:4], n.endswith("F")), reverse=True)
    for name in names:
        files = get(session, API.format(quote(f"{FOLDER}/{name}"), "Files"), headers=headers).json()["value"]
        for f in files:
            if f["Name"].lower().startswith(county.lower()) and f["Name"].lower().endswith(".zip"):
                return f["Name"], SITE + quote(f["ServerRelativeUrl"])
    raise RuntimeError(f"No {county} NAL file found")


def load_zip(county: str = "Osceola") -> bytes:
    """Download (or reuse the cached copy of) the newest tax roll file for one county."""
    session = new_session()
    name, url = latest_file_url(session, county)
    cached = CACHE_DIR / name
    if cached.exists():
        return cached.read_bytes()
    data = get(session, url).content
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    for old in CACHE_DIR.glob(f"{county}*.zip"):
        old.unlink()
    cached.write_bytes(data)
    log.info("Downloaded %s (%d bytes)", name, len(data))
    return data


def rows_from_zip(data: bytes):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        csv_name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        with z.open(csv_name) as f:
            yield from csv.DictReader(io.TextIOWrapper(f, encoding="latin-1", newline=""))


def to_candidate(r: dict) -> dict:
    homestead = (r.get("JV_HMSTD") or "").strip() not in ("", "0")
    return {
        "OwnerName": r.get("OWN_NAME", ""),
        "PropertyAddress": r.get("PHY_ADDR1", ""),
        "City": r.get("PHY_CITY", ""),
        "Zip": r.get("PHY_ZIPCD", ""),
        "OwnerAddress": r.get("OWN_ADDR1", ""),
        "ParcelNumber": r.get("PARCEL_ID", ""),
        "Exemptions": "homestead" if homestead else "",
        "TotalJustValue": float(r["JV"]) if (r.get("JV") or "").strip() else None,
        "Legal": r.get("S_LEGAL", ""),
    }


def find_owners(prefixes: set[str], rows=None) -> dict[str, list[dict]]:
    """Return parcels whose owner name starts with each prefix (with a property address)."""
    found: dict[str, list[dict]] = {p: [] for p in prefixes if p}
    if not found:
        return found
    rows = rows if rows is not None else rows_from_zip(load_zip())
    for r in rows:
        owner = (r.get("OWN_NAME") or "").upper().strip()
        if not owner or not (r.get("PHY_ADDR1") or "").strip():
            continue
        for p in found:
            if owner.startswith(p + " ") or owner == p:
                found[p].append(to_candidate(r))
    return found
