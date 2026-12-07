"""Decision 186(1) (brief research-tools Part 1): the feasibility calculator page, computed by the research kit's own
module. The API's outputs equal the module's on a grid of input sets (the H-001 example included), the missing-file
sentence, and the Sharpe box."""

from __future__ import annotations

import importlib.util
import itertools
import math
import sys

import pytest
from fastapi.testclient import TestClient

from macrolab import app as app_mod
from macrolab import research_feasibility as fz

client = TestClient(app_mod.app)
needs_kit = pytest.mark.skipif(not fz.PATH.exists(), reason="ai-systems/tools/feasibility.py is not on this machine")


def kit():
    spec = importlib.util.spec_from_file_location("_test_feasibility_kit", fz.PATH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_test_feasibility_kit"] = mod
    spec.loader.exec_module(mod)
    return mod


GRID = [dict(E=E, sigma=s, n=n, years=y, k=k, de=de)
        for E, s, n, y, k, de in itertools.product((0.05, 0.12), (1.0, 1.56), (123, 277), (5.0,), (1, 4), (1.0, 1.2))]


@needs_kit
def test_the_grid_equals_the_module():
    m = kit()
    assert len(GRID) >= 20
    for g in GRID:
        r = client.get("/api/research/feasibility", params=g).json()
        s = m.Sheet(E=g["E"], sigma=g["sigma"], n_per_year=g["n"], years=g["years"], k=g["k"], de=g["de"])
        assert r["lines"] == s.lines()
        assert r["values"]["trades_needed"] == m.trades_needed(g["E"], g["sigma"], 0.05, g["k"], 0.8, g["de"])
        assert r["values"]["mde"] == m.mde(g["sigma"], g["n"], g["years"], 0.05, g["k"], 0.8, g["de"])
        assert r["values"]["power_at_E"] == m.power_at(g["E"], g["sigma"], g["n"] * g["years"], 0.05, g["k"], g["de"])
        assert r["feasible"] == (r["values"]["trades_needed"] <= g["n"] * g["years"])


@needs_kit
def test_the_h001_example_reproduces_the_kit():
    ex = client.get("/api/research/feasibility/example").json()
    assert ex["available"] and len(ex["cases"]) == 2
    assert all(c["reproduces"] for c in ex["cases"])
    m = kit()
    for c in ex["cases"]:
        s = m.Sheet(E=c["inputs"]["E"], n_per_year=c["inputs"]["n"], **m.H001)
        assert c["sheet"]["lines"] == s.lines()
    assert [c["inputs"]["n"] for c in ex["cases"]] == [123, 277]
    # the hurdle line from E* and m̄ (E* − m̄ = 0.10 − (−0.09) = +0.19)
    assert any(ln.startswith("hurdle:") and "+0.190" in ln for ln in ex["cases"][0]["sheet"]["lines"])


@needs_kit
def test_the_sharpe_box():
    z = 1.6448536269514722 + 0.8416212335729143          # z_0.95 + z_0.80 = 2.4865
    for sr_, years in ((1.0, 6.18), (0.5, 24.73)):
        r = client.get("/api/research/feasibility/sharpe", params={"sr": sr_}).json()
        assert math.isclose(r["years"], (z / sr_) ** 2, rel_tol=1e-12)
        assert round(r["years"], 2) == years


@needs_kit
def test_refusals_are_400():
    assert client.get("/api/research/feasibility", params=dict(E=-0.1, sigma=1, n=100, years=5)).status_code == 400
    assert client.get("/api/research/feasibility", params=dict(E=0.1, sigma=1, n=100, years=5, k=1.5)).status_code == 400
    assert client.get("/api/research/feasibility/sharpe", params={"sr": 0}).status_code == 400


def test_the_missing_file_sentence(monkeypatch, tmp_path):
    monkeypatch.setattr(fz, "PATH", tmp_path / "absent.py")
    for path, params in (("/api/research/feasibility", dict(E=0.1, sigma=1, n=100, years=5)),
                         ("/api/research/feasibility/sharpe", {"sr": 1}), ("/api/research/feasibility/example", {})):
        r = client.get(path, params=params).json()
        assert r == {"available": False, "message": fz.MISSING_TEXT}
    assert "not on this machine" in fz.MISSING_TEXT and fz.MISSING_TEXT.count(".") == 2   # one sentence, one ".py"


@needs_kit
def test_one_module_cached_by_hash_and_sys_path_untouched():
    before = list(sys.path)
    a = fz.load()
    b = fz.load()
    assert a[0] is b[0] and a[1]["sha256"] == b[1]["sha256"]
    assert sys.path == before and not any("ai-systems" in p for p in sys.path)
    assert a[0].__name__.startswith("_macrolab_feasibility_")


def test_the_page_and_the_shelf():
    r = client.get("/research/feasibility")
    assert r.status_code == 200 and 'src="/static/js/feasibility.js"' in r.text
    assert '<summary class="lab active"' in r.text                    # the Research menu, active
    idx = client.get("/research").text
    assert 'href="/research/feasibility"' in idx and 'href="/research/h001"' in idx and 'href="/fund"' in idx


def test_the_guard_reads_the_page_and_the_glossary():
    import json
    from tools import math_guard
    assert "/research/feasibility" in math_guard.PAGES
    g = json.loads((fz.PROJECT_ROOT / "macrolab" / "glossary.json").read_text(encoding="utf-8"))["terms"]
    assert g["MDE"]["full"] == "minimum detectable effect" and g["SR"]["full"] == "Sharpe ratio"
