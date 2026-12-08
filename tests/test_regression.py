"""Milestone 5a: regression lab (build spec Sections 6 and 8C, Section 9 "Milestone 5 decisions").

Hand-checked small examples first (OLS, Newey-West, VIF, Dimson sum, lag rule), then the factor
construction and drop rules on real data, then the API.
"""

import hashlib
import math

import numpy as np
import pandas as pd
import pytest
import statsmodels.api as sm
from fastapi.testclient import TestClient

from macrolab import factors as fx
from macrolab import regression as rg
from macrolab import series as sr
from macrolab.app import app
import needs as nd                                  # decision 214(1): skip without what a test reads

REL = 1e-10


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


# ---------------------------------------------------------------------------
# Hand-checked estimation
# ---------------------------------------------------------------------------

X6 = np.array([0.01, -0.02, 0.03, 0.00, -0.01, 0.02])
Y6 = np.array([0.012, -0.015, 0.031, 0.002, -0.004, 0.018])


def test_ols_by_hand_one_factor():
    # Slope = Σ(x − x̄)(y − ȳ) / Σ(x − x̄)², intercept = ȳ − slope·x̄.
    dx, dy = X6 - X6.mean(), Y6 - Y6.mean()
    slope = np.sum(dx * dy) / np.sum(dx * dx)
    intercept = Y6.mean() - slope * X6.mean()
    _, ols, _ = rg._fit(Y6, pd.DataFrame({"x": X6}), lags=1)
    assert ols.params["x"] == pytest.approx(slope, rel=1e-12)
    assert ols.params["const"] == pytest.approx(intercept, rel=1e-12)
    # Normal equations: (XᵀX)⁻¹Xᵀy.
    Xc = np.column_stack([np.ones(6), X6])
    assert np.allclose(np.linalg.solve(Xc.T @ Xc, Xc.T @ Y6), [intercept, slope], rtol=1e-12)


def test_sst_equals_ssr_plus_sse_by_hand():
    _, ols, _ = rg._fit(Y6, pd.DataFrame({"x": X6}), lags=1)
    yhat = ols.fittedvalues
    sst = np.sum((Y6 - Y6.mean()) ** 2)
    ssr = np.sum((yhat - Y6.mean()) ** 2)  # explained
    sse = np.sum((Y6 - yhat) ** 2)  # residual
    assert ols.centered_tss == pytest.approx(sst, rel=1e-12)
    assert ols.ess == pytest.approx(ssr, rel=1e-12)  # statsmodels "ess" = our SSR (explained)
    assert ols.ssr == pytest.approx(sse, rel=1e-12)  # statsmodels "ssr" = our SSE (residual)
    assert sst == pytest.approx(ssr + sse, rel=REL)


def test_newey_west_matches_hand_coded_bartlett():
    rng = np.random.default_rng(7)
    n, L = 40, 3
    X = rng.normal(size=(n, 2))
    y = 0.001 + X @ np.array([0.5, -0.2]) + rng.normal(scale=0.5, size=n)
    _, ols, nw = rg._fit(y, pd.DataFrame(X, columns=["a", "b"]), lags=L)
    Xc = np.column_stack([np.ones(n), X])
    e = y - Xc @ ols.params.to_numpy()
    S = sum(e[t] ** 2 * np.outer(Xc[t], Xc[t]) for t in range(n))
    for lag in range(1, L + 1):
        w = 1 - lag / (L + 1)
        G = sum(e[t] * e[t - lag] * np.outer(Xc[t], Xc[t - lag]) for t in range(lag, n))
        S = S + w * (G + G.T)
    bread = np.linalg.inv(Xc.T @ Xc)
    V = n / (n - 3) * bread @ S @ bread  # small-sample factor T/(T − k − 1), k = 2
    assert np.allclose(nw.cov_params().to_numpy(), V, rtol=1e-10)


@pytest.mark.parametrize("t,lags", [(252, 4), (69, 3), (4244, 9), (100, 4), (36, 3)])
def test_newey_west_lag_rule(t, lags):
    assert rg.newey_west_lags(t) == lags == math.floor(4 * (t / 100) ** (2 / 9))


def test_vif_by_hand():
    rng = np.random.default_rng(3)
    a = rng.normal(size=50)
    b = 0.8 * a + rng.normal(scale=0.5, size=50)
    c = rng.normal(size=50)
    y = a + b + c + rng.normal(size=50)
    Xc, _, _ = rg._fit(y, pd.DataFrame({"a": a, "b": b, "c": c}), lags=1)
    from statsmodels.stats.outliers_influence import variance_inflation_factor
    r2_a = sm.OLS(a, sm.add_constant(np.column_stack([b, c]))).fit().rsquared
    assert variance_inflation_factor(Xc.to_numpy(), 1) == pytest.approx(1 / (1 - r2_a), rel=1e-10)


# ---------------------------------------------------------------------------
# Factor construction and drop rules
# ---------------------------------------------------------------------------

def test_monthly_price_returns_reproduce_spy_monthly_file():
    built = fx.monthly_price_returns(fx.load_factor("spy")["adj_close"], "2026-11-19")
    stored = fx.load_factor("spy_monthly")
    common = built.index.intersection(stored.index)
    assert len(common) > 400
    assert np.allclose(built.loc[common, "r"], stored.loc[common, "r"], rtol=0, atol=1e-8)  # file keeps 10 digits


def test_monthly_price_returns_first_partial_month_is_incomplete():
    mtum = fx.monthly_price_returns(fx.load_factor("mtum")["adj_close"], "2026-11-19")
    assert mtum.index[0] == pd.Timestamp("2013-04-30") and not mtum["complete"].iloc[0]
    assert mtum["complete"].iloc[1]


def test_monthly_fred_change_by_hand():
    df = fx.load_factor("dgs10")
    f = fx.FACTORS["dgs10"]
    lv = df["level_pct"]
    oct_end = lv[(lv.index >= "2026-10-01") & (lv.index <= "2026-10-31")].iloc[-1]
    sep_end = lv[(lv.index >= "2026-09-01") & (lv.index <= "2026-09-30")].iloc[-1]
    got = fx.monthly_fred_changes(df, f, [pd.Timestamp("2026-10-31")])[0]
    assert got == pytest.approx(round((oct_end - sep_end) * 100, 6), abs=1e-9)


def test_price_factors_enter_as_excess_returns():
    res = rg.run("aqmix", view="daily", window="latest", model="one", dimson=False)
    from macrolab import tearsheet as ts
    data = ts.tearsheet("aqmix", "daily", "latest")
    s = data["series"]
    spy = fx.align_price_factor(fx.load_factor("spy")["adj_close"], pd.DatetimeIndex(s["dates"])).to_numpy()
    x = spy - np.array(s["rf"])
    y = np.array(s["r"]) - np.array(s["rf"])
    beta = sm.OLS(y, sm.add_constant(x)).fit().params[1]
    assert res["coefficients"][0]["estimate"] == pytest.approx(beta, rel=1e-12)


def test_daily_fred_gap_rule_and_dimson_lag_drops():
    plain = rg.run("aqmix", view="daily", window="latest", model="macro", factors=["dfii10"], dimson=False)
    lagged = rg.run("aqmix", view="daily", window="latest", model="macro", factors=["dfii10"], dimson=True)
    from macrolab import tearsheet as ts
    s = ts.tearsheet("aqmix", "daily", "latest")["series"]
    aligned = fx.align_fred_factor(fx.load_factor("dfii10"), fx.FACTORS["dfii10"], pd.DatetimeIndex(s["dates"]))
    gap = aligned["exclude"].to_numpy() == 1
    assert plain["dropped"]["fred_gap"] == int(gap.sum())
    either = gap.copy()
    either[1:] |= gap[:-1]
    either[0] = False  # the first row is dropped as "first row (no lag)" instead
    assert lagged["dropped"]["dimson_first_row"] == 1
    assert lagged["dropped"]["fred_gap"] == int(either.sum())
    assert lagged["n"] == 252 - 1 - int(either.sum())


def test_factor_history_drops_are_reported():
    res = rg.run("aqmix", view="daily", window="full", model="macro", factors=["spy", "mtum"], dimson=False)
    assert res["dropped"]["factor_history"] > 800  # MTUM starts April 2013, AQMIX January 2010
    assert res["methodology"]["sample"]["first_used"] >= "2013-04-19"


def test_monthly_view_has_no_gap_rule_and_no_dimson():
    res = rg.run("synthetic-manager", view="monthly", model="macro", dimson=True)
    assert res["dimson"] is False and res["dimson_sums"] == []
    assert res["dropped"] == {"dimson_first_row": 0, "factor_history": 0, "fred_gap": 0}
    assert res["n"] == 69


# ---------------------------------------------------------------------------
# Outputs
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("kwargs", [
    dict(slug="aqmix", view="daily", window="latest", model="one"),
    dict(slug="aqmix", view="daily", window="latest", model="macro"),
    dict(slug="dbmf", view="daily", window="full", model="macro"),
    dict(slug="kmlm", view="monthly", model="macro"),
    dict(slug="synthetic-manager", view="monthly", model="one"),
])
def test_identity_dof_and_intervals(kwargs):
    res = rg.run(**kwargs)
    assert res["sst"] == pytest.approx(res["ssr"] + res["sse"], rel=REL)
    assert res["r2"] == pytest.approx(res["ssr"] / res["sst"], rel=REL)
    assert res["dof"] == res["n"] - res["k"] - 1
    assert res["nw_lags"] == rg.newey_west_lags(res["n"])
    for c in res["coefficients"]:
        for kind in ("ols", "nw"):
            lo, hi = c[f"ci_{kind}"]
            assert (lo + hi) / 2 == pytest.approx(c["estimate"], rel=1e-9, abs=1e-15)
            assert (hi - lo) / 2 == pytest.approx(res["tcrit"] * c[f"se_{kind}"], rel=1e-9)
            assert c[f"crosses_zero_{kind}"] == (lo < 0 < hi)
        assert c["std_beta"] == pytest.approx(c["estimate"] * c["factor_sd"], rel=1e-12)
        assert c["vif_flag"] == (c["vif"] > 5)


def test_alpha_annualized_by_periods_per_year():
    res = rg.run("synthetic-manager", view="monthly", model="one")
    a, aa = res["alpha"], res["alpha_annual"]
    assert aa["estimate"] == pytest.approx(a["estimate"] * 12, rel=1e-12)
    assert aa["se_nw"] == pytest.approx(a["se_nw"] * 12, rel=1e-12)
    assert aa["t_nw"] == pytest.approx(a["t_nw"], rel=1e-12)


def test_dimson_sum_uses_the_covariance_term():
    res = rg.run("aqmix", view="daily", window="latest", model="one", dimson=True)
    b0, b1 = res["coefficients"]
    s = res["dimson_sums"][0]
    assert s["estimate"] == pytest.approx(b0["estimate"] + b1["estimate"], rel=1e-12)
    # Without the covariance term the SE would differ: check it is really included.
    no_cov = math.sqrt(b0["se_nw"] ** 2 + b1["se_nw"] ** 2)
    assert s["se_nw"] != pytest.approx(no_cov, rel=1e-6)


def test_units_and_display_scale():
    res = rg.run("aqmix", view="daily", window="latest", model="macro",
                 factors=["spy", "dfii10", "vixcls"], dimson=False)
    units = {c["factor"]: (c["units"], c["display_scale"]) for c in res["coefficients"]}
    assert units == {"spy": ("% per %", 1.0), "dfii10": ("% per bp", 100.0), "vixcls": ("% per VIX point", 100.0)}


def test_scatter_is_the_plain_one_factor_fit_on_the_same_rows():
    res = rg.run("aqmix", view="daily", window="latest", model="one", dimson=True)
    sc = res["scatter"]
    assert len(sc["x"]) == res["n"] and sc["plain_line"] is True and sc["squares_all"] is True
    fit = sm.OLS(np.array(sc["y"]), sm.add_constant(np.array(sc["x"]))).fit()
    assert sc["beta"] == pytest.approx(fit.params[1], rel=1e-12)
    assert sc["sst"] == pytest.approx(sc["ssr"] + sc["sse"], rel=REL)
    full = rg.run("aqmix", view="daily", window="full", model="one")
    assert full["scatter"]["squares_all"] is False  # more than 300 points: one highlighted month


def test_methodology_states_sources_and_sample():
    res = rg.run("aqmix", view="daily", window="latest", model="macro", factors=["spy", "dfii10"])
    m = res["methodology"]
    assert m["sample"]["n_used"] == res["n"] and str(res["n"]) in m["sample"]["text"]
    assert "daily" in m["sample"]["text"]
    sources = {f["id"]: f["source"] for f in m["factors"]}
    assert "Yahoo Finance adjusted close of SPY" in sources["spy"]
    assert "FRED series DFII10" in sources["dfii10"]
    assert "DTB3" in m["risk_free"]
    assert f"= {res['nw_lags']} lags" in m["estimation"]


@nd.needs("data/factors/spy.csv", "data/factors/dtb3.csv")
def test_no_fixture_warning_or_key():
    # Decision 199: the design fixture's warning and the answer's "fixture" key went with it.
    res = rg.run("synthetic-manager", view="monthly")
    assert "fixture" not in res and not any("fixture" in w.lower() for w in res["warnings"])


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------

def test_api_get_and_errors(client):
    ok = client.get("/api/returns/series/kmlm/regression?view=monthly&model=macro&factors=spy,gld")
    assert ok.status_code == 200 and ok.json()["factors"] == ["spy", "gld"]
    assert client.get("/api/returns/series/nope/regression").status_code == 404
    assert client.get("/api/returns/series/aqmix/regression?model=macro&factors=xyz").status_code == 400
    assert client.get("/api/returns/series/aqmix/regression?model=tm").status_code == 200  # Milestone 5b
    assert client.get("/api/returns/series/aqmix/regression?model=nope").status_code == 400
    assert len(client.get("/api/returns/factors").json()) == 15   # the 11 Lab 1 factors + TSMOM (156) + AQR TSMOM (158) + the FF presets' availability (164) + the ETF presets' (186)


def test_api_post_edits_change_results_and_write_nothing(client):
    path = sr.FIXTURE_SERIES_DIR / "synthetic-manager.json"     # decision 199(3)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    base = client.get("/api/returns/series/synthetic-manager/regression").json()
    edited = client.post("/api/returns/series/synthetic-manager/regression", json={"edits": {"10": -0.04}}).json()
    assert edited["edited"] is True
    assert edited["coefficients"][0]["estimate"] != pytest.approx(base["coefficients"][0]["estimate"])
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    bad = client.post("/api/returns/series/synthetic-manager/regression", json={"edits": {"10": -1.5}})
    assert bad.status_code == 400


# ---------------------------------------------------------------------------
# Brief of 20 November: Δ names, plain-fit caption data, first row's interval start
# ---------------------------------------------------------------------------

def test_fred_factor_names_carry_delta():
    names = {f["id"]: f["name"] for f in rg.factor_catalog()}
    assert names["dfii10"] == "Δ 10-year real yield (TIPS)"
    assert names["t10yie"] == "Δ 10-year breakeven inflation"
    assert names["dgs2"] == "Δ 2-year Treasury yield"
    assert names["dgs10"] == "Δ 10-year Treasury yield"
    assert names["vixcls"] == "Δ VIX"
    assert names["spy"] == "S&P 500 (SPY)" and names["uup"] == "US dollar (UUP)"  # price factors unchanged
    res = rg.run("aqmix", view="daily", window="latest", model="macro", factors=["spy", "dfii10"], dimson=True)
    assert [c["name"] for c in res["coefficients"]] == [
        "S&P 500 (SPY)", "S&P 500 (SPY) (lag 1)", "Δ 10-year real yield (TIPS)", "Δ 10-year real yield (TIPS) (lag 1)"]
    assert [s["name"] for s in res["dimson_sums"]] == ["S&P 500 (SPY)", "Δ 10-year real yield (TIPS)"]
    assert [f["name"] for f in res["methodology"]["factors"]] == ["S&P 500 (SPY)", "Δ 10-year real yield (TIPS)"]


def test_scatter_reports_the_plain_fit_r2():
    res = rg.run("aqmix", view="daily", window="latest", model="one", dimson=True)
    sc = res["scatter"]
    assert sc["r2"] == pytest.approx(sc["ssr"] / sc["sst"], rel=1e-12)
    assert sc["r2"] != pytest.approx(res["r2"], rel=1e-3)  # the Dimson model's R² differs


def test_first_row_interval_starts_at_the_funds_own_previous_date():
    # SPY trades on d0, d1, d2, d3; the fund has no d1 (its previous date before the window is d0).
    cal = pd.DatetimeIndex(["2026-03-02", "2026-03-03", "2026-03-04", "2026-03-05"])
    closes = pd.Series([100.0, 110.0, 121.0, 133.1], index=cal)
    window = pd.DatetimeIndex(["2026-03-04", "2026-03-05"])
    calendar_rule = fx.align_price_factor(closes, window)  # first start = the calendar day before: d1
    own_interval = fx.align_price_factor(closes, window, first_start="2026-03-02")  # the fund's own d0
    assert calendar_rule.iloc[0] == pytest.approx(121 / 110 - 1)
    assert own_interval.iloc[0] == pytest.approx(121 / 100 - 1)  # exactly the fund's interval, d0 to d2
    assert own_interval.iloc[1] == pytest.approx(133.1 / 121 - 1)  # later rows unchanged
    df = pd.DataFrame({"level_pct": [4.00, 4.10, 4.05, 4.20], "change_bp": [0, 10, -5, 15], "filled": [0, 0, 0, 0]},
                      index=cal)
    fred = fx.align_fred_factor(df, fx.FACTORS["dgs10"], window, first_start="2026-03-02")
    assert fred["change"].iloc[0] == pytest.approx(5.0)  # 4.05 − 4.00 = 5 bp over d0 to d2


def test_regression_passes_the_funds_previous_date_for_a_later_window():
    from macrolab import tearsheet as ts
    data = ts.tearsheet("aqmix", "daily", "latest")
    s = data["series"]
    closes = fx.load_factor("spy")["adj_close"]
    prev = pd.Timestamp(data["popup"]["start_date"])  # the row before the window in the full series
    expected = closes[pd.Timestamp(s["dates"][0])] / closes[prev] - 1 - s["rf"][0]
    res = rg.run("aqmix", view="daily", window="latest", model="one", dimson=False)
    assert res["scatter"]["x"][0] == pytest.approx(expected, rel=1e-12)
