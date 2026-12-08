"""Release calendar C-3 (build spec decision 61): the mapping table, MacroLab's value as the actual, and the /curves strip.

Synthetic stored data in temporary folders and synthetic calendar weeks only: no network, no Forex Factory data. Event
titles are generic indicator names typed by hand."""

import datetime as dt
import json
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from macrolab import calendar as cal
from macrolab import calendar_link as cl
import needs as nd                                  # decision 214(1): skip without what a test reads

UTC = dt.timezone.utc


# ---------------------------------------------------------------------------
# Synthetic stored data
# ---------------------------------------------------------------------------

def write_ons(base: Path, stem: str, title: str, releases: list[tuple[str, dict]], next_release: str | None = None):
    """releases: [(release_date, {period: value})], oldest first; the newest is the current file."""
    base.mkdir(parents=True, exist_ok=True)
    rows = []
    for n, (day, vals) in enumerate(releases[:-1], 1):
        rows += [{"version": n, "release_date": day, "release_date_source": "csv", "title": title, "period": p,
                  "value": v} for p, v in vals.items()]
    pd.DataFrame(rows, columns=["version", "release_date", "release_date_source", "title", "period", "value"]) \
        .to_csv(base / f"{stem}_versions.csv", index=False)
    day, vals = releases[-1]
    pd.DataFrame({"period": list(vals), "value": list(vals.values())}).to_csv(base / f"{stem}.csv", index=False)
    meta = {"release_date": day, "title": title, **({"next_release": next_release} if next_release is not None else {})}
    (base / f"{stem}.meta.json").write_text(json.dumps(meta), encoding="utf-8")


def write_ea(root: Path, area: str, stem: str, df: pd.DataFrame):
    d = root / area / "eurostat"
    d.mkdir(parents=True, exist_ok=True)
    df.to_csv(d / f"{stem}.csv", index=False)
    (d / f"{stem}.meta.json").write_text("{}", encoding="utf-8")


@pytest.fixture()
def stores(tmp_path):
    uk, ea, us = tmp_path / "uk", tmp_path / "macro", tmp_path / "us"
    write_ons(uk, "D7G7_mm23", "CPI ANNUAL RATE", [
        ("2026-10-21", {"2026-08": 3.1, "2026-09": 3.46}),
        ("2026-11-18", {"2026-08": 3.1, "2026-09": 3.5, "2026-10": 3.6})], next_release="16 December 2026")
    write_ons(uk, "MGSX_lms", "Unemployment rate", [
        ("2026-10-20", {"2026-06": 4.9, "2026-07": 4.7}),
        ("2026-11-17", {"2026-07": 4.7, "2026-08": 4.6})])
    write_ons(uk, "IHYQ_pn2", "GDP q/q", [("2026-08-13", {"2026-Q1": 0.6, "2026-Q2": 0.4}),
                                         ("2026-11-12", {"2026-Q2": 0.5, "2026-Q3": 0.7})])
    write_ons(uk, "IHYQ_qna", "GDP q/q", [("2026-09-30", {"2026-Q2": 0.5}),
                                         ("2026-12-22", {"2026-Q2": 0.5, "2026-Q3": 0.6})])
    write_ea(ea, "ea", "hicp_first_released", pd.DataFrame([
        ("TOTAL", "2026-10", "FLS", 4.0, "2026-11-04", "estimated"),
        ("TOTAL", "2026-10", "FIN", 4.1, "2026-11-18", "estimated"),
        ("TOTAL", "2026-09", "FIN", 3.8, "2026-10-18", "estimated")],
        columns=["coicop", "period", "release", "value", "known_from", "known_from_basis"]))
    write_ea(ea, "ea", "unemployment_vintages", pd.DataFrame([
        ("2026-10-02", "2026-08", 6.3), ("2026-10-30", "2026-08", 6.4), ("2026-10-30", "2026-09", 6.5)],
        columns=["revdate", "period", "value"]))
    write_ea(ea, "ea", "gdp_vintages", pd.DataFrame([
        ("2026-10-30", "2026-Q2", 1000.0), ("2026-10-30", "2026-Q3", 1002.0)], columns=["revdate", "period", "level"]))
    us.mkdir()
    months = pd.date_range("2025-01-01", "2026-10-01", freq="MS")
    pd.DataFrame({"date": months.strftime("%Y-%m-%d"), "value": [300 + i for i in range(len(months))]}) \
        .to_csv(us / "CPIAUCNS.csv", index=False)
    pd.DataFrame({"date": months.strftime("%Y-%m-%d"), "value": [310 + i for i in range(len(months))]}) \
        .to_csv(us / "CPILFESL.csv", index=False)
    pd.DataFrame({"date": ["2026-04-01", "2026-07-01"], "value": [2.2, 3.3]}).to_csv(us / "A191RL1Q225SBEA.csv", index=False)
    pd.DataFrame({"date": ["2026-04-01", "2026-07-01", "2026-07-01"], "value": [2.2, 3.4, 3.3],
                  "realtime_start": ["2026-09-30", "2026-10-29", "2026-11-25"], "realtime_end": ["", "2026-11-25", ""]}) \
        .to_csv(us / "A191RL1Q225SBEA_vintages.csv", index=False)
    policy = tmp_path / "policy"
    policy.mkdir()
    days = pd.date_range("2026-10-01", "2026-11-20", freq="D")
    fed = pd.DataFrame({"date": days.strftime("%Y-%m-%d"), "target_lower": 3.75,
                        "target_upper": [4.25 if d <= pd.Timestamp("2026-10-29") else 4.0 for d in days]})
    fed.to_csv(policy / "fed.csv", index=False)                         # cut on 29 Oct, effective 30 Oct
    bdays = pd.bdate_range("2026-10-01", "2026-11-19")
    pd.DataFrame({"date": bdays.strftime("%Y-%m-%d"),
                  "bank_rate": [4.25 if d < pd.Timestamp("2026-11-05") else 4.0 for d in bdays]}) \
        .to_csv(policy / "boe.csv", index=False)                       # cut on 5 Nov, effective that day
    pd.DataFrame({"date": ["2026-06-17", "2026-09-16", "2026-11-04"], "deposit_facility": [2.25, 2.5, 2.25],
                  "mro": [2.4, 2.65, 2.4]}).to_csv(policy / "ecb.csv", index=False)   # decided 28 Oct, effective 4 Nov
    (policy / "ecb.meta.json").write_text(json.dumps({"last_update": {"checked_utc": "2026-11-21T18:01:59Z"}}),
                                          encoding="utf-8")
    return cl.Bases(uk=uk, eurostat=ea, us=us, policy=policy)


def E(currency, title, kind="exact", area="uk", row="cpi", **kw):
    e = {"currency": currency, "title": title, "kind": kind, "area": area, "panel": "macro", "row": row,
         "reason": "synthetic test entry"}
    e.update(kw)
    return e


UK_CPI = E("GBP", "CPI y/y", series="ons:D7G7", measure="y/y as published", ref_lag="previous month", feed_previous="prior period")
UK_UNEMP = E("GBP", "Unemployment Rate", row="unemployment", series="ons:MGSX", measure="level as published",
             ref_lag="three months back", feed_previous="prior period")
UK_GDP = E("GBP", "GDP q/q", row="gdp", series="ons:IHYQ", measure="q/q as published", ref_lag="quarter just ended", feed_previous="prior period")
EA_FIN = E("EUR", "Final CPI y/y", area="ea", series="eurostat:hicp_first_released:TOTAL:FIN",
           measure="y/y as published", ref_lag="previous month", feed_previous="same period, flash")
EA_FLS = E("EUR", "CPI Flash Estimate y/y", area="ea", series="eurostat:hicp_first_released:TOTAL:FLS",
           measure="y/y as published", ref_lag="previous month", feed_previous="prior period")
EA_UNEMP = E("EUR", "Unemployment Rate", area="ea", row="unemployment", series="eurostat:unemployment_vintages",
             measure="level as published", ref_lag="two months back", feed_previous="prior period")
EA_GDP = E("EUR", "Flash GDP q/q", area="ea", row="gdp", series="eurostat:gdp_vintages",
           measure="q/q plain from levels", ref_lag="quarter just ended", feed_previous="prior period")
US_CPI = E("USD", "CPI y/y", area="us", series="fred:CPIAUCNS", measure="y/y from index", ref_lag="previous month", feed_previous="prior period")
US_GDP = E("USD", "Advance GDP q/q", area="us", row="gdp", series="fred:A191RL1Q225SBEA",
           measure="q/q SAAR as published", ref_lag="quarter just ended", feed_previous="prior period")


def table(stores, *entries):
    return {(e["currency"], e["title"]): e for e in cl.validate(list(entries), stores)}


def event(currency, title, date_ny, time_utc, forecast="", previous="", impact="High"):
    pv, pu = cal.parse_number(previous)
    return {"currency": currency, "title": title, "date_ny": date_ny, "time_utc": time_utc, "impact": impact,
            "forecast_text": forecast, "previous_text": previous, "previous_value": pv, "previous_unit": pu}


LATER = dt.datetime(2026, 11, 21, 20, tzinfo=UTC)


# ---------------------------------------------------------------------------
# The table
# ---------------------------------------------------------------------------

@nd.needs("data/macro/", "data/policy/")
def test_the_repository_table_is_valid_against_stored_data():
    t = cl.load_map()
    exact = sorted(k for k, e in t.items() if e["kind"] == "exact")
    assert exact == [("EUR", "CPI Flash Estimate y/y"), ("EUR", "Core CPI Flash Estimate y/y"),
                     ("EUR", "Final CPI y/y"), ("EUR", "Final Core CPI y/y"), ("EUR", "Unemployment Rate"),
                     ("GBP", "CPI y/y"), ("GBP", "Core CPI y/y"), ("GBP", "Unemployment Rate"),
                     ("USD", "Core PCE Price Index m/m"), ("USD", "Prelim GDP q/q"),
                     ("USD", "Unemployment Rate")]                                   # 109(4b), 166(C)(2)
    assert all(e["reason"] for e in t.values())


@pytest.mark.parametrize("change, msg", [
    ({"panel": "charts"}, "unknown panel"),
    ({"row": "wages"}, "unknown row"),
    ({"kind": "maybe"}, "unknown kind"),
    ({"ref_lag": "last week"}, "unknown ref_lag"),
    ({"area": "ca"}, "unknown area"),
    ({"measure": "m/m as published"}, "does not fit"),
    ({"series": "ons:XXXX"}, "not stored"),
    ({"series": "bls:CPI"}, "unknown series"),
    ({"reason": ""}, "missing reason"),
    ({"feed_previous": "previous year"}, "unknown feed_previous"),
    ({"feed_previous": "same period, flash"}, r"final \(FIN\)"),
    ({"ref_lag": "quarter just ended"}, "does not fit row"),
])
def test_validation_refuses(stores, change, msg):
    with pytest.raises(cl.MapError, match=msg):
        cl.validate([{**UK_CPI, **change}], stores)


def test_validation_refuses_duplicates_and_related_with_a_series(stores):
    with pytest.raises(cl.MapError, match="duplicate"):
        cl.validate([UK_CPI, dict(UK_CPI)], stores)
    with pytest.raises(cl.MapError, match="panel only"):
        cl.validate([{**UK_CPI, "kind": "related"}], stores)


def test_exact_series_must_be_stored(stores, tmp_path):
    empty = cl.Bases(uk=tmp_path / "none", eurostat=tmp_path / "none", us=tmp_path / "none")
    for e in (UK_CPI, EA_FIN, US_CPI):
        with pytest.raises(cl.MapError, match="not stored"):
            cl.validate([e], empty)
    cl.validate([UK_CPI, EA_FIN, US_CPI], stores)


def test_related_cases_validate_and_show_no_value(stores):
    # Registered unemployment (Bundesagentur) vs Eurostat's ILO rate; a national CPI m/m title vs a HICP y/y row.
    rel = [E("EUR", "German Unemployment Change", "related", "de", "unemployment"),
           E("EUR", "German Prelim CPI m/m", "related", "de", "cpi"),
           E("USD", "Core CPI y/y", "related", "us", "core_cpi")]
    t = table(stores, *rel)
    for e in rel:
        m = cl.link(event(e["currency"], e["title"], "2026-11-18", "2026-11-18T13:30:00Z", previous="0.2%"), LATER, t, stores)
        assert m["kind"] == "related" and m["status"] == "related" and m["value"] is None and m["previous_check"] is None
        assert m["panel_url"].startswith("/curves?date=2026-11-18#")


def test_us_core_cpi_seasonally_adjusted_cannot_be_exact(stores):
    with pytest.raises(cl.MapError, match="not seasonally adjusted"):
        cl.validate([E("USD", "Core CPI y/y", area="us", row="core_cpi", series="fred:CPILFESL",
                       measure="y/y from index", ref_lag="previous month", feed_previous="prior period")], stores)
    cl.validate([US_CPI], stores)                              # CPIAUCNS is NSA


def test_gdp_conventions(stores):
    with pytest.raises(cl.MapError, match="annualised"):
        cl.validate([{**US_GDP, "series": "fred:A191RL1Q225SBEA", "measure": "level as published"}], stores)
    with pytest.raises(cl.MapError, match="plain q/q"):
        cl.validate([{**UK_GDP, "series": "fred:A191RL1Q225SBEA", "measure": "q/q SAAR as published"}], stores)
    with pytest.raises(cl.MapError, match="does not fit"):     # no annualised measure exists for ONS or Eurostat
        cl.validate([{**UK_GDP, "measure": "q/q SAAR as published"}], stores)
    t = table(stores, US_GDP, UK_GDP, EA_GDP)
    us = cl.link(event("USD", "Advance GDP q/q", "2026-10-29", "2026-10-29T12:30:00Z"), LATER, t, stores)
    assert us["value"] == 3.4 and us["reference_period"] == "2026-Q3"            # the SAAR first print, as published
    uk = cl.link(event("GBP", "GDP q/q", "2026-11-12", "2026-11-12T07:00:00Z"), LATER, t, stores)
    assert uk["value"] == 0.7 and uk["reference_period"] == "2026-Q3"            # plain q/q as published
    ea = cl.link(event("EUR", "Flash GDP q/q", "2026-10-30", "2026-10-30T10:00:00Z"), LATER, t, stores)
    assert ea["value"] == pytest.approx(0.2) and ea["value_text"] == "0.2%"     # plain q/q from levels, not SAAR


@pytest.mark.parametrize("lag, day, period", [
    ("previous month", dt.date(2026, 11, 18), "2026-10"), ("previous month", dt.date(2026, 1, 14), "2025-12"),
    ("two months back", dt.date(2026, 10, 30), "2026-08"), ("three months back", dt.date(2026, 11, 17), "2026-08"),
    ("quarter just ended", dt.date(2026, 10, 29), "2026-Q3"), ("quarter just ended", dt.date(2026, 1, 30), "2025-Q4"),
])
def test_ref_lag(lag, day, period):
    assert cl._plabel(cl.reference_period(lag, day)) == period


# ---------------------------------------------------------------------------
# The release on the event date
# ---------------------------------------------------------------------------

def test_ons_value_released_on_the_event_date(stores):
    t = table(stores, UK_CPI, UK_UNEMP)
    m = cl.link(event("GBP", "CPI y/y", "2026-11-18", "2026-11-18T07:00:00Z", "3.6%", "3.5%"), LATER, t, stores)
    assert (m["status"], m["value"], m["value_text"], m["reference_period"]) == ("released", 3.6, "3.6%", "2026-10")
    assert m["source_label"] == "ONS MM23 D7G7, released 18 Nov 2026" and m["release"] == "2026-11-18"
    u = cl.link(event("GBP", "Unemployment Rate", "2026-11-17", "2026-11-17T07:00:00Z", "4.7%", "4.7%"), LATER, t, stores)
    assert (u["value"], u["reference_period"]) == (4.6, "2026-08")


def test_never_a_value_from_another_release(stores):
    t = table(stores, UK_CPI)
    # No ONS release stored on 19 Nov: the 18 Nov value is not shown as that day's actual.
    m = cl.link(event("GBP", "CPI y/y", "2026-11-19", "2026-11-19T07:00:00Z"), LATER, t, stores)
    assert m["status"] == "not yet stored" and m["value"] is None
    # The 16 Dec event (in the past for this test's clock) has no stored release: not the November value either.
    late = dt.datetime(2026, 12, 20, tzinfo=UTC)
    m = cl.link(event("GBP", "CPI y/y", "2026-12-16", "2026-12-16T07:00:00Z"), late, t, stores)
    assert m["status"] == "not yet stored"
    # Before the release time the event is upcoming, even when the value is already stored.
    m = cl.link(event("GBP", "CPI y/y", "2026-11-18", "2026-11-18T07:00:00Z"),
                dt.datetime(2026, 11, 18, 6, 59, tzinfo=UTC), t, stores)
    assert m["status"] == "upcoming" and m["value"] is None


def test_eurostat_vintage_on_its_revdate(stores):
    t = table(stores, EA_UNEMP)
    m = cl.link(event("EUR", "Unemployment Rate", "2026-10-30", "2026-10-30T10:00:00Z"), LATER, t, stores)
    # Period 2026-08 as in the 30 Oct vintage (6.4), not the 2 Oct vintage (6.3).
    assert (m["value"], m["reference_period"], m["release"]) == (6.4, "2026-08", "2026-10-30")
    m = cl.link(event("EUR", "Unemployment Rate", "2026-10-31", "2026-10-31T10:00:00Z"), LATER, t, stores)
    assert m["status"] == "not yet stored"                    # no vintage dated 31 Oct


def test_hicp_flash_and_final_pick_their_own_release(stores):
    t = table(stores, EA_FIN, EA_FLS)
    fin = cl.link(event("EUR", "Final CPI y/y", "2026-11-18", "2026-11-18T10:00:00Z", "4.0%", "4.0%"), LATER, t, stores)
    fls = cl.link(event("EUR", "CPI Flash Estimate y/y", "2026-11-03", "2026-11-03T10:00:00Z", "3.9%", "3.8%"), LATER, t, stores)
    assert (fin["value"], fls["value"]) == (4.1, 4.0)
    assert "full release (FIN)" in fin["source_label"] and "flash (FLS)" in fls["source_label"]
    assert "release date estimated" in fin["source_label"]
    # The flash event's own date (3 Nov) differs from the estimated 4 Nov: the event's kind settles it.
    assert fls["status"] == "released"


# ---------------------------------------------------------------------------
# Precision and the "differs from feed's previous" mark
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("texts, places", [(("3.6%", ""), 1), (("4%", "3.9%"), 0), (("", "2.75%"), 2),
                                           (("", ""), 1), (("226K", ""), 0)])
def test_decimals(texts, places):
    assert cl.decimals(*texts) == places


def test_value_at_the_feeds_precision(stores):
    t = table(stores, UK_CPI)
    m = cl.link(event("GBP", "CPI y/y", "2026-11-18", "2026-11-18T07:00:00Z", "3.60%", "3.50%"), LATER, t, stores)
    assert m["value_text"] == "3.60%"
    m = cl.link(event("GBP", "CPI y/y", "2026-11-18", "2026-11-18T07:00:00Z", "4%", ""), LATER, t, stores)
    assert m["value_text"] == "4%"


def test_differs_mark_is_rounding_aware(stores):
    t = table(stores, UK_CPI, EA_FIN)
    # "prior period": the newest release before the event (21 Oct) holds 3.46 for 2026-09; the feed's 3.5% is that
    # value rounded, so no mark.
    m = cl.link(event("GBP", "CPI y/y", "2026-11-18", "2026-11-18T07:00:00Z", "3.6%", "3.5%"), LATER, t, stores)
    assert m["previous_check"]["differs"] is False and m["previous_check"]["period"] == "2026-09"
    m = cl.link(event("GBP", "CPI y/y", "2026-11-18", "2026-11-18T07:00:00Z", "3.6%", "3.4%"), LATER, t, stores)
    assert m["previous_check"]["differs"] is True
    m = cl.link(event("GBP", "CPI y/y", "2026-11-18", "2026-11-18T07:00:00Z", "3.60%", "3.46%"), LATER, t, stores)
    assert m["previous_check"]["differs"] is False
    # A final release: the feed's previous is the same month's flash (4.0), not last month's final (3.8).
    m = cl.link(event("EUR", "Final CPI y/y", "2026-11-18", "2026-11-18T10:00:00Z", "4.0%", "4.0%"), LATER, t, stores)
    assert m["previous_check"]["period"] == "2026-10" and m["previous_check"]["differs"] is False
    assert m["previous_check"]["refers_to"] == "same period, flash"


def test_upcoming_event_checks_previous_against_the_latest_stored_release(stores):
    t = table(stores, UK_CPI)
    early = dt.datetime(2026, 11, 18, 6, tzinfo=UTC)
    m = cl.link(event("GBP", "CPI y/y", "2026-11-18", "2026-11-18T07:00:00Z", "3.6%", "3.4%"), early, t, stores)
    assert m["status"] == "upcoming" and m["previous_check"]["value"] == 3.46 and m["previous_check"]["differs"]


# ---------------------------------------------------------------------------
# API shape and page cells
# ---------------------------------------------------------------------------

def week_json():
    return json.dumps([
        {"title": "CPI y/y", "country": "GBP", "date": "2026-11-18T02:00:00-05:00", "impact": "High",
         "forecast": "3.6%", "previous": "3.5%"},
        {"title": "Claimant Count Change", "country": "GBP", "date": "2026-11-17T02:00:00-05:00", "impact": "Low",
         "forecast": "25.4K", "previous": "30.3K"},
        {"title": "Synthetic Index", "country": "USD", "date": "2026-11-19T08:30:00-05:00", "impact": "High",
         "forecast": "", "previous": ""}]).encode()


def test_week_view_carries_the_macrolab_block(stores, tmp_path):
    base = tmp_path / "cal"
    raw = week_json()
    cal.store(raw, cal.parse_export(raw), {}, base)
    mp = tmp_path / "map.json"
    mp.write_text(json.dumps({"entries": [UK_CPI, E("GBP", "Claimant Count Change", "related", "uk", "unemployment")]}),
                  encoding="utf-8")
    v = cal.week_view("2026-11-15", base, now=LATER, link_bases=stores, map_path=mp)
    by = {e["title"]: e["macrolab"] for e in v["events"]}
    assert v["map_error"] is None and by["Synthetic Index"] is None
    assert set(by["CPI y/y"]) >= {"kind", "panel_url", "row", "reference_period", "value", "unit", "source_label",
                                  "release", "status"}
    assert by["CPI y/y"]["status"] == "released" and by["CPI y/y"]["panel_url"] == "/curves?date=2026-11-18#macro-panel-uk"
    assert by["Claimant Count Change"]["status"] == "related"
    # A broken table is reported and nothing from it is used.
    mp.write_text(json.dumps({"entries": [{**UK_CPI, "panel": "nope"}]}), encoding="utf-8")
    v = cal.week_view("2026-11-15", base, now=LATER, link_bases=stores, map_path=mp)
    assert v["map_error"].startswith("calendar_map.json not used") and all(e["macrolab"] is None for e in v["events"])


def test_page_cells_and_curves_links():
    from macrolab.app import app
    client = TestClient(app)
    js = client.get("/static/js/calendar.js").text
    # Decision 110 B1: "Actual" (Forex Factory) and "Surprise" replace "Actual (MacroLab)"; the official value is the mark
    for needle in ('"Actual", "Surprise"', "ml-differs", "related series", "panel_url", "Differs from feed's previous",
                   "crossMark", "added after the export", "/api/calendar/refresh-actuals", "/api/calendar/watch"):
        assert needle in js
    assert "Actual (MacroLab)" not in js
    page = client.get("/curves").text
    assert 'id="cv-strip"' in page
    cjs = client.get("/static/js/curves.js").text
    assert "urlState.date" in cjs and "scrollIntoView" in cjs and 'from "./curves_strip.js"' in cjs
    assert 'id="macro-panel-${escapeHtml(country)}"' in client.get("/static/js/curves_macro.js").text
    strip_js = client.get("/static/js/curves_strip.js").text
    assert "No high-impact events today or tomorrow" in strip_js and "/api/calendar/strip" in strip_js


# ---------------------------------------------------------------------------
# The /curves strip
# ---------------------------------------------------------------------------

def strip_week(n_high=6):
    ev = [{"title": f"Event {i}", "country": "USD", "date": f"2026-11-17T{8 + i:02d}:30:00-05:00", "impact": "High",
           "forecast": "", "previous": ""} for i in range(n_high)]
    ev += [{"title": "Low one", "country": "USD", "date": "2026-11-17T07:00:00-05:00", "impact": "Low",
            "forecast": "", "previous": ""},
           {"title": "Loonie", "country": "CAD", "date": "2026-11-17T07:30:00-05:00", "impact": "High",
            "forecast": "", "previous": ""},
           {"title": "Wednesday", "country": "GBP", "date": "2026-11-18T02:00:00-05:00", "impact": "High",
            "forecast": "", "previous": ""},
           {"title": "Thursday", "country": "EUR", "date": "2026-11-19T05:00:00-05:00", "impact": "High",
            "forecast": "", "previous": ""}]
    return json.dumps(ev).encode()


def test_strip_order_limit_and_filters(tmp_path):
    base = tmp_path / "cal"
    raw = strip_week()
    cal.store(raw, cal.parse_export(raw), {}, base)
    now = dt.datetime(2026, 11, 17, 14, 0, tzinfo=UTC)          # Tue 09:00 New York: Event 0 (08:30) has passed
    s = cal.strip_view(None, base, now)
    # Today's six USD events fill the limit of 6 (past ones kept, muted); tomorrow's GBP event does not fit.
    assert s["fetched"] and [e["title"] for e in s["events"]] == [f"Event {i}" for i in range(6)]
    assert [e["past"] for e in s["events"]] == [True, False, False, False, False, False]
    s = cal.strip_view(["CAD", "GBP"], base, dt.datetime(2026, 11, 17, 13, 0, tzinfo=UTC))
    assert [(e["title"], e["past"], e["today"]) for e in s["events"]] == [("Loonie", True, True),
                                                                         ("Wednesday", False, False)]
    s = cal.strip_view(["USD", "GBP"], base, dt.datetime(2026, 11, 17, 2, 0, tzinfo=UTC))   # Mon 21:00 New York
    assert [e["title"] for e in s["events"]] == ["Event 0", "Event 1", "Event 2", "Event 3", "Event 4", "Event 5"]
    s = cal.strip_view(["EUR"], base, now)
    assert s["fetched"] and s["events"] == []                                # the empty state


def test_strip_nothing_when_no_calendar_is_stored(tmp_path):
    assert cal.strip_view(None, tmp_path / "none") == {"fetched": False, "events": [], "currencies": []}


def test_strip_crosses_into_next_week(tmp_path):
    base = tmp_path / "cal"
    raw = json.dumps([{"title": "Sunday release", "country": "JPY", "date": "2026-11-22T18:50:00-05:00",
                       "impact": "High", "forecast": "", "previous": ""}]).encode()
    cal.store(raw, cal.parse_export(raw), {}, base)
    s = cal.strip_view(None, base, dt.datetime(2026, 11, 21, 20, 0, tzinfo=UTC))   # Saturday afternoon
    assert [e["title"] for e in s["events"]] == ["Sunday release"]


def test_strip_api(tmp_path, monkeypatch):
    from macrolab.app import app
    base = tmp_path / "cal"
    monkeypatch.setattr(cal, "CAL_DIR", base)
    client = TestClient(app)
    assert client.get("/api/calendar/strip").json()["fetched"] is False
    raw = strip_week(1)
    cal.store(raw, cal.parse_export(raw), {}, base)
    j = client.get("/api/calendar/strip?currency=USD&currency=GBP").json()
    assert j["fetched"] is True and j["currencies"] == ["USD", "GBP"]


# ---------------------------------------------------------------------------
# Rate decisions (decision 62(1))
# ---------------------------------------------------------------------------

ECB_DFR = E("EUR", "Main Refinancing Rate", area="ea", panel="policy", row="ecb", series="policy:ecb_dfr",
            measure="rate decision", ref_lag="decision date", feed_previous="prior decision")
BOE = E("GBP", "Official Bank Rate", area="uk", panel="policy", row="boe", series="policy:boe_bank_rate",
        measure="rate decision", ref_lag="decision date", feed_previous="prior decision")
FED = E("USD", "Federal Funds Rate", area="us", panel="policy", row="fed", series="policy:fed_upper",
        measure="rate decision", ref_lag="decision date", feed_previous="prior decision")
NOV21 = dt.datetime(2026, 11, 21, 20, tzinfo=UTC)


def rate(stores, entry, day, hour_utc=13, now=NOV21, previous="2.50%"):
    t = table(stores, entry)
    return cl.link(event(entry["currency"], entry["title"], day, f"{day}T{hour_utc:02d}:15:00Z", "", previous), now,
                   t, stores)


def test_ecb_change_effective_a_week_later(stores):
    m = rate(stores, ECB_DFR, "2026-10-28")
    assert (m["status"], m["value"], m["release"], m["decision"]) == ("released", 2.25, "2026-11-04", "changed")
    assert m["source_label"] == "Deposit facility rate, effective 4 Nov 2026" and m["value_text"] == "2.25%"
    assert m["panel_url"] == "/curves?date=2026-10-28#pol-title" and m["reference_period"] == "2026-10-28"
    # "prior decision": the rate in force the day before the decision (2.50), equal to the feed's 2.50%.
    assert m["previous_check"]["value"] == 2.5 and m["previous_check"]["differs"] is False


def test_unchanged_needs_stored_data_after_the_decision(stores):
    m = rate(stores, ECB_DFR, "2026-11-12")            # no change in 12-26 Nov; checked to 21 Nov
    assert (m["status"], m["value"], m["decision"]) == ("released", 2.25, "unchanged")
    assert m["source_label"] == "Deposit facility rate, unchanged (stored to 21 Nov 2026)"
    m = rate(stores, ECB_DFR, "2026-11-25", now=dt.datetime(2026, 11, 26, tzinfo=UTC))
    assert m["status"] == "not yet stored" and m["value"] is None            # stored data ends before the decision


def test_a_change_more_than_14_days_later_is_not_attributed(stores):
    m = rate(stores, ECB_DFR, "2026-10-15")            # the 4 Nov change is 20 days later
    assert (m["value"], m["decision"]) == (2.5, "unchanged")


def test_before_the_decision_time_is_upcoming(stores):
    m = rate(stores, ECB_DFR, "2026-10-28", now=dt.datetime(2026, 10, 28, 13, 0, tzinfo=UTC))
    assert m["status"] == "upcoming" and m["value"] is None


def test_boe_change_on_the_decision_day(stores):
    m = rate(stores, BOE, "2026-11-05", hour_utc=12, previous="4.25%")
    assert (m["value"], m["release"], m["decision"]) == (4.0, "2026-11-05", "changed")
    assert m["previous_check"]["value"] == 4.25 and not m["previous_check"]["differs"]


def test_fed_upper_bound_the_day_after(stores):
    m = rate(stores, FED, "2026-10-29", hour_utc=18, previous="4.25%")
    assert (m["value"], m["release"]) == (4.0, "2026-10-30")
    assert m["source_label"] == "Fed funds target range, upper bound, effective 30 Oct 2026 (changed)"
    m = rate(stores, FED, "2026-11-12", hour_utc=19, previous="4.00%")
    assert m["source_label"].endswith("(unchanged)")
    m = rate(stores, FED, "2026-11-20", hour_utc=19, now=dt.datetime(2026, 11, 21, 1, tzinfo=UTC))
    assert m["status"] == "not yet stored"             # no row for 21 Nov stored


@pytest.mark.parametrize("change, msg", [
    ({"ref_lag": "previous month"}, "decision date"),
    ({"feed_previous": "prior period"}, "prior decision"),
    ({"series": "policy:boj_target"}, "unknown policy series"),
    ({"panel": "macro", "row": "cpi"}, "policy panel"),
    ({"measure": "level as published"}, "rate decision"),
])
def test_rate_decision_validation(stores, change, msg):
    with pytest.raises(cl.MapError, match=msg):
        cl.validate([{**ECB_DFR, **change}], stores)
    cl.validate([ECB_DFR, BOE, FED], stores)


def test_feed_previous_is_required_and_fits_its_kind(stores):
    with pytest.raises(cl.MapError, match="missing feed_previous"):
        cl.validate([{k: v for k, v in UK_CPI.items() if k != "feed_previous"}], stores)
    with pytest.raises(cl.MapError, match="rate decisions only"):
        cl.validate([{**UK_CPI, "feed_previous": "prior decision"}], stores)
    with pytest.raises(cl.MapError, match="flash then final"):
        cl.validate([{**EA_FLS, "feed_previous": "same period, earlier estimate"}], stores)


def test_feed_previous_same_period_earlier_estimate(stores):
    # A second GDP estimate (QNA, 22 Dec: 0.6) after the first (PN2, 12 Nov: 0.7): the feed's previous is 0.7.
    e = {**UK_GDP, "title": "Final GDP q/q", "feed_previous": "same period, earlier estimate"}
    t = table(stores, e)
    m = cl.link(event("GBP", "Final GDP q/q", "2026-12-22", "2026-12-22T07:00:00Z", "0.6%", "0.7%"),
                dt.datetime(2026, 12, 23, tzinfo=UTC), t, stores)
    assert (m["value"], m["reference_period"]) == (0.6, "2026-Q3")
    assert (m["previous_check"]["period"], m["previous_check"]["value"], m["previous_check"]["differs"]) == \
        ("2026-Q3", 0.7, False)
    assert m["previous_check"]["source_label"] == "ONS PN2 IHYQ, released 12 Nov 2026"


# ---------------------------------------------------------------------------
# The ONS date cross-check (decision 62(5))
# ---------------------------------------------------------------------------

def test_date_check_upcoming_agrees_and_disagrees(stores):
    t = table(stores, UK_CPI)
    early = dt.datetime(2026, 12, 1, tzinfo=UTC)
    m = cl.link(event("GBP", "CPI y/y", "2026-12-16", "2026-12-16T07:00:00Z"), early, t, stores)
    assert m["date_check"] == {"basis": "next release", "ons_date": "2026-12-16", "agrees": True,
                               "london_date": "2026-12-16"}
    m = cl.link(event("GBP", "CPI y/y", "2026-12-17", "2026-12-17T07:00:00Z"), early, t, stores)
    assert m["date_check"]["agrees"] is False and m["date_check"]["warning"] == "ONS says next release 16 Dec 2026"


def test_date_check_uses_the_london_date(stores):
    # 23:30 New York on Tue 15 Dec is Wed 16 Dec in London: compared as a London date, it agrees.
    t = table(stores, UK_CPI)
    m = cl.link(event("GBP", "CPI y/y", "2026-12-15", "2026-12-16T04:30:00Z"), dt.datetime(2026, 12, 1, tzinfo=UTC),
                t, stores)
    assert m["date_check"]["london_date"] == "2026-12-16" and m["date_check"]["agrees"] is True


def test_date_check_past_event_against_the_stored_release(stores):
    t = table(stores, UK_CPI)
    m = cl.link(event("GBP", "CPI y/y", "2026-11-18", "2026-11-18T07:00:00Z"), LATER, t, stores)
    assert m["date_check"] == {"basis": "release stored for that day (not an independent check)", "ons_date": "2026-11-18", "agrees": True,
                               "london_date": "2026-11-18"}
    m = cl.link(event("GBP", "CPI y/y", "2026-11-19", "2026-11-19T07:00:00Z"), LATER, t, stores)
    assert m["date_check"] is None                     # nothing released that day: no check


def test_date_check_absent_or_unreadable(stores):
    t = table(stores, UK_UNEMP, EA_FIN)
    early = dt.datetime(2026, 12, 1, tzinfo=UTC)
    m = cl.link(event("GBP", "Unemployment Rate", "2026-12-15", "2026-12-15T07:00:00Z"), early, t, stores)
    assert m["date_check"] is None                     # no "Next release" stored for MGSX here
    meta = Path(stores.uk) / "MGSX_lms.meta.json"
    meta.write_text(json.dumps({**json.loads(meta.read_text()), "next_release": "To be announced"}), encoding="utf-8")
    m = cl.link(event("GBP", "Unemployment Rate", "2026-12-15", "2026-12-15T07:00:00Z"), early, t, stores)
    assert m["date_check"]["agrees"] is None and "not readable" in m["date_check"]["note"]
    m = cl.link(event("EUR", "Final CPI y/y", "2026-12-17", "2026-12-17T10:00:00Z"), early, t, stores)
    assert m["date_check"] is None                     # Eurostat dates are estimates: no check


def test_strip_shows_the_actual_of_a_past_mapped_event(stores, tmp_path):
    base = tmp_path / "cal"
    raw = json.dumps([{"title": "CPI y/y", "country": "GBP", "date": "2026-11-18T02:00:00-05:00", "impact": "High",
                       "forecast": "3.6%", "previous": "3.5%"},
                      {"title": "Later", "country": "USD", "date": "2026-11-18T14:00:00-05:00", "impact": "High",
                       "forecast": "", "previous": ""}]).encode()
    cal.store(raw, cal.parse_export(raw), {}, base)
    mp = tmp_path / "map.json"
    mp.write_text(json.dumps({"entries": [UK_CPI]}), encoding="utf-8")
    s = cal.strip_view(None, base, dt.datetime(2026, 11, 18, 15, tzinfo=UTC), link_bases=stores, map_path=mp)
    # Decision 110 B5: the strip's actual is Forex Factory's (none stored here); MacroLab's value moves to the hover.
    assert [(e["title"], e["past"], e["actual_text"]) for e in s["events"]] == [("CPI y/y", True, None),
                                                                               ("Later", False, None)]
    assert s["events"][0]["official_text"] == "3.6%"
    assert s["events"][0]["official_source"] == "ONS MM23 D7G7, released 18 Nov 2026"


def _ecb_checked(stores, when_utc: str):
    p = Path(stores.policy) / "ecb.meta.json"
    p.write_text(json.dumps({"last_update": {"checked_utc": when_utc}}), encoding="utf-8")


def test_ecb_unchanged_needs_a_check_a_day_after_the_decision(stores):
    # Decision 63(1): decision on Thu 12 Nov, no change stored.
    _ecb_checked(stores, "2026-11-12T20:00:00Z")                  # 15:00 New York on the decision day
    m = rate(stores, ECB_DFR, "2026-11-12")
    assert m["status"] == "not yet stored"
    _ecb_checked(stores, "2026-11-13T02:00:00Z")                  # 21:00 New York, still the decision day
    assert rate(stores, ECB_DFR, "2026-11-12")["status"] == "not yet stored"
    _ecb_checked(stores, "2026-11-13T14:00:00Z")                  # the next day
    m = rate(stores, ECB_DFR, "2026-11-12")
    assert (m["status"], m["decision"], m["value"]) == ("released", "unchanged", 2.25)
    assert m["source_label"] == "Deposit facility rate, unchanged (stored to 13 Nov 2026)"


def test_ecb_change_within_14_days_unaffected_by_the_check_rule(stores):
    _ecb_checked(stores, "2026-10-28T20:00:00Z")                  # checked only on the decision day
    m = rate(stores, ECB_DFR, "2026-10-28")
    assert (m["decision"], m["value"], m["release"]) == ("changed", 2.25, "2026-11-04")
