"""L2-6b (build spec decision 65): breakevens, implied inflation, the real curve on a date and the page.

Stored-data tests: they read data/curves as stored and must not depend on the latest stored date (the data-guard test
runs this file on a copy with one more business day)."""

import csv
import datetime as dt

import pytest
from fastapi.testclient import TestClient

from macrolab import curves as cv
from macrolab import curves_real as cr
from macrolab.app import app
import needs as nd                                  # decision 214(1): skip without what a test reads

client = TestClient(app)


def stored_row(code: str, day: str) -> dict[str, str]:
    with open(cv.curve_path(code), encoding="utf-8", newline="") as f:
        return next(r for r in csv.DictReader(f) if r["date"] == day)


# ---------------------------------------------------------------------------
# US par breakevens, hand-checked from the stored files
# ---------------------------------------------------------------------------

@nd.needs("data/curves/us.csv", "data/curves/us_real.csv")
def test_us_10y_breakeven_by_hand():
    # A final date (decision 111(2)): a recent day's inputs can be revised by Treasury.
    n, r = stored_row("us", "2019-11-20"), stored_row("us_real", "2019-11-20")
    by_hand = float(n["10Y"]) - float(r["10Y"])                 # 1.73 - 0.13
    assert (float(n["10Y"]), float(r["10Y"])) == (1.73, 0.13)
    b = cr.breakevens("us", ["10Y"], dt.date(2019, 11, 20), dt.date(2019, 11, 20))
    assert b["dates"] == ["2019-11-20"] and b["series"]["10Y"] == [pytest.approx(by_hand)] == [pytest.approx(1.60)]
    assert b["bp"]["10Y"] == [pytest.approx(b["series"]["10Y"][0] * 100)] == [pytest.approx(160.0)]
    assert b["inputs"]["10Y"] == {"nominal": [1.73], "real": [0.13]}


@nd.needs("data/curves/us.csv", "data/curves/us_real.csv")
def test_us_breakeven_needs_both_inputs():
    b = cr.breakevens("us", ["10Y", "30Y"], dt.date(2008, 10, 1), dt.date(2008, 10, 1))
    assert b["series"]["10Y"] == [pytest.approx(3.77 - 2.26)] and b["series"]["30Y"] == [None]   # real 30Y starts 2010
    assert b["first_valid"]["30Y"] == "2010-02-22"
    full = cr.breakevens("us", ["30Y"])
    assert full["dates"][0] == "2010-02-22" and all(v is not None for v in full["series"]["30Y"][:5])
    # No date where only one input exists: every returned breakeven has both inputs.
    b = cr.breakevens("us", ["5Y", "7Y", "10Y", "20Y", "30Y"], dt.date(2025, 1, 1), dt.date(2025, 12, 31))
    for t in b["tenors"]:
        for v, n, r in zip(b["series"][t], b["inputs"][t]["nominal"], b["inputs"][t]["real"]):
            assert (v is None) == (n is None or r is None)
            if v is not None:
                assert v == pytest.approx(n - r)


@nd.needs("data/curves/us.csv", "data/curves/us_real.csv")
def test_us_breakeven_label_and_caveat():
    b = cr.breakevens("us", ["5Y"], dt.date(2026, 11, 2), dt.date(2026, 11, 6))
    assert b["label"] == "par-yield breakeven, not zero-coupon"
    assert b["caveat"] == ("TIPS breakevens include liquidity and inflation-risk premia and reflect TIPS' deflation floor; "
                           "they are not a pure inflation forecast.")


# ---------------------------------------------------------------------------
# UK RPI implied inflation, as published
# ---------------------------------------------------------------------------

@nd.needs("data/curves/uk_inflation.csv")
def test_uk_values_equal_the_stored_inflation_curve():
    row = stored_row("uk_inflation", "2026-11-19")
    b = cr.breakevens("uk", ["5Y", "10Y", "20Y", "30Y"], dt.date(2026, 11, 19), dt.date(2026, 11, 19))
    for t in b["tenors"]:
        assert b["series"][t] == [pytest.approx(float(row[t]), abs=1e-6)]
    assert b["label"] == "RPI implied inflation (BoE), zero-coupon, continuously compounded"
    assert b["caveat"] == ("Implied inflation is RPI-based (index-linked gilts are linked to RPI), not CPI; it includes an "
                           "inflation risk premium. The Bank expects the 2030 alignment of RPI with CPIH to affect the "
                           "curve's fitting around that point.")
    assert "bp" not in b and "inputs" not in b


# ---------------------------------------------------------------------------
# API shapes, nearest-earlier flags, date bounds
# ---------------------------------------------------------------------------

@nd.needs("data/curves/us.csv", "data/curves/us_real.csv", "data/curves/uk_inflation.csv")
def test_breakevens_api():
    j = client.get("/api/curves/breakevens?country=us&tenors=5,10&from=2026-11-02&to=2026-11-06").json()
    assert j["tenors"] == ["5Y", "10Y"] and set(j) >= {"dates", "series", "bp", "inputs", "label", "basis", "source",
                                                       "caveat", "first_valid", "available_tenors"}
    assert j["dates"][0] >= "2026-11-02" and j["dates"][-1] <= "2026-11-06"
    assert client.get("/api/curves/breakevens?country=us").json()["tenors"] == ["5Y", "10Y"]    # default 5 and 10
    assert client.get("/api/curves/breakevens?country=de").status_code == 404
    assert client.get("/api/curves/breakevens?country=us&tenors=2").status_code == 400
    assert client.get("/api/curves/breakevens?country=uk&tenors=7").status_code == 400          # no UK 7-year
    assert client.get("/api/curves/breakevens?country=us&from=soon").status_code == 400


@nd.needs("data/curves/us.csv", "data/curves/us_real.csv", "data/curves/uk.csv", "data/curves/uk_real.csv", "data/curves/uk_inflation.csv")
def test_real_api_and_page_date_table():
    j = client.get("/api/curves/real/us?date=2008-10-01").json()
    assert (j["date"], j["moved"], j["label"]) == ("2008-10-01", False, "real (par, TIPS)")
    assert [p["label"] for p in j["points"]] == ["5Y", "7Y", "10Y", "20Y"]                       # no 30Y real in 2008
    rows = {r["tenor"]: r for r in j["table"]["rows"]}
    assert rows["30Y"]["real"] is None and rows["30Y"]["breakeven"] is None and rows["30Y"]["nominal"] == 4.22
    assert rows["10Y"]["breakeven"] == pytest.approx(1.51) and rows["10Y"]["breakeven_bp"] == pytest.approx(151.0)
    j = client.get("/api/curves/real/uk?date=2008-10-04").json()                                  # a Saturday
    assert (j["date"], j["moved"]) == ("2008-10-03", True) and j["table"]["moved"] is True
    assert j["points"][0]["years"] >= 2.5 and j["inflation_points"] and j["label"] == "real (zero-coupon, index-linked gilts)"
    rows = {r["tenor"]: r for r in j["table"]["rows"]}
    assert rows["30Y"] == {"tenor": "30Y", "nominal": None, "real": None, "inflation": None}   # grid to 25 years then
    assert client.get("/api/curves/real/jp").status_code == 404
    assert client.get("/api/curves/real/us?date=1999-01-04").status_code == 404                # before the real series
    assert client.get("/api/curves/real/us?date=bad").status_code == 400


@nd.needs("data/curves/uk.csv", "data/curves/uk_real.csv", "data/curves/uk_inflation.csv")
def test_uk_inflation_points_match_nominal_minus_real_on_a_date():
    j = client.get("/api/curves/real/uk?date=2026-11-19").json()
    infl = {p["label"]: p["value"] for p in j["inflation_points"]}
    for r in j["table"]["rows"]:
        if r["nominal"] is not None:
            assert r["nominal"] - r["real"] == pytest.approx(r["inflation"], abs=1e-5) == pytest.approx(infl[r["tenor"]], abs=1e-5)


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------

def test_page_overlay_toggle_section_and_table():
    page = client.get("/curves").text
    assert 'id="cv-real"' in page and 'id="be-grid"' in page and 'id="be-tables"' in page and "Real yields and breakevens" in page
    main = client.get("/static/js/curves.js").text
    assert "real: false" in main and "loadToggles(store)" in main and 'keep("real", state.real)' in main   # off by default, kept
    js = client.get("/static/js/curves_breakeven.js").text
    assert 'kind: "real", digits: 2' in js                    # decision 93(1): dotted by kind, in the date's colour
    assert "breakeven (par)" in js and "RPI implied inflation (BoE)" in js                  # hover rows
    assert 'const DEFAULT_TENORS = ["5Y", "10Y"]' in js and '"—"' in js                       # defaults; missing as "—"
    assert "(nearest earlier date)" in js
    css = client.get("/static/css/curves.css").text
    assert ".curve-real" in css and "stroke-dasharray: 6 3" in css
    charts = client.get("/static/js/charts.js").text
    assert "export function multiTimeChart" in charts and "opts.extraRows" in charts
