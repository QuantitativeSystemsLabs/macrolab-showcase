"""Decision 183 (brief l3-rolling): rolling factor betas on /factors.

An instrument's (or the hypothetical book's) factor betas fitted window after window through its history. Each window's
fit is exactly the Regression model (exposures) section's (`exposure.regress`) on that window: the page's factor set and
its rules (availability, the instrument's own factor left out, the rank gate, Dimson lags where the close is not New
York's), OLS with Newey–West standard errors (`regression.ols_nw`: Bartlett kernel, the lag rule of decision 4,
statsmodels' small-sample correction n / (n − k)), and the 95% interval of decision 133(3): β̂ ± t(0.975, n − k) × s.e.

Efficient but identical: the panel is built once for each run of windows that share the same available factors (a
factor's availability depends only on the window's start, decision 132(4)), by `factor_set.panel` itself over that run's
span; each window's rows are a slice of it, which equals the panel built for that window alone (tested at three window
ends against `exposure.regress`). Each window is then fitted in NumPy.

Windows:
- daily: `w` trading days of the futures' union calendar (63 or 126), ending at each calendar date t, stepped one day;
  the rows are the panel's dates in [the window's first date, t] (as `risk.Window(days=w, end=t)` defines them);
- weekly: 26 consecutive rows of the weekly panel (decisions 141-142, 149), stepped one week.
No row after t is used. A window where a chosen factor is not yet available, where the instrument's history starts later,
or whose design fails the rank gate is absent with its reason: never bridged, never fitted on fewer factors.
"""
from __future__ import annotations

import datetime as dt
import math
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import t as tdist

from . import exposure as ex
from . import factor_set as fs
from . import regression
from . import return_panel as rp
from . import risk

DAILY_WINDOWS = (63, 126)
DEFAULT_DAILY = 126
WEEKLY_ROWS = 26
OVERLAP_NOTE = ("windows of {w} rows stepped one row overlap by {o}, so the lines are far smoother than independent "
                "estimates; {n} windows carry about {k} non-overlapping windows of evidence")
INTERVAL_NOTE = ("95% interval: β̂ ± t(0.975, n − k) × the Newey–West standard error, as the Regression model (exposures) "
                 "table's significance convention (decision 133(3))")


class RollingError(ValueError):
    pass


# ---------------------------------------------------------------------------------------------------------------------
# The fit: NumPy OLS with statsmodels' HAC covariance (as regression.ols_nw)
# ---------------------------------------------------------------------------------------------------------------------

def nw_fit(y: np.ndarray, X: np.ndarray) -> dict:
    """OLS with a constant (first column of the returned params) and Newey–West standard errors: Bartlett weights
    1 − j / (L + 1), L = floor(4 (n / 100)^(2/9)), the sandwich times n / (n − k)."""
    n = len(y)
    Xc = np.column_stack([np.ones(n), X])
    k = Xc.shape[1]
    xtx_inv = np.linalg.inv(Xc.T @ Xc)
    beta = xtx_inv @ Xc.T @ y
    e = y - Xc @ beta
    u = Xc * e[:, None]
    L = regression.newey_west_lags(n)
    S = u.T @ u
    for j in range(1, L + 1):
        g = u[j:].T @ u[:-j]
        S += (1 - j / (L + 1)) * (g + g.T)
    cov = xtx_inv @ S @ xtx_inv * (n / (n - k))
    return {"params": beta, "cov": cov, "se": np.sqrt(np.clip(np.diag(cov), 0, None)), "n": n, "dof": n - k}


# ---------------------------------------------------------------------------------------------------------------------
# Windows
# ---------------------------------------------------------------------------------------------------------------------

def _calendar(exclude_cl: bool, ranges, base) -> pd.DatetimeIndex:
    """The futures' union calendar the daily windows count on (as factor_set.panel builds it); under another risk
    model (198(1)) the union of its factors' dates, as its panel builds it."""
    if not fs.active().is_macro:
        return pd.DatetimeIndex(sorted(set().union(*[set(s.dropna().index) for s in fs.active().series().values()])))
    price_keys = {f["key"]: f["series"] for f in fs.FACTORS if f["kind"] == "price"}
    raw = {k: risk.load_series(s, base) for k, s in price_keys.items()}
    cleaned, _ = risk.apply_exclusions({price_keys[k]: v for k, v in raw.items()}, exclude_cl, list(ranges or []))
    return pd.DatetimeIndex(sorted(set().union(*[set(cleaned[s].dropna().index) for s in price_keys.values()])))


def _firsts(levels, base: Path | None = None) -> dict[str, dt.date]:
    if not fs.active().is_macro:                         # 198(1): another model's factors, from their own series
        return {k: s.dropna().index.min().date() for k, s in fs.active().series().items()}
    price_keys = {f["key"]: f["series"] for f in fs.FACTORS if f["kind"] == "price"}
    first = {k: risk.load_series(s, base).dropna().index.min().date() for k, s in price_keys.items()}
    lv = levels if levels is not None else fs.rate_levels()
    first.update({k: lv[k].dropna().index.min().date() for k in ("real_yield", "breakeven", "slope")})
    return first


def _regime(start: dt.date, first: dict, chosen: tuple, y_first: dt.date) -> tuple:
    """What decides a window's panel: the factors available at its start (all seven, for shared rows) and whether the
    instrument's history covers it."""
    return (tuple(k for k in fs.KEYS if first[k] <= start), y_first <= start)


def _absent_reason(start: dt.date, first: dict, chosen: tuple, key: str, y_first: dt.date) -> str | None:
    if y_first > start:
        return f"{key}: history starts {y_first.isoformat()}"
    late = [k for k in chosen if first[k] > start]
    if late:
        return "; ".join(fs.UNAVAILABLE.format(name=fs.BY_KEY[k]["name"], date=first[k].isoformat()) for k in late)
    return None


# ---------------------------------------------------------------------------------------------------------------------
# One instrument
# ---------------------------------------------------------------------------------------------------------------------

def instrument(key: str, freq: str = "daily", window: int = DEFAULT_DAILY, use=None, exclude_cl: bool = True,
               ranges=None, base: Path | None = None, inst_base: Path | None = None, levels=None) -> dict:
    if freq not in ("daily", "weekly"):
        raise RollingError("frequency must be daily or weekly")
    w = WEEKLY_ROWS if freq == "weekly" else int(window)
    if freq == "daily" and w not in DAILY_WINDOWS:
        raise RollingError(f"daily window must be one of {', '.join(map(str, DAILY_WINDOWS))} trading days")
    chosen_model = fs.normalise_use(use)
    chosen = tuple(chosen_model)
    lv = levels if levels is not None else (fs.rate_levels() if fs.active().is_macro else None)
    y_raw, desc = ex.load_target(key, base, inst_base)
    first = _firsts(lv, base)
    y_first = y_raw.dropna().index.min().date()
    own = ex.SELF_EXCLUSION.get(key)
    out_factor = own if own in chosen else None
    keys = [k for k in chosen if k != out_factor]
    keys = ex.restricted_keys(key, keys)[0]                  # 198(1)(4): Market + sector
    if not keys:
        raise RollingError(ex.NO_REGRESSOR.format(key=key, factor=fs.BY_KEY[out_factor]["name"]) if out_factor
                           else f"{key}: no factor chosen")
    dimson = desc["close_tz"] != ex.NY_TZ
    cal = _calendar(exclude_cl, ranges, base)
    dates, rows, absent = [], [], []
    if freq == "daily":
        # each window end t: the w-th last calendar date up to t is its start (risk.window_bounds)
        groups: dict[tuple, list[int]] = {}
        for i in range(w - 1, len(cal)):
            start = cal[i - w + 1].date()
            if y_first > start:                  # before the instrument's own history: not a window of it
                continue
            reason = _absent_reason(start, first, keys, key, y_first)
            if reason:
                absent.append({"date": cal[i].date().isoformat(), "reason": reason})
                continue
            groups.setdefault(_regime(start, first, chosen, y_first), []).append(i)
        for _, idx in sorted(groups.items(), key=lambda g: g[1][0]):
            span = risk.Window(days=None, start=cal[idx[0] - w + 1].date(), end=cal[idx[-1]].date())
            p = fs.panel(span, freq, exclude_cl, ranges, extra={"__y": y_raw}, base=base, levels=lv, use=chosen_model)
            df = p.data
            for i in idx:
                lo, hi = cal[i - w + 1], cal[i]
                sub = df[(df.index >= lo) & (df.index <= hi)]
                _fit_window(sub, keys, dimson, cal[i].date(), dates, rows, absent)
    else:
        groups_w: dict[tuple, list] = {}
        # the weekly panel over the instrument's span, once per availability regime: windows are 26 consecutive rows
        span0 = max(y_first, min(first[k] for k in keys))
        probe = fs.panel(risk.Window(days=None, start=span0, end=None), freq, exclude_cl, ranges,
                         extra={"__y": y_raw}, base=base, levels=lv, use=chosen_model)
        fridays = list(probe.data.index)
        for j in range(w - 1, len(fridays)):
            start = rp.week_start_day(fridays[j - w + 1].date())
            if y_first > start:                  # before the instrument's own history: not a window of it
                continue
            reason = _absent_reason(start, first, keys, key, y_first)
            if reason:
                absent.append({"date": fridays[j].date().isoformat(), "reason": reason})
                continue
            groups_w.setdefault(_regime(start, first, chosen, y_first), []).append(j)
        for _, js in sorted(groups_w.items(), key=lambda g: g[1][0]):
            start = rp.week_start_day(fridays[js[0] - w + 1].date())
            p = fs.panel(risk.Window(days=None, start=start, end=None), freq, exclude_cl, ranges,
                         extra={"__y": y_raw}, base=base, levels=lv, use=chosen_model)
            df = p.data
            idx = list(df.index)
            for j in js:
                fri = fridays[j]
                if fri not in df.index:
                    absent.append({"date": fri.date().isoformat(), "reason": "week not complete in this panel"})
                    continue
                e = idx.index(fri)
                if e - w + 1 < 0:
                    continue
                sub = df.iloc[e - w + 1:e + 1]
                _fit_window(sub, keys, dimson, fri.date(), dates, rows, absent)
    names = ex.NAMES
    out_betas = {}
    for k in keys:
        out_betas[k] = {"name": names[k], "unit": ex.UNIT[fs.BY_KEY[k]["kind"]],
                        "beta": [r["beta"][k] for r in rows], "lo": [r["lo"][k] for r in rows],
                        "hi": [r["hi"][k] for r in rows], "se": [r["se"][k] for r in rows]}
    n = len(dates)
    return {"key": key, "target": desc, "freq": freq, "window": w, "dates": [d.isoformat() for d in dates],
            "window_start": [r["start"] for r in rows], "n_rows": [r["n"] for r in rows], "betas": out_betas,
            "n": n, "absent": runs(sorted(absent, key=lambda a: a["date"])), "factors": keys, "excluded_factor": out_factor, "dimson": dimson,
            "overlap_note": OVERLAP_NOTE.format(w=w, o=w - 1, n=n, k=round(n / w, 1) if n else 0),
            "interval_note": INTERVAL_NOTE, "settings": {"factors": list(chosen), "rows": chosen_model.rows}}


def runs(absent: list[dict]) -> list[dict]:
    """Consecutive absent windows with one reason as one entry: {date (the first window's end), to, reason, count}."""
    out = []
    for a in absent:
        if out and out[-1]["reason"] == a["reason"]:
            out[-1]["to"] = a["date"]
            out[-1]["count"] += 1
        else:
            out.append({"date": a["date"], "to": a["date"], "reason": a["reason"], "count": 1})
    return out


def _fit_window(sub: pd.DataFrame, keys: list[str], dimson: bool, end: dt.date, dates: list, rows: list,
                absent: list) -> None:
    X = sub[keys].copy()
    if dimson:
        for k in keys:
            X[f"{k}_lag1"] = sub[k].shift(1)
        X = X.iloc[1:]
    y = sub["__y"].loc[X.index].to_numpy(float)
    try:
        ex.rank_gate(X, ex.NAMES)
    except Exception as exc:                                     # noqa: BLE001 - the rank gate's own sentence
        absent.append({"date": end.isoformat(), "reason": str(exc)})
        return
    f = nw_fit(y, X.to_numpy(float))
    cols = list(X.columns)
    crit = float(tdist.ppf(1 - ex.SIG_LEVEL / 2, f["dof"]))
    beta, se, lo, hi = {}, {}, {}, {}
    for k in keys:
        a = cols.index(k) + 1
        if dimson:                                               # the summed beta and its s.e. (as the table's)
            b = cols.index(f"{k}_lag1") + 1
            est = float(f["params"][a] + f["params"][b])
            s = math.sqrt(max(0.0, f["cov"][a, a] + f["cov"][b, b] + 2 * f["cov"][a, b]))
        else:
            est, s = float(f["params"][a]), float(f["se"][a])
        beta[k], se[k], lo[k], hi[k] = est, s, est - crit * s, est + crit * s
    dates.append(end)
    rows.append({"beta": beta, "se": se, "lo": lo, "hi": hi, "n": f["n"], "start": X.index[0].date().isoformat()})


# ---------------------------------------------------------------------------------------------------------------------
# The hypothetical book
# ---------------------------------------------------------------------------------------------------------------------

BOOK_NOTE = ("The book's line for each factor is Book exposure's column: Σ notional × the holding's beta (1 on its own "
             "factor for a holding that is that factor's series, decision 120(1); its regression on the other chosen "
             "factors otherwise) / 100, in USD per +1% (or +1 bp) move, with the hypothetical book's fixed notionals. No "
             "interval: the holdings' estimates are not independent.")


def book(notionals: dict[str, float], freq: str = "daily", window: int = DEFAULT_DAILY, use=None,
         exclude_cl: bool = True, ranges=None, base: Path | None = None, inst_base: Path | None = None,
         levels=None) -> dict:
    if not notionals:
        raise RollingError(risk.NO_BOOK)
    chosen = fs.normalise_use(use)
    lv = levels if levels is not None else (fs.rate_levels() if fs.active().is_macro else None)
    per = {}
    for k in notionals:
        own = fs.FACTOR_SERIES.get(k)
        if own and own in chosen and len(chosen) == 1:
            per[k] = None                                        # its own column only (no regression)
        else:
            per[k] = instrument(k, freq, window, chosen, exclude_cl, ranges, base, inst_base, lv)
    sets = [set(r["dates"]) for r in per.values() if r is not None]
    common = sorted(set.intersection(*sets)) if sets else []
    factors = [k for k in fs.KEYS if k in chosen]
    out = {f: [] for f in factors}
    pos = {k: {d: i for i, d in enumerate(r["dates"])} for k, r in per.items() if r}
    for d in common:
        col = {f: 0.0 for f in factors}
        for k, n in notionals.items():
            own = fs.FACTOR_SERIES.get(k)
            r = per[k]
            idx = pos[k][d] if r else None
            for f in factors:
                if own and own in chosen and f == own:
                    b = 1.0
                else:
                    b = r["betas"][f]["beta"][idx] if r and f in r["betas"] else 0.0
                col[f] += n * b / 100
        for f in factors:
            out[f].append(col[f])
    absent = sorted({(a["date"], a["to"], f"{k}: {a['reason']}", a["count"]) for k, r in per.items() if r for a in r["absent"]})
    w = WEEKLY_ROWS if freq == "weekly" else int(window)
    n = len(common)
    return {"book": True, "freq": freq, "window": w, "dates": common, "notionals_usd": notionals,
            "betas": {f: {"name": fs.BY_KEY[f]["name"], "unit": ex.B_UNIT[fs.BY_KEY[f]["kind"]], "beta": out[f],
                          "lo": None, "hi": None} for f in factors},
            "n": n, "absent": [{"date": d, "to": t, "reason": r, "count": c} for d, t, r, c in absent], "note": BOOK_NOTE,
            "overlap_note": OVERLAP_NOTE.format(w=w, o=w - 1, n=n, k=round(n / w, 1) if n else 0),
            "settings": {"factors": list(chosen), "rows": chosen.rows}}
