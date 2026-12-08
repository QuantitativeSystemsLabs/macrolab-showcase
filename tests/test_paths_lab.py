"""Decision 205: Lab 5, the path simulator (macrolab/paths.py and its routes).

The stationary block bootstrap, the stated distribution, the account's return, the measures by hand on fixed paths,
reproducibility, the warnings, the draw limit, nothing written, the routes and the demo."""
from __future__ import annotations

import math
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from macrolab import app as web
from macrolab import paths as pa
from macrolab import series as sr

LOCAL = TestClient(web.app, base_url="http://127.0.0.1:8000")


# ---------------------------------------------------------------------------
# The stationary block bootstrap
# ---------------------------------------------------------------------------

def test_block_lengths_average_b():
    rng = np.random.default_rng(11)
    b, n = 8.0, 1_000_000                     # a long history, so a block rarely runs into a restart by chance
    idx = pa.stationary_indices(rng, n, 200_000, b, 1)[0]
    restarts = np.flatnonzero(np.diff(idx) != 1) + 1
    lengths = np.diff(np.concatenate([[0], restarts]))
    m, se = lengths.mean(), lengths.std(ddof=1) / math.sqrt(len(lengths))
    assert abs(m - b) < 3 * se, (m, se)


def test_every_value_is_a_history_value_and_b_1_is_the_ordinary_bootstrap():
    hist = np.array([0.01, -0.02, 0.03, 0.005, -0.007])
    rng = np.random.default_rng(3)
    idx = pa.stationary_indices(rng, len(hist), 50, 3.0, 40)
    assert set(np.unique(hist[idx])) <= set(hist)
    one = pa.stationary_indices(np.random.default_rng(4), 10, 20_000, 1.0, 1)[0]
    # b = 1: every period starts a new block, so successive rows are independent uniform draws
    assert np.mean(np.diff(one) % 10 == 1) == pytest.approx(0.1, abs=0.01)
    counts = np.bincount(one, minlength=10) / len(one)
    assert counts == pytest.approx([0.1] * 10, abs=0.01)


def test_blocks_wrap_round_the_end():
    rng = np.random.default_rng(9)
    idx = pa.stationary_indices(rng, 5, 5000, 1000.0, 1)[0]      # almost never restarts
    steps = list(zip(idx[:-1].tolist(), idx[1:].tolist()))
    assert (4, 0) in set(steps)                                   # the next row after the last is the first
    assert np.mean([(b - a) % 5 == 1 for a, b in steps]) > 0.99   # a restart only with probability 1/b


# ---------------------------------------------------------------------------
# The stated distribution
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("tails,nu", [("normal", 5.0), ("t", 5.0)])
def test_stated_mean_and_volatility(tails, nu):
    rng = np.random.default_rng(1)
    n, mu, sigma, P = 400_000, 0.08, 0.16, 252
    x = pa.stated_draw(rng, mu, sigma, P, tails, nu, n)
    assert abs(x.mean() - mu / P) < 3 * x.std(ddof=1) / math.sqrt(n)
    sd_se = x.std(ddof=1) * math.sqrt((pd.Series(x).kurt() + 2) / (4 * n))   # the s.d.'s standard error
    assert abs(x.std(ddof=1) - sigma / math.sqrt(P)) < 3 * sd_se


def test_student_t_excess_kurtosis():
    rng = np.random.default_rng(2)
    x = pa.stated_draw(rng, 0.0, 0.2, 252, "t", 8.0, 2_000_000)
    assert pd.Series(x).kurt() == pytest.approx(6 / (8 - 4), abs=0.15)


def test_nu_at_or_below_2_is_refused():
    with pytest.raises(pa.PathsError, match="above 2"):
        pa.settings({"source": "stated", "tails": "t", "nu": "2"})


# ---------------------------------------------------------------------------
# The account and the measures
# ---------------------------------------------------------------------------

def test_the_account_by_hand():
    # σ = 0: every draw is μ/P, so W_T = 100 (1 + rf + L μ/P)^T
    o = pa.simulate({"source": "stated", "mu": "12", "sigma": "0", "freq": "monthly", "years": "0.25", "paths": "5",
                     "rf": "6", "leverage": "2", "start": "100"})
    rf = (1.06) ** (1 / 12) - 1
    w = 100 * (1 + rf + 2 * 0.01) ** 3
    assert o["settings"]["periods"] == 3 and o["medians"]["terminal"] == pytest.approx(w, rel=1e-12)
    assert o["medians"]["cagr"] == pytest.approx((w / 100) ** (1 / 0.25) - 1, rel=1e-12)
    assert o["medians"]["maxdd"] == 0.0 and o["ruined"] == 0


def test_a_return_at_or_below_minus_100_percent_stops_the_path():
    o = pa.simulate({"source": "stated", "mu": "-2400", "sigma": "0", "freq": "monthly", "years": "0.25", "paths": "4",
                     "rf": "0"})
    assert o["ruined"] == 4 and o["medians"]["terminal"] == 0.0 and o["medians"]["maxdd"] == -1.0
    assert o["probabilities"]["below_ruin"]["p"] == 1.0 and any("ruined" in w for w in o["warnings"])


def test_the_measures_on_fixed_paths():
    W = np.array([[110.0, 90.0, 120.0], [95.0, 70.0, 80.0], [100.0, 105.0, 99.0], [60.0, 40.0, 45.0]])
    m = pa.measures(W, 100.0, 1.0, 0.20, 0.50)
    assert m["terminal"].tolist() == [120.0, 80.0, 99.0, 45.0]
    assert m["maxdd"] == pytest.approx([90 / 110 - 1, -0.30, 99 / 105 - 1, -0.60])
    assert m["below_start"].tolist() == [False, True, True, True]
    assert m["dd_past"].tolist() == [False, True, False, True]
    assert m["below_ruin"].tolist() == [False, False, False, True]
    s = pa.summarise(m, 100.0)
    assert s["probabilities"]["below_start"]["p"] == 0.75
    assert s["probabilities"]["below_start"]["se"] == pytest.approx(math.sqrt(0.75 * 0.25 / 4))
    assert s["probabilities"]["dd_past"]["p"] == 0.5 and s["probabilities"]["below_ruin"]["p"] == 0.25
    assert s["medians"]["terminal"] == pytest.approx(np.percentile([120, 80, 99, 45], 50))
    assert s["terminal"]["p5"] == pytest.approx(45 + 0.15 * (80 - 45))          # linear interpolation
    assert s["medians"]["cagr"] == pytest.approx(np.percentile([0.2, -0.2, -0.01, -0.55], 50))


def test_the_streaming_loop_equals_the_measures_on_its_own_paths(monkeypatch):
    """The simulator's per-step updates give the same figures as `measures` on the paths they produced."""
    rec = {}
    real = pa.stated_draw

    def keep(*a, **k):
        x = real(*a, **k)
        rec.setdefault("x", []).append(x)
        return x
    monkeypatch.setattr(pa, "stated_draw", keep)
    o = pa.simulate({"source": "stated", "mu": "5", "sigma": "20", "freq": "monthly", "years": "2", "paths": "300",
                     "rf": "3", "leverage": "1.5", "seed": "7"})
    X = np.column_stack(rec["x"])
    rf = 1.03 ** (1 / 12) - 1
    W = 100 * np.cumprod(1 + rf + 1.5 * X, axis=1)
    m = pa.measures(W, 100.0, 2.0, 0.20, 0.50)
    s = pa.summarise(m, 100.0)
    assert o["medians"] == pytest.approx(s["medians"], rel=1e-12)
    for k in ("below_start", "dd_past", "below_ruin"):
        assert o["probabilities"][k]["p"] == s["probabilities"][k]["p"]


# ---------------------------------------------------------------------------
# Reproducibility, warnings, limits, nothing written
# ---------------------------------------------------------------------------

def _hist_source(monkeypatch, n=100, freq="daily"):
    r = pd.Series(np.random.default_rng(0).normal(0.0004, 0.01, n), index=pd.bdate_range("2024-01-02", periods=n))
    h = {"key": "x", "name": "Example", "frequency": freq, "excess_input": True, "returns": r, "excess": r.to_numpy()}
    monkeypatch.setattr(pa, "history", lambda key: h)
    return h


def test_the_same_seed_gives_the_same_paths(monkeypatch):
    _hist_source(monkeypatch)
    a = pa.simulate({"key": "x", "paths": "500", "seed": "5"})
    b = pa.simulate({"key": "x", "paths": "500", "seed": "5"})
    c = pa.simulate({"key": "x", "paths": "500", "seed": "6"})
    assert a == b and a["medians"] != c["medians"]


def test_the_warnings(monkeypatch):
    _hist_source(monkeypatch, n=100)
    o = pa.simulate({"key": "x", "paths": "200"})
    assert pa.LONGER in o["warnings"] and pa.FEW_ROWS.format(n=100) in o["warnings"]
    _hist_source(monkeypatch, n=1000)
    assert pa.simulate({"key": "x", "paths": "200"})["warnings"] == []


def test_the_draw_limit():
    with pytest.raises(pa.PathsError, match=r"Too many draws \(756,000,000\): reduce the paths or the horizon\."):
        pa.simulate({"source": "stated", "paths": "100000", "years": "30"})
    r = LOCAL.get("/api/paths/simulate", params={"source": "stated", "paths": "100000", "years": "30"})
    assert r.status_code == 400 and "Too many draws" in r.json()["detail"]


def test_settings_are_refused_with_how_to_fix():
    for q, m in (({"source": "stated", "paths": "0"}, "Paths"), ({"source": "stated", "years": "31"}, "Horizon"),
                 ({"source": "stated", "leverage": "11"}, "Leverage"), ({"source": "series"}, "Choose a series"),
                 ({"source": "stated", "dd": "0"}, "Drawdown level")):
        with pytest.raises(pa.PathsError, match=m):
            pa.settings(q)


def _snapshot(folder: Path) -> dict:
    return {str(p): p.stat().st_mtime_ns for p in folder.rglob("*") if p.is_file()}


def test_nothing_is_written(tmp_path, monkeypatch):
    before = _snapshot(Path(sr.DATA_DIR))
    pa.simulate({"source": "stated", "paths": "200", "years": "2"})
    if (Path(sr.DATA_DIR) / "series" / "spy.json").exists():
        LOCAL.get("/api/paths/simulate", params={"key": "spy", "paths": "200"})
    assert _snapshot(Path(sr.DATA_DIR)) == before


@pytest.mark.skipif(not (Path(sr.DATA_DIR) / "series" / "spy.json").exists() or
                    not (Path(sr.DATA_DIR) / "factors" / "dtb3.csv").exists(),
                    reason="the Lab 1 files are local and git-ignored")
def test_a_stored_series_is_resampled_on_its_excess_returns():
    h = pa.history("spy")
    o = pa.simulate({"key": "spy", "paths": "1000"})
    assert h["excess_input"] is False and len(h["excess"]) == len(h["returns"])
    assert o["source"]["rows"] == len(h["returns"]) and o["source"]["history"]["years"] > 30
    assert o["settings"]["block"] == 21.0 and o["settings"]["rf_default"]


def test_routes_and_the_demo(monkeypatch):
    j = LOCAL.get("/api/paths/sources").json()
    assert "sources" in j and j["limits"]["draws"] == pa.MAX_DRAWS
    assert LOCAL.get("/research/paths").status_code == 200
    monkeypatch.setattr(web, "DEMO", True)
    for path in ("/research/paths", "/api/paths/sources", "/api/paths/simulate"):
        assert web.demo_blocked("GET", path) == 404, path
