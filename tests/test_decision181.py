"""Decision 181 (brief item27, roadmap item 27): rolling 12-month returns on /fund. Monthly basis, total return,
compounded, windows ending in the selected period."""
from __future__ import annotations

import json
import warnings

import pytest

from macrolab import parity, series as sr, stats, tearsheet as ts
import needs as nd                                  # decision 214(1): skip without what a test reads

THIRTEEN = [0.01, -0.02, 0.03, 0.0, 0.015, -0.005, 0.02, 0.01, -0.01, 0.005, 0.0, 0.025, -0.03]
MONTHS13 = [f"2024-{m:02d}" for m in range(1, 13)] + ["2025-01"]


def test_thirteen_months_two_windows_by_hand():
    # Window 1, 2024-01 to 2024-12: 1.01 × 0.98 = 0.9898; × 1.03 = 1.019494; × 1.00 = 1.019494; × 1.015 = 1.03478641;
    # × 0.995 = 1.02961248; × 1.02 = 1.05020473; × 1.01 = 1.06070677; × 0.99 = 1.05009971; × 1.005 = 1.05535021;
    # × 1.00 = 1.05535021; × 1.025 = 1.08173396 -> R = +8.173396%.
    # Window 2, 2024-02 to 2025-01: window 1 ÷ 1.01 × 0.97 = 1.08173396 ÷ 1.01 = 1.07102372; × 0.97 = 1.03889301
    # -> R = +3.889301%.
    w = stats.rolling_compound(MONTHS13, THIRTEEN, 12)
    assert [(x["start"], x["end"]) for x in w] == [("2024-01", "2024-12"), ("2024-02", "2025-01")]
    assert w[0]["value"] == pytest.approx(0.08173396, abs=5e-9)
    assert w[1]["value"] == pytest.approx(0.03889301, abs=5e-9)
    assert len(stats.rolling_compound(MONTHS13[:11], THIRTEEN[:11], 12)) == 0      # nothing for the first k − 1


def test_missing_month_makes_its_windows_absent():
    months = [f"{2020 + (i // 12)}-{i % 12 + 1:02d}" for i in range(27)]
    r = [0.01] * 27
    r[14] = None                                                                     # 2021-03 not complete
    ends = [x["end"] for x in stats.rolling_compound(months, r, 12)]
    assert ends == ["2020-12", "2021-01", "2021-02", "2022-03"]                       # 2021-03 to 2022-02 absent
    gap = [m for i, m in enumerate(months) if i != 15]                               # 2021-04 missing from the list
    assert "2021-04" not in [x["end"] for x in stats.rolling_compound(gap, [0.01] * 26, 12)]
    assert all(x["end"] < "2021-04" or x["start"] > "2021-04"
               for x in stats.rolling_compound(gap, [0.01] * 26, 12))               # never bridged


def test_summary_even_n_median_and_share():
    w = [{"start": "a", "end": f"2020-{i:02d}", "value": v} for i, v in enumerate([0.04, -0.02, 0.10, 0.0], 1)]
    s = stats.rolling_summary(w)
    assert s["n"] == 4 and s["median"]["value"] == pytest.approx(0.02)              # (0.0 + 0.04) / 2
    assert s["worst"] == {"value": -0.02, "end": "2020-02"} and s["best"] == {"value": 0.10, "end": "2020-03"}
    assert s["latest"] == {"value": 0.0, "end": "2020-04"} and s["share_positive"] == 0.5     # zero is not above zero
    assert stats.rolling_summary([])["n"] == 0


@nd.needs("data/factors/spy.csv", "data/factors/dtb3.csv")
def test_manager_fixture_first_window():
    # 2021-02 to 2022-01 of the synthetic manager series (decision 199(3)): ∏(1 + r) − 1 over its first 12 months.
    first12 = [row["r"] for row in sr.load("synthetic-manager")["returns"][:12]]
    want = 1.0
    for x in first12:
        want *= 1 + x
    t = ts.tearsheet("synthetic-manager", view="monthly")
    r = t["rolling12"]
    assert (r["windows"][0]["start"], r["windows"][0]["end"]) == ("2021-02", "2022-01")   # decision 182: windows are objects
    assert r["values"][0] == pytest.approx(want - 1, rel=1e-12)
    assert r["basis"] == "monthly" and r["k"] == 12


def _needs(slug):
    if not sr.exists(slug):
        pytest.skip(f"{slug} not built on this machine")


def test_daily_fund_month_in_progress_never_ends_a_window():
    _needs("aqmix")
    t = ts.tearsheet("aqmix", view="monthly")
    r = t["rolling12"]
    s = sr.load("aqmix")
    last_month = s["returns"][-1]["date"][:7]
    if s["retrieved_utc"][:7] <= last_month:                                         # the store's last month in progress
        assert r["r"][r["months"].index(last_month)] is None
        assert last_month not in r["dates"]
    assert r["dates"][-1] < s["retrieved_utc"][:7] or r["dates"][-1] <= last_month


def test_daily_view_windows_end_in_the_selected_period():
    _needs("aqmix")
    t = ts.tearsheet("aqmix", view="daily")
    r = t["rolling12"]
    first, last = t["window"]["start"], t["window"]["end"]
    assert all(first[:7] <= d <= last[:7] for d in r["dates"])
    assert r["windows"][0]["start"] < first[:7]                     # a window's earlier months lie before the period
    assert len(r["row_month"]) == len(t["series"]["r"])


def test_private_monthly_fund_and_spy_bench():
    _needs("bh-macro-usd")
    t = ts.tearsheet("bh-macro-usd", view="monthly", start="2015-01", end="2019-12", bench="spy")
    r = t["rolling12"]
    assert r["dates"][0] == "2015-01" and r["dates"][-1] == "2019-12" and r["summary"]["n"] == 60
    assert (r["windows"][0]["start"], r["windows"][0]["end"]) == ("2014-02", "2015-01")
    src = {row["date"][:7]: row["r"] for row in sr.load("bh-macro-usd")["returns"]}
    months = [f"{2014 + (1 + i) // 12}-{(1 + i) % 12 + 1:02d}" for i in range(12)]
    assert months[0] == "2014-02" and months[-1] == "2015-01"
    prod = 1.0
    for m in months:
        prod *= 1 + src[m]
    assert r["values"][0] == pytest.approx(prod - 1, rel=1e-12)
    assert len(r["bench"]["values"]) == len(r["dates"]) and r["bench"]["id"] == "spy"


@nd.needs("data/factors/spy.csv", "data/factors/dtb3.csv")
def test_api_bench_and_field():
    from fastapi.testclient import TestClient
    from macrolab.app import app
    c = TestClient(app)
    j = c.get("/api/returns/series/synthetic-manager/tearsheet?view=monthly").json()
    assert set(j["rolling12"]) >= {"dates", "values", "windows", "summary"} and "bench" not in j["rolling12"]
    assert c.get("/api/returns/series/synthetic-manager/tearsheet?view=monthly&bench=qqq").status_code == 400


def test_rolling_parity_fixture_is_current():
    nd.require(parity.ROLLING_PATH.relative_to(nd.ROOT).as_posix())   # decision 214(1): a fixture the public copy leaves out
    stored = json.loads(parity.ROLLING_PATH.read_text(encoding="utf-8"))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        fresh = json.loads(json.dumps(parity.rolling_recompute(stored), allow_nan=False))
    assert fresh == stored or all(
        len(a["windows"]) == len(b["windows"]) and all(
            abs(x["value"] - y["value"]) <= 1e-12 * abs(y["value"]) for x, y in zip(a["windows"], b["windows"]))
        for a, b in zip(stored["cases"], fresh["cases"]))
