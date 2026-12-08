"""Decision 109 (2026-11-25): the calendar title table, PCE and GDP links,
"unlisted", the cloud red-dot grace and the header dot. The Forex Factory actuals of 109(1)-(2) are not built yet."""

import datetime as dt
import json
from pathlib import Path

import pandas as pd
import pytest

from macrolab import calendar as cal
from macrolab import update as up
import needs as nd                                  # decision 214(1): skip without what a test reads

ROOT = Path(__file__).resolve().parents[1]
STORED = (cal.CAL_DIR / "events.csv").exists()
stored = pytest.mark.skipif(not STORED, reason="no release calendar stored here (git-ignored, local)")


def u(*a):
    return dt.datetime(*a, tzinfo=dt.timezone.utc)


# 166(C)(3): the title checks read committed inputs only; untyped titles in the local, git-ignored weeks are reported by
# the freshness line's count ("N unlisted titles") and `python -m macrolab.cli calendar-unlisted`, not by a test.

def test_b1_the_types_table_is_valid():
    def no_duplicates(pairs):
        keys = [k for k, _ in pairs]
        assert len(keys) == len(set(keys)), [k for k in keys if keys.count(k) > 1]
        return dict(pairs)
    doc = json.loads((ROOT / "macrolab" / "calendar_types.json").read_text(encoding="utf-8"), object_pairs_hook=no_duplicates)
    for cur, titles in doc["types"].items():
        assert cur == cur.strip() and cur
        for title, typ in titles.items():
            assert title == title.strip() and title, (cur, title)
            assert typ in cal.TYPES, (cur, title, typ)


def test_b1_every_mapped_title_has_a_type():
    doc = json.loads((ROOT / "macrolab" / "calendar_map.json").read_text(encoding="utf-8"))
    for e in doc["entries"]:
        assert cal.type_of(e["currency"], e["title"]) != cal.UNLISTED, (e["currency"], e["title"])


def test_b1_calendar_unlisted_cli(tmp_path, monkeypatch, capsys):
    from macrolab import cli
    d = tmp_path / "cal"
    d.mkdir()
    rows = [{c: "" for c in cal.COLUMNS} | {"week": "2026-11-29", "uid": str(i), "title": t, "currency": "USD",
                                             "impact": "Low", "time_utc": "2026-12-01T15:00:00Z"}
            for i, t in enumerate(["ISM Manufacturing PMI", "A Brand New Index"])]
    pd.DataFrame(rows, columns=cal.COLUMNS).to_csv(d / "events.csv", index=False)
    monkeypatch.setattr(cal, "CAL_DIR", d)
    assert cli.main(["calendar-unlisted"]) == 0
    out = capsys.readouterr().out
    assert "USD | A Brand New Index" in out and "1 unlisted title " in out and "ISM" not in out


def test_b1_required_mappings():
    for (cur, title), typ in {("USD", "Core PCE Price Index m/m"): "inflation", ("USD", "Prelim GDP q/q"): "growth",
                              ("USD", "Prelim GDP Price Index q/q"): "inflation", ("USD", "Durable Goods Orders m/m"): "growth",
                              ("USD", "Core Durable Goods Orders m/m"): "growth", ("USD", "Personal Income m/m"): "growth",
                              ("USD", "Personal Spending m/m"): "growth", ("USD", "New Home Sales"): "housing"}.items():
        assert cal.type_of(cur, title) == typ, title


def test_b3_unlisted_type_and_count(tmp_path):
    assert cal.type_of("USD", "Some New Survey") == "unlisted"
    d = tmp_path / "cal"
    d.mkdir()
    rows = [{c: "" for c in cal.COLUMNS} | {"week": "2026-11-22", "uid": str(i), "title": t, "currency": "USD",
                                             "impact": "Low", "time_utc": "2026-11-25T13:30:00Z"}
            for i, t in enumerate(["Core PCE Price Index m/m", "Some New Survey", "Another New Index", "Some New Survey"])]
    pd.DataFrame(rows, columns=cal.COLUMNS).to_csv(d / "events.csv", index=False)
    entry = {"last_stored": "2026-11-22", "status": "scheduled checks", "last_check_utc": "2026-11-25T14:00:00Z",
             "last_result": "ok"}
    out = up.calendar_freshness(entry, {"result": "ok", "last_check_utc": "2026-11-25T14:00:00Z"}, d)
    assert out["unlisted_titles"] == 2 and out["line"].endswith(" · 2 unlisted titles")
    core = (ROOT / "static" / "js" / "calendar_core.js").read_text(encoding="utf-8")
    assert '"auction", "unlisted"]' in core


@stored
def test_b2_pce_and_gdp_resolve_to_the_right_series_and_period():
    from fastapi.testclient import TestClient
    from macrolab.app import app
    j = TestClient(app).get("/api/calendar?week=2026-11-22").json()
    assert j.get("map_error") is None
    ev = {e["title"]: e for e in j["events"] if e["currency"] == "USD"}
    pce, gdp = ev["Core PCE Price Index m/m"]["macrolab"], ev["Prelim GDP q/q"]["macrolab"]
    assert (pce["series"], pce["measure"], pce["reference_period"]) == ("fred:PCEPILFE", "m/m from index", "2026-10")
    assert (gdp["series"], gdp["measure"], gdp["reference_period"]) == ("fred:A191RL1Q225SBEA", "q/q SAAR as published", "2026-Q3")
    assert pce["previous_check"]["value_text"] == "0.3%" and gdp["previous_check"]["refers_to"] == "same period, earlier estimate"


def test_b2_month_on_month_from_index_levels():
    from macrolab import macro_us as mu
    lv = pd.Series([100.0, 100.3, 100.6], index=pd.to_datetime(["2026-08-01", "2026-09-01", "2026-10-01"]))
    mom = mu.transform(lv, "mom", "M")
    assert round(mom["2026-10-01"], 4) == round((100.6 / 100.3 - 1) * 100, 4)
    from macrolab import calendar_link as cl
    assert "m/m from index" in cl.MEASURES["fred"]


def _env(tmp_path, now):
    curves = tmp_path / "curves"
    curves.mkdir(parents=True)
    from macrolab import curves as cv
    cv.meta_path("us", curves).write_text(json.dumps({"last_date": "2026-11-24"}), encoding="utf-8")
    return up.Env(curves_dir=curves, policy_dir=tmp_path / "p", macro_dir=tmp_path / "m", uk_dir=tmp_path / "u",
                  ea_root=tmp_path / "ea", calendar_dir=tmp_path / "c", auctions_dir=tmp_path / "a",
                  log_dir=tmp_path / "logs", lock_path=tmp_path / "x.lock", now=lambda: now,
                  git_last_commit=lambda paths: None)


@nd.needs(".github/workflows/refresh.yml")
def test_b4_red_only_after_the_slot_plus_4h30(tmp_path):
    """The slot is 23:41 UTC on 25 Nov (18:41 New York); amber at slot + 4 h 29 min, red at slot + 4 h 31 min."""
    assert up.CLOUD_RED_GRACE == dt.timedelta(hours=4, minutes=30)
    f = lambda d, now: next(x for x in up.freshness(_env(tmp_path / d, now), now) if x["source"] == "us")
    assert f("a", u(2026, 11, 26, 4, 10))["status"] == "awaiting cloud refresh"
    assert f("b", u(2026, 11, 26, 4, 12))["status"] == "behind"
    from macrolab import fallback
    assert fallback.GRACE == dt.timedelta(minutes=90)                          # the fallback keeps its 90 minutes
