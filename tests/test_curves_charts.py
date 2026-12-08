"""Lab 2 audit fixes and chart round (20 Nov 2026): the comparison's default date (A3), the DE–UK default spread (A4),
and the page parts of the readability round (B1–B3) and long-history charts (C1). The chart maths itself (monotone
curves, snapping, zoom ranges, navigator, ticks, tooltip placement) is tested in Node: tests/js/chart_core.test.mjs,
run by tests/test_parity.py."""

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from macrolab import curves as cv
from macrolab import curves_basis as cb
from macrolab.app import app
import needs as nd                                  # decision 214(1): skip without what a test reads


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


def test_latest_common_date_helper():
    a = pd.DataFrame({1.0: [1, 2, None]}, index=pd.DatetimeIndex(["2026-11-18", "2026-11-19", "2026-11-20"]))
    b = pd.DataFrame({1.0: [1, 2]}, index=pd.DatetimeIndex(["2026-11-18", "2026-11-20"]))
    assert cb.latest_common_date([a, b]) == pd.Timestamp("2026-11-18")   # the 20th is blank in a
    assert cb.latest_common_date([a]) == pd.Timestamp("2026-11-19")


@nd.needs("data/curves/us.csv", "data/curves/de.csv", "data/curves/uk.csv", "data/curves/jp.csv")
def test_comparison_defaults_to_the_latest_date_all_four_publish(client):
    j = client.get("/api/curves/compare").json()
    codes = [c["country"] for c in j["countries"]]               # France (101(9)) and the euro area (16b) where stored
    assert codes[:4] == ["us", "de", "uk", "jp"]
    common = None
    for code in codes:
        idx = cv.load_curve(code)[0].dropna(how="all").index
        common = idx if common is None else common.intersection(idx)
    expected = common.max().strftime("%Y-%m-%d")
    assert j["date"] == j["latest_common_date"] == expected
    n = len(codes)
    assert j["date_basis"] == f"latest date all {n} countries publish"
    assert all(c["date"] == expected and not c["differs_from_chosen"] for c in j["countries"])


@nd.needs("data/curves/us.csv", "data/curves/de.csv", "data/curves/uk.csv", "data/curves/jp.csv")
def test_a_chosen_date_flags_the_curves_from_an_earlier_date(client):
    j = client.get("/api/curves/compare?date=2026-11-11").json()     # Veterans Day: no US Treasury curve
    assert j["date"] == "2026-11-11" and j["date_basis"] == "chosen date"
    flags = {c["country"]: c["differs_from_chosen"] for c in j["countries"]}
    assert flags == {"us": True, "de": False, "uk": False, "jp": False,
                     **({"fr": False} if cv.curve_path("fr").exists() else {}),
                     **({"ea": False} if cv.curve_path("ea").exists() else {})}
    us = j["countries"][0]
    assert us["date"] == "2026-11-10" and us["date_rule"].startswith("nearest earlier date")


@nd.needs("data/curves/de.csv", "data/curves/uk.csv")
def test_de_uk_ten_year_is_in_the_default_spread_set(client):
    js = client.get("/static/js/curves_compare.js").text
    assert '["de-uk", 10]' in js.split("const DEFAULT_SET")[1].split(";")[0]
    j = client.get("/api/curves/spreads?pair=de-uk&tenor=10").json()
    both = cv.load_curve("de")[0].index.intersection(cv.load_curve("uk")[0].index)
    assert j["latest"]["date"] == both[-1].strftime("%Y-%m-%d")        # the latest date both publish


def test_page_has_date_navigation_pins_and_history(client):
    page = client.get("/curves").text
    for marker in ('id="cv-prev"', 'id="cv-next"', 'id="cv-pin"', 'id="cv-pins"', 'id="hist-grid"', "Long-history yields"):
        assert marker in page, marker
    main = client.get("/static/js/curves.js").text
    assert 'from "./curves_history.js"' in main and 'from "./charts.js"' in main and "MAX_PINS, pinStyle" in main          # decision 84: cap 5 from chart_core
    for path in ("/static/js/chart_core.js", "/static/js/charts.js", "/static/js/curves_history.js"):
        assert client.get(path).status_code == 200, path
    history = client.get("/static/js/curves_history.js").text
    # 145(1): the maturities come from the stored history (historyMaturityButtons); 10 by default
    assert "historyMaturityButtons(p.data.maturities)" in history and 'tenor: "10"' in history


@nd.needs("data/curves/us.csv", "data/curves/us_fred_cmt.csv", "data/curves/uk.csv", "data/curves/de.csv", "data/curves/jp.csv")
def test_history_api_serves_the_full_stored_history(client):
    starts = {"us": "1962-01-02", "uk": "1979-01-02", "de": "1997-08-07"}   # US: FRED before 1990 (B4)
    for code, first in starts.items():
        j = client.get(f"/api/curves/{code}/history?tenor=10").json()
        assert j["dates"][0] == first and len(j["dates"]) == len(j["values"]), code
    jp = client.get("/api/curves/jp/history?tenor=10").json()
    assert jp["dates"][0] == cv.load_curve("jp")[0]["10Y"].first_valid_index().strftime("%Y-%m-%d")
