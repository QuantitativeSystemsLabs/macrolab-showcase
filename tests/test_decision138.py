"""Decision 138, Part A: shared rows for a factor subset (138(6)), the regression plane with the whole model
(Frisch–Waugh–Lovell, 138(1)), the one-factor ranked strip (138(2)) and the β̃ edge case (138(7)). Each test runs on the
synthetic world of decision 119 and, where the local futures import exists, on the real store (git-ignored, built on
each machine)."""

import datetime as dt
import math

import numpy as np
import pytest

from macrolab import exposure as ex
from macrolab import factor_set as fs
from macrolab import geometry as geo
from macrolab import risk
from macrolab import stress as st

from test_decision119 import api, world        # noqa: F401  (pytest fixtures)

REAL = (risk.FUTURES_DIR / "ES.json").exists() and (risk.FUTURES_DIR / "6B.json").exists()
PINNED = risk.Window(252, end=__import__("datetime").date(2026, 11, 24))   # 147: the 252 days the stored-data figures were written for
SUBSETS = [("equity", "dollar", "oil"), ("dollar",), ("real_yield", "breakeven"), ("equity", "gold"),
           ("real_yield", "breakeven", "slope", "dollar")]


@pytest.fixture(params=["synthetic", "real"])
def data(request):
    if request.param == "real":
        if not REAL:
            pytest.skip("no local futures import (git-ignored; built on each machine)")
        return request.param, PINNED
    request.getfixturevalue("world")
    return request.param, 120


def _close(a, b, rel=1e-12, abs_=1e-15):
    return math.isclose(a, b, rel_tol=rel, abs_tol=abs_)


# ---- shared rows (138(6)) -------------------------------------------------------------------------------------------

def test_shared_rows_keep_the_all_seven_sample(data):
    kind, win = data
    full = ex.regress("6B", win, points=False)
    sub = ex.regress("6B", win, use=("equity", "dollar", "oil"), points=False)
    every = ex.regress("6B", win, use=fs.normalise_use("equity,dollar,oil", "all"), points=False)
    assert sub["n"] == full["n"]
    assert (sub["settings"]["start"], sub["settings"]["end"]) == (full["settings"]["start"], full["settings"]["end"])
    assert every["n"] >= sub["n"]
    assert sub["settings"]["rows"] == "shared" and every["settings"]["rows"] == "all"
    assert sub["settings"]["model_label"] == "Model: 3 of 7 factors"
    assert every["settings"]["model_label"] == "Model: 3 of 7 factors, all available rows"
    if kind == "real":
        assert (full["n"], sub["n"], every["n"]) == (247, 247, 251)       # 147(b); (235, 235, 245) before DXY's holiday rows were dropped


def test_nested_models_on_shared_rows(data):
    _, win = data
    for key in ("6B", "ZN"):
        full = ex.regress(key, win, points=False)
        p_full = fs.panel(win, extra={"__y": ex.load_target(key)[0]})
        for use in SUBSETS:
            sub = ex.regress(key, win, use=use, points=False)
            p_sub = fs.panel(win, extra={"__y": ex.load_target(key)[0]}, use=use)
            assert list(p_sub.data.index) == list(p_full.data.index), (key, use)       # the same dates
            assert sub["r2"] <= full["r2"] + 1e-12, (key, use)                         # OLS nesting


def test_all_seven_shared_equals_all(data):
    _, win = data
    a = ex.public(ex.regress("ZN", win, use=fs.normalise_use(None, "shared")))
    b = ex.public(ex.regress("ZN", win, use=fs.normalise_use(None, "all")))
    for k in ("n", "alpha", "alpha_se_nw", "r2", "r2_adj", "sse", "sst"):
        assert _close(a[k], b[k]), k
    for x, y in zip(a["coefficients"], b["coefficients"]):
        assert _close(x["beta"], y["beta"]) and _close(x["se_nw"], y["se_nw"])
    assert a["points"]["dates"] == b["points"]["dates"]
    assert a["settings"]["model_label"] == b["settings"]["model_label"] == "Model: all 7 factors"


def test_model_equality_and_labels():
    m = fs.normalise_use("dollar")
    assert m == ("dollar",) and hash(m) == hash(("dollar",))
    assert fs.normalise_use("dollar", "all") != ("dollar",)
    assert fs.normalise_use(fs.normalise_use("dollar", "all")).rows == "all"          # rows travel with the set
    with pytest.raises(ValueError, match="rows must be"):
        fs.normalise_use("dollar", "some")


def _wq(win):
    """The window as a query: a pinned risk.Window is its days and its end (147, `to` alone)."""
    return f"window={win.days}&to={win.end.isoformat()}" if isinstance(win, risk.Window) else f"window={win}"


def test_api_rows_parameter(api, data):
    _, w = data
    win = _wq(w)
    s = api.get(f"/api/factors/exposure?series=6B&{win}&fs=equity,dollar,oil").json()
    a = api.get(f"/api/factors/exposure?series=6B&{win}&fs=equity,dollar,oil&rows=all").json()
    assert s["settings"]["rows"] == "shared" and a["settings"]["rows"] == "all" and a["n"] >= s["n"]
    assert api.get("/api/factors/exposure?series=6B&rows=bad").status_code == 400
    for path in ("book-exposure?hyp=ZN:c:long:1", "stress?mode=1&shocks=dollar:1&hyp=ZN:c:long:1",
                 "geometry?view=plane&series=ZN&f1=equity&f2=dollar"):
        r = api.get(f"/api/factors/{path}&{win}&fs=equity,dollar,oil&rows=all")
        assert r.status_code == 200, (path, r.text)


# ---- the regression plane with the whole model (138(1)) -------------------------------------------------------------

def test_plane_at_k7_is_the_full_model(data):
    _, win = data
    pl = geo.regression_plane("ZN", "equity", "real_yield", win)
    full = ex.regress("ZN", win, points=False)
    d = ex.design("ZN", win)
    assert pl["k"] == len(d["keys"]) == 7 and pl["partialled"]
    assert len(pl["others"]) == 5
    b = {c["factor"]: c for c in full["coefficients"]}
    for x in pl["betas"]:
        assert math.isclose(x["beta"], b[x["factor"]]["beta"], rel_tol=1e-10)
        assert math.isclose(x["t"], b[x["factor"]]["t"], rel_tol=1e-10)
    # FWL by hand: the residual of ỹ on x̃₁, x̃₂ (no intercept) is the full model's residual
    from macrolab import regression
    X, y = d["X"], d["y"]
    O = X.drop(columns=["equity", "real_yield"]).to_numpy(float)
    yt = regression.residualise(y, O)
    Xt = np.column_stack([regression.residualise(X[c].to_numpy(float), O) for c in ("equity", "real_yield")])
    coef, *_ = np.linalg.lstsq(Xt, yt, rcond=None)
    e = yt - Xt @ coef
    fit = regression.ols_nw(y, X)
    assert np.max(np.abs(e - np.asarray(fit["resid"], float))) < 1e-10
    assert math.isclose(coef[0], b["equity"]["beta"], rel_tol=1e-10)
    sst_t = float(yt @ yt)
    assert math.isclose(pl["partial_r2"], (sst_t - fit["sse"]) / sst_t, rel_tol=1e-10)
    assert math.isclose(pl["cos2_theta"], pl["partial_r2"], rel_tol=1e-10)
    assert math.isclose(pl["r2_full"], full["r2"], rel_tol=1e-12)
    c = pl["coords"]
    yh2 = c["yhat"][0] ** 2 + c["yhat"][1] ** 2
    assert math.isclose(yh2 + c["resid"][2] ** 2, sst_t, rel_tol=1e-10)
    assert math.isclose(c["resid"][2] ** 2, fit["sse"], rel_tol=1e-10)
    assert "partialled out (Frisch–Waugh–Lovell)" in pl["note"]


def _old_plane(y, x1, x2):
    """Decision 121's plane (two factors, an intercept, demeaned vectors), for the k = 2 identity."""
    g = geo.gram_schmidt(x1 - x1.mean(), x2 - x2.mean(), y - y.mean())
    ny = float(np.linalg.norm(y - y.mean()))
    return g, math.hypot(g["yhat"][0], g["yhat"][1]) / ny


@pytest.mark.parametrize("series,use,f1,f2", [("ZN", ("real_yield", "breakeven"), "real_yield", "breakeven"),
                                              ("ES", ("equity", "real_yield", "breakeven"), "real_yield", "breakeven")])
def test_plane_at_k2_equals_decision_121(data, series, use, f1, f2):
    _, win = data
    pl = geo.regression_plane(series, f1, f2, win, use=use)
    assert pl["k"] == 2 and pl["others"] == [] and not pl["partialled"]
    p = fs.panel(win, extra={"__y": ex.load_target(series)[0]}, use=use)
    g, cos = _old_plane(p.data["__y"].to_numpy(float), p.data[f1].to_numpy(float), p.data[f2].to_numpy(float))
    for k in ("x1", "x2", "y", "yhat", "resid"):
        assert np.allclose(pl["coords"][k], g[k], rtol=1e-10, atol=1e-12), k
    assert math.isclose(pl["cos2_theta"], cos * cos, rel_tol=1e-10)
    assert math.isclose(pl["cos2_theta"], pl["r2"], rel_tol=1e-10)            # k = 2: partial R² = R²


def test_plane_refuses_a_factor_that_is_not_a_regressor(data):
    _, win = data
    with pytest.raises(geo.GeometryError, match="Equity is not a regressor of ES in this model"):
        geo.regression_plane("ES", "equity", "real_yield", win)


# ---- the one-factor ranked strip (138(2)) ---------------------------------------------------------------------------

def test_one_factor_strip(data):
    _, win = data
    strip = geo.compass("dollar", "none", win, use=("dollar",), instruments=["6E", "6B", "NQ"])
    assert strip["strip"] and len(strip["points"]) == 3
    xs = [q["x"] for q in strip["points"]]
    assert xs == sorted(xs, reverse=True)                                       # ranked
    msg = geo.compass("dollar", "gold", win, use=("dollar",))
    assert msg["points"] == [] and msg["message"].startswith("Factor betas (2D) needs two factors")


# ---- the β̃ edge case (138(7)) ---------------------------------------------------------------------------------------

def test_tilde_edge_case_before_real_yield():
    if not REAL:
        pytest.skip("no local futures import (git-ignored; built on each machine)")
    w = risk.Window(days=None, start=dt.date(2000, 1, 3), end=dt.date(2000, 12, 29))
    use = ("real_yield", "gold")
    e = ex.effective("GC", w, use=use)
    assert e["exact"] and e["betas"] == {"gold": 1.0} and e["tilde"] == {}
    assert e["tilde_note"] == "GC: no other chosen factor is available for this window; its own column only"
    b = ex.book_exposure({"GC": 100_000.0}, w, use=use)
    assert b["per_instrument"]["GC"]["note"] == e["tilde_note"]
    gold = {x["factor"]: x["b_usd"] for x in b["b"]}
    assert math.isclose(gold["gold"], 1000.0, rel_tol=1e-12) and "real_yield" not in gold
    m1 = st.response(1, shocks="gold:-5", hyp=["GC:usd:long:100000"], window=w, use=use)["result"]
    assert math.isclose(m1["total_usd"], -5000.0, rel_tol=1e-12)
