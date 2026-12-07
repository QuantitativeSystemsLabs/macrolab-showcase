"""Decouple brief, Part 2.4 (AI Systems register 13.58). At c44f884, before the RiskVector state fixtures were deleted,
this file asserted that the hypothetical rows below give the same book as `tests/fixtures/riskvector/
synthetic_state_v1.json` (MCL short 3 at 69.25, M6E long 2 at 1.1500, ZN long 1 at 111.75; account value 96,200.00):
notionals equal exactly, book volatility, the Euler contributions and VaR at rel 1e-12, daily and weekly. The removal
keeps the hypothetical half: the rows' notionals, and the Risk section's volatility against a direct computation."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from macrolab import exposure as ex
from macrolab import risk

from test_l3_risk import HYP_ACCOUNT, HYP_ROWS, write_series


@pytest.fixture()
def base(tmp_path):
    b = tmp_path / "futures"
    days = [d.date() for d in pd.bdate_range(end="2026-11-24", periods=300)]
    rng = np.random.default_rng(7)
    for k, s in (("CL", 0.02), ("6E", 0.005), ("ZN", 0.004)):
        write_series(b, k, days, rng.normal(0, s, len(days)).tolist())
    return b


def test_the_rows_give_the_former_fixtures_notionals(base):
    h = ex.hypothetical(ex.parse_rows([HYP_ROWS]), base)
    assert h["notionals_usd"] == {"CL": -20775.0, "6E": 28750.0, "ZN": 111750.0}


@pytest.mark.parametrize("freq", ["daily", "weekly"])
def test_the_risk_section_equals_a_direct_computation(base, freq):
    r = risk.book_response(freq=freq, base=base, hyp_items=[HYP_ROWS], hyp_account=HYP_ACCOUNT)
    fam = r["book"]["family_notionals_usd"]
    keys = sorted(fam)
    panel, _ = risk.window_panel(keys, freq=freq, held=set(keys), base=base)
    n = np.array([fam[k] for k in keys])
    sigma, rc = risk.portfolio_risk(n, risk.covariance(panel.returns))
    assert sigma * math.sqrt(risk.PERIODS[freq]) == pytest.approx(r["risk"]["sigma_annual_usd"], rel=1e-12)
    assert r["risk"]["sigma_annual"] == pytest.approx(r["risk"]["sigma_annual_usd"] / HYP_ACCOUNT, rel=1e-12)
    for i, k in enumerate(keys):
        c = next(c for c in r["risk"]["contributions"] if c["family"] == k)
        assert float(rc[i]) == pytest.approx(c["rc_period_usd"], rel=1e-12)
