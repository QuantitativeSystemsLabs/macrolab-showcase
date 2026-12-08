"""Module D, Milestone 7 step M7-1: synthetic comparison series (build spec Section 8 D; decisions 80(5), 80(7)).

Three archetypes of daily returns (P = 252), each driven by a market series:

- **low-exposure:** most days flat (exactly 0); on active days r = active_mean + beta·m + e, e ~ N(0, active_vol²).
- **high-beta:** always invested; r = alpha + beta·m + e, e ~ N(0, idio_vol²).
- **short-volatility:** steady carry with rare large losses; r = carry + beta·m + e + J·crash, e ~ N(0, noise_vol²),
  J ~ Bernoulli(crash_prob) per day, crash ~ N(crash_mean, crash_sd²) (floored at −0.95).

The market m is simulated by default (normal, `MARKET` mean and volatility per day); optionally (`driver="spy"`) it is
the stored SPY daily total return (`data/factors/spy.csv`), labelled so. Both drivers use the last `DEFAULT_LENGTH`
stored SPY trading dates (decision 81(4); the simulated driver takes the dates only). The market path is stored in the
file (`synthetic.market`, aligned to the dates, decision 81(5)), so the regression lab can offer it as a factor. The default parameters below are design inputs, not facts about any fund.

Reproducibility (80(7), B2; 81(3)): numpy `Generator(PCG64(seed))`; the seed, every parameter, the driver and
`GENERATOR_VERSION` are stored in the file; the same inputs give a byte-identical file on the same machine; across
machines (x86 and ARM) values agree to rtol = 1e-12 (tests/fixtures/synthetic/reference.json). Bump the version whenever the
algorithm changes. Files are written by code only, to `data/synthetic/<archetype>-<seed>.json` in the Section 4.1
series format with provenance "synthetic"; they are never mixed into `data/series/`.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import re
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from . import series as sr

GENERATOR_VERSION = 2                      # 2: SPY trading dates for both drivers; market path stored (decision 81)
DEFAULT_LENGTH = 1260                      # five 252-day years: every tear-sheet window and the 63-day rolling betas
CRASH_FLOOR = -0.95

# Design inputs (decision 80(7); Section 8 D). Daily decimals.
MARKET = {"mean": 0.0003, "vol": 0.011}    # about 7.6% a year, 17.5% annualised volatility
ARCHETYPES: dict[str, dict[str, float]] = {
    "low-exposure": {"flat_share": 0.60, "active_mean": 0.0004, "active_vol": 0.006, "beta": 0.20},
    "high-beta": {"alpha": 0.0, "beta": 1.50, "idio_vol": 0.008},
    "short-volatility": {"carry": 0.0004, "beta": 0.05, "noise_vol": 0.002, "crash_prob": 0.004,
                         "crash_mean": -0.06, "crash_sd": 0.02},
}
DESCRIPTIONS = {
    "low-exposure": "a low-exposure strategy with many flat days",
    "high-beta": "an always-invested high-beta strategy",
    "short-volatility": "a short-volatility strategy with steady carry and rare large losses",
}
DRIVERS = ("simulated", "spy")


class SyntheticError(ValueError):
    pass


def spy_market(n: int, factors_dir: Path = sr.FACTORS_DIR) -> tuple[list[dt.date], np.ndarray]:
    """The last n stored SPY daily total returns and their dates."""
    df = pd.read_csv(Path(factors_dir) / "spy.csv", dtype={"date": str}).dropna(subset=["return"])
    if len(df) < n:
        raise SyntheticError(f"only {len(df)} SPY returns stored; {n} asked")
    df = df.iloc[-n:]
    return [dt.date.fromisoformat(d) for d in df["date"]], df["return"].to_numpy(dtype=float)


def simulate(archetype: str, seed: int, n: int = DEFAULT_LENGTH, params: dict | None = None,
             market: np.ndarray | None = None, market_params: dict | None = None) -> dict[str, np.ndarray]:
    """The draw itself: {"r": returns, "m": market, plus the archetype's latent paths}. Pure; no files."""
    if archetype not in ARCHETYPES:
        raise SyntheticError(f"archetype {archetype!r} must be one of {sorted(ARCHETYPES)}")
    p = {**ARCHETYPES[archetype], **(params or {})}
    mp = {**MARKET, **(market_params or {})}
    rng = np.random.Generator(np.random.PCG64(seed))
    m = market if market is not None else rng.normal(mp["mean"], mp["vol"], n)
    n = len(m)
    out: dict[str, np.ndarray] = {"m": np.asarray(m, dtype=float)}
    if archetype == "low-exposure":
        active = rng.random(n) >= p["flat_share"]
        e = rng.normal(0.0, p["active_vol"], n)
        out["active"] = active
        out["r"] = np.where(active, p["active_mean"] + p["beta"] * out["m"] + e, 0.0)
    elif archetype == "high-beta":
        e = rng.normal(0.0, p["idio_vol"], n)
        out["r"] = p["alpha"] + p["beta"] * out["m"] + e
    else:
        e = rng.normal(0.0, p["noise_vol"], n)
        crash = rng.random(n) < p["crash_prob"]
        size = np.maximum(rng.normal(p["crash_mean"], p["crash_sd"], n), CRASH_FLOOR)
        out["crash"] = crash
        out["r"] = p["carry"] + p["beta"] * out["m"] + e + np.where(crash, size, 0.0)
    out["r"] = np.maximum(out["r"], CRASH_FLOOR)
    return out


def build(archetype: str, seed: int, driver: str = "simulated", n: int = DEFAULT_LENGTH,
          factors_dir: Path = sr.FACTORS_DIR) -> dict[str, Any]:
    """The series dict (Section 4.1 fields plus a `synthetic` block with everything needed to regenerate it)."""
    if driver not in DRIVERS:
        raise SyntheticError(f"driver {driver!r} must be one of {DRIVERS}")
    if not isinstance(seed, int) or seed < 0:
        raise SyntheticError("seed must be a non-negative integer")
    dates, spy = spy_market(n, factors_dir)            # SPY trading dates for both drivers (decision 81(4))
    if driver == "spy":
        draw = simulate(archetype, seed, n, market=spy)
        market_text = f"stored SPY daily total returns ({dates[0]} to {dates[-1]}, data/factors/spy.csv)"
        market_block = {"driver": "spy", "source": "data/factors/spy.csv, column return"}
    else:
        draw = simulate(archetype, seed, n)
        market_text = (f"simulated market (normal, mean {MARKET['mean']} and volatility {MARKET['vol']} per day) on "
                       f"SPY's trading dates")
        market_block = {"driver": "simulated", **MARKET}
    p = ARCHETYPES[archetype]
    slug = f"{archetype}-{seed}" + ("-spy" if driver == "spy" else "")    # the two drivers never share a file
    params_text = ", ".join(f"{k} {v}" for k, v in p.items())
    return {
        "slug": slug,
        "name": f"Synthetic {archetype} (seed {seed}{', SPY-driven' if driver == 'spy' else ''})",
        "track": "daily",
        "frequency": "daily",
        "vehicle": "synthetic",
        "returns_basis": "gross_of_fees",
        "currency": "USD",
        "share_class": "n/a",
        "source": (f"SYNTHETIC: MacroLab module D generator v{GENERATOR_VERSION}, archetype {archetype}, seed {seed}, "
                   f"{market_text}; not real data"),
        "provenance": "synthetic",
        "retrieved_utc": f"{dates[-1].isoformat()}T00:00:00Z",   # no retrieval: the last date, for byte-identity
        "notes": (f"Synthetic series: {DESCRIPTIONS[archetype]}. Parameters (daily decimals): {params_text}. "
                  f"No fees modelled. Generated by code (Section 8 D, decision 80); not a fund."),
        "returns": [{"date": d.isoformat(), "r": round(float(r), 10)} for d, r in zip(dates, draw["r"])],
        "synthetic": {"generator_version": GENERATOR_VERSION, "archetype": archetype, "seed": seed,
                      "params": copy.deepcopy(p), "market_driver": market_block, "length": len(dates),
                      "first_date": dates[0].isoformat(), "last_date": dates[-1].isoformat(),
                      # decision 81(5): the market path, one value per date, for the "synthetic market" factor
                      "market": [round(float(x), 10) for x in draw["m"]]},
    }


def to_bytes(series: dict[str, Any]) -> bytes:
    """Stable JSON: fixed key order, one return per line, LF."""
    sr.validate(series)
    ordered = {k: series[k] for k in sr.REQUIRED_FIELDS if k != "returns"}
    ordered["synthetic"] = series["synthetic"]
    ordered["returns"] = series["returns"]
    text = json.dumps(ordered, indent=2, ensure_ascii=True)
    text = re.sub(r'\{\s*"date": ("[^"]+"),\s*"r": ([^\s}]+)\s*\}', r'{"date": \1, "r": \2}', text)
    text = re.sub(r'"market": \[[^\]]*\]', lambda mt: '"market": [' + ", ".join(
        x.strip() for x in mt.group(0)[len('"market": ['):-1].split(",")) + "]", text)   # one line, not one per value
    return (text + "\n").encode("utf-8")


def market_closes(series: dict[str, Any]) -> pd.DataFrame:
    """Decision 81(5): the stored market path as a price-like factor (adj_close from 1.0 the day before the first date,
    and the per-date return), so the regression lab treats "synthetic market" like any price factor."""
    syn = series.get("synthetic") or {}
    if "market" not in syn:
        raise SyntheticError(f"{series.get('slug')} has no stored market path (generator version < 2)")
    dates = pd.DatetimeIndex([row["date"] for row in series["returns"]])
    ret = np.asarray(syn["market"], dtype=float)
    base = dates[0] - pd.Timedelta(days=1)
    closes = np.concatenate([[1.0], np.cumprod(1.0 + ret)])
    df = pd.DataFrame({"adj_close": closes, "return": np.concatenate([[np.nan], ret])},
                      index=pd.DatetimeIndex([base, *dates], name="date"))
    return df


def write(archetype: str, seed: int, driver: str = "simulated", out_dir: Path | None = None,
          series_dir: Path | None = None) -> tuple[Path, bool]:
    """Write data/synthetic/<archetype>-<seed>.json; (path, changed). A slug already used by a real series is refused."""
    out_dir = Path(out_dir or sr.SYNTHETIC_DIR)
    series_dir = Path(series_dir or sr.SERIES_DIR)
    s = build(archetype, seed, driver)
    if (series_dir / f"{s['slug']}.json").exists():
        raise SyntheticError(f"{s['slug']} is already a real series in {series_dir}")
    data = to_bytes(s)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{s['slug']}.json"
    if path.exists() and path.read_bytes() == data:
        return path, False
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return path, True


# ---------------------------------------------------------------------------
# M7-2: the multi-factor panel with known truth (decisions 80(8), 81(6))
# ---------------------------------------------------------------------------

PANEL_VERSION = 1


def _psd(m: np.ndarray, tol: float = 1e-12) -> bool:
    m = np.asarray(m, dtype=float)
    return bool(np.allclose(m, m.T, rtol=0, atol=tol * max(1.0, float(np.abs(m).max())))
                and np.linalg.eigvalsh((m + m.T) / 2).min() >= -tol * max(1.0, float(np.abs(m).max())))


def factor_cov(spec, vols=None) -> np.ndarray:
    """Sigma_F from a covariance matrix, or from a correlation matrix plus volatilities (when `vols` is given)."""
    m = np.asarray(spec, dtype=float)
    if m.ndim != 2 or m.shape[0] != m.shape[1]:
        raise SyntheticError("a factor covariance or correlation matrix must be square")
    if vols is not None:
        v = np.asarray(vols, dtype=float)
        if v.shape != (m.shape[0],) or (v < 0).any():
            raise SyntheticError("factor volatilities must be K non-negative numbers")
        if not np.allclose(np.diag(m), 1.0) or (np.abs(m) > 1 + 1e-12).any():
            raise SyntheticError("a correlation matrix needs a unit diagonal and entries in [-1, 1]")
        m = m * np.outer(v, v)
    if not _psd(m):
        raise SyntheticError("the factor covariance is not symmetric positive semi-definite")
    return m


def panel(B, factor_cov_segments, D, T: int, seed: int, factor_means=None, alphas=None,
          regime_starts=None) -> dict[str, Any]:
    """N asset returns r_t = alpha + B (mu_F + f_t) + e_t, f_t ~ N(0, Sigma_F(segment)), e_t ~ N(0, diag(D)).

    `factor_cov_segments`: a list of K x K covariance matrices, one per regime segment; `regime_starts`: their first
    rows (0 first, strictly increasing, below T; default [0]). Returns {"returns" (T x N), "factors" (T x K, factor
    returns including their means), "segments": [{"start", "stop", "truth"}]}, with the truth per segment: B,
    Sigma_F, D, Sigma = B Sigma_F B' + D, and the means. Pure: no files, no dates."""
    B = np.asarray(B, dtype=float)
    if B.ndim != 2:
        raise SyntheticError("B must be an N x K matrix")
    N, K = B.shape
    Dv = np.asarray(D, dtype=float)
    if Dv.shape != (N,) or (Dv < 0).any() or not np.isfinite(Dv).all():
        raise SyntheticError("D must be N non-negative residual variances")
    covs = [np.asarray(c, dtype=float) for c in factor_cov_segments]
    for c in covs:
        if c.shape != (K, K) or not _psd(c):
            raise SyntheticError("each Sigma_F must be K x K, symmetric and positive semi-definite")
    starts = list(regime_starts) if regime_starts is not None else [0]
    if len(starts) != len(covs) or starts[0] != 0 or any(b <= a for a, b in zip(starts, starts[1:])) \
            or starts[-1] >= T:
        raise SyntheticError("regime starts must begin at 0, increase strictly, stay below T and match the segments")
    mu_f = np.zeros(K) if factor_means is None else np.asarray(factor_means, dtype=float)
    al = np.zeros(N) if alphas is None else np.asarray(alphas, dtype=float)
    if mu_f.shape != (K,) or al.shape != (N,):
        raise SyntheticError("factor means must have K entries and alphas N")
    rng = np.random.Generator(np.random.PCG64(seed))
    stops = starts[1:] + [T]
    f = np.empty((T, K))
    for c, a, b in zip(covs, starts, stops):
        # eigen square root: valid for semi-definite matrices too (Cholesky is not)
        w, V = np.linalg.eigh((c + c.T) / 2)
        root = V * np.sqrt(np.clip(w, 0, None))
        f[a:b] = rng.standard_normal((b - a, K)) @ root.T
    f += mu_f
    e = rng.standard_normal((T, N)) * np.sqrt(Dv)
    r = al + f @ B.T + e
    segments = []
    for c, a, b in zip(covs, starts, stops):
        segments.append({"start": a, "stop": b, "truth": {
            "B": B.tolist(), "Sigma_F": c.tolist(), "D": Dv.tolist(), "Sigma": (B @ c @ B.T + np.diag(Dv)).tolist(),
            "factor_means": mu_f.tolist(), "alphas": al.tolist(), "means": (al + B @ mu_f).tolist()}})
    return {"returns": r, "factors": f, "segments": segments}


# Design inputs for the default panel (decision 81(6); daily decimals): 8 assets, 3 factors (an equity-like factor, a
# rates-like factor, a dollar-like factor), two regimes over 1,260 SPY trading days: calm for the first 840 days, then
# a stress regime with higher factor volatility and correlations pulled together.
PANELS: dict[str, dict[str, Any]] = {
    "default": {
        "assets": ["equity-1", "equity-2", "tech", "bonds", "credit", "gold", "dollar", "macro-fund"],
        "factors": ["equity", "rates", "dollar"],
        "B": [[1.0, 0.0, 0.0], [0.9, 0.1, -0.2], [1.3, -0.3, 0.0], [-0.1, 1.0, 0.0], [0.4, 0.6, 0.0],
              [0.1, 0.3, -0.8], [0.0, 0.0, 1.0], [0.3, 0.3, 0.3]],
        "D": [0.004 ** 2, 0.005 ** 2, 0.007 ** 2, 0.002 ** 2, 0.003 ** 2, 0.006 ** 2, 0.002 ** 2, 0.004 ** 2],
        "factor_means": [0.0003, 0.0001, 0.0],
        "regimes": [
            {"start": 0, "vols": [0.010, 0.004, 0.005],
             "corr": [[1.0, -0.3, 0.2], [-0.3, 1.0, -0.1], [0.2, -0.1, 1.0]]},
            {"start": 840, "vols": [0.020, 0.006, 0.008],
             "corr": [[1.0, 0.5, 0.4], [0.5, 1.0, 0.3], [0.4, 0.3, 1.0]]},
        ],
        "length": DEFAULT_LENGTH,
    },
}


def build_panel(name: str, seed: int, factors_dir: Path = sr.FACTORS_DIR) -> dict[str, Any]:
    """The export for Lab 3's prototype: one JSON-ready dict (decision 81(6), B2)."""
    if name not in PANELS:
        raise SyntheticError(f"panel {name!r} must be one of {sorted(PANELS)}")
    if not isinstance(seed, int) or seed < 0:
        raise SyntheticError("seed must be a non-negative integer")
    cfg = PANELS[name]
    T = cfg["length"]
    dates, _ = spy_market(T, factors_dir)                # SPY trading dates (decision 81(4)); returns not used
    covs = [factor_cov(g["corr"], g["vols"]) for g in cfg["regimes"]]
    out = panel(cfg["B"], covs, cfg["D"], T, seed, factor_means=cfg["factor_means"],
                regime_starts=[g["start"] for g in cfg["regimes"]])
    return {
        "name": name, "seed": seed, "generator_version": GENERATOR_VERSION, "panel_version": PANEL_VERSION,
        "provenance": "synthetic",
        "note": ("SYNTHETIC panel (MacroLab module D, decision 81): not real data. r_t = alpha + B (mu_F + f_t) + e_t, "
                 "f_t ~ N(0, Sigma_F of the regime), e_t ~ N(0, diag(D)); daily simple returns."),
        "assets": cfg["assets"], "factors": cfg["factors"], "parameters": copy.deepcopy(cfg),
        "dates": [d.isoformat() for d in dates],
        "regimes": [{"start": s["start"], "stop": s["stop"], "first_date": dates[s["start"]].isoformat(),
                     "last_date": dates[s["stop"] - 1].isoformat()} for s in out["segments"]],
        "truth": [s["truth"] for s in out["segments"]],
        "returns": [[round(float(x), 10) for x in row] for row in out["returns"]],
        "factor_paths": [[round(float(x), 10) for x in row] for row in out["factors"]],
    }


def panel_bytes(p: dict[str, Any]) -> bytes:
    """Compact rows (one per line for the two matrices), fixed key order, LF."""
    head = {k: v for k, v in p.items() if k not in ("returns", "factor_paths")}
    text = json.dumps(head, indent=1, ensure_ascii=True)[:-2]
    rows = lambda m: ",\n".join("  " + json.dumps(r) for r in m)
    text += f',\n "returns": [\n{rows(p["returns"])}\n ],\n "factor_paths": [\n{rows(p["factor_paths"])}\n ]\n}}'
    return (text + "\n").encode("utf-8")


def write_panel(name: str, seed: int, out_dir: Path | None = None) -> tuple[Path, bool]:
    """data/synthetic/panels/<name>-<seed>.json (git-ignored with data/synthetic/)."""
    out_dir = Path(out_dir or (sr.SYNTHETIC_DIR / "panels"))
    data = panel_bytes(build_panel(name, seed))
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{name}-{seed}.json"
    if path.exists() and path.read_bytes() == data:
        return path, False
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return path, True


# ---------------------------------------------------------------------------
# Reference values across machines (decision 81(3))
# ---------------------------------------------------------------------------

REFERENCE_PATH = sr.PROJECT_ROOT / "tests" / "fixtures" / "synthetic" / "reference.json"


def reference_values(n: int = 50, seed: int = 1) -> dict[str, Any]:
    """The first n unrounded values of each archetype (simulated driver) at the seed, for the cross-machine fixture."""
    return {"generator_version": GENERATOR_VERSION, "seed": seed, "n": n,
            "values": {a: [float(x) for x in simulate(a, seed, DEFAULT_LENGTH)["r"][:n]] for a in ARCHETYPES}}


# Decision 199(3): a synthetic monthly manager series, the monthly example of the tests (it replaced the removed design
# fixture). Seeded, deterministic, committed under tests/fixtures/synthetic/ (MANAGER_PATH); never real data.
MANAGER_SLUG = "synthetic-manager"
MANAGER = {"mean": 0.008, "vol": 0.04, "first_month": "2021-02", "last_month": "2026-10", "decimals": 4}
MANAGER_PATH = REFERENCE_PATH.parent / f"{MANAGER_SLUG}.json"


def manager_monthly(seed: int = 1, params: dict | None = None) -> dict[str, Any]:
    """Monthly returns r_t ~ N(mean, vol²) at month-ends, rounded to `decimals` (a published table's precision)."""
    p = {**MANAGER, **(params or {})}
    months = pd.period_range(p["first_month"], p["last_month"], freq="M")
    rng = np.random.Generator(np.random.PCG64(seed))
    draws = p["mean"] + p["vol"] * rng.standard_normal(len(months))
    dates = [m.to_timestamp(how="end").date() for m in months]
    params_text = ", ".join(f"{k} {p[k]}" for k in ("mean", "vol", "decimals"))
    return {
        "slug": MANAGER_SLUG,
        "name": f"Synthetic manager (monthly, seed {seed})",
        "track": "monthly",
        "frequency": "monthly",
        "vehicle": "synthetic",
        "returns_basis": "net_of_fees",
        "currency": "USD",
        "share_class": "n/a",
        "source": (f"SYNTHETIC: MacroLab module D, a monthly manager series, seed {seed}, normal returns; "
                   f"not real data"),
        "provenance": "synthetic",
        "retrieved_utc": f"{dates[-1].isoformat()}T00:00:00Z",
        "notes": (f"Synthetic monthly manager series (decision 199): independent normal monthly returns, "
                  f"{params_text}, at month-ends {dates[0]} to {dates[-1]}. Generated by code; not a fund."),
        "returns": [{"date": d.isoformat(), "r": round(float(r), p["decimals"])} for d, r in zip(dates, draws)],
        "synthetic": {"generator_version": GENERATOR_VERSION, "archetype": "manager-monthly", "seed": seed,
                      "params": copy.deepcopy(p), "length": len(dates),
                      "first_date": dates[0].isoformat(), "last_date": dates[-1].isoformat()},
    }
