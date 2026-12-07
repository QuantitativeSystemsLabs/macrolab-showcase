"""Decision 90: the address with defaults left out (90(1)-(3)), pin = page date (90(4)), "Overlays for:" dates (90(5)),
readable chart text (90(6)), S / M / L on every chart (90(7)), spread columns by size (90(8)) and the y-axis bounds
(90(9)). The pure functions are Node-tested (tests/js/decision90.test.mjs); this file checks the wiring."""

import re

from macrolab.series import PROJECT_ROOT

STATIC = PROJECT_ROOT / "static"
JS = STATIC / "js"


def read(rel):
    return (STATIC / rel).read_text(encoding="utf-8")


def test_address_wiring():
    curves = read("js/curves.js")
    assert 'provide("date", () => (dateChosen ? $("cv-date").value : undefined))' in curves
    assert "dateChosen = true;" in curves and 'provide("cpi", () => state.cpiMode)' in curves
    assert 'provide("ovd", () => ovDates)' in curves and "cpiMode: start.cpiMode" in curves   # decision 91(1): via initialSettings
    assert 'provide("pinov"' not in curves                         # no longer written (old links still read)
    assert "initCompare(urlState.date ? $(\"cv-date\").value : null)" in curves   # 90(3): the comparison follows


def test_pin_equal_to_page_date_and_overlay_dates():
    curves = read("js/curves.js")
    assert "return p && pin.date !== day && p.date !== curve.date;" in curves
    assert "= page date" in curves and '"This date is already pinned (it is the page date)"' in curves
    assert "pinLabel(pin.date, p.date)" in curves and 'id="cv-ovd"' in read("curves.html")
    assert "pinOverlayLayers(drawnPins, perDate" in curves and "ovDates)" in curves
    assert "pinsToo" not in curves and "cv-pins-too" not in read("curves.html")


def test_one_chart_text_style():
    css = read("css/tearsheet.css")
    assert "--chart-ink: #4A443F;" in css and "--chart-halo: #F5F3F0;" in css and "paint-order: stroke" in css
    # no chart text left in the muted grey (2.67:1 against the page)
    for name in ("css/tearsheet.css", "css/curves.css"):
        text = read(name)
        for rule in re.findall(r"[^{}]*\b(?:tick|axis-label|policy-label|hline-label|splice-label)\b[^{]*\{[^}]*\}", text):
            assert "fill: var(--muted)" not in rule, rule.strip()
    charts = read("js/charts.js")
    assert "endLabel(" in charts and "placeEndLabels(list" in charts      # decision 93(2): end labels
    assert 'class="hline-label" style="fill' not in charts           # the CPI label is no longer drawn in the line colour


def test_sizes_on_every_chart():
    for name, key in (("curves.js", 'controlsHtml(c.country, "cv", { y: true, x: true })'),           # 137: + x
                      ("curves_compare.js", 'controlsHtml("cmp", "wide", { y: true, x: true })'),
                      ("curves_compare.js", 'controlsHtml(ck, "tile", { y: true })'), ("curves_policy.js", '"grid", { y: true }'),
                      ("curves_breakeven.js", '"grid", { y: true }'), ("curves_slopes.js", '"grid", { y: true }'),
                      ("curves_history.js", '"grid", { y: true }')):
        assert key in read(f"js/{name}"), (name, key)
    main = read("js/main.js")
    for fund in ("fund-growth", "fund-variance", "fund-dist", "fund-scatter", "fund-av", "fund-rolling"):
        assert f'"{fund}"' in main, fund
    controls = read("js/chart_controls.js")
    assert 'SIZE_KEY = "macrolab.chartSizes"' in controls and "try {" in controls
    # sizes are local preferences: never in the address
    core = read("js/chart_core.js")
    enc = core[core.index("export function encodeState"):core.index("export function decodeState")]
    assert "size" not in enc


def test_spread_columns_follow_the_card_size():
    spread = read("js/curves_spread.js")
    assert "spreadColumns(show, size)" in spread and "sizeOf(country)" in spread
    assert "word-break: keep-all" in read("css/curves.css")
    assert '(c) => chartSize(c, "cv")' in read("js/curves.js")


def test_y_bounds_wiring():
    charts = read("js/charts.js")
    assert charts.count("axisTicks(") == 4 and charts.count("opts.yBounds") == 4 and "plotClip(" in charts
    assert "clip-path" in read("js/bounds_svg.js")        # decision 92(5): the drawing helpers shared with /fund
    for name, key in (("curves.js", "yBounds: yBounds(d.country)"), ("curves_compare.js", 'yBounds: yBounds("cmp")'),
                      ("curves_history.js", "yBounds: yBounds(`hist-${code}`)"), ("curves_policy.js", "yBounds: yBounds(`pol-${d.bank}`)"),
                      ("curves_breakeven.js", "yBounds: yBounds(`be-${code}`)"), ("curves_slopes.js", "yBounds: yBounds(`sl-${key}`)")):
        assert key in read(f"js/{name}"), (name, key)
    assert 'provide("y"' in read("js/chart_controls.js")
