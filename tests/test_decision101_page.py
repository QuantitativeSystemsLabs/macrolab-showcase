"""Decision 101(9), Part D: France on /curves (the card, the comparison, the FR-DE spreads, the slopes, the long
history) and Italy's card removed. The France file is git-ignored and local, so the API tests run where it is stored."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from macrolab import curves as cv
from macrolab.app import app

STATIC = Path(__file__).resolve().parents[1] / "static"
read = lambda p: (STATIC / p).read_text(encoding="utf-8")
FR_STORED = cv.curve_path("fr").exists()
needs_fr = pytest.mark.skipif(not FR_STORED, reason="France (CNO-TEC) is git-ignored and not fetched on this machine")


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


def test_italy_has_no_curve_card(client):
    rows = client.get("/api/curves/countries").json()
    assert "it" not in [r["country"] for r in rows]
    assert client.get("/api/curves/it").status_code == 404


@needs_fr
def test_france_curve_answer_names_its_fixing_and_terms(client):
    c = client.get("/api/curves/fr").json()
    assert c["fixing"] == "11:00 Paris fixing" and "no redistribution" in c["terms"]
    assert c["convention_as_stated"].startswith("constant-maturity yields (CNO-TEC), annual actuarial")
    row = next(r for r in client.get("/api/curves/countries").json() if r["country"] == "fr")
    assert row["available"] and row["curve_type"] == "constant-maturity yields (CNO-TEC), annual actuarial"


@needs_fr
def test_comparison_includes_france_with_its_methodology(client):
    j = client.get("/api/curves/compare").json()
    fr = next(c for c in j["countries"] if c["country"] == "fr")
    assert fr["methodology"]["status"] == "approximate" and fr["points"][0]["years"] == 1.0
    assert {r["tenor"] for r in j["conversion_table"] if r["country"] == "fr"} == {2.0, 10.0, 30.0}
    assert j["date_basis"] == f"latest date all {len(j['countries'])} countries publish"     # 5, or 6 with the euro area (16b)
    assert len(j["countries"]) == 5 + (cv.curve_path("ea").exists())
    assert "France: 11:00 Paris fixing; Germany: Bundesbank end of day." in j["closing_time_note"]


@needs_fr
def test_fr_de_daily_spreads_at_2_5_10_30(client):
    for t in (2, 5, 10, 30):
        s = client.get(f"/api/curves/spreads?pair=fr-de&tenor={t}").json()
        assert s["latest"] and s["definition"].startswith("France minus Germany")
        assert "France: 11:00 Paris fixing" in s["closing_time_note"]


@needs_fr
def test_france_in_the_slopes(client):
    for basis in ("native", "comparison"):
        lab = client.get(f"/api/curves/slopes/labels?spread=2s10s&basis={basis}&w=20").json()
        assert "fr" in lab["countries"]
    s = client.get("/api/curves/slopes?spread=5s30s&basis=comparison").json()
    assert s["countries"]["fr"]["note"] == "par-treated, approximate (decision 101(9))"
    n = client.get("/api/curves/slopes?spread=2s10s&basis=native").json()
    assert n["countries"]["fr"]["basis"].startswith("constant-maturity yields (Banque de France CNO-TEC")


def test_page_wiring_for_france_and_italy():
    assert "France: 11:00 Paris fixing; Germany: Bundesbank end of day." in read("curves.html")
    cmp = read("js/curves_compare.js")
    assert '["fr-de", 2], ["fr-de", 5], ["fr-de", 10]' in cmp and '["fr-de", 30]' in cmp
    assert '["fr", "France", "OATs (CNO-TEC, 11:00 Paris fixing)"]' in read("js/curves_history.js")
    assert 'disclosure("mc-it-panel", "Italy panel (as known, revised, revision)", countryMacroHtml("it"))' in \
        read("js/curves_macro_compare.js")
    core = read("js/chart_core.js")
    assert 'export const URL_COUNTRIES = ["us", "uk", "de", "jp", "fr", "ea"];' in core      # ea: item 16b
    assert '${curve.fixing ? ` · ${escapeHtml(curve.fixing)}` : ""}' in read("js/curves.js")


def test_fr_de_daily_cards_carry_the_fixing_line():
    """Decision 102(2): on each FR-DE daily card (2, 5, 10, 30 years), not on the monthly ECB card."""
    cmp = read("js/curves_compare.js")
    assert ('export const FR_DE_NOTE = "France: 11:00 Paris fixing, par-treated (approximate); Germany: Bundesbank end '
            'of day.";') in cmp
    assert 'const frDe = pair === "fr-de" ? ` ${escapeHtml(FR_DE_NOTE)}` : "";' in cmp
    monthly = cmp[cmp.index("async function renderMonthly"):]
    assert "FR_DE_NOTE" not in monthly
