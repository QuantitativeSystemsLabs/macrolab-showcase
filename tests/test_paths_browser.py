"""Decision 205, Part 4.8: Lab 5 in a headless browser, on its own portfolio store: a simulation from a stored series,
from a saved portfolio and from a Student-t distribution, with no console error; then the math guard on every page
finds nothing. Skipped without Brave or the Lab 1 files. With MACROLAB_SHOTS set to a folder, the report's screens are
saved there (the builder, the fan chart, the distributions, the probabilities)."""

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
DONE = "!document.getElementById('pa-results').hidden && document.getElementById('pa-probs').innerText.includes('of')"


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
        # 1. a stored series, chosen on the page
        await p.goto(base + "/research/paths")
        await p.until("document.querySelector('#pa-picker .pk-search')", seconds=60)
        # 210(1): the shared picker, single choice: type the ticker, choose the first result
        await p.js("""(() => { const q = document.querySelector('#pa-picker .pk-search'); q.focus(); q.value = 'spy';
            q.dispatchEvent(new Event('input')); return true; })()""")
        await p.until("document.querySelector('#pa-picker .pk-opt[data-key=\"spy\"]')", seconds=30)
        await p.js("""(() => { document.querySelector('#pa-picker .pk-opt[data-key="spy"]').dispatchEvent(
            new MouseEvent('mousedown', {bubbles: true})); document.getElementById('pa-years').value = '5'; return true; })()""")
        await p.shot("1_builder")
        await p.js("document.getElementById('pa-run').click(); true")
        await p.until(DONE, seconds=120)
        out["series"] = {"address": await p.js("location.search"),
                         "probs": await p.js("document.getElementById('pa-probs').innerText"),
                         "medians": await p.js("document.getElementById('pa-medians').innerText")}
        await p.js("document.getElementById('pa-results-title').scrollIntoView(); true")
        await asyncio.sleep(1)
        await p.shot("2_fan_chart")
        await p.js("document.getElementById('pa-hist-terminal').scrollIntoView(); true")
        await asyncio.sleep(0.5)
        await p.shot("3_distributions")
        await p.js("document.getElementById('pa-probs').scrollIntoView(); true")
        await asyncio.sleep(0.5)
        await p.shot("4_probabilities")
        # 2. a saved portfolio (saved through the Portfolio Construction Lab's route)
        await p.goto(base + "/research/paths?key=pf-browser-paths&years=3")
        await p.until(DONE, seconds=120)
        out["portfolio"] = await p.js("document.getElementById('pa-basis').textContent")
        # 3. a Student-t distribution
        await p.goto(base + "/research/paths?source=stated&tails=t&nu=5&mu=6&sigma=15&freq=monthly&years=10")
        await p.until(DONE, seconds=120)
        out["stated"] = await p.js("document.getElementById('pa-basis').textContent")
        out["errors"] = list(p.errors)
    return out


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    import math_guard
    from macrolab import factors as fx
    from macrolab import series as sr
    if math_guard.brave_path() is None:
        pytest.skip("no Brave browser for the headless check")
    if not fx.factor_path("dtb3").exists() or not all(sr.exists(k) for k in ("spy", "agg")):
        pytest.skip("the Lab 1 files are local and git-ignored")
    store = tmp_path_factory.mktemp("paths_store")
    port = _free_port()
    env = {**os.environ, "MACROLAB_ACTUALS_WATCH": "off", "MACROLAB_PORTFOLIO_DIR": str(store)}
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "macrolab.app:app", "--host", "127.0.0.1", "--port",
                            str(port), "--log-level", "warning"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
    try:
        base = f"http://127.0.0.1:{port}"
        _wait(base + "/api/health")
        body = json.dumps({"config": {"inputs": ["spy", "agg"], "rule": "equal", "rebalance": "monthly"},
                           "name": "Browser paths", "id": "browser-paths"}).encode()
        urllib.request.urlopen(urllib.request.Request(base + "/api/portfolio/save", data=body,
                                                      headers={"Content-Type": "application/json"}), timeout=120)
        yield base
    finally:
        srv.terminate()
        srv.wait(timeout=20)


def test_three_sources_simulated(server):
    import math_guard
    cdp = _free_port()
    prof = tempfile.mkdtemp(prefix="mlpa_")
    br = subprocess.Popen([str(math_guard.brave_path()), "--headless=new", "--hide-scrollbars",
                           f"--remote-debugging-port={cdp}", f"--user-data-dir={prof}", "--use-angle=swiftshader",
                           "--enable-unsafe-swiftshader", "about:blank"], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL)
    try:
        _wait(f"http://127.0.0.1:{cdp}/json/version")
        out = asyncio.run(_flow(server, cdp))
    finally:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(br.pid)], capture_output=True)
    assert "key=spy" in out["series"]["address"] and "years=5" in out["series"]["address"], out
    assert "Ends below the start" in out["series"]["probs"] and "The series' own history" in out["series"]["medians"]
    assert "Browser paths (pf-browser-paths)" in out["portfolio"]
    assert "Student-t tails with 5.0 degrees of freedom" in out["stated"]
    assert out["errors"] == [], out["errors"]


def test_the_math_guard_on_every_page(server):
    import math_guard
    res = math_guard.scan(server)
    assert {p: v["findings"] for p, v in res.items() if v["findings"]} == {}
    assert {p: v for p, v in math_guard.abbrev_findings(res).items() if v} == {}
    assert {p: v for p, v in math_guard.where_findings(res).items() if v} == {}
