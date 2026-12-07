"""Decision 105 (Anvith, 2026-11-25, "agreed to all"): the recomputed average yield where the published one is coarse
(105(1)) and the ECB curve date labels (105(2))."""

from pathlib import Path

import pandas as pd
import pytest

from macrolab import auctions_de as ad
from macrolab import curves as cv
from macrolab import curves_ea as ea

ROOT = Path(__file__).resolve().parents[1]

X20260114 = {"kind": "bund", "status": "result", "quotation": "Price", "coupon_rate": "3", "value_date": "2026-11-27",
             "maturity_date": "2036-08-15", "interest_accrue": "2026-07-10", "first_coupon_date": "2027-08-15",
             "average_price": "98.19", "average_yield": "3.22", "stop_price": "98.18", "auction_date": "2026-11-25",
             "close_time_local": "11:30 CET", "result_published_local": "2026-11-25 11:30 CET"}


def test_x20260114_average_recomputed_minus_stop():
    s = ad.stop_yield_computed(X20260114)
    assert s["average_basis"] == "recomputed"
    assert s["average_yield_used"] == pytest.approx(3.2179253, abs=1e-6)
    assert s["stop_yield_computed"] == pytest.approx(3.2191529, abs=1e-6)
    assert s["average_minus_stop_bp"] == pytest.approx(-0.1228, abs=0.001)


@pytest.mark.skipif(not cv.curve_path("de").exists(), reason="Bundesbank curve not stored")
def test_x20260114_curve_comparison_uses_the_recomputed_average():
    de = cv.load_curve("de")[0]
    de = de[de.index <= pd.Timestamp("2026-11-24")]                 # the curve the 25 Nov report used
    c = ad.compare(X20260114, de)
    assert c["curve_date"] == "2026-11-24" and c["auction_field"] == "average_yield (recomputed)"
    assert c["average_basis"] == "recomputed" and c["auction_value"] == pytest.approx(3.2179253, abs=1e-6)
    assert (c["auction_value"] - c["value"]) * 100 == pytest.approx((3.2179253387939 - c["value"]) * 100, abs=1e-6)
    assert c["average_minus_stop_bp"] == pytest.approx(-0.1228, abs=0.001)


@pytest.mark.parametrize("coupon,maturity,avg_price,step", [
    ("3", "2036-08-15", 98.19, 0.01), ("2.5", "2031-10-10", 99.873, 0.005), ("2.1", "2028-12-14", 100.212, 0.004),
    ("3.25", "2056-08-15", 95.40, 0.07), ("0", "2030-04-05", 92.115, 0.02)])
def test_sign_invariant_stop_below_average_price(coupon, maturity, avg_price, step):
    row = {**X20260114, "coupon_rate": coupon, "maturity_date": maturity, "interest_accrue": "2026-11-27",
           "first_coupon_date": "2027" + maturity[4:],
           "average_price": f"{avg_price}", "stop_price": f"{avg_price - step:.3f}"}
    row["average_yield"] = f"{ad.bond_yield(avg_price, row):.2f}"      # published to 2 decimals
    assert ad.convention_check(row)["ok"]
    s = ad.stop_yield_computed(row)
    assert s["average_basis"] == "recomputed" and s["average_minus_stop_bp"] < 0


def test_bubill_keeps_the_published_average():
    row = {"kind": "bubill", "status": "result", "quotation": "Yield", "auction_date": "2026-11-23",
           "value_date": "2026-11-25", "maturity_date": "2027-03-17", "average_price": "99.14467",
           "average_yield": "2.773", "coupon_rate": "", "close_time_local": "", "result_published_local": "2026-11-23 11:32 CET"}
    aaa = pd.DataFrame({t: [2.7] for t in ea.TENORS}, index=pd.DatetimeIndex([pd.Timestamp("2026-11-23")]))
    c = ad.compare(row, None, aaa)
    assert c["average_basis"] == "published" and c["auction_value"] == 2.773
    assert ad.average_yield_for_comparison(row) == (2.773, "published")
    assert c["label"] == ("ECB AAA curve of 2026-11-23 (end-of-day prices) vs auction (bid deadline not stored (tender "
                          "announcement not read); result published 11:32 CET)")                   # decision 106(1)
    with_deadline = ad.compare({**row, "close_time_local": "11:30 CET"}, None, aaa)["label"]
    assert "(bid deadline 11:30 CET; result published 11:32 CET)" in with_deadline


def test_a_two_decimal_row_whose_check_fails_shows_no_stop_and_no_comparison():
    bad = {**X20260114, "average_yield": "3.30"}
    c = ad.compare(bad, pd.DataFrame({f"{m}Y": [3.0] for m in range(1, 31)}, index=pd.DatetimeIndex([pd.Timestamp("2026-11-24")])))
    assert c["value"] is None and "stop_yield_computed" not in c and "did not reproduce" in c["reason"]
    assert ad.average_yield_for_comparison(bad) == (3.30, "published")


def test_ecb_date_labels_say_end_of_day_prices_of_that_date():
    assert ea.DATE_NOTE == "end-of-day prices of that date; released 12:00 CET the next TARGET day"
    assert ea.meta("all", "t")["date_note"] == ea.DATE_NOTE
    assert ad.AAA_LABEL_TEMPLATE.startswith("ECB AAA curve of {day} (end-of-day prices) vs auction (")
    cmp = (ROOT / "static/js/curves_compare.js").read_text(encoding="utf-8")
    assert "ECB spot rates (Svensson; end-of-day prices)." in cmp
    from macrolab.app import CLOSING_NOTE
    # no label of a data date says "previous business day" (the release-day notes, e.g. TIMING_NOTE, may)
    for label in (ea.DATE_NOTE, ad.AAA_LABEL_TEMPLATE, CLOSING_NOTE, cmp[cmp.index("ECB spot rates (Svensson"):][:60]):
        assert "previous business day" not in label
    assert "previous business day's prices" in ea.TIMING_NOTE


@pytest.mark.skipif(not cv.curve_path("ea").exists(), reason="euro-area curves not stored")
def test_card_subtitle_text():
    from fastapi.testclient import TestClient
    from macrolab.app import app
    j = TestClient(app).get("/api/curves/ea").json()
    assert f"{j['curve_type']} · {j['date']} ({j['date_note']})" == (
        "zero-coupon spot rates, Svensson, continuous compounding · all euro area central government bonds · "
        f"{j['date']} (end-of-day prices of that date; released 12:00 CET the next TARGET day)")
