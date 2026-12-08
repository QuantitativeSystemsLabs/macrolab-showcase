"""Decision 212(5): invariants that must hold for every input, checked on many seeded random inputs (property tests with
NumPy's generator; no new dependency). Each names the identity it checks."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from macrolab import paths, public_text, regression, risk, stats

pytestmark = pytest.mark.torture
SEEDS = range(40)


def _returns(rng, n=None):
    n = n or int(rng.integers(3, 600))
    scale = 10 ** rng.uniform(-4, -1)
    r = rng.standard_t(3, n) * scale
    return np.clip(r, -0.95, 5)


@pytest.mark.parametrize("seed", SEEDS)
def test_cumulative_return_is_the_product(seed):
    rng = np.random.default_rng(seed)
    r = _returns(rng)
    assert math.isclose(stats.cumulative_return(r), float(np.prod(1 + r) - 1), rel_tol=1e-10, abs_tol=1e-12)
    # split anywhere: compounding the halves gives the whole
    k = int(rng.integers(1, len(r)))
    a, b = stats.cumulative_return(r[:k]), stats.cumulative_return(r[k:])
    assert math.isclose((1 + a) * (1 + b) - 1, stats.cumulative_return(r), rel_tol=1e-10, abs_tol=1e-12)


@pytest.mark.parametrize("seed", SEEDS)
def test_variance_squares_sum_to_the_annual_variance(seed):
    rng = np.random.default_rng(seed)
    r = _returns(rng)
    groups = [int(i // rng.integers(1, 30)) for i in range(len(r))]
    areas = stats.variance_square_areas(r, 252, groups)
    assert math.isclose(sum(areas.values()), 252 * float(np.var(r, ddof=1)), rel_tol=1e-9, abs_tol=1e-15)
    assert all(v >= 0 for v in areas.values())


@pytest.mark.parametrize("seed", SEEDS)
def test_drawdown_is_never_positive_and_bounded(seed):
    rng = np.random.default_rng(seed)
    r = _returns(rng)
    mdd = stats.max_drawdown(r)
    assert -1 <= mdd <= 0
    var, cvar = stats.historical_var_cvar(r) if len(r) >= 20 else (0.0, 0.0)
    assert cvar <= var + 1e-15


@pytest.mark.parametrize("seed", SEEDS)
def test_euler_contributions_sum_to_the_volatility(seed):
    rng = np.random.default_rng(seed)
    k = int(rng.integers(1, 60))
    A = rng.normal(0, 0.01, (k + 5, k))
    cov = A.T @ A
    w = rng.normal(0, 1, k) * 10 ** rng.uniform(0, 7)
    sigma, rc = risk.portfolio_risk(w, cov)
    assert sigma >= 0
    assert math.isclose(float(rc.sum()), sigma, rel_tol=1e-9, abs_tol=1e-9 * max(1.0, sigma))
    # scaling the book scales its risk
    s2, _ = risk.portfolio_risk(3 * w, cov)
    assert math.isclose(s2, 3 * sigma, rel_tol=1e-9, abs_tol=1e-12)


@pytest.mark.parametrize("seed", SEEDS)
def test_variance_split_sums_to_one(seed):
    rng = np.random.default_rng(seed)
    n, k = int(rng.integers(30, 400)), int(rng.integers(1, 6))
    X = pd.DataFrame(rng.normal(0, 0.01, (n, k)), columns=["spy", "mtum", "uup", "gld", "uso"][:k])
    y = X.to_numpy() @ rng.normal(0, 1.5, k) + rng.normal(0, 0.01, n)
    fit = regression.ols_nw(y, X)
    split = regression.variance_split(y, X, fit["params"], "macro")
    total = sum(r["share"] for r in split["rows"]) + split["specific"]
    assert math.isclose(total, 1.0, rel_tol=1e-9, abs_tol=1e-9)
    assert math.isclose(split["total"], total, rel_tol=1e-12, abs_tol=1e-12)
    assert 0 <= split["specific"] <= 1


@pytest.mark.parametrize("seed", SEEDS)
def test_bootstrap_indices_stay_in_range(seed):
    rng = np.random.default_rng(seed)
    n, T = int(rng.integers(1, 300)), int(rng.integers(1, 300))
    idx = paths.stationary_indices(np.random.default_rng(seed), n, T, float(rng.uniform(1, 50)), 7)
    assert idx.shape == (7, T)
    assert idx.min() >= 0 and idx.max() < n


@pytest.mark.parametrize("seed", SEEDS)
def test_path_measures_are_ordered(seed):
    rng = np.random.default_rng(seed)
    W = 100 * np.cumprod(1 + rng.normal(0.0003, 0.02, (50, int(rng.integers(2, 400)))), axis=1)
    m = paths.measures(W, 100.0, 1.0, 0.2, 0.5)

    def _num(x):
        return isinstance(x, (int, float)) and not isinstance(x, bool)

    def walk(o):
        if isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif _num(o):
            assert math.isfinite(o)
    walk(m)
    for key, block in m.items():
        if isinstance(block, dict) and all(_num(block.get(q)) for q in ("p5", "p50", "p95")):
            assert block["p5"] <= block["p50"] <= block["p95"], key


# Texts in the forms the rule covers (decision 211(3)): references in parentheses or after a comma or semicolon, and
# a sentence that starts "Decision 43: ". Prose that names a reference mid-sentence is rewritten at its source instead,
# and the served-text guard (tools/served_text.py) checks the pages.
TEXTS = ["Decision 156: the factor (decision 133(4)).", "Built here (see Lab 3; register 13.58).", "Closed (H-001).",
         "Plain words with no reference.", "", "名前 (decision 1) 💥", "Kept (decisions 12, 13 and 14).",
         "The factor, decisions 120(1), 133.", "A note (register 13.41, 13.57; decision 179)."]


@pytest.mark.parametrize("seed", SEEDS)
def test_public_text_is_idempotent_and_clean(seed):
    rng = np.random.default_rng(seed)
    parts = [TEXTS[int(i)] for i in rng.integers(0, len(TEXTS), int(rng.integers(1, 6)))]
    t = " ".join(parts)
    once = public_text.public_text(t)
    assert public_text.public_text(once) == once
    import re
    assert not re.search(r"\bdecisions? \d|\bregister 1\d", once, re.I), once
