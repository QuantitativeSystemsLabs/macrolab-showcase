"""Decision 203: the Portfolio Construction Lab (macrolab/portfolio.py, its routes, saved portfolios).

Hand-computed portfolios on synthetic inputs, no look-ahead, the deflated Sharpe ratio's worked example (Bailey and López
de Prado 2014) and its one-trial fallback, the probabilistic Sharpe ratio, trials, the holdout, saved portfolios in
usable, Manager Attribution and Portfolio Risk, the Host guard and the demo."""
from __future__ import annotations

import json
import math

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from macrolab import app as web
from macrolab import factors as fx
from macrolab import portfolio as pf
from macrolab import series as sr
from macrolab import usable

LOCAL = TestClient(web.app, base_url="http://127.0.0.1:8000")
RF = 0.0001


def _days(n, start="2024-01-02"):
    return pd.bdate_range(start, periods=n)


def _synthetic(n=400, seed=7):
    rng = np.random.default_rng(seed)
    idx = _days(n)
    return {"A": pd.Series(rng.normal(0.0004, 0.010, n), index=idx),
            "B": pd.Series(rng.normal(0.0002, 0.004, n), index=idx),
            "X": pd.Series(rng.normal(0.0001, 0.008, n), index=idx)}     # an excess-return input (a futures series)


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A temporary store and three synthetic daily inputs (X an excess return); the T-bill a constant 1 bp a day."""
    data = _synthetic()
    monkeypatch.setattr(sr, "DATA_DIR", tmp_path)
    monkeypatch.setattr(pf, "load_input", lambda k: (data[k], "daily", k == "X", f"Series {k}"))
    monkeypatch.setattr(fx, "risk_free_for", lambda dates, freq: [RF] * len(dates))
    return data


def _panel(rows, dates=None, excess=None):
    keys = list(rows)
    idx = pd.DatetimeIndex(dates or [str(d.date()) for d in _days(len(rows[keys[0]]))])
    return {"keys": keys, "returns": pd.DataFrame(rows, index=idx), "rf": np.full(len(idx), RF),
            "excess": excess or {k: False for k in keys}, "frequency": "daily"}


# ---------------------------------------------------------------------------
# Hand-computed portfolios
# ---------------------------------------------------------------------------

def test_equal_weight_monthly_by_hand():
    p = _panel({"A": [0.01, 0.02, -0.01, 0.03], "B": [0.0, 0.01, 0.02, -0.01]},
               dates=["2024-01-30", "2024-01-31", "2024-02-01", "2024-02-02"])
    cfg = pf.normalise({"inputs": ["A", "B"], "rule": "equal", "rebalance": "monthly", "cost_bp": 10}, p)
    res = pf.simulate(p, cfg, 1, 3)
    c = 0.001
    r1 = 0.5 * 0.02 + 0.5 * 0.01                          # first allocation decided on row 0, its cost charged on row 1
    w = np.array([0.5 * 1.02, 0.5 * 1.01]) / (1 + r1)     # drift to the end of January
    tov = abs(w - 0.5).sum()                              # the January-end rebalance back to 1/2, 1/2
    r2 = 0.5 * -0.01 + 0.5 * 0.02
    w3 = np.array([0.5 * 0.99, 0.5 * 1.02]) / (1 + r2)
    r3 = w3 @ np.array([0.03, -0.01])
    assert res["returns"] == pytest.approx([r1 - c * 1.0, r2 - c * tov, r3], abs=1e-15)
    assert [t["turnover"] for t in res["trades"]] == pytest.approx([1.0, tov])
    assert res["weights"][1] == pytest.approx([0.5, 0.5]) and res["weights"][2] == pytest.approx(w3.tolist())


def test_the_return_convention_funded_excess_and_cash():
    p = _panel({"A": [0.0, 0.02, 0.01], "X": [0.0, 0.03, -0.02]}, excess={"A": False, "X": True})
    cfg = pf.normalise({"inputs": ["A", "X"], "rule": "fixed", "weights": {"A": 0.6, "X": 0.5}, "rebalance": "never",
                        "cost_bp": 0}, p)
    res = pf.simulate(p, cfg, 1, 2)
    # R = 0.6 r_A + 0.5 r_X + (1 − 0.6) rf: the excess input needs no cash
    assert res["returns"][0] == pytest.approx(0.6 * 0.02 + 0.5 * 0.03 + 0.4 * RF, abs=1e-15)


def test_fixed_weights_any_sign_and_gross_scale():
    p = _panel({"A": [0.0, 0.01], "B": [0.0, 0.02]})
    res = pf.simulate(p, pf.normalise({"inputs": ["A", "B"], "rule": "fixed", "weights": {"A": 1.5, "B": -0.5},
                                       "rebalance": "never", "cost_bp": 0}, p), 1, 1)
    assert res["returns"][0] == pytest.approx(1.5 * 0.01 - 0.5 * 0.02 + 0.0 * RF, abs=1e-15)
    res = pf.simulate(p, pf.normalise({"inputs": ["A", "B"], "rule": "equal", "gross": 2.0, "rebalance": "never",
                                       "cost_bp": 0}, p), 1, 1)
    assert res["weights"][0] == pytest.approx([1.0, 1.0])


def test_inverse_volatility_by_hand_and_no_look_ahead():
    rng = np.random.default_rng(3)
    A, B = rng.normal(0, 0.02, 10), rng.normal(0, 0.005, 10)
    cfg = {"rule": "invvol", "lookback_rows": 4, "gross": 1.0}
    R = np.column_stack([A, B])
    w, _ = pf.target_weights(cfg, R, 6, ["A", "B"])
    inv = np.array([1 / np.std(A[2:6], ddof=1), 1 / np.std(B[2:6], ddof=1)])
    assert w == pytest.approx(inv / inv.sum(), rel=1e-12)
    R2 = R.copy()
    R2[6:] = 99.0                                          # the rebalance row and every later row
    assert pf.target_weights(cfg, R2, 6, ["A", "B"])[0] == pytest.approx(w, rel=1e-12)


def test_an_input_short_of_the_lookback_gets_weight_zero_and_is_named():
    w, notes = pf.target_weights({"rule": "invvol", "lookback_rows": 5, "gross": 1.0},
                                 np.ones((10, 2)) * 0.01 + np.arange(20).reshape(10, 2) * 1e-4, 3, ["A", "B"])
    assert w == pytest.approx([0.0, 0.0]) and any("A" in n for n in notes)


def test_rebalance_rows_are_the_periods_last_common_dates():
    d = pd.DatetimeIndex(["2024-01-30", "2024-01-31", "2024-02-28", "2024-03-29", "2024-04-01", "2024-07-01"])
    assert pf.rebalance_rows(d, "monthly") == {1, 2, 3, 4}
    assert pf.rebalance_rows(d, "quarterly") == {3, 4}
    assert pf.rebalance_rows(d, "annually") == set() and pf.rebalance_rows(d, "never") == set()


def test_monthly_when_any_input_is_monthly(monkeypatch):
    idx = pd.bdate_range("2024-01-01", "2024-04-30")
    daily = pd.Series(0.001, index=idx)
    monthly = pd.Series([0.01, 0.02, 0.03], index=pd.to_datetime(["2024-01-31", "2024-02-29", "2024-03-31"]))
    monkeypatch.setattr(pf, "load_input", lambda k: (daily, "daily", False, "D") if k == "D"
                        else (monthly, "monthly", False, "M"))
    monkeypatch.setattr(fx, "risk_free_for", lambda dates, freq: [0.0] * len(dates))
    p = pf.panel(["D", "M"], as_of=pd.Timestamp("2024-05-15").date())
    assert p["frequency"] == "monthly" and len(p["returns"]) == 3
    jan = (1.001) ** len(pd.bdate_range("2024-01-01", "2024-01-31")) - 1
    assert p["returns"]["D"].iloc[0] == pytest.approx(jan, rel=1e-12)


def test_common_dates_only_and_dropped_counted(world, monkeypatch):
    a = world["A"]
    monkeypatch.setattr(pf, "load_input", lambda k: ((a, "daily", False, "A") if k == "A"
                                                     else (a.iloc[10:], "daily", False, "B")))
    p = pf.panel(["A", "B"])
    assert len(p["returns"]) == len(a) - 10 and p["dropped"] == 10 and not p["returns"].isna().any().any()


# ---------------------------------------------------------------------------
# The deflated and probabilistic Sharpe ratios
# ---------------------------------------------------------------------------

def test_the_deflated_sharpe_ratio_worked_example():
    """Bailey and López de Prado (2014), Section 6's example: annualised Sharpe 2.5 over 5 years of daily data (T = 1250),
    N = 100 trials with variance 0.5 of their annualised Sharpe ratios, skewness −3, kurtosis 10: SR₀ = 0.1132 per day,
    DSR = 0.9004 (the paper's figures, to their printed decimals)."""
    sr_, v = 2.5 / math.sqrt(250), 0.5 / 250
    s0 = pf.sr0(100, v)
    assert s0 == pytest.approx(0.1132, abs=5e-5)
    assert pf.psr(sr_, 1250, -3.0, 10.0, s0) == pytest.approx(0.9004, abs=5e-4)


def test_one_trial_falls_back_to_the_probabilistic_sharpe_ratio():
    d = pf.dsr(0.05, 500, 0.0, 3.0, [0.8], 252)
    assert d["kind"] == "psr" and d["sentence"] == pf.PSR_SENTENCE
    assert d["value"] == pytest.approx(pf.psr(0.05, 500, 0.0, 3.0, 0.0))
    d2 = pf.dsr(0.05, 500, 0.0, 3.0, [0.8, 0.3, 0.5], 252)
    assert d2["kind"] == "dsr" and d2["sentence"] == pf.DSR_SENTENCE.format(n=3) and d2["value"] < d["value"]


def test_psr_against_zero_by_hand():
    sr_, T = 0.1, 252
    assert pf.psr(sr_, T, 0.0, 3.0) == pytest.approx(0.5 * (1 + math.erf(sr_ * math.sqrt(T - 1) /
                                                                         math.sqrt(1 + 0.5 * sr_ ** 2) / math.sqrt(2))))


# ---------------------------------------------------------------------------
# Trials, the holdout, studies
# ---------------------------------------------------------------------------

CFG = {"inputs": ["A", "B", "X"], "rule": "equal", "rebalance": "monthly", "cost_bp": 5,
       "holdout_from": "2025-01-01", "holdout_to": "2025-07-31"}


def test_a_trial_is_a_distinct_configuration(world):
    a = pf.evaluate(CFG, study_name="Study one")
    assert a["new_trial"] and a["study"]["trials"] == 1 and a["deflated"]["kind"] == "psr"
    b = pf.evaluate(CFG, study_name="Study one")
    assert not b["new_trial"] and b["study"]["trials"] == 1
    c = pf.evaluate({**CFG, "rule": "invvol"}, study_name="Study one")
    assert c["study"]["trials"] == 2 and c["deflated"]["kind"] == "dsr"
    pf.evaluate(CFG, study_name="Study two")
    assert pf.total_trials() == 3 and {s["id"] for s in pf.studies()} == {"study-one", "study-two"}
    log = json.loads((sr.DATA_DIR / "portfolio" / "studies" / "study-one.json").read_text(encoding="utf-8"))
    assert [t["hash"] for t in log["trials"]] == [a["hash"], c["hash"]]


def test_the_holdout_is_withheld_until_revealed(world):
    out = pf.evaluate(CFG)
    assert out["holdout"]["withheld"] and out["lookback"]["to"] < "2025-01-01"
    assert all(d < "2025-01-01" for d in out["dates"])
    r = pf.reveal(CFG)
    assert r["reveals"] == 1 and r["warning"] == "" and all("2025-01-01" <= d <= "2025-07-31" for d in r["dates"])
    assert r["psr"]["value"] == pytest.approx(pf.psr(r["summary"]["sharpe_period"], r["summary"]["n"],
                                                     r["summary"]["skewness"], r["summary"]["kurtosis"], 0.0))
    assert pf.reveal(CFG)["warning"] == pf.REVEAL_WARNING
    again = pf.evaluate(CFG)
    assert again["study"]["reveals"] == 2 and again["reveal_warning"] == pf.REVEAL_WARNING
    log = json.loads((sr.DATA_DIR / "portfolio" / "studies" / "untitled-study.json").read_text(encoding="utf-8"))
    assert len(log["reveals"]) == 2 and log["reveals"][0]["holdout"] == ["2025-01-01", "2025-07-31"]


def test_the_holdout_may_not_overlap_the_lookback(world):
    with pytest.raises(pf.PortfolioError, match="overlaps"):
        pf.evaluate({**CFG, "lookback_from": "2024-06-03", "lookback_to": "2025-03-31"})
    with pytest.raises(pf.PortfolioError, match="no holdout"):
        pf.reveal({k: v for k, v in CFG.items() if not k.startswith("holdout")})


def test_the_reveal_route_needs_a_confirm(world):
    r = LOCAL.post("/api/portfolio/reveal", json={"config": CFG})
    assert r.status_code == 400
    assert LOCAL.post("/api/portfolio/reveal", json={"config": CFG, "confirm": True}).status_code == 200


# ---------------------------------------------------------------------------
# Saved portfolios
# ---------------------------------------------------------------------------

def test_a_saved_portfolio_is_a_series_in_every_lab(world):
    pf.evaluate(CFG)
    before = pf.total_trials()
    s = pf.save_portfolio({**CFG, "holdout_from": None, "holdout_to": None}, "My mix", "my-mix")
    assert s["slug"] == "pf-my-mix" and pf.total_trials() == before          # saving adds no trial
    series = sr.load("pf-my-mix")
    assert series["vehicle"] == "portfolio" and series["provenance"] == "portfolio_lab"
    assert len(series["returns"]) == len(pf.panel(CFG["inputs"])["returns"])
    keys = {lab: {u["key"] for u in usable.series(lab)} for lab in ("manager", "risk", "portfolio")}
    assert all("pf-my-mix" in v for v in keys.values())
    assert any(r["slug"] == "pf-my-mix" and r["group"] == "portfolios" for r in usable.manager_rows())
    with pytest.raises(pf.PortfolioError, match="already exists"):
        pf.save_portfolio(CFG, "My mix", "my-mix")
    pf.save_portfolio(CFG, "My mix", "my-mix", replace=True)
    assert pf.delete_saved("my-mix") == {"deleted": "pf-my-mix"} and not sr.exists("pf-my-mix")


def test_a_saved_portfolio_reproduces_its_configuration(world):
    s = pf.save_portfolio({**CFG, "holdout_from": None, "holdout_to": None}, "Repro", "repro")
    rec = pf.load_saved(s["slug"])
    full = pf.evaluate({**CFG, "holdout_from": None, "holdout_to": None}, record=False)
    assert rec["returns"] == pytest.approx(full["returns"], abs=1e-15) and rec["dates"] == full["dates"]


def test_write_routes_need_the_host_header(world):
    other = TestClient(web.app, base_url="http://localhost:8000")
    for path in ("/api/portfolio/evaluate", "/api/portfolio/reveal", "/api/portfolio/save", "/api/portfolio/delete"):
        assert other.post(path, json={"config": CFG}).status_code == 403, path


def test_no_route_in_the_demo(monkeypatch):
    monkeypatch.setattr(web, "DEMO", True)
    for path in ("/research/portfolio", "/api/portfolio/inputs", "/api/portfolio/saved"):
        assert web.demo_blocked("GET", path) is not None, path
    assert web.demo_blocked("POST", "/api/portfolio/evaluate") is not None


def test_a_daily_portfolio_is_a_portfolio_risk_usd_row(world):
    pf.save_portfolio({**CFG, "holdout_from": None, "holdout_to": None}, "Risk row", "risk-row")
    from macrolab import book_measures as bm
    assert bm.resolve("pf-risk-row") == "pf-risk-row" and bm.is_builtin("pf-risk-row")
    r = bm.returns("pf-risk-row")
    assert len(r) == len(pf.load_saved("pf-risk-row")["returns"])
    j = LOCAL.get("/api/factors/book", params={"hyp": "pf-risk-row:sh:long:10", "hacct": 100000})
    assert j.status_code == 400 and bm.RETURNS_ONLY in j.json()["detail"]


def test_the_data_line_names_a_saved_portfolio_last_date(world):
    from macrolab import lab1_refresh
    s = pf.save_portfolio({**CFG, "holdout_from": None, "holdout_to": None}, "Dated", "dated")
    assert lab1_refresh.data_status("pf-dated")["fund_last"] == s["last"]
