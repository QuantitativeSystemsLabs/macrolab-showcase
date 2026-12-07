"""Local data sync (decision 73, Stage 2a, 2026-11-22).

The refresh workflow on GitHub is the only writer of `data/` for the cloud sources. A local machine catches up by
fast-forwarding `main` from GitHub, then refreshes the one local source, the release calendar (git-ignored,
decision 59(2)). "Refresh now", the server-start refresh and `python -m macrolab.cli sync` all run `refresh` below.

`pull()` only ever fast-forwards. It does nothing, and says why, when the current branch is not `main`, when any
tracked file has local changes, when the update lock is held, when GitHub cannot be reached, or when the local branch
has commits GitHub does not (not a fast-forward). It never merges, rebases, stashes or resets.
"""

from __future__ import annotations

import subprocess
import uuid
from dataclasses import dataclass
from typing import Callable

from . import lock as lk
from . import net

Git = Callable[[list[str]], subprocess.CompletedProcess]


@dataclass
class PullResult:
    pulled: bool                 # True when main moved forward
    commits: int = 0             # commits fast-forwarded
    data_commits: int = 0        # of those, commits touching data/
    reason: str = ""             # why nothing happened: not on main, local changes, lock held, offline, not a ...

    @property
    def message(self) -> str:
        if self.pulled:
            return (f"pulled {self.data_commits} data commit{'s' if self.data_commits != 1 else ''}"
                    + (f" ({self.commits} in all)" if self.commits != self.data_commits else ""))
        return f"sync: {self.reason}"


def _git(args: list[str]) -> subprocess.CompletedProcess:
    return net.run_git(args, timeout=120)


def _out(r: subprocess.CompletedProcess) -> str:
    return (r.stdout or "").strip()


def pull(git: Git = _git, lock_obj: lk.Lock | None = None, owner: str = "cli",
         acquire: Callable[..., lk.Lock] = lk.acquire) -> PullResult:
    """Fast-forward main from origin/main when it is safe; otherwise do nothing and return the reason."""
    branch = git(["rev-parse", "--abbrev-ref", "HEAD"])
    if branch.returncode != 0 or _out(branch) != "main":
        return PullResult(False, reason="not on main")
    status = git(["status", "--porcelain", "--untracked-files=no"])
    if status.returncode != 0 or _out(status):
        return PullResult(False, reason="local changes")
    own = lock_obj is None
    if own:
        try:
            lock_obj = acquire(owner, "sync pull")
        except lk.LockHeld:
            return PullResult(False, reason="lock held")
    try:
        if git(["fetch", "origin", "main"]).returncode != 0:
            return PullResult(False, reason="offline")
        ahead = git(["rev-list", "--count", "HEAD..origin/main"])
        n = int(_out(ahead) or 0) if ahead.returncode == 0 else 0
        if n == 0:
            return PullResult(False, reason="already up to date")
        if git(["merge-base", "--is-ancestor", "HEAD", "origin/main"]).returncode != 0:
            return PullResult(False, reason="not a fast-forward")
        data = git(["rev-list", "--count", "HEAD..origin/main", "--", "data"])
        nd = int(_out(data) or 0) if data.returncode == 0 else 0
        if git(["merge", "--ff-only", "origin/main"]).returncode != 0:
            return PullResult(False, reason="not a fast-forward")
        return PullResult(True, commits=n, data_commits=nd)
    finally:
        if own and lock_obj is not None:
            lock_obj.release()


def _ensure_private() -> list[dict]:
    try:
        from .importers import ensure
        return ensure()
    except Exception as exc:                            # noqa: BLE001 - never stops the sync
        return [{"slug": "*", "action": "error", "reason": f"{type(exc).__name__}: {str(exc)[:160]}"}]


def refresh(owner: str = "server", lock_obj: lk.Lock | None = None, on_line: Callable[[str], None] = print,
            run_id: str | None = None, trigger: str | None = None, git: Git = _git, runner=None, env=None,
            ensure_private=None):
    """`pull()`, then the local calendar update, under one lock. Returns the calendar run's RunResult, with the pull's
    outcome as its first note (shown by the refresh status). Used by "Refresh now", server start and `cli sync`."""
    from . import update as up
    runner = runner or up.run
    own = lock_obj is None
    if own:
        try:
            lock_obj = lk.acquire(owner, "sync", trigger=trigger)
        except lk.LockHeld as held:
            res = up.RunResult(run_id or "", owner, up._iso(up.Env().now()), trigger=trigger or "")
            res.lock_held = held.info
            res.exit_code = 0 if owner in ("scheduled", "server") else 1
            msg = f"skipped: lock held by {held.info.get('owner')} since {held.info.get('started_utc')}"
            res.lines.append(msg)
            on_line(msg)
            return res
    try:
        env = env or up.Env()
        run_id = run_id or env.now().astimezone(up.NY).strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        pr = pull(git=git, lock_obj=lock_obj, owner=owner)
        on_line(pr.message)
        # decision 78(4): one event per run in logs/update-YYYY-MM.log with the pull's outcome
        up.log(env, {"run": run_id, "event": "sync", "owner": owner, "trigger": trigger, "pulled": pr.pulled,
                     "commits": pr.commits, "data_commits": pr.data_commits,
                     "reason": "pulled" if pr.pulled else pr.reason})
        # decision 83(1): rebuild git-ignored private-fund series that are missing or stale (no network; never fails)
        for res in (ensure_private or _ensure_private)():
            if res["action"] != "current":
                up.log(env, {"run": run_id, "event": "private_series", **res})
                if res["action"] == "error":
                    on_line(f"private series {res['slug']}: {res['reason']}")
        return runner(owner, sources=list(up.LOCAL_SOURCES), lock_obj=lock_obj, on_line=on_line, run_id=run_id,
                      trigger=trigger, notes=[pr.message])
    finally:
        if own:
            lock_obj.release()
