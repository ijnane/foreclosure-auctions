"""Osceola County: in-person sales in Kissimmee, published as a PDF schedule each weekday."""

from __future__ import annotations

import re
import subprocess
import tempfile
from datetime import date, datetime

from .common import Sale, get, new_session, split_parties

PDF_URL = "https://courts.osceolaclerk.com/reports/CivilMortgageForeclosuresWeb.pdf"
CASE_SEARCH_URL = "https://courts.osceolaclerk.com/BenchmarkWeb/Home.aspx/Search"
LOCATION = "Osceola County Historic Courthouse, 3 Courthouse Square, Room 204, Kissimmee"
ROW = re.compile(r"^\s*(\d{2}/\d{2}/\d{4})\s+(\d{4} CA \d+ \w+)(.*)$")
SKIP = re.compile(r"Osceola County Clerk|Last Updated|Sale Date\s+Case Number")


def pdf_to_text(pdf: bytes) -> str:
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(pdf)
        f.flush()
        return subprocess.run(
            ["pdftotext", "-layout", f.name, "-"], check=True, capture_output=True, text=True
        ).stdout


def parse(text: str) -> list[Sale]:
    # Skip the cover text: entries start after the first table header.
    start = text.find("Party Name")
    body = text[start:] if start >= 0 else text
    blocks, current = [], []
    for line in body.splitlines():
        if SKIP.search(line):
            continue
        if not line.strip():
            if current:
                blocks.append(current)
                current = []
            continue
        current.append(line)
    if current:
        blocks.append(current)

    sales = []
    for block in blocks:
        row = None
        party_bits = []
        for line in block:
            m = ROW.match(line)
            if m:
                row = m
                if m.group(3).strip():
                    party_bits.append(m.group(3).strip())
            else:
                party_bits.append(line.strip())
        if not row:
            continue
        plaintiff, defendant = split_parties(" ".join(party_bits))
        sales.append(
            Sale(
                county="Osceola",
                sale_date=datetime.strptime(row.group(1), "%m/%d/%Y").date(),
                case_number=row.group(2),
                sale_time="11:00 AM",
                location=LOCATION,
                plaintiff=plaintiff,
                defendant=defendant,
                case_url=CASE_SEARCH_URL,
                source_url=PDF_URL,
            )
        )
    return sales


def fetch() -> list[Sale]:
    pdf = get(new_session(), PDF_URL).content
    return parse(pdf_to_text(pdf))
