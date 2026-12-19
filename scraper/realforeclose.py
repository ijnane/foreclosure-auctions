"""Orange, Polk and Seminole: online sales on <county>.realforeclose.com.

The site renders each auction day in a browser session: open the day's preview page,
then the page's script asks for the auction list as JSON. The list's HTML is
compressed with @-codes, which are expanded below before parsing.
"""

from __future__ import annotations

import logging
import time
from datetime import date

from bs4 import BeautifulSoup

from .common import Sale, clean, get, money, new_session

log = logging.getLogger(__name__)

SITES = {
    "Orange": "myorangeclerk",
    "Polk": "polk",
    "Seminole": "seminole",
}

# Expansion table used by the site's own script.
CODES = {
    "@A": '<div class="',
    "@B": "</div>",
    "@C": ' class="',
    "@D": "<div>",
    "@E": "AUCTION",
    "@F": "</td><td",
    "@G": "</td></tr>",
    "@H": "<tr><td ",
    "@I": "table",
    "@J": 'p_back="NextCheck=',
}

MAX_PAGES = 30


def expand(html: str) -> str:
    for code, text in CODES.items():
        html = html.replace(code, text)
    return html


def parse_items(ret_html: str, county: str, day: date, base: str) -> list[Sale]:
    soup = BeautifulSoup(expand(ret_html), "html.parser")
    sales = []
    for item in soup.select("div[aid]"):
        fields: dict[str, str] = {}
        links: dict[str, str] = {}
        last_label = ""
        for lbl in item.select(".AD_LBL"):
            label = clean(lbl.get_text()).rstrip(":") or f"{last_label} 2"
            dta = lbl.find_next(class_="AD_DTA")
            if dta is None:
                continue
            fields[label] = clean(dta.get_text(" "))
            a = dta.find("a")
            if a and a.get("href"):
                links[label] = a["href"]
            last_label = label
        status_bits = [clean(x.get_text(" ")) for x in item.select(".ASTAT_MSGB, .ASTAT_MSGD") if clean(x.get_text())]
        case = fields.get("Case #", "")
        if not case:
            continue
        parcel = fields.get("Parcel ID", "")
        sales.append(
            Sale(
                county=county,
                sale_date=day,
                case_number=case,
                location="Online",
                status=" ".join(status_bits) or "Scheduled",
                address=fields.get("Property Address", ""),
                city_zip=fields.get("Property Address 2", ""),
                judgment_amount=money(fields.get("Final Judgment Amount")),
                assessed_value=money(fields.get("Assessed Value")),
                parcel_id=parcel if any(ch.isdigit() for ch in parcel) else "",
                case_url=links.get("Case #", ""),
                parcel_url=links.get("Parcel ID", ""),
                source_url=f"{base}/index.cfm?zaction=AUCTION&Zmethod=PREVIEW&AuctionDate={day:%m/%d/%Y}",
                extra={
                    "auction_id": item.get("aid"),
                    "plaintiff_max_bid": fields.get("Plaintiff Max Bid", ""),
                    "proof_of_publication": fields.get("Proof of Publication", ""),
                },
            )
        )
    return sales


def has_auctions(preview_html: str) -> bool:
    return 'id="Area_W"' in preview_html


def fetch_day(county: str, day: date) -> list[Sale]:
    base = f"https://{SITES[county]}.realforeclose.com"
    session = new_session()  # a fresh session per day so no earlier day's list leaks in
    get(session, f"{base}/index.cfm")
    preview_url = f"{base}/index.cfm?zaction=AUCTION&Zmethod=PREVIEW&AuctionDate={day:%m/%d/%Y}"
    preview = get(session, preview_url).text
    if not has_auctions(preview):
        return []
    headers = {"X-Requested-With": "XMLHttpRequest", "Referer": preview_url}
    sales: list[Sale] = []
    for area in ("W", "C"):  # W = waiting to be auctioned, C = closed or canceled
        seen: set[str] = set()
        for page in range(MAX_PAGES):
            url = (
                f"{base}/index.cfm?zaction=AUCTION&Zmethod=UPDATE&FNC=LOAD&AREA={area}"
                f"&PageDir={0 if page == 0 else 1}&doR=1&bypassPage=0&tx={int(time.time() * 1000)}"
            )
            data = get(session, url, headers=headers).json()
            ids = [i for i in (data.get("rlist") or "").split(",") if i]
            new_ids = set(ids) - seen
            if not new_ids:
                break
            seen.update(ids)
            for sale in parse_items(data.get("retHTML", ""), county, day, base):
                if sale.extra.get("auction_id") in new_ids:
                    if area == "C" and sale.status == "Scheduled":
                        sale.status = "Closed or canceled"
                    sales.append(sale)
    return sales


def fetch(county: str, days: list[date]) -> list[Sale]:
    out: list[Sale] = []
    for day in days:
        if day.weekday() >= 5:
            continue  # no sales on weekends
        try:
            found = fetch_day(county, day)
        except Exception:
            log.exception("%s %s failed", county, day)
            raise
        log.info("%s %s: %d sales", county, day, len(found))
        out.extend(found)
    return out
