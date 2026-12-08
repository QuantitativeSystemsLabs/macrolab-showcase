"""Decision 203: the Portfolio Construction Lab's engine (/research/portfolio).

    inputs()                  every series a portfolio can hold: usable.series() at daily or monthly frequency, plus the
                              return-series factors (the TSMOM factor; the Fama–French factors, long-short excess returns)
    panel(keys)               the inputs' returns on their common dates (daily, or monthly when any input is monthly:
                              daily inputs compounded to month-ends on their own days); a date missing in any input is
                              dropped, never filled, and counted; the per-period risk-free rate (DTB3, Section 5)
    simulate(...)             fixed, equal or inverse-volatility weights, rebalanced monthly, quarterly, annually or
                              never, drifting between rebalances; costs c × turnover; the return convention
                              R_t = Σ_funded w_i r_i + Σ_excess w_j r_j + (1 − Σ_funded w_i) rf_t
    summary(...)              Section 5's statistics on a result
    dsr(...), psr(...)        the deflated Sharpe ratio (Bailey and López de Prado, 2014) and the probabilistic Sharpe
                              ratio against a benchmark
    studies, trials, reveals  data/portfolio/studies/<id>.json (local, git-ignored, under MACROLAB_DATA_DIR)
    saved portfolios          data/portfolio/saved/pf-<id>.json, a series every Lab can use
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import re
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm

from . import series as sr
from . import stats

PREFIX = "pf-"
MAX_INPUTS = 30          # the limit until decision 210(2); now limits.get("portfolio_inputs"), default 1,000
RULES = {"fixed": "Fixed weights", "equal": "Equal weight", "invvol": "Inverse volatility",
         "tsmom": "Time-series momentum"}
# 207(2): the time-series momentum rule's defaults by frequency (rows), and its texts. 208(2): the monthly centre of mass
# is 3 months, the published 60 trading days; the monthly warm-up stays 12 (at least 13 returns).
TSMOM_DEFAULTS = {"daily": {"tsmom_k": 252, "tsmom_com": 60, "tsmom_warmup": 63},
                  "monthly": {"tsmom_k": 12, "tsmom_com": 3, "tsmom_warmup": 12}}
TSMOM_MONTHLY_LINE = ("Monthly defaults: centre of mass 3 months (the published 60 trading days); warm-up 12 months, "
                      "longer than the published 63 days so the estimate rests on at least 13 returns.")
TSMOM_VOL = 0.40
TSMOM_LIMITS = {"tsmom_k": (2, 1000), "tsmom_com": (1, 1000), "tsmom_warmup": (2, 1000)}
TSMOM_START = ("Time-series momentum needs {n} rows before the first allocation (its signal and volatility windows): "
               "start on or after {date}.")
TSMOM_FUNDING = ("A negative weight on a funded input is a short: its proceeds earn the T-bill through the cash term "
                 "(1 − Σ funded w) rf.")
TSMOM_MEANINGS = {"tsmom_k": "signal lookback: the sign of each input's excess return over these trailing rows",
                  "tsmom_vol": "volatility target per input (% a year): a position is scaled to it",
                  "tsmom_com": "centre of mass of the exponentially weighted volatility (rows)",
                  "tsmom_warmup": "rows of excess returns before the volatility estimate is used",
                  "tsmom_cap": "optional cap on each position's absolute weight (empty: no cap, as published)"}
REBALANCES = {"monthly": "Monthly", "quarterly": "Quarterly", "annually": "Annually", "never": "Never (buy and hold)"}
PERIODS = {"daily": 252, "monthly": 12}
DEFAULT_LOOKBACK_ROWS = {"daily": 63, "monthly": 12}
DEFAULT_COST_BP = 5.0
DEFAULT_GROSS = 1.0
DEFAULT_STUDY = "Untitled study"
EULER_GAMMA = 0.5772156649
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
CONVENTION = ("R_t = Σ funded w_i r_i,t + Σ excess w_j r_j,t + (1 − Σ funded w_i) rf_t: futures and series marked excess "
              "return (the long-short factors included) need no cash; unspent cash earns the 3-month T-bill (DTB3, build "
              "spec Section 5) and a funded weight sum above 1 borrows at it. No margin model.")
DSR_SENTENCE = "The probability that this Sharpe ratio is above what the best of {n} configurations would reach by chance."
PSR_SENTENCE = ("One configuration tried: this is the probabilistic Sharpe ratio against zero; the deflated ratio needs at "
                "least two.")
REVEAL_WARNING = "Each further look at the holdout makes it less independent of your choices."
DXY_NOTE = ("DXY is taken as an excess return: its spot change stands in for a dollar-futures overlay, which needs no "
            "cash; the carry (the interest differential a future would earn or pay) is ignored (decision 204(3)).")
INVVOL_START = "Inverse volatility needs {L} rows before the first allocation: start on or after {date}."
LOOKBACK_ONLY = "holdout not revealed: lookback only"
CUT_NOTE = "cut to the lookback (decision 204)"

# The return-series factors (203(1)(1)): key -> (file, column, name, excess)
FACTOR_INPUTS = {
    "ff-mkt-rf": ("ff3_daily", "mkt_rf", "Fama–French market minus risk-free (Mkt-RF)"),
    "ff-smb": ("ff3_daily", "smb", "Fama–French size (SMB)"),
    "ff-hml": ("ff3_daily", "hml", "Fama–French value (HML)"),
    "ff-rmw": ("ff5_daily", "rmw", "Fama–French profitability (RMW)"),
    "ff-cma": ("ff5_daily", "cma", "Fama–French investment (CMA)"),
    "ff-mom": ("ffmom_daily", "mom", "Fama–French momentum (Mom)"),
}
TSMOM_KEY = "tsmom"


class PortfolioError(ValueError):
    """A request the Lab cannot answer, with what is wrong and how to fix it (HTTP 400)."""


# ---------------------------------------------------------------------------
# The stores
# ---------------------------------------------------------------------------

def store_dir() -> Path:
    """The store: MACROLAB_PORTFOLIO_DIR when set (a browser test's own folder), else data/portfolio under
    MACROLAB_DATA_DIR; read at call time."""
    import os
    if os.environ.get("MACROLAB_PORTFOLIO_DIR"):
        return Path(os.environ["MACROLAB_PORTFOLIO_DIR"])
    return Path(sr.DATA_DIR) / "portfolio"


def studies_dir() -> Path:
    return store_dir() / "studies"


def saved_dir() -> Path:
    return store_dir() / "saved"


def _write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def suggest_id(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", str(name or "").lower()).strip("-")
    return s[:40].rstrip("-") or "portfolio"


# ---------------------------------------------------------------------------
# Inputs (203(1))
# ---------------------------------------------------------------------------

def _factor_entries() -> list[dict]:
    from . import cta_trend
    from . import factors as fx
    from . import french
    out = []
    for key, (file, col, name) in FACTOR_INPUTS.items():
        d = french.load(file, fx.FACTORS_DIR)
        if d is None or col not in d:
            continue
        s = d[col].dropna()
        out.append({"key": key, "name": name, "type": "factor", "frequency": "daily", "first": f"{s.index[0]:%Y-%m-%d}",
                    "last": f"{s.index[-1]:%Y-%m-%d}", "source": "factor", "labs": ["portfolio"]})
    h = cta_trend.headline()
    if h is not None:
        out.append({"key": TSMOM_KEY, "name": "Trend factor (12-futures TSMOM)", "type": "factor", "frequency": "daily",
                    "first": f"{h.index[0]:%Y-%m-%d}", "last": f"{h.index[-1]:%Y-%m-%d}", "source": "factor",
                    "labs": ["portfolio"]})
    return out


def inputs() -> list[dict]:
    """Every series a portfolio can hold (daily or monthly), grouped by source."""
    from . import usable
    out = [u for u in usable.series() if u["frequency"] in ("daily", "monthly") and u["source"] != "synthetic"]
    return out + _factor_entries()


def load_input(key: str) -> tuple[pd.Series, str, bool, str]:
    """(returns, frequency, excess, name) of one input: decimal returns indexed by date."""
    from . import futures_calendar as fc
    from . import risk
    if key in fc.ROOTS or key == "DXY":
        s = risk.load_series(key)
        if s is None:
            raise PortfolioError(f"{key}: not stored on this machine (import the futures exports)")
        return s.dropna(), "daily", True, key                 # 204(3): DXY an excess return, as the futures
    if key in FACTOR_INPUTS:
        from . import factors as fx
        from . import french
        file, col, name = FACTOR_INPUTS[key]
        d = french.load(file, fx.FACTORS_DIR)
        if d is None:
            raise PortfolioError(f"{name}: French's files are not downloaded on this machine (run update --source ff)")
        return d[col].dropna().astype(float), "daily", True, name
    if key == TSMOM_KEY:
        from . import cta_trend
        h = cta_trend.headline()
        if h is None:
            raise PortfolioError("The TSMOM factor is not built on this machine: run import-futures --rebuild-tsmom")
        return h.astype(float), "daily", True, "Trend factor (12-futures TSMOM)"
    if not sr.exists(key) and not key.startswith(PREFIX):
        raise PortfolioError(f"{key}: no such series. Choose one from the list (or import it on the Import data page).")
    s = sr.load(key)
    if s["frequency"] not in ("daily", "monthly"):
        raise PortfolioError(f"{key}: a {s['frequency']} series; portfolios take daily or monthly series")
    r = pd.Series([x["r"] for x in s["returns"]], index=pd.to_datetime([x["date"] for x in s["returns"]]), dtype=float)
    excess = False
    if key.startswith(sr.IMPORT_PREFIX):
        from . import imports
        excess = imports.load_record(key).get("type") == "futures"
    return r.dropna(), s["frequency"], excess, s["name"]


def panel(keys: list[str], as_of: dt.date | None = None) -> dict:
    """The inputs on their common dates, with the frequency, the excess mask, the risk-free rate and the dropped count."""
    from . import factors as fx
    if not keys:
        raise PortfolioError("Choose at least one input.")
    from . import limits
    if len(keys) > limits.get("portfolio_inputs"):
        raise PortfolioError(limits.message("portfolio_inputs", len(keys)))
    if len(set(keys)) != len(keys):
        raise PortfolioError("An input is listed twice: keep it once.")
    loaded = {k: load_input(k) for k in keys}
    freq = "monthly" if any(v[1] == "monthly" for v in loaded.values()) else "daily"
    as_of = as_of or dt.date.today()
    cols = {}
    for k, (r, f, _, _) in loaded.items():
        if freq == "monthly":
            if f == "daily":
                m = fx.monthly_from_daily(r, as_of)
                r = m.loc[m["complete"], "r"]
            r = r.copy()
            r.index = r.index.to_period("M").to_timestamp(how="end").normalize()
        cols[k] = r
    df = pd.DataFrame(cols).sort_index()
    union = len(df)
    firsts = {k: (f"{c.dropna().index[0]:%Y-%m-%d}" if c.notna().any() else None) for k, c in df.items()}
    df = df.dropna(how="any")
    if len(df) < 2:
        y = youngest(firsts, {k: v[3] for k, v in loaded.items()})
        raise PortfolioError("The inputs have fewer than two dates in common: choose inputs whose histories overlap"
                             + (f" ({y[0]['sentence']})." if y else "."))
    rf = np.asarray(fx.risk_free_for(list(df.index), freq), float)
    return {"keys": list(keys), "names": {k: v[3] for k, v in loaded.items()}, "frequency": freq,
            "excess": {k: v[2] for k, v in loaded.items()}, "returns": df, "rf": rf, "dropped": int(union - len(df)),
            "first": f"{df.index[0]:%Y-%m-%d}", "last": f"{df.index[-1]:%Y-%m-%d}", "firsts": firsts}


def youngest(firsts: dict, names: dict) -> list[dict]:
    """210(3): the inputs that set the first common date (the latest first date), each with its sentence, e.g. "the
    youngest input, NVDA, starts 1999-01-22"."""
    known = {k: d for k, d in firsts.items() if d}
    if not known:
        return []
    last = max(known.values())
    out = []
    for k, d in known.items():
        if d == last:
            out.append({"key": k, "name": names.get(k, k), "first": d,
                        "sentence": f"the youngest input, {names.get(k, k)}, starts {d}"})
    return out


# 210(3): with many inputs the correlation table is summarised, and the weights, contributions and chart show the 25
# largest by |weight| (the page's "Show all" draws every input).
CORR_FULL = 30
TOP_SHOWN = 25
WEIGHT_ROWS_MAX = 400       # above 30 inputs, the weights are sent on at most this many dates (evenly sampled)


def correlation_view(corr: pd.DataFrame) -> dict:
    """The full table up to CORR_FULL inputs; above that the average pairwise correlation, its distribution and the 10
    most and least correlated pairs."""
    keys = list(corr.columns)
    if len(keys) <= CORR_FULL:
        return {"keys": keys, "values": corr.to_numpy().round(12).tolist()}
    a = corr.to_numpy()
    iu = np.triu_indices(len(keys), 1)
    v = a[iu]
    ok = np.isfinite(v)
    pairs = sorted(((float(a[i, j]), keys[i], keys[j]) for i, j in zip(*iu) if np.isfinite(a[i, j])), key=lambda x: x[0])
    q = (np.quantile(v[ok], [0.05, 0.25, 0.5, 0.75, 0.95]).round(12).tolist() if ok.any() else [None] * 5)
    hist, edges = np.histogram(v[ok], bins=20, range=(-1.0, 1.0)) if ok.any() else (np.zeros(20, int), np.linspace(-1, 1, 21))
    return {"keys": keys, "values": None, "summary": {
        "inputs": len(keys), "pairs": int(ok.sum()), "mean": float(np.mean(v[ok])) if ok.any() else None,
        "quantiles": {"p5": q[0], "p25": q[1], "median": q[2], "p75": q[3], "p95": q[4]},
        "histogram": {"edges": edges.round(12).tolist(), "counts": hist.tolist()},
        "most": [{"a": x[1], "b": x[2], "rho": round(x[0], 12)} for x in pairs[::-1][:10]],
        "least": [{"a": x[1], "b": x[2], "rho": round(x[0], 12)} for x in pairs[:10]]}}


def scale_views(out: dict, p: dict) -> dict:
    """210(3): the youngest input always; above CORR_FULL inputs the weights are sampled (with their own dates) and
    the order of inputs by average |weight| is given for the 25-largest views."""
    out["youngest"] = youngest(p.get("firsts") or {}, p["names"])
    K = len(p["keys"])
    w = np.asarray(out.get("weights") or [], float)
    if w.size:
        order = np.argsort(-np.abs(w).mean(axis=0), kind="stable")
        out["weight_order"] = [p["keys"][i] for i in order]
    if K > CORR_FULL and len(out.get("weights") or []) > WEIGHT_ROWS_MAX:
        n = len(out["weights"])
        idx = np.unique(np.linspace(0, n - 1, WEIGHT_ROWS_MAX).round().astype(int))
        out["weights"] = [out["weights"][i] for i in idx]
        out["weight_dates"] = [out["dates"][i] for i in idx]
        out["weights_sampled"] = (f"{len(idx)} of {n} dates shown on the weights chart (evenly spaced; "
                                  f"{K} inputs)")
    return out


# ---------------------------------------------------------------------------
# Weights, rebalancing, costs (203(2))
# ---------------------------------------------------------------------------

def _period_key(ts: pd.Timestamp, rebalance: str):
    if rebalance == "monthly":
        return (ts.year, ts.month)
    if rebalance == "quarterly":
        return (ts.year, (ts.month - 1) // 3)
    if rebalance == "annually":
        return ts.year
    return None


def rebalance_rows(dates: pd.DatetimeIndex, rebalance: str) -> set[int]:
    """The rows on which a rebalance happens: the last common date of each period (none for "never")."""
    if rebalance == "never":
        return set()
    keys = [_period_key(d, rebalance) for d in dates]
    return {i for i in range(len(dates) - 1) if keys[i] != keys[i + 1]}


def tsmom_inputs(X: np.ndarray, cfg: dict, P: int) -> dict:
    """207(2): per input and row t, the EWMA volatility of its excess returns through row t (annualised,
    `cta_trend.ewma_sigma`'s recursion, δ = c/(c + 1), NaN during the warm-up) and its cumulative excess return over the
    k rows ending at row t; the rule decided on row j reads row j − 1 (rows strictly before j)."""
    from . import cta_trend
    k, c, m = int(cfg["tsmom_k"]), int(cfg["tsmom_com"]), int(cfg["tsmom_warmup"])
    n, K = X.shape
    sig = np.full((n, K), np.nan)
    cum = np.full((n, K), np.nan)
    for i in range(K):
        sig[:, i] = cta_trend.ewma_sigma(X[:, i], c / (c + 1.0), P, m)[0]
        s = pd.Series(1.0 + X[:, i])
        cum[:, i] = (s.rolling(k, min_periods=k).apply(np.prod, raw=True) - 1.0).to_numpy()
    return {"sig": sig, "cum": cum}


def _tsmom_weights(cfg: dict, X: np.ndarray, j: int, keys: list[str], P: int, pre: dict | None):
    K = len(keys)
    gross = float(cfg.get("gross", DEFAULT_GROSS))
    vol = float(cfg.get("tsmom_vol", TSMOM_VOL))
    cap = cfg.get("tsmom_cap")
    notes = []
    w = np.zeros(K)
    if j < 1:
        return w, [f"{k}: no rows before this rebalance; weight 0" for k in keys]
    if pre is None:
        pre = tsmom_inputs(X[:j], cfg, P)
    for i in range(K):
        sg, cm = pre["sig"][j - 1, i], pre["cum"][j - 1, i]
        if not np.isfinite(sg) or not np.isfinite(cm) or sg <= 0:
            notes.append(f"{keys[i]}: its signal or volatility window is not complete before this rebalance; weight 0")
            continue
        w[i] = gross / K * float(np.sign(cm)) * vol / sg
    if cap not in (None, ""):
        w = np.clip(w, -float(cap), float(cap))
    return w, notes


def target_weights(cfg: dict, R: np.ndarray, j: int, keys: list[str], X: np.ndarray | None = None, P: int = 252,
                   pre: dict | None = None) -> tuple[np.ndarray, list[str]]:
    """The target weights decided on row j (applied from row j + 1); inverse volatility on the L rows strictly before
    row j, time-series momentum on the excess returns X of the rows strictly before row j (no look-ahead: row j's own
    return and every later one are not read)."""
    K = len(keys)
    rule = cfg["rule"]
    if rule == "fixed":
        return np.array([float(cfg["weights"].get(k, 0.0)) for k in keys]), []
    gross = float(cfg.get("gross", DEFAULT_GROSS))
    if rule == "equal":
        return np.full(K, gross / K), []
    if rule == "tsmom":
        return _tsmom_weights(cfg, R if X is None else X, j, keys, P, pre)
    L = int(cfg["lookback_rows"])
    j = max(j, 0)
    lo = max(0, j - L)
    notes = []
    inv = np.zeros(K)
    for i in range(K):
        x = R[lo:j, i]
        if j - lo < L or len(x) < 2:
            notes.append(f"{keys[i]}: fewer than {L} rows before this rebalance; weight 0")
            continue
        s = float(np.std(x, ddof=1))
        if s > 0:
            inv[i] = 1.0 / s
        else:
            notes.append(f"{keys[i]}: no variation in the {L} rows before this rebalance; weight 0")
    tot = inv.sum()
    return (inv / tot * gross if tot > 0 else inv), notes


def simulate(p: dict, cfg: dict, start: int, end: int) -> dict:
    """Rows start..end (inclusive) of the panel; the first allocation is decided on row start − 1 (on the rows strictly
    before it) and counts as a trade; each later rebalance is decided on the period's last row t and applies from t + 1."""
    keys = p["keys"]
    df = p["returns"]
    R = df.to_numpy(float)
    rf = p["rf"]
    ex = np.array([p["excess"][k] for k in keys])
    Pn = PERIODS[p["frequency"]]
    X = R - np.where(ex, 0.0, 1.0)[None, :] * np.asarray(rf, float)[:, None]      # excess returns (207(2))
    pre = tsmom_inputs(X, cfg, Pn) if cfg["rule"] == "tsmom" else None
    dates = df.index
    c = float(cfg.get("cost_bp", DEFAULT_COST_BP)) / 1e4
    rebal = rebalance_rows(dates, cfg["rebalance"])
    w, notes = target_weights(cfg, R, start - 1, keys, X, Pn, pre)
    trades = [{"date": f"{dates[start]:%Y-%m-%d}", "turnover": float(np.abs(w).sum()), "target": w.tolist(),
               "first": True}]
    cost_next = c * trades[0]["turnover"]
    rets, gross_rets, costs, wstart = [], [], [], []
    contrib = np.zeros(len(keys))
    for t in range(start, end + 1):
        r = R[t]
        funded = float(w[~ex].sum())
        Rg = float(w @ r) + (1.0 - funded) * rf[t]
        Rt = Rg - cost_next
        contrib += w * r
        rets.append(Rt); gross_rets.append(Rg); costs.append(cost_next); wstart.append(w.tolist())
        cost_next = 0.0
        w = w * (1.0 + r) / (1.0 + Rg) if (1.0 + Rg) != 0 else w
        if t in rebal and t < end:
            tgt, n2 = target_weights(cfg, R, t, keys, X, Pn, pre)
            notes += n2
            tov = float(np.abs(tgt - w).sum())
            trades.append({"date": f"{dates[t]:%Y-%m-%d}", "turnover": tov, "target": tgt.tolist(), "first": False})
            cost_next = c * tov
            w = tgt
    idx = dates[start:end + 1]
    return {"dates": [f"{d:%Y-%m-%d}" for d in idx], "returns": rets, "gross_returns": gross_rets, "costs": costs,
            "rf": rf[start:end + 1].tolist(), "weights": wstart, "trades": trades, "contribution": contrib.tolist(),
            "notes": sorted(set(notes)), "keys": keys}


# ---------------------------------------------------------------------------
# Statistics (Section 5) and the deflated Sharpe ratio (203(3)(4))
# ---------------------------------------------------------------------------

def moments(x: np.ndarray) -> tuple[float, float, float]:
    """(per-period Sharpe ratio, skewness γ₃, kurtosis γ₄ (not excess)) of excess returns: the mean over the sample
    standard deviation (N − 1); the skewness and kurtosis as population moments (bias not corrected), as in Bailey and
    López de Prado."""
    x = np.asarray(x, float)
    sd = float(np.std(x, ddof=1))
    sr_ = float(np.mean(x) / sd) if sd > 0 else 0.0
    m = x - x.mean()
    s2 = float(np.mean(m ** 2))
    g3 = float(np.mean(m ** 3) / s2 ** 1.5) if s2 > 0 else 0.0
    g4 = float(np.mean(m ** 4) / s2 ** 2) if s2 > 0 else 3.0
    return sr_, g3, g4


def psr(sr_: float, T: int, g3: float, g4: float, benchmark: float = 0.0) -> float:
    """The probabilistic Sharpe ratio: Φ((ŜR − SR*) √(T − 1) / √(1 − γ₃ ŜR + (γ₄ − 1)/4 ŜR²))."""
    den = 1.0 - g3 * sr_ + (g4 - 1.0) / 4.0 * sr_ ** 2
    if T < 2 or den <= 0:
        return float("nan")
    return float(norm.cdf((sr_ - benchmark) * math.sqrt(T - 1) / math.sqrt(den)))


def sr0(n: int, v: float) -> float:
    """The expected maximum Sharpe ratio of n trials with variance v of their Sharpe ratios:
    √V ((1 − γ) Φ⁻¹(1 − 1/N) + γ Φ⁻¹(1 − 1/(N e)))."""
    g = EULER_GAMMA
    return float(math.sqrt(v) * ((1 - g) * norm.ppf(1 - 1 / n) + g * norm.ppf(1 - 1 / (n * math.e))))


def dsr(sr_: float, T: int, g3: float, g4: float, trial_srs_annual: list[float], P: int, n: int | None = None) -> dict:
    """204(2): V = the sample variance of the trials' annualised Sharpe ratios ÷ P, P the periods per year of the result
    being deflated (Bailey and López de Prado's own conversion: V = 0.5/250 in their example); N the study's trials."""
    n = len(trial_srs_annual) if n is None else n
    srs = [float(x) for x in trial_srs_annual if x is not None and math.isfinite(float(x))]
    if n < 2 or len(srs) < 2:
        return {"kind": "psr", "value": psr(sr_, T, g3, g4, 0.0), "n": n, "sr0": 0.0, "sentence": PSR_SENTENCE}
    v = float(np.var(srs, ddof=1)) / P
    s0 = sr0(n, v)
    return {"kind": "dsr", "value": psr(sr_, T, g3, g4, s0), "n": n, "sr0": s0, "variance": v,
            "sentence": DSR_SENTENCE.format(n=n)}


def summary(res: dict, freq: str) -> dict:
    r = np.asarray(res["returns"], float)
    rf = np.asarray(res["rf"], float)
    P = PERIODS[freq]
    n = len(r)
    ex = r - rf
    sr_, g3, g4 = moments(ex)
    dd = stats.drawdowns(r)
    years = n / P
    turnover = sum(t["turnover"] for t in res["trades"])
    worst = int(np.argmin(r))
    out = {"n": n, "first": res["dates"][0], "last": res["dates"][-1],
           "cumulative": stats.cumulative_return(r), "cagr": stats.cagr(r, P),
           "volatility": stats.annualized_volatility(r, P), "sharpe": _ratio(stats.sharpe_ratio, r, rf, P),
           "sharpe_period": sr_, "skewness": g3, "kurtosis": g4,
           "sortino": _ratio(lambda *a: stats.sortino_ratio(*a).value, r, rf, P), "max_drawdown": dd.max_drawdown,
           "calmar": stats.calmar_ratio(r, P) if dd.max_drawdown < 0 else None,
           "worst_period": float(r[worst]), "worst_date": res["dates"][worst],
           "turnover_per_year": turnover / years if years > 0 else None,
           "costs_total": float(np.sum(res["costs"])), "periods_per_year": P}
    # decision 212: a ratio with no variation to divide by (an all-cash portfolio) has no value, never NaN or an error
    return {k: (None if isinstance(v, float) and not math.isfinite(v) else v) for k, v in out.items()}


def _ratio(fn, *args):
    try:
        v = fn(*args)
    except ZeroDivisionError:
        return None
    return v if v is None or math.isfinite(v) else None


def risk_contributions(p: dict, res: dict, start: int, end: int) -> list[dict]:
    """Each input's share of the lookback's variance (Euler, on its covariance) at the average start-of-period weights."""
    R = p["returns"].to_numpy(float)[start:end + 1]
    if len(R) < 3:
        return []
    cov = np.atleast_2d(np.cov(R, rowvar=False, ddof=1))
    w = np.mean(np.asarray(res["weights"], float), axis=0)
    var = float(w @ cov @ w)
    rc = w * (cov @ w) / var if var > 0 else np.zeros_like(w)
    return [{"key": k, "weight_avg": float(w[i]), "risk_share": float(rc[i]),
             "return_contribution": float(res["contribution"][i])} for i, k in enumerate(p["keys"])]


# ---------------------------------------------------------------------------
# Configurations, studies, trials and reveals (203(3))
# ---------------------------------------------------------------------------

def normalise(cfg: dict, p: dict | None = None) -> dict:
    """The configuration with every default filled; refusals say what is wrong and how to fix it."""
    keys = list(cfg.get("inputs") or [])
    rule = cfg.get("rule") or "equal"
    if rule not in RULES:
        raise PortfolioError(f"weighting rule must be one of {', '.join(RULES)}")
    reb = cfg.get("rebalance") or "monthly"
    if reb not in REBALANCES:
        raise PortfolioError(f"rebalancing must be one of {', '.join(REBALANCES)}")
    out = {"inputs": keys, "rule": rule, "rebalance": reb,
           "cost_bp": float(cfg.get("cost_bp", DEFAULT_COST_BP)), "gross": float(cfg.get("gross", DEFAULT_GROSS))}
    if out["cost_bp"] < 0:
        raise PortfolioError("The trading cost cannot be negative.")
    if rule == "fixed":
        w = cfg.get("weights") or {}
        missing = [k for k in keys if k not in w]
        if missing:
            raise PortfolioError(f"Fixed weights: type a weight for {', '.join(missing)}.")
        out["weights"] = {k: float(w[k]) for k in keys}
    freq = p["frequency"] if p else cfg.get("frequency", "daily")
    out["frequency"] = freq
    if rule == "invvol":
        out["lookback_rows"] = int(cfg.get("lookback_rows") or DEFAULT_LOOKBACK_ROWS[freq])
        if out["lookback_rows"] < 2:
            raise PortfolioError("The inverse-volatility lookback needs at least 2 rows.")
    if rule == "tsmom":
        for key, default in TSMOM_DEFAULTS[freq].items():
            v = cfg.get(key)
            try:
                out[key] = int(float(v)) if v not in (None, "") else default
            except (TypeError, ValueError):
                raise PortfolioError(f"{TSMOM_MEANINGS[key].split(':')[0].capitalize()}: a whole number of rows.") from None
            lo, hi = TSMOM_LIMITS[key]
            if not lo <= out[key] <= hi:
                raise PortfolioError(f"{TSMOM_MEANINGS[key].split(':')[0].capitalize()}: from {lo} to {hi} rows.")
        v = cfg.get("tsmom_vol")
        out["tsmom_vol"] = float(v) / 100 if v not in (None, "") else TSMOM_VOL
        if not 0 < out["tsmom_vol"] <= 2:
            raise PortfolioError("Volatility target: more than 0% and at most 200% a year.")
        cap = cfg.get("tsmom_cap")
        out["tsmom_cap"] = float(cap) if cap not in (None, "") else None
        if out["tsmom_cap"] is not None and out["tsmom_cap"] <= 0:
            raise PortfolioError("The position cap must be more than 0 (or empty for no cap).")
    for k in ("lookback_from", "lookback_to", "holdout_from", "holdout_to"):
        v = cfg.get(k) or None
        if v is not None:
            try:
                dt.date.fromisoformat(v)
            except ValueError:
                raise PortfolioError(f"{k.replace('_', ' ')}: a date as YYYY-MM-DD") from None
        out[k] = v
    return out


def windows(cfg: dict, p: dict) -> tuple[tuple[int, int], tuple[int, int] | None]:
    """The lookback's and the holdout's row ranges; the holdout may not overlap the lookback."""
    dates = p["returns"].index
    first, last = dates[0], dates[-1]
    ho = None
    if cfg.get("holdout_from") or cfg.get("holdout_to"):
        if not (cfg.get("holdout_from") and cfg.get("holdout_to")):
            raise PortfolioError("A holdout needs a start and an end date.")
        hf, ht = pd.Timestamp(cfg["holdout_from"]), pd.Timestamp(cfg["holdout_to"])
        if ht < hf:
            raise PortfolioError("The holdout's end comes before its start.")
        hi = [i for i, d in enumerate(dates) if hf <= d <= ht]
        if len(hi) < 2:
            raise PortfolioError("The holdout holds fewer than two common dates: widen it.")
        ho = (hi[0], hi[-1])
    lf = pd.Timestamp(cfg["lookback_from"]) if cfg.get("lookback_from") else first
    lt = pd.Timestamp(cfg["lookback_to"]) if cfg.get("lookback_to") else None
    if lt is None:
        lt = dates[ho[0] - 1] if ho and ho[0] > 0 and dates[ho[0]] > lf else last
    li = [i for i, d in enumerate(dates) if lf <= d <= lt]
    if len(li) < 2:
        raise PortfolioError("The lookback holds fewer than two common dates: widen it.")
    if cfg["rule"] in ("invvol", "tsmom"):
        # 204(1): the first allocation is decided on the row before the first period, from the L rows strictly before
        # that row, so the first period is row L + 1 at the earliest; 207(2)(4): for time-series momentum L is
        # max(k, m + 1) (the signal's k rows; the volatility estimate defined after m + 1 returns, cta_trend's warm-up)
        need = (int(cfg["lookback_rows"]) if cfg["rule"] == "invvol"
                else max(int(cfg["tsmom_k"]), int(cfg["tsmom_warmup"]) + 1)) + 1
        if need >= len(dates):
            raise PortfolioError(f"{RULES[cfg['rule']]} needs {need - 1} rows before the first allocation, and the inputs "
                                 f"share only {len(dates)} dates: choose a shorter lookback or inputs with longer histories.")
        msg = (INVVOL_START.format(L=need - 1, date=f"{dates[need]:%Y-%m-%d}") if cfg["rule"] == "invvol"
               else TSMOM_START.format(n=need - 1, date=f"{dates[need]:%Y-%m-%d}"))
        if cfg.get("lookback_from") and li[0] < need:
            raise PortfolioError(msg)
        li = [i for i in li if i >= need]
        if len(li) < 2:
            raise PortfolioError(msg)
        if ho and ho[0] < need:
            raise PortfolioError(msg.replace("start on or after", "start the holdout on or after"))
    lb = (li[0], li[-1])
    if ho and not (lb[1] < ho[0] or ho[1] < lb[0]):
        raise PortfolioError("The holdout overlaps the lookback: move one so they do not share a date.")
    return lb, ho


def config_hash(cfg: dict) -> str:
    canon = {k: cfg[k] for k in sorted(cfg)}
    canon["inputs"] = list(cfg["inputs"])
    return hashlib.sha256(json.dumps(canon, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _study_path(study_id: str) -> Path:
    return studies_dir() / f"{study_id}.json"


def load_study(study_id: str | None = None, name: str | None = None) -> dict:
    """A study by identifier (created on first use; the default is "Untitled study")."""
    name = (name or "").strip() or DEFAULT_STUDY
    sid = (study_id or suggest_id(name)).strip().lower()
    if not ID_RE.match(sid):
        raise PortfolioError("A study's identifier may hold lowercase letters, digits and hyphens only.")
    path = _study_path(sid)
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"format": 1, "id": sid, "name": name, "created_utc": _now(), "trials": [], "reveals": []}


def save_study(study: dict) -> None:
    _write(_study_path(study["id"]), study)


def studies() -> list[dict]:
    out = []
    for p in sorted(studies_dir().glob("*.json")) if studies_dir().is_dir() else []:
        try:
            s = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            continue
        out.append({"id": s["id"], "name": s["name"], "trials": len(s["trials"]), "reveals": len(s["reveals"])})
    return out


def total_trials() -> int:
    return sum(s["trials"] for s in studies())


def clean(x):
    """NaN and infinities become None (JSON has neither); the page shows a dash."""
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    return x


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _public(res: dict, p: dict, start: int, end: int) -> dict:
    s = summary(res, p["frequency"])
    return {"summary": s, "dates": res["dates"], "returns": res["returns"], "weights": res["weights"],
            "trades": res["trades"], "notes": res["notes"],
            "contributions": risk_contributions(p, res, start, end)}


def evaluate(cfg_in: dict, study_id: str | None = None, study_name: str | None = None,
             record: bool = True) -> dict:
    """The in-sample result of a configuration, recorded as a trial of the study (once per distinct configuration).
    The holdout's results are computed only by `reveal`."""
    p = panel(list(cfg_in.get("inputs") or []))
    cfg = normalise(cfg_in, p)
    (ls, le), ho = windows(cfg, p)
    res = simulate(p, cfg, ls, le)
    out = _public(res, p, ls, le)
    h = config_hash(cfg)
    study = load_study(study_id, study_name)
    new = h not in {t["hash"] for t in study["trials"]}
    if new and record:
        study["trials"].append({"hash": h, "settings": cfg, "time": _now(), "sharpe_period": out["summary"]["sharpe_period"],
                                "sharpe": out["summary"]["sharpe"]})
        save_study(study)
    s = out["summary"]
    trial_srs = [t.get("sharpe") for t in study["trials"]] or [s["sharpe"]]
    out["deflated"] = dsr(s["sharpe_period"], s["n"], s["skewness"], s["kurtosis"], trial_srs, PERIODS[p["frequency"]],
                          n=max(len(study["trials"]), 1))
    corr = p["returns"].iloc[ls:le + 1].corr()
    out.update({"config": cfg, "hash": h, "new_trial": new and record, "study": {"id": study["id"], "name": study["name"],
                "trials": len(study["trials"]), "reveals": _reveals_for(study, cfg)},
                "trials_all_studies": total_trials(), "frequency": p["frequency"], "dropped_dates": p["dropped"],
                "names": p["names"], "excess": p["excess"], "range": {"first": p["first"], "last": p["last"]},
                "lookback": {"from": res["dates"][0], "to": res["dates"][-1]},
                "holdout": ({"from": f"{p['returns'].index[ho[0]]:%Y-%m-%d}", "to": f"{p['returns'].index[ho[1]]:%Y-%m-%d}",
                             "withheld": True} if ho else None),
                "correlations": correlation_view(corr),
                "convention": CONVENTION})
    if "DXY" in cfg["inputs"]:
        out["notes"] = list(out["notes"]) + [DXY_NOTE]
    if cfg["rule"] == "tsmom":                                # 207(2)(3), (5): the largest positions and the funding
        W = np.abs(np.array([t["target"] for t in out["trades"]] + list(out["weights"]), float))
        out["max_abs_weight"] = {k: float(W[:, i].max()) for i, k in enumerate(cfg["inputs"])}
        out["notes"] = list(out["notes"]) + [TSMOM_FUNDING] + (
            [f"Positions are capped at |w| ≤ {cfg['tsmom_cap']:g} at each rebalance; between rebalances a weight drifts "
             "with its input and can pass the cap."] if cfg.get("tsmom_cap") else
            ["No cap (as published): a low-volatility input can take a large position; the table shows each input's "
             "largest |weight| over the run."])
    if out["study"]["reveals"]:
        out["reveal_warning"] = REVEAL_WARNING
    scale_views(out, p)                                       # 210(3): last, so no figure above reads sampled weights
    return clean(out)


def _reveals_for(study: dict, cfg: dict) -> int:
    return sum(1 for r in study["reveals"] if r.get("holdout") == [cfg.get("holdout_from"), cfg.get("holdout_to")])


def reveal(cfg_in: dict, study_id: str | None = None, study_name: str | None = None) -> dict:
    """The holdout's results, after the user's confirmation; each reveal is logged in the study."""
    p = panel(list(cfg_in.get("inputs") or []))
    cfg = normalise(cfg_in, p)
    (ls, le), ho = windows(cfg, p)
    if ho is None:
        raise PortfolioError("This configuration has no holdout: choose holdout dates first.")
    res = simulate(p, cfg, ho[0], ho[1])
    out = _public(res, p, ho[0], ho[1])
    s = out["summary"]
    out["psr"] = {"value": psr(s["sharpe_period"], s["n"], s["skewness"], s["kurtosis"], 0.0),
                  "sentence": "The holdout is one test, not a search: the probabilistic Sharpe ratio against zero."}
    study = load_study(study_id, study_name)
    study["reveals"].append({"time": _now(), "hash": config_hash(cfg), "holdout": [cfg["holdout_from"], cfg["holdout_to"]],
                             "settings": cfg})
    save_study(study)
    k = _reveals_for(study, cfg)
    out.update({"config": cfg, "reveals": k, "warning": REVEAL_WARNING if k > 1 else "",
                "study": {"id": study["id"], "name": study["name"], "reveals": len(study["reveals"])}})
    scale_views(out, p)                                       # 210(3)
    return clean(out)


# ---------------------------------------------------------------------------
# Saved portfolios as series (203(5))
# ---------------------------------------------------------------------------

def saved_path(slug: str) -> Path:
    return saved_dir() / f"{slug}.json"


def save_portfolio(cfg_in: dict, name: str, ident: str | None = None, study_id: str | None = None,
                   study_name: str | None = None, replace: bool = False) -> dict:
    """The configuration and its full-range return series (lookback and holdout joined, after costs). Adds no trial."""
    p = panel(list(cfg_in.get("inputs") or []))
    cfg = normalise(cfg_in, p)
    (ls, le), ho = windows(cfg, p)
    study = load_study(study_id, study_name)
    revealed = any(r["hash"] == config_hash(cfg) for r in study["reveals"])
    # 204(4): while the holdout is unrevealed, the saved series covers the lookback only
    start, end = (min(ls, ho[0]), max(le, ho[1])) if ho and revealed else (ls, le)
    res = simulate(p, cfg, start, end)
    name = (name or "").strip() or "Untitled portfolio"
    ident = (ident or suggest_id(name)).strip().lower()
    if not ID_RE.match(ident):
        raise PortfolioError("A portfolio's identifier may hold lowercase letters, digits and hyphens only.")
    slug = PREFIX + ident
    path = saved_path(slug)
    if path.exists() and not replace:
        raise PortfolioError(f"A portfolio named {ident!r} already exists. Choose Replace, or give this one another "
                             "identifier.")
    h = config_hash(cfg)
    dates = p["returns"].index
    rec = {"format": 1, "slug": slug, "id": ident, "name": name, "config": cfg, "frequency": p["frequency"],
           "study": study["id"], "trial_hash": h, "holdout_revealed": revealed,
           "range": "full" if ho and revealed else "lookback",
           "lookback": {"from": f"{dates[ls]:%Y-%m-%d}", "to": f"{dates[le]:%Y-%m-%d}"},
           "saved_utc": _now(), "dates": res["dates"], "returns": res["returns"], "names": p["names"]}
    if ho and revealed:                                   # 206(1): the revealed holdout, for Manager Attribution's band
        rec["holdout"] = {"from": f"{dates[ho[0]]:%Y-%m-%d}", "to": f"{dates[ho[1]]:%Y-%m-%d}",
                          "revealed_utc": max(r["time"] for r in study["reveals"] if r["hash"] == h)}
    if ho and not revealed:
        rec["range_note"] = LOOKBACK_ONLY
    _write(path, rec)
    return summary_of(rec)


def summary_of(rec: dict) -> dict:
    return {"slug": rec["slug"], "id": rec["id"], "name": rec["name"], "frequency": rec["frequency"],
            "first": rec["dates"][0], "last": rec["dates"][-1], "rows": len(rec["dates"]), "study": rec["study"],
            "holdout_revealed": rec["holdout_revealed"], "inputs": rec["config"]["inputs"],
            "rule": RULES[rec["config"]["rule"]], "saved_utc": rec["saved_utc"],
            "range_note": rec.get("range_note", ""), "cut_note": rec.get("cut_note", "")}


def saved() -> list[dict]:
    out = []
    for path in sorted(saved_dir().glob(f"{PREFIX}*.json")) if saved_dir().is_dir() else []:
        try:
            out.append(summary_of(_cut_unrevealed(json.loads(path.read_text(encoding="utf-8")), path)))
        except (ValueError, KeyError):
            continue
    return out


def load_saved(slug: str) -> dict:
    path = saved_path(slug)
    if not slug.startswith(PREFIX) or not path.exists():
        raise PortfolioError(f"No saved portfolio named {slug!r}.")
    return _cut_unrevealed(json.loads(path.read_text(encoding="utf-8")), path)


def _cut_unrevealed(rec: dict, path: Path | None = None) -> dict:
    """204(4): a record saved before the repair, holding an unrevealed holdout, is cut to its lookback when next read,
    and the file rewritten with the note."""
    cfg = rec.get("config") or {}
    if rec.get("holdout_revealed") or rec.get("range") == "lookback" or not cfg.get("holdout_from"):
        return rec
    hf, ht = cfg["holdout_from"], cfg["holdout_to"]
    lf, lt = cfg.get("lookback_from"), cfg.get("lookback_to")
    keep = [i for i, d in enumerate(rec["dates"])
            if not (hf <= d <= ht) and (lf is None or d >= lf) and (lt is None or d <= lt)]
    rec = {**rec, "dates": [rec["dates"][i] for i in keep], "returns": [rec["returns"][i] for i in keep],
           "range": "lookback", "range_note": LOOKBACK_ONLY, "cut_note": CUT_NOTE}
    if path is not None:
        _write(path, rec)
    return rec


def delete_saved(ident: str) -> dict:
    ident = (ident or "").strip().lower()
    path = saved_path(PREFIX + ident)
    if not ID_RE.match(ident) or not path.exists():
        raise PortfolioError(f"No saved portfolio named {ident!r}.")
    path.unlink()
    return {"deleted": PREFIX + ident}


def as_series(rec: dict) -> dict:
    """A Section 4.1 series (Manager Attribution, Portfolio Risk, Lab 5)."""
    cfg = rec["config"]
    s = {"slug": rec["slug"], "name": rec["name"], "track": rec["frequency"], "frequency": rec["frequency"],
         "vehicle": "portfolio", "returns_basis": "net_of_fees", "currency": "USD", "share_class": "n/a",
         "provenance": "portfolio_lab",
         "source": (f"Portfolio Construction Lab: {RULES[cfg['rule']].lower()} of {', '.join(cfg['inputs'])}, "
                    f"{REBALANCES[cfg['rebalance']].lower()} rebalancing, {cfg['cost_bp']:g} bp per unit traded; saved "
                    f"{rec['saved_utc'][:10]}"),
         "retrieved_utc": rec["saved_utc"],
         **({"holdout": rec["holdout"]} if rec.get("holdout") and rec.get("holdout_revealed") else {}),
         "notes": (f"Returns after trading costs; "
                   + ("lookback and holdout joined" if rec.get("range") == "full" or rec["holdout_revealed"] else
                      (LOOKBACK_ONLY if cfg.get("holdout_from") else "no holdout"))
                   + (f" ({rec['cut_note']})" if rec.get("cut_note") else "")
                   + f"; study {rec['study']}, trial {rec['trial_hash'][:12]}."),
         "returns": [{"date": d, "r": r} for d, r in zip(rec["dates"], rec["returns"])]}
    sr.validate(s)
    return s
