"""Decision 142: weekly rows are complete Friday-to-Friday weeks only, every series read through D_end (142(1)); the
weekly export reminder (142(2)); a mid-week import (142(3)). Stored-data cases need the local futures import
(git-ignored) and skip without it; the export-status table runs on a frozen clock and given store dates."""

import datetime as dt
import hashlib
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from macrolab import exposure as ex
from macrolab import factor_set as fs
from macrolab import futures_calendar as fc
from macrolab import futures_import as fi
from macrolab import return_panel as rp
from macrolab import risk
from macrolab import stress as st

NY = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parents[1]
REAL = (risk.FUTURES_DIR / "ES.json").exists()
real = pytest.mark.skipif(not REAL, reason="no local futures import (git-ignored; built on each machine)")
PINNED = risk.Window(252, end=__import__("datetime").date(2026, 11, 24))   # 147: the 252 days the stored-data figures were written for
HYP = ["MES:c:long:2", "ZN:c:short:1", "MCL:c:long:3"]
ROOTS = list(fc.ROOTS) + ["DXY"]


def at(y, m, d, hh, mm=0):
    return dt.datetime(y, m, d, hh, mm, tzinfo=NY)


def store(day, **over):
    out = {k: day for k in ROOTS}
    out.update(over)
    return out


# ---- 142(1): complete weeks --------------------------------------------------------------------------------------------

@real
def test_es_weekly_ends_at_the_last_complete_week_with_the_note():
    r = ex.regress("ES", PINNED, freq="weekly", use=("real_yield",), points=False)
    assert r["n"] == 51 and r["settings"]["end"] == "2026-11-20"   # 149(3): 52 before the partial first week was dropped (51 before 147(b))
    note = "Weekly rows are complete Friday-to-Friday weeks only; the week ending 2026-11-27 is not complete in the store (last date 2026-11-24)"
    assert any(n.startswith(note) for n in r["settings"]["notes"])


def _weekly_frame(end):
    days = pd.bdate_range(end=end, periods=30)
    s = pd.Series(np.linspace(0.001, 0.002, len(days)), index=days)
    return rp.weekly_panel({"x": s})[0], days[-1].date()             # 151(6): the one weekly aggregation


def test_a_calendar_ending_on_a_friday_keeps_that_week():
    w, d_end = _weekly_frame("2026-11-20")
    kept, dropped = rp.complete_weeks(w, d_end)
    assert dropped == [] and kept.index[-1].date() == dt.date(2026, 11, 20)


def test_a_partial_last_week_is_dropped():
    w, d_end = _weekly_frame("2026-11-24")
    kept, dropped = rp.complete_weeks(w, d_end)
    assert dropped == [dt.date(2026, 11, 27)] and kept.index[-1].date() == dt.date(2026, 11, 20)


def test_a_holiday_friday_week_is_kept():
    days = pd.bdate_range("2027-03-01", "2027-03-25")                       # Good Friday 2027-03-26 not traded
    w = rp.weekly_panel({"x": pd.Series(0.001, index=days)})[0]
    kept, dropped = rp.complete_weeks(w, dt.date(2027, 3, 25))
    assert rp.week_end_day(dt.date(2027, 3, 26)) == dt.date(2027, 3, 25)
    assert dropped == [] and kept.index[-1].date() == dt.date(2027, 3, 26)


@real
def test_the_rates_level_after_d_end_is_not_used():
    """With the window ending 2026-11-24 (the futures store's end when this was written), no weekly row uses a rates
    level after it, whatever the curve holds later."""
    lv = fs.rate_levels()
    assert lv["real_yield"].index.max() >= pd.Timestamp("2026-11-25")
    moved = {k: s.copy() for k, s in lv.items()}
    for s in moved.values():
        s[s.index > pd.Timestamp("2026-11-24")] += 9.99                 # anything after D_end, made absurd
    a = fs.panel(PINNED, "weekly", levels=lv)
    b = fs.panel(PINNED, "weekly", levels=moved)
    pd.testing.assert_frame_equal(a.data, b.data)
    assert a.data.index.max() == pd.Timestamp("2026-11-20")


@real
def test_curves_and_stored_curve_files_are_untouched():
    files = sorted((ROOT / "data" / "curves").glob("us*.csv"))
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    fs.panel(252, "weekly")
    ex.regress("ES", freq="weekly", use=("real_yield",), points=False)
    assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files} == before
    assert fs.rate_levels()["real_yield"].index.max() >= pd.Timestamp("2026-11-25")     # /curves keeps every date


@real
def test_weekly_instrument_panel_and_mode3_end_with_the_factor_panel():
    p, echo = risk.window_panel(["ES", "ZN", "CL"], PINNED, freq="weekly")
    assert echo["end"] == "2026-11-20" and any("2026-11-27 is not complete" in n for n in echo["notes"])
    r = st.response(3, hyp=HYP, hyp_account=100000, window=PINNED, freq="weekly")
    assert r["settings"]["end"] == "2026-11-20" and r["result"]["n"] == p.n
    assert fs.panel(PINNED, "weekly").data.index.max() == pd.Timestamp(echo["end"])


# ---- 142(3): a mid-week import -----------------------------------------------------------------------------------------

def test_mid_week_import_status_and_panels():
    last = store(dt.date(2026, 12, 3))
    s1 = fi.export_status(at(2026, 12, 3, 19), last=last)
    assert s1["state"] == "current" and s1["E"] == "2026-11-27"
    s2 = fi.export_status(at(2026, 12, 4, 18, 30), last=last)
    assert s2["state"] == "due" and s2["E"] == "2026-12-04"
    days = pd.bdate_range(end="2026-12-03", periods=40)
    s = pd.Series(0.001, index=days)
    daily = rp.build({"A": s, "B": s * 2}, "daily")
    weekly = rp.build({"A": s, "B": s * 2}, "weekly")
    assert daily.returns.index.max().date() == dt.date(2026, 12, 3)
    assert weekly.returns.index.max().date() == dt.date(2026, 11, 27)


# ---- 142(2): the export status on a frozen clock ---------------------------------------------------------------------

@pytest.mark.parametrize("now,last,state,e,behind", [
    (at(2026, 11, 27, 15), store(dt.date(2026, 11, 24)), "current", "2026-11-20", 0),
    (at(2026, 11, 27, 18, 30), store(dt.date(2026, 11, 24)), "due", "2026-11-27", 0),
    (at(2026, 11, 30, 8, 59), store(dt.date(2026, 11, 24)), "due", "2026-11-27", 1),
    (at(2026, 11, 30, 9, 0), store(dt.date(2026, 11, 24)), "overdue", "2026-11-27", 1),
    (at(2026, 11, 30, 9, 0), store(dt.date(2026, 11, 27)), "current", "2026-11-27", 0),
    (at(2027, 3, 25, 19), store(dt.date(2027, 3, 19)), "due", "2027-03-25", 0),
])
def test_export_status_table(now, last, state, e, behind):
    s = fi.export_status(now, last=last)
    assert (s["state"], s["E"]) == (state, e)
    if state != "current":
        assert s["business_days_behind"] == behind
    assert set(s) == {"state", "E", "store_last", "lagging", "business_days_behind", "text"}


def test_export_status_texts_and_lagging_roots():
    due = fi.export_status(at(2026, 11, 27, 18, 30), last=store(dt.date(2026, 11, 24)))
    assert due["text"] == ("Weekly export due: the 2026-11-27 settlement is available; the store ends 2026-11-24. "
                           "Export after the close (back-adjust on and off), put the files in the inbox and run "
                           "import-futures.")
    over = fi.export_status(at(2026, 11, 30, 9), last=store(dt.date(2026, 11, 24)))
    assert over["text"] == "Weekly export overdue since 2026-11-27: the store ends 2026-11-24 (1 business day overdue)."   # 143(1)
    lag = fi.export_status(at(2026, 11, 30, 9), last=store(dt.date(2026, 11, 24), GC=dt.date(2026, 11, 20)))
    assert lag["lagging"] == [{"roots": ["GC"], "last": "2026-11-20"}] and lag["store_last"] == "2026-11-20"
    assert lag["text"].endswith("Lagging: GC (2026-11-20).")
    assert fi.EXPORT_PUBLICATION == dt.time(18, 0)


def test_the_8_day_flag_is_gone():
    assert not hasattr(risk, "STALE_EXPORT_DAYS")
    src = (ROOT / "static" / "js" / "factors.js").read_text(encoding="utf-8")
    assert "more than 8 days" not in src


def test_export_pointer_on_the_dropped_week():
    last = store(dt.date(2026, 11, 24))
    # the pointer names the export only when the export is due and E falls in the dropped week
    assert fi.export_pointer(dt.date(2026, 11, 27), now=at(2026, 11, 27, 18, 30), last=last) == fi.POINTER_TEXT
    assert fi.export_pointer(dt.date(2026, 11, 27), now=at(2026, 11, 27, 15), last=last) == ""        # still current
    assert fi.export_pointer(dt.date(2026, 12, 4), now=at(2026, 11, 30, 9), last=last) == ""          # E not in it


def test_143_1_overdue_counts_business_days_since_e():
    s = fi.export_status(at(2026, 12, 2, 10), last=store(dt.date(2026, 11, 24)))      # Wed: Mon, Tue, Wed after E
    assert s["state"] == "overdue" and s["business_days_behind"] == 3
    assert s["text"] == "Weekly export overdue since 2026-11-27: the store ends 2026-11-24 (3 business days overdue)."
