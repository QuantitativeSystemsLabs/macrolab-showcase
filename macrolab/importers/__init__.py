"""Milestone 6: private-fund importers, one per fund (build spec Section 4.3, decision 82). Each reads a hand-checked
source table committed under `sources/private/` and writes `data/series/<slug>.json` (written by code only).

Decision 83(1): the series files are git-ignored and rebuilt locally whenever one is missing or was built from another
version of its source table. The JSON records the source table's SHA-256 (`source_sha256`, computed with LF line
endings, so a Windows checkout and a Linux one agree); `ensure()` compares it, never file times, so a fresh clone and a
`git pull` behave the same on both machines. `sync.refresh` (server start, "Refresh now", the hourly task) calls it
after the pull; any error is reported and never stops the server or the sync. No network.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable


def source_hash(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def sources_hash(paths: list[Path]) -> str:
    """One hash over several source tables (decision 84(7): the monthly table and the printed YTD table)."""
    if len(paths) == 1:
        return source_hash(paths[0])
    return hashlib.sha256("".join(source_hash(p) for p in paths).encode("ascii")).hexdigest()


def registry() -> dict[str, Any]:
    """slug -> importer module (each has SLUG, SOURCE_CSV and write(series_dir))."""
    from . import bh_macro
    return {bh_macro.SLUG: bh_macro}


def ensure(series_dir: Path | None = None, importers: dict[str, Any] | None = None) -> list[dict]:
    """Rebuild each registered series that is missing or stale. Returns one result per series:
    {"slug", "action": "rebuilt" | "current" | "error", "reason"}; never raises."""
    from .. import series as sr

    series_dir = Path(series_dir or sr.SERIES_DIR)
    out = []
    for slug, mod in (importers if importers is not None else registry()).items():
        try:
            want = sources_hash(list(getattr(mod, "SOURCE_FILES", None) or [mod.SOURCE_CSV]))
            path = series_dir / f"{slug}.json"
            existed, have = path.exists(), None
            if existed:
                try:
                    have = json.loads(path.read_text(encoding="utf-8")).get("source_sha256")
                except ValueError:
                    have = None
            if have == want:
                out.append({"slug": slug, "action": "current", "reason": "built from this source table"})
                continue
            mod.write(series_dir)
            reason = "missing" if not existed else ("no source hash" if have is None else "source table changed")
            out.append({"slug": slug, "action": "rebuilt", "reason": reason})
        except Exception as exc:                       # noqa: BLE001 - never stops the server or the sync
            out.append({"slug": slug, "action": "error", "reason": f"{type(exc).__name__}: {str(exc)[:160]}"})
    return out
