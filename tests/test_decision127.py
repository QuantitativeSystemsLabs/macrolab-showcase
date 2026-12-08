"""Decision 127: the Factor Lab's readability round. A0: book exposure against decision 120(1) through the API (a book of
exact-mapped instruments only gives n_i / 100 on its own factor and 0 elsewhere; book exposure equals Mode 1's P&L per
+1 unit shock). A1–A7: the page's drawers (closed on load, never remembered), "How the factors are built" generated from
factor_set.py, words before symbols. Synthetic data only (the decision 119 fixtures)."""

import re

import pytest

from macrolab import exposure as ex
from macrolab import factor_set as fs

from test_decision119 import api, world        # noqa: F401  (pytest fixtures)

Q = "window=120"


def bx(api, hyp):
    r = api.get(f"/api/factors/book-exposure?{Q}&hyp={hyp}")
    assert r.status_code == 200, r.text
    return r.json()


def test_a0_exact_mapped_book_gives_n_over_100_on_its_own_factor_only(api):
    j = bx(api, "ES:c:long:1,GC:c:long:1")
    n = j["notionals_usd"]
    bv = {x["factor"]: x["b_var_usd"] for x in j["b"]}           # the variance split's mapping: exact (133(4))
    assert bv["equity"] == pytest.approx(n["ES"] / 100, rel=1e-12)
    assert bv["gold"] == pytest.approx(n["GC"] / 100, rel=1e-12)
    for k in ("real_yield", "breakeven", "slope", "dollar", "oil"):
        assert abs(bv[k]) <= 1e-9, k
    # The column (133(4)): n / 100 on the own factor, n · β̃ / 100 (own factor left out) on every other.
    b = {x["factor"]: x["b_usd"] for x in j["b"]}
    es = ex.betas_of(ex.regress("ES", 120))
    gc = ex.betas_of(ex.regress("GC", 120))
    assert b["equity"] == pytest.approx(n["ES"] / 100 + n["GC"] * gc["equity"] / 100, rel=1e-12)
    assert b["gold"] == pytest.approx(n["GC"] / 100 + n["ES"] * es["gold"] / 100, rel=1e-12)
    for k in ("real_yield", "breakeven", "slope", "dollar", "oil"):
        assert b[k] == pytest.approx((n["ES"] * es[k] + n["GC"] * gc[k]) / 100, rel=1e-12), k
    assert j["split"]["resid_var_usd2"] == 0 and j["split"]["resid_share"] == 0
    # Book exposure = Mode 1's P&L per +1% (or +1 bp) shock, factor by factor.
    for k in fs.KEYS:
        s = api.get(f"/api/factors/stress?{Q}&mode=1&factor={k}&shock=1&hyp=ES:c:long:1,GC:c:long:1").json()
        assert s["result"]["total_usd"] == pytest.approx(b[k], rel=1e-12, abs=1e-9), k


def test_a0_a_regressed_instrument_brings_its_betas_and_a_residual(api):
    j = bx(api, "ES:c:long:1,ZN:c:long:1")
    b = {x["factor"]: x["b_usd"] for x in j["b"]}
    zn = j["notionals_usd"]["ZN"]
    assert abs(b["real_yield"]) > 1e-6 and abs(b["breakeven"]) > 1e-6       # ZN's regression betas appear
    bv = {x["factor"]: x["b_var_usd"] for x in j["b"]}           # exact on ES, so only ZN on Real yield (133(4))
    assert bv["real_yield"] == pytest.approx(zn * -0.065 / 100, rel=0.05)     # the fixture's true ZN beta (% per bp)
    assert j["split"]["resid_share"] > 0
    for k in fs.KEYS:
        s = api.get(f"/api/factors/stress?{Q}&mode=1&factor={k}&shock=1&hyp=ES:c:long:1,ZN:c:long:1").json()
        assert s["result"]["total_usd"] == pytest.approx(b[k], rel=1e-12, abs=1e-9), k


def test_a5_factor_methodology_comes_from_factor_set(api):
    rows = api.get("/api/factors/series").json()["factor_method"]
    assert [r["key"] for r in rows] == list(fs.KEYS)
    assert [r["name"] for r in rows] == [f["name"] for f in fs.FACTORS]
    for r in rows:
        for k in ("unit_words", "series", "definition", "close_ny"):
            assert r[k] and not re.search(r"\b(None|null|nan)\b", r[k]), (r["key"], k)
    by = {r["key"]: r for r in rows}
    assert by["equity"]["close_ny"].startswith("16:00") and by["oil"]["close_ny"].startswith("14:30")
    assert by["real_yield"]["unit_words"] == "change in basis points"


def test_a1_every_section_is_a_closed_drawer_never_remembered(api):
    page = api.get("/factors").text
    ids = re.findall(r'<section id="([a-z-]+)" class="fx-section">\s*<details class="fx-drawer" data-section="\1">', page)
    # 151(7)(a): Hypothetical book, Book exposure, Stress, then VaR, adjacent and in that order; 161(1): the CTA trend
    # card is its own drawer after Regime.
    assert ids == ["book", "risk", "exposures", "rolling", "hypothetical", "book-exposure", "stress", "var",
                   "episodes", "geometry", "regime", "trend", "data"]          # 198(6): Historical episodes after VaR
    assert not re.search(r"<details[^>]*\bopen\b", page)                       # closed on load
    for s in ids:
        assert f'id="fx-st-{s}"' in page                                       # a one-line status in each summary
    js = api.get("/static/js/factors.js").text
    assert "initDisclosures(document, null)" in js and "d.open = false" in js and "openFromHash(location.hash)" in js
    assert "macrolab.factors.drawers" not in js and "localStorage.setItem(\"macrolab.disclosures\"" not in js


def test_a3_words_before_symbols(api):
    page = api.get("/factors").text
    for label in ("Volatility multiplier (m)", "Correlation pull (λ, 0–1)", "Target correlation (ρ*)"):
        assert label in page
    visible = re.sub(r'data-tex="[^"]*"', "", page)                          # formulas live only in the drawers
    for sym in ("σ_$", "b_k", "Σ_F", "σ_p"):
        assert sym not in visible, sym
    js = api.get("/static/js/factors.js").text
    for sym in ("σ_$", "b (USD per unit)", "Σ_F", "σ_p", "RC (% of"):
        assert sym not in js, sym
    assert "If the factor moves +1% (or +1 bp), the book gains (USD)" in js
    assert "/static/vendor/katex/katex.min.js" in page


def test_a7_mode3_hides_the_factor_shocks(api):
    js = api.get("/static/js/factors.js").text
    assert 'box.hidden = l32.mode === 3' in js
