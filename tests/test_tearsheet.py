"""Milestone 3a: tear sheet data and the local web app.

The endpoint's numbers must equal direct calls to `stats` (tearsheet.py has no formulas of its
own), and the 3a view rules (build spec Section 9) must hold: partial months are left out of
every metric (decision 1) and the daily windows are non-overlapping 252-row blocks (decision 2).
"""

import calendar
import json
import re
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from macrolab import factors as fx
from macrolab import series as sr
from macrolab import stats
from macrolab import tearsheet as ts
from macrolab.app import app
import needs as nd                                  # decision 214(1): skip without what a test reads

STATIC = sr.PROJECT_ROOT / "static"
# Every bare module name the pages' import maps resolve (decision 121(3)).
IMPORT_MAP = {k: v for page in STATIC.glob("*.html")
              for m in re.findall(r'<script type="importmap">(.*?)</script>', page.read_text(encoding="utf-8"), re.S)
              for k, v in json.loads(m)["imports"].items()}
REL = 1e-12


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


def _load(slug):
    s = sr.load(slug)
    dates = pd.DatetimeIndex([row["date"] for row in s["returns"]])
    r = np.array([row["r"] for row in s["returns"]])
    return s, dates, r


def _spy_calendar(factors_dir=sr.FACTORS_DIR):
    return fx.load_factor("spy", factors_dir)["adj_close"].dropna().index


def _coverage(s, dates, spy_calendar):
    """The month in progress as the tear sheet reads it (decision 174): `as_of` is the series' own retrieval date,
    never the wall clock or a named month."""
    as_of = date.fromisoformat(s["retrieved_utc"][:10])
    return ts.month_coverage(dates, spy_calendar, as_of, s["provenance"] == "french_library")


def _label(m: pd.Period) -> str:
    return pd.Timestamp(m.to_timestamp()).strftime("%b %Y")


def _expected(r, rf, P, spy):
    ok = ~np.isnan(spy)
    return {
        "annualized_return": stats.cagr(r, P),
        "sharpe": stats.sharpe_ratio(r, rf, P),
        "std_dev": stats.annualized_volatility(r, P),
        "max_drawdown": stats.max_drawdown(r),
        "sortino": stats.sortino_ratio(r, rf, P).value,
        "sp500_corr": stats.correlation(r[ok], spy[ok]),
    }


def _assert_metrics(data, expected):
    for key, value in expected.items():
        assert data["metrics"][key]["value"] == pytest.approx(value, rel=REL, abs=1e-15), key


# ---------------------------------------------------------------------------
# Endpoint numbers equal direct stats calls
# ---------------------------------------------------------------------------

def test_manager_monthly_metrics_match_stats(client):
    data = client.get("/api/returns/series/synthetic-manager/tearsheet?view=monthly").json()
    _, dates, r = _load("synthetic-manager")
    rf = fx.risk_free_for(dates, "monthly")
    spy = fx.align_monthly(ts._spy_monthly(sr.FACTORS_DIR), dates).to_numpy()
    _assert_metrics(data, _expected(r, rf, 12, spy))
    assert data["n"] == 69
    assert data["periods_per_year"] == 12
    assert data["metrics"]["sortino"]["down_periods"] == stats.sortino_ratio(r, rf, 12).down_periods
    assert data["metrics"]["sp500_corr"]["n_overlap"] == 69


@pytest.mark.parametrize("window", ["latest", "full"])
def test_aqmix_daily_metrics_match_stats(client, window):
    data = client.get(f"/api/returns/series/aqmix/tearsheet?view=daily&window={window}").json()
    _, dates, r = _load("aqmix")
    if window == "latest":
        dates, r = dates[-252:], r[-252:]
    rf = fx.risk_free_for(dates, "daily")
    spy = fx.align_price_factor(fx.load_factor("spy")["adj_close"], dates).to_numpy()
    _assert_metrics(data, _expected(r, rf, 252, spy))
    assert data["n"] == len(r)
    assert data["metrics"]["sp500_corr"]["n_overlap"] == int((~np.isnan(spy)).sum())


def test_metrics_carry_counts_flags_and_basis(client):
    data = client.get("/api/returns/series/synthetic-manager/tearsheet").json()
    m = data["metrics"]
    assert m["sortino"]["down_periods"] < 30 and m["sortino"]["small_sample_warning"] is True
    assert any("down periods" in w for w in data["warnings"])
    assert isinstance(m["max_drawdown"]["ongoing"], bool)
    assert "total returns" in m["std_dev"]["basis"]
    assert "excess" in m["sharpe"]["basis"]


def test_small_monthly_sample_is_flagged(client):
    data = client.get("/api/returns/series/synthetic-manager/tearsheet").json()
    assert data["n"] >= 36 and not any("indicative" in w for w in data["warnings"])


# ---------------------------------------------------------------------------
# Matrix and growth path
# ---------------------------------------------------------------------------

def test_matrix_year_totals_compound(client):
    data = client.get("/api/returns/series/synthetic-manager/tearsheet").json()
    for row in data["matrix"]["rows"]:
        values = [c["r"] for c in row["cells"] if c["status"] == "return"]
        assert row["total"] == pytest.approx(stats.cumulative_return(values), rel=REL)
    first = data["matrix"]["rows"][0]
    assert first["year"] == 2021 and first["cells"][0]["status"] == "empty"


@pytest.mark.parametrize("slug,view", [("synthetic-manager", "monthly"), ("aqmix", "daily"), ("kmlm", "monthly")])
def test_growth_path_ends_at_cumulative(client, slug, view):
    data = client.get(f"/api/returns/series/{slug}/tearsheet?view={view}").json()
    wealth = data["growth"]["wealth"]
    assert wealth[0] == 100.0
    assert len(wealth) == len(data["growth"]["dates"]) == data["n"] + 1
    assert wealth[-1] == pytest.approx(100.0 * (1.0 + data["cumulative_return"]), rel=REL)


def test_daily_grid_shape(client):
    """Decision 174: every edge case comes from the series' own dates and its retrieval date."""
    data = client.get("/api/returns/series/aqmix/tearsheet?view=daily").json()
    s, dates, _ = _load("aqmix")
    spy_calendar = _spy_calendar()
    window = dates[-252:]                       # the latest 252-row window, from the series file
    rows = data["matrix"]["rows"]
    assert data["matrix"]["kind"] == "daily"
    assert all(len(row["cells"]) == 31 for row in rows)
    for row in rows:                            # the cells past the month's length are "none", the others are not
        ndays = calendar.monthrange(row["year"], row["month"])[1]
        assert all(c["status"] == "none" for c in row["cells"][ndays:]), row["label"]
        assert all(c["status"] != "none" for c in row["cells"][:ndays]), row["label"]
    returns = sum(c["status"] == "return" for row in rows for c in row["cells"])
    assert returns == 252
    first_m, last_m = window[0].to_period("M"), window[-1].to_period("M")
    assert rows[0]["label"] == _label(first_m) and rows[-1]["label"] == _label(last_m)
    # First row: partial exactly when the window starts after its month's first SPY trading day.
    first_spy_day = spy_calendar[spy_calendar.to_period("M") == first_m][0]
    assert rows[0]["partial"] == bool(window[0] > first_spy_day)
    # Last row: partial exactly when the month is not complete on the retrieval date.
    assert rows[-1]["partial"] == (not _coverage(s, dates, spy_calendar)[last_m]["complete"])
    assert not any(row["partial"] for row in rows[1:-1])


# ---------------------------------------------------------------------------
# Decision 1: partial months are shown but left out of every metric
# ---------------------------------------------------------------------------

def test_month_coverage_rules():
    spy_calendar = pd.DatetimeIndex(["2026-01-30", "2026-02-02", "2026-02-03", "2026-02-27",
                                     "2026-03-02", "2026-03-03"])
    # Series starting on the month's first trading day: its first return is measured from the
    # previous month's last close, so the month is complete.
    full = ts.month_coverage(pd.DatetimeIndex(["2026-02-02", "2026-02-03", "2026-02-27", "2026-03-02"]),
                             spy_calendar, as_of=date(2026, 3, 2))
    assert full[pd.Period("2026-02", "M")]["complete"] is True
    assert full[pd.Period("2026-03", "M")]["complete"] is False  # March still in progress
    # Series starting on the month's second trading day: the first day's return is missing.
    late = ts.month_coverage(pd.DatetimeIndex(["2026-02-03", "2026-02-27"]), spy_calendar, as_of=date(2026, 3, 5))
    assert late[pd.Period("2026-02", "M")]["complete"] is False
    assert "mid-month" in late[pd.Period("2026-02", "M")]["reason"]


def _assert_partial_month_rule(data, s, dates, r, spy_calendar, factors_dir=sr.FACTORS_DIR):
    """The monthly view against month_coverage on the same inputs (decision 174): complete months counted, every other
    month shown as "partial", listed in `excluded` and left out of n, the metrics and each year's months_counted."""
    periods = dates.to_period("M")
    coverage = _coverage(s, dates, spy_calendar)
    complete = [m for m in periods.unique() if coverage[m]["complete"]]
    incomplete = [m for m in periods.unique() if not coverage[m]["complete"]]

    # Recompute the expected figures from complete months only, using the monthly risk-free rule.
    month_r = np.array([stats.cumulative_return(r[periods == m]) for m in complete])
    month_ends = pd.DatetimeIndex([m.to_timestamp(how="end").normalize() for m in complete])
    rf = fx.risk_free_for(month_ends, "monthly", factors_dir)
    spy = fx.align_monthly(ts._spy_monthly(Path(factors_dir)), month_ends).to_numpy()
    _assert_metrics(data, _expected(month_r, rf, 12, spy))

    assert data["n"] == len(complete)
    assert data["metrics"]["sp500_corr"]["n_overlap"] == len(complete)
    # as_of: the tear sheet dates each monthly return at its calendar month-end (its month_end_dates).
    assert data["as_of"] == month_ends[-1].strftime("%Y-%m-%d")
    excluded = {e["period"] for e in data["excluded"]}
    assert excluded == {_label(m) for m in incomplete}
    rows = {row["year"]: row for row in data["matrix"]["rows"]}
    for m in incomplete:
        assert rows[m.year]["cells"][m.month - 1]["status"] == "partial", _label(m)
    for year, row in rows.items():
        assert row["months_counted"] == sum(m.year == year for m in complete), year
    return complete, incomplete


def test_partial_month_excluded_from_metrics(client):
    data = client.get("/api/returns/series/aqmix/tearsheet?view=monthly").json()
    s, dates, r = _load("aqmix")
    _assert_partial_month_rule(data, s, dates, r, _spy_calendar())


@nd.needs("data/series/aqmix.json", "data/factors/spy.csv")
def test_partial_month_rule_on_a_frozen_cut(tmp_path):
    """Decision 174: the stored AQMIX series and SPY's files cut at a fixed mid-month date inside the stored history
    (the 15th of the second-to-last complete month, or the next SPY trading day), retrieved that day, so the test
    always exercises a month in progress whatever the date it runs."""
    s, dates, _ = _load("aqmix")
    spy_calendar = _spy_calendar()
    coverage = _coverage(s, dates, spy_calendar)
    complete = [m for m in dates.to_period("M").unique() if coverage[m]["complete"]]
    cut_month = complete[-2]
    cut = spy_calendar[spy_calendar >= cut_month.to_timestamp() + pd.Timedelta(days=14)][0]
    assert cut.to_period("M") == cut_month
    cut_iso = cut.strftime("%Y-%m-%d")

    series_dir, factors_dir = tmp_path / "series", tmp_path / "factors"
    series_dir.mkdir()
    factors_dir.mkdir()
    cut_s = dict(s, returns=[row for row in s["returns"] if row["date"] <= cut_iso],
                 retrieved_utc=f"{cut_iso}T21:00:00Z")
    (series_dir / "aqmix.json").write_text(json.dumps(cut_s), encoding="utf-8")
    for name, keep in (("spy.csv", lambda d: d <= cut_iso), ("dtb3.csv", lambda d: d <= cut_iso),
                       ("spy_monthly.csv", lambda d: pd.Period(d, "M") < cut_month)):
        lines = (sr.FACTORS_DIR / name).read_text(encoding="utf-8").splitlines()
        body = [ln for ln in lines[1:] if keep(ln.split(",", 1)[0])]
        (factors_dir / name).write_text("\n".join([lines[0], *body]) + "\n", encoding="utf-8")

    data = ts.tearsheet("aqmix", "monthly", series_dir=series_dir, factors_dir=factors_dir)
    cut_dates = pd.DatetimeIndex([row["date"] for row in cut_s["returns"]])
    cut_r = np.array([row["r"] for row in cut_s["returns"]])
    complete_cut, incomplete_cut = _assert_partial_month_rule(data, cut_s, cut_dates, cut_r,
                                                              _spy_calendar(factors_dir), factors_dir)
    assert cut_month in incomplete_cut and cut_month not in complete_cut
    assert "month in progress" in next(e["reason"] for e in data["excluded"] if e["period"] == _label(cut_month))
    assert data["as_of"] == (cut_month - 1).to_timestamp(how="end").strftime("%Y-%m-%d")


def test_monthly_risk_free_uses_first_quote_of_month_not_compounded_daily(client):
    data = client.get("/api/returns/series/aqmix/tearsheet?view=monthly").json()
    s, dates, r = _load("aqmix")
    periods = dates.to_period("M")
    coverage = _coverage(s, dates, _spy_calendar())   # decision 174: the series' retrieval date, not 19 Nov 2026
    complete = [m for m in periods.unique() if coverage[m]["complete"]]
    month_r = np.array([stats.cumulative_return(r[periods == m]) for m in complete])
    month_ends = pd.DatetimeIndex([m.to_timestamp(how="end").normalize() for m in complete])
    rf_monthly = fx.risk_free_for(month_ends, "monthly")
    assert data["metrics"]["sharpe"]["value"] == pytest.approx(stats.sharpe_ratio(month_r, rf_monthly, 12), rel=REL)


# ---------------------------------------------------------------------------
# Decision 2: non-overlapping 252-day windows
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("n", [251, 252, 253, 504, 1000, 4244])
def test_window_blocks_do_not_overlap_and_hold_252_rows(n):
    blocks = ts.window_blocks(n)
    assert len(blocks) == n // 252
    for a, b in blocks:
        assert b - a == 252
    if blocks:
        assert blocks[0][1] == n
    for (a_new, _), (_, b_old) in zip(blocks, blocks[1:]):
        assert b_old == a_new  # contiguous, newest first, no overlap
    assert all(a >= 0 for a, _ in blocks)


def test_window_choices_resolve(client):
    data = client.get("/api/returns/series/aqmix/tearsheet?view=daily").json()
    _, dates, _ = _load("aqmix")
    choices = data["window_choices"]
    assert [c["id"] for c in choices[:2]] == ["latest", "full"]
    assert len(choices) == 2 + (len(dates) // 252 - 1)
    seen_ends = set()
    for c in choices:
        if c["id"] == "full":
            continue
        assert c["n"] == 252
        got = client.get(f"/api/returns/series/aqmix/tearsheet?view=daily&window={c['id']}").json()
        assert got["n"] == 252
        assert got["window"]["start"] == c["start"] and got["window"]["end"] == c["end"]
        assert c["end"] not in seen_ends
        seen_ends.add(c["end"])


def test_latest_window_is_252_rows_ending_on_last_date(client):
    for slug in ("aqmix", "dbmf", "kmlm"):
        data = client.get(f"/api/returns/series/{slug}/tearsheet?view=daily&window=latest").json()
        s, dates, _ = _load(slug)
        assert data["n"] == 252
        assert data["window"]["end"] == s["returns"][-1]["date"]
        assert data["window"]["start"] == f"{dates[-252]:%Y-%m-%d}"


# ---------------------------------------------------------------------------
# App: errors, page, assets
# ---------------------------------------------------------------------------

def test_series_list(client):
    rows = {row["slug"]: row for row in client.get("/api/returns/series").json()}
    assert set(rows) >= {"aqmix", "dbmf", "kmlm"}
    assert rows["aqmix"]["views"] == ["daily", "monthly"]
    assert "synthetic-manager" not in rows                                     # decision 199: not a fund


def test_lab1_api_namespaced_under_returns(client):
    """Lab 1 lives under /api/returns/; the un-namespaced paths are gone and /api/curves/ is reserved
    for Lab 2 (build spec Section 1), so nothing answers there yet."""
    assert client.get("/api/returns/series").status_code == 200
    assert client.get("/api/series").status_code == 404
    assert client.get("/api/series/aqmix/tearsheet").status_code == 404
    assert client.get("/api/curves/").status_code == 404


def test_page_has_workbench_switcher(client):
    # Decision 69: the tear sheet moved from / to /fund and carries the shared header, its own entry marked current.
    page = client.get("/fund").text
    assert 'aria-current="page" data-nav="fund">Manager Attribution</a>' in page
    assert 'href="/curves"' in page and "Rates" in page and 'href="/"' in page


def test_unknown_slug_404(client):
    assert client.get("/api/returns/series/no-such-fund/tearsheet").status_code == 404


def test_daily_view_of_monthly_series_rejected(client):
    response = client.get("/api/returns/series/synthetic-manager/tearsheet?view=daily")
    assert response.status_code == 400
    assert "no daily view" in response.json()["detail"]


def test_unknown_window_rejected(client):
    assert client.get("/api/returns/series/aqmix/tearsheet?view=daily&window=2001-01-01").status_code == 400


def test_page_and_assets_served(client):
    page = client.get("/fund")
    assert page.status_code == 200 and "MacroLab" in page.text and 'id="fund-name"' in page.text
    for path in ["/static/css/tearsheet.css", "/static/js/main.js", "/static/vendor/fonts/GeistMono-Variable.ttf"]:
        assert client.get(path).status_code == 200, path


def test_fonts_bundled_with_licences():
    fonts = STATIC / "vendor" / "fonts"
    for name in ["PT_Serif-Web-Regular.ttf", "PT_Serif-Web-Bold.ttf", "Geist-Variable.ttf",
                 "GeistMono-Variable.ttf", "OFL-PTSerif.txt", "OFL-Geist.txt", "OFL-GeistMono.txt"]:
        assert (fonts / name).is_file(), name
    for licence in fonts.glob("OFL-*.txt"):
        assert "SIL OPEN FONT LICENSE" in licence.read_text(encoding="utf-8").upper()


def test_no_web_addresses_in_page_code():
    """Our own HTML, CSS and JavaScript contain no http(s):// address (3b rule 9).

    Vendored files under static/vendor/ are excluded: KaTeX's code quotes web addresses as text (for
    its href command) and the licence files quote their own addresses; the page never requests them.
    test_page_loads_only_local_files checks what the page actually loads.
    """
    vendor = STATIC / "vendor"
    files = [p for p in STATIC.rglob("*") if p.suffix in {".html", ".css", ".js"} and vendor not in p.parents]
    assert len(files) >= 8
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert "http://" not in text and "https://" not in text, path


def test_page_loads_only_local_files():
    """Every file the page loads is a local /static/ path: scripts and stylesheets in index.html,
    url(...) in every stylesheet (ours and KaTeX's), and every JavaScript import."""
    import re

    html = (STATIC / "index.html").read_text(encoding="utf-8")
    for page in ("index.html", "curves.html", "calendar.html", "home.html", "partials/header.html"):
        html = (STATIC / page).read_text(encoding="utf-8")
        # Files the page loads: scripts and stylesheets (navigation links such as "/" and "/curves" are not loads).
        refs = re.findall(r'<script[^>]*\ssrc="([^"]+)"', html) + re.findall(r'<link[^>]*\shref="([^"]+)"', html)
        assert refs and all(ref.startswith("/static/") for ref in refs), (page, refs)
    for css in STATIC.rglob("*.css"):
        for url in re.findall(r"url\(([^)]+)\)", css.read_text(encoding="utf-8")):
            url = url.strip("'\"")
            assert not re.match(r"^[a-z]+:", url) and not url.startswith("//"), (css, url)
            assert (css.parent / url).resolve().is_file() or url.endswith((".woff", ".ttf")), (css, url)
    for js in (STATIC / "js").glob("*.js"):
        for spec in re.findall(r'\bfrom\s+"([^"]+)"', js.read_text(encoding="utf-8")):
            # A module is imported relatively ("./x.js"), by an absolute /static/ path, or by a bare name an import map
            # on the page resolves to a vendored /static/ file (decision 121(3): "three"); each must exist locally.
            # (The pattern held a backspace character for \b from 2026-11-20 until decision 173, so this loop never ran.)
            target = IMPORT_MAP.get(spec, spec)
            if target.startswith("./"):
                assert (js.parent / target).is_file(), (js, spec)
            else:
                assert target.startswith("/static/") and (STATIC / target[len("/static/"):]).is_file(), (js, spec)


def test_page_files_are_always_revalidated(client):
    """Browsers must check for a newer copy before reusing a stored page file, so a code update is
    never hidden behind a cached copy of the JavaScript."""
    for path in ["/", "/fund", "/static/js/main.js", "/static/js/modules.js", "/api/returns/series"]:
        assert client.get(path).headers.get("cache-control") == "no-cache", path


def test_katex_bundled_with_licence():
    katex = STATIC / "vendor" / "katex"
    assert (katex / "katex.min.js").is_file() and (katex / "katex.min.css").is_file()
    assert 'version:"0.19.1"' in (katex / "katex.min.js").read_text(encoding="utf-8")
    assert "MIT License" in (katex / "LICENSE.txt").read_text(encoding="utf-8")
    assert len(list((katex / "fonts").glob("*.woff2"))) >= 19


# ---------------------------------------------------------------------------
# Milestone 3b additions to the response
# ---------------------------------------------------------------------------

def test_third_row_matches_stats(client):
    data = client.get("/api/returns/series/synthetic-manager/tearsheet").json()
    _, dates, r = _load("synthetic-manager")
    rf = fx.risk_free_for(dates, "monthly")
    m = data["metrics"]
    assert m["adjusted_sortino"]["value"] == pytest.approx(stats.adjusted_sortino(stats.sortino_ratio(r, rf, 12).value), rel=REL)
    assert m["calmar"]["value"] == pytest.approx(stats.calmar_ratio(r, 12), rel=REL)
    assert m["skew_kurt"]["value"] == pytest.approx(stats.skewness(r), rel=REL)
    assert m["skew_kurt"]["value2"] == pytest.approx(stats.excess_kurtosis(r), rel=REL)


def test_series_block_holds_the_metric_inputs(client):
    data = client.get("/api/returns/series/aqmix/tearsheet?view=monthly").json()
    s = data["series"]
    assert len(s["dates"]) == len(s["r"]) == len(s["rf"]) == len(s["spy"]) == data["n"]
    # Recomputing from the block gives the displayed metrics (what the browser does after an edit).
    assert stats.sharpe_ratio(s["r"], s["rf"], 12) == pytest.approx(data["metrics"]["sharpe"]["value"], rel=REL)
    assert data["popup"]["tcrit"] == pytest.approx(stats.t_critical(data["n"]), rel=REL)
    assert data["popup"]["q"] == 5
    # Every editable cell points at its row in the block; greyed partial months have no row.
    for row in data["matrix"]["rows"]:
        for c in row["cells"]:
            if c["status"] == "return":
                assert s["r"][c["i"]] == c["r"]
            else:
                assert "i" not in c


def test_t_critical_matches_confidence_interval():
    r = [0.01, -0.02, 0.03, 0.0, 0.015]
    lo, hi = stats.mean_confidence_interval(r)
    assert (hi - lo) / 2 == pytest.approx(stats.t_critical(5) * stats.standard_error_of_mean(r), rel=1e-12)
    assert stats.t_critical(5) == pytest.approx(2.7764451051977987, rel=1e-12)
