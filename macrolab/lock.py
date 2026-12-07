"""Lab 2, L2-5b: one lock so a refresh (scheduled, server, button, command line) and a Claude Code session never write
data/ at the same time (decision 45, plan D3).

The lock is the file data/.update.lock, created with O_CREAT | O_EXCL (exactly one creator wins). It holds JSON:
pid, owner (scheduled, cli, server or claude-code), command and the UTC start time. A lock is stale, and is removed,
only when its pid is no longer alive AND it is more than 2 hours old (so `lock acquire --owner claude-code`, whose own
process ends at once, holds for up to 2 hours unless released).

    python -m macrolab.cli lock acquire --owner claude-code
    python -m macrolab.cli lock status
    python -m macrolab.cli lock release
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .series import DATA_DIR

LOCK_PATH = DATA_DIR / ".update.lock"
OWNERS = ("scheduled", "cli", "server", "claude-code", "actions")
STALE_AFTER = dt.timedelta(hours=2)


class LockHeld(RuntimeError):
    """Another refresh or session holds the lock."""

    def __init__(self, info: dict):
        self.info = info
        super().__init__(f"lock held by {info.get('owner', '?')} since {info.get('started_utc', '?')} "
                         f"(pid {info.get('pid', '?')}, {info.get('command', '')})")


def pid_alive(pid: int) -> bool:
    """True when a process with this id is running. On Windows os.kill(pid, 0) would terminate the process, so the
    Win32 API is asked instead (OpenProcess + GetExitCodeProcess, STILL_ACTIVE = 259)."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        handle = k32.OpenProcess(0x1000, False, pid)        # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5             # access denied: it exists
        try:
            code = wintypes.DWORD()
            ok = k32.GetExitCodeProcess(handle, ctypes.byref(code))
            return bool(ok) and code.value == 259
        finally:
            k32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


@dataclass
class Lock:
    path: Path
    info: dict

    def release(self) -> None:
        release(self.path, pid=self.info.get("pid"))


def read(path: Path | None = None) -> dict | None:
    path = path or LOCK_PATH
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (ValueError, OSError):
        return {"owner": "?", "started_utc": "?", "pid": -1, "command": "unreadable lock file"}


def is_stale(info: dict, now: dt.datetime | None = None, alive=pid_alive) -> bool:
    now = now or dt.datetime.now(dt.timezone.utc)
    try:
        started = dt.datetime.fromisoformat(info["started_utc"].replace("Z", "+00:00"))
    except (KeyError, ValueError, AttributeError):
        started = dt.datetime.min.replace(tzinfo=dt.timezone.utc)
    return not alive(int(info.get("pid", -1))) and now - started > STALE_AFTER


def acquire(owner: str, command: str = "", path: Path | None = None, now: dt.datetime | None = None,
            alive=pid_alive, pid: int | None = None, trigger: str | None = None) -> Lock:
    """Take the lock or raise LockHeld. A stale lock is removed first (and reported in the returned info)."""
    if owner not in OWNERS:
        raise ValueError(f"unknown lock owner {owner!r}; one of {OWNERS}")
    path = Path(path or LOCK_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    now = now or dt.datetime.now(dt.timezone.utc)
    cleared = None
    held = read(path)
    if held is not None:
        if not is_stale(held, now, alive):
            raise LockHeld(held)
        cleared = held
        path.unlink(missing_ok=True)
    info = {"pid": pid if pid is not None else os.getpid(), "owner": owner, "command": command,
            "started_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ")}
    if trigger:
        info["trigger"] = trigger
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise LockHeld(read(path) or {"owner": "?"}) from None
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(info) + "\n")
    if cleared:
        info = {**info, "cleared_stale": cleared}
    return Lock(path, info)


def release(path: Path | None = None, pid: int | None = None) -> bool:
    """Remove the lock. With `pid`, only a lock taken by that pid is removed. Returns True when a lock was removed."""
    path = Path(path or LOCK_PATH)
    held = read(path)
    if held is None:
        return False
    if pid is not None and held.get("pid") != pid:
        return False
    path.unlink(missing_ok=True)
    return True


@contextmanager
def held(owner: str, command: str = "", path: Path | None = None):
    lk = acquire(owner, command, path)
    try:
        yield lk
    finally:
        lk.release()
