"""Decision 88: the spread-table rule text from the row's own values (88(1)) with the unrounded dead band (88(4)),
"in force since" = the date the rate last changed (88(2)), the levels toggle (88(3); column sets Node-tested) and L2-8
step 6, overlays for each pinned date (88(5); the layer builder is Node-tested, the wiring and the unchanged CPI rule
here)."""

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from macrolab import policy as pol
from macrolab.app import app
from macrolab.series import PROJECT_ROOT
import needs as nd                                  # decision 214(1): skip without what a test reads

client = TestClient(app)
JS = PROJECT_ROOT / "static" / "js"


def row(country, pair, basis, pairs):
    r = client.get(f"/api/curves/slopes/between?country={country}&pair={pair}&basis={basis}&pairs={pairs}")
    assert r.status_code == 200, r.text
    return r.json()["rows"][0]


@nd.needs("data/curves/uk.csv")
def test_rule_text_uses_the_rows_own_values_on_its_basis():
    # The audit's case (UK 2s10s, comparison basis), moved to final dates (decision 124(2)(b): outside the Bank of
    # England's 65-business-day archive window): 2023-05-19 -> 2023-08-18, cells +104.9 / +66.8 / -38.0
    r = row("uk", "2s10s", "comparison", "2023-05-19:2023-08-18")
    assert (r["delta_short_bp"], r["delta_long_bp"], r["delta_slope_bp"]) == (104.89, 66.84, -38.04)
    assert "the 10-year moved +66.8 bp and the 2-year +104.9 bp; the slope changed by −38.0 bp" in r["rule"]
    assert "+100.1" not in r["rule"] and "−36.1" not in r["rule"]
    # the same dates on the native basis keep their own (continuously compounded) numbers
    n = row("uk", "2s10s", "native", "2023-05-19:2023-08-18")
    assert (n["delta_short_bp"], n["delta_long_bp"]) == (100.14, 64.04)
    assert "+64.0 bp and the 2-year +100.1 bp; the slope changed by −36.1 bp" in n["rule"]
    # a native US row: values unchanged, text at the table's precision
    u = row("us", "2s10s", "native", "2025-11-20:2026-08-20")
    assert (u["delta_short_bp"], u["delta_long_bp"], u["delta_slope_bp"], u["label"]) == (64.0, 59.0, -5.0, "no material change")
    assert "the 10-year moved +59.0 bp and the 2-year +64.0 bp; the slope changed by −5.0 bp" in u["rule"]


@nd.needs("data/curves/us.csv")
@pytest.mark.parametrize("pairs, w, raw, d", [("2025-11-20:2026-08-20", 195, "15.61", "15.5"),
                                              ("2026-08-20:2026-11-20", 66, "9.08", "9.0"),
                                              ("2026-05-20:2026-11-20", 132, "12.85", "13.0")])
def test_rule_text_shows_the_unrounded_dead_band(pairs, w, raw, d):
    r = row("us", "2s10s", "native", pairs)
    assert r["w"] == w and f"d = {raw} → {d} bp" in r["rule"]
    assert r["d_unrounded_bp"] == pytest.approx(5 * (w / 20) ** 0.5, abs=1e-4)


def test_run_start_on_daily_change_dated_and_range_series():
    idx = pd.to_datetime(["2026-01-01", "2026-01-02", "2026-01-05", "2026-01-06", "2026-01-07"])
    s = pd.Series([1.0, 1.0, 1.25, 1.25, 1.25], index=idx)
    assert pol.run_start(s, "2026-01-07") == pd.Timestamp("2026-01-05")
    assert pol.run_start(s, "2026-01-02") == pd.Timestamp("2026-01-01")      # no earlier change: the first value
    assert pol.run_start(s, "2025-12-31") is None
    ch = pd.Series([2.0, float("nan"), 2.0, 2.5], index=idx[:4])           # change-dated rows repeating a value
    assert pol.run_start(ch, "2026-01-10") == pd.Timestamp("2026-01-06")
    assert pol.run_start(ch, "2026-01-05") == pd.Timestamp("2026-01-01")
    lo = pd.Series([1.0, 1.0, 1.0, 1.0, 1.0], index=idx)
    up = pd.Series([1.25, 1.25, 1.25, 1.5, 1.5], index=idx)
    assert pol._changed_on((lo, pd.Timestamp("2026-01-07")), (up, pd.Timestamp("2026-01-07"))) == "2026-01-06"


@nd.needs("data/policy/fed.csv", "data/policy/boe.csv", "data/policy/ecb.csv", "data/policy/boj.csv")
@pytest.mark.parametrize("country, changed", [("us", "2026-09-17"), ("uk", "2026-11-05"), ("de", "2026-09-16"),
                                              ("jp", "2026-09-24")])
def test_changed_on_from_the_stored_files(country, changed):
    j = client.get(f"/api/curves/policy-on/{country}?date=2026-11-20").json()
    assert j["changed_on"] == changed
    # the rate in force on the change date equals today's, and the day before differs (a real change)
    before = (pd.Timestamp(changed) - pd.Timedelta(days=1)).date().isoformat()
    b = client.get(f"/api/curves/policy-on/{country}?date={before}").json()
    level = lambda x: (x.get("lower"), x.get("upper"), x.get("value"))
    assert level(b) != level(j)


@nd.needs("data/policy/fed.csv")
def test_changed_on_earlier_eras():
    # Fed single target (before the range) and the effective rate before 1982
    assert client.get("/api/curves/policy-on/us?date=2005-06-15").json()["changed_on"] == "2005-05-03"
    early = client.get("/api/curves/policy-on/us?date=1970-06-15").json()
    assert early["label"].startswith("Effective") and early["changed_on"] <= "1970-06-15"


def test_overlay_wiring_and_the_unchanged_cpi_rule():
    curves = (JS / "curves.js").read_text(encoding="utf-8")
    assert "pinOverlayLayers(drawnPins, perDate" in curves   # decision 90(4): only pins actually drawn and "cpiLine(c.country, state.cpiMode, macro)" in curves
    assert "realOverlay(c.country, curve, cachedJson)" in curves and "ovCache.clear()" in curves
    assert "mapLimit([...new Set(ovPaths)].filter((x) => !ovCache.has(x)), PIN_FETCH_LIMIT, cachedJson)" in curves
    charts = (JS / "charts.js").read_text(encoding="utf-8")
    assert "policyList(opts.policy)" in charts and 'data-pin-overlay="policy"' in charts and "opts.pinDates" in charts
    # The CPI-as-of rule is the page date's (decision 34): as known on the date unless "revised" is chosen, else revised
    macro = (JS / "curves_macro.js").read_text(encoding="utf-8")
    assert 'if (mode !== "revised" && r.as_known) {' in macro
    assert "return { value: r.revised.value, label: `CPI y/y ${r.reference_period}, revised${why}`, stale:" in macro
    spread = (JS / "curves_spread.js").read_text(encoding="utf-8")
    assert "spreadColumns(show, size)" in spread and "if (gen !== generation) return;" in spread
    assert 'id="cv-ovd"' in (PROJECT_ROOT / "static" / "curves.html").read_text(encoding="utf-8")
