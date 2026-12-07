"""Decision 145, Part C: the long-history maturities with their first dates and gaps (1); the page's default model,
Equity alone, while the engine's `use=None` stays all seven (2); the holdings, account value and gross exposure per
factor family in Book exposure (4); raw β beside the standardised β on Factor betas (2D) (5)."""

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from macrolab import app as web
from macrolab import exposure as ex
from macrolab import factor_set as fs
from macrolab import geometry as geo

from test_decision119 import api, world        # noqa: F401  (pytest fixtures)
from test_decision134 import data              # noqa: F401  (synthetic and, where imported, real futures)

ALL7 = ",".join(fs.KEYS)
HYP = "hyp=MES:c:long:2,ZN:c:short:1,MCL:c:long:3&hacct=100000"


# ---- 145(1): the long-history maturities ----------------------------------------------------------------------------

def test_history_gaps_never_interpolated():
    idx = pd.to_datetime(["2001-01-02", "2001-01-03", "2001-03-15", "2001-03-16"])
    assert web.history_gaps(pd.Series([1.0, 2.0, 3.0, 4.0], index=idx)) == [
        {"from": "2001-01-03", "to": "2001-03-15", "days": 71}]
    assert web.history_gaps(pd.Series([1.0, 2.0], index=idx[:2])) == []


def test_stored_maturities_and_the_us_20y_gap():
    c = TestClient(web.app)
    j = c.get("/api/curves/us/history?tenor=20")
    if j.status_code != 200:
        pytest.skip("no stored US curve")
    j = j.json()
    mats = {m["years"]: m for m in j["maturities"]}
    assert sorted(mats) == [1, 2, 5, 10, 20, 30]
    gap = {"from": "1986-12-31", "to": "1993-10-01"}
    assert any(g["from"] == gap["from"] and g["to"] == gap["to"] for g in j["gaps"])
    assert any(g["from"] == gap["from"] for g in mats[20]["gaps"])
    inside = [d for d in j["dates"] if gap["from"] < d < gap["to"]]
    assert inside == []                                   # drawn with the gap: no value inside it, nothing interpolated
    assert mats[20]["first"] == j["dates"][0]
    for cc in ("de", "uk", "jp"):
        r = c.get(f"/api/curves/{cc}/history?tenor=10").json()
        assert [m["years"] for m in r["maturities"]] == [1, 2, 5, 10, 20, 30], cc
        for m in r["maturities"]:
            first = c.get(f"/api/curves/{cc}/history?tenor={m['years']}").json()["dates"][0]
            assert m["first"] == first, (cc, m)


# ---- 145(2): the page default and the engine default ----------------------------------------------------------------

def test_page_default_is_equity_and_engine_default_stays_all_seven():
    assert fs.PAGE_DEFAULT == ("equity",)
    assert tuple(fs.normalise_use(None)) == fs.KEYS


def test_es_refusal_adds_the_hint(data):
    _, win = data
    with pytest.raises(ex.ExposureError, match="tick another factor to fit ES$"):
        ex.regress("ES", win, use=fs.PAGE_DEFAULT)


def test_all_seven_explicit_equals_the_default(api):
    q = "window=120"
    for path in (f"/api/factors/exposure?{q}&series=ZN", f"/api/factors/book-exposure?{q}&{HYP}",
                 f"/api/factors/stress?{q}&mode=1&shocks=equity:-10,real_yield:50&{HYP}",
                 f"/api/factors/stress?{q}&mode=2&shocks=equity:-10&{HYP}", f"/api/factors/stress?{q}&mode=3&{HYP}",
                 f"/api/factors/geometry?{q}&view=compass&f1=real_yield&f2=dollar&inst=ZN,ES,6E",
                 f"/api/factors/geometry?{q}&view=plane&f1=real_yield&f2=breakeven&series=ZN"):
        a, b = api.get(path), api.get(f"{path}&fs={ALL7}")
        assert a.status_code == 200 and b.status_code == 200, (path, a.text[:200])
        assert a.json() == b.json(), path


# ---- 145(4): holdings, the account value and gross exposure ----------------------------------------------------------

def test_holdings_account_and_gross(api):
    j = api.get(f"/api/factors/book-exposure?window=120&{HYP}").json()
    rows = {r["code"]: r for r in j["holdings"]["rows"]}
    assert set(rows) == {"MES", "ZN", "MCL"}
    for code, n, side in (("MES", 2, "long"), ("ZN", 1, "short"), ("MCL", 3, "long")):
        r = rows[code]
        assert r["contracts"] == n and r["side"] == side and r["price"] and r["price_date"]
        sign = 1 if side == "long" else -1
        assert r["notional_usd"] == pytest.approx(sign * n * float(r["multiplier"]) * float(r["price"]), abs=0.005)
    assert j["account"] == {"usd": 100000.0, "label": "% of hypothetical account value", "source": "hypothetical"}
    g = {x["family"]: x for x in j["gross"]["rows"]}
    assert list(g) == ["Equity", "Rates (Treasuries)", "Oil"]
    assert g["Equity"]["gross_usd"] == pytest.approx(abs(rows["MES"]["notional_usd"]))
    assert g["Rates (Treasuries)"]["gross_usd"] == pytest.approx(abs(rows["ZN"]["notional_usd"]))
    assert g["Oil"]["multiple"] == pytest.approx(abs(rows["MCL"]["notional_usd"]) / 100000.0, rel=1e-12)
    tot = sum(abs(r["notional_usd"]) for r in rows.values())
    assert j["gross"]["total_usd"] == pytest.approx(tot) and j["gross"]["total_multiple"] == pytest.approx(tot / 1e5)
    k = api.get(f"/api/factors/book-exposure?window=120&{HYP}&acct=250000").json()
    assert k["account"]["source"] == "entered" and k["account"]["usd"] == 250000.0
    assert k["gross"]["total_multiple"] == pytest.approx(tot / 250000.0, rel=1e-12)


def test_gross_without_an_account():
    g = ex.gross_exposure({"ES": -50.0, "NQ": 30.0, "XYZ": 5.0}, None)
    assert [(r["family"], r["gross_usd"], r["multiple"]) for r in g["rows"]] == [("Equity", 80.0, None), ("Other", 5.0, None)]
    assert g["total_multiple"] is None


# ---- 145(5): raw β beside the standardised β ------------------------------------------------------------------------

def test_raw_beta_equals_regress_and_standardised_is_raw_times_sd(data):
    _, win = data
    c = geo.compass("real_yield", "dollar", win, instruments=["ZN", "6E", "NQ", "ES", "DXY"])
    sd = fs.panel(win).data[list(fs.KEYS)].std(ddof=1)
    assert [a["raw_unit"] for a in c["axes"]] == ["% per bp", "% per %"]
    assert c["axes"][0]["raw_label"] == "Δ Real yield, β (% per bp)" and c["raw_note"] == geo.RAW_NOTE
    seen_exact = False
    for p in c["points"]:
        if p["kind"] == "exact":
            seen_exact = True
            assert p["key"] == "DXY" and p["y_raw"] == 1.0 and p["x_raw"] == 0.0 and p["se_y_raw"] == 0.0
            assert p["y"] == pytest.approx(float(sd["dollar"]), rel=1e-12)
            continue
        r = ex.regress(p["key"], win)
        b = ex.betas_of(r)
        assert p["x_raw"] == pytest.approx(b["real_yield"], rel=1e-12) and p["y_raw"] == pytest.approx(b["dollar"], rel=1e-12)
        assert p["x"] == pytest.approx(p["x_raw"] * float(sd["real_yield"]), rel=1e-12)
        assert p["y"] == pytest.approx(p["y_raw"] * float(sd["dollar"]), rel=1e-12)
        assert p["se_x"] == pytest.approx(p["se_x_raw"] * float(sd["real_yield"]), rel=1e-12, abs=1e-15)
    assert seen_exact


def test_strip_carries_raw_too(data):
    _, win = data
    c = geo.compass("equity", "none", win, use=fs.PAGE_DEFAULT, instruments=["NQ", "ES"])
    pts = {p["key"]: p for p in c["points"]}
    assert pts["ES"]["kind"] == "exact" and pts["ES"]["x_raw"] == 1.0 and pts["ES"]["y_raw"] is None
    assert pts["NQ"]["x"] == pytest.approx(pts["NQ"]["x_raw"] * c["axes"][0]["factor_sd"], rel=1e-12)


def test_quadrant_text_has_its_separator():
    q = geo.quadrants("real_yield", "gold")
    assert q["mp"]["text"] == "falls when Δ Real yield rises · rises with Gold"
    assert "risesrises" not in q["mp"]["text"]
