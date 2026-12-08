"""Decisions 198(4)-(5): the model-based fallback for a book with a short-history holding, the asynchrony note, and the
historical-episode stress.

    model_exposure(...)    each holding's exposure on the active risk model (a holding whose history starts inside the
                           page window is fitted on its own history to the window's end), the book's per-factor column
                           (USD per +1% or +1 bp), the variance split (factor + specific, residuals uncorrelated)
    model_based(...)       σ and the parametric VaR and expected shortfall on that σ, labelled model-based
    asynchrony(keys, freq) the note when the holdings close at different times (daily only; never switches by itself)
    replay(...)            factor replay P&L_t = Σ_k b_k f_k,t and direct replay Σ_i n_i r_i,t over an episode: the
                           total, the worst day and the largest peak-to-trough fall of the cumulative sum

Scenario, not a forecast; today's book held through a past episode.
"""

from __future__ import annotations

import datetime as dt
import math

import numpy as np
import pandas as pd

from . import factor_set as fs
from . import risk

EPISODES = (
    {"key": "2008", "name": "September–November 2008", "from": "2008-09-01", "to": "2008-11-28"},
    {"key": "2011", "name": "August 2011", "from": "2011-08-01", "to": "2011-08-31"},
    {"key": "2018", "name": "Q4 2018", "from": "2018-10-01", "to": "2018-12-24"},
    {"key": "2020", "name": "February–March 2020", "from": "2020-02-19", "to": "2020-03-23"},
    {"key": "2022", "name": "2022", "from": "2022-01-03", "to": "2022-10-12"},
)
LABEL = "scenario, not a forecast; today's book held through a past episode"
MODEL_BASED = ("model-based, from the {model} risk model; historical figures need every holding's history over the "
               "window: {holdings}")
ASYNC_NOTE = ("These holdings close at different times, so daily co-movement between them is understated and daily "
              "risk with it; the weekly view reduces this.")
DIRECT_COVER = ("Direct replay needs every holding's returns over the episode: covered {x} of {y} holdings, {z}% of "
                "gross.")
FACTOR_MISSING = "Factor replay needs every factor over the episode: {name} starts {date}."
NO_BOOK = "No book: enter positions to replay an episode."
STOCK_CLOSE = "16:00 New York"


class EpisodeError(ValueError):
    """A request the episode stress cannot answer (HTTP 400)."""


# ---------------------------------------------------------------------------
# Close times (198(4)(3))
# ---------------------------------------------------------------------------

def close_time(key: str) -> str:
    """A holding's close, in words: a futures settlement (futures_import.SETTLEMENT_NY), else 16:00 in its zone."""
    from . import futures_import as fi
    if key in fi.SETTLEMENT_NY:
        return f"{fi.SETTLEMENT_NY[key]:%H:%M} New York"
    tz = risk.close_tz(key)
    return STOCK_CLOSE if tz == "America/New_York" else f"16:00 {tz}"


def asynchrony(keys, freq: str) -> dict | None:
    """The note (and the closes behind it) when the holdings close at different times on a daily view; None otherwise."""
    if freq != "daily":
        return None
    closes = {k: close_time(k) for k in keys}
    if len(set(closes.values())) < 2:
        return None
    return {"note": ASYNC_NOTE, "closes": closes, "switch": "weekly"}


# ---------------------------------------------------------------------------
# The book's exposure on the active model, short-history holdings fitted on their own history
# ---------------------------------------------------------------------------

def _window_end(p) -> dt.date | None:
    return p.data.index.max().date() if len(p.data) else None


def model_exposure(notionals: dict[str, float], window=risk.DEFAULT_WINDOW, freq: str = "daily",
                   exclude_cl: bool = True, ranges=None, use=None) -> dict:
    from . import exposure as ex
    from . import stress as st
    p = fs.panel(window, freq, exclude_cl, ranges, use=use)
    keys = p.keys
    if not keys:
        raise EpisodeError("No factor of this model is available for this window.")
    w = risk.as_window(window)
    start = p.start
    end = _window_end(p)
    eff, own_window = {}, {}
    for k in notionals:
        s = risk.load_series(k)
        first = s.dropna().index.min().date() if s is not None and len(s.dropna()) else None
        wk = window
        if first is not None and start is not None and first > start:
            wk = risk.Window(days=None, start=first, end=end or w.end)      # its own history, to the window's end
            own_window[k] = first.isoformat()
        try:
            eff[k] = ex.effective(k, wk, freq, exclude_cl, ranges, use=use)
        except ex.ExposureError as exc:
            raise EpisodeError(str(exc)) from None
    cov = p.data[keys].cov(ddof=1).to_numpy()
    bvar = np.zeros(len(keys))
    col = np.zeros(len(keys))
    resid = 0.0
    for k, n in notionals.items():
        e = eff[k]
        bvar += np.array([n * e["betas"].get(f, 0.0) / 100 for f in keys])
        col += np.array([n * st.column_beta(e, f) / 100 for f in keys])
        resid += (n * e["resid_sd"] / 100) ** 2
    fvar = float(bvar @ cov @ bvar)
    total = fvar + resid
    return {"keys": list(keys), "col": {f: float(col[i]) for i, f in enumerate(keys)},
            "bvar": {f: float(bvar[i]) for i, f in enumerate(keys)}, "factor_var": fvar, "specific_var": resid,
            "total_var": total, "own_window": own_window, "panel": p}


def model_based(notionals: dict[str, float], window, freq: str, exclude_cl: bool, ranges, use, short: list[dict],
                denominator: float | None = None) -> dict:
    """198(4)(2): σ from the chosen model's variance split, and the parametric VaR and ES on that σ."""
    m = model_exposure(notionals, window, freq, exclude_cl, ranges, use)
    sigma = math.sqrt(m["total_var"]) if m["total_var"] > 0 else 0.0
    ann = math.sqrt(risk.PERIODS[freq])
    pct = (lambda x: x / denominator if denominator else None)
    rows = []
    horizon = "1-day" if freq == "daily" else "1-week"
    for a in risk.ALPHAS:
        v = risk.parametric(sigma, a)
        rows.append({"method": "parametric (model-based)", "alpha": a, "horizon": horizon, "var_usd": v["var"],
                     "es_usd": v["es"], "var": pct(v["var"]), "es": pct(v["es"])})
        if freq == "daily":
            s = math.sqrt(10)
            rows.append({**rows[-1], "horizon": "10-day", "var_usd": v["var"] * s, "es_usd": v["es"] * s,
                         "var": pct(v["var"] * s), "es": pct(v["es"] * s), "label": risk.SQRT10_LABEL})
    holdings = ", ".join(f"{s['key']} starts {s['first_date']}" for s in short)
    return {"label": MODEL_BASED.format(model=fs.active().name, holdings=holdings),
            "sigma_period_usd": sigma, "sigma_annual_usd": sigma * ann, "sigma_annual": pct(sigma * ann),
            "factor_share": m["factor_var"] / m["total_var"] if m["total_var"] else None,
            "specific_share": m["specific_var"] / m["total_var"] if m["total_var"] else None,
            "var_rows": rows, "own_window": m["own_window"], "annualisation": f"× √{risk.PERIODS[freq]} ({freq})"}


# ---------------------------------------------------------------------------
# Historical episodes (198(5))
# ---------------------------------------------------------------------------

def path_figures(pnl: pd.Series) -> dict:
    """The total, the worst day and the largest peak-to-trough fall of the cumulative sum (from 0)."""
    c = np.concatenate([[0.0], np.cumsum(pnl.to_numpy(float))])
    peak = np.maximum.accumulate(c)
    dd = c - peak
    i = int(np.argmin(dd))
    j = int(np.argmax(c[: i + 1])) if i > 0 else 0
    worst = int(np.argmin(pnl.to_numpy(float))) if len(pnl) else None
    dates = [d.date().isoformat() for d in pnl.index]
    return {"total_usd": float(c[-1]), "worst_day_usd": float(pnl.iloc[worst]) if worst is not None else None,
            "worst_day": dates[worst] if worst is not None else None,
            "max_fall_usd": float(dd[i]), "fall_from": (dates[j - 1] if j > 0 else (dates[0] if dates else None)),
            "fall_to": dates[i - 1] if i > 0 else None, "days": len(pnl)}


def episode_list(custom: tuple[str, str] | None = None) -> list[dict]:
    out = [dict(e) for e in EPISODES]
    if custom:
        a, b = custom
        da, db = dt.date.fromisoformat(a), dt.date.fromisoformat(b)
        if db <= da:
            raise EpisodeError("The custom episode's end must come after its start.")
        out.append({"key": "custom", "name": f"Custom {a} to {b}", "from": a, "to": b})
    return out


def factor_replay(col: dict[str, float], ep: dict, exclude_cl: bool, ranges, use) -> dict:
    a, b = dt.date.fromisoformat(ep["from"]), dt.date.fromisoformat(ep["to"])
    w = risk.Window(days=None, start=a, end=b)
    keys = list(col)
    try:
        p = fs.panel(w, "daily", exclude_cl, ranges, use=fs.normalise_use(",".join(keys), "all"))
    except ValueError as exc:
        return {"computed": False, "message": str(exc)}
    miss = [u for u in p.unavailable if u["factor"] in keys]
    if miss:
        u = miss[0]
        return {"computed": False, "message": FACTOR_MISSING.format(name=u["name"], date=u["first_date"])}
    d = p.data[[k for k in keys if k in p.data]]
    if d.empty:
        return {"computed": False, "message": "No factor data over this episode."}
    pnl = sum(d[k] * col[k] for k in d.columns)
    return {"computed": True, **path_figures(pnl), "first": f"{d.index[0]:%Y-%m-%d}", "last": f"{d.index[-1]:%Y-%m-%d}"}


def direct_replay(notionals: dict[str, float], ep: dict, exclude_cl: bool, ranges) -> dict:
    a, b = pd.Timestamp(ep["from"]), pd.Timestamp(ep["to"])
    raw = {k: risk.load_series(k) for k in notionals}
    raw = {k: s for k, s in raw.items() if s is not None}
    series, _ = risk.apply_exclusions(raw, exclude_cl, ranges or [])
    covered = [k for k, s in series.items()
               if len(s.dropna()) and s.dropna().index.min() <= a and s.dropna().index.max() >= b]
    gross = sum(abs(v) for v in notionals.values())
    if len(covered) < len(notionals):
        g = sum(abs(notionals[k]) for k in covered)
        return {"computed": False, "covered": len(covered), "holdings": len(notionals),
                "message": DIRECT_COVER.format(x=len(covered), y=len(notionals),
                                               z=f"{100 * g / gross:.0f}" if gross else "0")}
    df = pd.DataFrame({k: series[k] for k in notionals}).sort_index()
    df = df[(df.index >= a) & (df.index <= b)].dropna(how="any")
    if df.empty:
        return {"computed": False, "message": "No common trading days over this episode."}
    pnl = sum(df[k] * notionals[k] for k in df.columns)
    return {"computed": True, **path_figures(pnl), "first": f"{df.index[0]:%Y-%m-%d}", "last": f"{df.index[-1]:%Y-%m-%d}"}


def replay(notionals: dict[str, float], window=risk.DEFAULT_WINDOW, exclude_cl: bool = True, ranges=None, use=None,
           custom: tuple[str, str] | None = None) -> dict:
    if not notionals:
        return {"label": LABEL, "episodes": [], "message": NO_BOOK}
    m = model_exposure(notionals, window, "daily", exclude_cl, ranges, use)
    out = []
    for ep in episode_list(custom):
        # 202(1): the joint mapping (bvar: β = 1 on an exact instrument's own factor, 0 elsewhere), not the single-shock
        # column, which would count an instrument that is a factor's series twice when every factor moves at once
        out.append({**ep, "factor": factor_replay(m["bvar"], ep, exclude_cl, ranges, use),
                    "direct": direct_replay(notionals, ep, exclude_cl, ranges)})
    return {"label": LABEL, "model": {"key": fs.active().key, "name": fs.active().name},
            "exposure_usd": m["bvar"], "own_window": m["own_window"], "episodes": out, "message": ""}
