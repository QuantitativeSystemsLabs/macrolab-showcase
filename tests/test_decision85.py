"""Decision 85: signed zero everywhere a signed pp or bp difference is printed (85(3)) and the page wiring of L2-8
step 3, the hover card (84(4)). The row logic itself is tested in Node (tests/js/hover.test.mjs)."""

import re

from macrolab.curves_slopes import _bp, fmt_signed
from macrolab.series import PROJECT_ROOT

JS = PROJECT_ROOT / "static" / "js"


def test_python_twin_of_fmt_signed():
    assert fmt_signed(0.4) == "0 bp" and fmt_signed(-0.4) == "0 bp" and fmt_signed(-0.0) == "0 bp"
    assert fmt_signed(0.5) == "+1 bp" and fmt_signed(-0.5) == "−1 bp" and fmt_signed(-4.97, 2) == "−4.97 bp"
    assert _bp(0.2) == "0 bp" and "±" not in _bp(0.0)


def test_every_signed_difference_uses_the_formatter():
    uses = {"matrix.js": 'fmtSigned(diff, 2, "pp")', "curves_breakeven.js": 'fmtSigned(pp * 100, 0, "bp")',
            "curves_compare.js": 'fmtSigned(v, digits, "bp")', "curves_history.js": 'fmtSigned(change, 0, "bp")',
            "curves_macro.js": 'fmtSigned(v, 2, "pp")', "curves_slopes.js": 'fmtSigned(v, 2, "bp")'}
    for name, call in uses.items():
        text = (JS / name).read_text(encoding="utf-8")
        assert call in text, name
        assert not re.search(r'[>]=? ?0 \? "\+" : "[−-]"', text), name                     # the old sign rules are gone
    assert '"±"' not in (JS / "curves_slopes.js").read_text(encoding="utf-8")


def test_hover_card_wiring():
    charts = (JS / "charts.js").read_text(encoding="utf-8")
    # decision 107(10): the comparison chart passes interp and rank options; country charts keep the plain rows
    assert "for (const r of hoverRows(series, yrs" in charts and '<b class="hv-none">—</b>' in charts
    assert "hv-sep" in charts and "hv-compact" in charts
    curves = (JS / "curves.js").read_text(encoding="utf-8")
    assert "pinDate: pin.date" in curves and "hoverLabel:" in curves
    cmp = (JS / "curves_compare.js").read_text(encoding="utf-8")
    assert "hoverLabel: `${SHORT[c.country]} · ${p.date}" in cmp and "pinDate: p.date, country: c.country" in cmp
