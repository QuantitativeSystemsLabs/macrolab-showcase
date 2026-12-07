"""The code stamp (decision 112(1)): the commit the running code comes from.

The stamp is the hash of the most recent commit that touched code (`macrolab/`, `static/`, `tools/` or `pyproject.toml`),
`git log -1 --format=%H -- macrolab static tools pyproject.toml`, not `HEAD`: the refresh bot's data commits move `HEAD`
at least twice a day and must not restart the server. One function, used by the server (`/api/health`), the launcher
(`tools/launch_macrolab.pyw`, also run by the `\\MacroLab\\Server` task) and `tools/restart_server.ps1`'s check.
"unknown" when git is unavailable or fails; "unknown" never triggers a restart (decision 79(5)).

Standard library only: the launcher imports it before anything else of MacroLab.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Callable

from . import net        # standard library only; every console program goes through net (decision 71(5))

ROOT = Path(__file__).resolve().parent.parent
CODE_PATHS = ("macrolab", "static", "tools", "pyproject.toml")


def _git(args: list[str], repo: Path, timeout: float = 5) -> subprocess.CompletedProcess:
    return net.run_hidden(["git", *args], cwd=str(repo), capture_output=True, text=True, timeout=timeout)


def code_stamp(repo: Path | str | None = None, git: Callable[..., subprocess.CompletedProcess] | None = None) -> str:
    """The 40-hex hash of the last commit touching code in `repo` (default: this repository), or "unknown"."""
    repo = Path(repo or ROOT)
    try:
        args = ["log", "-1", "--format=%H", "--", *CODE_PATHS]
        r = git(args, timeout=5) if git is not None else _git(args, repo)
        sha = (r.stdout or "").strip() if r.returncode == 0 else ""
        return sha if len(sha) == 40 and all(c in "0123456789abcdef" for c in sha) else "unknown"
    except Exception:                                  # noqa: BLE001 - the stamp must never stop a caller
        return "unknown"


if __name__ == "__main__":                              # tools/restart_server.ps1: python -m macrolab.version [repo]
    print(code_stamp(sys.argv[1] if len(sys.argv) > 1 else None))
