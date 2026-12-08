"""Decision 82: the Dimson default for synthetic series (82(8)) and Milestone 6 step M6-1, the BH Macro Limited USD
importer (82(1)-(7)). No network: the importer reads the committed source table; series files go to temporary
folders."""

import json
import math

import pytest
from fastapi.testclient import TestClient

from macrolab import regression as rg, series as sr, synthetic as syn, tearsheet as ts
from macrolab.importers import bh_macro as bh
from macrolab.series import PROJECT_ROOT
import needs as nd                                  # decision 214(1): skip without what a test reads

WARN_PP, FAIL_PP = 0.07, 0.2          # B6: flag above 0.07 pp (two-decimal rounding), fail above 0.2 pp (Section 4.3)


# ---------------------------------------------------------------------------
# A1, 82(8): Dimson off by default for synthetic series only
# ---------------------------------------------------------------------------

@pytest.fixture
def synth_dir(tmp_path, monkeypatch):
    d = tmp_path / "synthetic"
    monkeypatch.setattr(sr, "SYNTHETIC_DIR", d)
    return d


def test_dimson_defaults(synth_dir):
    slug = syn.write("high-beta", 1, out_dir=synth_dir)[0].stem
    out = rg.run(slug, view="daily", model="macro", factors=["synmkt"])
    assert out["dimson"] is False or not out["dimson_sums"]
    assert [c["term"] for c in out["coefficients"]] == ["synmkt"]                     # one beta, no lag term
    b = out["coefficients"][0]
    assert abs(b["estimate"] - 1.5) <= 4 * b["se_ols"]
    assert ts.tearsheet(slug)["dimson_default"] is False
    on = rg.run(slug, view="daily", model="macro", factors=["synmkt"], dimson=True)     # the reader can turn it on
    assert "synmkt_lag1" in [c["term"] for c in on["coefficients"]]
    real = sr.list_slugs()[0]
    assert ts.tearsheet(real)["dimson_default"] is True
    assert rg.run("aqmix", view="daily")["dimson_sums"]                                 # real series unchanged


def test_dimson_note_on_the_page():
    html = (PROJECT_ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert "Synthetic series have no stale prices; Dimson lag off by default." in html
    js = (PROJECT_ROOT / "static" / "js" / "main.js").read_text(encoding="utf-8")
    assert "regUi.dimson = data.dimson_default !== false;" in js


# ---------------------------------------------------------------------------
# M6-1: the source table
# ---------------------------------------------------------------------------

BH_TABLES = ("sources/private/bh-macro-usd.csv", "sources/private/bh-macro-usd-ytd.csv")


def rows():
    """Decision 214(1): the private table is read inside the tests (it was read at import time), skipping without it."""
    nd.require(*BH_TABLES)
    return bh.read_table()


def ytd():
    nd.require(*BH_TABLES)
    return bh.read_ytd()


def test_count_order_and_status():
    months = [r["month"] for r in rows()]
    assert len(months) == 236 and months[0] == "2007-03" and months[-1] == "2026-10"
    expected, (y, m) = [], (2007, 3)
    while (y, m) <= (2026, 10):
        expected.append(f"{y}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    assert months == expected                                                          # no gaps, no duplicates
    assert [r["month"] for r in rows() if r["status"] == "estimated"] == ["2026-10"]
    assert all(r["page"] == "3" and r["report"] == "BHM Monthly Shareholder Report Oct 2026" for r in rows())


def test_confirmations_82_3():
    by = {r["month"]: r["return_pct"] for r in rows()}
    for month, value in bh.CONFIRMED_PCT.items():
        assert by[month] == value, month


def compounded(year):
    rs = [float(r["return_pct"]) / 100 for r in rows() if r["month"].startswith(f"{year}-")]
    return (math.prod(1 + r for r in rs) - 1) * 100


def ytd_differences():
    return {y: compounded(y) - float(v) for y, v in ytd().items()}


def test_each_year_compounds_to_its_printed_ytd():
    assert sorted(ytd()) == list(range(2007, 2027))
    for y, d in ytd_differences().items():
        assert abs(d) <= FAIL_PP, (y, d)


def test_against_the_annual_report_totals_82_5():
    for y, pct in bh.ANNUAL_REPORT_PCT.items():
        assert abs(compounded(y) - pct) <= FAIL_PP, (y, compounded(y), pct)


# ---------------------------------------------------------------------------
# M6-1: the series file and the engine
# ---------------------------------------------------------------------------

@pytest.fixture
def series_dir(tmp_path, monkeypatch):
    nd.require(*BH_TABLES)                                                             # decision 214(1)
    d = tmp_path / "series"
    for p in sr.SERIES_DIR.glob("*.json"):
        if p.name != "bh-macro-usd.json":
            (d / p.name).parent.mkdir(parents=True, exist_ok=True)
            (d / p.name).write_bytes(p.read_bytes())
    monkeypatch.setattr(sr, "SERIES_DIR", d)
    path, changed = bh.write(d)
    assert changed
    return d


def test_series_file(series_dir):
    s = sr.load("bh-macro-usd", series_dir)
    assert (s["track"], s["frequency"], s["returns_basis"], s["currency"], s["provenance"], s["vehicle"]) == \
        ("monthly", "monthly", "net_of_fees", "USD", "feeder_nav", "listed_feeder")
    assert s["share_class"] == "USD shares (SEDOL B1NPGV1)" and s["estimated_periods"] == ["2026-10"]
    assert len(s["returns"]) == 236 and s["returns"][0] == {"date": "2007-03-31", "r": 0.001}
    assert s["returns"][-1] == {"date": "2026-10-31", "r": 0.0041}
    for phrase in ("Northern Trust", "Brevan Howard Capital Management", "Cision"):
        assert phrase in s["source"]
    for phrase in ("estimated", "discount", "sub-divided into ten", "© BH Macro Limited", "personal"):
        assert phrase in s["notes"], phrase
    assert bh.write(series_dir) == (series_dir / "bh-macro-usd.json", False)            # byte-stable


def test_every_statistic_and_the_regression_lab_run(series_dir):
    data = ts.tearsheet("bh-macro-usd", view="monthly", series_dir=series_dir)
    assert data["n"] == 236 and data["estimated_periods"] == ["2026-10"] and data["dimson_default"] is True
    assert data["window"]["start"].startswith("2007-03") and data["window"]["end"].startswith("2026-10")
    for model in ("one", "macro", "hm", "tm"):
        out = rg.run("bh-macro-usd", view="monthly", model=model)
        assert out["n"] > 100 and out["coefficients"]


def test_api_and_page_show_the_estimated_month(series_dir):
    from macrolab.app import app
    c = TestClient(app)
    assert "bh-macro-usd" in [s["slug"] for s in c.get("/api/returns/series").json()]
    t = c.get("/api/returns/series/bh-macro-usd/tearsheet").json()
    assert t["estimated_periods"] == ["2026-10"] and t["provenance"] == "feeder_nav"
    js = (PROJECT_ROOT / "static" / "js" / "main.js").read_text(encoding="utf-8")
    assert 'td.classList.add("estimated")' in js and "<strong>Estimated:</strong>" in js


def test_source_table_refuses_bad_rows(tmp_path):
    p = tmp_path / "t.csv"
    p.write_text("month,return_pct,status,report,page,note\n2007-03,0.1,final,r,3,\n", encoding="utf-8")
    with pytest.raises(bh.ImportError_, match="bad row"):                             # not two decimals
        bh.read_table(p)
    p.write_text("month,return_pct,status,report,page,note\n2007-03,0.10,maybe,r,3,\n", encoding="utf-8")
    with pytest.raises(bh.ImportError_, match="bad status"):
        bh.read_table(p)


@nd.needs(".gitignore")
def test_raw_pdfs_and_the_series_are_git_ignored():
    gi = (PROJECT_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "sources/private/raw/" in gi and "data/series/bh-macro-usd.json" in gi
