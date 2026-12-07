"""Decision 86: page wiring of the hover-card refinements (86(1)-(2)) and L2-8 step 4, comparison pins (86(3)). The pure
logic is tested in Node (tests/js/hover.test.mjs, tests/js/compare_pins.test.mjs)."""

from macrolab.series import PROJECT_ROOT

STATIC = PROJECT_ROOT / "static"


def test_one_cap_constant_and_no_hardcoded_cap_text():
    core = (STATIC / "js" / "chart_core.js").read_text(encoding="utf-8")
    assert "export const MAX_CMP_PINS = 3;" in core
    cmp = (STATIC / "js" / "curves_compare.js").read_text(encoding="utf-8")
    assert "const MAX_CMP_PINS" not in cmp and "PIN_DASH = [" not in cmp
    assert "`Up to ${MAX_CMP_PINS} pinned dates" in cmp and "`Up to ${MAX_CMP_PINS} comparison pins" in cmp
    html = (STATIC / "curves.html").read_text(encoding="utf-8")
    for text in (cmp, html):
        assert "Up to 2" not in text and "Up to 3" not in text
    assert 'id="cmp-pin-note"' in html


def test_comparison_pins_use_slots_cache_and_the_legend_builder():
    cmp = (STATIC / "js" / "curves_compare.js").read_text(encoding="utf-8")
    assert "addSlotPin(state.pins, state.compare.date, MAX_CMP_PINS)" in cmp
    assert "removePin(state.pins, b.dataset.cmpUnpin)" in cmp
    assert "mapLimit(missing, CMP_FETCH_LIMIT" in cmp and "!(d in state.pinData)" in cmp
    assert "cmpPinLegend(countries, pinned" in cmp and "marker: cmpMarker(p.slot)" in cmp     # decision 93(1)


def test_short_labels_only_in_the_card():
    curves = (STATIC / "js" / "curves.js").read_text(encoding="utf-8")
    assert 'hoverLabel: shortHoverLabel({ kind: "main"' in curves and 'kind: "overlay", shift: overlayKey' in curves
    assert "label: `${o.date} (${overlayKey} earlier)`" in curves                          # the legend keeps the full label
    be = (STATIC / "js" / "curves_breakeven.js").read_text(encoding="utf-8")
    assert 'shortHoverLabel({ kind: "breakeven", country })' in be
    charts = (STATIC / "js" / "charts.js").read_text(encoding="utf-8")
    assert 'shortHoverLabel({ kind: "policy"' in charts
