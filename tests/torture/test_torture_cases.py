"""Decision 212(2), (4), (5): the brief's named cases. Import files (date formats, quoted thousands, a percent price
series, a file just under 20 MB, 1,000 tickers in one long file, the same series twice, two imports at once), degenerate
numbers (a constant series, one return, two identical inputs, a book of shorts only, a weight of 1,000, a holdout of two
rows, a window longer than the data, Student-t at its limit) and invariants on books and portfolios (doubling, order,
a zero-weight input, negation, equal against fixed 1/K, the momentum rule never reading ahead, the bootstrap's seed).
On the synthetic store's server; every answer a finite result or a refusal in words."""
from __future__ import annotations

import json
import math
import threading
import urllib.parse

import numpy as np
import pytest

from torture_helpers import live_leaks, strict_json

pytestmark = pytest.mark.torture
DAYS = [d.date().isoformat() for d in __import__("pandas").bdate_range("2023-01-02", periods=300)]


def _preview(srv, data: bytes, name="file.csv", settings=None):
    q = {"name": name}
    if settings is not None:
        q["settings"] = json.dumps(settings)
    s, raw, _ = srv.request("POST", "/api/import/preview?" + urllib.parse.urlencode(q), data, "text/csv")
    assert s < 500, raw[:300]
    b = strict_json(raw)
    assert b is not None, raw[:300]
    return s, b


def _confirm(srv, data, ident, settings=None, replace=False):
    s, b = _preview(srv, data, f"{ident}.csv", settings)
    assert s == 200, b
    s2, b2, _ = srv.json("POST", "/api/import/confirm", {"sha256": b["sha256"], "replace": replace,
                                                         "settings": {**b["settings"], **(settings or {}), "id": ident,
                                                                      "name": ident}})
    return s2, b2


def _finite(obj):
    if isinstance(obj, float):
        assert math.isfinite(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            _finite(v)
    elif isinstance(obj, list):
        for v in obj:
            _finite(v)


def _prices(rng, n=300, start=100.0):
    return list(start * np.cumprod(1 + rng.normal(0.0003, 0.01, n)))


# --- import files -----------------------------------------------------------------------------------------------------

FORMATS = {"%Y-%m-%d": "YYYY-MM-DD", "%m/%d/%Y": "MM/DD/YYYY", "%d/%m/%Y": "DD/MM/YYYY", "%Y%m%d": "YYYYMMDD",
           "%d.%m.%Y": "DD.MM.YYYY", "%Y/%m/%d": "YYYY/MM/DD"}


@pytest.mark.parametrize("fmt", list(FORMATS))
def test_six_date_formats_import_or_ask(small_server, fmt):
    import pandas as pd
    rng = np.random.default_rng(1)
    px = _prices(rng)
    body = "date,close\n" + "".join(f"{pd.Timestamp(d).strftime(fmt)},{p:.4f}\n" for d, p in zip(DAYS, px))
    s, b = _preview(small_server, body.encode())
    if s == 200:
        assert b["count"] >= 290 or b.get("ask"), b.get("count")
    else:
        assert isinstance(b["detail"], str) and b["detail"]


def test_ambiguous_day_month_is_asked_or_settled(small_server):
    body = "date,close\n" + "".join(f"0{m}/0{d}/2024,{100 + m + d}\n" for m in range(1, 10) for d in range(1, 10))
    s, b = _preview(small_server, body.encode())
    assert s in (200, 400)
    if s == 200:
        text = json.dumps(b).lower()
        assert "day" in text or "month" in text


def test_weekends_quoted_thousands_and_percent_prices(small_server):
    import pandas as pd
    days = pd.date_range("2024-01-01", periods=60)                        # weekends included
    body = "date,close\n" + "".join(f'{d.date()},"1,{200 + i:03d}.50"\n' for i, d in enumerate(days))
    s, b = _preview(small_server, body.encode())
    assert s == 200, b
    assert b["count"] >= 50
    pct = "date,close\n" + "".join(f"{d},{4 + 0.01 * i:.2f}%\n" for i, d in enumerate(DAYS[:80]))
    s, b = _preview(small_server, pct.encode())
    assert s < 500
    _finite(b)


def test_a_file_just_under_20_mb_is_read(small_server):
    import pandas as pd
    days = pd.bdate_range("1950-01-02", periods=19_000)
    row = "{d},{p:.6f}," + "x" * 1000 + "\n"
    body = ("date,close,comment\n" + "".join(row.format(d=d.date(), p=100 + i * 0.001) for i, d in enumerate(days))).encode()
    assert 18_000_000 < len(body) < 20_000_000
    s, b = _preview(small_server, body, "big.csv")
    assert s == 200, b
    assert b["count"] >= 18_000


def test_one_long_file_with_1000_tickers(small_server):
    rng = np.random.default_rng(2)
    lines = ["date,ticker,close"]
    for t in range(1000):
        px = 50 * np.cumprod(1 + rng.normal(0, 0.01, 40))
        lines += [f"{d},T{t:04d},{p:.4f}" for d, p in zip(DAYS[:40], px)]
    data = ("\n".join(lines) + "\n").encode()
    s, raw, secs = small_server.request("POST", "/api/import/bulk/preview?name=long.csv", data, "text/csv")
    assert s == 200, raw[:300]
    b = strict_json(raw)
    assert len(b["rows"]) == 1000 and secs < 60, (len(b["rows"]), secs)


def test_the_same_series_twice_and_two_imports_at_once(small_server):
    rng = np.random.default_rng(3)
    body = ("date,close\n" + "".join(f"{d},{p:.4f}\n" for d, p in zip(DAYS, _prices(rng)))).encode()
    s, b = _confirm(small_server, body, "torture-twice")
    assert s == 200, b
    s, b = _confirm(small_server, body, "torture-twice")
    assert s == 400 and "torture-twice" in b["detail"].lower() or "replace" in b["detail"].lower(), b
    s, b = _confirm(small_server, body, "torture-twice", replace=True)
    assert s == 200, b
    results = []

    def one(i):
        results.append(_confirm(small_server, body, f"torture-par{i}"))
    threads = [threading.Thread(target=one, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert all(s == 200 for s, _ in results), results
    for ident in ("torture-twice", *(f"torture-par{i}" for i in range(4))):
        small_server.json("POST", "/api/import/delete", {"id": ident})


# --- degenerate numbers -----------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def odd_series(small_server):
    rng = np.random.default_rng(4)
    ret = rng.normal(0.0003, 0.01, len(DAYS))
    made = {
        "torture-const": "date,close\n" + "".join(f"{d},100\n" for d in DAYS),
        "torture-one": f"date,close\n{DAYS[0]},100\n{DAYS[1]},101\n",
        "torture-twin-a": "date,return\n" + "".join(f"{d},{r:.8f}\n" for d, r in zip(DAYS, ret)),
        "torture-twin-b": "date,return\n" + "".join(f"{d},{r:.8f}\n" for d, r in zip(DAYS, ret)),
    }
    ok = {}
    for ident, body in made.items():
        settings = {"type": "stock", "unit": "decimal"} if "return" in body.splitlines()[0] else {"type": "stock"}
        s, b = _confirm(small_server, body.encode(), ident, settings)
        ok[ident] = (s, b)
    yield ok
    for ident in made:
        small_server.json("POST", "/api/import/delete", {"id": ident})


def test_degenerate_series_in_every_lab(small_server, odd_series):
    for ident, (s, b) in odd_series.items():
        assert s < 500, (ident, b)
        if s != 200:
            assert isinstance(b.get("detail"), str), (ident, b)
            continue
        key = f"im-{ident}"
        for path in (f"/api/returns/series/{key}/tearsheet", f"/api/returns/series/{key}/regression?model=one",
                     "/api/factors/book?" + urllib.parse.urlencode({"hyp": f"{key}:usd:long:1000", "hacct": 10000}),
                     "/api/factors/var?" + urllib.parse.urlencode({"hyp": f"{key}:usd:long:1000"}),
                     "/api/factors/exposure?" + urllib.parse.urlencode({"series": key, "fs": "equity"}),
                     "/api/paths/simulate?" + urllib.parse.urlencode({"key": key, "paths": 200})):
            st, raw, _ = small_server.request("GET", path)
            assert st < 500, (path, raw[:300])
            body = strict_json(raw)
            assert body is not None, (path, raw[:200])
            if st >= 400:
                assert isinstance(body.get("detail"), str) and body["detail"]


def test_two_identical_inputs_and_odd_portfolios(small_server, odd_series):
    if odd_series["torture-twin-a"][0] != 200:
        pytest.skip("the twin series were refused")
    twins = ["im-torture-twin-a", "im-torture-twin-b"]
    for cfg in ({"inputs": twins, "rule": "invvol"}, {"inputs": twins, "rule": "tsmom"}, {"inputs": twins, "rule": "equal"},
                {"inputs": ["spy", "agg"], "rule": "fixed", "weights": {"spy": 1000, "agg": 0}},
                {"inputs": ["spy", "agg"], "rule": "fixed", "weights": {"spy": -1, "agg": -1}},
                {"inputs": ["spy", "agg"], "rule": "equal", "holdout_from": DAYS[-2], "holdout_to": DAYS[-1]},
                {"inputs": ["spy", "agg"], "rule": "equal", "lookback_from": "1990-01-02"}):
        s, b, _ = small_server.json("POST", "/api/portfolio/evaluate", {"config": cfg, "study_name": "torture cases"})
        assert s < 500 and b is not None, (cfg, s)
        if s < 400:
            _finite(b)
        else:
            assert isinstance(b["detail"], str) and b["detail"]


def test_shorts_only_book_and_long_window(small_server):
    for q in ({"hyp": "S0001:usd:short:50000,ES:usd:short:20000", "hacct": 100000},
              {"hyp": "S0001:usd:long:50000", "hacct": 100000, "window": 100000},
              {"hyp": "S0001:usd:long:50000", "hacct": 100000, "from": "1990-01-02", "to": "1990-03-01"}):
        for route in ("book", "var", "book-exposure", "stress"):
            st, raw, _ = small_server.request("GET", f"/api/factors/{route}?" + urllib.parse.urlencode(q))
            assert st < 500, (route, q, raw[:300])
            b = strict_json(raw)
            assert b is not None
            if st < 400:
                _finite(b)


# --- invariants -------------------------------------------------------------------------------------------------------

def _get(srv, route, q):
    s, b, _ = srv.json("GET", f"/api/factors/{route}?" + urllib.parse.urlencode(q))
    assert s == 200, (route, q, b)
    return b


def _usd_numbers(x, out=None, path=""):
    """Every number under a key naming dollars."""
    out = {} if out is None else out
    if isinstance(x, dict):
        for k, v in x.items():
            _usd_numbers(v, out, f"{path}.{k}")
    elif isinstance(x, list):
        for i, v in enumerate(x):
            _usd_numbers(v, out, f"{path}[{i}]")
    elif isinstance(x, (int, float)) and not isinstance(x, bool) and "usd" in path.lower():
        out[path] = float(x)
    return out


ROWS = [("S0001", "long", 40000), ("S0003", "short", 15000), ("ES", "long", 25000), ("ZN", "short", 30000)]


def _book(rows, k=1.0, flip=False):
    side = {"long": "short", "short": "long"}
    return ",".join(f"{c}:usd:{side[s] if flip else s}:{n * k:g}" for c, s, n in rows)


@pytest.mark.parametrize("route", ["var", "book-exposure"])
def test_doubling_reordering_and_negating_a_book(small_server, route):
    q = {"hacct": 1_000_000, "window": 252}
    base = _usd_numbers(_get(small_server, route, {**q, "hyp": _book(ROWS)}))
    double = _usd_numbers(_get(small_server, route, {**q, "hyp": _book(ROWS, 2)}))
    rev = _usd_numbers(_get(small_server, route, {**q, "hyp": _book(list(reversed(ROWS)))}))
    assert base, "the answer names dollar figures"
    for k, v in base.items():
        if k in double and not any(w in k for w in ("denominator", "account", "hacct")):
            f = 4 if k.endswith("usd2") else 2                       # a variance in USD² scales by 4
            assert math.isclose(double[k], f * v, rel_tol=1e-9, abs_tol=1e-6), (k, v, double[k])
    assert sorted(round(v, 6) for v in rev.values()) == sorted(round(v, 6) for v in base.values())
    if route == "var":
        neg = _get(small_server, route, {**q, "hyp": _book(ROWS, flip=True)})
        pos = _get(small_server, route, {**q, "hyp": _book(ROWS)})
        sa = json.dumps(pos.get("sigma_annual_usd") or pos.get("risk", {}).get("sigma_annual_usd"))
        sb = json.dumps(neg.get("sigma_annual_usd") or neg.get("risk", {}).get("sigma_annual_usd"))
        assert sa == sb


def test_equal_rule_equals_fixed_one_over_k_and_a_zero_weight_input_changes_nothing(small_server):
    keys = ["spy", "agg", "efa"]
    st = {"study_name": "torture invariants"}
    s1, eq, _ = small_server.json("POST", "/api/portfolio/evaluate", {**st, "config": {"inputs": keys, "rule": "equal"}})
    s2, fx, _ = small_server.json("POST", "/api/portfolio/evaluate",
                                  {**st, "config": {"inputs": keys, "rule": "fixed", "weights": {k: 1 / 3 for k in keys}}})
    assert s1 == s2 == 200, (eq, fx)
    for k in ("cumulative", "volatility", "sharpe", "max_drawdown"):
        assert math.isclose(eq["summary"][k], fx["summary"][k], rel_tol=1e-9, abs_tol=1e-12), k
    s3, z, _ = small_server.json("POST", "/api/portfolio/evaluate",
                                 {**st, "config": {"inputs": keys + ["iwm"], "rule": "fixed",
                                                   "weights": {**{k: 1 / 3 for k in keys}, "iwm": 0}}})
    assert s3 == 200, z
    if z["summary"]["first"] == fx["summary"]["first"]:
        for k in ("cumulative", "volatility", "max_drawdown"):
            assert math.isclose(z["summary"][k], fx["summary"][k], rel_tol=1e-9, abs_tol=1e-12), k


def test_momentum_rule_never_reads_ahead():
    """In-process on synthetic returns: overwriting every row on or after a decision row leaves the weights decided on
    that row unchanged (the rule reads only rows strictly before it)."""
    from macrolab import portfolio as pf
    rng = np.random.default_rng(5)
    keys = ["a", "b", "c", "d"]
    cfg = {"rule": "tsmom", "gross": 1.0, **pf.TSMOM_DEFAULTS["daily"]}
    for j in (300, 400, 599):
        X = rng.normal(0.0003, 0.01, (600, 4))
        w1, _ = pf._tsmom_weights(cfg, X, j, keys, 252, None)
        X2 = X.copy()
        X2[j:] = rng.normal(0, 0.05, X2[j:].shape)                  # every row on or after the decision row
        w2, _ = pf._tsmom_weights(cfg, X2, j, keys, 252, None)
        full = pf.tsmom_inputs(X, cfg, 252)                          # the precomputed inputs the evaluation uses
        w3, _ = pf._tsmom_weights(cfg, X2, j, keys, 252, full)
        assert np.array_equal(w1, w2) and np.array_equal(w1, w3), j
        assert np.all(np.isfinite(w1))


def test_bootstrap_seed_is_reproducible(small_server):
    def run(seed):
        s, b, _ = small_server.json("GET", f"/api/paths/simulate?key=spy&paths=300&seed={seed}")
        assert s == 200, b
        return json.dumps(b.get("fan") or b.get("terminal") or b, sort_keys=True)
    assert run(7) == run(7)
    assert run(7) != run(8)


def test_nothing_written_outside_the_store_by_the_cases(small_server):
    assert live_leaks() == []
