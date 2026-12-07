"""Decision 139, Part A: the guard for the rows option travelling inside `factor_set.Model` (139(1)), the plane's lag
note (139(2)), Mode 1's rule line when β̃ is empty (139(3)) and Mode 2's note for an exact-mapped row (139(5)(c)).
The guard and the edge case run on the real local store (git-ignored, built on each machine); they skip without it."""

import datetime as dt
import json

import numpy as np
import pandas as pd
import pytest

from macrolab import exposure as ex
from macrolab import geometry as geo
from macrolab import instrument_import as ii
from macrolab import risk
from macrolab import stress as st

from test_decision119 import world        # noqa: F401  (pytest fixture)

REAL = (risk.FUTURES_DIR / "ES.json").exists() and (risk.FUTURES_DIR / "6B.json").exists()
real = pytest.mark.skipif(not REAL, reason="no local futures import (git-ignored; built on each machine)")
HYP = "hyp=MES:c:long:2&hyp=ZN:c:short:1&hyp=MCL:c:long:3&hacct=100000"
FS = "fs=equity,dollar,oil&to=2026-11-24"   # 147: the 252 days ending 2026-11-24, the N's below
# (name, path, where the factor panel's N is in the answer)
CALLS = [("exposure", f"exposure?series=6B&{FS}", lambda j: j["n"]),
         ("book exposure", f"book-exposure?{HYP}&{FS}", lambda j: j["settings"]["n"]),
         ("stress Mode 1", f"stress?mode=1&shocks=equity:-10&{HYP}&{FS}", lambda j: j["result"]["n"]),
         ("stress Mode 2", f"stress?mode=2&shocks=equity:-10&{HYP}&{FS}", lambda j: j["result"]["n"]),
         ("plane", f"geometry?view=plane&series=6B&f1=equity&f2=dollar&{FS}", lambda j: j["n"]),
         ("Factor betas", f"geometry?view=compass&f1=equity&f2=dollar&{FS}", lambda j: j["n"])]


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient
    from macrolab.app import app
    return TestClient(app)                     # the real local store


def _rows(j):
    return (j.get("settings") or {}).get("rows") or j.get("rows")


@real
@pytest.mark.parametrize("name,path,n_of", CALLS, ids=[c[0] for c in CALLS])
def test_rows_travel_with_the_factor_set(client, name, path, n_of):
    """139(1): every route keeps "all" (a list(use) or tuple(use) on the way would silently drop it)."""
    shared = client.get(f"/api/factors/{path}")
    every = client.get(f"/api/factors/{path}&rows=all")
    assert shared.status_code == every.status_code == 200, (shared.text, every.text)
    s, a = shared.json(), every.json()
    assert (_rows(s), _rows(a)) == ("shared", "all"), name
    assert (n_of(s), n_of(a)) == (247, 251), name   # 147(b): (235, 245) before
    assert a.get("model_label", a.get("settings", {}).get("model_label", "")).endswith(", all available rows")


@real
def test_mode3_echoes_rows_and_keeps_the_instrument_panel(client):
    """Mode 3 runs on the instruments' covariance (120(3), 138(3)): it echoes the rows option, and its N is the
    instrument panel's whatever the factor set's rows."""
    s = client.get(f"/api/factors/stress?mode=3&{HYP}&{FS}").json()
    a = client.get(f"/api/factors/stress?mode=3&{HYP}&{FS}&rows=all").json()
    assert (s["rows"], a["rows"]) == ("shared", "all")
    assert s["result"]["n"] == a["result"]["n"] and s["result"]["panel"].startswith("instrument panel")


# ---- 139(2): the plane's lag note -----------------------------------------------------------------------------------

def test_plane_lag_note_on_a_tokyo_close_instrument(world):
    es = risk.load_series("ES")
    rng = np.random.default_rng(21)
    y = (0.5 * es + 0.3 * es.shift(1) + pd.Series(rng.normal(0, 0.002, len(es)), index=es.index)).dropna()
    inst = {"slug": "tokyo-syn", "name": "synthetic Tokyo", "instrument_type": "futures", "series": "return",
            "basis": "total", "frequency": "daily", "currency": "JPY", "close_tz": "Asia/Tokyo", "return_unit": "decimal",
            "dates": [d.date().isoformat() for d in y.index], "returns": y.tolist(), "excess_return": True}
    ii.OUT_DIR.mkdir(parents=True, exist_ok=True)
    (ii.OUT_DIR / "tokyo-syn.json").write_text(json.dumps(inst), encoding="utf-8")
    pl = geo.regression_plane("tokyo-syn", "equity", "dollar", 120)
    r = ex.regress("tokyo-syn", 120, points=False)
    lag0 = {c["factor"]: c["beta"] for c in r["coefficients"] if c["lag"] == 0}
    for b in pl["betas"]:
        assert b["beta"] == pytest.approx(lag0[b["factor"]], rel=1e-10)
    assert pl["lag_note"] == "slopes are the same-day β̂ (lag 0); the table's Dimson sums add the lag-1 term"
    assert any(o.endswith("(lag 1)") for o in pl["others"])
    assert geo.regression_plane("ZN", "equity", "dollar", 120)["lag_note"] == ""


# ---- 139(3) and 139(5)(c): the two exact strings ----------------------------------------------------------------------

@real
def test_mode1_rule_line_replaced_when_tilde_is_empty():
    """The 138 edge case through Mode 1's row builder (`mode1_multi`) with an unshocked own factor. Through the API the
    case cannot arise: the only factors that could be shocked besides Gold are unavailable on this window, and an
    unavailable factor's shock is refused (132(4)); a Gold shock takes the exact rule."""
    w = risk.Window(days=None, start=dt.date(2000, 1, 3), end=dt.date(2000, 12, 29))
    e = ex.effective("GC", w, use=("real_yield", "gold"))
    res = st.mode1_multi({"GC": e["betas"]}, {"GC": 100_000.0}, {"real_yield": 50.0}, {"GC": e})
    line = res["rows"][0]["rule_text"]
    assert line == "GC: no other chosen factor is available for this window; only its own column (Gold) moves"
    assert "via GC's regression" not in line and res["rows"][0]["pnl_usd"] == 0.0
    with pytest.raises(st.StressError, match="not available for this window"):
        st.response(1, shocks="real_yield:50", hyp=["GC:usd:long:100000"], window=w, use=("real_yield", "gold"))
    m1 = st.response(1, shocks="gold:-5", hyp=["GC:usd:long:100000"], window=w, use=("real_yield", "gold"))["result"]
    assert m1["rows"][0]["rule_text"] == "exact: GC is the Gold factor"


def test_mode2_note_for_an_exact_row(world):
    r = st.response(2, shocks="equity:-10", hyp=["ES:c:long:1", "ZN:c:long:1"], window=120)["result"]
    es = next(x for x in r["rows"] if x["series"] == "ES")
    assert es["note"] == "ES is the Equity factor: it follows Equity's move (the shock, or its implied move)"
    assert next(x for x in r["rows"] if x["series"] == "ZN")["note"] == ""
    m1 = st.response(1, shocks="equity:-10", hyp=["ES:c:long:1"], window=120)["result"]
    assert m1["rows"][0]["note"] == "exact: ES is the Equity factor"                 # Mode 1's own note unchanged
