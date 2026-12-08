"""Decision 204: five repairs to the Portfolio Construction Lab (paths-lab Part 0).

(1) inverse volatility starts once its trailing window exists; (2) the deflated Sharpe ratio's variance in one unit;
(3) DXY an excess-return input; (4) a saved portfolio does not show an unrevealed holdout; (5) studies are deleted as
files only (no route)."""
from __future__ import annotations

import json
import math

import numpy as np
import pandas as pd
import pytest

from macrolab import app as web
from macrolab import factors as fx
from macrolab import portfolio as pf
from macrolab import series as sr

RF = 0.0001


@pytest.fixture
def world(tmp_path, monkeypatch):
    rng = np.random.default_rng(204)
    idx = pd.bdate_range("2024-01-02", periods=300)
    data = {"A": pd.Series(rng.normal(0.0004, 0.010, 300), index=idx),
            "B": pd.Series(rng.normal(0.0002, 0.004, 300), index=idx)}
    monkeypatch.setenv("MACROLAB_PORTFOLIO_DIR", str(tmp_path / "pf"))
    monkeypatch.setattr(pf, "load_input", lambda k: (data[k], "daily", False, f"Series {k}"))
    monkeypatch.setattr(fx, "risk_free_for", lambda dates, freq: [RF] * len(dates))
    return data


# (1) ------------------------------------------------------------------------

def test_inverse_volatility_starts_with_its_window(world):
    out = pf.evaluate({"inputs": ["A", "B"], "rule": "invvol", "rebalance": "never", "lookback_rows": 21}, record=False)
    dates = world["A"].index
    assert out["dates"][0] == f"{dates[22]:%Y-%m-%d}"                # 21 rows before the decision row (row 21)
    w = out["weights"][0]
    assert all(x > 0 for x in w) and sum(w) == pytest.approx(1.0)
    inv = 1 / np.array([np.std(world[k].iloc[0:21], ddof=1) for k in ("A", "B")])
    assert w == pytest.approx(list(inv / inv.sum()), rel=1e-12)
    g = pf.evaluate({"inputs": ["A", "B"], "rule": "invvol", "rebalance": "never", "lookback_rows": 21, "gross": 1.5},
                    record=False)
    assert sum(g["weights"][0]) == pytest.approx(1.5)


def test_an_earlier_explicit_start_is_refused(world):
    with pytest.raises(pf.PortfolioError, match=r"Inverse volatility needs 21 rows before the first allocation: "
                                                r"start on or after \d{4}-\d\d-\d\d\."):
        pf.evaluate({"inputs": ["A", "B"], "rule": "invvol", "lookback_rows": 21, "lookback_from": "2024-01-10"},
                    record=False)


def test_fixed_and_equal_start_on_the_first_common_date(world):
    for cfg in ({"rule": "equal"}, {"rule": "fixed", "weights": {"A": 0.3, "B": 0.7}}):
        out = pf.evaluate({"inputs": ["A", "B"], "rebalance": "monthly", **cfg}, record=False)
        assert out["dates"][0] == f"{world['A'].index[0]:%Y-%m-%d}"


# (2) ------------------------------------------------------------------------

def test_v_from_annualised_ratios_in_the_results_period():
    d = pf.dsr(0.30, 120, 0.0, 3.0, [0.6, 1.0], 12)
    v = np.var([0.6, 1.0], ddof=1) / 12
    assert d["variance"] == pytest.approx(v) and d["sr0"] == pytest.approx(pf.sr0(2, v))
    daily = pf.dsr(0.04, 1500, 0.0, 3.0, [0.6, 1.0], 252)
    assert daily["variance"] == pytest.approx(np.var([0.6, 1.0], ddof=1) / 252)


def test_a_mixed_frequency_study(world, monkeypatch):
    pf.evaluate({"inputs": ["A", "B"], "rule": "equal"}, study_name="Mixed")
    idx = pd.date_range("2015-01-31", periods=100, freq="ME")
    rng = np.random.default_rng(5)
    monthly = {"M": pd.Series(rng.normal(0.006, 0.03, 100), index=idx)}
    base = pf.load_input
    monkeypatch.setattr(pf, "load_input", lambda k: (monthly[k], "monthly", False, "M") if k == "M" else base(k))
    m = pf.evaluate({"inputs": ["M"], "rule": "equal"}, study_name="Mixed")
    st = pf.load_study(None, "Mixed")
    ann = [t["sharpe"] for t in st["trials"]]
    v = float(np.var(ann, ddof=1)) / 12
    assert m["deflated"]["kind"] == "dsr" and m["deflated"]["variance"] == pytest.approx(v)
    assert m["deflated"]["sr0"] == pytest.approx(pf.sr0(2, v))


def test_the_worked_example_unchanged():
    sr_ = 2.5 / math.sqrt(250)
    assert pf.sr0(100, 0.5 / 250) == pytest.approx(0.1132, abs=5e-5)
    assert pf.psr(sr_, 1250, -3.0, 10.0, pf.sr0(100, 0.5 / 250)) == pytest.approx(0.9004, abs=5e-4)


# (3) ------------------------------------------------------------------------

def test_dxy_is_an_excess_input(monkeypatch):
    from macrolab import risk
    monkeypatch.setattr(risk, "load_series", lambda k, base=None: pd.Series([0.001, 0.002],
                                                                           index=pd.bdate_range("2024-01-02", periods=2)))
    assert pf.load_input("DXY")[2] is True
    assert "DXY" in pf.DXY_NOTE and "carry" in pf.DXY_NOTE


# (4) ------------------------------------------------------------------------

HCFG = {"inputs": ["A", "B"], "rule": "equal", "rebalance": "monthly", "holdout_from": "2024-10-01",
        "holdout_to": "2025-02-28"}


def test_an_unrevealed_holdout_is_not_saved(world):
    s = pf.save_portfolio(HCFG, "Hold", "hold")
    assert s["last"] < "2024-10-01" and s["range_note"] == pf.LOOKBACK_ONLY
    ser = sr.load("pf-hold")
    assert ser["returns"][-1]["date"] < "2024-10-01" and pf.LOOKBACK_ONLY in ser["notes"]
    pf.reveal(HCFG)
    s2 = pf.save_portfolio(HCFG, "Hold", "hold", replace=True)
    assert s2["last"] >= "2025-02-01" and s2["range_note"] == ""
    assert sr.load("pf-hold")["returns"][-1]["date"] == s2["last"]


def test_an_old_record_is_cut_when_next_read(world):
    pf.save_portfolio({k: v for k, v in HCFG.items() if not k.startswith("holdout")}, "Old", "old")
    path = pf.saved_path("pf-old")
    rec = json.loads(path.read_text(encoding="utf-8"))
    for k in ("range", "range_note", "lookback"):
        rec.pop(k, None)
    rec["config"].update(holdout_from="2024-10-01", holdout_to="2025-02-28")     # as an old file holding the holdout
    path.write_text(json.dumps(rec), encoding="utf-8")
    ser = sr.load("pf-old")
    assert all(not ("2024-10-01" <= x["date"] <= "2025-02-28") for x in ser["returns"])
    assert pf.CUT_NOTE in ser["notes"]
    again = json.loads(path.read_text(encoding="utf-8"))
    assert again["cut_note"] == pf.CUT_NOTE and again["range"] == "lookback"


# (5) ------------------------------------------------------------------------

def test_no_route_deletes_a_study():
    paths = {getattr(r, "path", "") for r in web.app.routes}
    assert not any("study" in p and "delete" in p for p in paths)
    assert "/api/portfolio/studies" in paths
