"""Page data for the tear sheet (Milestone 3a).

This module only selects, groups and labels data. It contains no formulas: every number it
returns comes from `stats` (the single source of truth) or `factors` (data alignment and the
risk-free rules). See build spec Section 9, "3a view rules", for the decisions applied here.

Views:
- "daily": daily series only, P = 252, one 252-day window at a time (or the full history).
- "monthly": P = 12, always the full history. A daily fund's months are compounded from its
  daily returns; a month whose daily returns are not all present (the current month, or a
  first month that began after the month's first trading day) is shown greyed and left out of
  every metric.
"""

from __future__ import annotations

import calendar
import math
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from . import factors as fx
from . import series as sr
from . import stats

WINDOW = 252  # trading days per daily window (spec Section 4.2)
SMALL_MONTHLY_N = 36  # below this, monthly results are indicative only (spec Section 6)
SMALL_DOWN_PERIODS = 30  # Sortino down-period warning (spec Section 5)
SMALL_SKEW_N = 60  # skewness and kurtosis estimates are unstable below this (shown as a warning)
MIN_WINDOW_N = 12  # decision 92(4): a chosen period with fewer observations is refused
SMALL_DAILY_N = 60  # decision 92(4), Section 4.3: below this, daily results are indicative only
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
VEHICLE_LABEL = {
    "mutual_fund": "Mutual fund",
    "etf": "ETF (exchange-traded fund)",
    "hedge_fund": "Hedge fund",
    "listed_feeder": "Listed feeder",
    "synthetic": "SYNTHETIC series (module D; not a fund)",
    "imported": "Imported series (the user's own file)",
    "index": "Index (CRSP via Kenneth R. French's Data Library; not a fund)",
    "stock": "Stock (TradingView export; not a fund)",
}
# Decision 191(1.2): a stock's source is named by its provenance, not its vehicle.
STOCK_LABEL = {"yahoo_equity": "Stock (Yahoo adjusted close)", "tradingview_export": "Stock (TradingView export)"}


def vehicle_label(s: dict) -> str:
    """The tear sheet's vehicle label; for a stock, by provenance (191(1.2))."""
    if s.get("vehicle") == "stock" and s.get("provenance") in STOCK_LABEL:
        return STOCK_LABEL[s["provenance"]]
    return VEHICLE_LABEL.get(s["vehicle"], s["vehicle"])


class TearsheetError(ValueError):
    """A request the series cannot answer (wrong view or unknown window). Maps to HTTP 400."""


# ---------------------------------------------------------------------------
# Data on disk (read once per server run)
# ---------------------------------------------------------------------------

@lru_cache(maxsize=None)
def _spy_closes(factors_dir: Path) -> pd.Series:
    return fx.load_factor("spy", factors_dir)["adj_close"].dropna()


@lru_cache(maxsize=None)
def _spy_monthly(factors_dir: Path) -> pd.DataFrame:
    df = fx.load_factor("spy_monthly", factors_dir)
    df["complete"] = df["complete"].astype(str).str.lower() == "true"
    return df


def clear_cache() -> None:
    _spy_closes.cache_clear()
    _spy_monthly.cache_clear()


def _iso(d) -> str:
    return pd.Timestamp(d).strftime("%Y-%m-%d")


def _num(x) -> float | None:
    """JSON-safe float: NaN and infinities become null."""
    if x is None:
        return None
    x = float(x)
    return x if math.isfinite(x) else None


# ---------------------------------------------------------------------------
# Series list
# ---------------------------------------------------------------------------

def views_for(s: dict) -> list[str]:
    return ["daily", "monthly"] if s["frequency"] == "daily" else ["monthly"]


def _bench(slug: str) -> dict | None:
    """The benchmark block of a series (decision 163's ETFs, decision 164's US total market), else None."""
    return sr.BENCHMARKS.get(slug) or sr.FRENCH_BENCHMARKS.get(slug)


def _risk_free(slug: str, dates, frequency: str, factors_dir) -> np.ndarray:
    """Section 5's per-period T-bill (DTB3); for the US total market (decision 164), French's own one-month T-bill
    from the 3-factor files, the only T-bill series covering its history from 1926 (DTB3 starts in 1954)."""
    if slug in sr.FRENCH_BENCHMARKS:
        from . import french
        if frequency == "daily":
            return french.load("ff3_daily", factors_dir)["rf"].reindex(pd.DatetimeIndex(dates)).to_numpy(dtype=float)
        return french.monthly_values("ff3_monthly", "rf", dates, factors_dir)[0]
    try:
        return fx.risk_free_for(dates, frequency, factors_dir)
    except fx.RiskFreeMissing as exc:                           # decision 212: refused in words, never a 500
        raise TearsheetError(str(exc)) from None


def series_list(series_dir: Path = sr.SERIES_DIR, synthetic: bool = False) -> list[dict[str, Any]]:
    """The real series (data/series/), or with `synthetic` the module D series (data/synthetic/, decision 80(7))."""
    out = []
    folder = Path(sr.SYNTHETIC_DIR) if synthetic else Path(series_dir)
    for slug in (sr.list_synthetic(folder) if synthetic else sr.list_slugs(series_dir)):
        s = sr.load(slug, folder)
        rows = s["returns"]
        out.append({
            "slug": slug, "name": s["name"], "track": s["track"], "frequency": s["frequency"],
            "vehicle": s["vehicle"], "provenance": s["provenance"],
            "first_date": rows[0]["date"], "last_date": rows[-1]["date"], "n": len(rows),
            "views": views_for(s),
            # decisions 163, 164; 186(2): a stock by its vehicle, never by its slug
            "group": ("stock" if s["vehicle"] == "stock" and not synthetic
                      else "benchmark" if _bench(slug) and not synthetic else "fund"),
            **({"benchmark": _bench(slug)} if _bench(slug) and not synthetic else {}),
        })
    return out


# ---------------------------------------------------------------------------
# Daily windows (decision 2)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Window:
    id: str  # "latest", "full", or the block's end date
    start: int  # first row (index into the full series)
    stop: int  # one past the last row


def window_blocks(n: int) -> list[tuple[int, int]]:
    """Non-overlapping 252-row blocks counted back from the last row, newest first.

    Each block holds exactly 252 rows; older leftover rows (fewer than 252) form no block.
    """
    return [(n - WINDOW * (k + 1), n - WINDOW * k) for k in range(n // WINDOW)]


def resolve_window(dates: list[str], window: str) -> tuple[Window, list[dict[str, Any]]]:
    n = len(dates)
    blocks = window_blocks(n)
    choices: list[dict[str, Any]] = []
    if blocks:
        a, b = blocks[0]
        choices.append({"id": "latest", "label": f"Latest {WINDOW} days (to {dates[b - 1]})", "start": dates[a],
                        "end": dates[b - 1], "n": b - a})
    choices.append({"id": "full", "label": f"Full history (from {dates[0]})", "start": dates[0],
                    "end": dates[-1], "n": n})
    for a, b in blocks[1:]:
        choices.append({"id": dates[b - 1], "label": f"{WINDOW} days to {dates[b - 1]}",
                        "start": dates[a], "end": dates[b - 1], "n": b - a})

    if window == "latest" and blocks:
        return Window("latest", *blocks[0]), choices
    if window in ("full", "latest"):  # "latest" on a series shorter than 252 rows = everything
        return Window("full", 0, n), choices
    for a, b in blocks[1:]:
        if dates[b - 1] == window:
            return Window(window, a, b), choices
    if blocks and dates[blocks[0][1] - 1] == window:
        return Window("latest", *blocks[0]), choices
    raise TearsheetError(f"window {window!r} is not 'latest', 'full' or the end date of a {WINDOW}-day block")


# ---------------------------------------------------------------------------
# A chosen period (decision 92(4)): one window, applied to the returns before anything is computed
# ---------------------------------------------------------------------------

def parse_bound(text: str | None, end: bool) -> pd.Timestamp | None:
    """'YYYY-MM' (the month's first or, for an end, last day) or 'YYYY-MM-DD'; None when absent."""
    if text is None or text == "":
        return None
    try:
        if len(text) == 7:
            p = pd.Period(text, "M")
            return (p.to_timestamp(how="end") if end else p.to_timestamp(how="start")).normalize()
        if len(text) == 10:
            return pd.Timestamp(date.fromisoformat(text))
    except ValueError:
        pass
    raise TearsheetError(f"period bound {text!r} must be YYYY-MM or YYYY-MM-DD")


def period_bounds(start: str | None, end: str | None, first: pd.Timestamp, last: pd.Timestamp,
                  monthly: bool) -> tuple[pd.Timestamp, pd.Timestamp, list[str]]:
    """The chosen period snapped to the data: an end before the start is swapped and bounds outside the data are
    moved to its first or last observation, each with a note (decision 92(4))."""
    notes: list[str] = []
    lo = parse_bound(start, end=False) if start else first
    hi = parse_bound(end, end=True) if end else last
    if lo > hi:
        lo, hi = parse_bound(end, end=False) if end else first, parse_bound(start, end=True) if start else last
        notes.append("The end came before the start; the two were swapped.")
    fmt = (lambda t: t.strftime("%Y-%m")) if monthly else (lambda t: t.strftime("%Y-%m-%d"))
    if lo < first:
        notes.append(f"The start was before the first observation; moved to {fmt(first)}.")
        lo = first
    if hi > last:
        notes.append(f"The end was after the last observation; moved to {fmt(last)}.")
        hi = last
    return lo, hi, notes


def _min_check(n: int, unit: str) -> None:
    if n < MIN_WINDOW_N:
        raise TearsheetError(f"This period holds {n} {unit}; at least {MIN_WINDOW_N} are needed. Choose a longer one.")


# ---------------------------------------------------------------------------
# Month coverage (decision 1)
# ---------------------------------------------------------------------------

def _previous_market_day(d: pd.Timestamp, calendar_idx: pd.DatetimeIndex) -> pd.Timestamp | None:
    before = calendar_idx[calendar_idx < d]
    return before[-1] if len(before) else None


def month_coverage(dates: pd.DatetimeIndex, spy_calendar: pd.DatetimeIndex, as_of: date,
                   rows_are_returns: bool = False) -> dict[pd.Period, dict]:
    """For a daily series: is each calendar month's set of daily returns complete?

    A month is complete when (a) its first return's interval starts in an earlier month, i.e.
    the return from the previous month-end close is present, and (b) the month has ended by
    the retrieval date (or later returns exist). Returns {month: {"complete", "reason"}}.
    """
    months = dates.to_period("M")
    out: dict[pd.Period, dict] = {}
    unique = months.unique()
    for i, m in enumerate(unique):
        idx = np.flatnonzero(months == m)
        first = idx[0]
        prev = dates[first - 1] if first > 0 else _previous_market_day(dates[first], spy_calendar)
        reason = None
        # decision 164: a series whose first row is already a whole day's return (French's daily Mkt from 1926-07-01)
        # has its first month complete when that row is the month's first trading day of its own record
        if rows_are_returns and i == 0 and dates[first].day <= 3:
            prev = (m - 1).to_timestamp(how="end")
        if prev is None or prev.to_period("M") >= m:
            reason = "starts mid-month (first trading day's return not in the series)"
        elif i == len(unique) - 1 and pd.Timestamp(as_of).to_period("M") <= m:
            reason = f"month in progress (data through {_iso(dates[idx[-1]])})"
        out[m] = {"complete": reason is None, "reason": reason}
    return out


# ---------------------------------------------------------------------------
# Metrics (every number from stats)
# ---------------------------------------------------------------------------

def compute_metrics(r: np.ndarray, rf: np.ndarray, P: int, dates: list[date],
                    spy: np.ndarray, frequency_label: str) -> tuple[dict, list[str], Any]:
    n = len(r)
    warnings: list[str] = []
    dd = stats.drawdowns(r, dates)
    sortino = stats.sortino_ratio(r, rf, P)
    mdd_spell = next((sp for sp in dd.spells if sp.start <= dd.max_drawdown_index <= sp.end), None)
    longest = dd.longest_spell

    ok = ~np.isnan(spy)
    n_overlap = int(ok.sum())
    corr = stats.correlation(r[ok], spy[ok]) if n_overlap >= 3 else math.nan

    metrics = {
        "annualized_return": {
            "label": "Annualized Return", "value": _num(stats.cagr(r, P)), "unit": "pct",
            "basis": "total returns, compounded (CAGR)",
        },
        "sharpe": {
            "label": "Sharpe Ratio", "value": _num(stats.sharpe_ratio(r, rf, P)), "unit": "ratio",
            "basis": "excess returns over the 3-month T-bill; denominator is the annualized "
                     "volatility of excess returns",
        },
        "std_dev": {
            "label": "Std Deviation", "value": _num(stats.annualized_volatility(r, P)), "unit": "pct",
            "basis": "total returns, annualized (s × √P)",
        },
        "max_drawdown": {
            "label": "Max Drawdown", "value": _num(dd.max_drawdown), "unit": "pct",
            "basis": "total returns, wealth from 100",
            "ongoing": bool(mdd_spell.ongoing) if mdd_spell else False,
            "trough_date": _iso(dates[dd.max_drawdown_index]),
            "longest_underwater_periods": longest.periods if longest else 0,
            "longest_underwater_days": longest.calendar_days if longest else 0,
            "longest_underwater_ongoing": bool(longest.ongoing) if longest else False,
        },
        "sortino": {
            "label": "Sortino Ratio", "value": _num(sortino.value), "unit": "ratio",
            "basis": "excess returns over the 3-month T-bill; downside deviation over all N periods",
            "down_periods": sortino.down_periods,
            "small_sample_warning": sortino.small_sample_warning,
        },
        "sp500_corr": {
            "label": "S&P 500 Corr", "value": _num(corr), "unit": "ratio",
            "basis": f"Pearson correlation with SPY total returns, {frequency_label}, same dates",
            "n_overlap": n_overlap,
        },
    }
    # Third row (3b): Adjusted Sortino | Calmar | Skewness / Excess Kurtosis.
    skew = stats.skewness(r) if n >= 3 else math.nan
    kurt = stats.excess_kurtosis(r) if n >= 4 else math.nan
    metrics["adjusted_sortino"] = {
        "label": "Adjusted Sortino", "value": _num(stats.adjusted_sortino(sortino.value)), "unit": "ratio",
        "basis": "Sortino / √2, to sit on roughly the Sharpe scale",
    }
    metrics["calmar"] = {
        "label": "Calmar", "value": _num(stats.calmar_ratio(r, P)), "unit": "ratio",
        "basis": "CAGR / |maximum drawdown|, over the window shown",
    }
    metrics["skew_kurt"] = {
        "label": "Skewness / Excess Kurtosis", "value": _num(skew), "value2": _num(kurt), "unit": "pair",
        "basis": "bias-adjusted sample skewness G1 and excess kurtosis G2, total returns",
        "small_sample_warning": n < SMALL_SKEW_N,
    }
    if sortino.small_sample_warning:
        warnings.append(f"Sortino rests on {sortino.down_periods} down periods (fewer than {SMALL_DOWN_PERIODS}).")
    if n_overlap < n:
        warnings.append(f"S&P 500 correlation uses {n_overlap} of {n} periods (SPY data missing on the rest).")
    return metrics, warnings, dd


# ---------------------------------------------------------------------------
# Study modules A and B (Milestone 4)
# ---------------------------------------------------------------------------

GROUPINGS = {"daily": ("day", "week", "month"), "monthly": ("month", "quarter", "year")}
DEFAULT_GROUPING = {"daily": "month", "monthly": "year"}  # Milestone 4 rule 11


def grouping_labels(dates: pd.DatetimeIndex, frequency_label: str) -> dict[str, list[str]]:
    """One label per period for each grouping (Milestone 4 rules 11 and 12).

    day "2026-03-02" · week = its Monday "2026-03-02" (calendar week Monday to Sunday) · month "2026-03" ·
    quarter "2026-Q1" · year "2026".
    """
    dates = pd.DatetimeIndex(dates)
    make = {
        "day": lambda d: d.strftime("%Y-%m-%d"),
        "week": lambda d: (d - pd.Timedelta(days=d.weekday())).strftime("%Y-%m-%d"),
        "month": lambda d: d.strftime("%Y-%m"),
        "quarter": lambda d: f"{d.year}-Q{(d.month - 1) // 3 + 1}",
        "year": lambda d: d.strftime("%Y"),
    }
    return {name: [make[name](d) for d in dates] for name in GROUPINGS[frequency_label]}


def group_labels(dates: pd.DatetimeIndex, frequency_label: str) -> list[str]:
    """The default grouping's labels: calendar month (daily view) or calendar year (monthly view)."""
    return grouping_labels(dates, frequency_label)[DEFAULT_GROUPING[frequency_label]]


def _group_rows(r: np.ndarray, P: int, labels: list[str]) -> list[dict[str, Any]]:
    """Each group's square area (stats.variance_square_areas) and its run of periods [start, stop)."""
    counts = Counter(labels)
    rows, start = [], 0
    for label, area in stats.variance_square_areas(r, P, labels).items():
        stop = start + counts[label]
        rows.append({"label": label, "area": float(area), "start": start, "stop": stop})
        start = stop
    return rows


def modules(r: np.ndarray, groupings: dict[str, list[str]], P: int, frequency_label: str, q: int) -> dict[str, Any]:
    """Variance squares (module A) and distribution (module B), every number from stats."""
    n = len(r)
    period_areas = stats.variance_square_areas(r, P, list(range(n)))
    default = DEFAULT_GROUPING[frequency_label]
    rows = {name: _group_rows(r, P, labels) for name, labels in groupings.items()}
    group_rows = rows[default]
    var, cvar = stats.historical_var_cvar(r)
    width = stats.choose_bin_width(r, frequency_label)
    k0, counts = stats.histogram(r, width)
    try:
        adjusted = stats.autocorr_adjusted_annual_variance(r, P, q)
    except ValueError:
        adjusted = math.nan
    return {
        "variance": {
            "period_areas": [float(period_areas[i]) for i in range(n)],
            "groups": group_rows,
            "group_unit": default,
            "groupings": rows,
            "grouping_order": list(GROUPINGS[frequency_label]),
            "default_grouping": default,
            "annual_var": float(P * stats.volatility(r) ** 2),
            "adjusted_var": _num(adjusted),
        },
        "distribution": {
            "width": width, "k0": k0, "counts": counts,
            "mean": stats.arithmetic_mean(r), "median": stats.median(r), "sd": stats.volatility(r),
            "var": var, "cvar": cvar,
            "cvar_count": int(np.sum(r <= var)),
            **stats.win_loss(r),
            "small_sample": n < SMALL_MONTHLY_N,
        },
    }


# ---------------------------------------------------------------------------
# Return matrices
# ---------------------------------------------------------------------------

def daily_grid(dates: pd.DatetimeIndex, r: np.ndarray, full_coverage: dict, window_months_full: dict) -> list[dict]:
    """12 × 31 style grid: one row per calendar month in the window (time order), 31 cells."""
    by_date = {d.date(): (float(v), i) for i, (d, v) in enumerate(zip(dates, r))}
    first, last = dates[0].date(), dates[-1].date()
    rows = []
    for m in pd.period_range(dates[0].to_period("M"), dates[-1].to_period("M"), freq="M"):
        ndays = calendar.monthrange(m.year, m.month)[1]
        cells = []
        month_r = []
        for day in range(1, 32):
            if day > ndays:
                cells.append({"day": day, "status": "none"})
                continue
            d = date(m.year, m.month, day)
            if d in by_date:
                v, i = by_date[d]
                cells.append({"day": day, "status": "return", "r": v, "i": i})  # i: row in "series"
                month_r.append(v)
            elif d < first or d > last:
                cells.append({"day": day, "status": "outside"})
            else:
                cells.append({"day": day, "status": "closed"})
        complete = full_coverage[m]["complete"] and window_months_full.get(m, False)
        rows.append({
            "label": f"{MONTHS[m.month - 1]} {m.year}", "year": m.year, "month": m.month,
            "cells": cells, "total": _num(stats.cumulative_return(month_r)) if month_r else None,
            "partial": not complete,
        })
    return rows


def monthly_matrix(months: list[pd.Period], r: list[float], included: list[bool],
                   in_window: list[bool] | None = None) -> list[dict]:
    """YEAR | JAN … DEC | TOTAL. Totals compound the included (complete) months inside the period only.

    Decision 92(4): the whole history is listed; months outside the chosen period are shown greyed ("outside"), not
    counted and not editable. Each row says whether its year lies wholly ("all"), partly or not at all in the period.
    """
    in_window = in_window or [True] * len(months)
    by_year: dict[int, dict[int, tuple[float, bool, bool, int | None]]] = {}
    row = 0  # position among the included months inside the period, i.e. the row in the "series" arrays
    for m, v, inc, win in zip(months, r, included, in_window):
        counted = inc and win
        by_year.setdefault(m.year, {})[m.month] = (v, inc, win, row if counted else None)
        row += int(counted)
    rows = []
    for year in sorted(by_year):
        cells, counted = [], []
        for month in range(1, 13):
            if month in by_year[year]:
                v, inc, win, i = by_year[year][month]
                if not win:
                    cells.append({"month": month, "status": "outside", "r": v})
                elif inc:
                    cells.append({"month": month, "status": "return", "r": v, "i": i})
                    counted.append(v)
                else:
                    cells.append({"month": month, "status": "partial", "r": v})
            else:
                cells.append({"month": month, "status": "empty"})
        present = [by_year[year][m][2] for m in by_year[year]]
        rows.append({
            "year": year, "cells": cells, "months_counted": len(counted),
            "total": _num(stats.cumulative_return(counted)) if counted else None,
            "window": "all" if all(present) else "none" if not any(present) else "part",
        })
    return rows


# ---------------------------------------------------------------------------
# The tear sheet
# ---------------------------------------------------------------------------

def rolling12_block(s: dict, all_dates: pd.DatetimeIndex, all_r: np.ndarray, spy_closes: pd.Series,
                    as_of_retrieved: date, ends_in: list[str], row_month: list[str | None], factors_dir: Path,
                    bench: str | None = None) -> dict[str, Any]:
    """Decision 181: the rolling 12-month total returns, monthly basis, compounded, no risk-free rate. The monthly
    returns are the full history's complete months (a daily fund's compounded from its daily returns, as the monthly
    view builds them; a month in progress or one starting mid-month is no month); the windows kept are those whose end
    month is in `ends_in` (the selected period's months). `row_month` maps each row of the series block to the month
    an edit of it changes (None when the window holds only part of that month), for the browser's recomputation."""
    if s["frequency"] == "daily":
        coverage = month_coverage(all_dates, spy_closes.index, as_of_retrieved, s["provenance"] == "french_library")
        periods = all_dates.to_period("M")
        months, vals = [], []
        for m in periods.unique():
            months.append(str(m))
            vals.append(float(stats.cumulative_return(all_r[periods == m])) if coverage[m]["complete"] else None)
    else:
        months = [str(m) for m in all_dates.to_period("M")]
        vals = [float(v) for v in all_r]
    keep = set(ends_in)
    est = list(s.get("estimated_periods") or [])
    windows = stats.mark_estimated([w for w in stats.rolling_compound(months, vals, 12) if w["end"] in keep], est)
    out = {"basis": "monthly", "k": 12, "months": months, "r": vals, "ends_in": list(ends_in), "row_month": row_month,
           "dates": [w["end"] for w in windows], "values": [w["value"] for w in windows],
           "windows": [{"start": w["start"], "end": w["end"], "estimated": w["estimated"],
                        "estimated_months": w["estimated_months"]} for w in windows],
           "estimated_periods": est, "summary": stats.rolling_summary(windows)}
    if bench == "spy":
        spy = _spy_monthly(Path(factors_dir))
        sm = [str(m) for m in spy.index.to_period("M")]
        sv = [float(v) if c else None for v, c in zip(spy["r"], spy["complete"])]
        by = {w["end"]: w["value"] for w in stats.rolling_compound(sm, sv, 12)}
        out["bench"] = {"id": "spy", "label": "SPY (S&P 500 ETF, total return, compounded from daily)",
                        "values": [by.get(d) for d in out["dates"]]}
    return out


def tearsheet(slug: str, view: str | None = None, window: str = "latest",
              series_dir: Path = sr.SERIES_DIR, factors_dir: Path = sr.FACTORS_DIR,
              start: str | None = None, end: str | None = None, bench: str | None = None) -> dict[str, Any]:
    """The tear sheet for a series. `start` / `end` (decision 92(4)) choose a period, 'YYYY-MM' or 'YYYY-MM-DD'; when
    either is given it replaces the 252-day `window` preset, and it is applied once, to the returns, before any
    statistic, chart, module, matrix total or regression is computed."""
    custom = bool(start or end)
    period_notes: list[str] = []
    s = sr.load(slug, series_dir)
    views = views_for(s)
    view = view or views[0]
    if view not in ("daily", "monthly"):
        raise TearsheetError(f"view {view!r} must be 'daily' or 'monthly'")
    if view not in views:
        raise TearsheetError(f"{slug} is a {s['frequency']} series; it has no daily view")

    all_dates = pd.DatetimeIndex([row["date"] for row in s["returns"]])
    all_r = np.array([row["r"] for row in s["returns"]], dtype=float)
    as_of_retrieved = date.fromisoformat(s["retrieved_utc"][:10])
    spy_closes = _spy_closes(Path(factors_dir))

    notes = [
        "Daily figures annualize with P = 252 and monthly figures with P = 12. They are shown as "
        "computed, not reconciled, so the two views differ by sampling frequency.",
    ]
    excluded: list[dict[str, str]] = []

    if view == "daily":
        P = stats.PERIODS_PER_YEAR["daily"]
        date_strs = [row["date"] for row in s["returns"]]
        win, choices = resolve_window(date_strs, "full" if custom else window)
        if custom:
            lo, hi, period_notes = period_bounds(start, end, all_dates[0], all_dates[-1], monthly=False)
            a = int(all_dates.searchsorted(lo, side="left"))
            b = int(all_dates.searchsorted(hi, side="right"))
            _min_check(b - a, "trading days")
            win = Window("custom", a, b)
        sel = slice(win.start, win.stop)
        dates, r = all_dates[sel], all_r[sel]
        rf = _risk_free(slug, dates, "daily", factors_dir)
        # The date the window's first return is measured from: the fund's own previous date (the row
        # before the window), or the market day before the series' first return (Milestone 5 decision 16).
        if win.start > 0:
            start_date = all_dates[win.start - 1]
        else:
            start_date = _previous_market_day(dates[0], spy_closes.index) or dates[0]
        spy = fx.align_price_factor(spy_closes, dates, first_start=start_date).to_numpy()
        metric_dates = [d.date() for d in dates]
        metrics, warnings, dd = compute_metrics(r, rf, P, metric_dates, spy, "daily")
        coverage = month_coverage(all_dates, spy_closes.index, as_of_retrieved, s["provenance"] == "french_library")
        # A month is whole inside the window when the window holds all of the series' rows for it.
        all_months, months_in_window = all_dates.to_period("M"), dates.to_period("M")
        window_months_full = {
            m: int((all_months == m).sum()) == int((months_in_window == m).sum())
            for m in months_in_window.unique()
        }
        matrix = {"kind": "daily", "columns": list(range(1, 32)),
                  "rows": daily_grid(dates, r, coverage, window_months_full)}
        month_last = pd.Series(all_dates, index=all_dates).groupby(all_months).max()
        ends_in = [str(m) for m in months_in_window.unique() if dates[0] <= month_last[m] <= dates[-1]]
        row_month = [str(m) if window_months_full[m] and coverage[m]["complete"] else None for m in months_in_window]
        if win.id not in ("full", "custom") and win.stop - win.start < WINDOW:
            warnings.append(f"This window holds only {win.stop - win.start} trading days.")
        if len(r) < SMALL_DAILY_N:
            warnings.insert(0, f"Only {len(r)} daily observations (fewer than {SMALL_DAILY_N}): "
                               "treat these figures as indicative only.")
        window_info = {"id": win.id, "start": _iso(dates[0]), "end": _iso(dates[-1]), "n": len(r),
                       "custom": custom, "from": _iso(dates[0]) if custom else None,
                       "to": _iso(dates[-1]) if custom else None}
        frequency_label = "daily"
    else:
        P = stats.PERIODS_PER_YEAR["monthly"]
        choices = [{"id": "full", "label": "Full history", "start": _iso(all_dates[0]),
                    "end": _iso(all_dates[-1]), "n": None}]
        if s["frequency"] == "daily":
            coverage = month_coverage(all_dates, spy_closes.index, as_of_retrieved, s["provenance"] == "french_library")
            periods = all_dates.to_period("M")
            months, month_r, included, month_end_dates = [], [], [], []
            for m in periods.unique():
                mask = periods == m
                months.append(m)
                month_r.append(stats.cumulative_return(all_r[mask]))
                included.append(coverage[m]["complete"])
                month_end_dates.append(m.to_timestamp(how="end").normalize())
                if not coverage[m]["complete"]:
                    excluded.append({"period": f"{MONTHS[m.month - 1]} {m.year}", "reason": coverage[m]["reason"]})
            notes.append("Monthly returns are compounded from the fund's daily returns, "
                         "∏(1 + r_d) − 1 within each calendar month.")
        else:
            months = list(all_dates.to_period("M"))
            month_r = list(all_r)
            included = [True] * len(months)
            month_end_dates = list(all_dates)

        in_window = [True] * len(months)
        if custom:
            lo, hi, period_notes = period_bounds(start, end, months[0].to_timestamp(how="start"),
                                                 months[-1].to_timestamp(how="end").normalize(), monthly=True)
            lo_m, hi_m = lo.to_period("M"), hi.to_period("M")
            in_window = [lo_m <= m <= hi_m for m in months]
        inc = np.array(included) & np.array(in_window)
        dates = pd.DatetimeIndex(month_end_dates)[inc]
        r = np.array(month_r)[inc]
        if custom:
            _min_check(len(r), "complete months")
        if len(r) < 2:
            raise TearsheetError(f"{slug} has fewer than 2 complete months")
        rf = _risk_free(slug, dates, "monthly", factors_dir)
        spy = fx.align_monthly(_spy_monthly(Path(factors_dir)), dates).to_numpy()
        metric_dates = [d.date() for d in dates]
        metrics, warnings, dd = compute_metrics(r, rf, P, metric_dates, spy, "monthly (SPY compounded from daily)")
        start_date = (dates[0].to_period("M") - 1).to_timestamp(how="end").normalize()
        matrix = {"kind": "monthly", "columns": MONTHS,
                  "rows": monthly_matrix(months, [float(v) for v in month_r], included, in_window)}
        if len(r) < SMALL_MONTHLY_N:
            warnings.insert(0, f"Only {len(r)} monthly observations (fewer than {SMALL_MONTHLY_N}): "
                               "treat these figures as indicative only.")
        window_info = {"id": "custom" if custom else "full", "start": _iso(dates[0]), "end": _iso(dates[-1]),
                       "n": len(r), "custom": custom,
                       "from": dates[0].strftime("%Y-%m") if custom else None,
                       "to": dates[-1].strftime("%Y-%m") if custom else None}
        frequency_label = "monthly"
        ends_in = [str(d.to_period("M")) for d in dates]
        row_month = list(ends_in)

    growth_dates = [_iso(start_date)] + [_iso(d) for d in dates]
    # The exact inputs behind every metric, so the browser can recompute after an edit (3b rule 1).
    label_sets = grouping_labels(pd.DatetimeIndex(dates), frequency_label)
    groups = label_sets[DEFAULT_GROUPING[frequency_label]]
    series_block = {
        "dates": [_iso(d) for d in dates],
        "groups": groups,
        "group_labels": label_sets,
        "r": [float(v) for v in r],
        "rf": [float(v) for v in rf],
        "spy": [_num(v) for v in spy],
    }
    popup = {
        "tcrit": stats.t_critical(len(r)),  # depends only on N, which edits never change
        "q": stats.AUTOCORR_LAGS[frequency_label],
        "start_date": _iso(start_date),
    }
    return {
        "slug": slug,
        "name": s["name"],
        "track": s["track"],
        "frequency": s["frequency"],
        "vehicle": s["vehicle"],
        "vehicle_label": vehicle_label(s),
        "returns_basis": s["returns_basis"],
        "currency": s["currency"],
        "share_class": s["share_class"],
        "source": s["source"],
        "provenance": s["provenance"],
        # decision 82(4): months the latest source report marks as estimated (later revised), "YYYY-MM"
        "estimated_periods": list(s.get("estimated_periods") or []),
        # decision 83(3): decimals the source prints (monthly matrix cells use them); None = the default one decimal
        "source_decimals": s.get("source_decimals"),
        # decision 84(7): the source's printed YTD per year, for the matrix total's tooltip
        "printed_ytd": s.get("printed_ytd"),
        # decision 206(1): a saved portfolio's revealed holdout {from, to, revealed_utc}, shaded on the growth chart
        "holdout": s.get("holdout"),
        # decision 82(8): the regression lab's Dimson default for this series
        "dimson_default": s["provenance"] != "synthetic",
        # decision 81(5): for synthetic series the regression lab also offers the series' own market path
        "synthetic_factor": ({"id": "synmkt", "name": "Synthetic market (this series' simulated driver)",
                              "source_id": "synthetic", "kind": "price", "units": "% per %",
                              "description": "The market path stored in this synthetic series (known truth); not real data.",
                              "first_date": s["returns"][0]["date"], "last_date": s["returns"][-1]["date"],
                              "default": False}
                             if s["provenance"] == "synthetic" and "market" in (s.get("synthetic") or {}) else None),
        "retrieved_utc": s["retrieved_utc"],
        "series_notes": s["notes"],
        "benchmark": _bench(slug),                                   # decisions 163, 164: the data note is shown
        "view": view,
        "views": views,
        "periods_per_year": P,
        "frequency_label": frequency_label,
        "window": window_info,
        "window_choices": choices,
        "n": int(len(r)),
        "as_of": _iso(dates[-1]),
        "growth": {"dates": growth_dates, "wealth": [float(w) for w in dd.wealth]},
        "cumulative_return": _num(stats.cumulative_return(r)),
        "metrics": metrics,
        "series": series_block,
        "popup": popup,
        "modules": modules(np.asarray(r, dtype=float), label_sets, P, frequency_label, popup["q"]),
        "matrix": matrix,
        "excluded": excluded,
        "warnings": warnings,
        "notes": notes,
        # decision 92(4): how the chosen period was snapped to the data (swapped or moved bounds)
        "period_notes": period_notes,
        "first_date": _iso(all_dates[0]),
        "last_date": _iso(all_dates[-1]),
        "min_window_n": MIN_WINDOW_N,
        # decision 181: the rolling 12-month returns ending in the selected period (Section 4)
        "rolling12": rolling12_block(s, all_dates, all_r, spy_closes, as_of_retrieved, ends_in, row_month,
                                     Path(factors_dir), bench),
    }
