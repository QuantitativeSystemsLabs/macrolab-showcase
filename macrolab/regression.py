"""Regression lab (Milestone 5a, build spec Sections 6 and 8C, Section 9 "Milestone 5 decisions").

The only place regressions are computed. statsmodels does the least squares and the Newey-West
covariance; this module builds the design (fund and factor excess returns, FRED changes, Dimson lag
columns), applies the drop rules, and returns one plain dict for the API, including a methodology
block that states every source and choice (decision 13).

Notation (stated on the page): SST = Σ(y − ȳ)² total, SSR = Σ(ŷ − ȳ)² regression (explained),
SSE = Σe² error (residual). statsmodels names these centered_tss, ess and ssr respectively.
"""

from __future__ import annotations

import math
from datetime import date
from typing import Any

import numpy as np
import pandas as pd
import statsmodels
import statsmodels.api as sm
from scipy import stats as _sp
from statsmodels.stats.diagnostic import acorr_ljungbox
from statsmodels.stats.outliers_influence import OLSInfluence, variance_inflation_factor
from statsmodels.stats.stattools import jarque_bera

from . import factors as fx
from . import series as sr
from . import stats
from . import tearsheet as ts

MODELS = {"one": "One-factor (market)", "macro": "Macro multi-factor",
          "hm": "Henriksson-Merton market timing", "tm": "Treynor-Mazuy market timing",
          "trend": "Trend (12-futures TSMOM proxy)", "trend_aqr": "Trend (AQR TSMOM, monthly)",
          "ff3": "Fama–French 3 (FF3)", "carhart": "Carhart 4 (FF3 + Mom)", "ff5": "Fama–French 5 (FF5)",
          "ff5mom": "FF5 + Mom", "etf": "ETF factor proxies (daily, current)"}
# Decision 186(3): the ETF proxy preset: market (SPY − the risk-free rate) and five long-short ETF spreads; SMH − SPY an
# optional tick (factors=etf_semis). Daily views only.
ETF_PRESET = ["spy", "etf_size", "etf_value", "etf_mom", "etf_quality", "etf_lowvol"]
ETF_OPTIONAL = ["etf_semis"]
LEG_TEXT = "{t} is the series itself or one leg of a factor; choose another model"
# Decision 187(2): the one sentence, verbatim, in the etf model's equation text, its rolling method line and its catalog row
ETF_NOT_FF = ("ETF factor proxies are not Fama–French factors and are not equivalent to them: each is the difference between "
              "two long-only ETFs, none is market-neutral, and the market coefficient is conditional on spreads that carry "
              "market beta of their own, so it is not comparable with a Fama–French or one-factor market beta.")
# Decision 164: the four Fama–French presets, each reading its own file (FF3 and Carhart the 3-factor file, FF5 and
# FF5 + Mom the 5-factor file); the series' excess return uses that file's RF.
FF_PRESETS = {"ff3": ["ff3_mktrf", "ff3_smb", "ff3_hml"], "carhart": ["ff3_mktrf", "ff3_smb", "ff3_hml", "ff_mom"],
              "ff5": ["ff5_mktrf", "ff5_smb", "ff5_hml", "ff5_rmw", "ff5_cma"],
              "ff5mom": ["ff5_mktrf", "ff5_smb", "ff5_hml", "ff5_rmw", "ff5_cma", "ff_mom"]}
FF_RF_FILE = {"ff3": "ff3", "carhart": "ff3", "ff5": "ff5", "ff5mom": "ff5"}
FF_MKT = ("ff3_mktrf", "ff5_mktrf")
MULTI_MODELS = ("macro", "trend", "trend_aqr") + tuple(FF_PRESETS) + ("etf",)
TIMING = {"hm": ("spy_up", "Up-market extra γ̂, max(0, x)", "% per %"),
          "tm": ("spy_sq", "Curvature γ̂, x²", "per unit of x²")}
ROLLING_WINDOW = {"daily": 63, "weekly": 26, "monthly": 24}  # decision 8; weekly 26 rows (decision 141(1))
# Decision 186(4): /fund's rolling chart takes a choice of window on daily views (the stability readout keeps 63 rows)
ROLL_CHOICES = (21, 30, 60, 63, 126, 252)
ROLL_CUSTOM = (10, 504)
ROLL_MIN_PER_PARAM = 3
ROLLING_MAX_COND = 1e10  # windows whose design matrix is worse conditioned than this are skipped (decision 18)
MACRO_DEFAULT = ["spy", "dfii10", "uup", "mtum", "uso"]  # decision 11
MACRO_OPTIONAL = ["qqq", "gld", "t10yie", "dgs2", "dgs10", "vixcls"]
TREND_FACTORS = ["tsmom", "spy"]   # decision 156(2): the Trend preset = TSMOM + the market factor
TREND_ID = fx.TSMOM.id
AQR_ID = fx.AQR_TSMOM.id
AQR_FACTORS = ["aqr_tsmom", "spy"]   # decision 158(2): the AQR preset = AQR TSMOM + the market factor
AQR_CORR_LABEL = "correlation with AQR TSMOM (same rows)"
CORR_LABEL = "correlation with TSMOM (same rows)"   # 156(5)
# Decision 186(2.8), stocks only: the Dimson lag is on by default under the models whose regressors are not New York
# closes (FRED values, futures settlements), off under the others (every regressor a New York close); an explicit choice
# wins; every other vehicle keeps decision 82(8).
STOCK_DIMSON_ON = ("macro", "trend", "trend_aqr")
VIF_FLAG = 5.0  # decision 7
SQUARES_MAX_POINTS = 300  # decision 9
SMALL_MONTHLY_N = 36  # Section 6: below this, monthly results are indicative only

UNITS = {"price": "% per %", "bp": "% per bp", "pts": "% per VIX point"}


class RegressionError(ValueError):
    """A request the lab cannot answer (unknown model or factor, too few rows). Maps to HTTP 400."""


def newey_west_lags(t: int) -> int:
    """L = floor(4 (T/100)^(2/9)), the Newey-West (1994) plug-in rule (decision 4)."""
    return int(math.floor(4.0 * (t / 100.0) ** (2.0 / 9.0)))


def display_name(factor: fx.Factor) -> str:
    """The name shown in the lab: FRED factors enter as changes, so they carry Δ ("Δ VIX"); price factors
    keep their names, since they enter as excess returns (the methodology says so)."""
    return f"Δ {factor.name}" if factor.kind == "fred" else factor.name


def _unit_kind(factor: fx.Factor) -> str:
    if factor.kind in ("price", "trend", "aqr", "ff", "etf", "industry"):
        return "price"
    return "bp" if factor.scale == 100 else "pts"


def _display_scale(factor: fx.Factor) -> float:
    """Raw estimates are decimal return per unit of the factor. Price factors are decimal per decimal
    (= % per %); FRED factors are decimal per bp (or point), shown as % per bp: × 100."""
    return 100.0 if factor.kind == "fred" else 1.0


def _first_close(fid: str) -> str | None:
    """The first date of a stored factor file (None when it is not stored on this machine)."""
    path = fx.factor_path(fid)
    if not path.exists():
        return None
    with path.open(encoding="utf-8") as fh:
        next(fh, None)
        row = next(fh, "")
    return row.split(",", 1)[0].strip() or None


def factor_cards() -> dict[str, Any]:
    """Decision 193(3): the hover card of every factor and of every ETF ticker, from the factor catalog only (factors.py:
    the name, the description and its "Built as" line; one source, no second text), keyed by factor id and by ticker.
    A ticker's card names the spreads it is a leg of; both carry the stored file's first date where there is one."""
    factors, tickers = {}, {}
    for fid, f in fx.FACTORS.items():
        factors[fid] = {"head": display_name(f), "short": short_name(fid), "body": f.description, "built": f.built,
                        "first": _first_close(fid) if f.kind in ("price", "fred") and fid != fx.SYNTHETIC_MARKET.id
                        else None}
    legs = {**fx.ETF_LEGS, **fx.INDUSTRY_LEGS}
    for fid, f in fx.FACTORS.items():
        if f.kind != "price" or fid == fx.SYNTHETIC_MARKET.id:
            continue
        used = [g for g, pair in legs.items() if fid in pair]
        built = f.built
        if used:
            spreads = [g for g in used if g in fx.ETF_LEGS]
            inds = [g for g in used if g in fx.INDUSTRY_LEGS]
            named = [f"{fx.FACTORS[g].name.split(' (')[0]} = {' − '.join(x.upper() for x in legs[g])}" for g in spreads]
            if inds:
                named.append(f"the {len(inds)} industry legs (<ETF> − SPY)" if len(inds) > 1
                             else f"{fx.FACTORS[inds[0]].name.split(' (')[0]} = {' − '.join(x.upper() for x in legs[inds[0]])}")
            built = ("Leg: " + "; ".join(named) + (", each" if len(named) > 1 else ",") + " the difference of daily total returns (Yahoo adjusted closes), "
                     "no T-bill subtracted" + (f". On its own: {f.built}" if fid in MACRO_DEFAULT + MACRO_OPTIONAL else ""))
        tickers[f.source_id] = {"head": f"{f.source_id}: {f.name}", "body": f.description, "built": built,
                                "first": _first_close(fid)}
    return {"factors": factors, "tickers": tickers}


def factor_catalog() -> list[dict[str, Any]]:
    out = []
    for fid in MACRO_DEFAULT + MACRO_OPTIONAL:
        f = fx.FACTORS[fid]
        df = fx.load_factor(fid)
        out.append({
            "id": fid, "name": display_name(f), "source_id": f.source_id, "kind": f.kind,
            "units": UNITS[_unit_kind(f)], "description": f.description,
            "first_date": df.index[0].strftime("%Y-%m-%d"), "last_date": df.index[-1].strftime("%Y-%m-%d"),
            "default": fid in MACRO_DEFAULT,
        })
    out.append(trend_entry())
    out.append(aqr_entry())
    out.append(ff_entry())
    out.append(etf_entry())
    return out


def etf_entry() -> dict[str, Any]:
    """186(3): the ETF preset's availability (kind "presets"): daily only; unavailable with the sentence when the legs'
    files are not downloaded on this machine; its optional tick (SMH − SPY) and every factor's description."""
    ok = fx.etf_available()
    return {"id": "etf_presets", "kind": "presets", "name": MODELS["etf"], "available": ok,
            "unavailable": None if ok else fx.ETF_MISSING, "daily_text": fx.ETF_DAILY,
            "note": ETF_NOT_FF,                         # decision 187(2)
            "factors": [{"id": f, "name": fx.FACTORS[f].name, "description": fx.FACTORS[f].description,
                         "optional": f in ETF_OPTIONAL} for f in ETF_PRESET[1:] + ETF_OPTIONAL]}


def ff_entry() -> dict[str, Any]:
    """164: the Fama–French presets' availability (not a tick box: kind "presets"); unavailable with the sentence when
    French's files are not downloaded on this machine."""
    from . import french
    ok = french.available()
    return {"id": "ff_presets", "kind": "presets", "name": "Fama–French presets", "available": ok,
            "unavailable": None if ok else french.MISSING_TEXT, "last_month": french.last_month() if ok else None}


def aqr_entry() -> dict[str, Any]:
    """158(2), the AQR tick box's catalog row: monthly only; unavailable with the sentence when not imported."""
    f = fx.AQR_TSMOM
    s = fx.load_aqr()
    s = s.dropna() if s is not None else None
    return {"id": f.id, "name": display_name(f), "source_id": f.source_id, "kind": f.kind, "units": UNITS["price"],
            "description": f.description, "default": False, "trend": True, "monthly_only": True,
            "daily_text": fx.AQR_DAILY, "available": s is not None and len(s) > 0,
            "unavailable": None if s is not None and len(s) else fx.AQR_MISSING,
            "first_date": str(s.index[0]) if s is not None and len(s) else None,
            "last_date": str(s.index[-1]) if s is not None and len(s) else None}


def trend_entry() -> dict[str, Any]:
    """156(2), (6): the TSMOM tick box's catalog row; when tsmom.json is missing, unavailable with the sentence."""
    f = fx.TSMOM
    r = fx.load_tsmom()
    return {"id": f.id, "name": display_name(f), "source_id": f.source_id, "kind": f.kind,
            "units": UNITS["price"], "description": f.description, "default": False, "trend": True,
            "available": r is not None, "unavailable": None if r is not None else fx.TSMOM_MISSING,
            "first_date": r.index[0].strftime("%Y-%m-%d") if r is not None else None,
            "last_date": r.index[-1].strftime("%Y-%m-%d") if r is not None else None}


def _source_text(f: fx.Factor) -> str:
    if f.id == fx.SYNTHETIC_MARKET.id:
        return "the market path stored in this synthetic series' file (synthetic.market; module D, decision 81(5))"
    if f.kind == "aqr":
        return ("AQR Capital Management, LLC, Time Series Momentum: Factors, Monthly, column TSMOM, imported by hand "
                "into data/factors/aqr_tsmom.csv (personal analysis; not redistributed); published with a lag")
    if f.kind == "trend":
        return ("MacroLab's headline 12-futures TSMOM factor, read from data/futures/tsmom.json through Lab 3's loader "
                "(cta_trend.headline; never the futures family files: the shared return panel's exception, 113(3)(a)(4))")
    if f.kind in ("etf", "industry"):
        a, b = (fx.ETF_LEGS if f.kind == "etf" else fx.INDUSTRY_LEGS)[f.id]
        return (f"Yahoo Finance adjusted closes of {fx.FACTORS[a].source_id} and {fx.FACTORS[b].source_id} "
                f"(distributions reinvested), data/factors/{a}.csv and {b}.csv")
    if f.kind == "price":
        return f"Yahoo Finance adjusted close of {f.source_id} (distributions reinvested), data/factors/{f.id}.csv"
    return (f"FRED series {f.source_id}, daily level placed on SPY's trading days with gaps carried forward "
            f"(filled days flagged), data/factors/{f.id}.csv")


def _construction_text(f: fx.Factor, view: str) -> str:
    if f.kind == "industry":
        a, b = fx.INDUSTRY_LEGS[f.id]
        return (f"{fx.FACTORS[a].source_id}'s simple return minus {fx.FACTORS[b].source_id}'s over exactly the series' own "
                + ("interval" if view == "daily" else "calendar month (each compounded from daily returns)")
                + "; an ETF spread, so no T-bill subtracted; the stock's industry leg, the stated exception to one factor "
                  "set (decision 191(4.1))")
    if f.kind == "etf":
        a, b = fx.ETF_LEGS[f.id]
        return (f"{fx.FACTORS[a].source_id}'s simple return minus {fx.FACTORS[b].source_id}'s over exactly the series' own "
                "interval; a long-only ETF spread, so no T-bill subtracted (decision 186(3)); not a Fama–French "
                "long-short factor")
    if f.kind == "aqr":
        return ("AQR's monthly return matched to the fund's calendar month; 12-month lookback, 1-month holding period, "
                "58 instruments (AQR's construction); a long/short excess return, so no T-bill subtracted (decision 158(2)); "
                "fund months after AQR's last month are outside the regression")
    if f.kind == "trend":
        core = ("the daily factor compounded over exactly the fund's own interval, ∏(1 + r) − 1 over the factor's own "
                "days; a fund date with no factor row is dropped, never filled" if view == "daily"
                else "the daily factor compounded to calendar months over its own days, ∏(1 + r) − 1; the partial first "
                     "month (2001-09) and the current month excluded")
        return f"{core}; a futures excess return, so no T-bill subtracted (decision 156(1))"
    if f.kind == "price":
        core = ("simple return over exactly the fund's own interval (previous fund date to this one)" if view == "daily"
                else "calendar-month return compounded from daily returns, ∏(1 + r_d) − 1; incomplete months excluded")
        return f"{core}, minus the same per-period T-bill rate as the fund (excess return)"
    unit = "basis points" if f.scale == 100 else "index points"
    if view == "daily":
        return f"change in level over the fund's own interval, in {unit}"
    return f"month-end level minus the previous month-end level, in {unit} (last available level in each month)"


def _t_interval(est: float, se: float, dof: int) -> tuple[float, float]:
    tcrit = float(_sp.t.ppf(0.975, dof))
    return est - tcrit * se, est + tcrit * se


def _crosses_zero(ci: tuple[float, float]) -> bool:
    return ci[0] < 0.0 < ci[1]


def _num(x) -> float | None:
    x = float(x)
    return x if math.isfinite(x) else None


RANK_WEIGHT = 1e-8          # 172(1): a column belongs to a dependency when its weight there exceeds this in absolute value
TEN_YEAR_SET = {"dgs10", "dfii10", "t10yie"}
TEN_YEAR_TEXT = ("This model cannot run here: 10-year Treasury yield, 10-year real yield (TIPS) and 10-year breakeven "
                 "inflation are exactly collinear on these rows (the breakeven is the nominal yield minus the real yield). "
                 "Untick one.")
COLLINEAR_TEXT = "This model cannot run here: these columns are exactly collinear on these rows: {names} (rank {r} of {k} columns)."


class CollinearError(RegressionError):
    """172(1): the design matrix (intercept included) has numerical rank below its column count; `columns` names the
    columns of every exact dependency."""

    def __init__(self, message: str, columns: list[str], rank: int, k: int):
        super().__init__(message)
        self.columns, self.rank, self.k = columns, rank, k


def rank_check(Xc: np.ndarray, names: list[str], ids: list[str] | None = None) -> None:
    """172(1): refuse a design whose numerical rank (`np.linalg.matrix_rank`, numpy's default tolerance) is below its
    column count. The dependencies are the right singular vectors whose singular values fall below the rank tolerance;
    each names the columns whose weight exceeds RANK_WEIGHT. `names` are display names, `ids` (optional) the factor ids
    with "_lag1" removed, used to recognise the 10-year triple. The VIF never decides this."""
    Xc = np.asarray(Xc, dtype=float)
    k = Xc.shape[1]
    r = int(np.linalg.matrix_rank(Xc))
    if r >= k:
        return
    _, s, vt = np.linalg.svd(Xc, full_matrices=True)
    tol = (s.max() if len(s) else 0.0) * max(Xc.shape) * np.finfo(float).eps
    sv = np.zeros(k)
    sv[:len(s)] = s
    named: list[int] = []
    for j in np.flatnonzero(sv <= tol):
        for c in np.flatnonzero(np.abs(vt[j]) > RANK_WEIGHT):
            if c not in named:
                named.append(int(c))
    named.sort()
    cols = [names[c] for c in named]
    base = {ids[c] for c in named} if ids is not None else set()
    if base == TEN_YEAR_SET:
        raise CollinearError(TEN_YEAR_TEXT, cols, r, k)
    raise CollinearError(COLLINEAR_TEXT.format(names=", ".join(cols), r=r, k=k), cols, r, k)


ETF_SYMBOL = {"etf_size": "Size", "etf_value": "Value", "etf_mom": "Momentum", "etf_quality": "Quality",
              "etf_lowvol": "LowVol", "etf_semis": "Semis"}
FF_SYMBOL = {"mkt_rf": r"\mathrm{Mkt\text{-}RF}", "smb": r"\mathrm{SMB}", "hml": r"\mathrm{HML}",
             "rmw": r"\mathrm{RMW}", "cma": r"\mathrm{CMA}", "mom": r"\mathrm{Mom}"}
# Decision 192: the factors within a model are toggles; `off` lists the unticked ones (any may be, down to one).
MARKET_ID = {"macro": "spy", "trend": "spy", "trend_aqr": "spy", "etf": "spy",
             **{m: FF_PRESETS[m][0] for m in FF_PRESETS}}
MARKET_OFF_TEXT = ("The market factor is not in this model: the remaining loadings absorb the series' market exposure "
                   "(omitted-variable bias), so a lone HML or SMB beta then mixes style with market.")
FF_SHORT = {"mkt_rf": "Mkt-RF", "smb": "SMB", "hml": "HML", "rmw": "RMW", "cma": "CMA", "mom": "Mom"}
TOGGLE_MODELS = ("trend", "trend_aqr") + tuple(FF_PRESETS) + ("etf",)   # macro keeps its own tick boxes (decision 11)


def short_name(fid: str) -> str:
    """192(3): a factor's short name in the factor-set line and on its toggle ("Mkt-RF", "HML", "Size", "XLK − SPY")."""
    if fid in fx.FF_COLUMN:
        return FF_SHORT[fx.FF_COLUMN[fid][1]]
    if fid in ETF_SYMBOL:
        return {"LowVol": "Low volatility", "Semis": "Semiconductors"}.get(ETF_SYMBOL[fid], ETF_SYMBOL[fid])
    if fid in fx.INDUSTRY_LEGS:
        return f"{fx.INDUSTRY_LEGS[fid][0].upper()} − SPY"
    return {"spy": "Market (SPY)", TREND_ID: "TSMOM", AQR_ID: "AQR TSMOM"}.get(fid, display_name(fx.FACTORS[fid]))


def model_factors() -> dict[str, list[dict[str, Any]]]:
    """192(1): each toggle model's factors in the model's order, with the market marked (the industry leg is added by
    the page for a stock with an industry ETF, and the ETF preset's optional semiconductors tick stays its own)."""
    sets = {"trend": [TREND_ID, "spy"], "trend_aqr": [AQR_ID, "spy"], **{m: list(v) for m, v in FF_PRESETS.items()},
            "etf": list(ETF_PRESET)}
    return {m: [{"id": f, "name": short_name(f), "full_name": display_name(fx.FACTORS[f]), "market": f == MARKET_ID[m]}
                for f in sets[m]] for m in TOGGLE_MODELS}


SHARES_NOTE = "the mean excess return is not distinguishable from 0 here; shares of it are unstable"
RESIDUAL_NOTE = ("The residual contributes nothing to the mean (its mean is zero for OLS with an intercept); its part is "
                 "in the variance (SSE / SST).")


def column_symbol(col: str, model: str) -> str:
    """172(2): the TeX symbol of a regressor column in the fitted equation, with its time subscript (t, or t-1 for the
    Dimson lag): price factors by ticker, FRED changes with a Δ, the Fama–French columns by French's names."""
    sub = "t-1" if col.endswith("_lag1") else "t"
    if model in TIMING and col == TIMING[model][0]:
        return r"\max(0,\,\mathrm{SPY}_{t})" if model == "hm" else r"\mathrm{SPY}_{t}^{2}"
    fid = col.removesuffix("_lag1")
    f = fx.FACTORS[fid]
    if f.kind == "fred":
        return rf"\Delta\mathrm{{{f.source_id}}}_{{{sub}}}"
    if fid in fx.FF_IDS:
        return FF_SYMBOL[fx.FF_COLUMN[fid][1]] + f"_{{{sub}}}"
    if fid == TREND_ID:
        return rf"\mathrm{{TSMOM}}_{{{sub}}}"
    if fid == AQR_ID:
        return rf"\mathrm{{TSMOM}}^{{\mathrm{{AQR}}}}_{{{sub}}}"
    if fid == fx.SYNTHETIC_MARKET.id:
        return rf"\mathrm{{MKT}}^{{\mathrm{{syn}}}}_{{{sub}}}"
    if fid in ETF_SYMBOL:                               # 186(3): the ETF spreads by what they measure
        return rf"\mathrm{{{ETF_SYMBOL[fid]}}}_{{{sub}}}"
    if fid in fx.INDUSTRY_LEGS:                         # 191(4.1): the industry leg by its ETF
        return rf"\mathrm{{Ind}}^{{\mathrm{{{fx.INDUSTRY_LEGS[fid][0].upper()}}}}}_{{{sub}}}"
    return rf"\mathrm{{{f.source_id}}}_{{{sub}}}"


def decomposition(y: np.ndarray, X: pd.DataFrame, params: pd.Series, resid: np.ndarray, sse: float, sst: float,
                  P: int, model: str) -> dict[str, Any]:
    """172(2): the mean excess return over the fitted rows split into alpha and one contribution per column,
    ȳ = α̂ + Σ β̂ₖ x̄ₖ (the residual's mean is zero for OLS with an intercept). Raw units: y decimal per period; each
    contribution β̂ₖ x̄ₖ decimal per period (the page shows %). With the Dimson lag, a subtotal per factor."""
    y = np.asarray(y, dtype=float)
    n = len(y)
    ybar = float(y.mean())
    s = float(np.std(y, ddof=1)) if n > 1 else float("nan")
    half = float(_sp.t.ppf(0.975, n - 1)) * s / math.sqrt(n) if n > 1 else float("nan")
    unstable = bool(ybar - half <= 0 <= ybar + half)
    rows = []
    for col in X.columns:
        b = float(params[col])
        xbar = float(X[col].mean())
        timing = model in TIMING and col == TIMING[model][0]
        fid = None if timing else col.removesuffix("_lag1")
        f = None if timing else fx.FACTORS[fid]
        kind = "timing_" + model if timing else _unit_kind(f)
        rows.append({"term": col, "factor": fid, "lag": 1 if col.endswith("_lag1") else 0,
                     "name": TIMING[model][1] if timing else display_name(f) + (" (lag 1)" if col.endswith("_lag1") else ""),
                     "symbol": column_symbol(col, model), "beta": b,
                     "beta_display_scale": 1.0 if timing else _display_scale(f),
                     "beta_units": TIMING[model][2] if timing else UNITS[_unit_kind(f)],
                     "xbar": xbar, "xbar_kind": kind,
                     "contribution": b * xbar, "contribution_annual": b * xbar * P,
                     "share": b * xbar / ybar if ybar else None})
    alpha = float(params["const"])
    total = alpha + sum(r["contribution"] for r in rows)
    subtotals = []
    for r in rows:
        if r["lag"]:
            same = next(x for x in rows if x["term"] == r["factor"])
            c = same["contribution"] + r["contribution"]
            subtotals.append({"factor": r["factor"], "name": same["name"], "contribution": c,
                              "contribution_annual": c * P, "share": c / ybar if ybar else None})
    ebar = float(np.mean(resid))
    return {"rows": rows, "subtotals": subtotals, "n": n, "periods_per_year": P,
            "alpha": {"estimate": alpha, "annual": alpha * P, "share": alpha / ybar if ybar else None},
            "residual": {"mean": ebar, "contribution": 0.0, "sse_over_sst": sse / sst if sst else None,
                         "note": "zero for OLS with an intercept"},
            "total": total, "total_annual": total * P, "ybar": ybar, "ybar_annual": ybar * P,
            "ybar_ci": [ybar - half, ybar + half], "shares_unstable": unstable,
            "shares_note": SHARES_NOTE if unstable else None, "residual_sentence": RESIDUAL_NOTE,
            "annual_header": "×P (arithmetic), not compound"}


def _fit(y: np.ndarray, X: pd.DataFrame, lags: int):
    Xc = sm.add_constant(X, has_constant="add")
    ols = sm.OLS(y, Xc).fit()
    nw = sm.OLS(y, Xc).fit(cov_type="HAC", cov_kwds={"maxlags": lags, "use_correction": True})
    return Xc, ols, nw


def ols_nw(y: np.ndarray, X: pd.DataFrame, lags: int | None = None) -> dict[str, Any]:
    """The shared engine's plain fit for other Labs (decision 119(4)): OLS with a constant, Newey-West standard errors
    (lag rule of decision 4 unless given), and each regressor's VIF. Same `_fit` as the regression lab."""
    lags = newey_west_lags(len(y)) if lags is None else lags
    rank_check(sm.add_constant(X, has_constant="add").to_numpy(dtype=float), ["intercept"] + [str(c) for c in X.columns])
    Xc, ols, nw = _fit(np.asarray(y, float), X, lags)
    vifs = {c: float(variance_inflation_factor(Xc.to_numpy(), j)) for j, c in enumerate(Xc.columns) if c != "const"}
    return {"params": nw.params, "se_nw": nw.bse, "t_nw": nw.tvalues, "cov_nw": nw.cov_params(), "r2": float(ols.rsquared),
            "r2_adj": float(ols.rsquared_adj), "n": int(len(y)), "lags": lags, "vifs": vifs,
            "resid_var": float(np.var(ols.resid, ddof=Xc.shape[1])), "resid": ols.resid, "dof": int(ols.df_resid),
            # 136 A6: the sums of squares as the regression lab spells them (SST total, SSR regression (explained),
            # SSE error (residual)) and the fitted values.
            "sst": float(ols.centered_tss), "ssr": float(ols.ess), "sse": float(ols.ssr), "fitted": ols.fittedvalues}


def partial_regression(y: np.ndarray, X: pd.DataFrame, col: str) -> dict[str, Any]:
    """Frisch-Waugh-Lovell for one regressor (decision 18, A4; shared with Lab 3, decision 136 A6): y and X[col] each
    regressed on an intercept and the other columns; the residuals e_y, e_x, the slope (= the full model's β̂), and the
    partial sums SST_partial = Σe_y², SSE = Σ(e_y − β̂ e_x)² (= the full SSE), SSR_partial = β̂² Σe_x²,
    partial R² = SSR_partial / SST_partial."""
    others = X.drop(columns=[col]).to_numpy()
    e_y = _resid(np.asarray(y, dtype=float), others)
    e_x = _resid(X[col].to_numpy(dtype=float), others)
    slope = float(np.sum(e_x * e_y) / np.sum(e_x * e_x))
    resid = e_y - slope * e_x
    sst_partial = float(np.sum(e_y ** 2))  # e_y has mean 0 (the intercept is among the other regressors)
    sse = float(np.sum(resid ** 2))
    ssr_partial = float(slope ** 2 * np.sum(e_x ** 2))
    return {"e_x": e_x, "e_y": e_y, "slope": slope, "sse": sse, "sst_partial": sst_partial,
            "ssr_partial": ssr_partial, "partial_r2": ssr_partial / sst_partial if sst_partial > 0 else None}


def run(slug: str, view: str | None = None, window: str = "latest", model: str = "one",
        factors: list[str] | None = None, dimson: bool | None = None,
        edits: dict[int, float] | None = None, av: str | None = None,
        start: str | None = None, end: str | None = None, roll: int | None = None,
        industry: str | None = None, off: list[str] | None = None) -> dict[str, Any]:
    if model not in MODELS:
        raise RegressionError(f"model {model!r} must be one of {sorted(MODELS)}")
    if roll is not None:                                # 186(4.2): a menu value or a custom length within the bounds
        if isinstance(roll, bool) or int(roll) != roll or not ROLL_CUSTOM[0] <= int(roll) <= ROLL_CUSTOM[1]:
            raise RegressionError(f"the rolling window must be a whole number of rows from {ROLL_CUSTOM[0]} to "
                                  f"{ROLL_CUSTOM[1]} (the menu: {', '.join(map(str, ROLL_CHOICES))})")
        roll = int(roll)
    if model not in MODELS:
        raise RegressionError(f"model {model!r} must be one of {sorted(MODELS)}")
    ids = (list(dict.fromkeys(factors or MACRO_DEFAULT)) if model == "macro"
           else list(TREND_FACTORS) if model == "trend" else list(AQR_FACTORS) if model == "trend_aqr"
           else list(FF_PRESETS[model]) if model in FF_PRESETS
           else list(ETF_PRESET) + [f for f in ETF_OPTIONAL if f in (factors or [])] if model == "etf" else ["spy"])
    own_note = None                                     # 163(2): a benchmark that is also a regressor is left out
    ind = None                                          # 191(4.1): the industry leg, <ETF> − SPY, an ETF spread
    if industry:
        ind = fx.industry_id(industry)
        if ind is None:
            raise RegressionError(f"industry {industry!r} must be one of "
                                  f"{', '.join(e.upper() for e in fx.INDUSTRY_ETFS)}")
        if model in FF_PRESETS or model == "etf":       # the stated exception: joins a Fama–French or the ETF preset
            ids = ids + [ind]
        else:
            ind = None
    off = list(dict.fromkeys(off or []))                # 192(1): the reader's unticked factors, within the model's set
    if off:
        if model in ("one", "hm", "tm"):
            raise RegressionError(f"the {MODELS[model]} model has no factor toggles")
        stray = [f for f in off if f not in ids]
        if stray:
            raise RegressionError(f"not a factor of this model: {', '.join(stray)}")
        ids = [f for f in ids if f not in off]
        if not ids:
            raise RegressionError("choose at least one factor: every factor of this model is unticked")
        if ind and ind in off:
            ind = None
    from . import series as _sr
    from . import french as _fr
    if model in FF_PRESETS:
        if not _fr.available():
            raise RegressionError(_fr.MISSING_TEXT)
        if slug in _sr.FRENCH_BENCHMARKS:               # 164: the US total market is French's own market
            own_note = "The US total market is the series itself (French's Mkt-RF); left out of this model"
            ids = [f for f in ids if f not in FF_MKT]
    bench = _sr.BENCHMARKS.get(slug)
    if model == "etf" and not fx.etf_available():
        raise RegressionError(fx.ETF_MISSING)
    if model == "etf" and bench:                        # 186(3.4): 163(2) extended to the legs of every factor
        legs = ({"spy"} if "spy" in ids else set()) | {leg for f in ids if f in fx.ETF_LEGS for leg in fx.ETF_LEGS[f]}
        if bench.get("factor") in legs or bench["ticker"].lower() in legs:
            raise RegressionError(LEG_TEXT.format(t=bench["ticker"]))
    if ind and bench:                                   # 191(4.1): 163(2) and 186(3.4)'s refusal extends to it
        legs = set(fx.INDUSTRY_LEGS[ind])
        if bench.get("factor") in legs or bench["ticker"].lower() in legs:
            raise RegressionError(LEG_TEXT.format(t=bench["ticker"]))
    if ind and not fx.factor_path(fx.INDUSTRY_LEGS[ind][0]).exists():
        raise RegressionError(fx.INDUSTRY_MISSING.format(t=fx.INDUSTRY_LEGS[ind][0].upper()))
    if bench and bench.get("factor") in ids:
        own_note = f"{bench['ticker']} is the series itself; left out of this model"
        ids = [f for f in ids if f != bench["factor"]]
        if model in ("one", "hm", "tm") or not ids:
            raise RegressionError(f"{own_note}; no regressor is left: choose the macro or a trend model")
    # 192(2): the market unticked by the reader (not left out because the series is the market) gets one caution line
    market_off = (MARKET_OFF_TEXT if model in MULTI_MODELS and MARKET_ID[model] not in ids and own_note is None
                  and (MARKET_ID[model] in off or (model == "macro" and factors is not None)) else None)
    trend = None
    if TREND_ID in ids:                                # 156(6): never computed without the stored factor
        trend = fx.load_tsmom()
        if trend is None:
            raise RegressionError(fx.TSMOM_MISSING)
    aqr = None
    if AQR_ID in ids:                                  # 158(2): not imported here, or a daily view: the sentence
        aqr = fx.load_aqr()
        if aqr is None:
            raise RegressionError(fx.AQR_MISSING)
    # same window, chosen period (decision 92(4)) and partial-month rules as the tear sheet: factors are aligned to it
    data = ts.tearsheet(slug, view, window, start=start, end=end)
    if AQR_ID in ids and data["view"] == "daily":
        raise RegressionError(fx.AQR_DAILY)
    if model == "etf" and data["view"] != "daily":       # 186(3.3): daily views only
        raise RegressionError(fx.ETF_DAILY)
    synthetic = data.get("provenance") == "synthetic"
    # Decision 82(8): synthetic series have no stale prices by construction, so the Dimson lag defaults to off for
    # them; real series keep it on. An explicit choice always wins.
    dimson_default = not synthetic
    if data.get("vehicle") == "stock":                  # 186(2.8): a stock's default by model (New York closes or not)
        dimson_default = model in STOCK_DIMSON_ON
    if dimson is None:
        dimson = dimson_default
    allowed = (MACRO_DEFAULT + MACRO_OPTIONAL + [TREND_ID, AQR_ID] + ([fx.SYNTHETIC_MARKET.id] if synthetic else [])
               + (fx.FF_IDS if model in FF_PRESETS else []) + (fx.ETF_IDS if model == "etf" else [])
               + ([ind] if ind else []))
    unknown = [f for f in ids if f not in allowed]
    if unknown:
        raise RegressionError(f"unknown factor(s): {', '.join(unknown)}"
                              + (" (the synthetic market exists only for synthetic series)"
                                 if fx.SYNTHETIC_MARKET.id in unknown else ""))
    if not ids:
        raise RegressionError("choose at least one factor")
    extra = {}
    if fx.SYNTHETIC_MARKET.id in ids:                  # decision 81(5): the series' own stored market path
        from . import series as sr
        from . import synthetic as syn
        extra[fx.SYNTHETIC_MARKET.id] = syn.market_closes(sr.load(slug))
    if trend is not None:
        extra[TREND_ID] = trend
    if aqr is not None:
        extra[AQR_ID] = aqr

    view = data["view"]
    s = data["series"]
    P = data["periods_per_year"]
    dates = pd.DatetimeIndex(s["dates"])
    r = np.array(s["r"], dtype=float)
    for i, v in (edits or {}).items():
        i = int(i)
        if not 0 <= i < len(r):
            raise RegressionError(f"edited row {i} is outside the sample")
        if not math.isfinite(float(v)) or float(v) <= -1.0:
            raise RegressionError("an edited return must be a number above −100%")
        r[i] = float(v)
    rf = np.array(s["rf"], dtype=float)
    y_all = r - rf
    use_dimson = bool(dimson) and view == "daily"

    as_of = date.fromisoformat(data["retrieved_utc"][:10])
    # Daily: the first row's interval starts at the fund's own previous date (the row before the window,
    # or the market day before the series' first return), as the tear sheet's growth path does.
    first_start = data["popup"]["start_date"] if view == "daily" else None
    ff_rf_note = None
    if model in FF_PRESETS:                 # 164(1)(2): r − RF from the preset's own French file
        rf, _ = _fr.rf_values(FF_RF_FILE[model], dates, view, first_start)
        y_all = r - rf
        ff_rf_note = f"French's one-month T-bill (RF) from the {FF_RF_FILE[model][2]}-factor file, same period"
    panel = fx.factor_panel(dates, view, ids, rf, as_of, first_start=first_start, extra=extra)
    n0 = len(r)
    cols: dict[str, np.ndarray] = {}
    for fid in ids:
        cols[fid] = panel["values"][fid]
        if use_dimson:
            cols[f"{fid}_lag1"] = np.concatenate([[np.nan], panel["values"][fid][:-1]])
    if model in TIMING:
        x_m = panel["values"]["spy"]
        cols[TIMING[model][0]] = np.maximum(x_m, 0.0) if model == "hm" else x_m ** 2
    X_all = pd.DataFrame(cols, index=dates)

    # Drop rules (decisions 3 and 5), each row counted once under its first reason.
    first_row = np.zeros(n0, dtype=bool)
    if use_dimson:
        first_row[0] = True
    history = np.zeros(n0, dtype=bool)
    gap = np.zeros(n0, dtype=bool)
    no_row = np.zeros(n0, dtype=bool)                  # 156(4): a fund date with no TSMOM row (dropped, never filled)
    after_aqr = np.zeros(n0, dtype=bool)               # 158(2): fund months after AQR's last month
    after_ff = np.zeros(n0, dtype=bool)                # 164: fund rows after French's last date (never filled)
    for fid, um in panel.get("unmatched", {}).items():
        if fid == AQR_ID:
            after_aqr |= um
        elif fid in fx.FF_IDS:
            after_ff |= um
        else:
            no_row |= um
    for fid in ids:
        v = panel["values"][fid]
        history |= np.isnan(v)
        gap |= panel["gap"][fid]
        if use_dimson:
            history[1:] |= np.isnan(v[:-1])
            gap[1:] |= panel["gap"][fid][:-1]
    history |= np.isnan(y_all)                         # 164: no French RF for the row (before its history)
    reason_first = first_row
    reason_after = (after_aqr | after_ff) & ~reason_first
    reason_no_row = no_row & ~reason_first & ~reason_after
    reason_history = history & ~reason_first & ~reason_no_row & ~reason_after
    reason_gap = gap & ~reason_first & ~reason_history & ~reason_no_row & ~reason_after
    keep = ~(reason_first | reason_after | reason_no_row | reason_history | reason_gap)
    n = int(keep.sum())
    k = X_all.shape[1]
    if n < k + 3:
        raise RegressionError(f"This model cannot run here: only {n} usable rows for {k} factor columns. "
                              "Choose a longer period or fewer factors.")

    y = y_all[keep]
    X = X_all[keep]
    used_dates = dates[keep]
    names, bases = ["intercept"], [None]
    for col in X.columns:                              # 172(1): display names for the refusal
        if model in TIMING and col == TIMING[model][0]:
            names.append(TIMING[model][1]); bases.append(None); continue
        fid = col.removesuffix("_lag1")
        names.append(display_name(fx.FACTORS[fid]) + (" (lag 1)" if col.endswith("_lag1") else "")); bases.append(fid)
    rank_check(sm.add_constant(X, has_constant="add").to_numpy(dtype=float), names, bases)
    lags = newey_west_lags(n)
    Xc, ols, nw = _fit(y, X, lags)
    dof = n - k - 1
    tcrit = float(_sp.t.ppf(0.975, dof))
    vifs = {c: float(variance_inflation_factor(Xc.to_numpy(), j)) for j, c in enumerate(Xc.columns) if c != "const"}

    def coef(term: str, factor_id: str | None, lag: int, scale: float, units: str, est_scale: float = 1.0):
        est = float(ols.params[term]) * est_scale
        se_o = float(ols.bse[term]) * est_scale
        se_n = float(nw.bse[term]) * est_scale
        ci_o = _t_interval(est, se_o, dof)
        ci_n = _t_interval(est, se_n, dof)
        row = {
            "term": term, "factor": factor_id, "lag": lag, "units": units, "display_scale": scale,
            "estimate": est, "se_ols": se_o, "se_nw": se_n, "t_ols": est / se_o if se_o else None,
            "t_nw": est / se_n if se_n else None, "ci_ols": list(ci_o), "ci_nw": list(ci_n),
            "crosses_zero_ols": _crosses_zero(ci_o), "crosses_zero_nw": _crosses_zero(ci_n),
        }
        return row

    coefficients = []
    for col in X.columns:
        if model in TIMING and col == TIMING[model][0]:
            row = coef(col, "spy", 0, 1.0, TIMING[model][2])
            s_x = float(np.std(X[col].to_numpy(), ddof=1))
            row.update({"std_beta": row["estimate"] * s_x, "factor_sd": s_x, "vif": vifs[col],
                        "vif_flag": vifs[col] > VIF_FLAG, "name": TIMING[model][1], "timing": True})
            coefficients.append(row)
            continue
        fid = col.removesuffix("_lag1")
        f = fx.FACTORS[fid]
        row = coef(col, fid, 1 if col.endswith("_lag1") else 0, _display_scale(f), UNITS[_unit_kind(f)])
        s_x = float(np.std(X[col].to_numpy(), ddof=1))
        row["std_beta"] = row["estimate"] * s_x  # decimal return per one-standard-deviation factor move
        row["factor_sd"] = s_x
        row["vif"] = vifs[col]
        row["vif_flag"] = vifs[col] > VIF_FLAG
        row["name"] = display_name(f) + (" (lag 1)" if row["lag"] else "")
        coefficients.append(row)

    alpha = coef("const", None, 0, 100.0, "% per period")
    alpha_annual = {
        "estimate": alpha["estimate"] * P, "se_ols": alpha["se_ols"] * P, "se_nw": alpha["se_nw"] * P,
        "ci_ols": [c * P for c in alpha["ci_ols"]], "ci_nw": [c * P for c in alpha["ci_nw"]],
        "t_ols": alpha["t_ols"], "t_nw": alpha["t_nw"],
        "crosses_zero_ols": alpha["crosses_zero_ols"], "crosses_zero_nw": alpha["crosses_zero_nw"],
    }

    # Dimson sums b0 + b1 with Var(b0 + b1) = Var b0 + Var b1 + 2 Cov(b0, b1) (decision 3).
    dimson_sums = []
    if use_dimson:
        cov_o, cov_n = ols.cov_params(), nw.cov_params()
        for fid in ids:
            a, b = fid, f"{fid}_lag1"
            total = float(ols.params[a] + ols.params[b])
            var_o = float(cov_o.loc[a, a] + cov_o.loc[b, b] + 2 * cov_o.loc[a, b])
            var_n = float(cov_n.loc[a, a] + cov_n.loc[b, b] + 2 * cov_n.loc[a, b])
            se_o, se_n = math.sqrt(var_o), math.sqrt(var_n)
            f = fx.FACTORS[fid]
            dimson_sums.append({
                "factor": fid, "name": display_name(f), "units": UNITS[_unit_kind(f)], "display_scale": _display_scale(f),
                "estimate": total, "se_ols": se_o, "se_nw": se_n, "t_ols": total / se_o, "t_nw": total / se_n,
                "ci_ols": list(_t_interval(total, se_o, dof)), "ci_nw": list(_t_interval(total, se_n, dof)),
                "crosses_zero_nw": _crosses_zero(_t_interval(total, se_n, dof)),
                "crosses_zero_ols": _crosses_zero(_t_interval(total, se_o, dof)),
            })

    sst, ssr, sse = float(ols.centered_tss), float(ols.ess), float(ols.ssr)
    timing = _timing_block(model, ols, nw, X, dof) if model in TIMING else None

    # Scatter (8C) for the one-factor and timing models: fund excess against market excess on the same rows,
    # with the plain same-day fit (no lag term; for HM/TM including the timing term, so the curve is the kinked
    # line or the parabola), so the line or curve, the mean line and the squares belong together.
    scatter = None
    if model in ("one", "hm", "tm"):
        x = X["spy"].to_numpy()
        plain_cols = [x] + ([X[TIMING[model][0]].to_numpy()] if model in TIMING else [])
        plain = sm.OLS(y, sm.add_constant(np.column_stack(plain_cols))).fit()
        yhat = plain.fittedvalues
        scatter = {
            "x": [float(v) for v in x], "y": [float(v) for v in y], "yhat": [float(v) for v in yhat],
            "dates": [d.strftime("%Y-%m-%d") for d in used_dates], "ybar": float(np.mean(y)),
            "alpha": float(plain.params[0]), "beta": float(plain.params[1]),
            "gamma": float(plain.params[2]) if model in TIMING else None,
            "curve": model if model in TIMING else "line",
            "sst": float(plain.centered_tss), "ssr": float(plain.ess), "sse": float(plain.ssr),
            "r2": float(plain.rsquared),
            "plain_line": use_dimson, "squares_all": n <= SQUARES_MAX_POINTS,
        }

    added_variable = (_added_variable(y, X, ols, av, model, used_dates)
                      if model in ("hm", "tm") + MULTI_MODELS else None)
    multi = model in MULTI_MODELS
    roll_target = (added_variable["base_factor"] if multi else "spy")
    roll_cols = list(X.columns) if multi else (["spy", "spy_lag1"] if use_dimson else ["spy"])
    # 186(4): on daily views the reader's window; the default (63) keeps today's behaviour, any other choice must hold at
    # least ROLL_MIN_PER_PARAM rows per parameter of the rolling fit (its own columns plus the intercept)
    # (the refusal is the rolling block's own: the rest of the regression stands and the menu stays usable)
    roll_window, roll_refused = ROLLING_WINDOW[view], None
    if view == "daily" and roll is not None and roll != ROLLING_WINDOW["daily"]:
        need = ROLL_MIN_PER_PARAM * (len(roll_cols) + 1)
        if roll < need:
            roll_refused = (f"A {roll}-row rolling window is too short for this model: it needs at least {need} rows "
                            f"({ROLL_MIN_PER_PARAM} per parameter × {len(roll_cols) + 1} parameters, the intercept "
                            "included). Choose a longer window.")
        roll_window = roll
    rolling = _rolling(y, X[roll_cols], roll_target, use_dimson, roll_window, used_dates, model)
    roll_sd = {"dates": list(rolling["dates"]), "s": rolling.pop("_resid_sd")}
    if roll_refused:
        rolling.update({"refused": roll_refused, "dates": [], "beta": [], "se": [], "band": [], "gap_flags": [],
                        "gap_windows": 0, "caution": ""})
    rolling["roll_choices"] = list(ROLL_CHOICES) if view == "daily" else []
    rolling["roll_custom"] = list(ROLL_CUSTOM) if view == "daily" else []
    rolling["default_window"] = ROLLING_WINDOW[view]
    diagnostics = _diagnostics(ols.resid.to_numpy(), P)
    # Decision 140(3): the stability readout and the influence line beside β̂ in the one-factor model (on the
    # same-day one-factor fit on the same rows when the Dimson lag is in, as the scatter).
    stab = infl = None
    single = [c for c in X.columns if not c.endswith("_lag1")]
    # 192(4): a model the reader's ticks reduce to one regressor is a one-factor model: the readout tracks that factor
    reduced_one = (model in MULTI_MODELS and len(single) == 1 and (bool(off) or (model == "macro" and factors is not None)))
    if model == "one" or reduced_one:
        xs = X["spy" if model == "one" else single[0]].to_numpy()
        stab = stability(y, xs, ROLLING_WINDOW[view], "monthly" if view == "monthly" else "daily")
        infl = influence(y, xs, used_dates, use_dimson)
        stab["basis"] = SAME_DAY_NOTE if use_dimson else ""

    stock = (stock_block(y, X, ols, model, use_dimson, dimson_sums, P, dof, used_dates, roll_window,
                         None if roll_refused else roll_sd)
             if data.get("vehicle") == "stock" else None)     # 191(4.2)-(4.4): single names only
    warnings = []
    if view == "monthly" and n < SMALL_MONTHLY_N:
        warnings.append(f"Only {n} monthly observations (fewer than {SMALL_MONTHLY_N}): indicative only.")
    flagged = [c["name"] for c in coefficients if c["vif_flag"]]
    if flagged:
        warnings.append(f"VIF above {VIF_FLAG:g} (factors overlap strongly): {', '.join(flagged)}.")

    if model in TIMING:
        warnings.append("Market-timing γ̂ is a statistical description, not a finding of skill: see the note.")
    if market_off:
        warnings.append(market_off)
    dropped = {"dimson_first_row": int(reason_first.sum()), "factor_history": int(reason_history.sum()),
               "fred_gap": int(reason_gap.sum())}
    if TREND_ID in ids:
        dropped["trend_no_row"] = int(reason_no_row.sum())
    if AQR_ID in ids:
        dropped["aqr_after_last"] = int(reason_after.sum())
    if model in FF_PRESETS:
        dropped["ff_after_last"] = int(reason_after.sum())
    correlations = trend_correlations(X) if TREND_ID in X.columns else None
    aqr_correlations = trend_correlations(X, AQR_ID, AQR_CORR_LABEL) if AQR_ID in X.columns else None
    methodology = {
        "sample": {
            "view": view, "frequency": "daily" if view == "daily" else "monthly", "periods_per_year": P,
            "window": data["window"], "n_window": n0, "n_used": n,
            "first_used": used_dates[0].strftime("%Y-%m-%d"), "last_used": used_dates[-1].strftime("%Y-%m-%d"),
            "text": (f"{n} {'daily' if view == 'daily' else 'monthly'} returns used, "
                     f"{used_dates[0]:%d %b %Y} to {used_dates[-1]:%d %b %Y}"
                     f" ({n0} in the {'window' if view == 'daily' else 'series'}; {n0 - n} dropped)"),
        },
        "dependent": {
            "name": data["name"], "source": data["source"], "provenance": data["provenance"],
            "construction": ("fund return minus the per-period T-bill rate (excess return)"
                             + ("; monthly returns compounded from daily, incomplete months excluded"
                                if view == "monthly" and data["frequency"] == "daily" else "")),
        },
        "risk_free": (f"{ff_rf_note} (decision 164; DTB3 for every other model)" if ff_rf_note else
                      "FRED DTB3 3-month T-bill, discount quote d turned into a bond-equivalent yield "
                      "y = 365d / (360 − 91d), then (1 + y)^(1/P) − 1 per period; daily: last quote on or "
                      "before each date; monthly: the quote on the first available date of each month"),
        "factors": [
            {"id": fid, "name": display_name(fx.FACTORS[fid]), "source": _source_text(fx.FACTORS[fid]),
             "construction": _construction_text(fx.FACTORS[fid], view),
             "units": UNITS[_unit_kind(fx.FACTORS[fid])],
             "history": (lambda h: f"{h[0]:%d %b %Y} to {h[1]:%d %b %Y}")(_factor_span(fid, extra))
             + (" (rows before the factor's start are outside the regression, counted as missing factor history)"
                if fid == TREND_ID else "")} if fid != AQR_ID else
            {"id": fid, "name": display_name(fx.FACTORS[fid]), "source": _source_text(fx.FACTORS[fid]),
             "construction": _construction_text(fx.FACTORS[fid], view), "units": UNITS["price"],
             "history": f"{extra[fid].dropna().index[0]} to {extra[fid].dropna().index[-1]} (monthly)"}
            for fid in ids
        ],
        "alignment": ("each factor value covers exactly the same interval as the fund return on that row "
                      "(previous fund date to this one)" if view == "daily"
                      else "factor months matched to the fund's calendar months (month-end dates)"),
        "drops": ("rows dropped: missing factor history; FRED gap rule (a carried-forward day and the day "
                  "after it)" + ("; with Dimson, also rows whose lagged FRED change is affected, and the "
                                 "window's first row (no lag)" if use_dimson else "")
                  if view == "daily" else "rows dropped: missing factor history (no FRED gap rule on month-end levels)"),
        "estimation": (f"ordinary least squares with an intercept (statsmodels {statsmodels.__version__}); "
                       f"Newey-West standard errors with L = floor(4 (T/100)^(2/9)) = {lags} lags, Bartlett kernel, "
                       f"small-sample factor T/(T − k − 1); t-statistics and 95% intervals from the t-distribution "
                       f"with T − k − 1 = {dof} degrees of freedom"),
        "dimson": ("one lag of every factor (stale-price adjustment); summed betas b0 + b1 with "
                   "SE √(Var b0 + Var b1 + 2 Cov(b0, b1))"
                   + ("; in the timing model the lag enters as a linear term only, the timing term is same-day"
                      if model in TIMING else "") if use_dimson else
                   ("off" if view == "daily" else "not used for monthly regressions")),
        "model": _model_text(model),
        "added_variable": ("for the chosen regressor j: y and x_j are each regressed on all the other regressors "
                           "(with an intercept); the plot shows the two residual series. By the Frisch-Waugh-Lovell "
                           "theorem its slope equals β̂_j of the full model and its residuals are the full model's"
                           if added_variable else "not used for the one-factor model (the scatter shows it)"),
        "rolling": rolling["method"],
        "diagnostics": diagnostics["method"],
    }
    if TREND_ID in ids:                                # 156(1), (3), (5)
        methodology["trend"] = (
            f"TSMOM is the headline {len(_ct_families())}-futures factor (the four sectors weighted equally, decision "
            "155(1)), an excess "
            "return with no T-bill subtracted; Lab 1 reads Lab 3's stored tsmom.json through its loader, never the "
            "futures family files (the shared return panel's exception, 113(3)(a)(4)). " + fx.DIMSON_NOTE + ". "
            + _cta_fx_note() + ". "
            + _cta_book_note() + " "
            "Its correlation with every other regressor is shown over the regression's rows")
        methodology["drops"] += "; a fund date with no TSMOM row is dropped (never filled)"
    if model in FF_PRESETS:                            # 164: one plain line per factor (decision 161's rules)
        import json as _json
        mp = fx.FACTORS_DIR / "ff.meta.json"
        gap = (_json.loads(mp.read_text(encoding="utf-8")).get("monthly_mkt_rf_gap") or {}) if mp.exists() else {}
        cols_in = {fx.FF_COLUMN[f][1] for f in FF_PRESETS[model]}
        label = {"mkt_rf": "Mkt-RF", "smb": "SMB", "hml": "HML", "rmw": "RMW", "cma": "CMA", "mom": "Mom"}
        methodology["ff"] = (
            "; ".join(f"{label[c]}: {fx.FF_PLAIN[c]}" for c in label if c in cols_in) + ". "
            f"This preset reads the {FF_RF_FILE[model][2]}-factor file (Mom from the momentum file); FF3's SMB is not "
            "FF5's (the 3-factor SMB comes from the book-to-market sort only, the 5-factor SMB averages three sorts). "
            "The two files' monthly Mkt-RF can differ by a few basis points"
            + (f" ({gap.get('months')} months, at most {gap.get('largest_pp')} pp, in the stored files)" if gap else "")
            + ". The series' excess return uses French's one-month T-bill (RF) from the same file and period (DTB3 for "
            "every other model); the factors are long/short excess returns, no T-bill subtracted; no Growth column "
            "(it is −HML). Daily: each factor and RF compounded over the series' own interval, ∏(1 + f) − 1 "
            "(factors.align_trend_daily, the interval rule of align_price_factor). Kenneth R. French's Data Library "
            "(CRSP): published with a lag; history revised by CRSP (a return moving by more than 1e-5 counts as "
            "material, decision 164)")
        methodology["drops"] += ("; rows after French's last date are outside the regression (never filled): "
                                 f"{int(reason_after.sum())} of the series' later rows unused here")
    if AQR_ID in ids:                                  # 158(2)
        from . import aqr_tsmom
        meta_aqr = aqr_tsmom.meta() or {}
        methodology["aqr"] = (
            "AQR TSMOM: AQR Capital Management's Time Series Momentum factor, monthly (12-month lookback, 1-month holding "
            "period, 58 instruments; Moskowitz, Ooi and Pedersen 2012, updated by AQR), imported by hand from AQR's "
            f"workbook (last month {extra[AQR_ID].dropna().index[-1]}; published with a lag); a long/short excess return, "
            "so no T-bill subtracted; monthly views only, never spread onto days. "
            + (meta_aqr.get("attribution") or "Source: AQR Capital Management, LLC") + "; personal analysis, not redistributed")
        methodology["drops"] += "; fund months after AQR's last month are outside the regression"

    return {
        "slug": slug, "name": data["name"], "view": view, "model": model, "model_name": MODELS[model],
        "factors": ids, "dimson": use_dimson, "dimson_default": dimson_default, "edited": bool(edits),
        "periods_per_year": P,
        "n": n, "n_window": n0, "k": k, "dof": dof, "tcrit": tcrit, "nw_lags": lags, "dropped": dropped,
        "coefficients": coefficients, "alpha": alpha, "alpha_annual": alpha_annual, "dimson_sums": dimson_sums,
        "r2": float(ols.rsquared), "adj_r2": float(ols.rsquared_adj), "sst": sst, "ssr": ssr, "sse": sse,
        "scatter": scatter, "warnings": warnings, "methodology": methodology,
        "timing": timing, "added_variable": added_variable, "rolling": rolling, "diagnostics": diagnostics,
        "stability": stab, "influence": infl,
        "trend_correlations": correlations, "aqr_correlations": aqr_correlations, "own_note": own_note,
        "ff_rf": ff_rf_note,
        "factor_set": factor_set_line(model, ids, view, extra)          # 186(3.6): every result names its factor set
                      + (": " + ", ".join(short_name(f) for f in ids) if off else ""),   # 192(3): the subset named
        **({"off": off, "market_off": market_off} if off or market_off else {}),
        "model_note": ETF_NOT_FF if model == "etf" else None,        # 187(2): shown under the equation
        "decomposition": decomposition(y, X, ols.params, ols.resid.to_numpy(), sse, sst, P, model),
        **({"stock": stock, "industry": ind and fx.INDUSTRY_LEGS[ind][0].upper()} if stock is not None else {}),
    }


def _factor_span(fid: str, extra: dict) -> tuple[pd.Timestamp, pd.Timestamp]:
    """A factor's first and last dates: its stored file, French's daily file, an extra series, or for an ETF spread
    (186(3)) the later first and the earlier last date of its two legs."""
    if fid in extra:
        idx = extra[fid].index
        return idx[0], idx[-1]
    if fid in fx.FF_IDS:
        from . import french as _fr
        idx = _fr.load(f"{fx.FF_COLUMN[fid][0]}_daily").index
        return idx[0], idx[-1]
    if fid in fx.ETF_LEGS or fid in fx.INDUSTRY_LEGS:
        spans = [_factor_span(leg, extra) for leg in (fx.ETF_LEGS.get(fid) or fx.INDUSTRY_LEGS[fid])]
        return max(s[0] for s in spans), min(s[1] for s in spans)
    idx = fx.load_factor(fid).index
    return idx[0], idx[-1]


FACTOR_SET_NAME = {"ff3": "Fama–French 3", "carhart": "Carhart 4 (Fama–French 3 + Mom)", "ff5": "Fama–French 5",
                   "ff5mom": "Fama–French 5 + Mom", "etf": "ETF factor proxies"}
SOURCE_WORDS = {"industry": "Yahoo adjusted closes", "price": "Yahoo adjusted closes", "fred": "FRED", "trend": "MacroLab's futures store (TSMOM)",
                "aqr": "AQR Capital Management (monthly)", "etf": "Yahoo adjusted closes", "ff": "Kenneth R. French Data Library"}


def _day_text(d) -> str:
    d = pd.Timestamp(d)
    return f"{d.day} {d:%B %Y}"


def factor_set_line(model: str, ids: list[str], view: str, extra: dict) -> str:
    """186(3.6): one line naming the factor set a result used, its sources and its last day (a monthly factor's last
    month), e.g. "Factor set: Fama–French 5 + Mom (Kenneth R. French Data Library; last day 30 September 2026)".
    191(4.1): with the stock's industry leg, the line says so ("… + industry XLK − SPY, an ETF spread …")."""
    ind = [f for f in ids if f in fx.INDUSTRY_LEGS]
    if ind:
        rest = [f for f in ids if f not in fx.INDUSTRY_LEGS]
        if not rest:                                    # 192: the industry leg alone; the line still names the model's set
            rest = list(FF_PRESETS[model]) if model in FF_PRESETS else list(ETF_PRESET)
        base = factor_set_line(model, rest, view, extra)
        etf = fx.INDUSTRY_LEGS[ind[0]][0].upper()
        return (f"{base} + industry {etf} − SPY, an ETF spread (Yahoo adjusted closes; last day "
                f"{_day_text(_factor_span(ind[0], extra)[1])}; the stated exception to one factor set)")
    if model in FF_PRESETS:
        from . import french as _fr
        if view == "daily":
            last = min(_fr.load(f"{fx.FF_COLUMN[f][0]}_daily").index[-1] for f in ids)
            when = f"last day {_day_text(last)}"
        else:
            when = f"last month {_fr.last_month()}"
        return f"Factor set: {FACTOR_SET_NAME[model]} (Kenneth R. French Data Library; {when})"
    kinds, lasts, months = [], [], []
    for fid in ids:
        f = fx.FACTORS[fid]
        word = "the series' own simulated market" if fid == fx.SYNTHETIC_MARKET.id else SOURCE_WORDS.get(f.kind, f.kind)
        if word not in kinds:
            kinds.append(word)
        if f.kind == "aqr":
            months.append(str(extra[fid].dropna().index[-1]))
        else:
            lasts.append(_factor_span(fid, extra)[1])
    parts = []
    if lasts:
        parts.append(f"last day {_day_text(min(lasts))}")
    if months:
        parts.append(f"AQR's last month {min(months)}")
    name = FACTOR_SET_NAME.get(model, MODELS[model])
    return f"Factor set: {name} ({', '.join(kinds)}; {'; '.join(parts)})"


def _ct_families() -> list[str]:
    from .cta_trend import FAMILIES
    return FAMILIES


def _cta_book_note() -> str:
    """163, Part A: why 12 futures, once, in plain words."""
    return (f"Built on the {len(_ct_families())} futures in our instrument book (Portfolio Risk's), not a broad CTA universe; "
            "see AQR's TSMOM for the published 58-instrument factor.")


def _cta_fx_note() -> str:
    """159(2): the FX sleeve's limitation, one sentence shared with /factors' CTA trend card."""
    from .cta_trend import FX_NOTE
    return FX_NOTE


def trend_correlations(X: pd.DataFrame, fid: str = TREND_ID, label: str = CORR_LABEL) -> dict[str, Any]:
    """156(5) (and 158(2) for AQR): the factor's Pearson correlation with every other regressor over the regression's rows."""
    x = X[fid].to_numpy(dtype=float)
    rows = [{"term": col, "name": _column_name(col, "macro"),
             "corr": float(np.corrcoef(x, X[col].to_numpy(dtype=float))[0, 1])}
            for col in X.columns if col != fid]
    return {"label": label, "rows": rows}


# ---------------------------------------------------------------------------
# Milestone 5b: market timing, added-variable plot, rolling betas, residual diagnostics
# ---------------------------------------------------------------------------

def _model_text(model: str) -> str:
    return {
        "one": "y = α + β x + e, x = SPY excess return",
        "macro": "y = α + Σ β_j x_j + e over the chosen factors",
        "hm": "Henriksson-Merton: y = α + β x + γ max(0, x) + e, x = SPY excess return; β + γ is the up-market beta",
        "tm": "Treynor-Mazuy: y = α + β x + γ x² + e, x = SPY excess return (decimal), γ per unit of x²",
        "trend": ("Trend (12-futures TSMOM proxy): y = α + β_TSMOM TSMOM + β_M x + e, x = SPY excess return; "
                  "TSMOM is a futures excess return (no T-bill subtracted)"),
        "trend_aqr": ("Trend (AQR TSMOM, monthly): y = α + β_AQR AQR TSMOM + β_M x + e, x = SPY excess return; AQR "
                      "TSMOM is a long/short excess return (no T-bill subtracted)"),
        **{m: (f"{MODELS[m]}: y = α + Σ β_j F_j + e over {', '.join(fx.FACTORS[f].name for f in FF_PRESETS[m])}; y is the "
               "series' return minus French's one-month T-bill (RF) from the same file; the factors are long/short "
               "excess returns (no T-bill subtracted)") for m in FF_PRESETS},
        "etf": ("ETF factor proxies (daily, current): y = α + β_M x + Σ β_j F_j + e, x = SPY excess return (DTB3), F_j the "
                "long-short ETF spreads (size IWM − SPY, value IWD − IWF, momentum MTUM − SPY, quality QUAL − SPY, low "
                "volatility USMV − SPY, optionally semiconductors SMH − SPY), daily total returns with no T-bill "
                "subtracted. " + ETF_NOT_FF),
    }[model]


def _sum_se(cov: pd.DataFrame, a: str, b: str) -> float:
    return math.sqrt(float(cov.loc[a, a] + cov.loc[b, b] + 2 * cov.loc[a, b]))


def linear_combination(params: pd.Series, cov: pd.DataFrame, terms: list[str]) -> tuple[float, float]:
    """Estimate and SE of the sum of `terms`: a'b and √(a'Σa), with a the 0/1 selection vector, so every
    variance and every pairwise covariance is included."""
    a = pd.Series(0.0, index=params.index)
    a[terms] = 1.0
    est = float(a @ params)
    var = float(a.to_numpy() @ cov.loc[params.index, params.index].to_numpy() @ a.to_numpy())
    return est, math.sqrt(var)


def _combo(ols, nw, terms: list[str], dof: int) -> dict[str, Any]:
    est, se_o = linear_combination(ols.params, ols.cov_params(), terms)
    _, se_n = linear_combination(nw.params, nw.cov_params(), terms)
    ci_o, ci_n = _t_interval(est, se_o, dof), _t_interval(est, se_n, dof)
    return {"estimate": est, "se_ols": se_o, "se_nw": se_n, "t_ols": est / se_o, "t_nw": est / se_n,
            "ci_ols": list(ci_o), "ci_nw": list(ci_n), "crosses_zero_ols": _crosses_zero(ci_o),
            "crosses_zero_nw": _crosses_zero(ci_n), "terms": terms}


def _timing_block(model: str, ols, nw, X: pd.DataFrame, dof: int) -> dict[str, Any]:
    term = TIMING[model][0]
    gamma = float(ols.params[term])
    out: dict[str, Any] = {"kind": model, "gamma": gamma, "se_ols": float(ols.bse[term]), "se_nw": float(nw.bse[term])}
    if model == "hm":
        # Down- and up-market betas (Milestone 5 decision 18, A1). With the Dimson lag they are on the summed
        # basis: down = b0 + b1, up = b0 + b1 + γ̂; otherwise down = β̂, up = β̂ + γ̂. SEs from the full covariance
        # matrices (OLS and Newey-West) as a'Σa.
        linear = ["spy", "spy_lag1"] if "spy_lag1" in X.columns else ["spy"]
        out["basis"] = ("summed (same-day + 1-day lag)" if len(linear) > 1 else "same-day")
        out["down_beta"] = _combo(ols, nw, linear, dof)
        out["up_beta"] = _combo(ols, nw, linear + [term], dof)
    else:
        # Treynor-Mazuy contribution γ·x² at x = +1 s_x and +2 s_x (decimal return), with Newey-West SEs.
        s_x = float(np.std(X["spy"].to_numpy(), ddof=1))
        out["s_x"] = s_x
        out["contributions"] = []
        for mult in (1, 2):
            factor = (mult * s_x) ** 2
            est, se_n = gamma * factor, float(nw.bse[term]) * factor
            out["contributions"].append({
                "at": f"+{mult} s_x", "x": mult * s_x, "estimate": est, "se_nw": se_n,
                "ci_nw": list(_t_interval(est, se_n, dof)), "crosses_zero_nw": _crosses_zero(_t_interval(est, se_n, dof)),
            })
    out["note"] = ("A positive, significant γ̂ means the fund's returns are convex in the market's: it gains more "
                   "in big up markets, or loses less in big down markets, than a straight line implies. That can "
                   "come from timing skill, but also mechanically from option-like holdings, from trend-following "
                   "(adding exposure in the market's direction), and on daily data from stale pricing. This is an "
                   "interpretation of the coefficient, not a finding.")
    return out


def _column_name(col: str, model: str) -> str:
    if model in TIMING and col == TIMING[model][0]:
        return TIMING[model][1]
    fid = col.removesuffix("_lag1")
    return display_name(fx.FACTORS[fid]) + (" (lag 1)" if col.endswith("_lag1") else "")


def residualise(target: np.ndarray, others: np.ndarray) -> np.ndarray:
    """The residual of `target` on an intercept and the `others` columns (Frisch–Waugh–Lovell's residualiser; shared
    with Lab 3's regression plane, decision 138(1))."""
    return _resid(np.asarray(target, dtype=float), np.asarray(others, dtype=float))


def _resid(target: np.ndarray, others: np.ndarray) -> np.ndarray:
    """Residual of target regressed on an intercept and the other columns (least squares)."""
    Z = np.column_stack([np.ones(len(target))] + ([others] if others.size else []))
    coef, *_ = np.linalg.lstsq(Z, target, rcond=None)
    return target - Z @ coef


def _added_variable(y: np.ndarray, X: pd.DataFrame, ols, av: str | None, model: str,
                    used_dates: pd.DatetimeIndex | None = None) -> dict[str, Any]:
    """Added-variable (partial regression) plot for one regressor (Frisch-Waugh-Lovell), with its own partial
    sums of squares (decision 18, A4): SST_partial = Σe_y², SSE = Σ(e_y − β̂ e_x)² (the full model's SSE),
    SSR_partial = SST_partial − SSE = β̂² Σe_x², partial R² = SSR_partial / SST_partial."""
    cols = list(X.columns)
    col = av if av in cols else cols[0]
    pr = partial_regression(y, X, col)
    e_x, e_y, slope = pr["e_x"], pr["e_y"], pr["slope"]
    base = col.removesuffix("_lag1")
    if model in TIMING and col == TIMING[model][0]:
        base = "spy"
    scale = 1.0 if model in TIMING and col == TIMING[model][0] else _display_scale(fx.FACTORS[base])
    sst_partial, sse, ssr_partial = pr["sst_partial"], pr["sse"], pr["ssr_partial"]
    return {
        "column": col, "name": _column_name(col, model), "base_factor": base,
        "columns": [{"column": c, "name": _column_name(c, model)} for c in cols],
        "x": [float(v) for v in e_x], "y": [float(v) for v in e_y],
        "yhat": [float(slope * v) for v in e_x],
        "dates": [d.strftime("%Y-%m-%d") for d in used_dates] if used_dates is not None else [],
        "slope": slope, "beta_full": float(ols.params[col]), "sse": sse,
        "sst_partial": sst_partial, "ssr_partial": ssr_partial,
        "partial_r2": ssr_partial / sst_partial if sst_partial > 0 else None,
        "squares_all": len(e_y) <= SQUARES_MAX_POINTS,
        "display_scale": scale,
    }


def rolling_windows(yv: np.ndarray, Xv: np.ndarray, sel: list[int], window: int) -> dict[str, Any]:
    """The rolling fits (decision 8, Milestone 5b): every run of `window` consecutive rows, each an ordinary
    least-squares fit of yv on Xv (Xv holds the intercept column); β̂ = the sum of the coefficients in `sel`, its s.e.
    from s² (Xw′Xw)⁻¹ with s² = Σe² / (window − p). A singular or ill-conditioned window is skipped and counted
    (decision 18, A3). Shared by the rolling chart and the stability readout (decision 140(3)). `s` holds each window's
    own residual standard deviation √s² (decision 192(0)(b): a stock's rolling specific volatility)."""
    p = Xv.shape[1]
    beta, se, rows, s_win = [], [], [], []
    skipped = 0
    if len(yv) >= window and window > p + 1:
        sel = np.asarray(sel)
        for end in range(window - 1, len(yv)):
            a = end - window + 1
            Xw, yw = Xv[a:end + 1], yv[a:end + 1]
            if np.linalg.matrix_rank(Xw) < p or np.linalg.cond(Xw) > ROLLING_MAX_COND:
                skipped += 1
                continue
            XtX_inv = np.linalg.pinv(Xw.T @ Xw)
            b = np.linalg.lstsq(Xw, yw, rcond=None)[0]
            e = yw - Xw @ b
            s2 = float(e @ e) / (window - p)
            cov = s2 * XtX_inv
            beta.append(float(b[sel].sum()))
            se.append(math.sqrt(float(cov[np.ix_(sel, sel)].sum())))
            rows.append((a, end))
            s_win.append(math.sqrt(s2))
    return {"beta": beta, "se": se, "rows": rows, "skipped": skipped, "s": s_win}


# Decision 140(3): the stability readout beside β̂ in every one-factor model.
STABILITY_FLAG_TEXT = ("Unstable slope: the {w}-row β̂ changes sign across this sample and varies more than sampling "
                       "noise explains. The full-sample β̂ averages these periods; inspect the rolling chart. A "
                       "description, not a test for a structural break.")
FEW_WINDOWS_TEXT = "Too few independent windows ({j}) to judge stability."
SENSITIVITY_LABEL = "sensitivity, not a corrected estimate"
SAME_DAY_NOTE = "on the same-day one-factor fit on the same rows; the Dimson lag left out, as in the scatter"
FLAG_MIN_SHARE, FLAG_MIN_SPREAD, FLAG_MIN_J = 0.20, 2.0, 8


def stability_window(freq: str) -> int:
    """Section 6's rolling rule: 63 rows daily, 26 weekly (decision 141(1)), 24 monthly."""
    return ROLLING_WINDOW.get(freq, ROLLING_WINDOW["daily"])


def stability(y, x, window: int | None = None, freq: str = "daily") -> dict[str, Any]:
    """Decision 140(3), line 1 and the flag: rolling `window`-row one-factor β̂ (plain OLS with an intercept; s.e.
    √(s² / Σ(x − x̄)²), s² = Σe² / (window − 2)), through the rolling chart's own loop. W windows, J = ⌊N / window⌋
    non-overlapping windows; spread = s.d. of the W slopes ÷ the median s.e. The flag needs all of: min(share below 0,
    share above 0) ≥ 20%, spread ≥ 2, J ≥ 8; with J < 8 the few-windows text instead."""
    window = window or stability_window(freq)
    yv = np.asarray(y, dtype=float)
    xv = np.asarray(x, dtype=float)
    n = len(yv)
    w = rolling_windows(yv, np.column_stack([np.ones(n), xv]), [1], window)
    b, s = np.asarray(w["beta"]), np.asarray(w["se"])
    W, J = len(b), n // window
    out = {"window": window, "n": n, "W": W, "J": J, "skipped": w["skipped"], "flag": False, "flag_text": "",
           "few_windows_text": FEW_WINDOWS_TEXT.format(j=J) if J < FLAG_MIN_J else ""}
    if W == 0:
        out.update({"min": None, "max": None, "median": None, "share_below": None, "share_above": None,
                    "spread": None})
        return out
    below, above = float(np.mean(b < 0)), float(np.mean(b > 0))
    spread = float(np.std(b, ddof=1) / np.median(s)) if W > 1 and np.median(s) > 0 else None
    flag = (J >= FLAG_MIN_J and min(below, above) >= FLAG_MIN_SHARE and spread is not None
            and spread >= FLAG_MIN_SPREAD)
    out.update({"min": float(b.min()), "max": float(b.max()), "median": float(np.median(b)),
                "share_below": below, "share_above": above, "spread": spread, "flag": bool(flag),
                "flag_text": STABILITY_FLAG_TEXT.format(w=window) if flag else ""})
    return out


INFLUENCE_T_NOTE = "the t without those rows is Newey–West on the remaining rows, treated as consecutive"   # 141(5)


def influence(y, x, dates=None, dimson: bool = False) -> dict[str, Any]:
    """Decision 140(3), line 2 (sensitivity, display only): Cook's D of the one-factor fit (statsmodels
    OLSInfluence), the row with the largest D, the 4/N reference, the rows above it, and β̂ with its Newey–West t on
    the rows that remain. Never replaces β̂ and feeds no other number."""
    yv = np.asarray(y, dtype=float)
    xv = np.asarray(x, dtype=float)
    n = len(yv)
    res = sm.OLS(yv, sm.add_constant(xv)).fit()
    d = np.asarray(OLSInfluence(res).cooks_distance[0], dtype=float)
    k = int(np.nanargmax(d))
    ref = 4.0 / n
    keep = ~(d > ref)
    out = {"n": n, "argmax": k, "date": None if dates is None else pd.Timestamp(dates[k]).strftime("%Y-%m-%d"),
           "cooks_d": float(d[k]), "threshold": ref, "n_above": int((~keep).sum()), "label": SENSITIVITY_LABEL,
           "beta_without": None, "t_without": None,
           # 141(2): the basis is named when the model holds a Dimson lag (the same-day one-factor fit); 141(5): the t
           "basis": SAME_DAY_NOTE if dimson else "", "t_note": INFLUENCE_T_NOTE}
    if keep.sum() > 3:
        f = ols_nw(yv[keep], pd.DataFrame({"x": xv[keep]}))
        out.update({"beta_without": float(f["params"]["x"]), "t_without": float(f["t_nw"]["x"])})
    return out


def _rolling(y: np.ndarray, X: pd.DataFrame, target: str, dimson: bool, window: int,
             used_dates: pd.DatetimeIndex, model: str) -> dict[str, Any]:
    """Rolling β̂ over windows of `window` usable rows (decision 8); with Dimson, b0 + b1.

    Each window is an ordinary least-squares fit with an intercept; band = ±1.96 × the ordinary SE (Newey-West
    is not used: 24 to 63 rows are too few for a stable HAC estimate). Dated at the window's last row.
    """
    cols = list(X.columns)
    idx = [cols.index(target)] + ([cols.index(f"{target}_lag1")] if dimson and f"{target}_lag1" in cols else [])
    Xv = np.column_stack([np.ones(len(y)), X.to_numpy()])
    yv = np.asarray(y, dtype=float)
    out_dates, spans = [], []
    w = rolling_windows(yv, Xv, [i + 1 for i in idx], window)        # +1 for the intercept column
    beta, se, skipped = w["beta"], w["se"], w["skipped"]
    s_win = w["s"]
    for a, end in w["rows"]:
        out_dates.append(used_dates[end].strftime("%Y-%m-%d"))
        spans.append((used_dates[end] - used_dates[a]).days)
    # A window's usual calendar length is the median span of all windows (weekends and holidays included);
    # a window spanning more than 1.5 times that has a hole in it (dropped rows or missing history).
    usual = float(np.median(spans)) if spans else 0.0
    gaps = [bool(s > 1.5 * usual) for s in spans]
    # Full-sample β̂ of the same rolling model (the dashed reference line).
    full_b = np.linalg.lstsq(Xv, yv, rcond=None)[0]
    full_sample = float(full_b[[i + 1 for i in idx]].sum())
    target_name = display_name(fx.FACTORS[target]) if target in fx.FACTORS else target
    label = (f"{'summed beta (b0 + b1)' if len(idx) > 1 else 'beta'} of {target_name}"
             + {"macro": " (macro model)", "trend": " (trend model)", "trend_aqr": " (AQR trend model)",
                **{m: f" ({MODELS[m]})" for m in FF_PRESETS}, "etf": f" ({MODELS['etf']})"}.get(model, " (one-factor model)"))
    p = Xv.shape[1]                                     # 186(4.3): parameters of the rolling fit, the intercept included
    per = window / p
    n_win = len(beta)
    return {
        "window": window, "target": target, "label": label, "summed": len(idx) > 1,
        "display_scale": _display_scale(fx.FACTORS[target]),
        "dates": out_dates, "beta": beta, "se": se, "band": [[b - 1.96 * s, b + 1.96 * s] for b, s in zip(beta, se)],
        "gap_windows": int(sum(gaps)), "gap_flags": gaps, "usual_span_days": usual, "full_sample": full_sample,
        "skipped_windows": skipped, "params": p, "rows_per_param": per,
        "_resid_sd": s_win,                             # 192(0)(b): each window's own residual s.d. (popped by run())
        # 186(4.3): a fit below ROLL_MIN_PER_PARAM rows per parameter at the default window is shown with a caution
        "caution": (f"Only {per:.1f} rows per parameter in each {window}-row window ({p} parameters, the intercept "
                    f"included; fewer than {ROLL_MIN_PER_PARAM}): these rolling betas are noisy."
                    if per < ROLL_MIN_PER_PARAM else ""),
        "method": (f"windows of {window} usable rows (after the drop rules), one point per window dated at its last "
                   f"row; each an ordinary least-squares fit of the "
                   + {"macro": "macro model", "trend": "trend model", "trend_aqr": "AQR trend model",
                      **{m: MODELS[m] for m in FF_PRESETS}, "etf": MODELS["etf"]}.get(model, "one-factor model")
                   + (" with the Dimson lag (summed b0 + b1 plotted)" if len(idx) > 1 else "")
                   + "; band = ±1.96 × the ordinary standard error (approximate 95%; Newey-West is not used because "
                     f"{window} rows are too few for a stable estimate); windows spanning more than 1.5 × their usual "
                     "calendar length are flagged (usual length = the median calendar span of all windows); "
                     f"{per:.1f} rows per parameter ({p} parameters, the intercept included); windows of {window} rows "
                     f"stepped one row overlap by {window - 1}, so the line is far smoother than independent estimates: "
                     f"{n_win} windows carry about {n_win / window:.1f} non-overlapping windows of evidence"
                     + (". " + ETF_NOT_FF if model == "etf" else "")),
    }


def _diagnostics(resid: np.ndarray, P: int) -> dict[str, Any]:
    """Residual checks (decision 10): Ljung-Box at lag 5 (3 for quarterly) and Jarque-Bera."""
    q = 3 if P == 4 else 5
    lb = acorr_ljungbox(resid, lags=[q], model_df=0, return_df=True)
    jb_stat, jb_p, _jb_skew, _jb_kurt = jarque_bera(resid)
    return {
        "ljung_box": {"lag": q, "stat": float(lb["lb_stat"].iloc[0]), "p_value": float(lb["lb_pvalue"].iloc[0])},
        "autocorrelations": [float(v) for v in stats.autocorrelations(resid, 5)],
        "jarque_bera": {"stat": float(jb_stat), "p_value": float(jb_p)},
        "skewness": stats.skewness(resid), "excess_kurtosis": stats.excess_kurtosis(resid),
        "notes": {
            "ljung_box": ("A small p-value means the residuals are serially correlated, so the ordinary standard "
                          "errors are understated; that is why Newey-West standard errors are shown beside them."),
            "jarque_bera": ("A small p-value means the residuals are not normal, so the t-based intervals are "
                            "approximate, more so in small monthly samples."),
        },
        "method": (f"Ljung-Box Q at lag {q} on the residuals (statsmodels acorr_ljungbox, model_df = 0); residual "
                   "autocorrelations at lags 1 to 5; Jarque-Bera on the residuals (it uses its own, unadjusted "
                   "skewness and kurtosis); the skewness and excess kurtosis shown are the bias-adjusted G1 and G2 "
                   "of Section 5"),
    }


# ---------------------------------------------------------------------------
# Decision 191(4.2)-(4.4): a single stock's variance split, largest stock-specific days and adjusted beta
# ---------------------------------------------------------------------------

ADJ_BETA_LABEL = "the Bloomberg and Merrill Lynch convention, following Blume (1975)"
SPLIT_NOTE = ("Each factor's share is β̂ₖ · Cov(fₖ, ŷ) / Var(y) (Euler), its Dimson lag folded into it; the stock-specific "
              "part is SSE / SST. For in-sample ordinary least squares with an intercept and one denominator the shares "
              "sum to 100% exactly; a factor correlated with the others can have a negative share, shown as negative.")
LARGEST_DAYS = 10
ROLL_SPECIFIC_BASIS = ("each rolling window's own fit (the rolling chart's): its residual standard deviation "
                       "√(Σe² / (rows − parameters)) × √P, so a drifting beta is not counted as stock-specific risk")


def variance_split(y: np.ndarray, X: pd.DataFrame, params: pd.Series, model: str) -> dict[str, Any]:
    """191(4.2): share_k = β̂_k · Cov(f_k, ŷ) / Var(y) per regressor (a Dimson lag folded into its factor), and the
    stock-specific part SSE / SST; one denominator (ddof 1 throughout), so the shares sum to 1 exactly."""
    y = np.asarray(y, dtype=float)
    yhat = np.asarray(X.to_numpy(dtype=float) @ params[list(X.columns)].to_numpy(dtype=float) + params["const"])
    var_y = float(np.var(y, ddof=1))
    rows: dict[str, dict] = {}
    for col in X.columns:
        x = X[col].to_numpy(dtype=float)
        part = float(params[col]) * float(np.cov(x, yhat, ddof=1)[0, 1]) / var_y
        key = col if (model in TIMING and col == TIMING[model][0]) else col.removesuffix("_lag1")
        name = TIMING[model][1] if (model in TIMING and col == TIMING[model][0]) else display_name(fx.FACTORS[key])
        r = rows.setdefault(key, {"factor": key, "name": name, "share": 0.0})
        r["share"] += part
    resid = y - yhat
    specific = float(np.sum(resid ** 2) / np.sum((y - y.mean()) ** 2))
    factor_total = float(sum(r["share"] for r in rows.values()))
    return {"rows": list(rows.values()), "specific": specific, "factor_total": factor_total,
            "total": factor_total + specific, "note": SPLIT_NOTE}


def stock_block(y, X, ols, model: str, use_dimson: bool, dimson_sums: list, P: int, dof: int,
                used_dates: pd.DatetimeIndex, roll_window: int, roll_sd: dict | None = None) -> dict[str, Any]:
    """191(4.2)-(4.4) for a single stock: the variance split, the annualised and rolling stock-specific volatility,
    the 10 largest absolute residuals, and (one-factor model only) the adjusted beta 0.67 β̂ + 0.33.
    192(0)(b): the rolling line is each rolling window's own fit residual standard deviation × √P (the rolling chart's
    fits, `roll_sd`), not the full-period residuals' rolling s.d., so beta drift does not read as specific risk."""
    resid = np.asarray(ols.resid, dtype=float)
    s_e = math.sqrt(float(np.sum(resid ** 2)) / dof)
    roll_sd = roll_sd or {"dates": [], "s": []}
    order = np.argsort(-np.abs(resid))[:LARGEST_DAYS]
    days = [{"date": used_dates[i].strftime("%Y-%m-%d"), "residual": float(resid[i]),
             "in_sd": float(resid[i] / s_e)} for i in order]
    adj = None
    if model == "one":                                  # 191(4.4): the one-factor market beta only
        beta = (next(d["estimate"] for d in dimson_sums if d["factor"] == "spy") if use_dimson
                else float(ols.params["spy"]))
        adj = {"beta": beta, "adjusted": 0.67 * beta + 0.33, "label": ADJ_BETA_LABEL,
               "basis": "summed beta b0 + b1 (Dimson)" if use_dimson else "the one-factor market beta"}
    return {"split": variance_split(y, X, ols.params, model), "specific_vol_annual": s_e * math.sqrt(P),
            "specific_vol_note": f"s_e × √{P}, s_e = √(SSE / (n − k − 1))",
            "rolling_specific": {"window": roll_window, "dates": list(roll_sd["dates"]),
                                 "vol": [float(v) * math.sqrt(P) for v in roll_sd["s"]],
                                 "basis": ROLL_SPECIFIC_BASIS},
            "largest_days": days, "s_e": s_e, "adjusted_beta": adj}
