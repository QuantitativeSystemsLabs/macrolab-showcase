"""Lab 3, L3-0: the general instrument import (decisions 113(2)(b), 113(3)(e); blueprint v1.1 §2.4).

Any return series the user has (a stock, a bond, a future, an ETF, anything) is imported from a CSV of a date column and
one value column, with its declared fields:

    instrument_type   futures, stock, ETF, bond, other
    series            price or return
    basis             total (dividends and coupons included) or price
    frequency         daily, weekly, monthly
    currency          a three-letter code
    close_tz          the exchange's closing time zone (an IANA name, e.g. America/New_York)
    return_unit       percent or decimal (return series only)

Validation (each refusal names the reason; nothing is written): the declared fields are valid; dates parse (YYYY-MM-DD),
with no duplicates; prices are positive; returns are above −100%; gaps longer than the frequency are reported, not
refused. Output: `data/instruments/<slug>.json` (git-ignored, local). Futures returns are already excess returns; any
other instrument's factor regressions use the return minus the risk-free rate under Section 5's conventions (L3-2),
stated per series (`excess_return`).
"""

from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pandas as pd

from .series import DATA_DIR

OUT_DIR = DATA_DIR / "instruments"        # decision 176(2): follows MACROLAB_DATA_DIR like every other store
TYPES = ("futures", "stock", "ETF", "bond", "other")
SERIES = ("price", "return")
BASES = ("total", "price")
FREQUENCIES = {"daily": 4, "weekly": 10, "monthly": 35}          # calendar days that count as a gap beyond
UNITS = ("percent", "decimal")
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")


class Refused(ValueError):
    pass


@dataclass
class Declared:
    slug: str
    name: str
    instrument_type: str
    series: str
    basis: str
    frequency: str
    currency: str
    close_tz: str
    return_unit: str | None = None

    def check(self) -> None:
        if not SLUG.match(self.slug):
            raise Refused(f"slug {self.slug!r}: lowercase letters, digits and hyphens only")
        for name, value, allowed in (("instrument_type", self.instrument_type, TYPES), ("series", self.series, SERIES),
                                     ("basis", self.basis, BASES), ("frequency", self.frequency, tuple(FREQUENCIES))):
            if value not in allowed:
                raise Refused(f"{name} {value!r} is not one of {', '.join(allowed)}")
        if not re.match(r"^[A-Z]{3}$", self.currency or ""):
            raise Refused(f"currency {self.currency!r} is not a three-letter code")
        try:
            ZoneInfo(self.close_tz)
        except (ZoneInfoNotFoundError, ValueError, TypeError):
            raise Refused(f"close_tz {self.close_tz!r} is not a time zone name") from None
        if self.series == "return" and self.return_unit not in UNITS:
            raise Refused(f"return_unit {self.return_unit!r} is not percent or decimal (a return series needs it)")


@dataclass
class Instrument:
    declared: Declared
    dates: list[dt.date]
    returns: list[float]                       # decimal returns, from the second date for a price series
    gaps: list[tuple[str, str]] = field(default_factory=list)

    @property
    def excess_return(self) -> bool:
        return self.declared.instrument_type == "futures"

    def to_json(self) -> dict:
        d = self.declared
        return {**d.__dict__, "dates": [x.isoformat() for x in self.dates], "returns": self.returns,
                "gaps": self.gaps, "excess_return": self.excess_return,
                "excess_note": ("futures: already an excess return (no funding)" if self.excess_return else
                                "factor regressions use the return minus the risk-free rate (Section 5), stated per series")}


def parse(text: str, declared: Declared) -> Instrument:
    """The CSV text -> an Instrument, or Refused with the reason. Decision 197(9): read by the import page's parser
    (imports.parse_table, strict: the first refused row refuses the file); the declared fields and the refusals'
    wording are this command's own."""
    declared.check()
    from . import imports
    header = text.splitlines()[0].split(",") if text.strip() else []
    if len(header) < 2:
        raise Refused("needs a date column and one value column")
    dcol, vcol = header[0].strip(), header[1].strip()
    settings = {"delimiter": ",", "date_column": dcol, "date_format": "ymd", "value_column": vcol,
                "input": declared.series, "unit": declared.return_unit or "decimal", "frequency": declared.frequency,
                "currency": "USD"}
    try:
        t = imports.parse_table(text.encode("utf-8"), settings, strict=True, month_end=False)
    except imports.ImportError_ as exc:
        r = getattr(exc, "refusal", None)
        if r is None:
            if "date column" in str(exc):
                raise Refused(f"column {dcol!r}: dates are not YYYY-MM-DD") from None
            raise Refused(str(exc)) from None
        raise Refused({"date": f"column {dcol!r}: dates are not YYYY-MM-DD",
                       "number": f"column {vcol!r}: a non-numeric value on {r['date']}",
                       "duplicate": f"duplicate date {r['date']}",
                       "price": f"a non-positive price on {r['date']}",
                       "return": f"a return at or below −100% on {r['date']}"}[r["kind"]]) from None
    if declared.series == "price":
        dates = [dt.date.fromisoformat(d) for d in t["prices"]["dates"]]     # the prices' dates, as stored before
    else:
        dates = [dt.date.fromisoformat(d) for d in t["dates"]]
    gaps = [(g["from"], g["to"]) for g in t["gaps"]]
    return Instrument(declared=declared, dates=dates, returns=list(t["returns"]), gaps=gaps)


def import_file(path: Path, declared: Declared, out_dir: Path | None = None, write: bool = True) -> Instrument:
    inst = parse(Path(path).read_text(encoding="utf-8-sig"), declared)
    if write:
        from .update import write_files
        out_dir = Path(out_dir or OUT_DIR)                       # resolved at call time (tests point it elsewhere)
        out_dir.mkdir(parents=True, exist_ok=True)
        write_files([(out_dir / f"{declared.slug}.json", json.dumps(inst.to_json()).encode("utf-8"))])
    return inst
