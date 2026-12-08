"""Decision 207: the TSMOM factor with settings (207(1)) and time-series momentum as a Portfolio Construction weighting
rule (207(2)).

207(1): the defaults reproduce the stored tsmom.json exactly; each setting moves the factor as it should on synthetic
families; out-of-range settings refused in words; the AQR correlation only with the user's own file. 207(2): the rule
by hand on a three-input panel, no look-ahead, the start rule, the cap, a funded short's cash, trials and the deflated
Sharpe ratio."""
from __future__ import annotations

import math
import re

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from macrolab import app as web
from macrolab import cta_trend as ct
from macrolab import factors as fx
from macrolab import portfolio as pf
from macrolab import risk

LOCAL = TestClient(web.app, base_url="http://127.0.0.1:8000")
RF = 0.0001
LISTS = ("dates", "tsmom", "tsmom_instrument_equal", "sectors", "sector_counts", "K", "S", "start", "k_below_4_days")


def _families(n=900, seed=1):
    """Synthetic families, one per published family: each with its own drift and volatility."""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2015-01-02", periods=n)
    out = {}
    for i, f in enumerate(ct.FAMILIES):
        out[f] = pd.Series(rng.normal(0.0003 * ((i % 3) - 1), 0.005 + 0.002 * i, n), index=idx)
    return out


# ---------------------------------------------------------------------------
# 207(1): the factor with settings
# ---------------------------------------------------------------------------

@pytest.mark.skipif(ct.read() is None, reason="tsmom.json is local and git-ignored")
def test_the_defaults_reproduce_the_stored_factor_exactly():
    stored = ct.read()
    rebuilt = ct.build_with(ct.construction({}))
    for k in LISTS:
        assert rebuilt[k] == stored[k], k
    assert ct.changed(ct.construction({})) == []
    j = LOCAL.get("/api/factors/tsmom", params={"from": "2001-09-20"}).json()
    assert j["construction"]["rebuilt"] is False and j["construction"]["changed"] == []


def test_a_higher_volatility_target_scales_returns_proportionally():
    s = _families()
    a = ct.factor(s, None, vol=0.40)
    b = ct.factor(s, None, vol=0.10)
    assert b["S"].equals(a["S"])
    np.testing.assert_allclose(b["r"].to_numpy(), a["r"].to_numpy() / 4, rtol=1e-12)


def test_a_longer_lookback_flips_later():
    idx = pd.bdate_range("2015-01-02", periods=600)
    r = pd.Series(np.r_[np.full(300, 0.002), np.full(300, -0.002)], index=idx)
    first_neg = {}
    for k in (21, 63, 252):
        x = ct.family_inputs(r, k)
        first_neg[k] = x.index[(x["R252_prev"] < 0).to_numpy()][0]
    assert first_neg[21] < first_neg[63] < first_neg[252]


def test_a_subset_uses_only_those_families_and_names_the_empty_sectors():
    s = _families()
    d = ct.assemble(s, ["ES", "NQ", "ZN"])
    assert max(d["S"]) <= 3 and set(d["sectors"]) == {"Equity", "Rates"}
    assert d["sectors_empty"] == ["FX", "Commodities"]
    ie = ct.factor(s, ["ES", "NQ", "ZN"])
    got = pd.Series(d["tsmom_instrument_equal"], index=pd.to_datetime(d["dates"]), dtype=float).dropna()
    np.testing.assert_allclose(got.to_numpy(), ie["r"].reindex(got.index).to_numpy(), rtol=1e-12)


def test_the_weighting_choice():
    s = _families()
    sec = ct.assemble(s, weighting="sector")
    ins = ct.assemble(s, weighting="instrument")
    assert ins["tsmom"] == ins["tsmom_instrument_equal"] == sec["tsmom_instrument_equal"]
    assert sec["tsmom"] != ins["tsmom"]


def test_the_centre_of_mass_and_warm_up_reach_the_volatility():
    s = _families()["ES"]
    a = ct.family_inputs(s, 252, 60 / 61, 63)
    b = ct.family_inputs(s, 252, 20 / 21, 21)
    assert a["sigma_prev"].first_valid_index() > b["sigma_prev"].first_valid_index()
    sig, _ = ct.ewma_sigma(s.to_numpy(), 20 / 21, 252, 21)
    np.testing.assert_allclose(b["sigma_prev"].to_numpy()[1:], sig[:-1], equal_nan=True)


@pytest.mark.parametrize("q,words", [({"k": "10"}, "signal lookback (rows) must be from 21 to 504"),
                                     ({"vol": "200"}, "volatility target per instrument must be from 5% to 100%"),
                                     ({"com": "5"}, "centre of mass (days) must be from 10 to 250"),
                                     ({"warmup": "300"}, "warm-up (valid returns) must be from 21 to 252"),
                                     ({"weighting": "x"}, "Weighting: sector-equal"),
                                     ({"families": "ES"}, "at least two families"),
                                     ({"families": "ES,XX"}, "Not a futures family")])
def test_out_of_range_settings_are_refused_in_words(q, words):
    with pytest.raises(ct.TrendSettingsError, match=re.escape(words)):
        ct.construction(q)
    r = LOCAL.get("/api/factors/tsmom", params=q)
    if ct.read() is not None:
        assert r.status_code == 400 and words.split(" ")[-1] in r.json()["detail"]


def test_no_aqr_correlation_without_the_users_file(tmp_path):
    s = _families()
    d = ct.assemble(s)
    assert ct.aqr_correlation(d, pd.Timestamp("2016-01-01").date(), pd.Timestamp("2018-06-29").date(),
                              factors_dir=tmp_path) is None


def test_full_months_inside_a_window():
    m = ct.full_months(pd.Timestamp("2024-01-02").date(), pd.Timestamp("2024-03-28").date())
    assert [str(x) for x in m] == ["2024-01", "2024-02", "2024-03"]          # 29 Mar 2024 was Good Friday
    m = ct.full_months(pd.Timestamp("2024-01-03").date(), pd.Timestamp("2024-03-27").date())
    assert [str(x) for x in m] == ["2024-02"]


# ---------------------------------------------------------------------------
# 207(2): the weighting rule
# ---------------------------------------------------------------------------

@pytest.fixture
def world(tmp_path, monkeypatch):
    rng = np.random.default_rng(207)
    idx = pd.bdate_range("2023-01-02", periods=160)
    data = {"A": pd.Series(rng.normal(0.002, 0.010, 160), index=idx),          # funded, drifting up
            "B": pd.Series(rng.normal(-0.002, 0.004, 160), index=idx),         # funded, drifting down: a short
            "X": pd.Series(rng.normal(0.0005, 0.008, 160), index=idx)}         # an excess input
    monkeypatch.setenv("MACROLAB_PORTFOLIO_DIR", str(tmp_path / "pf"))
    monkeypatch.setattr(pf, "load_input", lambda k: (data[k], "daily", k == "X", f"Series {k}"))
    monkeypatch.setattr(fx, "risk_free_for", lambda dates, freq: [RF] * len(dates))
    return data


CFG = {"inputs": ["A", "B", "X"], "rule": "tsmom", "rebalance": "monthly", "cost_bp": 0, "tsmom_k": 20,
       "tsmom_com": 9, "tsmom_warmup": 15, "tsmom_vol": 10}


def _by_hand(data, j, k=20, c=9, m=15, vol=0.10, gross=1.0):
    """Weights decided on row j, written out: the excess returns of rows 0 to j − 1, the sign of the last k, the EWMA
    volatility (δ = c/(c + 1), annualised × 252, defined after m + 1 returns)."""
    w = []
    for key, excess in (("A", False), ("B", False), ("X", True)):
        x = data[key].to_numpy()[:j] - (0 if excess else RF)
        sgn = np.sign(np.prod(1 + x[-k:]) - 1)
        d = c / (c + 1.0)
        mean = var = 0.0
        for v in x:
            mean = (1 - d) * v + d * mean
            var = (1 - d) * (v - mean) ** 2 + d * var
        assert len(x) > m
        w.append(gross / 3 * sgn * vol / math.sqrt(252 * var))
    return np.array(w)


def test_the_rule_by_hand(world):
    out = pf.evaluate(CFG, record=False)
    dates = world["A"].index
    need = max(20, 16) + 1                                    # max(k, m + 1) rows before the decision row, then one
    assert out["dates"][0] == f"{dates[need]:%Y-%m-%d}"
    assert out["trades"][0]["target"] == pytest.approx(list(_by_hand(world, need - 1)), rel=1e-12)
    w0 = np.array(out["weights"][0])
    assert w0[1] < 0                                           # B fell over its signal window: a short
    r = np.array([world[k].iloc[need] for k in ("A", "B", "X")])
    funded = w0[0] + w0[1]
    assert out["returns"][0] == pytest.approx(float(w0 @ r) + (1 - funded) * RF, rel=1e-12)   # the short's cash earns rf
    # each later rebalance: rows strictly before it
    for tr in out["trades"][1:]:
        j = int(np.flatnonzero(dates == pd.Timestamp(tr["date"]))[0])
        assert tr["target"] == pytest.approx(list(_by_hand(world, j)), rel=1e-12)


def test_no_look_ahead(world):
    cfg = pf.normalise(CFG, {"frequency": "daily"})
    keys = ["A", "B", "X"]
    R = np.column_stack([world[k].to_numpy() for k in keys])
    X = R - np.array([RF, RF, 0.0])[None, :]
    j = 80
    w, _ = pf.target_weights(cfg, R, j, keys, X, 252)
    X2 = X.copy()
    X2[j:] = 0.5
    assert pf.target_weights(cfg, R, j, keys, X2, 252)[0] == pytest.approx(w, rel=1e-12)
    pre = pf.tsmom_inputs(X2, cfg, 252)
    assert pf.target_weights(cfg, R, j, keys, X2, 252, pre)[0] == pytest.approx(w, rel=1e-12)


def test_the_start_rule(world):
    with pytest.raises(pf.PortfolioError, match=r"Time-series momentum needs 20 rows before the first allocation"):
        pf.evaluate({**CFG, "lookback_from": "2023-01-10"}, record=False)


def test_the_cap(world):
    out = pf.evaluate({**CFG, "tsmom_cap": 0.3}, record=False)
    assert all(abs(x) <= 0.3 + 1e-12 for t in out["trades"] for x in t["target"])
    assert any("capped" in n for n in out["notes"])
    free = pf.evaluate(CFG, record=False)
    assert max(free["max_abs_weight"].values()) > 0.3 and any("No cap" in n for n in free["notes"])


def test_trials_and_the_deflated_sharpe_ratio(world):
    a = pf.evaluate(CFG, study_name="Trend")
    b = pf.evaluate({**CFG, "tsmom_k": 30}, study_name="Trend")
    assert a["new_trial"] and b["new_trial"] and a["hash"] != b["hash"]
    assert b["study"]["trials"] == 2 and b["deflated"]["kind"] == "dsr"
    assert pf.evaluate(CFG, study_name="Trend")["new_trial"] is False


def test_rule_settings_are_refused_in_words(world):
    for q, m in (({"tsmom_k": 1}, "Signal lookback"), ({"tsmom_vol": 0}, "Volatility target"),
                 ({"tsmom_cap": -1}, "position cap")):
        with pytest.raises(pf.PortfolioError, match=m):
            pf.evaluate({**CFG, **q}, record=False)


def test_other_rules_unchanged_by_the_new_inputs(world):
    """The three existing rules ignore the excess matrix and the precomputation: the same as before 207(2)."""
    for cfg in ({"rule": "equal"}, {"rule": "fixed", "weights": {"A": 0.5, "B": 0.3, "X": 0.2}},
                {"rule": "invvol", "lookback_rows": 20}):
        out = pf.evaluate({"inputs": ["A", "B", "X"], "rebalance": "monthly", **cfg}, record=False)
        assert "max_abs_weight" not in out
