"""Roadmap item 17, A-1 (decision 95(6)-(7)): US Treasury auctions from Fiscal Data's `_v2` tables.

Fixtures (tests/fixtures/auctions/, trimmed from the tables read on 2026-11-24): one announced auction (results null)
and completed auctions of each type (bills in EST and EDT, a CMB, a new and a reopened note, a bond, a TIPS, an FRN)."""

import datetime as dt
import json
import shutil
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from macrolab import auctions as au
from macrolab import update as up
from macrolab.app import app

FIX = Path(__file__).parent / "fixtures" / "auctions"
AUCTIONS = json.loads((FIX / "auctions_v2_sample.json").read_text(encoding="utf-8"))
UPCOMING = json.loads((FIX / "upcoming_v2_sample.json").read_text(encoding="utf-8"))
TODAY = dt.date(2026, 11, 24)


def parsed():
    return au.parse(AUCTIONS, "auctions_v2")


def row(cusip, date):
    df = parsed()
    return df[(df.security_id == cusip) & (df.auction_date == date)].iloc[0].to_dict()


# --- parsing, units, time zone ------------------------------------------------------------------------------------

def test_parse_kinds_and_status():
    df = parsed()
    assert sorted(set(df.kind)) == ["bill", "bond", "cmb", "frn", "note", "tips"]
    assert df.loc[df.security_id == "91282CRS2", "status"].item() == "announced"      # terms out, results empty
    assert (df[df.security_id != "91282CRS2"].status == "result").all()
    up_df = au.parse(UPCOMING, "upcoming_v2")
    assert set(up_df.status) <= {"announced", "planned"} and (up_df.table == "upcoming_v2").all()


def test_close_time_new_york_edt_and_est():
    assert au.close_time_ny("2026-03-10", "11:30 AM") == "2026-03-10T11:30:00-04:00"     # EDT (from 8 March 2026)
    assert au.close_time_ny("2025-12-30", "11:30 AM") == "2025-12-30T11:30:00-05:00"     # EST
    assert row("912797SM0", "2026-03-10")["close_time_ny"].endswith("-04:00")
    assert row("912797RT6", "2025-12-30")["close_time_ny"].endswith("-05:00")


def test_units_and_amounts_as_published():
    r = row("91282CPJ4", "2026-01-12")
    assert r["offering_amount"] == "39000000000" and r["high_yield"] == "4.173" and r["bid_to_cover"] == "2.55"
    assert "excludes SOMA" in au.UNITS["bid_to_cover"] and au.UNITS["offering_amount"] == "US dollars"
    assert "bond-equivalent" in au.UNITS["investment_rate"] and "discount" in au.UNITS["high_rate"]
    assert set(au.UNITS) == set(au.NAMES)


def test_refuses_an_answer_without_data():
    with pytest.raises(au.AuctionError):
        au.parse({"error": "x"}, "auctions_v2")
    with pytest.raises(au.AuctionError):
        au.parse({"data": [{"cusip": "null", "comp_auction_close_date": "2026-01-01"}]}, "auctions_v2")


# --- merge ---------------------------------------------------------------------------------------------------------

def test_merge_by_cusip_and_close_date():
    a = parsed()
    df, c = au.merge(None, a, TODAY)
    assert c["added"] == len(a)
    # a reopening: the same CUSIP auctioned again on another date is a second row
    again = a[a.security_id == "91282CPJ4"].copy()
    again["auction_date"] = "2026-02-09"
    df2, c2 = au.merge(df, again, TODAY)
    assert c2["added"] == 1 and (df2.security_id == "91282CPJ4").sum() == 2
    # the same key with a changed field is an update, not a new row
    changed = a[a.security_id == "91282CRS2"].copy()
    changed["high_discount_margin"] = "0.150"
    changed["status"] = "result"
    df3, c3 = au.merge(df2, changed, TODAY)
    assert c3 == {"added": 0, "updated": 1, "dropped_past_upcoming": 0}
    assert df3.loc[df3.security_id == "91282CRS2", "status"].item() == "result"


def test_upcoming_never_overrides_auctions_and_past_upcoming_dropped():
    a = parsed()
    up_df = au.parse(UPCOMING, "upcoming_v2")
    clash = up_df.iloc[[0]].copy()
    clash["security_id"], clash["auction_date"] = "91282CPJ4", "2026-01-12"
    df, _ = au.merge(None, a, TODAY)
    df, c = au.merge(df, clash, TODAY)
    assert df.loc[(df.security_id == "91282CPJ4"), "table"].item() == "auctions_v2" and c["updated"] == 0
    past = up_df.iloc[[0]].copy()
    past["security_id"], past["auction_date"] = "TESTPAST1", "2026-10-01"
    df, c = au.merge(df, past, TODAY)
    assert c["dropped_past_upcoming"] == 1 and "TESTPAST1" not in set(df.security_id)


# --- the curve comparison (decision 95(7)) ---------------------------------------------------------------------

def curve(cols: dict[str, float], day="2026-01-12") -> pd.DataFrame:
    return pd.DataFrame([cols], index=pd.DatetimeIndex([day], name="date"))


def test_hand_checked_interpolation():
    # straight-line par yields: PCHIP reproduces the line exactly (hand check: 3.0 + 0.5 x 0.2 = 3.1 at 2.5 years)
    c = curve({"1Y": 2.8, "2Y": 3.0, "3Y": 3.2})
    got = au.curve_at(c, "2026-01-12", 2.5)
    assert abs(got["value"] - 3.1) < 1e-12 and got["curve_date"] == "2026-01-12" and not got["moved"]
    # a later auction date reads the nearest earlier curve, stated
    assert au.curve_at(c, "2026-01-14", 2.5)["moved"] is True
    # no extrapolation beyond the tolerance
    assert au.curve_at(c, "2026-01-12", 3.5)["value"] is None


def test_reopening_reads_the_remaining_maturity_not_the_term():
    r = row("91282CPJ4", "2026-01-12")             # a 10-year note reopened: 9 years 10 months left
    assert r["reopening"] == "Yes" and r["security_term"] == "9-Year 10-Month"
    years = au.remaining_years(r["issue_date"], r["maturity_date"])
    assert abs(years - 3591 / 365.25) < 1e-12 and years < 10
    nominal = curve({"7Y": 3.97, "10Y": 4.19, "20Y": 4.78})
    got = au.compare(r, nominal, None)
    assert got["auction_field"] == "high_yield" and got["curve"] == "US par curve"
    assert 3.97 < got["value"] < 4.19 and got["years"] == round(years, 4)
    assert got["label"] == "end-of-day par curve vs auction close 13:00 ET"
    assert "tail" not in json.dumps(got).replace("not a tail", "")


def test_tips_on_the_real_curve():
    r = row("91282CPU9", "2026-01-22")
    real = curve({"5Y": 1.43, "7Y": 1.69, "10Y": 1.95, "20Y": 2.37}, "2026-01-22")
    nominal = curve({"5Y": 3.7, "10Y": 4.2}, "2026-01-22")
    got = au.compare(r, nominal, real)
    assert got["curve"] == "US real par curve (TIPS)" and 1.69 < got["value"] < 1.95
    assert got["label"].startswith("end-of-day real par curve")


def test_bill_uses_its_investment_rate_or_nothing():
    r = row("912797SM0", "2026-03-10")
    nominal = curve({"1M": 3.75, "1.5M": 3.74, "2M": 3.71}, "2026-03-10")
    got = au.compare(r, nominal, None)
    assert got["auction_field"] == "investment_rate" and got["published_investment_rate"] == 3.701
    assert abs(got["auction_value"] - au.bill_semiannual(3.701, 42, 365)) < 1e-12      # decision 98(2): 42 days
    assert got["label"].endswith("11:30 ET")
    r2 = {**r, "investment_rate": ""}
    none = au.compare(r2, nominal, None)
    assert none["value"] is None and "discount rate is never set against a yield curve" in none["reason"]


def test_frn_gets_no_comparison_and_announced_none():
    assert au.compare(row("91282CPX3", "2026-01-28"), curve({"1Y": 3.0, "2Y": 3.1}), None)["reason"].startswith(
        "floating-rate note")
    assert au.compare(row("91282CRS2", "2026-11-24"), curve({"1Y": 3.0, "2Y": 3.1}), None) is None


def test_end_tolerance_reads_the_nearest_end_point():
    c = curve({"1M": 3.75, "2M": 3.71})
    got = au.curve_at(c, "2026-01-12", 28 / 365.25)          # a 4-week bill: 0.077 y, 2.4 days short of 1M
    assert got["value"] == 3.75 and "within 0.01 years" in got["held_at_end"]
    assert au.curve_at(c, "2026-01-12", 0.05)["value"] is None


# --- the refresh (local source auctions_us) and the API --------------------------------------------------------

def env_for(tmp_path, answers):
    calls = []

    def fetch(url, dest):
        calls.append(url)
        body = answers.pop(0)
        if isinstance(body, Exception):
            raise body
        Path(dest).write_text(json.dumps(body), encoding="utf-8")
        return dest
    e = up.Env(curves_dir=tmp_path / "curves", policy_dir=tmp_path / "policy", macro_dir=tmp_path / "macro",
               uk_dir=tmp_path / "uk", ea_root=tmp_path / "ea", calendar_dir=tmp_path / "cal",
               auctions_dir=tmp_path / "auctions", log_dir=tmp_path / "logs", lock_path=tmp_path / "x.lock",
               fetch=fetch, sleep=lambda s: None,
               now=lambda: dt.datetime(2026, 11, 24, 15, 0, tzinfo=dt.timezone.utc))
    return e, calls


def test_refresh_full_load_then_latest_page(tmp_path):
    e, calls = env_for(tmp_path, [AUCTIONS, UPCOMING, AUCTIONS, UPCOMING])
    res = up.run("cli", sources=["auctions_us"], env=e, on_line=lambda s: None)
    assert res.exit_code == 0 and "page%5Bsize%5D=1000" in calls[0] and "sort=" not in calls[0]
    meta = json.loads((tmp_path / "auctions" / "us.meta.json").read_text(encoding="utf-8"))
    assert meta["full_load"] is True and meta["tables"]["auctions_v2"]["full_load"]["rows_read"] == len(AUCTIONS["data"])
    assert meta["bid_to_cover_note"].startswith("excludes SOMA") and "America/New_York" in meta["time_zone"]
    assert meta["field_dictionary"]["investment_rate"]["label"] == "Investment Rate"
    res = up.run("cli", sources=["auctions_us"], env=e, on_line=lambda s: None)
    assert "sort=-comp_auction_close_date" in calls[2] and res.outcomes[0].status == "no newer date"
    meta = json.loads((tmp_path / "auctions" / "us.meta.json").read_text(encoding="utf-8"))
    assert "full_load" in meta["tables"]["auctions_v2"] and "latest_read" in meta["tables"]["auctions_v2"]


def test_refresh_failure_writes_nothing(tmp_path):
    e, _ = env_for(tmp_path, [RuntimeError("HTTP 503")])
    res = up.run("cli", sources=["auctions_us"], env=e, on_line=lambda s: None)
    assert res.outcomes[0].status == "FAILED" and not (tmp_path / "auctions" / "us.csv").exists()


def test_auctions_is_a_local_source():
    assert "auctions_us" in up.LOCAL_SOURCES and "auctions_us" not in up.CLOUD_SOURCES
    keys, refused = up.select_sources(["auctions_us"], environ={"GITHUB_ACTIONS": "true"})
    assert keys == [] and refused


def test_api(tmp_path, monkeypatch):
    df, _ = au.merge(None, parsed(), TODAY)
    (tmp_path / "us.csv").write_bytes(au.csv_bytes(df))
    (tmp_path / "us.meta.json").write_text(json.dumps({"source": "Fiscal Data", "latest_result_date": "2026-05-21"}),
                                           encoding="utf-8")
    monkeypatch.setattr(au, "AUCTION_DIR", tmp_path)
    c = TestClient(app)
    j = c.get("/api/auctions?country=us&status=result&from=2026-01-01&to=2026-01-31").json()
    assert j["stored"] and all(r["status"] == "result" and "2026-01" in r["auction_date"] for r in j["rows"])
    assert j["units"]["bid_to_cover"].startswith("ratio") and all("curve_comparison" in r for r in j["rows"])
    frn = next(r for r in j["rows"] if r["kind"] == "frn")
    assert frn["curve_comparison"]["value"] is None
    assert c.get("/api/auctions?country=uk").status_code == 404
    assert c.get("/api/auctions?status=done").status_code == 400
    assert c.get("/api/auctions?from=2026/01/01").status_code == 400


# --- A-2 (decision 96): the page wiring ---------------------------------------------------------------------------

from macrolab.series import PROJECT_ROOT

STATIC = PROJECT_ROOT / "static"


def test_calendar_and_side_panel_wiring():
    html = (STATIC / "calendar.html").read_text(encoding="utf-8")
    assert 'id="f-auction"' in html and 'id="cal-fresh-auctions"' in html and 'id="cal-fresh-auctions-jp"' in html
    js = (STATIC / "js" / "calendar.js").read_text(encoding="utf-8")
    # decision 99 (C2, C5): the Japanese rows too, and their freshness line
    assert 'get("country=us")' in js and 'get("country=jp&from=2025-01-01")' in js and "toCalendarEvent" in js
    assert '"auctions_us"' in js and '"auctions_jp"' in js
    assert "#auction-" in js or "auction)-" in js
    panel = (STATIC / "js" / "curves_panel.js").read_text(encoding="utf-8")
    assert "nextAuctions(rows || [], nowMs, 3)" in panel and "No upcoming auctions stored" in panel
    assert 'rowsOf("country=jp&status=announced", true)' in panel and 'data-fresh="auctions_jp"' in panel


# --- decision 97: new columns, the reload, the diagnostic --------------------------------------------------------

def test_new_columns_and_reload_rule():
    df = parsed()
    r = df[df.security_id == "91282CPJ4"].iloc[0]
    assert r["original_security_term"] == "10-Year" and r["security_term"] == "9-Year 10-Month"
    assert df[df.security_id == "91282CPX3"].iloc[0]["allotted_at_high_dm_pct"] == "15.48"
    assert "FRNs" in au.UNITS["allotted_at_high_dm_pct"]
    assert au.needs_full_load(None) and not au.needs_full_load(df)
    assert au.needs_full_load(df.drop(columns=["original_security_term"]))


def test_reload_when_a_column_is_missing(tmp_path):
    e, calls = env_for(tmp_path, [AUCTIONS, UPCOMING, AUCTIONS, UPCOMING])
    up.run("cli", sources=["auctions_us"], env=e, on_line=lambda s: None)
    p = tmp_path / "auctions" / "us.csv"
    old = pd.read_csv(p, dtype=str, keep_default_na=False).drop(columns=["allotted_at_high_dm_pct"])
    p.write_bytes(au.csv_bytes(old))
    up.run("cli", sources=["auctions_us"], env=e, on_line=lambda s: None)
    assert "sort=" not in calls[2]                         # a full load, not the latest page
    again = au.load(tmp_path / "auctions")
    assert "allotted_at_high_dm_pct" in again.columns and len(again) == len(old)


def test_diagnostic_by_kind_and_bucket():
    df = parsed()
    nominal = curve({"1M": 3.75, "1.5M": 3.74, "2M": 3.71, "3M": 3.70, "6M": 3.65, "1Y": 3.6, "2Y": 3.6, "3Y": 3.6,
                     "5Y": 3.7, "7Y": 3.9, "10Y": 4.2, "20Y": 4.7, "30Y": 4.8}, "2025-12-01")
    real = curve({"5Y": 1.4, "7Y": 1.7, "10Y": 1.95, "20Y": 2.4, "30Y": 2.6}, "2025-12-01")
    d = au.diagnostic(df, nominal, real)
    assert set(d["kinds"]) == {"bill", "cmb", "note", "bond", "tips"}
    note = d["kinds"]["note"]
    assert note["count"] == 2 and note["earlier_curve_date"] == 2          # both read the 2025-12-01 curve
    assert note["p10"] <= note["median"] <= note["p90"]
    assert sum(b["count"] for b in d["bill_buckets"].values()) == d["kinds"]["bill"]["count"] + d["kinds"]["cmb"]["count"]
    hand = (4.173 - au.curve_at(nominal, "2026-01-12", 3591 / 365.25)["value"]) * 100
    assert any(abs(x["bp"] - hand) < 1e-9 for x in d["_rows"]["note"])


def test_auction_diagnostic_command_is_registered():
    from macrolab import cli
    assert hasattr(cli, "cmd_auction_diagnostic")
    assert "auction-diagnostic" in (PROJECT_ROOT / "macrolab" / "cli.py").read_text(encoding="utf-8")


# --- decision 98(2)-(3): bills on the par curve's semi-annual basis --------------------------------------------------

def test_bill_conversion_by_hand():
    # r_sa = 2 * ((1 + r d / B)^(B / (2 d)) - 1); by hand at r = 4.0% (40-digit decimal arithmetic, 2026-11-24):
    #   d = 28,  B = 365: 1 + 0.04 * 28/365 = 1.0030684932; ^(365/56) -> 1.0201700996; r_sa = 4.0340199178%
    #   d = 91,  B = 365: -> 4.0200551599%;   d = 182, B = 365 (still converted, exponent 365/364): 4.0001088696%
    #   d = 28,  B = 366: -> 4.0340369541%
    assert abs(au.bill_semiannual(4.0, 28, 365) - 4.0340199177773) < 1e-10
    assert abs(au.bill_semiannual(4.0, 91, 365) - 4.0200551599135) < 1e-10
    assert abs(au.bill_semiannual(4.0, 182, 365) - 4.0001088696014) < 1e-10
    assert abs(au.bill_semiannual(4.0, 28, 366) - 4.0340369540566) < 1e-10
    assert au.year_basis("2028-02-10", "2028-03-09") == 366       # 29 Feb 2028 inside (issue, maturity]
    assert au.year_basis("2028-02-29", "2028-03-28") == 365       # issued on 29 Feb: not inside
    assert au.year_basis("2026-11-27", "2027-02-25") == 365


def test_bill_compare_converts_up_to_182_days_only():
    nominal = curve({"1M": 4.20, "2M": 4.30, "3M": 4.37, "6M": 4.45, "1Y": 4.57}, "2026-11-23")
    base = {"status": "result", "kind": "bill", "auction_date": "2026-11-23", "close_time_local": "11:30 AM",
            "issue_date": "2026-11-27", "investment_rate": "4.283"}
    c = au.compare({**base, "maturity_date": "2027-02-25"}, nominal, None)                 # 90 days
    assert c["conversion"] == au.BILL_CONVERSION_LABEL and c["published_investment_rate"] == 4.283
    assert abs(c["auction_value"] - au.bill_semiannual(4.283, 90, 365)) < 1e-12 and c["days"] == 90
    assert c["curve_inputs"] == au.CURVE_INPUTS_NOTE
    c182 = au.compare({**base, "maturity_date": "2027-05-28"}, nominal, None)              # 182 days: converted
    assert c182["days"] == 182 and c182["conversion"] == au.BILL_CONVERSION_LABEL
    c183 = au.compare({**base, "maturity_date": "2027-05-29"}, nominal, None)              # 183 days: as published
    assert c183["days"] == 183 and c183["conversion"] == au.BILL_NO_CONVERSION and c183["auction_value"] == 4.283


def test_bill_acceptance_rule_both_ways(monkeypatch):
    assert au.bill_acceptance(-1.55) and au.bill_acceptance(2.0) and not au.bill_acceptance(-2.01)
    assert not au.bill_acceptance(None)
    nominal = curve({"1M": 4.20, "3M": 4.37, "6M": 4.45}, "2026-11-23")
    row = {"status": "result", "kind": "bill", "auction_date": "2026-11-23", "close_time_local": "11:30 AM",
           "issue_date": "2026-11-27", "maturity_date": "2027-02-25", "investment_rate": "4.283"}
    monkeypatch.setattr(au, "BILL_COMPARISON_SHOWN", False)
    hidden = au.compare(row, nominal, None)
    assert hidden["value"] is None and hidden["reason"] == "bill comparison under review (decision 98(2))"
    assert au.compare(row, nominal, None, review=False)["value"] is not None       # the diagnostic still measures
    monkeypatch.setattr(au, "BILL_COMPARISON_SHOWN", True)
    assert au.compare(row, nominal, None)["value"] is not None


def test_us_curve_methodology_recorded():
    from macrolab import curves as cv, curves_basis as cb
    assert "3:30 PM" in cv.US_CONVENTION and "bid-side" in cv.US_CONVENTION and "98(1)" in cv.US_CONVENTION
    assert "monotone convex" in cb.METHODOLOGY["us"]["inputs"]
    src = (PROJECT_ROOT / "macrolab" / "update.py").read_text(encoding="utf-8")
    assert '"convention_as_stated": cv.US_CONVENTION' in src             # written by the refresh, never by hand


def test_close_time_with_a_zone_word():
    # Fiscal Data began adding a zone word to close times on 2026-11-24 ("01:00 PM ET"): read as New York time
    assert au.close_time_ny("2026-11-25", "01:00 PM ET") == "2026-11-25T13:00:00-05:00"
    assert au.close_time_ny("2026-07-27", "11:30 AM EDT") == "2026-07-27T11:30:00-04:00"
    assert au.close_time_ny("2026-11-25", "noon") == ""                 # unreadable: empty, the row is kept
    nominal = curve({"5Y": 3.7, "7Y": 3.9, "10Y": 4.2}, "2026-01-12")
    r = {**row("91282CPJ4", "2026-01-12"), "close_time_local": "01:00 PM ET"}
    assert au.compare(r, nominal, None)["label"].endswith("13:00 ET")
