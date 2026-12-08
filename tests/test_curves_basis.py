"""Lab 2, milestone L2-2 (branch lab2-l2-2): the comparison basis (zero-coupon, annual compounding), the US and
Japan bootstrap, the UK and Germany conventions, spreads, the ECB monthly series and the new API routes.
Bundesbank figures are quoted from its Annex PDF of 20 Nov 2026 (decision D-2)."""

import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from macrolab import curves as cv
from macrolab import curves_basis as cb
from macrolab.app import app
import needs as nd                                  # decision 214(1): skip without what a test reads

FIX = Path(__file__).parent / "fixtures" / "curves"
US_LIKE = ["1M", "2M", "3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "20Y", "30Y"]


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


def par_frame(values: dict, dates=("2026-11-19",)) -> pd.DataFrame:
    df = pd.DataFrame([values] * len(dates), index=pd.DatetimeIndex(dates, name="date"))
    return df[sorted(df.columns, key=cv.tenor_years)]


def humped(labels):
    """A curve with an inversion and a hump, to exercise the interpolation."""
    shape = {"1M": 4.20, "2M": 4.29, "3M": 4.34, "6M": 4.42, "1Y": 4.62, "2Y": 4.76, "3Y": 4.71, "5Y": 4.86,
             "7Y": 5.10, "10Y": 5.04, "20Y": 5.43, "30Y": 5.40}
    return {k: shape[k] for k in labels}


# ---------------------------------------------------------------------------
# Hand cases
# ---------------------------------------------------------------------------

def test_hand_conversions():
    # (1 + 0.05/2)^2 - 1 = 0.050625; e^0.05 - 1 = 0.0512710963760241
    assert cb.semiannual_to_annual(5.0) == pytest.approx(5.0625, abs=1e-12)
    assert cb.continuous_to_annual(5.0) == pytest.approx(5.12710963760241, abs=1e-12)
    assert cb.semiannual_to_annual(0.0) == 0.0 and cb.continuous_to_annual(0.0) == 0.0


def test_half_grid():
    assert list(cb.half_grid(0.5, 3)) == [0.5, 1.0, 1.5, 2.0, 2.5, 3.0]
    assert cb.half_grid(1, 40)[0] == 1.0 and cb.half_grid(1, 40)[-1] == 40.0


# ---------------------------------------------------------------------------
# Bootstrap
# ---------------------------------------------------------------------------

def test_flat_par_curve_gives_flat_zeros():
    for y in (0.5, 4.0, 7.25):
        b = cb.bootstrap(par_frame({k: y for k in US_LIKE}))
        sa = b.zero_semiannual.iloc[0].to_numpy()
        assert np.allclose(sa, y, atol=1e-12, rtol=0)
        assert np.allclose(b.zero_annual.iloc[0].to_numpy(), cb.semiannual_to_annual(y), atol=1e-12, rtol=0)


@pytest.mark.parametrize("method", ["pchip", "linear"])
def test_bootstrap_round_trip_reproduces_par_at_published_tenors(method):
    values = humped(US_LIKE)
    xs = np.array([cv.tenor_years(k) for k in values])
    ys = np.array(list(values.values()))[:, None]
    grid = cb.half_grid(0.5, 30)
    dfs = cb.discount_factors(cb.interpolate_par(xs, ys, grid, method))
    rebuilt = cb.par_from_discount(dfs)[:, 0]
    for label, v in values.items():
        t = cv.tenor_years(label)
        if t >= 0.5:
            assert abs(rebuilt[np.searchsorted(grid, t)] - v) < 1e-10, label


@nd.needs("data/curves/us.csv")
def test_round_trip_through_bootstrap_output_on_the_stored_us_curve():
    df, _ = cv.load_curve("us")
    last = df.iloc[[-1]]
    b = cb.bootstrap(last)
    sa = b.zero_semiannual.iloc[0]
    grid = sa.index.to_numpy(dtype=float)
    assert grid[0] == 0.5 and np.allclose(np.diff(grid), 0.5)
    dfs = (1 + sa.to_numpy() / 200) ** (-2 * grid)
    rebuilt = cb.par_from_discount(dfs[:, None])[:, 0]
    for label in last.columns:
        t, v = cv.tenor_years(label), last.iloc[0][label]
        if t >= 0.5 and v == v:
            assert abs(rebuilt[np.searchsorted(grid, t)] - v) < 1e-10, label


def test_half_year_point_is_the_single_payment_zero():
    values = humped(US_LIKE)
    b = cb.bootstrap(par_frame(values))
    assert b.zero_semiannual.iloc[0][0.5] == pytest.approx(values["6M"], abs=1e-12)


def test_pchip_never_overshoots_between_published_tenors():
    values = humped(US_LIKE)
    xs = np.array([cv.tenor_years(k) for k in values])
    ys = np.array(list(values.values()))
    fine = np.linspace(xs[0], xs[-1], 3001)
    interp = cb.interpolate_par(xs, ys[:, None], fine, "pchip")[:, 0]
    for i in range(len(xs) - 1):
        inside = (fine >= xs[i]) & (fine <= xs[i + 1])
        lo, hi = min(ys[i], ys[i + 1]), max(ys[i], ys[i + 1])
        assert interp[inside].min() >= lo - 1e-12 and interp[inside].max() <= hi + 1e-12, (xs[i], xs[i + 1])


@nd.needs("data/curves/us.csv")
def test_pchip_linear_gap_is_reported():
    df, _ = cv.load_curve("us")
    gaps = cb.pchip_linear_gaps(cb.convert("us", df))
    assert set(gaps["tenors"]) == {"2", "5", "10", "30"}
    for g in gaps["tenors"].values():
        assert g["max_abs_last_year_bp"] >= abs(g["latest_bp"]) - 1e-12


def test_dates_with_fewer_than_six_tenors_are_skipped_and_counted():
    rich = humped(US_LIKE)
    thin = {k: (v if k in ("1Y", "2Y", "5Y", "10Y", "30Y") else math.nan) for k, v in rich.items()}
    df = pd.concat([par_frame(rich, ["2026-11-18"]), par_frame(thin, ["2026-11-19"])])
    b = cb.bootstrap(df)
    assert b.skipped_dates == 1 and list(b.zero_annual.index.strftime("%Y-%m-%d")) == ["2026-11-18"]


def test_grid_stops_at_the_longest_published_tenor():
    no30 = {k: v for k, v in humped(US_LIKE).items() if k != "30Y"}
    b = cb.bootstrap(par_frame(no30))
    assert b.zero_annual.columns.max() == 20.0


@nd.needs("data/curves/jp.csv")
def test_japan_starts_at_one_year_and_holds_the_one_year_par_flat_to_half_a_year():
    df, _ = cv.load_curve("jp")
    conv = cb.convert("jp", df.iloc[[-1]])
    assert conv.annual.columns.min() == 1.0 and conv.annual.columns.max() == 40.0
    one = df.iloc[-1]["1Y"]
    # Flat 1-year par at 0.5 and 1.0 makes D(0.5) and D(1) those of a flat curve: the 1-year zero equals the par.
    assert conv.native_semiannual_zero.iloc[0][1.0] == pytest.approx(one, abs=1e-12)
    assert conv.methodology["label"] == "approximate: yields to maturity treated as par"
    assert conv.methodology["status"] == "approximate"


@nd.needs("data/curves/us.csv")
def test_us_ten_year_on_the_stored_curve():
    df, _ = cv.load_curve("us")
    conv = cb.convert("us", df)
    day = pd.Timestamp("2019-11-20")                                     # decision 111(2): a final observation (2019), not a recent one a publisher can revise
    assert conv.native.loc[day, 10.0] == 1.73
    z = conv.native_semiannual_zero.loc[day, 10.0]
    assert z == pytest.approx(1.7377, abs=5e-4)
    assert conv.annual.loc[day, 10.0] == pytest.approx(cb.semiannual_to_annual(z), abs=1e-12)


# ---------------------------------------------------------------------------
# UK and Germany
# ---------------------------------------------------------------------------

@nd.needs("data/curves/uk.csv")
def test_uk_is_converted_from_continuous_compounding():
    df, _ = cv.load_curve("uk")
    conv = cb.convert("uk", df)
    day = pd.Timestamp("2019-11-20")                                     # decision 111(2): a final observation (2019), not a recent one a publisher can revise
    assert conv.native.loc[day, 10.0] == pytest.approx(0.7153861825)
    assert conv.annual.loc[day, 10.0] == pytest.approx(math.expm1(0.007153861825) * 100, abs=1e-12)
    assert conv.annual.loc[day, 10.0] == pytest.approx(0.71795, abs=5e-5)


@nd.needs("data/curves/de.csv")
def test_germany_is_used_as_published_with_the_inferred_label():
    df, _ = cv.load_curve("de")
    conv = cb.convert("de", df)
    assert conv.annual.equals(conv.native)
    assert conv.methodology["status"] == "inferred"
    assert conv.methodology["label"] == "annual compounding inferred from the Bundesbank's par memo row; not stated"


@nd.needs("data/curves/de.csv")
def test_bundesbank_svensson_parameters_give_the_published_zeros():
    p = cb.BBK_PARAMS_2026_11_20
    assert cb.svensson_zero(10, *p) == pytest.approx(3.39, abs=0.005)
    assert cb.svensson_zero(30, *p) == pytest.approx(3.79, abs=0.005)
    # The stored series on a final date (decision 111(2)); the 20 Nov 2026 agreement of parameters and published zeros
    # is checked above on the constants, not on a stored value the Bundesbank can revise.
    df, _ = cv.load_curve("de")
    assert df.loc["2019-11-20", "10Y"] == -0.38 and df.loc["2019-11-20", "30Y"] == 0.15


def test_bundesbank_memo_row_needs_annual_compounding():
    p = cb.BBK_PARAMS_2026_11_20
    zeros = {t: float(cb.svensson_zero(t, *p)) for t in range(1, 31)}
    for t, published in cb.BBK_MEMO_PAR_2026_11_20.items():
        assert cb.annual_coupon_par(zeros, t, "annual") == pytest.approx(published, abs=0.005), t
    # Guard against a silent convention change: read as continuously compounded, the 10-year misses by > 0.03.
    assert abs(cb.annual_coupon_par(zeros, 10, "continuous") - cb.BBK_MEMO_PAR_2026_11_20[10]) > 0.03


# ---------------------------------------------------------------------------
# Spreads
# ---------------------------------------------------------------------------

def test_daily_spread_uses_the_date_intersection_without_carry_forward():
    idx = lambda *d: pd.DatetimeIndex(d)
    a = pd.DataFrame({10.0: [5.0, 5.1, 5.2, np.nan]}, index=idx("2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19"))
    b = pd.DataFrame({10.0: [3.0, 3.3, 3.4]}, index=idx("2026-11-16", "2026-11-18", "2026-11-20"))
    s = cb.daily_spread(a, b, 10.0)
    assert list(s["dates"].strftime("%Y-%m-%d")) == ["2026-11-16", "2026-11-18"]
    assert np.allclose(s["values"], [(5.0 - 3.0) * 100, (5.2 - 3.3) * 100])
    assert s["dropped_a_only"] == 1 and s["dropped_b_only"] == 1   # 17th (a only), 20th (b only); 19th is blank
    s = cb.daily_spread(a, b, 10.0, start=pd.Timestamp("2026-11-17").date())
    assert list(s["dates"].strftime("%Y-%m-%d")) == ["2026-11-18"]


def test_monthly_spread():
    ecb = pd.DataFrame({"FR": [4.44, 4.89, np.nan], "IT": [4.362, 4.68, 4.7], "DE": [3.473, 3.416, np.nan]},
                       index=["2026-09", "2026-10", "2026-11"])
    s = cb.monthly_spread(ecb, "FR")
    assert s["months"] == ["2026-09", "2026-10"] and np.allclose(s["values"], [96.7, 147.4])
    assert cb.monthly_spread(ecb, "IT")["dropped_a_only"] == 1


# ---------------------------------------------------------------------------
# ECB monthly series (decision D-1)
# ---------------------------------------------------------------------------

def test_ecb_parser_on_the_real_file_excerpt():
    text = (FIX / "ecb_irs_FR_excerpt.csv").read_text(encoding="utf-8")
    s = cv.parse_ecb_csv(text, cv.ECB_KEYS["FR"])
    # File lines: ...,1986-01,10.05 / ...,2026-10,4.89
    assert s["1986-01"] == 10.05 and s["2026-10"] == 4.89 and len(s) == 5
    with pytest.raises(cv.CurveError):
        cv.parse_ecb_csv(text, cv.ECB_KEYS["IT"])


def test_ecb_url_uses_the_exact_keys():
    assert cv.ecb_url(cv.ECB_KEYS["DE"]) == ("https://data-api.ecb.europa.eu/service/data/IRS/"
                                             "M.DE.L.L40.CI.0000.EUR.N.Z?format=csvdata&detail=dataonly")


@nd.needs("data/curves/ecb_irs.csv")
def test_stored_ecb_series():
    df, meta = cv.load_ecb()
    assert list(df.columns) == ["FR", "IT", "DE"]
    assert df.loc["2019-10", "FR"] == -0.16 and df.loc["2019-10", "IT"] == 1.004 and df.loc["2019-10", "DE"] == -0.47   # decision 111(2): a final observation (2019), not a recent one a publisher can revise
    assert meta["credit"] == "Source: ECB" and meta["series"] == cv.ECB_KEYS


# ---------------------------------------------------------------------------
# API and page
# ---------------------------------------------------------------------------

@nd.needs("data/curves/us.csv", "data/curves/de.csv", "data/curves/uk.csv", "data/curves/jp.csv")
def test_compare_api(client):
    r = client.get("/api/curves/compare")
    assert r.status_code == 200
    j = r.json()
    assert j["basis"] == "zero-coupon rates, annual compounding, percent"
    fr = ["fr"] if cv.curve_path("fr").exists() else []      # France: git-ignored and local (decision 101(9))
    ea = ["ea"] if cv.curve_path("ea").exists() else []      # euro area: once the refresh workflow has stored it (16b)
    assert [c["country"] for c in j["countries"]] == ["us", "de", "uk", "jp", *fr, *ea]
    for c in j["countries"]:
        m = c["methodology"]
        assert {"native", "status", "source_url", "quote", "conversion", "label"} <= set(m)
        assert c["points"] and all({"years", "value", "native"} <= set(p) for p in c["points"])
    statuses = {c["country"]: c["methodology"]["status"] for c in j["countries"]}
    assert statuses == {"us": "stated", "de": "inferred", "uk": "stated", "jp": "approximate", **({"fr": "approximate"} if fr else {}),
                        **({"ea": "stated"} if ea else {})}
    assert len(j["conversion_table"]) == 12 + (3 if fr else 0) + (3 if ea else 0)
    de10 = next(r for r in j["conversion_table"] if r["country"] == "de" and r["tenor"] == 10)
    assert de10["diff_bp"] == 0
    assert "pchip_linear_gaps_bp" in j["countries"][0] and "pchip_linear_gaps_bp" not in j["countries"][1]


@nd.needs("data/curves/us.csv", "data/curves/de.csv", "data/curves/uk.csv", "data/curves/jp.csv")
def test_compare_nearest_earlier_date(client):
    j = client.get("/api/curves/compare?date=2026-11-11").json()     # Veterans Day: no US Treasury curve
    us = j["countries"][0]
    assert us["date"] == "2026-11-10" and us["date_rule"].startswith("nearest earlier date")


@nd.needs("data/curves/us.csv", "data/curves/de.csv", "data/curves/uk.csv")
def test_spreads_api(client):
    j = client.get("/api/curves/spreads?pair=us-de&tenor=10").json()
    assert j["units"] == "basis points" and j["default_tenors"] == [2.0, 10.0, 30.0]
    assert len(j["dates"]) == len(j["values"]) and j["latest"]["date"] == j["dates"][-1]
    us = cb.convert("us", cv.load_curve("us")[0]).annual
    de = cv.load_curve("de")[0]
    d = pd.Timestamp(j["dates"][-1])
    assert j["values"][-1] == pytest.approx((us.loc[d, 10.0] - de.loc[d, "10Y"]) * 100, abs=1e-9)
    r = client.get("/api/curves/spreads?pair=us-de&tenor=10&from=2026-11-01&to=2026-11-10").json()
    assert r["dates"][0] >= "2026-11-01" and r["dates"][-1] <= "2026-11-10"
    assert client.get("/api/curves/spreads?pair=us-fr&tenor=10").status_code == 404
    assert client.get("/api/curves/spreads?pair=de-uk&tenor=0.5").status_code == 404
    assert client.get("/api/curves/spreads?pair=us-de&from=2026-13-01").status_code == 400


@nd.needs("data/curves/ecb_irs.csv")
def test_monthly_spreads_api(client):
    j = client.get("/api/curves/spreads/monthly?pair=fr-de").json()
    assert j["credit"] == "Source: ECB" and j["frequency"] == "monthly"
    assert j["latest"] == {"month": j["months"][-1], "value": j["values"][-1]}     # the latest month moves with refreshes
    assert j["values"][j["months"].index("2019-10")] == pytest.approx(31.0, abs=1e-9)   # a final month (111(2))
    it = client.get("/api/curves/spreads/monthly?pair=it-de").json()
    assert it["values"][it["months"].index("2019-10")] == pytest.approx(147.4, abs=1e-9)
    assert client.get("/api/curves/spreads/monthly?pair=es-de").status_code == 404


@nd.needs("data/curves/us.csv", "data/curves/de.csv", "data/curves/uk.csv", "data/curves/jp.csv")
def test_new_routes_do_not_shadow_the_country_routes(client):
    assert client.get("/api/curves/us").json()["country"] == "us"
    assert client.get("/api/curves/compare").json()["countries"]


def test_page_has_the_l22_sections(client):
    page = client.get("/curves").text
    for marker in ('id="cmp-body"', 'id="spr-grid"', 'id="mon-grid"', "Source: ECB", "closing time"):
        assert marker in page, marker
    js = client.get("/static/js/curves_compare.js")
    assert js.status_code == 200 and "/api/curves/compare" in js.text
    assert 'from "./curves_compare.js"' in client.get("/static/js/curves.js").text
