"""Decision 78, the Stage 2b close-out: the cloud sources' freshness line from local git, the six-year us_macro revision
window, the sync event in the local log, and the fed and us_macro meta fixes. No network: git, fetch and post are
injected."""

import datetime as dt
import json
import shutil
import subprocess
from pathlib import Path

import pandas as pd
import pytest

from macrolab import lock as lk, macro_us as mu, net, policy as pol, sync, update as up
from macrolab.sources import bea as beasrc
from macrolab.sources import bls as blsrc
import needs as nd                                  # decision 214(1): skip without what a test reads
# Decision 124(2): how this file stays revision-proof against publishers' revisions.
REVISION_WINDOW = 'US macro 6 years (78(2)); the fake BLS and BEA answers are built from the stored values themselves'

ROOT = Path(__file__).resolve().parent.parent
FIX = Path(__file__).parent / "fixtures" / "publishers"
UTC = dt.timezone.utc
NOW = dt.datetime(2026, 11, 23, 15, 0, tzinfo=UTC)


# ---------------------------------------------------------------------------
# B1: the freshness line for cloud sources (78(1))
# ---------------------------------------------------------------------------

def fresh_env(tmp_path, us_last, commit):
    d = tmp_path / "d"
    (d / "curves").mkdir(parents=True)
    (d / "curves" / "us.meta.json").write_text(json.dumps({"last_date": us_last, "last_update": {
        "checked_utc": "2026-11-21T16:06:00Z", "result": "no newer date"}}), encoding="utf-8")
    seen = []

    def git_last(paths):
        seen.append(paths)
        if commit == "raise":
            raise AssertionError("must not be reached through freshness")
        return commit
    env = up.Env(curves_dir=d / "curves", policy_dir=d / "p", macro_dir=d / "m", uk_dir=d / "uk", ea_root=d / "ea",
                 calendar_dir=d / "cal", log_dir=tmp_path / "logs", git_last_commit=git_last)
    return env, seen


def test_cloud_source_up_to_date_with_the_last_data_commit(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    env, seen = fresh_env(tmp_path, "2026-11-20", "2026-11-23T13:46:40+00:00")
    us = {r["source"]: r for r in up.freshness(env, dt.datetime(2026, 11, 21, 12, 0, tzinfo=UTC))}["us"]
    assert us["cloud"] and us["status"] == "up to date" and us["expected_latest"] == "2026-11-20"
    assert us["last_data_commit_utc"] == "2026-11-23T13:46:40Z" and us["last_data_commit_local"] == "2026-11-23 08:46"
    assert [Path(p).name for p in seen[0]] == ["us.meta.json"]


@nd.needs(".github/workflows/refresh.yml")
def test_cloud_source_behind_is_judged_by_stored_against_expected(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    env, _ = fresh_env(tmp_path, "2026-11-19", "2026-11-22T21:56:00+00:00")
    rows = {r["source"]: r for r in up.freshness(env, dt.datetime(2026, 11, 23, 23, 30, tzinfo=UTC))}
    assert rows["us"]["status"] == "behind" and rows["us"]["business_days_behind"] == 2
    assert rows["calendar"]["cloud"] is False and "last_data_commit_local" not in rows["calendar"]


@pytest.mark.parametrize("commit", [None])                    # git unavailable or no commit yet: both come back as None
def test_no_commit_time_shows_a_dash(tmp_path, monkeypatch, commit):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    env, _ = fresh_env(tmp_path, "2026-11-20", commit)
    us = {r["source"]: r for r in up.freshness(env, NOW)}["us"]
    assert us["last_data_commit_local"] is None and us["last_data_commit_utc"] is None


def test_git_last_commit_never_raises(monkeypatch):
    up._GIT_CACHE.clear()

    def boom(args, **kw):
        raise FileNotFoundError("git not installed")
    monkeypatch.setattr(net, "run_git", boom)
    assert up.git_last_commit([Path("data/curves/us.meta.json")]) is None
    monkeypatch.setattr(net, "run_git", lambda args, **kw: subprocess.CompletedProcess(args, 128, "", "fatal"))
    assert up.git_last_commit([Path("x")]) is None
    calls = []

    def ok(args, **kw):
        calls.append(args)
        out = "abc123\n" if args[0] == "rev-parse" else ("" if "never.json" in args[-1] else "2026-11-23T08:46:40-05:00\n")
        return subprocess.CompletedProcess(args, 0, out, "")
    monkeypatch.setattr(net, "run_git", ok)
    assert up.git_last_commit([Path("data/curves/us.meta.json")]) == "2026-11-23T08:46:40-05:00"
    assert up.git_last_commit([Path("data/curves/never.json")]) is None             # no commit touches it yet
    n = len(calls)
    up.git_last_commit([Path("data/curves/us.meta.json")])
    assert len(calls) == n + 1                                                       # cached per HEAD: rev-parse only
    up._GIT_CACHE.clear()


def test_page_script_shows_the_last_data_commit_for_cloud_sources():
    js = (ROOT / "static" / "js" / "curves_refresh.js").read_text(encoding="utf-8")
    assert "if (f.cloud)" in js and "last data commit" in js and "Stored to" in js


# ---------------------------------------------------------------------------
# B2: the six-year revision window (78(2))
# ---------------------------------------------------------------------------

def test_normal_us_macro_plan_covers_six_years():
    assert up.macro_years(dt.date(2026, 11, 23)) == [2021, 2022, 2023, 2024, 2025, 2026]
    reqs = up.plan("us_macro", up.Env(), NOW)
    assert len(reqs) == 4 and reqs[0][1] == blsrc.API
    assert all(u.endswith("&Year=2021,2022,2023,2024,2025,2026") for _, u in reqs[1:])
    assert up.MACRO_WINDOW_YEARS <= blsrc.MAX_YEARS                                  # one v1 POST suffices


def bls_answer(macro, a, b, bump=None):
    series = []
    for bid, (sid, _) in blsrc.SERIES.items():
        st = pd.read_csv(macro / f"{sid}.csv", parse_dates=["date"]).set_index("date")["value"]
        st = st[(st.index.year >= a) & (st.index.year <= b)]
        data = []
        for d, v in st.items():
            if bump and (sid, f"{d:%Y-%m-%d}") == bump[0]:
                v = v + bump[1]
            data.append({"year": str(d.year), "period": f"M{d.month:02d}", "value": f"{v:g}", "footnotes": [{}]})
        series.append({"seriesID": bid, "data": data})
    return json.dumps({"status": "REQUEST_SUCCEEDED", "message": [], "Results": {"series": series}})


def bea_answer(macro, table, years):
    data = []
    for s in (x for x in beasrc.SERIES if x.table == table):
        st = pd.read_csv(macro / f"{s.stored}.csv", parse_dates=["date"]).set_index("date")["value"]
        for d, v in st[st.index.year.isin(years)].items():
            per = f"{d.year}M{d.month:02d}" if s.freq == "M" else f"{d.year}Q{(d.month - 1) // 3 + 1}"
            txt = f"{round(v * 1000):,}" if s.unit_mult else f"{v:g}"
            data.append({"TableName": table, "SeriesCode": s.code, "LineNumber": s.line, "TimePeriod": per,
                         "CL_UNIT": s.cl_unit, "UNIT_MULT": str(s.unit_mult), "DataValue": txt})
    return json.dumps({"BEAAPI": {"Results": {"Data": data, "Notes": []}}})


def macro_env(tmp_path, bump=None):
    macro = tmp_path / "macro"
    shutil.copytree(mu.MACRO_DIR, macro, ignore=shutil.ignore_patterns("*_vintages.csv"))
    calls = {"post": [], "bea": []}

    def post(url, body, dest):
        b = json.loads(body)
        calls["post"].append(b)
        dest.write_text(bls_answer(macro, int(b["startyear"]), int(b["endyear"]), bump), encoding="utf-8")

    def bea_fetch(url, dest):
        calls["bea"].append(url)
        years = [int(y) for y in url.split("Year=")[1].split(",")]
        dest.write_text(bea_answer(macro, url.split("TableName=")[1].split("&")[0], years), encoding="utf-8")
    env = up.Env(macro_dir=macro, log_dir=tmp_path / "logs", lock_path=tmp_path / ".lock", post=post,
                 bea_fetch=bea_fetch, sleep=lambda s: None, now=lambda: NOW)
    return env, calls


def run_macro(env, tmp):
    ctx = up.Ctx(env, "t", Path(tmp))
    ctx.outcome = up.Outcome("us_macro")
    up.UPDATERS["us_macro"](ctx, NOW)
    return ctx.outcome


@nd.needs("data/macro/us/")
def test_normal_run_posts_six_years_and_writes_a_revision_three_years_back(tmp_path):
    env, calls = macro_env(tmp_path, bump=(("CPIAUCSL", "2023-06-01"), 0.5))
    before = pd.read_csv(env.macro_dir / "CPIAUCSL.csv", index_col="date")["value"]
    out = run_macro(env, tmp_path / "w")
    assert len(calls["post"]) == 1 and (calls["post"][0]["startyear"], calls["post"][0]["endyear"]) == ("2021", "2026")
    assert len(calls["bea"]) == 3 and all("Year=2021,2022,2023,2024,2025,2026" in u for u in calls["bea"])
    after = pd.read_csv(env.macro_dir / "CPIAUCSL.csv", index_col="date")["value"]
    assert after["2023-06-01"] == pytest.approx(before["2023-06-01"] + 0.5) and out.rows_revised == 1
    assert (after.drop("2023-06-01") == before.drop("2023-06-01")).all()
    assert not list(env.macro_dir.glob("*_vintages.csv"))                         # vintage files not touched
    # B4: revised_retrieved_utc moves on every fetch, changed or not (GDPC1 unchanged here)
    assert mu.load_meta("GDPC1", env.macro_dir)["revised_retrieved_utc"] == "2026-11-23T15:00:00Z"


# ---------------------------------------------------------------------------
# B3: the sync event (78(4))
# ---------------------------------------------------------------------------

class Lk:
    def release(self):
        pass


def git_for(branch="main", status="", fetch=0, ahead="2"):
    def git(args):
        if args[0] == "rev-list":
            return subprocess.CompletedProcess(args, 0, "1" if args[-1] == "data" else ahead, "")
        table = {"rev-parse": (0, branch), "status": (0, status), "fetch": (fetch, ""), "merge-base": (0, ""),
                 "merge": (0, "")}
        code, out = table[args[0]]
        return subprocess.CompletedProcess(args, code, out, "")
    return git


@pytest.mark.parametrize("kw, pulled, commits, reason", [
    ({}, True, 2, "pulled"), ({"ahead": "0"}, False, 0, "already up to date"),
    ({"fetch": 128}, False, 0, "offline"), ({"status": " M x.py"}, False, 0, "local changes")])
def test_sync_writes_one_event_with_the_pull_outcome(tmp_path, monkeypatch, kw, pulled, commits, reason):
    monkeypatch.setattr(lk, "LOCK_PATH", tmp_path / ".update.lock")
    env = up.Env(log_dir=tmp_path / "logs", now=lambda: NOW)
    runner = lambda owner, **k: up.RunResult(k["run_id"], owner, "t", exit_code=0, notes=k["notes"])
    res = sync.refresh("scheduled", git=git_for(**kw), runner=runner, on_line=lambda _: None, env=env,
                       lock_obj=Lk(), trigger="scheduled")
    events = [json.loads(l) for l in next((tmp_path / "logs").glob("update-*.log")).read_text(encoding="utf-8").splitlines()]
    ev = [e for e in events if e.get("event") == "sync"]
    assert len(ev) == 1 and ev[0]["run"] == res.run_id and ev[0]["run"].startswith("20261123-")
    assert (ev[0]["pulled"], ev[0]["commits"], ev[0]["reason"]) == (pulled, commits, reason)
    assert ev[0]["data_commits"] == (1 if pulled else 0)


# ---------------------------------------------------------------------------
# B4: the fed meta (78(5))
# ---------------------------------------------------------------------------

@nd.needs("data/policy/fed.csv")
def test_fed_meta_has_publisher_notes_and_no_local_path(tmp_path):
    policy = tmp_path / "policy"
    policy.mkdir()
    for n in ("fed.csv", "fed_monthly.csv", "fed.meta.json"):
        shutil.copy(pol.POLICY_DIR / n, policy / n)
    m0 = json.loads((policy / "fed.meta.json").read_text(encoding="utf-8"))
    m0["fetched_from"] = r"C:\Users\someone\AppData\Local\Temp\scratch"
    (policy / "fed.meta.json").write_text(json.dumps(m0, indent=2), encoding="utf-8")
    effr = (FIX / "effr_trim.json").read_text(encoding="utf-8")
    env = up.Env(policy_dir=policy, log_dir=tmp_path / "logs", lock_path=tmp_path / ".lock",
                 fetch=lambda url, dest: dest.write_text(effr, encoding="utf-8"), sleep=lambda s: None, now=lambda: NOW)
    ctx = up.Ctx(env, "t", tmp_path / "w", full_history=True)
    ctx.outcome = up.Outcome("fed")
    up.UPDATERS["fed"](ctx, NOW)
    meta = json.loads((policy / "fed.meta.json").read_text(encoding="utf-8"))
    assert "fetched_from" not in meta and "AppData" not in json.dumps(meta)
    assert meta["notes"].startswith("From 2000-07-03: the Federal Reserve Bank of New York's EFFR records")
    assert "Thornton (2005)" in meta["notes"] and "FRED static history" in meta["notes"]
    assert meta["monthly_rule"].startswith("mean over calendar days; weekends and holidays carry")
    assert "decision 77(2)" in meta["target_range_convention"]
