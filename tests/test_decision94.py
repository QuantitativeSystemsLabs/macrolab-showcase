"""Decision 94: (4) the US macro panel under the US curve chart, with a credit built from the stored metas."""

import datetime as dt
import json

import pytest
from fastapi.testclient import TestClient

from macrolab import calendar_link, macro_us
from macrolab.app import app
from macrolab.series import PROJECT_ROOT
import needs as nd                                  # decision 214(1): skip without what a test reads
# Decision 124(2): how this file stays revision-proof against publishers' revisions.
REVISION_WINDOW = 'values compared with the same stored history or API answer; periods, labels and refusals; no fixed value'

JS = PROJECT_ROOT / "static" / "js"


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


def read(name):
    return (JS / name).read_text(encoding="utf-8")


@nd.needs("data/macro/us/")
def test_us_answer_has_name_and_a_credit_naming_bls_and_bea(client):
    j = client.get("/api/curves/macro/us?date=2026-11-23").json()
    assert j["name"] == "United States"
    assert "U.S. Bureau of Labor Statistics" in j["credit"] and "U.S. Bureau of Economic Analysis" in j["credit"]
    assert "ALFRED" in j["credit"] and "undefined" not in json.dumps(j)
    assert "BLS public API" in j["methodology"]["access"] and "FRED CSV" not in j["methodology"]["access"]


def test_credit_is_built_from_the_metas(tmp_path):
    # Two metas only: one BLS, one FRED static segment; no vintages stored -> no as-known clause.
    (tmp_path / "CPIAUCNS.meta.json").write_text(json.dumps({
        "source": "U.S. Bureau of Labor Statistics, Public Data API v1, series CUUR0000SA0",
        "credit": "Source: U.S. Bureau of Labor Statistics, series CUUR0000SA0. BLS.gov cannot vouch for it.",
        "history_segments": [{"from": "1913-01", "to": "1946-12", "source": "FRED CPIAUCNS, static history"},
                             {"from": "1947-01", "source": "BLS CUUR0000SA0"}]}), encoding="utf-8")
    (tmp_path / "GDPC1.meta.json").write_text(json.dumps({
        "source": "U.S. Bureau of Economic Analysis, NIPA Table T10106, line 1 (A191RX)"}), encoding="utf-8")
    text = macro_us.credit(tmp_path)
    assert "Public Data API (CUUR0000SA0)" in text and "Table T10106 line 1 (A191RX)" in text
    assert "CPIAUCNS 1913-01 to 1946-12" in text and "ALFRED" not in text
    assert text.endswith("BLS.gov cannot vouch for it")
    (tmp_path / "GDPC1_vintages.csv").write_text("date,value,realtime_start,realtime_end\n", encoding="utf-8")
    assert "ALFRED real-time vintages" in macro_us.credit(tmp_path)


def test_curves_page_no_longer_excludes_the_us(client):
    curves = read("curves.js")
    assert 'c.country !== "us" ? countryMacroHtml' not in curves and "${countryMacroHtml(c.country)}" in curves
    assert "renderUsMacro" not in curves and "renderUsMacro" not in read("curves_macro.js")
    assert '\'<p class="cv-fresh" data-fresh="us_macro"></p>\'' in read("curves_macro.js")
    page = client.get("/curves").text
    assert 'id="macro-body"' not in page


def test_us_links_target_the_us_panel():
    e = {"panel": "macro", "area": "us"}
    assert calendar_link.panel_url(e, dt.date(2026, 11, 20)) == "/curves?date=2026-11-20#macro-panel-us"
    assert "macro-title" not in read("curves_panel.js")


# ---------------------------------------------------------------------------
# Decision 94(5): the Macro comparison
# ---------------------------------------------------------------------------

import subprocess

from macrolab import macro_compare as mc
from macrolab import macro_intl


@nd.needs("data/macro/us/", "data/macro/ea/")
def test_compare_api_periods_both_publish_no_carry_forward(client):
    j = client.get("/api/curves/macro-compare?a=us&b=ea&indicator=headline").json()
    ha, hb = mc.history("us", "headline")["series"], mc.history("ea", "headline")["series"]
    assert j["periods"] == sorted(set(ha.index) & set(hb.index))
    assert "2025-10" not in j["periods"]                 # BLS published no October 2025 CPI: a gap, never filled
    assert j["a"]["status"] == "stored" and j["b"]["last"] == hb.index[-1] and j["basis"] == "revised"
    for p, a, b, d in zip(j["periods"], j["a_values"], j["b_values"], j["diff"]):
        assert a == ha[p] and b == hb[p] and abs(d - (a - b)) <= 1e-12


@nd.needs("data/macro/uk/", "data/macro/de/")
def test_compare_api_gdp_quarterly_and_range(client):
    j = client.get("/api/curves/macro-compare?a=uk&b=de&indicator=gdp&from=2025-Q1&to=2026-Q2").json()
    assert j["frequency"] == "quarterly" and j["periods"][0] == "2025-Q1" and j["periods"][-1] == "2026-Q2"
    assert all("-Q" in p for p in j["periods"])


@nd.needs("data/macro/us/", "data/macro/ea/")
def test_compare_api_not_stored_side_and_refusals(client):
    j = client.get("/api/curves/macro-compare?a=us&b=jp&indicator=core").json()
    assert j["b"] == {"country": "jp", "name": "Japan", "status": "not stored"} and j["periods"] == []
    assert client.get("/api/curves/macro-compare?a=us&b=us").status_code == 400
    assert client.get("/api/curves/macro-compare?a=us&b=xx").status_code == 404
    assert client.get("/api/curves/macro-compare?a=us&b=ea&indicator=ppi").status_code == 400
    assert client.get("/api/curves/macro-compare?a=us&b=ea&from=2020").status_code == 400


@nd.needs("data/policy/fed.csv", "data/policy/ecb.csv")
def test_policy_history_month_end_midpoint():
    h = mc.history("us", "policy")
    assert h["series"]["2026-10"] == 3.875 and "midpoint" in h["definition"]
    assert mc.history("fr", "policy")["series"].equals(mc.history("ea", "policy")["series"])
    # the ECB file is change-dated: covered to its last check, not only to its last change (decision 63(1))
    assert mc.history("ea", "policy")["series"].index[-1] >= "2026-11"


@nd.needs("data/macro/jp/")
def test_every_panel_row_carries_decision_43_marks(client):
    jp = client.get("/api/curves/macro/jp?date=2026-11-23").json()
    cpi = next(r for r in jp["rows"] if r["key"] == "cpi")
    assert cpi["stale"]["as_known"] is True and cpi["stale"]["revised"] is True
    rows = macro_intl.mark_stale([{"frequency": "quarterly", "reference_period": "2026-Q2",
                                   "as_known": {"reference_period": "2025-Q4"}}], "2026-11-23")
    assert rows[0]["stale"]["as_known"] is True and rows[0]["stale"]["revised"] is False


def test_euro_area_links_open_the_comparison():
    e = {"panel": "macro", "area": "ea"}
    assert calendar_link.panel_url(e, dt.date(2026, 11, 20)) == "/curves?date=2026-11-20&mc=us,ea#macro"
    assert 'data-mc-show="ea"' in read("curves_panel.js")


def test_page_wiring(client):
    page = client.get("/curves").text
    assert 'id="mc-disc"' in page and 'data-disc="sec-macro-compare"' in page and 'id="macro-ea"' not in page
    assert '<a href="#macro">Macro comparison</a>' in page and 'id="macro"' in page
    curves = read("curves.js")
    assert "renderMacroCompare(day, cachedJson)" in curves and "initMacroCompare();" in curves
    js = read("curves_macro_compare.js")
    assert 'provide("mc"' in js and 'provide("mcv"' in js and "/api/curves/macro-compare?a=" in js


@nd.needs("data/macro/", "data/policy/fed.csv", "data/policy/ecb.csv")
def test_js_python_parity_on_the_differences(client):
    """The chart's A − B (JavaScript diffSeries) against the API's (Python), Section 3 tolerance."""
    cases = [("us", "ea", "headline"), ("uk", "de", "gdp"), ("jp", "us", "unemployment"), ("us", "ea", "policy")]
    payload = [client.get(f"/api/curves/macro-compare?a={a}&b={b}&indicator={i}").json() for a, b, i in cases]
    script = ("import { diffSeries } from './static/js/macro_compare_core.js';"
              "let s='';process.stdin.on('data',d=>s+=d).on('end',()=>{"
              "const cs=JSON.parse(s);process.stdout.write(JSON.stringify(cs.map(c=>diffSeries(c.a_values,c.b_values))));});")
    out = subprocess.run(["node", "--input-type=module", "-e", script], input=json.dumps(payload), text=True,
                         capture_output=True, cwd=PROJECT_ROOT, check=True)
    js = json.loads(out.stdout)
    worst = 0.0
    for c, d in zip(payload, js):
        assert len(c["diff"]) == len(d) > 0
        for py, jv in zip(c["diff"], d):
            gap = abs(jv - py)
            worst = max(worst, gap)
            assert gap <= 1e-10 + 1e-9 * abs(py)
    print(f"largest JS-Python gap {worst:.2e}")


# ---------------------------------------------------------------------------
# Decision 95: measure_family, the euro-area panel, colours, the fetch-us-macro guard
# ---------------------------------------------------------------------------

from types import SimpleNamespace

from macrolab import cli


@nd.needs("data/macro/")
def test_measure_family_on_every_inflation_row(client):
    want = {"us": "national", "jp": "national", "uk": "harmonised", "de": "harmonised", "fr": "harmonised",
            "it": "harmonised", "ea": "harmonised"}
    for c, fam in want.items():
        rows = client.get(f"/api/curves/macro/{c}?date=2026-11-23").json()["rows"]
        infl = [r for r in rows if r["key"] in macro_intl.INFLATION_KEYS]
        assert infl and all(r["measure_family"] == fam for r in infl), c
        assert all("measure_family" not in r for r in rows if r["key"] not in macro_intl.INFLATION_KEYS)
    de = client.get("/api/curves/macro/de?date=2012-06-15").json()["rows"][0]
    assert de["measure_family"] == "harmonised" and de["as_known"]["measure_family"] == "national"   # OECD national CPI
    uk = client.get("/api/curves/macro/uk?date=2012-06-15").json()["rows"][0]
    assert uk["as_known"]["source"] == "OECD" and uk["as_known"]["measure_family"] == "harmonised"   # the UK CPI
    assert macro_intl.measure_family_of("de", {"source": "OECD"}) == "unknown"


def test_euro_area_panel_restored_closed_and_colours():
    js = read("curves_macro_compare.js")
    assert 'disclosure("mc-ea-panel", "Euro-area panel (as known, revised, revision)", countryMacroHtml("ea"))' in js
    assert 'dash: "6 4"' in js and "MC_COLOR[st.a]" in js and "MC_COLOR[st.b]" in js and 'color: "var(--ink)"' in js
    css = (PROJECT_ROOT / "static" / "css" / "curves.css").read_text(encoding="utf-8")
    assert all(f"--cv-{c}:" in css for c in ("us", "uk", "de", "fr", "it", "jp", "ea"))
    assert 'id="mc-ea"' in (PROJECT_ROOT / "static" / "curves.html").read_text(encoding="utf-8")


def test_fetch_us_macro_refused_without_from_dir(capsys):
    assert cli.cmd_fetch_us_macro(SimpleNamespace(vintages=False, from_dir=None)) == 2
    err = capsys.readouterr().err
    assert "decision 95(5)" in err and "refresh workflow" in err
