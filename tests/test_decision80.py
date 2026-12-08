"""Decision 80: the primary machine's refresh fallback (80(1)) and Milestone 7 step M7-1, the synthetic archetypes (module D,
Section 8 D). Nothing calls the real `gh`; nothing is downloaded; synthetic files go to temporary folders."""

import datetime as dt
import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from macrolab import cli, fallback as fb, series as sr, synthetic as syn, tearsheet as ts
from macrolab import regression as rg
from macrolab.series import PROJECT_ROOT
import needs as nd                                  # decision 214(1): skip without what a test reads

UTC = dt.timezone.utc
PRIMARY = {"COMPUTERNAME": "PRIMARY-PC", "MACROLAB_PRIMARY_MACHINE": "PRIMARY-PC"}


# ---------------------------------------------------------------------------
# 80(1): the fallback
# ---------------------------------------------------------------------------

@nd.needs(".github/workflows/refresh.yml")
def test_slots_come_from_the_workflow_crons():
    assert fb.slots() == [(12, 41), (23, 41)]


@nd.needs(".github/workflows/refresh.yml")
def test_due_slot():
    t = lambda h, m, d=23: dt.datetime(2026, 11, d, h, m, tzinfo=UTC)
    assert fb.due_slot(t(14, 11), fb.slots()) == t(12, 41)               # exactly 90 minutes after
    assert fb.due_slot(t(14, 10), fb.slots()) == t(23, 41, 22)            # too early for today's: yesterday's
    assert fb.due_slot(t(12, 0), fb.slots()) == t(23, 41, 22)             # a morning run catches the overnight slot
    assert fb.due_slot(t(1, 10), [(23, 41)]) is None                      # 23:41 + 90 min is 01:11 the next day
    assert fb.due_slot(t(1, 11), [(23, 41)]) == t(23, 41, 22)


class Gh:
    def __init__(self, runs=None, fail=None, raise_on=None):
        self.runs, self.fail, self.raise_on, self.calls = runs or [], fail, raise_on, []

    def __call__(self, args):
        self.calls.append(args)
        if self.raise_on and args[0] == self.raise_on:
            raise FileNotFoundError("gh")
        if self.fail and args[0] == self.fail:
            return subprocess.CompletedProcess(args, 1, "", "gh auth login required")
        out = json.dumps(self.runs) if args[:2] == ["run", "list"] else ""
        return subprocess.CompletedProcess(args, 0, out, "")


def run_check(tmp_path, gh, now=dt.datetime(2026, 11, 23, 15, 0, tzinfo=UTC), environ=PRIMARY):
    events = []
    ev = fb.check(now, environ=environ, gh=gh, log_dir=tmp_path / "logs", log=events.append)
    return ev, events


@nd.needs(".github/workflows/refresh.yml")
def test_run_present_dispatches_nothing(tmp_path):
    gh = Gh(runs=[{"createdAt": "2026-11-23T13:45:49Z", "event": "workflow_dispatch",   # 81(1): a normal run
                   "displayTitle": "Data refresh (normal)"},
                  {"createdAt": "2026-11-23T03:58:59Z", "event": "schedule"}])
    ev, events = run_check(tmp_path, gh)
    assert ev["dispatched"] is False and ev["reason"].startswith("run present") and ev["slot"] == "2026-11-23T12:41Z"
    assert not any(c[:2] == ["workflow", "run"] for c in gh.calls) and len(events) == 1


@nd.needs(".github/workflows/refresh.yml")
def test_run_missing_dispatches_once_per_slot(tmp_path):
    gh = Gh(runs=[{"createdAt": "2026-11-23T03:58:59Z", "event": "schedule"}])
    ev, _ = run_check(tmp_path, gh)
    assert ev["dispatched"] is True and ["workflow", "run", "refresh.yml"] in gh.calls
    assert not any("full_history" in a for c in gh.calls for a in c)              # never a full-history input
    state = json.loads((tmp_path / "logs" / fb.STATE_NAME).read_text(encoding="utf-8"))
    assert state["dispatched_slots"] == ["2026-11-23T12:41Z"]
    gh2 = Gh(runs=[])
    ev2, _ = run_check(tmp_path, gh2, now=dt.datetime(2026, 11, 23, 16, 0, tzinfo=UTC))
    assert ev2 == {"event": "fallback", "slot": "2026-11-23T12:41Z", "dispatched": False,
                   "reason": "already dispatched for this slot"} and gh2.calls == []


def test_too_early_and_not_the_primary_machine(tmp_path):
    gh = Gh()
    ev, _ = run_check(tmp_path, gh, environ={"COMPUTERNAME": "OTHER-PC", "MACROLAB_PRIMARY_MACHINE": "PRIMARY-PC"})
    assert ev["dispatched"] is False and "not the primary machine" in ev["reason"] and gh.calls == []
    ev, _ = run_check(tmp_path, gh, environ={})
    assert "not the primary machine" in ev["reason"] and gh.calls == []
    early = Gh()
    ev = fb.check(dt.datetime(2026, 11, 23, 1, 0, tzinfo=UTC), environ=PRIMARY, gh=early, log_dir=tmp_path / "l",
                  log=lambda e: None, workflow=_one_cron(tmp_path, "41 23"))
    assert ev["reason"].startswith("too early") and early.calls == []


def _one_cron(tmp_path, cron):
    p = tmp_path / "wf.yml"
    p.write_text(f'on:\n  schedule:\n    - cron: "{cron} * * *"\n', encoding="utf-8")
    return p


@nd.needs(".github/workflows/refresh.yml")
@pytest.mark.parametrize("gh", [Gh(fail="run"), Gh(raise_on="run"), Gh(fail="workflow")])
def test_gh_failing_does_nothing_else(tmp_path, gh):
    ev, events = run_check(tmp_path, gh)
    assert ev["dispatched"] is False and len(events) == 1
    assert not (tmp_path / "logs" / fb.STATE_NAME).exists()


def test_the_event_goes_to_the_monthly_log(tmp_path):
    fb.check(dt.datetime(2026, 11, 23, 15, 0, tzinfo=UTC), environ={"COMPUTERNAME": "OTHER"}, gh=Gh(),
             log_dir=tmp_path)
    line = json.loads(next(tmp_path.glob("update-*.log")).read_text(encoding="utf-8").splitlines()[-1])
    assert line["event"] == "fallback" and line["dispatched"] is False


def test_scheduled_sync_runs_the_fallback_and_never_fails_on_it(monkeypatch):
    seen = []
    monkeypatch.setattr("macrolab.sync.refresh", lambda owner, **k: type("R", (), {"exit_code": 0})())
    monkeypatch.setattr(fb, "check", lambda *a, **k: seen.append(1) or (_ for _ in ()).throw(RuntimeError("x")))
    assert cli.main(["sync", "--scheduled"]) == 0 and seen == [1]
    seen.clear()
    assert cli.main(["sync"]) == 0 and seen == []                                   # only the scheduled sync


# ---------------------------------------------------------------------------
# M7-1: reproducibility and storage
# ---------------------------------------------------------------------------

@pytest.fixture
def synth_dir(tmp_path, monkeypatch):
    d = tmp_path / "synthetic"
    monkeypatch.setattr(sr, "SYNTHETIC_DIR", d)
    return d


def test_byte_identical_regeneration_and_seed_change(synth_dir):
    p1, changed = syn.write("high-beta", 7, out_dir=synth_dir)
    first = p1.read_bytes()
    p2, changed2 = syn.write("high-beta", 7, out_dir=synth_dir)
    assert changed and not changed2 and p2.read_bytes() == first
    assert syn.to_bytes(syn.build("high-beta", 7)) == first
    assert syn.to_bytes(syn.build("high-beta", 8)) != first
    j = json.loads(first)
    assert p1.name == "high-beta-7.json" and j["slug"] == "high-beta-7" and j["provenance"] == "synthetic"
    assert j["synthetic"]["generator_version"] == syn.GENERATOR_VERSION and j["synthetic"]["seed"] == 7
    assert j["synthetic"]["params"] == syn.ARCHETYPES["high-beta"] and j["synthetic"]["market_driver"]["driver"] == "simulated"
    assert j["source"].startswith("SYNTHETIC:") and "not real data" in j["source"]
    sr.validate(j)


def test_spy_driver_is_labelled_and_uses_spy_dates(synth_dir):
    s = syn.build("short-volatility", 3, driver="spy")
    assert s["slug"] == "short-volatility-3-spy" and "SPY" in s["source"] and s["synthetic"]["market_driver"]["driver"] == "spy"
    spy = __import__("pandas").read_csv(sr.FACTORS_DIR / "spy.csv", dtype={"date": str}).dropna(subset=["return"])
    assert [r["date"] for r in s["returns"]] == list(spy["date"].iloc[-syn.DEFAULT_LENGTH:])


def test_a_real_slug_is_refused(tmp_path, synth_dir):
    real = tmp_path / "series"
    real.mkdir()
    (real / "high-beta-7.json").write_text("{}", encoding="utf-8")
    with pytest.raises(syn.SyntheticError, match="already a real series"):
        syn.write("high-beta", 7, out_dir=synth_dir, series_dir=real)


# ---------------------------------------------------------------------------
# M7-1: parameter recovery on a long draw, each within 4 standard errors (80(8))
# ---------------------------------------------------------------------------

N = 200_000
MU, SM = syn.MARKET["mean"], syn.MARKET["vol"]


def ols_beta(y, x):
    xc = x - x.mean()
    b = (xc @ (y - y.mean())) / (xc @ xc)
    resid = y - y.mean() - b * xc
    se = np.sqrt((resid @ resid) / (len(y) - 2) / (xc @ xc))
    return b, se


def recovery(archetype, seed=20261123):
    p = syn.ARCHETYPES[archetype]
    d = syn.simulate(archetype, seed, N)
    r, m = d["r"], d["m"]
    rows = []

    def row(name, est, target, se):
        rows.append((name, float(est), float(target), float(se)))

    if archetype == "high-beta":
        sd = np.sqrt(p["beta"] ** 2 * SM ** 2 + p["idio_vol"] ** 2)
        row("mean", r.mean(), p["alpha"] + p["beta"] * MU, sd / np.sqrt(N))
        row("volatility", r.std(ddof=1), sd, sd / np.sqrt(2 * N))
        b, se = ols_beta(r, m)
        row("beta", b, p["beta"], se)
    elif archetype == "low-exposure":
        a = d["active"]
        f = 1 - a.mean()
        row("flat-day share", f, p["flat_share"], np.sqrt(p["flat_share"] * (1 - p["flat_share"]) / N))
        ra, ma, na = r[a], m[a], int(a.sum())
        sd = np.sqrt(p["beta"] ** 2 * SM ** 2 + p["active_vol"] ** 2)
        row("active-day mean", ra.mean(), p["active_mean"] + p["beta"] * MU, sd / np.sqrt(na))
        row("active-day volatility", ra.std(ddof=1), sd, sd / np.sqrt(2 * na))
        b, se = ols_beta(ra, ma)
        row("active-day beta", b, p["beta"], se)
        assert (r[~a] == 0).all()                                                   # flat days are exactly flat
    else:
        c = d["crash"]
        row("crash count", c.sum(), N * p["crash_prob"], np.sqrt(N * p["crash_prob"] * (1 - p["crash_prob"])))
        rn, mn, nn = r[~c], m[~c], int((~c).sum())
        sd = np.sqrt(p["beta"] ** 2 * SM ** 2 + p["noise_vol"] ** 2)
        row("non-crash mean (carry)", rn.mean(), p["carry"] + p["beta"] * MU, sd / np.sqrt(nn))
        row("non-crash volatility", rn.std(ddof=1), sd, sd / np.sqrt(2 * nn))
        b, se = ols_beta(rn, mn)
        row("non-crash beta", b, p["beta"], se)
        sizes = (r[c] - p["carry"] - p["beta"] * m[c])
        row("crash size mean", sizes.mean(), p["crash_mean"],
            np.sqrt(p["crash_sd"] ** 2 + p["noise_vol"] ** 2) / np.sqrt(c.sum()))
    return rows


@pytest.mark.parametrize("archetype", list(syn.ARCHETYPES))
def test_parameter_recovery_within_four_standard_errors(archetype):
    for name, est, target, se in recovery(archetype):
        assert abs(est - target) <= 4 * se, f"{archetype} {name}: {est} vs {target} (se {se})"


# ---------------------------------------------------------------------------
# M7-1: the engine, the API and the page on synthetic series
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("archetype", list(syn.ARCHETYPES))
def test_every_statistic_runs_on_each_archetype(archetype, synth_dir):
    slug = syn.write(archetype, 11, out_dir=synth_dir)[0].stem
    for view in ("daily", "monthly"):
        data = ts.tearsheet(slug, view=view)
        assert data["provenance"] == "synthetic" and data["n"] > 0
    full = ts.tearsheet(slug, view="daily", window="full")
    assert full["n"] == syn.DEFAULT_LENGTH
    for model in ("one", "macro", "hm", "tm"):
        out = rg.run(slug, view="daily", window="latest", model=model)
        assert out["n"] > 200 and out["coefficients"] and np.isfinite(out["r2"])


def test_api_lists_synthetic_apart_and_labels_it(synth_dir):
    from macrolab.app import app
    syn.write("low-exposure", 5, out_dir=synth_dir)
    c = TestClient(app)
    real = c.get("/api/returns/series").json()
    synth = c.get("/api/returns/synthetic").json()
    assert not any(s["provenance"] == "synthetic" or s["slug"] == "low-exposure-5" for s in real)
    assert [s["slug"] for s in synth] == ["low-exposure-5"] and synth[0]["provenance"] == "synthetic"
    t = c.get("/api/returns/series/low-exposure-5/tearsheet").json()
    assert t["source"].startswith("SYNTHETIC:") and t["vehicle_label"].startswith("SYNTHETIC")
    assert c.get("/api/returns/series/low-exposure-5/regression?model=one").status_code == 200
    js = (PROJECT_ROOT / "static" / "js" / "main.js").read_text(encoding="utf-8")
    assert 'optgroup label="Synthetic (not funds)"' in js and 'tag.textContent = "SYNTHETIC"' in js


def test_synthetic_files_never_in_data_series():
    for p in sr.SERIES_DIR.glob("*.json"):
        assert json.loads(p.read_text(encoding="utf-8"))["provenance"] != "synthetic", p


def test_spy_driven_high_beta_shows_its_beta_in_the_regression_lab(synth_dir):
    slug = syn.write("high-beta", 21, driver="spy", out_dir=synth_dir)[0].stem
    out = rg.run(slug, view="daily", window="latest", model="one", dimson=False)
    b = next(c for c in out["coefficients"] if c["term"] == "spy")
    assert abs(b["estimate"] - syn.ARCHETYPES["high-beta"]["beta"]) <= 4 * b["se_ols"]


def test_cli_generate_synthetic(synth_dir, capsys, monkeypatch):
    monkeypatch.setattr(syn, "write", lambda a, s, d: (synth_dir / f"{a}-{s}.json", True))
    assert cli.main(["generate-synthetic", "high-beta", "--seed", "9"]) == 0
    assert "high-beta-9.json (written)" in capsys.readouterr().out
