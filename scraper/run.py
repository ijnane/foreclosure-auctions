"""Collect foreclosure sales for the next 21 days across the five counties and write docs/auctions.json.

Usage: python -m scraper.run [--days 21] [--out docs/auctions.json]
"""

from __future__ import annotations

import argparse
import json
import logging
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import addresses, flags, lake, osceola, realforeclose
from .common import Sale

TZ = ZoneInfo("America/New_York")
log = logging.getLogger("scraper")


def collect(today: date, days: int) -> tuple[list[Sale], dict[str, str]]:
    window = [today + timedelta(d) for d in range(days + 1)]
    sales: list[Sale] = []
    errors: dict[str, str] = {}
    jobs = {county: (lambda c=county: realforeclose.fetch(c, window)) for county in realforeclose.SITES}
    jobs["Lake"] = lambda: lake.fetch(today)
    jobs["Osceola"] = osceola.fetch
    for county, job in jobs.items():
        try:
            found = job()
            sales.extend(found)
            log.info("%s: %d sales found", county, len(found))
        except Exception as exc:  # one county failing should not hide the others
            log.exception("%s failed", county)
            errors[county] = f"{type(exc).__name__}: {exc}"
    in_window = [s for s in sales if window[0] <= s.sale_date <= window[-1]]
    try:
        addresses.fill_lake(in_window)
    except Exception:
        log.exception("Lake address lookup failed")
    try:
        addresses.fill_osceola(in_window)
    except Exception:
        log.exception("Osceola address lookup failed")
    flags.apply(in_window)
    return in_window, errors


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=21)
    ap.add_argument("--out", default="docs/auctions.json")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    now = datetime.now(TZ)
    today = now.date()
    out = Path(args.out)
    previous = {}
    if out.exists():
        previous = {s["id"]: s for s in json.loads(out.read_text()).get("sales", [])}

    sales, errors = collect(today, args.days)
    rows = []
    for sale in sorted(sales, key=lambda s: (s.sale_date, s.county, s.case_number)):
        row = sale.to_dict()
        before = previous.get(row["id"])
        row["first_seen"] = before["first_seen"] if before else today.isoformat()
        row["is_new"] = before is None and bool(previous)
        row["status_changed"] = bool(before) and before.get("status") != row["status"]
        rows.append(row)

    counties = ["Orange", "Osceola", "Lake", "Polk", "Seminole"]
    payload = {
        "generated_at": now.isoformat(timespec="seconds"),
        "window": {"start": today.isoformat(), "end": (today + timedelta(args.days)).isoformat()},
        "counts": {c: sum(1 for r in rows if r["county"] == c) for c in counties},
        "errors": errors,
        "sales": rows,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=1))
    log.info("Wrote %d sales to %s (errors: %s)", len(rows), out, errors or "none")


if __name__ == "__main__":
    main()
