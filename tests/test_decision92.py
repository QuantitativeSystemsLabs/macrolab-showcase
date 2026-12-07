"""Decision 92: the ECB row label (92(3); Node-tested), Fund Lab period selection (92(4)) and y-axis bounds on /fund
(92(5)). The windowed statistics are checked against figures computed independently from the committed source CSV."""

import pytest
from fastapi.testclient import TestClient

from macrolab import tearsheet as ts
from macrolab.app import app
from macrolab.series import PROJECT_ROOT

client = TestClient(app)
STATIC = PROJECT_ROOT / "static"


def tearsheet(slug, **q):
    qs = "&".join(f"{k}={v}" for k, v in q.items())
    r = client.get(f"/api/returns/series/{slug}/tearsheet?{qs}")
    return r.status_code, r.json()


# BH Macro Limited USD shares, 2009-01 to 2011-12, computed by hand from sources/private/bh-macro-usd.csv (the
# committed source table): the 36 printed monthly returns compounded; the sample standard deviation × √12; the
# Sharpe ratio on excess returns over the 3-month T-bill (data/factors/dtb3.csv: the discount rate d on the first
# quoted date of each month, y = 365 d / (360 − 91 d), r_f = (1 + y)^(1/12) − 1), mean × 12 over s × √12.
BH_2009_2011 = {"n": 36, "cumulative": 0.3346765983825648, "cagr": 0.10101190586774633,
                "vol": 0.05585483480799645, "sharpe": 1.734794300157308}


def test_bh_macro_2009_2011_against_the_hand_computation():
    code, j = tearsheet("bh-macro-usd", view="monthly", **{"from": "2009-01", "to": "2011-12"})
    assert code == 200
    assert j["n"] == BH_2009_2011["n"] and j["window"]["custom"] and (j["window"]["from"], j["window"]["to"]) == ("2009-01", "2011-12")
    assert j["cumulative_return"] == pytest.approx(BH_2009_2011["cumulative"], rel=1e-12)
    assert j["metrics"]["annualized_return"]["value"] == pytest.approx(BH_2009_2011["cagr"], rel=1e-12)
    assert j["metrics"]["std_dev"]["value"] == pytest.approx(BH_2009_2011["vol"], rel=1e-12)
    assert j["metrics"]["sharpe"]["value"] == pytest.approx(BH_2009_2011["sharpe"], rel=1e-9)
    # every block is computed on the same 36 months: the series the browser recomputes from, the growth path, modules
    assert len(j["series"]["r"]) == 36 and len(j["growth"]["dates"]) == 37 and j["growth"]["dates"][0] == "2008-12-31"
    assert j["growth"]["wealth"][-1] == pytest.approx(100 * (1 + BH_2009_2011["cumulative"]), rel=1e-12)
    assert sum(len(v) for v in [j["series"]["dates"]]) == 36


def test_matrix_greys_the_rest_and_only_whole_years_get_the_printed_ytd():
    code, j = tearsheet("bh-macro-usd", view="monthly", **{"from": "2009-04", "to": "2011-12"})
    rows = {r["year"]: r for r in j["matrix"]["rows"]}
    assert rows[2008]["window"] == "none" and all(c["status"] in ("outside", "empty") for c in rows[2008]["cells"])
    assert rows[2009]["window"] == "part" and rows[2009]["months_counted"] == 9
    assert [c["status"] for c in rows[2009]["cells"][:4]] == ["outside", "outside", "outside", "return"]
    assert rows[2010]["window"] == "all" and rows[2012]["window"] == "none"
    # the "i" indices point into the windowed series, in order
    idx = [c["i"] for y in sorted(rows) for c in rows[y]["cells"] if c["status"] == "return"]
    assert idx == list(range(len(j["series"]["r"])))
    matrix_js = (STATIC / "js" / "matrix.js").read_text(encoding="utf-8")
    assert '(row.window || "all") === "all" ? printedYtd' in matrix_js


def test_minimum_refusal_names_n_and_the_minimum():
    code, j = tearsheet("bh-macro-usd", view="monthly", **{"from": "2010-01", "to": "2010-10"})
    assert code == 400 and j["detail"] == "This period holds 10 complete months; at least 12 are needed. Choose a longer one."
    code, j = tearsheet("aqmix", view="daily", **{"from": "2024-01-02", "to": "2024-01-12"})
    assert code == 400 and "at least 12 are needed" in j["detail"] and "trading days" in j["detail"]


def test_bounds_snap_swap_and_clamp():
    code, j = tearsheet("bh-macro-usd", view="monthly", **{"from": "2011-12", "to": "2009-01"})
    assert (j["window"]["from"], j["window"]["to"]) == ("2009-01", "2011-12") and "swapped" in j["period_notes"][0]
    code, j = tearsheet("bh-macro-usd", view="monthly", **{"from": "2001-01", "to": "2008-12"})
    assert j["window"]["from"] == "2007-03" and "moved to 2007-03" in j["period_notes"][0]
    code, j = tearsheet("bh-macro-usd", view="monthly", **{"from": "2009-01-15", "to": "2011-12-03"})   # days snap to months
    assert j["n"] == 36
    code, j = tearsheet("bh-macro-usd", view="monthly", **{"from": "2009-1"})
    assert code == 400 and "YYYY-MM or YYYY-MM-DD" in j["detail"]


def test_daily_window_and_small_sample_warnings():
    code, j = tearsheet("aqmix", view="daily", **{"from": "2024-01-02", "to": "2024-03-28"})
    assert code == 200 and j["n"] == 61 and j["window"]["id"] == "custom"
    assert j["series"]["dates"][0] == "2024-01-02" and j["series"]["dates"][-1] == "2024-03-28"
    code, j = tearsheet("aqmix", view="daily", **{"from": "2024-01-02", "to": "2024-02-28"})
    assert any(w.startswith(f"Only {j['n']} daily observations (fewer than {ts.SMALL_DAILY_N})") for w in j["warnings"])
    code, j = tearsheet("bh-macro-usd", view="monthly", **{"from": "2010-01", "to": "2011-06"})
    assert any(w.startswith("Only 18 monthly observations (fewer than 36)") for w in j["warnings"])


def test_regression_on_a_window():
    r = client.get("/api/returns/series/bh-macro-usd/regression?view=monthly&model=one&from=2009-01&to=2011-12")
    assert r.status_code == 200
    j = r.json()
    assert j["n_window"] == 36 and j["methodology"]["sample"]["window"]["custom"] is True
    full = client.get("/api/returns/series/bh-macro-usd/regression?view=monthly&model=one").json()
    assert full["n_window"] > 36
    # a model with too many regressors for the period says so instead of failing
    r = client.get("/api/returns/series/bh-macro-usd/regression?view=monthly&model=macro"
                   "&factors=spy,dfii10,uup,mtum,uso,qqq,gld,t10yie,dgs2,dgs10,vixcls&from=2024-01&to=2024-12")
    assert r.status_code == 400
    assert r.json()["detail"] == ("This model cannot run here: only 12 usable rows for 11 factor columns. "
                                  "Choose a longer period or fewer factors.")


def test_synthetic_series_take_a_window():
    lst = client.get("/api/returns/synthetic").json()
    if not lst:
        pytest.skip("no synthetic series generated on this machine (data/synthetic is git-ignored)")
    s = lst[0]
    code, j = tearsheet(s["slug"], view="daily", **{"from": s["first_date"][:7], "to": s["first_date"][:4] + "-12"})
    assert code == 200 and j["window"]["custom"] and j["provenance"] == "synthetic"


def test_page_wiring():
    main = (STATIC / "js" / "main.js").read_text(encoding="utf-8")
    for needle in ("choosePeriod(", "matrixClick(clickState, click)", "encodeFundHash(", "decodeFundHash(", "periodNote(",
                   "subYearLabel:", '["chart", "fund-growth", "$"]', 'onBoundsChange(() => writeHash())'):
        assert needle in main, needle
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert 'id="period-from"' in html and 'id="period-to"' in html and 'id="period-full"' in html
    for name, key in (("chart.js", 'yBounds("fund-growth")'), ("modules.js", 'yBounds("fund-dist")'),
                      ("regression.js", 'yBounds("fund-scatter")'), ("regression.js", 'yBounds("fund-av")'),
                      ("regression.js", 'yBounds("fund-rolling")')):
        assert key in (STATIC / "js" / name).read_text(encoding="utf-8"), (name, key)
    assert "Cumulative Return" in (STATIC / "js" / "metrics.js").read_text(encoding="utf-8")
    assert "Window: " in (STATIC / "js" / "popup.js").read_text(encoding="utf-8")
