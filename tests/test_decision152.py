"""Decision 152: the decision 151 answers (Claude Chat's audit; Anvith, 28 November 2026)."""

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from macrolab import risk, stress                                               # noqa: E402
from test_decision119 import api, world                                         # noqa: E402,F401  (pytest fixtures)

REAL = (risk.FUTURES_DIR / "MES.json").exists() or (risk.FUTURES_DIR / "ES.json").exists()
BOOK136 = "hyp=MES:usd:long:73083,ZN:usd:short:106531,MCL:usd:long:24924&hacct=100000&to=2026-11-27"


# ---- 152(1): an empty live book counts as no book -----------------------------------------------------------------

def test_no_book_without_rows():
    # 152(1) as amended by register 13.58: without hypothetical rows there is no book (no live book exists any more).
    assert risk.active_book(0)["kind"] == "none" and risk.active_book(0)["empty"] == risk.NO_BOOK
    assert risk.active_book(2)["kind"] == "hypothetical"


# ---- 152(2)-(3): the breakdown's two columns, no adjustment row -----------------------------------------------------

SIX = [("mode=1&shocks=real_yield:50", "&hyp=ZN:usd:short:100000,6E:usd:long:40000"),          # one shock, no factor series
       ("mode=1&shocks=equity:-10,oil:-20", "&hyp=ES:usd:long:73083,ZN:usd:short:106531,CL:usd:long:24924"),
       ("mode=1&shocks=equity:0,oil:-20", "&hyp=ES:usd:long:73083,ZN:usd:short:106531,CL:usd:long:24924"),   # a zero shock
       ("mode=2&shocks=dollar:2", "&hyp=ZN:usd:short:100000,6E:usd:long:40000"),
       ("mode=2&shocks=equity:-10", "&hyp=ES:usd:long:73083,ZN:usd:short:106531,CL:usd:long:24924"),
       ("mode=2&shocks=equity:-10,gold:-5", "&hyp=ES:usd:long:73083,GC:usd:long:50000,6B:usd:short:30000")]


@pytest.mark.parametrize("q,hyp", SIX)
def test_breakdown_sums_marks_and_columns(api, q, hyp):
    r = api.get(f"/api/factors/stress?{q}{hyp}&hacct=100000&window=120").json()["result"]
    bd = r["breakdown"]
    assert "adjustment" not in bd and not hasattr(stress, "ADJUST_TEXT")
    assert round(sum(x["pnl_usd"] for x in bd["rows"]), 2) == round(r["total_usd"], 2) == round(bd["total_usd"], 2)
    for x in bd["rows"]:
        assert x["marked"] == (abs(x["exposure_usd"] - x["book_exposure_usd"]) >= 0.005)
        assert x["pnl_usd"] == pytest.approx(x["exposure_usd"] * x["move"], rel=1e-12, abs=1e-9)
    if q.startswith("mode=1&shocks=real_yield"):                     # one shock, no factor instrument: equal columns
        assert not any(x["marked"] for x in bd["rows"]) and not bd["reasons"]
    if "equity:0" in q:                                                # a zero shock still shows its exposure
        eq = next(x for x in bd["rows"] if x["factor"] == "equity")
        assert eq["move"] == 0 and eq["pnl_usd"] == 0 and eq["exposure_usd"] != 0
    marked = {x["factor"] for x in bd["rows"] if x["marked"]}
    assert {x["factor"] for x in bd["reasons"]} == marked              # every ‡ row is explained


@pytest.mark.skipif(not REAL, reason="no local futures import (git-ignored; built on each machine)")
def test_the_136_book_mode1_breakdown():
    from fastapi.testclient import TestClient
    from macrolab.app import app
    r = TestClient(app).get(f"/api/factors/stress?mode=1&shocks=equity:-10,oil:-20&{BOOK136}").json()["result"]
    rows = {x["factor"]: x for x in r["breakdown"]["rows"]}
    assert round(r["total_usd"]) == -12622 and round(r["breakdown"]["total_usd"], 2) == round(r["total_usd"], 2)
    assert (round(rows["equity"]["exposure_usd"], 2), round(rows["equity"]["book_exposure_usd"], 2)) == (750.12, 434.74)
    assert (round(rows["oil"]["exposure_usd"], 2), round(rows["oil"]["book_exposure_usd"], 2)) == (256.02, 178.3)
    assert rows["equity"]["marked"] and rows["oil"]["marked"]


# ---- 152(7): thin tails ---------------------------------------------------------------------------------------------

def test_thin_tail_exactly_below_five():
    rng = np.random.default_rng(3)
    for n, want95, want99 in ((251, False, True), (52, True, True), (600, False, False)):
        rets = pd.DataFrame({"ES": rng.normal(0, 0.01, n)})
        t = risk.var_table(rets, {"ES": 100000.0}, "daily" if n != 52 else "weekly", 100000.0)
        for row in t["rows"]:
            if row["method"] == "parametric":
                assert row["thin_tail"] is False and row["tail_n"] is None
            else:
                assert row["thin_tail"] == (row["tail_count"] < 5) and row["tail_n"] == row["tail_count"]
                assert row["thin_tail"] == (want95 if row["alpha"] == 0.95 else want99)


@pytest.mark.skipif(not REAL, reason="no local futures import (git-ignored; built on each machine)")
def test_the_136_book_thin_tails():
    from fastapi.testclient import TestClient
    from macrolab.app import app
    c = TestClient(app)
    got = {}
    for freq in ("daily", "weekly"):
        for row in c.get(f"/api/factors/var?freq={freq}&{BOOK136}").json()["var"]["rows"]:
            if row["method"] == "historical" and row["horizon"] != "10-day":
                got[(freq, row["alpha"])] = (row["tail_n"], row["thin_tail"])
    assert got == {("daily", 0.95): (13, False), ("daily", 0.99): (3, True),
                   ("weekly", 0.95): (3, True), ("weekly", 0.99): (1, True)}
