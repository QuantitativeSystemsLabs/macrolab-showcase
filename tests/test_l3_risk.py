"""Decision 116 Part A (L3-1): the book, σ_p and Euler contributions, VaR and expected shortfall, the exclusions, the
regime monitor and the API. Synthetic futures files in a temporary folder and a hypothetical book (AI Systems register
13.58: the state fixture it replaces gave the same book, checked by tests/test_decouple_equivalence.py at c44f884); the
real data only under "skipped where absent"."""

import datetime as dt
import json
import math
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from macrolab import regime
from macrolab import risk
from macrolab.series import PROJECT_ROOT

D = dt.date
# The book of the former synthetic state fixture (MCL short 3 at 69.25, M6E long 2 at 1.1500, ZN long 1 at 111.75;
# account value 96,200.00), as hypothetical USD rows: CL −20,775.00, 6E +28,750.00, ZN +111,750.00.
HYP_ROWS = "CL:usd:short:20775.00,6E:usd:long:28750.00,ZN:usd:long:111750.00"
HYP_ACCOUNT = 96200.0
HYP = {"hyp_items": [HYP_ROWS], "hyp_account": HYP_ACCOUNT}


def write_series(base: Path, key: str, dates, returns, report=None):
    base.mkdir(parents=True, exist_ok=True)
    ds = [d.isoformat() for d in dates]
    j = {"dates": [(dates[0] - dt.timedelta(days=1)).isoformat()] + ds, "returns": list(returns),
         "report": report or {"method": "additive", "rolls": 0, "guard_flags": [], "skipped_months": [],
                              "non_positive_prices": []}}
    (base / f"{key}.json").write_text(json.dumps(j), encoding="utf-8")


@pytest.fixture()
def world(tmp_path):
    """Three synthetic families (CL, 6E, ZN) on 300 business days ending Tue 24 Nov 2026, and the hypothetical book's
    arguments (HYP)."""
    base = tmp_path / "futures"
    days = [d.date() for d in pd.bdate_range(end="2026-11-24", periods=300)]
    rng = np.random.default_rng(7)
    for k, s in (("CL", 0.02), ("6E", 0.005), ("ZN", 0.004)):
        write_series(base, k, days, rng.normal(0, s, len(days)).tolist())
    return base, HYP, days


# ---------------------------------------------------------------------------
# σ_p, Euler, annualisation
# ---------------------------------------------------------------------------

def test_sigma_two_by_two_by_hand():
    # Σ = [[0.04, 0.006], [0.006, 0.09]], w = (0.5, −0.25):
    # w′Σw = 0.25·0.04 + 0.0625·0.09 + 2·0.5·(−0.25)·0.006 = 0.01 + 0.005625 − 0.0015 = 0.014125
    cov = np.array([[0.04, 0.006], [0.006, 0.09]])
    sigma, rc = risk.portfolio_risk(np.array([0.5, -0.25]), cov)
    assert sigma == pytest.approx(math.sqrt(0.014125), abs=1e-15)
    # Σw = (0.5·0.04 − 0.25·0.006, 0.5·0.006 − 0.25·0.09) = (0.0185, −0.0195); RC = w·Σw / σ
    assert rc == pytest.approx(np.array([0.5 * 0.0185, -0.25 * -0.0195]) / math.sqrt(0.014125), abs=1e-15)


def test_sigma_three_by_three_by_hand():
    # Σ = diag(0.01, 0.04, 0.09) plus 0.002 between the first two; w = (1, 1, −1):
    # w′Σw = 0.01 + 0.04 + 0.09 + 2·1·1·0.002 = 0.144
    cov = np.array([[0.01, 0.002, 0.0], [0.002, 0.04, 0.0], [0.0, 0.0, 0.09]])
    sigma, rc = risk.portfolio_risk(np.array([1.0, 1.0, -1.0]), cov)
    assert sigma == pytest.approx(math.sqrt(0.144), abs=1e-15) and rc.sum() == pytest.approx(sigma, abs=1e-15)


def test_euler_identity_on_random_books():
    rng = np.random.default_rng(1)
    for _ in range(200):
        k = rng.integers(2, 8)
        a = rng.normal(size=(k, k))
        cov = a @ a.T / k
        w = rng.normal(size=k)
        sigma, rc = risk.portfolio_risk(w, cov)
        assert abs(rc.sum() - sigma) < 1e-12


def test_annualisation_daily_and_weekly(world):
    base, hyp, _ = world
    for freq, p in (("daily", 252), ("weekly", 52)):
        r = risk.book_response(freq=freq, base=base, **hyp)["risk"]
        assert r["sigma_annual"] == pytest.approx(r["sigma_period"] * math.sqrt(p), abs=1e-15)
        assert r["annualisation"] == f"× √{p} ({freq})"
        assert sum(c["rc_period"] for c in r["contributions"]) == pytest.approx(r["sigma_period"], abs=1e-12)


# ---------------------------------------------------------------------------
# VaR and expected shortfall
# ---------------------------------------------------------------------------

def test_historical_var_and_es_hand_sorted_20_losses_at_95():
    # Losses 0.001 … 0.020 (shuffled). ⌈0.95 × 20⌉ = 19: VaR = the 19th smallest = 0.019; ES = mean(0.019, 0.020) =
    # 0.0195; tail count 2.
    losses = np.random.default_rng(2).permutation(np.arange(1, 21) / 1000)
    h = risk.historical(losses, 0.95)
    assert (h["rank"], h["var"], h["es"], h["tail"]) == (19, pytest.approx(0.019), pytest.approx(0.0195), 2)


def test_historical_var_and_es_100_losses_at_99():
    # Losses 0.001 … 0.100: ⌈0.99 × 100⌉ = 99: VaR = 0.099; ES = mean(0.099, 0.100) = 0.0995; tail count 2.
    h = risk.historical(np.arange(100, 0, -1) / 1000, 0.99)
    assert (h["rank"], h["var"], h["es"], h["tail"]) == (99, pytest.approx(0.099), pytest.approx(0.0995), 2)


def test_parametric_constants():
    p95, p99 = risk.parametric(1.0, 0.95), risk.parametric(1.0, 0.99)
    assert p95["z"] == pytest.approx(1.6448536, abs=1e-7) and p95["es_factor"] == pytest.approx(2.0627128, abs=1e-7)
    assert p99["z"] == pytest.approx(2.3263479, abs=1e-7) and p99["es_factor"] == pytest.approx(2.6652142, abs=1e-7)
    assert risk.parametric(0.02, 0.99)["var"] == pytest.approx(0.02 * 2.3263479, abs=1e-9)


def test_var_table_rows_and_labels(world):
    base, hyp, _ = world
    v = risk.var_response(base=base, **hyp)["var"]
    horizons = {(r["method"], r["alpha"], r["horizon"]) for r in v["rows"]}
    assert len(horizons) == 8 and ("historical", 0.99, "10-day") in horizons
    ten = [r for r in v["rows"] if r["horizon"] == "10-day"]
    assert all(r["label"] == risk.SQRT10_LABEL for r in ten)
    one = {(r["method"], r["alpha"]): r for r in v["rows"] if r["horizon"] == "1-day"}
    for (m, a), r in one.items():
        tenr = next(x for x in ten if x["method"] == m and x["alpha"] == a)
        assert tenr["var"] == pytest.approx(r["var"] * math.sqrt(10), abs=1e-15)
    assert one[("historical", 0.99)]["tail_count"] >= 1 and one[("parametric", 0.95)]["tail_count"] is None
    assert risk.HIST_NOTE in v["notes"] and risk.ESTIMATE_NOTE in v["notes"]
    wk = risk.var_response(freq="weekly", base=base, **hyp)["var"]
    assert {r["horizon"] for r in wk["rows"]} == {"1-week"}                     # no 10-day for weekly


# ---------------------------------------------------------------------------
# Exclusions (116(2), 116(3)) and the first-date rule (114(2)(g))
# ---------------------------------------------------------------------------

def cl_series():
    idx = pd.to_datetime(["2020-04-17", "2020-04-20", "2020-04-21", "2020-04-22"])
    return pd.Series([0.01, -3.0596606, np.nan, 0.02], index=idx)


def test_the_cl_switch_on_and_off():
    on, lines_on = risk.apply_exclusions({"CL": cl_series()}, True, [])
    assert [d.date().isoformat() for d in on["CL"].index] == ["2020-04-17", "2020-04-22"]
    assert lines_on == ["excluded: 2020-04-20 to 2020-04-21 (CL): " + risk.CL_EXCLUSION["label"]]
    off, lines_off = risk.apply_exclusions({"CL": cl_series()}, False, [])
    assert len(off["CL"]) == 4 and lines_off == [risk.CL_INCLUDED_LABEL]


def test_a_range_for_one_series_and_for_all():
    s = {"CL": cl_series(), "ES": cl_series() * 0 + 0.001}
    one, lines = risk.apply_exclusions(s, False, [risk.parse_exclusion("2020-04-17,2020-04-17,ES,ES holiday test")])
    assert len(one["ES"]) == 3 and len(one["CL"]) == 4
    assert "excluded: 2020-04-17 to 2020-04-17 (ES): ES holiday test" in lines
    both, _ = risk.apply_exclusions(s, False, [risk.parse_exclusion("2020-04-21,2020-04-22,all,my label, with comma")])
    assert len(both["ES"]) == 2 and len(both["CL"]) == 2
    for bad in ("2020-04-22,2020-04-21,all", "2020-04-21,2020-04-22,BTC", "2020-04-21"):
        with pytest.raises(ValueError):
            risk.parse_exclusion(bad)


def test_first_date_exclusion_blocks_a_held_family(tmp_path):
    base = tmp_path / "f"
    days = [d.date() for d in pd.bdate_range(end="2026-11-24", periods=300)]
    write_series(base, "ES", days, [0.001] * 300)
    write_series(base, "TN", days[-100:], [0.002] * 100)
    panel, echo = risk.window_panel(["ES", "TN"], window=252, held={"TN"}, base=base)
    assert [e["key"] for e in echo["excluded_series"]] == ["TN"]
    assert echo["book_blocked"].startswith("book-level risk not computed for this window: TN: history starts")
    _, ok = risk.window_panel(["ES", "TN"], window=60, held={"TN"}, base=base)
    assert ok["excluded_series"] == [] and ok["book_blocked"] is None


def test_n_and_the_two_k_warning(world):
    base, _, _ = world
    _, echo = risk.window_panel(["CL", "6E", "ZN"], window=5, base=base)
    assert echo["n"] == 5 and echo["warnings"][0] == "Only 5 observations for 3 instruments (fewer than 2 × 3; Section 5)"
    _, echo = risk.window_panel(["CL", "6E", "ZN"], window=30, base=base)
    # 132(4): no 2 × k warning at N = 30; Section 5's daily small-sample warning (N < 60) sits beside N.
    assert echo["n"] == 30 and echo["warnings"] == ["Only 30 daily observations (fewer than 60; Section 5)"]


# ---------------------------------------------------------------------------
# The book and staleness
# ---------------------------------------------------------------------------

def test_book_from_the_hypothetical_rows(world):
    base, hyp, _ = world
    r = risk.book_response(base=base, **hyp)
    b = r["book"]
    cl, eur, zn = b["positions"]
    # The former fixture's notionals: CL short 3 × 100 × 69.25 = −20,775.00; 6E long 2 × 12,500 × 1.1500 = 28,750.00;
    # ZN long 1 × 1,000 × 111.75 = 111,750.00; account value 96,200.00.
    assert (cl["notional_text"], eur["notional_text"], zn["notional_text"]) == ("-20775.00", "28750.00", "111750.00")
    assert b["family_weights"]["CL"] == pytest.approx(-20775 / 96200)
    assert b["gross_leverage"] == pytest.approx((20775 + 28750 + 111750) / 96200)
    assert b["net_leverage"] == pytest.approx((-20775 + 28750 + 111750) / 96200)
    assert r["active"] == {"kind": "hypothetical", "label": "Hypothetical book", "rows": 3}
    none = risk.book_response(base=base)
    assert none["book"] is None and none["message"] == risk.NO_BOOK == (
        "No book: tick 'Use a hypothetical book' above, or enter positions.")


# ---------------------------------------------------------------------------
# The regime monitor
# ---------------------------------------------------------------------------

def test_regime_percentile_by_hand():
    # 1-day volatility is |r| × √252. Values |r| = 0.01, 0.03, 0.02, 0.04, 0.02 (today): rank window = all five;
    # values ≤ today's (0.02): 0.01, 0.02, 0.02 -> 3 of 5 = 0.6.
    r = pd.Series([0.01, -0.03, 0.02, -0.04, 0.02], index=pd.bdate_range("2026-11-16", periods=5))
    p = regime.rank_one("X", r, 1, rk=regime.parse_rank("full"))
    assert p["value"] == pytest.approx(0.02 * math.sqrt(252)) and p["percentile"] == pytest.approx(0.6)
    # 5-day lookback on 10 values: the std (n − 1) of the last 5 returns × √252
    r10 = pd.Series(np.arange(1, 11) / 1000.0, index=pd.bdate_range("2026-11-09", periods=10))
    v = regime.realised(r10, 5)
    assert v.iloc[-1] == pytest.approx(np.std(np.arange(6, 11) / 1000.0, ddof=1) * math.sqrt(252))
    # 135(1)–(2): the 1-year preset is a calendar year; 10 days of history do not cover it: named, not ranked.
    short = regime.rank_one("X", r10, 5, rk=regime.parse_rank("1y"))
    assert short["percentile"] is None and short["not_ranked"].startswith("X: not enough history for this ranking span")


def test_regime_defaults_and_selectors(world):
    base, _, _ = world
    m = regime.monitor(base=base)
    assert (m["lookback"], m["rank"]) == (21, "5y") and m["defaults"] == {"lookback": 21, "rank": "5y"}
    got = {x["key"]: x for x in m["volatility"]}
    assert got["CL"]["imported"] and not got["ES"]["imported"] and set(m["correlation"]["keys"]) == {"CL", "6E", "ZN"}
    with pytest.raises(ValueError):
        regime.monitor(lookback=0, base=base)              # 134(4): a custom reading needs at least 2
    assert regime.monitor(lookback=1, base=base)["notes"] == [regime.ONE_DAY_NOTE]


# ---------------------------------------------------------------------------
# Labels (116(1), (4), (6)) and the 8-day flag (116(7))
# ---------------------------------------------------------------------------

def test_labels_in_the_data_report(tmp_path):
    base = tmp_path / "f"
    days = [D(2026, 11, 13), D(2026, 11, 16)]
    write_series(base, "GC", days, [0.01, 0.02], {"method": "additive", "rolls": 3,
                 "guard_flags": [{"roll_date": "2008-11-28", "days_past": 1}], "skipped_months": ["2025-10"],
                 "non_positive_prices": []})
    write_series(base, "DXY", [D(1967, 1, 31), D(2026, 11, 24)], [0.0, 0.001])
    rep = {r["key"]: r for r in risk.data_report(base, today=D(2026, 11, 25))}
    gc = rep["GC"]
    assert gc["flags"][0]["label"] == "held into first position day (pre-2009)"
    assert gc["zero_gap_rolls"] == [{"month": "2025-10", "label": "roll not detectable (zero gap); returns unaffected"}]
    assert gc["age_days"] == 9 and "stale" not in gc        # 142(2) replaced the 8-day flag (the export status)
    assert rep["DXY"]["label"] == "reconstructed before March 1973 (TradingView back-calculation)"
    assert rep["DXY"]["age_days"] == 1 and rep["ES"]["imported"] is False


# ---------------------------------------------------------------------------
# The API (local only)
# ---------------------------------------------------------------------------

def test_api_routes_are_local_and_validate(world, monkeypatch):
    from macrolab import app as web
    base, hyp, _ = world
    monkeypatch.setattr(risk, "FUTURES_DIR", base)
    c = TestClient(web.app)
    j = c.get(f"/api/factors/book?window=60&freq=daily&cl=false&excl=2026-11-02,2026-11-03,all,test&hyp={HYP_ROWS}").json()
    assert j["settings"]["window"] == 60 and j["settings"]["exclude_cl"] is False
    assert any("test" in x for x in j["settings"]["exclusions"])
    assert c.get("/api/factors/var?freq=hourly").status_code == 400
    assert c.get("/api/factors/book?excl=bad").status_code == 400
    assert c.get("/api/factors/regime?lookback=0").status_code == 400
    far = TestClient(web.app, client=("203.0.113.5", 1234))
    for path in ("/api/factors/book", "/api/factors/var", "/api/factors/regime"):
        assert far.get(path).status_code == 403
    assert c.get("/factors").status_code == 200


def test_the_factors_page_wiring():
    from macrolab import app as web
    c = TestClient(web.app)
    page = c.get("/factors").text
    for needle in ('id="fx-controls"', 'id="fx-cl"', 'id="fx-excl"', 'href="#book"', 'href="#regime"', 'id="fx-var"',
                   'id="fx-heat"', 'id="fx-data"', "Exclude CL 20–21 Apr 2020 (May contract expiry, negative settlement)",
                   "/static/js/factors.js", 'data-disc="fx-source"'):
        assert needle in page, needle
    js = c.get("/static/js/factors.js").text
    for needle in ("/api/factors/book?", "/api/factors/var?", "/api/factors/regime?", "held into first position day (pre-2009)",
                   "roll not detectable (zero gap); returns unaffected"):
        assert needle in js, needle
    assert "http://" not in js and "https://" not in js                           # never an outside host
