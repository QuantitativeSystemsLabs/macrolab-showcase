"""Federal Reserve Bank of New York, Markets Data API: Effective Federal Funds Rate (EFFR) with the FOMC target
(decisions 75, 76; Stage 2b-2). Replaces FRED's DFEDTARL, DFEDTARU, DFF and, from 2000-07-03, DFEDTAR.

Verified on 22 November 2026 (2b-1 probe): records from 2000-07-03; to 2008-12-15 only `targetRateFrom` (the single
target); from 2008-12-16 `targetRateFrom` and `targetRateTo` (the range); `percentRate` equals FRED's DFF on every
New York Fed business day except one record dated Sunday 2003-07-20 that repeats Monday's value.

Rules (decision 76): weekend records are dropped and logged (MacroLab's business days are weekdays, decision 50);
calendar days strictly between two consecutive records take the earlier record's values (this reproduces DFF, which
has a value every calendar day); nothing is carried past the newest record.
"""

from __future__ import annotations

import datetime as dt
import json

import pandas as pd

API = "https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json?startDate={start}&endDate={end}"
FIRST_DATE = dt.date(2000, 7, 3)          # the API's first EFFR record (2b-1 probe)
RANGE_FROM = dt.date(2008, 12, 16)        # targetRateTo present from here
FULL_HISTORY_YEARS = 9                    # one request covered 2000-07-03 to 2008-12-31 (2,137 records) in 2b-1
SOURCE = ("Federal Reserve Bank of New York, Markets Data API: Effective Federal Funds Rate (EFFR), with the FOMC "
          "target range")
CREDIT = ("Source: Federal Reserve Bank of New York. The EFFR is subject to the Terms of Use posted at "
          "newyorkfed.org. The New York Fed is not responsible for publication of the EFFR by MacroLab.")
UNITS = "percent per annum, as published"
STATIC_LABEL = "FRED DFF / DFEDTAR, static (before the New York Fed API's first date)"


class NyFedError(RuntimeError):
    pass


def url(start: dt.date, end: dt.date) -> str:
    return API.format(start=start.isoformat(), end=end.isoformat())


def windows(start: dt.date, end: dt.date, years: int = FULL_HISTORY_YEARS) -> list[tuple[dt.date, dt.date]]:
    """Consecutive date windows of at most `years` calendar years covering start..end (the full-history requests)."""
    out, a = [], start
    while a <= end:
        b = min(dt.date(a.year + years, a.month, a.day) - dt.timedelta(days=1), end)
        out.append((a, b))
        a = b + dt.timedelta(days=1)
    return out


def parse(text: str) -> tuple[pd.DataFrame, list[str]]:
    """The API's JSON -> (business-day records indexed by date: effective, target_from, target_to, revised;
    the weekend dates dropped)."""
    try:
        recs = json.loads(text)["refRates"]
    except (ValueError, KeyError, TypeError) as exc:
        raise NyFedError(f"not an EFFR answer ({type(exc).__name__})") from None
    rows, dropped = {}, []
    for r in recs:
        if r.get("type") != "EFFR":
            continue
        d = pd.Timestamp(r["effectiveDate"])
        if d.day_of_week >= 5:
            dropped.append(d.strftime("%Y-%m-%d"))
            continue
        rows[d] = {"effective": r.get("percentRate"), "target_from": r.get("targetRateFrom"),
                   "target_to": r.get("targetRateTo"), "revised": r.get("revisionIndicator") == "r"}
    df = pd.DataFrame.from_dict(rows, orient="index", columns=["effective", "target_from", "target_to", "revised"])
    df.index = pd.DatetimeIndex(df.index, name="date")
    return df.sort_index(), sorted(set(dropped))


def calendar(records: pd.DataFrame) -> dict[str, pd.Series]:
    """Calendar-day series from business-day records, carried only between records (never past the newest):
    DFF (effective), DFEDTARL / DFEDTARU (the range, where both bounds are published) and DFEDTAR (the single target,
    where only targetRateFrom is published)."""
    if records.empty:
        return {k: pd.Series(dtype=float) for k in ("DFF", "DFEDTARL", "DFEDTARU", "DFEDTAR")}

    def carry(s: pd.Series) -> pd.Series:
        s = s.dropna().astype(float)
        if s.empty:
            return s
        days = pd.date_range(s.index[0], s.index[-1], freq="D", name="date")
        return s.reindex(days).ffill()

    both = records["target_to"].notna() & records["target_from"].notna()
    single = records["target_from"].notna() & records["target_to"].isna()
    return {"DFF": carry(records["effective"]),
            "DFEDTARL": carry(records.loc[both, "target_from"]),
            "DFEDTARU": carry(records.loc[both, "target_to"]),
            "DFEDTAR": carry(records.loc[single, "target_from"])}
