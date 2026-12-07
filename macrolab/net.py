"""The one place MacroLab starts console programs: curl and git (decisions 71(5), 73 B1; 2026-11-22).

Every download in `macrolab/` goes through `run_curl`, so two things hold everywhere:
- curl is found the same way on every machine: Windows' own `C:\\Windows\\System32\\curl.exe` first, then `curl` on
  the PATH (Linux runners, other installs);
- on Windows the child process gets `CREATE_NO_WINDOW`, so a refresh started by `pythonw` (the scheduled task, the
  launcher's server) never opens a console window.

The arguments are passed through unchanged: each caller keeps its own honest-client flags (-4, User-Agent
macrolab/0.1, --fail where it had it, --max-time, -o, -w, -D, -H). A URL carrying the FRED key still goes to curl on
standard input (`-K -` with `input=`), never on the command line (decision 38).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Callable

WINDOWS_CURL = Path(r"C:\Windows\System32\curl.exe")


class CurlNotFound(RuntimeError):
    """curl is not installed; downloads are impossible on this machine."""


def curl_path(windows_curl: Path = WINDOWS_CURL, which: Callable[[str], str | None] = shutil.which) -> str:
    """System32 curl if present, else `curl` on the PATH, else CurlNotFound naming the offline fallbacks."""
    if windows_curl.exists():
        return str(windows_curl)
    found = which("curl")
    if found:
        return found
    raise CurlNotFound("curl was not found on this machine; downloads need it. Offline fallbacks: load files saved by "
                       "hand with --from-dir (fetch-fred, fetch-curves, fetch-intl-macro, fetch-calendar).")


def no_window_flag(is_windows: bool | None = None) -> int:
    """CREATE_NO_WINDOW on Windows, 0 elsewhere (the platform check is injectable for tests)."""
    if is_windows is None:
        is_windows = os.name == "nt"
    return getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if is_windows else 0


def run_hidden(cmd: list[str], *, is_windows: bool | None = None, **kwargs) -> subprocess.CompletedProcess:
    """Run any console program without a console window (decision 73, Stage 2a B1). stdin is closed unless the caller passes
    `input=`; every other keyword (capture_output, text, timeout, cwd) goes to subprocess.run unchanged."""
    if "input" not in kwargs:
        kwargs.setdefault("stdin", subprocess.DEVNULL)
    kwargs["creationflags"] = no_window_flag(is_windows)
    return subprocess.run(list(cmd), **kwargs)


def run_curl(args: list[str], *, is_windows: bool | None = None, curl: str | None = None,
             **kwargs) -> subprocess.CompletedProcess:
    """Run `[curl, *args]` without a console window (through `run_hidden`)."""
    return run_hidden([curl or curl_path(), *args], is_windows=is_windows, **kwargs)


def run_git(args: list[str], *, cwd: str | Path | None = None, **kwargs) -> subprocess.CompletedProcess:
    """Run `git <args>` in the repository (default: the project root) without a console window; output as text."""
    from .series import PROJECT_ROOT
    kwargs.setdefault("capture_output", True)
    kwargs.setdefault("text", True)
    return run_hidden(["git", *args], cwd=str(cwd or PROJECT_ROOT), **kwargs)


# Decision 79(2): a committed meta never records a local folder. `fetched_from` is "download" for a live request and
# this label for files loaded with --from-dir (the folder itself stays in the command's own output).
LOCAL_FILES = "local files (--from-dir)"


def fetched_from_label(from_dir) -> str:
    return LOCAL_FILES if from_dir else "download"


def clean_fetched_from(meta: dict) -> dict:
    """A copy of `meta` whose `fetched_from`, if it holds anything but "download" or the label (a stored local path),
    reads the label instead."""
    if not isinstance(meta, dict):
        return meta
    out = meta
    v = meta.get("fetched_from")
    if v is not None and v not in ("download", LOCAL_FILES):
        out = {**out, "fetched_from": LOCAL_FILES}
    z = meta.get("latest_zip_used")                   # decision 81: the same rule for the BoE latest-ZIP path
    if isinstance(z, str) and ("\\" in z or "/" in z):
        out = {**out, "latest_zip_used": z.replace("\\", "/").rsplit("/", 1)[-1]}
    return out


def header_value(text: str, name: str) -> str | None:
    """The last value of a response header in a curl header dump (after any redirect); decision 188(1)."""
    val = None
    for ln in (text or "").splitlines():
        if ln.lower().startswith(name.lower() + ":"):
            val = ln.split(":", 1)[1].strip()
    return val
