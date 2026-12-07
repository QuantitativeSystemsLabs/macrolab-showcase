"""Decision 120: an instrument that is a factor's series (ES, CL, GC, DXY) maps onto that factor exactly in book
exposure and stress; Mode 2's implied moves state their basis; Mode 3 runs on the instrument panel (the Risk section's
rows); MGC and M6E verified (M6B followed in decision 121(2)). Synthetic data only (the decision 119 fixtures)."""

import datetime as dt
import re

import pytest

from macrolab import exposure as ex
from macrolab import factor_set as fs
from macrolab import futures_calendar as fc
from macrolab import risk
from macrolab import stress as st

from test_decision119 import api, world        # noqa: F401  (pytest fixtures)
from test_l3_risk import HYP_ACCOUNT, HYP_ROWS

D = dt.date


def run(mode, factor, hyp, **kw):
    return st.response(mode, factor, hyp=[hyp], window=120, **kw)["result"]


def test_the_mapping_comes_from_the_factor_table():
    assert fs.FACTOR_SERIES == {"ES": "equity", "DXY": "dollar", "CL": "oil", "GC": "gold"}
    assert ex.SELF_EXCLUSION is fs.FACTOR_SERIES


def test_mode1_maps_factor_series_exactly(world):
    # ES $100,000 at Equity −10%: −$10,000 exactly; CL at Oil −20%: −20%; GC at Gold −5%: −5%.
    assert run(1, "equity", "ES:usd:long:100000", shock=-10.0)["total_usd"] == -10000.0
    assert run(1, "oil", "CL:usd:long:100000", shock=-20.0)["total_usd"] == -20000.0
    assert run(1, "gold", "GC:usd:long:100000", shock=-5.0)["total_usd"] == -5000.0
    # Another factor shocked: 133(1) (amending 120(1) for Mode 1): through ES's regression with Equity left out.
    tilde = ex.betas_of(ex.regress("ES", 120))["real_yield"]
    assert run(1, "real_yield", "ES:usd:long:100000", shock=50.0)["total_usd"] == pytest.approx(
        100000.0 * tilde * 50.0 / 100, rel=1e-12)
    # MES maps through ES: 2 × 5 × 6,000 = 60,000 at −10% = −6,000.
    r = run(1, "equity", "MES:c:long:2", shock=-10.0)
    assert r["rows"][0]["series"] == "ES" and r["total_usd"] == pytest.approx(-6000.0, abs=1e-9)
    assert "maps onto Equity exactly" in r["basis"]["ES"]


def test_mode2_maps_factor_series_and_regresses_the_others(world):
    r = run(2, "equity", "ES:usd:long:100000,CL:usd:long:50000,NQ:usd:long:40000", shock=-10.0)
    rows = {x["series"]: x["pnl_usd"] for x in r["rows"]}
    moves = {m["factor"]: m["move"] for m in r["implied_moves"]}
    assert rows["ES"] == pytest.approx(-10000.0, abs=1e-9)                       # ES moves −10% exactly
    assert rows["CL"] == pytest.approx(50000.0 * moves["oil"] / 100, rel=1e-12)   # n_CL × the implied oil move
    b = ex.betas_of(ex.regress("NQ", 120))
    assert rows["NQ"] == pytest.approx(40000.0 * sum(b.get(k, 0.0) * moves[k] for k in moves) / 100, rel=1e-12)
    assert r["basis"]["NQ"].startswith("regression on the factor set")


def test_book_exposure_for_a_factor_series(world):
    b = ex.book_exposure({"ES": 100000.0}, 120)
    got = {x["factor"]: x["b_var_usd"] for x in b["b"]}          # the variance split's mapping stays exact (133(4))
    assert got["equity"] == 1000.0 and all(v == 0 for k, v in got.items() if k != "equity")
    col = {x["factor"]: x["b_usd"] for x in b["b"]}               # the column: Mode 1 per unit shock (133(4))
    tilde = ex.betas_of(ex.regress("ES", 120))
    assert col["equity"] == 1000.0
    assert all(col[k] == pytest.approx(100000.0 * tilde[k] / 100, rel=1e-12) for k in col if k != "equity")
    assert b["split"]["resid_var_usd2"] == 0 and b["split"]["factor_share"] == 1.0
    assert b["per_instrument"]["ES"]["exact"] is True
    mixed = ex.book_exposure({"ES": 100000.0, "NQ": 50000.0}, 120)
    nq = ex.betas_of(ex.regress("NQ", 120))
    got2 = {x["factor"]: x["b_var_usd"] for x in mixed["b"]}
    assert got2["equity"] == pytest.approx(1000.0 + 50000.0 * nq["equity"] / 100, rel=1e-12)
    assert mixed["split"]["resid_var_usd2"] == pytest.approx((50000.0 * ex.regress("NQ", 120)["resid_sd"] / 100) ** 2)


def test_the_exposure_table_keeps_the_exclusion_and_adds_the_line(world):
    r = ex.regress("ES", 120)
    assert "equity" not in r["factors_used"]
    assert "In book exposure and stress, ES maps onto Equity exactly (β = 1)" in r["notes"]
    assert not any("maps onto" in n for n in ex.regress("NQ", 120)["notes"])


def test_mode3_unstressed_sigma_equals_the_risk_sections(world):
    base, _, _ = world
    book = risk.book_response(base=base, hyp_items=[HYP_ROWS], hyp_account=HYP_ACCOUNT)     # register 13.58
    m3 = st.response(3, hyp=[HYP_ROWS], hyp_account=HYP_ACCOUNT, base=base)["result"]
    assert m3["unstressed_sigma_annual_usd"] == pytest.approx(book["risk"]["sigma_annual_usd"], rel=0, abs=1e-9)
    assert m3["n"] == book["settings"]["n"] and m3["panel"].startswith("instrument panel")
    # The denominator label is the denominator's, not the panel's (a bug found in the decision 120 browser check).
    h = run(3, "equity", "ES:usd:long:100000", hyp_account=200000.0)
    assert h["denominator_label"] == "% of hypothetical account value"
    assert h["sigma_annual_pct"] == pytest.approx(h["sigma_annual_usd"] / 200000.0, rel=1e-12)


def test_mode2_basis_text(world):
    r = run(2, "equity", "ES:usd:long:100000", shock=-10.0)
    by = {m["factor"]: m for m in r["implied_moves"]}
    assert by["equity"]["basis"] == "Equity −10.00% (the shock)"
    pat = r"^Oil [+−]\d+\.\d\d% \(slope [+−]\d+\.\d\d on Equity; correlation [+−]?\d\.\d\d; 120 days, N = 120\)$"
    assert re.match(pat, by["oil"]["basis"]), by["oil"]["basis"]
    assert re.match(r"^Δ Real yield [+−]?\d+\.\d\d bp \(slope", by["real_yield"]["basis"])
    o = by["oil"]
    assert o["slope"] * -10.0 == pytest.approx(o["move"]) and -1 <= o["correlation"] <= 1


def test_contract_rules_verified_and_to_verify():
    for code in ("MGC", "M6E"):
        assert fc.CODE_RULES[code]["status"] == "verified" and fc.rule_note(code) == ""
    assert fc.CONTRACTS["MGC"]["status"] == "verified" and "SER-5391" in fc.CONTRACTS["MGC"]["source"]
    assert "Chapter 292" in fc.CODE_RULES["M6E"]["source"]
    assert fc.rule_note("M6B") == ""                                              # verified by 121(2)
    assert fc.last_trade_date_for("MGC", 2027, 2) == fc.last_trade_date("GC", 2027, 2)
