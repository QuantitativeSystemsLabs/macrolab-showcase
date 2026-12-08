"""Decision 69: /api/health, the home page and /fund, the shared header, the /curves section links, the slope-table
hover, the launcher logic (with fakes; nothing is started or opened) and a static check of the shortcut script (never
run here)."""

import importlib.machinery
import importlib.util
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from macrolab.app import app
from macrolab.series import PROJECT_ROOT

client = TestClient(app)
TOOLS = PROJECT_ROOT / "tools"


def load_launcher():
    loader = importlib.machinery.SourceFileLoader("launch_macrolab", str(TOOLS / "launch_macrolab.pyw"))
    spec = importlib.util.spec_from_loader("launch_macrolab", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


L = load_launcher()


# ---------------------------------------------------------------------------
# Server and pages
# ---------------------------------------------------------------------------

def test_health():
    j = client.get("/api/health").json()
    assert j["app"] == "macrolab" and j["version"] == "0.1.0" and re.match(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", j["started_utc"])


def test_home_and_fund():
    home = client.get("/").text
    for needle in ('data-tile="curves"', 'data-tile="calendar"', 'data-tile="fund"', 'data-tile="factor"',
                   'id="home-fresh"', 'id="cv-strip"', 'id="home-last-run"', "/static/js/home.js"):
        assert needle in home
    assert '<a class="home-tile" href="/factors" data-tile="factor">' in home   # decision 116: the Factor Lab is live
    fund = client.get("/fund").text
    assert 'id="fund-name"' in fund and "/static/js/main.js" in fund    # the tear sheet, moved from /
    assert client.get("/api/returns/series").status_code == 200          # Lab 1 API unchanged


@pytest.mark.parametrize("path, key", [("/", "home"), ("/curves", "curves"), ("/calendar", "calendar"), ("/fund", "fund"),
                                       ("/factors", "factors")])
def test_shared_header_on_every_page(path, key):
    page = client.get(path).text
    assert page.count('<nav class="workbench ml-nav"') == 1 and "<!-- macrolab:header -->" not in page
    assert f'aria-current="page" data-nav="{key}"' in page
    for href, label in (("/", "Home"), ("/curves", "Rates"), ("/calendar", "Release Monitor"), ("/fund", "Manager Attribution")):
        assert f'href="{href}"' in page and f">{label}</a>" in page
    assert "Portfolio Risk" in page and 'id="ml-dot"' in page and 'id="ml-refresh"' in page and "/static/js/nav.js" in page
    assert page.count('aria-current="page"') == 1


def test_one_header_file():
    for f in ("home.html", "index.html", "curves.html", "calendar.html"):
        text = (PROJECT_ROOT / "static" / f).read_text(encoding="utf-8")
        assert "<!-- macrolab:header -->" in text and "ml-nav" not in text, f   # no copies per page


def test_curves_section_links():
    page = client.get("/curves").text
    toc = re.search(r'<nav class="cv-toc"[^>]*>(.*?)</nav>', page, re.S).group(1)
    anchors = re.findall(r'href="#([a-z]+)"', toc)
    assert anchors == ["curves", "macro", "comparison", "spreads", "policy", "real", "slopes", "liquidity", "history"]   # decision 180
    for a in anchors:
        assert f'id="{a}"' in page, a
    css = client.get("/static/css/curves.css").text
    assert ".cv-toc { position: sticky" in css and "flex-wrap: wrap" in css


def test_slope_table_hover_text():
    js = client.get("/static/js/curves_slopes.js").text
    assert "export function deltaTitle" in js and "deltaTitle(r.delta_slope_bp, j.d_bp)" in js
    # decision 85(3): the signed change through fmtSigned (no sign when it rounds to zero), then the dead band
    assert '${fmtSigned(v, 2, "bp")} (${inside ? "inside" : "beyond"} ±${d.toFixed(1)} bp)' in js


# ---------------------------------------------------------------------------
# Launcher logic (fakes)
# ---------------------------------------------------------------------------

class World:
    """Fake HTTP, process start, browser and message box; `up_after` = health checks before the server answers."""

    def __init__(self, answer=None, up_after=None, brave=None):
        self.answer, self.up_after, self.brave = answer, up_after, brave
        self.calls, self.started, self.opened, self.default, self.notes, self.t = 0, [], [], [], [], 0.0

    def get(self, url):
        self.calls += 1
        if self.started and self.up_after is not None and self.calls > self.up_after:
            return {"app": "macrolab"}
        return self.answer

    def run(self, port=8000):
        return L.run(port, True, get=self.get, start=lambda cmd, cwd, log: self.started.append((cmd, cwd, log)),
                     reg=lambda hive, key: self.brave if hive == "HKCU" else None, exists=lambda p: p == self.brave,
                     env={}, brave_open=lambda b, u: self.opened.append((b, u)), default_open=self.default.append,
                     notify=self.notes.append, sleep=lambda s: setattr(self, "t", self.t + s), clock=lambda: self.t,
                     head=lambda: None, find_pids=lambda p: [], stop=lambda pid: False)   # 79(5): no real git/kill


BRAVE = r"C:\Users\x\AppData\Local\BraveSoftware\Brave-Browser\Application\brave.exe"


def test_running_server_is_not_started_again():
    w = World(answer={"app": "macrolab", "version": "0.1.0"}, brave=BRAVE)
    assert w.run() == 0 and w.started == [] and w.opened == [(BRAVE, "http://127.0.0.1:8000/")] and w.notes == []


def test_another_program_on_the_port_is_refused():
    w = World(answer={"status": "ok"}, brave=BRAVE)
    assert w.run() == 2 and w.started == [] and w.opened == []
    assert "not as MacroLab" in w.notes[0]


def test_down_server_is_started_then_waited_for_then_opened():
    w = World(answer=None, up_after=4, brave=BRAVE)
    assert w.run(8001) == 0
    cmd, cwd, log = w.started[0]
    assert cmd[1:] == ["-m", "macrolab.cli", "serve", "--port", "8001"]
    assert cmd[0].endswith(r".venv\Scripts\pythonw.exe") and cwd == L.ROOT and log == L.SERVER_LOG
    assert w.opened == [(BRAVE, "http://127.0.0.1:8001/")]


def test_timeout_shows_the_log_file_and_does_not_retry():
    w = World(answer=None, up_after=None, brave=BRAVE)
    assert w.run() == 3 and len(w.started) == 1 and w.opened == []
    assert "did not answer within 30 seconds" in w.notes[0] and str(L.SERVER_LOG) in w.notes[0]
    assert w.t <= L.WAIT_SECONDS + 1


def test_brave_lookup_order():
    calls = []
    reg = lambda hive, key: (calls.append(hive), {"HKCU": None, "HKLM": r"D:\HKLM\brave.exe"}[hive])[1]
    assert L.find_brave(reg, lambda p: True, {}) == (r"D:\HKLM\brave.exe", "registry HKLM") and calls == ["HKCU", "HKLM"]
    env = {"LOCALAPPDATA": r"C:\L", "ProgramFiles": r"C:\P"}
    pf = str(Path(r"C:\P") / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe")
    assert L.find_brave(lambda h, k: None, lambda p: p == pf, env) == (pf, "install folder")
    assert L.find_brave(lambda h, k: None, lambda p: False, env) == (None, "not found")


def test_no_brave_opens_the_default_browser_with_a_notice():
    w = World(answer={"app": "macrolab"}, brave=None)
    assert w.run() == 0 and w.opened == [] and w.default == ["http://127.0.0.1:8000/"]
    assert w.notes == ["Brave was not found, so MacroLab opened in the default browser."]


# ---------------------------------------------------------------------------
# The shortcut script (static check; never run here)
# ---------------------------------------------------------------------------

def test_install_script_targets():
    ps = (TOOLS / "install_shortcuts.ps1").read_text(encoding="utf-8")
    assert '$Pythonw  = Join-Path $Repo ".venv\\Scripts\\pythonw.exe"' in ps
    assert '$Launcher = Join-Path $Repo "tools\\launch_macrolab.pyw"' in ps
    assert "$Link.TargetPath       = $Pythonw" in ps and '$Link.Arguments        = "`"$Launcher`""' in ps
    assert "$Link.WorkingDirectory = $Kind.Start" in ps and '$Icon     = Join-Path $Repo "static\\favicon.ico"' in ps
    assert 'GetFolderPath("Desktop")' in ps and 'GetFolderPath("Programs")' in ps
    assert "Remove-Item $Path -Force" in ps                               # idempotent: re-running replaces
    assert (PROJECT_ROOT / "static" / "favicon.ico").read_bytes()[:4] == b"\x00\x00\x01\x00"
