"""Decision 214(1): tests that need what a public copy cannot hold skip, naming what is missing.

A test that reads stored data (`data/...`, the git-ignored store each machine builds), the private BH Macro table
(`sources/private/...`) or a repository file the showcase export leaves out (`CLAUDE.md`, `.gitignore`,
`.github/workflows/refresh.yml`, `tools/<a tool not exported>`, a fixture kept out under its publisher's terms) is
marked with what it reads:

    from needs import needs, require

    pytestmark = needs("data/curves/us.csv")              # the whole file
    @needs("sources/private/bh-macro-usd.csv")             # one test
    def test_...(): ...
    require("data/futures/ES.json")                         # inside a test, or a fixture

The skip is decided by the presence of the thing the test reads, never by the machine's name or by being in the
showcase: where it is present the test runs exactly as before. `data/...` paths are read under `series.DATA_DIR`
(so `MACROLAB_DATA_DIR` moves them, as it moves the store); every other path is under the repository root. A path
ending in "/" needs a folder holding at least one file.
"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

PRIVATE = "sources/private/"


def _where(path: str) -> Path:
    if path.startswith("data/"):
        from macrolab import series
        return series.DATA_DIR / path[len("data/"):]
    return ROOT / path


def _present(path: str) -> bool:
    p = _where(path)
    if path.endswith("/"):
        return p.is_dir() and any(x.is_file() for x in p.rglob("*"))
    return p.exists()


def reason_for(path: str) -> str:
    if path.startswith("data/"):
        return f"needs stored data: {path}"
    if path == ".git":
        return "needs a git checkout: .git"
    if path.startswith(PRIVATE):
        return f"needs the private BH Macro table: {path}"
    return f"needs a file the public copy leaves out: {path}"


def missing(*paths: str) -> list[str]:
    return [p for p in paths if not _present(p)]


def skip_reason(*paths: str) -> str | None:
    gone = missing(*paths)
    return "; ".join(reason_for(p) for p in gone) if gone else None


def needs(*paths: str):
    """A mark: the test (or, as `pytestmark`, every test of the file) skips when any path is absent."""
    return pytest.mark.needs(*paths)


def require(*paths: str) -> None:
    """Inside a test or a fixture: skip now when any path is absent."""
    why = skip_reason(*paths)
    if why:
        pytest.skip(why)
