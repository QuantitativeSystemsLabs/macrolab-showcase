"""Decision 129: the Lab 2 page fixes. C1 every drawer on /curves closed on load, nothing remembered between visits, the
address may open one; C2 the readings button's label and hint; C3 the next-week calendar file answered HTTP 404 to the one
approved probe (26 Nov 2026), so only the page line is built and nothing requests that file."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "static"
NEXT = "Next week's events appear when the publisher posts them (usually at the weekend)."


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_c1_curves_drawers_closed_and_never_remembered():
    html = read("static/curves.html")
    assert not re.search(r"<details[^>]*\bopen\b", html)
    js = read("static/js/curves.js")
    assert "forgetOpenState();" in js and "initDisclosures(document, null);" in js
    assert "for (let n = target; n; n = n.parentElement)" in js                # the address opens the drawer it names
    assert 'id="macro-panel-${escapeHtml(country)}">' in read("static/js/curves_macro.js")      # closed, no "open"
    panel = read("static/js/curves_panel.js")
    body = panel[panel.index("export function initPanel"):]
    assert "let open = false;" in body and "readingsOpen(" not in body and "saveReadings(" not in body
    d = read("static/js/disclosure.js")
    assert "export function forgetOpenState()" in d and "if (!remember) return null;" in d


def test_c2_readings_label_and_hint():
    html = read("static/curves.html")
    assert "Readings for the page date ▸" in html
    assert "opens the latest readings as known on the page date" in html
    assert "Readings for the page date ◂" in read("static/js/curves_panel.js")


def test_c3_the_next_week_file_is_not_requested_and_the_page_says_when_it_comes():
    assert NEXT in read("static/js/calendar.js") and NEXT in read("static/js/curves_panel.js")
    for p in list((ROOT / "macrolab").rglob("*.py")) + list(STATIC.rglob("*.js")):
        assert "ff_calendar_nextweek" not in p.read_text(encoding="utf-8", errors="replace"), p
