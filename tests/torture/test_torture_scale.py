"""Decision 212(3): scale. A synthetic store of 1,000 stocks (ten years daily, staggered starts) and 50 manager series, a server on it,
and the timing budgets: Portfolio Risk with a 500-holding book under four risk models, Portfolio Construction with
1,000 inputs under each rule, Lab 5 on a saved 1,000-input portfolio, Geometry with 200 instruments, Manager
Attribution over 50 series, and the catalog and lists at that size. Marked torture_slow (the default run leaves it out;
`pytest -m torture_slow` runs it). Every timing is written to the test's folder and printed for the report."""
from __future__ import annotations

import json
import math
import time
import urllib.parse

import pytest

import synth_store
from torture_helpers import Server, live_leaks

pytestmark = [pytest.mark.torture, pytest.mark.torture_slow]
TIMINGS: dict[str, float] = {}


def _finite(obj):
    if isinstance(obj, float):
        assert math.isfinite(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            _finite(v)
    elif isinstance(obj, list):
        for v in obj:
            _finite(v)


@pytest.fixture(scope="module")
def big(tmp_path_factory):
    folder = tmp_path_factory.mktemp("torture_big")
    t0 = time.perf_counter()
    info = synth_store.build(folder, n_stocks=1000, n_funds=50, years=10)
    TIMINGS["build the synthetic store (1,000 stocks, 50 funds)"] = time.perf_counter() - t0
    srv = Server(folder)
    yield srv, info
    srv.stop()
    out = folder / "timings.json"
    out.write_text(json.dumps(TIMINGS, indent=1), encoding="utf-8")
    print("\nTORTURE TIMINGS " + json.dumps({k: round(v, 3) for k, v in TIMINGS.items()}))


def _timed(label, budget, fn):
    t0 = time.perf_counter()
    out = fn()
    secs = time.perf_counter() - t0
    TIMINGS[label] = secs
    assert secs < budget, f"{label}: {secs:.1f} s against a budget of {budget} s"
    return out


def test_catalog_and_lists_at_scale(big):
    srv, info = big
    s, b, _ = _timed("catalog of every usable series", 10, lambda: srv.json("GET", "/api/catalog"))
    assert s == 200 and len(b["items"]) >= 1050
    keys = [i["key"] for i in b["items"] if i["key"].startswith("eq-")][:1000]
    s, b, _ = _timed("save a list of 1,000 series", 5,
                     lambda: srv.json("POST", "/api/lists/save", {"name": "torture 1000", "keys": keys}))
    assert s == 200, b
    s, got, _ = _timed("read the list back", 2, lambda: srv.json("GET", f"/api/lists/{b['id']}"))
    assert s == 200 and len(got["keys"]) == 1000


@pytest.mark.parametrize("model", ["macro", "carhart", "etf", "sector"])
def test_portfolio_risk_500_holdings(big, model):
    srv, info = big
    rows = ",".join(f"{t}:usd:{'long' if i % 3 else 'short'}:{1000 + 37 * i}" for i, t in enumerate(info["stocks"][:500]))
    q = urllib.parse.urlencode({"hyp": rows, "hacct": "10000000", "model": model, "window": "252"})

    # Interpretation (report): the budget is per answer: each of the page's four answers (book, VaR and expected
    # shortfall, book exposure, stress) within 10 s for a 500-holding book under each model, once the holdings' files
    # have been read; the server's first read of 1,000 files (about 8 ms a file to open on Windows) is timed and
    # reported, not budgeted.
    if "Portfolio Risk, first read of the 500 holdings' files (cold)" not in TIMINGS:
        t0 = time.perf_counter()
        srv.json("GET", f"/api/factors/book?{q}", timeout=300)
        TIMINGS["Portfolio Risk, first read of the 500 holdings' files (cold)"] = time.perf_counter() - t0
    for route in ("book", "var", "book-exposure", "stress"):
        s, b, _ = _timed(f"Portfolio Risk, 500 holdings, {model} model: {route}", 10,
                         lambda: srv.json("GET", f"/api/factors/{route}?{q}", timeout=300))
        assert s == 200, (route, s, b)
        _finite(b)


@pytest.mark.parametrize("k", [30, 300, 1000])
@pytest.mark.parametrize("rule", ["equal", "fixed", "invvol", "tsmom"])
def test_portfolio_construction_many_inputs(big, rule, k):
    srv, info = big
    keys = [f"eq-{t.lower()}" for t in info["stocks"]][:k]
    cfg = {"inputs": keys, "rule": rule}
    if rule == "fixed":
        cfg["weights"] = {k: 1 / len(keys) for k in keys}
    s, b, _ = _timed(f"Portfolio Construction, {k:,} inputs, {rule}", 30,
                     lambda: srv.json("POST", "/api/portfolio/evaluate", {"config": cfg, "study_name": "torture scale"},
                                      timeout=300))
    assert s == 200, b
    _finite(b)
    if rule == "equal" and k == 1000:
        s, b, _ = _timed("save the 1,000-input portfolio", 30,
                         lambda: srv.json("POST", "/api/portfolio/save",
                                          {"config": cfg, "name": "Torture 1000", "id": "torture-1000",
                                           "study_name": "torture scale", "replace": True}, timeout=300))
        assert s == 200, b


def test_paths_on_the_1000_input_portfolio(big):
    srv, info = big
    s, b, _ = srv.json("GET", "/api/paths/sources")
    key = next((x["key"] for x in b["sources"] if "torture-1000" in x["key"]), None) if s == 200 else None
    assert key, "the saved portfolio is listed as a source"
    s, b, _ = _timed("Lab 5, 10,000 paths of 1 year on the saved 1,000-input portfolio", 30,
                     lambda: srv.json("GET", "/api/paths/simulate?" + urllib.parse.urlencode({"key": key}), timeout=300))
    assert s == 200, b
    assert b["settings"]["paths"] == 10_000 and b["settings"]["periods"] >= 250
    _finite(b)


def test_geometry_200_instruments(big):
    srv, info = big
    inst = ",".join(info["stocks"][:200])
    q = urllib.parse.urlencode({"view": "compass", "f1": "equity", "f2": "none", "inst": inst, "fs": "equity,oil"})
    s, b, _ = _timed("Geometry, 200 instruments (ranked strip)", 20, lambda: srv.json("GET", f"/api/factors/geometry?{q}",
                                                                                     timeout=300))
    assert s == 200, b
    _finite(b)
    q2 = urllib.parse.urlencode({"view": "compass", "f1": "equity", "f2": "none", "inst": ",".join(info["stocks"][:201])})
    s, b, _ = srv.json("GET", f"/api/factors/geometry?{q2}")
    assert s == 400 and "200" in b["detail"]


def test_manager_attribution_50_series(big):
    srv, info = big

    def run():
        for slug in info["funds"]:
            s, b, _ = srv.json("GET", f"/api/returns/series/{slug}/tearsheet")
            assert s == 200, (slug, b)
            s, b, _ = srv.json("GET", f"/api/returns/series/{slug}/regression?model=one")
            assert s == 200, (slug, b)
            _finite(b)
    _timed("Manager Attribution, 50 series (tear sheet and one-factor regression each)", 60, run)


def test_nothing_written_outside_the_store_at_scale(big):
    assert live_leaks() == []
