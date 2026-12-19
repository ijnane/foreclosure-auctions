"""Shared helpers: the HTTP session, the sale record and small parsing utilities."""

from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass, field
from datetime import date

import requests

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
TIMEOUT = 40
PAUSE_SECONDS = 1.5  # be polite: one request at a time with a short pause


def new_session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    return s


def get(session: requests.Session, url: str, **kwargs) -> requests.Response:
    time.sleep(PAUSE_SECONDS)
    r = session.get(url, timeout=TIMEOUT, **kwargs)
    r.raise_for_status()
    return r


@dataclass
class Sale:
    county: str
    sale_date: date
    case_number: str
    sale_time: str = ""
    location: str = ""
    status: str = "Scheduled"
    plaintiff: str = ""
    defendant: str = ""
    address: str = ""
    city_zip: str = ""
    judgment_amount: float | None = None
    assessed_value: float | None = None
    parcel_id: str = ""
    case_url: str = ""
    parcel_url: str = ""
    source_url: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.county}|{self.case_number}|{self.sale_date.isoformat()}"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["sale_date"] = self.sale_date.isoformat()
        d["id"] = self.key
        return d


def clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def money(text: str | None) -> float | None:
    m = re.search(r"-?[\d,]+(?:\.\d+)?", text or "")
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None


def split_parties(text: str) -> tuple[str, str]:
    parts = re.split(r"\s+vs\.?\s+", clean(text), maxsplit=1, flags=re.I)
    if len(parts) == 2:
        return parts[0].strip(" ;"), parts[1].strip(" ;")
    return clean(text), ""
