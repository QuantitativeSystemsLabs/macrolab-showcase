"""Decision 176 (2 December 2026): the calendar line takes the caller's time; the futures and instruments stores follow
MACROLAB_DATA_DIR."""

import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

from macrolab import calendar_page as cp
from macrolab import update as up

ROOT = Path(__file__).resolve().parents[1]


def u(*a):
    return dt.datetime(*a, tzinfo=dt.timezone.utc)


def _env(tmp_path, now):
    cal = tmp_path / "c"
    cal.mkdir(parents=True)
    # The reader stopped on Wed 25 Nov 2026 (New York) after a refusal; its last successful read was 09:00:05 New York.
    (cal / "actuals.meta.json").write_text(json.dumps({
        "status": cp.STATUS_STOPPED, "stopped_date": "2026-11-25", "reason": "HTTP 403",
        "last_ok_read_utc": "2026-11-25T14:00:05Z"}), encoding="utf-8")
    return up.Env(curves_dir=tmp_path / "curves", policy_dir=tmp_path / "p", macro_dir=tmp_path / "m",
                  uk_dir=tmp_path / "u", ea_root=tmp_path / "ea", calendar_dir=cal, auctions_dir=tmp_path / "a",
                  log_dir=tmp_path / "logs", lock_path=tmp_path / "x.lock", now=lambda: now,
                  git_last_commit=lambda paths: None)


def _calendar(tmp_path, now):
    return next(f for f in up.freshness(_env(tmp_path, now), now) if f["source"] == "calendar")


def test_frozen_now_reaches_the_actuals_line(tmp_path):
    """Decision 110 B4 at the caller's time, whatever today's date: stopped on the stop's New York day; the next day the
    line shows the last successful read again and the dot is no longer red."""
    same = _calendar(tmp_path / "a", u(2026, 11, 25, 20, 0))           # 15:00 New York, Wed 25 Nov
    assert same["actuals"]["status"] == "stopped" and same["actuals"]["dot"] == "red"
    assert same["line"].endswith(cp.LINE_STOPPED)
    nxt = _calendar(tmp_path / "b", u(2026, 11, 26, 20, 0))            # 15:00 New York, Thu 26 Nov
    assert nxt["actuals"]["status"] == cp.STATUS_OK and nxt["actuals"]["dot"] is None
    assert nxt["line"].endswith("actuals: read 09:00:05") and cp.LINE_STOPPED not in nxt["line"]


def test_calendar_freshness_without_a_time_behaves_as_before(tmp_path):
    """A caller passing no time keeps actuals_status's own clock (the signature's default)."""
    import inspect
    assert inspect.signature(up.calendar_freshness).parameters["now"].default is None


PATHS = ("import json; from macrolab import futures_import as fi, instrument_import as ii, risk, cta_trend as ct;"
         "print(json.dumps([str(fi.OUT_DIR), str(ii.OUT_DIR), str(risk.FUTURES_DIR),"
         " str(fi.PREV_DIR), str(ct.TSMOM_PATH)]))")


def _paths(data_dir):
    env = {k: v for k, v in os.environ.items() if k != "MACROLAB_DATA_DIR"}
    if data_dir is not None:
        env["MACROLAB_DATA_DIR"] = str(data_dir)
    r = subprocess.run([sys.executable, "-c", PATHS], cwd=ROOT, env=env, capture_output=True, text=True, check=True)
    return [Path(p) for p in json.loads(r.stdout)]


def test_unset_means_the_project_data_folder():
    fut, inst, risk_dir, prev, tsmom = _paths(None)
    assert fut == ROOT / "data" / "futures" and inst == ROOT / "data" / "instruments"
    assert risk_dir == fut and prev == fut / "_prev" and tsmom == fut / "tsmom.json"


def test_set_follows_macrolab_data_dir(tmp_path):
    fut, inst, risk_dir, prev, tsmom = _paths(tmp_path)
    assert fut == tmp_path / "futures" and inst == tmp_path / "instruments"
    assert risk_dir == fut and prev == fut / "_prev" and tsmom == fut / "tsmom.json"
