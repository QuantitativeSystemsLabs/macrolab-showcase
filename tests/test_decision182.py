"""Decision 182 (brief l3-rolling, Part A): rolling 12-month windows holding an estimated month are marked."""
from __future__ import annotations

import pytest

from macrolab import series as sr, stats, tearsheet as ts


def months(first_year, n):
    return [f"{first_year + i // 12}-{i % 12 + 1:02d}" for i in range(n)]


def test_an_estimated_month_marks_exactly_its_windows():
    m = months(2018, 30)
    w = stats.mark_estimated(stats.rolling_compound(m, [0.01] * 30, 12), ["2019-03"])
    marked = [x["end"] for x in w if x["estimated"]]
    assert marked == m[14:26] and len(marked) == 12                    # ends 2019-03 to 2020-02: the 12 windows
    assert all(x["estimated_months"] == (["2019-03"] if x["estimated"] else []) for x in w)


def test_at_the_series_end_fewer_windows_are_marked_and_the_latest_carries_it():
    m = months(2018, 30)
    w = stats.mark_estimated(stats.rolling_compound(m, [0.01] * 30, 12), [m[-1]])
    assert [x["end"] for x in w if x["estimated"]] == [m[-1]]          # only the last window holds the last month
    s = stats.rolling_summary(w)
    assert s["latest"]["estimated_months"] == [m[-1]]


def test_no_estimated_periods_marks_nothing():
    w = stats.mark_estimated(stats.rolling_compound(months(2018, 20), [0.01] * 20, 12), [])
    assert not any(x["estimated"] for x in w)
    assert stats.rolling_summary(w)["latest"]["estimated_months"] == []


@pytest.mark.parametrize("slug", ["bh-macro-usd", "aqmix"])
def test_as_served(slug):
    if not sr.exists(slug):
        pytest.skip(f"{slug} not built on this machine")
    r = ts.tearsheet(slug, view="monthly")["rolling12"]
    est = list(sr.load(slug).get("estimated_periods") or [])
    assert r["estimated_periods"] == est
    for w in r["windows"]:
        assert w["estimated"] == any(w["start"] <= m <= w["end"] for m in est)
    if est:
        assert r["windows"][-1]["estimated"] and r["summary"]["latest"]["estimated_months"] == [m for m in est
                                                                                              if m <= r["dates"][-1]]
    else:
        assert not any(w["estimated"] for w in r["windows"])
