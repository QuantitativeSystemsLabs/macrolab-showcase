"""Release calendar C-1 (build spec decisions 47, 58, 59): parser, tables, storage, --from-dir, API and page.

Synthetic data only: no Forex Factory data is stored in this repository (tests/fixtures/calendar/README.md). Event
titles below are generic indicator names typed by hand for the tests."""

import datetime as dt
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from macrolab import calendar as cal
from macrolab import series
import needs as nd                                  # decision 214(1): skip without what a test reads

FIX = Path(__file__).parent / "fixtures" / "calendar"


def ev(title="Synthetic Index", country="USD", date="2026-11-16T08:30:00-05:00", impact="High", forecast="0.3%",
       previous="0.2%"):
    return {"title": title, "country": country, "date": date, "impact": impact, "forecast": forecast,
            "previous": previous}


def dump(events) -> bytes:
    return json.dumps(events).encode("utf-8")


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

def test_synthetic_fixture_parses():
    p = cal.parse_export((FIX / "week_synthetic.json").read_bytes())
    assert p.week == dt.date(2026, 11, 15) and len(p.events) == 4 and p.duplicates == []
    assert list(p.events.columns) == cal.COLUMNS
    assert set(p.events["week"]) == {"2026-11-15"}


@pytest.mark.parametrize("field", ["title", "country", "date", "impact"])
def test_required_fields(field):
    e = ev()
    e[field] = ""
    with pytest.raises(cal.CalendarError, match="lacks"):
        cal.parse_export(dump([e]))
    del e[field]
    with pytest.raises(cal.CalendarError, match="lacks"):
        cal.parse_export(dump([e]))


@pytest.mark.parametrize("bad", [b"not json", b"{}", b"[]", b'{"events": []}', b"[1, 2]"])
def test_not_an_export(bad):
    with pytest.raises(cal.CalendarError):
        cal.parse_export(bad)


@pytest.mark.parametrize("text,value,unit", [
    ("0.3%", 0.3, "%"), ("-0.1%", -0.1, "%"), ("25.5K", 25.5, "K"), ("226K", 226.0, "K"), ("1.32M", 1.32, "M"),
    ("-2.1B", -2.1, "B"), ("-0.90T", -0.9, "T"), ("28.8", 28.8, ""), ("-18", -18.0, ""), ("+0.4%", 0.4, "%"),
    ("", None, ""), ("<1.0%", None, ""), ("3.00|3.25", None, ""), ("n/a", None, ""), ("1,234", None, ""),
    ("0.3 %", None, ""), ("5%%", None, ""), ("2.5k", None, ""),
])
def test_numeric_parsing(text, value, unit):
    assert cal.parse_number(text) == (value, unit)


def test_text_kept_as_published():
    p = cal.parse_export(dump([ev(forecast="<1.0%", previous="25.5K")]))
    r = p.events.iloc[0]
    assert r["forecast_text"] == "<1.0%" and r["forecast_value"] is None and r["forecast_unit"] == ""
    assert r["previous_text"] == "25.5K" and r["previous_value"] == 25.5 and r["previous_unit"] == "K"


def test_offsets_and_utc():
    winter = ev(date="2026-11-16T08:30:00-05:00")
    p = cal.parse_export(dump([winter]))
    assert p.events.iloc[0]["time_raw"] == "2026-11-16T08:30:00-05:00"
    assert p.events.iloc[0]["time_utc"] == "2026-11-16T13:30:00Z"
    summer = ev(date="2026-07-15T08:30:00-04:00")
    p = cal.parse_export(dump([summer]))
    assert p.events.iloc[0]["time_utc"] == "2026-07-15T12:30:00Z" and p.week == dt.date(2026, 7, 12)
    with pytest.raises(cal.CalendarError, match="no offset"):
        cal.parse_export(dump([ev(date="2026-11-16T08:30:00")]))
    with pytest.raises(cal.CalendarError, match="unreadable"):
        cal.parse_export(dump([ev(date="16/11/2026")]))


def test_march_transitions():
    # US summer time starts Sun 8 Mar 2026 (-05:00 -> -04:00); Europe's on Sun 29 Mar 2026 (one release the next day).
    week = [ev("A", date="2026-03-06T08:30:00-05:00"),               # Fri before the US change
            ev("B", date="2026-03-08T19:50:00-04:00")]               # Sun evening after it: next week
    with pytest.raises(cal.CalendarError, match="span 2 weeks"):
        cal.parse_export(dump(week))
    p = cal.parse_export(dump([ev("B", date="2026-03-08T19:50:00-04:00"), ev("C", date="2026-03-10T08:30:00-04:00"),
                               ev("D", "EUR", date="2026-03-13T06:00:00-04:00")]))
    assert p.week == dt.date(2026, 3, 8)
    assert list(p.events["time_utc"]) == ["2026-03-08T23:50:00Z", "2026-03-10T12:30:00Z", "2026-03-13T10:00:00Z"]
    # Between the US and European changes a 05:00 London release (GMT) is 01:00 New York (EDT).
    p = cal.parse_export(dump([ev("E", "GBP", date="2026-03-18T03:00:00-04:00")]))
    assert p.events.iloc[0]["time_utc"] == "2026-03-18T07:00:00Z"


def test_november_transitions():
    # Europe leaves summer time Sun 25 Oct 2026, the US Sun 1 Nov 2026: a week holding both offsets.
    p = cal.parse_export(dump([ev("A", date="2026-11-01T00:30:00-04:00"),      # Sun before 02:00 (still EDT)
                               ev("B", date="2026-11-01T19:50:00-05:00"),      # Sun evening, EST
                               ev("C", date="2026-11-06T08:30:00-05:00")]))
    assert p.week == dt.date(2026, 11, 1)
    assert list(p.events["time_utc"]) == ["2026-11-01T04:30:00Z", "2026-11-02T00:50:00Z", "2026-11-06T13:30:00Z"]
    v = p.events.iloc[0]
    t = dt.datetime.fromisoformat(v["time_utc"].replace("Z", "+00:00")).astimezone(cal.NY)
    assert t.strftime("%H:%M %Z") == "00:30 EDT"
    # Late October: Europe is back on CET while New York is still on EDT.
    p = cal.parse_export(dump([ev("D", "EUR", date="2026-10-27T05:00:00-04:00")]))
    assert p.week == dt.date(2026, 10, 25) and p.events.iloc[0]["time_utc"] == "2026-10-27T09:00:00Z"


def test_saturday_belongs_to_its_week_sunday_starts_the_next():
    assert cal.week_start(dt.datetime.fromisoformat("2026-11-21T23:59:00-05:00")) == dt.date(2026, 11, 15)
    assert cal.week_start(dt.datetime.fromisoformat("2026-11-22T00:00:00-05:00")) == dt.date(2026, 11, 22)
    # A UTC time on Sunday that is still Saturday in New York.
    assert cal.week_start(dt.datetime.fromisoformat("2026-11-22T03:00:00+00:00")) == dt.date(2026, 11, 15)


def test_uid_stable_and_duplicates_reported():
    a = cal.parse_export(dump([ev("X"), ev("Y")]))
    b = cal.parse_export(dump([ev("Y"), ev("X", forecast="0.9%")]))
    assert sorted(a.events["uid"]) == sorted(b.events["uid"])        # (title, country, time) only
    # The same instant written with another offset is the same event.
    c = cal.parse_export(dump([ev("X", date="2026-11-16T13:30:00+00:00")]))
    assert c.events.iloc[0]["uid"] == a.events.set_index("title").loc["X", "uid"]
    d = cal.parse_export(dump([ev("X"), ev("X", forecast="0.5%"), ev("X", country="GBP")]))
    assert len(d.events) == 2 and d.duplicates == ["USD X 2026-11-16T13:30Z"]


# ---------------------------------------------------------------------------
# Hand-checked tables
# ---------------------------------------------------------------------------

def test_country_prefix_exact_first_word_only():
    assert cal.country_from_title("German PPI m/m") == "DE"
    assert cal.country_from_title("French Flash Services PMI") == "FR"
    assert cal.country_from_title("Italian Industrial Production m/m") == "IT"
    assert cal.country_from_title("Spanish Unemployment Change") == "ES"
    for t in ("Germany PPI", "german PPI m/m", "Final CPI y/y", "Dutch GDP", "ECB President Speaks", "PPI German"):
        assert cal.country_from_title(t) == ""
    assert cal.PREFIXES == {"German": "DE", "French": "FR", "Italian": "IT", "Spanish": "ES"}


def test_type_table_exact_currency_and_title():
    assert cal.type_of("GBP", "CPI y/y") == "inflation"
    assert cal.type_of("USD", "Unemployment Claims") == "labour"
    assert cal.type_of("USD", "FOMC Meeting Minutes") == "central bank and speeches"
    assert cal.type_of("EUR", "German ZEW Economic Sentiment") == "surveys"
    assert cal.type_of("JPY", "Prelim GDP q/q") == "growth"
    # decision 109(4c): a title not in the table is "unlisted" (was "other")
    assert cal.type_of("USD", "CPI y/y") == "unlisted"       # listed only for GBP: no pattern matching
    assert cal.type_of("GBP", "cpi y/y") == "unlisted"
    assert cal.type_of("GBP", "CPI y/y ") == "unlisted"
    p = cal.parse_export(dump([ev("Synthetic Index"), ev("CPI y/y", "GBP")]))
    assert p.unlisted_titles == [("USD", "Synthetic Index")]
    assert dict(zip(p.events["title"], p.events["type"])) == {"Synthetic Index": "unlisted", "CPI y/y": "inflation"}   # 109(4c)


def test_type_table_file_is_valid():
    doc = json.loads((Path(cal.__file__).parent / "calendar_types.json").read_text(encoding="utf-8"))
    kinds = {k for by in doc["types"].values() for k in by.values()}
    assert kinds == set(cal.TYPES)                                   # housing and explicit "other" included (60(2))
    # "All": Forex Factory's code for events with no single currency (the OPEC meetings, typed in decision 166)
    assert all((c.isupper() and len(c) == 3) or c == "All" for c in doc["types"])


HOUSING = [("GBP", "HPI y/y"), ("GBP", "Rightmove HPI m/m"), ("CAD", "NHPI m/m"), ("CNY", "New Home Prices m/m"),
           ("CAD", "Housing Starts"), ("USD", "Building Permits"), ("USD", "Housing Starts"),
           ("USD", "Pending Home Sales m/m")]
REVIEWED_OTHER = [("NZD", "GDT Price Index"), ("CNY", "NBS Press Conference"), ("USD", "TIC Long-Term Purchases"),
                  ("CAD", "Foreign Securities Purchases"), ("GBP", "Public Sector Net Borrowing"),
                  ("USD", "API Weekly Statistical Bulletin"), ("USD", "Crude Oil Inventories"),
                  ("USD", "Natural Gas Storage"), ("USD", "Mortgage Delinquencies"), ("EUR", "EU Economic Forecasts")]


def test_housing_type_and_explicit_other_entries():
    for cur, title in HOUSING:
        assert cal.type_of(cur, title) == "housing", (cur, title)
    for cur, title in REVIEWED_OTHER:
        assert cal.TYPE_OF[(cur, title)] == "other", (cur, title)       # listed, not merely unlisted
    assert cal.type_of("USD", "NAHB Housing Market Index") == "surveys"   # a survey stays a survey
    p = cal.parse_export(dump([ev(t, c) for c, t in REVIEWED_OTHER[:3]] + [ev("Synthetic Index")]))
    assert p.unlisted_titles == [("USD", "Synthetic Index")]            # reviewed "other" titles are not unlisted
    assert set(p.events["type"]) == {"other", "unlisted"}                # 109(4c): the synthetic title is unlisted


def test_unknown_type_in_table_refused(tmp_path):
    (tmp_path / "t.json").write_text(json.dumps({"types": {"USD": {"X": "weather"}}}), encoding="utf-8")
    with pytest.raises(cal.CalendarError, match="unknown type"):
        cal.load_tables(types=tmp_path / "t.json")


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

def week_a():
    return dump([ev("A1", date="2026-11-16T08:30:00-05:00"), ev("A2", "GBP", date="2026-11-18T02:00:00-05:00")])


def week_b(forecast="0.3%"):
    return dump([ev("B1", date="2026-11-23T08:30:00-05:00", forecast=forecast),
                 ev("B2", "EUR", date="2026-11-24T04:00:00-05:00")])


def test_store_replaces_only_its_week_and_keeps_past_weeks(tmp_path):
    for raw in (week_a(), week_b()):
        cal.store(raw, cal.parse_export(raw), {"fetched_from": "test"}, tmp_path)
    ev1 = cal.load_events(tmp_path)
    assert sorted(ev1["week"].unique()) == ["2026-11-15", "2026-11-22"] and len(ev1) == 4
    a_rows = (tmp_path / "events.csv").read_text(encoding="utf-8").splitlines()
    a_rows = [r for r in a_rows if r.startswith("2026-11-15")]
    # The current week is fetched again with one event changed and one removed, one added.
    raw = dump([ev("B1", date="2026-11-23T08:30:00-05:00", forecast="0.9%"), ev("B3", "JPY", date="2026-11-25T18:50:00-05:00")])
    cal.store(raw, cal.parse_export(raw), {"fetched_from": "test"}, tmp_path)
    ev2 = cal.load_events(tmp_path)
    assert sorted(ev2[ev2["week"] == "2026-11-22"]["title"]) == ["B1", "B3"]
    assert ev2.set_index("title").loc["B1", "forecast_text"] == "0.9%"
    assert [r for r in (tmp_path / "events.csv").read_text(encoding="utf-8").splitlines()
            if r.startswith("2026-11-15")] == a_rows
    assert (tmp_path / "raw" / "2026-11-22.json").read_bytes() == raw
    assert (tmp_path / "raw" / "2026-11-15.json").read_bytes() == week_a()
    meta = json.loads((tmp_path / "calendar.meta.json").read_text(encoding="utf-8"))
    assert sorted(meta["weeks"]) == ["2026-11-15", "2026-11-22"] and meta["latest_week"] == "2026-11-22"
    assert meta["weeks"]["2026-11-22"]["week_end"] == "2026-11-28" and meta["weeks"]["2026-11-22"]["events"] == 2


def test_store_is_byte_stable(tmp_path):
    raw = week_a()
    cal.store(raw, cal.parse_export(raw), {"fetched_from": "test"}, tmp_path)
    first = json.loads((tmp_path / "calendar.meta.json").read_text(encoding="utf-8"))["weeks"]["2026-11-15"]
    data = lambda: {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.rglob("*")
                    if p.is_file() and p.name != "calendar.meta.json"}
    before = data()
    changed = cal.store(raw, cal.parse_export(raw), {"fetched_from": "test"}, tmp_path)
    assert [p.name for p in changed] in ([], ["calendar.meta.json"])
    assert data() == before
    again = json.loads((tmp_path / "calendar.meta.json").read_text(encoding="utf-8"))["weeks"]["2026-11-15"]
    assert again["unchanged_since"] == first["retrieved_utc"]
    assert b"\r\n" not in (tmp_path / "events.csv").read_bytes()


def test_store_csv_columns(tmp_path):
    raw = dump([ev(forecast="25.5K", previous="")])
    cal.store(raw, cal.parse_export(raw), {}, tmp_path)
    head, row = (tmp_path / "events.csv").read_text(encoding="utf-8").splitlines()
    assert head.split(",") == cal.COLUMNS
    df = cal.load_events(tmp_path)
    assert df.iloc[0]["forecast_value"] == "25.5" and df.iloc[0]["previous_value"] == "" \
        and df.iloc[0]["previous_text"] == ""


# ---------------------------------------------------------------------------
# --from-dir (decision 59(7))
# ---------------------------------------------------------------------------

BROWSER_NAME = "ff_calendar_thisweek.json"


def test_from_dir_imports_browser_default_name(tmp_path):
    src, base = tmp_path / "downloads", tmp_path / "cal"
    src.mkdir()
    (src / BROWSER_NAME).write_bytes(week_a())
    done = cal.import_from_dir(src, base)
    assert [(n, p.week) for n, p in done] == [(BROWSER_NAME, dt.date(2026, 11, 15))]
    meta = json.loads((base / "calendar.meta.json").read_text(encoding="utf-8"))["weeks"]["2026-11-15"]
    assert meta["fetched_from"] == "local files (--from-dir)" and meta["file"] == BROWSER_NAME   # 79(2): no folder
    assert (base / "raw" / "2026-11-15.json").read_bytes() == week_a()


@pytest.mark.parametrize("content,msg", [
    (json.dumps({"title": "x"}), "non-empty list"),
    (json.dumps([{"title": "A", "country": "USD", "date": "2026-11-16T08:30:00-05:00"}]), "lacks"),
    ("<html>Just a moment...</html>", "not JSON"),
])
def test_from_dir_refuses_non_export_and_writes_nothing(tmp_path, content, msg):
    src, base = tmp_path / "downloads", tmp_path / "cal"
    src.mkdir()
    (src / "a_good.json").write_bytes(week_a())          # checked first, but nothing is written when any file fails
    (src / "b_bad.json").write_text(content, encoding="utf-8")
    with pytest.raises(cal.CalendarError, match=msg):
        cal.import_from_dir(src, base)
    assert not base.exists() or not any(base.rglob("*.*"))


def test_from_dir_refuses_two_weeks(tmp_path):
    src, base = tmp_path / "downloads", tmp_path / "cal"
    src.mkdir()
    (src / "x.json").write_bytes(dump([ev("A"), ev("B", date="2026-11-23T08:30:00-05:00")]))
    with pytest.raises(cal.CalendarError, match="span 2 weeks"):
        cal.import_from_dir(src, base)
    assert not base.exists() or not any(base.rglob("*.*"))


def test_from_dir_empty_folder(tmp_path):
    with pytest.raises(cal.CalendarError, match="no .json"):
        cal.import_from_dir(tmp_path)


def test_cli_from_dir_takes_lock_and_makes_no_requests(tmp_path, monkeypatch):
    from macrolab import cli, lock

    src, base = tmp_path / "downloads", tmp_path / "cal"
    src.mkdir()
    (src / BROWSER_NAME).write_bytes(week_a())
    monkeypatch.setattr(cal, "CAL_DIR", base)
    monkeypatch.setattr(lock, "LOCK_PATH", tmp_path / ".update.lock")
    seen = []
    monkeypatch.setattr(cal, "curl_get", lambda *a, **k: seen.append(a) or 0)
    real = lock.acquire

    def spy(owner, command="", path=None):
        seen.append(("lock", owner, command))
        return real(owner, command, path)
    monkeypatch.setattr(lock, "acquire", spy)
    assert cli.main(["fetch-calendar", "--from-dir", str(src)]) == 0
    assert seen == [("lock", "cli", "fetch-calendar")]
    assert (base / "raw" / "2026-11-15.json").exists()


# ---------------------------------------------------------------------------
# Live fetch logic, with a fake downloader (no requests)
# ---------------------------------------------------------------------------

PAGE = ('<div>Weekly Export</div><a href="https://nfs.faireconomy.media/ff_calendar_thisweek.json?version=abc123">'
        'JSON</a>')


def fake_get(responses):
    calls = []

    def get(url, dest, headers=None):
        calls.append(url)
        code, body = responses[len(calls) - 1]
        Path(dest).write_bytes(body)
        if headers is not None:
            Path(headers).write_text('HTTP/1.1 200 OK\r\netag: W/"x1"\r\nlast-modified: Sat, 21 Nov 2026\r\n',
                                     encoding="latin-1")
        return code
    return get, calls


def test_live_fetch_uses_link_as_published(tmp_path):
    get, calls = fake_get([(200, PAGE.encode()), (200, week_a())])
    p = cal.fetch_live(tmp_path / "tmp", get, tmp_path / "cal", log=lambda s: None)
    assert calls == [cal.CALENDAR_PAGE, "https://nfs.faireconomy.media/ff_calendar_thisweek.json?version=abc123"]
    m = json.loads((tmp_path / "cal" / "calendar.meta.json").read_text(encoding="utf-8"))["weeks"][str(p.week)]
    assert m["export_link"].endswith("version=abc123") and m["etag"] == 'W/"x1"' and m["fetched_from"] == "download"
    assert len(cal.LIVE_PLAN) == 2


@pytest.mark.parametrize("responses,n_calls", [
    ([(403, b"Forbidden")], 1),
    ([(200, b"<html><title>Just a moment...</title></html>")], 1),
    ([(200, PAGE.encode()), (429, b"")], 2),
    ([(200, PAGE.encode()), (200, b"<html>Just a moment...</html>")], 2),
])
def test_live_fetch_stops_on_refusal_and_names_fallback(tmp_path, responses, n_calls):
    get, calls = fake_get(responses)
    with pytest.raises(cal.CalendarError, match="fetch-calendar --from-dir") as exc:
        cal.fetch_live(tmp_path / "tmp", get, tmp_path / "cal", log=lambda s: None)
    assert "stopped" in str(exc.value) and len(calls) == n_calls
    assert not (tmp_path / "cal").exists()


def test_export_link_requires_the_panel():
    with pytest.raises(cal.CalendarError):
        cal.export_link("<a href='https://nfs.faireconomy.media/ff_calendar_thisweek.json?version=1'>")
    with pytest.raises(cal.CalendarError):
        cal.export_link("Weekly Export, no link")
    assert cal.export_link(PAGE.replace("?", "?").replace("version=abc123", "version=abc123")).endswith("abc123")


# ---------------------------------------------------------------------------
# Repository rules
# ---------------------------------------------------------------------------

@nd.needs(".gitignore")
def test_gitignore_has_calendar_folder():
    lines = (series.PROJECT_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "data/calendar/" in lines


def test_no_calendar_data_tracked():
    import subprocess
    out = subprocess.run(["git", "ls-files", "data/calendar"], cwd=series.PROJECT_ROOT, capture_output=True,
                         text=True).stdout
    assert out.strip() == ""


# ---------------------------------------------------------------------------
# API and page
# ---------------------------------------------------------------------------

@pytest.fixture
def cal_client(tmp_path, monkeypatch):
    from macrolab.app import app
    base = tmp_path / "cal"
    monkeypatch.setattr(cal, "CAL_DIR", base)
    return TestClient(app), base


def test_api_not_yet_fetched(cal_client):
    client, _ = cal_client
    j = client.get("/api/calendar").json()
    assert j["fetched"] is False and j["stored"] is False and j["events"] == [] and "--from-dir" in j["fallback"]
    assert client.get("/api/calendar/weeks").json()["weeks"] == []


def test_api_shapes_and_navigation(cal_client):
    client, base = cal_client
    for raw in (week_a(), week_b()):
        cal.store(raw, cal.parse_export(raw), {"fetched_from": "test"}, base)
    w = client.get("/api/calendar/weeks").json()
    assert w["weeks"] == ["2026-11-15", "2026-11-22"] and w["credit"] == cal.CREDIT
    j = client.get("/api/calendar?week=2026-11-15").json()
    assert j["stored"] and j["previous_week"] is None and j["next_week"] == "2026-11-22"
    assert j["week_end"] == "2026-11-21" and j["credit"] == cal.CREDIT
    e = j["events"][0]
    assert set(e) >= {"uid", "title", "currency", "country_from_title", "impact", "type", "forecast_text",
                      "forecast_value", "forecast_unit", "previous_text", "previous_value", "previous_unit",
                      "time_raw", "time_utc", "date_ny", "time_ny", "tz_ny"}
    assert (e["title"], e["date_ny"], e["time_ny"], e["tz_ny"], e["forecast_value"]) == \
        ("A1", "2026-11-16", "08:30", "EST", 0.3)
    j = client.get("/api/calendar?week=2026-11-22").json()
    assert j["previous_week"] == "2026-11-15" and j["next_week"] is None
    j = client.get("/api/calendar?week=2026-11-29").json()       # not stored
    assert j["stored"] is False and j["events"] == [] and j["previous_week"] == "2026-11-22"
    assert client.get("/api/calendar?week=2026-11-16").status_code == 400      # a Monday
    assert client.get("/api/calendar?week=soon").status_code == 400


def test_api_default_is_current_new_york_week(cal_client):
    j = cal_client[0].get("/api/calendar").json()
    assert j["week"] == cal.current_week()
    now = dt.datetime(2026, 11, 22, 3, 0, tzinfo=dt.timezone.utc)                # Sat 22:00 New York
    v = cal.week_view(None, now=now)
    assert v["week"] == "2026-11-15" and v["today"] == "2026-11-21" and v["tomorrow"] == "2026-11-22"


def test_page_and_links(cal_client):
    client, _ = cal_client
    page = client.get("/calendar").text
    for needle in ('id="cal-today"', 'id="cal-weekview"', 'id="f-currency"', 'id="f-impact"', 'id="f-type"',
                   'id="f-country"', 'id="cal-prev"', 'id="cal-next"', "Today and tomorrow", "/static/js/calendar.js"):
        assert needle in page
    assert 'href="/calendar"' in client.get("/").text and 'href="/calendar"' in client.get("/curves").text
    js = client.get("/static/js/calendar.js").text
    assert "localStorage" in js and "try" in js and "No events stored for this week." in js \
        and "Calendar not yet fetched." in js
    assert "forexfactory" not in js.lower() and "faireconomy" not in js.lower()   # the page never fetches
    assert client.get("/static/js/calendar_core.js").status_code == 200
    assert client.get("/static/css/calendar.css").status_code == 200
