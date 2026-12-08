"""Decision 89: the page date's policy legend (89(1); Node-tested), stale CPI overlay lines by decision 43's one rule
(89(2)) and L2-8 step 7, the shareable state in the address (89(4); encoding Node-tested, wiring here)."""

import pytest
from fastapi.testclient import TestClient

from macrolab import macro_intl as mi
from macrolab.app import app
from macrolab.series import PROJECT_ROOT
import needs as nd                                  # decision 214(1): skip without what a test reads
# Decision 124(2): how this file stays revision-proof against publishers' revisions.
REVISION_WINDOW = 'periods and staleness flags only, no stored value (as-known periods come from vintages and editions, which are never revised)'

client = TestClient(app)
JS = PROJECT_ROOT / "static" / "js"


@pytest.mark.parametrize("period, freq, expected, lag, stale", [
    ("2026-09", "M", "2026-09", 0, False),      # the expected period on 2026-11-20 (conservative_period: two months back)
    ("2026-04", "M", "2026-09", 5, False),      # 5 months behind: fresh
    ("2026-03", "M", "2026-09", 6, True),       # 6 months behind: stale (at or above, decision 43)
    ("2021-06", "M", "2026-09", 63, True),      # Japan's OECD CPI
    ("2026-Q1", "Q", "2026-Q2", 3, False),      # 1 quarter behind
    ("2025-Q4", "Q", "2026-Q2", 6, True),       # 2 quarters behind: stale
])
def test_one_stale_rule(period, freq, expected, lag, stale):
    got = mi.stale_check(period, "2026-11-20", freq)
    assert (got["expected"], got["lag_months"], got["stale"]) == (expected, lag, stale)
    assert mi.stale_check(None, "2026-11-20", freq)["stale"] is False


def test_the_panels_use_the_shared_rule():
    for mod in ("macro_intl.py", "macro_uk.py", "macro_ea.py"):
        src = (PROJECT_ROOT / "macrolab" / mod).read_text(encoding="utf-8")
        assert "stale_check(" in src, mod
        assert "lag >= 6" not in src and "lag_months >= 6" not in src, mod


@pytest.mark.parametrize("country, stale", [("us", False), ("uk", False), ("de", False), ("ea", False), ("jp", True)])
def test_cpi_overlay_flags_on_the_page_date(country, stale):
    nd.require(f"data/macro/{country}/")                       # decision 214(1)
    j = client.get(f"/api/curves/macro/{country}?date=2026-11-20").json()
    cpi = next(r for r in j["rows"] if r["key"] == "cpi")
    flags = cpi["overlay_stale"]
    assert flags["as_known"] is stale and flags["revised"] is stale and flags["expected"] == "2026-09"
    if country == "jp":
        assert flags["as_known_period"] == "2021-06"
    if country == "us":        # BLS: no October 2026 12-month change (no October 2025 collection), so September shows
        assert flags["as_known_period"] == "2026-09"


def test_stale_lines_wiring():
    macro = (JS / "curves_macro.js").read_text(encoding="utf-8")
    assert "stale: Boolean(os.as_known)" in macro and "stale: Boolean(os.revised)" in macro
    curves = (JS / "curves.js").read_text(encoding="utf-8")
    assert "cpiPage && !cpiPage.stale" in curves and "staleCpiNote(cpiPage)" in curves and "policyLegend(policy)" in curves
    assert "notes: d.notes" in curves
    assert "opts.notes" in (JS / "charts.js").read_text(encoding="utf-8")


def test_url_state_wiring():
    url = (JS / "url_state.js").read_text(encoding="utf-8")
    assert "history.replaceState(history.state" in url and "location.hash" in url
    assert "navigator.clipboard" in url and "alert(" not in url and "prompt(" not in url and "confirm(" not in url
    curves = (JS / "curves.js").read_text(encoding="utf-8")
    for item in ('provide("date"', 'provide("pins"', 'provide("ov"', 'provide("ovd"', 'provide("hide"', "startUrlSync()",
                 "initialSettings(location.search", "urlState.ovd", "hidden = new Set(start.hide)"):   # decision 90(5): ovd replaces pinov
        assert item in curves, item
    assert 'provide("cmp"' in (JS / "curves_compare.js").read_text(encoding="utf-8")
    assert 'provide("basis"' in (JS / "curves_slopes.js").read_text(encoding="utf-8")
    assert 'provide("pairs"' in (JS / "curves_spread.js").read_text(encoding="utf-8")
    html = (PROJECT_ROOT / "static" / "curves.html").read_text(encoding="utf-8")
    assert 'id="cv-copy"' in html and 'id="cv-copy-field"' in html and 'role="status"' in html
    # not in the address (89(4)): chart size, Show levels, open disclosures
    core = (JS / "chart_core.js").read_text(encoding="utf-8")
    enc = core[core.index("export function encodeState"):core.index("export function decodeState")]
    for local in ("size", "levels", "disclosure"):
        assert local not in enc, local
