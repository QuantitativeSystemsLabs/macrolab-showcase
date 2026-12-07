"""Roadmap item 16b, Part C (brief of 25 Nov 2026): the euro-area card, the all-minus-AAA spread, the comparison row and
Bubills against the ECB AAA curve. The API checks run where the refresh workflow has stored the curves."""

import math
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from macrolab import auctions_de as ad
from macrolab import curves as cv
from macrolab import curves_ea as ea
from macrolab.app import app

ROOT = Path(__file__).resolve().parents[1]
STORED = cv.curve_path("ea").exists() and cv.curve_path("ea_aaa").exists()
stored = pytest.mark.skipif(not STORED, reason="euro-area curves not stored here yet (the refresh workflow writes them)")
client = TestClient(app)


def flat_aaa(z=2.5, day="2026-11-24"):
    return pd.DataFrame({t: [z] for t in ea.TENORS}, index=pd.DatetimeIndex([pd.Timestamp(day)], name="date"))


def bubill(maturity, value="2026-11-27", avg="2.10", price=None):
    d = (pd.Timestamp(maturity) - pd.Timestamp(value)).days
    p = price if price is not None else 100 / (1 + float(avg) / 100 * d / 360)
    return {"kind": "bubill", "status": "result", "quotation": "Yield", "auction_date": "2026-11-25", "value_date": value,
            "maturity_date": maturity, "average_price": f"{p:.5f}", "average_yield": avg, "coupon_rate": "",
            "result_published_local": "2026-11-25 11:32 CET"}


def test_bubill_priced_off_the_aaa_curve_then_act_360():
    row = bubill("2027-05-26")                                    # 180 days
    c = ad.compare(row, None, flat_aaa(2.5))
    d, t = 180, 180 / 365.25
    p = 100 * math.exp(-0.025 * t)
    assert c["curve"] == "ECB AAA curve (euro area)" and c["curve_date"] == "2026-11-24" and c["moved"] is True
    assert c["model_price"] == pytest.approx(p, rel=1e-12)
    assert c["value"] == pytest.approx((100 / p - 1) * 360 / d * 100, rel=1e-12)
    assert c["year_fraction"] == "t = 180 days / 365.25 = 0.4928 years"
    assert c["label"] == ("ECB AAA curve of 2026-11-24 (end-of-day prices) vs auction (bid deadline not stored (tender "
                          "announcement not read); result published 11:32 CET)")                   # decision 106(1)
    assert c["zero_rate"] == 2.5


def test_bubill_shorter_than_three_months_has_no_comparison():
    c = ad.compare(bubill("2027-01-27"), None, flat_aaa())         # 61 days
    assert c["value"] is None and c["reason"].startswith("0.167 years is shorter than the ECB AAA curve's first maturity (3 months)")
    assert ad.compare(bubill("2027-05-26"), None, None)["reason"] == "ECB AAA curve not stored"


def test_bonds_keep_the_bundesbank_curve():
    row = {"kind": "bund", "status": "result", "quotation": "Price", "coupon_rate": "3", "value_date": "2026-11-27",
           "maturity_date": "2036-08-15", "interest_accrue": "2026-07-10", "first_coupon_date": "2027-08-15",
           "average_price": "98.19", "average_yield": "3.22", "stop_price": "98.18", "auction_date": "2026-11-25"}
    de = pd.DataFrame({f"{m}Y": [3.0] for m in range(1, 31)}, index=pd.DatetimeIndex([pd.Timestamp("2026-11-24")]))
    c = ad.compare(row, de, flat_aaa())
    assert c["curve"] == "Bundesbank zero curve (Svensson)" and c["value"] == pytest.approx(3.0, abs=1e-9)


@stored
def test_curve_api_carries_the_aaa_overlay_and_the_notes():
    j = client.get("/api/curves/ea").json()
    assert j["aaa"]["date"] == j["date"] and len(j["aaa"]["points"]) == 12
    assert j["compounding"] == "continuous" and j["date_note"] == ea.DATE_NOTE
    assert j["composition_note"] == ea.COMPOSITION_NOTE and j["timing_note"] == ea.TIMING_NOTE
    assert j["series"]["10Y"] == "YC.B.U2.EUR.4F.G_N_C.SV_C_YM.SR_10Y"
    assert j["curve_type"].startswith("zero-coupon spot rates, Svensson, continuous compounding")


@stored
def test_all_minus_aaa_spread_converts_first_then_differences():
    j = client.get("/api/curves/spreads?pair=ea-aaa&tenor=10").json()
    all_, aaa = cv.load_curve("ea")[0], cv.load_curve("ea_aaa")[0]
    d = j["latest"]["date"]
    want = ea.spread_bp(all_.loc[d, "10Y"], aaa.loc[d, "10Y"])
    assert j["latest"]["value"] == pytest.approx(want, rel=1e-12)
    assert j["method"] == "both curves converted to annual compounding, then differenced"
    assert j["note"].startswith("A measure of the euro area's sovereign risk premium")
    for t in (2, 5, 30):
        assert client.get(f"/api/curves/spreads?pair=ea-aaa&tenor={t}").status_code == 200


@stored
def test_comparison_row_and_policy():
    j = client.get("/api/curves/compare").json()
    row = next(c for c in j["countries"] if c["country"] == "ea")
    assert row["methodology"]["status"] == "stated" and "exp(z / 100) - 1" in row["methodology"]["conversion"]
    assert "ea_aaa" not in [c["country"] for c in j["countries"]]
    p = client.get("/api/curves/policy-on/ea?date=2026-11-20").json()
    assert p["bank"] == "ecb" and p["overlay_label"] == "ECB deposit facility rate (euro area)"


def test_page_code_wires_the_card_spread_and_comparison():
    js = (ROOT / "static/js/curves.js").read_text(encoding="utf-8")
    assert 'kind: "aaa"' in js and "eaSourceHtml(curve)" in js and "Euro-area panel in the Macro comparison" in js
    cmp = (ROOT / "static/js/curves_compare.js").read_text(encoding="utf-8")
    assert "export const EA_TENORS = [2, 5, 10, 30];" in cmp and "eaTenor: 10" in cmp
    assert "Both curves converted to annual compounding, then differenced." in cmp
    assert 'const COUNTRY_ORDER = ["us", "de", "uk", "jp", "fr", "ea"];' in cmp
