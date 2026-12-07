import math
from datetime import date

import pytest

from macrolab import stats


# --- Risk-free rate -------------------------------------------------------

def test_dtb3_bond_equivalent(hand):
    rf = hand["risk_free"]
    assert stats.dtb3_to_bond_equivalent(rf["dtb3_pct"]) == pytest.approx(rf["bond_equivalent"], abs=1e-9)


def test_dtb3_per_period_is_compounded(hand):
    rf = hand["risk_free"]
    monthly = stats.dtb3_to_per_period(rf["dtb3_pct"], 12)
    assert monthly == pytest.approx(rf["monthly_per_period"], abs=1e-9)
    # Compounded: twelve months of it give back exactly the annual yield.
    assert (1 + monthly) ** 12 - 1 == pytest.approx(stats.dtb3_to_bond_equivalent(rf["dtb3_pct"]), abs=1e-12)
    # And it is slightly below simple division y / 12.
    assert monthly < rf["bond_equivalent"] / 12


def test_align_daily_forward_fills():
    q_dates = [date(2025, 1, 2), date(2025, 1, 6)]
    q_vals = [4.0, 5.0]
    targets = [date(2025, 1, 2), date(2025, 1, 3), date(2025, 1, 6)]
    out = stats.align_risk_free(q_dates, q_vals, targets, "daily")
    four, five = stats.dtb3_to_per_period(4.0, 252), stats.dtb3_to_per_period(5.0, 252)
    assert list(out) == pytest.approx([four, four, five])


def test_align_daily_skips_missing_quotes():
    # FRED marks holidays with "." -> NaN; the previous quote carries forward.
    out = stats.align_risk_free(
        [date(2025, 1, 2), date(2025, 1, 3)], [4.0, math.nan], [date(2025, 1, 3)], "daily"
    )
    assert out[0] == pytest.approx(stats.dtb3_to_per_period(4.0, 252))


def test_align_monthly_uses_first_quote_of_month():
    q_dates = [date(2025, 1, 2), date(2025, 1, 15), date(2025, 2, 3), date(2025, 2, 20)]
    q_vals = [4.0, 9.0, 5.0, 9.0]
    out = stats.align_risk_free(q_dates, q_vals, [date(2025, 1, 31), date(2025, 2, 28)], "monthly")
    assert list(out) == pytest.approx(
        [stats.dtb3_to_per_period(4.0, 12), stats.dtb3_to_per_period(5.0, 12)]
    )


def test_align_quarterly_uses_first_quote_of_quarter():
    q_dates = [date(2025, 1, 2), date(2025, 2, 3), date(2025, 4, 1)]
    q_vals = [4.0, 9.0, 5.0]
    out = stats.align_risk_free(q_dates, q_vals, [date(2025, 3, 31), date(2025, 6, 30)], "quarterly")
    assert list(out) == pytest.approx(
        [stats.dtb3_to_per_period(4.0, 4), stats.dtb3_to_per_period(5.0, 4)]
    )


def test_align_monthly_missing_month_raises():
    with pytest.raises(ValueError):
        stats.align_risk_free([date(2025, 1, 2)], [4.0], [date(2025, 2, 28)], "monthly")


# --- Ratios ---------------------------------------------------------------

def test_sharpe(four):
    s = stats.sharpe_ratio(four["returns"], four["rf_per_period"], 12)
    assert s == pytest.approx(four["expected"]["sharpe_ratio"]["value"], abs=1e-8)


def test_sortino_divides_by_all_n(four):
    res = stats.sortino_ratio(four["returns"], four["rf_per_period"], 12)
    e = four["expected"]["sortino_ratio"]
    assert res.value == pytest.approx(e["value"], abs=1e-8)
    assert res.down_periods == e["down_periods"]
    assert res.small_sample_warning is True
    assert stats.downside_deviation(four["returns"], four["rf_per_period"]) == pytest.approx(0.105, abs=1e-12)


def test_sortino_accepts_per_period_rf_series(four):
    rf = [four["rf_per_period"]] * 4
    assert stats.sortino_ratio(four["returns"], rf, 12).value == pytest.approx(
        four["expected"]["sortino_ratio"]["value"], abs=1e-8
    )


def test_sortino_warning_clears_at_30_down_periods():
    r = [-0.01] * 30 + [0.02] * 30
    assert stats.sortino_ratio(r, 0.0, 252).small_sample_warning is False
    assert stats.sortino_ratio(r[1:], 0.0, 252).small_sample_warning is True


def test_adjusted_sortino():
    assert stats.adjusted_sortino(2.0) == pytest.approx(math.sqrt(2))


def test_calmar(four):
    assert stats.calmar_ratio(four["returns"], 12) == pytest.approx(
        four["expected"]["calmar_ratio"]["value"], abs=1e-8
    )


def test_calmar_no_drawdown_is_nan():
    assert math.isnan(stats.calmar_ratio([0.01, 0.02], 12))
