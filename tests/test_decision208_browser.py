"""Decision 208, Part 3.4: in a headless browser, on its own portfolio store: a time-series momentum portfolio with a
short (SPY, AGG and DBMF; AGG is held short on many dates), its weights chart (a zero line, the short bands below it,
the long bands above) and the hover card (each input's signed weight, then gross and net); no console error; then the
math guard on every page finds nothing. Skipped without Brave or the Lab 1 files. With MACROLAB_SHOTS set to a folder,
the chart with its hover card is saved there."""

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

READ = """(() => { const svg = document.getElementById('pf-weights');
  const ys = (p) => p.getAttribute('points').split(' ').map((s) => +s.split(',')[1]);
  const z = svg.querySelector('line.pf-zero');
  const b = svg.getBoundingClientRect();
  svg.dispatchEvent(new MouseEvent('mousemove', {clientX: b.left + b.width * 0.5, clientY: b.top + 30, bubbles: true}));
  const card = document.getElementById('pf-weights-card');
  return JSON.stringify({zero: z ? +z.getAttribute('y1') : null,
    bands: [...svg.querySelectorAll('polygon')].map((p) => ({cls: p.getAttribute('class'), min: Math.min(...ys(p)), max: Math.max(...ys(p))})),
    hidden: card.hidden, rows: [...card.querySelectorAll('tr')].map((r) => [...r.children].map((c) => c.textContent))}); })()"""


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
        await p.goto(base + "/research/portfolio")
        await p.until("document.querySelector('#pf-picker .pk-paste')", seconds=60)
        await p.js("(() => { const a = document.querySelector('#pf-picker .pk-paste'); a.value = 'spy agg dbmf'; "
                   "document.querySelector('#pf-picker .pk-paste-add').click(); return true; })()")
        await p.js("""(() => {
            const r = document.getElementById('pf-rule'); r.value = 'tsmom'; r.dispatchEvent(new Event('change'));
            const v = document.getElementById('pf-tv'); v.value = '20'; v.dispatchEvent(new Event('change'));
            return true; })()""")
        out["monthly_line"] = await p.js("document.getElementById('pf-tsmom-monthly').textContent")
        await p.js("document.getElementById('pf-evaluate').click(); true")
        await p.until("!document.getElementById('pf-results').hidden && document.querySelectorAll('#pf-weights polygon').length > 0",
                      seconds=120)
        await p.js("document.getElementById('pf-weights').scrollIntoView({block: 'center'}); true")
        await asyncio.sleep(0.5)
        out["chart"] = json.loads(await p.js(READ))
        await asyncio.sleep(0.3)
        await p.shot("1_weights_with_shorts")
        out["errors"] = list(p.errors)
    return out


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    import math_guard
    from macrolab import factors as fx
    from macrolab import series as sr
    if math_guard.brave_path() is None:
        pytest.skip("no Brave browser for the headless check")
    if not fx.factor_path("dtb3").exists() or not all(sr.exists(k) for k in ("spy", "agg", "dbmf")):
        pytest.skip("the Lab 1 files are local and git-ignored")
    store = tmp_path_factory.mktemp("rc_store")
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


def test_the_weights_chart_with_a_short(server):
    import math_guard
    cdp = _free_port()
    prof = tempfile.mkdtemp(prefix="mlrc_")
    br = subprocess.Popen([str(math_guard.brave_path()), "--headless=new", "--hide-scrollbars",
                           f"--remote-debugging-port={cdp}", f"--user-data-dir={prof}", "--use-angle=swiftshader",
                           "--enable-unsafe-swiftshader", "about:blank"], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL)
    try:
        _wait(f"http://127.0.0.1:{cdp}/json/version")
        out = asyncio.run(_flow(server, cdp))
    finally:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(br.pid)], capture_output=True)
    ch = out["chart"]
    assert out["monthly_line"].startswith("Monthly defaults: centre of mass 3 months")
    assert ch["zero"] is not None, ch
    longs = [b for b in ch["bands"] if "pf-long" in b["cls"]]
    shorts = [b for b in ch["bands"] if "pf-short" in b["cls"]]
    assert len(longs) == 3 and shorts, ch
    assert all(b["max"] <= ch["zero"] + 0.051 for b in longs)
    assert all(b["min"] >= ch["zero"] - 0.051 for b in shorts)
    assert not ch["hidden"]
    labels = [r[0] for r in ch["rows"]]
    assert labels[-2:] == ["Gross (sum of |w|)", "Net (sum of w)"] and len(labels) == 5, ch["rows"]
    assert all(r[1][0] in "+−0" for r in ch["rows"][:3] + ch["rows"][4:]), ch["rows"]
    assert out["errors"] == [], out["errors"]


def test_the_math_guard_on_every_page(server):
    import math_guard
    res = math_guard.scan(server)
    assert {p: v["findings"] for p, v in res.items() if v["findings"]} == {}
    assert {p: v for p, v in math_guard.abbrev_findings(res).items() if v} == {}
    assert {p: v for p, v in math_guard.where_findings(res).items() if v} == {}
