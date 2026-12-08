"""Decision 197, Part 4.5: the import page in a headless browser. The three templates are dropped on /import (through the
file inputs), confirmed, and opened: the manager series in Manager Attribution and the book in Portfolio Risk, with no
console error. A server is started for the test with its own import store (MACROLAB_IMPORT_DIR); skipped without Brave.
With MACROLAB_SHOTS set to a folder, each step's screenshot is saved there (the report's screens)."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _wait(url: str, tries: int = 120) -> None:
    for _ in range(tries):
        try:
            urllib.request.urlopen(url, timeout=1)
            return
        except Exception:
            time.sleep(0.25)
    raise AssertionError(f"no answer from {url}")


class Page:
    def __init__(self, ws):
        self.ws, self.n, self.errors = ws, 0, []

    async def call(self, method, **params):
        self.n += 1
        await self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            m = json.loads(await self.ws.recv())
            if m.get("method") == "Runtime.exceptionThrown":
                self.errors.append(m["params"]["exceptionDetails"].get("text", "exception"))
            elif m.get("method") == "Runtime.consoleAPICalled" and m["params"].get("type") == "error":
                self.errors.append(" ".join(str(a.get("value", a.get("description", ""))) for a in m["params"]["args"]))
            elif m.get("method") == "Log.entryAdded" and m["params"]["entry"].get("level") == "error":
                e = m["params"]["entry"]
                self.errors.append(e.get("text", "log error") + (f" ({e['url']})" if e.get("url") else ""))
            if m.get("id") == self.n:
                return m.get("result", m)

    async def js(self, expr):
        r = await self.call("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
        return r.get("result", {}).get("value")

    async def until(self, expr, seconds=30):
        for _ in range(int(seconds * 4)):
            if await self.js(f"!!({expr})"):
                return True
            await asyncio.sleep(0.25)
        state = await self.js("JSON.stringify({url: location.href, sel: (document.querySelector('#fund-select') || {}).value, "
                              "errors: [...document.querySelectorAll('.error:not([hidden])')].map((e) => e.textContent)})")
        raise AssertionError(f"timed out waiting for {expr}: {state}; console {self.errors}")

    async def goto(self, url):
        await self.call("Page.navigate", url=url)
        await self.until("document.readyState === 'complete'")

    async def set_file(self, selector, path):
        doc = await self.call("DOM.getDocument", depth=1)
        node = await self.call("DOM.querySelector", nodeId=doc["root"]["nodeId"], selector=selector)
        await self.call("DOM.setFileInputFiles", nodeId=node["nodeId"], files=[str(path)])

    async def shot(self, name):
        folder = os.environ.get("MACROLAB_SHOTS")
        if not folder:
            return
        r = await self.call("Page.captureScreenshot", format="png", captureBeyondViewport=False)
        Path(folder).mkdir(parents=True, exist_ok=True)
        (Path(folder) / f"{name}.png").write_bytes(base64.b64decode(r["data"]))


async def _flow(base: str, cdp: int, files: dict) -> dict:
    import websockets
    urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{cdp}/json/new?about:blank", method="PUT"))
    tgt = [t for t in json.load(urllib.request.urlopen(f"http://127.0.0.1:{cdp}/json/list")) if t["type"] == "page"][0]
    out = {}
    async with websockets.connect(tgt["webSocketDebuggerUrl"], max_size=200_000_000) as ws:
        p = Page(ws)
        await p.call("Emulation.setDeviceMetricsOverride", width=1400, height=1000, deviceScaleFactor=1, mobile=False)
        for d in ("Page", "Runtime", "Log", "DOM"):
            await p.call(f"{d}.enable")
        await p.goto(base + "/import")
        await p.until("document.querySelectorAll('.im-card').length === 3")
        await p.shot("1_import_page")

        # the manager's monthly returns
        await p.set_file("#im-series-file", files["manager"])
        await p.until("!document.getElementById('im-series-preview').hidden && document.querySelector('#im-chart svg')")
        await p.js("""(() => { const s = document.querySelector('select[data-key=type]'); s.value = 'manager';
                       s.dispatchEvent(new Event('change')); return true; })()""")
        await p.until("document.querySelector('select[data-key=type]').value === 'manager'")
        await asyncio.sleep(1.5)
        await p.js("""(() => { const n = document.querySelector('input[data-key=name]'); n.value = 'Example manager';
                       n.dispatchEvent(new Event('change')); return true; })()""")
        await asyncio.sleep(1.5)
        await p.until("document.querySelector('input[data-key=name]').value === 'Example manager' && "
                      "document.querySelector('input[data-key=id]').value === 'example-manager'")
        await p.js("document.getElementById('im-series-preview').scrollIntoView(); true")
        await p.shot("2_series_preview")
        await p.js("document.getElementById('im-confirm').click(); true")
        await p.until("!document.getElementById('im-series-done').hidden")
        out["manager_done"] = await p.js("document.getElementById('im-series-done').textContent")
        out["manager_link"] = await p.js("(document.querySelector('#im-series-done a') || {}).href || null")
        await p.shot("3_series_saved")

        # a price series (the price template)
        await p.set_file("#im-series-file", files["price"])
        await p.until("!document.getElementById('im-series-preview').hidden")
        await p.js("document.getElementById('im-confirm').click(); true")
        await p.until("!document.getElementById('im-series-done').hidden")

        # the holdings file
        await p.set_file("#im-book-file", files["holdings"])
        await p.until("!document.getElementById('im-book-preview').hidden")
        await p.js("document.getElementById('im-book-preview').scrollIntoView(); true")
        await p.shot("4_holdings_preview")
        out["book_rows"] = await p.js("document.querySelectorAll('#im-book-rows tbody tr').length")
        out["book_unmatched"] = await p.js("document.querySelectorAll('#im-book-rows .im-miss').length")
        await p.js("document.getElementById('im-book-confirm').click(); true")
        await p.until("!document.getElementById('im-book-done').hidden")
        out["book_link"] = await p.js("(document.querySelector('#im-book-done a') || {}).href || null")
        await p.js("document.getElementById('im-list').scrollIntoView(); true")
        await p.until("document.querySelectorAll('#im-list-series tbody tr').length === 2")
        await p.shot("5_imported_list")
        out["errors_import"] = list(p.errors)

        # the manager series in Manager Attribution
        p.errors.clear()
        await p.goto(out["manager_link"])
        await p.until("document.querySelector('#fund-select') && document.querySelector('#fund-select').value === "
                      "'im-example-manager' && document.querySelectorAll('#metrics > *').length > 0", seconds=60)
        await asyncio.sleep(2)
        out["fund_selected"] = await p.js("document.querySelector('#fund-select').value")
        out["fund_group"] = await p.js("(document.querySelector('#fund-select option:checked').parentElement || {}).label || null")
        await p.shot("6_manager_attribution")
        out["errors_fund"] = list(p.errors)

        # the book in Portfolio Risk
        p.errors.clear()
        await p.goto(out["book_link"])
        await p.until("document.readyState === 'complete'")
        await asyncio.sleep(6)
        out["factors_book"] = await p.js("(new URLSearchParams(location.search)).get('book')")
        out["factors_rows"] = await p.js("document.querySelectorAll('#fx-book-table tbody tr').length")
        await p.shot("7_portfolio_risk")
        out["errors_factors"] = list(p.errors)
    return out


def test_templates_dropped_confirmed_and_opened(tmp_path):
    import math_guard
    if math_guard.brave_path() is None:
        pytest.skip("no Brave browser for the headless check (the GitHub runner, a machine without Brave)")
    from macrolab import imports
    files = {}
    for key, name in (("price-series", "price"), ("manager-returns", "manager"), ("holdings", "holdings")):
        f = tmp_path / imports.TEMPLATES[key]["file"]
        f.write_text(imports.TEMPLATES[key]["text"], encoding="utf-8")
        files[name] = f
    port, cdp = _free_port(), _free_port()
    env = {**os.environ, "MACROLAB_ACTUALS_WATCH": "off", "MACROLAB_IMPORT_DIR": str(tmp_path / "store")}
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "macrolab.app:app", "--host", "127.0.0.1", "--port",
                            str(port), "--log-level", "warning"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
    prof = tempfile.mkdtemp(prefix="mlimport_")
    br = subprocess.Popen([str(math_guard.brave_path()), "--headless=new", "--hide-scrollbars",
                           f"--remote-debugging-port={cdp}", f"--user-data-dir={prof}", "--use-angle=swiftshader",
                           "--enable-unsafe-swiftshader", "about:blank"], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL)
    try:
        _wait(f"http://127.0.0.1:{port}/api/health")
        _wait(f"http://127.0.0.1:{cdp}/json/version")
        out = asyncio.run(_flow(f"http://127.0.0.1:{port}", cdp, files))
    finally:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(br.pid)], capture_output=True)
        srv.terminate()
        srv.wait(timeout=20)
    assert "Saved" in out["manager_done"] and out["manager_link"].endswith("/fund#fund=im-example-manager&view=monthly")
    assert out["fund_selected"] == "im-example-manager" and out["fund_group"] == "Imported"
    assert out["book_rows"] == 3 and out["book_unmatched"] == 1          # example-stock has no series
    # decision 198(2)(4): the book opens by identifier, its rows matched again (example-stock still unmatched)
    assert out["factors_book"] == "macrolab-template-holdings" and out["factors_rows"] == 2, out
    assert out["errors_import"] == [] and out["errors_fund"] == [] and out["errors_factors"] == [], out
    assert sorted(p.name for p in (tmp_path / "store" / "series").glob("*.json")) == [
        "im-example-manager.json", "im-macrolab-template-price-series.json"]
