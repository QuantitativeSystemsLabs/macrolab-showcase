"""Lab 2, milestone L2-1 (branch lab2-l2-1): parsers on checked-in excerpts of the real official files,
storage, the /api/curves/ API (shapes and the nearest-earlier-date rule) and the /curves page.
Expected values below are quoted from the files themselves (tests/fixtures/curves/)."""

import math
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from macrolab import curves as cv
from macrolab.app import app
import needs as nd                                  # decision 214(1): skip without what a test reads

FIX = Path(__file__).parent / "fixtures" / "curves"


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


# ---------------------------------------------------------------------------
# Parsers, on excerpts of the real files
# ---------------------------------------------------------------------------

def test_us_par_parser():
    df = cv.parse_us_par((FIX / "us_par_2026_excerpt.csv").read_text(encoding="utf-8"))
    # File line: 11/19/2026,4.20,4.27,4.29,4.34,4.35,4.42,4.62,4.76,4.81,4.86,4.94,5.04,5.43,5.40
    row = df.loc["2026-11-19"]
    assert list(df.columns) == ["1M", "1.5M", "2M", "3M", "4M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "20Y", "30Y"]
    assert (row["1M"], row["1.5M"], row["10Y"], row["30Y"]) == (4.20, 4.27, 5.04, 5.40)
    assert df.loc["2026-11-18", "2Y"] == 4.80


def test_us_par_parser_older_layout():
    df = cv.parse_us_par((FIX / "us_par_1990_excerpt.csv").read_text(encoding="utf-8"))
    # File: Date,"3 Mo","6 Mo","1 Yr","2 Yr","3 Yr","5 Yr","7 Yr","10 Yr","30 Yr" / 01/02/1990,7.83,...,7.94,8.00
    assert list(df.columns) == ["3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "30Y"]
    assert df.loc["1990-01-02", "10Y"] == 7.94 and df.loc["1990-01-02", "3M"] == 7.83


def test_us_parser_rejects_unknown_columns():
    with pytest.raises(cv.CurveError):
        cv.parse_us_par('Date,"9 Mo"\n01/02/1990,7.0\n')


def test_bundesbank_parser():
    series, meta = cv.parse_bbk((FIX / "de_R10XX_excerpt.csv").read_text(encoding="utf-8"))
    assert "method by Svensson" in meta["title"] and "residual maturity of 10.0 years" in meta["title"]
    assert meta["unit"] == "Prozent" and meta["unit multiplier"] == "One"
    assert series.loc[pd.Timestamp("2026-11-20").date()] == 3.39  # "2026-11-20,3.39,"
    assert series.loc[pd.Timestamp("2026-11-18").date()] == 3.43
    assert len(series) == 3  # the "." rows ("No value available") are dropped


def test_mof_parser_current_and_historical():
    cur = cv.parse_mof((FIX / "jp_jgbcme_current.csv").read_text(encoding="cp932"))
    last = cur.loc["2026-11-19"]
    assert (last["1Y"], last["10Y"], last["40Y"]) == (1.659, 2.87, 4.092)
    assert list(cur.columns)[-3:] == ["25Y", "30Y", "40Y"]
    hist = cv.parse_mof((FIX / "jp_jgbcme_all_excerpt.csv").read_text(encoding="cp932"))
    first = hist.loc["1974-09-24"]
    assert first["1Y"] == 10.327 and math.isnan(first["10Y"])  # "-" is a missing value


def test_boe_spot_parser():
    data = (FIX / "uk_spot_excerpt.xlsx").read_bytes()
    df = cv.parse_boe_spot(data)
    assert df.shape == (3, 80)
    assert df.columns[0] == "6M" and df.columns[-1] == "40Y"
    assert df.loc["2026-11-19", "10Y"] == pytest.approx(5.303469252170214, abs=1e-12)
    assert "40-year maturity" in cv.boe_info_text(data)


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

def test_save_and_load_round_trip(tmp_path):
    df = cv.parse_mof((FIX / "jp_jgbcme_current.csv").read_text(encoding="cp932"))
    cv.save_curve("jp", df, {"type": "test"}, curves_dir=tmp_path)
    back, meta = cv.load_curve("jp", curves_dir=tmp_path)
    assert back.shape == df.shape
    assert back.loc["2026-11-19", "10Y"] == 2.87
    assert meta["first_date"] == "2026-11-02" and meta["last_date"] == "2026-11-19"
    assert meta["tenors"][0] == {"label": "1Y", "years": 1.0} and meta["tenors"][-1]["years"] == 40.0
    assert meta["tenor_first_valid"]["10Y"] == "2026-11-02"


@nd.needs("data/curves/us.csv", "data/curves/de.csv", "data/curves/uk.csv", "data/curves/jp.csv")
def test_stored_data_matches_the_excerpts():
    us, meta = cv.load_curve("us")
    # decision 111(2): a final observation (2019), not a recent one a publisher can revise
    assert us.loc["2019-11-20", "10Y"] == 1.73 and us.loc["1990-01-02", "10Y"] == 7.94
    assert meta["convention_as_stated"].startswith("not stated in the file")
    uk, _ = cv.load_curve("uk")
    assert uk.loc["2019-11-20", "10Y"] == pytest.approx(0.7153861825, abs=1e-8)
    de, _ = cv.load_curve("de")
    assert de.loc["2019-11-20", "10Y"] == -0.38
    jp, _ = cv.load_curve("jp")
    assert jp.loc["2019-11-20", "10Y"] == -0.106


def test_tenor_labels():
    assert cv.tenor_years("1.5M") == pytest.approx(0.125) and cv.tenor_years("30Y") == 30.0
    assert cv._label(0.5) == "6M" and cv._label(10.0) == "10Y" and cv._label(1.5) == "1.5Y"


# ---------------------------------------------------------------------------
# API and page
# ---------------------------------------------------------------------------

@nd.needs("data/curves/us.csv", "data/curves/de.csv", "data/curves/uk.csv", "data/curves/jp.csv")
def test_countries(client):
    rows = {r["country"]: r for r in client.get("/api/curves/countries").json()}
    assert list(rows) == ["us", "de", "uk", "jp", "fr", "ea"]   # 101(9): Italy has no curve card; ea: item 16b
    for code in ("us", "de", "uk", "jp"):
        assert rows[code]["available"] is True and rows[code]["first_date"] < rows[code]["last_date"]
    # France (decision 101(9)) is git-ignored and local: available exactly where its file has been fetched
    assert rows["fr"]["available"] is cv.curve_path("fr").exists()
    # The euro area (item 16b) is a cloud source: available once the refresh workflow has committed ea_all.csv
    assert rows["ea"]["available"] is cv.curve_path("ea").exists()


@nd.needs("data/curves/uk.csv", "data/curves/de.csv")
def test_curve_on_a_date_and_the_nearest_earlier_rule(client):
    exact = client.get("/api/curves/uk?date=2026-11-19").json()
    assert exact["date"] == "2026-11-19" and exact["date_rule"] == "as requested"
    assert len(exact["points"]) == 80 and exact["points"][0]["label"] == "6M"
    weekend = client.get("/api/curves/uk?date=2026-11-15").json()  # a Sunday
    assert weekend["date"] == "2026-11-13" and "nearest earlier date" in weekend["date_rule"]
    latest = client.get("/api/curves/de").json()                # no date: the latest stored date (moves with refreshes)
    de, _ = cv.load_curve("de")
    assert latest["date"] == de.index[-1].strftime("%Y-%m-%d")
    pts = {p["label"]: p["value"] for p in latest["points"]}
    assert pts["10Y"] == de.iloc[-1]["10Y"] and latest["curve_type"].startswith("term structure")
    fixed = {p["label"]: p["value"] for p in client.get("/api/curves/de?date=2019-11-20").json()["points"]}
    assert fixed["10Y"] == -0.38                                           # decision 111(2): a final observation (2019), not a recent one a publisher can revise


@nd.needs("data/curves/jp.csv")
def test_missing_tenors_are_left_out_not_zero(client):
    early = client.get("/api/curves/jp?date=1974-09-24").json()
    labels = [p["label"] for p in early["points"]]
    assert "9Y" in labels and "10Y" not in labels  # "-" in the file


@nd.needs("data/curves/us.csv", "data/curves/us_fred_cmt.csv", "data/curves/uk.csv")
def test_history(client):
    h = client.get("/api/curves/us/history?tenor=10").json()
    # Since B4 (20 Nov 2026) the US history starts with FRED's H.15 series; the par file still starts at the splice.
    assert h["tenor"] == "10Y" and h["dates"][0] == "1962-01-02"
    assert h["values"][h["dates"].index("2019-11-20")] == 1.73          # a fixed final date (decision 111(2))
    assert h["splice"]["splice_date"] == "1990-01-02"
    assert client.get("/api/curves/us/history?tenor=0.5").json()["tenor"] == "6M"
    assert client.get("/api/curves/uk/history?tenor=40Y").json()["dates"][0] == "2016-01-04"


@nd.needs("data/curves/us.csv")
def test_api_errors(client):
    assert client.get("/api/curves/it").status_code == 404   # decision 101(9)
    assert client.get("/api/curves/xx").status_code == 404
    assert client.get("/api/curves/us?date=1980-01-01").status_code == 404  # before the series starts
    assert client.get("/api/curves/us?date=19-11-2026").status_code == 400
    assert client.get("/api/curves/us/history?tenor=11").status_code == 404


def test_curves_page_served(client):
    page = client.get("/curves")
    assert page.status_code == 200
    assert "Rates" in page.text and 'href="/"' in page.text
    assert client.get("/static/js/curves.js").status_code == 200
    assert client.get("/static/css/curves.css").status_code == 200
