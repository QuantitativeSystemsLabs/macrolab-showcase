"""Decision 134, Part A: the Factor betas chart (formerly the compass) carries no book; each point has ±1 standard error
on both axes (the Exposures table's s.e. × the factor's s.d.) and the chart has quadrant labels in words. The book's
factor exposure is Book exposure's bars, bar_k = b_k × s.d._k / A × 100."""

import datetime as dt

import pytest

from macrolab import exposure as ex
from macrolab import factor_set as fs
from macrolab import geometry as geo
from macrolab import risk

from test_decision119 import api, world        # noqa: F401  (pytest fixtures)

REAL = (risk.FUTURES_DIR / "ES.json").exists() and (risk.FUTURES_DIR / "ZN.json").exists()


@pytest.fixture(params=["synthetic", "real"])
def data(request):
    if request.param == "real":
        if not REAL:
            pytest.skip("no local futures import (git-ignored; built on each machine)")
        return request.param, 252
    request.getfixturevalue("world")
    return request.param, 120


# ---- A1: Factor betas: no book, s.e. crosses, quadrant labels ------------------------------------------------------

def test_payload_has_no_book_and_se_crosses_equal_the_exposures_table(data):
    _, win = data
    hold = {"notionals_usd": {"ES": 1_000_000.0}, "source": "hypothetical"}
    for f1, f2 in (("real_yield", "breakeven"), ("equity", "oil"), ("real_yield", "none")):
        c = geo.compass(f1, f2, win, holdings=hold, denominator=1e7, instruments=["NQ", "ZN", "6E", "ES", "GC"])
        assert "book" not in c and c["title"] == "Factor betas (2D)"
        sd = fs.panel(win).data[list(fs.KEYS)].std(ddof=1)
        for p in c["points"]:
            own = fs.FACTOR_SERIES.get(p["key"])
            axes = [(f1, "se_x")] + ([] if f2 == "none" else [(f2, "se_y")])
            if own and own in (f1, f2):
                continue                                                   # the exact point: no s.e.
            r = ex.regress(p["key"], win)
            se = {x["factor"]: x["se_nw"] for x in r["coefficients"] if x["lag"] == 0}
            for f, k in axes:
                assert p[k] == pytest.approx(se.get(f, 0.0) * float(sd[f]), rel=1e-12, abs=1e-15), (p["key"], f)


def test_quadrant_labels_in_words():
    q = geo.quadrants("real_yield", "breakeven")
    assert q["mp"]["text"] == "falls when Δ Real yield rises · rises with Δ Breakeven"
    assert q["pp"]["text"] == "rises with Δ Real yield · rises with Δ Breakeven"
    assert q["mm"]["text"] == "falls when Δ Real yield rises · falls when Δ Breakeven rises"
    assert q["pm"]["text"] == "rises with Δ Real yield · falls when Δ Breakeven rises"
    q2 = geo.quadrants("equity", "oil")
    assert q2["pp"]["text"] == "rises with Equity · rises with Oil"
    assert q2["mm"]["text"] == "falls when Equity rises · falls when Oil rises"
    assert q2["pm"] == {"x": "rises with Equity", "y": "falls when Oil rises",
                        "text": "rises with Equity · falls when Oil rises"}


def test_the_strip_has_no_quadrants_and_no_book(data):
    _, win = data
    c = geo.compass("real_yield", "none", win, instruments=["GC"])
    assert c["strip"] and c["quadrants"] is None and "book" not in c
    assert c["points"][0]["label"] == "GC (Gold left out)"


# ---- A3: the book's factor-exposure bars ---------------------------------------------------------------------------

def test_bars_by_hand_for_20_es_long_and_10_zn_short_on_10m(data):
    _, win = data
    h = ex.hypothetical(ex.parse_rows(["ES:c:long:20,ZN:c:short:10"]))
    n = h["notionals_usd"]
    be = ex.book_exposure(n, win, denominator=10_000_000.0, denominator_label="% of hypothetical account value")
    p = fs.panel(win)
    sd = p.data[p.keys].std(ddof=1)
    es = ex.betas_of(ex.regress("ES", win))                            # β̃: Equity left out
    zn = ex.betas_of(ex.regress("ZN", win))
    bars = {b["factor"]: b["pct"] for b in be["factor_bars"]["bars"]}
    for k in p.keys:
        b_k = (n["ES"] / 100 if k == "equity" else n["ES"] * es.get(k, 0.0) / 100) + n["ZN"] * zn.get(k, 0.0) / 100
        assert bars[k] == pytest.approx(b_k * float(sd[k]) / 10_000_000.0 * 100, rel=1e-12), k
    assert be["factor_bars"]["unit"] == "% of account per 1 standard deviation of the factor"
    assert be["factor_bars"]["denominator_label"] == "% of hypothetical account value"


def test_bars_need_a_denominator(data):
    _, win = data
    be = ex.book_exposure({"NQ": 100000.0}, win)
    assert be["factor_bars"]["bars"] == [] and be["factor_bars"]["message"].startswith("No account value")


@pytest.mark.skipif(not REAL, reason="no local futures import")
def test_an_unavailable_factor_is_named_not_drawn():
    w = risk.Window(start=dt.date(2000, 1, 3), end=dt.date(2000, 12, 29))
    be = ex.book_exposure({"NQ": 100000.0}, w, denominator=1e6)
    keys = {b["factor"] for b in be["factor_bars"]["bars"]}
    assert "real_yield" not in keys and "breakeven" not in keys and "equity" in keys
    assert "Δ Real yield: not available for this window (series starts 2003-01-02)" in be["factor_bars"]["unavailable"]


def test_the_api_carries_the_bars(api):
    j = api.get("/api/factors/book-exposure?window=120&hyp=NQ:usd:long:100000&hacct=1000000").json()
    assert len(j["factor_bars"]["bars"]) == len(fs.KEYS) and j["factor_bars"]["denominator_usd"] == 1e6
    g = api.get("/api/factors/geometry?window=120&view=compass&f1=real_yield&f2=oil&hyp=NQ:usd:long:100000").json()
    assert "book" not in g and g["quadrants"]["pp"]["text"] == "rises with Δ Real yield · rises with Oil"



# ---- Part B: the regime monitor's custom windows (134(4)) ----------------------------------------------------------

import math

import numpy as np
import pandas as pd

from macrolab import regime


def _calendar_default(r):
    """135(1): the default computed independently: 21-day rolling vol × √252; the values whose 21-return window starts
    on or after the reading's end − 5 calendar years; the share ≤ the reading."""
    r = r.dropna()
    v = r.rolling(21).std(ddof=1) * math.sqrt(252)
    end = r.index[-1]
    start = (end - pd.DateOffset(years=5)).date()
    first = pd.Series(r.index, index=r.index).shift(20)
    keep = v.notna() & (first.dt.date >= start)
    win = v[keep]
    return float(v.iloc[-1]), float((win.to_numpy() <= v.iloc[-1]).mean()), len(win)


@pytest.mark.skipif(not REAL, reason="no local futures import")
def test_defaults_equal_the_calendar_5_year_computation():
    j = regime.monitor(series=[])
    raw = {k: risk.load_series(k) for k in regime.SERIES}
    cleaned, _ = risk.apply_exclusions({k: s for k, s in raw.items() if s is not None}, True, [])
    assert j["is_default"] and j["header_notes"] == []
    for v in j["volatility"]:
        value, pctl, n = _calendar_default(cleaned[v["key"]])
        assert v["value"] == pytest.approx(value, rel=1e-12) and v["percentile"] == pytest.approx(pctl, rel=1e-12)
        assert v["rank_obs"] == n and "warning" not in v and "not_ranked" not in v


def test_hand_worked_percentile_l5_h60_days():
    idx = pd.bdate_range("2026-01-05", periods=90)
    r = pd.Series(np.random.default_rng(7).normal(0, 0.01, len(idx)), index=idx)
    out = regime.rank_one("X", r, 5, rk=regime.parse_rank("c60d"))
    end = idx[-1].date()
    hs = end - pd.Timedelta(days=60).to_pytimedelta()
    vols = r.rolling(5).std(ddof=1) * math.sqrt(252)
    vals = [vols.iloc[i] for i in range(4, len(idx)) if idx[i - 4].date() >= hs]   # windows wholly inside H
    today = vols.iloc[-1]
    assert out["value"] == pytest.approx(today, rel=1e-12)
    assert out["percentile"] == pytest.approx(np.mean(np.array(vals) <= today), rel=1e-12)
    assert out["rank_obs"] == len(vals) and out["rank_start"] == hs.isoformat()
    # H / L = returns in H / 5 < 20: the coarse warning, H counted in returns inside the span.
    k = round(int(((idx.date >= hs) & (idx.date <= end)).sum()) / 5)
    assert k < 20 and out["warning"] == f"Only about {k} independent 5-day windows in the ranking span: the percentile is coarse"


@pytest.mark.skipif(not REAL, reason="no local futures import")
def test_2008_reading_against_5_years_and_full_history(capsys):
    five = regime.monitor(rank="c5y", rfrom="2008-09-15", rto="2008-10-10", series=[])
    full = regime.monitor(rank="full", rfrom="2008-09-15", rto="2008-10-10", series=[])
    es5 = next(v for v in five["volatility"] if v["key"] == "ES")
    esf = next(v for v in full["volatility"] if v["key"] == "ES")
    raw = risk.load_series("ES").dropna()
    rr = raw[(raw.index >= "2008-09-15") & (raw.index <= "2008-10-10")]
    assert es5["L"] == len(rr) == 20 and es5["date"] == "2008-10-10" and es5["reading_start"] == "2008-09-15"
    assert es5["value"] == pytest.approx(float(rr.std(ddof=1)) * math.sqrt(252), rel=1e-12)
    assert es5["rank_start"] == "2003-10-10" and esf["rank_start"] == raw.index[0].date().isoformat()
    assert 0.99 < es5["percentile"] <= 1 and 0.99 < esf["percentile"] <= 1
    with capsys.disabled():
        print(f"\nREG2008 ES N {es5['L']} vol {es5['value']:.4%} pct 5y {es5['percentile']:.4%} ({es5['rank_obs']} values) "
              f"full {esf['percentile']:.4%} ({esf['rank_obs']} values)")


def test_calendar_arithmetic_and_month_end_clamping():
    D = dt.date
    assert regime.span_start(D(2026, 11, 24), 5, "y") == D(2021, 11, 24)
    assert regime.months_back(D(2026, 3, 31), 1) == D(2026, 2, 28)
    assert regime.months_back(D(2024, 3, 31), 1) == D(2024, 2, 29)               # leap year
    assert regime.months_back(D(2024, 2, 29), 12) == D(2023, 2, 28)
    assert regime.months_back(D(2026, 1, 15), 2) == D(2025, 11, 15)
    assert regime.span_start(D(2026, 11, 24), 60, "d") == D(2026, 9, 25)
    assert regime.span_start(D(2026, 5, 31), 3, "m") == D(2026, 2, 28)


@pytest.mark.skipif(not REAL, reason="no local futures import")
def test_63_days_against_1_year_warns_once():
    j = regime.monitor(lookback=63, rank="1y", series=[])
    assert j["header_notes"] == ["Only about 4 independent 63-day windows in the ranking span: the percentile is coarse"]


@pytest.mark.skipif(not REAL, reason="no local futures import")
def test_tn_against_a_span_longer_than_its_history_is_named_not_ranked():
    j = regime.monitor(rank="c15y", series=[])
    tn = next(v for v in j["volatility"] if v["key"] == "TN")
    assert tn["percentile"] is None and tn["not_ranked"].startswith("TN: not enough history for this ranking span (history starts ")
    es = next(v for v in j["volatility"] if v["key"] == "ES")
    assert es["percentile"] is not None
    assert next(v for v in regime.monitor(rank="10y", series=[], lookback=21, asof="2020-01-31")["volatility"]
                if v["key"] == "TN")["percentile"] is None          # the presets too


def test_hindsight_label_and_l_below_2_refused():
    idx = pd.bdate_range("2025-01-01", periods=300)
    r = pd.Series(np.random.default_rng(3).normal(0, 0.01, len(idx)), index=idx)
    out = regime.rank_one("X", r, 21, asof=idx[150].date(),
                          rk=regime.parse_rank("range", idx[0].date().isoformat(), idx[-1].date().isoformat()))
    assert out["hindsight"] == "the ranking span includes dates after the reading (hindsight ranking)"
    with pytest.raises(ValueError, match="at least 2"):
        regime.monitor(lookback=0, series=[])
    one = regime.rank_one("X", r, 21, rfrom=idx[5].date(), rto=idx[5].date())
    assert one["percentile"] is None and "at least 2 returns" in one["not_ranked"]


def test_the_api_takes_the_new_windows(api):
    j = api.get("/api/factors/regime?window=120&lookback=5&rank=c60d&series=none").json()
    assert j["ranking"]["kind"] == "span" and j["ranking"]["text"] == "60 days (calendar time)"
    assert api.get("/api/factors/regime?window=120&lookback=1&rank=nonsense&series=none").status_code == 400
