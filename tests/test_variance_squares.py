import numpy as np
import pytest

from macrolab import stats


def test_hand_example(four):
    e = four["expected"]["variance_squares"]
    areas = stats.variance_square_areas(four["returns"], 12, e["groups"])
    assert areas == pytest.approx(e["areas"], abs=1e-12)
    assert sum(areas.values()) == pytest.approx(e["total"], abs=1e-12)


def test_areas_sum_to_annual_variance_daily():
    rng = np.random.default_rng(7)
    r = rng.normal(0.0004, 0.01, 252)
    months = [i // 21 for i in range(252)]  # twelve 21-day "months"
    areas = stats.variance_square_areas(r, 252, months)
    assert len(areas) == 12
    total = sum(areas.values())
    assert total == pytest.approx(stats.annualized_volatility(r, 252) ** 2, rel=1e-12)
    # Side of the annual square is the annualized volatility.
    assert np.sqrt(total) == pytest.approx(stats.annualized_volatility(r, 252), rel=1e-12)


def test_flat_day_is_not_zero_area():
    r = [0.02, 0.0, 0.01]  # mean 0.01; the flat day's square has area proportional to 0.01^2
    areas = stats.variance_square_areas(r, 252, ["a", "b", "c"])
    assert areas["b"] == pytest.approx(252 / 2 * 0.0001)
    assert areas["c"] == 0.0  # the day exactly at the mean is the only zero-area day


def test_groups_length_must_match():
    with pytest.raises(ValueError):
        stats.variance_square_areas([0.01, 0.02], 12, ["a"])
