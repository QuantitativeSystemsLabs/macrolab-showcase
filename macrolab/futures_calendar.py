"""Lab 3, L3-0: the expiry and roll table per futures root (decision 115(2)-(3); blueprint v1.1 §3 L3-0).

The rules, their sources and the guard kinds live in `futures_calendar.json` (verified by Claude Chat on 2026-11-25
against CME's published specifications). This module turns them into dates on a stated approximation of CME's holiday
schedules: weekdays, less US federal holidays other than Columbus Day and Veterans Day (CME trades both), and less Good
Friday (decisions 115(3), 148(1)). Every derived date carries the note "computed on the US federal holidays less Columbus
Day and Veterans Day, plus Good Friday (decision 148(1)); check CME's calendar near holidays". A reference and a guard,
not a trading instruction. The US-published sources keep the full federal set plus Good Friday (`us_holidays`,
`is_us_business_day`, `us_shift`; decision 144).

    last_trade_date(root, year, month)       the contract's last trade day
    first_position_date(root, year, month)   GC and the Treasuries: 2 business days before the 1st business day of the
                                             contract month
    guard_date(root, year, month)            (kind, date) the roll guard checks, or None (ES, NQ)
    contract_for(root, day)                  the front contract on `day` (year, month), by these rules
    family(root)                             a micro root's full-size family (MES -> ES ...)
    last_trade_date_for(code, year, month)   a contract code's last trade day, with the per-code overrides of 119(10)
                                             (MCL: CL's last trade day − 1 business day)
    rule_note(code)                          "rule to verify" for a code whose rule Claude Chat has not confirmed, else ""
    contract(code)                           119(9): family, multiplier (Decimal, USD per point), unit, status, source
"""

from __future__ import annotations

import datetime as dt
import functools
import json
from pathlib import Path

import pandas as pd
from pandas.tseries.holiday import GoodFriday, USFederalHolidayCalendar

TABLE_PATH = Path(__file__).with_name("futures_calendar.json")
TABLE = json.loads(TABLE_PATH.read_text(encoding="utf-8"))
ROOTS = TABLE["roots"]
MICRO = TABLE["micro"]
CALENDAR_NOTE = TABLE["calendar_note"]
CONTRACTS = TABLE["CONTRACTS"]                   # 119(9): one table of contract multipliers, each with its source
CODE_RULES = TABLE["code_rules"]                 # 119(10): per-code expiry overrides
TO_VERIFY = "to verify"
RULE_TO_VERIFY = "rule to verify"
MULTIPLIER_TO_VERIFY = "multiplier to verify"

# The canonical text of each rule kind: the JSON's `last_trade_text` must equal it (no drift between code and citation).
RULE_TEXT = {
    "third_friday": "9:30 a.m. ET on the 3rd Friday of the contract month",
    "cl_25th": ("3 business days before the 25th calendar day of the month before the contract month; if the 25th is "
                "not a business day, 4 business days before the 25th"),
    "third_last_business_day": "the 3rd last business day of the delivery month",
    "fx_two_before_third_wednesday": "9:16 a.m. CT on the 2nd business day before the 3rd Wednesday of the contract month",
    "last_business_day": "the last business day of the contract month",
    "seven_before_last_business_day": "12:01 p.m. CT, 7 business days before the last business day of the contract month",
}
GUARD_KINDS = ("none", "on_or_before_last_trade", "before_first_position_day")


class UnknownRoot(KeyError):
    pass


def family(root: str) -> str:
    """The full-size family of a root (a micro maps to its family, decision 113(2)(a))."""
    r = MICRO.get(root, root)
    if r not in ROOTS:
        raise UnknownRoot(f"unknown futures root {root!r}")
    return r


# ---------------------------------------------------------------------------
# The business-day calendar (decision 115(3))
# ---------------------------------------------------------------------------

# Decision 148(1): CME trades on Columbus Day and Veterans Day (the stored families hold 2025-10-13 and 2025-11-11), so
# the futures calendar drops those two from the US federal set; Good Friday stays a holiday (the years CME opened on it,
# such as 2026-04-03, are covered by the families' own dates, which are the data). The US-published sources (decision
# 144: Treasury, Yahoo, FRED's H.15, Cboe) keep the full federal set plus Good Friday: `us_holidays`, `is_us_business_day`.
CME_OPEN_FEDERAL = ("Columbus Day", "Veterans Day")


@functools.lru_cache(maxsize=None)
def _federal(year: int) -> tuple[tuple[dt.date, str], ...]:
    start, end = pd.Timestamp(year, 1, 1), pd.Timestamp(year, 12, 31)
    out = []
    for rule in USFederalHolidayCalendar().rules:
        out += [(d.date(), rule.name) for d in rule.dates(start, end, return_name=False)]
    return tuple(out)


@functools.lru_cache(maxsize=None)
def us_holidays(year: int) -> frozenset[dt.date]:
    """US federal holidays (as observed) plus Good Friday, for one year: the US-published sources' calendar (144)."""
    start, end = pd.Timestamp(year, 1, 1), pd.Timestamp(year, 12, 31)
    gf = {d.date() for d in GoodFriday.dates(start, end)}
    return frozenset({d for d, _ in _federal(year)} | gf)


@functools.lru_cache(maxsize=None)
def holidays(year: int) -> frozenset[dt.date]:
    """The futures calendar (148(1)): US federal holidays (as observed) less Columbus Day and Veterans Day, plus Good
    Friday, for one year."""
    start, end = pd.Timestamp(year, 1, 1), pd.Timestamp(year, 12, 31)
    gf = {d.date() for d in GoodFriday.dates(start, end)}
    return frozenset({d for d, name in _federal(year) if name not in CME_OPEN_FEDERAL} | gf)


def is_business_day(day: dt.date) -> bool:
    return day.weekday() < 5 and day not in holidays(day.year)


def is_us_business_day(day: dt.date) -> bool:
    """A business day on the US-published sources' calendar (federal holidays plus Good Friday; decision 144)."""
    return day.weekday() < 5 and day not in us_holidays(day.year)


def us_shift(day: dt.date, n: int) -> dt.date:
    """`shift` on the US-published sources' calendar."""
    step = 1 if n > 0 else -1
    d, left = day, abs(n)
    while left:
        d += dt.timedelta(days=step)
        if is_us_business_day(d):
            left -= 1
    return d


@functools.lru_cache(maxsize=None)
def business_days(year: int) -> tuple[dt.date, ...]:
    """Every business day of the year on the stated calendar."""
    d, out = dt.date(year, 1, 1), []
    while d.year == year:
        if is_business_day(d):
            out.append(d)
        d += dt.timedelta(days=1)
    return tuple(out)


def first_business_day(year: int, month: int) -> dt.date:
    """The month's first business day on this calendar (decision 160(1): Lab 1's first-month rule)."""
    d = dt.date(year, month, 1)
    while not is_business_day(d):
        d += dt.timedelta(days=1)
    return d


def shift(day: dt.date, n: int) -> dt.date:
    """The n-th business day after (n > 0) or before (n < 0) `day`, not counting `day` itself."""
    step = 1 if n > 0 else -1
    d, left = day, abs(n)
    while left:
        d += dt.timedelta(days=step)
        if is_business_day(d):
            left -= 1
    return d


def _month_days(year: int, month: int) -> list[dt.date]:
    return [d for d in business_days(year) if d.month == month]


def _weekday_n(year: int, month: int, weekday: int, n: int) -> dt.date:
    d = dt.date(year, month, 1)
    d += dt.timedelta(days=(weekday - d.weekday()) % 7)
    return d + dt.timedelta(weeks=n - 1)


# ---------------------------------------------------------------------------
# The rules
# ---------------------------------------------------------------------------

def _check(root: str, month: int) -> dict:
    r = ROOTS[family(root)]
    if month not in r["listed_months"]:
        raise ValueError(f"{root}: month {month} is not a listed contract month")
    return r


def last_trade_date(root: str, year: int, month: int) -> dt.date:
    """The contract's last trade day (decision 115(2))."""
    r = _check(root, month)
    rule = r["last_trade_rule"]
    if rule == "third_friday":
        return _weekday_n(year, month, 4, 3)
    if rule == "cl_25th":
        py, pm = (year - 1, 12) if month == 1 else (year, month - 1)
        d25 = dt.date(py, pm, 25)
        return shift(d25, -3 if is_business_day(d25) else -4)
    if rule == "third_last_business_day":
        return _month_days(year, month)[-3]
    if rule == "fx_two_before_third_wednesday":
        return shift(_weekday_n(year, month, 2, 3), -2)
    if rule == "last_business_day":
        return _month_days(year, month)[-1]
    if rule == "seven_before_last_business_day":
        return shift(_month_days(year, month)[-1], -7)
    raise ValueError(f"unknown rule {rule!r}")


def last_trade_date_for(code: str, year: int, month: int) -> dt.date:
    """A contract code's last trade day: its family's rule, with the per-code overrides of 119(10)."""
    fam = family(code)
    d = last_trade_date(fam, year, month)
    rule = CODE_RULES.get(code, {}).get("rule", "family")
    if rule == "family":
        return d
    if rule == "family_minus_one_business_day":
        return shift(d, -1)
    raise ValueError(f"unknown code rule {rule!r} for {code}")


def rule_note(code: str) -> str:
    """'rule to verify' for a code whose expiry rule is not yet confirmed (119(10)), else ''."""
    return RULE_TO_VERIFY if CODE_RULES.get(code, {}).get("status") == TO_VERIFY else ""


def contract(code: str) -> dict:
    """119(9): the contract's family, multiplier (Decimal, USD per point), unit, status, source and note."""
    from decimal import Decimal
    c = CONTRACTS.get(code)
    if c is None:
        raise UnknownRoot(f"unknown contract code {code!r} (codes: {', '.join(CONTRACTS)})")
    return {**c, "code": code, "multiplier": Decimal(c["multiplier"]),
            "note": MULTIPLIER_TO_VERIFY if c["status"] == TO_VERIFY else ""}


def first_position_date(root: str, year: int, month: int) -> dt.date | None:
    """GC and the Treasuries: 2 business days before the 1st business day of the contract month; None otherwise."""
    r = _check(root, month)
    if r["guard"] != "before_first_position_day":
        return None
    return shift(_month_days(year, month)[0], -2)


def guard_date(root: str, year: int, month: int) -> tuple[str, dt.date] | None:
    """The roll guard for a contract: ("before_first_position_day", date): the old contract's last day must be strictly
    before it; ("on_or_before_last_trade", date): on or before it; None for financially settled roots."""
    r = _check(root, month)
    kind = r["guard"]
    if kind == "none":
        return None
    if kind == "before_first_position_day":
        return kind, first_position_date(root, year, month)
    return kind, last_trade_date(root, year, month)


def guard_ok(kind: str, guard: dt.date, last_day_held: dt.date) -> bool:
    return last_day_held < guard if kind == "before_first_position_day" else last_day_held <= guard


def days_past(guard: dt.date, last_day_held: dt.date, kind: str) -> int:
    """Business days the old contract was held past the guard (0 when the guard passes)."""
    if guard_ok(kind, guard, last_day_held):
        return 0
    n, d = (1, guard) if kind == "before_first_position_day" else (0, guard)
    while d < last_day_held:
        d = shift(d, 1)
        n += 1
    return n


def contract_months(root: str) -> list[int]:
    """The months the root's continuous series rolls through: GC's active months, else the listed months."""
    r = ROOTS[family(root)]
    return r.get("active_months", r["listed_months"])


def contract_for(root: str, day: dt.date) -> tuple[int, int]:
    """The front contract on `day`: the earliest of the root's contract months whose last trade day is on or after
    `day`. Used for the micro mapping and to derive `last_trade_date` for a held contract (decision 115(2))."""
    months = contract_months(root)
    y = day.year
    for yy in (y, y + 1, y + 2):
        for m in months:
            if last_trade_date(root, yy, m) >= day:
                return yy, m
    raise ValueError(f"no contract found for {root} on {day}")


def previous_contract(root: str, year: int, month: int) -> tuple[int, int]:
    months = contract_months(root)
    i = months.index(month)
    return (year, months[i - 1]) if i > 0 else (year - 1, months[-1])
