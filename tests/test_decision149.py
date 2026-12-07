"""Decision 149: (3) a partial leading week is dropped; (4) each series is aggregated on its own days (returns
compounded, Δ factors summed) before the weeks are aligned; (2) `lab1_yahoo` and `vix` on the equity-market calendar;
(1) decision 136's saved answers depend only on the pinned window. Synthetic and exact, except the stored-data case,
which copies the local futures import (git-ignored; skipped where absent) and never writes the real store."""

import datetime as dt
import json
import shutil

import numpy as np
import pandas as pd
import pytest

from macrolab import futures_calendar as fc
from macrolab import lab1_refresh
from macrolab import return_panel as rp
from macrolab import risk
from macrolab import update

D = dt.date
NY = update.NY
ROOT = risk.FUTURES_DIR.parents[1]
BEFORE = ROOT / "logs" / "decision136_before.json"
REAL = all((risk.FUTURES_DIR / f"{r}.json").exists() for r in fc.ROOTS) and BEFORE.exists()


def series(start, end, seed=3, drop=()):
    days = [d for d in pd.bdate_range(start, end) if fc.is_business_day(d.date()) and d.date() not in drop]
    rng = np.random.default_rng(seed)
    return pd.Series(rng.normal(0, 0.01, len(days)), index=pd.DatetimeIndex(days))


# ---- 149(3): the partial leading week ---------------------------------------------------------------------------------

def test_a_window_starting_on_a_friday_drops_that_week_with_the_note():
    s = series("2026-10-01", "2026-12-04")
    p = rp.build({"A": s, "B": s * 2}, "weekly", start=D(2026, 11, 6))           # a Friday
    assert p.returns.index.min().date() == D(2026, 11, 13)
    assert "the week ending 2026-11-06 is not complete in the window (window starts 2026-11-06)" in p.notes


def test_a_window_starting_on_a_monday_keeps_that_week():
    s = series("2026-10-01", "2026-12-04")
    p = rp.build({"A": s}, "weekly", start=D(2026, 11, 2))                      # a Monday
    assert p.returns.index.min().date() == D(2026, 11, 6)
    assert not any("not complete in the window" in n for n in p.notes)


def test_a_window_starting_tuesday_after_a_monday_holiday_keeps_that_week():
    assert rp.week_start_day(D(2026, 1, 23)) == D(2026, 1, 20)                  # Martin Luther King Jr. Day 01-19
    s = series("2025-12-01", "2026-02-27")
    p = rp.build({"A": s}, "weekly", start=D(2026, 1, 20))
    assert p.returns.index.min().date() == D(2026, 1, 23)


# ---- 149(4): per-series aggregation, then alignment -------------------------------------------------------------------

def test_each_series_compounds_its_own_days_then_the_weeks_align():
    gf = D(2026, 4, 3)                                                           # Good Friday: ES settles, CL does not
    days = pd.bdate_range("2026-03-23", "2026-04-17")
    rng = np.random.default_rng(7)
    es = pd.Series(rng.normal(0, 0.01, len(days)), index=days)
    cl = pd.Series(rng.normal(0, 0.02, len(days)), index=days).drop(pd.Timestamp(gf))
    df, lead, trail = rp.weekly_panel({"ES": es, "CL": cl}, None, D(2026, 3, 23), D(2026, 4, 17))
    wk = pd.Timestamp("2026-04-03")
    in_week = lambda s: s[(s.index > pd.Timestamp("2026-03-27")) & (s.index <= wk)]
    assert df.loc[wk, "ES"] == pytest.approx(np.prod(1 + in_week(es).to_numpy()) - 1, rel=1e-14)   # 04-03 included
    assert df.loc[wk, "CL"] == pytest.approx(np.prod(1 + in_week(cl).to_numpy()) - 1, rel=1e-14)
    assert len(in_week(es)) == 5 and len(in_week(cl)) == 4
    assert list(df.index.date) == [D(2026, 3, 27), D(2026, 4, 3), D(2026, 4, 10), D(2026, 4, 17)]
    assert lead == [] and trail == []


def test_a_delta_factor_sums_its_daily_changes():
    days = pd.bdate_range("2026-10-01", "2026-11-27")
    level = pd.Series(4.0 + np.cumsum(np.random.default_rng(5).normal(0, 0.03, len(days))), index=days)
    level = level.drop(pd.Timestamp("2026-11-11"))                                # a missing level
    df, _, _ = rp.weekly_panel({"RY": level.diff()}, {"RY": "sum"}, D(2026, 10, 5), D(2026, 11, 27))
    ends = level.groupby(pd.Grouper(freq="W-FRI")).last()
    for f in df.index:
        assert df.loc[f, "RY"] == pytest.approx(ends[f] - ends[f - pd.Timedelta(days=7)], abs=1e-12)


def test_a_week_missing_in_one_series_is_dropped():
    a = series("2026-10-05", "2026-11-27")
    b = a[(a.index < "2026-11-09") | (a.index > "2026-11-13")]                  # no rows at all in the week of 11-13
    df, _, _ = rp.weekly_panel({"A": a, "B": b}, None, D(2026, 10, 5), D(2026, 11, 27))
    assert pd.Timestamp("2026-11-13") not in df.index and pd.Timestamp("2026-11-20") in df.index


# ---- 149(2): the calendars of the US-published sources ----------------------------------------------------------------

@pytest.mark.parametrize("day", [D(2025, 10, 13), D(2025, 11, 11)])
def test_equity_sources_expect_columbus_and_veterans_day(day):
    now = dt.datetime.combine(day, dt.time(20, 0), NY)
    for k in ("lab1_yahoo", "vix"):
        assert update.SOURCES[k].calendar == "equity" and update.expected_latest(update.SOURCES[k], now) == day
    for k in ("us", "us_real", "lab1_fred"):
        assert update.SOURCES[k].calendar == "us" and update.expected_latest(update.SOURCES[k], now) < day
    assert lab1_refresh.latest_completed(now, "equity") == day
    assert lab1_refresh.latest_completed(now, "us") < day


# ---- 149(1): decision 136's answers depend only on the pinned window --------------------------------------------------

@pytest.mark.skipif(not REAL, reason="no local futures import or saved decision 136 answers (git-ignored)")
def test_saved_answers_do_not_move_with_one_more_stored_day(tmp_path, monkeypatch):
    """A copy of the store with one more row after each file's own last date (the next CME trading day): every saved
    answer is unchanged, whatever the store's length (decouple Part 1)."""
    from fastapi.testclient import TestClient
    from macrolab.app import app
    from test_decision136 import _same, freeze_state
    freeze_state(monkeypatch)                 # 166(A): the committed v2 fixture, a frozen date
    store = tmp_path / "futures"
    shutil.copytree(risk.FUTURES_DIR, store, ignore=shutil.ignore_patterns("_prev"))
    for p in store.glob("*.json"):
        j = json.loads(p.read_text(encoding="utf-8"))
        if "dates" not in j or not j.get("returns"):
            continue
        nxt = fc.shift(dt.date.fromisoformat(j["dates"][-1]), 1).isoformat()
        if p.stem == "ES":
            es_next = nxt
        j["dates"].append(nxt)
        j["returns"].append(0.0123)
        for col in ("raw", "adj", "close"):
            if col in j:
                j[col].append(j[col][-1] * 1.0123)
        p.write_text(json.dumps(j), encoding="utf-8")
    monkeypatch.setattr(risk, "FUTURES_DIR", store)
    api = TestClient(app)
    assert risk.load_series("ES").index.max() == pd.Timestamp(es_next)
    before = json.loads(BEFORE.read_text(encoding="utf-8"))
    before.pop("_meta", None)
    bad = []
    for name, rec in before.items():
        r = api.get(rec["url"])
        assert r.status_code == rec["status"], name
        bad += [f"{name}{x}" for x in _same(rec["body"], r.json())]
    assert len(before) == 20 and not bad, "\n".join(bad[:20])                 # 151(7)(e): + VaR, daily and weekly
