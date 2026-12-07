"""ONS (Office for National Statistics) time-series files, L2-5c (build spec decisions 46 and 54).

Two documents are read:

1. A series CSV, from https://www.ons.gov.uk/generator?format=csv&uri=<series path> (current) or
   <series path>/previous/vNN (a superseded version). Layout, as seen in the L2-5c-1 samples (21 Nov 2026):
       "Title","CPI ANNUAL RATE 00: ALL ITEMS 2015=100"
       "CDID","D7G7"
       "Source dataset ID","MM23"
       "PreUnit",""
       "Unit","%"
       "Release date","18-11-2026"
       "Next release","16 December 2026"
       "Important notes",
   then annual rows ("1989","5.2"), quarterly rows ("1989 Q1","5.0") and monthly rows ("1989 JAN","4.9"), each block
   in time order. A series may have only some of the three (IHYQ is quarterly only).

2. A previous-versions page, <series path>/previous: a table "Superseded files | Reason for update | Date superseded",
   one row per version with links to /generator?format=csv&uri=<series path>/previous/vNN.

Known-from rule (decision 54(3), settled by the samples): a version is known from the "Release date" printed inside
its own CSV. The list page's date is the date it was superseded ("Date superseded"), which is the next version's
release date, never the version's own.

Credit: "Source: Office for National Statistics licensed under the Open Government Licence v.3.0".
"""

from __future__ import annotations

import csv
import datetime as dt
import html
import io
import re
from dataclasses import dataclass, field

import pandas as pd

CREDIT = "Source: Office for National Statistics licensed under the Open Government Licence v.3.0"
GENERATOR = "https://www.ons.gov.uk/generator?format=csv&uri="
META_KEYS = {"Title": "title", "CDID": "cdid", "Source dataset ID": "dataset", "PreUnit": "preunit", "Unit": "unit",
             "Release date": "release_date", "Next release": "next_release", "Important notes": "notes"}
MONTHS = {m: i for i, m in enumerate(["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV",
                                      "DEC"], start=1)}
RE_YEAR = re.compile(r"^(\d{4})$")
RE_QUARTER = re.compile(r"^(\d{4}) Q([1-4])$")
RE_MONTH = re.compile(r"^(\d{4}) ([A-Z]{3})$")


class OnsError(ValueError):
    """An ONS file did not have the expected layout."""


@dataclass
class OnsSeries:
    title: str
    cdid: str
    dataset: str
    unit: str
    release_date: dt.date | None
    next_release: str
    notes: str = ""
    preunit: str = ""
    annual: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))
    quarterly: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))
    monthly: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))

    def frequencies(self) -> list[str]:
        return [f for f, s in (("A", self.annual), ("Q", self.quarterly), ("M", self.monthly)) if len(s)]


def _release_date(text: str) -> dt.date | None:
    text = text.strip()
    if not text:
        return None
    for fmt in ("%d-%m-%Y", "%d %B %Y"):
        try:
            return dt.datetime.strptime(re.sub(r"\s+", " ", text), fmt).date()
        except ValueError:
            pass
    raise OnsError(f"unreadable release date {text!r}")


def _value(text: str) -> float:
    text = text.strip()
    return float(text) if text not in ("", "x", "..", ":") else float("nan")


def parse_series_csv(text: str) -> OnsSeries:
    """One ONS series CSV (current or a previous version) -> metadata and annual, quarterly and monthly series.
    Annual values are indexed by Period('YYYY', 'Y'), quarterly by Period('YYYYQn', 'Q'), monthly by Period('YYYY-MM',
    'M'). An empty cell is a missing value (NaN)."""
    meta: dict[str, str] = {}
    annual, quarterly, monthly = {}, {}, {}
    for row in csv.reader(io.StringIO(text.lstrip("﻿"))):
        if not row:
            continue
        key = row[0].strip()
        val = row[1] if len(row) > 1 else ""
        if key in META_KEYS:
            meta[META_KEYS[key]] = val.strip()
            continue
        if m := RE_YEAR.match(key):
            annual[pd.Period(m.group(1), "Y")] = _value(val)
        elif m := RE_QUARTER.match(key):
            quarterly[pd.Period(f"{m.group(1)}Q{m.group(2)}", "Q")] = _value(val)
        elif m := RE_MONTH.match(key):
            if m.group(2) not in MONTHS:
                raise OnsError(f"unknown month {key!r}")
            monthly[pd.Period(year=int(m.group(1)), month=MONTHS[m.group(2)], freq="M")] = _value(val)
        else:
            raise OnsError(f"unexpected row {row[:2]!r}")
    if "cdid" not in meta or "title" not in meta:
        raise OnsError("no Title/CDID header rows: not an ONS series CSV")

    def series(d):
        s = pd.Series(d, dtype=float)
        return s.sort_index() if len(s) else s

    return OnsSeries(title=meta["title"], cdid=meta["cdid"], dataset=meta.get("dataset", ""), unit=meta.get("unit", ""),
                     release_date=_release_date(meta.get("release_date", "")), next_release=meta.get("next_release", ""),
                     notes=meta.get("notes", ""), preunit=meta.get("preunit", ""),
                     annual=series(annual), quarterly=series(quarterly), monthly=series(monthly))


@dataclass(frozen=True)
class PreviousVersion:
    version: int
    reason: str
    superseded: dt.date            # "Date superseded" on the list page: NOT this version's release date
    csv_url: str


def parse_previous_list(page: str) -> list[PreviousVersion]:
    """A <series>/previous page -> one entry per superseded version, newest first (as listed)."""
    if "Date superseded" not in page:
        raise OnsError("no 'Date superseded' column: not an ONS previous-versions page")
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        link = re.search(r'href="(/generator\?format=csv&(?:amp;)?uri=([^"]*?/previous/v(\d+)))"', row)
        if not link:
            continue
        cells = [html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c))).strip()
                 for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if len(cells) < 3:
            raise OnsError(f"version row with {len(cells)} cells")
        url = "https://www.ons.gov.uk" + html.unescape(link.group(1))
        out.append(PreviousVersion(int(link.group(3)), cells[1], dt.datetime.strptime(cells[2], "%d %B %Y").date(),
                                   url))
    if not out:
        raise OnsError("no versions listed")
    return out
