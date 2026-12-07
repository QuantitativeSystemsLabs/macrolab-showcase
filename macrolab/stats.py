"""Statistics engine for MacroLab.

This module is the single source of truth for every number the lab shows
(spec Section 3). The conventions follow spec Section 5 exactly; each function's
docstring names the convention it uses.

Inputs are per-period simple returns as decimals (0.0012 = 0.12%).
P = periods per year: 252 daily, 12 monthly, 4 quarterly.
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass
from datetime import date
from typing import Hashable, Sequence

import numpy as np
from scipy import stats as _sp

PERIODS_PER_YEAR = {"daily": 252, "monthly": 12, "quarterly": 4}

# Number of autocorrelation lags used in the adjusted annual variance (spec Section 5).
AUTOCORR_LAGS = {"daily": 5, "monthly": 5, "quarterly": 3}

# Days to maturity of a 3-month T-bill, used in the bond-equivalent conversion.
TBILL_DAYS = 91


def _arr(r: Sequence[float]) -> np.ndarray:
    a = np.asarray(r, dtype=float)
    if a.ndim != 1 or a.size == 0:
        raise ValueError("returns must be a non-empty 1-D sequence")
    if np.isnan(a).any():
        raise ValueError("returns contain NaN; remove or fill gaps before computing statistics")
    return a


# ---------------------------------------------------------------------------
# Risk-free rate (FRED DTB3)
# ---------------------------------------------------------------------------

def dtb3_to_bond_equivalent(discount_pct: float) -> float:
    """Convert a DTB3 quote (discount basis, in percent) to a bond-equivalent yield (decimal).

    y = 365·d / (360 − 91·d), with d = discount_pct / 100.
    """
    d = discount_pct / 100.0
    return 365.0 * d / (360.0 - TBILL_DAYS * d)


def annual_to_per_period(y: float, periods_per_year: int) -> float:
    """Compounded per-period rate: (1 + y)^(1/P) − 1."""
    return (1.0 + y) ** (1.0 / periods_per_year) - 1.0


def dtb3_to_per_period(discount_pct: float, periods_per_year: int) -> float:
    """DTB3 quote in percent -> per-period risk-free return (decimal)."""
    return annual_to_per_period(dtb3_to_bond_equivalent(discount_pct), periods_per_year)


def align_risk_free(
    dtb3_dates: Sequence[date],
    dtb3_values: Sequence[float],
    target_dates: Sequence[date],
    frequency: str,
) -> np.ndarray:
    """Per-period risk-free returns for each target date.

    dtb3_values are DTB3 quotes in percent; missing quotes (FRED's ".") should be NaN.
    - daily: the last available quote on or before the date (forward fill).
    - monthly: the quote on the first available date of that calendar month.
    - quarterly: the quote on the first available date of that calendar quarter.
    """
    if frequency not in PERIODS_PER_YEAR:
        raise ValueError(f"unknown frequency {frequency!r}")
    P = PERIODS_PER_YEAR[frequency]
    quotes = sorted(
        (d, float(v)) for d, v in zip(dtb3_dates, dtb3_values) if v is not None and not math.isnan(float(v))
    )
    if not quotes:
        raise ValueError("no DTB3 quotes available")

    def bucket(d: date) -> tuple[int, int]:
        if frequency == "monthly":
            return (d.year, d.month)
        return (d.year, (d.month - 1) // 3)

    first_in_bucket: dict[tuple[int, int], float] = {}
    for d, v in quotes:
        first_in_bucket.setdefault(bucket(d), v)

    quote_dates = [d for d, _ in quotes]
    out = np.empty(len(target_dates))
    for i, t in enumerate(target_dates):
        if frequency == "daily":
            # Last quote on or before t (binary search over the sorted quote dates).
            j = bisect.bisect_right(quote_dates, t)
            if j == 0:
                raise ValueError(f"no DTB3 quote on or before {t}")
            q = quotes[j - 1][1]
        else:
            if bucket(t) not in first_in_bucket:
                raise ValueError(f"no DTB3 quote in the {frequency} period containing {t}")
            q = first_in_bucket[bucket(t)]
        out[i] = dtb3_to_per_period(q, P)
    return out


def excess_returns(r: Sequence[float], rf: float | Sequence[float]) -> np.ndarray:
    """R_p − R_f, period by period. rf may be a single per-period rate or one per period."""
    a = _arr(r)
    f = np.broadcast_to(np.asarray(rf, dtype=float), a.shape)
    return a - f


# ---------------------------------------------------------------------------
# Return and volatility
# ---------------------------------------------------------------------------

def cumulative_return(r: Sequence[float]) -> float:
    """∏(1 + r_t) − 1. Always compounded, never summed."""
    return float(np.prod(1.0 + _arr(r)) - 1.0)


def cagr(r: Sequence[float], periods_per_year: int) -> float:
    """Compound annual growth rate: (∏(1 + r_t))^(P/N) − 1."""
    a = _arr(r)
    return float(np.prod(1.0 + a) ** (periods_per_year / a.size) - 1.0)


def arithmetic_mean(r: Sequence[float]) -> float:
    """r̄ = (1/N) Σ r_t."""
    return float(np.mean(_arr(r)))


def annualized_mean(r: Sequence[float], periods_per_year: int) -> float:
    """r̄ × P."""
    return arithmetic_mean(r) * periods_per_year


def volatility(r: Sequence[float]) -> float:
    """Sample standard deviation s = √(Σ(r_t − r̄)² / (N − 1))."""
    a = _arr(r)
    if a.size < 2:
        raise ValueError("volatility needs at least 2 observations")
    return float(np.std(a, ddof=1))


def annualized_volatility(r: Sequence[float], periods_per_year: int) -> float:
    """s × √P (assumes returns are uncorrelated over time)."""
    return volatility(r) * math.sqrt(periods_per_year)


def volatility_drag(r: Sequence[float], periods_per_year: int) -> dict[str, float]:
    """Reconcile geometric and arithmetic returns using annualized figures.

    approx_geometric = annualized arithmetic mean − ½ · (annualized volatility)²
    actual_gap = annualized arithmetic mean − CAGR
    """
    m = annualized_mean(r, periods_per_year)
    s = annualized_volatility(r, periods_per_year)
    g = cagr(r, periods_per_year)
    return {
        "arithmetic": m,
        "geometric": g,
        "half_variance": 0.5 * s * s,
        "approx_geometric": m - 0.5 * s * s,
        "actual_gap": m - g,
    }


# ---------------------------------------------------------------------------
# Risk-adjusted ratios
# ---------------------------------------------------------------------------

def sharpe_ratio(r: Sequence[float], rf: float | Sequence[float], periods_per_year: int) -> float:
    """(annualized arithmetic mean excess return) / (annualized std dev of excess returns)."""
    x = excess_returns(r, rf)
    return annualized_mean(x, periods_per_year) / annualized_volatility(x, periods_per_year)


def downside_deviation(r: Sequence[float], rf: float | Sequence[float]) -> float:
    """√((1/N) Σ min(r_t − r_f,t, 0)²), averaged over ALL N periods (not N − 1, not only down periods)."""
    x = excess_returns(r, rf)
    return float(np.sqrt(np.mean(np.minimum(x, 0.0) ** 2)))


@dataclass(frozen=True)
class SortinoResult:
    value: float
    down_periods: int
    small_sample_warning: bool  # True when fewer than 30 down periods


def sortino_ratio(r: Sequence[float], rf: float | Sequence[float], periods_per_year: int) -> SortinoResult:
    """(annualized mean excess return) / (annualized downside deviation). Target = risk-free rate."""
    x = excess_returns(r, rf)
    dd = downside_deviation(r, rf) * math.sqrt(periods_per_year)
    down = int(np.sum(x < 0))
    value = annualized_mean(x, periods_per_year) / dd if dd > 0 else math.nan
    return SortinoResult(value=value, down_periods=down, small_sample_warning=down < 30)


def adjusted_sortino(sortino_value: float) -> float:
    """Sortino / √2, to sit on roughly the same scale as Sharpe."""
    return sortino_value / math.sqrt(2.0)


# ---------------------------------------------------------------------------
# Drawdown
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class UnderwaterSpell:
    start: int  # index (0-based, into the returns) of the first underwater period
    end: int  # index of the last underwater period
    periods: int  # number of underwater periods
    ongoing: bool  # not yet recovered by the last observation
    trough: float  # deepest drawdown within the spell
    calendar_days: int | None  # peak date to recovery date (or last date if ongoing)


@dataclass(frozen=True)
class DrawdownResult:
    wealth: np.ndarray  # W_0 = 100, then W_1..W_N (length N + 1)
    high_water_mark: np.ndarray  # length N + 1
    drawdown: np.ndarray  # DD_1..DD_N (length N), aligned with the returns
    max_drawdown: float
    max_drawdown_index: int
    spells: list[UnderwaterSpell]
    longest_spell: UnderwaterSpell | None


def drawdowns(r: Sequence[float], dates: Sequence[date] | None = None) -> DrawdownResult:
    """Wealth W_t = 100 ∏(1 + r_k) from W_0 = 100; HWM_t = max W up to t (including W_0);
    DD_t = W_t / HWM_t − 1; maximum drawdown = min DD_t.

    Time underwater is counted in periods. If dates are given (one per return), calendar
    time is also reported: from the peak date to the recovery date, or to the last date if
    the spell is ongoing. When the peak is the starting value W_0 (before the first return),
    the first return's date stands in for the peak date.
    """
    a = _arr(r)
    if dates is not None and len(dates) != a.size:
        raise ValueError("dates must have one entry per return")
    wealth = 100.0 * np.concatenate([[1.0], np.cumprod(1.0 + a)])
    hwm = np.maximum.accumulate(wealth)
    dd = (wealth / hwm - 1.0)[1:]

    spells: list[UnderwaterSpell] = []
    t = 0
    n = a.size
    while t < n:
        if dd[t] < 0:
            s = t
            while t < n and dd[t] < 0:
                t += 1
            e = t - 1
            ongoing = e == n - 1
            days = None
            if dates is not None:
                peak_date = dates[s - 1] if s > 0 else dates[0]
                end_date = dates[e] if ongoing else dates[e + 1]
                days = (end_date - peak_date).days
            spells.append(UnderwaterSpell(s, e, e - s + 1, ongoing, float(dd[s : e + 1].min()), days))
        else:
            t += 1

    longest = max(spells, key=lambda sp: sp.periods) if spells else None
    idx = int(np.argmin(dd))
    return DrawdownResult(wealth, hwm, dd, float(dd[idx]), idx, spells, longest)


def max_drawdown(r: Sequence[float]) -> float:
    return drawdowns(r).max_drawdown


def calmar_ratio(r: Sequence[float], periods_per_year: int) -> float:
    """CAGR / |maximum drawdown| over the full window. NaN if there is no drawdown."""
    mdd = max_drawdown(r)
    return cagr(r, periods_per_year) / abs(mdd) if mdd < 0 else math.nan


# ---------------------------------------------------------------------------
# Distribution
# ---------------------------------------------------------------------------

def skewness(r: Sequence[float]) -> float:
    """Adjusted Fisher-Pearson sample skewness G1 = g1 · √(N(N − 1)) / (N − 2)."""
    a = _arr(r)
    if a.size < 3:
        raise ValueError("skewness needs at least 3 observations")
    return float(_sp.skew(a, bias=False))


def excess_kurtosis(r: Sequence[float]) -> float:
    """Bias-adjusted sample excess kurtosis G2 = ((N + 1) g2 + 6)(N − 1) / ((N − 2)(N − 3))."""
    a = _arr(r)
    if a.size < 4:
        raise ValueError("excess kurtosis needs at least 4 observations")
    return float(_sp.kurtosis(a, fisher=True, bias=False))


def historical_var_cvar(r: Sequence[float], level: float = 0.05) -> tuple[float, float]:
    """Historical VaR and CVaR, returned as (negative) returns.

    VaR = the `level` percentile of returns, linear interpolation between order statistics.
    CVaR = mean of the returns at or below VaR.
    """
    a = _arr(r)
    var = float(np.percentile(a, level * 100.0, method="linear"))
    cvar = float(np.mean(a[a <= var]))
    return var, cvar


def standard_error_of_mean(r: Sequence[float]) -> float:
    """s / √N."""
    a = _arr(r)
    return volatility(a) / math.sqrt(a.size)


def t_critical(n: int, confidence: float = 0.95) -> float:
    """t_{(1+c)/2, N−1}: the two-sided critical value of the t-distribution with N − 1 degrees of freedom."""
    return float(_sp.t.ppf(0.5 + confidence / 2.0, df=n - 1))


def mean_confidence_interval(r: Sequence[float], confidence: float = 0.95) -> tuple[float, float]:
    """r̄ ± t_{(1+c)/2, N−1} · s/√N. Always the t-distribution with N − 1 degrees of freedom."""
    a = _arr(r)
    tcrit = t_critical(a.size, confidence)
    m, se = arithmetic_mean(a), standard_error_of_mean(a)
    return m - tcrit * se, m + tcrit * se


def correlation(x: Sequence[float], y: Sequence[float]) -> float:
    """Pearson correlation. The caller aligns the two series on the same dates first."""
    a, b = _arr(x), _arr(y)
    if a.size != b.size:
        raise ValueError("series must be aligned to the same dates (equal length)")
    return float(np.corrcoef(a, b)[0, 1])


# ---------------------------------------------------------------------------
# Autocorrelation
# ---------------------------------------------------------------------------

def autocorrelations(r: Sequence[float], max_lag: int = 5) -> np.ndarray:
    """Sample autocorrelations ρ̂_1..ρ̂_max_lag.

    ρ̂_k = Σ_{t=k+1}^{N} (r_t − r̄)(r_{t−k} − r̄) / Σ_{t=1}^{N} (r_t − r̄)²
    (the standard estimator: full-sample mean and full-sample denominator).
    """
    a = _arr(r)
    if max_lag >= a.size:
        raise ValueError(f"need more than {max_lag} observations for {max_lag} lags")
    d = a - a.mean()
    denom = float(np.sum(d * d))
    return np.array([np.sum(d[k:] * d[:-k]) / denom for k in range(1, max_lag + 1)])


def autocorr_adjusted_annual_variance(r: Sequence[float], periods_per_year: int, q: int) -> float:
    """Var = P · s² · [1 + 2 Σ_{k=1}^{q} (1 − k/P) ρ̂_k].

    q = 5 for daily and monthly, 3 for quarterly (see AUTOCORR_LAGS).
    """
    if q >= periods_per_year:
        raise ValueError("q must be smaller than the periods per year")
    rho = autocorrelations(r, q)
    k = np.arange(1, q + 1)
    factor = 1.0 + 2.0 * float(np.sum((1.0 - k / periods_per_year) * rho))
    return periods_per_year * volatility(r) ** 2 * factor


# ---------------------------------------------------------------------------
# Variance squares (study module A)
# ---------------------------------------------------------------------------

def variance_square_areas(
    r: Sequence[float], periods_per_year: int, groups: Sequence[Hashable]
) -> dict[Hashable, float]:
    """Area of each group's square: Area_g = (P / (N − 1)) Σ_{t∈g} (r_t − r̄)².

    The areas add up exactly to the annualized variance P · s². Groups (e.g. "2025-03")
    are returned in order of first appearance.
    """
    a = _arr(r)
    if len(groups) != a.size:
        raise ValueError("groups must have one label per return")
    if a.size < 2:
        raise ValueError("need at least 2 observations")
    x = (a - a.mean()) ** 2
    scale = periods_per_year / (a.size - 1)
    out: dict[Hashable, float] = {}
    for g, xi in zip(groups, x):
        out[g] = out.get(g, 0.0) + scale * float(xi)
    return out


# ---------------------------------------------------------------------------
# Distribution (study module B, Milestone 4)
# ---------------------------------------------------------------------------

# Round histogram bin widths, smallest first (Milestone 4 rule 6).
BIN_WIDTHS = {
    "daily": (0.001, 0.0025, 0.005, 0.01),
    "monthly": (0.005, 0.01, 0.02, 0.05),
}
MAX_BINS = 40


def median(r: Sequence[float]) -> float:
    """Middle value; the mean of the two middle values when N is even."""
    return float(np.median(_arr(r)))


BIN_EDGE_SNAP = 1e-9  # in units of one bin width


def bin_index(value: float, width: float) -> int:
    """Bin k covers [k·w, (k + 1)·w).

    value / width carries binary rounding: −0.07 / 0.01 = −7.000000000000001, whose floor is −8, so a
    return sitting exactly on an edge would land one bin too low. When x is within 1e-9 of the next
    edge up, it belongs to that bin. Only upward snapping, and no round(), whose tie rules differ
    between Python and JavaScript; static/js/stats.js binIndex does exactly the same.
    """
    x = value / width
    k = math.floor(x)
    if (k + 1) - x < BIN_EDGE_SNAP:
        k += 1
    return k


def choose_bin_width(r: Sequence[float], frequency: str) -> float:
    """The smallest round width in BIN_WIDTHS[frequency] giving at most MAX_BINS bins
    (the largest width if none does). Quarterly series use the monthly widths."""
    a = _arr(r)
    widths = BIN_WIDTHS["daily" if frequency == "daily" else "monthly"]
    for w in widths:
        if bin_index(float(a.max()), w) - bin_index(float(a.min()), w) + 1 <= MAX_BINS:
            return w
    return widths[-1]


def histogram(r: Sequence[float], width: float) -> tuple[int, list[int]]:
    """Counts per bin. Returns (k0, counts): counts[j] is the number of returns in bin k0 + j."""
    a = _arr(r)
    ks = [bin_index(float(v), width) for v in a]
    k0 = min(ks)
    counts = [0] * (max(ks) - k0 + 1)
    for k in ks:
        counts[k - k0] += 1
    return k0, counts


def win_loss(r: Sequence[float]) -> dict[str, int]:
    """Periods up, down and flat (exactly 0), against zero on total returns."""
    a = _arr(r)
    return {"up": int(np.sum(a > 0)), "down": int(np.sum(a < 0)), "flat": int(np.sum(a == 0))}


# ---------------------------------------------------------------------------
# Rolling 12-month returns (decision 181, roadmap item 27)
# ---------------------------------------------------------------------------

def _month_index(m: str) -> int:
    y, mo = m.split("-")
    return int(y) * 12 + int(mo) - 1


def _month_label(i: int) -> str:
    return f"{i // 12:04d}-{i % 12 + 1:02d}"


def rolling_compound(months: Sequence[str], r: Sequence[float | None], k: int = 12) -> list[dict]:
    """Every window of k consecutive complete calendar months: R = ∏(1 + r_i) − 1 over the k months ending at each
    month. `months` are 'YYYY-MM' labels (any order); r[i] is month i's total return as a decimal, or None for a month
    that is not complete. A window holding a missing or incomplete month is absent, never bridged. Returns, in month
    order, {"start", "end", "value"} for each window."""
    by = {_month_index(m): (None if v is None or not np.isfinite(v) else float(v)) for m, v in zip(months, r)}
    out = []
    for end in sorted(by):
        vals = [by.get(i) for i in range(end - k + 1, end + 1)]
        if any(v is None for v in vals):
            continue
        out.append({"start": _month_label(end - k + 1), "end": _month_label(end),
                    "value": float(np.prod(1.0 + np.array(vals)) - 1.0)})
    return out


def mark_estimated(windows: Sequence[dict], estimated_periods: Sequence[str] | None) -> list[dict]:
    """Decision 182(1): each window gains `estimated` (True when it holds a month the series lists in
    `estimated_periods`, decision 82(4)) and `estimated_months` (those months, in order)."""
    est = sorted(set(estimated_periods or []))
    out = []
    for w in windows:
        a, b = _month_index(w["start"]), _month_index(w["end"])
        months = [m for m in est if a <= _month_index(m) <= b]
        out.append({**w, "estimated": bool(months), "estimated_months": months})
    return out


def rolling_summary(windows: Sequence[dict]) -> dict:
    """Decision 181(5): worst, best, median (the mean of the two middle values for an even N) and latest, each with its
    end month where it has one; the share above zero; N."""
    n = len(windows)
    if n == 0:
        return {"n": 0, "worst": None, "best": None, "median": None, "latest": None, "share_positive": None}
    vals = [w["value"] for w in windows]
    lo = min(range(n), key=lambda i: vals[i])
    hi = max(range(n), key=lambda i: vals[i])
    def at(i):                                     # decision 182(1): an entry carries its window's estimated months
        e = {"value": vals[i], "end": windows[i]["end"]}
        if "estimated_months" in windows[i]:
            e["estimated_months"] = list(windows[i]["estimated_months"])
        return e
    return {"n": n, "worst": at(lo), "best": at(hi), "median": {"value": median(vals)}, "latest": at(n - 1),
            "share_positive": sum(v > 0 for v in vals) / n}
