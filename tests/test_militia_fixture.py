"""Militia Capital's published monthly table (spec Section 4.4).

A design fixture for compounding only. The published months are rounded to 0.1%, so
compounding them reproduces the published yearly totals only to within about ±0.2
percentage points. The data is never adjusted to force an exact match.
"""

import math

import pytest

from macrolab import stats

YEAR_TOLERANCE_PP = 0.2
# The published cumulative figure (+850%) is itself rounded to a whole percent.
CUMULATIVE_TOLERANCE_PP = 1.0


def test_month_count(militia):
    by_year = militia["by_year"]
    assert len(by_year[2021]) == 11  # starts February 2021
    assert len(by_year[2026]) == 10  # through October 2026
    assert sum(len(v) for v in by_year.values()) == 69


@pytest.mark.parametrize("year", [2021, 2022, 2023, 2024, 2025, 2026])
def test_yearly_totals_within_tolerance(militia, year):
    got_pct = stats.cumulative_return(militia["by_year"][year]) * 100
    assert abs(got_pct - militia["published"][str(year)]) <= YEAR_TOLERANCE_PP


def test_known_rounding_gaps(militia):
    # The spec notes these two: 2021 compounds to 71.2% and 2022 to 71.0%.
    assert round(stats.cumulative_return(militia["by_year"][2021]) * 100, 1) == 71.2
    assert round(stats.cumulative_return(militia["by_year"][2022]) * 100, 1) == 71.0


def test_cumulative_total(militia):
    all_months = [r for y in sorted(militia["by_year"]) for r in militia["by_year"][y]]
    got_pct = stats.cumulative_return(all_months) * 100
    assert abs(got_pct - militia["published"]["cumulative"]) <= CUMULATIVE_TOLERANCE_PP
    # Compounding the yearly totals gives the same answer as compounding all months.
    yearly = [stats.cumulative_return(militia["by_year"][y]) for y in sorted(militia["by_year"])]
    assert math.prod(1 + x for x in yearly) - 1 == pytest.approx(got_pct / 100, rel=1e-12)
