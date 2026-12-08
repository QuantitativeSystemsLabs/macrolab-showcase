"""Decision 180 (brief b2, Part 2): the liquidity stores (H.4.1, New York Fed repo operations, Daily Treasury
Statement). No network: the fixtures under tests/fixtures/liquidity/ are trimmed copies of the saved answers."""
from __future__ import annotations

import datetime as dt
import io
import json
import re
import shutil
import zipfile
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from macrolab import liquidity as lq, update as up
import needs as nd                                  # decision 214(1): skip without what a test reads

FIX = Path(__file__).parent / "fixtures" / "liquidity"
NY = up.NY
ROOT = Path(__file__).resolve().parents[1]


def at(y, m, d, h=10, mi=0):
    return dt.datetime(y, m, d, h, mi, tzinfo=NY).astimezone(dt.timezone.utc)


ETAG, LASTMOD = '"8a621d7a6d83dd1:0"', "Thu, 03 Dec 2026 21:30:11 GMT"


class Fake:
    """The three publishers, answered from the fixtures; records every request."""

    def __init__(self, h41=None):
        self.h41 = h41 if h41 is not None else (FIX / "h41_trim.zip").read_bytes()
        self.calls = []

    def http(self, url, dest, hdr, headers):
        self.calls.append((url, dict(headers)))
        if headers.get("If-None-Match") == ETAG:
            Path(hdr).write_text(f"HTTP/1.1 304 Not Modified\r\nETag: {ETAG}\r\n", encoding="latin-1")
            return 304
        Path(dest).write_bytes(self.h41)
        Path(hdr).write_text(f"HTTP/1.1 200 OK\r\nETag: {ETAG}\r\nLast-Modified: {LASTMOD}\r\n", encoding="latin-1")
        return 200

    def fetch(self, url, dest):
        self.calls.append((url, {}))
        dest = Path(dest)
        if "markets.newyorkfed.org" in url:
            q = parse_qs(urlparse(url).query)
            a, b = q["startDate"][0], q["endDate"][0]
            ops = json.loads((FIX / "nyfed_trim.json").read_text(encoding="utf-8"))["repo"]["operations"]
            dest.write_text(json.dumps({"repo": {"operations": [o for o in ops if a <= o["operationDate"] <= b]}}),
                            encoding="utf-8")
        else:
            shutil.copy(FIX / "dts_trim.json", dest)
        return dest


def make_env(tmp_path, fake, when):
    return up.Env(log_dir=tmp_path / "logs", lock_path=tmp_path / "lock", liquidity_dir=tmp_path / "liquidity",
                  http=fake.http, fetch=fake.fetch, now=lambda: when["t"], sleep=lambda s: None)


def run(env, key):
    return up.run("cli", sources=[key], force=True, env=env, on_line=lambda s: None)


# --- H.4.1 ----------------------------------------------------------------------------------------------------------

def test_h41_stream_parse_keeps_exactly_the_six_series():
    p = lq.h41_parse(FIX / "h41_trim.zip")
    assert set(p.series) == set(lq.H41_SERIES)
    cols = {c for r in p.rows.values() for c in r if c != "date"}
    assert cols == set(lq.H41_COLUMNS)
    assert all("RESFSCB" not in json.dumps(r) for r in p.rows.values())


def test_h41_unit_mult_other_than_millions_is_refused():
    z = zipfile.ZipFile(FIX / "h41_trim.zip")
    xml = z.read("H41_data.xml").decode("utf-8")
    bad = re.sub(r'(SERIES_NAME="RESPPLLDT_N.WW"[^>]*?)UNIT_MULT="1000000"', r'\1UNIT_MULT="1000"', xml)
    assert bad != xml
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as w:
        w.writestr("H41_data.xml", bad)
    with pytest.raises(lq.LiquidityError, match="UNIT_MULT"):
        lq.h41_parse(buf.getvalue())


def test_h41_first_load_cross_check_and_conditional_headers(tmp_path):
    fake, when = Fake(), {"t": at(2026, 12, 4)}
    env = make_env(tmp_path, fake, when)
    res = run(env, "h41")
    assert res.exit_code == 0 and fake.calls[0][1] == {}                     # nothing stored: no condition
    row = lq.read_store("h41", env.liquidity_dir)["2026-12-02"]
    assert {k: row[k] for k in lq.H41_COLUMNS} == {
        "total_assets_mn": "6737773", "reserves_wed_mn": "2911233", "reserves_avg_mn": "2905422",
        "tga_mn": "944665", "rrp_others_mn": "876", "rrp_foreign_mn": "333263"}
    m = json.loads(lq.meta_path("h41", env.liquidity_dir).read_text(encoding="utf-8"))
    assert m["conditional"]["etag"] == ETAG and m["conditional"]["last_modified"] == LASTMOD
    assert m["series"]["RESPPA_N.WW"]["description"].startswith("Assets: Total Assets")
    when["t"] = at(2026, 12, 5)
    res = run(env, "h41")
    assert fake.calls[1][1] == {"If-None-Match": ETAG, "If-Modified-Since": LASTMOD}
    assert res.outcomes[0].status == "no newer date"                          # 304


def test_proxy_by_hand():
    row = lq.h41_parse(FIX / "h41_trim.zip").rows["2026-12-02"]
    assert lq.proxy(row) == 6737773 - 944665 - 876 == 5792232


# --- New York Fed ---------------------------------------------------------------------------------------------------

def test_repo_classification():
    rows, info = lq.nyfed_parse(json.loads((FIX / "nyfed_trim.json").read_text(encoding="utf-8")))
    assert "srp_afternoon_usd" not in rows["2021-07-28"]                       # before the facility: not stored
    assert rows["2021-07-28"]["on_rrp_usd"] == "965189000000"
    assert rows["2021-07-29"]["srp_afternoon_usd"] == "0"                      # the facility's first operation
    assert rows["2024-10-16"]["on_rrp_usd"] == "272072000000"                 # the 11:00 exercise included
    r = rows["2026-05-27"]                                                    # a third operation (10:30 exercise)
    assert (r["srp_morning_usd"], r["srp_afternoon_usd"], r["srp_other_usd"]) == ("4000000", "7000000", "100000000")
    assert rows["2025-12-10"]["srp_morning_method"] == "Multiple Price"
    assert rows["2025-12-11"]["srp_morning_method"] == "Full Allotment"
    assert info["skipped"].get("Repo / Multiple Price / Term")                 # term repos (2023-03-08, 2026-10-20)
    assert lq.repo_bucket({"operationType": "Outright", "term": "Overnight", "operationDate": "2026-01-02"}) is None


def test_repo_cross_check_and_full_load_windows(tmp_path):
    fake, when = Fake(), {"t": at(2026, 12, 4, 15)}
    env = make_env(tmp_path, fake, when)
    assert run(env, "nyfed_repo").exit_code == 0
    assert len(fake.calls) == 2026 - 2013 + 1                                 # one request per calendar year
    s = lq.read_store("nyfed_repo", env.liquidity_dir)
    for d, mo, af in (("2026-11-27", 23150000000, 0), ("2026-11-30", 24750000000, 16918000000),
                      ("2026-12-02", 2600000000, 4000000)):
        assert (int(s[d]["srp_morning_usd"]), int(s[d]["srp_afternoon_usd"])) == (mo, af)
        assert lq.srp_total(s[d]) == mo + af
    when["t"] = at(2026, 12, 7, 15)
    fake.calls.clear()
    run(env, "nyfed_repo")
    assert len(fake.calls) == 1 and "startDate=2026-11-22" in fake.calls[0][0]


# --- Daily Treasury Statement ---------------------------------------------------------------------------------------

def test_dts_era_rule_on_both_sides_of_the_changes():
    rows = lq.dts_parse(json.loads((FIX / "dts_trim.json").read_text(encoding="utf-8"))["data"])
    assert rows["2021-09-30"]["label"] == "Federal Reserve Account"
    assert rows["2021-10-01"]["label"] == "Treasury General Account (TGA)"
    assert rows["2022-04-15"]["label"] == "Treasury General Account (TGA)"
    assert rows["2022-04-18"]["label"] == "Treasury General Account (TGA) Closing Balance"
    assert rows["2026-10-27"]["close_mn"] == "1052530" and rows["2026-12-02"]["close_mn"] == "944665"


@pytest.mark.parametrize("rec,match", [
    ({"record_date": "2026-12-03", "account_type": "Treasury Cash Account", "close_today_bal": "1",
      "open_today_bal": "1"}, "unknown account_type"),
    ({"record_date": "2021-10-04", "account_type": "Federal Reserve Account", "close_today_bal": "1",
      "open_today_bal": "1"}, "fits no era"),
    ({"record_date": "2026-12-03", "account_type": "Treasury General Account (TGA) Closing Balance",
      "close_today_bal": "null", "open_today_bal": "null"}, "not a balance"),
])
def test_dts_refuses_readably(rec, match):
    with pytest.raises(lq.LiquidityError, match=match):
        lq.dts_parse([rec])


def test_dts_store_and_incremental_request(tmp_path):
    fake, when = Fake(), {"t": at(2026, 12, 4, 17)}
    env = make_env(tmp_path, fake, when)
    assert run(env, "dts_tga").exit_code == 0
    assert "filter" not in fake.calls[0][0]                                   # the full history first
    assert lq.read_store("dts_tga", env.liquidity_dir)["2026-12-02"]["close_mn"] == "944665"
    fake.calls.clear()
    when["t"] = at(2026, 12, 7, 17)
    run(env, "dts_tga")
    assert "record_date:gte:2026-11-22" in fake.calls[0][0]


def test_merge_logs_a_change_and_never_drops():
    stored = {"2026-01-07": {"date": "2026-01-07", "close_mn": "5", "label": "x"},
              "2026-01-08": {"date": "2026-01-08", "close_mn": "6", "label": "x"}}
    res = lq.merge(stored, {"2026-01-08": {"close_mn": "7", "label": "x"}, "2026-01-09": {"close_mn": "8", "label": ""}},
                   lq.DTS_COLUMNS, "dts_tga", "t")
    assert set(res.rows) == {"2026-01-07", "2026-01-08", "2026-01-09"} and res.added == 1 and res.revised == 1
    assert res.revisions == [{"store": "dts_tga", "date": "2026-01-08", "column": "close_mn", "old": "6", "new": "7",
                              "run_utc": "t"}]


# --- the engine -----------------------------------------------------------------------------------------------------

@nd.needs(".github/workflows/refresh.yml")
def test_cloud_list_excludes_the_three():
    for k in up.LIQUIDITY_SOURCES:
        assert k in up.LOCAL_SOURCES and k not in up.CLOUD_SOURCES
    assert "h41" not in (ROOT / ".github" / "workflows" / "refresh.yml").read_text(encoding="utf-8")


def test_schedules(tmp_path):
    fake, when = Fake(), {"t": at(2026, 12, 3, 10)}
    env = make_env(tmp_path, fake, when)
    assert up.decide("h41", env, at(2026, 12, 3, 8, 59))[0] is False
    run(env, "h41")                                                           # checked Thursday 10:00
    assert up.decide("h41", env, at(2026, 12, 3, 16, 59))[0] is False
    go, why = up.decide("h41", env, at(2026, 12, 3, 17, 0))
    assert go and "release" in why
    assert up.decide("h41", env, at(2026, 12, 4, 9, 0))[0]                     # Friday fallback
    # a Thursday holiday moves the release to the next business day
    assert up.h41_release_day(dt.date(2026, 11, 24)) == dt.date(2026, 11, 27)  # Thanksgiving week
    assert up.h41_release_day(dt.date(2025, 12, 22)) == dt.date(2025, 12, 26)  # Christmas on a Thursday
    assert up.h41_release_day(dt.date(2026, 12, 1)) == dt.date(2026, 12, 3)
    assert up.decide("nyfed_repo", env, at(2026, 12, 4, 14, 29))[0] is False
    assert up.decide("nyfed_repo", env, at(2026, 12, 4, 14, 30))[0]
    assert up.decide("nyfed_repo", env, at(2026, 12, 5, 15))[0] is False       # Saturday
    assert up.decide("dts_tga", env, at(2026, 12, 4, 16, 29))[0] is False
    assert up.decide("dts_tga", env, at(2026, 12, 4, 16, 30))[0]
    assert up.decide("dts_tga", env, at(2026, 11, 26, 17))[0] is False         # Thanksgiving


# --- Part 3: the page's view and the section -----------------------------------------------------------------------

def test_view_in_billions_with_the_proxy_and_the_standing_repo_sum(tmp_path):
    fake, when = Fake(), {"t": at(2026, 12, 4, 17)}
    env = make_env(tmp_path, fake, when)
    for k in ("h41", "nyfed_repo", "dts_tga"):
        run(env, k)
    v = lq.view(env.liquidity_dir)
    w = v["weekly"]
    i = w["dates"].index("2026-12-02")
    assert w["proxy"][i] == 5792.232 and w["total_assets"][i] == 6737.773 and w["reserves_avg"][i] == 2905.422
    d = v["daily"]
    j = d["dates"].index("2026-11-30")
    assert d["srp"][j] == 41.668 and d["on_rrp"][j] == 0.242
    assert d["tga"][d["dates"].index("2026-12-02")] == 944.665
    assert d["markers"] == [{"date": "2025-12-11", "label": "full allotment from 11 December 2025"}]


def test_routes_are_local_and_the_section_is_closed_by_default():
    from fastapi.testclient import TestClient
    from macrolab.app import app
    c = TestClient(app, client=("127.0.0.1", 50000))
    assert c.get("/api/curves/liquidity").status_code == 200
    assert c.get("/api/curves/credit").status_code == 200
    far = TestClient(app, client=("10.0.0.5", 50000))
    assert far.get("/api/curves/liquidity").status_code == 403 and far.get("/api/curves/credit").status_code == 403
    html = (ROOT / "static" / "curves.html").read_text(encoding="utf-8")
    sec = html[html.index('id="liquidity"'):html.index('id="history"')]
    assert 'data-disc="sec-liquidity"' in sec and " open" not in sec
    assert '<a href="#liquidity">Liquidity and credit</a>' in html
    assert 'data-where="liquidity"' in sec
