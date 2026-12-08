"""Decision 209(8)-(9): a headless layout check. Opens each page at each width in a headless Brave and lists (1) a page
wider than its window (sideways scroll) and (2) visible text-bearing elements whose boxes overlap (per line box, so a
wrapped inline run is compared line by line). Charts (SVG) and the hover card are left out: they draw over the page on
purpose. MacroLab's own pages on 127.0.0.1 only.

    python tools/layout_check.py [--base http://127.0.0.1:8000] [--widths 1280,1600,2560] [page ...]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import math_guard  # noqa: E402

PAGES = ("/", "/curves", "/calendar", "/fund", "/factors", "/import", "/research", "/research/equities",
         "/research/portfolio", "/research/paths")
WIDTHS = (1280, 1600, 2560)
PORT = 9336

CHECK_JS = r"""
(() => {
  const SEL = 'label,select,input,button,span,legend,a,p,h1,h2,h3,th,td,li,summary,code';
  const els = [...document.querySelectorAll(SEL)].filter((e) =>
    !e.closest('svg, .ml-hovercard, [hidden], .katex') && e.checkVisibility({ visibilityProperty: true, opacityProperty: true }));
  // a box clipped by a scrolling or clipping ancestor counts only for its visible part
  const clipOf = (e) => { let a = e.parentElement; let c = null;
    while (a && a !== document.body) { const o = getComputedStyle(a);
      if (o.overflowX !== 'visible' || o.overflowY !== 'visible') { const r = a.getBoundingClientRect();
        c = c ? { left: Math.max(c.left, r.left), top: Math.max(c.top, r.top), right: Math.min(c.right, r.right),
                  bottom: Math.min(c.bottom, r.bottom) } : { left: r.left, top: r.top, right: r.right, bottom: r.bottom }; }
      a = a.parentElement; } return c; };
  const boxes = (e) => { const c = clipOf(e);
    return [...e.getClientRects()].map((r) => c ? { left: Math.max(r.left, c.left), top: Math.max(r.top, c.top),
      right: Math.min(r.right, c.right), bottom: Math.min(r.bottom, c.bottom) } : r)
      .filter((r) => r.right - r.left > 1 && r.bottom - r.top > 1); };
  const name = (e) => (e.id ? '#' + e.id : e.tagName.toLowerCase() + (e.className && typeof e.className === 'string'
    ? '.' + e.className.trim().split(/\s+/)[0] : '')) + ' "' + (e.textContent || e.value || '').replace(/\s+/g, ' ').trim().slice(0, 30) + '"';
  const R = els.map(boxes);
  const out = [];
  for (let i = 0; i < els.length && out.length < 40; i++) {
    for (let j = i + 1; j < els.length; j++) {
      const a = els[i], b = els[j];
      if (a.contains(b) || b.contains(a)) continue;
      let hit = false;
      for (const r of R[i]) { for (const s of R[j]) {
        if (r.left < s.right - 1 && s.left < r.right - 1 && r.top < s.bottom - 1 && s.top < r.bottom - 1) hit = true; } }
      if (hit) out.push([name(a), name(b)]);
    }
  }
  return JSON.stringify({ overlaps: out, doc_width: document.documentElement.scrollWidth, window_width: innerWidth });
})()
"""


async def _run(base, pages, widths, settle=4.0):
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
        for w in widths:
            await call("Emulation.setDeviceMetricsOverride", width=w, height=1000, deviceScaleFactor=1, mobile=False)
            for path in pages:
                await call("Page.navigate", url=base + path)
                for _ in range(60):
                    r = await call("Runtime.evaluate", expression="document.readyState", returnByValue=True)
                    if r.get("result", {}).get("value") == "complete":
                        break
                    await asyncio.sleep(0.5)
                await asyncio.sleep(settle)
                r = await call("Runtime.evaluate", expression=CHECK_JS, returnByValue=True)
                res = json.loads(r["result"]["value"])
                res["sideways"] = res["doc_width"] > res["window_width"]
                out[f"{path} @ {w}"] = res
    return out


def check(base: str = "http://127.0.0.1:8000", pages=PAGES, widths=WIDTHS) -> dict:
    """{"<page> @ <width>": {"overlaps": [...], "sideways": bool, ...}}; raises FileNotFoundError without Brave."""
    if not base.startswith("http://127.0.0.1"):
        raise ValueError("the layout check reads MacroLab's own pages on 127.0.0.1 only")
    b = math_guard.brave_path()
    if b is None:
        raise FileNotFoundError("no Brave browser for the headless check")
    prof = tempfile.mkdtemp(prefix="mllayout_")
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
        return asyncio.run(_run(base, pages, widths))
    finally:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--widths", default=",".join(map(str, WIDTHS)))
    ap.add_argument("pages", nargs="*")
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    res = check(a.base, tuple(a.pages) or PAGES, tuple(int(x) for x in a.widths.split(",")))
    bad = 0
    for k, v in res.items():
        flags = (["sideways scroll"] if v["sideways"] else []) + [f"overlap {x} / {y}" for x, y in v["overlaps"]]
        bad += bool(flags)
        print(f"{k}: " + ("; ".join(flags) if flags else "ok"))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
