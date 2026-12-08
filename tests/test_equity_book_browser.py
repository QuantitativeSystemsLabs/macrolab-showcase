"""Decision 198, Part 7.9: a holdings book of stocks and futures, saved in its own import store, opened in Portfolio Risk
by `book=` in a headless browser and taken through the four model families (Macro, Fama–French, ETF style, Market +
sector), the episodes drawer opened, with no console error; the math guard on the same page finds nothing. Skipped
without Brave, the futures store or the Lab 1 factor files. With MACROLAB_SHOTS set to a folder, the report's screens
are saved there (the model bar, the Book section, the model-based fallback, the episodes drawer)."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import pytest

from test_import_browser import Page, _free_port, _wait

pytestmark = pytest.mark.browser

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))


def _stock_csv(dates, rets, sector=None, base=100.0):
    price = base * np.cumprod(np.concatenate([[1.0], 1 + np.asarray(rets[1:])]))
    head = "date,close,volume" + (",sector" if sector else "")
    lines = [f"{d:%Y-%m-%d},{p:.6f},{1_000_000 + 1000 * i}" + (f",{sector}" if sector else "")
             for i, (d, p) in enumerate(zip(dates, price))]
    return (head + "\n" + "\n".join(lines) + "\n").encode("utf-8")


def _store(folder: Path) -> None:
    """Two long-history stocks (one with a sector), one short-history stock, and two books, in `folder`."""
    from macrolab import factors as fx
    from macrolab import imports as im
    os.environ["MACROLAB_IMPORT_DIR"] = str(folder)
    try:
        spy = fx.load_factor("spy")["return"].dropna()[-700:]
        rng = np.random.default_rng(198)
        r1 = 1.1 * spy.to_numpy() + rng.normal(0, 0.01, len(spy))
        r2 = 0.7 * spy.to_numpy() + rng.normal(0, 0.008, len(spy))
        im.confirm(_stock_csv(spy.index, r1, "Technology"), "tech.csv", {"type": "stock", "name": "Example tech", "id": "tech"})
        im.confirm(_stock_csv(spy.index, r2), "plain.csv", {"type": "stock", "name": "Example plain", "id": "plain"})
        im.confirm(_stock_csv(spy.index[-80:], r1[-80:], "Technology"), "young.csv",
                   {"type": "stock", "name": "Example young", "id": "young"})
        im.save_book(b"identifier,quantity,unit,side\ntech,300,shares,long\nplain,20000,usd,short\nES,1,contracts,long\n"
                     b"ZN,100000,usd,short\n", "equity.csv", "Equity book", "equity-book")
        im.save_book(b"identifier,quantity,unit,side\ntech,300,shares,long\nyoung,100,shares,long\nES,1,contracts,long\n",
                     "young.csv", "Young book", "young-book")
    finally:
        os.environ.pop("MACROLAB_IMPORT_DIR", None)


MODELS = ("macro", "carhart", "etf", "sector")


async def _flow(base: str, cdp: int) -> dict:
    import json
    import urllib.request
    import websockets
    urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{cdp}/json/new?about:blank", method="PUT"))
    tgt = [t for t in json.load(urllib.request.urlopen(f"http://127.0.0.1:{cdp}/json/list")) if t["type"] == "page"][0]
    out = {"models": {}}
    async with websockets.connect(tgt["webSocketDebuggerUrl"], max_size=200_000_000) as ws:
        p = Page(ws)
        await p.call("Emulation.setDeviceMetricsOverride", width=1400, height=1000, deviceScaleFactor=1, mobile=False)
        for d in ("Page", "Runtime", "Log", "DOM"):
            await p.call(f"{d}.enable")
        await p.goto(base + "/factors?book=equity-book#book")
        await p.until("document.querySelectorAll('#fx-book-table tbody tr').length === 4", seconds=90)
        await p.until("document.querySelector('#fx-measure-exposure')", seconds=60)
        out["default_model"] = await p.js("document.querySelector('#fx-model option').textContent")
        out["book_param"] = await p.js("(new URLSearchParams(location.search)).get('book')")
        await p.js("window.scrollTo(0, 0); true")
        await p.shot("1_model_bar")
        await p.js("document.getElementById('book').scrollIntoView(); true")
        await asyncio.sleep(1)
        await p.shot("2_book_section")
        for m in MODELS:
            await p.js(f"""(() => {{ const s = document.getElementById('fx-model'); s.value = '{m}';
                           s.dispatchEvent(new Event('change')); return true; }})()""")
            await p.until(f"new URLSearchParams(location.search).get('rm') === '{m}'", seconds=60)
            await asyncio.sleep(4)
            await p.until("!/computing|loading/.test(document.getElementById('fx-st-book-exposure').textContent)", seconds=90)
            out["models"][m] = {
                "factors": await p.js("[...document.querySelectorAll('#fx-fs-boxes input')].map((x) => x.value)"),
                "rows": await p.js("document.querySelectorAll('#fx-book-table tbody tr').length"),
                "bx": await p.js("document.getElementById('fx-st-book-exposure').textContent"),
                "stress": await p.js("document.getElementById('fx-st-stress').textContent")}
        await p.js("""(() => { const d = document.querySelector('#episodes > details'); d.open = true;
                       d.scrollIntoView(); return true; })()""")
        await p.until("document.querySelectorAll('#fx-episodes-table tbody tr').length === 5", seconds=180)
        out["episodes"] = await p.js("[...document.querySelectorAll('#fx-episodes-table tbody tr')].map((r) => r.textContent)")
        await asyncio.sleep(1)
        await p.shot("4_episodes_drawer")
        out["errors"] = list(p.errors)

        # the model-based fallback: a holding whose history starts inside the window (screens only)
        p.errors.clear()
        await p.goto(base + "/factors?book=young-book&rm=macro#risk")
        await p.until("document.getElementById('fx-model-based')", seconds=90)
        out["fallback"] = await p.js("document.getElementById('fx-model-based').textContent")
        await p.js("""(() => { document.querySelector('#risk > details').open = true;
                       document.getElementById('risk').scrollIntoView(); return true; })()""")
        await asyncio.sleep(1)
        await p.shot("3_model_based_fallback")
    return out


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    import math_guard
    from macrolab import factors as fx
    from macrolab import risk
    if math_guard.brave_path() is None:
        pytest.skip("no Brave browser for the headless check")
    if not (risk.FUTURES_DIR / "ES.json").exists() or not fx.factor_path("spy").exists():
        pytest.skip("the futures store and the Lab 1 factor files are local and git-ignored")
    store = tmp_path_factory.mktemp("equity_book_store")
    _store(store)
    port = _free_port()
    env = {**os.environ, "MACROLAB_ACTUALS_WATCH": "off", "MACROLAB_IMPORT_DIR": str(store)}
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "macrolab.app:app", "--host", "127.0.0.1", "--port",
                            str(port), "--log-level", "warning"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
    try:
        _wait(f"http://127.0.0.1:{port}/api/health")
        yield f"http://127.0.0.1:{port}"
    finally:
        srv.terminate()
        srv.wait(timeout=20)


def test_an_equity_book_through_the_four_models(server):
    import math_guard
    cdp = _free_port()
    prof = tempfile.mkdtemp(prefix="mlbook_")
    br = subprocess.Popen([str(math_guard.brave_path()), "--headless=new", "--hide-scrollbars",
                           f"--remote-debugging-port={cdp}", f"--user-data-dir={prof}", "--use-angle=swiftshader",
                           "--enable-unsafe-swiftshader", "about:blank"], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL)
    try:
        _wait(f"http://127.0.0.1:{cdp}/json/version")
        out = asyncio.run(_flow(server, cdp))
    finally:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(br.pid)], capture_output=True)
    assert out["book_param"] == "equity-book" and out["default_model"].startswith("Default: Carhart 4"), out
    assert out["models"]["macro"]["factors"][0] == "equity"
    assert out["models"]["carhart"]["factors"] == ["mkt_rf", "smb", "hml", "mom"]
    assert out["models"]["etf"]["factors"][0] == "mkt" and "ind_xlk" in out["models"]["sector"]["factors"]
    for m in MODELS:
        assert out["models"][m]["rows"] == 4 and "not available" not in out["models"][m]["bx"], (m, out["models"][m])
    assert len(out["episodes"]) == 5
    assert out["fallback"].startswith("model-based, from the Macro (futures) risk model")
    assert out["errors"] == [], out["errors"]


def test_the_math_guard_on_the_equity_book_page(server):
    import math_guard
    res = math_guard.scan(server, pages=("/factors?book=equity-book&rm=carhart",))
    page = res["/factors?book=equity-book&rm=carhart"]
    assert page["findings"] == []
    assert math_guard.abbrev_findings(res)["/factors?book=equity-book&rm=carhart"] == {}
    assert math_guard.where_findings(res)["/factors?book=equity-book&rm=carhart"] == []
