"""Decision 115(2)-(3): the expiry and roll table (macrolab/futures_calendar.py, futures_calendar.json).

Every expected date is worked by hand in the comments, on the US federal + Good Friday calendar (115(3))."""

import datetime as dt

import pytest

from macrolab import futures_calendar as fc

D = dt.date


def test_es_and_nq_december_2026():
    # 3rd Friday of December 2026: Fridays are 4, 11, 18 Dec -> Fri 18 Dec 2026.
    assert fc.last_trade_date("ES", 2026, 12) == D(2026, 12, 18)
    assert fc.last_trade_date("NQ", 2026, 12) == D(2026, 12, 18)
    assert fc.guard_date("ES", 2026, 12) is None and fc.guard_date("NQ", 2026, 12) is None     # financially settled


def test_cl_january_2027_from_a_holiday_25th():
    # Month before the contract month: December 2026. Fri 25 Dec 2026 is Christmas, not a business day, so the
    # 4-business-day rule: Thu 24 (1), Wed 23 (2), Tue 22 (3), Mon 21 (4) -> Mon 21 Dec 2026.
    assert fc.last_trade_date("CL", 2027, 1) == D(2026, 12, 21)
    # CL Dec 2026: month before is November; Wed 25 Nov 2026 is a business day (Thanksgiving is Thu 26), so 3 before:
    # Tue 24 (1), Mon 23 (2), Fri 20 (3) -> Fri 20 Nov 2026.
    assert fc.last_trade_date("CL", 2026, 12) == D(2026, 11, 20)
    # CL Nov 2026: Sun 25 Oct 2026 is not a business day, so 4 before: Fri 23 (1), Thu 22 (2), Wed 21 (3), Tue 20 (4).
    assert fc.last_trade_date("CL", 2026, 11) == D(2026, 10, 20)
    # CL Jan 2026: Thu 25 Dec 2025 is Christmas -> 4 before: Wed 24 (1), Tue 23 (2), Mon 22 (3), Fri 19 (4).
    assert fc.last_trade_date("CL", 2026, 1) == D(2025, 12, 19)
    # A business-day 25th: CL Mar 2026, Wed 25 Feb 2026:
    # 3 before: Tue 24 (1), Mon 23 (2), Fri 20 (3) -> Fri 20 Feb 2026.
    assert fc.last_trade_date("CL", 2026, 3) == D(2026, 2, 20)
    assert fc.guard_date("CL", 2026, 3) == ("on_or_before_last_trade", D(2026, 2, 20))


def test_gc_february_2027():
    # Business days at the end of Feb 2027: Fri 26 (last), Thu 25 (2nd last), Wed 24 (3rd last) -> Wed 24 Feb 2027.
    assert fc.last_trade_date("GC", 2027, 2) == D(2027, 2, 24)
    # First position day: 1st business day of Feb 2027 is Mon 1 Feb; 2 before: Fri 29 Jan (1), Thu 28 Jan (2).
    assert fc.first_position_date("GC", 2027, 2) == D(2027, 1, 28)
    assert fc.guard_date("GC", 2027, 2) == ("before_first_position_day", D(2027, 1, 28))


def test_6e_and_6b_december_2026():
    # 3rd Wednesday of Dec 2026: Wednesdays 2, 9, 16 -> 16 Dec; 2 business days before: Tue 15 (1), Mon 14 (2).
    assert fc.last_trade_date("6E", 2026, 12) == D(2026, 12, 14)
    assert fc.last_trade_date("6B", 2026, 12) == D(2026, 12, 14)


def test_zn_december_2026():
    # Last business day of Dec 2026: Thu 31 Dec. 7 before: Wed 30 (1), Tue 29 (2), Mon 28 (3), [Fri 25 Christmas],
    # Thu 24 (4), Wed 23 (5), Tue 22 (6), Mon 21 (7) -> Mon 21 Dec 2026.
    for root in ("ZN", "TN", "ZB", "UB"):
        assert fc.last_trade_date(root, 2026, 12) == D(2026, 12, 21), root


def test_zt_december_2026():
    # The last business day of December 2026: Thu 31 Dec 2026.
    assert fc.last_trade_date("ZT", 2026, 12) == D(2026, 12, 31)
    assert fc.last_trade_date("ZF", 2026, 12) == D(2026, 12, 31)


def test_first_position_day_zn_march_2027():
    # 1st business day of March 2027: Mon 1 Mar. 2 before: Fri 26 Feb (1), Thu 25 Feb (2) -> Thu 25 Feb 2027.
    assert fc.first_position_date("ZN", 2027, 3) == D(2027, 2, 25)
    assert fc.guard_date("ZT", 2027, 3) == ("before_first_position_day", D(2027, 2, 25))


def test_a_good_friday_crossing():
    # Good Friday 2027 is Fri 26 Mar. ZN Mar 2027: last business day Wed 31 Mar; 7 before: Tue 30 (1), Mon 29 (2),
    # [Fri 26 Good Friday], Thu 25 (3), Wed 24 (4), Tue 23 (5), Mon 22 (6), Fri 19 (7) -> Fri 19 Mar 2027
    # (Mon 22 Mar without Good Friday).
    assert D(2027, 3, 26) in fc.holidays(2027) and not fc.is_business_day(D(2027, 3, 26))
    assert fc.last_trade_date("ZN", 2027, 3) == D(2027, 3, 19)


@pytest.mark.parametrize("root", sorted(fc.ROOTS))
def test_rule_text_matches_the_cited_source_string(root):
    r = fc.ROOTS[root]
    assert r["last_trade_text"] == fc.RULE_TEXT[r["last_trade_rule"]]          # no drift between code and citation
    assert r["guard"] in fc.GUARD_KINDS and r["source"].startswith(("CME", "CBOT", "COMEX"))
    assert (r["guard"] == "none") == (r["delivery"] == "financially settled")


def test_guard_semantics_and_days_past():
    # Before the first position day: the old contract's last day must be strictly earlier.
    g = D(2027, 1, 28)
    assert fc.guard_ok("before_first_position_day", g, D(2027, 1, 27))
    assert not fc.guard_ok("before_first_position_day", g, g)
    assert fc.days_past(g, g, "before_first_position_day") == 1                    # held on the first position day
    assert fc.days_past(g, D(2027, 2, 2), "before_first_position_day") == 4        # 28 Jan, 29, 1 Feb, 2 Feb
    # On or before the last trade day.
    assert fc.guard_ok("on_or_before_last_trade", D(2026, 12, 14), D(2026, 12, 14))
    assert fc.days_past(D(2026, 12, 14), D(2026, 12, 16), "on_or_before_last_trade") == 2


def test_contract_for_and_micro_mapping():
    assert fc.family("MGC") == "GC" and fc.family("M6B") == "6B" and fc.family("ZN") == "ZN"
    with pytest.raises(fc.UnknownRoot):
        fc.family("BTC")                                                           # dropped (113(2)(a))
    assert fc.contract_for("ES", D(2026, 12, 18)) == (2026, 12)
    assert fc.contract_for("ES", D(2026, 12, 19)) == (2027, 3)
    assert fc.contract_for("MGC", D(2026, 11, 25)) == (2026, 12)                   # GC's active months
    assert fc.contract_months("GC") == [2, 4, 6, 8, 10, 12]
    with pytest.raises(ValueError):
        fc.last_trade_date("ES", 2026, 11)                                         # not a listed month
