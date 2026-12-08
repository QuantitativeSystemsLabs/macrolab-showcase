"""Decision 193: the hover card (static/js/hovercard.js), the factor and ticker cards from the catalog, and the native
title hovers it replaces in scope (glossary terms; regression.js, curves.js; the model toggles)."""

from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

from macrolab import app as web
from macrolab import factors as fx
from macrolab import regression as rg

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "static" / "js"


def test_every_factor_has_a_built_line_from_the_catalog():
    assert all(f.built for f in fx.FACTORS.values())
    cards = rg.factor_cards()
    assert set(cards["factors"]) == set(fx.FACTORS)
    for fid, c in cards["factors"].items():
        assert c["head"] and c["body"] == fx.FACTORS[fid].description and c["built"] == fx.FACTORS[fid].built


def test_every_etf_ticker_has_a_card_naming_its_spreads():
    cards = rg.factor_cards()["tickers"]
    prices = {f.source_id for f in fx.FACTORS.values() if f.kind == "price" and f.id != fx.SYNTHETIC_MARKET.id}
    assert set(cards) == prices
    assert cards["USMV"]["built"].startswith("Leg: Low volatility = USMV − SPY")
    assert "industry legs" in cards["SPY"]["built"]


def test_the_route():
    j = TestClient(web.app).get("/api/returns/factor-cards").json()
    assert "etf_lowvol" in j["factors"] and "USMV" in j["tickers"]


def test_the_card_is_on_every_page():
    header = (ROOT / "static" / "partials" / "header.html").read_text(encoding="utf-8")
    assert '<script type="module" src="/static/js/hovercard.js"></script>' in header


def test_the_in_scope_titles_are_gone():
    gl = (JS / "glossary.js").read_text(encoding="utf-8")
    assert "a.title" not in gl and "a.dataset.cardHead" in gl
    reg = (JS / "regression.js").read_text(encoding="utf-8")
    left = re.findall(r'title="', reg)
    assert left == [], left                                     # the scatter's SVG <title> readouts are not title=
    curves = (JS / "curves.js").read_text(encoding="utf-8")
    left = [ln for ln in curves.splitlines() if ' title="' in ln]
    assert len(left) == 1 and 'class="hv-row hv-ref"' in left[0]   # the chart's hover readout keeps its own (excluded)
    assert '<label class="check" data-card-factor=' in (JS / "factor_toggles.js").read_text(encoding="utf-8")
