"""Print auction results (sold amount, winner) from the RealForeclose counties.

Usage: python -m scraper.results 12/22/2026 [end date] [county]
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timedelta

from bs4 import BeautifulSoup

from .common import clean, get, money, new_session
from .realforeclose import SITES, expand, has_auctions, parse_items


def stats(ret_html: str) -> dict[str, dict[str, str]]:
    """Map auction id -> {label: value} from the result box at the top of each auction."""
    soup = BeautifulSoup(expand(ret_html), "html.parser")
    out = {}
    for item in soup.select("div[aid]"):
        box = item.select_one(".AUCTION_STATS")
        pairs: dict[str, str] = {}
        if box:
            labels = box.select(".ASTAT_LBL")
            for lbl in labels:
                val = lbl.find_next_sibling(class_="Astat_DATA")
                key = clean(lbl.get_text()).rstrip(":")
                if key:
                    pairs[key] = clean(val.get_text(" ")) if val else ""
        out[item.get("aid")] = pairs
    return out


def day_results(county: str, day) -> list[dict]:
    base = f"https://{SITES[county]}.realforeclose.com"
    s = new_session()
    get(s, f"{base}/index.cfm")
    url = f"{base}/index.cfm?zaction=AUCTION&Zmethod=PREVIEW&AuctionDate={day:%m/%d/%Y}"
    if not has_auctions(get(s, url).text):
        return []
    rows = []
    for area in ("W", "C"):
        seen = set()
        for page in range(30):
            data = get(
                s,
                f"{base}/index.cfm?zaction=AUCTION&Zmethod=UPDATE&FNC=LOAD&AREA={area}"
                f"&PageDir={0 if page == 0 else 1}&doR=1&bypassPage=0&tx={int(time.time() * 1000)}",
                headers={"X-Requested-With": "XMLHttpRequest", "Referer": url},
            ).json()
            ids = [i for i in (data.get("rlist") or "").split(",") if i]
            new = set(ids) - seen
            if not new:
                break
            seen.update(ids)
            st = stats(data.get("retHTML", ""))
            upd = get(
                s,
                f"{base}/index.cfm?zaction=AUCTION&ZMETHOD=UPDATE&FNC=UPDATE&ref={','.join(ids)},&tx={int(time.time() * 1000)}",
                headers={"X-Requested-With": "XMLHttpRequest", "Referer": url},
            )
            try:
                items = upd.json().get("ADATA", {}).get("AITEM", [])
            except ValueError:
                items = []
                print("UPDATE not JSON:", upd.status_code, upd.text[:300], file=sys.stderr)
            for it in items:
                st[str(it.get("AID"))] = {
                    k: v for k, v in {
                        it.get("A") or "status": it.get("B"),
                        it.get("C") or "amount": it.get("D"),
                        it.get("SL") or "sold_to": it.get("ST"),
                    }.items() if v not in (None, "")
                }
            for sale in parse_items(data.get("retHTML", ""), county, day, base):
                aid = sale.extra.get("auction_id")
                if aid not in new:
                    continue
                rows.append({
                    "county": county,
                    "area": "open" if area == "W" else "closed",
                    "case": sale.case_number,
                    "address": f"{sale.address}, {sale.city_zip}".strip(", "),
                    "date": day.isoformat(),
                    "parcel": sale.parcel_id,
                    "judgment": sale.judgment_amount,
                    "assessed": sale.assessed_value,
                    "result": st.get(aid, {}),
                })
    return rows


def main() -> None:
    first = datetime.strptime(sys.argv[1], "%m/%d/%Y").date()
    last = datetime.strptime(sys.argv[2], "%m/%d/%Y").date() if len(sys.argv) > 2 and sys.argv[2] else first
    counties = sys.argv[3:4] or list(SITES)
    failed = False
    for offset in range((last - first).days + 1):
        day = first + timedelta(days=offset)
        if day.weekday() >= 5:
            continue  # no sales on weekends
        for county in counties:
            try:
                rows = day_results(county, day)
            except Exception as exc:  # keep going, but make the gap visible
                failed = True
                print(f"FAILED {county} {day}: {exc}", flush=True)
                continue
            print(f"DAY {county} {day}: {len(rows)}", flush=True)
            for row in rows:
                print(json.dumps(row), flush=True)
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
