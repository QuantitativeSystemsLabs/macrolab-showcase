"""Decision 93: the visual grammar of curve charts (93(1)-(4); pure functions Node-tested in
tests/js/decision93.test.mjs) and the period-selection answers (93(5)). Here: the wiring, and no style literals outside
chart_core's CURVE_STYLE in the curve-chart builders."""

import re

from macrolab import tearsheet as ts
from macrolab.series import PROJECT_ROOT

JS = PROJECT_ROOT / "static" / "js"


def read(name):
    return (JS / name).read_text(encoding="utf-8")


def test_curve_charts_take_every_stroke_from_the_style_table():
    charts = read("charts.js")
    start, stop = charts.index("export function curveChart"), charts.index("// Time chart: one series against date")
    curve = charts[start:stop]
    assert "styleOf(s.kind)" in curve and "strokeCss(CURVE_STYLE.cpi" in curve and "CURVE_STYLE.policyBand" in curve
    assert not re.search(r"stroke-dasharray:\s*[0-9]", curve)          # no dash literal in the curve chart
    for name in ("curves.js", "curves_compare.js", "curves_breakeven.js"):
        src = read(name)
        assert not re.search(r'dash:\s*"[0-9]', src), name                    # builders carry no dash literals
        assert not re.search(r"stroke-dasharray:\s*[0-9]", src), name
    assert "PIN_DASHES" not in read("chart_core.js") and "cmpPinDash" not in read("curves_compare.js")


def test_end_labels_and_legend_wiring():
    curves = read("curves.js")
    assert "dateTagger([curve.date" in curves and "curveLegend([" in curves and "legendHtml(legendModel)" in curves
    assert "end: { text: tagOf(pin.date), short: tagOf(pin.date), priority: 3 }" in curves
    assert "pinOverlayLayers(drawnPins, perDate, { policy: state.policy, cpi: state.cpi, real: state.real }, c.country, ovDates, tagOf)" in curves
    assert "marker: cmpMarker(p.slot)" in read("curves_compare.js")
    assert "placeEndLabels(list" in read("charts.js")


def test_period_selection_answers_unchanged():
    # 93(5): the 12-observation minimum stays; the daily matrix shows only the period's months; switching view keeps
    # the period; a link with a series and no period opens the full history.
    assert ts.MIN_WINDOW_N == 12
    main = read("main.js")
    assert "if (state.from || state.to) {" in main and 'state.from.slice(0, 7)' in main
    assert 'out.window = out.from || out.to ? null : p.get("window") || (out.slug ? "full" : "latest");' in read("period_core.js")
