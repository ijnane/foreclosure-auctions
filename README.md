# foreclosure-auctions

Daily list of foreclosure auctions in the next 21 days for Orange, Osceola, Lake, Polk and Seminole counties (Florida).

| County | Where sales happen | Source |
|---|---|---|
| Orange | Online | myorangeclerk.realforeclose.com |
| Polk | Online | polk.realforeclose.com |
| Seminole | Online | seminole.realforeclose.com |
| Lake | In person, Tavares, 11 AM | foreclosurecalendar.lakecountyclerkfl.gov |
| Osceola | In person, Kissimmee, 11 AM | Clerk's daily PDF schedule |

The online counties include address, judgment amount and assessed value. Lake and Osceola publish only case number and parties.

## How it runs

`.github/workflows/daily.yml` runs every morning (6 AM Eastern), scrapes all five sources, and commits `docs/auctions.json`. Run it any time from the Actions tab with "Run workflow".

Local run: `pip install -r requirements.txt` (and `pdftotext` from poppler), then `python -m scraper.run`.

## Dashboard

`docs/index.html` is a static, mobile-friendly page that reads `docs/auctions.json`: sales grouped by day, filters by county, search, sort by judgment amount, and links to the auction listing, court record, property appraiser and map.
