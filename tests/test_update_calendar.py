"""Release calendar C-2: `calendar` as an `update` source (build spec decision 60(4)).

Fake downloader and synthetic weeks only: no network, no Forex Factory data (tests/fixtures/calendar/README.md)."""

import datetime as dt
import json
from pathlib import Path

import pytest

from macrolab import calendar as cal
from macrolab import update as up
from tests.test_update import NY, at, make_env

LINK1 = "https://nfs.faireconomy.media/ff_calendar_thisweek.json?version=aaa111"
LINK2 = "https://nfs.faireconomy.media/ff_calendar_thisweek.json?version=bbb222"
PAGE1 = f'<div>Weekly Export</div><a href="{LINK1}">JSON</a>'.encode()
PAGE2 = f'<div>Weekly Export</div><a href="{LINK2}">JSON</a>'.encode()
CHALLENGE = b"<html><head><title>Just a moment...</title></head></html>"


def ev(title, date, country="USD", forecast="0.3%"):
    return {"title": title, "country": country, "date": date, "impact": "High", "forecast": forecast,
            "previous": "0.2%"}


def week15(forecast="0.3%"):
    return json.dumps([ev("A1", "2026-11-16T08:30:00-05:00", forecast=forecast),
                       ev("A2", "2026-11-18T02:00:00-05:00", "GBP")]).encode()


def week22():
    return json.dumps([ev("B1", "2026-11-23T08:30:00-05:00"), ev("B2", "2026-11-24T04:00:00-05:00", "EUR"),
                       ev("B3", "2026-11-25T10:00:00-05:00")]).encode()


class FakeHttp:
    """Scripted answers: (status, body, etag). Records (url, request headers)."""

    def __init__(self, answers):
        self.answers, self.calls = list(answers), []

    def __call__(self, url, dest, hdr, headers):
        self.calls.append((url, dict(headers)))
        code, body, etag = self.answers.pop(0)
        Path(dest).write_bytes(body)
        h = f"HTTP/1.1 {code} X\r\n" + (f'etag: {etag}\r\n' if etag else "") + \
            "last-modified: Sat, 21 Nov 2026 18:42:15 GMT\r\n\r\n"
        Path(hdr).write_text(h, encoding="latin-1")
        return code


def env_with(tmp_path, now, answers, seed=True, page_read=at(2026, 11, 21, 14, 30)):
    env = make_env(tmp_path, now=now)
    env.http = FakeHttp(answers)
    if seed:                       # week of 15 Nov stored by a C-2 check that read the page on Sat 21 Nov
        raw = week15()
        cal.store(raw, cal.parse_export(raw), {"export_link": LINK1, "etag": 'W/"e1"', "fetched_from": "download"},
                  env.calendar_dir,
                  top={"export_link": LINK1, "export_version": "aaa111", "etag": 'W/"e1"',
                       "page_read_utc": up._iso(page_read), "page_read_week": cal.week_start(page_read).isoformat()})
    return env


def snapshot(env):
    return {p.relative_to(env.calendar_dir).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in Path(env.calendar_dir).rglob("*") if p.is_file()}


def data_snapshot(env):
    return {k: v for k, v in snapshot(env).items() if k != "calendar.meta.json"}


def run(env):
    return up.run("cli", sources=["calendar"], env=env, on_line=lambda s: None)


def meta(env):
    return json.loads((Path(env.calendar_dir) / "calendar.meta.json").read_text(encoding="utf-8"))


def cstate(env):
    return up.read_state(env)["calendar"]["calendar"]


# ---------------------------------------------------------------------------
# Responses
# ---------------------------------------------------------------------------

def test_304_writes_no_data_and_records_the_check(tmp_path):
    env = env_with(tmp_path, at(2026, 11, 21, 15, 0), [(304, b"", None)])
    before = data_snapshot(env)
    res = run(env)
    assert res.exit_code == 0 and res.outcomes[0].status == "no newer date" and res.outcomes[0].requests == 1
    assert data_snapshot(env) == before
    m = meta(env)
    assert m["last_update"]["result"] == "not modified" and m["last_update"]["checked_utc"] == "2026-11-21T20:00:00Z"
    assert m["etag"] == 'W/"e1"' and m["export_version"] == "aaa111" and m["latest_week"] == "2026-11-15"
    s = cstate(env)
    assert s["result"] == "not modified" and s["export_link"] == LINK1 and s["week_last_stored"] == "2026-11-15"


def test_if_none_match_sent_only_with_a_stored_etag(tmp_path):
    env = env_with(tmp_path, at(2026, 11, 21, 15, 0), [(304, b"", None)])
    run(env)
    assert env.http.calls == [(LINK1, {"If-None-Match": 'W/"e1"'})]
    # No ETag stored (and no link): the page is read, then a plain GET.
    env2 = env_with(tmp_path / "b", at(2026, 11, 21, 15, 0), [(200, PAGE1, None), (200, week15(), 'W/"e1"')],
                    seed=False)
    run(env2)
    assert env2.http.calls == [(cal.CALENDAR_PAGE, {}), (LINK1, {})]
    assert meta(env2)["etag"] == 'W/"e1"' and meta(env2)["page_read_week"] == "2026-11-15"


def test_200_same_week_new_content_replaces_its_rows_and_keeps_past_weeks(tmp_path):
    env = env_with(tmp_path, at(2026, 11, 23, 7, 5), [(200, week22(), 'W/"e2"')])
    run(env)                                                    # decision 110 A3: no weekly page read
    env.now = lambda: at(2026, 11, 24, 9, 5)
    changed = json.dumps([ev("B1", "2026-11-23T08:30:00-05:00", forecast="0.9%"),
                          ev("B4", "2026-11-26T10:00:00-05:00")]).encode()
    env.http.answers = [(200, changed, 'W/"e3"')]
    res = run(env)
    o = res.outcomes[0]
    assert o.status == "ok" and o.rows_added == 1 and o.rows_revised == 1 and o.last_date == "2026-11-22"
    ev_ = cal.load_events(env.calendar_dir)
    assert sorted(ev_[ev_["week"] == "2026-11-22"]["title"]) == ["B1", "B4"]
    assert sorted(ev_[ev_["week"] == "2026-11-15"]["title"]) == ["A1", "A2"]        # past week kept
    assert (Path(env.calendar_dir) / "raw" / "2026-11-15.json").read_bytes() == week15()
    assert meta(env)["etag"] == 'W/"e3"' and cstate(env)["result"] == "ok"


def test_200_identical_bytes_records_unchanged_and_rewrites_no_data(tmp_path):
    env = env_with(tmp_path, at(2026, 11, 21, 15, 0), [(200, week15(), 'W/"e1b"')])
    before = data_snapshot(env)
    first = meta(env)["weeks"]["2026-11-15"]["retrieved_utc"]
    res = run(env)
    assert res.outcomes[0].status == "no newer date"
    assert data_snapshot(env) == before
    m = meta(env)
    assert m["weeks"]["2026-11-15"]["unchanged_since"] == first and m["last_update"]["result"] == "unchanged"
    assert m["etag"] == 'W/"e1b"' and cstate(env)["result"] == "unchanged"
    # No page was read in this check: the recorded page read stays the seeded one (Sat 21 Nov 14:30 New York).
    assert m["page_read_utc"] == "2026-11-21T19:30:00Z" and cstate(env)["page_read_utc"] == "2026-11-21T19:30:00Z"


def test_a_c2_store_without_a_recorded_page_read_reads_the_page():
    # Top-level fields exist (written by C-2) but no page read recorded: nothing is derived from the week entries.
    m = {"export_link": LINK1, "etag": 'W/"e1"', "latest_week": "2026-11-15", "weeks": {"2026-11-15": {
        "export_link": LINK1, "fetched_from": "download", "retrieved_utc": "2026-11-21T19:42:59Z"}}}
    assert cal.link_state(m)["page_read_utc"] is None and cal.link_state(m)["page_read_week"] is None


def test_200_new_week_is_stored_as_a_new_week(tmp_path):
    env = env_with(tmp_path, at(2026, 11, 22, 19, 0), [(200, week22(), 'W/"e2"')])
    res = run(env)
    o = res.outcomes[0]
    assert o.status == "ok" and o.rows_added == 3 and o.requests == 1 and o.last_date == "2026-11-22"
    m = meta(env)
    assert sorted(m["weeks"]) == ["2026-11-15", "2026-11-22"] and m["week_last_stored"] == "2026-11-22"
    assert m["weeks"]["2026-11-22"]["fetched_from"] == "download" and m["weeks"]["2026-11-22"]["etag"] == 'W/"e2"'


def test_saturday_export_still_holding_the_past_week_is_not_an_error(tmp_path):
    # Sunday's first check: the export may still hold the week just ended (seen in C-1). Stored as that week.
    env = env_with(tmp_path, at(2026, 11, 22, 7, 5), [(200, week15("0.4%"), 'W/"e1c"')])
    res = run(env)
    assert res.exit_code == 0 and res.outcomes[0].status == "ok" and meta(env)["latest_week"] == "2026-11-15"


# ---------------------------------------------------------------------------
# When the calendar page is read
# ---------------------------------------------------------------------------

def test_no_weekly_page_read_any_more(tmp_path):
    # Decision 110 A3: C-2's weekly page read is gone; the actuals reader reads the page and stores the link.
    for when in (at(2026, 11, 22, 7, 5), at(2026, 11, 23, 7, 5), at(2026, 11, 29, 7, 5)):
        env = env_with(tmp_path / when.strftime("%d%H"), when, [(304, b"", None)])
        run(env)
        assert [u for u, _ in env.http.calls] == [LINK1], when


def write_actuals_meta(env, link, read):
    p = Path(env.calendar_dir) / "actuals.meta.json"
    p.write_text(json.dumps({"export_link": link, "export_version": cal.link_version(link),
                             "page_read_utc": up._iso(read), "status": "ok"}), encoding="utf-8")


def test_the_check_uses_the_link_the_actuals_reader_found(tmp_path):
    env = env_with(tmp_path, at(2026, 11, 23, 7, 5), [(304, b"", None)])
    write_actuals_meta(env, LINK2, at(2026, 11, 23, 6, 50))                 # newer than the seeded page read
    reqs, why = up.calendar_plan(env, env.now())
    assert [u for _, u in reqs] == [LINK2] and "calendar page read Mon 23 Nov 06:50 New York" in why
    run(env)
    assert [u for u, _ in env.http.calls] == [LINK2]
    m = meta(env)                                       # recorded in calendar.meta.json by the engine, under its lock
    assert m["export_link"] == LINK2 and m["export_version"] == "bbb222" and m["page_read_utc"] == "2026-11-23T11:50:00Z"
    # An older actuals read does not replace a newer stored link.
    env2 = env_with(tmp_path / "b", at(2026, 11, 23, 7, 5), [(304, b"", None)])
    write_actuals_meta(env2, LINK2, at(2026, 11, 20, 6, 50))
    assert [u for _, u in up.calendar_plan(env2, env2.now())[0]] == [LINK1]


def test_saturday_late_evening_is_still_the_same_week(tmp_path):
    # Sat 21 Nov 23:30 New York is Sun 04:30 UTC: still the week of 15 Nov, so no page read.
    env = env_with(tmp_path, at(2026, 11, 21, 23, 30), [(304, b"", None)])
    reqs, why = up.calendar_plan(env, env.now())
    assert [u for _, u in reqs] == [LINK1] and why.endswith("1 request")


def test_page_read_when_no_link_is_stored(tmp_path):
    env = env_with(tmp_path, at(2026, 11, 25, 9, 5), [(200, PAGE1, None), (200, week22(), 'W/"e2"')], seed=False)
    reqs, why = up.calendar_plan(env, env.now())
    assert [u for _, u in reqs] == [cal.CALENDAR_PAGE, up.CAL_EXPORT_FROM_PAGE]
    assert why.startswith("no export link stored") and why.endswith("2 requests")
    run(env)
    assert [u for u, _ in env.http.calls] == [cal.CALENDAR_PAGE, LINK1]


def test_changed_version_on_the_page_is_used_from_then_on(tmp_path):
    # A first run with no link stored reads the page (the only page read left in the engine, decision 110 A3).
    env = env_with(tmp_path, at(2026, 11, 22, 7, 5), [(200, PAGE2, None), (304, b"", None)])
    raw = week15()
    cal.store(raw, cal.parse_export(raw), {"fetched_from": "local files (--from-dir)"}, env.calendar_dir,
              top={"export_link": None, "etag": None, "page_read_utc": None, "page_read_week": None})
    run(env)
    assert env.http.calls[1][0] == LINK2
    assert meta(env)["export_link"] == LINK2 and meta(env)["export_version"] == "bbb222"
    env.now = lambda: at(2026, 11, 23, 7, 5)
    env.http.answers, env.http.calls = [(304, b"", None)], []
    run(env)
    assert [u for u, _ in env.http.calls] == [LINK2]
    assert env.http.calls == [(LINK2, {})]


def test_link_state_from_a_c1_store():
    # A C-1 store has no top-level fields: link, ETag and the page read come from the latest downloaded week.
    m = {"latest_week": "2026-11-15", "weeks": {"2026-11-15": {
        "export_link": LINK1, "etag": 'W/"e1"', "fetched_from": "download", "retrieved_utc": "2026-11-21T19:30:11Z"}}}
    st = cal.link_state(m)
    assert st["export_link"] == LINK1 and st["etag"] == 'W/"e1"' and st["export_version"] == "aaa111"
    assert st["page_read_week"] == "2026-11-15" and st["week_last_stored"] == "2026-11-15"
    m["weeks"]["2026-11-15"]["fetched_from"] = r"C:\some\folder"            # a --from-dir import read no page
    assert cal.link_state(m)["page_read_utc"] is None


# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("answers, n", [
    ([(403, b"Forbidden", None)], 1),                                   # export refused
    ([(429, b"", None)], 1),
    ([(200, CHALLENGE, None)], 1),                                      # challenge page instead of the export
    ([(0, b"", None)], 1),                                              # no answer
])
def test_refusal_fails_the_source_writes_nothing_and_names_the_fallback(tmp_path, answers, n):
    env = env_with(tmp_path, at(2026, 11, 21, 15, 0), answers)
    before = snapshot(env)
    res = run(env)
    o = res.outcomes[0]
    assert res.exit_code == 2 and o.status == "FAILED" and o.requests == n
    assert "fetch-calendar --from-dir" in o.reason
    assert snapshot(env) == before                                       # nothing written, meta included
    assert up.failures_today(env, "calendar", env.now()) == 1
    assert cstate(env)["result"] == "failed"
    f = [x for x in up.freshness(env, env.now()) if x["source"] == "calendar"][0]
    assert f["status"] == "failed" and "check failed 15:00" in f["line"]
    assert f["line"].endswith("Fallback: save the Weekly Export JSON and run fetch-calendar --from-dir")


@pytest.mark.parametrize("page", [(403, b"", None), (429, b"", None), (200, CHALLENGE, None),
                                  (200, b"<html>no panel</html>", None)])
def test_page_refusal_stops_before_the_export(tmp_path, page):
    env = env_with(tmp_path, at(2026, 11, 22, 7, 5), [page], seed=False)     # no link stored: the page is read
    before = snapshot(env)
    res = run(env)
    assert res.outcomes[0].status == "FAILED" and len(env.http.calls) == 1
    assert snapshot(env) == before


def test_three_failures_stop_it_for_the_day(tmp_path):
    env = env_with(tmp_path, at(2026, 11, 23, 7, 5), [(429, b"", None)] * 3)
    for hh in (7, 8, 9):                                         # a failed slot is retried at the next run
        env.now = lambda h=hh: at(2026, 11, 23, h, 5)
        assert up.decide("calendar", env, env.now())[0] is True
        run(env)
    go, why = up.decide("calendar", env, at(2026, 11, 23, 13, 5))
    assert go is False and why == "scheduled source: 3 failed attempts today; waits for tomorrow"
    assert up.decide("calendar", env, at(2026, 11, 24, 7, 5))[0] is True


def test_late_logon_marks_earlier_slots_done(tmp_path):
    env = env_with(tmp_path, at(2026, 11, 23, 10, 30), [(304, b"", None)])
    assert up.decide("calendar", env, env.now()) == (True, "scheduled check (slot 07:00, 09:00)")
    run(env)
    assert up.slots_done(env, "calendar", at(2026, 11, 23, 11)) == ["07:00", "09:00"]
    assert up.decide("calendar", env, at(2026, 11, 23, 12, 59))[0] is False
    assert up.decide("calendar", env, at(2026, 11, 23, 13, 0)) == (True, "scheduled check (slot 13:00)")


# ---------------------------------------------------------------------------
# Dry run, freshness, page
# ---------------------------------------------------------------------------

def test_dry_run_lists_the_requests_and_sends_nothing(tmp_path):
    env = env_with(tmp_path, at(2026, 11, 22, 7, 5), [])
    lines = []
    up.run("cli", sources=["calendar"], dry_run=True, env=env, on_line=lines.append)
    assert lines[0].startswith("calendar FETCH scheduled check (slot 07:00)")
    assert "export link from the calendar page read Sat 21 Nov 14:30 New York" in lines[0]   # decision 110 A3
    assert lines[0].endswith("1 request)") and lines[1].strip() == LINK1
    assert env.http.calls == []
    env.now = lambda: at(2026, 11, 21, 15, 0)
    lines = []
    up.run("cli", sources=["calendar"], dry_run=True, env=env, on_line=lines.append)
    assert 'If-None-Match W/"e1"; 1 request)' in lines[0] and lines[1].strip() == LINK1


def test_freshness_line(tmp_path):
    env = env_with(tmp_path, at(2026, 11, 21, 7, 2), [(304, b"", None)])
    f = [x for x in up.freshness(env, env.now()) if x["source"] == "calendar"][0]
    assert f["line"] == "Calendar: week of Sun 15 Nov · not yet checked · 2 unlisted titles"   # 109(4c)
    run(env)
    f = [x for x in up.freshness(env, env.now()) if x["source"] == "calendar"][0]
    assert f["line"] == "Calendar: week of Sun 15 Nov · checked 07:02 (not modified) · 2 unlisted titles"
    assert f["status"] == "scheduled checks" and f["group"] == "calendar" and f["week_last_stored"] == "2026-11-15"
    empty = make_env(tmp_path / "e", now=at(2026, 11, 21, 7, 2))
    f = [x for x in up.freshness(empty, empty.now()) if x["source"] == "calendar"][0]
    assert f["line"] == "Calendar: not yet fetched · not yet checked"


def test_freshness_api_and_pages(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from macrolab import app as web
    client = TestClient(web.app)
    j = client.get("/api/curves/freshness").json()
    entry = [s for s in j["sources"] if s["source"] == "calendar"][0]
    assert entry["line"].startswith("Calendar: ") and entry["chart"] == "calendar"
    assert 'id="cal-fresh"' in client.get("/calendar").text
    assert "/api/curves/freshness" in client.get("/static/js/calendar.js").text
    assert 'data-fresh="calendar"' in client.get("/curves").text
    assert "if (f.line)" in client.get("/static/js/curves_refresh.js").text


def test_button_and_server_runs_include_the_calendar():
    # The button and the server start run every source (no --source), so the calendar is among them.
    assert "calendar" in up.SOURCES and up.SOURCES["calendar"].scheduled and "calendar" in up.UPDATERS


def test_cli_accepts_the_calendar_source(tmp_path, monkeypatch, capsys):
    from macrolab import cli
    env = env_with(tmp_path, at(2026, 11, 21, 15, 0), [])
    monkeypatch.setattr(up, "Env", lambda: env)
    assert cli.main(["update", "--dry-run", "--source", "calendar"]) == 0
    assert "1 request" in capsys.readouterr().out
