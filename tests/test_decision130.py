"""Decision 130: (1) the plausibility horizon h = ⌈(d/2)²⌉ under d; (2) textbook math typesetting (R5), checked by the
page tests below and the Node tests of static/js/math.js."""

import math

import pandas as pd
import pytest

from macrolab import stress as st

from test_decision119 import api, world        # noqa: F401  (pytest fixtures)


@pytest.mark.parametrize("d2, periods, within", [
    (14.90 ** 2, 56, False),          # 222.01 / 4 = 55.5025 -> 56
    (2.98 ** 2, 3, False),            # 8.8804 / 4 = 2.2201 -> 3
    (1.6, 0, True),                   # d = 1.2649 <= 2: within a one-period 2-s.d. move
    (4.0, 0, True),                   # d = 2 exactly: within
    (4.0000001, 2, False),
    (8.0, 2, False),                  # exactly 2 periods, no float push to 3
    (36.0, 9, False),
])
def test_a1_horizon_examples(d2, periods, within):
    h = st.horizon(d2)
    assert h == {"periods": periods, "within_one": within}


def test_a1_horizon_is_robust_to_float_noise():
    assert st.horizon(222.00999999999996)["periods"] == 56
    assert st.horizon(8.000000000000002)["periods"] == 2       # noise above an exact multiple of 4 does not add a period


def test_a1_conditional_carries_the_horizon():
    cov = pd.DataFrame([[1.0, 0.5], [0.5, 4.0]], index=["equity", "oil"], columns=["equity", "oil"])
    p = st.conditional(cov, {"equity": -1.0, "oil": -2.0})["plausibility"]
    assert p["d"] == pytest.approx(math.sqrt(1.6)) and p["horizon"] == {"periods": 0, "within_one": True}
    big = st.conditional(cov, {"equity": -10.0, "oil": -20.0})["plausibility"]   # d² = 160 -> 40
    assert big["horizon"] == {"periods": 40, "within_one": False}


def test_a2_api_and_weekly(api):
    hyp = "ES:usd:long:100000"
    d = api.get(f"/api/factors/stress?window=120&mode=1&shocks=equity:-10,oil:-20&hyp={hyp}").json()["result"]
    pl = d["plausibility"]
    assert pl["frequency"] == "daily" and pl["horizon"]["periods"] == math.ceil(round(pl["d"] ** 2, 9) / 4)
    w = api.get(f"/api/factors/stress?window=120&freq=weekly&mode=2&shocks=equity:-10&hyp={hyp}").json()["result"]
    assert w["plausibility"]["frequency"] == "weekly" and "horizon" in w["plausibility"]


# ---- Part B: R5, textbook math typesetting --------------------------------------------------------------------------

import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGES = {"static/index.html": "static/js/main.js", "static/curves.html": "static/js/curves.js",
         "static/calendar.html": "static/js/calendar.js", "static/factors.html": "static/js/factors.js"}


def test_b1_every_page_loads_the_vendored_katex_and_starts_typesetting():
    for page, script in PAGES.items():
        html = (ROOT / page).read_text(encoding="utf-8")
        assert '<script defer src="/static/vendor/katex/katex.min.js"></script>' in html, page
        assert 'href="/static/vendor/katex/katex.min.css"' in html, page
        assert html.index("katex.min.js") < html.index('type="module"'), page          # KaTeX before the page module
        js = (ROOT / script).read_text(encoding="utf-8")
        assert 'from "./math.js"' in js and "startTypesetting(" in js, script
    m = (ROOT / "static/js/math.js").read_text(encoding="utf-8")
    assert 'output: "htmlAndMathml"' in m and "throwOnError: false" in m and "displayMode: false" in m


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@pytest.mark.browser                       # 131(1)(c): out of the default run; `pytest -m browser` runs it
def test_b6_no_flat_symbols_outside_katex_on_the_four_pages():
    """The R5 guard (tools/math_guard.py) on a server started for this test on 127.0.0.1; skipped without Brave."""
    sys.path.insert(0, str(ROOT / "tools"))
    import math_guard
    if math_guard.brave_path() is None:
        pytest.skip("no Brave browser for the headless scan (the GitHub runner, a machine without Brave)")
    port = _free_port()
    env = {**os.environ, "MACROLAB_ACTUALS_WATCH": "off"}
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "macrolab.app:app", "--host", "127.0.0.1", "--port", str(port),
                            "--log-level", "warning"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(80):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1)
                break
            except Exception:
                time.sleep(0.25)
        res = math_guard.scan(f"http://127.0.0.1:{port}")
    finally:
        srv.terminate()
        srv.wait(timeout=20)
    for page, r in res.items():
        assert r["findings"] == [], (page, r["findings"][:5])
        assert r["es_alone"] == [], (page, r["es_alone"][:5])     # decision 172(5): expected shortfall never ES alone
    for page, toks in math_guard.abbrev_findings(res).items():    # decision 172(5): every abbreviation spelled out
        assert toks == {}, (page, sorted(toks)[:10])
    for page, fs in math_guard.where_findings(res).items():       # decision 172(6): a Where-list under every formula
        assert fs == [], (page, fs[:5])
    assert res["/fund"]["katex"] > 0 and res["/factors"]["katex"] > 0
