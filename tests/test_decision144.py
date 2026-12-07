"""Decision 144: expected dates skip US holidays for US-published sources (1), and Cboe rows on non-trading days are
dropped by placement on SPY's trading days (2)."""

import datetime as dt
from pathlib import Path

import pandas as pd
import pytest

from macrolab import fetch_fred
from macrolab import lab1_refresh as l1
from macrolab import update as up

from tests.test_decision143 import at, env, run   # noqa: F401  (the synthetic Lab 1 world and its fixture)

US_SOURCES = ("us", "us_real", "lab1_fred", "credit", "h41", "nyfed_repo", "dts_tga")   # 179: credit; 180
EQUITY_SOURCES = ("lab1_yahoo", "vix")      # 149(2): the equity-market calendar


# ---- 144(1): the calendar per source --------------------------------------------------------------------------------

def test_us_sources_use_the_us_calendar_and_the_rest_keep_weekdays():
    for k, src in up.SOURCES.items():
        assert src.calendar == ("us" if k in US_SOURCES else "equity" if k in EQUITY_SOURCES else "weekdays"), k
    # US publishers left on weekdays have no expected date (scheduled checks or every-run sources): nothing to skip.
    for k in ("fed", "us_macro", "auctions_us", "calendar"):
        assert up.SOURCES[k].publish is None, k


def test_thanksgiving_wednesday_to_friday():
    assert up.next_business_day(dt.date(2026, 11, 25), "us") == dt.date(2026, 11, 27)
    assert up.next_business_day(dt.date(2026, 11, 25)) == dt.date(2026, 11, 26)          # weekdays (decision 50)
    assert up.business_days_between(dt.date(2026, 11, 25), dt.date(2026, 11, 27), "us") == 1
    # Friday 11-27 before the 16:15 Yahoo rule: the expected date is Wednesday, not the holiday.
    assert up.expected_latest(up.SOURCES["lab1_yahoo"], at(2026, 11, 27, 12)).isoformat() == "2026-11-25"
    assert up.expected_latest(up.SOURCES["us"], at(2026, 11, 26, 20)).isoformat() == "2026-11-25"
    assert up.expected_latest(up.SOURCES["us"], at(2026, 11, 27, 18)).isoformat() == "2026-11-27"


def test_good_friday_2027_skipped():
    gf = dt.date(2027, 3, 26)
    assert not up.is_business_day(gf, "us") and up.is_business_day(gf)
    assert up.next_business_day(dt.date(2027, 3, 25), "us") == dt.date(2027, 3, 29)
    assert up.expected_latest(up.SOURCES["vix"], at(2027, 3, 26, 20)).isoformat() == "2027-03-25"
    # H.15: Thursday's values at 17:00 on the next business day, Monday 2027-03-29
    assert up.expected_latest(up.SOURCES["lab1_fred"], at(2027, 3, 29, 16, 59)).isoformat() == "2027-03-24"
    assert up.expected_latest(up.SOURCES["lab1_fred"], at(2027, 3, 29, 17)).isoformat() == "2027-03-25"


def test_columbus_day_is_expected_for_yahoo_and_not_for_treasury():
    """149(2) replaces 144's trade-off: NYSE and Yahoo trade on Columbus Day, so lab1_yahoo expects it (2026-10-09
    before 149) and a missing row counts as behind; Treasury's curve (`us`) still skips it."""
    cd = dt.date(2026, 10, 12)                                            # Columbus Day: a federal holiday, NYSE open
    assert not up.is_business_day(cd, "us") and up.is_business_day(cd, "equity")
    src = up.SOURCES["lab1_yahoo"]
    now = at(2026, 10, 12, 20)
    assert up.expected_latest(src, now).isoformat() == "2026-10-12"
    assert up.business_days_between(cd, up.expected_latest(src, now), "equity") == 0
    assert up.business_days_between(dt.date(2026, 10, 9), up.expected_latest(src, now), "equity") == 1   # behind
    assert up.expected_latest(up.SOURCES["us"], now).isoformat() == "2026-10-09"
    assert up.expected_latest(src, at(2026, 10, 13, 16, 15)).isoformat() == "2026-10-13"


def test_fund_lab_data_not_behind_on_friday_after_thanksgiving(env):
    run(env, ["lab1_yahoo", "lab1_fred", "vix"])                         # the synthetic world ends Wednesday 11-25
    # 164: ff is a Lab 1 source too, checked once a day with no expected date (not part of this world)
    rows = {e["source"]: e for e in up.freshness(env, at(2026, 11, 27, 12)) if e["group"] == "lab1" and e["source"] not in ("ff", "tradingview", "equities")}   # 186(5), 191(2.4): no expected date either
    assert set(rows) == {"lab1_yahoo", "lab1_fred", "vix"}
    for k, e in rows.items():
        assert e["status"] == "up to date" and e["business_days_behind"] == 0, (k, e)


def test_stored_us_curves_and_fund_lab_data_now():
    """The machine's own stored dates at Friday 2026-11-27 12:00 New York (skipped where the files are absent)."""
    rows = {e["source"]: e for e in up.freshness(now=at(2026, 11, 27, 12))}
    if not all(rows.get(k, {}).get("last_stored") for k in US_SOURCES):
        pytest.skip("stored US curves or Lab 1 files absent on this machine")
    for k in US_SOURCES:
        assert rows[k]["status"] != "behind", (k, rows[k])


def test_non_us_sources_keep_their_weekday_rules():
    # The Bundesbank's day D at 12:00 Frankfurt on the next weekday: Thanksgiving is an ordinary German business day.
    assert up.expected_latest(up.SOURCES["de"], at(2026, 11, 27, 7)).isoformat() == "2026-11-26"


# ---- 144(2): Cboe rows on non-trading days --------------------------------------------------------------------------

def _cboe(rows):
    lines = ["DATE,OPEN,HIGH,LOW,CLOSE"] + [f"{d},1,1,1,{v}" for d, v in rows]
    return l1.parse_cboe_vix("\n".join(lines) + "\n")


SPY_DAYS = pd.DatetimeIndex(["2026-11-24", "2026-11-25", "2026-11-27", "2026-11-30"])


def test_holiday_row_dropped_and_never_carried():
    lv = _cboe([("11/24/2026", 26.36), ("11/25/2026", 28.29), ("11/26/2026", 26.80), ("11/30/2026", 25.00)])
    out = fetch_fred.to_market_calendar(lv, SPY_DAYS, 1, drop_off_calendar=True)
    assert list(out.index) == list(SPY_DAYS)
    assert pd.Timestamp("2026-11-26") not in out.index
    # 11-27 has no Cboe row: it carries Wednesday's level, never the holiday's 26.80
    assert out.loc["2026-11-27", "level"] == 28.29 and out.loc["2026-11-27", "filled"] == 1
    # Monday's change = level(Monday) − level(previous SPY day), never from the holiday row
    assert out.loc["2026-11-30", "change"] == pytest.approx(25.00 - 28.29, abs=1e-9)
    # the earlier (FRED) rule would have carried the holiday's 26.80 into Friday
    old = fetch_fred.to_market_calendar(lv, SPY_DAYS, 1)
    assert old.loc["2026-11-27", "level"] == 26.80


def test_next_trading_day_change_from_previous_trading_day():
    lv = _cboe([("11/24/2026", 26.36), ("11/25/2026", 28.29), ("11/26/2026", 26.80), ("11/27/2026", 27.50)])
    out = fetch_fred.to_market_calendar(lv, SPY_DAYS[:3], 1, drop_off_calendar=True)
    assert out.loc["2026-11-27", "change"] == pytest.approx(27.50 - 28.29, abs=1e-9)
    assert out.loc["2026-11-27", "filled"] == 0


def test_build_vix_uses_the_drop(env):
    run(env, ["lab1_yahoo"])                                              # SPY's calendar in the synthetic world
    cal = l1.spy_calendar(env.factors_dir)
    rows = [(d.strftime("%m/%d/%Y"), 20 + i * 0.1) for i, d in enumerate(cal)] + [("11/26/2026", 99.0)]
    items, _ = l1.build_vix(_cboe(rows), cal, env.factors_dir)
    text = items[0][1].decode()
    assert "2026-11-26" not in text and "99" not in text
