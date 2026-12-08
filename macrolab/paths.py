"""Lab 5, the path simulator (decision 205; AI Systems register 13.69(3), 13.78).

From a stored series (any daily or monthly series the Portfolio Construction Lab takes, saved portfolios included) or
a stated distribution, simulate many account paths and measure where the account ends, how deep its drawdowns run and
how often it ends below its start or passes a drawdown or ruin level.

- A stored series' excess returns are resampled by the stationary block bootstrap (Politis and Romano, 1994): each
  period either starts a new block at a uniform random row (probability 1/b) or takes the next row of the history,
  wrapping round its end, so block lengths are geometric with mean b.
- A stated distribution draws excess returns with per-period mean μ/P and volatility σ/√P, Normal or Student-t with ν
  degrees of freedom (the t draws scaled by √((ν − 2)/ν)).
- The account's return each period is rf + L × xₜ, with rf today's T-bill (a setting) and L the leverage. A return at or
  below −100% stops the path at 0 (ruined).

Nothing is stored: a simulation is recomputed from its settings. Memory is O(paths): each step updates every path's
wealth, peak, drawdown and level flags; the fan chart keeps the percentiles at up to `FAN_POINTS` periods.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from . import stats

PERIODS = {"daily": 252, "monthly": 12}
DEFAULT_BLOCK = {"daily": 21, "monthly": 3}
DEFAULTS = {"paths": 10_000, "years": 1.0, "start": 100.0, "seed": 1, "leverage": 1.0, "dd_level": 0.20,
            "ruin_level": 0.50, "nu": 5.0, "tails": "normal"}
MAX_PATHS = 100_000
MAX_YEARS = 30
MAX_LEVERAGE = 10.0
MAX_DRAWS = 200_000_000
FAN_POINTS = 400
FAN_PCTS = (5, 25, 50, 75, 95)
HIST_BINS = 40
RF_NOTE = "Excess returns are resampled and today's T-bill rate added back, so past interest-rate regimes are not replayed."
LONGER = "The paths are longer than the history they are drawn from: they reuse it."
FEW_ROWS = "Few rows to resample: the paths can only show what these {n} rows held."
TOO_MANY = "Too many draws ({n:,}): reduce the paths or the horizon."
RUINED = "{k} of {n} paths reached a period return at or below −100%: stopped at 0 and counted as ruined."
PCT_NOTE = "Percentiles by linear interpolation between the two nearest ranked paths."


class PathsError(ValueError):
    """A request the simulator cannot answer, with what is wrong and how to fix it (HTTP 400)."""


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------

def default_rf_annual() -> float:
    """The latest stored DTB3 as a bond-equivalent annual yield (decimal), build spec Section 5; 0 when not stored."""
    from . import factors as fx
    try:
        d = fx.load_factor("dtb3", fx.FACTORS_DIR)["discount_pct"].dropna()
    except (FileNotFoundError, KeyError, OSError):
        return 0.0
    return float(stats.dtb3_to_bond_equivalent(float(d.iloc[-1]))) if len(d) else 0.0


def history(key: str) -> dict:
    """A stored series' returns, its excess returns (minus the per-period DTB3 on its own dates, unless already an
    excess return), frequency and name, through the Portfolio Construction Lab's loader."""
    from . import factors as fx
    from . import portfolio as pf
    try:
        r, freq, excess, name = pf.load_input(key)
    except pf.PortfolioError as exc:
        raise PathsError(str(exc)) from None
    r = r.dropna().astype(float)
    if freq == "monthly":
        r = r.copy()
        r.index = r.index.to_period("M").to_timestamp(how="end").normalize()
    if len(r) < 2:
        raise PathsError(f"{key}: fewer than two stored returns; choose a series with a history.")
    rf = np.zeros(len(r)) if excess else np.asarray(fx.risk_free_for(list(r.index), freq), float)
    return {"key": key, "name": name, "frequency": freq, "excess_input": bool(excess), "returns": r,
            "excess": r.to_numpy() - rf}


# ---------------------------------------------------------------------------
# Draws
# ---------------------------------------------------------------------------

def stationary_indices(rng: np.random.Generator, n: int, T: int, b: float, paths: int) -> np.ndarray:
    """(paths, T) row indices of the stationary block bootstrap over a history of n rows: each step a new block starts
    at a uniform row with probability 1/b, else the next row (wrapping). The simulator draws the same way, step by
    step (`_index_step`)."""
    out = np.empty((paths, T), dtype=np.int64)
    idx = None
    for t in range(T):
        idx = _index_step(rng, n, b, idx, paths)
        out[:, t] = idx
    return out


def _index_step(rng, n, b, idx, paths):
    new = rng.integers(0, n, paths)
    if idx is None:
        return new
    restart = rng.random(paths) < 1.0 / b
    return np.where(restart, new, (idx + 1) % n)


def stated_draw(rng: np.random.Generator, mu: float, sigma: float, P: int, tails: str, nu: float, size) -> np.ndarray:
    """Per-period excess returns with mean μ/P and volatility σ/√P; Student-t draws scaled by √((ν − 2)/ν)."""
    if tails == "t":
        z = rng.standard_t(nu, size) * math.sqrt((nu - 2.0) / nu)
    else:
        z = rng.standard_normal(size)
    return mu / P + sigma / math.sqrt(P) * z


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def _f(q: dict, k: str, default, cast=float):
    v = q.get(k)
    if v is None or v == "":
        return default
    try:
        return cast(v)
    except (TypeError, ValueError):
        raise PathsError(f"{k}: a number, please (got {v!r}).") from None


def settings(q: dict) -> dict:
    """Every setting with its default; refusals say what is wrong and how to fix it."""
    src = q.get("source") or ("series" if q.get("key") else "stated")
    if src not in ("series", "stated"):
        raise PathsError("source must be 'series' (a stored series or saved portfolio) or 'stated' (a distribution).")
    s = {"source": src, "paths": _f(q, "paths", DEFAULTS["paths"], int), "years": _f(q, "years", DEFAULTS["years"]),
         "start": _f(q, "start", DEFAULTS["start"]), "seed": _f(q, "seed", DEFAULTS["seed"], int),
         "leverage": _f(q, "leverage", DEFAULTS["leverage"]), "dd_level": _f(q, "dd", DEFAULTS["dd_level"] * 100) / 100,
         "ruin_level": _f(q, "ruin", DEFAULTS["ruin_level"] * 100) / 100}
    rf_pct = q.get("rf")
    s["rf_annual"] = default_rf_annual() if rf_pct in (None, "") else _f(q, "rf", 0.0) / 100
    s["rf_default"] = rf_pct in (None, "")
    if not 1 <= s["paths"] <= MAX_PATHS:
        raise PathsError(f"Paths: between 1 and {MAX_PATHS:,}.")
    if not 0 < s["years"] <= MAX_YEARS:
        raise PathsError(f"Horizon: more than 0 and at most {MAX_YEARS} years.")
    if not 0 < s["leverage"] <= MAX_LEVERAGE:
        raise PathsError(f"Leverage: more than 0 and at most {MAX_LEVERAGE:g}.")
    if s["start"] <= 0:
        raise PathsError("Starting account: more than 0.")
    if not 0 < s["dd_level"] < 1:
        raise PathsError("Drawdown level X: between 0% and 100%.")
    if not 0 < s["ruin_level"] < 1:
        raise PathsError("Ruin level Y: between 0% and 100% of the start.")
    if s["rf_annual"] <= -1:
        raise PathsError("The T-bill rate must be above −100%.")
    if src == "series":
        if not q.get("key"):
            raise PathsError("Choose a series or saved portfolio from the list.")
        s["key"] = q["key"]
    else:
        s["frequency"] = q.get("freq") or "daily"
        if s["frequency"] not in PERIODS:
            raise PathsError("Frequency: daily or monthly.")
        s["mu"] = _f(q, "mu", 5.0) / 100
        s["sigma"] = _f(q, "sigma", 10.0) / 100
        s["tails"] = q.get("tails") or DEFAULTS["tails"]
        if s["tails"] not in ("normal", "t"):
            raise PathsError("Tails: normal or t (Student-t).")
        s["nu"] = _f(q, "nu", DEFAULTS["nu"])
        if s["tails"] == "t" and not s["nu"] > 2:
            raise PathsError("Degrees of freedom ν must be above 2 (the t distribution has no finite variance at 2 or "
                             "below).")
        if s["sigma"] < 0:
            raise PathsError("Volatility σ: zero or more.")
    s["block"] = q.get("block")
    return s


# ---------------------------------------------------------------------------
# The simulation
# ---------------------------------------------------------------------------

def _hist_block(values: np.ndarray, bins: int = HIST_BINS) -> dict:
    v = np.asarray(values, float)
    lo, hi = float(np.min(v)), float(np.max(v))
    if hi <= lo:
        hi = lo + 1e-9
    counts, edges = np.histogram(v, bins=bins, range=(lo, hi))
    return {"counts": counts.tolist(), "edges": edges.tolist(), "median": float(np.percentile(v, 50)),
            "p5": float(np.percentile(v, 5)), "p95": float(np.percentile(v, 95))}


def _prob(flags: np.ndarray) -> dict:
    n = len(flags)
    p = float(np.mean(flags))
    return {"p": p, "se": math.sqrt(p * (1 - p) / n), "count": int(np.sum(flags))}


def measures(wealth_paths: np.ndarray, start: float, years: float, dd_level: float, ruin_level: float) -> dict:
    """The measures on fixed paths (paths × periods, wealth after each period, the start not included): used by the
    simulator's streaming loop in the same form, and by the tests on hand-made paths."""
    W = np.asarray(wealth_paths, float)
    full = np.concatenate([np.full((W.shape[0], 1), start), W], axis=1)
    peak = np.maximum.accumulate(full, axis=1)
    dd = full / peak - 1.0
    term = W[:, -1]
    return {"terminal": term, "cagr": (np.maximum(term, 0) / start) ** (1 / years) - 1,
            "maxdd": dd.min(axis=1), "below_start": term < start, "dd_past": dd.min(axis=1) < -dd_level,
            "below_ruin": full.min(axis=1) < ruin_level * start}


def summarise(m: dict, start: float) -> dict:
    return {"terminal": _hist_block(m["terminal"]), "maxdd": _hist_block(m["maxdd"]),
            "medians": {"cagr": float(np.percentile(m["cagr"], 50)), "terminal": float(np.percentile(m["terminal"], 50)),
                        "maxdd": float(np.percentile(m["maxdd"], 50))},
            "probabilities": {"below_start": _prob(m["below_start"]), "dd_past": _prob(m["dd_past"]),
                              "below_ruin": _prob(m["below_ruin"])}}


def simulate(q: dict) -> dict:
    """Run a simulation from its settings (the address's query); nothing is written."""
    s = settings(q)
    warnings = []
    if s["source"] == "series":
        h = history(s["key"])
        freq, x_hist = h["frequency"], h["excess"]
        n_rows = len(x_hist)
    else:
        h, freq, x_hist, n_rows = None, s["frequency"], None, None
    P = PERIODS[freq]
    T = max(1, int(round(s["years"] * P)))
    N = s["paths"]
    draws = N * T
    if draws > MAX_DRAWS:
        raise PathsError(TOO_MANY.format(n=draws))
    b = float(s["block"]) if s["block"] not in (None, "") else float(DEFAULT_BLOCK[freq])
    if s["source"] == "series":
        if not b >= 1:
            raise PathsError("Block length b: 1 or more (rows).")
        if T > n_rows:
            warnings.append(LONGER)
        if n_rows < 3 * P:
            warnings.append(FEW_ROWS.format(n=n_rows))
    rf = stats.annual_to_per_period(s["rf_annual"], P)
    L = s["leverage"]
    start = s["start"]
    rng = np.random.default_rng(s["seed"])

    W = np.full(N, start)
    peak = W.copy()
    maxdd = np.zeros(N)
    low = W.copy()
    alive = np.ones(N, bool)
    ruined = np.zeros(N, bool)
    fan_t = sorted(set(np.linspace(0, T, min(T, FAN_POINTS) + 1).round().astype(int).tolist()))
    fan = {p: [] for p in FAN_PCTS}
    for p in FAN_PCTS:
        fan[p].append(start)
    samples = [[start] for _ in range(min(3, N))]
    idx = None
    for t in range(1, T + 1):
        if s["source"] == "series":
            idx = _index_step(rng, n_rows, b, idx, N)
            x = x_hist[idx]
        else:
            x = stated_draw(rng, s["mu"], s["sigma"], P, s["tails"], s["nu"], N)
        r = rf + L * x
        hit = alive & (r <= -1.0)
        W = np.where(alive, W * (1.0 + r), 0.0)
        W[hit] = 0.0
        ruined |= hit
        alive &= ~hit
        peak = np.maximum(peak, W)
        maxdd = np.minimum(maxdd, W / peak - 1.0)
        low = np.minimum(low, W)
        for i, sp in enumerate(samples):
            sp.append(float(W[i]))
        if t in fan_t:
            for p, v in zip(FAN_PCTS, np.percentile(W, FAN_PCTS)):
                fan[p].append(float(v))
    years = T / P
    m = {"terminal": W, "cagr": (np.maximum(W, 0) / start) ** (1 / years) - 1, "maxdd": maxdd,
         "below_start": W < start, "dd_past": maxdd < -s["dd_level"], "below_ruin": low < s["ruin_level"] * start}
    if ruined.any():
        warnings.append(RUINED.format(k=int(ruined.sum()), n=N))
    out = {"settings": {**{k: v for k, v in s.items() if k != "block"}, "block": b if s["source"] == "series" else None,
                        "frequency": freq, "periods": T, "periods_per_year": P, "rf_period": rf},
           "fan": {"t": [0] + [t for t in fan_t if t > 0], "years": [t / P for t in [0] + [t for t in fan_t if t > 0]],
                   "pcts": {str(p): v for p, v in fan.items()}},
           "samples": _thin(samples, fan_t), **summarise(m, start), "ruined": int(ruined.sum()),
           "warnings": warnings, "notes": [RF_NOTE, PCT_NOTE], "draws": draws}
    if h is not None:
        out["source"] = {"key": h["key"], "name": h["name"], "frequency": freq, "rows": n_rows,
                         "first": f"{h['returns'].index[0]:%Y-%m-%d}", "last": f"{h['returns'].index[-1]:%Y-%m-%d}",
                         "excess_input": h["excess_input"], "history": historical(h, P)}
    else:
        out["source"] = {"stated": True, "mu": s["mu"], "sigma": s["sigma"], "tails": s["tails"], "nu": s["nu"]}
    return out


def _thin(samples, fan_t):
    keep = [0] + [t for t in fan_t if t > 0]
    return [[sp[t] for t in keep] for sp in samples]


def historical(h: dict, P: int) -> dict:
    """The series' own figures (its total returns, leverage 1, as they happened), beside the simulation's medians."""
    r = h["returns"].to_numpy(float)
    dd = stats.drawdowns(r)
    years = len(r) / P
    return {"cagr": stats.cagr(r, P), "terminal_per_100_over_history": float(100 * np.prod(1 + r)),
            "maxdd": dd.max_drawdown, "years": years, "volatility": stats.annualized_volatility(r, P)}
