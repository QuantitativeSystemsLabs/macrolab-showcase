"""Decision 197: the import page's parser, routes, store and adapters; Part 3's one list of usable series.

Every test writes to its own import store (tests/conftest.py points `imports.import_dir` at the test's folder)."""

from __future__ import annotations

import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from macrolab import app as web
from macrolab import imports as im
from macrolab import regression as rg
from macrolab import series as sr
from macrolab import tearsheet as ts
from macrolab import usable
import needs as nd                                  # decision 214(1): skip without what a test reads

LOCAL = TestClient(web.app, base_url="http://127.0.0.1:8000")       # the Host the write guard asks for
CSV = {"Content-Type": "text/csv"}


def table(text: str, **settings):
    return im.parse_table(text.encode("utf-8"), settings)


# ---------------------------------------------------------------------------
# 4.1 The parser
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text, fmt", [
    ("date,close\n2026-01-05,100\n2026-01-06,101\n2026-01-07,102\n", "ymd"),
    ("date,close\n01/13/2026,100\n01/14/2026,101\n01/15/2026,102\n", "mdy"),     # a month above 12 is impossible
    ("date,close\n13/01/2026,100\n14/01/2026,101\n15/01/2026,102\n", "dmy"),
])
def test_each_date_format_is_detected(text, fmt):
    t = table(text)
    assert t["settings"]["date_format"] == fmt and t["count"] == 2 and t["needs"] == []


def test_an_ambiguous_day_month_asks_and_then_reads():
    text = "date,return\n01/02/2025,1.2\n02/03/2025,0.5\n03/04/2025,-0.3\n"
    t = table(text)
    assert t["needs"][0]["setting"] == "date_format" and set(t["needs"][0]["choices"]) == {"mdy", "dmy"}
    assert "returns" not in t                                   # nothing read until the user answers
    assert table(text, date_format="dmy")["start"] == "2025-02-28"       # 01/02 = 1 February -> its month end
    assert table(text, date_format="mdy")["start"] == "2025-01-31"


@pytest.mark.parametrize("sep", [",", ";", "\t", "|"])
def test_delimiters(sep):
    t = table(f"date{sep}close\n2026-01-05{sep}100\n2026-01-06{sep}110\n")
    assert t["settings"]["delimiter"] == sep and t["returns"] == pytest.approx([0.10])


def test_prices_become_returns_on_the_later_date():
    t = table("date,close\n2026-01-05,100\n2026-01-06,110\n2026-01-07,99\n")
    assert t["settings"]["input"] == "price"
    assert t["dates"] == ["2026-01-06", "2026-01-07"] and t["returns"] == pytest.approx([0.10, -0.10])


def test_returns_in_percent_and_decimal():
    pct = table("date,return\n2025-01-31,1.2\n2025-02-28,-0.5\n2025-03-31,2.0\n")
    assert pct["settings"]["input"] == "return" and pct["settings"]["unit"] == "percent"
    assert pct["returns"] == pytest.approx([0.012, -0.005, 0.02])
    dec = table("date,return\n2025-01-31,0.012\n2025-02-28,-0.005\n2025-03-31,0.02\n")
    assert dec["settings"]["unit"] == "decimal" and dec["returns"] == pytest.approx([0.012, -0.005, 0.02])
    sign = table("date,return\n2025-01-31,1.2%\n2025-02-28,-0.5%\n")
    assert sign["returns"] == pytest.approx([0.012, -0.005])                # a % sign is read as percent
    over = table("date,return\n2025-01-31,0.012\n2025-02-28,-0.005\n", unit="percent")
    assert over["returns"] == pytest.approx([0.00012, -0.00005])            # the guess is a setting


def test_rows_refused_with_row_number_and_reason():
    t = table("date,close\n2026-01-05,100\n2026-01-05,101\n2026-01-06,abc\n2026-01-07,-3\n2026-13-40,5\n"
              "2026-01-08,104\n2026-01-09,108.16\n")
    by_row = {r["row"]: r["reason"] for r in t["refused"] if r["kind"] != "straddle"}
    assert "already appears on row 2" in by_row[3]                 # a duplicate date
    assert by_row[4] == "'abc' is not a number: put a number in column 'close' or delete the row"
    assert "not positive" in by_row[5]
    assert "is not YYYY-MM-DD" in by_row[6]
    # decision 201(2): the return from 2026-01-05 to 2026-01-08 spans refused rows and is left out
    assert any(r["kind"] == "straddle" and "2026-01-05 to 2026-01-08" in r["reason"] for r in t["refused"])
    assert t["count"] == 1 and t["returns"] == pytest.approx([0.04]) and t["dates"] == ["2026-01-09"]


def test_a_return_at_or_below_minus_100_percent_is_refused():
    t = table("date,return\n2025-01-31,0.01\n2025-02-28,-1.0\n2025-03-31,0.02\n", unit="decimal")
    assert [r["row"] for r in t["refused"]] == [3] and "−100%" in t["refused"][0]["reason"]


def test_gaps_are_reported_not_filled():
    t = table("date,close\n2026-01-05,100\n2026-01-06,101\n2026-01-20,102\n2026-01-21,103\n")
    assert t["settings"]["frequency"] == "daily"
    assert t["gaps"] == [{"from": "2026-01-06", "to": "2026-01-20", "days": 14}] and t["count"] == 3


def test_frequency_is_detected_and_changeable():
    m = table("date,return\n2025-01-31,1\n2025-02-28,2\n2025-03-31,3\n")
    assert m["settings"]["frequency"] == "monthly"
    w = table("date,close\n2026-01-02,100\n2026-01-09,101\n2026-01-16,102\n")
    assert w["settings"]["frequency"] == "weekly"
    assert table("date,close\n2026-01-02,100\n2026-01-09,101\n2026-01-16,102\n", frequency="daily")["gaps"]


def test_other_currencies_are_refused_with_the_sentence():
    with pytest.raises(im.ImportError_, match="Currencies other than USD are not supported yet"):
        table("date,close\n2026-01-05,100\n2026-01-06,101\n", currency="EUR")
    with pytest.raises(im.ImportError_, match="Currencies other than USD"):
        table("date,close,currency\n2026-01-05,100,EUR\n2026-01-06,101,EUR\n")


def test_the_20_mb_limit():
    with pytest.raises(im.ImportError_, match="the limit is 20 MB"):
        im.parse_table(b"x" * (im.MAX_BYTES + 1))


def test_plain_language_refusals_for_unusable_files():
    with pytest.raises(im.ImportError_, match="No date column"):
        table("a,b\nx,1\ny,2\n")
    with pytest.raises(im.ImportError_, match="No numeric column"):
        table("date,name\n2026-01-05,a\n2026-01-06,b\n")
    with pytest.raises(im.ImportError_, match="fewer than two rows"):
        table("date,close\n2026-01-05,100\n")


def test_optional_columns_volume_sector_multiplier():
    t = table("date,close,volume,sector,multiplier\n2026-01-05,100,10,Tech,50\n2026-01-06,101,12,Tech,50\n")
    assert t["volume_present"] and t["sector"] == "Tech" and t["multiplier"] == 50
    assert t["optional_columns"] == {"volume": "volume", "sector": "sector", "multiplier": "multiplier"}


def test_suggest_id():
    assert im.suggest_id("My Fund (Class A) 2024!") == "my-fund-class-a-2024"
    assert im.suggest_id("") == "series"


# ---------------------------------------------------------------------------
# 4.2 The routes
# ---------------------------------------------------------------------------

PRICES = b"date,close,volume\n2026-01-05,100,1000\n2026-01-06,101,1100\n2026-01-07,102,900\n"


def _preview(data=PRICES, name="acme.csv", settings=None):
    q = f"/api/import/preview?name={name}" + (f"&settings={json.dumps(settings)}" if settings else "")
    return LOCAL.post(q, content=data, headers=CSV)


def test_preview_writes_nothing_and_confirm_writes():
    p = _preview()
    assert p.status_code == 200 and p.json()["count"] == 2 and p.json()["meta"]["id"] == "acme"
    assert not im.series_dir().exists() or not list(im.series_dir().iterdir())
    c = LOCAL.post("/api/import/confirm", json={"sha256": p.json()["sha256"], "settings": {"type": "stock"}})
    assert c.status_code == 200 and c.json()["slug"] == "im-acme"
    assert (im.series_dir() / "im-acme.json").exists() and (im.series_dir() / "im-acme.bars.csv").exists()
    assert sr.load("im-acme")["vehicle"] == "imported" and sr.exists("im-acme")


def test_replace_needs_the_flag_and_delete_removes():
    p = _preview()
    assert LOCAL.post("/api/import/confirm", json={"sha256": p.json()["sha256"]}).status_code == 200
    p2 = _preview(PRICES.replace(b"102", b"103"))
    assert p2.json()["exists"] is True
    again = LOCAL.post("/api/import/confirm", json={"sha256": p2.json()["sha256"]})
    assert again.status_code == 400 and "already exists" in again.json()["detail"]
    ok = LOCAL.post("/api/import/confirm", json={"sha256": p2.json()["sha256"], "replace": True})
    assert ok.status_code == 200 and ok.json()["replaced"] is True
    assert sr.load("im-acme")["returns"][-1]["r"] == pytest.approx(103 / 101 - 1)
    assert LOCAL.post("/api/import/delete", json={"id": "acme"}).status_code == 200
    assert not (im.series_dir() / "im-acme.json").exists() and not sr.exists("im-acme")
    assert LOCAL.post("/api/import/delete", json={"id": "acme"}).status_code == 400


def test_confirm_without_a_preview_is_refused():
    r = LOCAL.post("/api/import/confirm", json={"sha256": "0" * 64})
    assert r.status_code == 400 and "Preview the file first" in r.json()["detail"]


@pytest.mark.parametrize("method, path", [("post", "/api/import/confirm"), ("post", "/api/import/delete"),
                                          ("post", "/api/import/holdings/confirm"),
                                          ("post", "/api/import/holdings/delete")])
def test_the_host_guard_on_every_write_route(method, path):
    r = getattr(TestClient(web.app), method)(path, json={})
    assert r.status_code == 403 and "Host header" in r.json()["detail"]


def test_the_host_guard_on_the_file_routes():
    r = TestClient(web.app).post("/api/import/preview?name=a.csv", content=PRICES, headers=CSV)
    assert r.status_code == 403
    assert LOCAL.post("/api/import/preview?name=a.csv", content=PRICES,
                      headers={"Content-Type": "application/json"}).status_code == 415


def test_demo_answers_403_and_hides_the_page(monkeypatch):
    monkeypatch.setattr(web, "DEMO", True)
    for path in ("/api/import/preview", "/api/import/confirm", "/api/import/delete", "/api/import/holdings",
                 "/api/import/holdings/confirm", "/api/import/holdings/delete"):
        assert web.demo_blocked("POST", path) == 403
    assert web.demo_blocked("GET", "/import") == 404
    assert "Import data" not in web.header_html("home")
    monkeypatch.setattr(web, "DEMO", False)
    assert 'href="/import"' in web.header_html("home")


def test_templates_are_served():
    j = LOCAL.get("/api/import/templates").json()
    assert {t["key"] for t in j["templates"]} == {"price-series", "manager-returns", "holdings"}
    r = LOCAL.get("/api/import/template/holdings")
    assert r.status_code == 200 and r.text.startswith("identifier,quantity,unit,side")
    assert "attachment" in r.headers["content-disposition"]


def test_every_template_reads_cleanly():
    for key in ("price-series", "manager-returns"):
        t = im.parse_table(im.TEMPLATES[key]["text"].encode())
        assert t["refused"] == [] and t["needs"] == [] and t["count"] >= 5
    h = im.parse_holdings(im.TEMPLATES["holdings"]["text"].encode())
    assert h["refused"] == [] and len(h["rows"]) == 3


# ---------------------------------------------------------------------------
# 4.3 An imported monthly manager series in Manager Attribution
# ---------------------------------------------------------------------------

def _manager_csv() -> bytes:
    s = sr.load("synthetic-manager")
    rows = "\n".join(f"{r['date']},{r['r']!r}" for r in s["returns"])
    return f"date,return\n{rows}\n".encode()


def _nums(x, out=None, path=""):
    out = {} if out is None else out
    if isinstance(x, dict):
        for k, v in x.items():
            _nums(v, out, f"{path}.{k}")
    elif isinstance(x, list):
        for i, v in enumerate(x):
            _nums(v, out, f"{path}[{i}]")
    elif isinstance(x, (int, float)) and not isinstance(x, bool):
        out[path] = x
    return out


def _import_manager():
    p = _preview(_manager_csv(), "manager.csv", {"unit": "decimal", "type": "manager", "id": "mgr"})
    assert p.status_code == 200, p.json()
    c = LOCAL.post("/api/import/confirm", json={"sha256": p.json()["sha256"],
                                                "settings": {"unit": "decimal", "type": "manager", "id": "mgr"}})
    assert c.status_code == 200, c.json()
    return "im-mgr"


@nd.needs("data/factors/spy.csv", "data/factors/dtb3.csv")
def test_imported_manager_tear_sheet_equals_the_built_in_series():
    slug = _import_manager()
    a, b = ts.tearsheet("synthetic-manager", view="monthly"), ts.tearsheet(slug, view="monthly")
    assert a["n"] == b["n"] == 69
    na, nb = _nums(a["metrics"]), _nums(b["metrics"])
    assert na.keys() == nb.keys() and all(na[k] == nb[k] for k in na)
    assert _nums(a["rolling12"]["summary"]) == _nums(b["rolling12"]["summary"])
    assert slug in [r["slug"] for r in LOCAL.get("/api/returns/series").json() if r["group"] == "imported"]


def test_imported_manager_monthly_fama_french_equals_the_built_in_series():
    from macrolab import french
    if not french.available():
        pytest.skip("French's files are not on this machine (update --source ff)")
    slug = _import_manager()
    a = rg.run("synthetic-manager", view="monthly", model="ff3")
    b = rg.run(slug, view="monthly", model="ff3")
    assert a["n"] == b["n"]
    for ca, cb in zip(a["coefficients"], b["coefficients"]):
        assert ca["name"] == cb["name"] and ca["estimate"] == cb["estimate"] and ca["se_nw"] == cb["se_nw"]
    assert a["r2"] == b["r2"]


# ---------------------------------------------------------------------------
# 4.4 Holdings and books
# ---------------------------------------------------------------------------

def test_holdings_matched_and_unmatched():
    _preview()
    LOCAL.post("/api/import/confirm", json={"sha256": _preview().json()["sha256"]})
    data = b"identifier,quantity,unit,side\nES,2,contracts,long\nacme,5000,usd,short\nnobody,10,shares,long\nZN,0,usd,long\n"
    h = LOCAL.post("/api/import/holdings?name=b.csv", content=data, headers=CSV).json()
    rows = {r["identifier"]: r for r in h["rows"]}
    assert rows["ES"]["kind"] == "futures" and rows["acme"]["key"] == "im-acme" and rows["acme"]["risk"] is True
    assert h["unmatched"] == ["nobody"]
    assert [r["row"] for r in h["refused"]] == [5] and "positive" in h["refused"][0]["reason"]


@nd.needs("data/factors/dtb3.csv")
def test_a_saved_usd_book_opens_in_portfolio_risk():
    from macrolab import exposure, risk
    p = _preview()
    LOCAL.post("/api/import/confirm", json={"sha256": p.json()["sha256"]})
    data = b"identifier,quantity,unit,side\nacme,25000,usd,long\nnobody,10,shares,long\n"
    h = LOCAL.post("/api/import/holdings?name=my book.csv", content=data, headers=CSV).json()
    s = LOCAL.post("/api/import/holdings/confirm", json={"sha256": h["sha256"], "name": "My book"})
    assert s.status_code == 200 and s.json()["risk_rows"] == ["im-acme:usd:long:25000"]
    assert s.json()["waiting"] == ["nobody"] and s.json()["risk_link"] == "/factors?book=my-book"       # decision 198(2)(4): opened by identifier
    hold = exposure.holdings(["im-acme:usd:long:25000"])
    assert hold["source"] == "hypothetical" and hold["notionals_usd"] == {"im-acme": 25000.0}
    assert [b["id"] for b in LOCAL.get("/api/import/list").json()["books"]] == ["my-book"]
    assert LOCAL.post("/api/import/holdings/delete", json={"id": "my-book"}).status_code == 200


@nd.needs("data/factors/dtb3.csv")
def test_an_imported_daily_series_is_a_portfolio_risk_instrument():
    from macrolab import exposure
    p = _preview()
    LOCAL.post("/api/import/confirm", json={"sha256": p.json()["sha256"], "settings": {"type": "stock"}})
    keys = [i["slug"] for i in exposure.instruments()]
    assert "im-acme" in keys
    r, desc = exposure.load_target("im-acme")
    assert list(r.index.strftime("%Y-%m-%d")) == ["2026-01-06", "2026-01-07"] and desc["kind"] == "instrument"


# ---------------------------------------------------------------------------
# Part 3: one list of usable series; the Equity Lab lists imported stocks
# ---------------------------------------------------------------------------

def test_usable_lists_built_in_and_imported():
    p = _preview()
    LOCAL.post("/api/import/confirm", json={"sha256": p.json()["sha256"], "settings": {"type": "stock"}})
    u = usable.series()
    keys = {x["key"]: x for x in u}
    assert keys["im-acme"]["source"] == "import" and set(keys["im-acme"]["labs"]) == {"manager", "risk", "equity"}
    builtin = [x for x in u if x["source"] == "built-in"]
    assert {x["key"] for x in builtin} == {r["slug"] for r in ts.series_list()}       # built-ins as today
    assert all("manager" in x["labs"] for x in usable.series(lab="manager"))
    with pytest.raises(ValueError):
        usable.series(lab="nowhere")


def test_equity_lab_lists_and_analyses_an_imported_stock():
    from macrolab import equities
    p = _preview(name="acme.csv")
    LOCAL.post("/api/import/confirm", json={"sha256": p.json()["sha256"], "settings": {"type": "stock"}})
    rows = [r for r in equities.rows(lib={"version": 1, "stocks": {}}, beta=lambda s: None) if r["source"] == "imported"]
    assert [r["ticker"] for r in rows] == ["ACME"] and rows[0]["status"] == equities.IMPORTED


def test_weekly_imports_are_stored_but_not_offered_to_manager_attribution():
    data = b"date,close\n2026-01-02,100\n2026-01-09,101\n2026-01-16,102\n2026-01-23,103\n"
    p = _preview(data, "weekly.csv")
    assert p.json()["settings"]["frequency"] == "weekly"
    assert LOCAL.post("/api/import/confirm", json={"sha256": p.json()["sha256"]}).status_code == 200
    s = im.summary(im.load_record("im-weekly"))
    assert s["used_in"] == [] and "im-weekly" not in [r["slug"] for r in usable.manager_rows()]


def test_the_command_line_shares_the_parser():
    from macrolab import instrument_import as ii
    src = (ii.__file__ and open(ii.__file__, encoding="utf-8").read())
    assert "imports.parse_table(" in src


# ---------------------------------------------------------------------------
# Decision 201: the percent guess by implied volatility, refused prices, fees as a setting
# ---------------------------------------------------------------------------

def _days(n):
    import datetime as dt
    d, out = dt.date(2025, 1, 2), []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def _series_csv(values, fmt):
    return "date,return\n" + "\n".join(f"{d},{v:{fmt}}" for d, v in zip(_days(len(values)), values)) + "\n"


def test_a_daily_percent_series_with_small_values_is_guessed_percent():
    rng = np.random.default_rng(201)
    vals = rng.normal(0.01, 0.15, 250)                              # a bond fund in percent: median |x| about 0.1
    assert np.median(np.abs(vals)) < 0.2 and np.max(np.abs(vals)) < 1.0      # today's rule would read decimal
    t = table(_series_csv(vals, ".3f"))
    assert t["settings"]["unit"] == "percent" and t["guesses"]["unit"] == "percent"
    assert 0.005 <= t["implied_vol"] <= 1.5 and "vol_warning" not in t
    assert t["implied_vol"] == pytest.approx(np.std(np.round(vals, 3) / 100, ddof=1) * np.sqrt(252), rel=1e-12)


def test_a_daily_decimal_stock_series_stays_decimal():
    rng = np.random.default_rng(7)
    t = table(_series_csv(rng.normal(0.0005, 0.02, 250), ".5f"))
    assert t["settings"]["unit"] == "decimal" and 0.2 < t["implied_vol"] < 0.45


def test_the_synthetic_manager_series_in_decimal_stays_decimal():
    s = sr.load("synthetic-manager")
    text = "date,return\n" + "\n".join(f"{r['date']},{r['r']!r}" for r in s["returns"]) + "\n"
    t = table(text)
    assert t["settings"]["unit"] == "decimal" and t["settings"]["frequency"] == "monthly"
    assert t["returns"] == [r["r"] for r in s["returns"]]


def test_the_volatility_warning_at_both_bounds():
    rng = np.random.default_rng(3)
    pct = _series_csv(rng.normal(0.01, 0.15, 250), ".3f")
    hi = table(pct, unit="decimal")
    assert hi["implied_vol"] > 1.5 and hi["vol_warning"].startswith("At this setting the series' annualised volatility")
    dec = _series_csv(rng.normal(0.0002, 0.002, 250), ".5f")       # decimal returns read as percent: far too calm
    lo = table(dec, unit="percent")
    assert lo["implied_vol"] < 0.005 and "check whether the returns are percent or decimal" in lo["vol_warning"]
    assert "implied_vol" not in table("date,close\n2026-01-05,100\n2026-01-06,101\n2026-01-07,102\n")   # prices: none


def test_a_refused_middle_price_row_leaves_its_straddling_return_out_and_named():
    t = table("date,close\n2026-01-05,100\n2026-01-06,-5\n2026-01-07,110\n2026-01-08,121\n")
    assert t["dates"] == ["2026-01-08"] and t["returns"] == pytest.approx([0.10])
    msgs = [r["reason"] for r in t["refused"]]
    assert "The return from 2026-01-05 to 2026-01-07 spans refused row 3 and is left out." in msgs
    assert len(t["refused"]) == 2                                  # the refused price and the straddling return
    bad_date = table("date,close\n2026-01-05,100\n2026-99-99,5\n2026-01-07,110\n2026-01-08,121\n")
    assert bad_date["dates"] == ["2026-01-08"]                     # placed by its line in the file


def test_a_refused_first_or_last_price_row_changes_nothing_else():
    first = table("date,close\n2026-01-04,-1\n2026-01-05,100\n2026-01-06,110\n2026-01-07,121\n")
    last = table("date,close\n2026-01-05,100\n2026-01-06,110\n2026-01-07,121\n2026-01-08,abc\n")
    for t in (first, last):
        assert t["dates"] == ["2026-01-06", "2026-01-07"] and t["returns"] == pytest.approx([0.10, 0.10])
        assert len(t["refused"]) == 1 and t["refused"][0]["kind"] != "straddle"


def test_the_fee_setting_round_trips_and_old_records_keep_their_basis():
    p = _preview(settings={"type": "manager"})
    assert p.json()["meta"]["returns_basis"] == "net_of_fees" and p.json()["fees"] == im.FEES
    c = LOCAL.post("/api/import/confirm", json={"sha256": p.json()["sha256"],
                                                "settings": {"type": "manager", "returns_basis": "gross_of_fees"}})
    assert c.status_code == 200
    assert im.load_record("im-acme")["returns_basis"] == "gross_of_fees"
    assert sr.load("im-acme")["returns_basis"] == "gross_of_fees"
    assert _preview(settings={"type": "stock"}).json()["meta"]["returns_basis"] == "gross_of_fees"
    old = im.load_record("im-acme")
    del old["returns_basis"]                                       # a record saved before decision 201
    assert im.as_series(old)["returns_basis"] == "net_of_fees"     # the type's rule, as before
    old["type"] = "stock"
    assert im.as_series(old)["returns_basis"] == "gross_of_fees"
    with pytest.raises(im.ImportError_, match="net of fees or gross of fees"):
        im._meta({"type": "stock", "name": "x", "returns_basis": "maybe"})
