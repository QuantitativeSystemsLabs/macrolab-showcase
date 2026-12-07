"""Roadmap item 17, A-3 (decisions 97(8), 98(4)-(6)): Japanese auctions from the Ministry of Finance.

Fixtures: tests/fixtures/auctions/jp/, trimmed from pages read on 2026-11-24 (scripts, styles and navigation removed).
The three history .xls files are not committed (logs/probe/auctions/jp_a3/, git-ignored); their reader is tested only
where they are present on this machine."""

import datetime as dt
import math
import json
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from macrolab import auctions as au
from macrolab import auctions_jp as jp
from macrolab import update as up
from macrolab.app import app
from macrolab.series import PROJECT_ROOT

FIX = Path(__file__).parent / "fixtures" / "auctions" / "jp"
HIST = PROJECT_ROOT / "logs" / "probe" / "auctions" / "jp_a3"
read = lambda n: (FIX / n).read_text(encoding="utf-8")


# --- parsing and units ----------------------------------------------------------------------------------------------

def test_coupon_result_as_published():
    r = jp.parse_result(read("res_10y_20261105.html"), "eresul20261105.htm")
    assert (r["security_id"], r["kind"], r["auction_date"], r["issue_date"], r["maturity_date"]) == (
        "10-year JGB No. 384", "jgb", "2026-11-05", "2026-11-06", "2036-09-20")
    assert (r["coupon_rate"], r["competitive_bids"], r["accepted"], r["lowest_price"], r["stop_yield"]) == (
        "3.1", "6335.5", "1971.9", "102.32", "2.800")
    assert (r["allotment_at_lowest_pct"], r["average_price"], r["average_yield"], r["noncompetitive"], r["nonprice_1"],
            r["nonprice_2"]) == ("11.4317", "102.57", "2.768", "1.226", "626.6", "")
    assert r["bid_to_cover"] == f"{6335.5 / 1971.9:.4f}" and r["yield_convention"] == jp.YIELD_CONVENTION
    assert r["close_time_note"] == "time not published" and r["close_time_local"] == ""
    assert "billion yen" in jp.UNITS["accepted"] and "per 100 yen" in jp.UNITS["lowest_price"]


def test_bill_and_liquidity_results_with_the_minus_sign():
    b = jp.parse_result(read("res_tbill_20261120.html"))
    assert (b["security_id"], b["kind"], b["lowest_price"], b["stop_yield"], b["average_yield"], b["nonprice_1"]) == (
        "Treasury Discount Bill No. 1421", "tbill", "99.6625", "1.2742", "1.2617", "707.20")
    liq = jp.parse_result(read("res_liq_20261120.html"))
    assert (liq["kind"], liq["highest_spread"], liq["average_spread"], liq["allotment_at_highest_spread_pct"]) == (
        "liquidity", "-0.017", "-0.020", "72.5368")                        # "▲" read as minus
    plus = jp.parse_result(read("res_liq_20260910.html"))
    assert (plus["highest_spread"], plus["average_spread"]) == ("0.014", "0.011")
    assert liq["yield_convention"] == "spread from the reference rate"
    assert jp.number("▲0.017%") == "-0.017" and jp.number("-") == "" and jp.number("6,335.5") == "6335.5"


def test_calendar_status_planned_announced_result():
    cal = jp.parse_calendar(read("cal_2611.html"))
    by = {(e["auction_date"], e["security_desc"]): e for e in cal}
    assert by[("2026-11-05", "10-year(384)")]["status"] == "result"
    assert by[("2026-11-25", "40-year")]["status"] == "announced"          # announcement link, result without one
    assert by[("2026-11-25", "40-year")]["security_id"] == "40-year JGB (number not yet published)"
    assert by[("2026-11-02", "5-year Japan Climate Transition Bonds(6)")]["kind"] == "climate"
    assert by[("2026-11-16", "10-year Inflation-Indexed Bonds(31)")]["kind"] == "jgbi"
    assert jp.kind_of("Liquidity Enhancement Auction (remaining maturities of 1-5 years)") == "liquidity"
    planned = jp.entry_row({**by[("2026-11-25", "40-year")], "status": "planned", "announcement_url": ""}, "x")
    assert planned["status"] == "planned" and planned["offering_amount"] == ""


def test_announcement_offering_and_reopening():
    a = jp.parse_announcement(read("ann_40y_20261118.html"))
    assert (a["auction_date"], a["issue_date"], a["maturity_date"], a["offering_amount"], a["reopening"]) == (
        "2026-11-25", "2026-11-26", "2066-03-20", "300", "Yes")
    assert jp.parse_announcement(read("ann_10y_20261029.html"))["offering_amount"] == "2600"
    assert jp.announcement_term(read("ann_40y_20261118.html")) == "40-year"


def test_calendar_entry_names_a_climate_result():
    e = {"kind": "climate", "security_id": "5-year Climate Transition Bond No. 6", "security_desc": "x", "term": "5-year",
         "issue_number": "6"}
    r = jp.parse_result(read("res_10y_20261105.html"), "u", e)
    assert r["kind"] == "climate" and r["security_id"] == "5-year Climate Transition Bond No. 6"


# --- yields (decision 98(5)) ------------------------------------------------------------------------------------------

def test_published_simple_yields_recomputed():
    # coupon: (c + (100 - P) / T) / P, T = actual days / 365 = 3606 / 365 = 9.8795 years; truncated to 3 decimals
    y = jp.simple_yield_coupon(3.1, 102.32, "2026-11-06", "2036-09-20")
    assert jp.truncate(y, 3) == 2.800 and jp.truncate(jp.simple_yield_coupon(3.1, 102.57, "2026-11-06", "2036-09-20"), 3) == 2.768
    assert jp.truncate(jp.simple_yield_coupon(2.7, 97.64, "2026-09-02", "2036-06-20"), 3) == 3.011
    # bills: (100 - P) / P x 365 / d, d = 97 days; truncated to 4 decimals (rounding would give 1.2743)
    yb = jp.simple_yield_bill(99.6625, "2026-11-24", "2027-03-01")
    assert jp.truncate(yb, 4) == 1.2742 and round(yb, 4) == 1.2743
    assert jp.truncate(jp.simple_yield_bill(99.6658, "2026-11-24", "2027-03-01"), 4) == 1.2617
    assert jp.truncate(-0.157975, 4) == -0.1579                            # toward zero, as published


def test_compound_solver_hand_case_and_reprice():
    # By hand: a 2% bond settling on a coupon date (2026-03-20) with 10 full half-years left, priced at 100 -> 2.000%
    # semi-annual (par: every cash flow c/2 = 1 discounted at 1.01 per half-year sums to 100).
    r = jp.compound_yield(100.0, 2.0, "2026-03-20", "2031-03-20", reopening=True)
    assert abs(r["value"] - 2.0) < 1e-9 and abs(r["reprice"] - 100.0) < 1e-8
    no384 = jp.compound_yield(102.32, 3.1, "2026-11-06", "2036-09-20", reopening=False)
    assert abs(no384["reprice"] - 102.32) < 1e-8 and 2.80 < no384["value"] < 2.85
    assert any("first coupon pro-rated" in a for a in no384["assumptions"])
    no383 = jp.compound_yield(97.64, 2.7, "2026-09-02", "2036-06-20", reopening=True)
    assert abs(no383["reprice"] - 97.64) < 1e-8 and no383["value"] < 3.011


# --- comparison and reasons -------------------------------------------------------------------------------------------

def curve(cols, day="2026-11-05"):
    return pd.DataFrame([cols], index=pd.DatetimeIndex([day], name="date"))


def test_comparison_and_reasons():
    c = curve({"1Y": 1.0, "5Y": 2.0, "10Y": 2.8, "20Y": 3.5})
    r = jp.parse_result(read("res_10y_20261105.html"))
    got = jp.compare(r, c)
    assert got["label"] == "MoF JGB curve (end of day) vs auction (time not published)"
    assert got["curve"] == "MoF JGB curve" and 2.0 < got["value"] < 2.8 and got["reopening"] is False
    assert abs(got["auction_value"] - jp.compound_yield(102.32, 3.1, "2026-11-06", "2036-09-20", False)["value"]) < 1e-12
    clim = jp.compare({**r, "kind": "climate"}, c)
    assert clim["note"] == "Climate Transition Bond vs the conventional JGB curve"
    bill = jp.parse_result(read("res_tbill_20261120.html"))
    off = jp.compare({**bill, "auction_date": "2026-11-05"}, c)
    assert off["value"] is None and "outside the curve" in off["reason"]          # 97 days: below the 1-year point
    assert jp.compare(jp.parse_result(read("res_liq_20261120.html")), c)["reason"] == "priced as a yield spread"
    assert jp.compare({**r, "kind": "jgbi"}, c)["reason"] == "MacroLab stores no Japanese real curve"
    assert jp.compare({**r, "status": "announced"}, c) is None


# --- history agreement and merge ---------------------------------------------------------------------------------

def test_disagreeing_history_rows_are_not_stored():
    page = pd.DataFrame([jp.parse_result(read("res_10y_20260901.html"))], columns=jp.NAMES)
    hist = page.copy()
    hist["source"] = "history file"
    ok, counts = jp.merge(None, hist, history=True, pages=page)
    assert counts["added"] == 1 and jp.disagreements(hist, page)[0]["agree"]
    bad = hist.copy()
    bad["stop_yield"] = "3.012"
    _, counts = jp.merge(None, bad, history=True, pages=page)
    assert counts["history_disagreeing_not_stored"] == 1
    assert jp.disagreements(bad, page)[0]["diffs"] == {"stop_yield": {"history": "3.012", "page": "3.011"}}


@pytest.mark.skipif(not (HIST / "Auction_Results_for_JGBs.xls").exists(), reason="history files only on this machine")
def test_history_files_read_and_agree():
    hist, rep = jp.read_history(HIST, "x")
    assert set(hist["kind"]) == {"jgb", "tbill", "liquidity", "jgbi", "climate"}
    sheets = rep["files"]["Auction_Results_for_JGBs.xls"]["sheets"]
    assert sheets["10年債"]["first"] == "1989-04-05" and "100 million yen" in rep["files"]["Auction_Results_for_JGBs.xls"]["unit"]
    pages = pd.DataFrame([jp.parse_result((HIST / n).read_text(encoding="utf-8", errors="replace"), n)
                          for n in ("res_10y_20260901.html", "res_tbill_20260925.html", "res_liq_20260910.html")],
                         columns=jp.NAMES)
    assert all(d["agree"] for d in jp.disagreements(hist, pages)) and len(jp.disagreements(hist, pages)) == 3


# --- the refresh (local source auctions_jp) and the API ----------------------------------------------------------

def env_for(tmp_path, answers):
    calls = []

    def http(url, dest):
        calls.append(url)
        code, body = answers.pop(0)
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_text(body, encoding="utf-8")
        return code
    e = up.Env(curves_dir=tmp_path / "curves", policy_dir=tmp_path / "policy", macro_dir=tmp_path / "macro",
               uk_dir=tmp_path / "uk", ea_root=tmp_path / "ea", calendar_dir=tmp_path / "cal",
               auctions_dir=tmp_path / "auctions", log_dir=tmp_path / "logs", lock_path=tmp_path / "x.lock",
               jp_http=http, sleep=lambda s: None,
               now=lambda: dt.datetime(2026, 11, 10, 3, 0, tzinfo=dt.timezone.utc))
    return e, calls


def test_refresh_reads_at_most_six_and_stops_on_a_redirect(tmp_path):
    cal = read("cal_2611.html")
    answers = [(200, cal)] + [(200, read("res_10y_20261105.html"))] * 5
    e, calls = env_for(tmp_path, answers)
    res = up.run("cli", sources=["auctions_jp"], env=e, on_line=lambda s: None)
    assert res.outcomes[0].status == "ok" and len(calls) == 6 and calls[0].endswith("/calendar/2611e.htm")
    meta = json.loads((tmp_path / "auctions" / "jp.meta.json").read_text(encoding="utf-8"))
    assert meta["pages_left_for_later_runs"] > 0 and meta["credit"] == jp.CREDIT
    e2, _ = env_for(tmp_path / "b", [(302, "")])
    res2 = up.run("cli", sources=["auctions_jp"], env=e2, on_line=lambda s: None)
    assert res2.outcomes[0].status == "FAILED" and "HTTP 302" in res2.outcomes[0].reason
    assert not (tmp_path / "b" / "auctions" / "jp.csv").exists()


def test_local_only_and_freshness_name():
    assert "auctions_jp" in up.LOCAL_SOURCES and "auctions_jp" not in up.CLOUD_SOURCES
    assert up.auctions_freshness({"status": "ok", "last_check_local": "2026-11-24 10:00"}, {"rows": 3, "latest_result_date":
           "2026-11-20"}, "JP auctions")["line"].startswith("JP auctions: latest result Fri 20 Nov · 3 stored")


def test_api_country_jp(tmp_path, monkeypatch):
    df, _ = jp.merge(None, pd.DataFrame([jp.parse_result(read(n), n) for n in ("res_10y_20261105.html",
                     "res_tbill_20261120.html", "res_liq_20261120.html")], columns=jp.NAMES))
    (tmp_path / "jp.csv").write_bytes(jp.csv_bytes(df))
    monkeypatch.setattr(au, "AUCTION_DIR", tmp_path)
    j = TestClient(app).get("/api/auctions?country=jp&status=result").json()
    assert j["stored"] and j["credit"] == jp.CREDIT and len(j["rows"]) == 3
    liq = next(r for r in j["rows"] if r["kind"] == "liquidity")
    assert liq["curve_comparison"]["reason"] == "priced as a yield spread"
    assert TestClient(app).get("/api/auctions?country=fr").status_code == 404      # DE has data since decision 100


# --- decision 100(1)-(2): the yield auctions publish a semi-annual compound yield; bill rounding (99(2)) -------------

FORTY = {"kind": "jgb", "term": "40-year", "status": "result", "security_id": "40-year JGB No. 19",
         "auction_date": "2026-09-29", "issue_date": "2026-09-30", "maturity_date": "2066-03-20", "coupon_rate": "3.8",
         "lowest_price": "93.69", "stop_yield": "4.125", "issue_number": "19", "reopening": "Yes"}


def test_forty_year_yield_is_semiannual_compound():
    # No. 19, 2026-09-29 (history file, a reopening): the compound yield from 93.69 is 4.1252%, published 4.125
    # (within the bound); the simple yield is 4.2265%, 10 bp away (decision 100(1)).
    t = jp.convention_test(FORTY)
    assert t["compound_ok"] and not t["simple_ok"] and abs(t["compound_bp"]) < 0.05 and t["simple_bp"] > 10
    assert 0.1 < t["bound_bp"] < 0.2
    c = jp.compare(FORTY, curve({"10Y": 3.0, "20Y": 3.8, "30Y": 4.0, "40Y": 4.2}, "2026-09-29"))
    assert c["auction_value"] == 4.125 and c["yield_basis"] == "published"            # compared as published
    assert c["conversion"] == jp.YIELD_AUCTION_CONVENTION == "semi-annual compound (as published, yield auction)"
    other = jp.compare({**FORTY, "term": "30-year"}, curve({"10Y": 3.0, "20Y": 3.8, "30Y": 4.0, "40Y": 4.2}, "2026-09-29"))
    assert other["yield_basis"] == "solved from the lowest accepted price" and other["auction_value"] != 4.125
    assert jp.convention_for(FORTY) == jp.YIELD_AUCTION_CONVENTION
    assert jp.convention_for({**FORTY, "term": "30-year"}) == jp.YIELD_CONVENTION
    assert not hasattr(jp, "price_from_simple_yield")                                 # 99(2)'s rule withdrawn


def test_climate_yield_is_semiannual_compound_and_par_cannot_tell():
    # 10-year Climate Transition Bond No. 5, 2026-08-24 (history file): compound 2.8640 vs published 2.863, simple 2.8704.
    row = {"kind": "climate", "term": "10-year", "status": "result", "security_id": "10-year Climate Transition Bond No. 5",
           "auction_date": "2026-08-24", "issue_date": "2026-08-25", "maturity_date": "2036-06-20", "coupon_rate": "2.8",
           "lowest_price": "99.46", "stop_yield": "2.863", "issue_number": "5"}
    t = jp.convention_test(row)
    assert t["compound_ok"] and not t["simple_ok"] and jp.is_yield_auction(row)
    par = jp.convention_test({**row, "lowest_price": "100.00", "stop_yield": "2.800", "coupon_rate": "2.8"})
    assert par["at_par"] and par["simple_ok"]                                          # at par: no discrimination


def test_stored_rows_take_the_convention_of_their_method():
    df = pd.DataFrame([{**{c: "" for c in jp.NAMES}, **FORTY, "yield_convention": jp.YIELD_CONVENTION},
                       {**{c: "" for c in jp.NAMES}, "kind": "liquidity", "yield_convention": ""}], columns=jp.NAMES)
    assert list(jp.normalize(df)["yield_convention"]) == [jp.YIELD_AUCTION_CONVENTION, "spread from the reference rate"]


def test_bill_rounding_toward_zero_on_a_negative_yield():
    # Treasury Discount Bill No. 1148, 2023-04-03 (history file): computed -0.157975%, published -0.1579: toward zero
    # reproduces it, toward minus infinity (-0.1580) does not.
    assert jp.truncate(-0.157975, 4) == -0.1579
    assert math.floor(-0.157975 * 10 ** 4) / 10 ** 4 == -0.158
    assert jp.YIELD_ROUNDING == "truncated toward zero to the published decimals"
    assert jp.meta_fields(pd.DataFrame(columns=jp.NAMES))["yield_rounding"] == jp.YIELD_ROUNDING


def test_unnumbered_entry_replaced_by_the_numbered_result_and_announcements_read_once():
    cal = jp.parse_calendar(read("cal_2611.html"))
    e40 = next(e for e in cal if e["security_desc"] == "40-year")
    planned = jp.entry_row({**e40, "auction_date": "2026-11-05", "term": "10-year",
                            "security_id": jp.security_id("jgb", "10-year", "")}, "x")
    assert planned["source_url"] == ""                                      # no announcement read: nothing recorded
    df, _ = jp.merge(None, pd.DataFrame([planned], columns=jp.NAMES))
    res = jp.parse_result(read("res_10y_20261105.html"), "u")
    df, c = jp.merge(df, pd.DataFrame([res], columns=jp.NAMES))
    assert c.get("replaced_unnumbered") == 1 and list(df["security_id"]) == ["10-year JGB No. 384"]
    read_ann = jp.entry_row(e40, "x", jp.parse_announcement(read("ann_40y_20261118.html")))
    assert read_ann["source_url"] == e40["announcement_url"] and read_ann["offering_amount"] == "300"


def test_yield_auction_result_columns():
    """Climate Transition Bonds (and the 40-year) are yield auctions: the table names the highest accepted yield and its
    price (as the MoF history sheets do); they fill the same fields (decision 99, Part C). Synthetic table."""
    page = ("<table><tr><th>Issue Number</th><th>Auction Date</th><th>Issue Date</th><th>Maturity Date</th>"
            "<th>Amounts of Competitive Bids</th><th>Amounts of Bids Accepted</th>"
            "<th>Price at the Highest Accepted Yield</th><th>Highest Accepted Yield</th>"
            "<th>Allotment for Bids at the Highest Accepted Yield</th></tr>"
            "<tr><td>6</td><td>11/2/2026</td><td>11/4/2026</td><td>9/20/2031</td>"
            "<td>959.9</td><td>249.8</td><td>99.81</td><td>2.240%</td><td>40.1234%</td></tr></table>")
    e = {"kind": "climate", "security_id": "5-year Climate Transition Bond No. 6",
         "security_desc": "5-year Japan Climate Transition Bonds(6)", "term": "5-year", "issue_number": "6"}
    r = jp.parse_result(page, "u", e)
    assert (r["kind"], r["lowest_price"], r["stop_yield"], r["allotment_at_lowest_pct"]) == ("climate", "99.81", "2.240", "40.1234")


def test_refresh_names_stored_results_and_rereads_one_without_price(tmp_path):
    """Decision 99, Part C: a stored result gets its calendar names without a request; a stored result with neither
    price nor yield (the climate No. 6 case) is read again."""
    cal = read("cal_2611.html")
    entries = {(e["kind"], e["auction_date"]): e for e in jp.parse_calendar(cal)}
    liq_url = entries[("liquidity", "2026-11-20")]["result_url"]
    ten = entries[("jgb", "2026-11-05")]
    bare = {c: "" for c in jp.NAMES}
    bare.update({k: ten[k] for k in ("kind", "security_id", "auction_date")}, status="result", country="jp")
    stored, _ = jp.merge(None, pd.DataFrame([jp.parse_result(read("res_liq_20261120.html"), "f"), bare], columns=jp.NAMES))
    (tmp_path / "auctions").mkdir()
    (tmp_path / "auctions" / "jp.csv").write_bytes(jp.csv_bytes(stored))
    e, calls = env_for(tmp_path, [(200, cal)] + [(200, read("res_10y_20261105.html"))] * 5)
    up.run("cli", sources=["auctions_jp"], env=e, on_line=lambda s: None)
    assert liq_url not in calls and ten["result_url"] in calls
    d = jp.load(tmp_path / "auctions")
    liq = d[(d.kind == "liquidity") & (d.auction_date == "2026-11-20")].iloc[0]
    assert "1-5 years" in liq["security_desc"] and liq["highest_spread"] == "-0.017"
    assert d[(d.kind == "jgb") & (d.auction_date == "2026-11-05")].iloc[0]["lowest_price"] == "102.32"


def test_liquidity_announcement_offering():
    """Decision 100(3): the liquidity announcement numbers its items without colons ("4. Offering Amount About 500
    billion yen"); trimmed from the MoF page of 2026-11-20."""
    a = jp.parse_announcement(read("ann_liq_20261120.html"))
    assert (a["offering_amount"], a["auction_date"], a["issue_date"], a["announcement_date"]) == (
        "500", "2026-11-27", "2026-11-30", "2026-11-20")


def test_next_month_read_once_per_tokyo_day(tmp_path):
    """Decision 100(5): in the last 7 days of a month the index and next month's page are read once per Tokyo day."""
    cal = read("cal_2611.html")
    entries = jp.parse_calendar(cal)
    stored, _ = jp.merge(None, pd.DataFrame([jp.entry_row(e, "t") for e in entries], columns=jp.NAMES))
    stored.loc[stored.status == "announced", "offering_amount"] = "1"        # nothing left to read in this month
    for e in entries:
        if e["status"] == "result":
            stored.loc[(stored.security_id == e["security_id"]) & (stored.auction_date == e["auction_date"]),
                       "lowest_price"] = "100"
    stored = stored.assign(status=[("result" if r["lowest_price"] else r["status"]) for r in stored.to_dict("records")])
    (tmp_path / "auctions").mkdir()
    (tmp_path / "auctions" / "jp.csv").write_bytes(jp.csv_bytes(stored))
    index = '<a href="2611e.htm">November</a><a href="2612e.htm">December</a>'
    nov26 = lambda: dt.datetime(2026, 11, 26, 3, 0, tzinfo=dt.timezone.utc)     # 12:00 Tokyo, 4 days before December
    e, calls = env_for(tmp_path, [(200, cal), (200, index), (200, cal)])
    e.now = nov26
    up.run("cli", sources=["auctions_jp"], env=e, on_line=lambda s: None)
    assert [c.rsplit("/", 1)[1] for c in calls] == ["2611e.htm", "index.htm", "2612e.htm"]
    meta = json.loads((tmp_path / "auctions" / "jp.meta.json").read_text(encoding="utf-8"))
    assert meta["next_month_read_on"] == "2026-11-26"
    e2, calls2 = env_for(tmp_path, [(200, cal)])
    e2.now = lambda: dt.datetime(2026, 11, 26, 6, 0, tzinfo=dt.timezone.utc)   # later the same Tokyo day
    up.run("cli", sources=["auctions_jp"], env=e2, on_line=lambda s: None)
    assert [c.rsplit("/", 1)[1] for c in calls2] == ["2611e.htm"]


def test_announcements_read_again_after_a_parser_change(tmp_path):
    """Decision 100(3): a liquidity announcement read before the parser knew its wording is read once more."""
    cal = read("cal_2611.html")
    e = next(x for x in jp.parse_calendar(cal) if x["kind"] == "liquidity" and x["status"] == "announced")
    old = jp.entry_row(e, "t", {"offering_amount": "", "announcement_date": "2026-11-20", "auction_date": "", "issue_date": "",
                                "maturity_date": "", "reopening": "", "offering_note": ""})
    assert old["source_url"] == e["announcement_url"]
    (tmp_path / "auctions").mkdir()
    others = [{**jp.entry_row(x, "t"), "status": "result", "lowest_price": "100"} if x["status"] == "result"
              else {**jp.entry_row(x, "t"), "offering_amount": "1"}
              for x in jp.parse_calendar(cal) if (x["kind"], x["auction_date"]) != (e["kind"], e["auction_date"])]
    stored, _ = jp.merge(None, pd.DataFrame([old] + others, columns=jp.NAMES))
    (tmp_path / "auctions" / "jp.csv").write_bytes(jp.csv_bytes(stored))
    (tmp_path / "auctions" / "jp.meta.json").write_text(json.dumps({"announcement_parser": 1}), encoding="utf-8")
    env, calls = env_for(tmp_path, [])

    def by_address(url, dest):                                   # each page by its address
        calls.append(url)
        body = (cal if url.endswith("2611e.htm") else read("ann_liq_20261120.html") if url == e["announcement_url"]
                else read("res_10y_20261105.html"))
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_text(body, encoding="utf-8")
        return 200
    env.jp_http = by_address
    up.run("cli", sources=["auctions_jp"], env=env, on_line=lambda s: None)
    assert e["announcement_url"] in calls
    d = jp.load(tmp_path / "auctions")
    assert d[(d.kind == "liquidity") & (d.auction_date == e["auction_date"])].iloc[0]["offering_amount"] == "500"
    meta = json.loads((tmp_path / "auctions" / "jp.meta.json").read_text(encoding="utf-8"))
    assert meta["announcement_parser"] == jp.ANNOUNCEMENT_PARSER or meta["pages_left_for_later_runs"] > 0
