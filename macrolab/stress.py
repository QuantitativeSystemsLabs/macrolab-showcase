"""Lab 3, L3-2a: stress, three modes (decisions 103(1), 113(3)(d), 119(7); blueprint v1.1 L3-2).

Every result is in USD and in % of a denominator (the 118(3) denominator, the hypothetical account value, or an entered
account value, each labelled), and every result is labelled "scenario, not a forecast". Units: factor shocks in the
factor's unit (% for price factors, bp for rates factors); betas in % of the instrument per unit; n the signed USD
notionals.

- Mode 1, one factor shocked, others held at zero: P&L_i = n_i β_ik s / 100. "partial effect from in-sample regression
  betas (ceteris paribus)".
- Mode 2, conditional mean: E[F_j | F_k = s] = (Σ_F,jk / Σ_F,kk) s, Σ_F the factors' covariance over the window;
  P&L_i = n_i Σ_j β_ij E[F_j] / 100; every factor's implied move shown. "conditional mean (statistical association),
  not causation".
- Mode 3, stressed covariance on the instruments: Σ = D C D; D' = m D (one multiplier, or one per series);
  C' = (1 − λ) C + λ R*, R* with 1 on the diagonal and ρ* off it; C' repaired to positive semi-definite by eigenvalue
  clipping and unit-diagonal rescaling; σ_$ = √(n′Σ'n) per period, annualised (× √252 daily, × √52 weekly); parametric
  VaR and ES (normal, mean 0) at 95% and 99% for one period; σ as % of the denominator.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from . import factor_set as fs
from . import risk

MACRO_STRESS_PRESETS = {"equity": -10.0, "real_yield": 50.0, "breakeven": -25.0, "slope": 25.0, "dollar": 3.0,
                  "oil": -20.0, "gold": -5.0}
MODE3_DEFAULTS = {"m": 1.5, "lam": 0.5, "rho": 0.8}


def _presets() -> dict:
    """The active risk model's stress presets (198(1)(7)); Macro's own under Macro."""
    m = fs.active()
    return MACRO_STRESS_PRESETS if m.is_macro else m.presets


def __getattr__(name):
    if name == "STRESS_PRESETS":
        return _presets()
    raise AttributeError(name)
SCENARIO = "scenario, not a forecast"
MODE1_EXACT_NOTE = ("an instrument that is a factor moves exactly with its own factor when that factor is shocked, "
                    "otherwise through its regression on the other factors (decision 133)")         # 121(1)(a), 133(1)
MODE_LABEL = {1: "partial effect from in-sample regression betas (ceteris paribus); " + MODE1_EXACT_NOTE,
              2: "conditional mean (statistical association), not causation",
              3: "stressed covariance (volatilities × m, correlations moved toward ρ* by λ)"}
REPAIR_METHOD = "eigenvalue clipping and unit-diagonal rescaling"
PSD_TOL = -1e-12


class StressError(ValueError):
    """A stress request that cannot be answered (bad mode, factor or parameter). HTTP 400."""


# ---------------------------------------------------------------------------
# The repair (B2)
# ---------------------------------------------------------------------------

def psd_repair(C: np.ndarray) -> tuple[np.ndarray, dict]:
    """A correlation-like matrix made positive semi-definite: eigen-decompose, clip eigenvalues below 0 to 0, rebuild,
    rescale to a unit diagonal. An input that is already positive semi-definite is returned unchanged."""
    C = np.asarray(C, float)
    S = (C + C.T) / 2
    w, V = np.linalg.eigh(S)
    info = {"min_eigenvalue_before": float(w.min()), "clipped": int((w < 0).sum()), "method": REPAIR_METHOD}
    if w.min() >= PSD_TOL:
        info["repaired"] = False
        return C.copy(), info
    w = np.clip(w, 0, None)
    R = (V * w) @ V.T
    d = np.sqrt(np.clip(np.diag(R), 1e-300, None))
    R = R / np.outer(d, d)
    R = (R + R.T) / 2
    np.fill_diagonal(R, 1.0)
    info.update({"repaired": True, "min_eigenvalue_after": float(np.linalg.eigvalsh(R).min())})
    return R, info


def stressed_correlation(C: np.ndarray, lam: float, rho: float) -> np.ndarray:
    """C' = (1 − λ) C + λ R*, R* with 1 on the diagonal and ρ* off it."""
    if not 0 <= lam <= 1:
        raise StressError("λ must be between 0 and 1")
    if not -1 <= rho <= 1:
        raise StressError("ρ* must be between −1 and 1")
    k = C.shape[0]
    Rs = np.full((k, k), rho)
    np.fill_diagonal(Rs, 1.0)
    return (1 - lam) * np.asarray(C, float) + lam * Rs


# ---------------------------------------------------------------------------
# Modes 1 and 2 (betas from exposure.regress)
# ---------------------------------------------------------------------------

def _check_factor(factor: str) -> None:
    if factor not in fs.KEYS:
        raise StressError(f"unknown factor {factor!r} ({', '.join(fs.KEYS)})")


def mode1(betas: dict[str, dict[str, float]], notionals: dict[str, float], factor: str, shock: float) -> dict:
    """P&L_i = n_i β_ik s / 100 (USD)."""
    _check_factor(factor)
    rows = [{"series": k, "notional_usd": n, "beta": betas[k].get(factor, 0.0),
             "pnl_usd": n * betas[k].get(factor, 0.0) * shock / 100} for k, n in notionals.items()]
    return {"factor": factor, "shock": shock, "unit": fs.BY_KEY[factor]["unit"].replace("Δ ", ""), "rows": rows,
            "total_usd": float(sum(r["pnl_usd"] for r in rows))}


def implied_moves(cov_f: pd.DataFrame, factor: str, shock: float) -> dict[str, float]:
    """E[F_j | F_k = s] = (Σ_F,jk / Σ_F,kk) s; the shocked factor gives s itself."""
    _check_factor(factor)
    kk = float(cov_f.loc[factor, factor])
    if kk <= 0:
        raise StressError(f"{factor} has no variance on this window")
    out = {j: float(cov_f.loc[j, factor]) / kk * shock for j in cov_f.columns}
    out[factor] = float(shock)
    return out


def _signed(x: float, digits: int) -> str:
    t = f"{abs(x):.{digits}f}"
    if float(t) == 0:
        return t
    return ("−" if x < 0 else "+") + t


def move_basis(cov_f: pd.DataFrame, factor: str, shock: float, window: int | None = None, n: int | None = None,
               freq: str = "daily") -> dict[str, dict]:
    """120(2): each implied move's basis: the slope Σ_F,jk / Σ_F,kk, the correlation with the shocked factor, the
    window and N, as one line ("Oil +14.93% (slope −1.49 on Equity; correlation −0.39; 252 days, N = 235)")."""
    moves = implied_moves(cov_f, factor, shock)
    kk = float(cov_f.loc[factor, factor])
    w = risk.as_window(window) if window else None
    span = ("the window" if w is None else f"{w.label()}{', weekly' if freq == 'weekly' else ''}" if w.is_range else
            f"{w.days} {'days' if freq == 'daily' else 'trading days, weekly'}")
    out = {}
    for j, mv in moves.items():
        jj = float(cov_f.loc[j, j])
        slope = float(cov_f.loc[j, factor]) / kk
        corr = float(cov_f.loc[j, factor]) / math.sqrt(jj * kk) if jj > 0 else float("nan")
        unit = "bp" if fs.BY_KEY[j]["kind"] == "bp" else "%"
        sep = " " if unit == "bp" else ""
        if j == factor:
            text = f"{fs.BY_KEY[j]['name']} {_signed(mv, 2)}{sep}{unit} (the shock)"
        else:
            text = (f"{fs.BY_KEY[j]['name']} {_signed(mv, 2)}{sep}{unit} (slope {_signed(slope, 2)} on "
                    f"{fs.BY_KEY[factor]['name']}; correlation {_signed(corr, 2)}; {span}, N = {n})")
        out[j] = {"move": mv, "slope": slope, "correlation": corr, "text": text}
    return out


def mode2(betas: dict[str, dict[str, float]], notionals: dict[str, float], cov_f: pd.DataFrame, factor: str,
          shock: float, window: int | None = None, n: int | None = None, freq: str = "daily") -> dict:
    moves = implied_moves(cov_f, factor, shock)
    basis = move_basis(cov_f, factor, shock, window, n, freq)
    rows = []
    for k, n in notionals.items():
        pnl = n * sum(betas[k].get(j, 0.0) * moves[j] for j in moves) / 100
        rows.append({"series": k, "notional_usd": n, "pnl_usd": pnl})
    return {"factor": factor, "shock": shock, "implied_moves": [
        {"factor": j, "name": fs.BY_KEY[j]["name"], "unit": fs.BY_KEY[j]["unit"].replace("Δ ", ""), "move": v,
         "slope": basis[j]["slope"], "correlation": basis[j]["correlation"], "basis": basis[j]["text"]}
        for j, v in moves.items()], "rows": rows, "total_usd": float(sum(r["pnl_usd"] for r in rows)),
        "window": window, "n": n}


# ---------------------------------------------------------------------------
# Several shocked factors at once (decision 128 B2)
# ---------------------------------------------------------------------------

COND_MAX = 1e8
NONE_SHOCKED = "none"                                               # 132(3): `shocks=none`
NO_SHOCK = "No shock selected"
PLAUS_UNIT = {"daily": "daily", "weekly": "weekly"}


def _check_shocks(shocks: dict[str, float]) -> None:
    if not shocks:
        raise StressError("pick at least one factor to shock")
    for k in shocks:
        _check_factor(k)


RULE_EXACT = "exact"
RULE_LEFT_OUT = "regression_own_left_out"
RULE_REGRESSION = "regression"
RULE_TEXT = {RULE_EXACT: "exact: {key} is the {factor} factor",
             RULE_LEFT_OUT: "via {key}'s regression on the other factors ({factor} left out)"}
MODE1_RULE_NOTE = ("An instrument that is a factor (ES Equity, CL Oil, GC Gold, DXY Dollar) moves exactly with its own "
                   "factor when that factor is shocked, and the other shocks then add nothing to it (no double counting); "
                   "when its own factor is not shocked, it moves through its regression on the other factors (own factor "
                   "left out, the Regression model table). One discontinuity follows: adding the own factor to the shocked set, "
                   "however small its shock, switches that row to the exact rule and drops the other shocks' contribution "
                   "for that row (decision 133(1)).")
SIG_TEXT = "not significant at 5%"
NOT_IN_MODEL = "{name} is not in the model; add it to the factor set to shock it"                  # 136 A3


def mode1_rule(e: dict | None, shocks: dict[str, float]) -> tuple[str, dict[str, dict]]:
    """133(1): the rule and the betas a Mode 1 row uses. `e` is `exposure.effective`'s answer (None: plain betas).
    Returns (rule, {factor: {"beta", "t", "crit", "exact"}}) for the shocked factors that move the row."""
    own = (e or {}).get("own")
    if own and own in shocks:
        return RULE_EXACT, {own: {"beta": 1.0, "t": None, "crit": None, "exact": True}}
    if own:
        b, t, c = e.get("tilde") or {}, e.get("tilde_t") or {}, e.get("tilde_crit")
        return RULE_LEFT_OUT, {f: {"beta": b.get(f, 0.0), "t": t.get(f), "crit": c, "exact": False} for f in shocks}
    b, t, c = (e or {}).get("betas") or {}, (e or {}).get("t") or {}, (e or {}).get("crit")
    return RULE_REGRESSION, {f: {"beta": b.get(f, 0.0), "t": t.get(f), "crit": c, "exact": False} for f in shocks}


def column_beta(e: dict, factor: str) -> float:
    """Book exposure's per-factor column (133(4)): Mode 1's beta for a shock to `factor` alone."""
    return mode1_rule(e, {factor: 1.0})[1].get(factor, {"beta": 0.0})["beta"]


def _rule_text(rule: str, key: str, own: str, e: dict) -> str:
    """The Mode 1 row's rule line; 139(3): with β̃ empty (no other chosen factor available for the window) the line is
    replaced by "<key>: … only its own column (<Factor>) moves"."""
    from . import exposure as ex
    name = fs.BY_KEY[own]["name"]
    if rule == RULE_LEFT_OUT and e.get("tilde_note"):
        return ex.NO_OTHER_RULE.format(key=key, factor=name)
    return RULE_TEXT[rule].format(key=key, factor=name)


def mode1_multi(betas: dict[str, dict[str, float]], notionals: dict[str, float], shocks: dict[str, float],
                eff: dict[str, dict] | None = None) -> dict:
    """P&L_i = n_i Σ_{k shocked} β_ik s_k / 100; the other factors held at zero. With `eff` (exposure.effective per
    instrument), 133(1): an exact-mapped instrument whose own factor is shocked gives n_i s_own / 100 exactly; one whose
    own factor is not shocked moves through β̃ (its regression with the own factor left out). Each row carries its
    rule and, per shocked factor, the beta and Newey–West t used."""
    _check_shocks(shocks)
    rows = []
    for k, n in notionals.items():
        e = (eff or {}).get(k) or {"betas": betas[k]}
        rule, used = mode1_rule(e, shocks)
        parts = {f: n * (used[f]["beta"] if f in used else 0.0) * s / 100 for f, s in shocks.items()}
        own = e.get("own")
        beta_used = []
        for f in shocks:
            if f not in used:
                continue
            u = used[f]
            sig = None if u["exact"] or u["t"] is None or u["crit"] is None else abs(u["t"]) >= u["crit"]
            beta_used.append({"factor": f, "name": fs.BY_KEY[f]["name"], "unit": fs.BY_KEY[f]["unit"].replace("Δ ", ""),
                              "beta": u["beta"], "t": u["t"], "crit": u["crit"], "exact": u["exact"],
                              "significant": sig})
        rows.append({"series": k, "notional_usd": n, "pnl_usd": float(sum(parts.values())), "by_factor": parts,
                     "rule": rule, "beta_used": beta_used,
                     "rule_text": _rule_text(rule, k, own, e) if own else ""})
    return {"shocked_factors": list(shocks), "shocks": dict(shocks), "rows": rows,
            "total_usd": float(sum(r["pnl_usd"] for r in rows)), "rule_note": MODE1_RULE_NOTE}


def conditional(cov_f: pd.DataFrame, shocks: dict[str, float]) -> dict:
    """The multivariate conditional mean E[F_o | F_S = s] = Σ_oS Σ_SS⁻¹ s for every factor (the shocked ones give s),
    the coefficient rows Σ_oS Σ_SS⁻¹, and the plausibility d = √(s′ Σ_SS⁻¹ s) with P(χ²_k > d²). Refused, naming the
    factors, when Σ_SS is not well-conditioned (condition number above 1e8)."""
    from scipy.stats import chi2
    _check_shocks(shocks)
    S = list(shocks)
    s = np.array([shocks[k] for k in S], float)
    Sss = cov_f.loc[S, S].to_numpy(float)
    if np.any(np.diag(Sss) <= 0):
        raise StressError("the factors " + ", ".join(fs.BY_KEY[k]["name"] for k in S) + " have no variance on this window")
    cond = float(np.linalg.cond(Sss))
    if not np.isfinite(cond) or cond > COND_MAX:
        raise StressError("the shocked factors " + ", ".join(fs.BY_KEY[k]["name"] for k in S) + " are too closely "
                          f"related on this window to be shocked together (condition number {cond:.3g}, above 1e8); "
                          "shock fewer of them")
    inv = np.linalg.inv(Sss)
    coef = cov_f.loc[:, S].to_numpy(float) @ inv                     # rows: every factor; columns: the shocked ones
    moves = coef @ s
    out_moves, out_coef = {}, {}
    for i, j in enumerate(cov_f.columns):
        out_moves[j] = float(shocks[j]) if j in shocks else float(moves[i])
        out_coef[j] = {k: (1.0 if k == j else 0.0) if j in shocks else float(coef[i, c]) for c, k in enumerate(S)}
    d2 = float(s @ inv @ s)
    d = math.sqrt(max(0.0, d2))
    return {"moves": out_moves, "coefficients": out_coef, "condition_number": cond,
            "plausibility": {"d": d, "k": len(S), "p_exceed": float(chi2.sf(d2, len(S))),
                             "unit": "joint standard deviations of the window's factor moves",
                             "horizon": horizon(d2)}}


HORIZON_NOTE = ("√h scaling assumes independent daily moves; trending (autocorrelated) moves make a multi-day stress "
                "more plausible than this reading.")


def horizon(d2: float) -> dict:
    """Decision 130(1): the number of periods h = ⌈d²/4⌉ over which the shock is a 2-standard-deviation joint move (d
    scales with 1/√h). Exact decimal arithmetic on d² rounded to 9 decimals, so floating noise (222.01 stored as
    222.00999999999996) never moves the ceiling. d ≤ 2 (d² ≤ 4): within a 2-standard-deviation one-period move (h 0)."""
    from decimal import ROUND_CEILING, Decimal
    q = Decimal(repr(round(max(0.0, d2), 9)))
    if q <= 4:
        return {"periods": 0, "within_one": True}
    return {"periods": int((q / 4).to_integral_value(rounding=ROUND_CEILING)), "within_one": False}


def coef_text(j: str, coefs: dict[str, float], shocks: dict[str, float]) -> str:
    """Oil +14.96% = −1.4959 × the Equity shock + 0.2001 × the Gold shock."""
    unit = "bp" if fs.BY_KEY[j]["kind"] == "bp" else "%"
    move = sum(c * shocks[k] for k, c in coefs.items())
    terms = " + ".join(f"{_signed(c, 4)} × the {fs.BY_KEY[k]['name']} shock" for k, c in coefs.items()).replace("+ −", "− ")
    return f"{fs.BY_KEY[j]['name']} {_signed(move, 2)}{' ' if unit == 'bp' else ''}{unit} = {terms}"


def mode2_multi(betas: dict[str, dict[str, float]], notionals: dict[str, float], cov_f: pd.DataFrame,
                shocks: dict[str, float], window: int | None = None, n: int | None = None, freq: str = "daily") -> dict:
    c = conditional(cov_f, shocks)
    moves = c["moves"]
    rows = [{"series": k, "notional_usd": x, "pnl_usd": x * sum(betas[k].get(j, 0.0) * moves[j] for j in moves) / 100}
            for k, x in notionals.items()]
    one = len(shocks) == 1
    basis = move_basis(cov_f, next(iter(shocks)), next(iter(shocks.values())), window, n, freq) if one else {}
    kk = {k: float(cov_f.loc[k, k]) for k in shocks}
    implied = []
    for j, v in moves.items():
        jj = float(cov_f.loc[j, j])
        corr = {k: float(cov_f.loc[j, k]) / math.sqrt(jj * kk[k]) if jj > 0 else float("nan") for k in shocks}
        implied.append({"factor": j, "name": fs.BY_KEY[j]["name"], "unit": fs.BY_KEY[j]["unit"].replace("Δ ", ""),
                        "move": v, "shocked": j in shocks, "coefficients": c["coefficients"][j], "correlations": corr,
                        "slope": basis[j]["slope"] if one else None,
                        "correlation": basis[j]["correlation"] if one else (corr[next(iter(shocks))] if len(shocks) else None),
                        "basis": basis[j]["text"] if one else (f"{fs.BY_KEY[j]['name']} (shocked)" if j in shocks
                                                               else coef_text(j, c["coefficients"][j], shocks))})
    return {"shocked_factors": list(shocks), "shocks": dict(shocks), "implied_moves": implied, "rows": rows,
            "total_usd": float(sum(r["pnl_usd"] for r in rows)), "window": window, "n": n,
            "condition_number": c["condition_number"], "plausibility": c["plausibility"]}


def plausibility(cov_f: pd.DataFrame, shocks: dict[str, float]) -> dict:
    """d = √(s′ Σ_SS⁻¹ s) and P(χ²_k > d²) (for one factor d = |s| / s.d.)."""
    return conditional(cov_f, shocks)["plausibility"]


def parse_shocks(factor: str | None, shock: float | None, shocks: str | None) -> dict[str, float]:
    """The shocked factors: `shocks=equity:-10,oil:-20` (128 B2), else `factor` (one key, or a comma list taking the
    presets) with `shock` for a single factor."""
    out: dict[str, float] = {}
    if shocks is not None and shocks.strip().lower() == NONE_SHOCKED:
        return out                                                   # 132(3): no factor shocked
    if shocks:
        for part in [x for x in shocks.split(",") if x.strip()]:
            k, _, v = part.partition(":")
            k = k.strip()
            _check_factor(k)
            try:
                out[k] = float(v) if v.strip() else _presets()[k]
            except ValueError:
                raise StressError(f"shock for {k!r} is not a number") from None
        return out
    keys = [k.strip() for k in (factor or next(iter(_presets()))).split(",") if k.strip()]   # Macro: "equity"
    for k in keys:
        _check_factor(k)
        out[k] = float(shock) if (shock is not None and len(keys) == 1) else _presets()[k]
    return out


# ---------------------------------------------------------------------------
# Mode 3
# ---------------------------------------------------------------------------

def mode3(returns: pd.DataFrame, notionals: dict[str, float], freq: str = "daily", m=1.5, lam: float = 0.5,
          rho: float = 0.8) -> dict:
    """`returns` in decimal per period (columns = the held series)."""
    keys = list(returns.columns)
    if not keys or len(returns) < 3:
        raise StressError("too few observations for the instruments' covariance")
    cov = risk.covariance(returns)
    vol = np.sqrt(np.diag(cov))
    if np.any(vol <= 0):
        raise StressError("a series has no variance on this window")
    C = cov / np.outer(vol, vol)
    mult = np.array([float(m.get(k, 1.0)) if isinstance(m, dict) else float(m) for k in keys])
    if np.any(mult <= 0):
        raise StressError("m must be positive")
    Cs, info = psd_repair(stressed_correlation(C, lam, rho))
    Ds = vol * mult
    cov_s = Cs * np.outer(Ds, Ds)
    n = np.array([notionals[k] for k in keys])
    ann = math.sqrt(risk.PERIODS[freq])
    base_sigma = math.sqrt(max(0.0, float(n @ cov @ n)))
    sigma = math.sqrt(max(0.0, float(n @ cov_s @ n)))
    rows = []
    for a in risk.ALPHAS:
        p = risk.parametric(sigma, a)
        rows.append({"alpha": a, "horizon": "1-day" if freq == "daily" else "1-week", "var_usd": p["var"],
                     "es_usd": p["es"]})
    return {"keys": keys, "m": m, "lam": lam, "rho": rho, "repair": info,
            "stressed_correlation": np.round(Cs, 12).tolist(), "volatility_annual_pct": (vol * ann * 100).tolist(),
            "stressed_volatility_annual_pct": (Ds * ann * 100).tolist(),
            "sigma_period_usd": sigma, "sigma_annual_usd": sigma * ann, "unstressed_sigma_annual_usd": base_sigma * ann,
            "annualisation": f"× √{risk.PERIODS[freq]} ({freq})", "var": rows,
            "var_note": "parametric: normal, mean taken as 0, on the stressed σ"}


# ---------------------------------------------------------------------------
# Percent figures (119(7), (9))
# ---------------------------------------------------------------------------

def with_percent(result: dict, denominator: float | None, label: str | None) -> dict:
    """Add % of the denominator beside every USD figure (none when no denominator: USD only, stated)."""
    pct = (lambda x: None if x is None or not denominator else x / denominator)
    out = dict(result)
    for key in ("total_usd", "sigma_annual_usd", "unstressed_sigma_annual_usd"):
        if key in out:
            out[key.replace("_usd", "_pct")] = pct(out[key])
    if "rows" in out:
        out["rows"] = [{**r, "pnl_pct": pct(r.get("pnl_usd"))} for r in out["rows"]]
    if out.get("breakdown"):
        b = out["breakdown"]
        out["breakdown"] = {**b, "rows": [{**r, "pnl_pct": pct(r["pnl_usd"])} for r in b["rows"]],
                            "total_pct": pct(b["total_usd"])}
    if "var" in out and isinstance(out["var"], list):
        out["var"] = [{**r, "var_pct": pct(r["var_usd"]), "es_pct": pct(r["es_usd"])} for r in out["var"]]
    out["denominator_usd"] = denominator
    out["denominator_label"] = label if denominator else "no account value entered: results in USD only"
    out["scenario"] = SCENARIO
    return out


# ---------------------------------------------------------------------------
# The response (119(7), (9))
# ---------------------------------------------------------------------------

def denominator_for(h: dict, account: float | None) -> tuple[float | None, str | None]:
    """An entered account value replaces the prefill for the stress results only, labelled so (119(9))."""
    if account:
        return account, f"% of entered account value (${account:,.2f})"
    return h["prefill_usd"], h["prefill_label"]


BREAKDOWN_NOTE = {
    1: "Exposure in this scenario: the book's USD per +1% (or +1 bp) move in each shocked factor as this scenario uses "
       "it (an instrument that is a factor's series moves only with its own factor when that factor is shocked, "
       "133(1)); Book exposure: the single-factor column of the Book exposure section. The P&L is the first times the "
       "move, and the rows sum to the total (decision 152(2)).",
    2: "Exposure in this scenario: each instrument mapped as Mode 2 maps it (an instrument that is a factor's series "
       "exactly onto it, 120(1)); Book exposure: the single-factor column of the Book exposure section. The P&L is the "
       "first times each factor's move (shocked or implied), and the rows sum to the total (decision 152(3))."}
MARK = "‡"
DIFF_MIN = 0.005                                     # 152(2): a row is marked where the two columns differ this much
REASON = {
    1: ("{key} {is_} the {own} factor's series and {own} is shocked, so {it} {moves} only with {own}; {its} {f} link in "
        "Book exposure (β̃ {b}) does not apply here (133(1))"),
    2: ("{key} {is_} the {own} factor's series: Mode 2 maps {them} exactly onto {own} (120(1)), so {it} {moves} with "
        "{own}'s move; {its} {f} link in Book exposure (β̃ {b}) does not apply here")}
# 153(3): one code ("MES (ES family) is …, it moves …") or several codes of one family ("ES and MES (ES family) are …,
# they move …").
GRAMMAR = {False: {"is_": "is", "it": "it", "them": "it", "moves": "moves", "its": "its"},
           True: {"is_": "are", "it": "they", "them": "them", "moves": "move", "its": "their"}}


def held_codes(rows: list[dict] | None) -> dict[str, list[str]]:
    """153(3): the codes held per family, as typed in the hypothetical book (`code`, `series`; `root`, `family` are
    also read), in the order first seen."""
    out: dict[str, list[str]] = {}
    for r in rows or []:
        fam = r.get("series") or r.get("family")
        code = r.get("code") or r.get("root") or fam
        if fam and code and code not in out.setdefault(fam, []):
            out[fam].append(code)
    return out


def code_label(family: str, codes: dict[str, list[str]] | None) -> str:
    """153(3): "MES (ES family)"; "ES and MES (ES family)" for two codes of one family; "ES" once when the code is the
    family."""
    cs = (codes or {}).get(family) or [family]
    if cs == [family]:
        return family
    names = sorted(cs, key=lambda c: (c != family, c))              # the full-size code first, then the micro codes
    joined = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    return f"{joined} ({family} family)"


def _beta_text(x: float) -> str:
    return ("−" if x < 0 else "+") + f"{abs(x):.4f}"


def breakdown(res: dict, mode: int, betas: dict[str, dict[str, float]], notionals: dict[str, float],
              eff: dict[str, dict] | None = None, codes: dict[str, list[str]] | None = None) -> dict:
    """152(2)-(3) (replacing 151(7)(f)'s adjustment row): one row per shocked factor (Mode 1) or per factor that moves
    (Mode 2), with the exposure the scenario uses (Σ n_i β_used / 100, from the betas, so a zero shock still shows it)
    and Book exposure's single-factor column (`column_beta`) beside it; P&L = the scenario's exposure × the move, so
    the rows sum to the total. A row is marked ‡ where the two columns differ by $0.005 or more; `reasons` names each
    instrument and why."""
    if mode == 1:
        used = {k: mode1_rule(eff[k] if eff else {"betas": betas[k]}, res["shocks"])[1] for k in notionals}
        moves = [(f, float(s), "shock") for f, s in res["shocks"].items()]
        scen = lambda k, f: used[k].get(f, {"beta": 0.0})["beta"]                         # noqa: E731
    else:
        moves = [(m["factor"], float(m["move"]), "shock" if m["shocked"] else "implied") for m in res["implied_moves"]]
        scen = lambda k, f: betas[k].get(f, 0.0)                                           # noqa: E731
    col = (lambda k, f: column_beta(eff[k], f) if eff else betas[k].get(f, 0.0))          # noqa: E731
    rows, reasons = [], []
    for f, mv, kind in moves:
        e_scen = float(sum(n * scen(k, f) / 100 for k, n in notionals.items()))
        e_book = float(sum(n * col(k, f) / 100 for k, n in notionals.items()))
        marked = abs(e_scen - e_book) >= DIFF_MIN
        rows.append({"factor": f, "name": fs.BY_KEY[f]["name"], "unit": fs.BY_KEY[f]["unit"].replace("Δ ", ""),
                     "kind": kind, "move": mv, "exposure_usd": e_scen, "book_exposure_usd": e_book,
                     "pnl_usd": e_scen * mv, "marked": marked})
        if marked:
            for k, n in notionals.items():
                d = n * (scen(k, f) - col(k, f)) / 100
                own = (eff or {}).get(k, {}).get("own")
                if abs(d) >= DIFF_MIN and own:
                    plural = len((codes or {}).get(k) or [k]) > 1
                    reasons.append({"factor": f, "series": k, "text": REASON[mode].format(
                        key=code_label(k, codes), **GRAMMAR[plural], own=fs.BY_KEY[own]["name"], f=fs.BY_KEY[f]["name"], b=_beta_text(col(k, f)))})
    return {"rows": rows, "total_usd": float(sum(r["pnl_usd"] for r in rows)), "reasons": reasons, "mark": MARK,
            "note": BREAKDOWN_NOTE[mode]}


def response(mode: int, factor: str = "equity", shock: float | None = None, m: float = 1.5, lam: float = 0.5,
             rho: float = 0.8, hyp: list[str] | None = None, hyp_account: float | None = None,
             account: float | None = None, window: int = risk.DEFAULT_WINDOW, freq: str = "daily",
             exclude_cl: bool = True, ranges=None, base=None,
             inst_base=None, levels=None, shocks: str | None = None, use=None) -> dict:
    from . import exposure as ex
    if mode not in (1, 2, 3):
        raise StressError("mode must be 1, 2 or 3")
    model = fs.normalise_use(use)                                       # 136(2): the page-level factor set
    chosen = parse_shocks(factor, shock, shocks) if mode in (1, 2) else {}
    outside = [k for k in chosen if k not in model]
    if outside:
        raise StressError("; ".join(NOT_IN_MODEL.format(name=fs.BY_KEY[k]["name"]) for k in outside))
    if account is not None and account <= 0:
        raise StressError("the account value must be positive")
    h = ex.holdings(hyp, hyp_account, base, inst_base)
    denom, label = denominator_for(h, account)
    head = {"mode": mode, "label": MODE_LABEL[mode], "scenario": SCENARIO, "holdings": {
        k: h[k] for k in ("source", "label", "rows", "notionals_usd", "prefill_usd", "prefill_label", "message", "book")},
        "presets": _presets(), "mode3_defaults": MODE3_DEFAULTS,
        "account_entered": account, "model_label": fs.model_label(model), "factors_chosen": list(model),
        "rows": fs.rows_of(model)}                                       # 139 A1: every answer echoes the rows option
    n = h["notionals_usd"]
    if not n:
        return {**head, "result": None, "message": h["message"] or risk.NO_BOOK}
    if mode in (1, 2) and not chosen:
        return {**head, "result": None, "message": NO_SHOCK, "no_shock": True}       # 132(3): zero shocks allowed
    if mode in (1, 2):
        eff, young = ex.effective_book(n, window, freq, exclude_cl, ranges, base, inst_base, levels, model)   # 202(3)
        betas = {k: e["betas"] for k, e in eff.items()}                  # 120(1); 136: on the chosen factors
        p = fs.panel(window, freq, exclude_cl, ranges, base=base, levels=levels, use=model)
        gone = {u["factor"]: u["reason"] for u in p.unavailable}
        bad = [gone[k] for k in chosen if k in gone]
        if bad:
            raise StressError("; ".join(bad) + ": untick it to shock the others")      # 132(4): named, never silent
        cov_f = p.data[p.keys].cov(ddof=1)
        # 128 B2: any number of shocked factors (one factor gives the earlier single-factor results).
        res = (mode1_multi(betas, n, chosen, eff) if mode == 1 else
               mode2_multi(betas, n, cov_f, chosen, window, p.n, freq))
        if mode == 1:
            res["plausibility"] = plausibility(cov_f, chosen)
        res["plausibility"]["frequency"] = freq
        first = next(iter(chosen))
        res["factor"], res["shock"] = first, chosen[first]                 # the first shocked factor (compatibility)
        res["unit"] = fs.BY_KEY[first]["unit"].replace("Δ ", "")
        res["basis"] = {k: e["basis"] for k, e in eff.items()}
        res["breakdown"] = breakdown(res, mode, betas, n, eff, held_codes(h["rows"]))   # 152(2)-(3), 153(3)
        for row in res["rows"]:
            # Mode 1: the row's rule line (133(1), replacing 132(1)'s note there); Mode 2 keeps 132(1)'s note.
            row["note"] = (row.get("rule_text", "") if mode == 1 else
                           ex.mode2_note(row["series"]) if eff[row["series"]]["exact"] else "")   # 139(5)(c)
        res["n"] = p.n
        res["panel"] = "factor panel"
        if young:
            res["young"], res["young_label"] = young, ex.young_label(young)
        settings = p.echo()
    else:
        # 120(3): the instrument panel, the same rows as the Risk section (L3-1); imported instruments are not in it,
        # so a book holding one uses the factor panel's dates, stated.
        if all(k in risk.CLOSE_TZ for k in n):
            panel, settings = risk.window_panel(sorted(n), window, freq, exclude_cl, ranges, held=set(n), base=base)
            if panel.book_blocked:
                raise StressError(panel.book_blocked)
            rets, panel_label = panel.returns[sorted(n)], "instrument panel (the Risk section's rows)"
        else:
            series = {k: ex.load_target(k, base, inst_base)[0] for k in n}
            p = fs.panel(window, freq, exclude_cl, ranges, extra=series, base=base, levels=levels, use=model)
            rets, panel_label, settings = p.data[list(n)] / 100, "factor panel (an imported instrument is held)", p.echo()
        res = mode3(rets, n, freq, m, lam, rho)
        res["n"], res["panel"] = int(len(rets)), panel_label
    out = with_percent(res, denom, label)
    return {**head, "result": out, "settings": settings}
