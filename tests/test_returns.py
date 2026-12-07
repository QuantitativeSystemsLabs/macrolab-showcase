import math

import pytest

from macrolab import stats


def test_cumulative_return(four):
    assert stats.cumulative_return(four["returns"]) == pytest.approx(
        four["expected"]["cumulative_return"]["value"], abs=1e-12
    )


def test_cumulative_compounds_not_adds():
    # +50% then -50% is a 25% loss, not zero.
    assert stats.cumulative_return([0.5, -0.5]) == pytest.approx(-0.25)


def test_cagr(four):
    assert stats.cagr(four["returns"], 12) == pytest.approx(four["expected"]["cagr"]["value"], abs=1e-9)


def test_cagr_one_year_equals_cumulative():
    r = [0.01] * 12
    assert stats.cagr(r, 12) == pytest.approx(stats.cumulative_return(r))


def test_arithmetic_mean(four):
    assert stats.arithmetic_mean(four["returns"]) == pytest.approx(0.0, abs=1e-15)
    assert stats.annualized_mean([0.01, 0.03], 12) == pytest.approx(0.24)


def test_volatility_uses_n_minus_1(four):
    e = four["expected"]
    assert stats.volatility(four["returns"]) == pytest.approx(e["volatility"]["value"], abs=1e-9)
    assert stats.annualized_volatility(four["returns"], 12) == pytest.approx(
        e["annualized_volatility"]["value"], abs=1e-9
    )


def test_volatility_needs_two_points():
    with pytest.raises(ValueError):
        stats.volatility([0.01])


def test_volatility_drag(four):
    d = stats.volatility_drag(four["returns"], 12)
    e = four["expected"]["volatility_drag"]
    assert d["half_variance"] == pytest.approx(e["half_variance"], abs=1e-12)
    assert d["actual_gap"] == pytest.approx(e["actual_gap"], abs=1e-9)
    assert d["approx_geometric"] == pytest.approx(-0.11, abs=1e-12)


def test_nan_rejected():
    with pytest.raises(ValueError):
        stats.cumulative_return([0.01, math.nan])
