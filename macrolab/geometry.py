"""Lab 3, L3-2b: the geometry views' maths (decision 121(4); blueprint v1.1 L3-2). The page draws; this module computes,
through the shared panels (`factor_set.panel`, `risk.window_panel`) and Lab 1's engine (`regression.ols_nw`): nothing
here re-implements a regression.

- compass(f1, f2)             each series at its two standardised betas (β × s(factor), % of the instrument per one
                              standard deviation of the factor; 119(4)); an instrument that is a factor's series sits at
                              1 × s(factor) on its own axis and 0 on the other (120(1)); the book's standardised exposure
                              Σ_i w_i (std β_i), w_i = n_i / the denominator (or the gross notional when no account value
                              is known, stated).
- regression_plane(s, f1, f2) the two-factor fit with an intercept, on demeaned vectors in Rᴺ, drawn in the 3D subspace
                              span(x₁, x₂, y) with a Gram–Schmidt basis: e₁ from x₁, e₂ from x₂'s part orthogonal to e₁,
                              e₃ from y's part orthogonal to both. ŷ = the projection of y on span(x₁, x₂); ε = y − ŷ is
                              along e₃; cos θ = |ŷ| / |y|, cos²θ = R².
- variance_bowl(a, b)         z = σ²(w₁, w₂) = w′Σw over w₁, w₂ ∈ [−2, 2] (41 × 41), Σ the two instruments' annualised
                              covariance (returns in decimals; z shown in %², w in fractions of the account value);
                              contour ellipses w′Σw = level; the book's (w₁, w₂) and its height.
- ellipsoid(a, b, c)          the surfaces x′Σ⁻¹x = c² (c = 1, 2) of the three instruments' annualised covariance (returns in
                              %): principal axes along Σ's eigenvectors, half-lengths c√λ; the window's demeaned returns ×
                              √P (P = 252 daily, 52 weekly) as points, at most 1,000 sampled evenly; eigenvalue shares; the
                              coverage readout (122(4)(b)): the share of the window's points inside each surface beside
                              P(χ²₃ ≤ c²) under joint normality; scale "cov" or "corr" (the correlation matrix R, points
                              standardised by each instrument's standard deviation, in s.d.; 122(4)(c)).
- The bowl's half-range (122(3)): max(2, ⌈1.2 × max(|w₁|, |w₂|) × 2⌉ / 2), so the book point is inside the surface.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from scipy.stats import chi2

from . import exposure as ex
from . import factor_set as fs
from . import regression
from . import risk

VIEWS = ("compass", "plane", "bowl", "ellipsoid")
GRID = 41
W_RANGE = 2.0
MAX_POINTS = 1000
CONTOUR_POINTS = 97
SCALES = ("cov", "corr")


def chi2_3_cdf(x: float) -> float:
    """P(χ²₃ ≤ x), closed form: erf(√(x/2)) − √(2x/π) e^(−x/2) (a check on scipy's value). At x = 9 the tail
    1 − [erf(√(9/2)) − √(18/π) e^(−9/2)] = 0.029291 (124(3))."""
    return math.erf(math.sqrt(x / 2)) - math.sqrt(2 * x / math.pi) * math.exp(-x / 2)


def bowl_range(book_w: tuple[float, float] | None) -> float:
    """122(3): max(2, ⌈1.2 × max(|w₁|, |w₂|) × 2⌉ / 2), in steps of 0.5."""
    if not book_w:
        return W_RANGE
    return max(W_RANGE, math.ceil(1.2 * max(abs(book_w[0]), abs(book_w[1])) * 2) / 2)


class GeometryError(ValueError):
    """A geometry request that cannot be answered (unknown view, series or factor; too few rows). HTTP 400."""


def _available(p, keys) -> None:
    """132(4): a factor not available for the window cannot be an axis; refused with the reason."""
    gone = {u["factor"]: u["reason"] for u in p.unavailable}
    bad = [gone[k] for k in keys if k in gone]
    if bad:
        raise GeometryError("; ".join(bad))


def _factor(f: str, use=None) -> None:
    if f not in fs.KEYS:
        raise GeometryError(f"unknown factor {f!r} ({', '.join(fs.KEYS)})")
    if use is not None and f not in use:
        raise GeometryError(fs.NOT_IN_MODEL.format(name=fs.BY_KEY[f]["name"]))       # 136 A3


# ---------------------------------------------------------------------------
# (a) The factor compass (2D)
# ---------------------------------------------------------------------------

NONE = "none"                                  # 128 B3: Factor 2 "none" gives the ranked strip on Factor 1
COMPASS_DEFAULT = ("ES", "NQ", "CL", "GC")     # 128 B3: the picker's default without a book


def compass(f1: str, f2: str, window: int = risk.DEFAULT_WINDOW, freq: str = "daily", exclude_cl: bool = True,
            ranges=None, holdings: dict | None = None, denominator: float | None = None, base: Path | None = None,
            inst_base: Path | None = None, levels=None, instruments: list[str] | None = None, use=None) -> dict:
    """Factor betas (2D) (134(1), formerly the compass): each chosen series at its standardised betas on f1 and f2, with
    ±1 standard error on both axes (s.e. × the factor's s.d.), and the quadrant labels in words (`quadrants`).
    `instruments` picks the series (all when None); f2 "none" gives the ranked strip on f1. No book on this chart
    (134(1)): the book's factor exposure is Book exposure's bars (134(2)); `holdings` and `denominator` are ignored."""
    model = fs.normalise_use(use)
    strip = f2 == NONE
    from . import limits                                                  # 210(2): a setting with a default
    if instruments is not None and len(instruments) > limits.get("geometry_instruments"):
        raise ValueError(limits.message("geometry_instruments", len(instruments)))
    if not strip and len(model) < 2:
        # 136 A3: the 2D chart needs two chosen factors; a message, no chart
        return {"view": "compass", "title": TITLE, "f1": f1, "f2": f2, "strip": False, "points": [], "axes": [],
                "quadrants": None, "message": NEED_TWO, "model_label": fs.model_label(model)}
    _factor(f1, model)
    if not strip:
        _factor(f2, model)
        if f1 == f2:
            raise GeometryError("pick two different factors")
    axes_keys = (f1,) if strip else (f1, f2)
    p = fs.panel(window, freq, exclude_cl, ranges, base=base, levels=levels, use=model)
    _available(p, axes_keys)
    sd = p.data[p.keys].std(ddof=1)
    points = []
    wanted = None if instruments is None else set(instruments)
    held = set((holdings or {}).get("notionals_usd") or {})
    for s in ex.series_list(inst_base):
        key = s["key"]
        if wanted is not None and key not in wanted:
            continue
        # 202(2): by default the Equity Lab's stocks (and Manager Attribution's ETFs and funds, 202(4)) appear only when
        # the book holds them: the 12 families, DXY and the imported instruments otherwise
        if wanted is None and key not in held and (key.startswith("eq-") or s.get("instrument_type") in ("etf", "manager", "portfolio")):
            continue
        own = fs.FACTOR_SERIES.get(key)
        if own not in model:
            own = None                       # 136 A3: its own factor is not in the model: regressed like any other
        kind = "regression"
        if own:
            exact = {k: (float(sd[k]) if k == own else 0.0) for k in axes_keys}         # 1 × s(own factor) (120(1))
        raw = None                                         # 145(5): β in its own unit, and its Newey–West s.e.
        if own and own in axes_keys:
            v, se, kind, n_rows = exact, {k: 0.0 for k in axes_keys}, "exact", None
            raw = ({k: (1.0 if k == own else 0.0) for k in axes_keys}, {k: 0.0 for k in axes_keys})
            note = f"maps onto {fs.BY_KEY[own]['name']} exactly: one standard deviation of {fs.BY_KEY[own]['name']} on its axis"
        elif own:
            # 132(2): on axes that are not its own factor, the Exposures-table standardised betas (the regression with its
            # own factor left out), drawn hollow.
            try:
                r = ex.regress(key, window, freq, exclude_cl, ranges, base, inst_base, levels, use=model, points=False)
            except (ex.ExposureError, ValueError) as exc:
                points.append({"key": key, "missing": str(exc)})
                continue
            b = ex.betas_of(r)
            ses = {c["factor"]: c["se_nw"] for c in r["coefficients"] if c["lag"] == 0}
            raw = ({k: b.get(k, 0.0) for k in axes_keys}, {k: ses.get(k, 0.0) for k in axes_keys})
            v = {k: raw[0][k] * float(sd[k]) for k in axes_keys}
            se = {k: raw[1][k] * float(sd[k]) for k in axes_keys}
            kind, n_rows = "hollow", r["n"]
            note = f"regression with its own factor ({fs.BY_KEY[own]['name']}) left out (Regression model table)"
        else:
            try:
                r = ex.regress(key, window, freq, exclude_cl, ranges, base, inst_base, levels, use=model, points=False)
            except (ex.ExposureError, ValueError) as exc:
                points.append({"key": key, "missing": str(exc)})
                continue
            b = ex.betas_of(r)
            ses = {c["factor"]: c["se_nw"] for c in r["coefficients"] if c["lag"] == 0}
            ses.update({x["factor"]: x["se_nw"] for x in r["dimson_sums"]})
            raw = ({k: b.get(k, 0.0) for k in axes_keys}, {k: ses.get(k, 0.0) for k in axes_keys})
            v = {k: raw[0][k] * float(sd[k]) for k in axes_keys}
            se = {k: raw[1][k] * float(sd[k]) for k in axes_keys}
            note = f"regression on the factor set (R² {r['r2']:.3f})"
            n_rows = r["n"]
        points.append({"key": key, "x": v[f1], "y": None if strip else v[f2], "se_x": se[f1],
                       "se_y": None if strip else se[f2], "x_raw": raw[0][f1], "y_raw": None if strip else raw[0][f2],
                       "se_x_raw": raw[1][f1], "se_y_raw": None if strip else raw[1][f2],
                       "exact": kind == "exact", "kind": kind, "note": note, "n": n_rows,    # 151(4): N per instrument
                       "label": f"{key} ({fs.BY_KEY[own]['name']} left out)" if kind == "hollow" else key})
    if strip:
        points.sort(key=lambda q: (-q["x"] if q.get("x") is not None else math.inf, q["key"]))
    return {"view": "compass", "title": TITLE, "f1": f1, "f2": f2, "strip": strip,
            "quadrants": None if strip else quadrants(f1, f2), "axes": [
        {"factor": f, "name": fs.BY_KEY[f]["name"], "label": f"{fs.BY_KEY[f]['name']}, % per one standard deviation",
         "raw_label": f"{fs.BY_KEY[f]['name']}, β ({raw_unit(f)})", "raw_unit": raw_unit(f),
         "factor_sd": float(sd[f]), "factor_unit": fs.BY_KEY[f]["unit"]} for f in axes_keys],
        "raw_note": RAW_NOTE,
        "points": points, "n": p.n, "settings": p.echo(), "model_label": fs.model_label(model),
        "instruments": sorted(wanted) if wanted is not None else None,
        "note": "standardised β = β × the factor's standard deviation (% of the instrument per 1 s.d. of the factor), "
                "with ±1 standard error (the Newey–West s.e. × the factor's s.d.) on each axis; an instrument that is a "
                "factor's series sits at 1 × s(factor) on its own axis (120(1)); the book's factor exposure is in Book "
                "exposure (decision 134(2))"}


TITLE = "Factor betas (2D)"                       # 134(1), formerly "Factor compass (2D)"
RAW_NOTE = ("Raw axes carry different units, so the picture's shape depends on the units; standardised betas are "
            "comparable across factors.")                                        # 145(5)


def raw_unit(f: str) -> str:
    """145(5): a raw β's unit: % per bp for the rates factors (changes in bp), % per % for the price factors."""
    return "% per bp" if fs.BY_KEY[f]["kind"] == "bp" else "% per %"
NEED_TWO = "Factor betas (2D) needs two factors in the model: tick at least two in the factor set"   # 136 A3


def _side(name: str, sign: int) -> str:
    return f"rises with {name}" if sign > 0 else f"falls when {name} rises"


def quadrants(f1: str, f2: str) -> dict:
    """134(1): the quadrant labels in words, from the two factors: key "<x sign><y sign>" ("pp", "mp", "mm", "pm"),
    each {"x": the f1 side, "y": the f2 side, "text": "<x side> · <y side>"}."""
    n1, n2 = fs.BY_KEY[f1]["name"], fs.BY_KEY[f2]["name"]
    out = {}
    for code, (sx, sy) in {"pp": (1, 1), "mp": (-1, 1), "mm": (-1, -1), "pm": (1, -1)}.items():
        a, b = _side(n1, sx), _side(n2, sy)
        out[code] = {"x": a, "y": b, "text": f"{a} · {b}"}
    return out


# ---------------------------------------------------------------------------
# (b) The regression plane and its residual (3D)
# ---------------------------------------------------------------------------

def gram_schmidt(x1: np.ndarray, x2: np.ndarray, y: np.ndarray) -> dict:
    """Coordinates of x₁, x₂, y, ŷ and ε in the orthonormal basis e₁ (x₁), e₂ (x₂ ⊥ e₁), e₃ (y ⊥ e₁, e₂)."""
    n1 = float(np.linalg.norm(x1))
    if n1 == 0:
        raise GeometryError("the first factor does not move on this window")
    e1 = x1 / n1
    u2 = x2 - (x2 @ e1) * e1
    n2 = float(np.linalg.norm(u2))
    if n2 < 1e-12 * max(1.0, float(np.linalg.norm(x2))):
        raise GeometryError("the two factors are collinear on this window")
    e2 = u2 / n2
    a, b = float(y @ e1), float(y @ e2)
    u3 = y - a * e1 - b * e2
    n3 = float(np.linalg.norm(u3))
    e3 = u3 / n3 if n3 > 0 else np.zeros_like(y)
    return {"e": (e1, e2, e3), "x1": [n1, 0.0, 0.0], "x2": [float(x2 @ e1), n2, 0.0], "y": [a, b, n3],
            "yhat": [a, b, 0.0], "resid": [0.0, 0.0, n3]}


def regression_plane(series: str, f1: str, f2: str, window: int = risk.DEFAULT_WINDOW, freq: str = "daily",
                     exclude_cl: bool = True, ranges=None, base: Path | None = None, inst_base: Path | None = None,
                     levels=None, use=None) -> dict:
    """138(1): the full k-factor model seen in the plane of F₁ and F₂. The regressors are exactly `regress`'s; y, x₁ and
    x₂ are residualised on an intercept and the other k − 2 regressors (Frisch–Waugh–Lovell, two at once), and the
    Gram–Schmidt picture is built on ỹ, x̃₁, x̃₂. The two slopes are the full model's β̂₁, β̂₂, the residual is the full
    model's residual e, and cos²θ = (Σỹ² − SSE) / Σỹ² is the partial R² of the pair. With k = 2 the other set is the
    intercept alone (demeaned vectors, decision 121(4)(b))."""
    model = fs.normalise_use(use)
    if len(model) < 2:
        return {"view": "plane", "series": series, "f1": f1, "f2": f2, "message": NEED_TWO_PLANE,
                "model_label": fs.model_label(model)}
    _factor(f1, model)
    _factor(f2, model)
    if f1 == f2:
        raise GeometryError("pick two different factors")
    try:
        d = ex.design(series, window, freq, exclude_cl, ranges, base, inst_base, levels, model)
    except ex.ExposureError as exc:
        raise GeometryError(str(exc)) from None
    p, X, y, keys = d["panel"], d["X"], d["y"], d["keys"]
    _available(p, (f1, f2))
    for f in (f1, f2):
        if f not in keys:                      # e.g. ES with Equity chosen: its own factor is left out (119(4))
            raise GeometryError(NOT_REGRESSOR.format(factor=fs.BY_KEY[f]["name"], key=series))
    others = [c for c in X.columns if c not in (f1, f2)]
    O = X[others].to_numpy(float)
    yt = regression.residualise(y, O)                                # ỹ, x̃₁, x̃₂ (mean 0: the intercept is in O)
    x1t = regression.residualise(X[f1].to_numpy(float), O)
    x2t = regression.residualise(X[f2].to_numpy(float), O)
    fit = regression.ols_nw(y, X)                                    # the full model (Lab 1's engine)
    g = gram_schmidt(x1t, x2t, yt)
    ny = float(np.linalg.norm(yt))
    cos = math.hypot(g["yhat"][0], g["yhat"][1]) / ny if ny else 1.0
    theta = math.degrees(math.acos(max(-1.0, min(1.0, cos))))
    scale = 1.0 / ny if ny else 1.0
    draw = {k: [v * scale for v in g[k]] for k in ("x1", "x2", "y", "yhat", "resid")}
    sst_t = float(yt @ yt)
    k = len(keys)
    other_names = [ex.NAMES[c] for c in others]
    return {"view": "plane", "series": series, "f1": f1, "f2": f2, "n": int(len(y)),
            "coords": {kk: g[kk] for kk in ("x1", "x2", "y", "yhat", "resid")}, "draw": draw,
            "draw_note": "coordinates divided by |ỹ| (the instrument vector, the other factors partialled out, has "
                         "length 1 on screen)" if others else
                         "coordinates divided by |y| (the demeaned instrument vector has length 1 on screen)",
            "theta_deg": theta, "cos2_theta": cos * cos, "partial_r2": (sst_t - fit["sse"]) / sst_t if sst_t else None,
            "r2": fit["r2"], "r2_full": fit["r2"], "sse": fit["sse"], "k": k, "others": other_names,
            "partialled": bool(others),
            "lag_note": LAG_NOTE if any(c.endswith("_lag1") for c in X.columns) else "",          # 139(2)
            "betas": [{"factor": f, "name": fs.BY_KEY[f]["name"], "beta": float(fit["params"][f]),
                       "unit": ex.UNIT[fs.BY_KEY[f]["kind"]], "t": float(fit["t_nw"][f])} for f in (f1, f2)],
            "target": d["desc"], "settings": p.echo(), "model_label": fs.model_label(model),
            "note": PLANE_NOTE.format(k=k, f1=fs.BY_KEY[f1]["name"], f2=fs.BY_KEY[f2]["name"], m=k - 2)
            if others else PLANE_NOTE_2}


NOT_REGRESSOR = "{factor} is not a regressor of {key} in this model"                                  # 138 A2
LAG_NOTE = "slopes are the same-day β̂ (lag 0); the table's Dimson sums add the lag-1 term"           # 139(2)
PLANE_NOTE = ("the full {k}-factor model seen in the plane of {f1} and {f2}, the other {m} factors partialled out "
              "(Frisch–Waugh–Lovell); the slopes are the full model's β̂")
PLANE_NOTE_2 = "the two-factor model on demeaned vectors; the slopes are the full model's β̂"


NEED_TWO_PLANE = ("The regression plane (3D) needs two factors in the model: tick at least two in the factor set")


# ---------------------------------------------------------------------------
# (c) The variance bowl (3D) and (d) the covariance ellipsoid (3D)
# ---------------------------------------------------------------------------

def _instrument_panel(keys: list[str], window, freq, exclude_cl, ranges, base):
    for k in keys:
        if k not in risk.CLOSE_TZ:
            raise GeometryError(f"{k}: the 3D covariance views take the 12 families and DXY")
    if len(set(keys)) != len(keys):
        raise GeometryError("pick different instruments")
    panel, echo = risk.window_panel(list(keys), window, freq, exclude_cl, ranges, base=base)
    missing = [k for k in keys if k not in panel.returns.columns]
    if missing or panel.n < 3:
        why = "; ".join(e["reason"] for e in panel.excluded) or f"not enough observations ({panel.n})"
        raise GeometryError(f"{', '.join(missing) or 'the window'}: {why}")
    return panel.returns[list(keys)], echo


def ellipse_points(S: np.ndarray, level: float, k: int = CONTOUR_POINTS) -> list[list[float]]:
    """Points of w′Sw = level (S positive definite, 2 × 2): w = V diag(√(level / λ)) (cos t, sin t)."""
    lam, V = np.linalg.eigh(S)
    t = np.linspace(0, 2 * math.pi, k)
    circ = np.vstack([np.cos(t), np.sin(t)])
    w = V @ (np.sqrt(level / np.clip(lam, 1e-300, None))[:, None] * circ)
    return w.T.tolist()


def variance_bowl(a: str, b: str, window: int = risk.DEFAULT_WINDOW, freq: str = "daily", exclude_cl: bool = True,
                  ranges=None, holdings: dict | None = None, denominator: float | None = None,
                  base: Path | None = None) -> dict:
    r, echo = _instrument_panel([a, b], window, freq, exclude_cl, ranges, base)
    S = risk.covariance(r) * risk.PERIODS[freq]                 # annualised, decimal²
    n = (holdings or {}).get("notionals_usd") or {}
    bw = None
    if n and denominator and (a in n or b in n):
        bw = np.array([n.get(a, 0.0) / denominator, n.get(b, 0.0) / denominator])
    half = bowl_range(None if bw is None else (float(bw[0]), float(bw[1])))
    w = np.linspace(-half, half, GRID)
    W1, W2 = np.meshgrid(w, w, indexing="ij")
    Z = (S[0, 0] * W1 ** 2 + 2 * S[0, 1] * W1 * W2 + S[1, 1] * W2 ** 2) * 1e4          # %²
    zmax = float(Z.max())
    levels = [zmax * q for q in (0.02, 0.08, 0.2, 0.4, 0.7)]
    contours = [{"level_pct2": lv, "sigma_pct": math.sqrt(lv), "points": ellipse_points(S * 1e4, lv)} for lv in levels]
    corr = float(S[0, 1] / math.sqrt(S[0, 0] * S[1, 1]))
    book = None
    if bw is not None:
        others = sorted(set(n) - {a, b})
        book = {"w1": float(bw[0]), "w2": float(bw[1]), "z_pct2": float(bw @ S @ bw * 1e4),
                "sigma_pct": float(math.sqrt(max(0.0, bw @ S @ bw)) * 100), "source": holdings.get("source"),
                "note": ("the book's other holdings (" + ", ".join(others) + ") are not in this two-instrument view")
                if others else ""}
    lam, vec = np.linalg.eigh(S)
    long_axis = vec[:, 0]                                         # the low-variance direction (smaller eigenvalue)
    angle = math.degrees(math.atan2(long_axis[1], long_axis[0])) % 180
    return {"view": "bowl", "a": a, "b": b, "grid_w": w.tolist(), "w_range": half, "z_pct2": Z.tolist(), "zmax_pct2": zmax,
            "range_note": "" if half == W_RANGE else f"weights shown from −{half:g} to {half:g} (widened to hold the book point)",
            "contours": contours, "cov_annual_pct2": (S * 1e4).tolist(), "correlation": corr,
            "vol_annual_pct": [math.sqrt(S[0, 0]) * 100, math.sqrt(S[1, 1]) * 100], "book": book, "n": int(len(r)),
            "minimum": {"w1": 0.0, "w2": 0.0, "z_pct2": 0.0, "positive_definite": bool(lam.min() > 0)},
            "settings": echo, "units": "z = annualised variance in %² (σ² × 10⁴); w as fractions of the account value",
            "long_axis_deg": angle,
            "orientation_note": (f"correlation {corr:+.2f}; the contours' long axis (the low-variance direction) lies at "
                                 f"{angle:.0f}° from the w₁ axis, set mostly by the volatility ratio and tilted " +
                                 ("toward w₁ = −w₂ by the positive correlation" if corr > 0 else
                                  "toward w₁ = w₂ by the negative correlation" if corr < 0 else "by nothing (no correlation)"))}


def response(view: str, f1: str = "equity", f2: str = "real_yield", series: str = "ZN", a: str = "ES", b: str = "ZN",
             c: str = "CL", hyp: list[str] | None = None, hyp_account: float | None = None,
             account: float | None = None, window: int = risk.DEFAULT_WINDOW, freq: str = "daily",
             exclude_cl: bool = True, ranges=None, base=None, inst_base=None,
             levels=None, scale: str = "cov", instruments: list[str] | None = None, use=None) -> dict:
    """One geometry view for the API (121(4)), with the holdings (the hypothetical book) where it uses them."""
    from . import stress as st
    if view not in VIEWS:
        raise GeometryError(f"view must be one of {', '.join(VIEWS)}")
    if view == "plane":
        return regression_plane(series, f1, f2, window, freq, exclude_cl, ranges, base, inst_base, levels, use)
    if view == "ellipsoid":
        return ellipsoid(a, b, c, window, freq, exclude_cl, ranges, base, scale)
    h = ex.holdings(hyp, hyp_account, base, inst_base)
    denom, label = st.denominator_for(h, account)
    out = (compass(f1, f2, window, freq, exclude_cl, ranges, h, denom, base, inst_base, levels, instruments, use)
           if view == "compass"
           else variance_bowl(a, b, window, freq, exclude_cl, ranges, h, denom, base))
    out["holdings"] = {"source": h["source"], "label": h["label"], "denominator_usd": denom, "denominator_label": label}
    return out


def coverage(X: np.ndarray, M: np.ndarray) -> dict:
    """122(4)(b): the share of the rows of X inside x′M⁻¹x ≤ c² (c = 1, 2) beside P(χ²₃ ≤ c²) under joint normality."""
    d2 = np.einsum("ij,jk,ik->i", X, np.linalg.inv(M), X)
    out = {str(c): {"normal": float(chi2.cdf(c * c, 3)), "observed": float((d2 <= c * c).mean())} for c in (1, 2)}
    # 124(3): the tail row, the share outside c = 3 (no c = 3 surface is drawn): P(χ²₃ > 9) = 0.029291
    out["3"] = {"normal_outside": float(chi2.sf(9, 3)), "observed_outside": float((d2 > 9).mean())}
    return out


def ellipsoid(a: str, b: str, c: str, window: int = risk.DEFAULT_WINDOW, freq: str = "daily", exclude_cl: bool = True,
              ranges=None, base: Path | None = None, scale: str = "cov") -> dict:
    if scale not in SCALES:
        raise GeometryError("scale must be cov or corr")
    keys = [a, b, c]
    r, echo = _instrument_panel(keys, window, freq, exclude_cl, ranges, base)
    P = risk.PERIODS[freq]
    S = risk.covariance(r) * P * 1e4                                # annualised, %²
    R0 = r.to_numpy(float)
    X = (R0 - R0.mean(axis=0)) * 100 * math.sqrt(P)                 # demeaned returns × √P, in % (122(4)(a))
    if scale == "corr":
        sd = np.sqrt(np.diag(S))
        M = S / np.outer(sd, sd)                                    # the correlation matrix R
        X = X / sd                                                  # standardised: in s.d.
        unit, label = "s.d.", "correlation"
    else:
        M, unit, label = S, "%", "covariance"
    lam, V = np.linalg.eigh(M)
    order = np.argsort(lam)[::-1]
    lam, V = lam[order], V[:, order]
    idx = np.unique(np.linspace(0, len(X) - 1, min(MAX_POINTS, len(X))).round().astype(int))
    cov_out = coverage(X, M)
    note = (f"the window's demeaned returns × √{P} in %" if scale == "cov" else
            f"the window's demeaned returns × √{P}, divided by each instrument's standard deviation (s.d.)")
    return {"view": "ellipsoid", "keys": keys, "scale": scale, "scale_label": label, "unit": unit,
            "cov_annual_pct2": S.tolist(), "matrix": M.tolist(), "eigenvalues": lam.tolist(),
            "eigenvectors": V.T.tolist(), "shares": (lam / lam.sum()).tolist(),
            "half_lengths": {"1": np.sqrt(lam).tolist(), "2": (2 * np.sqrt(lam)).tolist()},
            "points": X[idx].tolist(), "points_note": f"{note} ({len(idx)} of {len(X)})", "coverage": cov_out,
            "coverage_note": "share of the window's points inside each surface; under joint normality P(χ²₃ ≤ c²)",
            "trace": float(np.trace(M)), "n": int(len(r)), "settings": echo,
            "units": (f"{label} scale; " + ("annualised returns in %" if scale == "cov" else "standardised returns in s.d.") +
                      "; surfaces x′M⁻¹x = c² for c = 1, 2; half-lengths c√λ along the eigenvectors")}
