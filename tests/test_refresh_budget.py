"""Decision 189 (brief refresh-budget): one retry budget per run (300 s of retry waits), and Japan's MoF pages under the
same retries. Fakes only: no request, no real waiting."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from macrolab import update as up
import needs as nd                                  # decision 214(1): skip without what a test reads

NOW = dt.datetime(2026, 12, 5, 18, 0, tzinfo=dt.timezone.utc)
ONS = "https://www.ons.gov.uk/generator?format=csv&uri=/x"


class Err(Exception):
    pass


def err(code, url=ONS, retry_after=None):
    e = Err(f"download failed (22): {url} curl: (22) The requested URL returned error: {code}")
    if retry_after is not None:
        e.retry_after = retry_after
    return e


def env_for(tmp_path, fetch=None, http=None, jp=None):
    sleeps = []
    kw = {}
    if fetch:
        kw["fetch"] = fetch
    if http:
        kw["http"] = http
    if jp:
        kw["jp_http"] = jp
    env = up.Env(log_dir=tmp_path / "logs", lock_path=tmp_path / ".lock", sleep=sleeps.append,
                 clock=lambda: float(sum(sleeps)), now=lambda: NOW, **kw)
    return env, sleeps


def queue_fetch(answers):
    q = list(answers)

    def fetch(url, dest):
        a = q.pop(0)
        if isinstance(a, Exception):
            raise a
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_text("ok", encoding="utf-8")
        return dest
    return fetch, q


def ctx_for(env, tmp_path, source="ons"):
    ctx = up.Ctx(env, "run-1", tmp_path / "work")
    ctx.outcome = up.Outcome(source)
    return ctx


def test_the_budget_stops_a_retry_that_would_pass_300_s(tmp_path):
    # each request fails 3 times then succeeds: 5 + 15 + 45 = 65 s per request; 4 requests = 260 s; the 5th request's
    # first wait (5) fits (265), its second (15) fits (280), its third (45) would pass 300: it fails at once
    answers = []
    for _ in range(5):
        answers += [err("503")] * 3 + ["ok"]
    fetch, _ = queue_fetch(answers)
    env, sleeps = env_for(tmp_path, fetch=fetch)
    ctx = ctx_for(env, tmp_path)
    for i in range(4):
        ctx.get(f"r{i}.csv", ONS)
    with pytest.raises(up.UpdateError) as e:
        ctx.get("r4.csv", ONS)
    assert str(e.value) == "HTTP 503 (www.ons.gov.uk; retry budget spent)"
    waits = [s for s in sleeps if s != up.HOST_GAP_SECONDS]   # the throttle's 2 s waits between requests do not count
    assert waits == [5.0, 15.0, 45.0] * 4 + [5.0, 15.0] and ctx.retry_spent == 280.0 and ctx.budget_spent
    log = [json.loads(x) for x in next((tmp_path / "logs").glob("*.log")).read_text(encoding="utf-8").splitlines()]
    spent = [x for x in log if x.get("event") == "retry_budget_spent"]
    assert spent == [{**spent[0], "source": "ons", "host": "www.ons.gov.uk", "code": "503", "seconds_so_far": 280.0}]


def test_a_wait_that_fits_is_taken_in_full(tmp_path):
    fetch, _ = queue_fetch([err("429", retry_after="60"), "ok"])
    env, sleeps = env_for(tmp_path, fetch=fetch)
    ctx = ctx_for(env, tmp_path)
    ctx.retry_spent = 240.0                     # 240 + 60 = 300: fits exactly, taken in full
    ctx.get("a.csv", ONS)
    assert sleeps == [60.0] and ctx.retry_spent == 300.0 and not ctx.budget_spent


def test_the_worked_case_six_requests_429_twice_retry_after_60(tmp_path):
    """6 requests from one host, each 429 twice then 200, Retry-After 60: each request waits 60 + 60. Requests 1 and 2
    spend 240 s; request 3's first wait (60) fits (300); its second would pass 300: request 3 fails, budget spent."""
    answers = []
    for _ in range(6):
        answers += [err("429", retry_after="60"), err("429", retry_after="60"), "ok"]
    fetch, _ = queue_fetch(answers)
    env, sleeps = env_for(tmp_path, fetch=fetch)
    ctx = ctx_for(env, tmp_path)
    ctx.get("r1.csv", ONS)
    ctx.get("r2.csv", ONS)
    with pytest.raises(up.UpdateError, match=r"^HTTP 429 \(www\.ons\.gov\.uk; retry budget spent\)$"):
        ctx.get("r3.csv", ONS)
    assert [s for s in sleeps if s != up.HOST_GAP_SECONDS] == [60.0] * 5 and ctx.retry_spent == 300.0


def test_the_budget_is_per_run_and_shared_by_sources(tmp_path):
    env, sleeps = env_for(tmp_path)
    a = up.Ctx(env, "run-1", tmp_path / "w1")
    a.outcome = up.Outcome("ons")
    a.retry_spent = 296.0                            # 296 + 5 would pass 300
    b = up.Ctx(env, "run-2", tmp_path / "w2")        # a new run starts at 0
    assert b.retry_spent == 0.0 and not b.budget_spent
    a.outcome = up.Outcome("eurostat")               # another source in the same run shares a's budget
    assert a._retry("ec.europa.eu", "https://ec.europa.eu/x", "503", 1, None) is False and a.budget_spent


def test_the_throttle_does_not_count(tmp_path):
    fetch, _ = queue_fetch(["ok", err("503"), "ok"])
    env, sleeps = env_for(tmp_path, fetch=fetch)
    ctx = ctx_for(env, tmp_path)
    ctx.get("a.csv", ONS)
    ctx.get("b.csv", ONS)                            # the throttle waits 2 s before b; the retry waits 5
    assert 2.0 in sleeps and ctx.retry_spent == 5.0


@nd.needs("data/curves/ecb_irs.csv")
def test_the_run_line_names_the_waits_and_the_spent_budget(tmp_path, monkeypatch):
    calls = {"n": 0}

    def fetch(url, dest):
        calls["n"] += 1
        raise err("503", url)

    import shutil
    from macrolab import curves as cv
    env, sleeps = env_for(tmp_path, fetch=fetch)
    env.curves_dir = tmp_path / "curves"
    env.curves_dir.mkdir()
    for n in ("ecb_irs.csv", "ecb_irs.meta.json"):                 # the stored series (test_update's copy_ecb_irs)
        shutil.copy(cv.CURVES_DIR / n, env.curves_dir / n)
    monkeypatch.setattr(up, "RETRY_BUDGET_SECONDS", 20)
    lines = []
    res = up.run("cli", sources=["ecb_irs"], force=True, env=env, on_line=lines.append)
    assert res.outcomes[0].status == "FAILED" and "retry budget spent" in res.outcomes[0].reason
    assert lines[-1].split("exit")[1].strip().startswith("2  retry waits 20 s  retry budget spent")


# ---- Japan ---------------------------------------------------------------------------------------------------------

JP = "https://www.mof.go.jp/english/policy/jgbs/auction/calendar/2612e.htm"


def jp_ctx(tmp_path, codes):
    q = list(codes)

    def jp(url, dest):
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_text("page", encoding="utf-8")
        return q.pop(0)

    env, sleeps = env_for(tmp_path, jp=jp)
    return ctx_for(env, tmp_path, "auctions_jp"), sleeps


def test_jp_503_then_200_succeeds_after_5(tmp_path):
    ctx, sleeps = jp_ctx(tmp_path, [503, 200])
    up._jp_get(ctx, "calendar-0.html", JP)
    assert sleeps == [5.0] and ctx.outcome.requests == 2


@pytest.mark.parametrize("code", [302, 403, 404])
def test_jp_redirect_403_404_stop_at_once(tmp_path, code):
    ctx, sleeps = jp_ctx(tmp_path, [code])
    with pytest.raises(up.UpdateError, match=rf"^HTTP {code} from {JP}: stopped \(refusals and redirects end the run, "
                                             r"decision 96\(5\)\)$"):
        up._jp_get(ctx, "calendar-0.html", JP)
    assert sleeps == [] and ctx.outcome.requests == 1


def test_jp_no_answer_is_retried(tmp_path):
    ctx, sleeps = jp_ctx(tmp_path, [0, 200])         # curl_status gives 0 for a timeout or a failed connection
    up._jp_get(ctx, "calendar-0.html", JP)
    assert sleeps == [5.0]


def test_jp_max_requests_honoured_retries_counted(tmp_path):
    from macrolab import auctions_jp as aj
    ctx, sleeps = jp_ctx(tmp_path, [503] * 10)
    ctx.outcome.requests = aj.MAX_REQUESTS - 2          # room for this request and one retry
    with pytest.raises(up.UpdateError, match="HTTP 503"):
        up._jp_get(ctx, "calendar-0.html", JP)
    assert ctx.outcome.requests == aj.MAX_REQUESTS and sleeps == [5.0]


def test_forex_factory_still_never_retried(tmp_path):
    env, sleeps = env_for(tmp_path, http=lambda *a: 429)
    ctx = ctx_for(env, tmp_path, "calendar")
    assert ctx.request("p.html", "https://www.forexfactory.com/calendar")[0] == 429 and sleeps == []
