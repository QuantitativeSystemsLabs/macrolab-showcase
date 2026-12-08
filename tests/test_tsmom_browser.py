"""Decision 207, Part 3.4: in a headless browser, on its own portfolio store: change two of the TSMOM factor's
construction settings and reset; build a time-series momentum portfolio, evaluate it, then "Save and simulate"
(decision 206(2)), with no console error; then the math guard on every page finds nothing. Skipped without Brave, the
futures store, tsmom.json or the Lab 1 files. With MACROLAB_SHOTS set to a folder, the report's screens are saved there
(the construction control, a changed construction, the rule's builder and its results)."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

import pytest

from test_import_browser import Page, _free_port, _wait

pytestmark = pytest.mark.browser

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))


async def _flow(base: str, cdp: int) -> dict:
    import websockets
    urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{cdp}/json/new?about:blank", method="PUT"))
    tgt = [t for t in json.load(urllib.request.urlopen(f"http://127.0.0.1:{cdp}/json/list")) if t["type"] == "page"][0]
    out = {}
    async with websockets.connect(tgt["webSocketDebuggerUrl"], max_size=200_000_000) as ws:
        p = Page(ws)
        await p.call("Emulation.setDeviceMetricsOverride", width=1400, height=1000, deviceScaleFactor=1, mobile=False)
        for d in ("Page", "Runtime", "Log", "DOM"):
            await p.call(f"{d}.enable")
        # 1. the construction control: two settings changed, then reset
        await p.goto(base + "/factors#trend")
        await p.until("document.querySelectorAll('#fx-tc-families input').length === 12", seconds=120)
        await p.js("""(() => { const d = document.getElementById('fx-trend-construction'); d.open = true;
            d.scrollIntoView(); return true; })()""")
        await asyncio.sleep(1)
        out["before"] = await p.js("document.getElementById('fx-tc-summary').textContent")
        await p.shot("1_construction")
        await p.js("""(() => { document.getElementById('fx-tc-k').value = '63'; document.getElementById('fx-tc-vol').value = '10';
            document.getElementById('fx-tc-apply').click(); return true; })()""")
        await p.until("/changed \\(2\\)/.test(document.getElementById('fx-tc-summary').textContent)", seconds=60)
        out["changed"] = await p.js("document.getElementById('fx-tc-changed').textContent")
        await asyncio.sleep(1)
        await p.shot("2_changed_construction")
        await p.js("document.getElementById('fx-tc-reset').click(); true")
        await p.until("/published \\(the defaults\\)/.test(document.getElementById('fx-tc-summary').textContent)", seconds=60)
        out["reset_k"] = await p.js("document.getElementById('fx-tc-k').value")
        out["errors_factors"] = list(p.errors)
        p.errors.clear()
        # 2. a time-series momentum portfolio: build, evaluate, save and simulate
        await p.goto(base + "/research/portfolio")
        await p.until("document.querySelector('#pf-picker .pk-paste')", seconds=60)
        await p.js("(() => { const a = document.querySelector('#pf-picker .pk-paste'); a.value = 'spy agg dbmf'; "
                   "document.querySelector('#pf-picker .pk-paste-add').click(); return true; })()")
        await p.js("""(() => {
            const r = document.getElementById('pf-rule'); r.value = 'tsmom'; r.dispatchEvent(new Event('change'));
            const v = document.getElementById('pf-tv'); v.value = '20'; v.dispatchEvent(new Event('change'));
            return true; })()""")
        await asyncio.sleep(0.5)
        await p.shot("3_rule_builder")
        await p.js("document.getElementById('pf-evaluate').click(); true")
        await p.until("!document.getElementById('pf-results').hidden && document.getElementById('pf-contrib').innerText.includes('Largest')",
                      seconds=120)
        out["contrib"] = await p.js("document.getElementById('pf-contrib').innerText")
        await p.js("document.getElementById('pf-results').scrollIntoView(); true")
        await asyncio.sleep(1)
        await p.shot("4_rule_results")
        await p.js("""(() => { document.getElementById('pf-name').value = 'Trend mix';
            document.getElementById('pf-id').value = 'trend-mix'; document.getElementById('pf-save-sim').click(); return true; })()""")
        await p.until("location.pathname === '/research/paths' && !document.getElementById('pa-results').hidden", seconds=120)
        out["paths"] = {"address": await p.js("location.search"),
                        "basis": await p.js("document.getElementById('pa-basis').textContent")}
        out["errors_portfolio"] = list(p.errors)
    return out


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    import math_guard
    from macrolab import cta_trend as ct
    from macrolab import factors as fx
    from macrolab import series as sr
    if math_guard.brave_path() is None:
        pytest.skip("no Brave browser for the headless check")
    if ct.read() is None or not fx.factor_path("dtb3").exists() or not all(sr.exists(k) for k in ("spy", "agg", "dbmf")):
        pytest.skip("the futures store, tsmom.json and the Lab 1 files are local and git-ignored")
    store = tmp_path_factory.mktemp("tsmom_store")
    port = _free_port()
    env = {**os.environ, "MACROLAB_ACTUALS_WATCH": "off", "MACROLAB_PORTFOLIO_DIR": str(store)}
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "macrolab.app:app", "--host", "127.0.0.1", "--port",
                            str(port), "--log-level", "warning"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
    try:
        _wait(f"http://127.0.0.1:{port}/api/health")
        yield f"http://127.0.0.1:{port}"
    finally:
        srv.terminate()
        srv.wait(timeout=20)


def test_the_construction_and_the_rule(server):
    import math_guard
    cdp = _free_port()
    prof = tempfile.mkdtemp(prefix="mlts_")
    br = subprocess.Popen([str(math_guard.brave_path()), "--headless=new", "--hide-scrollbars",
                           f"--remote-debugging-port={cdp}", f"--user-data-dir={prof}", "--use-angle=swiftshader",
                           "--enable-unsafe-swiftshader", "about:blank"], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL)
    try:
        _wait(f"http://127.0.0.1:{cdp}/json/version")
        out = asyncio.run(_flow(server, cdp))
    finally:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(br.pid)], capture_output=True)
    assert out["before"] == "Construction: published (the defaults)", out
    assert "signal lookback 63 rows" in out["changed"] and "volatility target 10%" in out["changed"]
    assert out["reset_k"] == "252"
    assert "Largest" in out["contrib"]
    assert out["paths"]["address"] == "?key=pf-trend-mix" and "Trend mix (pf-trend-mix)" in out["paths"]["basis"]
    assert out["errors_factors"] == [] and out["errors_portfolio"] == [], (out["errors_factors"], out["errors_portfolio"])


def test_the_math_guard_on_every_page(server):
    import math_guard
    res = math_guard.scan(server)
    assert {p: v["findings"] for p, v in res.items() if v["findings"]} == {}
    assert {p: v for p, v in math_guard.abbrev_findings(res).items() if v} == {}
    assert {p: v for p, v in math_guard.where_findings(res).items() if v} == {}
