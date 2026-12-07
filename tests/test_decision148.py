"""Decision 148(1): the futures calendar drops Columbus Day and Veterans Day (CME trades both); Good Friday stays a
holiday; the US-published sources keep the full federal set plus Good Friday (decision 144 unchanged). Synthetic data,
except the roll-guard check, which reads the local futures import (git-ignored; skipped where absent)."""

import datetime as dt

import pandas as pd
import pytest

from macrolab import futures_calendar as fc
from macrolab import futures_import as fi
from macrolab import lab1_refresh
from macrolab import return_panel as rp
from macrolab import risk
from macrolab import update

D = dt.date
NY = fi.NY
REAL = all((risk.FUTURES_DIR / f"{r}.json").exists() for r in fc.ROOTS)


@pytest.mark.parametrize("day,open_", [(D(2025, 10, 13), True), (D(2025, 11, 11), True), (D(2022, 11, 11), True),
                                       (D(2026, 4, 3), False), (D(2026, 11, 26), False), (D(2026, 12, 25), False)])
def test_futures_business_days(day, open_):
    assert fc.is_business_day(day) is open_


def test_the_us_sources_keep_their_calendar():
    for day in (D(2025, 10, 13), D(2025, 11, 11)):
        assert not fc.is_us_business_day(day) and not update.is_business_day(day, "us")
    assert update.is_business_day(D(2025, 10, 13))                   # the weekday rule (decision 50) unchanged
    # /fund's latest completed business day skips Columbus Day as before (decision 144)
    assert lab1_refresh.latest_completed(dt.datetime(2025, 10, 13, 20, 0, tzinfo=NY)) == D(2025, 10, 10)
    assert fc.us_shift(D(2025, 11, 12), -1) == D(2025, 11, 10) and fc.shift(D(2025, 11, 12), -1) == D(2025, 11, 11)


def test_a_veterans_day_friday_ends_its_week_on_friday():
    assert rp.week_end_day(D(2022, 11, 11)) == D(2022, 11, 11)
    days = pd.bdate_range("2022-10-03", "2022-11-11")
    s = pd.Series(0.001, index=days)
    p = rp.build({"A": s, "B": s * 2}, "weekly")
    assert p.returns.index.max().date() == D(2022, 11, 11)
    short = rp.build({"A": s[s.index <= "2022-11-10"]}, "weekly")     # a store ending Thursday: that week is not done
    assert short.returns.index.max().date() == D(2022, 11, 4)


def test_the_reminders_e_for_a_veterans_day_friday():
    assert fi.latest_week_end(dt.datetime(2022, 11, 12, 12, 0, tzinfo=NY)) == D(2022, 11, 11)
    assert fi.latest_week_end(dt.datetime(2033, 11, 12, 12, 0, tzinfo=NY)) == D(2033, 11, 11)


def test_good_friday_still_ends_its_week_on_thursday():
    assert rp.week_end_day(D(2027, 3, 26)) == D(2027, 3, 25)


@pytest.mark.skipif(not REAL, reason="no local futures import (git-ignored; built on each machine)")
def test_every_stored_roots_roll_guards_still_pass():
    """The re-derived rolls and guard flags on the stored history: every flag from 2008 or earlier (115, Part D), 81 in
    all, as before 148(1)."""
    total = 0
    for root in fc.ROOTS:
        j = fi.load_stored(root)
        idx = [D.fromisoformat(d) for d in j["dates"]]
        imp = fi.import_pair(root, pd.DataFrame({"close": j["adj"]}, index=idx),
                             pd.DataFrame({"close": j["raw"]}, index=idx))
        flags = imp.report()["guard_flags"]
        assert all(f["roll_date"] < "2009-01-01" for f in flags), root
        assert [r["date"] for r in imp.rolls] == [r["date"] for r in j["rolls"]], root
        total += len(flags)
    assert total == 81
