"""Decision 87: short policy-row labels (87(1); Node-tested, page wiring here) and L2-8 step 5, the pinned-dates spread
table (87(2)): GET /api/curves/slopes/between against values computed by hand from the stored CSVs."""

import datetime as dt
import math

import pytest
from fastapi.testclient import TestClient

from macrolab import curves_slopes as cs
from macrolab.app import app
from macrolab.series import PROJECT_ROOT
import needs as nd                                  # decision 214(1): skip without what a test reads

client = TestClient(app)


def get(country, pair, basis, pairs):
    r = client.get(f"/api/curves/slopes/between?country={country}&pair={pair}&basis={basis}&pairs={pairs}")
    assert r.status_code == 200, r.text
    return r.json()


@nd.needs("data/curves/us.csv")
def test_us_native_2s10s_by_hand():
    # data/curves/us.csv: 2025-11-20 2Y 3.55 10Y 4.10; 2026-08-20 2Y 4.19 10Y 4.69
    r = get("us", "2s10s", "native", "2025-11-20:2026-08-20")["rows"][0]
    assert (r["short_from"], r["long_from"], r["short_to"], r["long_to"]) == (3.55, 4.10, 4.19, 4.69)
    assert (r["slope_from_bp"], r["slope_to_bp"]) == (55.0, 50.0)
    assert (r["delta_short_bp"], r["delta_long_bp"], r["delta_slope_bp"]) == (64.0, 59.0, -5.0)
    assert (r["w"], r["d_bp"], r["label"]) == (195, 15.5, "no material change")
    assert r["label"] == cs.classify(64.0, 59.0, 15.5)
    assert "within ±15.5 bp" in r["rule"]


@nd.needs("data/curves/us.csv")
def test_us_native_5s30s_by_hand():
    # Final dates (decision 124(2)(b): outside the curves' 40-business-day revision window):
    # 2022-08-19 5Y 3.11 30Y 3.22; 2022-11-18 5Y 3.99 30Y 3.92: Δ5Y +88, Δ30Y +70, Δslope −18; W 65, d 9.0
    r = get("us", "5s30s", "native", "2022-08-19:2022-11-18")["rows"][0]
    assert (r["delta_short_bp"], r["delta_long_bp"], r["delta_slope_bp"]) == (88.0, 70.0, -18.0)
    assert (r["w"], r["d_bp"], r["label"]) == (65, 9.0, "bear flattener")


@nd.needs("data/curves/uk.csv")
def test_uk_comparison_2s10s_by_hand():
    # data/curves/uk.csv (continuously compounded spot), final dates (decision 124(2)(b): outside the Bank of England's
    # 65-business-day archive window): 2023-05-19 2Y 4.125978269 10Y 3.968042918; 2023-08-18 2Y 5.127419507
    # 10Y 4.608418062. Comparison basis: annual = e^(r/100) − 1.
    a = lambda x: (math.exp(x / 100) - 1) * 100
    s0, l0, s1, l1 = a(4.125978269), a(3.968042918), a(5.127419507), a(4.608418062)
    j = get("uk", "2s10s", "comparison", "2023-05-19:2023-08-18")
    r = j["rows"][0]
    assert r["short_from"] == pytest.approx(s0, abs=1e-4) and r["long_to"] == pytest.approx(l1, abs=1e-4)
    assert r["delta_short_bp"] == pytest.approx((s1 - s0) * 100, abs=0.01)                  # +104.89
    assert r["delta_long_bp"] == pytest.approx((l1 - l0) * 100, abs=0.01)                   # +66.84
    assert r["delta_slope_bp"] == pytest.approx(((l1 - s1) - (l0 - s0)) * 100, abs=0.01)     # −38.04
    assert r["label"] == cs.classify(r["delta_short_bp"], r["delta_long_bp"], r["d_bp"]) == "bear flattener"
    assert "comparison" in j["basis_label"]


@nd.needs("data/curves/de.csv")
def test_de_native_5s30s_and_flat_leg():
    # data/curves/de.csv, final dates (decision 124(2)(b)): 2017-07-25 5Y −0.24 30Y 1.38; 2018-01-31 5Y 0.03 30Y 1.38
    # (a flat long leg counts with the side that moved: bear flattener, decision 67(2))
    r = get("de", "5s30s", "native", "2017-07-25:2018-01-31")["rows"][0]
    assert (r["delta_short_bp"], r["delta_long_bp"], r["w"], r["d_bp"]) == (27.0, 0.0, 136, 13.0)
    assert r["label"] == "bear flattener"


@pytest.mark.parametrize("t0, t1, w, d", [("2026-11-13", "2026-11-20", 5, 2.5), ("2026-10-20", "2026-11-20", 23, 5.5),
                                          ("2025-11-20", "2026-11-20", 261, 18.0)])
def test_w_and_d_for_a_week_a_month_a_year(t0, t1, w, d):
    assert cs.weekdays_between(dt.date.fromisoformat(t0), dt.date.fromisoformat(t1)) == w
    assert cs.dead_band(w) == d


@nd.needs("data/curves/us.csv", "data/curves/uk.csv")
def test_missing_tenor_and_nearest_earlier_date():
    # The UK grid ran to 25 years until 2016: no 30-year on 2010-05-20, so nulls and no label
    r = get("uk", "5s30s", "native", "2010-05-20:2026-11-20")["rows"][0]
    assert r["long_from"] is None and r["delta_long_bp"] is None and r["delta_slope_bp"] is None
    assert r["label"] is None and "missing" in r["reason"]
    # 2026-11-22 is a Sunday: the US curve of Friday 2026-11-20 is used and reported
    r2 = get("us", "2s10s", "native", "2026-08-20:2026-11-22")["rows"][0]
    assert r2["to"] == "2026-11-20" and r2["to_moved"] is True and r2["requested_to"] == "2026-11-22"


@nd.needs("data/curves/us.csv", "data/curves/de.csv", "data/curves/uk.csv", "data/curves/jp.csv")
def test_3m10y_only_where_a_3_month_tenor_is_published():
    got = {c: get(c, "3m10y", "native", "")["pair_available"] for c in cs.stored_countries()}
    assert got == {"us": True, "uk": False, "de": False, "jp": False,
                   **({"fr": False} if "fr" in cs.stored_countries() else {})}   # France's grid starts at 1 year
    assert get("us", "3m10y", "comparison", "")["pair_available"] is False


def test_bad_requests():
    assert client.get("/api/curves/slopes/between?country=it&pair=2s10s").status_code == 404    # no Italian curve
    assert client.get("/api/curves/slopes/between?country=us&pair=1s2s").status_code == 400
    assert client.get("/api/curves/slopes/between?country=us&pairs=2026-01-01").status_code == 400


def test_page_wiring():
    js = (PROJECT_ROOT / "static" / "js")
    spread = (js / "curves_spread.js").read_text(encoding="utf-8")
    assert "spreadPairs([day, ...pinDates])" in spread and "fmtSigned(r.delta_slope_bp, 1)" in spread
    assert 'title="${escapeHtml(tip)}"' in spread and "rowCache.has(rowKey(country, pair, basis, a, b))" in spread
    curves = (js / "curves.js").read_text(encoding="utf-8")
    assert 'data-spread="${c.country}"' in curves and "currentSlopeBasis()" in curves
    charts = (js / "charts.js").read_text(encoding="utf-8")
    assert "policyTooltip(q)" in charts and "bank: q.bank" in charts      # decision 88(5): one row per policy entry
