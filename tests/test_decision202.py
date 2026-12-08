"""Decision 202: the four repairs from the equity book's audit (portfolio-lab Part 0).

(1) the episode factor replay uses the joint mapping, so one ES under Macro (SPY under ETF style) replays exactly as its
own returns; (2) Factor betas lists the 12 families, DXY and the book's holdings only; (3) a young holding is fitted on its
own history in Book exposure and Stress, with the risk fallback's label; (4) Manager Attribution's daily ETFs and funds
are Portfolio Risk usd rows, SPY mapping exactly onto the market under ETF style."""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from macrolab import app as web
from macrolab import book_measures as bm
from macrolab import episodes as ep
from macrolab import factor_set as fs
from macrolab import factors as fx
from macrolab import futures_calendar as fc
from macrolab import risk

LOCAL = TestClient(web.app, base_url="http://127.0.0.1:8000")

needs_futures = pytest.mark.skipif(not (risk.FUTURES_DIR / "ES.json").exists(),
                                   reason="the futures store is local and git-ignored")
needs_etfs = pytest.mark.skipif(not all(fx.factor_path(t).exists() for t in ("spy", "iwm", "iwd", "iwf", "dtb3")),
                                reason="the Lab 1 factor files are local and git-ignored")


def _col(answer, field):
    """Book exposure's column (b_usd, the single-shock column; b_var_usd, the joint mapping) by factor."""
    return {row["factor"]: row[field] for row in answer["b"]}


def _direct_daily(key, notional, a, b):
    s, _ = risk.apply_exclusions({key: risk.load_series(key)}, True, [])
    x = s[key].dropna()
    x = x[(x.index >= pd.Timestamp(a)) & (x.index <= pd.Timestamp(b))]
    return x * notional


# ---------------------------------------------------------------------------
# (1) Episodes: the joint mapping
# ---------------------------------------------------------------------------

@needs_futures
def test_one_es_under_macro_replays_as_its_own_returns():
    n = 100000.0
    j = LOCAL.get("/api/factors/episodes", params={"hyp": f"ES:usd:long:{n:.0f}", "hacct": 100000}).json()
    assert j["exposure_usd"]["equity"] == pytest.approx(n / 100) and \
        all(v == 0 for k, v in j["exposure_usd"].items() if k != "equity")
    for e in j["episodes"]:
        f, d = e["factor"], e["direct"]
        assert f["computed"] and d["computed"], e["name"]
        # the factor replay's daily P&L, rebuilt: the Equity factor (ES's own % return) × n / 100
        p = fs.panel(risk.Window(days=None, start=dt.date.fromisoformat(e["from"]),
                                 end=dt.date.fromisoformat(e["to"])), "daily", True, [],
                     use=fs.normalise_use("equity", "all"))
        fac = p.data["equity"] * (n / 100)
        dir_ = _direct_daily("ES", n, e["from"], e["to"])
        common = fac.index.intersection(dir_.index)
        assert len(common) > 0.9 * len(dir_)
        np.testing.assert_allclose(fac.loc[common].to_numpy(), dir_.loc[common].to_numpy(), rtol=1e-9, atol=1e-9)
        if f["days"] == d["days"]:
            assert f["total_usd"] == pytest.approx(d["total_usd"], rel=1e-9)


@needs_futures
@needs_etfs
def test_one_spy_under_etf_style_replays_as_its_own_returns():
    n = 100000.0
    j = LOCAL.get("/api/factors/episodes", params={"hyp": f"SPY:usd:long:{n:.0f}", "hacct": 100000,
                                                   "model": "etf"}).json()
    mkt = [k for k, v in j["exposure_usd"].items() if v]
    assert len(mkt) == 1 and j["exposure_usd"][mkt[0]] == pytest.approx(n / 100)
    spy = bm.returns("spy")
    checked = 0
    for e in j["episodes"]:
        f = e["factor"]
        if not f["computed"]:
            continue
        # the market factor is SPY's return less the T-bill (Section 5), so the factor replay is SPY's own excess
        # return × n, day by day
        x = spy[(spy.index >= pd.Timestamp(f["first"])) & (spy.index <= pd.Timestamp(f["last"]))]
        rf = np.asarray(fx.risk_free_for(list(x.index), "daily"), float)
        if len(x) == f["days"]:
            assert f["total_usd"] == pytest.approx(float(((x.to_numpy() - rf) * n).sum()), rel=1e-8, abs=1e-6)   # the factor files keep 10 significant digits
            checked += 1
    assert checked


@needs_futures
def test_a_book_without_an_exact_instrument_is_unchanged():
    hyp = "ZN:c:short:1,6E:c:long:1"
    j = LOCAL.get("/api/factors/episodes", params={"hyp": hyp, "hacct": 100000}).json()
    be = LOCAL.get("/api/factors/book-exposure", params={"hyp": hyp, "hacct": 100000, "fs": ",".join(fs.KEYS)}).json()
    # no instrument is a factor's series, so the joint mapping equals the single-shock column
    for k, v in j["exposure_usd"].items():
        assert v == pytest.approx(_col(be, "b_usd")[k], rel=1e-9, abs=1e-9)


# ---------------------------------------------------------------------------
# (2) Factor betas: the families, DXY and the book's holdings
# ---------------------------------------------------------------------------

@needs_futures
def test_the_strip_lists_the_families_and_dxy_for_a_futures_book():
    j = LOCAL.get("/api/factors/geometry", params={"view": "compass", "f1": "equity", "f2": "none",
                                                   "hyp": "MES:c:long:2,ZN:c:short:1", "hacct": 100000}).json()
    keys = [p["key"] for p in j["points"]]
    imported = [p.stem for p in (risk.FUTURES_DIR.parent / "instruments").glob("*.json")]
    assert set(keys) - set(imported) == set(fc.ROOTS) | {"DXY"}


@needs_futures
def test_a_held_stock_or_etf_joins_the_strip():
    eq = sorted(p.stem for p in bm.Path(bm.sr.EQUITIES_DIR).glob("eq-*.json") if ".bars" not in p.name)
    if not eq:
        pytest.skip("no Equity Lab stock stored on this machine")
    hyp = f"MES:c:long:2,{eq[0]}:usd:long:50000"
    j = LOCAL.get("/api/factors/geometry", params={"view": "compass", "f1": "dollar", "f2": "none",
                                                   "hyp": hyp, "hacct": 100000, "model": "macro"}).json()
    keys = {p["key"] for p in j["points"]}
    assert eq[0] in keys and not any(k.startswith("eq-") and k != eq[0] for k in keys)


# ---------------------------------------------------------------------------
# (3) A young holding in Book exposure and Stress
# ---------------------------------------------------------------------------

@needs_futures
def test_a_young_holding_is_fitted_on_its_own_history():
    params = {"hyp": "MES:c:long:2,TN:c:short:1", "hacct": 100000, "window": 5000, "fs": "equity,real_yield"}
    be = LOCAL.get("/api/factors/book-exposure", params=params).json()
    assert be["young"] and "TN" in be["young_label"] and "2016-01-12" in be["young_label"]
    assert all(np.isfinite(v) for v in _col(be, "b_usd").values())
    st = LOCAL.get("/api/factors/stress", params={**params, "mode": 1, "shocks": "equity:-10"}).json()
    assert st["result"].get("young_label") == be["young_label"] and np.isfinite(st["result"]["total_usd"])


@needs_futures
def test_a_book_covering_the_window_has_no_young_holding():
    be = LOCAL.get("/api/factors/book-exposure", params={"hyp": "MES:c:long:2,ZN:c:short:1", "hacct": 100000,
                                                         "fs": "equity,real_yield"}).json()
    assert not be.get("young") and not be.get("young_label")


# ---------------------------------------------------------------------------
# (4) Manager Attribution's daily ETFs and funds as Portfolio Risk rows
# ---------------------------------------------------------------------------

@needs_futures
@needs_etfs
def test_spy_maps_exactly_onto_the_market_under_etf_style():
    j = LOCAL.get("/api/factors/book-exposure", params={"hyp": "SPY:usd:long:100000", "hacct": 100000,
                                                        "model": "etf"}).json()
    nz = {k: v for k, v in _col(j, "b_var_usd").items() if v}
    assert len(nz) == 1 and list(nz.values())[0] == pytest.approx(1000.0)


@needs_etfs
def test_spy_is_a_risk_series_and_refuses_shares():
    from macrolab import usable
    assert "spy" in {u["key"] for u in usable.series("risk")}
    r = LOCAL.get("/api/factors/book", params={"hyp": "SPY:sh:long:10", "hacct": 100000})
    assert r.status_code == 400 and bm.RETURNS_ONLY in r.json()["detail"]
