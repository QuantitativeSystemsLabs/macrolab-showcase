"""Milestone 5b: market-timing models, added-variable plot, rolling betas, residual diagnostics
(build spec Sections 6 and 8C; Section 9 "Milestone 5 decisions" 1, 8 and 10; brief of 20 November)."""

import hashlib
import math

import numpy as np
import pandas as pd
import pytest
import statsmodels.api as sm
from fastapi.testclient import TestClient
from statsmodels.stats.diagnostic import acorr_ljungbox
from statsmodels.stats.stattools import jarque_bera

from macrolab import regression as rg
from macrolab import series as sr
from macrolab import stats
from macrolab.app import app

REL = 1e-10
X8 = np.array([0.01, -0.02, 0.03, 0.00, -0.01, 0.02, -0.03, 0.015])
Y8 = np.array([0.012, -0.010, 0.040, 0.001, -0.004, 0.025, -0.012, 0.020])


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


# ---------------------------------------------------------------------------
# Timing models, by hand
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("model,term", [("hm", "spy_up"), ("tm", "spy_sq")])
def test_timing_models_match_the_normal_equations(model, term):
    g = np.maximum(X8, 0) if model == "hm" else X8 ** 2
    X = pd.DataFrame({"spy": X8, term: g})
    _, ols, nw = rg._fit(Y8, X, lags=1)
    Z = np.column_stack([np.ones(8), X8, g])
    b = np.linalg.solve(Z.T @ Z, Z.T @ Y8)
    assert np.allclose(ols.params.to_numpy(), b, rtol=1e-12)
    block = rg._timing_block(model, ols, nw, X, dof=8 - 2 - 1)
    assert block["gamma"] == pytest.approx(b[2], rel=1e-12)


def test_hm_up_market_beta_uses_the_covariance_term():
    X = pd.DataFrame({"spy": X8, "spy_up": np.maximum(X8, 0)})
    _, ols, nw = rg._fit(Y8, X, lags=1)
    block = rg._timing_block("hm", ols, nw, X, dof=5)
    up = block["up_beta"]
    assert up["estimate"] == pytest.approx(ols.params["spy"] + ols.params["spy_up"], rel=1e-12)
    cov = nw.cov_params()
    with_cov = math.sqrt(cov.loc["spy", "spy"] + cov.loc["spy_up", "spy_up"] + 2 * cov.loc["spy", "spy_up"])
    assert up["se_nw"] == pytest.approx(with_cov, rel=1e-12)
    assert up["se_nw"] != pytest.approx(math.sqrt(cov.loc["spy", "spy"] + cov.loc["spy_up", "spy_up"]), rel=1e-6)
    assert block["down_beta"]["estimate"] == pytest.approx(ols.params["spy"], rel=1e-12)
    assert block["basis"] == "same-day"


def test_tm_contributions_at_one_and_two_sd():
    X = pd.DataFrame({"spy": X8, "spy_sq": X8 ** 2})
    _, ols, nw = rg._fit(Y8, X, lags=1)
    block = rg._timing_block("tm", ols, nw, X, dof=5)
    s = np.std(X8, ddof=1)
    one, two = block["contributions"]
    assert block["s_x"] == pytest.approx(s, rel=1e-12)
    assert one["estimate"] == pytest.approx(ols.params["spy_sq"] * s ** 2, rel=1e-12)
    assert two["estimate"] == pytest.approx(ols.params["spy_sq"] * (2 * s) ** 2, rel=1e-12)
    assert two["estimate"] == pytest.approx(4 * one["estimate"], rel=1e-12)


@pytest.mark.parametrize("model", ["hm", "tm"])
def test_timing_model_on_real_data(model):
    res = rg.run("aqmix", view="daily", window="latest", model=model, dimson=True)
    terms = [c["term"] for c in res["coefficients"]]
    assert terms == ["spy", "spy_lag1", rg.TIMING[model][0]]  # the lag is linear only; timing term same-day
    assert res["sst"] == pytest.approx(res["ssr"] + res["sse"], rel=REL)
    assert res["timing"]["kind"] == model
    assert res["scatter"]["curve"] == model and res["scatter"]["gamma"] is not None
    assert "interpretation" in res["timing"]["note"] and "not a finding" in res["timing"]["note"]
    assert any("not a finding of skill" in w for w in res["warnings"])
    assert "linear term only" in res["methodology"]["dimson"]
    gamma_row = res["coefficients"][-1]
    assert gamma_row["units"] == rg.TIMING[model][2] and gamma_row["timing"] is True


# ---------------------------------------------------------------------------
# Added-variable plot (Frisch-Waugh-Lovell)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("kwargs", [
    dict(slug="aqmix", view="daily", window="latest", model="macro"),
    dict(slug="synthetic-manager", view="monthly", model="macro"),
])
def test_added_variable_slope_and_residuals_match_the_full_model(kwargs):
    base = rg.run(**kwargs)
    for col in [c["column"] for c in base["added_variable"]["columns"]]:
        res = rg.run(**kwargs, av=col)
        av = res["added_variable"]
        assert av["column"] == col
        assert av["slope"] == pytest.approx(av["beta_full"], rel=REL)
        assert av["sse"] == pytest.approx(res["sse"], rel=REL)


def test_added_variable_for_the_timing_term():
    res = rg.run("aqmix", view="daily", window="latest", model="hm", av="spy_up")
    assert res["added_variable"]["column"] == "spy_up"
    assert res["added_variable"]["slope"] == pytest.approx(res["timing"]["gamma"], rel=REL)


def test_added_variable_defaults_to_the_first_regressor():
    res = rg.run("aqmix", view="daily", window="latest", model="macro", factors=["uup", "spy"], av="not-a-column")
    assert res["added_variable"]["column"] == "uup"
    assert rg.run("aqmix", view="daily", window="latest", model="one")["added_variable"] is None


# ---------------------------------------------------------------------------
# Rolling betas
# ---------------------------------------------------------------------------

def test_rolling_windows_count_and_dates():
    res = rg.run("synthetic-manager", view="monthly", model="one")
    ro = res["rolling"]
    used = res["scatter"]["dates"]
    assert ro["window"] == 24
    assert len(ro["beta"]) == res["n"] - 24 + 1
    assert ro["dates"][0] == used[23] and ro["dates"][-1] == used[-1]  # first point at index window − 1
    # Each point is an ordinary least-squares fit on its 24 rows.
    x, y = np.array(res["scatter"]["x"]), np.array(res["scatter"]["y"])
    for w in (0, len(ro["beta"]) - 1):
        fit = sm.OLS(y[w:w + 24], sm.add_constant(x[w:w + 24])).fit()
        assert ro["beta"][w] == pytest.approx(fit.params[1], rel=1e-9)
        assert ro["se"][w] == pytest.approx(fit.bse[1], rel=1e-9)
        assert ro["band"][w][1] == pytest.approx(fit.params[1] + 1.96 * fit.bse[1], rel=1e-9)


def test_rolling_dimson_sums_b0_and_b1():
    res = rg.run("aqmix", view="daily", window="latest", model="one", dimson=True)
    ro = res["rolling"]
    assert ro["window"] == 63 and ro["summed"] is True
    assert len(ro["beta"]) == res["n"] - 63 + 1
    from macrolab import factors as fx, tearsheet as ts
    data = ts.tearsheet("aqmix", "daily", "latest")
    s = data["series"]
    panel = fx.factor_panel(s["dates"], "daily", ["spy"], s["rf"], "2026-11-19", first_start=data["popup"]["start_date"])
    x = panel["values"]["spy"]
    y = np.array(s["r"]) - np.array(s["rf"])
    Xw = np.column_stack([x[1:64], x[0:63]])  # first window: usable rows 1..63 (row 0 has no lag)
    fit = sm.OLS(y[1:64], sm.add_constant(Xw)).fit()
    assert ro["beta"][0] == pytest.approx(fit.params[1] + fit.params[2], rel=1e-9)
    cov = fit.cov_params()
    assert ro["se"][0] == pytest.approx(math.sqrt(cov[1, 1] + cov[2, 2] + 2 * cov[1, 2]), rel=1e-9)


def test_rolling_macro_follows_the_selected_factor_and_flags_no_ordinary_window():
    res = rg.run("aqmix", view="daily", window="latest", model="macro", av="dfii10", dimson=False)
    assert res["rolling"]["target"] == "dfii10" and res["rolling"]["label"].startswith("beta of Δ 10-year real yield")
    assert res["rolling"]["gap_windows"] == 0


# ---------------------------------------------------------------------------
# Residual diagnostics
# ---------------------------------------------------------------------------

def test_diagnostics_match_statsmodels():
    rng = np.random.default_rng(11)
    e = rng.standard_t(df=5, size=120)
    d = rg._diagnostics(e, 12)
    lb = acorr_ljungbox(e, lags=[5], model_df=0, return_df=True)
    assert d["ljung_box"]["lag"] == 5
    assert d["ljung_box"]["stat"] == pytest.approx(float(lb["lb_stat"].iloc[0]), rel=1e-12)
    assert d["ljung_box"]["p_value"] == pytest.approx(float(lb["lb_pvalue"].iloc[0]), rel=1e-12)
    jb = jarque_bera(e)
    assert d["jarque_bera"]["stat"] == pytest.approx(jb[0], rel=1e-12)
    assert d["jarque_bera"]["p_value"] == pytest.approx(jb[1], rel=1e-12)
    assert d["skewness"] == pytest.approx(stats.skewness(e), rel=1e-12)  # G1, the Section 5 convention
    assert d["excess_kurtosis"] == pytest.approx(stats.excess_kurtosis(e), rel=1e-12)  # G2
    assert len(d["autocorrelations"]) == 5
    assert rg._diagnostics(e, 4)["ljung_box"]["lag"] == 3  # quarterly


# ---------------------------------------------------------------------------
# API and edits
# ---------------------------------------------------------------------------

def test_post_edits_rerun_every_5b_output_and_write_nothing(client):
    path = sr.FIXTURE_SERIES_DIR / "synthetic-manager.json"     # decision 199(3)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    url = "/api/returns/series/synthetic-manager/regression?model=tm"
    base = client.get(url).json()
    edited = client.post(url, json={"edits": {"10": -0.04}}).json()
    assert edited["timing"]["gamma"] != pytest.approx(base["timing"]["gamma"])
    assert edited["added_variable"]["slope"] != pytest.approx(base["added_variable"]["slope"])
    assert edited["rolling"]["beta"] != pytest.approx(base["rolling"]["beta"])
    assert edited["diagnostics"]["jarque_bera"]["stat"] != pytest.approx(base["diagnostics"]["jarque_bera"]["stat"])
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest


def test_api_av_parameter(client):
    res = client.get("/api/returns/series/kmlm/regression?view=monthly&model=macro&factors=spy,uup&av=uup").json()
    assert res["added_variable"]["column"] == "uup"
    assert res["methodology"]["model"].startswith("y = α + Σ β_j")
    assert "Frisch-Waugh-Lovell" in res["methodology"]["added_variable"]


# ---------------------------------------------------------------------------
# Brief of 20 November (Milestone 5 decision 18): A1 summed HM betas, A3 singular windows, A4 partial sums
# ---------------------------------------------------------------------------

def test_hm_betas_on_the_summed_basis_with_dimson():
    res = rg.run("aqmix", view="daily", window="latest", model="hm", dimson=True)
    tm = res["timing"]
    assert tm["basis"].startswith("summed")
    assert tm["down_beta"]["terms"] == ["spy", "spy_lag1"] and tm["up_beta"]["terms"] == ["spy", "spy_lag1", "spy_up"]
    coef = {c["term"]: c for c in res["coefficients"]}
    b0, b1, g = coef["spy"]["estimate"], coef["spy_lag1"]["estimate"], coef["spy_up"]["estimate"]
    assert tm["down_beta"]["estimate"] == pytest.approx(b0 + b1, rel=1e-12)
    assert tm["up_beta"]["estimate"] == pytest.approx(b0 + b1 + g, rel=1e-12)


def test_linear_combination_se_is_the_full_quadratic_form():
    rng = np.random.default_rng(5)
    X = pd.DataFrame({"spy": rng.normal(size=60), "spy_lag1": rng.normal(size=60)})
    X["spy_up"] = np.maximum(X["spy"], 0)
    y = 0.3 * X["spy"] + 0.1 * X["spy_lag1"] + 0.2 * X["spy_up"] + rng.normal(size=60)
    _, ols, nw = rg._fit(y.to_numpy(), X, lags=2)
    terms = ["spy", "spy_lag1", "spy_up"]
    for res in (ols, nw):
        cov = res.cov_params()
        a = np.array([0.0, 1.0, 1.0, 1.0])  # const, spy, spy_lag1, spy_up
        est, se = rg.linear_combination(res.params, cov, terms)
        assert est == pytest.approx(float(a @ res.params.to_numpy()), rel=1e-12)
        assert se == pytest.approx(math.sqrt(a @ cov.to_numpy() @ a), rel=1e-12)
        no_cov = math.sqrt(sum(cov.loc[t, t] for t in terms))
        assert se != pytest.approx(no_cov, rel=1e-6)  # the covariances really enter


def test_rolling_skips_a_singular_window():
    n = 40
    rng = np.random.default_rng(9)
    dates = pd.bdate_range("2026-01-05", periods=n)
    x = rng.normal(size=n)
    z = rng.normal(size=n)
    z[:30] = 0.0  # this factor does not move in the first 30 rows: windows inside them are singular
    X = pd.DataFrame({"spy": x, "dgs10": z}, index=dates)
    y = 0.5 * x + 0.01 * z + rng.normal(size=n)
    ro = rg._rolling(y, X, "spy", False, 24, dates, "macro")
    total = n - 24 + 1
    assert ro["skipped_windows"] == 30 - 24 + 1  # windows ending at rows 23..29 lie entirely in the zero stretch
    assert len(ro["beta"]) == total - ro["skipped_windows"]
    assert all(np.isfinite(ro["beta"]))


@pytest.mark.parametrize("kwargs", [
    dict(slug="aqmix", view="daily", window="latest", model="macro"),
    dict(slug="synthetic-manager", view="monthly", model="macro"),
])
def test_added_variable_partial_sums(kwargs):
    base = rg.run(**kwargs)
    coef = {c["term"]: c for c in base["coefficients"]}
    for col in [c["column"] for c in base["added_variable"]["columns"]]:
        res = rg.run(**kwargs, av=col)
        av = res["added_variable"]
        ex = np.array(av["x"])
        assert av["ssr_partial"] == pytest.approx(av["slope"] ** 2 * np.sum(ex ** 2), rel=REL)
        assert av["sst_partial"] == pytest.approx(av["ssr_partial"] + av["sse"], rel=REL)
        assert av["sse"] == pytest.approx(res["sse"], rel=REL)
        t = coef[col]["t_ols"]
        assert av["partial_r2"] == pytest.approx(t ** 2 / (t ** 2 + res["dof"]), rel=REL)
        assert len(av["yhat"]) == len(av["x"]) == len(av["dates"])
