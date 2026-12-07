"""Decision 153: the decision 152 answers (Claude Chat's audit; Anvith, 28 November 2026)."""

import pytest

from macrolab import risk, stress
from test_decision119 import api, world                                         # noqa: F401  (pytest fixtures)

REAL = (risk.FUTURES_DIR / "ES.json").exists()
BOOK136 = "hyp=MES:usd:long:73083,ZN:usd:short:106531,MCL:usd:long:24924&hacct=100000&to=2026-11-27"


# ---- 153(3): reason texts name the code typed in the book, with its family -----------------------------------------

def test_code_label_rules():
    assert stress.code_label("ES", {"ES": ["MES"]}) == "MES (ES family)"
    assert stress.code_label("ES", {"ES": ["MES", "ES"]}) == "ES and MES (ES family)"
    assert stress.code_label("ES", {"ES": ["ES"]}) == "ES"
    assert stress.code_label("CL", {}) == "CL"
    assert stress.held_codes([{"code": "MES", "series": "ES"}, {"root": "MCL", "family": "CL"},
                              {"code": "ES", "series": "ES"}]) == {"ES": ["MES", "ES"], "CL": ["MCL"]}


@pytest.mark.parametrize("mode", [1, 2])
def test_reasons_name_the_typed_codes(api, mode):
    q = f"/api/factors/stress?mode={mode}&shocks=equity:-10,oil:-20&window=120&hacct=100000"
    micro = api.get(q + "&hyp=MES:usd:long:73083,ZN:usd:short:106531,MCL:usd:long:24924").json()["result"]["breakdown"]
    texts = [x["text"] for x in micro["reasons"]]
    assert texts and all(t.startswith(("MES (ES family) is ", "MCL (CL family) is ")) for t in texts), texts
    both = api.get(q + "&hyp=ES:usd:long:50000,MES:usd:long:10000,CL:usd:long:20000").json()["result"]["breakdown"]
    es = [x["text"] for x in both["reasons"] if x["series"] == "ES"]
    assert es and all(t.startswith("ES and MES (ES family) are ") and " they move " in t for t in es), es
    assert all(x["text"].startswith("CL is ") for x in both["reasons"] if x["series"] == "CL")
    full = api.get(q + "&hyp=ES:usd:long:50000,CL:usd:long:20000").json()["result"]["breakdown"]
    assert full["reasons"] and all(x["text"].startswith(("ES is ", "CL is ")) for x in full["reasons"])


@pytest.mark.skipif(not REAL, reason="no local futures import (git-ignored; built on each machine)")
def test_the_136_book_reasons_and_unchanged_totals():
    from fastapi.testclient import TestClient
    from macrolab.app import app
    c = TestClient(app)
    m1 = c.get(f"/api/factors/stress?mode=1&shocks=equity:-10,oil:-20&{BOOK136}").json()["result"]
    assert round(m1["total_usd"], 2) == -12621.66 and len(m1["breakdown"]["reasons"]) == 2
    assert {x["text"].split(" (")[0] for x in m1["breakdown"]["reasons"]} == {"MES", "MCL"}
    m2 = c.get(f"/api/factors/stress?mode=2&shocks=equity:-10&{BOOK136}").json()["result"]
    assert round(m2["total_usd"], 2) == -3241.12 and len(m2["breakdown"]["reasons"]) == 12
