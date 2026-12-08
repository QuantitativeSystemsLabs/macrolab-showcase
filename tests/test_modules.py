"""Milestone 4: variance squares (module A) and distribution (module B), spec Section 8 and the
Milestone 4 rules in build spec Section 9. Hand-checked small examples first, then the API block."""

import math

import numpy as np
import pytest
from fastapi.testclient import TestClient

from macrolab import series as sr, stats
from macrolab import tearsheet as ts
from macrolab.app import app

REL = 1e-12


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


# ---------------------------------------------------------------------------
# stats additions, by hand
# ---------------------------------------------------------------------------

def test_median_by_hand():
    assert stats.median([0.03, -0.01, 0.02]) == 0.02
    assert stats.median([0.04, -0.02, 0.01, 0.03]) == pytest.approx((0.01 + 0.03) / 2)


def test_bin_index_half_open():
    # Bin k covers [k·w, (k + 1)·w): a return exactly on an edge belongs to the bin above it.
    assert stats.bin_index(0.0, 0.01) == 0
    assert stats.bin_index(-0.0001, 0.01) == -1
    assert stats.bin_index(0.0299, 0.01) == 2
    assert stats.bin_index(-0.03, 0.01) == -3


@pytest.mark.parametrize("value,width,expected", [
    (-0.07, 0.01, -7),    # −0.07 / 0.01 = −7.000000000000001 in binary floating point
    (-0.14, 0.01, -14),   # −14.000000000000002
    (-0.07, 0.005, -14),  # −14.000000000000002
    (0.15, 0.05, 3),      # 2.9999999999999996
    (0.0299, 0.01, 2),    # genuinely inside bin 2: unchanged
    (-0.0001, 0.01, -1),  # genuinely inside bin −1: unchanged
])
def test_bin_index_exact_edges_despite_float_rounding(value, width, expected):
    assert stats.bin_index(value, width) == expected


def test_histogram_with_whole_percent_returns():
    # Whole-percent monthly returns (as typed in a cell edit) each land in their own bin's lower edge.
    k0, counts = stats.histogram([-0.07, -0.06, 0.0, 0.03], 0.01)
    assert k0 == -7
    assert counts == [1, 1, 0, 0, 0, 0, 0, 1, 0, 0, 1]


def test_histogram_by_hand():
    r = [-0.012, -0.004, 0.0, 0.003, 0.004, 0.011]
    k0, counts = stats.histogram(r, 0.005)
    # bins: k=-3 [-1.5%,-1.0%): -1.2% | k=-1 [-0.5%,0): -0.4% | k=0 [0,0.5%): 0, 0.3%, 0.4% | k=2: 1.1%
    assert k0 == -3
    assert counts == [1, 0, 1, 3, 0, 1]
    assert sum(counts) == len(r)


def test_choose_bin_width_smallest_round_width_within_40_bins():
    daily = [-0.012, 0.0, 0.015]  # range 2.7%: 0.1% bins -> 28 bins
    assert stats.choose_bin_width(daily, "daily") == 0.001
    wide = [-0.03, 0.03]  # 6%: 0.1% -> 61 bins, 0.25% -> 25 bins
    assert stats.choose_bin_width(wide, "daily") == 0.0025
    monthly = [-0.083, 0.169]  # 25.2%: 0.5% -> 51 bins, 1% -> 26 bins
    assert stats.choose_bin_width(monthly, "monthly") == 0.01
    huge = [-0.9, 3.0]  # even 5% gives 79 bins: the largest width is used
    assert stats.choose_bin_width(huge, "monthly") == 0.05


def test_win_loss_counts_flat_separately():
    assert stats.win_loss([0.01, -0.02, 0.0, 0.0, 0.03]) == {"up": 2, "down": 1, "flat": 2}


def test_flat_period_square_is_not_zero_area():
    r = [0.02, 0.0, -0.01, 0.03]
    areas = stats.variance_square_areas(r, 12, list(range(4)))
    rbar = np.mean(r)
    assert areas[1] == pytest.approx(12 / 3 * rbar ** 2, rel=REL)
    assert areas[1] > 0


# ---------------------------------------------------------------------------
# The API's modules block
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("slug,view,window", [
    ("aqmix", "daily", "latest"), ("aqmix", "daily", "full"), ("aqmix", "monthly", "full"),
    ("synthetic-manager", "monthly", "full"), ("kmlm", "monthly", "full"),
])
def test_variance_squares_sum_to_annual_variance(client, slug, view, window):
    data = client.get(f"/api/returns/series/{slug}/tearsheet?view={view}&window={window}").json()
    v, r, P = data["modules"]["variance"], data["series"]["r"], data["periods_per_year"]
    annual = P * stats.volatility(r) ** 2
    assert v["annual_var"] == pytest.approx(annual, rel=REL)
    assert sum(g["area"] for g in v["groups"]) == pytest.approx(annual, rel=1e-10)
    assert sum(v["period_areas"]) == pytest.approx(annual, rel=1e-10)
    assert math.sqrt(v["annual_var"]) == pytest.approx(data["metrics"]["std_dev"]["value"], rel=1e-12)
    # Groups are contiguous and cover every period, in calendar order.
    assert v["groups"][0]["start"] == 0 and v["groups"][-1]["stop"] == len(r)
    for a, b in zip(v["groups"], v["groups"][1:]):
        assert a["stop"] == b["start"] and a["label"] < b["label"]
    for g in v["groups"]:
        assert set(data["series"]["groups"][g["start"]:g["stop"]]) == {g["label"]}
    assert v["group_unit"] == ("month" if view == "daily" else "year")
    try:
        expected_adj = stats.autocorr_adjusted_annual_variance(r, P, data["popup"]["q"])
    except ValueError:
        expected_adj = None
    assert v["adjusted_var"] == (pytest.approx(expected_adj, rel=REL) if expected_adj is not None else None)


def test_daily_groups_are_months_and_monthly_groups_are_years(client):
    daily = client.get("/api/returns/series/aqmix/tearsheet?view=daily").json()
    assert daily["series"]["groups"][0] == daily["series"]["dates"][0][:7]
    monthly = client.get("/api/returns/series/synthetic-manager/tearsheet").json()
    assert [g["label"] for g in monthly["modules"]["variance"]["groups"]] == ["2021", "2022", "2023", "2024", "2025", "2026"]


@pytest.mark.parametrize("slug,view", [("aqmix", "daily"), ("synthetic-manager", "monthly"), ("kmlm", "monthly")])
def test_distribution_block_matches_stats(client, slug, view):
    data = client.get(f"/api/returns/series/{slug}/tearsheet?view={view}").json()
    d, r = data["modules"]["distribution"], np.array(data["series"]["r"])
    var, cvar = stats.historical_var_cvar(r)
    assert d["var"] == pytest.approx(var, rel=REL) and d["cvar"] == pytest.approx(cvar, rel=REL)
    assert d["cvar_count"] == int(np.sum(r <= var))
    assert d["mean"] == pytest.approx(stats.arithmetic_mean(r), rel=REL)
    assert d["median"] == pytest.approx(stats.median(r), rel=REL)
    assert d["sd"] == pytest.approx(stats.volatility(r), rel=REL)
    assert d["width"] == stats.choose_bin_width(r, data["frequency_label"])
    assert sum(d["counts"]) == len(r)
    assert len(d["counts"]) <= stats.MAX_BINS
    assert d["up"] + d["down"] + d["flat"] == len(r)
    assert d["small_sample"] is (len(r) < 36)


def test_manager_distribution_values(client):
    d = client.get("/api/returns/series/synthetic-manager/tearsheet").json()["modules"]["distribution"]
    r = np.array([row["r"] for row in sr.load("synthetic-manager")["returns"]])   # decision 199(3)
    assert d["width"] in (0.005, 0.01, 0.02, 0.05)
    assert (d["up"], d["down"], d["flat"]) == (int((r > 0).sum()), int((r < 0).sum()), int((r == 0).sum()))
    assert d["var"] == pytest.approx(float(np.percentile(r, 5)), abs=1e-12)  # 5th percentile, linear interpolation


def test_partial_months_excluded_from_modules(client):
    data = client.get("/api/returns/series/aqmix/tearsheet?view=monthly").json()
    v = data["modules"]["variance"]
    assert sum(g["stop"] - g["start"] for g in v["groups"]) == data["n"]
    assert v["groups"][0]["label"] == "2010" and v["groups"][-1]["label"] == "2026"
    assert sum(data["modules"]["distribution"]["counts"]) == data["n"]


# ---------------------------------------------------------------------------
# Square groupings (Milestone 4 rules 11-16)
# ---------------------------------------------------------------------------

def test_grouping_labels_by_hand():
    import pandas as pd
    dates = pd.DatetimeIndex(["2026-03-02", "2026-03-06", "2026-03-09", "2026-04-01"])  # Mon, Fri, Mon, Wed
    daily = ts.grouping_labels(dates, "daily")
    assert daily["day"] == ["2026-03-02", "2026-03-06", "2026-03-09", "2026-04-01"]
    assert daily["week"] == ["2026-03-02", "2026-03-02", "2026-03-09", "2026-03-30"]  # labelled by Monday
    assert daily["month"] == ["2026-03", "2026-03", "2026-03", "2026-04"]
    monthly = ts.grouping_labels(pd.DatetimeIndex(["2025-12-31", "2026-01-31", "2026-04-30"]), "monthly")
    assert monthly == {"month": ["2025-12", "2026-01", "2026-04"], "quarter": ["2025-Q4", "2026-Q1", "2026-Q2"],
                       "year": ["2025", "2026", "2026"]}


@pytest.mark.parametrize("slug,view,expected", [
    ("aqmix", "daily", ["day", "week", "month"]),
    ("synthetic-manager", "monthly", ["month", "quarter", "year"]),
])
def test_every_grouping_sums_to_annual_variance(client, slug, view, expected):
    data = client.get(f"/api/returns/series/{slug}/tearsheet?view={view}").json()
    v = data["modules"]["variance"]
    assert v["grouping_order"] == expected
    assert v["default_grouping"] == ("month" if view == "daily" else "year")
    assert v["groups"] == v["groupings"][v["default_grouping"]]
    assert set(data["series"]["group_labels"]) == set(expected)
    for name, rows in v["groupings"].items():
        assert sum(g["area"] for g in rows) == pytest.approx(v["annual_var"], rel=1e-10), name
        assert rows[0]["start"] == 0 and rows[-1]["stop"] == data["n"], name
        for a, b in zip(rows, rows[1:]):
            assert a["stop"] == b["start"], name
    day_or_month = v["groupings"][expected[0]]
    assert len(day_or_month) == data["n"]  # the finest grouping holds one period per square
    assert [g["area"] for g in day_or_month] == pytest.approx(v["period_areas"], rel=1e-12)
