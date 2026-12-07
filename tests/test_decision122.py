"""Decision 122: the bowl's range holds the book point; the ellipsoid's points are demeaned, its coverage readout
(observed beside P(χ²₃ ≤ c²)) and its covariance/correlation scale. Synthetic data (the decision 119 fixtures)."""

import math
import re

import numpy as np
import pytest

from macrolab import geometry as geo
from macrolab import risk
from macrolab.series import PROJECT_ROOT

from test_decision119 import world        # noqa: F401  (pytest fixture)


def test_the_bowl_range(world):
    assert geo.bowl_range(None) == 2.0 and geo.bowl_range((0.6, -1.5)) == 2.0
    assert geo.bowl_range((0.8, -3.0)) == 4.0                      # ⌈1.2 × 3.0 × 2⌉ / 2 = ⌈7.2⌉ / 2 = 4
    assert geo.bowl_range((2.2, 0.1)) == 3.0                       # ⌈5.28⌉ / 2
    small = geo.response("bowl", a="ES", b="ZN", hyp=["ES:usd:long:50000,ZN:usd:short:100000"], hyp_account=100000.0,
                         window=120)
    assert small["w_range"] == 2.0 and small["range_note"] == ""
    big = geo.response("bowl", a="ES", b="ZN", hyp=["ES:usd:long:80000,ZN:usd:short:300000"], hyp_account=100000.0,
                       window=120)
    assert big["w_range"] == 4.0 and big["grid_w"][0] == -4.0 and big["grid_w"][-1] == 4.0 and len(big["grid_w"]) == 41
    assert big["range_note"] == "weights shown from −4 to 4 (widened to hold the book point)"
    b = big["book"]
    assert (b["w1"], b["w2"]) == (0.8, -3.0) and -4 <= b["w1"] <= 4 and -4 <= b["w2"] <= 4
    ret, _ = risk.window_panel(["ES", "ZN"], 120)
    S = risk.covariance(ret.returns[["ES", "ZN"]]) * 252
    w = big["grid_w"]
    assert big["z_pct2"][30][5] == pytest.approx(np.array([w[30], w[5]]) @ S @ np.array([w[30], w[5]]) * 1e4, rel=1e-12)


def test_the_chi2_values():
    assert geo.chi2_3_cdf(1) == pytest.approx(0.198748, abs=1e-6)
    assert geo.chi2_3_cdf(4) == pytest.approx(0.738536, abs=1e-6)
    from scipy.stats import chi2
    assert chi2.cdf(1, 3) == pytest.approx(geo.chi2_3_cdf(1), abs=1e-12)
    assert chi2.cdf(4, 3) == pytest.approx(geo.chi2_3_cdf(4), abs=1e-12)


def test_observed_coverage_on_a_large_normal_sample():
    rng = np.random.default_rng(122)
    S = np.array([[4.0, 1.2, -0.5], [1.2, 1.0, 0.3], [-0.5, 0.3, 2.25]])
    X = rng.multivariate_normal(np.zeros(3), S, size=20000)
    c = geo.coverage(X - X.mean(axis=0), np.cov(X, rowvar=False, ddof=1))
    assert abs(c["1"]["observed"] - c["1"]["normal"]) < 0.01 and abs(c["2"]["observed"] - c["2"]["normal"]) < 0.01
    assert c["1"]["normal"] == pytest.approx(0.198748, abs=1e-6)


def test_the_ellipsoid_points_are_demeaned_and_the_correlation_scale(world):
    cov = geo.ellipsoid("ES", "ZN", "CL", 120)
    X = np.array(cov["points"])
    assert len(X) == cov["n"] and np.abs(X.mean(axis=0)).max() < 1e-12
    assert "demeaned" in cov["points_note"] and cov["scale"] == "cov" and cov["unit"] == "%"
    cr = geo.ellipsoid("ES", "ZN", "CL", 120, scale="corr")
    R = np.array(cr["matrix"])
    assert sum(cr["eigenvalues"]) == pytest.approx(3.0, abs=1e-12) and np.allclose(np.diag(R), 1.0, atol=1e-15)
    for lam, v in zip(cr["eigenvalues"], cr["eigenvectors"]):
        assert np.allclose(R @ np.array(v), lam * np.array(v), atol=1e-12)
    Z = np.array(cr["points"])
    assert np.allclose(Z.std(axis=0, ddof=1), 1.0, atol=1e-12) and cr["unit"] == "s.d."
    # The Mahalanobis distance does not depend on the scale: the coverage is the same in both views.
    assert cr["coverage"] == cov["coverage"]
    with pytest.raises(geo.GeometryError):
        geo.ellipsoid("ES", "ZN", "CL", 120, scale="log")


def test_no_web_address_for_three_still():
    static = PROJECT_ROOT / "static"
    for p in static.rglob("*"):
        if p.is_file() and p.suffix in (".html", ".js", ".css") and "vendor" not in p.relative_to(static).parts:
            for m in re.finditer(r"https?://[^\s\"'`)]*", p.read_text(encoding="utf-8")):
                assert "three" not in m.group(0).lower(), (p, m.group(0))
