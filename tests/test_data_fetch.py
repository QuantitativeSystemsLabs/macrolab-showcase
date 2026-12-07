"""Fetcher parsing, the FRED gap rule, and factor alignment — all offline, on hand-made data."""

import math

import numpy as np
import pandas as pd
import pytest

from macrolab import factors as fx
from macrolab import fetch_fred, fetch_prices, stats
from macrolab.fetch_prices import FetchError

D = pd.Timestamp


def days(*ss):
    return pd.DatetimeIndex([D(s) for s in ss])


# Mon 2026-11-02 … Fri 2026-11-06
WEEK = days("2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06")


# --- prices -------------------------------------------------------------------------------

def test_clean_closes_strips_time_zone_and_sorts():
    idx = pd.DatetimeIndex(["2026-11-03 00:00", "2026-11-02 00:00"]).tz_localize("America/New_York")
    s = fetch_prices.clean_closes(pd.Series([101.0, 100.0], index=idx))
    assert list(s.index) == [D("2026-11-02"), D("2026-11-03")]
    assert s.index.tz is None and list(s) == [100.0, 101.0]


@pytest.mark.parametrize("values, message", [([100.0, 0.0], "non-positive"), ([100.0, -5.0], "non-positive")])
def test_clean_closes_rejects_bad_prices(values, message):
    with pytest.raises(FetchError, match=message):
        fetch_prices.clean_closes(pd.Series(values, index=WEEK[:2]))


def test_clean_closes_rejects_duplicate_dates():
    with pytest.raises(FetchError, match="duplicate"):
        fetch_prices.clean_closes(pd.Series([1.0, 2.0], index=days("2026-11-02", "2026-11-02")))


def test_closes_to_returns_by_hand():
    closes = pd.Series([100.0, 102.0, 99.96], index=WEEK[:3])
    r = fetch_prices.closes_to_returns(closes)
    # 102/100 − 1 = 2%;  99.96/102 − 1 = −2%
    assert list(r.index) == list(WEEK[1:3])
    assert r.iloc[0] == pytest.approx(0.02) and r.iloc[1] == pytest.approx(-0.02)


# --- FRED parsing ---------------------------------------------------------------------------

@pytest.mark.parametrize("date_header", ["DATE", "observation_date"])
def test_parse_fred_csv_both_header_styles(date_header):
    text = f"{date_header},DGS10\n2026-11-02,4.00\n2026-11-03,.\n2026-11-04,4.05\n"
    s = fetch_fred.parse_csv(text, "DGS10")
    assert list(s.index) == list(WEEK[:3])
    assert s.iloc[0] == 4.00 and math.isnan(s.iloc[1]) and s.iloc[2] == 4.05


def test_parse_fred_csv_rejects_wrong_series():
    with pytest.raises(FetchError, match="unexpected FRED columns"):
        fetch_fred.parse_csv("DATE,DGS2\n2026-11-02,4.0\n", "DGS10")


# --- FRED gap rule (spec Section 4.2) -------------------------------------------------------

def fred_week():
    # Mon 4.00 | Tue "." | Wed 4.05 | Thu row absent | Fri 4.10
    return pd.Series([4.00, np.nan, 4.05, 4.10], index=days("2026-11-02", "2026-11-03", "2026-11-04", "2026-11-06"),
                     name="DGS10")


def test_gap_rule_carries_forward_and_flags():
    out = fetch_fred.to_market_calendar(fred_week(), WEEK, scale=100)
    assert list(out["level"]) == [4.00, 4.00, 4.05, 4.05, 4.10]
    assert list(out["filled"]) == [0, 1, 0, 1, 0]
    # change in bp: first row has nothing to difference against
    assert math.isnan(out["change"].iloc[0])
    assert list(out["change"].iloc[1:]) == [0.0, 5.0, 0.0, 5.0]


def test_gap_rule_exclusion_is_filled_day_and_day_after():
    out = fetch_fred.to_market_calendar(fred_week(), WEEK, scale=100)
    # filled Tue and Thu → exclude Tue, Wed, Thu, Fri; keep Mon
    assert list(fx.exclusion_mask(out["filled"])) == [False, True, True, True, True]


def test_gap_rule_drops_market_days_before_first_value_and_vix_uses_points():
    levels = pd.Series([20.0, 22.5], index=days("2026-11-04", "2026-11-05"), name="VIXCLS")
    out = fetch_fred.to_market_calendar(levels, WEEK, scale=1)
    assert list(out.index) == list(WEEK[2:])
    assert list(out["filled"]) == [0, 0, 1]
    assert out["change"].iloc[1] == pytest.approx(2.5)


def test_gap_rule_ignores_values_on_non_market_days_except_as_carry():
    # FRED quotes Sat 2026-11-07 (not a market day); Mon 11-09 missing → carries Sat's value
    levels = pd.Series([4.00, 4.20], index=days("2026-11-06", "2026-11-07"), name="DGS10")
    cal = days("2026-11-06", "2026-11-09")
    out = fetch_fred.to_market_calendar(levels, cal, scale=100)
    assert list(out["level"]) == [4.00, 4.20]
    assert list(out["filled"]) == [0, 1]


# --- factor files and alignment -------------------------------------------------------------

def test_fred_factor_csv_round_trip(tmp_path):
    f = fx.FACTORS["dgs10"]
    on_cal = fetch_fred.to_market_calendar(fred_week(), WEEK, scale=100)
    path = fx.write_fred_factor(f, on_cal, tmp_path)
    assert path.read_text(encoding="utf-8").splitlines()[0] == "date,level_pct,change_bp,filled"
    back = fx.load_factor("dgs10", tmp_path)
    assert list(back["filled"]) == [0, 1, 0, 1, 0]
    assert list(back["level_pct"]) == [4.00, 4.00, 4.05, 4.05, 4.10]


def test_align_price_factor_matches_fund_intervals():
    closes = pd.Series([100.0, 101.0, 99.0, 100.0, 102.0], index=WEEK)
    # Fund's returns are dated Tue, Thu, Fri (it skipped Wed): intervals Mon→Tue, Tue→Thu, Thu→Fri
    fund_dates = days("2026-11-03", "2026-11-05", "2026-11-06")
    r = fx.align_price_factor(closes, fund_dates)
    assert r.iloc[0] == pytest.approx(101 / 100 - 1)
    assert r.iloc[1] == pytest.approx(100 / 101 - 1)  # two-day interval, not Wed→Thu
    assert r.iloc[2] == pytest.approx(102 / 100 - 1)


def test_align_price_factor_missing_close_is_nan_not_filled():
    closes = pd.Series([100.0, 101.0, 102.0], index=days("2026-11-02", "2026-11-03", "2026-11-05"))
    r = fx.align_price_factor(closes, days("2026-11-03", "2026-11-04", "2026-11-05"))
    assert r.iloc[0] == pytest.approx(0.01)
    assert math.isnan(r.iloc[1]) and math.isnan(r.iloc[2])


def test_align_fred_factor_flags_and_changes():
    f = fx.FACTORS["dgs10"]
    df = fetch_fred.to_market_calendar(fred_week(), WEEK, scale=100).rename(
        columns={"level": f.level_col, "change": f.change_col})
    out = fx.align_fred_factor(df, f, WEEK[1:])  # fund returns Tue–Fri
    assert list(out["change"]) == [0.0, 5.0, 0.0, 5.0]
    assert list(out["filled"]) == [1, 0, 1, 0]
    assert list(out["exclude"]) == [1, 1, 1, 1]

    # A fund whose first return is Wed: the interval Tue→Wed starts on a filled day → excluded
    out = fx.align_fred_factor(df, f, WEEK[2:3])
    assert list(out["exclude"]) == [1]
    # Mon→Tue would be filled itself; a series of just Mon (no prior market day) → change NaN
    out = fx.align_fred_factor(df, f, WEEK[:1])
    assert math.isnan(out["change"].iloc[0]) and list(out["exclude"]) == [1]


def test_align_fred_factor_clean_day_is_kept():
    f = fx.FACTORS["dgs2"]
    levels = pd.Series([4.00, 4.03, 3.98], index=WEEK[:3], name="DGS2")
    df = fetch_fred.to_market_calendar(levels, WEEK[:3], scale=100).rename(
        columns={"level": f.level_col, "change": f.change_col})
    out = fx.align_fred_factor(df, f, WEEK[1:3])
    assert list(out["change"]) == [3.0, -5.0]
    assert list(out["exclude"]) == [0, 0]


# --- monthly S&P 500 ------------------------------------------------------------------------

def test_monthly_from_daily_compounds_and_flags_partial_month():
    idx = days("2026-09-29", "2026-09-30", "2026-10-01", "2026-10-30", "2026-11-02")
    daily = pd.Series([0.01, -0.02, 0.03, 0.01, 0.005], index=idx)
    m = fx.monthly_from_daily(daily, as_of="2026-11-19")
    assert list(m.index) == [D("2026-09-30"), D("2026-10-31"), D("2026-11-30")]
    assert m["r"].iloc[0] == pytest.approx(1.01 * 0.98 - 1)
    assert m["r"].iloc[1] == pytest.approx(1.03 * 1.01 - 1)
    assert list(m["days"]) == [2, 2, 1]
    assert list(m["complete"]) == [True, True, False]
    # once November is over, it is complete
    assert fx.monthly_from_daily(daily, as_of="2026-12-01")["complete"].iloc[-1]


def test_monthly_compounding_equals_month_end_price_ratio():
    rng = np.random.default_rng(7)
    idx = pd.bdate_range("2026-01-01", "2026-06-30")
    closes = pd.Series(100 * np.cumprod(1 + rng.normal(0, 0.01, len(idx))), index=idx)
    m = fx.monthly_from_daily(fetch_prices.closes_to_returns(closes), as_of="2026-07-15")
    month_end = closes.groupby(closes.index.to_period("M")).last()
    assert m["r"].iloc[1:].to_numpy() == pytest.approx((month_end / month_end.shift(1) - 1).iloc[1:].to_numpy())


def test_align_monthly_by_calendar_month_skips_incomplete():
    idx = days("2026-09-30", "2026-10-30", "2026-11-02")
    m = fx.monthly_from_daily(pd.Series([0.01, 0.02, 0.03], index=idx), as_of="2026-11-19")
    r = fx.align_monthly(m, days("2026-08-31", "2026-09-30", "2026-10-31", "2026-11-30"))
    assert math.isnan(r.iloc[0])
    assert r.iloc[1] == pytest.approx(0.01) and r.iloc[2] == pytest.approx(0.02)
    assert math.isnan(r.iloc[3])  # November still in progress


# --- risk-free from the stored DTB3 file ----------------------------------------------------

def test_risk_free_for_uses_section5_rules(tmp_path):
    levels = pd.Series([4.00, np.nan, 4.10], index=WEEK[:3], name="DTB3")
    fx.write_dtb3(levels, tmp_path)
    rf = fx.risk_free_for(WEEK[:4], "daily", tmp_path)
    # Tue has no quote → Mon's rate carries; Thu → Wed's
    assert rf[0] == pytest.approx(stats.dtb3_to_per_period(4.00, 252))
    assert rf[1] == rf[0]
    assert rf[2] == pytest.approx(stats.dtb3_to_per_period(4.10, 252))
    assert rf[3] == rf[2]


# --- intraday rule (spec Section 4.2) -------------------------------------------------------

@pytest.mark.parametrize(
    "now, keeps_today",
    [
        ("2026-11-19 11:00", False),  # market open: today's row is a live quote
        ("2026-11-19 16:14", False),  # just after the bell, not yet settled
        ("2026-11-19 16:15", True),
        ("2026-11-19 20:00", True),
        ("2026-11-20 09:00", True),   # yesterday's row is a final close
    ],
)
def test_drop_in_progress_day(now, keeps_today):
    closes = pd.Series([100.0, 101.0], index=days("2026-11-18", "2026-11-19"))
    out = fetch_prices.drop_in_progress_day(closes, pd.Timestamp(now, tz="America/New_York"))
    assert len(out) == (2 if keeps_today else 1)


def test_drop_in_progress_day_uses_new_york_time():
    closes = pd.Series([100.0, 101.0], index=days("2026-11-18", "2026-11-19"))
    # 20:30 UTC = 15:30 New York (EST, UTC−5): still before the 16:15 cutoff
    out = fetch_prices.drop_in_progress_day(closes, pd.Timestamp("2026-11-19 20:30", tz="UTC"))
    assert len(out) == 1


# --- loading FRED CSVs from a folder (fetch-fred --from-dir) --------------------------------

def test_read_local_csv_finds_file_case_insensitively(tmp_path):
    (tmp_path / "dgs10.csv").write_text("observation_date,DGS10\n2026-11-02,4.00\n", encoding="utf-8")
    text = fetch_fred.read_local_csv("DGS10", tmp_path)
    assert fetch_fred.parse_csv(text, "DGS10").iloc[0] == 4.00


def test_read_local_csv_rejects_missing_or_wrong_file(tmp_path):
    with pytest.raises(FetchError, match="no DGS10.csv"):
        fetch_fred.read_local_csv("DGS10", tmp_path)
    (tmp_path / "DGS10.csv").write_text("<html>error page</html>", encoding="utf-8")
    with pytest.raises(FetchError, match="not the expected CSV"):
        fetch_fred.read_local_csv("DGS10", tmp_path)


def test_fetch_fred_writes_nothing_unless_every_series_arrives(tmp_path, monkeypatch):
    from macrolab import cli

    for f in fx.FRED_FACTORS:  # five of six present; DTB3 missing
        (tmp_path / f"{f.source_id}.csv").write_text(
            f"observation_date,{f.source_id}\n2026-11-02,4.00\n2026-11-03,4.01\n", encoding="utf-8")
    written = []
    monkeypatch.setattr(fx, "write_fred_factor", lambda *a, **k: written.append(a))
    monkeypatch.setattr(fx, "write_dtb3", lambda *a, **k: written.append(a))
    with pytest.raises(FetchError, match="no DTB3.csv"):
        cli.fetch_fred_all(WEEK, tmp_path)
    assert written == []
