"""Decision 107 (Anvith, 2026-11-25: "Yeah, let's go ahead and implement this."): display and layout fixes on /curves
and /calendar."""

import datetime as dt
import json
from pathlib import Path

from macrolab import curves as cv
from macrolab import update as up

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "static" / "js"


def _js(name):
    return (JS / name).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Part A
# ---------------------------------------------------------------------------

def test_a5_recheck_time_for_a_source_not_yet_published(tmp_path):
    """A source whose expected date is later than its stored date, checked after publication with nothing newer: the
    freshness entry carries the re-check time (last check + RECHECK_HOURS), or None when today's re-checks are used."""
    from macrolab import curves_fr as fr
    import pandas as pd
    curves = tmp_path / "curves"
    df = pd.DataFrame({"10Y": [3.0]}, index=pd.DatetimeIndex([pd.Timestamp("2026-11-24")], name="date"))
    cv.save_curve("fr", df, fr.meta("t"), curves)
    meta_p = cv.meta_path("fr", curves)
    m = json.loads(meta_p.read_text(encoding="utf-8"))
    m["last_update"] = {"checked_utc": "2026-11-25T11:31:00Z", "result": "no newer date"}
    meta_p.write_text(json.dumps(m), encoding="utf-8")
    now = dt.datetime(2026, 11, 25, 13, 0, tzinfo=dt.timezone.utc)
    env = up.Env(curves_dir=curves, policy_dir=tmp_path / "p", macro_dir=tmp_path / "m", uk_dir=tmp_path / "u",
                 ea_root=tmp_path / "ea", calendar_dir=tmp_path / "c", auctions_dir=tmp_path / "a",
                 log_dir=tmp_path / "logs", lock_path=tmp_path / "x.lock", now=lambda: now)
    f = next(x for x in up.freshness(env, now) if x["source"] == "fr_tec")
    assert f["status"] == "no newer date published"
    assert f["last_check_local"] == "2026-11-25 06:31" and f["recheck_after_local"] == "2026-11-25 09:31"


def test_a4_source_disclosures_carry_the_dot_and_the_line():
    assert 'data-fresh-dot="${freshKey}"' in _js("disclosure.js")
    for name, call in (("curves.js", 'sourceDisclosure("cv-source", c.country'),
                       ("curves_policy.js", 'sourceDisclosure("pol-source", d.bank'),
                       ("curves_breakeven.js", 'sourceDisclosure("be-source", c.fresh')):
        js = _js(name)
        assert call in js, name
        assert '<p class="cv-fresh" data-fresh="${' not in js, name                  # no line outside the disclosure
    html = (ROOT / "static" / "curves.html").read_text(encoding="utf-8")
    assert 'data-fresh-dot="ecb_irs"' in html


def test_a1_readings_toggle_and_a6_card_size_key():
    html = (ROOT / "static" / "curves.html").read_text(encoding="utf-8")
    assert 'id="cv-readings"' in html and "Readings for the page date ▸" in html          # label from 129 C2
    # V7 root cause: the euro-area spread card's size key held the tenor (spr-ea-aaa-10), so a tenor switch made a new key
    cmp = _js("curves_compare.js")
    assert 'multipleCard("ea-aaa", title' in cmp


def test_s6_charts_draw_at_the_container_width():
    charts = _js("charts.js")
    for fn in ("curveChart", "timeChart", "policyChart", "multiTimeChart"):
        assert f"frameSize(wrap, opts.width" in charts and f"=> {fn}(wrap" in charts, fn


# ---------------------------------------------------------------------------
# Part B
# ---------------------------------------------------------------------------

def test_b4_no_stale_country_counts():
    for p in list((ROOT / "static").rglob("*.js")) + list((ROOT / "static").rglob("*.html")) + list((ROOT / "macrolab").rglob("*.py")):
        if "vendor" in p.parts:
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        assert "all four countries" not in text and "four countries" not in text, p
    assert "each draws every country on that date" in _js("curves_compare.js")


def test_b3_country_colours_are_one_set():
    css = (ROOT / "static" / "css" / "curves.css").read_text(encoding="utf-8")
    for code, hexv in (("us", "#844C4C"), ("de", "#475000"), ("uk", "#35976B"), ("jp", "#AB7E3E"), ("fr", "#9A77BE"),
                       ("ea", "#0C4B8D")):
        assert f"--cv-{code}: {hexv}" in css, code


def test_b5_b1_comparison_options():
    cmp = _js("curves_compare.js")
    assert "compareHover: true" in cmp and "groupConversionRows(data.conversion_table)" in cmp
    assert 'marked "interp."' in cmp
