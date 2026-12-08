"""Refresh fallback for dropped scheduled runs (decision 80(1)), run by the local scheduled sync on the primary machine
only (local_settings.primary_machine, decision 196).

GitHub may start a scheduled workflow hours late or not at all (the 23 Nov 2026 12:41 UTC run never started). After
each `sync --scheduled`, the primary machine (its computer name set as primary_machine) looks at the most recent
slot S of `refresh.yml`'s crons with now >= S + 90 minutes. If GitHub lists no run created at or after S that covers
the slot (decision 81(1): a `schedule` run, or a run titled "Data refresh (normal)"; full-history runs and dispatches
from before run titles existed never cover a slot), it dispatches one normal refresh (`gh workflow run refresh.yml`, never a `full_history` input),
at most once per slot (recorded in `logs/fallback_state.json`, git-ignored). Any other machine never dispatches. When `gh`
is missing, not signed in or offline: one log line, nothing else. Every decision is one event in
`logs/update-YYYY-MM.log`: {"event": "fallback", "slot", "dispatched", "reason"}.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Callable

from . import net
from . import local_settings
from .series import PROJECT_ROOT

WORKFLOW = PROJECT_ROOT / ".github" / "workflows" / "refresh.yml"
GRACE = dt.timedelta(minutes=90)
STATE_NAME = "fallback_state.json"
KEEP_SLOTS = 20

Gh = Callable[[list[str]], subprocess.CompletedProcess]


def _gh(args: list[str]) -> subprocess.CompletedProcess:
    return net.run_hidden(["gh", *args], cwd=str(PROJECT_ROOT), capture_output=True, text=True, timeout=60)


def slots(workflow: Path = WORKFLOW) -> list[tuple[int, int]]:
    """(hour, minute) UTC of every daily cron in the workflow (`- cron: "41 12 * * *"`), sorted."""
    text = Path(workflow).read_text(encoding="utf-8")
    out = [(int(h), int(m)) for m, h in re.findall(r'cron:\s*"(\d{1,2}) (\d{1,2}) \* \* \*"', text)]
    return sorted(set(out))


def due_slot(now: dt.datetime, times: list[tuple[int, int]], grace: dt.timedelta = GRACE) -> dt.datetime | None:
    """The most recent slot S (UTC) with now >= S + grace, from today's and yesterday's slots."""
    now = now.astimezone(dt.timezone.utc)
    cands = [dt.datetime.combine(now.date() - dt.timedelta(days=d), dt.time(h, m), dt.timezone.utc)
             for d in (0, 1) for h, m in times]
    ready = [s for s in cands if now >= s + grace]
    return max(ready) if ready else None


NORMAL_TITLE = "Data refresh (normal)"


def covers(run: dict) -> bool:
    """Decision 81(1): a scheduled run, or a run whose title says it is a normal refresh."""
    return run.get("event") == "schedule" or run.get("displayTitle") == NORMAL_TITLE


def _parse(t: str) -> dt.datetime:
    return dt.datetime.fromisoformat(t.replace("Z", "+00:00"))


def _read_state(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def check(now: dt.datetime | None = None, *, environ=None, gh: Gh = _gh, log_dir: Path | None = None,
          workflow: Path = WORKFLOW, log: Callable[[dict], None] | None = None) -> dict:
    """One fallback decision. Returns the logged event."""
    from . import update as up

    environ = os.environ if environ is None else environ
    now = now or dt.datetime.now(dt.timezone.utc)
    log_dir = Path(log_dir) if log_dir else up.LOG_DIR
    env = up.Env(log_dir=log_dir, now=lambda: now)
    emit = log or (lambda ev: up.log(env, ev))

    def done(slot, dispatched, reason):
        ev = {"event": "fallback", "slot": slot.strftime("%Y-%m-%dT%H:%MZ") if slot else None,
              "dispatched": dispatched, "reason": reason}
        emit(ev)
        return ev

    machine = (environ.get("COMPUTERNAME") or "").upper()
    if not local_settings.is_primary(environ):
        return done(None, False, f"not the primary machine ({machine or 'unknown machine'}); the fallback runs only there")
    slot = due_slot(now, slots(workflow))
    if slot is None:
        return done(None, False, "too early: no slot is 90 minutes old yet")
    state_path = log_dir / STATE_NAME
    state = _read_state(state_path)
    key = slot.strftime("%Y-%m-%dT%H:%MZ")
    if key in state.get("dispatched_slots", []):
        return done(slot, False, "already dispatched for this slot")
    try:
        r = gh(["run", "list", "-w", "refresh.yml", "--json", "createdAt,event,displayTitle", "-L", "30"])
    except (OSError, subprocess.SubprocessError) as exc:
        return done(slot, False, f"gh unavailable ({type(exc).__name__}); nothing done")
    if r.returncode != 0:
        return done(slot, False, f"gh run list failed ({(r.stderr or '').strip()[:120]}); nothing done")
    try:
        runs = json.loads(r.stdout or "[]")
        after = [(x, _parse(x["createdAt"])) for x in runs]
    except (ValueError, KeyError, TypeError):
        return done(slot, False, "gh run list gave an unreadable answer; nothing done")
    after = [(x, c) for x, c in after if c >= slot]
    present = [c for x, c in after if covers(x)]
    if present:
        return done(slot, False, f"run present (created {min(present):%Y-%m-%d %H:%M} UTC)")
    ignored = len(after)
    try:
        d = gh(["workflow", "run", "refresh.yml"])
    except (OSError, subprocess.SubprocessError) as exc:
        return done(slot, False, f"gh unavailable ({type(exc).__name__}); nothing done")
    if d.returncode != 0:
        return done(slot, False, f"gh workflow run failed ({(d.stderr or '').strip()[:120]})")
    slots_done = (state.get("dispatched_slots", []) + [key])[-KEEP_SLOTS:]
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps({"dispatched_slots": slots_done}, indent=2) + "\n", encoding="utf-8")
    return done(slot, True, "no run since the slot covers it"
                + (f" ({ignored} full-history or untitled run(s) ignored)" if ignored else "")
                + ": dispatched one normal refresh")
