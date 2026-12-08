"""Decision 210: choosing instruments and series at any scale (the catalog, saved lists, the scale limits) and
importing many at once (several files, one long file, the weekly futures export staged and checked). Synthetic data
only; every store is the test's own (tests/conftest.py)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from macrolab import app as web
from macrolab import catalog
from macrolab import exposure
from macrolab import imports as im
from macrolab import limits
from macrolab import portfolio as pf

LOCAL = TestClient(web.app, base_url="http://127.0.0.1:8000")
CSV = {"Content-Type": "text/csv"}


def _long(tickers, days=20, ret=False):
    head = "date,ticker,return\n" if ret else "date,ticker,close\n"
    rows = []
    for t_i, t in enumerate(tickers):
        p = 100.0 + t_i
        for d in range(days):
            dt = f"2024-{1 + d // 20:02d}-{2 + d % 20:02d}"
            p *= 1.001 + 0.0005 * ((d * 7 + t_i) % 5 - 2)
            rows.append(f"{dt},{t},{(p / 100 - 1) if ret else round(p, 4)}")
    return (head + "\n".join(rows) + "\n").encode()


# ---------------------------------------------------------------------------
# The catalog and saved lists
# ---------------------------------------------------------------------------

def test_catalog_items_have_the_picker_fields():
    j = LOCAL.get("/api/catalog").json()
    assert set(j) >= {"items", "groups", "sectors", "books", "lists", "limits"}
    for it in j["items"]:
        assert set(it) >= {"key", "label", "name", "type", "sector", "frequency"}
        assert it["type"] in catalog.TYPES
    assert j["limits"] == limits.DEFAULTS


def test_labels_strip_the_store_prefixes():
    assert catalog._label("eq-msft", "equity") == "MSFT"
    assert catalog._label("im-my-fund", "import") == "MY-FUND"
    assert catalog._label("ff-smb", "factor") == "SMB"
    assert catalog._label("ES", "futures") == "ES"


def test_saved_lists_save_read_replace_delete():
    r = LOCAL.post("/api/lists/save", json={"name": "Big tech", "keys": ["eq-msft", "eq-nvda", "eq-msft"]})
    assert r.status_code == 200 and r.json()["id"] == "big-tech" and r.json()["keys"] == ["eq-msft", "eq-nvda"]
    assert LOCAL.get("/api/lists/big-tech").json()["keys"] == ["eq-msft", "eq-nvda"]
    r = LOCAL.post("/api/lists/save", json={"name": "Big tech", "keys": ["eq-aapl"]})
    assert r.status_code == 400 and "already exists" in r.json()["detail"]
    assert LOCAL.post("/api/lists/save", json={"name": "Big tech", "keys": ["eq-aapl"], "replace": True}).status_code == 200
    assert [x["id"] for x in LOCAL.get("/api/lists").json()["lists"]] == ["big-tech"]
    assert LOCAL.post("/api/lists/delete", json={"id": "big-tech"}).json() == {"deleted": "big-tech"}
    assert LOCAL.get("/api/lists/big-tech").status_code == 400


@pytest.mark.parametrize("body, words", [
    ({"name": "", "keys": ["a"]}, "Give the list a name"),
    ({"name": "x", "keys": []}, "at least one series"),
    ({"name": "x", "keys": "a,b"}, "a list of names"),
    ({"name": "x", "keys": ["a"], "id": "Bad Id!"}, "lowercase letters"),
])
def test_list_refusals_are_in_words(body, words):
    r = LOCAL.post("/api/lists/save", json=body)
    assert r.status_code == 400 and words in r.json()["detail"]


def test_lists_need_the_local_host():
    other = TestClient(web.app, base_url="http://localhost:8000")
    assert other.post("/api/lists/save", json={"name": "x", "keys": ["a"]}).status_code == 403


# ---------------------------------------------------------------------------
# The scale limits (settings with defaults)
# ---------------------------------------------------------------------------

def test_limits_defaults_and_the_local_setting(monkeypatch):
    assert limits.get("portfolio_inputs") == 1000 and limits.get("book_holdings") == 2000
    monkeypatch.setattr(limits.local_settings, "load", lambda root=None: {"limits": {"portfolio_inputs": 40, "book_holdings": 0}})
    assert limits.get("portfolio_inputs") == 40
    assert limits.get("book_holdings") == 2000                    # not a positive whole number: the default kept
    assert limits.message("portfolio_inputs", 45) == ("The Portfolio Construction Lab takes at most 40 inputs (the setting "
                                                      "portfolio_inputs): remove 5.")


def test_portfolio_input_limit_is_stated(monkeypatch):
    monkeypatch.setattr(limits, "get", lambda name: 3 if name == "portfolio_inputs" else limits.DEFAULTS[name])
    with pytest.raises(pf.PortfolioError, match=r"at most 3 inputs \(the setting portfolio_inputs\): remove 1"):
        pf.panel(["a", "b", "c", "d"])


def test_book_holdings_limit_is_stated(monkeypatch):
    monkeypatch.setattr(limits, "get", lambda name: 2 if name == "book_holdings" else limits.DEFAULTS[name])
    with pytest.raises(exposure.ExposureError, match=r"at most 2 holdings \(the setting book_holdings\): this one has 3"):
        exposure.parse_rows(["ES:c:long:1,NQ:c:long:1,CL:c:short:1"])


# ---------------------------------------------------------------------------
# Importing many at once
# ---------------------------------------------------------------------------

def test_a_long_file_splits_into_one_series_per_ticker():
    parts = im.split_long(_long(["AAA", "bbb"]))
    assert list(parts) == ["AAA", "BBB"]
    t = im.parse_table(parts["AAA"])
    assert t["settings"]["input"] == "price" and t["count"] == 19


def test_a_long_file_without_a_ticker_column_is_refused():
    with pytest.raises(im.ImportError_, match="No ticker column found"):
        im.split_long(b"date,close\n2024-01-02,1\n")


def test_a_long_file_over_the_limit_is_refused(monkeypatch):
    monkeypatch.setattr(limits, "get", lambda name: 2 if name == "bulk_series" else limits.DEFAULTS[name])
    with pytest.raises(im.ImportError_, match=r"at most 2 series \(the setting bulk_series\): this one holds 3"):
        im.split_long(_long(["A", "B", "C"]))


def test_bulk_preview_then_one_confirm_for_the_lot():
    r = LOCAL.post("/api/import/bulk/preview?name=long.csv", content=_long(["AAA", "BBB", "CCC"]), headers=CSV)
    assert r.status_code == 200
    j = r.json()
    assert j["series"] == 3 and [x["ticker"] for x in j["rows"]] == ["AAA", "BBB", "CCC"]
    items = [{"sha256": x["sha256"], "settings": {**x["settings"], "name": x["ticker"], "id": x["suggested_id"]}}
             for x in j["rows"] if x["ticker"] != "BBB"]                        # one row unticked
    out = LOCAL.post("/api/import/bulk/confirm", json={"items": items}).json()
    assert out["imported"] == 2 and out["failed"] == []
    assert sorted(r["id"] for r in im.records()) == ["aaa", "ccc"]


def test_bulk_confirm_lists_a_row_it_cannot_write():
    out = LOCAL.post("/api/import/bulk/confirm", json={"items": [{"sha256": "f" * 64, "settings": {}}]}).json()
    assert out["imported"] == 0 and "Preview the file first" in out["failed"][0]["reason"]
    assert LOCAL.post("/api/import/bulk/confirm", json={"items": []}).status_code == 400


def test_several_files_preview_rows_carry_the_summary():
    p = LOCAL.post("/api/import/preview?name=one.csv", content=b"date,close\n2024-01-02,100\n2024-01-03,101\n2024-01-04,102\n",
                   headers=CSV).json()
    assert set(p["row"]) >= {"file", "rows", "first", "last", "frequency", "input", "warning", "sha256", "settings"}
    assert p["row"]["rows"] == 2 and p["row"]["input"] == "price"


def test_futures_files_are_staged_by_name_and_refused_otherwise(tmp_path):
    r = LOCAL.post("/api/import/futures/stage?name=notes.csv", content=b"x\n", headers=CSV)
    assert r.status_code == 400 and "not a futures export name" in r.json()["detail"]
    r = LOCAL.post("/api/import/futures/stage?name=ES_adj.csv&modified=1700000000000", content=b"time,close\n", headers=CSV)
    assert r.status_code == 200 and r.json()["files"] == ["ES_adj.csv"]
    assert (tmp_path / "futures_staging.test" / "ES_adj.csv").stat().st_mtime == 1700000000.0
    assert LOCAL.post("/api/import/futures/clear").json()["cleared"] == 1
    r = LOCAL.post("/api/import/futures/preview")
    assert r.status_code == 400 and "No futures files staged" in r.json()["detail"]


def test_the_demo_blocks_the_new_writes(monkeypatch):
    monkeypatch.setattr(web, "DEMO", True)
    for path in ("/api/lists/save", "/api/lists/delete", "/api/import/bulk/preview", "/api/import/bulk/confirm",
                 "/api/import/futures/stage", "/api/import/futures/preview", "/api/import/futures/confirm"):
        assert web.demo_blocked("POST", path) in (403, 404), path
