"""Decision 203, Part 6: the Portfolio Construction Lab in a headless browser, on its own portfolio store: three inputs,
two configurations (two trials, so the deflated Sharpe ratio), the holdout revealed with its second press, the
portfolio saved and opened in Manager Attribution, with no console error; then the math guard on every page finds
nothing. Skipped without Brave or the Lab 1 files. With MACROLAB_SHOTS set to a folder, the report's screens are saved
there (the builder, the results, the holdout before and after a reveal, the trials, the saved portfolio in Manager
Attribution)."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from test_import_browser import Page, _free_port, _wait

pytestmark = pytest.mark.browser

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
INPUTS = ("spy", "agg", "dbmf")


async def _flow(base: str, cdp: int) -> dict:
    import json
    import urllib.request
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
        keys = json.dumps(list(INPUTS))
        await p.js("(() => { const a = document.querySelector('#pf-picker .pk-paste'); a.value = " + json.dumps(" ".join(INPUTS))
                   + "; document.querySelector('#pf-picker .pk-paste-add').click(); return true; })()")
        await p.js(f"""(() => {{ const set = (id, v) => {{ const e = document.getElementById(id); e.value = v; e.dispatchEvent(new Event('change')); }};
            set('pf-study', 'Browser check'); set('pf-hf', '2025-01-01'); set('pf-ht', '2026-10-30'); return true; }})()""")
        await p.shot("1_builder")
        await p.js("document.getElementById('pf-evaluate').click(); true")
        await p.until("!document.getElementById('pf-results').hidden && document.getElementById('pf-summary').innerText.length > 20",
                      seconds=90)
        out["first"] = await p.js("document.getElementById('pf-dsr-sentence').textContent")
        await p.js("(() => { const e = document.getElementById('pf-rule'); e.value = 'invvol'; e.dispatchEvent(new Event('change')); "
                   "document.getElementById('pf-evaluate').click(); return true; })()")
        await p.until("/2 trials/.test(document.getElementById('pf-study-line').textContent)", seconds=90)
        out["second"] = await p.js("document.getElementById('pf-dsr-sentence').textContent")
        out["summary"] = await p.js("document.getElementById('pf-summary').innerText")
        await p.js("document.getElementById('pf-results').scrollIntoView(); true")
        await asyncio.sleep(1)
        await p.shot("2_results")
        await p.js("(() => { const d = document.getElementById('pf-holdout-panel'); d.open = true; d.scrollIntoView(); return true; })()")
        await asyncio.sleep(0.5)
        out["before"] = await p.js("document.getElementById('pf-holdout-summary').innerText")
        await p.shot("3_holdout_before")
        await p.js("document.getElementById('pf-reveal').click(); true")
        out["armed"] = await p.js("document.getElementById('pf-reveal').textContent")
        await p.js("document.getElementById('pf-reveal').click(); true")
        await p.until("/revealed 1 time/.test(document.getElementById('pf-reveal-msg').textContent)", seconds=90)
        out["after"] = await p.js("document.getElementById('pf-holdout-summary').innerText")
        await asyncio.sleep(0.5)
        await p.shot("4_holdout_after")
        await p.js("document.getElementById('pf-trials').scrollIntoView(); true")
        await p.until("document.querySelectorAll('#pf-trials-table tbody tr').length === 2", seconds=30)
        out["trials"] = await p.js("document.getElementById('pf-trials-line').textContent")
        await asyncio.sleep(0.5)
        await p.shot("5_trials")
        await p.js("""(() => { document.getElementById('pf-name').value = 'Browser mix';
            document.getElementById('pf-id').value = 'browser-mix'; document.getElementById('pf-save-btn').click(); return true; })()""")
        await p.until("document.querySelectorAll('#pf-saved tbody tr').length === 1", seconds=60)
        out["errors_lab"] = list(p.errors)
        p.errors.clear()
        await p.goto(base + "/fund#fund=pf-browser-mix&view=daily")
        await p.until("document.querySelector('.fund-name') && /Browser mix/i.test(document.querySelector('.fund-name').textContent)",
                      seconds=90)
        await asyncio.sleep(2)
        out["fund_option"] = await p.js("[...document.querySelectorAll('optgroup')].map((g) => g.label)")
        await p.shot("6_saved_in_manager_attribution")
        out["errors_fund"] = list(p.errors)
    return out


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    import math_guard
    from macrolab import factors as fx
    from macrolab import series as sr
    if math_guard.brave_path() is None:
        pytest.skip("no Brave browser for the headless check")
    if not fx.factor_path("dtb3").exists() or not all(sr.exists(k) for k in INPUTS):
        pytest.skip("the Lab 1 files are local and git-ignored")
    store = tmp_path_factory.mktemp("portfolio_store")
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


def test_two_configurations_a_reveal_and_a_saved_portfolio(server):
    import math_guard
    cdp = _free_port()
    prof = tempfile.mkdtemp(prefix="mlpf_")
    br = subprocess.Popen([str(math_guard.brave_path()), "--headless=new", "--hide-scrollbars",
                           f"--remote-debugging-port={cdp}", f"--user-data-dir={prof}", "--use-angle=swiftshader",
                           "--enable-unsafe-swiftshader", "about:blank"], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL)
    try:
        _wait(f"http://127.0.0.1:{cdp}/json/version")
        out = asyncio.run(_flow(server, cdp))
    finally:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(br.pid)], capture_output=True)
    from macrolab import portfolio as pf
    assert out["first"] == pf.PSR_SENTENCE and out["second"] == pf.DSR_SENTENCE.format(n=2), out
    assert "Deflated Sharpe ratio" in out["summary"]
    assert out["before"].strip() == "" and "Sharpe ratio" in out["after"] and out["armed"].startswith("Press again")
    assert "2 trials" in out["trials"] and "revealed 1 time" in out["trials"]
    assert "Portfolios" in out["fund_option"]
    assert out["errors_lab"] == [] and out["errors_fund"] == [], (out["errors_lab"], out["errors_fund"])


def test_the_math_guard_on_every_page(server):
    import math_guard
    res = math_guard.scan(server)
    assert {p: v["findings"] for p, v in res.items() if v["findings"]} == {}
    assert {p: v for p, v in math_guard.abbrev_findings(res).items() if v} == {}
    assert {p: v for p, v in math_guard.where_findings(res).items() if v} == {}
