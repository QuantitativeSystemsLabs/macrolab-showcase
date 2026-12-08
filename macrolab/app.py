"""Local web app (Milestone 3a): serves the tear sheet page from static/ and its data as JSON.

    python -m macrolab.cli serve      # then open http://127.0.0.1:8000

Routes:
    GET /                                   the page (static/index.html)
    GET /static/...                         CSS, JavaScript and bundled fonts
    GET /api/returns/series                 Lab 1: every series on disk, with its date range and views
    GET /api/returns/series/{slug}/tearsheet  ?view=daily|monthly&window=latest|full|<block end date>
    GET /api/returns/factors                Lab 1: the regression factor catalog (Milestone 5)
    GET /api/returns/series/{slug}/regression ?view&window&model=one|macro|hm|tm&factors=spy,dfii10,...&dimson=1&av=<column>
    POST the same regression path with {"edits": {"<row>": <decimal return>}}: reruns on the edited
                                            returns; nothing is written to disk (Milestone 5 decision 6)

Each Lab owns one API namespace (build spec Section 1): Lab 1 is /api/returns/; /api/curves/ is
reserved for Lab 2 and deliberately not defined here.
"""

from __future__ import annotations

from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi import Request as _HealthRequest

from . import demo as _demo
from . import regression as rg
from . import series as sr
from . import tearsheet as ts

STATIC_DIR = sr.PROJECT_ROOT / "static"
DEMO = _demo.is_demo()          # decision 194(1): `serve --demo` (MACROLAB_DEMO=1, set before import)

app = FastAPI(title="MacroLab", docs_url=None, redoc_url=None)


# Decision 211(3): every error message the API sends is in words with no internal reference (decision, register or Lab
# numbers); macrolab/public_text.py holds the one rule.
from fastapi.exceptions import RequestValidationError as _RVE      # noqa: E402
from fastapi.responses import JSONResponse as _JSONResponse          # noqa: E402
from starlette.exceptions import HTTPException as _StarletteHTTP     # noqa: E402


@app.exception_handler(_StarletteHTTP)
async def _public_http_error(request, exc):
    from .public_text import public_text
    detail = exc.detail
    if isinstance(detail, str):
        detail = public_text(detail)
    return _JSONResponse({"detail": detail}, status_code=exc.status_code, headers=getattr(exc, "headers", None))


@app.exception_handler(_RVE)
async def _public_validation_error(request, exc):
    """A missing or ill-typed parameter, in words (FastAPI's default answers 422 with its own structure; kept, each
    message read as a sentence)."""
    errs = []
    for e in exc.errors():
        where = ".".join(str(x) for x in e.get("loc", ()) if x not in ("query", "body", "path"))
        errs.append(f"{where or 'the request'}: {e.get('msg', 'not valid')}")
    return _JSONResponse({"detail": "; ".join(errs) or "the request is not valid"}, status_code=422)


@app.exception_handler(FileNotFoundError)
async def _missing_file(request, exc):
    """Decision 212: a file a route needs that is not stored on this machine answers 404 in words, never 500."""
    return _JSONResponse({"detail": "A file this answer needs is not stored on this machine."}, status_code=404)


def _risk_free_missing_handler():
    from . import factors as _fx

    @app.exception_handler(_fx.RiskFreeMissing)
    async def _rf_missing(request, exc):
        """Decision 212: dates before (or beyond) the stored T-bill answer 400 in words, never 500."""
        from .public_text import public_text
        return _JSONResponse({"detail": public_text(str(exc))}, status_code=400)


_risk_free_missing_handler()


def _curve_missing_handler():
    from . import curves as _cv

    @app.exception_handler(_cv.CurveError)
    async def _curve_missing(request, exc):
        """Decision 212: a curve a route needs and cannot read answers 404 in words, never 500."""
        from .public_text import public_text
        return _JSONResponse({"detail": public_text(str(exc)) or "That curve is not stored on this machine."},
                             status_code=404)


_curve_missing_handler()
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# Decision 194(1.3), (1.4): in demo every route that writes answers 403, and the research pages outside the demo's menu
# answer 404. POST routes that compute without writing (the regression re-run with edited returns) stay open.
DEMO_WRITE_ROUTES = (("POST", "/api/update"), ("POST", "/api/calendar/refresh-actuals"),
                     ("POST", "/api/calendar/watch-currencies"), ("POST", "/api/equities/tickers"),
                     ("POST", "/api/equities/tickers/confirm"), ("POST", "/api/equities/upload"),
                     ("POST", "/api/equities/upload/confirm"), ("POST", "/api/equities/edit"),
                     # decision 197: every route of the import page that reads a file or writes
                     ("POST", "/api/import/preview"), ("POST", "/api/import/confirm"), ("POST", "/api/import/delete"),
                     ("POST", "/api/import/holdings"), ("POST", "/api/import/holdings/confirm"),
                     ("POST", "/api/import/holdings/delete"),
                     # decision 210: saved lists and the bulk imports
                     ("POST", "/api/lists/save"), ("POST", "/api/lists/delete"),
                     ("POST", "/api/import/bulk/preview"), ("POST", "/api/import/bulk/confirm"),
                     ("POST", "/api/import/futures/preview"), ("POST", "/api/import/futures/confirm"),
                     ("POST", "/api/import/futures/stage"), ("POST", "/api/import/futures/clear"))
DEMO_HIDDEN_PREFIXES = ("/research/h001", "/research/feasibility", "/api/research/feasibility", "/lab4", "/api/lab4",
                        "/import",
                        "/research/portfolio", "/api/portfolio",      # decision 203: full version only
                        "/research/paths", "/api/paths")              # decision 205: full version only
DEMO_READ_ONLY = {"detail": "Demo mode: read-only"}
# Decision 211(1): the personal research pages (the null tests and the feasibility calculator, which loads a file of the
# owner's other project by path) are served only when the local settings hold "personal_pages": true; off, they leave
# the Research menu and the Research shelf, and their routes answer 404.
PERSONAL_PREFIXES = ("/research/h001", "/research/feasibility", "/api/research/feasibility", "/lab4", "/api/lab4")


def personal_on() -> bool:
    """True when the local settings turn the personal pages on and their code is present (the public copy holds no
    macrolab/lab4/: there they stay off whatever the setting says)."""
    from pathlib import Path as _P
    from . import local_settings
    return local_settings.personal_pages() and (_P(__file__).parent / "lab4").is_dir()


def demo_blocked(method: str, path: str) -> int | None:
    """In demo: 403 for a write route, 404 for a hidden research page; None otherwise (and always None in full)."""
    if not DEMO:
        return None
    if (method.upper(), path.rstrip("/") or "/") in DEMO_WRITE_ROUTES:
        return 403
    if any(path == x or path.startswith(x + "/") or path.startswith(x + "?") for x in DEMO_HIDDEN_PREFIXES):
        return 404
    return None


def personal_blocked(path: str) -> bool:
    """211(1): True for a personal research page or route when personal_pages is off."""
    return (not personal_on()) and any(path == x or path.startswith(x + "/") for x in PERSONAL_PREFIXES)


# Decision 212: a server started with MACROLAB_OFFLINE=1 (the torture suite's servers) never reaches the internet: the
# routes that refresh sources, read Forex Factory's page or fetch from Yahoo answer 403 in words.
OFFLINE_ROUTES = (("POST", "/api/update"), ("POST", "/api/calendar/refresh-actuals"),
                  ("POST", "/api/equities/tickers"), ("POST", "/api/equities/tickers/confirm"))
OFFLINE_TEXT = {"detail": "This server runs offline: refreshing sources and fetching from the web are switched off."}


def offline_blocked(method: str, path: str) -> bool:
    import os as _os
    return _os.environ.get("MACROLAB_OFFLINE") == "1" and (method.upper(), path.rstrip("/") or "/") in OFFLINE_ROUTES


@app.middleware("http")
async def demo_guard(request, call_next):
    from fastapi.responses import JSONResponse
    if offline_blocked(request.method, request.url.path):
        return JSONResponse(OFFLINE_TEXT, status_code=403)
    code = demo_blocked(request.method, request.url.path)
    if code is None and personal_blocked(request.url.path):
        code = 404
    if code == 403:
        return JSONResponse(DEMO_READ_ONLY, status_code=403)
    if code == 404:
        return JSONResponse({"detail": "Not Found"}, status_code=404)
    return await call_next(request)


@app.middleware("http")
async def always_revalidate(request, call_next):
    """Tell the browser to check for a newer copy of every file before reusing a stored one.

    Without this, browsers may reuse an old copy of the page's JavaScript after a code update, so the
    page runs stale code even after a reload. The check is a quick local request that returns
    "not modified" when nothing changed.
    """
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-cache"
    return response


# ---------------------------------------------------------------------------
# Pages and the shared header (decision 69): one header template (static/partials/header.html), filled in for the
# current page and placed where each page has <!-- macrolab:header -->.
# ---------------------------------------------------------------------------

from fastapi.responses import HTMLResponse as _HTMLResponse

NAV_PAGES = [("home", "/", "Home"), ("curves", "/curves", "Rates"), ("calendar", "/calendar", "Release Monitor"),
             ("factors", "/factors", "Portfolio Risk"),
             ("import", "/import", "Import data"),          # decision 197: full version only (not in the demo)
             # brief h001-a15 item 6.1 (build spec 10.12.8; register 13.45): the Research menu at the bar's far right
             ("h001", "/research/h001", "H-001 null tests"), ("fund", "/fund", "Manager Attribution")]
RESEARCH = ("h001", "fund", "research", "portfolio", "paths")   # the pages on which the Research menu is marked active
# Decision 203: "Portfolio Construction" in the Research menu, marked `data-page` (Lab 4's page test pins the menu's
# `data-nav` items to H-001 and Manager Attribution; Lab 4's files are not changed here).
PORTFOLIO_LINK = ("portfolio", "/research/portfolio", "Portfolio Construction")
PATHS_LINK = ("paths", "/research/paths", "Path Simulator")       # decision 205: the same way
HEADER_MARK = "<!-- macrolab:header -->"
STARTED_UTC = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def code_stamp(git=None) -> str:
    """Decisions 79(5), 112(1): the code stamp the server was loaded with (`macrolab.version.code_stamp`: the last
    commit touching code, not HEAD), or "unknown" when git fails; read once at start-up, so the launcher can tell a
    server that runs older code."""
    from .version import code_stamp as stamp
    return stamp(git=git)


CODE_STAMP = code_stamp()


DEMO_RESEARCH = (("fund", "/fund", "Manager Attribution"), ("equities", "/research/equities", "Equity Lab"))


def _demo_header(html: str, current: str) -> str:
    """Decision 194(1.4): no "Refresh now", the freshness dot replaced by "Data as of <snapshot date>", and the
    Research menu holding Manager Attribution and the Equity Lab only."""
    import re as _re
    links = []
    for key, href, label in DEMO_RESEARCH:
        on = key == current or (key == "equities" and current == "research")
        links.append(f'<li><a class="lab active" href="{href}" aria-current="page" data-nav="{key}">{label}</a></li>'
                     if on else f'<li><a class="lab" href="{href}" data-nav="{key}">{label}</a></li>')
    menu = '<ul class="ml-research-menu">\n          ' + "\n          ".join(links) + "\n        </ul>"
    html = _re.sub(r'<ul class="ml-research-menu">.*?</ul>', lambda m: menu, html, count=1, flags=_re.S)
    html = html.replace('aria-label="Research menu: H-001 null tests and Manager Attribution"',
                        'aria-label="Research menu: Manager Attribution and Equity Lab"')
    status = (f'<span class="ml-status ml-demo"><span class="caption ml-asof" id="ml-asof">Data as of '
              f'{_demo.snapshot_date()}</span></span>')
    html = _re.sub(r'<span class="ml-status">.*?<p class="caption ml-refresh-msg"[^>]*></p>', lambda m: status, html,
                   count=1, flags=_re.S)
    return html


def header_html(current: str) -> str:
    html = (STATIC_DIR / "partials" / "header.html").read_text(encoding="utf-8")
    if DEMO:
        html = _demo_header(html, current)
        html = html.replace('\n      <span class="ml-import">{{import}}</span>', "")   # decision 197: not in the demo
    for key, href, label in NAV_PAGES:
        link = (f'<a class="lab active" href="{href}" aria-current="page" data-nav="{key}">{label}</a>' if key == current
                else f'<a class="lab" href="{href}" data-nav="{key}">{label}</a>')
        html = html.replace("{{" + key + "}}", link)
    for key, href, label in (PORTFOLIO_LINK, PATHS_LINK):
        html = html.replace("{{" + key + "}}", f'<a class="lab active" href="{href}" aria-current="page" '
                            f'data-page="{key}">{label}</a>' if current == key else
                            f'<a class="lab" href="{href}" data-page="{key}">{label}</a>')
    html = html.replace("{{research_class}}", "lab active" if current in RESEARCH else "lab")
    if not DEMO and not personal_on():                              # 211(1): the null tests leave the menu
        import re as _re
        html = _re.sub(r'\s*<li><a class="lab[^"]*" href="/research/h001"[^>]*>[^<]*</a></li>', "", html, count=1)
        html = html.replace('aria-label="Research menu: H-001 null tests and Manager Attribution"',
                            'aria-label="Research menu: Manager Attribution, Portfolio Construction and Path Simulator"')
    return html


def page(file: str, current: str) -> _HTMLResponse:
    text = (STATIC_DIR / file).read_text(encoding="utf-8")
    if HEADER_MARK not in text:
        raise HTTPException(status_code=500, detail=f"{file} has no header mark")
    return _HTMLResponse(text.replace(HEADER_MARK, header_html(current), 1))


def _version() -> str:
    try:
        from importlib.metadata import version
        return version("macrolab")
    except Exception:  # noqa: BLE001 - not installed as a package: read pyproject
        import re as _re
        m = _re.search(r'^version = "([^"]+)"', (sr.PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"), _re.M)
        return m.group(1) if m else "unknown"


@app.get("/api/glossary")
def glossary() -> dict:
    """Decision 172(5): the one glossary every page reads (macrolab/glossary.json)."""
    import json as _json
    from pathlib import Path as _P
    return _json.loads((_P(__file__).parent / "glossary.json").read_text(encoding="utf-8"))


@app.get("/api/health")
def health(request: _HealthRequest) -> dict:
    """The launcher's check (decision 69(5)): {"app": "macrolab"} tells MacroLab apart from any other program."""
    host = request.client.host if request.client else ""
    if host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise HTTPException(status_code=403, detail="local requests only")
    return {"app": "macrolab", "version": _version(), "started_utc": STARTED_UTC, "code": CODE_STAMP}


@app.get("/", include_in_schema=False)
def home():
    if DEMO:                                    # decision 194(1.5): the demo opens on its landing view
        from fastapi.responses import RedirectResponse
        return RedirectResponse(demo_landing(), status_code=302)
    return page("home.html", "home")


def demo_landing() -> str:
    """Decision 194(1.5): Manager Attribution on DBMF (daily, full period, the trend model), or /curves when that fit's
    adjusted R-squared on the snapshot is below 0.40 (set in advance)."""
    try:
        res = rg.run("dbmf", model=_demo.LANDING_MODEL, view="daily", window="full")
        if float(res["adj_r2"]) >= _demo.LANDING_MIN_ADJ_R2:
            return _demo.LANDING_FUND
    except Exception:                           # noqa: BLE001 - no fit: the rates view
        pass
    return _demo.LANDING_RATES


@app.get("/factors", include_in_schema=False)
def factors_page() -> _HTMLResponse:
    """Lab 3, L3-1 (decision 116): a hypothetical book's risk, VaR and expected shortfall, and the regime monitor."""
    return page("factors.html", "factors")


# Decision 211(3): served text names pages by their titles, never by Lab, decision or register numbers.
RESEARCH_ITEMS = (("/research/h001", "Null tests: sweep and reclaim against random entries",
                   "a pre-registered test of a trading method against random entries"),
                  ("/fund", "Manager Attribution", "tear sheets and factor regressions for funds and benchmarks"),
                  ("/research/portfolio", "Portfolio Construction",
                   "portfolios of any series, with a holdout, a trial counter and the deflated Sharpe ratio"),
                  ("/research/paths", "Path Simulator",
                   "thousands of simulated account paths from any series, saved portfolio or stated distribution"),
                  # decision 186(1): on the shelf beside them (the Research menu itself keeps H-001 and the Fund Lab)
                  ("/research/feasibility", "Feasibility calculator",
                   "can a planned test detect the effect with the data that exists? Computed by the research kit's module"),
                  # decision 191(1.1): Lab 6 on the shelf (the header menu's pinned list is unchanged)
                  ("/research/equities", "Equity Lab",
                   "single US stocks: a library, their factor exposures and risk with Manager Attribution's engine"))


@app.get("/research", include_in_schema=False)
def research_index() -> _HTMLResponse:
    """Brief h001-a15 item 6.1: the Research shelf's index, one line per item."""
    import html as _html
    resp = page("research.html", "research")
    shown = [x for x in RESEARCH_ITEMS if not DEMO or x[0] in ("/fund", "/research/equities")]   # 194(1.4)
    if not personal_on():                                                                       # 211(1)
        shown = [x for x in shown if not any(x[0].startswith(p) for p in PERSONAL_PREFIXES)]
    items = "".join(f'<li><a href="{h}">{_html.escape(t)}</a>: {_html.escape(d)}</li>' for h, t, d in shown)
    return _HTMLResponse(resp.body.decode("utf-8").replace("<!-- research:items -->", items, 1))


@app.get("/research/feasibility", include_in_schema=False)
def feasibility_page() -> _HTMLResponse:
    """Decision 186(1): the research kit's feasibility calculator; every number from its own module."""
    return page("feasibility.html", "research")


@app.get("/api/research/feasibility")
def feasibility_sheet(request: _HealthRequest, E: float, sigma: float, n: float, years: float, alpha: float = 0.05,
                      k: float = 1, power: float = 0.80, de: float = 1.0, Et: float | None = None,
                      mbar: float | None = None) -> dict:
    """Decision 186(1): the module's Sheet for these inputs (its lines verbatim, the verdict and its function values);
    {"available": false, "message"} when ai-systems/tools/feasibility.py is not on this machine."""
    _local_only(request)
    from . import research_feasibility as _fz
    try:
        return _fz.sheet(E, sigma, n, years, alpha, k, power, de, Et, mbar)
    except _fz.FeasibilityError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@app.get("/api/research/feasibility/sharpe")
def feasibility_sharpe(request: _HealthRequest, sr: float, alpha: float = 0.05, power: float = 0.80) -> dict:
    """Decision 186(1): the module's sharpe_years."""
    _local_only(request)
    from . import research_feasibility as _fz
    try:
        return _fz.sharpe(sr, alpha, power)
    except _fz.FeasibilityError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@app.get("/api/research/feasibility/example")
def feasibility_example(request: _HealthRequest) -> dict:
    """Decision 186(1): the module's H-001 worked example, as printed and as recomputed through the API's own path."""
    _local_only(request)
    from . import research_feasibility as _fz
    return _fz.example()


@app.get("/research/h001", include_in_schema=False)
def lab4_page() -> _HTMLResponse:
    """Lab 4's page (brief lab4-page; build spec Sections 10.12, 10.12.8): the run-log charts, drawn from page-data files."""
    return page("lab4.html", "h001")


@app.get("/lab4", include_in_schema=False)
def lab4_redirect():
    """Brief h001-a15 item 6.1: the old address answers with a permanent redirect (308)."""
    from fastapi.responses import RedirectResponse
    return RedirectResponse("/research/h001", status_code=308)


@app.get("/lab4/guide", include_in_schema=False)
def lab4_guide_redirect():
    from fastapi.responses import RedirectResponse
    return RedirectResponse("/research/h001/guide", status_code=308)


@app.get("/research/h001/guide", include_in_schema=False)
def lab4_guide_page() -> _HTMLResponse:
    """The companion guide, rendered on the server from its path in ai-systems and pinned by its SHA-256 (chapter 1.7);
    a warning, not the guide, when the file on disk differs from the pin."""
    import html as _html
    import json as _json
    from .lab4 import guide as _guide
    g = _guide.render()
    resp = page("lab4_guide.html", "h001")
    if g["ok"]:
        body = (f'<p class="caption lab4-pin">Version {g["version"]}, SHA-256 <code>{g["sha256"]}</code> (pinned), read '
                f'from <code>{_html.escape(g["path"])}</code>.</p><article class="lab4-guide" data-where="guide">'
                f'{g["html"]}</article><script type="application/json" id="guide-symbols">'
                f'{_json.dumps(g["symbols"]).replace("</", "<" + chr(92) + "/")}</script>')
    else:
        body = f'<p class="lab4-warning" role="alert">{_html.escape(g["warning"])}</p>'
    text = resp.body.decode("utf-8").replace("<!-- lab4:guide -->", body, 1)
    return _HTMLResponse(text)


@app.get("/research/h001/findings", include_in_schema=False)
def lab4_findings_page() -> _HTMLResponse:
    """Brief h001-close 4.2: AI Systems' H-001 findings, rendered on the server as the guide is and pinned by their
    SHA-256 (register 13.54); a warning, not the document, when the file on disk differs from the pin."""
    import html as _html
    from .lab4 import guide as _guide
    g = _guide.render_findings()
    resp = page("lab4_findings.html", "h001")
    if g["ok"]:
        body = (f'<p class="caption lab4-pin">SHA-256 <code>{g["sha256"]}</code> (pinned, register 13.54), read from '
                f'<code>{_html.escape(g["path"])}</code>.</p><article class="lab4-guide" data-where="findings">'
                f'{g["html"]}</article>')
    else:
        body = f'<p class="lab4-warning" role="alert">{_html.escape(g["warning"])}</p>'
    text = resp.body.decode("utf-8").replace("<!-- lab4:findings -->", body, 1)
    return _HTMLResponse(text)


@app.get("/api/lab4/pages")
def lab4_pages() -> dict:
    from .lab4 import web as _w
    return _w.pages()


@app.get("/api/lab4/page/{run_id}")
def lab4_page_data(run_id: str) -> dict:
    from .lab4 import web as _w
    return _w.page(run_id)


@app.get("/api/lab4/event/{run_id}")
def lab4_event(run_id: str, key: str) -> dict:
    from .lab4 import web as _w
    return _w.event(run_id, key)


@app.get("/fund", include_in_schema=False)
def fund_page() -> _HTMLResponse:
    """Lab 1's tear sheet (moved from / on 2026-11-21, decision 69(2)); its API routes are unchanged."""
    return page("index.html", "fund")


@app.get("/api/returns/series")
def list_series() -> list[dict]:
    from . import usable                                     # decision 197: the user's imports, group "imported"
    return ts.series_list() + usable.manager_rows()


@app.get("/api/returns/synthetic")
def list_synthetic() -> list[dict]:
    """Decision 80(7): the synthetic series (module D), listed apart from the real ones."""
    return ts.series_list(synthetic=True)


@app.get("/api/returns/series/{slug}/data-status")
def get_data_status(slug: str, trend: bool = False, aqr: bool = False, ff: bool = False, etf: bool = False) -> dict:
    """Decision 143(8): the /fund staleness line (each input's last date against the latest completed New York
    business day); never blocks."""
    from . import lab1_refresh
    if not sr.exists(slug):
        raise HTTPException(status_code=404, detail=f"no series {slug!r}")
    return lab1_refresh.data_status(slug, trend=trend, aqr=aqr, ff=ff, etf=etf)   # 156(6), 158(2), 164, 186(3)


@app.get("/api/returns/series/{slug}/tearsheet")
def get_tearsheet(slug: str, view: str | None = None, window: str = "latest",
                  start: str | None = Query(None, alias="from"), end: str | None = Query(None, alias="to"),
                  bench: str | None = None) -> dict:
    """Decision 92(4): `from` / `to` (YYYY-MM or YYYY-MM-DD) choose a period; it replaces the `window` preset.
    Decision 181: `bench=spy` adds SPY's rolling 12-month total return on the same month-ends."""
    if not sr.exists(slug):
        raise HTTPException(status_code=404, detail=f"no series {slug!r}")
    if bench not in (None, "", "spy"):
        raise HTTPException(status_code=400, detail="bench must be spy")
    try:
        return ts.tearsheet(slug, view=view, window=window, start=start, end=end, bench=bench or None)
    except (ts.TearsheetError, sr.SeriesError) as exc:          # 157(4): the own book's reason when unavailable
        raise HTTPException(status_code=400, detail=str(exc)) from None


@app.get("/api/returns/factors")
def list_factors() -> list[dict]:
    return rg.factor_catalog()


@app.get("/api/returns/factor-cards")
def list_factor_cards() -> dict:
    """193(3): every factor's and ETF ticker's hover card, from the factor catalog (static/js/hovercard.js)."""
    return rg.factor_cards()


@app.get("/api/returns/model-factors")
def list_model_factors() -> dict:
    """192(1): each multi-factor model's factors in order (the toggles), the market marked."""
    return {"models": rg.model_factors(), "market_off_text": rg.MARKET_OFF_TEXT}


def _regression(slug: str, view, window, model, factors, dimson, edits, av=None, start=None, end=None,
                roll=None, off=None) -> dict:
    if not sr.exists(slug):
        raise HTTPException(status_code=404, detail=f"no series {slug!r}")
    ids = [f for f in (factors or "").split(",") if f] or None
    try:
        return rg.run(slug, view=view, window=window, model=model, factors=ids, dimson=dimson, edits=edits, av=av,
                      start=start, end=end, roll=roll,                   # 186(4): `roll`, the rolling chart's window
                      off=[f for f in (off or "").split(",") if f] or None)   # 192: the unticked factors
    except rg.CollinearError as exc:                          # 172(1): the named columns beside the message
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=400, content={"detail": str(exc), "columns": exc.columns, "rank": exc.rank,
                                                      "k": exc.k})
    except (rg.RegressionError, ts.TearsheetError, sr.SeriesError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@app.get("/api/returns/series/{slug}/regression")
def get_regression(slug: str, view: str | None = None, window: str = "latest", model: str = "one",
                   factors: str | None = None, dimson: bool | None = None, av: str | None = None,
                   start: str | None = Query(None, alias="from"), end: str | None = Query(None, alias="to"),
                   roll: int | None = None, off: str | None = None) -> dict:
    return _regression(slug, view, window, model, factors, dimson, None, av, start, end, roll, off)


@app.post("/api/returns/series/{slug}/regression")
def post_regression(slug: str, view: str | None = None, window: str = "latest", model: str = "one",
                    factors: str | None = None, dimson: bool | None = None, av: str | None = None,
                    start: str | None = Query(None, alias="from"), end: str | None = Query(None, alias="to"),
                    roll: int | None = None, off: str | None = None, body: dict = Body(default_factory=dict)) -> dict:
    edits = body.get("edits") or {}
    if not isinstance(edits, dict):
        raise HTTPException(status_code=400, detail="edits must be an object of row: return")
    try:
        edits = {int(k): float(v) for k, v in edits.items()}
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="edits must map row numbers to decimal returns") from None
    return _regression(slug, view, window, model, factors, dimson, edits, av, start, end, roll, off)


# ---------------------------------------------------------------------------
# Lab 2 — Yield Curves & Spreads (L2-1, branch lab2-l2-1): page /curves and API /api/curves/
# ---------------------------------------------------------------------------

import datetime as _dt
from functools import lru_cache as _lru_cache

from . import curves as cv


@app.get("/curves", include_in_schema=False)
def curves_page() -> _HTMLResponse:
    return page("curves.html", "curves")


@_lru_cache(maxsize=None)
def _curve_cached(code: str, mtime: float):
    return cv.load_curve(code)


# Item 16b: the ECB AAA curve is not a country of its own (it is the overlay on the euro-area card and the "AAA" side of
# the all-minus-AAA spread), but it is loaded like one.
HIDDEN_CURVES = {"ea_aaa": "Euro area AAA"}


def _curve(code: str):
    if code in HIDDEN_CURVES:
        path = cv.curve_path(code)
        if not path.exists():
            raise HTTPException(status_code=404, detail=f"{code}: no stored curve (the refresh workflow writes it)")
        return _curve_cached(code, path.stat().st_mtime)
    if code not in cv.COUNTRIES:
        raise HTTPException(status_code=404, detail=f"no country {code!r}")
    if code not in cv.AVAILABLE:
        raise HTTPException(status_code=404, detail=f"{code}: {cv.COUNTRIES[code].note}")
    path = cv.curve_path(code)
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"{code}: no stored curve; run fetch-curves")
    return _curve_cached(code, path.stat().st_mtime)


def _meta_public(meta: dict) -> dict:
    keys = ["country", "name", "instrument", "source", "type", "units", "convention_as_stated", "source_url",
            "retrieved_utc", "first_date", "last_date", "rows", "notes", "fixing", "terms", "model", "compounding",
            "composition_note", "timing_note", "series", "date_note", "credit"]
    return {k: meta.get(k) for k in keys}


@app.get("/api/curves/countries")
def curve_countries() -> list[dict]:
    out = []
    for code, c in cv.COUNTRIES.items():
        row = {"country": code, "name": c.name, "instrument": c.instrument, "curve_type": c.curve_type,
               "source": c.source, "available": False, "note": c.note}
        if code in cv.AVAILABLE and cv.curve_path(code).exists():
            _, meta = _curve(code)
            row.update({"available": True, "first_date": meta["first_date"], "last_date": meta["last_date"],
                        "rows": meta["rows"], "tenors": len(meta["tenors"])})
        out.append(row)
    return out


# --- L2-2 (branch lab2-l2-2): comparison basis and spreads. Registered before /api/curves/{country}. ---

from fastapi import Query as _Query

from . import curves_basis as cb

COMPARE_COUNTRIES = ("us", "de", "uk", "jp", "fr", "ea")   # ea: item 16b (all euro area governments; AAA not a row)
CLOSING_NOTE = ("\"End of day\" means a different closing time in New York, London, Frankfurt and Tokyo; a same-date "
                "spread mixes closing times a few hours apart. France: 11:00 Paris fixing; Germany: Bundesbank end of "
                "day. Euro area (ECB): end-of-day prices of the date shown, released 12:00 CET the next TARGET day.")
EA_SPREAD_NOTE = ("A measure of the euro area's sovereign risk premium: the extra yield of the whole government bond market "
                  "over its AAA-rated part; the AAA set changes with ratings.")
EA_SPREAD_METHOD = "both curves converted to annual compounding, then differenced"


def _compare_countries() -> list[str]:
    """Decision 101(9): France is git-ignored and local, so it joins the comparison only where it is stored (the euro
    area, item 16b, likewise until the refresh workflow has committed it)."""
    return [c for c in COMPARE_COUNTRIES if c in cv.AVAILABLE and cv.curve_path(c).exists()]


@_lru_cache(maxsize=None)
def _converted_cached(code: str, mtime: float) -> cb.Converted:
    df, _ = _curve(code)
    return cb.convert(code, df)


def _converted(code: str) -> cb.Converted:
    _curve(code)  # 404s for unknown or missing countries
    return _converted_cached(code, cv.curve_path(code).stat().st_mtime)


def _parse_day(value: str | None, name: str = "date") -> _dt.date | None:
    if not value:
        return None
    try:
        return _dt.date.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"{name} must be YYYY-MM-DD") from None


def _years_label(t: float) -> str:
    return f"{t:g}"


@app.get("/api/curves/compare")
def curves_compare(date: str | None = None) -> dict:
    convs = {code: _converted(code) for code in _compare_countries()}
    common = cb.latest_common_date([c.annual for c in convs.values()])
    if date:
        day, basis = _parse_day(date), "chosen date"
    else:
        day = common.date() if common is not None else None
        basis = f"latest date all {len(convs)} countries publish"
    chosen_s = day.isoformat() if day else None
    out, table = [], []
    for code in convs:
        conv = convs[code]
        try:
            actual = cv.nearest_on_or_before(conv.annual, day)
        except cv.CurveError as exc:
            out.append({"country": code, "name": cv.COUNTRIES[code].name, "error": str(exc)})
            continue
        row = conv.annual.loc[actual]
        native = conv.native.loc[actual] if actual in conv.native.index else None
        points = []
        for t in conv.annual.columns:
            v = row[t]
            if v != v:
                continue
            nv = None if native is None or t not in native.index or native[t] != native[t] else float(native[t])
            points.append({"years": float(t), "value": float(v), "native": nv})
        actual_s = actual.strftime("%Y-%m-%d")
        for t in (2.0, 10.0, 30.0):
            hit = next((p for p in points if p["years"] == t), None)
            if hit and hit["native"] is not None:
                table.append({"country": code, "tenor": t, "native": hit["native"], "converted": hit["value"],
                              "diff_bp": (hit["value"] - hit["native"]) * 100})
        entry = {"country": code, "name": cv.COUNTRIES[code].name, "instrument": cv.COUNTRIES[code].instrument,
                 "date": actual_s, "differs_from_chosen": actual_s != chosen_s,
                 "date_rule": ("as chosen" if actual_s == chosen_s else
                               f"nearest earlier date with data: {actual_s} (chosen {chosen_s})"),
                 "methodology": conv.methodology, "points": points}
        if conv.linear is not None:
            entry["pchip_linear_gaps_bp"] = cb.pchip_linear_gaps(conv)
        out.append(entry)
    return {"basis": "zero-coupon rates, annual compounding, percent", "requested_date": date,
            "date": chosen_s, "date_basis": basis,
            "latest_common_date": common.strftime("%Y-%m-%d") if common is not None else None,
            "countries": out, "conversion_table": table, "closing_time_note": CLOSING_NOTE}


@app.get("/api/curves/spreads")
def curves_spreads(pair: str = "us-de", tenor: float = 10, start: str | None = _Query(None, alias="from"),
                   end: str | None = _Query(None, alias="to")) -> dict:
    if pair not in cb.PAIRS:
        raise HTTPException(status_code=404, detail=f"unknown pair {pair!r}; pairs: {list(cb.PAIRS)}")
    a_code, b_code = cb.PAIRS[pair]
    a, b = _converted(a_code), _converted(b_code)
    name = lambda c: HIDDEN_CURVES.get(c) or cv.COUNTRIES[c].name
    tenors = cb.common_tenors(a.annual, b.annual)
    if float(tenor) not in tenors:
        raise HTTPException(status_code=404, detail=f"{pair} has no common {tenor:g}-year tenor on the comparison "
                                                    f"grid; tenors: {[_years_label(t) for t in tenors]}")
    s = cb.daily_spread(a.annual, b.annual, float(tenor), _parse_day(start, "from"), _parse_day(end, "to"))
    dates = [d.strftime("%Y-%m-%d") for d in s["dates"]]
    values = [float(v) for v in s["values"]]
    return {
        "pair": pair, "tenor": float(tenor), "units": "basis points",
        "definition": (f"all euro area central government bonds minus AAA-rated, {tenor:g}-year ECB spot rates, "
                       f"{EA_SPREAD_METHOD}, x 100" if pair == "ea-aaa" else
                       f"{name(a_code)} minus {name(b_code)}, {tenor:g}-year zero-coupon "
                       "rates on the comparison basis (annual compounding), x 100"),
        "note": EA_SPREAD_NOTE if pair == "ea-aaa" else None,
        "method": EA_SPREAD_METHOD if pair == "ea-aaa" else None,
        "date_rule": "dates both countries publish; no carry-forward",
        "dropped": {f"{a_code}_only": s["dropped_a_only"], f"{b_code}_only": s["dropped_b_only"]},
        "available_tenors": [float(t) for t in tenors],
        "default_tenors": [float(t) for t in cb.DEFAULT_SPREAD_TENORS if float(t) in tenors],
        "methodology": {a_code: a.methodology, b_code: b.methodology},
        "closing_time_note": CLOSING_NOTE,
        "dates": dates, "values": values,
        "latest": {"date": dates[-1], "value": values[-1]} if dates else None,
    }


@_lru_cache(maxsize=None)
def _ecb_cached(mtime: float):
    return cv.load_ecb()


@app.get("/api/curves/spreads/monthly")
def curves_spreads_monthly(pair: str = "fr-de") -> dict:
    if pair not in cb.MONTHLY_PAIRS:
        raise HTTPException(status_code=404, detail=f"unknown pair {pair!r}; pairs: {list(cb.MONTHLY_PAIRS)}")
    path = cv.CURVES_DIR / f"{cv.ECB_FILE}.csv"
    if not path.exists():
        raise HTTPException(status_code=404, detail="ECB series not stored; run fetch-curves --country ecb")
    df, meta = _ecb_cached(path.stat().st_mtime)
    a, b = cb.MONTHLY_PAIRS[pair]
    s = cb.monthly_spread(df, a, b)
    values = [float(v) for v in s["values"]]
    return {
        "pair": pair, "tenor": 10.0, "units": "basis points", "frequency": "monthly",
        "definition": f"{a} minus {b}, ECB 10-year long-term interest rates for convergence purposes, x 100",
        "credit": "Source: ECB", "methodology": cb.MONTHLY_METHODOLOGY,
        "retrieved_utc": meta.get("retrieved_utc"),
        "dropped": {f"{a.lower()}_only": s["dropped_a_only"], f"{b.lower()}_only": s["dropped_b_only"]},
        "months": s["months"], "values": values,
        "levels": {a: [float(df.loc[m, a]) for m in s["months"]], b: [float(df.loc[m, b]) for m in s["months"]]},
        "latest": {"month": s["months"][-1], "value": values[-1]} if values else None,
    }


# --- L2-3: central-bank policy rates (registered before /api/curves/{country}). ---

from . import policy as pol
from . import us_cmt as _us_cmt


@_lru_cache(maxsize=None)
def _policy_cached(code: str, mtime: float):
    return pol.load(code)


def _policy(code: str):
    if code not in pol.BANKS:
        raise HTTPException(status_code=404, detail=f"unknown bank {code!r}; banks: {list(pol.BANKS)}")
    path = pol.paths(code)[0]
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"{code}: no stored policy rates; run fetch-policy")
    return _policy_cached(code, path.stat().st_mtime)


def _policy_summary(code: str) -> dict:
    rows, monthly, meta = _policy(code)
    bank = pol.BANKS[code]
    cols = {}
    for c, label in bank.columns.items():
        if c not in rows or not rows[c].notna().any():
            continue
        d, v, prev = pol.last_change(rows[c])
        s = rows[c].dropna()
        cols[c] = {"label": label, "latest": float(s.iloc[-1]), "latest_date": s.index[-1].strftime("%Y-%m-%d"),
                   "last_change_date": d.strftime("%Y-%m-%d"), "previous": prev,
                   "first_date": s.index[0].strftime("%Y-%m-%d"), "change_dated": c in bank.change_dated}
    return {"bank": code, "name": bank.name, "countries": list(bank.countries), "main": bank.main,
            "source": meta["source"], "notes": meta["notes"], "monthly_rule": meta["monthly_rule"],
            "retrieved_utc": meta["retrieved_utc"], "last_month_partial": meta["last_month_partial"], "columns": cols}


@app.get("/api/curves/policy")
def policy_list() -> list[dict]:
    return [_policy_summary(code) for code in pol.BANKS if pol.paths(code)[0].exists()]


@app.get("/api/curves/policy/{bank}")
def policy_bank(bank: str) -> dict:
    rows, monthly, meta = _policy(bank)
    b = pol.BANKS[bank]
    series = {c: [None if v != v else float(v) for v in monthly[c].to_numpy()] for c in b.columns if c in monthly}
    steps = {}
    for c in b.columns:
        if c in rows and rows[c].notna().any() and (c in b.change_dated or c.startswith("target")):
            cp = pol.change_points(rows[c])
            steps[c] = {"dates": [d.strftime("%Y-%m-%d") for d in cp.index], "values": [float(v) for v in cp.to_numpy()],
                        "end": rows[c].last_valid_index().strftime("%Y-%m-%d")}
    out = {**_policy_summary(bank), "months": list(monthly.index), "monthly": series, "steps": steps,
           "column_labels": b.columns}
    if bank == "boj":
        from . import boj_eras
        st = boj_eras.target_steps()
        for k in st:
            st[k]["end"] = rows.index[-1].strftime("%Y-%m-%d")
        out["steps"].update(st)
        out["eras"] = boj_eras.as_records()
        out["column_labels"] = {**b.columns, "target_lower": "BoJ stated target, lower", "target_upper": "BoJ stated target"}
    if bank == "fed":
        out["fedfunds_check"] = meta.get("fedfunds_check")
    return out


@app.get("/api/curves/policy-on/{country}")
def policy_on(country: str, date: str | None = None) -> dict:
    if country not in pol.COUNTRY_BANK:
        raise HTTPException(status_code=404, detail=f"no policy rate mapped for {country!r}")
    code = pol.COUNTRY_BANK[country]
    rows, _, _ = _policy(code)
    day = _parse_day(date) or rows.index[-1].date()
    rate = pol.rate_on(code, day, rows)
    if rate is None:
        raise HTTPException(status_code=404, detail=f"{code}: no rate on or before {day}")
    note = {"de": "ECB deposit facility rate (euro area)", "fr": "ECB deposit facility rate (euro area)",
            "it": "ECB deposit facility rate (euro area)", "ea": "ECB deposit facility rate (euro area)"}.get(country)
    return {"country": country, "bank": code, "bank_name": pol.BANKS[code].name, "date": day.isoformat(),
            "date_rule": "rate in force on the date (nearest on or before)", **rate, "overlay_label": note or rate["label"]}


# --- L2-4: US macro panel (registered before /api/curves/{country}). ---

from . import macro_us as _macro

MACRO_METHOD = {
    "as_known": "Only values whose real-time period contains the date (realtime_start <= D < realtime_end); the latest "
                "reference period in that vintage, with its release date. No look-ahead.",
    "revised": "Today's value for the same reference period; revision = revised - as-known, in percentage points.",
    "inflation": "Year-on-year % = index_t / index_t-12 - 1, within one vintage; month-on-month % shown smaller.",
    "gdp": "Quarter-on-quarter growth at a seasonally adjusted annual rate, as published (A191RL1Q225SBEA); as-known "
           "before 2014-09-26 computed within each GDPC1 vintage.",
    "unemployment": "The level, in %.",
    "missing": "Where no vintage covers the date, revised only, labelled so, with a conservative reference period.",
    "access": "Revised values: the original publishers (BLS public API; BEA API), written by the refresh workflow on "
              "GitHub Actions (decisions 76-77); CPIAUCNS before 1947 and the discontinued PPIFGS are static FRED "
              "history. As-known vintages: ALFRED, through the FRED API with a free key, a manual step "
              "(fetch-us-macro --vintages); where a vintage file is missing, as-known shows 'awaiting key'.",
}


@app.get("/api/curves/macro/us")
def macro_us_panel(date: str | None = None) -> dict:
    day = _parse_day(date) or _dt.date.today()
    try:
        rows = _macro.panel(day)
    except cv.CurveError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    from . import macro_intl as _mi
    rows = _mi.mark_measure("us", _mi.mark_cpi_overlay(rows, day))   # decisions 89(2), 95(2)
    return {"country": "us", "name": "United States", "date": day.isoformat(), "rows": rows,
            "methodology": MACRO_METHOD, "credit": _macro.credit(),       # decision 94(4): built from the stored metas
            "cpi_overlay_default": "as-known (the default since 2026-11-20, decision 35)"}


from . import macro_intl as _mintl

INTL_METHOD = {
    "as_known": "The latest OECD edition known on the date (an edition YYYYMM is known from the first day of the "
                "following month), and within it the latest reference period. No look-ahead.",
    "revised": "OECD Key Short-Term Economic Indicators (published growth rates); euro-area unemployment uses the latest "
               "OECD edition, labelled. Revision = revised - as-known, in percentage points.",
    "inflation": "CPI year-on-year % computed from the index within one edition.",
    "gdp": "Quarter-on-quarter growth at a seasonally adjusted annual rate ((x_t/x_t-1)^4 - 1), with the plain q/q "
           "rate beside it, both within one edition.",
    "unemployment": "The level, in % of the labour force.",
    "missing": "Before the first edition (1999), revised only, labelled so.",
    "credit": _mintl.CREDIT + ". " + _mintl.TERMS_NOTE,
}


@app.get("/api/curves/macro/{country}")
def macro_intl_panel(country: str, date: str | None = None) -> dict:
    if country not in _mintl.COUNTRIES:
        raise HTTPException(status_code=404, detail=f"no macro panel for {country!r}")
    day = _parse_day(date) or _dt.date.today()
    method = dict(INTL_METHOD)
    if country == "uk":                     # L2-5c-2: the ONS, with the OECD edition before the first ONS release
        from . import macro_uk as _uk
        from .sources import ons as _ons

        method.update(UK_METHOD)
        rows = _mintl.mark_measure(country, _mintl.mark_cpi_overlay(_uk.panel(day), day))
        oecd_used = any((r.get("as_known") or {}).get("source") == "OECD" or "Source: OECD" in r.get("credit", "")
                        for r in rows if isinstance(r.get("credit"), (str, list)))
        credit = _ons.CREDIT + ("; Source: OECD (values before the first stored ONS release)" if oecd_used else "")
        return {"country": country, "name": _mintl.COUNTRIES[country][0], "date": day.isoformat(), "rows": rows,
                "methodology": method, "credit": credit,
                "cpi_overlay_default": "as-known (the default since 2026-11-20, decision 35)"}
    from . import macro_ea as _ea

    if country in _ea.AREAS and _ea.stored():     # L2-5c-3: Eurostat revised values, OECD as-known (decision 56)
        rows = _mintl.mark_measure(country, _mintl.mark_cpi_overlay(_ea.panel(country, day), day))
        credits = []
        for r in rows:
            for c in r.get("credit", []):
                if c not in credits:
                    credits.append(c)
        method.update(EA_METHOD)
        out = {"country": country, "name": _mintl.COUNTRIES[country][0], "date": day.isoformat(), "rows": rows,
               "methodology": method, "credit": "; ".join(credits),
               "cpi_overlay_default": "as-known (the default since 2026-11-20, decision 35)"}
        if country in ("de", "fr"):
            out["note"] = _ea.PRESS_NOTE
        return out
    return {"country": country, "name": _mintl.COUNTRIES[country][0], "date": day.isoformat(),
            "rows": _mintl.mark_measure(country, _mintl.mark_cpi_overlay(_mintl.panel(country, day), day)),
            "methodology": method,
            "credit": _mintl.CREDIT,
            "cpi_overlay_default": "as-known (the default since 2026-11-20, decision 35)"}


EA_METHOD = {
    "revised": "Eurostat current values: HICP annual rates (prc_hicp_minr), GDP q/q (namq_10_gdp, annualised by "
               "MacroLab), unemployment (une_rt_m; euro area: the latest ei_lm_m_vtg vintage, geo EA). Euro-area HICP "
               "and GDP use geo EA (changing composition).",
    "as_known": "OECD editions (headline HICP/CPI, GDP, unemployment) until L2-5c-4; core and services HICP revised "
                "only. Revision only for the same source and aggregate: OECD vs Eurostat is not computed.",
    "inflation": "HICP (Harmonised Index of Consumer Prices), not the national CPI.",
}


UK_METHOD = {
    "as_known": "The newest ONS release known on the date: each version is known from the Release date printed in its "
                "own CSV (if absent, the previous version's Date superseded); within it the latest period. Before the "
                "first stored ONS release: the OECD edition (CPI, GDP, unemployment), labelled; core and services CPI "
                "revised only (decision 55).",
    "revised": "The current ONS series (the newest release). Revision = revised - as-known, in percentage points, only "
               "when both come from the ONS with the same series id and title.",
    "inflation": "CPI 12-month rates as published by the ONS (D7G7 all items, DKO8 core, D7NN services).",
    "gdp": "IHYQ quarter-on-quarter growth as published, shown at a seasonally adjusted annual rate "
           "((1 + q/100)^4 - 1) x 100 with the plain q/q rate beside it. As-known from the preliminary (PGDP), first "
           "(PN2) and quarterly national accounts (QNA) releases merged by release date (ties: QNA, PN2, PGDP).",
    "unemployment": "MGSX, aged 16 and over, seasonally adjusted, the level in %.",
    "uk_unemployment": _mintl.UK_UNEMP_FOOTNOTE,
}


# ---------------------------------------------------------------------------
# L2-5b: refresh (server start and the "Refresh now" button), its status, and the freshness lines.
# Registered before /api/curves/{country} so "freshness" is not taken for a country code.
# ---------------------------------------------------------------------------

import threading as _threading

from fastapi import Request as _Request

from . import lock as _lock
from . import update as _update

from . import sync as _sync

# "Refresh now" and the server-start refresh (decision 73, Stage 2a): fast-forward main from GitHub (the refresh
# workflow is the only writer of data/), then the local calendar update. Replaced in tests by a fake runner.
_runner = _sync.refresh
_running: dict = {}              # the run this server started, while it runs


def busy_message(info: dict) -> str:
    """'Refresh already running (started 10:31 by server, button)': local New York time, owner and trigger."""
    t = _update._parse_iso(info.get("started_utc"))
    when = t.astimezone(_update.NY).strftime("%H:%M") if t else info.get("started_utc", "?")
    who = info.get("owner", "?") + (f", {info['trigger']}" if info.get("trigger") else "")
    return f"Refresh already running (started {when} by {who})"


def start_refresh(owner: str = "server", trigger: str = "start") -> dict:
    """Start one refresh in a background thread and return at once. With the lock held, nothing starts and the
    holder is returned (the button shows "Refresh already running (started <time> by <owner>)")."""
    try:
        held = _lock.acquire(owner, f"update ({trigger})", _update.Env().lock_path, trigger=trigger)
    except _lock.LockHeld as exc:
        return {"started": False, "lock": exc.info, "message": busy_message(exc.info)}
    now = _dt.datetime.now(_dt.timezone.utc)
    run_id = now.astimezone(_update.NY).strftime("%Y%m%d-%H%M%S-") + __import__("uuid").uuid4().hex[:4]
    _running.update({"run_id": run_id, "owner": owner, "trigger": trigger,
                     "started_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ")})

    def work():
        try:
            _runner(owner, lock_obj=held, on_line=lambda line: None, run_id=run_id, trigger=trigger)
        finally:
            held.release()
            _running.clear()

    _threading.Thread(target=work, name=f"refresh-{run_id}", daemon=True).start()
    return {"started": True, "run_id": run_id, "owner": owner, "trigger": trigger}


def _local_only(request: _Request) -> None:
    host = request.client.host if request.client else ""
    if host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise HTTPException(status_code=403, detail="local requests only")


@app.post("/api/update")
def update_start(request: _Request) -> dict:
    _local_only(request)
    started = start_refresh("server", "button")
    if not started["started"]:
        raise HTTPException(status_code=409, detail=started["message"])
    return started


@app.get("/api/update/status")
def update_status(request: _Request) -> dict:
    _local_only(request)
    last = _update.read_last() or {}
    info = _lock.read(_update.Env().lock_path)
    running = bool(_running) or (info is not None and not _lock.is_stale(info))
    return {"running": running, "this_server_run": dict(_running) or None, "lock": info,
            "busy_message": busy_message(info) if info else None,
            "run_id": last.get("run_id"), "owner": last.get("owner"), "trigger": last.get("trigger"),
            "started_utc": last.get("started_utc"),
            "finished_utc": last.get("finished_utc"), "exit_code": last.get("exit_code"),
            "lines": last.get("lines", []), "summary": last.get("summary", ""),
            "sources": [{"source": o["source"], "status": o["status"], "rows_added": o["rows_added"],
                         "rows_revised": o["rows_revised"], "last_date": o["last_date"], "reason": o["reason"]}
                        for o in last.get("outcomes", [])]}


@app.get("/api/curves/freshness")
def curves_freshness() -> dict:
    return {"sources": _update.freshness(), "business_days": "weekdays only; no holiday lists (decision 50)",
            "times": "expected dates follow each source's publication time, converted to New York time"}


# L2-6b (decision 65): breakevens and implied inflation, and the real curve on a date. Registered before
# /api/curves/{country}. Local only.

def _day_or_400(text: str | None, name: str):
    if not text:
        return None
    try:
        return _dt.date.fromisoformat(text)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"{name} must be YYYY-MM-DD") from None


# Decision 180 (brief b2, Part 3): the liquidity stores and the credit spreads, local only (git-ignored stores; the
# credit values stay on this machine's server, decision 179(3)).
@app.get("/api/curves/liquidity")
def curves_liquidity(request: _Request) -> dict:
    _local_only(request)
    from . import liquidity as _lq
    return _lq.view()


@app.get("/api/curves/credit")
def curves_credit(request: _Request) -> dict:
    _local_only(request)
    from . import credit as _cr
    return _cr.view()


@app.get("/api/curves/breakevens")
def curves_breakevens(request: _Request, country: str, tenors: str | None = None, start: str | None = _Query(None, alias="from"),
                      end: str | None = _Query(None, alias="to")) -> dict:
    _local_only(request)
    from . import curves_real as _cr
    if country not in _cr.BE_TENORS:
        raise HTTPException(status_code=404, detail=f"no breakevens for {country!r} (us, uk)")
    want = None
    if tenors:
        want = [t.strip().upper() if t.strip().upper().endswith("Y") else f"{t.strip()}Y" for t in tenors.split(",") if t.strip()]
    try:
        return _cr.breakevens(country, want, _day_or_400(start, "from"), _day_or_400(end, "to"))
    except cv.CurveError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except KeyError as exc:                                        # decision 212: a tenor the stored curve lacks
        raise HTTPException(status_code=404, detail=f"The {exc.args[0] if exc.args else 'chosen'} maturity is not "
                                                    "stored for this curve on this machine.") from None


@app.get("/api/curves/real/{country}")
def curves_real_on(request: _Request, country: str, date: str | None = None) -> dict:
    _local_only(request)
    from . import curves_real as _cr
    if country not in ("us", "uk"):
        raise HTTPException(status_code=404, detail=f"no real curve for {country!r} (us, uk)")
    try:
        return _cr.real_on(country, _day_or_400(date, "date"))
    except cv.CurveError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


# L2-7a (decisions 66(5), 67): slopes and steepener/flattener labels, computed on request from the stored curves
# (the comparison basis through the cached conversions). Local only; registered before /api/curves/{country}.

def _slope_args(spread: str, basis: str, countries: str | None):
    from . import curves_slopes as _cs
    if spread not in _cs.SPREADS:
        raise HTTPException(status_code=400, detail=f"spread must be one of {', '.join(_cs.SPREADS)}")
    if basis not in _cs.BASES:
        raise HTTPException(status_code=400, detail=f"basis must be one of {', '.join(_cs.BASES)}")
    want = ([c.strip().lower() for c in countries.split(",") if c.strip()] if countries
            else _cs.stored_countries())                   # France only where stored (decision 101(9))
    bad = [c for c in want if c not in _cs.COUNTRIES]
    if bad:
        raise HTTPException(status_code=404, detail=f"no slopes for {bad} ({', '.join(_cs.COUNTRIES)})")
    return _cs, want


@app.get("/api/curves/slopes")
def curves_slopes(request: _Request, spread: str = "2s10s", basis: str = "native", countries: str | None = None,
                  start: str | None = _Query(None, alias="from"), end: str | None = _Query(None, alias="to")) -> dict:
    _local_only(request)
    _cs, want = _slope_args(spread, basis, countries)
    try:
        return _cs.slopes(spread, basis, want, _day_or_400(start, "from"), _day_or_400(end, "to"), convert=_converted)
    except cv.CurveError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@app.get("/api/curves/slopes/labels")
def curves_slope_labels(request: _Request, spread: str = "2s10s", basis: str = "native", w: int = 20,
                        date: str | None = None, countries: str | None = None, d: float | None = None) -> dict:
    """`d` overrides the dead band (testing only; the page never sends it)."""
    _local_only(request)
    _cs, want = _slope_args(spread, basis, countries)
    if w not in _cs.WINDOWS:
        raise HTTPException(status_code=400, detail=f"w must be one of {_cs.WINDOWS}")
    try:
        return _cs.labels(spread, basis, w, _day_or_400(date, "date"), want, d, convert=_converted)
    except cv.CurveError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@app.get("/api/curves/slopes/between")
def curves_slopes_between(request: _Request, country: str, pair: str = "2s10s", basis: str = "native",
                          pairs: str = "") -> dict:
    """L2-8 step 5 (decision 87(2)): rows of the pinned-dates spread table for one country, pair and basis.
    `pairs` = "from:to,from:to,..." (YYYY-MM-DD); the page builds the pairs (consecutive dates plus first to last)
    and asks only for rows it has not cached."""
    _local_only(request)
    from . import curves_slopes as _cs2
    if country not in _cs2.COUNTRIES:
        raise HTTPException(status_code=404, detail=f"no slopes for {country!r}")
    if pair not in _cs2.SPREADS:
        raise HTTPException(status_code=400, detail=f"pair must be one of {list(_cs2.SPREADS)}")
    if basis not in _cs2.BASES:
        raise HTTPException(status_code=400, detail=f"basis must be one of {list(_cs2.BASES)}")
    rows = []
    for item in [x for x in pairs.split(",") if x.strip()]:
        try:
            a, b = (_dt.date.fromisoformat(v.strip()) for v in item.split(":"))
        except ValueError:
            raise HTTPException(status_code=400, detail=f"pairs must be YYYY-MM-DD:YYYY-MM-DD, got {item!r}") from None
        t0, t1 = min(a, b), max(a, b)
        try:
            rows.append(_cs2.between(country, pair, basis, t0, t1, convert=_converted))
        except cv.CurveError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
    if len(rows) > 12:
        raise HTTPException(status_code=400, detail="at most 12 pairs per request")
    return {"country": country, "pair": pair, "basis": basis, "pair_label": _cs2.SPREAD_LABEL[pair], "rows": rows,
            "pair_available": _cs2.has_tenor(country, pair, basis, convert=_converted),
            "basis_label": _cs2.NATIVE_BASIS[country] if basis == "native" else "zero-coupon, annual compounding (comparison)",
            "note": _cs2.NOTES.get((country, basis))}


@app.get("/api/curves/macro-compare")
def curves_macro_compare(request: _Request, a: str, b: str, indicator: str = "headline",
                         start: str | None = Query(None, alias="from"), end: str | None = Query(None, alias="to")) -> dict:
    """Decision 94(5), D5: the revised history of two countries for one indicator and the difference A - B (pp), on
    the periods both publish; a side MacroLab does not store answers "not stored" (never a fetch)."""
    _local_only(request)
    import re as _re
    from . import macro_compare as _mc
    for c in (a, b):
        if c not in _mc.COUNTRIES:
            raise HTTPException(status_code=404, detail=f"no macro comparison for {c!r}; one of {list(_mc.COUNTRIES)}")
    if indicator not in _mc.INDICATORS:
        raise HTTPException(status_code=400, detail=f"indicator must be one of {list(_mc.INDICATORS)}")
    if a == b:
        raise HTTPException(status_code=400, detail="choose two different countries")
    for v in (start, end):
        if v is not None and not _re.fullmatch(r"\d{4}-(\d{2}|Q[1-4])", v):
            raise HTTPException(status_code=400, detail=f"from/to must be YYYY-MM or YYYY-Qn, got {v!r}")
    return _mc.compare(a, b, indicator, start, end)


@app.get("/api/curves/{country}")
def curve_on(country: str, date: str | None = None) -> dict:
    df, meta = _curve(country)
    try:
        day = _dt.date.fromisoformat(date) if date else None
    except ValueError:
        raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD") from None
    try:
        actual = cv.nearest_on_or_before(df, day)
    except cv.CurveError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    row = df.loc[actual]
    points = [{"label": c, "years": cv.tenor_years(c), "value": float(row[c])} for c in df.columns if row[c] == row[c]]
    actual_s = actual.strftime("%Y-%m-%d")
    extra = {}
    if country == "ea" and cv.curve_path("ea_aaa").exists():    # item 16b: the AAA overlay on the curve's own date
        adf, ameta = _curve("ea_aaa")
        try:
            ad = cv.nearest_on_or_before(adf, actual.date())
            ar = adf.loc[ad]
            extra["aaa"] = {"date": ad.strftime("%Y-%m-%d"), "name": ameta.get("instrument"),
                            "points": [{"label": c, "years": cv.tenor_years(c), "value": float(ar[c])}
                                       for c in adf.columns if ar[c] == ar[c]]}
        except cv.CurveError:
            pass
    if country == "ea":                 # decision 105(2): the label is code; the stored meta corrects itself on its next write
        from . import curves_ea as _ea
        extra["date_note"] = _ea.DATE_NOTE
    return {**_meta_public(meta), **extra, "curve_type": cv.COUNTRIES[country].curve_type,
        "requested_date": date, "date": actual_s,
        "date_rule": ("as requested" if date in (None, actual_s) else
                      f"nearest earlier date with data: {actual_s} (requested {date})"),
        "points": points,
    }


@app.get("/api/curves/{country}/history")
def curve_history(country: str, tenor: str = "10") -> dict:
    df, meta = _curve(country)
    label = tenor if tenor in df.columns else None
    if label is None:
        try:
            years = float(tenor)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"unknown tenor {tenor!r}") from None
        label = next((c for c in df.columns if abs(cv.tenor_years(c) - years) < 1e-9), None)
    if label is None:
        raise HTTPException(status_code=404, detail=f"{country} has no {tenor}-year tenor; tenors: {list(df.columns)}")
    s = df[label].dropna()
    splice = None
    if country == "us":
        s, splice = _us_cmt.spliced(label, s)
    return {**_meta_public(meta), "tenor": label, "years": cv.tenor_years(label), "splice": splice,
            "maturities": _history_maturities(country, df), "gaps": history_gaps(s),
            "dates": [d.strftime("%Y-%m-%d") for d in s.index], "values": [float(v) for v in s.to_numpy()]}


HISTORY_YEARS = (1, 2, 5, 10, 20, 30)          # decision 145(1): the long-history maturities offered, where stored
HISTORY_GAP_DAYS = 31                          # a gap of more than a month is a break in the line (decision 22)
_HIST_CACHE: dict = {}


def history_gaps(s) -> list[dict]:
    """145(1): the breaks in a long history, more than a month without a value: [{"from", "to", "days"}]; never
    interpolated (decision 22)."""
    idx = s.index
    return [{"from": a.strftime("%Y-%m-%d"), "to": b.strftime("%Y-%m-%d"), "days": int((b - a).days)}
            for a, b in zip(idx[:-1], idx[1:]) if (b - a).days > HISTORY_GAP_DAYS]


def _history_maturities(country: str, df) -> list[dict]:
    """145(1): the maturities of HISTORY_YEARS a country's stored history holds, each with its first date (the US with
    the FRED H.15 splice, decision B4) and its gaps; a maturity not stored is left out."""
    key = (country, len(df), str(df.index[-1]) if len(df) else "")
    if key in _HIST_CACHE:
        return _HIST_CACHE[key]
    out = []
    for y in HISTORY_YEARS:
        col = next((c for c in df.columns if abs(cv.tenor_years(c) - y) < 1e-9), None)
        if col is None:
            continue
        s = df[col].dropna()
        if s.empty:
            continue
        if country == "us":
            s, _ = _us_cmt.spliced(col, s)
        out.append({"tenor": col, "years": y, "first": s.index[0].strftime("%Y-%m-%d"), "gaps": history_gaps(s)})
    for k in [k for k in _HIST_CACHE if k[0] == country]:
        del _HIST_CACHE[k]
    _HIST_CACHE[key] = out
    return out


# ---------------------------------------------------------------------------
# Release calendar, C-1 (decisions 47, 58, 59): Forex Factory weekly export, personal local use; stored weeks only,
# the page never fetches.

from fastapi import Query as _Query

from . import calendar as _cal


@app.get("/calendar", include_in_schema=False)
def calendar_page() -> _HTMLResponse:
    return page("calendar.html", "calendar")


@app.get("/api/auctions")
def auctions_list(request: _Request, country: str = "us", start: str | None = _Query(None, alias="from"),
                  end: str | None = _Query(None, alias="to"), status: str | None = None) -> dict:
    """Roadmap item 17, A-1 (decision 95(6)-(7)): stored US Treasury auctions, newest first, each with its units and
    the curve comparison (end-of-day par curve at the remaining maturity; never a tail). Local only; reads only
    data/auctions/ (git-ignored)."""
    _local_only(request)
    from . import auctions as _au
    if country not in ("us", "jp", "de"):
        raise HTTPException(status_code=404, detail=f"no auctions for {country!r}; 'us' (A-1), 'jp' (A-3) or 'de' (A-4)")
    if status is not None and status not in ("planned", "announced", "result"):
        raise HTTPException(status_code=400, detail="status must be planned, announced or result")
    for v in (start, end):
        if v is not None:
            try:
                _dt.date.fromisoformat(v)
            except ValueError:
                raise HTTPException(status_code=400, detail=f"from/to must be YYYY-MM-DD, got {v!r}") from None
    if country == "jp":
        return _auctions_jp(start, end, status)
    if country == "de":
        return _auctions_de(start, end, status)
    df = _au.load()
    meta_p = _au.AUCTION_DIR / "us.meta.json"
    import json as _json
    meta = _json.loads(meta_p.read_text(encoding="utf-8")) if meta_p.exists() else {}
    if df is None:
        return {"country": "us", "rows": [], "units": _au.UNITS, "stored": False,
                "note": "no auctions stored yet; the local refresh (source auctions_us) loads them"}
    if start:
        df = df[df["auction_date"] >= start]
    if end:
        df = df[df["auction_date"] <= end]
    if status:
        df = df[df["status"] == status]
    nominal = _curve("us")[0] if cv.curve_path("us").exists() else None
    real_p = cv.curve_path("us_real")
    real = _curve_cached("us_real", real_p.stat().st_mtime)[0] if real_p.exists() else None
    rows = []
    for r in df.to_dict("records"):
        rows.append({**r, "curve_comparison": _au.compare(r, nominal, real)})
    return {"country": "us", "stored": True, "rows": rows, "units": _au.UNITS,
            "source": meta.get("source"), "latest_result_date": meta.get("latest_result_date"),
            "bid_to_cover_note": meta.get("bid_to_cover_note"), "time_zone": meta.get("time_zone"),
            "first_record_date": meta.get("first_record_date"), "last_record_date": meta.get("last_record_date")}


def _auctions_jp(start: str | None, end: str | None, status: str | None) -> dict:
    """Decision 98 (A-3): stored Japanese auctions with units and the curve comparison (MoF JGB curve)."""
    import json as _json
    from . import auctions as _au, auctions_jp as _aj
    df = _aj.load()
    meta_p = _au.AUCTION_DIR / "jp.meta.json"
    meta = _json.loads(meta_p.read_text(encoding="utf-8")) if meta_p.exists() else {}
    if df is None:
        return {"country": "jp", "rows": [], "units": _aj.UNITS, "stored": False, "credit": _aj.CREDIT,
                "note": "no Japanese auctions stored yet; the local refresh (source auctions_jp) loads them"}
    full = df
    if start:
        df = df[df["auction_date"] >= start]
    if end:
        df = df[df["auction_date"] <= end]
    if status:
        df = df[df["status"] == status]
    jp_p = cv.curve_path("jp")
    curve = _curve_cached("jp", jp_p.stat().st_mtime)[0] if jp_p.exists() else None
    rows = [{**r, "reopening": "Yes" if _aj.reopening_of(r, full) else "", "curve_comparison": _aj.compare(r, curve, full)}
            for r in df.to_dict("records")]
    return {"country": "jp", "stored": True, "rows": rows, "units": _aj.UNITS, "credit": _aj.CREDIT,
            "yield_convention": _aj.YIELD_CONVENTION, "time_note": _aj.TIME_NOTE,
            "latest_result_date": meta.get("latest_result_date")}


def _auctions_de(start: str | None, end: str | None, status: str | None) -> dict:
    """Decision 100 (A-4): stored German auctions with units and the curve comparison (Bundesbank zero curve)."""
    import json as _json
    from . import auctions as _au, auctions_de as _ad
    df = _ad.load()
    meta_p = _au.AUCTION_DIR / "de.meta.json"
    meta = _json.loads(meta_p.read_text(encoding="utf-8")) if meta_p.exists() else {}
    if df is None:
        return {"country": "de", "rows": [], "units": _ad.UNITS, "stored": False, "credit": _ad.CREDIT,
                "note": "no German auctions stored yet; the local refresh (source auctions_de) loads them"}
    if start:
        df = df[df["auction_date"] >= start]
    if end:
        df = df[df["auction_date"] <= end]
    if status:
        df = df[df["status"] == status]
    de_p = cv.curve_path("de")
    curve = _curve_cached("de", de_p.stat().st_mtime)[0] if de_p.exists() else None
    aaa = _curve("ea_aaa")[0] if cv.curve_path("ea_aaa").exists() else None     # item 16b: Bubills vs ECB AAA
    rows = [{**r, "bid_deadline_note": _ad.deadline_note(r), "curve_comparison": _ad.compare(r, curve, aaa)}
            for r in df.to_dict("records")]                          # 106(1): from the join result, at read time
    return {"country": "de", "stored": True, "rows": rows, "units": _ad.UNITS, "credit": _ad.CREDIT,
            "amount_unit": "million euros", "latest_result_date": meta.get("latest_result_date"),
            "history": meta.get("history")}


@app.get("/api/calendar/strip")
def calendar_strip(request: _Request, currency: list[str] | None = _Query(None)) -> dict:
    _local_only(request)
    out = _cal.strip_view(currency)
    out["catch_up_started"] = _cw.maybe_catch_up()               # decision 110 A5 (/curves loads)
    return out


# Decision 110: Forex Factory actuals. The button reads the page only (never the update engine); the watch runs in
# this process (started by `serve`); the watched currencies come from the page.
from . import calendar_page as _cp
from . import calendar_watch as _cw


@app.post("/api/calendar/refresh-actuals")
def calendar_refresh_actuals(request: _Request) -> dict:
    _local_only(request)
    return _cp.read_page_actuals("button")


@app.get("/api/calendar/watch")
def calendar_watch(request: _Request) -> dict:
    _local_only(request)
    return _cw.WATCH.status()


@app.post("/api/calendar/watch-currencies")
def calendar_watch_currencies(request: _Request, body: dict = Body(default_factory=dict)) -> dict:
    _local_only(request)
    try:
        cur = _cw.set_currencies(body.get("currencies"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"currencies": cur}


@app.get("/api/calendar/weeks")
def calendar_weeks(request: _Request) -> dict:
    _local_only(request)
    return {"weeks": _cal.weeks(), "current_week": _cal.current_week(), "credit": _cal.CREDIT}


@app.get("/api/calendar")
def calendar_week(request: _Request, week: str | None = None) -> dict:
    _local_only(request)
    if week is not None:
        try:
            d = _dt.date.fromisoformat(week)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"week {week!r} is not YYYY-MM-DD") from None
        if d.weekday() != 6:
            raise HTTPException(status_code=400, detail=f"week {week!r} is not a Sunday (weeks run Sunday to Saturday)")
    out = _cal.week_view(week)
    out["catch_up_started"] = _cw.maybe_catch_up() if out["week"] == _cal.current_week() else False   # 110 A5
    return out


# ---------------------------------------------------------------------------
# Lab 3, L3-1 (decision 116): the book, VaR and expected shortfall, the regime monitor (the hypothetical book only since
# AI Systems register 13.58).
# Local only. Query: window (trading days), freq (daily|weekly), cl (exclude CL 20-21 Apr 2020; default true),
# excl (repeatable: start,end,scope,label), lookback, rank.
# ---------------------------------------------------------------------------

from . import regime as _regime
from . import risk as _risk


def _risk_args(window: int, freq: str, cl: bool, excl: list[str] | None,
               date_from: str | None = None, date_to: str | None = None) -> dict:
    """The page's settings; 132(4): `from` (and optionally `to`), YYYY-MM-DD, give a date-range window instead of the
    last `window` trading days."""
    try:
        ranges = [_risk.parse_exclusion(x) for x in (excl or [])]
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    if freq not in _risk.FREQS:
        raise HTTPException(status_code=400, detail=f"freq {freq!r} is not daily or weekly")
    if window < 2 or window > 20000:
        raise HTTPException(status_code=400, detail="window must be between 2 and 20000 trading days")
    w = window
    if date_from or date_to:
        try:
            start = _dt.date.fromisoformat(date_from) if date_from else None
            end = _dt.date.fromisoformat(date_to) if date_to else None
        except ValueError:
            raise HTTPException(status_code=400, detail="from and to are dates, YYYY-MM-DD") from None
        try:
            # `to` alone (decision 147): the last `window` trading days ending on `to` (risk.Window's own definition),
            # so a stored-data test pins its window to the dates it was written for.
            w = _risk.as_window(_risk.Window(days=None, start=start, end=end) if start is not None
                                else _risk.Window(days=window, end=end))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"window": w, "freq": freq, "exclude_cl": cl, "ranges": ranges}


@app.get("/api/factors/book")
def factors_book(request: _Request, window: int = _risk.DEFAULT_WINDOW, freq: str = "daily", cl: bool = True,
                 excl: list[str] | None = _Query(None),
                 date_from: str | None = _Query(None, alias="from"), date_to: str | None = _Query(None, alias="to"),
                 hyp: list[str] | None = _Query(None), hacct: float | None = None, frac: bool = False,
                 blume: bool = False, part: float = 20.0, model: str | None = None) -> dict:
    """The Book and Risk sections on the hypothetical book (`hyp`, `hacct`); none without rows (register 13.58).
    198(3): the book's measures (`blume` the Blume-adjusted beta, `part` the participation rate in %); `frac` allows
    fractional shares."""
    _local_only(request)
    from . import book_measures as _bm
    with _risk_model(model, _held(hyp), frac) as rmod:
        a = _risk_args(window, freq, cl, excl, date_from, date_to)
        try:
            out = _risk.book_response(**a, hyp_items=hyp, hyp_account=hacct)
            if out.get("book"):
                fam = out["book"]["family_notionals_usd"]
                out["measures"] = _bm.measures(fam, hacct, blume, part / 100)
                out["asynchrony"] = _episodes.asynchrony(fam, a["freq"])                  # 198(4)(3)
                out["model_based"] = _model_based(out, fam, a, hacct)                     # 198(4)(2)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        out["risk_model"] = {"key": rmod.key, "name": rmod.name}
    out["data"] = _risk.data_report()
    out["export_status"] = _risk.fi.export_status(base=_risk.FUTURES_DIR)          # 142(2)
    return out


@app.get("/api/factors/export-status")
def factors_export_status(request: _Request) -> dict:
    """142(2): the weekly export reminder (current, due or overdue), for /factors and the home page's Lab 3 tile."""
    _local_only(request)
    return _risk.fi.export_status(base=_risk.FUTURES_DIR)


@app.get("/api/factors/var")
def factors_var(request: _Request, window: int = _risk.DEFAULT_WINDOW, freq: str = "daily", cl: bool = True,
                excl: list[str] | None = _Query(None),
                 date_from: str | None = _Query(None, alias="from"), date_to: str | None = _Query(None, alias="to"),
                hyp: list[str] | None = _Query(None), hacct: float | None = None, frac: bool = False,
                model: str | None = None) -> dict:
    """151(7)(e): `hyp` (and `hacct`) run VaR and ES on the hypothetical book, as Stress and Book exposure do."""
    _local_only(request)
    with _risk_model(model, _held(hyp), frac):
        a = _risk_args(window, freq, cl, excl, date_from, date_to)
        try:
            out = _risk.var_response(**a, hyp_items=hyp, hyp_account=hacct)
            fam = out.get("notionals_usd") or (_exposure.holdings(hyp, hacct)["notionals_usd"] if hyp else {})
            if fam:
                out["asynchrony"] = _episodes.asynchrony(fam, a["freq"])
                out["model_based"] = _model_based(out, fam, a, hacct)
            return out
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None


from . import episodes as _episodes


def _model_based(out: dict, fam: dict, a: dict, hacct: float | None) -> dict | None:
    """198(4)(2): when the window rule blocks the book's historical figures for a short-history holding, the
    model-based figures from the active risk model's variance split; None otherwise."""
    s = out.get("settings") or {}
    if not s.get("book_blocked"):
        return None
    short = [x for x in (s.get("excluded_series") or []) if x["key"] in fam]
    try:
        return _episodes.model_based(fam, a["window"], a["freq"], a["exclude_cl"], a["ranges"], None, short, hacct)
    except (_episodes.EpisodeError, _exposure.ExposureError, ValueError) as exc:
        return {"label": None, "message": str(exc)}


@app.get("/api/factors/episodes")
def factors_episodes(request: _Request, hyp: list[str] | None = _Query(None), hacct: float | None = None,
                     window: int = _risk.DEFAULT_WINDOW, cl: bool = True, excl: list[str] | None = _Query(None),
                     date_from: str | None = _Query(None, alias="from"), date_to: str | None = _Query(None, alias="to"),
                     efrom: str | None = None, eto: str | None = None, fs: str | None = None,
                     rows: str | None = None, model: str | None = None, frac: bool = False) -> dict:
    """198(5): today's book held through past episodes: factor replay (the book's exposure column on the chosen model
    applied to the factors' daily moves) and direct replay (the holdings' own returns where every one covers the
    episode). `efrom`, `eto`: a custom episode."""
    _local_only(request)
    a = _risk_args(window, "daily", cl, excl, date_from, date_to)
    with _risk_model(model, _held(hyp), frac, fs=fs):
        try:
            h = _exposure.holdings(hyp, hacct)
            custom = (efrom, eto) if efrom and eto else None
            return _episodes.replay(h["notionals_usd"], a["window"], a["exclude_cl"], a["ranges"],
                                    use=_factor_use(fs, rows), custom=custom)
        except (_episodes.EpisodeError, _exposure.ExposureError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None


@app.get("/api/factors/regime")
def factors_regime(request: _Request, lookback: int = _regime.DEFAULT_LOOKBACK, rank: str = _regime.DEFAULT_RANK,
                   window: int = _risk.DEFAULT_WINDOW, freq: str = "daily", cl: bool = True,
                   excl: list[str] | None = _Query(None),
                 date_from: str | None = _Query(None, alias="from"), date_to: str | None = _Query(None, alias="to"), series: list[str] | None = _Query(None),
                   matrix: str = "corr", asof: str | None = None, rfrom: str | None = None, rto: str | None = None,
                   hfrom: str | None = None, hto: str | None = None, pair: str | None = None) -> dict:
    """134(4): the reading (`lookback` days to `asof`, or `rfrom`–`rto`) and the ranking span (`rank`: a preset, full,
    c<N><d|m|y> in calendar time, or `range` with `hfrom`–`hto`)."""
    _local_only(request)
    a = _risk_args(window, freq, cl, excl, date_from, date_to)
    # 118(5): `series` repeatable (absent = all 13; `series=none` = none ticked); `matrix` corr or cov.
    chosen = None if not series else ([] if series == ["none"] else [x for s in series for x in s.split(",") if x])
    try:
        return _regime.monitor(lookback, rank, a["window"], a["freq"], a["exclude_cl"], a["ranges"],
                               series=chosen, matrix=matrix, asof=asof, rfrom=rfrom, rto=rto, hfrom=hfrom, hto=hto,
                               pair=[x for x in (pair or "").split(",") if x] or None)      # 172(3)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


from . import exposure as _exposure
from . import stress as _stress


def _factor_use(fs: str | None, rows: str | None = None):
    """136(2): the page-level factor set, `fs=equity,dollar,…` (absent = all seven); 138(6): `rows=all` (absent =
    shared), carried with the factor set (`factor_set.Model`)."""
    if fs is None and rows is None:
        return None
    try:
        return _exposure.fs.normalise_use(fs, rows or "shared")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


from . import risk_models as _rm
import contextlib as _contextlib


def _held(hyp: list[str] | None, *series: str | None) -> list[str]:
    """198(1): the instruments of a request (the hypothetical rows' series and any named series), for the default model
    and the Market + sector model's legs."""
    out = []
    try:
        rows = _exposure.parse_rows(hyp)
    except _exposure.ExposureError:
        rows = []
    from . import book_measures as _bm
    for r in rows:
        try:
            out.append(_exposure.fc.contract(r["code"])["family"])
        except Exception:
            out.append(_bm.resolve(r["code"]) or r["code"])
    out += [_bm.resolve(s) or s for s in series if s]
    return list(dict.fromkeys(out))


@_contextlib.contextmanager
def _risk_model(model: str | None, held: list[str], frac: bool = False, fs: str | None = None):
    """198(1): run a route under its risk model (`model`, default Macro without a stock, Carhart 4 with one); 198(2)(2):
    `frac` allows fractional shares."""
    from . import book_measures as _bm
    key = model or _rm.default_for(held)
    legs = [x for x in (fs or "").split(",") if x.startswith("ind_")]       # the factor set's industry legs
    try:
        m = _rm.get(key, held, legs)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    token = _bm.FRACTIONAL.set(bool(frac))
    try:
        with _exposure.fs.using(m):
            yield m
    finally:
        _bm.FRACTIONAL.reset(token)


@app.get("/api/factors/named-book")
def factors_named_book(request: _Request, book: str) -> dict:
    """198(2)(4): a saved book opened by identifier; its rows matched again now (never from the keys stored at save
    time), the rows that no longer match listed with links to import them."""
    _local_only(request)
    from . import imports as _im
    p = _im.books_dir() / f"{(book or '').strip().lower()}.json"
    if not _im.ID_RE.match((book or "").strip().lower()) or not p.exists():
        raise HTTPException(status_code=404, detail=f"No saved book named {book!r}.")
    import json as _json
    b = _json.loads(p.read_text(encoding="utf-8"))
    rows = [{**r, **_im._match(r["identifier"])} for r in b["rows"]]
    for r in rows:
        r["matched"] = r["key"] is not None
    fresh = {**b, "rows": rows}
    ok, wait = _im.risk_rows(fresh)
    return {"id": b["id"], "name": b["name"], "saved_utc": b["saved_utc"], "hyp": ok, "rows": len(rows),
            "waiting": [{"identifier": i, "import": "/import", "equity_lab": "/research/equities"} for i in wait],
            "books": [{"id": x["id"], "name": x["name"]} for x in _im.books()]}


@app.get("/api/factors/books")
def factors_books(request: _Request) -> dict:
    """198(2)(4): the book picker's list."""
    _local_only(request)
    from . import imports as _im
    return {"books": [{"id": x["id"], "name": x["name"], "rows": x["rows"]} for x in _im.books()]}


@app.get("/api/factors/series")
def factors_series(request: _Request, model: str | None = None, hyp: list[str] | None = _Query(None)) -> dict:
    """119(5): the instrument picker: the 12 families, DXY and the instruments imported with import-instrument.
    198(1): the active risk model's factors and method, and every model with its availability."""
    _local_only(request)
    held = _held(hyp)
    with _risk_model(model, held) as m:
        return {"series": _exposure.series_list(), "factors": list(_exposure.fs.FACTORS),
                "factor_method": _exposure.fs.methodology(),
                "model": {"key": m.key, "name": m.name, "missing": m.missing, "est_end": m.est_end,
                          "notes": list(m.notes or []), "presets": dict(_stress.STRESS_PRESETS)},
                "models": _rm.listing(held), "default_model": _rm.default_for(held), "out_of_scope": _rm.OUT_OF_SCOPE,
                "contracts": {k: {**{x: v[x] for x in ("family", "multiplier", "unit", "status", "source")},
                                  "size": "micro" if k != v["family"] else "full"}       # 128 B1: read from the table
                              for k, v in _exposure.fc.CONTRACTS.items()}}


@app.get("/api/factors/exposure")
def factors_exposure(request: _Request, series: str = "ES", window: int = _risk.DEFAULT_WINDOW, freq: str = "daily",
                     cl: bool = True, excl: list[str] | None = _Query(None),
                 date_from: str | None = _Query(None, alias="from"), date_to: str | None = _Query(None, alias="to"),
                     fs: str | None = None, av: str | None = None, rows: str | None = None,
                     model: str | None = None) -> dict:
    """119(4): one instrument on the factor set (Lab 1's engine, Newey-West, VIF), with its notes. 136: `fs` the chosen
    factors; `av` the added-variable regressor (default: the largest |t|); the sums of squares and the chart points."""
    _local_only(request)
    a = _risk_args(window, freq, cl, excl, date_from, date_to)
    with _risk_model(model, _held(None, series), fs=fs):
        use = _factor_use(fs, rows)
        try:
            return _exposure.public(_exposure.regress(series, a["window"], a["freq"], a["exclude_cl"], a["ranges"],
                                                      use=use, av=av))
        except (_exposure.ExposureError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None


# Decision 183 (brief l3-rolling): rolling factor betas for one instrument or the hypothetical book. Local only.
@app.get("/api/factors/rolling-betas")
def factors_rolling_betas(request: _Request, series: str | None = None, hyp: list[str] | None = _Query(None),
                          freq: str = "daily", window: int = 126, cl: bool = True, excl: list[str] | None = _Query(None),
                          fs: str | None = None, use: str | None = None, rows: str | None = None,
                          model: str | None = None, frac: bool = False) -> dict:
    """Each window's fit is the Regression model (exposures) section's on that window; `fs` (or `use`) the factor set,
    `rows` its rows option; `hyp` rows for the hypothetical book (its Book exposure column at each window end)."""
    _local_only(request)
    from . import rolling_betas as _rb
    a = _risk_args(_risk.DEFAULT_WINDOW, freq, cl, excl, None, None)
    with _risk_model(model, _held(hyp, None if hyp else (series or "NQ")), frac, fs=fs or use):
        chosen = _factor_use(fs or use, rows)
        try:
            if hyp:
                h = _exposure.holdings(hyp, None)
                return _rb.book(h["notionals_usd"], a["freq"], window, chosen, a["exclude_cl"], a["ranges"])
            return _rb.instrument(series or "NQ", a["freq"], window, chosen, a["exclude_cl"], a["ranges"])
        except (_rb.RollingError, _exposure.ExposureError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None


@app.get("/api/factors/book-exposure")
def factors_book_exposure(request: _Request, window: int = _risk.DEFAULT_WINDOW, freq: str = "daily", cl: bool = True,
                          excl: list[str] | None = _Query(None),
                 date_from: str | None = _Query(None, alias="from"), date_to: str | None = _Query(None, alias="to"), hyp: list[str] | None = _Query(None),
                          hacct: float | None = None, acct: float | None = None,
                          fs: str | None = None, rows: str | None = None, model: str | None = None,
                          frac: bool = False) -> dict:
    """119(6): b_k = Σ n_i β_ik (USD per unit) and the variance split, for the hypothetical book. 135(4): `acct`, the
    page-level "Account value for % figures", replaces the hypothetical account value for the factor-exposure bars (as
    for the Stress results); Book, Risk and VaR keep the hypothetical account value."""
    _local_only(request)
    a = _risk_args(window, freq, cl, excl, date_from, date_to)
    if acct is not None and acct <= 0:
        raise HTTPException(status_code=400, detail="the account value must be positive")
    with _risk_model(model, _held(hyp), frac, fs=fs):
        try:
            h = _exposure.holdings(hyp, hacct)
            denom, label = _stress.denominator_for(h, acct)
            out = _exposure.book_exposure(h["notionals_usd"], a["window"], a["freq"], a["exclude_cl"], a["ranges"],
                                          denominator=denom, denominator_label=label, use=_factor_use(fs, rows))
        except (_exposure.ExposureError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
    msg = h["message"] if not h["notionals_usd"] else ""
    # 145(4): the account value used, with its source, and the gross exposure per factor family
    source = "entered" if acct else ("hypothetical" if h["source"] == "hypothetical" else None)
    return {**out, "holdings": {k: h[k] for k in ("source", "label", "rows", "notionals_usd", "message", "book")},
            "account": {"usd": denom, "label": label, "source": source},
            "gross": _exposure.gross_exposure(h["notionals_usd"], denom), "message": msg}


@app.get("/api/factors/stress")
def factors_stress(request: _Request, mode: int = 1, factor: str | None = None, shock: float | None = None,
                   shocks: str | None = None,
                   m: float = 1.5, lam: float = 0.5, rho: float = 0.8, hyp: list[str] | None = _Query(None),
                   hacct: float | None = None, acct: float | None = None, window: int = _risk.DEFAULT_WINDOW,
                   freq: str = "daily", cl: bool = True, excl: list[str] | None = _Query(None),
                 date_from: str | None = _Query(None, alias="from"), date_to: str | None = _Query(None, alias="to"),
                   fs: str | None = None, rows: str | None = None, model: str | None = None,
                   frac: bool = False) -> dict:
    """119(7), (9): the three stress modes on the hypothetical book, in USD and in % of a stated account value;
    labelled scenario, not a forecast."""
    _local_only(request)
    a = _risk_args(window, freq, cl, excl, date_from, date_to)
    with _risk_model(model, _held(hyp), frac, fs=fs):
        factor = factor or next(iter(_stress.STRESS_PRESETS))
        try:
            return _stress.response(mode, factor, shock, m, lam, rho, hyp, hacct, acct, a["window"], a["freq"],
                                    a["exclude_cl"], a["ranges"], shocks=shocks, use=_factor_use(fs, rows))
        except (_stress.StressError, _exposure.ExposureError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None


from . import geometry as _geometry
from . import cta_trend as _cta


@app.get("/api/factors/cta-trend")
def factors_cta_trend(request: _Request) -> dict:
    """154(3): the CTA trend-state monitor on daily rows (families, sectors, the factor's summary), on the default
    sample; the page's window and exclusions do not change it."""
    _local_only(request)
    return _cta.monitor()


@app.get("/api/factors/tsmom")
def factors_tsmom(request: _Request, window: int = _risk.DEFAULT_WINDOW, freq: str = "daily", cl: bool = True,
                  excl: list[str] | None = _Query(None),
                  date_from: str | None = _Query(None, alias="from"), date_to: str | None = _Query(None, alias="to"),
                  k: str | None = None, vol: str | None = None, com: str | None = None, warmup: str | None = None,
                  weighting: str | None = None, families: str | None = None) -> dict:
    """154(4), 154(5): the 12-futures TSMOM factor and its sectors over the page's window and frequency, with the
    window's statistics. The factor is built on the default sample (`cl` and `excl` are echoed, not applied).
    207(1): k, vol (%), com, warmup, weighting and families rebuild it on the fly (nothing written); with every one at
    its default the stored factor is served."""
    _local_only(request)
    a = _risk_args(window, freq, cl, excl, date_from, date_to)
    try:
        c = _cta.construction({"k": k, "vol": vol, "com": com, "warmup": warmup, "weighting": weighting,
                               "families": families})
    except _cta.TrendSettingsError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    stored = _cta.read()
    if stored is None:
        return {"available": False, "message": "No TSMOM factor stored yet: run import-futures --rebuild-tsmom",
                "parameters": _cta.params()}
    diff = _cta.changed(c)
    data = {**_cta.build_with(c), "meta": stored["meta"]} if diff else stored
    w = _risk.as_window(a["window"])
    out = _cta.windowed(data, w.days or _risk.DEFAULT_WINDOW, a["freq"], w.start, w.end)
    first = _dt.date.fromisoformat(out["dates"][0]) if out["dates"] else None
    last = _dt.date.fromisoformat(out["dates"][-1]) if out["dates"] else None
    construction = {"settings": {**c, "vol_pct": c["vol"] * 100}, "defaults": _cta.CONSTRUCTION_DEFAULTS,
                    "limits": _cta.CONSTRUCTION_LIMITS, "labels": _cta.CONSTRUCTION_LABELS,
                    "weightings": _cta.WEIGHTINGS, "families_all": _cta.FAMILIES, "sectors_all": _cta.SECTORS,
                    "changed": diff, "rebuilt": bool(diff), "sectors_empty": data.get("sectors_empty", []),
                    "paper_note": _cta.PAPER_NOTE,
                    "aqr": _cta.aqr_correlation(data, first, last) if first and last else None}
    return {"available": True, **out, "construction": construction, "parameters": _cta.params(), "meta": data["meta"],
            "start": data.get("start"), "start_rule": data.get("start_rule"), "headline": _cta.HEADLINE_NOTE,
            "series_labels": _cta.SERIES_LABELS, "stat_labels": _cta.STAT_LABELS,
            "api_names": {"TSMOM": "tsmom (headline)", "TSMOM_IE": "tsmom_instrument_equal (variant)"},
            "settings": {"window": w.days, "from": w.start.isoformat() if w.start else None,
                         "to": w.end.isoformat() if w.end else None, "freq": a["freq"],
                         "sample": "default (the factor is not rebuilt for the page's exclusions)",
                         "cl_echo": cl, "excl_echo": excl or []},
            "notes": [_cta.HEADLINE_NOTE, f"the factor starts {data.get('start')}: {_cta.START_RULE}", _cta.NOT_AQR, _cta.SAMPLE_NOTE, _cta.ANN_NOTE]}


@app.get("/api/factors/geometry")
def factors_geometry(request: _Request, view: str = "compass", f1: str | None = None, f2: str | None = None,
                     series: str = "ZN", a: str = "ES", b: str = "ZN", c: str = "CL",
                     hyp: list[str] | None = _Query(None), hacct: float | None = None, acct: float | None = None,
                     window: int = _risk.DEFAULT_WINDOW, freq: str = "daily", cl: bool = True,
                     excl: list[str] | None = _Query(None),
                 date_from: str | None = _Query(None, alias="from"), date_to: str | None = _Query(None, alias="to"), scale: str = "cov",
                      inst: str | None = None, fs: str | None = None, rows: str | None = None,
                      model: str | None = None, frac: bool = False) -> dict:
    """121(4): the geometry views' data (compass, plane, bowl, ellipsoid); the page draws them. `scale` (122(4)(c)):
    the ellipsoid on the covariance (default) or the correlation matrix."""
    _local_only(request)
    q = _risk_args(window, freq, cl, excl, date_from, date_to)
    with _risk_model(model, _held(hyp, series), frac, fs=fs) as rmod:
        keys = list(rmod.keys)
        f1 = f1 or ("equity" if rmod.is_macro else keys[0])
        f2 = f2 or ("real_yield" if rmod.is_macro else (keys[1] if len(keys) > 1 else "none"))
        try:
            return _geometry.response(view, f1, f2, series, a, b, c, hyp, hacct, acct, q["window"], q["freq"],
                                      q["exclude_cl"], q["ranges"], scale=scale,
                                      instruments=None if inst is None else [x for x in inst.split(",") if x],
                                      use=_factor_use(fs, rows))
        except (_geometry.GeometryError, _exposure.ExposureError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None


# ---------------------------------------------------------------------------
# Decision 191: Lab 6, the Equity Lab (/research/equities)
# ---------------------------------------------------------------------------

from . import equities as _eq

_EQ_PENDING: dict[str, dict] = {}        # previews held for the confirming POST (this server's memory only)
_EQ_PENDING_MAX = 1100          # 210(4): a holdings file's unknown tickers fetched as a lot


def _eq_hold(key: str, value: dict) -> None:
    _EQ_PENDING[key] = value
    while len(_EQ_PENDING) > _EQ_PENDING_MAX:
        _EQ_PENDING.pop(next(iter(_EQ_PENDING)))


@app.get("/research/equities", include_in_schema=False)
def equities_page() -> _HTMLResponse:
    """191(1.1): Lab 6, the Equity Lab: the library and a stock's analysis."""
    return page("equities.html", "research")


@app.get("/api/equities/library")
def equities_library(request: _Request) -> dict:
    """191(3): the library table (no performance column), the commit line, the industry ETFs."""
    _local_only(request)
    from . import factors as _fx
    return {"columns": list(_eq.COLUMNS), "rows": _eq.rows(), "commit": _eq.library_changed(),
            "industries": [{"id": e.upper(), "name": _fx.FACTORS[e].name} for e in _fx.INDUSTRY_ETFS],
            "sources": _eq.SOURCE_LABEL}


@app.post("/api/equities/tickers")
def equities_tickers(request: _Request, body: dict = Body(default_factory=dict)) -> dict:
    """191(2.1): a preview of one ticker or many (Yahoo); nothing is written until /api/equities/tickers/confirm."""
    _local_only(request)
    try:
        tickers = _eq.parse_tickers(body.get("tickers", ""))
    except _eq.EquityError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    out = []
    for p in _eq.preview_yahoo(tickers):
        h = p.pop("_history", None)
        if h is not None:
            _eq_hold(f"yahoo:{p['ticker']}", {"history": h})
        out.append(p)
    return {"previews": out}


@app.post("/api/equities/tickers/confirm")
def equities_tickers_confirm(request: _Request, body: dict = Body(default_factory=dict)) -> dict:
    _eq_write_guard(request)
    done, refused = [], []
    for t in body.get("tickers") or []:
        try:
            t = _eq.norm_ticker(t)
            held = _EQ_PENDING.get(f"yahoo:{t}")
            if held is None:
                raise _eq.EquityError(f"{t}: preview it first")
            done.append(_eq.add_yahoo(held["history"], replace=bool(body.get("replace"))))
            _EQ_PENDING.pop(f"yahoo:{t}", None)
        except _eq.EquityError as exc:
            refused.append({"ticker": t, "reason": str(exc)})
    return {"added": done, "refused": refused, "commit": _eq.library_changed()}


def _eq_write_guard(request: _Request) -> None:
    """192(0)(c): every Equity Lab write route (upload, its confirm, add by ticker, edit) is local only and needs the Host
    header exactly 127.0.0.1:<port>; otherwise 403. One helper, so the routes cannot drift apart."""
    _local_only(request)
    port = request.url.port or 8000
    if request.headers.get("host") != f"127.0.0.1:{port}":
        raise HTTPException(status_code=403, detail=f"the Host header must be exactly 127.0.0.1:{port}")


async def _eq_body(request: _Request) -> bytes:
    """191(2.2): text/csv only (no multipart), Host exactly 127.0.0.1:<port>, read in chunks and refused past 5 MB."""
    _local_only(request)
    ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if ctype != "text/csv":
        raise HTTPException(status_code=415, detail="send the file as Content-Type: text/csv")
    _eq_write_guard(request)
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > _eq.UPLOAD_MAX:
            raise HTTPException(status_code=413, detail="the file is larger than 5 MB")
    return bytes(data)


@app.post("/api/equities/upload")
async def equities_upload(request: _Request, name: str) -> dict:
    """191(2.2): the TradingView file's preview (import-stock's rules); nothing is written."""
    data = await _eq_body(request)
    try:
        p = _eq.preview_upload(data, name)
    except _eq.EquityError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    _eq_hold(f"file:{p['sha256']}", {"data": data, "name": p["file"]})
    return p


@app.post("/api/equities/upload/confirm")
def equities_upload_confirm(request: _Request, body: dict = Body(default_factory=dict)) -> dict:
    """191(2.2): the confirmed file: the raw copy, the import, the library entry and the Drive copy."""
    _eq_write_guard(request)
    held = _EQ_PENDING.get(f"file:{body.get('sha256')}")
    if held is None:
        raise HTTPException(status_code=400, detail="preview the file first")
    try:
        out = _eq.confirm_upload(held["data"], held["name"], body.get("exchange") or "", body.get("ticker") or "",
                                 body.get("basis") or "total", body.get("name") or None, bool(body.get("replace")))
    except _eq.EquityError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    _EQ_PENDING.pop(f"file:{body.get('sha256')}", None)
    return {**out, "commit": _eq.library_changed()}


@app.post("/api/equities/edit")
def equities_edit(request: _Request, body: dict = Body(default_factory=dict)) -> dict:
    """191(3.2): add or remove a tag, set the industry ETF, or delete (the raw file is kept)."""
    _eq_write_guard(request)
    try:
        out = _eq.edit(body.get("tickers") or [], body.get("action") or "", body.get("value"))
    except _eq.EquityError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {**out, "commit": _eq.library_changed()}


@app.get("/api/equities/{ticker}/analysis")
def equities_analysis(request: _Request, ticker: str, view: str = "daily", window: str = "full", model: str = "one",
                      factors: str | None = None, dimson: bool | None = None, av: str | None = None,
                      start: str | None = Query(None, alias="from"), end: str | None = Query(None, alias="to"),
                      roll: int | None = None, off: str | None = None) -> dict:
    """191(4): the Fund Lab's regression on the stock, with its industry leg (from the library) and liquidity line;
    192: `off`, the unticked factors."""
    _local_only(request)
    ids = [f for f in (factors or "").split(",") if f] or None
    try:
        return _eq.analysis(ticker, view, window, model, ids, dimson, av, start, end, roll,
                            off=[f for f in (off or "").split(",") if f] or None)
    except rg.CollinearError as exc:
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=400, content={"detail": str(exc), "columns": exc.columns, "rank": exc.rank,
                                                      "k": exc.k})
    except (_eq.EquityError, rg.RegressionError, ts.TearsheetError, sr.SeriesError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


# ---------------------------------------------------------------------------
# Decision 197: the import page (/import) and its routes
# ---------------------------------------------------------------------------

from . import imports as _im

_IM_PENDING: dict[str, dict] = {}        # files previewed, held for the confirming POST (this server's memory only)


def _im_hold(key: str, value: dict) -> None:
    """Hold a previewed file for its confirm: up to 1,100 files and 400 MB in this server's memory (a bulk import of
    1,000 series, decision 210(4)), the oldest dropped first."""
    _IM_PENDING[key] = value
    while len(_IM_PENDING) > 1100 or sum(len(v.get("data", b"")) for v in _IM_PENDING.values()) > 400 * 1024 * 1024:
        _IM_PENDING.pop(next(iter(_IM_PENDING)))


async def _im_body(request: _Request) -> bytes:
    """The dropped file as the raw body (text/csv), Host exactly 127.0.0.1:<port>, refused past 20 MB."""
    _local_only(request)
    ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if ctype != "text/csv":
        raise HTTPException(status_code=415, detail="send the file as Content-Type: text/csv")
    _eq_write_guard(request)
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > _im.MAX_BYTES:
            raise HTTPException(status_code=413, detail="The file is larger than 20 MB. Split it or keep fewer "
                                                        "columns.")
    return bytes(data)


def _im_settings(raw: str | None) -> dict:
    import json as _json
    if not raw:
        return {}
    try:
        s = _json.loads(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="settings must be JSON") from None
    if not isinstance(s, dict):
        raise HTTPException(status_code=400, detail="settings must be a JSON object")
    return s


@app.get("/import", include_in_schema=False)
def import_page() -> _HTMLResponse:
    """197: one page to import a series (prices or returns) or a holdings file."""
    return page("import.html", "import")


@app.get("/api/import/list")
def import_list(request: _Request) -> dict:
    """197(7): every import (type, frequency, range, rows, where it is used), the saved books, and the one list of
    usable series (Part 3)."""
    _local_only(request)
    from . import usable
    return {"series": [_im.summary(r) for r in _im.records()], "books": _im.books(), "usable": usable.series(),
            "labs": usable.LABS}


# ---------------------------------------------------------------------------
# Decision 210(1): the catalog every picker reads, and saved lists
# ---------------------------------------------------------------------------

def _cat_call(fn, *a, **kw):
    from . import catalog as _cat
    try:
        return fn(*a, **kw)
    except _cat.CatalogError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@app.get("/api/catalog")
def catalog_all(request: _Request) -> dict:
    """210(1): every selectable series (ticker, name, type, sector, frequency, dates, the pages that use it), the
    one-click groups, saved books' holdings, saved lists and the scale limits."""
    _local_only(request)
    from . import catalog as _cat
    from . import limits as _lim
    its = _cat.items()
    return {"items": its, "groups": [{"type": t, "label": l} for t, l in _cat.GROUPS],
            "sectors": sorted({x["sector"] for x in its if x["sector"]}), "books": _cat.books(),
            "lists": _cat.lists(), "limits": _lim.all_limits()}


@app.get("/api/lists")
def lists_all(request: _Request) -> dict:
    _local_only(request)
    from . import catalog as _cat
    return {"lists": _cat.lists()}


@app.get("/api/lists/{ident}")
def lists_one(ident: str, request: _Request) -> dict:
    _local_only(request)
    from . import catalog as _cat
    return _cat_call(_cat.get_list, ident)


@app.post("/api/lists/save")
def lists_save(request: _Request, body: dict = Body(default_factory=dict)) -> dict:
    """210(1): name the current selection and keep it for any page (data/lists/, git-ignored)."""
    _eq_write_guard(request)
    from . import catalog as _cat
    return _cat_call(_cat.save_list, body.get("name"), body.get("keys"), body.get("id"), bool(body.get("replace")))


@app.post("/api/lists/delete")
def lists_delete(request: _Request, body: dict = Body(default_factory=dict)) -> dict:
    _eq_write_guard(request)
    from . import catalog as _cat
    return _cat_call(_cat.delete_list, body.get("id"))


@app.get("/api/import/templates")
def import_templates() -> dict:
    """197(6): the three templates (invented example data) and how to prepare each file."""
    return {"templates": [{"key": k, "file": t["file"], "title": t["title"], "how": t["how"]}
                          for k, t in _im.TEMPLATES.items()]}


@app.get("/api/import/template/{key}")
def import_template(key: str):
    from fastapi.responses import Response
    t = _im.TEMPLATES.get(key)
    if t is None:
        raise HTTPException(status_code=404, detail="no such template")
    return Response(t["text"], media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{t["file"]}"'})


@app.post("/api/import/preview")
async def import_preview(request: _Request, name: str = "file.csv", settings: str | None = None) -> dict:
    """197(1)-(2): the file read with each guess shown as a setting; nothing is written."""
    data = await _im_body(request)
    try:
        p = _im.preview(data, name, _im_settings(settings))
    except _im.ImportError_ as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    _im_hold(f"series:{p['sha256']}", {"data": data, "name": p["file"]})
    p["row"] = _im.bulk_row(p)                                    # 210(4): the bulk summary table's row
    return p


@app.post("/api/import/confirm")
def import_confirm(request: _Request, body: dict = Body(default_factory=dict)) -> dict:
    """197(3): the previewed file written to the import store (Replace only with `replace`)."""
    _eq_write_guard(request)
    held = _IM_PENDING.get(f"series:{body.get('sha256')}")
    if held is None:
        raise HTTPException(status_code=400, detail="Preview the file first (drop it on the page again).")
    try:
        out = _im.confirm(held["data"], held["name"], body.get("settings") or {}, bool(body.get("replace")))
    except (_im.ImportError_, sr.SeriesError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return out


@app.post("/api/import/bulk/preview")
async def import_bulk_preview(request: _Request, name: str = "file.csv", settings: str | None = None) -> dict:
    """210(4): one long file (date, ticker and close or return): each ticker its own series, each previewed by the
    single import's rules, in one summary table. Nothing is written. (Several files: the page previews each with
    /api/import/preview and confirms the lot here.)"""
    data = await _im_body(request)
    try:
        out, held = _im.bulk_preview_long(data, name, _im_settings(settings))
    except _im.ImportError_ as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    for r in out["rows"]:
        if r.get("sha256"):
            _im_hold(f"series:{r['sha256']}", {"data": held[r["sha256"]], "name": f"{r['ticker']}.csv"})
    return out


@app.post("/api/import/bulk/confirm")
def import_bulk_confirm(request: _Request, body: dict = Body(default_factory=dict)) -> dict:
    """210(4): one confirm for the lot: each ticked row (its sha256 and settings) written as the single confirm writes
    it; a row that cannot be written is listed with its reason and the others are still written."""
    _eq_write_guard(request)
    from . import limits as _lim
    items = body.get("items")
    if not isinstance(items, list) or not items:
        raise HTTPException(status_code=400, detail="Tick at least one row to import.")
    if len(items) > _lim.get("bulk_series"):
        raise HTTPException(status_code=400, detail=_lim.message("bulk_series", len(items)))
    done, failed = [], []
    for it in items:
        if not isinstance(it, dict):
            failed.append({"sha256": None, "reason": "each row is an object with its sha256 and settings"})
            continue
        held = _IM_PENDING.get(f"series:{it.get('sha256')}")
        if held is None:
            failed.append({"sha256": it.get("sha256"), "reason": "Preview the file first (drop it on the page again)."})
            continue
        try:
            done.append(_im.confirm(held["data"], held["name"], it.get("settings") or {}, bool(it.get("replace"))))
        except (_im.ImportError_, sr.SeriesError) as exc:
            failed.append({"sha256": it.get("sha256"), "name": (it.get("settings") or {}).get("name"), "reason": str(exc)})
    return {"imported": len(done), "failed": failed, "series": done}


# 210(4) and 209(2): the weekly futures export on the Import data page. The TradingView files are staged in
# sources/private/raw/futures/staging/ (git-ignored with sources/private/raw/), checked by the inbox routine without
# writing, then imported by it (decision 125): full or incremental by each file, the TSMOM factor rebuilt after.

def _fut_stage_dir():
    """sources/private/raw/futures/staging/, or MACROLAB_FUTURES_STAGING when set (a test's own folder); the processed
    files go to its sibling merged/ (the weekly routine's own folder when unset)."""
    import os as _os
    from pathlib import Path as _P
    from . import futures_import as fi
    env = _os.environ.get("MACROLAB_FUTURES_STAGING")
    return _P(env) if env else fi.RAW_DIR / "staging"


@app.post("/api/import/futures/stage")
async def import_futures_stage(request: _Request, name: str = "", modified: float | None = None) -> dict:
    """One TradingView futures file (ES_adj.csv, ES_raw.csv, DXY.csv, or TradingView's own names) staged for the
    weekly import; `modified` is the file's own time (ms since 1970, from the browser), which decides whether a bar
    exported before its settlement is dropped (decision 115)."""
    from pathlib import Path as _P
    import os as _os
    from . import futures_import as fi
    data = await _im_body(request)
    base = _P(name).name
    if not base or base != name or fi.classify_name(base) is None:
        raise HTTPException(status_code=400, detail=f"{name or 'This file'}: not a futures export name (ES_adj.csv, "
                                                    "ES_raw.csv, DXY.csv or TradingView's own name with the ticker)")
    d = _fut_stage_dir()
    d.mkdir(parents=True, exist_ok=True)
    p = d / base
    p.write_bytes(data)
    if modified:
        _os.utime(p, (modified / 1000.0, modified / 1000.0))
    return {"staged": base, "files": sorted(x.name for x in d.iterdir() if x.is_file())}


@app.post("/api/import/futures/clear")
def import_futures_clear(request: _Request) -> dict:
    _eq_write_guard(request)
    d = _fut_stage_dir()
    n = 0
    for x in (d.iterdir() if d.is_dir() else []):
        if x.is_file():
            x.unlink()
            n += 1
    return {"cleared": n}


@app.post("/api/import/futures/preview")
def import_futures_preview(request: _Request) -> dict:
    """The staged files checked by the weekly routine without writing: each root's mode, new last date, rows added,
    new rolls, or the refusal in words."""
    _eq_write_guard(request)
    from . import futures_import as fi
    d = _fut_stage_dir()
    if not d.is_dir() or not any(x.is_file() for x in d.iterdir()):
        raise HTTPException(status_code=400, detail="No futures files staged: drop the week's TradingView exports first.")
    try:
        s = fi.import_inbox(inbox=d, write=False, log_path=None)
    except (fi.ImportError_, ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=f"{exc}; nothing written") from None
    return {"summary": s, "lines": fi.summary_lines(s)}


@app.post("/api/import/futures/confirm")
def import_futures_confirm(request: _Request) -> dict:
    """The staged files imported by the weekly routine (decision 125), then the TSMOM factor rebuilt (154(4))."""
    _eq_write_guard(request)
    from . import cta_trend as _ct
    from . import futures_import as fi
    d = _fut_stage_dir()
    if not d.is_dir() or not any(x.is_file() for x in d.iterdir()):
        raise HTTPException(status_code=400, detail="No futures files staged: drop the week's TradingView exports first.")
    try:
        s = fi.import_inbox(inbox=d, write=True, merged_dir=d.parent / "merged")
    except (fi.ImportError_, ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=f"{exc}; nothing written") from None
    t = _ct.write() if any(r["status"] == "ok" for r in s["roots"].values()) else None
    return {"summary": s, "lines": fi.summary_lines(s), "tsmom": t}


@app.post("/api/import/delete")
def import_delete(request: _Request, body: dict = Body(default_factory=dict)) -> dict:
    _eq_write_guard(request)
    try:
        return _im.delete(body.get("id") or "")
    except _im.ImportError_ as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@app.post("/api/import/holdings")
async def import_holdings(request: _Request, name: str = "holdings.csv") -> dict:
    """197(5): a holdings file read and matched to stored or imported series; nothing is written."""
    data = await _im_body(request)
    try:
        h = _im.parse_holdings(data)
    except _im.ImportError_ as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    import hashlib as _h
    sha = _h.sha256(data).hexdigest()
    _im_hold(f"book:{sha}", {"data": data, "name": name})
    from pathlib import Path as _P
    stem = _P(name).stem
    return {**h, "sha256": sha, "file": _P(name).name, "suggested_name": stem, "suggested_id": _im.suggest_id(stem),
            "exists": (_im.books_dir() / f"{_im.suggest_id(stem)}.json").exists()}


@app.post("/api/import/holdings/confirm")
def import_holdings_confirm(request: _Request, body: dict = Body(default_factory=dict)) -> dict:
    _eq_write_guard(request)
    held = _IM_PENDING.get(f"book:{body.get('sha256')}")
    if held is None:
        raise HTTPException(status_code=400, detail="Preview the holdings file first (drop it on the page again).")
    try:
        return _im.save_book(held["data"], held["name"], body.get("name") or "", body.get("id") or None,
                             bool(body.get("replace")))
    except _im.ImportError_ as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@app.post("/api/import/holdings/delete")
def import_holdings_delete(request: _Request, body: dict = Body(default_factory=dict)) -> dict:
    _eq_write_guard(request)
    try:
        return _im.delete_book(body.get("id") or "")
    except _im.ImportError_ as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


# ---------------------------------------------------------------------------
# Decision 203: the Portfolio Construction Lab (/research/portfolio). Full version only (404 in the demo). Every route
# that records a trial, a reveal or a saved portfolio is a write: the Host guard, exactly 127.0.0.1:<port>.
# ---------------------------------------------------------------------------

from . import portfolio as _pf


@app.get("/research/portfolio", include_in_schema=False)
def portfolio_page() -> _HTMLResponse:
    return page("portfolio.html", "portfolio")


@app.get("/api/portfolio/inputs")
def portfolio_inputs(request: _Request) -> dict:
    """203(1)(1): every series a portfolio can hold, with the rules' choices and defaults."""
    _local_only(request)
    from . import limits as _lim
    return {"inputs": _pf.inputs(), "rules": _pf.RULES, "rebalances": _pf.REBALANCES,
            "max_inputs": _lim.get("portfolio_inputs"),                 # 210(2): a setting with a default
            "defaults": {"rule": "equal", "rebalance": "monthly", "cost_bp": _pf.DEFAULT_COST_BP,
                         "gross": _pf.DEFAULT_GROSS, "lookback_rows": _pf.DEFAULT_LOOKBACK_ROWS,
                         "study": _pf.DEFAULT_STUDY, "tsmom": _pf.TSMOM_DEFAULTS, "tsmom_vol": _pf.TSMOM_VOL * 100,
                         "tsmom_meanings": _pf.TSMOM_MEANINGS},
            "convention": _pf.CONVENTION}


def _pf_call(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except (_pf.PortfolioError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except (TypeError, AttributeError, KeyError):                     # decision 212: a body of the wrong shape
        raise HTTPException(status_code=400, detail="The portfolio settings are not in the expected form: "
                                                    "send them as the page does.") from None


@app.post("/api/portfolio/evaluate")
def portfolio_evaluate(request: _Request, body: dict = Body(default_factory=dict)) -> dict:
    """203(3): the in-sample results of a configuration, recorded as a trial of the study (once per configuration);
    the holdout's results are withheld."""
    _eq_write_guard(request)
    return _pf_call(_pf.evaluate, body.get("config") or {}, body.get("study"), body.get("study_name"))


@app.post("/api/portfolio/reveal")
def portfolio_reveal(request: _Request, body: dict = Body(default_factory=dict)) -> dict:
    """203(3)(2): the holdout's results, after the user's confirmation; each reveal logged."""
    _eq_write_guard(request)
    if body.get("confirm") is not True:
        raise HTTPException(status_code=400, detail="Confirm the reveal: each look at the holdout is logged.")
    return _pf_call(_pf.reveal, body.get("config") or {}, body.get("study"), body.get("study_name"))


@app.get("/api/portfolio/studies")
def portfolio_studies(request: _Request) -> dict:
    _local_only(request)
    return {"studies": _pf.studies(), "trials_all_studies": _pf.total_trials()}


@app.get("/api/portfolio/study")
def portfolio_study(request: _Request, id: str) -> dict:
    """203(4)(4): the study's trials (settings, in-sample Sharpe ratio, when) and its reveal log."""
    _local_only(request)
    s = _pf_call(_pf.load_study, id)
    return {"id": s["id"], "name": s["name"], "trials": s["trials"], "reveals": s["reveals"],
            "trials_all_studies": _pf.total_trials()}


@app.get("/api/portfolio/saved")
def portfolio_saved(request: _Request) -> dict:
    _local_only(request)
    return {"saved": _pf.saved()}


@app.post("/api/portfolio/save")
def portfolio_save(request: _Request, body: dict = Body(default_factory=dict)) -> dict:
    """203(5): the configuration and its full-range return series as a series every Lab can use; adds no trial."""
    _eq_write_guard(request)
    return _pf_call(_pf.save_portfolio, body.get("config") or {}, body.get("name") or "", body.get("id"),
                    body.get("study"), body.get("study_name"), bool(body.get("replace")))


@app.post("/api/portfolio/delete")
def portfolio_delete(request: _Request, body: dict = Body(default_factory=dict)) -> dict:
    _eq_write_guard(request)
    return _pf_call(_pf.delete_saved, body.get("id") or "")


# Decision 205: Lab 5, the path simulator (/research/paths). Full version only (404 in the demo). Nothing is written:
# a simulation is recomputed from its settings, which the address carries.

from . import paths as _paths


@app.get("/research/paths", include_in_schema=False)
def paths_page() -> _HTMLResponse:
    return page("paths.html", "paths")


@app.get("/api/paths/sources")
def paths_sources(request: _Request) -> dict:
    """205(1): every series the simulator takes (the Portfolio Construction Lab's inputs, saved portfolios included),
    with the defaults."""
    _local_only(request)
    return {"sources": _pf.inputs(), "defaults": {**_paths.DEFAULTS, "block": _paths.DEFAULT_BLOCK,
                                                  "rf_annual": _paths.default_rf_annual(), "mu": 5.0, "sigma": 10.0},
            "limits": {"paths": _paths.MAX_PATHS, "years": _paths.MAX_YEARS, "leverage": _paths.MAX_LEVERAGE,
                       "draws": _paths.MAX_DRAWS}, "notes": [_paths.RF_NOTE, _paths.PCT_NOTE]}


@app.get("/api/paths/simulate")
def paths_simulate(request: _Request) -> dict:
    """205(2)-(4): a simulation from the query's settings (source, key or the stated distribution's fields, block, rf,
    leverage, paths, years, start, dd, ruin, seed)."""
    _local_only(request)
    try:
        return _paths.simulate(dict(request.query_params))
    except _paths.PathsError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
