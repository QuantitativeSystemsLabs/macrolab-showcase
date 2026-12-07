"""Lab 2, milestone L2-2: one comparison basis for every country (zero-coupon, annual compounding, percent),
cross-market spreads, and the monthly ECB 10-year spreads for France and Italy.

Each country's conversion states its convention, the official address and the sentence it rests on, and
whether the convention is "stated", "inferred" or "approximate" (build spec Section 1, Lab 2 decisions):

- US: par yields, semi-annual bond-equivalent (stated) -> bootstrap -> annual: (1 + z/2)^2 - 1.
- Japan: semi-annual compound yields to maturity treated as par (approximate) -> the same bootstrap.
- UK: zero-coupon, continuously compounded (stated) -> annual: e^r - 1.
- Germany: zero-coupon (stated), annual compounding inferred from the Bundesbank's par memo row -> as published.
- France and Italy: ECB monthly 10-year convergence rates, as published (no compounding stated; not converted).

Bootstrap (decision 5): par yields are interpolated to a half-year grid by PCHIP (monotone cubic) between the
published tenors; the same is done with straight-line interpolation as a check. At 0.5 years a bond has one
payment, so the par yield is the semi-annual zero rate. From 1 year each discount factor solves the par condition
coupon by coupon: (c/2) * sum_{k<=n} D_k + D_n = 1.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from scipy.interpolate import PchipInterpolator

from . import curves as cv

MIN_TENORS = 6             # a date with fewer published tenors is skipped (stated in the API)
GRID_STEP = 0.5            # comparison grid: half years
GAP_TENORS = (2, 5, 10, 30)
DEFAULT_SPREAD_TENORS = (2, 10, 30)
PAIRS = {"us-de": ("us", "de"), "us-uk": ("us", "uk"), "us-jp": ("us", "jp"), "de-uk": ("de", "uk"),
         "fr-de": ("fr", "de"),                                            # decision 101(9): France daily
         "ea-aaa": ("ea", "ea_aaa")}                                       # item 16b: all minus AAA (euro area)
MONTHLY_PAIRS = {"fr-de": ("FR", "DE"), "it-de": ("IT", "DE")}

TREASURY_FAQ = ("https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics/"
                "interest-rates-frequently-asked-questions")
BOE_YIELD_CURVES = "https://www.bankofengland.co.uk/statistics/yield-curves"
BBK_ANNEX_PDF = "https://statistiken.bundesbank.de/caas/v1/media/651570/data/4d4c9297cec1775028f8786650f8dae7"
MOF_QA = "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/qa.htm"
BDF_WEBSTAT = "https://webstat.banque-france.fr/export/csv-columns/fr/selection/5385693"
MOF_OUTLINE = "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/outline-e.pdf"
ECB_DISCLAIMER = "https://www.ecb.europa.eu/services/using-our-site/disclaimer/html/index.en.html"
ECB_YC_PAGE = "https://data.ecb.europa.eu/data/datasets/YC"

# Bundesbank Svensson parameters for 20 Nov 2026, quoted from the Annex PDF (BBK_ANNEX_PDF), and the memo row
# "yields ... on listed Federal securities with annual coupon payments" on that day (decision D-2's evidence).
BBK_PARAMS_2026_11_20 = (4.00422, -1.47646, 28.99381, -29.79872, 1.51982, 1.61729)
BBK_MEMO_PAR_2026_11_20 = {1: 2.98, 2: 3.08, 5: 3.13, 10: 3.37, 20: 3.62, 30: 3.70}


# Decision 108(3): France and Japan keep their full curves in the comparison; their rows say the long end is approximate.
LONG_END_NOTE = ("Beyond 20y the par-to-zero conversion amplifies bends in the published curve (published points 5 years apart); converted long-end values are approximate.")

# ---------------------------------------------------------------------------
# Methodology blocks (what each conversion rests on)
# ---------------------------------------------------------------------------

METHODOLOGY: dict[str, dict[str, Any]] = {
    "us": {
        "native": "par yields, semi-annual coupons, bond-equivalent",
        "status": "stated",
        "source_url": TREASURY_FAQ,
        "quote": "The par yield curve is based on securities that pay interest on a semiannual basis and the "
                 "yields are 'bond-equivalent' yields.",
        "conversion": "PCHIP interpolation of par yields to a half-year grid, bootstrap of discount factors "
                      "(0.5 years: one payment, par yield = semi-annual zero), then (1 + z/2)^2 - 1. "
                      "Straight-line interpolation is computed alongside as a check.",
        "label": "stated",
        # Decision 98(1): the curve's inputs, from Treasury's "Treasury Yield Curve Methodology" (read 2026-11-24)
        "inputs": "Indicative, bid-side quotations (not transactions) for the most recently auctioned 4-, 6-, 8-, 13-, "
                  "17-, 26- and 52-week bills and 2- to 30-year coupons, obtained by the Federal Reserve Bank of New "
                  "York at or near 3:30 PM each trading day; bill inputs are bid discount rates corresponding to their "
                  "bond-equivalent yields; a monotone convex fit giving par rates, the inputs priced without error; "
                  "usually published by 6:00 PM ET.",
        "inputs_source": "U.S. Treasury, \"Treasury Yield Curve Methodology\" (read by Claude Chat on 2026-11-24, "
                         "decision 98(1)), https://home.treasury.gov/policy-issues/financing-the-government/"
                         "interest-rate-statistics/treasury-yield-curve-methodology (decision 99(4))",
    },
    "jp": {
        "native": "semi-annual compound yields to maturity on a constant-maturity basis",
        "status": "approximate",
        "source_url": [MOF_QA, MOF_OUTLINE],
        "quote": "The semiannual compound interest rate on a constant maturity basis calculated on prevailing "
                 "prices of fixed income JGBs in the secondary market at the market closing time (3pm) is released.",
        "conversion": "Treated as par yields with semi-annual coupons and bootstrapped like the US (PCHIP, linear "
                      "check). No tenor under 1 year is published, so the 1-year par yield is held flat back to "
                      "0.5 years for the first coupon's discount factor.",
        "label": "approximate: yields to maturity treated as par",
        "note": LONG_END_NOTE,                                            # decision 108(3)
    },
    "uk": {
        "native": "zero-coupon (spot) rates, continuously compounded",
        "status": "stated",
        "source_url": BOE_YIELD_CURVES,
        "quote": "Bank of England yield curve FAQ, paraphrased: spot and forward yields are continuously "
                 "compounded and quoted on an annual basis.",
        "quote_is_paraphrase": True,
        "conversion": "e^r - 1. No bootstrap.",
        "label": "stated",
    },
    "fr": {
        # Decision 101(9) (item 16a, the decision 13/16 pattern): yields to maturity of notional bonds, treated as par.
        "native": "constant-maturity yields (CNO-TEC): annual actuarial yields of notional OATs of exactly n years",
        "status": "approximate",
        "source_url": BDF_WEBSTAT,
        "quote": "Banque de France Note Technique (revised 2020-05-07, read by Claude Chat), summarised: the annual "
                 "actuarial yield of a notional OAT of exactly n years, by linear interpolation between the two OATs "
                 "bracketing n; MTS mid-quotes taken at 11:00 Paris; settlement J+2.",
        "quote_is_paraphrase": True,
        "conversion": "Treated as par yields with annual coupons: PCHIP interpolation to whole years from 1 year, "
                      "bootstrap of discount factors (1 year: one payment, par yield = annual zero), then "
                      "D^(-1/t) - 1 (annual compounding). Straight-line interpolation is computed alongside as a check.",
        "label": "approximate: par-treated (yields to maturity of notional bonds), annual coupons; 11:00 Paris fixing",
        "note": LONG_END_NOTE,                                            # decision 108(3)
    },
    "ea": {
        # Item 16b (decision 102(5), brief B4): the ECB states continuous compounding (SV_C_YM in the series key).
        "native": "zero-coupon spot rates (Svensson), continuously compounded, % p.a.; all euro area central "
                  "government bonds (AAA curve as an overlay)",
        "status": "stated",
        "source_url": ECB_YC_PAGE,
        "quote": "ECB Data Portal, dataset YC, series YC.B.U2.EUR.4F.G_N_C.SV_C_YM.SR_<maturity>: \"Yield curve spot "
                 "rate\", Svensson model, continuous compounding, yield error minimisation.",
        "quote_is_paraphrase": True,
        "conversion": "z_annual = 100 * (exp(z / 100) - 1), z in percent (continuous to annual compounding). No "
                      "bootstrap.",
        "label": "stated (ECB: continuous compounding)",
        "note": "Euro area, changing composition; the AAA set changes with ratings. Released 12:00 CET each TARGET "
                "day with the previous business day's prices.",
        "reuse_terms_url": ECB_DISCLAIMER,
    },
    "de": {
        "native": "zero-coupon rates (Svensson), % p.a.",
        "status": "inferred",
        "source_url": BBK_ANNEX_PDF,
        "quote": "Interest rates on (theoretical) zero-coupon bonds without a default risk",
        "conversion": "None: used as published. Annual compounding is inferred, not stated: the Bundesbank's own "
                      "annual-coupon par memo row is reproduced only when the zeros are read as annually "
                      "compounded (a test rebuilds it from the published Svensson parameters).",
        "label": "annual compounding inferred from the Bundesbank's par memo row; not stated",
        "note": "The Bundesbank's explanatory notes also list listed mortgage and public Pfandbriefe among estimation "
                "inputs; the daily series' Annex names Federal securities only.",
    },
}

MONTHLY_METHODOLOGY = {
    "source": "Source: ECB",
    "series": {"FR": "IRS.M.FR.L.L40.CI.0000.EUR.N.Z", "IT": "IRS.M.IT.L.L40.CI.0000.EUR.N.Z",
               "DE": "IRS.M.DE.L.L40.CI.0000.EUR.N.Z"},
    "description": "Long-term interest rate for convergence purposes, 10 years maturity, denominated in euro; "
                   "monthly; percent per annum as published.",
    "status": "as published",
    "conversion": "None (no compounding convention is stated). Spread = (country - Germany) x 100 basis points "
                  "on months both series hold.",
    "label": "monthly, ECB convergence-criterion rates",
    "reuse_terms_url": ECB_DISCLAIMER,
    "reuse_terms": "Reuse is free provided the ECB is named as the source and any change is stated. Change made "
                   "here: the difference of two series, in basis points.",
}


# ---------------------------------------------------------------------------
# Small conversions
# ---------------------------------------------------------------------------

def semiannual_to_annual(z_pct):
    """(1 + z/2)^2 - 1, in percent."""
    z = np.asarray(z_pct, dtype=float) / 100
    return ((1 + z / 2) ** 2 - 1) * 100


def continuous_to_annual(r_pct):
    """e^r - 1, in percent."""
    return np.expm1(np.asarray(r_pct, dtype=float) / 100) * 100


def svensson_zero(t, b0, b1, b2, b3, tau1, tau2):
    """Svensson zero rate in percent at maturity t years (the Bundesbank's published parameters)."""
    t = np.asarray(t, dtype=float)
    a, c = t / tau1, t / tau2
    f1 = (1 - np.exp(-a)) / a
    return b0 + b1 * f1 + b2 * (f1 - np.exp(-a)) + b3 * ((1 - np.exp(-c)) / c - np.exp(-c))


def annual_coupon_par(zero_pct_by_year: dict[int, float], maturity: int, compounding: str) -> float:
    """Par yield (percent) of an annual-coupon bond from zero rates at 1..maturity years."""
    def df(t):
        z = zero_pct_by_year[t] / 100
        return (1 + z) ** -t if compounding == "annual" else math.exp(-z * t)
    dfs = [df(k) for k in range(1, maturity + 1)]
    return 100 * (1 - dfs[-1]) / sum(dfs)


# ---------------------------------------------------------------------------
# Bootstrap (US, Japan)
# ---------------------------------------------------------------------------

def half_grid(lo: float, hi: float) -> np.ndarray:
    n_lo, n_hi = math.ceil(lo / GRID_STEP - 1e-9), math.floor(hi / GRID_STEP + 1e-9)
    return np.arange(n_lo, n_hi + 1) * GRID_STEP


def interpolate_par(xs: np.ndarray, ys: np.ndarray, grid: np.ndarray, method: str) -> np.ndarray:
    """Par yields at grid points from published tenors xs (ys: tenors x dates). Below the shortest published
    tenor the shortest value is held flat (only Japan's 0.5-year point needs this)."""
    g = np.maximum(grid, xs[0])
    if method == "pchip":
        return PchipInterpolator(xs, ys, axis=0, extrapolate=False)(g)
    if method == "linear":
        return np.stack([np.interp(g, xs, ys[:, j]) for j in range(ys.shape[1])], axis=1)
    raise ValueError(method)


def discount_factors(par_pct: np.ndarray, freq: int = 2) -> np.ndarray:
    """Discount factors on the coupon grid (1/freq, 2/freq, ...: half years for semi-annual coupons, whole years for
    annual ones, decision 101(9)) from par yields there (rows = grid, cols = dates)."""
    c = par_pct / 100
    out = np.empty_like(c)
    running = np.zeros(c.shape[1])
    for n in range(c.shape[0]):
        out[n] = (1 - c[n] / freq * running) / (1 + c[n] / freq)
        running += out[n]
    return out


def par_from_discount(dfs: np.ndarray) -> np.ndarray:
    """Inverse of discount_factors: semi-annual par yields (percent) on the half-year grid."""
    return 200 * (1 - dfs) / np.cumsum(dfs, axis=0)


@dataclass
class Bootstrapped:
    zero_annual: pd.DataFrame       # rows dates, columns grid years (float); percent, annual compounding
    zero_semiannual: pd.DataFrame   # same, semi-annual compounding
    linear_annual: pd.DataFrame     # annual zeros with straight-line interpolation (the check)
    skipped_dates: int
    min_tenors: int = MIN_TENORS


def _grid(step: float, lo: float, hi: float) -> np.ndarray:
    n_lo, n_hi = math.ceil(lo / step - 1e-9), math.floor(hi / step + 1e-9)
    return np.arange(n_lo, n_hi + 1) * step


def bootstrap(df: pd.DataFrame, freq: int = 2) -> Bootstrapped:
    """Bootstrap every date of a par curve frame (columns are tenor labels such as 6M, 10Y); `freq` coupons a year
    (2: the US and Japan on half years; 1: France on whole years, decision 101(9))."""
    step = 1 / freq
    years = np.array([cv.tenor_years(c) for c in df.columns])
    vals = df.to_numpy(dtype=float)
    mask = ~np.isnan(vals)
    keep = mask.sum(axis=1) >= MIN_TENORS
    skipped = int((~keep).sum())
    full_grid = _grid(step, step, years.max())
    results = {k: np.full((len(df), len(full_grid)), np.nan) for k in ("ann", "sa", "lin")}
    patterns: dict[bytes, list[int]] = {}
    for i in np.flatnonzero(keep):
        patterns.setdefault(mask[i].tobytes(), []).append(i)
    for key, rows in patterns.items():
        m = np.frombuffer(key, dtype=bool)
        xs = years[m]
        ys = vals[np.ix_(rows, np.flatnonzero(m))].T
        grid = _grid(step, step, xs.max())                  # bootstrap always starts at the first coupon
        t = grid[:, None]
        start = max(step, math.ceil(xs.min() / step - 1e-9) * step)  # first point reported
        shown = grid >= start - 1e-9
        cols = np.searchsorted(full_grid, grid[shown] - 1e-9)
        for method, keys in (("pchip", ("ann", "sa")), ("linear", ("lin",))):
            dfs = discount_factors(interpolate_par(xs, ys, grid, method), freq)
            ann = (dfs ** (-1 / t) - 1) * 100
            if method == "pchip":
                sa = 2 * (dfs ** (-1 / (2 * t)) - 1) * 100
                results["ann"][np.ix_(rows, cols)] = ann[shown].T
                results["sa"][np.ix_(rows, cols)] = sa[shown].T
            else:
                results["lin"][np.ix_(rows, cols)] = ann[shown].T
    frame = lambda a: pd.DataFrame(a, index=df.index, columns=full_grid).dropna(how="all").dropna(axis=1, how="all")
    return Bootstrapped(frame(results["ann"]), frame(results["sa"]), frame(results["lin"]), skipped)


# ---------------------------------------------------------------------------
# Per-country comparison curves
# ---------------------------------------------------------------------------

@dataclass
class Converted:
    code: str
    annual: pd.DataFrame          # comparison basis: rows dates, columns years (float), percent
    native: pd.DataFrame          # native values on the same columns where the source publishes them
    methodology: dict[str, Any]
    linear: pd.DataFrame | None = None
    native_semiannual_zero: pd.DataFrame | None = None
    skipped_dates: int = 0


def _years_frame(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out.columns = [cv.tenor_years(c) for c in df.columns]
    return out


def convert(code: str, df: pd.DataFrame) -> Converted:
    native = _years_frame(df)
    meth = dict(METHODOLOGY["ea" if code == "ea_aaa" else code])
    if code in ("us", "jp", "fr"):
        b = bootstrap(df, 1 if code == "fr" else 2)
        meth["skipped_dates"] = b.skipped_dates
        meth["skip_rule"] = f"dates with fewer than {MIN_TENORS} published tenors are skipped"
        return Converted(code, b.zero_annual, native, meth, b.linear_annual, b.zero_semiannual, b.skipped_dates)
    if code in ("uk", "ea", "ea_aaa"):                 # continuous to annual (the ECB curves: item 16b, B4)
        if code == "ea_aaa":
            meth = {**METHODOLOGY["ea"], "native": "zero-coupon spot rates (Svensson), continuously compounded, % p.a.; "
                                                   "AAA-rated euro area central government bonds"}
        return Converted(code, pd.DataFrame(continuous_to_annual(native.to_numpy()), index=native.index,
                                            columns=native.columns), native, meth)
    if code == "de":
        return Converted(code, native.copy(), native, meth)
    raise ValueError(f"no conversion for {code!r}")


def latest_common_date(frames: list[pd.DataFrame]):
    """Latest date on which every frame has at least one value (decision A3: the comparison's default date)."""
    common = None
    for f in frames:
        idx = f.dropna(how="all").index
        common = idx if common is None else common.intersection(idx)
    return common.max() if common is not None and len(common) else None


def pchip_linear_gaps(conv: Converted, tenors=GAP_TENORS) -> dict[str, Any]:
    """Largest |PCHIP - linear| in basis points at the given tenors: on the latest date and over the last year."""
    if conv.linear is None:
        return {}
    last = conv.annual.index[-1]
    year = conv.annual.index[conv.annual.index > last - pd.DateOffset(years=1)]
    out = {"latest_date": last.strftime("%Y-%m-%d"), "year_from": year[0].strftime("%Y-%m-%d"), "tenors": {}}
    for t in tenors:
        if t not in conv.annual.columns:
            continue
        diff = (conv.annual[t] - conv.linear[t]) * 100
        latest = diff.loc[last]
        window = diff.loc[year].dropna()
        out["tenors"][str(t)] = {
            "latest_bp": None if np.isnan(latest) else round(float(latest), 4),
            "max_abs_last_year_bp": round(float(window.abs().max()), 4) if len(window) else None,
            "max_on": window.abs().idxmax().strftime("%Y-%m-%d") if len(window) else None,
        }
    return out


# ---------------------------------------------------------------------------
# Spreads
# ---------------------------------------------------------------------------

def daily_spread(a: pd.DataFrame, b: pd.DataFrame, tenor: float, start=None, end=None) -> dict[str, Any]:
    """(a - b) x 100 bp at one tenor, on the dates both series hold (no carry-forward)."""
    sa, sb = a[tenor].dropna(), b[tenor].dropna()
    if start is not None:
        sa, sb = sa[sa.index >= pd.Timestamp(start)], sb[sb.index >= pd.Timestamp(start)]
    if end is not None:
        sa, sb = sa[sa.index <= pd.Timestamp(end)], sb[sb.index <= pd.Timestamp(end)]
    common = sa.index.intersection(sb.index)
    spread = (sa.loc[common] - sb.loc[common]) * 100
    return {"dates": common, "values": spread.to_numpy(),
            "dropped_a_only": int(len(sa.index.difference(common))),
            "dropped_b_only": int(len(sb.index.difference(common)))}


def common_tenors(a: pd.DataFrame, b: pd.DataFrame) -> list[float]:
    return sorted(set(a.columns) & set(b.columns))


def monthly_spread(ecb: pd.DataFrame, country: str, base: str = "DE") -> dict[str, Any]:
    sa, sb = ecb[country].dropna(), ecb[base].dropna()
    common = sa.index.intersection(sb.index)
    return {"months": list(common), "values": ((sa.loc[common] - sb.loc[common]) * 100).to_numpy(),
            "dropped_a_only": int(len(sa.index.difference(common))),
            "dropped_b_only": int(len(sb.index.difference(common)))}
