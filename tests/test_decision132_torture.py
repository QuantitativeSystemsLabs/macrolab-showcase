"""Decision 132(5), Part A: the Factor Lab's torture tests, a permanent guard. Each test runs on synthetic data (the
decision 119 fixtures, always) and, where the local futures import exists, on the real store (skipped where absent, as
on the GitHub runner). Nothing here writes data.

1. every instrument moves under every non-own shock in Mode 1 by n · β · s / 100 (β from the Exposures regression;
   own factor left out for ES, CL, GC, DXY, decision 133(1));
2. book exposure = Mode 1 per unit shock on 200 seeded random books (decision 133's rule), the variance split exact;
3. one-factor and several-factor Mode 2 against an independent numpy covariance and numpy.linalg.solve;
4. compass coordinates = the Exposures table's standardised betas;
5. Mode 3 limits (m = 1, λ = 0; λ = 1, ρ* = 1);
6. edge cases;
7. a sign table on real data (printed, not asserted).
"""

import functools
import itertools
import math
from decimal import Decimal

import numpy as np
import pytest

from macrolab import exposure as ex
from macrolab import factor_set as fs
from macrolab import futures_calendar as fc
from macrolab import geometry as geo
from macrolab import risk
from macrolab import stress as st

from test_decision119 import api, world        # noqa: F401  (pytest fixtures)

REAL = (risk.FUTURES_DIR / "ES.json").exists() and (risk.FUTURES_DIR / "ZN.json").exists()
NON_OWN = ("real_yield", "breakeven", "slope", "dollar", "oil")


@pytest.fixture(params=["synthetic", "real"])
def data(request, monkeypatch, tmp_path):
    """The data a test runs on and its window: the synthetic world (120 days) or the real local store (252 days)."""
    if request.param == "real":
        if not REAL:
            pytest.skip("no local futures import (git-ignored; built on each machine)")
        win = 252
    else:
        request.getfixturevalue("world")
        win = 120
    # Cache the per-instrument exposure (the regression) for the test's life: many books, one fit per instrument.
    real_eff = ex.effective
    cached = functools.lru_cache(maxsize=None)(lambda k, w, f, cl, u: real_eff(k, w, f, cl, use=u))
    monkeypatch.setattr(ex, "effective", lambda k, window=252, freq="daily", exclude_cl=True, ranges=None, base=None,
                        inst_base=None, levels=None, use=None: cached(k, window, freq, exclude_cl,
                                                                      None if use is None else tuple(use))
                        if not ranges and base is None and inst_base is None and levels is None else
                        real_eff(k, window, freq, exclude_cl, ranges, base, inst_base, levels, use))
    return request.param, win


# ---- 1. every instrument under non-own shocks ---------------------------------------------------------------------------------------

def test_1_instruments_move_under_every_non_own_shock(data):
    """Non-exact instruments by their full betas; exact-mapped ones (ES, CL, GC, DXY), whose own factor is not shocked,
    by β̃, the Exposures-table regression with the own factor left out (decision 133(1), extending 132's test 1)."""
    _, win = data
    n = 100000.0
    for key in ("NQ", "ZN", "6E", "GC", "ES", "CL", "DXY"):
        reg = ex.betas_of(ex.regress(key, win))
        own = fs.FACTOR_SERIES.get(key)
        for f in fs.KEYS:
            if f == own:
                continue
            r = st.response(1, f, 1.0 if fs.BY_KEY[f]["kind"] == "price" else 10.0, hyp=[f"{key}:usd:long:{int(n)}"],
                            window=win)["result"]
            s = r["shocks"][f]
            row = r["rows"][0]
            beta = reg.get(f, 0.0)
            assert row["pnl_usd"] == pytest.approx(n * beta * s / 100, rel=1e-12, abs=1e-12), (key, f)
            assert row["rule"] == (st.RULE_LEFT_OUT if own else st.RULE_REGRESSION), (key, f)
            if abs(beta) > 0:
                assert row["pnl_usd"] != 0.0, (key, f)


# ---- 2. book exposure = Mode 1 per unit shock on random books ------------------------------------------------------

CODES = ("MES", "ES", "MNQ", "NQ", "MCL", "CL", "MGC", "GC", "M6E", "6E", "M6B", "6B", "ZN", "ZT")
USD_CODES = ("ES", "NQ", "ZN", "6E", "GC", "CL", "DXY")


def held(codes):
    """Only codes whose family the data holds (the synthetic world has no ZT file: found in Part A's first run)."""
    return tuple(c for c in codes if (risk.FUTURES_DIR / f"{fc.family(c) if c in fc.MICRO else c}.json").exists())


def random_rows(rng):
    rows = []
    codes, usd = held(CODES), held(USD_CODES)
    for _ in range(int(rng.integers(1, 7))):
        side = "long" if rng.random() < 0.5 else "short"
        if rng.random() < 0.7:
            rows.append({"code": str(rng.choice(codes)), "kind": "c", "side": side, "size": Decimal(int(rng.integers(1, 12)))})
        else:
            rows.append({"code": str(rng.choice(usd)), "kind": "usd", "side": side,
                         "size": Decimal(str(round(float(rng.uniform(1000, 2_000_000)), 2)))})
    return rows


def test_2_book_exposure_equals_mode1_per_unit_shock_on_200_books(data):
    """Book exposure's column = Mode 1 per unit single-factor shock, with decision 133's Mode 1 rule; the variance split
    and the book's volatility keep the exact mapping, recomputed here independently (decision 132's construction)."""
    _, win = data
    rng = np.random.default_rng(132)
    eff = {}
    cov = fs.panel(win).data[list(fs.KEYS)].cov(ddof=1).to_numpy()
    checked = 0
    for _ in range(200):
        h = ex.hypothetical(random_rows(rng))
        n = h["notionals_usd"]
        be = ex.book_exposure(n, win)
        b = {x["factor"]: x["b_usd"] for x in be["b"]}
        for k in n:
            eff.setdefault(k, ex.effective(k, win))
        e = {k: eff[k] for k in n}
        for f in fs.KEYS:
            m1 = st.mode1_multi({k: e[k]["betas"] for k in n}, n, {f: 1.0}, e)["total_usd"]
            assert m1 == pytest.approx(b[f], rel=1e-10, abs=1e-8), (n, f)
            checked += 1
        # 133(4): the variance split unchanged (exact mapping), against an independent b'Σb + Σ (n σ(ε) / 100)².
        bv = np.array([sum(n[k] * e[k]["betas"].get(f, 0.0) / 100 for k in n) for f in fs.KEYS])
        resid = sum((n[k] * e[k]["resid_sd"] / 100) ** 2 for k in n)
        assert be["split"]["factor_var_usd2"] == pytest.approx(float(bv @ cov @ bv), rel=1e-12, abs=1e-12)
        assert be["split"]["resid_var_usd2"] == pytest.approx(resid, rel=1e-12, abs=1e-12)
        assert be["split"]["sigma_annual_usd"] == pytest.approx(math.sqrt((float(bv @ cov @ bv) + resid) * 252),
                                                                rel=1e-12, abs=1e-12)
    assert checked == 200 * len(fs.KEYS)


# ---- 3. Mode 2 against numpy --------------------------------------------------------------------------------------

def test_3_mode2_against_an_independent_covariance(data):
    _, win = data
    p = fs.panel(win)
    X = p.data[list(fs.KEYS)].to_numpy(float)
    C = np.cov(X.T, ddof=1)                                               # independent of pandas' .cov
    cov = p.data[list(fs.KEYS)].cov(ddof=1)
    idx = {k: i for i, k in enumerate(fs.KEYS)}
    for k in fs.KEYS:
        moves = st.conditional(cov, {k: 7.0})["moves"]
        for j in fs.KEYS:
            want = 7.0 if j == k else C[idx[j], idx[k]] / C[idx[k], idx[k]] * 7.0
            assert moves[j] == pytest.approx(want, rel=1e-12, abs=1e-12), (j, k)
    rng = np.random.default_rng(5)
    for size in (2, 3, 4, 7):
        for S in itertools.islice(itertools.combinations(fs.KEYS, size), 6):
            s = {k: float(rng.normal(0, 3)) for k in S}
            moves = st.conditional(cov, s)["moves"]
            si = [idx[k] for k in S]
            sol = np.linalg.solve(C[np.ix_(si, si)], np.array([s[k] for k in S]))
            for j in fs.KEYS:
                want = s[j] if j in s else float(C[idx[j], si] @ sol)
                assert moves[j] == pytest.approx(want, rel=1e-10, abs=1e-10), (S, j)


# ---- 4. compass = the Exposures table's standardised betas ---------------------------------------------------------

def test_4_compass_coordinates_equal_the_exposures_table(data):
    _, win = data
    keys = ["NQ", "ZN", "6E", "6B", "ES", "GC"]
    tables = {}
    for k in keys:
        r = ex.regress(k, win)
        tables[k] = {c["factor"]: c["std_beta"] for c in r["coefficients"] if c["lag"] == 0}
    sd = fs.panel(win).data[list(fs.KEYS)].std(ddof=1)
    for f1, f2 in itertools.permutations(fs.KEYS, 2):
        c = geo.compass(f1, f2, win, instruments=keys)
        pts = {p["key"]: p for p in c["points"] if p.get("x") is not None}
        for k in keys:
            own = fs.FACTOR_SERIES.get(k)
            for f, v in ((f1, pts[k]["x"]), (f2, pts[k]["y"])):
                if own and own in (f1, f2):
                    want = float(sd[f]) if f == own else 0.0         # exact: 1 s.d. on its own axis, 0 elsewhere
                else:                                                # 132(2): off its own axes, the Exposures table
                    want = tables[k].get(f, 0.0)
                assert v == pytest.approx(want, rel=1e-12, abs=1e-12), (k, f1, f2, f)


# ---- 5. Mode 3 limits -----------------------------------------------------------------------------------------------

def test_5_mode3_limits(data):
    _, win = data
    keys = ["ES", "ZN", "CL"]
    panel, _ = risk.window_panel(keys, win)
    rets = panel.returns[keys]
    n = {"ES": 100000.0, "ZN": 50000.0, "CL": 30000.0}                    # equal signs
    base = st.mode3(rets, n, "daily", m=1.0, lam=0.0, rho=0.3)
    assert base["sigma_annual_usd"] == pytest.approx(base["unstressed_sigma_annual_usd"], rel=1e-12)
    full = st.mode3(rets, n, "daily", m=1.7, lam=1.0, rho=1.0)
    vol = rets.std(ddof=1).to_numpy()
    want = 1.7 * sum(n[k] * vol[i] for i, k in enumerate(keys)) * math.sqrt(252)
    assert full["sigma_annual_usd"] == pytest.approx(want, rel=1e-9)


# ---- 6. edge cases --------------------------------------------------------------------------------------------------

def test_6_edge_cases(data):
    _, win = data
    allk = {k: (1.0 if fs.BY_KEY[k]["kind"] == "price" else 10.0) for k in fs.KEYS}
    shocks = ",".join(f"{k}:{v}" for k, v in allk.items())
    for mode in (1, 2):
        r = st.response(mode, shocks=shocks, hyp=["NQ:usd:long:100000,ZN:usd:short:50000"], window=win)["result"]
        assert set(r["shocks"]) == set(fs.KEYS) and math.isfinite(r["total_usd"])
    # A window shorter than the number of factors: refused with the reason, never a crash.
    with pytest.raises((ex.ExposureError, st.StressError, ValueError)) as e:
        st.response(1, shocks="equity:-10", hyp=["NQ:usd:long:100000"], window=5)
    assert str(e.value)
    # Only DXY: the Dollar factor exactly.
    r = st.response(1, shocks="dollar:2", hyp=["DXY:usd:long:100000"], window=win)["result"]
    assert r["total_usd"] == pytest.approx(2000.0, rel=1e-12)
    tilde = ex.betas_of(ex.regress("DXY", win))["equity"]                # 133(1): via β̃ when Dollar is not shocked
    got = st.response(1, shocks="equity:-10", hyp=["DXY:usd:long:100000"], window=win)["result"]["total_usd"]
    assert got == pytest.approx(100000.0 * tilde * -10 / 100, rel=1e-12)
    # A tiny hypothetical row: USD 0.0001 rounds to $0.00 (cents) and gives zeros, not an error; 0.0001 contracts is refused.
    tiny = st.response(1, shocks="equity:-10", hyp=["NQ:usd:long:0.0001"], window=win)["result"]
    assert tiny["total_usd"] == 0.0
    with pytest.raises(ex.ExposureError, match="whole number"):
        ex.hypothetical(ex.parse_rows(["MES:c:long:0.0001"]))
    # NaN-free panels after exclusions, with the CL switch on and off.
    rng = [risk.parse_exclusion("2026-06-01,2026-06-30,all,test")]
    for cl in (True, False):
        p = fs.panel(win, exclude_cl=cl, ranges=rng)
        assert not p.data.isna().any().any() and p.n > 0
        wp, _ = risk.window_panel(["ES", "CL", "ZN"], win, exclude_cl=cl, ranges=rng)
        assert not wp.returns.isna().any().any()


# ---- 7. sign table (real data; printed for the report, not asserted) -------------------------------------------------

@pytest.mark.skipif(not REAL, reason="no local futures import")
def test_7_sign_table_on_real_data(capsys):
    rows = []
    for k in ("ES", "NQ", "GC", "ZN", "6E", "CL"):
        b = {c["factor"]: (c["beta"], c["t"]) for c in ex.regress(k, 252)["coefficients"] if c["lag"] == 0}
        cell = lambda f: "left out" if f not in b else f"{b[f][0]:+.4f} (t {b[f][1]:+.2f})"
        rows.append(f"SIGN {k}: real_yield {cell('real_yield')}; dollar {cell('dollar')}")
    with capsys.disabled():
        print("\n" + "\n".join(rows))
