"""Decision 128: Factor Lab interaction. B1 the contract table's sizes; B2 several shocked factors (Mode 1 additive,
Mode 2 the multivariate conditional mean Σ_oS Σ_SS⁻¹ s, the plausibility d = √(s′Σ_SS⁻¹s) with P(χ²_k > d²), the
conditioning refusal); B3 the compass picker and ranked strip. Synthetic data only (the decision 119 fixtures)."""

import math

import numpy as np
import pandas as pd
import pytest

from macrolab import exposure as ex
from macrolab import factor_set as fs
from macrolab import futures_calendar as fc
from macrolab import geometry as geo
from macrolab import stress as st

from test_decision119 import api, world        # noqa: F401  (pytest fixtures)

# A hand-worked 3-factor covariance (Equity %, Real yield bp, Oil %).
COV3 = pd.DataFrame([[1.0, -2.0, 0.5], [-2.0, 16.0, 1.0], [0.5, 1.0, 4.0]],
                    index=["equity", "real_yield", "oil"], columns=["equity", "real_yield", "oil"])


def test_b1_sizes_come_from_the_contract_table(api):
    c = api.get("/api/factors/series").json()["contracts"]
    micro = [k for k, v in c.items() if v["size"] == "micro"]
    full = [k for k, v in c.items() if v["size"] == "full"]
    assert micro == [k for k in fc.CONTRACTS if k in fc.MICRO] == ["MES", "MNQ", "MCL", "MGC", "M6E", "M6B"]
    assert full == [k for k in fc.CONTRACTS if k not in fc.MICRO]
    assert full == ["ES", "NQ", "CL", "GC", "6E", "6B", "ZT", "ZF", "ZN", "TN", "ZB", "UB"]


def test_b1_a_book_with_both_sizes_computes_as_before(api):
    both = api.get("/api/factors/book-exposure?window=120&hyp=MES:c:long:10,ES:c:long:1").json()
    one = api.get("/api/factors/book-exposure?window=120&hyp=ES:c:long:2").json()
    assert both["notionals_usd"]["ES"] == pytest.approx(one["notionals_usd"]["ES"], rel=1e-12)
    assert [b["b_usd"] for b in both["b"]] == pytest.approx([b["b_usd"] for b in one["b"]], rel=1e-12)


def test_b2_two_shocks_hand_worked():
    # Shocks Equity −1%, Oil −2%. Σ_SS = [[1, 0.5], [0.5, 4]], det 3.75, Σ_SS⁻¹ = [[4, −0.5], [−0.5, 1]] / 3.75.
    # Real yield: Σ_oS = [−2, 1]; coefficients [−2, 1] Σ_SS⁻¹ = [−8.5, 2] / 3.75 = [−2.266667, 0.533333];
    # move = −2.266667 × (−1) + 0.533333 × (−2) = 1.2 bp.
    # d² = s′Σ_SS⁻¹s = (4 · 1 − 2 · 0.5 · 1 · 2 + 1 · 4) / 3.75 = 6 / 3.75 = 1.6; d = 1.264911; P(χ²₂ > 1.6) = e^(−0.8).
    c = st.conditional(COV3, {"equity": -1.0, "oil": -2.0})
    assert c["moves"]["real_yield"] == pytest.approx(1.2, rel=1e-12)
    assert c["moves"]["equity"] == -1.0 and c["moves"]["oil"] == -2.0
    assert c["coefficients"]["real_yield"]["equity"] == pytest.approx(-8.5 / 3.75, rel=1e-12)
    assert c["coefficients"]["real_yield"]["oil"] == pytest.approx(2 / 3.75, rel=1e-12)
    # Against a direct Σ_oS Σ_SS⁻¹ s.
    direct = COV3.loc[["real_yield"], ["equity", "oil"]].to_numpy() @ np.linalg.inv(
        COV3.loc[["equity", "oil"], ["equity", "oil"]].to_numpy()) @ np.array([-1.0, -2.0])
    assert c["moves"]["real_yield"] == pytest.approx(float(direct[0]), rel=1e-12)
    p = c["plausibility"]
    assert p["d"] == pytest.approx(math.sqrt(1.6), rel=1e-12) and p["k"] == 2
    assert p["p_exceed"] == pytest.approx(math.exp(-0.8), rel=1e-10)


def test_b2_one_factor_d_is_the_shock_over_its_standard_deviation():
    p = st.plausibility(COV3, {"real_yield": 50.0})
    assert p["d"] == pytest.approx(50.0 / 4.0, rel=1e-12) and p["k"] == 1


def test_b2_one_shocked_factor_equals_the_single_factor_modes():
    betas = {"A": {"equity": 1.5, "real_yield": -0.06, "oil": 0.1}, "B": {"oil": -0.4, "real_yield": 0.02}}
    n = {"A": 100000.0, "B": -40000.0}
    for k, s in (("equity", -10.0), ("real_yield", 50.0), ("oil", -20.0)):
        one = st.mode1(betas, n, k, s)
        multi = st.mode1_multi(betas, n, {k: s})
        assert multi["total_usd"] == pytest.approx(one["total_usd"], rel=1e-12)
        for a, b in zip(one["rows"], multi["rows"]):
            assert b["pnl_usd"] == pytest.approx(a["pnl_usd"], rel=1e-12, abs=1e-12)
        one2 = st.mode2(betas, n, COV3, k, s, 252, 235)
        multi2 = st.mode2_multi(betas, n, COV3, {k: s}, 252, 235)
        assert multi2["total_usd"] == pytest.approx(one2["total_usd"], rel=1e-12)
        mv1 = {m["factor"]: m["move"] for m in one2["implied_moves"]}
        mv2 = {m["factor"]: m["move"] for m in multi2["implied_moves"]}
        assert mv2 == pytest.approx(mv1, rel=1e-12)
        assert [m["basis"] for m in multi2["implied_moves"]] == [m["basis"] for m in one2["implied_moves"]]


def test_b2_mode1_is_additive():
    betas = {"A": {"equity": 1.5, "oil": 0.1}}
    n = {"A": 100000.0}
    both = st.mode1_multi(betas, n, {"equity": -10.0, "oil": -20.0})["total_usd"]
    assert both == pytest.approx(st.mode1(betas, n, "equity", -10.0)["total_usd"] +
                                 st.mode1(betas, n, "oil", -20.0)["total_usd"], rel=1e-12)


def test_b2_conditioning_refusal_names_the_factors():
    near = pd.DataFrame([[1.0, 1.0 - 1e-12], [1.0 - 1e-12, 1.0]], index=["equity", "oil"], columns=["equity", "oil"])
    with pytest.raises(st.StressError, match=r"Equity, Oil .*condition number"):
        st.conditional(near, {"equity": -1.0, "oil": -1.0})


def test_b2_api_takes_several_shocks(api):
    hyp = "ES:usd:long:100000,NQ:usd:long:40000"
    j = api.get(f"/api/factors/stress?window=120&mode=1&shocks=equity:-10,oil:-20&hyp={hyp}").json()["result"]
    assert j["shocked_factors"] == ["equity", "oil"] and j["shocks"] == {"equity": -10.0, "oil": -20.0}
    rows = {r["series"]: r["pnl_usd"] for r in j["rows"]}
    assert rows["ES"] == pytest.approx(-10000.0, abs=1e-9)                       # ES maps onto Equity only (120(1))
    assert j["plausibility"]["k"] == 2 and j["plausibility"]["d"] > 0
    single = api.get(f"/api/factors/stress?window=120&mode=2&factor=equity&shock=-10&hyp={hyp}").json()["result"]
    viashocks = api.get(f"/api/factors/stress?window=120&mode=2&shocks=equity:-10&hyp={hyp}").json()["result"]
    assert viashocks["total_usd"] == pytest.approx(single["total_usd"], rel=1e-12)
    assert api.get(f"/api/factors/stress?window=120&mode=1&shocks=nominal:5&hyp={hyp}").status_code == 400


def test_b3_compass_picker_and_ranked_strip(world):
    r = geo.compass("equity", "none", 120, instruments=["NQ", "ES", "6E"])
    assert r["strip"] and [p["key"] for p in r["points"]] == sorted(["NQ", "ES", "6E"], key=lambda k: -next(
        p["x"] for p in r["points"] if p["key"] == k))
    xs = [p["x"] for p in r["points"]]
    assert xs == sorted(xs, reverse=True)
    es = next(p for p in r["points"] if p["key"] == "ES")
    assert es["exact"] and es["se_x"] == 0.0
    nq = next(p for p in r["points"] if p["key"] == "NQ")
    reg = ex.regress("NQ", 120)
    sd = fs.panel(120).data["equity"].std(ddof=1)
    se = next(c["se_nw"] for c in reg["coefficients"] if c["factor"] == "equity" and c["lag"] == 0)
    assert nq["se_x"] == pytest.approx(se * sd, rel=1e-12)
    two = geo.compass("equity", "dollar", 120, instruments=["ES", "6E"])
    assert {p["key"] for p in two["points"]} == {"ES", "6E"} and not two["strip"]


def test_132_b1_zero_shocks(api):
    r = api.get("/api/factors/stress?window=120&mode=1&shocks=none&hyp=NQ:usd:long:100000").json()
    assert r["result"] is None and r["message"] == "No shock selected" and r["no_shock"] is True
    r2 = api.get("/api/factors/stress?window=120&mode=2&shocks=none&hyp=NQ:usd:long:100000").json()
    assert r2["result"] is None and r2["message"] == "No shock selected"
    r3 = api.get("/api/factors/stress?window=120&mode=3&shocks=none&hyp=NQ:usd:long:100000").json()
    assert r3["result"] is not None                                  # Mode 3 uses no shock
    assert st.parse_shocks("equity", None, "none") == {}


def test_132_c_exact_notes_and_hollow_markers(world):
    assert ex.exact_note("ES") == ("ES is the Equity factor: it moves only through Equity; for its link to other "
                                   "factors use Mode 2")
    assert ex.exact_note("CL").startswith("CL is the Oil factor: it moves only through Oil;")
    assert ex.exact_note("GC").startswith("GC is the Gold factor: it moves only through Gold;")
    assert ex.exact_note("DXY").startswith("DXY is the Dollar factor: it moves only through Dollar;")
    assert ex.exact_note("NQ") == ""
    r = st.response(1, shocks="equity:-10", hyp=["ES:usd:long:100000,NQ:usd:long:50000"], window=120)["result"]
    notes = {row["series"]: row["note"] for row in r["rows"]}
    assert notes["ES"] == "exact: ES is the Equity factor" and notes["NQ"] == ""          # 133(1): Mode 1's rule line
    r2 = st.response(2, shocks="equity:-10", hyp=["ES:usd:long:100000,NQ:usd:long:50000"], window=120)["result"]
    assert {row["series"]: row["note"] for row in r2["rows"]}["ES"] == ex.mode2_note("ES")     # 139(5)(c)
    b = ex.book_exposure({"ES": 100000.0, "GC": 50000.0}, 120)
    assert b["per_instrument"]["GC"]["note"] == ("GC is the Gold factor: its Gold column is exact (notional / 100); its "
                                                 "other columns use GC's regression with Gold left out")      # 133(4)
    on = {p["key"]: p for p in geo.compass("equity", "gold", 120, instruments=["ES", "NQ"])["points"]}
    assert on["ES"]["kind"] == "exact" and on["ES"]["label"] == "ES"
    off = {p["key"]: p for p in geo.compass("real_yield", "oil", 120, instruments=["ES", "NQ"])["points"]}
    assert off["ES"]["kind"] == "hollow" and off["ES"]["label"] == "ES (Equity left out)"
    std = {c["factor"]: c["std_beta"] for c in ex.regress("ES", 120)["coefficients"] if c["lag"] == 0}
    assert off["ES"]["x"] == pytest.approx(std["real_yield"], rel=1e-12) and off["NQ"]["kind"] == "regression"
    # 134(1): no book on the Factor betas chart (it moved to Book exposure's bars, 134(2)).
    c = geo.compass("real_yield", "oil", 120, holdings={"notionals_usd": {"ES": 100000.0}, "source": "hypothetical"},
                    denominator=100000.0)
    assert "book" not in c
    strip = geo.compass("real_yield", "none", 120, instruments=["ES"])["points"][0]
    assert strip["kind"] == "hollow"
