"""Decision 91: links reproduce the sender's view (91(1)), the no-stash working rule (91(5)) and L2-8 step 9, the side
panel (91(6)). The pure builders are Node-tested (tests/js/decision91.test.mjs); here: wiring, and the panel's values
against the macro panel's for one country on two dates (the real API answers run through panel_core in Node)."""

import json
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient

from macrolab.app import app
from macrolab.series import PROJECT_ROOT
import needs as nd                                  # decision 214(1): skip without what a test reads
# Decision 124(2): how this file stays revision-proof against publishers' revisions.
REVISION_WINDOW = "the page's numbers are compared with the same API answer, never with a fixed value"

client = TestClient(app)
STATIC = PROJECT_ROOT / "static"
NODE = shutil.which("node")


def read(rel):
    return (STATIC / rel).read_text(encoding="utf-8")


def test_links_use_defaults_not_local_storage():
    curves = read("js/curves.js")
    assert "initialSettings(location.search" in curves and "hidden = new Set(start.hide);" in curves
    assert 'if (isLink) prefs.basis = urlState.basis || "native";' in read("js/curves_slopes.js")
    assert "export const isLink" in read("js/url_state.js")


@nd.needs("CLAUDE.md", "docs/MacroLab_BUILD_SPEC.md")
def test_working_rule_recorded():
    rule = "never `git stash` (or otherwise set aside) uncommitted"
    assert rule in (PROJECT_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    assert "Never `git stash` (or otherwise set aside) uncommitted work" in (PROJECT_ROOT / "docs" / "MacroLab_BUILD_SPEC.md").read_text(encoding="utf-8")


def test_panel_wiring():
    html = read("curves.html")
    assert 'id="cv-panel"' in html and "<summary>Upcoming and latest</summary>" in html
    panel = read("js/curves_panel.js")
    assert "PANEL_BREAKPOINT = 1440" in panel and "macroPanel(c.code)" in panel and "upcomingEvents(cal.events, Date.now())" in panel
    assert "Readings follow the page date; events follow today." in panel and "/calendar?week=" in panel
    assert "renderPanel(day, cachedJson)" in read("js/curves.js")
    css = read("css/curves.css")
    assert "@media (min-width: 1440px)" in css and "body.cv-wide-panel .cv-panel { position: fixed;" in css
    cal = read("js/calendar.js")
    # decision 96: the anchor handling now also opens #auction-<cusip>-<date>
    # decision 99: the hash is decoded (guarded) before the match
    assert "`day-${d}`" in cal and "/^(day|auction)-/.test(hash)" in cal and "decodeURIComponent(location.hash.slice(1))" in cal


@pytest.mark.skipif(NODE is None, reason="Node.js not on PATH")
@pytest.mark.parametrize("country, date", [("us", "2026-11-20"), ("us", "2023-06-13"), ("jp", "2026-11-20"), ("de", "2023-06-13")])
def test_panel_values_equal_the_macro_panel(tmp_path, country, date):
    nd.require(f"data/macro/{country}/", "data/policy/")                       # decision 214(1)
    panel = client.get(f"/api/curves/macro/{country}?date={date}").json()
    src = tmp_path / "panel.json"
    src.write_text(json.dumps(panel), encoding="utf-8")
    core = (STATIC / "js" / "panel_core.js").as_uri()
    script = (f"import {{ readingRows }} from '{core}'; import fs from 'node:fs';"
              f"const p = JSON.parse(fs.readFileSync({json.dumps(str(src))}, 'utf8'));"
              "console.log(JSON.stringify(readingRows(p, null)));")
    out = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    rows = {r["key"]: r for r in json.loads(out.stdout)}
    for r in panel["rows"]:
        if r["key"] not in ("cpi", "core_cpi", "unemployment", "gdp"):
            continue
        a = r.get("as_known")
        got = rows[r["key"]]
        if a:                                  # the as-known value and period, exactly as the macro panel holds them
            assert (got["value"], got["period"]) == (a["value"], a["reference_period"])
            assert got["stale"] == bool(a.get("stale") or (r.get("overlay_stale") or {}).get("as_known"))
        elif r.get("stale_as_known"):
            assert got["value"] == r["stale_as_known"]["value"] and got["stale"] is True
        else:
            assert got["value"] == r["revised"]["value"] and got["note"] == "revised only"
    if country == "jp" and date == "2026-11-20":
        assert rows["cpi"]["note"] == "stale, last 2021-06" and "core_cpi" not in rows
    if country == "us" and date == "2026-11-20":
        assert round(rows["cpi"]["value"], 2) == 3.72 and rows["cpi"]["period"] == "2026-09"
