"""Decision 76, Stage 2b-2: `fed` from the New York Fed and the six BLS series of `us_macro`. No network: the fetch
and post functions are injected; fixtures are trimmed from the 2b-1 probe's answers (tests/fixtures/publishers/)."""

import datetime as dt
import json
import shutil
from pathlib import Path

import pandas as pd
import pytest

from macrolab import cli, macro_us as mu, policy as pol, update as up
from macrolab.sources import bls as blsrc
from macrolab.sources import nyfed
import needs as nd                                  # decision 214(1): skip without what a test reads
# Decision 124(2): how this file stays revision-proof against publishers' revisions.
REVISION_WINDOW = 'US macro 6 years (78(2)); the fake BLS answers are built from the stored values themselves'

FIX = Path(__file__).parent / "fixtures" / "publishers"
EFFR = (FIX / "effr_trim.json").read_text(encoding="utf-8")
BLS = (FIX / "bls_trim.json").read_text(encoding="utf-8")
UTC = dt.timezone.utc
NOW = dt.datetime(2026, 11, 22, 21, 0, tzinfo=UTC)


# ---------------------------------------------------------------------------
# The New York Fed: parsing and the carry rule
# ---------------------------------------------------------------------------

def test_parse_drops_weekend_records_and_reads_the_target_fields():
    recs, dropped = nyfed.parse(EFFR)
    assert dropped == ["2003-07-20"]                                   # the Sunday record (decision 76(3))
    assert pd.Timestamp("2003-07-20") not in recs.index and len(recs) == 14
    assert recs.loc["2003-07-18", "effective"] == 0.99 and recs.loc["2003-07-21", "effective"] == 1.02
    assert pd.isna(recs.loc["2008-12-15", "target_to"]) and recs.loc["2008-12-15", "target_from"] == 1.0
    assert (recs.loc["2008-12-16", "target_from"], recs.loc["2008-12-16", "target_to"]) == (0.0, 0.25)


def test_calendar_carry_reproduces_dff_and_stops_at_the_newest_record():
    cal = nyfed.calendar(nyfed.parse(EFFR)[0])
    dff = cal["DFF"]
    assert dff["2003-07-19"] == dff["2003-07-20"] == 0.99                   # weekend = Friday, as FRED's DFF
    assert dff.index[-1] == pd.Timestamp("2008-12-19")                     # nothing after the newest record
    assert cal["DFEDTAR"].index[-1] == pd.Timestamp("2008-12-15")          # single target to 2008-12-15
    assert cal["DFEDTARL"].index[0] == pd.Timestamp("2008-12-16") and cal["DFEDTARU"]["2008-12-19"] == 0.25
    # a weekday holiday is carried like a weekend
    recs = pd.DataFrame({"effective": [3.88, 3.89], "target_from": [3.75, 3.75], "target_to": [4.0, 4.0],
                         "revised": [False, False]}, index=pd.DatetimeIndex(["2026-11-25", "2026-11-27"], name="date"))
    hol = nyfed.calendar(recs)["DFF"]
    assert hol["2026-11-26"] == 3.88 and hol.index[-1] == pd.Timestamp("2026-11-27")


def test_full_history_windows():
    w = nyfed.windows(nyfed.FIRST_DATE, dt.date(2026, 11, 22))
    assert len(w) == 3 and w[0][0] == dt.date(2000, 7, 3) and w[-1][1] == dt.date(2026, 11, 22)
    assert all(b + dt.timedelta(days=1) == c for (_, b), (c, _) in zip(w, w[1:]))
    assert len(up.full_history_plan("fed", NOW)) == 3 <= up.FULL_HISTORY_LIMITS["fed"]


# ---------------------------------------------------------------------------
# The fed updater
# ---------------------------------------------------------------------------

def fed_env(tmp_path, bodies):
    policy = tmp_path / "policy"
    policy.mkdir(parents=True)
    for n in ("fed.csv", "fed_monthly.csv", "fed.meta.json"):
        shutil.copy(pol.POLICY_DIR / n, policy / n)
    calls = []

    def fetch(url, dest):
        calls.append(url)
        dest.write_text(bodies[min(len(calls), len(bodies)) - 1], encoding="utf-8")
        return dest
    env = up.Env(policy_dir=policy, log_dir=tmp_path / "logs", lock_path=tmp_path / ".lock", fetch=fetch,
                 sleep=lambda s: None, now=lambda: NOW)
    return env, calls


def run_updater(key, env, full_history=False, tmp=None):
    # us_macro: the BLS part only here (decision 76); the BEA part is tested in test_stage2b3.py
    ctx = up.Ctx(env, "t", Path(tmp), full_history=full_history, parts=("bls",) if key == "us_macro" else None)
    ctx.outcome = up.Outcome(key)
    up.UPDATERS[key](ctx, NOW)
    return ctx.outcome


@nd.needs("data/policy/fed.csv")
def test_fed_full_history_keeps_static_history_and_writes_the_meta(tmp_path):
    before, _, _ = pol.load("fed")
    env, calls = fed_env(tmp_path, [EFFR])
    out = run_updater("fed", env, full_history=True, tmp=tmp_path / "w")
    assert len(calls) == 3 and all("markets.newyorkfed.org" in u for u in calls)
    rows, monthly, meta = pol.load("fed", env.policy_dir)
    cut = pd.Timestamp("2003-07-16")                                       # the fixture's first record
    pd.testing.assert_frame_equal(rows[rows.index < cut], before[before.index < cut])   # static history unchanged
    assert rows.loc["2003-07-20", "effective"] == 0.99 and rows.index[-1] == pd.Timestamp("2008-12-19")
    assert rows.loc["2008-12-15", "target"] == 1.0 and rows.loc["2008-12-17", "target_upper"] == 0.25
    assert meta["static_before"] == "2000-07-03" and "static" in meta["static_label"]
    assert "The New York Fed is not responsible for publication of the EFFR by MacroLab." in meta["credit"]
    assert meta["weekend_records_dropped"] == ["2003-07-20"] and meta["cutover_month"] == "2026-11"
    assert "not continued" in meta["effective_published_note"] and out.status in ("ok", "no newer date")


@nd.needs("data/policy/fed.csv")
def test_fed_normal_run_one_request_revision_and_refusal(tmp_path):
    env, calls = fed_env(tmp_path, [EFFR])
    run_updater("fed", env, full_history=True, tmp=tmp_path / "w1")
    j = json.loads(EFFR)
    for r in j["refRates"]:
        if r["effectiveDate"] == "2008-12-17":
            r.update(percentRate=0.20, revisionIndicator="r")
    later = json.dumps({"refRates": [r for r in j["refRates"] if r["effectiveDate"] >= "2008-12-15"]})
    env2, calls2 = fed_env(tmp_path / "b", [later])
    for n in ("fed.csv", "fed_monthly.csv", "fed.meta.json"):                 # start from the full-history state
        shutil.copy(env.policy_dir / n, env2.policy_dir / n)
    assert up.plan("fed", env2, NOW)[0][1].startswith(nyfed.API.split("?")[0] + "?startDate=2008-12-09&endDate=2026-11-22")
    out = run_updater("fed", env2, tmp=tmp_path / "w2")
    assert len(calls2) == 1 and out.rows_revised >= 1
    assert pol.load("fed", env2.policy_dir)[0].loc["2008-12-17", "effective"] == 0.20
    short = json.dumps({"refRates": [r for r in j["refRates"] if "2008-12-15" <= r["effectiveDate"] <= "2008-12-17"]})
    env3, _ = fed_env(tmp_path / "c", [short])
    for n in ("fed.csv", "fed_monthly.csv", "fed.meta.json"):
        shutil.copy(env.policy_dir / n, env3.policy_dir / n)
    with pytest.raises(up.UpdateError, match="misses"):                     # would drop stored days 12-18 and 12-19
        run_updater("fed", env3, tmp=tmp_path / "w3")


def test_paused_sources_run_only_in_full_history_mode(tmp_path, monkeypatch):
    monkeypatch.setattr(up, "PAUSED_SOURCES", {"us_macro": up.PAUSED_REASON})
    env = up.Env(log_dir=tmp_path / "logs")
    plain = up.run("cli", sources=list(up.PAUSED_SOURCES), dry_run=True, env=env, on_line=lambda _: None)
    assert not [l for l in plain.lines if l.startswith(tuple(up.PAUSED_SOURCES))]
    full = up.run("actions", sources=["fed"], dry_run=True, env=env, on_line=lambda _: None, full_history=True)
    assert full.lines[0].startswith("fed      FETCH full history") and len(full.lines) == 4
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    assert cli.main(["update", "--full-history", "fed"]) == 1                # never on a local machine


# ---------------------------------------------------------------------------
# BLS
# ---------------------------------------------------------------------------

def test_bls_parser_footnotes_and_missing_values():
    values, notes = blsrc.parse(BLS)
    cpi = values["CUSR0000SA0"]
    assert pd.Timestamp("2025-10-01") not in cpi.index and cpi["2025-11-01"] > 0
    assert notes["CUSR0000SA0"]["unavailable_periods"][0]["period"] == "2025-10"
    assert "lapse in appropriations" in notes["CUSR0000SA0"]["unavailable_periods"][0]["note"]
    assert notes["LNS14000000"]["unavailable_periods"][0]["period"] == "2025-10"
    assert notes["LNS14000000"]["other_notes"]["2026-01"].startswith("12: January 2026 estimates were revised")
    assert notes["WPSFD4"]["preliminary_periods"] == ["2026-09", "2026-10"]
    j = json.loads(BLS)
    j["Results"]["series"][0]["data"].append({"year": "2025", "period": "M13", "value": "1.0", "footnotes": [{}]})
    assert len(blsrc.parse(json.dumps(j))[0]["CUSR0000SA0"]) == len(cpi)     # M13 ignored


def test_bls_status_failure_and_query_count():
    with pytest.raises(blsrc.BlsError, match="REQUEST_NOT_PROCESSED: daily threshold"):
        blsrc.parse(json.dumps({"status": "REQUEST_NOT_PROCESSED", "message": ["daily threshold reached"]}))
    assert len(up.full_history_plan("us_macro", NOW, ("bls",))) == 8 <= up.FULL_HISTORY_LIMITS["us_macro"]
    assert blsrc.blocks(1947, 2026)[0] == (1947, 1956) and blsrc.blocks(1947, 2026)[-1] == (2017, 2026)


def answer_from_stored(macro: Path, start: str = "2025-01-01") -> str:
    """A full two-year BLS answer built from the stored values (October 2025 as '-'), for a normal run."""
    series = []
    for bid, (sid, _) in blsrc.SERIES.items():
        st = pd.read_csv(macro / f"{sid}.csv", parse_dates=["date"]).set_index("date")["value"]
        st = st[st.index >= start]
        data = [{"year": str(d.year), "period": f"M{d.month:02d}", "value": f"{v:g}", "footnotes": [{}]}
                for d, v in st.items()]
        data.append({"year": "2025", "period": "M10", "value": "-",
                     "footnotes": [{"code": "X", "text": "Data unavailable due to the 2025 lapse in appropriations"}]})
        series.append({"seriesID": bid, "data": data})
    return json.dumps({"status": "REQUEST_SUCCEEDED", "message": [], "Results": {"series": series}})


def macro_env(tmp_path, answers):
    macro = tmp_path / "macro"
    shutil.copytree(mu.MACRO_DIR, macro, ignore=shutil.ignore_patterns("*_vintages.csv"))
    posts = []

    def post(url, body, dest):
        posts.append(json.loads(body))
        dest.write_text(answers if isinstance(answers, str) else answers(len(posts)), encoding="utf-8")
    return up.Env(macro_dir=macro, log_dir=tmp_path / "logs", lock_path=tmp_path / ".lock", post=post,
                  sleep=lambda s: None, now=lambda: NOW), posts


@nd.needs("data/macro/us/")
def test_bls_normal_run_merges_and_labels_the_bea_rows(tmp_path):
    env, posts = macro_env(tmp_path, None)
    env.post = lambda url, body, dest: (posts.append(json.loads(body)),
                                        dest.write_text(answer_from_stored(env.macro_dir, start="2021-01-01"), encoding="utf-8"))
    out = run_updater("us_macro", env, tmp=tmp_path / "w")
    assert len(posts) == 1 and posts[0]["startyear"] == "2021" and posts[0]["endyear"] == "2026"
    assert set(posts[0]["seriesid"]) == set(blsrc.SERIES) and out.rows_revised == 0 and out.rows_added == 0
    meta = mu.load_meta("CPIAUCSL", env.macro_dir)
    assert meta["source"] == "U.S. Bureau of Labor Statistics, Public Data API v1, series CUSR0000SA0"
    assert "BLS.gov cannot vouch for the data" in meta["credit"] and meta["seasonal_adjustment"] == "Seasonally Adjusted"
    assert meta["bls_footnotes"]["unavailable_periods"][0]["period"] == "2025-10"
    for sid in up.BEA_PENDING:
        assert mu.load_meta(sid, env.macro_dir)["pending"] == "pending BEA (decision 76)"
    pce = next(r for r in mu.panel("2026-11-20", env.macro_dir) if r["key"] == "pce")
    assert pce["revised"]["label"] == "pending BEA (decision 76)"


@nd.needs("data/macro/us/")
def test_bls_failed_status_fails_the_source(tmp_path):
    env, _ = macro_env(tmp_path, json.dumps({"status": "REQUEST_NOT_PROCESSED", "message": ["threshold"]}))
    with pytest.raises(up.UpdateError, match="REQUEST_NOT_PROCESSED"):
        run_updater("us_macro", env, tmp=tmp_path / "w")


@nd.needs("data/macro/us/")
def test_bls_full_history_replaces_from_1947_and_keeps_cpiaucns_before(tmp_path):
    env, posts = macro_env(tmp_path, None)

    def answer(n):
        a, b = blsrc.blocks(1947, 2026)[n - 1]
        full = json.loads(answer_from_stored(env.macro_dir, start="1900-01-01"))
        for s in full["Results"]["series"]:
            s["data"] = [x for x in s["data"] if a <= int(x["year"]) <= b]
        return json.dumps(full)
    env.post = lambda url, body, dest: (posts.append(json.loads(body)), dest.write_text(answer(len(posts)), encoding="utf-8"))
    out = run_updater("us_macro", env, full_history=True, tmp=tmp_path / "w")
    assert len(posts) == 8 and out.rows_revised == 0
    nsa = pd.read_csv(env.macro_dir / "CPIAUCNS.csv")
    assert nsa["date"].iloc[0] == "1913-01-01"                               # kept as static history
    meta = mu.load_meta("CPIAUCNS", env.macro_dir)
    first = mu.load_meta("CPIAUCNS").get("revised_source_since") or "2026-11-22"    # kept once set (77 cut-over)
    assert meta["static_before"] == "1947-01-01" and meta["revised_source_since"] == first
