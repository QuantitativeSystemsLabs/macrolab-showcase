"""Decision 211(3): served text names no internal reference. Opens each public page in a headless Brave, opens every
drawer, and lists the visible text, captions, hover cards and titles that cite a decision or register number, H-001 or
a Lab number ("decision 198", "register 13.71(4)", "(Lab 3)", "H-001"). Code comments and documents keep them; the
pages use their titles (Manager Attribution, Portfolio Risk, Portfolio Construction, Path Simulator, Equity Lab).

    python tools/served_text.py [--base http://127.0.0.1:8000] [page ...]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import math_guard  # noqa: E402

PATTERN = re.compile(r"\bdecisions? \d|\bregister 1\d|\bH-001\b|\bLab \d", re.I)
PAGES = ("/", "/curves", "/calendar", "/fund", "/factors", "/import", "/research", "/research/equities",
         "/research/portfolio", "/research/paths",
         "/factors?hon=1&hyp=MES:c:long:2,ZN:c:short:1,MCL:c:long:3&hacct=100000&sm=2&sf=equity,oil")
PORT = 9337

READ_JS = r"""
(async () => {
  for (let k = 0; k < 3; k++) {
    for (const d of document.querySelectorAll('details:not([open])')) d.open = true;
    await new Promise((r) => setTimeout(r, 1500));
  }
  const parts = [document.body.innerText];
  for (const e of document.querySelectorAll('[data-card-head],[data-card-body],[data-card-built],[data-card-source],[title],[aria-label],[placeholder]')) {
    for (const a of ['data-card-head', 'data-card-body', 'data-card-built', 'data-card-source', 'title', 'aria-label', 'placeholder']) {
      const v = e.getAttribute(a); if (v) parts.push(v);
    }
  }
  return JSON.stringify(parts);
})()
"""


async def _run(base, pages, settle=6.0):
    import websockets
    out = {}
    urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{PORT}/json/new?about:blank", method="PUT"))
    page = [t for t in json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/list")) if t["type"] == "page"][0]
    async with websockets.connect(page["webSocketDebuggerUrl"], max_size=200_000_000) as ws:
        n = 0

        async def call(method, **params):
            nonlocal n
            n += 1
            await ws.send(json.dumps({"id": n, "method": method, "params": params}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == n:
                    return m.get("result", m)

        await call("Page.enable")
        await call("Emulation.setDeviceMetricsOverride", width=1400, height=1000, deviceScaleFactor=1, mobile=False)
        for path in pages:
            await call("Page.navigate", url=base + path)
            for _ in range(60):
                r = await call("Runtime.evaluate", expression="document.readyState", returnByValue=True)
                if r.get("result", {}).get("value") == "complete":
                    break
                await asyncio.sleep(0.5)
            await asyncio.sleep(settle)
            r = await call("Runtime.evaluate", expression=READ_JS, awaitPromise=True, returnByValue=True)
            texts = json.loads(r["result"]["value"])
            hits = []
            for t in texts:
                for line in t.splitlines():
                    if PATTERN.search(line) and line.strip() not in hits:
                        hits.append(line.strip()[:200])
            out[path] = hits
    return out


def scan(base: str = "http://127.0.0.1:8000", pages=PAGES) -> dict:
    """{page: [lines citing an internal reference]}; raises FileNotFoundError without Brave."""
    if not base.startswith("http://127.0.0.1"):
        raise ValueError("the scan reads MacroLab's own pages on 127.0.0.1 only")
    b = math_guard.brave_path()
    if b is None:
        raise FileNotFoundError("no Brave browser for the headless scan")
    prof = tempfile.mkdtemp(prefix="mltext_")
    p = subprocess.Popen([str(b), "--headless=new", "--hide-scrollbars", f"--remote-debugging-port={PORT}",
                          f"--user-data-dir={prof}", "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
                          "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=1)
                break
            except Exception:
                time.sleep(0.5)
        return asyncio.run(_run(base, pages))
    finally:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("pages", nargs="*")
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    res = scan(a.base, tuple(a.pages) or PAGES)
    bad = 0
    for k, v in res.items():
        print(f"{k}: {len(v)}")
        for line in v:
            print(f"    {line}")
        bad += len(v)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
