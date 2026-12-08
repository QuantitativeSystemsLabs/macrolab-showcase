"""L2-7a (build spec decisions 66(5), 67): curve slopes, the steepener/flattener label rule, the API and the card line.

Stored-data tests read data/curves as stored and must not depend on the latest stored date (the data-guard test runs
this file on a copy with one more business day); the label rule is tested on synthetic legs."""

import csv
import datetime as dt

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from macrolab import curves as cv
from macrolab import curves_basis as cb
from macrolab import curves_slopes as cs
from macrolab.app import app
import needs as nd                                  # decision 214(1): skip without what a test reads

client = TestClient(app)


def row(code, day):
    with open(cv.curve_path(code), encoding="utf-8", newline="") as f:
        return next(r for r in csv.DictReader(f) if r["date"] == day)


def level(code, day, spread="2s10s", basis="native"):
    lg = cs.legs(code, spread, basis)
    return cs.spread_series(lg).loc[day]


# ---------------------------------------------------------------------------
# Hand-checked spreads from the stored CSV rows
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("code, day, expected", [("us", "2019-11-20", 17.0), ("de", "2019-11-20", 30.0),   # 111(2)
                                                 ("uk", "2026-11-19", None), ("jp", "2026-11-19", None)])
def test_hand_checked_2s10s(code, day, expected):
    nd.require(f"data/curves/{code}.csv")                       # decision 214(1)
    r = row(code, day)
    by_hand = (float(r["10Y"]) - float(r["2Y"])) * 100
    if expected is not None:
        assert by_hand == pytest.approx(expected)             # US 1.73 − 1.56; Germany −0.38 − (−0.68)
    assert level(code, day) == pytest.approx(by_hand)


@nd.needs("data/curves/us.csv", "data/curves/de.csv")
def test_us_and_de_values_by_hand():
    # decision 111(2): a final observation (2019), not a recent one a publisher can revise
    assert (float(row("us", "2019-11-20")["2Y"]), float(row("us", "2019-11-20")["10Y"])) == (1.56, 1.73)
    assert (float(row("de", "2019-11-20")["2Y"]), float(row("de", "2019-11-20")["10Y"])) == (-0.68, -0.38)


# ---------------------------------------------------------------------------
# Dead band and the label rule (synthetic)
# ---------------------------------------------------------------------------

def test_dead_band_scales_with_the_window():
    assert {w: cs.dead_band(w) for w in cs.WINDOWS} == {5: 2.5, 20: 5.0, 60: 8.5, 120: 12.0}


@pytest.mark.parametrize("ds, dl, label", [
    (-2, 3, "no material change"),         # Δslope = +5 = d: within the band
    (0, -5, "no material change"),
    (0, 5.1, "bear steepener"),            # just beyond d; a flat short leg counts with the side that moved
    (0, 10, "bear steepener"),             # Δs = 0, Δl = +10
    (5, 20, "bear steepener"),
    (20, 5, "bear flattener"),
    (-20, -5, "bull steepener"),
    (-5, -20, "bull flattener"),
    (-10, 0, "bull steepener"),
    (0, -10, "bull flattener"),
    (-9, 3, "steepening twist"),
    (4, -6, "flattening twist"),
])
def test_label_rule(ds, dl, label):
    assert cs.classify(ds, dl, 5.0) == label


def synthetic_legs(short, long, start="2026-01-01"):
    idx = pd.bdate_range(start, periods=len(short))
    return pd.DataFrame({"short": short, "long": long}, index=idx)


def test_label_one_over_w_observations_and_text():
    n = 25
    lg = synthetic_legs(np.linspace(4.0, 3.8, n), np.linspace(4.5, 4.48, n))   # short −20 bp, long −2 bp over 24 obs
    out = cs.label_one(lg, "2s10s", 20, None)
    assert out["label"] == "bull steepener" and out["from"] == lg.index[-21].strftime("%Y-%m-%d")
    assert out["delta_slope_bp"] == pytest.approx(out["delta_long_bp"] - out["delta_short_bp"])
    assert out["rule"].startswith("Over 20 business days (") and out["rule"].endswith("bull steepener.")
    assert cs.label_one(lg, "2s10s", 60, None)["label"] is None                 # W longer than the history
    assert "shorter than W = 60" in cs.label_one(lg, "2s10s", 60, None)["reason"]


def test_inversion_state_and_start():
    idx = pd.bdate_range("2026-01-01", periods=6)
    sp = pd.Series([10, -5, -3, 2, 4, 6], index=idx, dtype=float)
    st = cs.inversion_state(sp)
    assert (st["state"], st["since"], st["since_series_start"]) == ("positive", idx[3].strftime("%Y-%m-%d"), False)
    st = cs.inversion_state(sp.iloc[:3])
    assert (st["state"], st["since"]) == ("inverted", idx[1].strftime("%Y-%m-%d"))
    st = cs.inversion_state(pd.Series([3.0, 4.0], index=idx[:2]))
    assert st["since_series_start"] is True and st["since"] == idx[0].strftime("%Y-%m-%d")


@nd.needs("data/curves/us.csv")
def test_us_2s10s_positive_since_2019_08_30():
    # A final date (decision 111(2)): the 2019 inversion ended on 30 Aug 2019.
    out = cs.labels("2s10s", "native", 20, dt.date(2019, 11, 20), ["us"])["countries"]["us"]
    assert (out["state"], out["since"], out["level_bp"]) == ("positive", "2019-08-30", 17.0)


# ---------------------------------------------------------------------------
# No fills, basis
# ---------------------------------------------------------------------------

@nd.needs("data/curves/us.csv", "data/curves/uk.csv", "data/curves/de.csv")
def test_no_fill_gaps():
    us = cs.spread_series(cs.legs("us", "5s30s"))
    gap = us.loc["2002-02-19":"2006-02-08"]
    assert len(gap) > 900 and gap.isna().all()
    assert not np.isnan(us.loc["2002-02-15"]) and not np.isnan(us.loc["2006-02-09"])
    uk = cs.spread_series(cs.legs("uk", "5s30s"))
    assert uk.loc[:"2015-12-31"].isna().all() and uk.first_valid_index() == pd.Timestamp("2016-01-04")
    j = cs.slopes("5s30s", "native", ["us", "de"], dt.date(2003, 1, 2), dt.date(2003, 1, 10))
    assert all(v is None for v in j["countries"]["us"]["values"]) and all(v is not None for v in j["countries"]["de"]["values"])


@nd.needs("data/curves/us.csv", "data/curves/de.csv", "data/curves/uk.csv", "data/curves/jp.csv")
def test_comparison_basis():
    for code in ("us", "uk", "jp"):
        conv = cb.convert(code, cv.load_curve(code)[0].loc["2026-11-02":"2026-11-19"])
        a = conv.annual
        expected = (a.loc["2026-11-19", 10.0] - a.loc["2026-11-19", 2.0]) * 100
        assert level(code, "2026-11-19", basis="comparison") == pytest.approx(expected, abs=1e-9)
    de_n = cs.spread_series(cs.legs("de", "2s10s", "native"))
    de_c = cs.spread_series(cs.legs("de", "2s10s", "comparison"))
    assert (de_n - de_c).abs().max() < 1e-9                                       # Germany: already zero-coupon
    lab = cs.labels("2s10s", "comparison", 20, dt.date(2026, 11, 20))
    assert lab["countries"]["jp"]["note"] == "par-treated, approximate (decision 16)"
    assert lab["countries"]["us"]["note"] is None


# ---------------------------------------------------------------------------
# API and the card line
# ---------------------------------------------------------------------------

@nd.needs("data/curves/us.csv", "data/curves/de.csv", "data/curves/jp.csv")
def test_slopes_api_shapes():
    j = client.get("/api/curves/slopes?spread=2s10s&basis=native&countries=us,de&from=2019-11-18&to=2019-11-20").json()
    assert j["spread"] == "2s10s" and j["basis"] == "native" and j["unit"] == "bp" and j["label"] == "10-year minus 2-year, bp"
    assert set(j["countries"]) == {"us", "de"} and j["dates"][-1] == "2019-11-20"
    us = j["countries"]["us"]
    assert set(us) >= {"values", "short", "long", "first_valid", "basis", "note"} and us["first_valid"] == "1990-01-02"
    assert us["values"][-1] == 17.0 and us["short"][-1] == 1.56 and us["long"][-1] == 1.73     # final values, 111(2)
    j = client.get("/api/curves/slopes?spread=5s30s&basis=comparison&countries=jp&from=2026-11-16&to=2026-11-19").json()
    assert j["notes"] == ["JP: par-treated, approximate (decision 16)"]
    assert client.get("/api/curves/slopes?spread=3s7s").status_code == 400
    assert client.get("/api/curves/slopes?basis=forward").status_code == 400
    assert client.get("/api/curves/slopes?countries=it").status_code == 404      # no Italian curve (decision 101(9))


@nd.needs("data/curves/us.csv", "data/curves/de.csv", "data/curves/uk.csv", "data/curves/jp.csv")
def test_labels_api_shapes_and_override():
    j = client.get("/api/curves/slopes/labels?spread=2s10s&basis=native&w=20&date=2026-11-21").json()   # a Saturday
    us = j["countries"]["us"]
    assert (us["date"], us["moved"], j["d_bp"]) == ("2026-11-20", True, 5.0)
    assert set(us) >= {"level_bp", "delta_short_bp", "delta_long_bp", "delta_slope_bp", "d_bp", "label", "state",
                       "since", "rule"}
    assert j["dead_bands"] == {"5": 2.5, "20": 5.0, "60": 8.5, "120": 12.0}
    big = client.get("/api/curves/slopes/labels?spread=2s10s&w=20&date=2026-11-20&countries=us&d=500").json()
    assert big["countries"]["us"]["label"] == "no material change" and big["d_bp"] == 500
    assert client.get("/api/curves/slopes/labels?w=7").status_code == 400


def test_card_line_on_all_four_cards():
    js = client.get("/static/js/curves.js").text
    assert "/api/curves/slopes/labels?spread=2s10s&basis=native&w=20&date=" in js
    assert "${slopeLine(slopeLab, c.country, curve.date)" in js and 'class="cv-slope"' in js   # 107(3): or an empty row
    lab = cs.labels("2s10s", "native", 20, dt.date(2026, 11, 20))
    assert all(lab["countries"][c]["level_bp"] is not None for c in cs.stored_countries())   # France where stored
