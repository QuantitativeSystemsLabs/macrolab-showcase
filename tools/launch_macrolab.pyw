"""MacroLab launcher (build spec decision 69(5)): run with pythonw.exe, so no console window opens.

1. Ask GET http://127.0.0.1:<port>/api/health. It must answer {"app": "macrolab"}; any other answer on the port means
   another program is using it, and the launcher stops with a message instead of starting a second server.
2. If nothing answers, start `.venv\\Scripts\\pythonw.exe -m macrolab.cli serve --port <port>` detached, in the
   repository folder (its output goes to logs/server.log), and wait up to 30 seconds for the health check.
   If MacroLab answers but reports another code stamp than the local `git rev-parse HEAD` (or no stamp: a server older
   than decision 79), the process listening on the port is stopped and the server started again as in step 2; a stamp
   "unknown" (git failed in the server) never triggers a restart (decision 79(5)).
3. Open Brave in app mode (`--app=http://127.0.0.1:<port>/`). Brave is found through the "App Paths" registry key for
   brave.exe (current user, then machine), then the usual install folders; if it is not found, the default browser
   opens instead, with a one-line notice.
If the server does not answer within 30 seconds, a message box names the log file. No retry loop. The server keeps
running after the window closes (the PC is switched off every evening, decision 48).
Decision 112: the code stamp compared is `macrolab.version.code_stamp` (the last commit touching code, not HEAD, so a
bot data commit never restarts the server), and a restart is deferred while the release watch has a read due within
6 minutes or one in progress (GET /api/calendar/watch); if that endpoint does not answer, the restart goes ahead.

    pythonw tools\\launch_macrolab.pyw [--port 8000] [--no-browser] [--demo]   (--demo: port 8001, decision 194)

Standard library only. Every outside effect (HTTP, process start, registry, browser, message box) is a parameter, so
tests replace them with fakes (tests/test_launcher.py).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from typing import Callable

ROOT_FOR_IMPORT = str(Path(__file__).resolve().parent.parent)
if ROOT_FOR_IMPORT not in sys.path:
    sys.path.insert(0, ROOT_FOR_IMPORT)
from macrolab import version as _version  # noqa: E402  (standard library only: the code stamp, decision 112(1))

ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = ROOT / "logs"
LAUNCHER_LOG = LOG_DIR / "launcher.log"
SERVER_LOG = LOG_DIR / "server.log"
WAIT_SECONDS = 30
APP_PATHS = r"Software\Microsoft\Windows\CurrentVersion\App Paths\brave.exe"

log = logging.getLogger("macrolab.launcher")


# ---------------------------------------------------------------------------
# Outside effects (replaced by fakes in the tests)
# ---------------------------------------------------------------------------

def http_get_json(url: str, timeout: float = 2.0) -> dict | None:
    """The JSON at the address, or None when nothing answers (or the answer is not JSON)."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError):
        return None


def registry_value(hive: str, key: str) -> str | None:
    """The default value of HKCU/HKLM\\<key>, or None."""
    try:
        import winreg
    except ImportError:
        return None
    root = {"HKCU": winreg.HKEY_CURRENT_USER, "HKLM": winreg.HKEY_LOCAL_MACHINE}[hive]
    try:
        with winreg.OpenKey(root, key) as k:
            value, _ = winreg.QueryValueEx(k, "")
            return str(value).strip('"') or None
    except OSError:
        return None


def start_detached(cmd: list[str], cwd: Path, log_path: Path) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    out = open(log_path, "ab")
    flags = 0
    if os.name == "nt":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    # Decision 111(4): started by the \\MacroLab\\Server task, the server must outlive the task, so it leaves the
    # task's job when the job allows it; where it does not, Windows refuses the flag and the server starts without it.
    breakaway = 0x01000000 if os.name == "nt" else 0          # CREATE_BREAKAWAY_FROM_JOB
    try:
        subprocess.Popen(cmd, cwd=str(cwd), stdout=out, stderr=out, stdin=subprocess.DEVNULL,
                         creationflags=flags | breakaway, close_fds=True)
    except OSError:
        if not breakaway:
            raise
        subprocess.Popen(cmd, cwd=str(cwd), stdout=out, stderr=out, stdin=subprocess.DEVNULL, creationflags=flags,
                         close_fds=True)


NO_WINDOW = 0x08000000 if os.name == "nt" else 0       # CREATE_NO_WINDOW


def local_head(root: Path = ROOT) -> str | None:
    """The local code stamp (decision 112(1): the last commit touching code, `macrolab.version.code_stamp`), or None
    when git fails ("unknown" never restarts)."""
    stamp = _version.code_stamp(root)
    return None if stamp == "unknown" else stamp


DEFER_WINDOW_S = 360        # decision 112(2): no restart with a watch read due within 6 minutes


def watch_deferral(port: int, get=http_get_json, now: Callable[[], "object"] | None = None) -> str | None:
    """Why a restart must wait (decision 112(2)), or None: the release watch is reading, or its next read is due within
    6 minutes (an overdue read counts as due). A watch endpoint that does not answer never defers."""
    import datetime as _dt
    w = get(f"http://127.0.0.1:{port}/api/calendar/watch")
    if not isinstance(w, dict):
        return None
    if w.get("reading"):
        return "watch read in progress"
    nxt = w.get("next_read_utc")
    if not nxt:
        return None
    try:
        due = _dt.datetime.fromisoformat(str(nxt).replace("Z", "+00:00"))
    except ValueError:
        return None
    t = (now or (lambda: _dt.datetime.now(_dt.timezone.utc)))()
    if (due - t).total_seconds() <= DEFER_WINDOW_S:
        return f"watch read due {due.strftime('%H:%M:%S')} UTC"
    return None


def listening_pid(port: int) -> int | None:
    """The process listening on 127.0.0.1:<port> (netstat -ano), or None. Diagnostics only (decision 191(0)): logged
    when a server answers but no server process of this repository is found."""
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, timeout=10,
                             creationflags=NO_WINDOW).stdout or ""
    except (OSError, subprocess.SubprocessError):
        return None
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[1] == f"127.0.0.1:{port}" and parts[3].upper() == "LISTENING":
            return int(parts[4])
    return None


_SERVE_RE = re.compile(r"-m\s+macrolab\.cli\s+serve(\s|$)")
_PORT_RE = re.compile(r"--port(?:\s+|=)(\d+)(\s|$)")


def is_server_command(cmdline: str | None, port: int, root: Path = ROOT) -> bool:
    """Decision 191(0): this repository's server on <port>, by its command line (the rule of
    tools/macrolab_server.ps1): it starts with this repository's .venv/Scripts/pythonw.exe or python.exe and runs
    "-m macrolab.cli serve" with "--port <port>" exactly."""
    if not cmdline:
        return False
    cl = cmdline.strip()
    if cl.startswith('"'):
        end = cl.find('"', 1)
        if end < 1:
            return False
        first = cl[1:end]
    else:
        first = cl.split()[0]
    venv = root / ".venv" / "Scripts"
    allowed = {os.path.normcase(str(venv / "pythonw.exe")), os.path.normcase(str(venv / "python.exe"))}
    if os.path.normcase(first) not in allowed or not _SERVE_RE.search(cl):
        return False
    m = _PORT_RE.search(cl)
    return bool(m) and int(m.group(1)) == port


def process_table() -> list[dict]:
    """Every process's ProcessId, ParentProcessId and CommandLine (Win32_Process through PowerShell), or []."""
    cmd = ["powershell", "-NoProfile", "-Command",
           "Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId, CommandLine | ConvertTo-Json -Compress"]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW).stdout or ""
        rows = json.loads(out) if out.strip() else []
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    return rows if isinstance(rows, list) else [rows]


def server_pids(port: int, procs: Callable[[], list[dict]] = process_table, root: Path = ROOT) -> list[int]:
    """Decision 191(0): this repository's server processes on <port>, found by command line (not netstat, which on the
    Surface does not show a launcher-started server's listener): each match, and its parent when the parent matches."""
    rows = procs()
    by_pid = {r.get("ProcessId"): r for r in rows}
    out: list[int] = []
    for r in rows:
        if is_server_command(r.get("CommandLine"), port, root):
            for pid in (r.get("ProcessId"), (by_pid.get(r.get("ParentProcessId")) or {}).get("ProcessId")):
                if pid is not None and pid not in out and is_server_command(by_pid[pid].get("CommandLine"), port, root):
                    out.append(pid)
    return out


def stop_pid(pid: int) -> bool:
    """Stop the process (and any child) with taskkill; True when taskkill succeeded."""
    try:
        r = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, text=True, timeout=15,
                           creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def release_stopped_locks(pids: list[int]) -> list[int]:
    """Decision 192(0)(a): after stopping server processes, remove the update lock when exactly one of those pids holds
    it (lock.release(pid=...)); a lock held by any other pid is left, and lock.is_stale's 2-hour rule is unchanged.
    Returns the pids whose lock was released."""
    try:
        from macrolab import lock as _lock
    except Exception:                                   # never stops the launcher
        log.exception("could not import macrolab.lock to release a stopped server's lock")
        return []
    return [p for p in pids if _lock.release(pid=p)]


def open_brave(brave: str, url: str) -> None:
    subprocess.Popen([brave, f"--app={url}"], close_fds=True)


def message_box(text: str, title: str = "MacroLab") -> None:
    if os.name == "nt":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, title, 0x40)
    else:  # pragma: no cover - Windows is the target
        print(f"{title}: {text}", file=sys.stderr)


# ---------------------------------------------------------------------------
# Logic
# ---------------------------------------------------------------------------

def health_state(port: int, get: Callable[[str], dict | None] = http_get_json) -> str:
    """"macrolab", "other" (something else answers on the port) or "down"."""
    j = get(f"http://127.0.0.1:{port}/api/health")
    if j is None:
        return "down"
    return "macrolab" if isinstance(j, dict) and j.get("app") == "macrolab" else "other"


def find_brave(reg: Callable[[str, str], str | None] = registry_value, exists: Callable[[str], bool] = os.path.exists,
               env: dict | None = None) -> tuple[str | None, str]:
    """(path, how found): the App Paths registry key (HKCU, then HKLM), then the usual install folders."""
    env = os.environ if env is None else env
    for hive in ("HKCU", "HKLM"):
        p = reg(hive, APP_PATHS)
        if p and exists(p):
            return p, f"registry {hive}"
    candidates = []
    for var in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
        base = env.get(var)
        if base:
            candidates.append(str(Path(base) / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe"))
    for c in candidates:
        if exists(c):
            return c, "install folder"
    return None, "not found"


def code_mismatch(health: dict | None, head: str | None) -> str | None:
    """Why the running server should be restarted (decision 79(5)), or None: its code stamp differs from the local
    HEAD, or it reports none (an older server). "unknown" on either side never restarts."""
    if not isinstance(health, dict) or not head:
        return None
    code = health.get("code")
    if code == "unknown":
        return None
    if not code:
        return f"code (none: older server) != {head[:12]}"
    return f"code {code[:12]} != {head[:12]}" if code != head else None


def wait_until_down(port: int, get=http_get_json, sleep=time.sleep, clock=time.monotonic, timeout: float = 10) -> bool:
    end = clock() + timeout
    while clock() < end:
        if health_state(port, get) == "down":
            return True
        sleep(0.25)
    return health_state(port, get) == "down"


def wait_until_up(port: int, get=http_get_json, sleep=time.sleep, clock=time.monotonic,
                  timeout: float = WAIT_SECONDS) -> bool:
    end = clock() + timeout
    while clock() < end:
        if health_state(port, get) == "macrolab":
            return True
        sleep(0.5)
    return health_state(port, get) == "macrolab"


def server_command(port: int, root: Path = ROOT, demo: bool = False) -> list[str]:
    exe = root / ".venv" / "Scripts" / "pythonw.exe"
    cmd = [str(exe), "-m", "macrolab.cli", "serve", "--port", str(port)]
    return cmd + ["--demo"] if demo else cmd       # decision 194(1.6): the demo version, its own server and window


def run(port: int = 8000, open_window: bool = True, get=http_get_json, start=start_detached, reg=registry_value,
        exists=os.path.exists, env: dict | None = None, brave_open=open_brave, default_open=webbrowser.open,
        notify=message_box, sleep=time.sleep, clock=time.monotonic, head=local_head, find_pids=server_pids,
        stop=stop_pid, utcnow=None, release_locks=release_stopped_locks, demo: bool = False) -> int:
    url = f"http://127.0.0.1:{port}/"
    state = health_state(port, get)
    log.info("health on port %s: %s", port, state)
    if state == "other":
        notify(f"Port {port} answers, but not as MacroLab. Another program is using it; MacroLab was not started.")
        return 2
    if state == "macrolab":
        h = get(f"http://127.0.0.1:{port}/api/health")
        why = code_mismatch(h, head())
        if why is None:
            log.info("server code current (%s)", (h or {}).get("code", "?")[:12] if isinstance(h, dict) else "?")
        elif (wait := watch_deferral(port, get, utcnow)) is not None:
            log.info("%s: restart deferred (%s)", why, wait)
        else:
            log.info("%s: restarting", why)
            pids = find_pids(port)
            if not pids:
                log.error("no server process of this repository found on port %s (netstat shows pid %s); keeping it",
                          port, listening_pid(port))
            elif not all([stop(p) for p in pids]) or not wait_until_down(port, get, sleep, clock):
                log.error("could not stop the server on port %s (pid %s); keeping it", port,
                          ", ".join(map(str, pids)))
            else:
                log.info("stopped pid %s", ", ".join(map(str, pids)))
                freed = release_locks(pids)             # 192(0)(a): a lock left by a stopped server
                if freed:
                    log.info("released the update lock held by stopped pid %s", ", ".join(map(str, freed)))
                state = "down"
    if state == "down":
        cmd = server_command(port, demo=demo)
        log.info("starting the server: %s (output to %s)", " ".join(cmd), SERVER_LOG)
        start(cmd, ROOT, SERVER_LOG)
        if not wait_until_up(port, get, sleep, clock):
            log.error("no answer within %s s", WAIT_SECONDS)
            notify(f"MacroLab did not answer within {WAIT_SECONDS} seconds. See the log: {SERVER_LOG}")
            return 3
        log.info("server answering")
    if not open_window:
        return 0
    brave, how = find_brave(reg, exists, env)
    if brave:
        log.info("opening Brave (%s): %s --app=%s", how, brave, url)
        brave_open(brave, url)
    else:
        log.info("Brave not found; opening the default browser")
        default_open(url)
        notify("Brave was not found, so MacroLab opened in the default browser.")
    return 0


SOURCES = ("app", "task", "restart")
LOG_FORMAT = "%(asctime)s %(levelname)s [%(source)s] %(message)s"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Decision 113(1)(c): every log line names its entry point. The shortcut (browser) is `app`; `--no-browser` is
    `task` (the \\\\MacroLab\\\\Server task, whose registered command is unchanged); `tools/restart_server.ps1` passes
    `--source restart`."""
    ap = argparse.ArgumentParser(description="Start MacroLab if needed and open it in Brave's app mode.")
    ap.add_argument("--port", type=int, default=None, help="default 8000; 8001 with --demo")
    ap.add_argument("--demo", action="store_true", help="decision 194(1.6): the demo version (serve --demo)")
    ap.add_argument("--no-browser", action="store_true", help="start or check the server only")
    ap.add_argument("--source", choices=SOURCES, default=None,
                    help="the entry point named in logs/launcher.log (default: app, or task with --no-browser)")
    args = ap.parse_args(argv)
    if args.source is None:
        args.source = "task" if args.no_browser else "app"
    if args.port is None:
        args.port = 8001 if args.demo else 8000
    return args


def configure_log(path: Path, source: str) -> None:
    """The launcher log with the entry point on every line: '... INFO [task] health on port 8000: macrolab'."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(str(path), encoding="utf-8")
    handler.setFormatter(logging.Formatter(LOG_FORMAT))

    def add_source(record: logging.LogRecord) -> bool:
        record.source = source
        return True
    handler.addFilter(add_source)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    configure_log(LAUNCHER_LOG, args.source)
    try:
        return run(args.port, not args.no_browser, demo=args.demo)
    except Exception as exc:  # noqa: BLE001 - a launcher must say what went wrong, not vanish
        log.exception("launcher failed")
        message_box(f"MacroLab launcher failed: {exc}. See {LAUNCHER_LOG}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
