"""Decision 106(1) (Anvith, 2026-11-25, "confirmed all"): a bid deadline MacroLab has not read is "not stored", not
"not published"; derived from the join result at read time, never a usual time as a fallback."""

import pandas as pd

from macrolab import auctions_de as ad
from macrolab import curves_ea as ea

BILL = {"kind": "bubill", "status": "result", "quotation": "Yield", "auction_date": "2026-11-23", "tender_id": "X20260113",
        "security_id": "DE000BU0E394", "value_date": "2026-11-25", "maturity_date": "2027-03-17",
        "average_price": "99.14467", "average_yield": "2.773", "coupon_rate": "", "close_time_local": "",
        "announced_utc": "", "result_published_local": "2026-11-23 11:32 CET"}
AAA = pd.DataFrame({t: [2.7] for t in ea.TENORS}, index=pd.DatetimeIndex([pd.Timestamp("2026-11-23")]))


def label(row):
    return ad.compare(row, None, AAA)["label"]


def test_no_stored_announcement_reads_not_stored():
    assert ad.deadline_note(BILL) == "bid deadline not stored (tender announcement not read)"
    assert label(BILL) == ("ECB AAA curve of 2026-11-23 (end-of-day prices) vs auction (bid deadline not stored (tender "
                           "announcement not read); result published 11:32 CET)")


def test_announcement_read_without_bidding_period_reads_not_published():
    row = {**BILL, "announced_utc": "2026-11-20T09:00:00Z"}
    assert ad.deadline_note(row) == "bid deadline not published"
    assert "(bid deadline not published; result published 11:32 CET)" in label(row)
    assert ad.deadline_note({**BILL, "status": "announced"}) == "bid deadline not published"


def test_stored_deadline():
    row = {**BILL, "announced_utc": "2026-11-20T09:00:00Z", "close_time_local": "11:30 CET"}
    assert ad.deadline_note(row) == "bid deadline 11:30 CET"
    assert "(bid deadline 11:30 CET; result published 11:32 CET)" in label(row)


def test_writer_records_the_join_result():
    allot = pd.DataFrame([{**BILL, "close_time_note": ad.NOT_STORED_NOTE}])
    df, _ = ad.merge(None, allot)                                        # no announcement stored: "not stored"
    assert df.iloc[0]["close_time_note"] == "not stored (tender announcement not read)"
    ann = pd.DataFrame([{**BILL, "status": "announced", "tender_id": "X20260113", "average_price": "", "average_yield": "",
                         "announced_utc": "2026-11-20T09:00:00Z", "close_time_note": ad.TIME_NOTE}])
    stored, _ = ad.merge(None, ann)
    df2, _ = ad.merge(stored, allot)                                     # announcement read, no bidding period
    assert df2.iloc[0]["status"] == "result" and df2.iloc[0]["close_time_note"] == "time not published"
    timed = pd.DataFrame([{**BILL, "status": "announced", "average_price": "", "average_yield": "",
                           "announced_utc": "2026-11-20T09:00:00Z", "close_time_local": "11:30 CET"}])
    df3, _ = ad.merge(ad.merge(None, timed)[0], allot)
    assert df3.iloc[0]["close_time_local"] == "11:30 CET" and df3.iloc[0]["close_time_note"] == ""


def test_calendar_untimed_german_note_follows_the_rule():
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "static" / "js" / "calendar.js").read_text(encoding="utf-8")
    assert 'text: isDe(r) ? `bid deadline ${deDeadlineNote(r)}` : JP_TIME_NOTE' in js
