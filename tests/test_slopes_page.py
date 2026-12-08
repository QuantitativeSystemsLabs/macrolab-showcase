"""L2-7b (build spec decision 68): the Slopes section on /curves.

Stored-data checks (independent of the latest stored date) and the page wiring. The table values below are a final
date, 2019-12-20 (W = 20, native; decision 111(2): the refresh gate asserts no value a publisher can revise; the 21 Nov
2026 table read in the browser was replaced); they must equal the labels API the tables are drawn from."""

import datetime as dt

import pytest
from fastapi.testclient import TestClient

from macrolab import curves_slopes as cs
from macrolab.app import app
import needs as nd                                  # decision 214(1): skip without what a test reads

client = TestClient(app)

TABLE_2019_12_20_W20 = {   # country: (date, level bp, Δslope bp, label, state since)
    "2s10s": {"us": ("2019-12-20", 29.0, 12.0, "bear steepener", "2019-08-30"),
              "uk": ("2019-12-20", 25.66, 7.59, "bear steepener", "2008-06-30"),
              "de": ("2019-12-20", 44.0, 13.0, "bear steepener", "2008-06-20"),
              "jp": ("2019-12-20", 11.7, 0.3, "no material change", "1991-09-06")},
    "5s30s": {"us": ("2019-12-20", 61.0, -1.0, "no material change", "2006-03-14"),
              "uk": ("2019-12-20", 74.97, -9.05, "flattening twist", "2016-01-04"),
              "de": ("2019-12-20", 82.0, 5.0, "no material change", "2000-08-01"),
              "jp": ("2019-12-20", 51.9, -9.8, "bear flattener", "1999-09-02")},
}


@nd.needs("data/curves/us.csv", "data/curves/de.csv", "data/curves/uk.csv", "data/curves/jp.csv")
@pytest.mark.parametrize("spread", ["2s10s", "5s30s"])
def test_tables_equal_the_labels_api(spread):
    # Each country is queried on the date its row was shown for (UK and Japan: their nearest earlier date, 19 Nov), so
    # the check does not depend on the latest stored date (the data-guard copy has one more business day).
    for c, (date, level, dslope, label, since) in TABLE_2019_12_20_W20[spread].items():
        r = client.get(f"/api/curves/slopes/labels?spread={spread}&basis=native&w=20&date={date}&countries={c}").json()["countries"][c]
        assert (r["date"], r["label"], r["state"], r["since"]) == (date, label, "positive", since), c
        assert r["level_bp"] == pytest.approx(level, abs=0.01) and r["delta_slope_bp"] == pytest.approx(dslope, abs=0.01)
    # A Saturday is flagged as the nearest earlier date for every country stored here (France is git-ignored and local,
    # decision 101(9), so it is absent on the GitHub runner, where this test is the refresh gate).
    sat = client.get(f"/api/curves/slopes/labels?spread={spread}&w=20&date=2026-11-21").json()["countries"]
    stored = cs.stored_countries()
    assert set(sat) == set(stored) and {"us", "uk", "de", "jp"} <= set(sat)
    assert all(sat[c]["moved"] is True for c in stored)


@nd.needs("data/curves/de.csv")
def test_de_5s30s_on_the_dead_band_edge():
    # A change exactly at the band's edge is inside it: Germany's 5s30s on 2019-12-20 moved +5.0 bp with d = 5 bp: no
    # material change. (Decision 111(2): a final date replaces the UK 4.97 bp case of 19 Nov 2026, which the Bank of
    # England can revise.)
    r = client.get("/api/curves/slopes/labels?spread=5s30s&w=20&date=2019-12-20&countries=de").json()["countries"]["de"]
    assert r["delta_slope_bp"] == pytest.approx(5.0, abs=1e-6) and r["d_bp"] == 5.0 and r["label"] == "no material change"


@nd.needs("data/curves/us.csv", "data/curves/de.csv", "data/curves/uk.csv", "data/curves/jp.csv")
def test_2008_tables_uk_5s30s_has_no_value():
    j = client.get("/api/curves/slopes/labels?spread=5s30s&w=20&date=2008-10-01").json()
    assert j["countries"]["uk"]["level_bp"] is None and j["countries"]["uk"]["label"] is None   # UK grid to 25 years
    assert j["countries"]["us"]["level_bp"] == pytest.approx(135.0)                             # the US gap ends 2006


@nd.needs("data/curves/us.csv")
def test_comparison_toggle_serves_the_comparison_series():
    native = client.get("/api/curves/slopes?spread=2s10s&basis=native&countries=us&from=2019-11-20&to=2019-11-20").json()
    comp = client.get("/api/curves/slopes?spread=2s10s&basis=comparison&countries=us&from=2019-11-20&to=2019-11-20").json()
    assert native["countries"]["us"]["values"] == [17.0]                                     # a final date, 111(2)
    assert comp["countries"]["us"]["values"] == [pytest.approx(cs.spread_series(cs.legs("us", "2s10s", "comparison")).loc["2019-11-20"], abs=0.01)]
    assert comp["basis"] == "comparison" and comp["countries"]["us"]["values"] != native["countries"]["us"]["values"]


def test_page_section_and_wiring():
    page = client.get("/curves").text
    for needle in ('id="sl-title"', ">Slopes<", 'id="sl-grid"', 'id="sl-controls"', 'id="sl-how"', "How labels work"):
        assert needle in page
    js = client.get("/static/js/curves_slopes.js").text
    assert "zeroLine: true" in js and 'defaultZoom: "10Y"' in js
    assert "data-sl-basis" in js and "data-sl-country" in js and "data-sl-w" in js           # basis, countries, W
    assert "/api/curves/slopes?spread=${sp.key}&basis=${prefs.basis}" in js                    # the toggle feeds the data
    assert "/api/curves/slopes/labels?spread=${sp.key}&basis=${prefs.basis}&w=${prefs.w}&date=" in js
    assert "loadSlopePrefs(store)" in js and "saveSlopePrefs(store, prefs)" in js               # choices kept
    assert "native published basis" in js and "comparison basis (zero-coupon, annual)" in js    # titles name the basis
    assert "par-treated, approximate" in js and 'prefs.basis === "comparison" ? "" : "hidden"' in js   # JP note only there
    assert ".zero-line" in client.get("/static/css/curves.css").text
    assert "zeroLine" in client.get("/static/js/charts.js").text


def test_cards_stay_native():
    main = client.get("/static/js/curves.js").text
    assert "/api/curves/slopes/labels?spread=2s10s&basis=native&w=20&date=" in main            # never the toggle's basis
    assert "prefs.basis" not in main
