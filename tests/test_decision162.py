"""Decision 162: text fixes from the audit of decision 161 (the roll yield kept; the chart's short visible line with the
full description in the drawer; δ derived from the centre of mass). No computed number moves."""

from macrolab import cta_trend as ct

# amended by decision 163, Part A: the 12 futures are named as our instrument book's
HEADLINE = ("Cumulative return of a trend factor built on the 12 futures in our instrument book: long what rose over 12 "
            "months, short what fell, equal risk per sector; before costs.")


def visible(show=()):
    """The visible line as the page builds it (factors_trend.chartSentence): lead, headline, then each selection."""
    t = ct.chart_texts()
    extra = [t["series"][k] for k in ("Equity", "Rates", "FX", "Commodities", "TSMOM_IE") if k in show]
    return f"{t['lead']} {t['series']['TSMOM']}" + (f"; beside it, {'; '.join(extra)}" if extra else "") + "."


def test_horizon_line_keeps_the_roll_yield():
    line = ct.how_to_read_table()[0]
    assert "the roll yield kept" in line and "rolls taken out" not in line
    assert ("the return of holding the front contract and rolling it (the price jump between contracts removed, the roll "
            "yield kept), not the front-month price change") in line
    assert line.endswith("; the arrow is its sign.")


def test_the_chart_line_is_short_and_the_detail_is_in_the_drawer():
    assert visible() == HEADLINE
    first = ct.how_to_read_chart()[0]
    assert first == f"The headline line: {ct.chart_texts()['headline_detail']}."
    assert "each of the 12 futures in our instrument book" in first and "long if its past 12-month return is positive" in first
    assert visible(("Rates",)) == HEADLINE[:-1] + "; beside it, Rates: the trend rule on ZT, ZF, ZN, TN, ZB and UB only."


def test_the_numbers_come_from_the_constants(monkeypatch):
    monkeypatch.setattr(ct, "FAMILIES", ct.FAMILIES[:10])
    assert ct.chart_texts()["series"]["TSMOM"].startswith("a trend factor built on the 10 futures")


def test_delta_derived_and_unchanged():
    assert ct.DELTA == 60 / 61
    assert ct.CENTRE_OF_MASS == 60
    assert ct.params()["centre_of_mass_days"] == 60 and ct.params()["delta"] == 60 / 61
