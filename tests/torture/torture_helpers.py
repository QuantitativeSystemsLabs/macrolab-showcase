"""Decision 212: the torture suite's helpers. A synthetic store in a temporary folder and a server reading it (never the
live data/); a snapshot of the live store's files, so a test can prove nothing was written there."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.append(str(HERE))
ROOT = HERE.parent.parent

import synth_store  # noqa: E402


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait(url: str, tries: int = 240) -> None:
    for _ in range(tries):
        try:
            urllib.request.urlopen(url, timeout=2)
            return
        except Exception:
            time.sleep(0.25)
    raise AssertionError(f"no answer from {url}")


class Server:
    """A MacroLab server on the synthetic store; `get` and `post` answer (status, parsed JSON or text)."""

    def __init__(self, folder: Path, extra_env: dict | None = None):
        self.folder = folder
        self.port = free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "macrolab.app:app", "--host", "127.0.0.1", "--port",
                                      str(self.port), "--log-level", "warning"], cwd=ROOT,
                                     env={**synth_store.server_env(folder), **(extra_env or {})},
                                     stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL)
        wait(self.base + "/api/health")

    def request(self, method: str, path: str, body: bytes | None = None, ctype: str | None = None, timeout=180):
        req = urllib.request.Request(self.base + path, data=body, method=method,
                                     headers={**({"Content-Type": ctype} if ctype else {}), "Host": f"127.0.0.1:{self.port}"})
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                status, raw = r.status, r.read()
        except urllib.error.HTTPError as e:
            status, raw = e.code, e.read()
        return status, raw, time.perf_counter() - t0

    def json(self, method: str, path: str, payload=None, timeout=180):
        body = None if payload is None else json.dumps(payload).encode()
        status, raw, secs = self.request(method, path, body, "application/json" if body is not None else None, timeout)
        return status, strict_json(raw), secs

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def _no_constant(name):
    raise ValueError(f"{name} in JSON")


def strict_json(raw: bytes):
    """The body parsed as JSON with NaN and Infinity refused (ValueError), or None when it is not JSON."""
    try:
        return json.loads(raw.decode("utf-8"), parse_constant=_no_constant)
    except UnicodeDecodeError:
        return None
    except json.JSONDecodeError:
        return None


TORTURE_NAMES = ("eq-s0", "im-fund", "fund0", "torture", "s0000", "名", "passwd", "drop table")


def live_leaks() -> list[str]:
    """Files in the live store (data/, the futures staging folder) whose names carry the torture suite's own names or
    hostile strings: the proof that nothing the suite sent was written outside its temporary folder."""
    out = []
    for base in (ROOT / "data", ROOT / "sources" / "private" / "raw" / "futures" / "staging", ROOT / "data" / "lists"):
        if base.is_dir():
            for p in base.rglob("*"):
                n = p.name.lower()
                if any(t in n for t in TORTURE_NAMES):
                    out.append(str(p))
    return out
