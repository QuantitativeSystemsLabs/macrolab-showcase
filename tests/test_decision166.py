"""Decision 166: (C) the calendar's new links and their reference rule; the one clock hook of (A). Parts (A)'s committed
state fixture and (B)'s own book were removed with RiskVector's state file (AI Systems register 13.58, the decouple
brief)."""

import datetime as dt
import json
from pathlib import Path

import pytest

from macrolab import calendar_link as cl

ROOT = Path(__file__).resolve().parents[1]


def test_today_is_one_hook():
    for name in ("risk.py", "exposure.py"):
        text = (ROOT / "macrolab" / name).read_text(encoding="utf-8")
        assert "datetime.now(NY).date()" not in text.replace("return dt.datetime.now(NY).date()", "")
        assert "now(risk.NY)" not in text


# ---- C: the calendar's links ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("day, period", [("2026-12-02", "2026-10"), ("2026-10-30", "2026-09"), ("2026-04-01", "2026-02"),
                                         ("2026-04-30", "2026-03"), ("2026-02-27", "2026-01")])
def test_month_ended_27_days_before(day, period):
    assert str(cl.reference_period("month ended 27+ days before", dt.date.fromisoformat(day))) == period


def test_the_new_links_are_in_the_table():
    t = json.loads((ROOT / "macrolab" / "calendar_map.json").read_text(encoding="utf-8"))["entries"]
    by = {(e["currency"], e["title"]): e for e in t}
    assert by[("USD", "Unemployment Rate")]["series"] == "fred:UNRATE"
    assert by[("EUR", "CPI Flash Estimate y/y")]["series"].endswith(":TOTAL:FLS")
    assert by[("EUR", "Core CPI Flash Estimate y/y")]["series"].endswith(":TOT_X_NRG_FOOD:FLS")
    assert by[("EUR", "Unemployment Rate")]["ref_lag"] == "month ended 27+ days before"
    assert by[("JPY", "Unemployment Rate")]["kind"] == "related"
    for missing in (("EUR", "German Prelim CPI m/m"), ("USD", "Non-Farm Employment Change"),
                    ("USD", "Average Hourly Earnings m/m")):
        assert missing not in by
