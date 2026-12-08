"""Lab 3, L3-2a: factor exposures and the book's exposure (decision 119(4)-(6), (9); blueprint v1.1 L3-2).

    regress("NQ", window=252, freq="daily")          one instrument on the factor set
    book_exposure(holdings, ...)                      b_k = Σ_i n_i β_ik, and the variance split
    hypothetical(rows)                                119(9): rows -> USD notionals (contracts or USD)

Regressions (119(4)): the instrument's return in % (an excess return: futures as is; any other imported instrument minus
the per-period risk-free rate of Section 5, from Lab 1's loader) on the factor set, through Lab 1's engine
(`regression.ols_nw`: OLS with a constant, Newey-West standard errors with the Section 6 lag rule, VIFs). Dimson lags
(one lag of every factor, summed betas reported) only where the instrument's declared closing time zone differs from New
York; the 12 families and DXY are New York-traded and get none.
- Instrument-as-factor exclusion: ES leaves out Equity, CL leaves out Oil, GC leaves out Gold, DXY leaves out Dollar,
  each stated; NQ keeps Equity. 6E and 6B keep Dollar, with the 114(2)(h) note.
- The rank gate: the design matrix must have full column rank on the window, else a refusal naming the dependent
  factors; VIFs above 10 are flagged.
- Standardised beta = β × s(factor) (Section 6), in % of the instrument per one standard deviation of the factor.

Book exposure (119(6)): with n_i the signed USD notionals (118(3)) and β in % per unit, b_k = Σ_i n_i β_ik / 100 is USD
per 1% (price factors) or per 1 bp (rates factors). Variance per period: b′Σ_F b (factor part, Σ_F the factors'
covariance over the window) plus Σ_i (n_i σ(ε_i) / 100)² (residual part, treating residuals as uncorrelated, stated).
"""

from __future__ import annotations

import datetime as dt
import json
import math
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd

from . import factor_set as fs
from . import factors as lab1_factors            # Lab 1's loader: the Section 5 risk-free rate (DTB3)
from . import futures_calendar as fc
from . import instrument_import as ii
from . import regression
from . import risk
from . import series as sr

SELF_NOTE = "{key} is left out of its own factor ({factor}): the instrument is the factor's series (instrument-as-factor)"
EXACT_NOTE = "In book exposure and stress, {key} maps onto {factor} exactly (β = 1)"          # 120(1)
DXY_NOTE = ("the dollar factor contains this currency: euro ≈ 57.6% (6E) / pound ≈ 11.9% (6B) of DXY's weights; R² is "
            "overstated by construction (ICE Futures U.S., U.S. Dollar Index brochure)")
VIF_FLAG = 10.0
NY_TZ = "America/New_York"
RESID_NOTE = "the residual part treats the instruments' residuals as uncorrelated (stated)"
NO_POSITIONS = "No open positions"
HYP_LABEL = "hypothetical book, not your positions"
DXY_HYP_NOTE = "index, not a tradable contract"                                                   # 121(1)(b)
EXACT_ROW_NOTE = "{key} is the {factor} factor: it moves only through {factor}; for its link to other factors use Mode 2"


MAPPINGS_NOTE = ("The per-factor column is Mode 1's P&L for a +1% (or +1 bp) shock to that factor alone: an instrument "
                 "that is a factor (ES, CL, GC, DXY) contributes notional / 100 to its own factor and notional × β̃ / 100 "
                 "to every other (β̃ its regression with the own factor left out). The variance split and the book's "
                 "volatility keep the exact mapping (β = 1 on the own factor, 0 elsewhere): using β̃ there would count "
                 "the instrument's equity-related (own-factor-related) variance twice, once through the own factor and "
                 "again through the factors correlated with it (decision 133(4)).")


COLUMN_NOTE = ("{key} is the {factor} factor: its {factor} column is exact (notional / 100); its other columns use "
               "{key}'s regression with {factor} left out")                                        # 133(4)


def column_note(key: str) -> str:
    """133(4): what Book exposure's column does with an instrument that is a factor; "" for any other."""
    own = fs.FACTOR_SERIES.get(key)
    return COLUMN_NOTE.format(key=key, factor=fs.BY_KEY[own]["name"]) if own else ""


MODE2_EXACT_NOTE = "{key} is the {factor} factor: it follows {factor}'s move (the shock, or its implied move)"   # 139(5)(c)


def mode2_note(key: str) -> str:
    """Mode 2's note for an exact-mapped row (139(5)(c)); "" for any other instrument."""
    own = fs.FACTOR_SERIES.get(key)
    return MODE2_EXACT_NOTE.format(key=key, factor=fs.BY_KEY[own]["name"]) if own else ""


def exact_note(key: str) -> str:
    """132(1): the note on every exact-mapped row, from the instrument-as-factor table (120(1)); "" otherwise."""
    own = fs.FACTOR_SERIES.get(key)
    return EXACT_ROW_NOTE.format(key=key, factor=fs.BY_KEY[own]["name"]) if own else ""
UNIT = {"price": "% per %", "bp": "% per bp"}
B_UNIT = {"price": "USD per 1%", "bp": "USD per 1 bp"}


class ExposureError(ValueError):
    """A request exposure cannot answer (unknown series, rank-deficient design, too few rows). HTTP 400."""


# ---------------------------------------------------------------------------
# The instrument's returns
# ---------------------------------------------------------------------------

INSTRUMENT_FIELDS = ("slug", "name", "instrument_type", "series", "basis", "frequency", "currency", "close_tz",
                     "excess_return", "excess_note")


def instruments(base: Path | None = None) -> list[dict]:
    """The imported instruments (`data/instruments/*.json`, git-ignored) with their declared fields (§2.4), then
    (decision 197) the series imported on /import, read through `usable.series()`, the one list of usable series."""
    out = []
    for p in sorted(Path(base or ii.OUT_DIR).glob("*.json")):
        j = json.loads(p.read_text(encoding="utf-8"))
        out.append({k: j.get(k) for k in INSTRUMENT_FIELDS})
    if base is None:
        from . import imports, usable
        for u in usable.series(lab="risk"):
            if u["source"] == "import":
                j = imports.instrument(u["key"])
                out.append({k: j.get(k) for k in INSTRUMENT_FIELDS})
            elif u["source"] in ("built-in", "portfolio"):    # 202(4), 203(5): daily ETFs, funds, saved portfolios
                out.append({"slug": u["key"], "name": u["name"], "instrument_type": u["type"], "series": "return",
                            "basis": "total", "frequency": "daily", "currency": "USD", "close_tz": NY_TZ,
                            "excess_return": False, "excess_note": "return minus the per-period risk-free rate "
                            "(3-month T-bill, Section 5)"})
            elif u["source"] == "equity":                     # 198(2)(1): the Equity Lab's stocks
                out.append({"slug": u["key"], "name": u["name"], "instrument_type": "stock", "series": "return",
                            "basis": "total", "frequency": "daily", "currency": "USD", "close_tz": NY_TZ,
                            "excess_return": False, "excess_note": "return minus the per-period risk-free rate "
                            "(3-month T-bill, Section 5)"})
    return out


def series_list(inst_base: Path | None = None) -> list[dict]:
    fam = [{"key": k, "kind": "family", "close_tz": NY_TZ} for k in fc.ROOTS]
    return fam + [{"key": "DXY", "kind": "dxy", "close_tz": NY_TZ}] + \
        [{"key": i["slug"], "kind": "instrument", **i} for i in instruments(inst_base)]


def load_target(key: str, base: Path | None = None, inst_base: Path | None = None) -> tuple[pd.Series, dict]:
    """Decimal daily (excess) returns of a family, DXY or an imported instrument, and its description."""
    if key in fc.ROOTS or key == "DXY":
        s = risk.load_series(key, base)
        if s is None:
            raise ExposureError(f"{key} is not imported (run python -m macrolab.cli import-futures)")
        return s, {"key": key, "kind": "family" if key != "DXY" else "dxy", "close_tz": NY_TZ,
                   "excess": "futures return (already an excess return; no funding)" if key != "DXY" else
                   "index return (a factor series, not a traded instrument)"}
    from . import book_measures as _bm
    if inst_base is None and _bm.is_builtin(key):                  # 202(4): a built-in daily ETF or fund
        r = _bm.returns(key)
        desc = {"key": key, "kind": "instrument", "close_tz": NY_TZ, "declared": {
            "name": key.upper(), "instrument_type": "built-in", "series": "return", "basis": "total",
            "frequency": "daily", "currency": "USD", "close_tz": NY_TZ},
            "excess": "return minus the per-period risk-free rate (3-month T-bill, Section 5)"}
        rf = lab1_factors.risk_free_for(list(r.index), "daily")
        return r - np.asarray(rf, float), desc
    if key.startswith(sr.EQUITY_PREFIX) and inst_base is None:      # 198(2)(1): an Equity Lab stock
        from . import book_measures as bm
        r = bm.returns(key)
        if r is None:
            raise ExposureError(f"{key}: not stored on this machine (the Equity Lab)")
        desc = {"key": key, "kind": "instrument", "close_tz": NY_TZ, "declared": {
            "name": key[len(sr.EQUITY_PREFIX):].upper(), "instrument_type": "stock", "series": "return",
            "basis": "total", "frequency": "daily", "currency": "USD", "close_tz": NY_TZ},
            "excess": "return minus the per-period risk-free rate (3-month T-bill, Section 5)"}
        rf = lab1_factors.risk_free_for(list(r.index), "daily")
        return r - np.asarray(rf, float), desc
    p = Path(inst_base or ii.OUT_DIR) / f"{key}.json"
    if p.exists():
        j = json.loads(p.read_text(encoding="utf-8"))
    else:
        from . import imports                                # decision 197: a series imported on /import
        j = imports.instrument(key) if inst_base is None else None
        if j is None:
            raise ExposureError(f"unknown series {key!r} (a family, DXY, an instrument imported with "
                                "import-instrument, or a series imported on the Import data page)")
    if j.get("frequency") != "daily":
        raise ExposureError(f"{key}: {j.get('frequency')} series are not supported here (daily series only)")
    dates = j["dates"][1:] if j["series"] == "price" else j["dates"]
    r = pd.Series(j["returns"], index=pd.to_datetime(dates), dtype=float, name=key)
    desc = {"key": key, "kind": "instrument", "close_tz": j["close_tz"], "declared": {
        k: j.get(k) for k in ("name", "instrument_type", "series", "basis", "frequency", "currency", "close_tz")}}
    if j.get("excess_return"):
        desc["excess"] = "futures: already an excess return (no funding)"
        return r, desc
    rf = lab1_factors.risk_free_for(list(r.index), "daily")           # Section 5: DTB3, bond-equivalent, per day
    desc["excess"] = "return minus the per-period risk-free rate (3-month T-bill, Section 5)"
    return r - np.asarray(rf, float), desc


# ---------------------------------------------------------------------------
# The rank gate (119(4))
# ---------------------------------------------------------------------------

def rank_gate(X: pd.DataFrame, names: dict[str, str] | None = None) -> None:
    """Refuse a design without full column rank, naming the linearly dependent factors."""
    A = np.column_stack([np.ones(len(X)), X.to_numpy(float)])
    if A.shape[0] <= A.shape[1]:
        raise ExposureError(f"too few rows ({A.shape[0]}) for {A.shape[1] - 1} factors and a constant")
    scale = np.linalg.norm(A, axis=0)
    scale[scale == 0] = 1.0
    s, v = np.linalg.svd(A / scale, full_matrices=False)[1:]
    tol = s.max() * max(A.shape) * np.finfo(float).eps * 1e3
    if s.min() > tol:
        return
    null = v[-1]
    cols = ["constant"] + list(X.columns)
    dep = [cols[i] for i in range(len(cols)) if abs(null[i]) > 1e-6 and i > 0]
    nm = [(names or {}).get(c, c) for c in dep]
    raise ExposureError("the factors " + ", ".join(nm) + " are linearly dependent on this window (the design matrix "
                        "does not have full column rank); drop one of them")


# ---------------------------------------------------------------------------
# One instrument on the factors
# ---------------------------------------------------------------------------

NO_REGRESSOR = ("{key}: no factors left after leaving out its own factor ({factor}); choose at least one other "
                "factor; tick another factor to fit {key}")                       # 145(2)
OWN_NOT_IN_MODEL = "{key}'s own factor ({factor}) is not in the model: {key} is regressed on the chosen factors"
SECTION = "Regression model (exposures)"                                                         # 136(1)
NO_OTHER_AVAILABLE = "{key}: no other chosen factor is available for this window; its own column only"   # 138(7)
# 139(3): Mode 1's rule line when β̃ is empty (replaces "via <key>'s regression …")
NO_OTHER_RULE = "{key}: no other chosen factor is available for this window; only its own column ({factor}) moves"


def _symbol(col: str) -> str:
    """136 A5: the coefficient's symbol; a lag term gets _{t-1} (else _t)."""
    base_k = col.replace("_lag1", "")
    return fs.BY_KEY[base_k]["symbol"] + ("_{t-1}" if col.endswith("_lag1") else "_t")


def _names() -> dict:
    """Each regressor's name (and its Dimson lag's), for the active risk model (198(1))."""
    return {k: fs.BY_KEY[k]["name"] for k in fs.KEYS} | {f"{k}_lag1": f"{fs.BY_KEY[k]['name']} (lag 1)" for k in fs.KEYS}


def __getattr__(name):
    """SELF_EXCLUSION (119(4): the exposure table leaves the own factor out) and NAMES answer for the active model."""
    if name == "SELF_EXCLUSION":
        return fs.FACTOR_SERIES
    if name == "NAMES":
        return _names()
    raise AttributeError(name)


def restricted_keys(key: str, keys: list[str]) -> tuple[list[str], str | None]:
    """198(1)(4): under Market + sector a stock is regressed on the market and its own industry leg only, any other
    series on the market alone; the note says which (None under every other model)."""
    from . import risk_models as rm
    m = fs.active()
    if m.key != "sector":
        return keys, None
    leg = m.held_industry[key] if key in m.held_industry else rm.industry_of(key)
    allowed = {rm.MARKET_KEY} | ({leg} if leg else set())
    note = (f"{key}: the market and its own industry leg ({fs.BY_KEY[leg]['name']}) only" if leg and leg in keys
            else rm.NO_INDUSTRY.format(key=key) if rm.is_stock(key) else f"{key}: the market alone (not a stock)")
    return [k for k in keys if k in allowed], note


def design(key: str, window: int = risk.DEFAULT_WINDOW, freq: str = "daily", exclude_cl: bool = True, ranges=None,
           base: Path | None = None, inst_base: Path | None = None, levels=None, use=None) -> dict:
    """The regression's design, shared by `regress` and the regression plane (138(1)): the panel, the regressors
    (the chosen factors available for the window, minus the series' own factor when it is chosen; Dimson lags where
    the close differs from New York), y and the rank gate."""
    y_raw, desc = load_target(key, base, inst_base)
    p = fs.panel(window, freq, exclude_cl, ranges, extra={"__y": y_raw}, base=base, levels=levels, use=use)
    own = fs.FACTOR_SERIES.get(key)
    out_factor = own if own in p.use else None             # 136 A3: the own factor is left out only when chosen
    if p.late_extras:                                      # 114(2)(g): an instrument starting after the window
        raise ExposureError(p.late_extras[0]["reason"].replace("__y", key))
    keys = [k for k in p.keys if k != out_factor]          # 132(4): only the factors available for this window
    keys, restricted = restricted_keys(key, keys)           # 198(1)(4): Market + sector
    if not keys:
        if out_factor:
            raise ExposureError(NO_REGRESSOR.format(key=key, factor=fs.BY_KEY[out_factor]["name"]))
        raise ExposureError(f"{key}: none of the chosen factors is available for this window")
    df = p.data
    dimson = desc["close_tz"] != NY_TZ
    X = df[keys].copy()
    if dimson:
        for k in keys:
            X[f"{k}_lag1"] = df[k].shift(1)
        X = X.iloc[1:]
    y = df["__y"].loc[X.index].to_numpy(float)
    rank_gate(X, _names())
    return {"panel": p, "X": X, "y": y, "keys": keys, "own": own, "out_factor": out_factor, "desc": desc,
            "dimson": dimson, "restricted": restricted}


def regress(key: str, window: int = risk.DEFAULT_WINDOW, freq: str = "daily", exclude_cl: bool = True, ranges=None,
            base: Path | None = None, inst_base: Path | None = None, levels=None, use=None, av: str | None = None,
            points: bool = True, uni: bool = True) -> dict:
    """One instrument on the chosen factors (136; all seven when `use` is None), minus its own factor (119(4)).
    `av`: the regressor for the added-variable data (default: the largest |t|)."""
    d = design(key, window, freq, exclude_cl, ranges, base, inst_base, levels, use)
    p, X, y, keys, own, out_factor, desc, dimson = (d[k] for k in ("panel", "X", "y", "keys", "own", "out_factor",
                                                                    "desc", "dimson"))
    names = _names()
    fit = regression.ols_nw(y, X)
    sd = X.std(ddof=1)
    one = X.shape[1] == 1                                  # 136 A3: one regressor, no VIF ("—")
    rows = []
    for c in X.columns:
        base_k = c.replace("_lag1", "")
        f = fs.BY_KEY[base_k]
        vif = None if one else fit["vifs"][c]
        # 140(4): the regressor's own one-factor slope on the model's rows (same-day for a Dimson row's factor;
        # none on the lag row), with its Newey–West t.
        # Decision 212: `uni=False` (book exposure and stress, which read the multi-factor betas only) skips the
        # one-factor columns, so a book of 500 holdings does not fit 500 × k one-factor regressions.
        one_fit = None if (c.endswith("_lag1") or not uni) else regression.ols_nw(y, X[[c]])
        rows.append({"factor": c, "name": names[c], "unit": UNIT[f["kind"]], "beta": float(fit["params"][c]),
                     "se_nw": float(fit["se_nw"][c]), "t": float(fit["t_nw"][c]), "factor_sd": float(sd[c]),
                     "std_beta": float(fit["params"][c] * sd[c]), "vif": vif, "factor_mean": float(X[c].mean()),
                     "vif_flag": bool(vif is not None and vif > VIF_FLAG), "lag": 1 if c.endswith("_lag1") else 0,
                     "symbol": _symbol(c),
                     "beta_uni": None if one_fit is None else float(one_fit["params"][c]),
                     "t_uni": None if one_fit is None else float(one_fit["t_nw"][c])})
    summed = []
    if dimson:
        for k in keys:
            a, b = f"{k}", f"{k}_lag1"
            cov = fit["cov_nw"]
            se = math.sqrt(max(0.0, cov.loc[a, a] + cov.loc[b, b] + 2 * cov.loc[a, b]))
            est = float(fit["params"][a] + fit["params"][b])
            summed.append({"factor": k, "name": names[k], "beta": est, "se_nw": se, "t": est / se if se else None})
    notes = [u["reason"] for u in p.unavailable]
    if d.get("restricted"):
        notes.append(d["restricted"])
    if out_factor:
        notes.append(SELF_NOTE.format(key=key, factor=fs.BY_KEY[out_factor]["name"]))
        notes.append(EXACT_NOTE.format(key=key, factor=fs.BY_KEY[out_factor]["name"]))
    elif own:
        notes.append(OWN_NOT_IN_MODEL.format(key=key, factor=fs.BY_KEY[own]["name"]))
    if key in ("6E", "6B"):
        notes.append(DXY_NOTE)
    if dimson:
        notes.append(f"Dimson: one lag of every factor ({desc['close_tz']} closes differ from New York); summed betas shown")
    flagged = [r["name"] for r in rows if r["vif_flag"]]
    if flagged:
        notes.append(f"VIF above {VIF_FLAG:g}: {', '.join(flagged)}")
    P = risk.PERIODS[freq]
    a_est, a_se = float(fit["params"]["const"]), float(fit["se_nw"]["const"])
    out = {"key": key, "target": desc, "dependent": "instrument return in % (excess return)",
           "coefficients": rows, "dimson_sums": summed, "dimson": dimson,
           "alpha": a_est, "alpha_unit": "% per period",
           # 136 A4: α̂'s Newey–West s.e. and t, annualised arithmetically × P (Section 5)
           "alpha_se_nw": a_se, "alpha_t": a_est / a_se if a_se else None, "alpha_annual": a_est * P,
           "periods_per_year": P, "annualisation": f"annualised ×{P}", "alpha_symbol": "\\hat{\\alpha}",
           "r2": fit["r2"], "r2_adj": fit["r2_adj"], "n": fit["n"], "nw_lags": fit["lags"], "dof": fit["dof"],
           "resid_sd": math.sqrt(fit["resid_var"]), "factors_used": keys, "excluded_factor": out_factor,
           "own_factor": own, "own_in_model": bool(own and own in p.use),
           "vif_flag_above": VIF_FLAG, "notes": notes, "settings": p.echo(), "section": SECTION,
           # 136 A6: SST = Σ(y − ȳ)² total, SSR = Σ(ŷ − ȳ)² regression (explained), SSE = Σe² error (residual)
           "sst": fit["sst"], "ssr": fit["ssr"], "sse": fit["sse"],
           "sums_note": ("SST = Σ(y − ȳ)² (total) = SSR = Σ(ŷ − ȳ)² (regression, explained) + SSE = Σe² (error, "
                         "residual)"),
           "ybar": float(np.mean(y)), "_fit": fit}
    # 140(3): with one regressor in the model (two columns with its Dimson lag), the stability readout and the
    # influence line on the same-day one-factor fit on the model's rows.
    if len(keys) == 1:
        xs = X[keys[0]].to_numpy(float)
        out["stability"] = regression.stability(y, xs, None, freq)
        out["stability"]["basis"] = regression.SAME_DAY_NOTE if dimson else ""
        out["influence"] = regression.influence(y, xs, X.index, dimson)
    else:
        out["stability"] = out["influence"] = None
    if points:
        out.update(chart_data(X, y, fit, av))
    return out


def chart_data(X: pd.DataFrame, y: np.ndarray, fit: dict, av: str | None = None) -> dict:
    """136 A6: the points for the charts (date, y, ŷ, e, each regressor's value) and, with two or more regressors, the
    added-variable data for `av` (default: the regressor with the largest |t|), through Lab 1's
    `regression.partial_regression` (Frisch–Waugh–Lovell)."""
    fitted = np.asarray(fit["fitted"], float)
    pts = {"dates": [d.strftime("%Y-%m-%d") for d in X.index], "y": [float(v) for v in y],
           "yhat": [float(v) for v in fitted], "e": [float(v) for v in y - fitted],
           "x": {c: [float(v) for v in X[c]] for c in X.columns},
           "squares_all": len(y) <= regression.SQUARES_MAX_POINTS}
    out = {"points": pts, "added_variable": None}
    cols = list(X.columns)
    if len(cols) >= 2:
        col = av if av in cols else max(cols, key=lambda c: abs(float(fit["t_nw"][c])))
        pr = regression.partial_regression(y, X, col)
        name = fs.BY_KEY[col.replace("_lag1", "")]["name"] + (" (lag 1)" if col.endswith("_lag1") else "")
        out["added_variable"] = {
            "column": col, "name": name, "symbol": _symbol(col), "columns": cols,
            "names": {c: fs.BY_KEY[c.replace("_lag1", "")]["name"] + (" (lag 1)" if c.endswith("_lag1") else "")
                      for c in cols},
            "x": [float(v) for v in pr["e_x"]], "y": [float(v) for v in pr["e_y"]],
            "yhat": [float(pr["slope"] * v) for v in pr["e_x"]],
            "slope": pr["slope"], "beta_full": float(fit["params"][col]), "sse": pr["sse"],
            "sst_partial": pr["sst_partial"], "ssr_partial": pr["ssr_partial"], "partial_r2": pr["partial_r2"],
            "default": av not in cols}
    return out


def public(r: dict) -> dict:
    return {k: v for k, v in r.items() if not k.startswith("_")}


# ---------------------------------------------------------------------------
# Holdings: the real book or the hypothetical book (119(9))
# ---------------------------------------------------------------------------

def latest_price(family: str, base: Path | None = None) -> tuple[Decimal, str]:
    """The family's latest settled price: the last raw close of the import, with its date."""
    p = Path(base or risk.FUTURES_DIR) / f"{family}.json"
    if not p.exists():
        raise ExposureError(f"{family} is not imported (run python -m macrolab.cli import-futures)")
    j = json.loads(p.read_text(encoding="utf-8"))
    raw = j.get("raw") or j.get("close")
    return Decimal(str(raw[-1])), j["dates"][-1]


def parse_rows(items: list[str] | None) -> list[dict]:
    """`code:kind:side:size` (kind c = contracts, usd = USD notional, sh = shares, 198(2)(2)), e.g. MES:c:long:2,
    ZN:usd:short:100000, msft:sh:long:150."""
    rows = []
    for it in items or []:
        for part in [x for x in it.split(",") if x.strip()]:
            bits = part.strip().split(":")
            if len(bits) != 4:
                raise ExposureError(f"hypothetical row {part!r}: code:kind:side:size (kind c, sh or usd)")
            code, kind, side, size = bits
            if kind not in ("c", "usd", "sh") or side not in ("long", "short"):
                raise ExposureError(f"hypothetical row {part!r}: kind c, sh or usd, side long or short")
            try:
                n = Decimal(size)
            except Exception:
                raise ExposureError(f"hypothetical row {part!r}: size is not a number") from None
            if n <= 0:
                raise ExposureError(f"hypothetical row {part!r}: size must be positive (the side gives the sign)")
            rows.append({"code": code, "kind": kind, "side": side, "size": n})
    from . import scale_caps                                              # 210(2): a setting with a default
    try:
        scale_caps.holdings_check(len(rows))
    except ValueError as exc:
        raise ExposureError(str(exc)) from None
    return rows


def hypothetical(rows: list[dict], base: Path | None = None, inst_base: Path | None = None) -> dict:
    """119(9): each row's USD notional (contracts × multiplier × the family's latest settled price, or USD as typed),
    signed by side; no size cap or scale assumption."""
    out, notionals = [], {}
    for r in rows:
        sign = 1 if r["side"] == "long" else -1
        if r["kind"] == "sh":
            row, key, notional = _shares_row(r, sign)
        elif r["kind"] == "c" and r["code"].upper() not in fc.CONTRACTS:
            row, key, notional = _import_contracts_row(r, sign)
        elif r["kind"] == "c":
            try:
                c = fc.contract(r["code"])
            except fc.UnknownRoot as exc:
                raise ExposureError(str(exc)) from None
            if r["size"] != r["size"].to_integral_value():
                raise ExposureError(f"{r['code']}: contracts must be a whole number")
            price, date = latest_price(c["family"], base)
            notional = (sign * r["size"] * c["multiplier"] * price).quantize(Decimal("0.01"))
            key = c["family"]
            row = {"code": r["code"], "series": key, "side": r["side"], "contracts": int(r["size"]),
                   "multiplier": str(c["multiplier"]), "unit": c["unit"], "price": str(price), "price_date": date,
                   "notional_usd": float(notional), "notional_text": str(notional), "note": c["note"],
                   "source": c["source"]}
        else:
            key = fc.family(r["code"]) if r["code"] in fc.MICRO or r["code"] in fc.ROOTS else r["code"]
            if key not in fc.ROOTS and key != "DXY":
                if inst_base is None:
                    from . import book_measures as bm           # 198(2)(1): a ticker or identifier names its series
                    key = bm.resolve(key) or key
                load_target(key, base, inst_base)                       # an imported instrument must exist
            notional = (sign * r["size"]).quantize(Decimal("0.01"))
            row = {"code": r["code"], "series": key, "side": r["side"], "notional_usd": float(notional),
                   "notional_text": str(notional), "note": DXY_HYP_NOTE if key == "DXY" else ""}
        out.append(row)
        notionals[key] = notionals.get(key, 0.0) + float(notional)
    return {"rows": out, "notionals_usd": notionals, "label": HYP_LABEL}


def _priced(r: dict, sign: int, key: str, units: Decimal, per_unit: Decimal, price: float, date: str,
            extra: dict) -> tuple[dict, str, Decimal]:
    from . import book_measures as bm
    p = Decimal(repr(price))
    notional = (sign * units * per_unit * p).quantize(Decimal("0.01"))
    row = {"code": r["code"], "series": key, "side": r["side"], "price": str(p), "price_date": date,
           "stale": bm.stale(date), "notional_usd": float(notional), "notional_text": str(notional), "note": "",
           **extra}
    if row["stale"]:
        row["note"] = f"stale: the last stored close is {date} (more than {bm.STALE_DAYS} days old)"
    return row, key, notional


def _shares_row(r: dict, sign: int) -> tuple[dict, str, Decimal]:
    """198(2)(2): shares × the series' last stored close; refused for a series holding returns only."""
    from . import book_measures as bm
    key = bm.resolve(r["code"])
    if key is None or key in fc.ROOTS or key == "DXY":
        raise ExposureError(f"{r['code']}: shares need an Equity Lab stock or an imported price series")
    lc = bm.last_close(key)
    if lc is None:
        raise ExposureError(f"{r['code']}: {bm.RETURNS_ONLY}")
    if r["size"] != r["size"].to_integral_value() and not bm.FRACTIONAL.get():
        raise ExposureError(bm.WHOLE_SHARES.format(code=r["code"]))
    return _priced(r, sign, key, r["size"], Decimal(1), lc[0], lc[1], {"shares": float(r["size"])})


def _import_contracts_row(r: dict, sign: int) -> tuple[dict, str, Decimal]:
    """198(2)(3): an imported futures series: contracts × the import's multiplier × its last close."""
    from . import book_measures as bm
    key = bm.resolve(r["code"])
    if key is None:
        raise ExposureError(f"{r['code']}: not a contract code (the contract table) or an imported futures series")
    rec = bm._import_record(key) if key.startswith(sr.IMPORT_PREFIX) else None
    if not rec or rec.get("type") != "futures" or not rec.get("multiplier"):
        raise ExposureError(f"{r['code']}: contracts need a futures import with a multiplier; enter it in dollars "
                            "(usd) or shares")
    if r["size"] != r["size"].to_integral_value():
        raise ExposureError(f"{r['code']}: contracts must be a whole number")
    lc = bm.last_close(key)
    if lc is None:
        raise ExposureError(f"{r['code']}: {bm.RETURNS_ONLY}")
    return _priced(r, sign, key, r["size"], Decimal(repr(float(rec["multiplier"]))), lc[0], lc[1],
                   {"contracts": int(r["size"]), "multiplier": str(rec["multiplier"])})


# ---------------------------------------------------------------------------
# The book's exposure (119(6))
# ---------------------------------------------------------------------------

BARS_UNIT = "% of account per 1 standard deviation of the factor"                         # 134(2)
BARS_NO_DENOMINATOR = "No account value: the bars need one (enter a hypothetical account value)"


# 145(4): the factor family an instrument's gross notional counts towards (the factor its series moves with most
# directly); an imported instrument counts as "Other".
GROSS_FAMILY = {"ES": "Equity", "NQ": "Equity", "CL": "Oil", "GC": "Gold", "6E": "Dollar (FX)", "6B": "Dollar (FX)",
                "DXY": "Dollar (FX)", **{r: "Rates (Treasuries)" for r in ("ZT", "ZF", "ZN", "TN", "ZB", "UB")}}
GROSS_ORDER = ("Equity", "Rates (Treasuries)", "Dollar (FX)", "Oil", "Gold", "Other")


def gross_exposure(notionals: dict[str, float], denominator: float | None) -> dict:
    """145(4): the sum of |USD notional| per factor family, and as a multiple of the account value (x) when known."""
    tot: dict[str, float] = {}
    for k, n in (notionals or {}).items():
        fam = GROSS_FAMILY.get(k, "Other")
        tot[fam] = tot.get(fam, 0.0) + abs(float(n))
    rows = [{"family": f, "gross_usd": tot[f], "multiple": (tot[f] / denominator) if denominator else None}
            for f in GROSS_ORDER if f in tot]
    g = sum(tot.values())
    return {"rows": rows, "total_usd": g, "total_multiple": (g / denominator) if denominator else None,
            "denominator_usd": denominator}


def factor_bars(b: list[dict], sd: dict[str, float], denominator: float | None) -> dict:
    """134(2): the account's % move per 1 s.d. move of each factor, bar_k = b_k × s.d._k / denominator × 100, with b_k
    Book exposure's column (USD per 1% or per 1 bp, 133(4)) and s.d._k the factor's standard deviation on the factor
    panel's window (in % or bp per period)."""
    if not denominator:
        return {"bars": [], "unit": BARS_UNIT, "message": BARS_NO_DENOMINATOR}
    return {"bars": [{"factor": x["factor"], "name": x["name"], "sd": float(sd[x["factor"]]),
                      "pct": float(x["b_usd"] * sd[x["factor"]] / denominator * 100)} for x in b],
            "unit": BARS_UNIT, "denominator_usd": float(denominator), "message": ""}


def book_exposure(notionals: dict[str, float], window: int = risk.DEFAULT_WINDOW, freq: str = "daily",
                  exclude_cl: bool = True, ranges=None, base: Path | None = None, inst_base: Path | None = None,
                  levels=None, denominator: float | None = None, denominator_label: str | None = None,
                  use=None) -> dict:
    if not notionals:
        return {"no_positions": NO_POSITIONS, "b": [], "split": None}
    eff, young = effective_book(notionals, window, freq, exclude_cl, ranges, base, inst_base, levels, use)
    p = fs.panel(window, freq, exclude_cl, ranges, base=base, levels=levels, use=use)
    keys = p.keys                                          # 132(4): the factors available for this window
    cov_f = p.data[keys].cov(ddof=1)
    from . import stress as st
    b = np.zeros(len(keys))          # the variance split's mapping: exact on the own factor (120(1))
    col = np.zeros(len(keys))        # the column: Mode 1 per unit single-factor shock (133(4))
    resid = 0.0
    for k, n in notionals.items():
        coefs, resid_sd = eff[k]["betas"], eff[k]["resid_sd"]
        b += np.array([n * coefs.get(f, 0.0) / 100 for f in keys])
        col += np.array([n * st.column_beta(eff[k], f) / 100 for f in keys])
        resid += (n * resid_sd / 100) ** 2                    # 0 for an instrument that is a factor's series (120(1))
    factor_var = float(b @ cov_f.to_numpy() @ b)
    total = factor_var + resid
    ann = risk.PERIODS[freq]
    bcol = [{"factor": f, "name": fs.BY_KEY[f]["name"], "b_usd": float(col[i])} for i, f in enumerate(keys)]
    sd = p.data[keys].std(ddof=1)
    bars = factor_bars(bcol, {k: float(sd[k]) for k in keys}, denominator)
    bars["denominator_label"] = denominator_label
    bars["unavailable"] = [u["reason"] for u in p.unavailable]       # named, not drawn (134(2))
    return {"no_positions": "", "notionals_usd": notionals, "factor_bars": bars,
            "b": [{"factor": f, "name": fs.BY_KEY[f]["name"], "unit": B_UNIT[fs.BY_KEY[f]["kind"]],
                   "b_usd": float(col[i]), "b_var_usd": float(b[i])}
                  for i, f in enumerate(keys)], "unavailable": p.unavailable, "mappings_note": MAPPINGS_NOTE,
            "young": young, "young_label": young_label(young),
            "split": {"factor_var_usd2": factor_var, "resid_var_usd2": resid, "total_var_usd2": total,
                      "factor_share": factor_var / total if total else None, "resid_share": resid / total if total else None,
                      "sigma_period_usd": math.sqrt(total), "sigma_annual_usd": math.sqrt(total * ann),
                      "annualisation": f"× √{ann} ({freq})", "note": RESID_NOTE},
            "per_instrument": {k: {"r2": e["r2"], "n": e["n"], "exact": e["exact"], "basis": e["basis"],
                                   "note": (e.get("tilde_note") or column_note(k)) if e["exact"] else ""}
                               for k, e in eff.items()},
            "settings": p.echo()}


# ---------------------------------------------------------------------------
# The holdings a request runs on: the hypothetical book (119(6), (9); register 13.58)
# ---------------------------------------------------------------------------

def holdings(hyp_items: list[str] | None = None, hyp_account: float | None = None, base: Path | None = None,
             inst_base: Path | None = None) -> dict:
    """The USD notionals and the % denominator: the hypothetical book when rows are given (119(9)); else no book
    (AI Systems register 13.58: RiskVector's state file is no longer read), with NO_BOOK's sentence."""
    rows = parse_rows(hyp_items)
    if rows:
        h = hypothetical(rows, base, inst_base)
        return {"source": "hypothetical", "label": HYP_LABEL, "rows": h["rows"], "notionals_usd": h["notionals_usd"],
                "book": risk.active_book(len(rows)),
                "prefill_usd": hyp_account, "prefill_label": risk.HYP_DENOM_LABEL if hyp_account else None,
                "message": ""}
    return {"source": "none", "label": "", "rows": [], "notionals_usd": {}, "prefill_usd": None,
            "book": risk.active_book(0), "prefill_label": None, "message": risk.NO_BOOK}


LATE = "excluded from this window"


def effective_book(notionals, window=risk.DEFAULT_WINDOW, freq="daily", exclude_cl=True, ranges=None, base=None,
                   inst_base=None, levels=None, use=None) -> tuple[dict, list[dict]]:
    """Each holding's exposure (`effective`); 202(3): a holding whose history starts after the window's start is fitted
    on its own history to the window's end (the rule of episodes.model_exposure), and listed in `young`."""
    eff, young = {}, []
    end = None
    for k in notionals:
        try:
            eff[k] = effective(k, window, freq, exclude_cl, ranges, base, inst_base, levels, use)
        except ExposureError as exc:
            if LATE not in str(exc):
                raise
            s = risk.load_series(k, base) if k in fc.ROOTS or k == "DXY" else load_target(k, base, inst_base)[0]
            first = s.dropna().index.min().date()
            if end is None:
                p = fs.panel(window, freq, exclude_cl, ranges, base=base, levels=levels, use=use)
                end = p.data.index.max().date() if len(p.data) else None
            wk = risk.Window(days=None, start=first, end=end)
            eff[k] = effective(k, wk, freq, exclude_cl, ranges, base, inst_base, levels, use)
            young.append({"key": k, "first_date": first.isoformat()})
    return eff, young


def young_label(young: list[dict]) -> str:
    """The risk fallback's label (198(4)(2)) for the holdings fitted on their own history; "" when none."""
    if not young:
        return ""
    from . import episodes
    return episodes.MODEL_BASED.format(model=fs.active().name,
                                       holdings=", ".join(f"{y['key']} starts {y['first_date']}" for y in young))


def effective(key: str, window: int = risk.DEFAULT_WINDOW, freq: str = "daily", exclude_cl: bool = True,
              ranges=None, base: Path | None = None, inst_base: Path | None = None, levels=None, use=None) -> dict:
    """An instrument's exposure as book exposure and stress use it (120(1)): an instrument whose series is a factor's
    series maps onto that factor exactly (β = 1 on it, 0 on every other factor, residual 0) when that factor is in the
    model (136 A3); any other instrument, or one whose own factor is not chosen, uses its regression on the chosen
    factors."""
    chosen = fs.normalise_use(use)
    own = fs.FACTOR_SERIES.get(key)
    if own and own in chosen:
        # 133(1): beside the exact mapping, the Exposures-table regression with the own factor left out (β̃), used by
        # Mode 1 and Book exposure's column when the own factor is not shocked. 136 A3: empty when no other factor is
        # chosen (the own column only).
        tilde_note = ""
        if len(chosen) > 1:
            try:
                r = regress(key, window, freq, exclude_cl, ranges, base, inst_base, levels, use=chosen, points=False,
                    uni=False)
                tilde, tilde_t, tilde_crit = betas_of(r), t_of(r), t_crit(r)
            except ExposureError as exc:
                # 138(7): no other chosen factor is available for this window: the own column only (the book's
                # answers stand); any other refusal (an instrument starting after the window) is still raised.
                if str(exc) != NO_REGRESSOR.format(key=key, factor=fs.BY_KEY[own]["name"]):
                    raise
                r, tilde, tilde_t, tilde_crit = None, {}, {}, None
                tilde_note = NO_OTHER_AVAILABLE.format(key=key)
        else:
            r, tilde, tilde_t, tilde_crit = None, {}, {}, None
        return {"betas": {own: 1.0}, "resid_sd": 0.0, "exact": True, "r2": 1.0, "n": None, "excluded_factor": None,
                "own": own, "tilde": tilde, "tilde_t": tilde_t, "tilde_crit": tilde_crit, "tilde_note": tilde_note,
                "basis": EXACT_NOTE.format(key=key, factor=fs.BY_KEY[own]["name"]), "regression": r}
    r = regress(key, window, freq, exclude_cl, ranges, base, inst_base, levels, use=chosen, points=False,
                    uni=False)
    basis = f"regression on the factor set (R² {r['r2']:.3f}, N {r['n']})"
    if own:
        basis = OWN_NOT_IN_MODEL.format(key=key, factor=fs.BY_KEY[own]["name"]) + f" (R² {r['r2']:.3f}, N {r['n']})"
    return {"betas": betas_of(r), "t": t_of(r), "crit": t_crit(r), "resid_sd": r["resid_sd"], "exact": False,
            "r2": r["r2"], "n": r["n"], "own": None,
            "excluded_factor": r["excluded_factor"], "basis": basis, "regression": r}


def betas_of(r: dict) -> dict[str, float]:
    """An instrument's betas per factor (lag 0; Dimson summed where it applies), 0 for a factor left out."""
    b = {c["factor"]: c["beta"] for c in r["coefficients"] if c["lag"] == 0}
    for s in r["dimson_sums"]:
        b[s["factor"]] = s["beta"]
    return b


def t_of(r: dict) -> dict[str, float | None]:
    """The Newey–West t-statistic of each beta in `betas_of` (the summed beta's t where Dimson applies)."""
    t = {c["factor"]: c.get("t") for c in r["coefficients"] if c["lag"] == 0}
    for s in r["dimson_sums"]:
        t[s["factor"]] = s.get("t")
    return t


SIG_LEVEL = 0.05                     # 133(3): the 95% two-sided interval of Section 6 (Milestone 5 decision 4)


def t_crit(r: dict) -> float | None:
    """Section 6's significance convention (Milestone 5 decision 4): t-distribution with T − k − 1 degrees of freedom,
    two-sided 5%; |t| below it means the 95% interval crosses zero ("not significant at 5%")."""
    from scipy.stats import t as tdist
    dof = (r.get("_fit") or {}).get("dof")
    return float(tdist.ppf(1 - SIG_LEVEL / 2, dof)) if dof else None
