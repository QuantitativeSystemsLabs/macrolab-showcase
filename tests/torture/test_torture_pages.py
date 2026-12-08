"""Decision 212(6): every page in a headless browser, the full version and the demo, on the existing browser harness
(`tests/test_import_browser.Page`). One test per page and version: open the page, change each control once (each select
to another option, each checkbox, number, date and search field, each button except those that delete, replace,
reveal, refresh, fetch from the web or leave the page), then check: no uncaught exception, no console error, no failed
request and no answer of 500 or above (answers of 400 to 499 are the page's own refusals in words, listed, not
failures); the math guard's findings on the page; no internal reference in the page's served text (the Part 3 guard).

Rules (7 December 2026): the server runs on a temporary synthetic store with MACROLAB_OFFLINE=1 (the routes that
would reach the internet answer 403), the release watch off, never `serve` (so no start-up refresh); no control that
refreshes, imports from the web or fetches from Yahoo is pressed; each test has 120 seconds, and a page that exceeds
them is a finding (the test fails naming it), not something debugged here. Marked `browser` (`pytest -m browser`)."""
from __future__ import annotations

import asyncio
import json
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "tools"))
from torture_helpers import Server  # noqa: E402
from test_import_browser import Page, _free_port, _wait  # noqa: E402

pytestmark = [pytest.mark.torture, pytest.mark.browser]

LIMIT = 120
FULL = ("/", "/curves", "/calendar", "/fund", "/factors", "/import", "/research", "/research/equities",
        "/research/portfolio", "/research/paths?key=spy")
DEMO = ("/fund", "/curves", "/calendar", "/factors", "/research", "/research/equities")
SERVED = re.compile(r"\bdecisions? \d|\bregister 1\d|\bH-001\b|\bLab \d", re.I)
BAD_NET = re.compile(r"status of 5\d\d|net::ERR_(?!ABORTED)")
FOUR = re.compile(r"status of 4\d\d")

CONTROLS = r"""
(async () => {
  window.confirm = () => false; window.alert = () => {}; window.prompt = () => null;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const visible = (e) => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length);
  const fire = (e, t) => e.dispatchEvent(new Event(t, { bubbles: true }));
  // never pressed: deleting, replacing, revealing, refreshing, fetching from the web, copying, leaving the page
  const SKIP = /delete|remove|replace|reveal|refresh|fetch|yahoo|import|download|export|copy|sign|clear all/i;
  let n = 0;
  for (const d of document.querySelectorAll("details")) d.open = true;
  await sleep(300);
  for (const s of document.querySelectorAll("select")) {
    if (s.disabled || s.options.length < 2) continue;
    s.selectedIndex = (s.selectedIndex + 1) % s.options.length; fire(s, "change"); n++; await sleep(60);
  }
  for (const c of document.querySelectorAll("input[type=checkbox], input[type=radio]")) {
    if (c.disabled || !visible(c)) continue;
    c.click(); n++; await sleep(30);
  }
  for (const i of document.querySelectorAll("input[type=number], input[type=date], input[type=search], input[type=text], input:not([type])")) {
    if (i.disabled || i.readOnly || !visible(i)) continue;
    i.value = i.type === "date" ? "2025-06-02" : i.type === "number" ? String(i.min || 5) : "s";
    fire(i, "input"); fire(i, "change"); n++; await sleep(40);
  }
  for (const b of document.querySelectorAll("button")) {
    if (b.disabled || !visible(b) || SKIP.test((b.textContent || "") + " " + (b.id || "") + " " + (b.title || ""))) continue;
    if (b.closest("header, nav")) continue;                // the menu bar: Refresh now and the menus
    b.click(); n++; await sleep(80);
  }
  await sleep(2500);
  return n;
})()
"""

TEXT = r"""(() => {
  const parts = [document.body.innerText];
  for (const e of document.querySelectorAll('[data-card-head],[data-card-body],[data-card-built],[title],[aria-label],[placeholder]'))
    for (const a of ['data-card-head', 'data-card-body', 'data-card-built', 'title', 'aria-label', 'placeholder']) {
      const v = e.getAttribute(a); if (v) parts.push(v);
    }
  return JSON.stringify(parts);
})()"""


class DetailPage(Page):
    """The harness's Page, recording each uncaught exception's description and place as well as its short text."""

    async def call(self, method, **params):
        self.n += 1
        await self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            m = json.loads(await self.ws.recv())
            if m.get("method") == "Runtime.exceptionThrown":
                d = m["params"]["exceptionDetails"]
                where = f"{d.get('url', '')}:{d.get('lineNumber', '')}"
                self.errors.append(f"{d.get('text', 'exception')} {(d.get('exception') or {}).get('description', '')[:240]} "
                                   f"at {where}")
            elif m.get("method") == "Runtime.consoleAPICalled" and m["params"].get("type") == "error":
                self.errors.append(" ".join(str(a.get("value", a.get("description", ""))) for a in m["params"]["args"]))
            elif m.get("method") == "Log.entryAdded" and m["params"]["entry"].get("level") == "error":
                e = m["params"]["entry"]
                self.errors.append(e.get("text", "log error") + (f" ({e['url']})" if e.get("url") else ""))
            if m.get("id") == self.n:
                return m.get("result", m)


async def _flow(base: str, path: str, cdp: int) -> dict:
    import math_guard
    import websockets
    urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{cdp}/json/new?about:blank", method="PUT"))
    tgt = [t for t in json.load(urllib.request.urlopen(f"http://127.0.0.1:{cdp}/json/list")) if t["type"] == "page"][0]
    async with websockets.connect(tgt["webSocketDebuggerUrl"], max_size=200_000_000) as ws:
        p = DetailPage(ws)
        await p.call("Emulation.setDeviceMetricsOverride", width=1400, height=1000, deviceScaleFactor=1, mobile=False)
        for d in ("Page", "Runtime", "Log"):
            await p.call(f"{d}.enable")
        await p.goto(base + path)
        await asyncio.sleep(2)
        actions = await p.js(CONTROLS)
        await asyncio.sleep(5)                                # the answers to the last changes, and their typesetting
        texts = json.loads(await p.js(TEXT) or "[]")
        guard = json.loads(await p.js(math_guard.SCAN_JS) or "{}")
        if guard.get("findings"):                             # a pass still running: the second scan decides
            await asyncio.sleep(5)
            guard = json.loads(await p.js(math_guard.SCAN_JS) or "{}")
        return {"actions": actions, "errors": list(p.errors), "texts": texts, "guard": guard}


def _run(base: str, path: str) -> dict:
    import math_guard
    cdp = _free_port()
    prof = tempfile.mkdtemp(prefix="mltorture_")
    br = subprocess.Popen([str(math_guard.brave_path()), "--headless=new", "--hide-scrollbars",
                           f"--remote-debugging-port={cdp}", f"--user-data-dir={prof}", "--use-angle=swiftshader",
                           "--enable-unsafe-swiftshader", "about:blank"], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL)
    try:
        _wait(f"http://127.0.0.1:{cdp}/json/version")
        try:
            return asyncio.run(asyncio.wait_for(_flow(base, path, cdp), LIMIT))
        except (asyncio.TimeoutError, TimeoutError):
            pytest.fail(f"finding: {path} did not settle within {LIMIT} s with every control changed once")
    finally:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(br.pid)], capture_output=True)


def _check(path: str, out: dict):
    import math_guard
    bad = [e for e in out["errors"] if not FOUR.search(e) or BAD_NET.search(e)]
    assert bad == [], f"{path}: {bad[:6]}"
    served = sorted({line.strip()[:160] for t in out["texts"] for line in t.splitlines() if SERVED.search(line)})
    assert served == [], f"{path}: internal references served: {served[:6]}"
    findings = out["guard"].get("findings") or []
    assert findings == [], f"{path}: math guard: {findings[:6]}"
    where = math_guard.where_findings({path: out["guard"]}).get(path) or []
    assert where == [], f"{path}: formulas without their Where list: {where[:6]}"


@pytest.fixture(scope="module")
def demo_server(small_store):
    srv = Server(small_store[0], {"MACROLAB_DEMO": "1"})
    yield srv
    srv.stop()


def _need_brave():
    import math_guard
    if math_guard.brave_path() is None:
        pytest.skip("no Brave browser for the headless checks")


@pytest.mark.parametrize("path", FULL)
def test_page_full_version(small_server, path):
    _need_brave()
    out = _run(small_server.base, path)
    print(f"\nTORTURE PAGE full {path}: {out['actions']} controls changed; "
          f"{sum(1 for e in out['errors'] if FOUR.search(e))} refusals in words (4xx)")
    _check(path, out)


@pytest.mark.parametrize("path", DEMO)
def test_page_demo_version(demo_server, path):
    _need_brave()
    out = _run(demo_server.base, path)
    print(f"\nTORTURE PAGE demo {path}: {out['actions']} controls changed")
    _check(path, out)


def test_the_web_routes_answer_403_offline(small_server):
    for path in ("/api/update", "/api/calendar/refresh-actuals", "/api/equities/tickers", "/api/equities/tickers/confirm"):
        s, b, _ = small_server.json("POST", path, {})
        assert s == 403 and "offline" in b["detail"], (path, s, b)


DOM_1000 = r"""(async () => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  for (let i = 0; i < 120 && !document.querySelector("#pf-picker .pk-chip"); i++) await sleep(250);
  await sleep(1500);
  const more = document.querySelector("#pf-picker .pk-more");
  return JSON.stringify({nodes: document.getElementsByTagName("*").length,
                         chips: document.querySelectorAll("#pf-picker .pk-chip").length,
                         more: more ? more.textContent : null});
})()"""


@pytest.mark.torture_slow
def test_portfolio_page_with_1000_inputs(tmp_path_factory):
    """212(3): a 1,000-input selection opened through the address (a saved list): a short row of chips with "+N more",
    a page of bounded size, no console error, no overlap at 1280 px, the math guard at 0, within 120 s."""
    _need_brave()
    import layout_check
    import synth_store
    folder = tmp_path_factory.mktemp("torture_dom")
    info = synth_store.build(folder, n_stocks=1000, n_funds=2, years=3)
    srv = Server(folder)
    try:
        s, b, _ = srv.json("POST", "/api/lists/save", {"name": "torture dom",
                                                        "keys": [f"eq-{t.lower()}" for t in info["stocks"]]})
        assert s == 200, b
        path = f"/research/portfolio?list={b['id']}"
        out = _run(srv.base, path)                        # every control changed once, the guards, within 120 s
        _check(path, out)
        import math_guard
        cdp = _free_port()
        prof = tempfile.mkdtemp(prefix="mltorture_")
        br = subprocess.Popen([str(math_guard.brave_path()), "--headless=new", "--hide-scrollbars",
                               f"--remote-debugging-port={cdp}", f"--user-data-dir={prof}", "--use-angle=swiftshader",
                               "--enable-unsafe-swiftshader", "about:blank"], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL)

        async def dom():
            import websockets
            urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{cdp}/json/new?about:blank", method="PUT"))
            tgt = [t for t in json.load(urllib.request.urlopen(f"http://127.0.0.1:{cdp}/json/list"))
                   if t["type"] == "page"][0]
            async with websockets.connect(tgt["webSocketDebuggerUrl"], max_size=200_000_000) as ws:
                p = DetailPage(ws)
                for d in ("Page", "Runtime", "Log"):
                    await p.call(f"{d}.enable")
                await p.goto(srv.base + path)
                return json.loads(await p.js(DOM_1000)), list(p.errors)
        try:
            _wait(f"http://127.0.0.1:{cdp}/json/version")
            (res, errors) = asyncio.run(asyncio.wait_for(dom(), LIMIT))
        finally:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(br.pid)], capture_output=True)
        print(f"\nTORTURE DOM 1,000 inputs: {res}")
        assert [e for e in errors if not FOUR.search(e) or BAD_NET.search(e)] == [], errors
        assert res["nodes"] < 20_000 and res["chips"] <= 40 and res["more"] and "more" in res["more"], res
        lay = layout_check.check(srv.base, pages=(path,), widths=(1280,))
        bad = {k: v for k, v in lay.items() if v.get("overlaps") or v.get("sideways")}
        assert bad == {}, bad
    finally:
        srv.stop()
