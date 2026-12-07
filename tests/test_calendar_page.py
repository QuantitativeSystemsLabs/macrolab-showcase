"""Decision 110: Forex Factory actuals from the calendar page (parser, store, join, reads, watch, surprise, cross-check).

A synthetic page built to the real structure (tests/fixtures/calendar_page/synthetic.html, invented titles and values;
no Forex Factory content, decision 58), synthetic exports and temporary folders; no network. One local-only test reads
the git-ignored probe copy of 25 Nov 2026 and is skipped where it is absent (the runner)."""

import datetime as dt
import json
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from macrolab import calendar as cal
from macrolab import calendar_link as cl
from macrolab import calendar_page as cp
from macrolab import calendar_watch as cw
from macrolab import lock as _lock
from tests.test_calendar_link import E, UK_CPI, US_CPI, US_GDP, stores  # noqa: F401  (pytest fixture)

UTC = dt.timezone.utc
NY = cal.NY
FIX = Path(__file__).parent / "fixtures" / "calendar_page" / "synthetic.html"
PAGE = FIX.read_bytes()
HDR = "HTTP/1.1 200 OK\r\ncontent-type: text/html; charset=ISO-8859-1\r\n\r\n"
PROBE = Path(__file__).parent.parent / "logs" / "probe" / "calendar_page" / "20261125T154143Z.html"


def ny(d, h, m=0, s=0):
    return dt.datetime(2026, 11, d, h, m, s, tzinfo=NY).astimezone(UTC)


def export_week(extra=()):
    """The synthetic export of the week of 22 Nov: event A twice (08:30 and 10:00), B, C, D and the holiday; not E."""
    def x(title, cur, when, impact="High", forecast="0.3%", previous="0.2%"):
        return {"title": title, "country": cur, "date": when, "impact": impact, "forecast": forecast, "previous": previous}
    evs = [x("Synthetic Index A", "USD", "2026-11-25T08:30:00-05:00"),
           x("Synthetic Index A", "USD", "2026-11-25T10:00:00-05:00", "Medium", "0.3%", "0.3%"),
           x("Synthetic Count B", "USD", "2026-11-25T08:30:00-05:00", "Low", "201K", "203K"),
           x("Indice Synthétique C", "EUR", "2026-11-25T04:00:00-05:00", "Medium", "1.0%", "0.9%"),
           x("Synthetic Talk D", "USD", "2026-11-25T12:00:00-05:00", "Low", "", ""),
           x("Synthetic Holiday", "JPY", "2026-11-25T00:00:00-05:00", "Holiday", "", "")] + list(extra)
    return json.dumps(evs, ensure_ascii=False).encode("utf-8")


@pytest.fixture()
def base(tmp_path):
    b = tmp_path / "calendar"
    raw = export_week()
    cal.store(raw, cal.parse_export(raw), {"fetched_from": "download"}, b)
    return b


def page_variant(**changes):
    """The fixture with field changes per event id: {9002: {"actual": "0.5%"}}."""
    text = PAGE.decode("latin-1")
    block = cp.days_block(text)
    days = json.loads(block)
    for d in days:
        for e in d["events"]:
            for k, v in changes.get(str(e["id"]), {}).items():
                if v is None:
                    e.pop(k, None)
                else:
                    e[k] = v
    new = json.dumps(days, ensure_ascii=False, separators=(",", ":"))
    return text.replace(block, new).encode("latin-1")


class FakeGet:
    def __init__(self, answers):
        self.answers, self.calls = list(answers), 0

    def __call__(self, url, dest, hdr):
        assert url == cp.PAGE_URL
        self.calls += 1
        code, body, headers = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        Path(dest).write_bytes(body)
        Path(hdr).write_text(headers, encoding="latin-1")
        return code


def ok(body=PAGE):
    return (200, body, HDR)


# ---------------------------------------------------------------------------
# A1: the parser
# ---------------------------------------------------------------------------

def test_parser_reads_the_synthetic_page_with_its_declared_charset():
    ev = cp.parse_page(PAGE, HDR)
    assert len(ev) == 7
    c = [e for e in ev if e["page_id"] == "9004"][0]
    assert c["title"] == "Indice Synthétique C" and c["currency"] == "EUR"          # 0xE9 decoded as ISO-8859-1
    assert c["time_ny"] == "04:00" and c["date_ny"] == "2026-11-25" and c["time_utc"] == "2026-11-25T09:00:00Z"
    a = [e for e in ev if e["page_id"] == "9001"][0]
    assert (a["actual_text"], a["actual_value"], a["actual_unit"]) == ("0.4%", 0.4, "%")
    assert (a["revision_text"], a["revision_value"], a["actual_better_worse"], a["revision_better_worse"]) == ("0.1%", 0.1, 1, 2)
    assert a["impact"] == "High" and a["timed"] and a["week"] == "2026-11-22"
    b = [e for e in ev if e["page_id"] == "9003"][0]
    assert (b["actual_value"], b["actual_unit"]) == (189.0, "K")
    hol = [e for e in ev if e["page_id"] == "9006"][0]
    assert hol["time_label"] == "All Day" and not hol["timed"] and hol["impact"] == "Holiday"
    # Decoded as UTF-8 instead, the 0xE9 byte is not "é": the declared charset matters.
    wrong = cp.parse_page(PAGE, "content-type: text/html; charset=UTF-8")
    assert [e for e in wrong if e["page_id"] == "9004"][0]["title"] != "Indice Synthétique C"
    assert cp.charset_of(None, b'<meta charset="utf-8">') == "utf-8" and cp.charset_of(HDR, b"") == "ISO-8859-1"


def test_two_identical_copies_are_accepted_and_differing_copies_refused():
    text = PAGE.decode("latin-1")
    assert text.count("window.calendarComponentStates[1]") == 2
    second = text.rindex("window.calendarComponentStates[1]")
    bad = (text[:second] + text[second:].replace("0.4%", "0.5%", 1)).encode("latin-1")
    with pytest.raises(cp.PageFormatError, match="copies of the data block differ"):
        cp.parse_page(bad, HDR)


@pytest.mark.parametrize("body, why", [
    (b"<html>no block here</html>", "no window.calendarComponentStates"),
    (PAGE.decode("latin-1").replace('"events":[', '"events":[{,').encode("latin-1"), "not JSON"),
    (page_variant(**{"9003": {"previous": None}}), "without previous"),
    (page_variant(**{"9003": {"dateline": "soon"}}), "dateline is not a number"),
])
def test_format_changed_cases(body, why):
    with pytest.raises(cp.PageFormatError, match=why):
        cp.parse_page(body, HDR)


def test_format_changed_writes_nothing_and_records_the_reason(base):
    get = FakeGet([ok(b"<html>no block</html>")])
    r = cp.read_page_actuals("button", ny(25, 9), base, get=get)
    assert r["result"] == "format changed" and r["line"] == cp.LINE_FORMAT
    assert not (base / "actuals.csv").exists()
    m = cp.read_meta(base)
    assert m["status"] == "format changed" and "no window.calendarComponentStates" in m["reason"]
    assert cal.actuals_status(base, ny(25, 9))["dot"] == "amber"
    # The calendar keeps working from the export.
    assert len(cal.week_view("2026-11-22", base, ny(25, 9))["events"]) == 6


# ---------------------------------------------------------------------------
# A2: the join (decision 110(1)) and the store
# ---------------------------------------------------------------------------

def test_join_duplicate_tiebreak_then_id_and_a_page_only_event(base):
    cp.read_page_actuals("from-dir", ny(25, 9), base, page=PAGE, headers=HDR, latency_file=base / "lat.jsonl")
    rows = cp.load_actuals(base).set_index("page_id")
    ex = cal.load_events(base)
    uid = lambda t, ts: ex[(ex["title"] == t) & (ex["time_utc"] == ts)]["uid"].iloc[0]
    assert rows.loc["9001", "uid"] == uid("Synthetic Index A", "2026-11-25T13:30:00Z")     # same title, same day: by time
    assert rows.loc["9002", "uid"] == uid("Synthetic Index A", "2026-11-25T15:00:00Z")
    assert rows.loc["9007", "uid"] == "" and rows.loc["9007", "page_only"] == "1"            # not in the export
    # A later read matches by id alone: a page whose event 9001 is renamed keeps its export uid.
    cp.read_page_actuals("from-dir", ny(25, 9, 1), base, page=page_variant(**{"9001": {"name": "Renamed A"}}),
                         headers=HDR, latency_file=base / "lat.jsonl")
    assert cp.load_actuals(base).set_index("page_id").loc["9001", "uid"] == uid("Synthetic Index A", "2026-11-25T13:30:00Z")
    v = cal.week_view("2026-11-22", base, ny(25, 11))
    added = [e for e in v["events"] if e["page_only"]]
    assert [e["title"] for e in added] == ["Synthetic Added E"] and added[0]["uid"] == "p9007"
    assert len(v["events"]) == 7


def test_store_changes_only_rows_whose_fields_changed(base):
    cp.read_page_actuals("from-dir", ny(25, 9), base, page=PAGE, headers=HDR, latency_file=base / "lat.jsonl")
    first = (base / "actuals.csv").read_bytes()
    cp.read_page_actuals("from-dir", ny(25, 9, 5), base, page=PAGE, headers=HDR, latency_file=base / "lat.jsonl")
    assert (base / "actuals.csv").read_bytes() == first                       # same page: the file is untouched
    cp.read_page_actuals("from-dir", ny(25, 10, 0, 20), base, page=page_variant(**{"9002": {"actual": "0.5%"}}),
                         headers=HDR, latency_file=base / "lat.jsonl")
    old = pd.read_csv(pd.io.common.BytesIO(first), dtype=str, keep_default_na=False).set_index("page_id")
    new = cp.load_actuals(base).set_index("page_id")
    changed = [i for i in new.index if not new.loc[i].equals(old.loc[i])]
    assert changed == ["9002"] and new.loc["9002", "first_seen_utc"] == "2026-11-25T15:00:20Z"
    # A changed actual after first seen sets revised_utc.
    cp.read_page_actuals("from-dir", ny(25, 10, 5), base, page=page_variant(**{"9002": {"actual": "0.6%"}}),
                         headers=HDR, latency_file=base / "lat.jsonl")
    r = cp.load_actuals(base).set_index("page_id").loc["9002"]
    assert r["first_seen_utc"] == "2026-11-25T15:00:20Z" and r["revised_utc"] == "2026-11-25T15:05:00Z"


def test_latency_log_brackets_the_first_read_that_found_the_actual(base):
    lat = base / "lat.jsonl"
    get = FakeGet([ok(page_variant(**{"9002": {"actual": ""}})), ok(page_variant(**{"9002": {"actual": "0.5%"}}))])
    cp.read_page_actuals("watch", ny(25, 10, 0, 5), base, get=get, latency_file=lat)
    lat.write_text("", encoding="utf-8")                                     # only the second read's finding matters
    cp.read_page_actuals("watch", ny(25, 10, 0, 20), base, get=get, latency_file=lat)
    rec = [json.loads(x) for x in lat.read_text(encoding="utf-8").splitlines()]
    assert len(rec) == 1 and rec[0]["page_id"] == "9002" and rec[0]["trigger"] == "watch"
    assert (rec[0]["x_s"], rec[0]["y_s"]) == (5.0, 20.0)                     # the bracket [T+5, T+20]


# ---------------------------------------------------------------------------
# A3: spacing, the stop for the New York day, the export link, the lock
# ---------------------------------------------------------------------------

def test_read_spacing(base):
    get = FakeGet([ok()])
    t0 = ny(25, 9)
    assert cp.read_page_actuals("button", t0, base, get=get, latency_file=base / "l")["result"] == "ok"
    r = cp.read_page_actuals("button", t0 + dt.timedelta(seconds=5), base, get=get)
    assert r["result"] == "spaced" and r["seconds_until"] == 5                # button: 10 s
    assert cp.read_page_actuals("watch", t0 + dt.timedelta(seconds=3), base, get=get)["seconds_until"] == 2   # any: 5 s
    assert cp.read_page_actuals("watch", t0 + dt.timedelta(seconds=5), base, get=get, latency_file=base / "l")["result"] == "ok"
    assert cp.read_page_actuals("button", t0 + dt.timedelta(seconds=8), base, get=get)["seconds_until"] == 2   # 5 s after the watch read
    assert cp.read_page_actuals("button", t0 + dt.timedelta(seconds=10), base, get=get, latency_file=base / "l")["result"] == "ok"
    assert get.calls == 3


@pytest.mark.parametrize("answer", [(403, b"Forbidden", HDR), (429, b"", HDR),
                                    (302, b"", "HTTP/1.1 302 Found\r\nlocation: https://validate.example/\r\n\r\n"),
                                    (200, b"<html><title>Just a moment...</title></html>", HDR), (0, b"", "")])
def test_a_refusal_stops_live_reads_until_the_next_new_york_day_even_after_a_restart(base, answer):
    get = FakeGet([answer])
    r = cp.read_page_actuals("watch", ny(25, 9), base, get=get)
    assert r["result"] == "stopped" and "fetch-calendar --from-dir" in r["line"] and get.calls == 1
    assert not (base / "actuals.csv").exists()
    # A new process (the server restarted) reads the stop from actuals.meta.json: no request.
    get2 = FakeGet([ok()])
    for trig in ("button", "watch", "load"):
        assert cp.read_page_actuals(trig, ny(25, 23, 59), base, get=get2)["result"] == "stopped"
    assert get2.calls == 0
    assert cal.actuals_status(base, ny(25, 12))["dot"] == "red"
    assert cp.read_page_actuals("from-dir", ny(25, 12), base, page=PAGE, latency_file=base / "l")["result"] == "ok"
    # The next New York day (Thu 26 Nov 00:00 New York is 05:00 UTC): reads again.
    assert cp.read_page_actuals("button", ny(26, 0, 0, 1), base, get=get2, latency_file=base / "l")["result"] == "ok"
    assert get2.calls == 1


def test_each_read_stores_the_export_link_for_the_calendar_check(base):
    cp.read_page_actuals("button", ny(25, 9), base, get=FakeGet([ok()]), latency_file=base / "l")
    m = cp.read_meta(base)
    assert m["export_link"].endswith("version=0123456789abcdef0123456789abcdef")
    assert m["export_version"] == "0123456789abcdef0123456789abcdef" and m["page_read_utc"] == "2026-11-25T14:00:00Z"


def test_an_actuals_write_does_not_wait_for_the_update_lock(base, tmp_path):
    held = _lock.acquire("scheduled", "update (test)", base / ".update.lock")
    try:
        start = dt.datetime.now()
        r = cp.read_page_actuals("from-dir", ny(25, 9), base, page=PAGE, latency_file=base / "l")
        assert r["result"] == "ok" and (dt.datetime.now() - start).total_seconds() < 5
    finally:
        held.release()
    # Its own lock held by someone else: "busy", never waiting.
    other = _lock.acquire("cli", "another read", cp.lock_path(base), pid=1, alive=lambda pid: True)
    try:
        assert cp.read_page_actuals("from-dir", ny(25, 9), base, page=PAGE)["result"] == "busy"
    finally:
        _lock.release(cp.lock_path(base))


# ---------------------------------------------------------------------------
# A4: the release watch (fake clock)
# ---------------------------------------------------------------------------

def make_watch(base, pages):
    get = FakeGet(pages)
    reads = []

    def read(trigger, now):
        reads.append((trigger, now))
        return cp.read_page_actuals(trigger, now, base, get=get, latency_file=base / "lat.jsonl")
    return cw.Watch(base, read=read), reads, get


def test_watch_schedule_and_stop_once_every_event_has_an_actual(base, monkeypatch):
    monkeypatch.delenv("MACROLAB_ACTUALS_WATCH", raising=False)
    empty = page_variant(**{"9001": {"actual": ""}, "9003": {"actual": ""}, "9002": {"actual": ""}})
    half = page_variant(**{"9003": {"actual": ""}, "9002": {"actual": ""}})          # A at 08:30 in, B not yet
    full_830 = page_variant(**{"9002": {"actual": ""}})
    w, reads, _ = make_watch(base, [ok(empty), ok(empty), ok(half), ok(full_830)])
    T = ny(25, 8, 30)
    w.step(ny(25, 8, 0))                                     # before: plan built from today's qualifying events
    times = sorted(w.slots)
    # Qualifying in USD, EUR, GBP, JPY: C 04:00 (EUR), A and B 08:30, E 09:15 (previous only), A 10:00; not the
    # speech D (no forecast or previous) nor the All Day holiday. C at 04:00 was more than 300 s past when first
    # seen: one catch-up read (load), which found its actual; no schedule for it.
    assert times == ["2026-11-25T09:00:00Z", "2026-11-25T13:30:00Z", "2026-11-25T14:15:00Z", "2026-11-25T15:00:00Z"]
    assert [t for t, _ in reads] == ["load"] and w.slots["2026-11-25T09:00:00Z"].done
    reads.clear()
    for s in range(0, 400):
        w.step(T + dt.timedelta(seconds=s))
    at = [round((t - T).total_seconds()) for trig, t in reads if trig == "watch"]
    assert at == [5, 20, 60]                                 # stopped after T+60: A and B both have actuals
    assert w.slots["2026-11-25T13:30:00Z"].done


def test_watch_catch_up_for_a_time_already_past_and_the_currency_filter(base, monkeypatch):
    monkeypatch.delenv("MACROLAB_ACTUALS_WATCH", raising=False)
    empty = page_variant(**{"9001": {"actual": ""}, "9003": {"actual": ""}})
    w, reads, _ = make_watch(base, [ok(empty)])
    start = ny(25, 8, 40)                                    # 600 s after the 08:30 release: one catch-up, no schedule
    for s in range(0, 300):
        w.step(start + dt.timedelta(seconds=s))
    assert [t for t, _ in reads] == ["load"]
    cw.set_currencies(["EUR"], base)                         # the page posts its saved currencies (110(6))
    w2, _, _ = make_watch(base, [ok()])
    w2.step(ny(25, 3, 0))
    assert sorted(w2.slots) == ["2026-11-25T09:00:00Z"]       # only the EUR event
    assert cw.currencies(base) == ["EUR"]
    with pytest.raises(ValueError):
        cw.set_currencies(["usd"], base)


def test_load_catch_up_rule(base, monkeypatch):
    monkeypatch.delenv("MACROLAB_ACTUALS_WATCH", raising=False)
    calls = []
    assert cw.maybe_catch_up(ny(25, 9), base, read=calls.append, background=False)      # past events, no read yet
    cp.read_page_actuals("from-dir", ny(25, 9), base, page=page_variant(**{"9003": {"actual": ""}}), latency_file=base / "l")
    m = cp.read_meta(base)
    cp._write(base, None, {**m, "last_live_read_utc": cp._iso(ny(25, 9))})
    assert not cw.maybe_catch_up(ny(25, 9, 1), base, read=calls.append, background=False)   # last live read < 60 s
    assert cw.maybe_catch_up(ny(25, 9, 1, 1), base, read=calls.append, background=False)
    monkeypatch.setenv("MACROLAB_ACTUALS_WATCH", "off")
    assert not cw.maybe_catch_up(ny(25, 9, 5), base, read=calls.append, background=False)
    assert calls == ["load", "load"]


# ---------------------------------------------------------------------------
# A8: surprise
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("actual, forecast, text", [
    ("0.4%", "0.3%", "+0.1%"), ("189K", "201K", "−12K"), ("4.3%", "3.5%", "+0.8%"), ("0.3%", "0.3%", "0.0%"),
    ("-0.04%", "0.0%", "0.0%"), ("2.25%", "2.20%", "+0.05%"), ("1.1M", "2.0M", "−0.9M"), ("52.3", "51", "+1"),
])
def test_surprise(actual, forecast, text):
    assert cp.surprise(actual, forecast)["text"] == text


@pytest.mark.parametrize("actual, forecast", [("0.4%", "0.3K"), ("0.4%", ""), ("<1.0%", "0.5%"), ("", "0.3%")])
def test_no_surprise_without_two_plain_numbers_in_one_unit(actual, forecast):
    assert cp.surprise(actual, forecast) is None


# ---------------------------------------------------------------------------
# A9: the official cross-check
# ---------------------------------------------------------------------------

def gb_cpi(day="2026-11-18"):
    return {"currency": "GBP", "title": "CPI y/y", "date_ny": day, "time_utc": f"{day}T07:00:00Z"}


def act(text, revision=None):
    v, u = cal.parse_number(text)
    rv = None
    if revision:
        x, y = cal.parse_number(revision)
        rv = {"text": revision, "value": x, "unit": y}
    return {"text": text, "value": v, "unit": u, "revision": rv}


def test_cross_check_first_release_and_prior_period_revision(stores):
    table = {(UK_CPI["currency"], UK_CPI["title"]): UK_CPI}
    now = dt.datetime(2026, 11, 18, 15, tzinfo=UTC)
    c = cl.cross_check(gb_cpi(), act("3.6%", "3.5%"), now, table, stores)
    assert (c["mark"], c["basis"], c["official_text"], c["period"]) == ("✓", "first release", "3.6%", "2026-10")
    assert c["source_label"] == "ONS MM23 D7G7, released 18 Nov 2026"
    rc = c["revision_check"]
    assert (rc["mark"], rc["period"], rc["official_text"]) == ("✓", "2026-09", "3.5%")       # 3.46 -> 3.5 on 18 Nov
    c = cl.cross_check(gb_cpi(), act("3.7%", "3.4%"), now, table, stores)
    assert c["mark"] == "≠" and c["revision_check"]["mark"] == "≠"
    assert cl.cross_check(gb_cpi(), act(""), now, table, stores) is None                       # no actual yet


def test_cross_check_latest_official_and_pending(stores):
    us = Path(stores.us)
    table = {(US_CPI["currency"], US_CPI["title"]): US_CPI}
    ev = {"currency": "USD", "title": "CPI y/y", "date_ny": "2026-11-13", "time_utc": "2026-11-13T13:30:00Z"}
    now = dt.datetime(2026, 11, 13, 18, tzinfo=UTC)
    (us / "CPIAUCNS.meta.json").write_text(json.dumps({"revised_retrieved_utc": "2026-11-13T17:41:00Z"}), encoding="utf-8")
    c = cl.cross_check(ev, act("3.9%"), now, table, stores)       # no vintages: the publishers' revised file
    assert (c["mark"], c["basis"], c["official_text"]) == ("✓", "latest official", "3.9%")    # (321 / 309 − 1) × 100
    (us / "CPIAUCNS.meta.json").write_text(json.dumps({"revised_retrieved_utc": "2026-11-13T12:41:00Z"}), encoding="utf-8")
    c = cl.cross_check(ev, act("3.9%"), now, table, stores)       # retrieved before the 08:30 release: pending
    assert c["mark"] == "pending" and "predates" in c["note"]
    # A period with nothing stored: pending.
    late = {**ev, "date_ny": "2026-12-10", "time_utc": "2026-12-10T13:30:00Z"}
    assert cl.cross_check(late, act("3.0%"), dt.datetime(2026, 12, 10, 18, tzinfo=UTC), table, stores)["mark"] == "pending"


def test_cross_check_first_release_from_a_us_vintage(stores):
    table = {(US_GDP["currency"], US_GDP["title"]): US_GDP}
    ev = {"currency": "USD", "title": US_GDP["title"], "date_ny": "2026-11-25", "time_utc": "2026-11-25T13:30:00Z"}
    c = cl.cross_check(ev, act("3.3%"), dt.datetime(2026, 11, 25, 18, tzinfo=UTC), table, stores)
    assert (c["mark"], c["basis"], c["period"]) == ("✓", "first release", "2026-Q3")


def test_week_view_carries_actual_surprise_revision_and_page_impact(base):
    cp.read_page_actuals("from-dir", ny(25, 9), base, page=PAGE, headers=HDR, latency_file=base / "l")
    v = cal.week_view("2026-11-22", base, ny(25, 11))
    a = [e for e in v["events"] if e["title"] == "Synthetic Index A" and e["time_ny"] == "08:30"][0]
    assert a["actual"]["text"] == "0.4%" and a["actual"]["surprise"]["text"] == "+0.1%"
    assert a["actual"]["better_worse"] == 1 and a["actual"]["revision"]["text"] == "0.1%"
    b = [e for e in v["events"] if e["title"] == "Synthetic Count B"][0]
    assert b["impact"] == "Low"
    a10 = [e for e in v["events"] if e["title"] == "Synthetic Index A" and e["time_ny"] == "10:00"][0]
    assert a10["impact"] == "Medium" and a10["actual"]["text"] is None
    c = [e for e in v["events"] if e["currency"] == "EUR"][0]
    assert c["impact"] == "Medium"
    assert v["actuals"]["line"] == "actuals: read 09:00:00"


def test_page_impact_replaces_the_exports(base):
    cp.read_page_actuals("from-dir", ny(25, 9), base, page=page_variant(**{"9003": {"impactName": "high"}}),
                         latency_file=base / "l")
    b = [e for e in cal.week_view("2026-11-22", base, ny(25, 11))["events"] if e["title"] == "Synthetic Count B"][0]
    assert b["impact"] == "High" and b["impact_export"] == "Low"


# ---------------------------------------------------------------------------
# A7, A10: the API and --from-dir
# ---------------------------------------------------------------------------

def test_api_endpoints_are_local_only_and_post_the_currencies(base, monkeypatch):
    from macrolab import app as web
    monkeypatch.setattr(cal, "CAL_DIR", base)
    monkeypatch.setenv("MACROLAB_ACTUALS_WATCH", "off")
    seen = []
    monkeypatch.setattr(cp, "read_page_actuals", lambda trigger, **k: seen.append(trigger) or {"result": "ok", "seconds_until": 10})
    c = TestClient(web.app)
    assert c.post("/api/calendar/refresh-actuals").json() == {"result": "ok", "seconds_until": 10} and seen == ["button"]
    assert c.post("/api/calendar/watch-currencies", json={"currencies": ["USD", "GBP"]}).json() == {"currencies": ["GBP", "USD"]}
    assert json.loads((base / "watch.json").read_text(encoding="utf-8"))["currencies"] == ["GBP", "USD"]
    assert c.post("/api/calendar/watch-currencies", json={"currencies": "USD"}).status_code == 400
    w = c.get("/api/calendar/watch").json()
    assert set(w) >= {"active", "next_read_utc", "last_read", "currencies", "enabled"} and w["enabled"] is False
    far = TestClient(web.app, client=("203.0.113.5", 1234))
    for path in ("/api/calendar/watch",):
        assert far.get(path).status_code == 403
    assert far.post("/api/calendar/refresh-actuals").status_code == 403
    assert far.post("/api/calendar/watch-currencies", json={"currencies": ["USD"]}).status_code == 403


def test_fetch_calendar_from_dir_accepts_a_saved_page(base, tmp_path, monkeypatch):
    from macrolab import cli
    from macrolab import lock
    # Decision 118(1)(b): the update lock in a temporary folder, so a live refresh holding the real one never fails this
    # test (fetch-* commands take the update lock in cli.main).
    monkeypatch.setattr(lock, "LOCK_PATH", tmp_path / ".update.lock")
    monkeypatch.setattr(cal, "CAL_DIR", base)
    folder = tmp_path / "saved"
    folder.mkdir()
    (folder / "Forex Factory calendar.html").write_bytes(PAGE)
    monkeypatch.setattr(cp, "latency_path", lambda: tmp_path / "lat.jsonl")
    assert cli.main(["fetch-calendar", "--from-dir", str(folder)]) == 0
    assert cp.read_meta(base)["last_ok_trigger"] == "from-dir" and len(cp.load_actuals(base)) == 7
    (folder / "Forex Factory calendar.html").write_bytes(b"<html>Just a moment...</html>")
    assert cli.main(["fetch-calendar", "--from-dir", str(folder)]) == 1


# ---------------------------------------------------------------------------
# Local only: the real probe copy (git-ignored; skipped where absent, which includes the runner)
# ---------------------------------------------------------------------------

@pytest.mark.skipif(not PROBE.exists(), reason="the probe copy of 25 Nov 2026 is local and git-ignored")
def test_the_real_probe_copy_parses():
    hdr = PROBE.with_suffix(".headers")
    ev = cp.parse_page(PROBE.read_bytes(), hdr.read_text(encoding="latin-1") if hdr.exists() else HDR)
    assert len(ev) == 76
    got = {e["title"]: e["actual_text"] for e in ev if e["currency"] == "USD" and e["date_ny"] == "2026-11-25"}
    assert [got[t] for t in ("Core PCE Price Index m/m", "Prelim GDP q/q", "Durable Goods Orders m/m",
                             "Unemployment Claims")] == ["0.3%", "4.3%", "0.2%", "189K"]
