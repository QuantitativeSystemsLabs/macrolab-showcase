"""Decision 133: Mode 1 for an instrument that is a factor (ES Equity, CL Oil, GC Gold, DXY Dollar).

Own factor shocked: exact, P&L = n · s_own / 100 (the other shocks add nothing). Own factor not shocked: P&L =
n · Σ β̃ s / 100, β̃ the Exposures-table regression with the own factor left out. Non-exact instruments unchanged.
Every Mode 1 row carries its rule and, per shocked factor, the beta and Newey–West t used. Book exposure's column is
Mode 1 per unit single-factor shock; the variance split keeps the exact mapping (the compass's book point, 133(5), is
superseded by decision 134)."""

import functools

import numpy as np
import pytest

from macrolab import exposure as ex
from macrolab import factor_set as fs
from macrolab import risk
from macrolab import stress as st

from test_decision119 import api, world        # noqa: F401  (pytest fixtures)

REAL = (risk.FUTURES_DIR / "ES.json").exists() and (risk.FUTURES_DIR / "ZN.json").exists()


@pytest.fixture(params=["synthetic", "real"])
def data(request):
    if request.param == "real":
        if not REAL:
            pytest.skip("no local futures import (git-ignored; built on each machine)")
        return request.param, 252
    request.getfixturevalue("world")
    return request.param, 120


def m1(hyp, shocks, win):
    return st.response(1, shocks=shocks, hyp=hyp, window=win)["result"]


# ---- Part A: the Mode 1 rule -----------------------------------------------------------------------------------------

def test_es_real_yield_alone_goes_through_its_regression_with_equity_left_out(data, capsys):
    kind, win = data
    reg = ex.regress("ES", win)
    beta = next(c for c in reg["coefficients"] if c["factor"] == "real_yield" and c["lag"] == 0)
    r = m1(["ES:c:long:20"], "real_yield:50", win)
    row = r["rows"][0]
    n = row["notional_usd"]
    assert row["pnl_usd"] == pytest.approx(n * beta["beta"] * 50 / 100, rel=1e-12)
    assert row["rule"] == st.RULE_LEFT_OUT
    assert row["note"] == "via ES's regression on the other factors (Equity left out)"
    used = row["beta_used"]
    assert len(used) == 1 and used[0]["factor"] == "real_yield"
    assert used[0]["beta"] == beta["beta"] and used[0]["t"] == beta["t"] and not used[0]["exact"]
    assert used[0]["significant"] == (abs(beta["t"]) >= used[0]["crit"])
    if kind == "real":
        with capsys.disabled():
            print(f"\nES133 notional ${n:,.2f}; beta {beta['beta']:+.6f} % per bp (t {beta['t']:+.3f}, crit "
                  f"{used[0]['crit']:.4f}); +50 bp -> P&L ${row['pnl_usd']:,.2f}")


def test_es_with_equity_shocked_is_exact_and_the_other_shocks_add_nothing(data):
    _, win = data
    r = m1(["ES:c:long:20"], "equity:-10,real_yield:50", win)
    row = r["rows"][0]
    assert row["pnl_usd"] == row["notional_usd"] * -10 / 100
    assert row["rule"] == st.RULE_EXACT and row["note"] == "exact: ES is the Equity factor"
    assert [(b["factor"], b["beta"], b["exact"]) for b in row["beta_used"]] == [("equity", 1.0, True)]


@pytest.mark.parametrize("key, shock, own", [("CL", "equity:-10", "oil"), ("GC", "dollar:3", "gold"),
                                             ("DXY", "equity:-10", "dollar")])
def test_exact_instruments_off_their_own_factor_use_beta_tilde(data, key, shock, own):
    _, win = data
    f, s = shock.split(":")
    tilde = ex.betas_of(ex.regress(key, win))
    r = m1([f"{key}:usd:long:250000"], shock, win)
    row = r["rows"][0]
    assert row["pnl_usd"] == pytest.approx(250000 * tilde[f] * float(s) / 100, rel=1e-12)
    assert row["rule"] == st.RULE_LEFT_OUT
    assert f"({fs.BY_KEY[own]['name']} left out)" in row["note"]


def test_non_exact_instruments_unchanged(data):
    _, win = data
    for key in ("NQ", "ZN"):
        b = ex.betas_of(ex.regress(key, win))
        r = m1([f"{key}:usd:short:300000"], "real_yield:50,oil:-20", win)
        row = r["rows"][0]
        want = -300000 * (b["real_yield"] * 50 + b["oil"] * -20) / 100
        assert row["pnl_usd"] == pytest.approx(want, rel=1e-12)
        assert row["rule"] == st.RULE_REGRESSION and row["note"] == ""
        assert [u["factor"] for u in row["beta_used"]] == ["real_yield", "oil"]


def test_micro_code_follows_its_family(data):
    _, win = data
    micro = m1(["MES:c:long:10"], "real_yield:50", win)["rows"][0]
    full = m1(["ES:c:long:1"], "real_yield:50", win)["rows"][0]
    assert micro["series"] == "ES" and micro["rule"] == st.RULE_LEFT_OUT
    assert micro["pnl_usd"] / micro["notional_usd"] == pytest.approx(full["pnl_usd"] / full["notional_usd"], rel=1e-12)


def test_the_rule_note_states_the_discontinuity(data):
    _, win = data
    r = m1(["ES:c:long:1"], "real_yield:50", win)
    assert "discontinuity" in r["rule_note"] and "drops the other shocks" in r["rule_note"]


def test_significance_uses_section_6_t_distribution():
    from scipy.stats import t as tdist
    r = {"_fit": {"dof": 228}}
    assert ex.t_crit(r) == pytest.approx(float(tdist.ppf(0.975, 228)), rel=1e-15)
    assert 1.96 < ex.t_crit(r) < 1.98


# ---- Part C: Book exposure's column and the compass's book point ------------------------------------------------------

def test_book_exposure_column_and_exact_variance_split_for_an_es_only_book(data):
    _, win = data
    n = {"ES": 2_000_000.0}
    be = ex.book_exposure(n, win)
    tilde = ex.betas_of(ex.regress("ES", win))
    col = {x["factor"]: x["b_usd"] for x in be["b"]}
    var = {x["factor"]: x["b_var_usd"] for x in be["b"]}
    assert col["equity"] == 20_000.0 and var["equity"] == 20_000.0
    for k in fs.KEYS:
        if k != "equity":
            assert col[k] == pytest.approx(2_000_000.0 * tilde[k] / 100, rel=1e-12), k
            assert var[k] == 0.0, k
    cov = fs.panel(win).data[list(fs.KEYS)].cov(ddof=1)
    assert be["split"]["factor_var_usd2"] == pytest.approx(20_000.0 ** 2 * float(cov.loc["equity", "equity"]), rel=1e-12)
    assert be["split"]["resid_var_usd2"] == 0.0
    assert "count the instrument's" in be["mappings_note"]
    assert be["per_instrument"]["ES"]["note"].startswith("ES is the Equity factor: its Equity column is exact")


# The compass book-point test (133(5)) is replaced by decision 134's bar tests (tests/test_decision134.py).
