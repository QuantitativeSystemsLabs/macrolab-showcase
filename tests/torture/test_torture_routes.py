"""Decision 212(1): every API route, adversarial inputs. The routes are enumerated from the app itself, so a new route is
covered automatically. Each is called with no parameters, with every query parameter set to each hostile value, with an
unknown key, with hostile path parameters, and (POST) with hostile bodies. Pass: a 2xx with finite numbers, or a 4xx
whose message is a sentence in words (no traceback, no internal reference); never a 5xx, never NaN or Infinity in JSON,
never a file written outside the temporary store. Synthetic data only (tests/torture/synth_store.py)."""
from __future__ import annotations

import json
import re
import urllib.parse

import pytest
from fastapi.routing import APIRoute

from torture_helpers import live_leaks
from macrolab import app as web

pytestmark = pytest.mark.torture

# Routes that reach the internet are never called by a test (they are exercised with fakes elsewhere).
NETWORK = {("POST", "/api/update"), ("POST", "/api/calendar/refresh-actuals"), ("POST", "/api/equities/tickers")}
HOSTILE = ["", "x", "-1", "0", "1e308", "-1e308", "NaN", "inf", "9" * 40, "名前💥" * 20, "A" * 5000,
           "../../../../etc/passwd", "..\\..\\windows\\win.ini", "'; DROP TABLE x;--", "<script>alert(1)</script>",
           "%00", "2026-02-30", "1900-01-01", "9999-12-31"]
GUARD = re.compile(r"\bdecisions? \d|\bregister 1\d|\bH-001\b|\bLab \d", re.I)


def routes():
    out = []
    for r in web.app.routes:
        if not isinstance(r, APIRoute) or not r.path.startswith("/api/"):
            continue
        for m in sorted(r.methods - {"HEAD"}):
            if (m, r.path) not in NETWORK:
                out.append((m, r.path, [p.name for p in r.dependant.query_params], [p.name for p in r.dependant.path_params]))
    return out


def check(status, body, raw_text, where):
    assert status < 500, f"{where}: {status} {raw_text[:300]}"
    if status == 400 and raw_text.startswith("Invalid HTTP request"):
        return                       # the HTTP server's own refusal of a request line above its size limit
    if status >= 400:
        assert isinstance(body, dict), f"{where}: {status} not JSON: {raw_text[:200]}"
        d = body.get("detail")
        assert isinstance(d, str) and d.strip(), f"{where}: {status} detail {d!r}"
        assert "Traceback" not in d and 'File "' not in d, f"{where}: a traceback"
        assert not GUARD.search(d), f"{where}: an internal reference in {d!r}"


def call(srv, method, path, query=None, body=None, ctype=None):
    url = path + ("?" + urllib.parse.urlencode(query) if query else "")
    status, raw, secs = srv.request(method, url, body, ctype)
    text = raw.decode("utf-8", "replace")
    from torture_helpers import strict_json
    parsed = strict_json(raw)
    if raw[:1] in (b"{", b"[") and parsed is None:
        raise AssertionError(f"{method} {url}: JSON with NaN or Infinity, or not valid: {text[:200]}")
    return status, parsed, text


@pytest.mark.parametrize("method, path, qnames, pnames", routes(), ids=lambda x: str(x) if isinstance(x, str) else None)
def test_every_route_answers_hostile_input(small_server, method, path, qnames, pnames):
    srv = small_server
    fills = [HOSTILE[1]] if not pnames else HOSTILE
    for pv in fills:
        p = path
        for n in pnames:
            p = p.replace("{" + n + "}", urllib.parse.quote(pv or "x", safe=""))
        if method == "GET":
            s, b, t = call(srv, method, p)
            check(s, b, t, f"GET {p}")
            if pv is fills[0]:
                for v in HOSTILE:
                    s, b, t = call(srv, method, p, {n: v for n in qnames} if qnames else {"zzz_unknown": v})
                    check(s, b, t, f"GET {p} all params = {v[:20]!r}")
        else:
            for body, ctype in ((b"{}", "application/json"), (b"[]", "application/json"), (b"not json", "application/json"),
                                (json.dumps({k: pv for k in ("id", "name", "keys", "items", "sha256", "config", "tickers",
                                                              "study", "settings", "replace")}).encode(), "application/json"),
                                (("date,close\n" + pv[:50] + ",1\n").encode("utf-8"), "text/csv")):
                q = {n: pv for n in qnames} if qnames else None
                s, b, t = call(srv, method, p, q, body, ctype)
                check(s, b, t, f"POST {p} body {body[:30]!r}")


def test_nothing_was_written_outside_the_temporary_store(small_server):
    assert live_leaks() == []
