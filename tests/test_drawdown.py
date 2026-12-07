from datetime import date

import pytest

from macrolab import stats


def test_four_month_drawdown(four):
    res = stats.drawdowns(four["returns"])
    assert list(res.wealth) == pytest.approx([100, 110, 88, 92.4, 97.02])
    assert list(res.high_water_mark) == pytest.approx([100, 110, 110, 110, 110])
    assert list(res.drawdown) == pytest.approx([0, -0.2, -0.16, -0.118])
    assert res.max_drawdown == pytest.approx(four["expected"]["max_drawdown"]["value"])
    assert res.max_drawdown_index == 1
    e = four["expected"]["underwater"]
    assert res.longest_spell.periods == e["longest_periods"]
    assert res.longest_spell.ongoing is e["ongoing"]
    assert res.longest_spell.calendar_days is None  # no dates given


def test_two_spells_periods_and_calendar_time(hand):
    ex = hand["two_spells"]
    dates = [date.fromisoformat(d) for d in ex["dates"]]
    res = stats.drawdowns(ex["returns"], dates)
    assert list(res.wealth) == pytest.approx(ex["expected"]["wealth"])
    assert res.max_drawdown == pytest.approx(ex["expected"]["max_drawdown"])
    assert len(res.spells) == 2
    for got, want in zip(res.spells, ex["expected"]["spells"]):
        assert (got.start, got.end, got.periods, got.ongoing, got.calendar_days) == (
            want["start"], want["end"], want["periods"], want["ongoing"], want["calendar_days"]
        )
    # Deepest drawdown and longest spell are different spells.
    assert res.longest_spell is res.spells[1]
    assert res.spells[0].trough == pytest.approx(-0.10)


def test_first_period_loss_is_a_drawdown():
    # High-water mark includes the starting value W0 = 100.
    assert stats.max_drawdown([-0.05, 0.01]) == pytest.approx(-0.05)


def test_no_drawdown():
    res = stats.drawdowns([0.01, 0.02, 0.0])
    assert res.max_drawdown == 0.0
    assert res.spells == [] and res.longest_spell is None


def test_dates_length_must_match():
    with pytest.raises(ValueError):
        stats.drawdowns([0.01, 0.02], [date(2025, 1, 1)])
