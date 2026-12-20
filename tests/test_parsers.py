import json
from datetime import date
from pathlib import Path

from scraper import lake, osceola, realforeclose

FIX = Path(__file__).parent / "fixtures"


def test_realforeclose_orange():
    data = json.loads((FIX / "orange-load.json").read_text())
    sales = realforeclose.parse_items(data["retHTML"], "Orange", date(2026, 12, 22), "https://x")
    assert len(sales) == len(data["rlist"].split(","))
    first = sales[0]
    assert first.case_number == "2024-CA-002293-O"
    assert first.judgment_amount == 271795.53
    assert first.address and first.city_zip.startswith("ORLANDO")


def test_realforeclose_polk_table_layout():
    data = json.loads((FIX / "polk-load.json").read_text())
    sales = realforeclose.parse_items(data["retHTML"], "Polk", date(2026, 12, 28), "https://x")
    assert len(sales) == 9
    assert all(s.case_number and s.address for s in sales)


def test_lake():
    sales = lake.parse((FIX / "lake-calendar.html").read_text(), date(2026, 12, 19))
    assert len(sales) > 50
    assert sales[0].case_number == "2026CA000732"
    assert sales[0].plaintiff.startswith("CARRINGTON")
    assert any(s.status.startswith("Canceled") for s in sales)
    assert max(s.sale_date for s in sales).year == 2027


def test_osceola():
    sales = osceola.parse((FIX / "osceola.txt").read_text())
    assert len(sales) == 129
    assert sales[0].case_number == "2023 CA 003399 MF"
    assert sales[0].defendant.startswith("DAY, MARY SUE")


def test_owner_names():
    from scraper.addresses import owner_query_names, pick

    assert owner_query_names("PATRICIA M COMBS ET AL") == ["COMBS PATRICIA"]
    assert owner_query_names("DAY, MARY SUE; et al") == ["DAY MARY"]
    assert owner_query_names("UNKNOWN PARTIES IN POSSESSION #1") == []
    assert owner_query_names("THE UNKNOWN HEIRS OF JOHN A SMITH, DECEASED ET AL") == ["SMITH JOHN"]
    assert pick([{"PropertyAddress": "1 A ST", "Exemptions": ""}, {"PropertyAddress": "2 B ST", "Exemptions": "123"}])["PropertyAddress"] == "2 B ST"
    assert pick([{"Exemptions": "1"}, {"Exemptions": "2"}]) is None


def test_flags():
    from scraper.common import Sale
    from scraper.flags import flags_for

    hoa = Sale(county="Lake", sale_date=date(2026, 12, 22), case_number="1", plaintiff="REUNION RESORT & CLUB OF ORLANDO MASTER ASSOC", defendant="LOT 119 LLC")
    f, missing = flags_for(hoa)
    assert any("HOA" in x["text"] and x["basis"] == "confirmed" for x in f)
    assert "judgment amount" in missing

    bank = Sale(county="Lake", sale_date=date(2026, 12, 22), case_number="2", plaintiff="ROCKET MORTGAGE LLC", defendant="THE UNKNOWN HEIRS OF JOHN SMITH")
    f, _ = flags_for(bank)
    assert any("lender" in x["text"] for x in f) and any("deceased" in x["text"] for x in f)

    small = Sale(county="Orange", sale_date=date(2026, 12, 22), case_number="3", judgment_amount=8000, assessed_value=300000)
    f, _ = flags_for(small)
    assert any(x["basis"] == "estimated" and "HOA" in x["text"] for x in f)
