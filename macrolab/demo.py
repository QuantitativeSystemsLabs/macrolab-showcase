"""Decision 194(1): Demo Mode and the frozen snapshot of data/.

Standard library only, and importing nothing from MacroLab: `python -m macrolab.cli serve --demo` calls `preflight`
from the top of `macrolab/cli.py`, before `macrolab.series` (which reads MACROLAB_DATA_DIR once, at import) is loaded.
So the demo sets its environment before import; it does not re-exec.

    demo/<folder>/              a copy of data/ made by `python -m macrolab.cli demo-snapshot` (git-ignored)
    demo/<folder>/DEMO_MANIFEST.json
    demo/CURRENT                the folder name the demo serves

In demo: MACROLAB_DATA_DIR = the snapshot, MACROLAB_DEMO = 1, MACROLAB_ACTUALS_WATCH = off, no refresh, port 8001.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEMO_PORT = 8001
MANIFEST = "DEMO_MANIFEST.json"
CURRENT = "CURRENT"

# 194(1.5): the landing view. Manager Attribution on DBMF, daily view, full period, the trend model (decision 156's
# preset "Trend (12-futures TSMOM proxy)", model key "trend"); /curves when that fit's adjusted R-squared is below 0.40.
LANDING_MODEL = "trend"
LANDING_FUND = "/fund#fund=dbmf&view=daily&window=full&model=trend"
LANDING_RATES = "/curves?hide=fr#slopes"      # France's card hidden; the slopes section in view
LANDING_MIN_ADJ_R2 = 0.40


class DemoError(Exception):
    """A plain sentence: why the demo cannot start."""


def home(root: Path | None = None) -> Path:
    """The folder that holds demo/: the repository, or MACROLAB_DEMO_ROOT (tests only, like MACROLAB_DATA_DIR)."""
    return Path(root or os.environ.get("MACROLAB_DEMO_ROOT") or PROJECT_ROOT)


def demo_dir(root: Path | None = None) -> Path:
    return home(root) / "demo"


def resolve(root: Path | None = None) -> Path:
    """194(1.2): the snapshot folder demo/CURRENT names, or DemoError when it is missing, its folder is missing, or
    it resolves to the live data/ folder."""
    root = home(root)
    cur = demo_dir(root) / CURRENT
    if not cur.is_file():
        raise DemoError(f"No demo snapshot: {cur} is missing. Run `python -m macrolab.cli demo-snapshot` first.")
    name = cur.read_text(encoding="utf-8").strip()
    if not name:
        raise DemoError(f"{cur} is empty. Run `python -m macrolab.cli demo-snapshot`.")
    folder = (demo_dir(root) / name).resolve()
    if not folder.is_dir():
        raise DemoError(f"The demo snapshot {folder} named in {cur} is missing. Run `python -m macrolab.cli "
                        f"demo-snapshot`.")
    if folder in ((root / "data").resolve(), (PROJECT_ROOT / "data").resolve()):
        raise DemoError(f"{cur} names the live data/ folder; the demo serves a frozen copy only.")
    return folder


def is_demo() -> bool:
    return os.environ.get("MACROLAB_DEMO") == "1"


def apply_env(folder: Path) -> None:
    os.environ["MACROLAB_DATA_DIR"] = str(folder)
    os.environ["MACROLAB_DEMO"] = "1"
    os.environ["MACROLAB_ACTUALS_WATCH"] = "off"


def preflight(argv: list[str], root: Path | None = None) -> None:
    """Called from the top of macrolab/cli.py with sys.argv[1:]: for `serve --demo`, resolve the snapshot and set the
    environment before any data module is imported; a refusal prints its sentence and exits with code 2."""
    if not argv or argv[0] != "serve" or "--demo" not in argv:
        return
    try:
        folder = resolve(root)
    except DemoError as exc:
        print(f"MacroLab demo refused: {exc}", flush=True)
        raise SystemExit(2)
    apply_env(folder)


def manifest(folder: Path | None = None) -> dict:
    """The snapshot's DEMO_MANIFEST.json ({} when unreadable)."""
    try:
        folder = Path(folder) if folder else Path(os.environ["MACROLAB_DATA_DIR"])
        return json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    except Exception:                                   # noqa: BLE001 - the caption then reads "unknown"
        return {}


LOCK_FILES = (".update.lock", ".actuals.lock")        # held while copying: never part of a snapshot


def _last_csv_date(p: Path) -> str | None:
    try:
        lines = [x for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
        return lines[-1].split(",", 1)[0].strip('"') if len(lines) > 1 else None
    except Exception:                                   # noqa: BLE001
        return None


def _last_series_date(p: Path) -> str | None:
    try:
        r = json.loads(p.read_text(encoding="utf-8")).get("returns") or []
        return r[-1].get("date") if r else None
    except Exception:                                   # noqa: BLE001
        return None


def newest_dates(folder: Path) -> dict:
    """The newest stored date of each curve (data/curves/*.csv) and each series (data/series/*.json and the Equity
    Lab's data/equities/eq-*.json)."""
    folder = Path(folder)
    curves = {p.stem: _last_csv_date(p) for p in sorted((folder / "curves").glob("*.csv"))}
    series = {p.stem: _last_series_date(p) for p in sorted((folder / "series").glob("*.json"))}
    series.update({p.stem: _last_series_date(p) for p in sorted((folder / "equities").glob("eq-*.json"))
                   if not p.name.endswith(".bars.json")})
    return {"curves": curves, "series": series}


def snapshot(root: Path | None = None, today: str | None = None, data: Path | None = None) -> dict:
    """194(1.1): copy the live data/ folder (tracked and untracked files; lock files left out) to demo/data_<YYYYMMDD>/,
    write its DEMO_MANIFEST.json and demo/CURRENT. Takes the update lock (refused while it is held); never deletes or
    overwrites a snapshot."""
    import datetime as dt
    import hashlib
    import shutil

    from . import lock
    from .version import code_stamp

    root = home(root)
    data = Path(data or PROJECT_ROOT / "data")
    today = today or dt.date.today().strftime("%Y%m%d")
    name = f"data_{today}"
    dest = demo_dir(root) / name
    if dest.exists():
        raise DemoError(f"{dest} already exists; a snapshot is never overwritten.")
    lk = lock.acquire("cli", "demo-snapshot", path=data / ".update.lock")
    try:
        demo_dir(root).mkdir(parents=True, exist_ok=True)
        shutil.copytree(data, dest, ignore=shutil.ignore_patterns(*LOCK_FILES))
        files, total = {}, 0
        for p in sorted(dest.rglob("*")):
            if p.is_file():
                b = p.read_bytes()
                files[p.relative_to(dest).as_posix()] = hashlib.sha256(b).hexdigest()
                total += len(b)
        man = {"snapshot": name, "snapshot_date": f"{today[:4]}-{today[4:6]}-{today[6:]}",
               "created_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
               "code_stamp": code_stamp(PROJECT_ROOT), "file_count": len(files), "total_bytes": total,
               "newest": newest_dates(dest), "sha256": files}
        (dest / MANIFEST).write_text(json.dumps(man, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        (demo_dir(root) / CURRENT).write_text(name + "\n", encoding="utf-8")
    finally:
        lk.release()
    return {"folder": str(dest), "file_count": len(files), "total_bytes": total,
            "manifest_sha256": hashlib.sha256((dest / MANIFEST).read_bytes()).hexdigest()}


def snapshot_date(folder: Path | None = None) -> str:
    """The snapshot date shown in the demo header ("Data as of <date>"), YYYY-MM-DD."""
    return manifest(folder).get("snapshot_date") or "unknown"
