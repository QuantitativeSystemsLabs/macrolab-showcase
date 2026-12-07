"""Decision 140, Part A: the stability readout and the influence line beside β̂ in every one-factor model (140(3)), and
the "One-factor β̂ (same rows)" column of Lab 3's coefficient table (140(4)). The stored-data cases need the local
futures import (git-ignored, built on each machine) and skip without it."""

import math

import numpy as np
import pandas as pd
import pytest
import statsmodels.api as sm

from macrolab import exposure as ex
from macrolab import factor_set as fs
from macrolab import regression
from macrolab import risk

REAL = (risk.FUTURES_DIR / "ES.json").exists() and (risk.FUTURES_DIR / "6B.json").exists()
real = pytest.mark.skipif(not REAL, reason="no local futures import (git-ignored; built on each machine)")
PINNED = risk.Window(252, end=__import__("datetime").date(2026, 11, 24))   # 147: the 252 days the stored-data figures were written for


def _loop(y, x, window):
    """An independent rolling loop: plain OLS with an intercept per window, slope s.e. √(s² / Σ(x − x̄)²)."""
    b, s = [], []
    for a in range(len(y) - window + 1):
        yw, xw = y[a:a + window], x[a:a + window]
        xc = xw - xw.mean()
        slope = float(xc @ (yw - yw.mean()) / (xc @ xc))
        e = yw - yw.mean() - slope * xc
        b.append(slope)
        s.append(math.sqrt(float(e @ e) / (window - 2) / float(xc @ xc)))
    return np.array(b), np.array(s)


@real
def test_es_on_real_yield_alone_against_an_independent_loop():
    r = ex.regress("ES", PINNED, use=("real_yield",), points=False)
    assert r["n"] == 247 and r["settings"]["rows"] == "shared"  # 147(b): 235 before DXY's holiday rows were dropped
    beta = r["coefficients"][0]["beta"]
    p = fs.panel(PINNED, extra={"__y": ex.load_target("ES")[0]}, use=("real_yield",))
    y, x = p.data["__y"].to_numpy(float), p.data["real_yield"].to_numpy(float)
    full = sm.OLS(y, sm.add_constant(x)).fit()
    assert beta == pytest.approx(full.params[1], rel=1e-10)
    st = r["stability"]
    b, s = _loop(y, x, 63)
    assert st["W"] == len(b) == 247 - 63 + 1 and st["J"] == 3
    assert st["min"] == pytest.approx(b.min(), rel=1e-10) and st["max"] == pytest.approx(b.max(), rel=1e-10)
    assert st["median"] == pytest.approx(np.median(b), rel=1e-10)
    assert st["share_below"] == pytest.approx(np.mean(b < 0), rel=1e-10)
    assert st["share_above"] == pytest.approx(np.mean(b > 0), rel=1e-10)
    assert st["spread"] == pytest.approx(np.std(b, ddof=1) / np.median(s), rel=1e-10)
    assert st["flag"] is False and st["flag_text"] == ""
    assert st["few_windows_text"] == "Too few independent windows (3) to judge stability."
    inf = r["influence"]
    assert inf["threshold"] == pytest.approx(4 / 247) and inf["label"] == "sensitivity, not a corrected estimate"
    assert inf["date"] == "2026-11-20"


def _synthetic(betas, seed=7, sd_e=0.0787):
    """x ~ N(0, 1), y = β x + e with e ~ N(0, sd_e²): the 63-row slope s.e. is about sd_e / √62 ≈ 0.01."""
    rng = np.random.default_rng(seed)
    x = rng.normal(0, 1, len(betas))
    return np.asarray(betas) * x + rng.normal(0, sd_e, len(betas)), x


def test_planted_sign_flip_is_flagged():
    y, x = _synthetic([0.05] * 600 + [-0.05] * 600)
    st = regression.stability(y, x)
    assert st["J"] == 19 and st["spread"] >= 2 and min(st["share_below"], st["share_above"]) >= 0.2
    assert st["flag"] is True and st["flag_text"].startswith("Unstable slope: the 63-row β̂ changes sign")
    assert st["few_windows_text"] == ""


def test_constant_slope_is_not_flagged():
    y, x = _synthetic([0.03] * 1200)
    st = regression.stability(y, x)
    assert st["J"] == 19 and st["spread"] < 2 and st["flag"] is False


def test_monthly_windows_are_24_rows():
    y, x = _synthetic([0.03] * 100)
    st = regression.stability(y, x, freq="monthly")
    assert st["window"] == 24 and st["W"] == 77 and st["J"] == 4


def test_influence_finds_a_planted_outlier_and_refits_without_it():
    y, x = _synthetic([0.03] * 300, seed=3)
    x[137], y[137] = 4.0, -3.0                                        # a planted high-leverage outlier
    dates = pd.bdate_range("2020-01-01", periods=300)
    inf = regression.influence(y, x, dates)
    assert inf["argmax"] == 137 and inf["date"] == dates[137].strftime("%Y-%m-%d")
    res = sm.OLS(y, sm.add_constant(x)).fit()
    d = res.get_influence().cooks_distance[0]
    keep = d <= 4 / 300
    assert inf["n_above"] == int((~keep).sum())
    refit = sm.OLS(y[keep], sm.add_constant(x[keep])).fit()
    assert inf["beta_without"] == pytest.approx(refit.params[1], rel=1e-10)


@real
def test_one_factor_column_for_6b_on_all_seven():
    r = ex.regress("6B", points=False)
    p = fs.panel(252, extra={"__y": ex.load_target("6B")[0]})
    y = p.data["__y"].to_numpy(float)
    for c in r["coefficients"]:
        x = p.data[c["factor"]].to_numpy(float)
        uni = sm.OLS(y, sm.add_constant(x)).fit()
        assert c["beta_uni"] == pytest.approx(uni.params[1], rel=1e-10), c["factor"]
    assert r["stability"] is None and r["influence"] is None          # several regressors: no readout


@real
def test_es_six_factor_column_against_the_brief():
    r = ex.regress("ES", PINNED, points=False)
    ry = next(c for c in r["coefficients"] if c["factor"] == "real_yield")
    assert round(ry["beta"], 3) == -0.007 and round(ry["beta_uni"], 3) == -0.042   # 147(b): 0.004 and -0.036 before


def test_lab1_one_factor_model_carries_the_readout():
    r = regression.run("aqmix", view="daily", model="one")
    st, inf = r["stability"], r["influence"]
    assert st["window"] == 63 and st["W"] == r["n"] - 63 + 1 and st["J"] == r["n"] // 63
    assert st["basis"] == (regression.SAME_DAY_NOTE if r["dimson"] else "")
    assert 0 <= inf["argmax"] < r["n"] and inf["threshold"] == pytest.approx(4 / r["n"])
    assert regression.run("aqmix", view="daily", model="macro")["stability"] is None
