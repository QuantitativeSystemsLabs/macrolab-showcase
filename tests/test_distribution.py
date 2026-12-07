import numpy as np
import pytest

from macrolab import stats


def test_skewness_g1(four):
    assert stats.skewness(four["returns"]) == pytest.approx(
        four["expected"]["skewness_g1"]["value"], abs=1e-5
    )


def test_excess_kurtosis_g2(four):
    assert stats.excess_kurtosis(four["returns"]) == pytest.approx(
        four["expected"]["excess_kurtosis_g2"]["value"], abs=1e-5
    )


def test_var_cvar_are_negative_returns(four):
    var, cvar = stats.historical_var_cvar(four["returns"])
    assert var == pytest.approx(four["expected"]["var_5"]["value"], abs=1e-12)
    assert cvar == pytest.approx(four["expected"]["cvar_5"]["value"], abs=1e-12)
    assert cvar <= var < 0


def test_var_on_100_points():
    # Returns -0.50%, -0.49%, ..., +0.49%. 5th percentile at position 99 x 0.05 = 4.95.
    r = np.arange(-50, 50) / 10000
    var, cvar = stats.historical_var_cvar(r)
    assert var == pytest.approx(-0.004505)
    assert cvar == pytest.approx(np.mean(r[:5]))  # the five returns at or below VaR


def test_standard_error_and_t_interval(four):
    e = four["expected"]
    assert stats.standard_error_of_mean(four["returns"]) == pytest.approx(e["standard_error"]["value"], abs=1e-9)
    lo, hi = stats.mean_confidence_interval(four["returns"])
    assert lo == pytest.approx(e["mean_ci_95"]["low"], abs=1e-5)
    assert hi == pytest.approx(e["mean_ci_95"]["high"], abs=1e-5)


def test_t_interval_wider_than_normal_for_small_n():
    r = [0.01, 0.03, -0.02, 0.04, 0.0]
    lo, hi = stats.mean_confidence_interval(r)
    normal_half_width = 1.96 * stats.standard_error_of_mean(r)
    assert (hi - lo) / 2 > normal_half_width


def test_correlation():
    assert stats.correlation([1, 2, 3], [2, 4, 6]) == pytest.approx(1.0)
    assert stats.correlation([1, 2, 3], [3, 2, 1]) == pytest.approx(-1.0)
    with pytest.raises(ValueError):
        stats.correlation([1, 2, 3], [1, 2])


def test_autocorrelations(four):
    rho = stats.autocorrelations(four["returns"], 3)
    assert list(rho) == pytest.approx(four["expected"]["autocorrelations"]["values"], abs=1e-9)


def test_autocorrelations_need_more_points_than_lags(four):
    with pytest.raises(ValueError):
        stats.autocorrelations(four["returns"], 5)


def test_autocorr_adjusted_variance(four):
    v = stats.autocorr_adjusted_annual_variance(four["returns"], 12, 3)
    assert v == pytest.approx(four["expected"]["autocorr_adjusted_variance_q3"]["value"], abs=1e-12)


def test_negative_autocorrelation_shrinks_annual_variance():
    r = [0.01, -0.01] * 10
    plain = 12 * stats.volatility(r) ** 2
    adj = stats.autocorr_adjusted_annual_variance(r, 12, 5)
    assert adj < plain  # strongly negative lag-1 autocorrelation shrinks the annual variance


def test_lag_choice_constants():
    assert stats.AUTOCORR_LAGS == {"daily": 5, "monthly": 5, "quarterly": 3}
    with pytest.raises(ValueError):
        stats.autocorr_adjusted_annual_variance([0.01, 0.02, 0.0, -0.01, 0.03], 4, 4)
