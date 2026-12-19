"""Lake County: in-person sales at the Tavares courthouse, listed on the clerk's sales calendar."""

from __future__ import annotations

import re
from datetime import date

from bs4 import BeautifulSoup

from .common import Sale, clean, get, new_session, split_parties

BASE = "https://foreclosurecalendar.lakecountyclerkfl.gov"
LOCATION = "Lake County Courthouse, 550 W. Main St., Tavares"


def _infer_year(month: int, day: int, today: date) -> date:
    candidate = date(today.year, month, day)
    # The calendar shows upcoming sales without a year; a month far behind today means next year.
    if (today - candidate).days > 60:
        candidate = date(today.year + 1, month, day)
    return candidate


def parse(html: str, today: date) -> list[Sale]:
    soup = BeautifulSoup(html, "html.parser")
    sales = []
    for item in soup.select("div.event_item"):
        when = clean(item.select_one(".event_time").get_text(" ")) if item.select_one(".event_time") else ""
        m = re.search(r"(\d{1,2})/(\d{1,2})", when)
        kind = clean(item.select_one(".event_type").get_text()) if item.select_one(".event_type") else ""
        link = item.find("a", href=re.compile(r"sale_details"))
        if not m or not link or "foreclosure" not in kind.lower():
            continue
        title = clean(link.get_text(" "))
        case, _, parties = title.partition(":")
        plaintiff, defendant = split_parties(parties)
        red = item.select_one(".pscalendar-red")
        time_m = re.search(r"\d{1,2}:\d{2}\s*[AP]M", when)
        sales.append(
            Sale(
                county="Lake",
                sale_date=_infer_year(int(m.group(1)), int(m.group(2)), today),
                case_number=case.strip(),
                sale_time=time_m.group(0) if time_m else "",
                location=LOCATION,
                status=clean(red.get_text()) if red else "Scheduled",
                plaintiff=plaintiff,
                defendant=defendant,
                source_url=BASE + "/" + link["href"].lstrip("/"),
            )
        )
    return sales


def fetch(today: date) -> list[Sale]:
    html = get(new_session(), f"{BASE}/default.aspx").text
    return parse(html, today)
