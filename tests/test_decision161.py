"""Decision 161: the CTA trend card's readability (its own closed drawer, sector cells, alignment words, "How to read"
lines from the constants, the chart's sentence) and the readability pass over /factors. Text and layout only."""

import re

import pytest

from macrolab import cta_trend as ct
from macrolab.series import PROJECT_ROOT

HTML = (PROJECT_ROOT / "static" / "factors.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("values, text", [
    ([0.1, 0.2, 0.3], "3 of 3 long"),
    ([-0.1, -0.2, -0.3], "3 of 3 short"),
    ([0.1, -0.2, -0.3], "1 long, 2 short"),
    ([0.1, 0.2, -0.3], "2 long, 1 short"),
    ([0.1, 0.0, -0.3], "1 long, 1 short, 1 flat"),
    ([0.0, -0.1, -0.2], "2 short, 1 flat"),
    ([None, None, None], "—"),
])
def test_alignment_words(values, text):
    a = ct.alignment(values)
    assert a["text"] == text
    assert not a["text"].startswith(("+", "−"))                   # the words carry the sign


def test_alignment_fields_unchanged():
    assert ct.alignment([0.1, -0.2, -0.3]) == {"long": 1, "short": 2, "n": 3, "text": "1 long, 2 short"}


def test_sector_cell_and_hover_in_the_payload(monkeypatch):
    fams = [{"key": "ES", "composite": -0.2, "alignment": ct.alignment([0.1, -0.2, -0.3])},
            {"key": "NQ", "composite": -0.3, "alignment": ct.alignment([-0.1, -0.2, -0.3])}]
    m = {"families": fams, "sectors": ct.sector_rows(fams)}
    assert ct.SECTOR_CELL == "·"
    assert ct.SECTOR_CELL_TITLE == "sector rows summarise the families below: the mean of their composites"
    eq = next(s for s in m["sectors"] if s["sector"] == "Equity")
    assert eq["alignment"] == "short" and eq["count"] == 2          # the page reads "short (mean of 2)"


def test_how_to_read_follows_the_constants(monkeypatch):
    base = ct.how_to_read_table()
    assert "clipped at ±2 and divided by 2" in base[2]
    assert "the last 21, 63 and 252 stored rows" in base[0]
    assert r"\( z = R / (\hat\sigma\sqrt{k/252}) \)" in base[2]   # at most one formula, as inline TeX
    monkeypatch.setattr(ct, "CLIP", 3.0)
    monkeypatch.setattr(ct, "REF_VOL", 0.15)
    t = ct.how_to_read_table()
    assert "clipped at ±3 and divided by 3" in t[2] and "15% reference weight" in t[4]
    assert "composite × 15% / σ̂" in ct.how_to_read_triggers()[1]
    monkeypatch.setattr(ct, "VOL_CHANGE_DAYS", 10)
    tr = ct.how_to_read_triggers()
    assert tr[2].startswith("Vol-driven change, 10 days (%): σ̂ 10 rows ago over σ̂ now, minus 1")
    assert ct.trigger_headers()[3] == "Vol-driven change, 10 days (%)"


def test_triggers_lines_quote_the_columns_as_shown():
    hd, lines = ct.trigger_headers(), ct.how_to_read_triggers()
    for h, line in zip(hd[1:4], lines[:3]):
        assert line.startswith(h + ":")
    assert lines[3].startswith("Flips 1M / 3M / 12M if next return is:")
    assert "volatility has fallen" in lines[2] and "adding exposure" in lines[2]       # the sign in words
    assert ct.ROLL_LABEL in lines[4] and "if no roll tomorrow" in lines[3]


def test_composite_example_is_the_mixed_family_nearest_zero():
    fams = [{"key": "TN", "composite": -0.148, "alignment": {"long": 1, "short": 2}},
            {"key": "CL", "composite": 0.0997, "alignment": {"long": 2, "short": 1}},
            {"key": "6E", "composite": -0.01, "alignment": {"long": 0, "short": 3}}]
    assert ct.how_to_read_table(fams)[2].endswith("composite near zero (CL today).")
    assert ct.how_to_read_table([])[2].endswith("composite near zero.")


def test_chart_texts_name_the_members_from_sectors(monkeypatch):
    t = ct.chart_texts()
    assert t["lead"] == "Cumulative return of"                    # 162(2): the short visible line
    assert t["series"]["Rates"] == "Rates: the trend rule on ZT, ZF, ZN, TN, ZB and UB only"
    assert "each of the 12 futures" in t["headline_detail"] and "before trading and roll costs" in t["headline_detail"]
    assert "(the 6 Treasuries then dominate)" in t["series"]["TSMOM_IE"]
    monkeypatch.setattr(ct, "SECTORS", {**ct.SECTORS, "Rates": ["ZN", "ZB"]})
    assert ct.chart_texts()["series"]["Rates"] == "Rates: the trend rule on ZN and ZB only"


def test_monitor_carries_the_texts():
    m = ct.monitor()
    for k in ("how_to_read", "trigger_headers", "chart_text", "sector_cell", "sector_cell_title"):
        assert k in m
    assert set(m["how_to_read"]) == {"table", "triggers", "chart"}


def test_trend_is_its_own_drawer_closed_by_default():
    sec = HTML[HTML.index('<section id="trend"'):HTML.index('<section id="data"')]
    assert re.search(r'<details class="fx-drawer" data-section="trend">', sec)
    assert 'id="fx-st-trend"' in sec and '<a href="#trend">' in HTML
    regime = HTML[HTML.index('<section id="regime"'):HTML.index('<section id="trend"')]
    assert 'id="fx-trend"' not in regime


def test_every_how_to_read_drawer_is_closed():
    drawers = re.findall(r"<details([^>]*)><summary>How to read[^<]*</summary>", HTML)
    assert len(drawers) >= 6                     # trend table, triggers, chart, hypothetical, book exposure, stress mode
    assert all(" open" not in d for d in drawers)
    assert not re.search(r"<details[^>]*\bopen\b", HTML)


def test_one_visible_lead_per_section():
    for sid in ("book", "risk", "exposures", "geometry", "regime", "trend", "data"):
        end = HTML.index("</section>", HTML.index(f'<section id="{sid}"'))
        assert 'class="caption fx-lead"' in HTML[HTML.index(f'<section id="{sid}"'):end], sid
    for lead in re.findall(r'<p class="caption fx-lead"[^>]*>([^<]+)</p>', HTML):
        assert len(" ".join(lead.split()).split()) <= 25, lead
