"""Decision 198 (brief equity-book): the registry of risk models, any daily series in the book, shares rows, named books,
the equity book's measures, the model-based fallback, the asynchrony note and the historical episodes.

Every import writes to the test's own store (tests/conftest.py); tests that need the stored factor files, the futures
store or the Equity Lab's stocks skip where those are absent (the runner)."""

from __future__ import annotations

import datetime as dt
import json
import math
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from macrolab import app as web
from macrolab import book_measures as bm
from macrolab import episodes as ep
from macrolab import exposure as ex
from macrolab import factor_set as fs
from macrolab import factors as fx
from macrolab import imports as im
from macrolab import risk
from macrolab import risk_models as rm
import needs as nd                                  # decision 214(1): skip without what a test reads

LOCAL = TestClient(web.app, base_url="http://127.0.0.1:8000")

needs_factors = pytest.mark.skipif(
    not all(fx.factor_path(t).exists() for t in ("spy", "xlk", "smh", "dtb3")),
    reason="the Lab 1 factor files are local and git-ignored (rebuild with update --source lab1_yahoo)")
needs_futures = pytest.mark.skipif(not (risk.FUTURES_DIR / "ES.json").exists(),
                                   reason="the futures store is local and git-ignored")


def _days(n, start=dt.date(2024, 1, 2)):
    d, out = start, []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def _import(ident, rows, header="date,close", typ="stock", extra=None):
    """An import through the page's own path (parse, confirm), in the test's store."""
    text = header + "\n" + "\n".join(rows) + "\n"
    s = {"type": typ, "name": ident, "id": ident, **(extra or {})}
    return im.confirm(text.encode("utf-8"), f"{ident}.csv", s)


# ---------------------------------------------------------------------------
# 1. Macro unchanged (the objects of before) and 2. the registry
# ---------------------------------------------------------------------------

def test_macro_answers_with_the_objects_of_before():
    assert fs.active() is fs.MACRO_MODEL
    assert fs.FACTORS is fs.MACRO_FACTORS and fs.KEYS is fs.MACRO_KEYS and fs.BY_KEY is fs.MACRO_BY_KEY
    assert fs.FACTOR_SERIES is fs.MACRO_FACTOR_SERIES and fs.METHOD is fs.MACRO_METHOD
    from macrolab import stress
    assert stress.STRESS_PRESETS is stress.MACRO_STRESS_PRESETS
    with fs.using("macro"):
        assert fs.FACTORS is fs.MACRO_FACTORS


def test_the_registry_lists_every_model():
    keys = [m["key"] for m in rm.listing()]
    assert keys == ["macro", "ff3", "carhart", "ff5", "ff5mom", "etf", "sector"]
    with pytest.raises(ValueError, match="risk model must be one of"):
        rm.get("bogus")
    assert LOCAL.get("/api/factors/series", params={"model": "bogus"}).status_code == 400


def test_the_default_model_follows_the_book(tmp_path):
    assert rm.default_for(["ES", "ZN"]) == "macro" and rm.default_for([]) == "macro"
    _import("acme", [f"{d},{100 + i}" for i, d in enumerate(_days(5))])
    assert rm.is_stock("im-acme") and rm.default_for(["ES", "im-acme"]) == "carhart"
    j = LOCAL.get("/api/factors/series", params={"hyp": "ES:usd:long:1000,im-acme:usd:long:1000"}).json()
    assert j["default_model"] == "carhart" and j["model"]["key"] == "carhart"
    assert j["out_of_scope"].startswith("Out of scope: options")


def test_the_fama_french_presets_and_factors():
    ff = {k: rm._FF_SETS[k] for k in ("ff3", "carhart", "ff5", "ff5mom")}
    assert ff["ff3"][1] == ["mkt_rf", "smb", "hml"] and ff["carhart"][2] is True and ff["ff5mom"][2] is True
    assert rm.FF_PRESETS == {"mkt_rf": -10.0, "smb": -3.0, "hml": -3.0, "rmw": -2.0, "cma": -2.0, "mom": -5.0}
    assert (rm.MARKET_PRESET, rm.ETF_PRESET, rm.SECTOR_PRESET) == (-10.0, -3.0, -5.0)


def test_a_model_without_its_data_is_listed_with_its_sentence(monkeypatch):
    from macrolab import french
    monkeypatch.setattr(french, "available", lambda *a, **k: False)
    rows = {m["key"]: m for m in rm.listing()}
    assert rows["ff3"]["missing"] == french.MISSING_TEXT and rows["macro"]["missing"] is None
    with fs.using(rm.get("ff3")):
        with pytest.raises(ValueError, match=french.MISSING_TEXT[:20]):
            fs.panel()


@needs_factors
def test_fama_french_is_estimated_to_french_last_date():
    m = rm.get("ff3")
    assert m.est_end and m.notes == [rm.FF_END.format(date=m.est_end)]
    with fs.using(m):
        p = fs.panel(252, "daily", use=fs.normalise_use("mkt_rf,smb,hml"))
    assert p.data.index.max().date().isoformat() <= m.est_end
    assert rm.FF_END.format(date=m.est_end) in p.echo()["notes"]


# ---------------------------------------------------------------------------
# 3. Market + sector, restricted
# ---------------------------------------------------------------------------

@needs_factors
def test_market_plus_sector_recovers_the_market_and_its_own_leg_only():
    lev = fx.load_factor("spy")["return"].dropna()
    xlk = fx.load_factor("xlk")["return"].dropna()
    smh = fx.load_factor("smh")["return"].dropna()
    idx = lev.index.intersection(xlk.index).intersection(smh.index)[-400:]
    rf = pd.Series(fx.risk_free_for(list(idx), "daily"), index=idx)
    mkt = lev[idx] - rf
    leg = xlk[idx] - lev[idx]
    noise = np.random.default_rng(198).normal(0, 1e-5, len(idx))
    r = rf + 1.2 * mkt + 0.8 * leg + noise                          # a stock's total return (r − rf is its excess)
    growth = np.concatenate([[1.0], 1 + r.to_numpy()[1:]])          # the first date's price is the base: no return
    price = 100 * np.cumprod(growth)
    rows = [f"{d.date()},{p:.10f}" for d, p in zip(idx, price)]
    text = "date,close,sector\n" + "\n".join(f"{x},Technology" for x in rows) + "\n"
    im.confirm(text.encode("utf-8"), "synth-tech.csv", {"type": "stock", "name": "synth-tech", "id": "synth-tech"})
    text2 = "date,close,sector\n" + "\n".join(f"{x},Semiconductors" for x in rows) + "\n"
    im.confirm(text2.encode("utf-8"), "synth-chip.csv", {"type": "stock", "name": "synth-chip", "id": "synth-chip"})
    text3 = "date,close\n" + "\n".join(rows) + "\n"
    im.confirm(text3.encode("utf-8"), "synth-plain.csv", {"type": "stock", "name": "synth-plain", "id": "synth-plain"})
    assert rm.industry_of("im-synth-tech") == "ind_xlk" and rm.industry_of("im-synth-chip") == "ind_smh"
    held = ["im-synth-tech", "im-synth-chip", "im-synth-plain"]
    m = rm.get("sector", held)
    assert [f["key"] for f in m.factors] == ["mkt", "ind_xlk", "ind_smh"]
    with fs.using(m):
        r1 = ex.regress("im-synth-tech", 300, "daily", use=fs.normalise_use("mkt,ind_xlk,ind_smh"))
        b = ex.betas_of(r1)
        assert b["mkt"] == pytest.approx(1.2, abs=2e-3) and b["ind_xlk"] == pytest.approx(0.8, abs=2e-3)
        e = ex.effective("im-synth-tech", 300, "daily", use=fs.normalise_use("mkt,ind_xlk,ind_smh"))
        assert e["betas"].get("ind_smh", 0.0) == 0.0                # exactly 0 on another leg (not a regressor)
        assert "its own industry leg" in " ".join(r1["notes"])
        r3 = ex.regress("im-synth-plain", 300, "daily", use=fs.normalise_use("mkt,ind_xlk,ind_smh"))
        assert [c["factor"] for c in r3["coefficients"] if c["lag"] == 0 and c["factor"] != "alpha"] == ["mkt"]
        assert rm.NO_INDUSTRY.format(key="im-synth-plain") in " ".join(r3["notes"])


# ---------------------------------------------------------------------------
# 4. Shares, stale marking, the returns-only refusal, fractional shares, imported futures
# ---------------------------------------------------------------------------

def test_shares_are_priced_at_the_last_stored_close(monkeypatch):
    days = _days(4, dt.date.today() - dt.timedelta(days=8))
    _import("acme", [f"{d},{p}" for d, p in zip(days, (100, 101, 102, 103.5))])
    h = ex.hypothetical(ex.parse_rows(["acme:sh:long:150"]))
    row = h["rows"][0]
    assert row["series"] == "im-acme" and row["price"] == "103.5" and row["price_date"] == days[-1].isoformat()
    assert row["notional_usd"] == 150 * 103.5 and row["stale"] is False
    old = _days(4, dt.date(2026, 1, 5))
    _import("old", [f"{d},{p}" for d, p in zip(old, (10, 11, 12, 13))])
    r = ex.hypothetical(ex.parse_rows(["old:sh:short:10"]))["rows"][0]
    assert r["stale"] is True and r["notional_usd"] == -130.0 and "stale" in r["note"]


@nd.needs("data/factors/dtb3.csv")
def test_a_returns_only_series_refuses_shares():
    _import("rets", [f"{d},{v}" for d, v in zip(_days(5), (0.01, -0.02, 0.005, 0.0, 0.01))], header="date,return",
            extra={"input": "return", "unit": "decimal"})
    with pytest.raises(ex.ExposureError, match="holds returns only, not prices: enter it in dollars"):
        ex.hypothetical(ex.parse_rows(["rets:sh:long:10"]))
    assert ex.hypothetical(ex.parse_rows(["rets:usd:long:1000"]))["notionals_usd"] == {"im-rets": 1000.0}


def test_whole_shares_unless_fractional_is_ticked():
    _import("acme", [f"{d},{p}" for d, p in zip(_days(3), (100, 101, 102))])
    with pytest.raises(ex.ExposureError, match="whole number"):
        ex.hypothetical(ex.parse_rows(["acme:sh:long:1.5"]))
    tok = bm.FRACTIONAL.set(True)
    try:
        assert ex.hypothetical(ex.parse_rows(["acme:sh:long:1.5"]))["notionals_usd"]["im-acme"] == 153.0
    finally:
        bm.FRACTIONAL.reset(tok)
    r = LOCAL.get("/api/factors/book", params={"hyp": "acme:sh:long:1.5", "frac": "1"})
    assert r.status_code == 200 and r.json()["book"]["family_notionals_usd"] == {"im-acme": 153.0}
    assert LOCAL.get("/api/factors/book", params={"hyp": "acme:sh:long:1.5"}).status_code == 400


def test_imported_futures_price_with_their_multiplier():
    text = "date,close,multiplier\n" + "\n".join(f"{d},{p},50" for d, p in zip(_days(4), (4000, 4010, 4020, 4030))) + "\n"
    im.confirm(text.encode("utf-8"), "fut.csv", {"type": "futures", "name": "fut", "id": "fut"})
    r = ex.hypothetical(ex.parse_rows(["fut:c:short:2"]))["rows"][0]
    assert r["notional_usd"] == -2 * 50 * 4030 and r["multiplier"] in ("50", "50.0") and r["contracts"] == 2
    _import("acme", [f"{d},{p}" for d, p in zip(_days(3), (100, 101, 102))])
    with pytest.raises(ex.ExposureError, match="futures import with a multiplier"):
        ex.hypothetical(ex.parse_rows(["acme:c:long:1"]))


@needs_futures
def test_a_non_daily_series_is_refused_naming_its_frequency():
    text = "date,return\n" + "\n".join(f"2025-{m:02d}-28,0.01" for m in range(1, 7)) + "\n"
    im.confirm(text.encode("utf-8"), "mon.csv", {"type": "manager", "name": "mon", "id": "mon", "unit": "decimal",
                                                  "frequency": "monthly"})
    with pytest.raises(bm.BookError, match="monthly series"):
        bm.returns("im-mon")


# ---------------------------------------------------------------------------
# 5. Named books
# ---------------------------------------------------------------------------

def test_a_named_book_opens_by_identifier_and_is_matched_again():
    _import("acme", [f"{d},{p}" for d, p in zip(_days(3), (100, 101, 102))])
    _import("gone", [f"{d},{p}" for d, p in zip(_days(3), (10, 11, 12))])
    data = (b"identifier,quantity,unit,side\nES,2,contracts,long\nZN,150000,usd,short\nacme,100,shares,long\n"
            b"gone,5,shares,short\nnobody,1,shares,long\n")
    s = im.save_book(data, "mybook.csv", "My book", "my-book")
    assert s["risk_link"] == "/factors?book=my-book"
    im.delete("gone")                                               # matched at save time, not any more
    j = LOCAL.get("/api/factors/named-book", params={"book": "my-book"}).json()
    assert j["hyp"] == ["ES:c:long:2", "ZN:usd:short:150000", "im-acme:sh:long:100"]
    assert [w["identifier"] for w in j["waiting"]] == ["gone", "nobody"]
    assert LOCAL.get("/api/factors/named-book", params={"book": "none-such"}).status_code == 404
    assert [b["id"] for b in LOCAL.get("/api/factors/books").json()["books"]] == ["my-book"]


# ---------------------------------------------------------------------------
# 6. The measures, by hand; the replays; the episode coverage refusal
# ---------------------------------------------------------------------------

def test_the_measures_by_hand():
    n = {"A": 600.0, "B": -300.0, "C": 100.0}
    betas = {"A": {"beta": 1.5, "rows": 252}, "B": {"beta": 0.5, "rows": 252}, "C": {"beta": None, "rows": 30,
                                                                                   "reason": bm.TOO_FEW}}
    advs = {"A": 1000.0, "B": None, "C": 50.0}
    m = bm.measures(n, account=10000.0, blume=False, participation=0.2, betas=betas, advs=advs)
    e = m["exposure"]
    assert (e["long_usd"], e["short_usd"], e["gross_usd"], e["net_usd"]) == (700.0, -300.0, 1000.0, 400.0)
    assert e["gross"] == pytest.approx(0.1)
    assert m["beta"]["beta_adjusted_net_usd"] == pytest.approx(600 * 1.5 - 300 * 0.5)
    assert m["beta"]["left_out"] == [{"key": "C", "label": "C", "reason": bm.TOO_FEW}]
    mb = bm.measures(n, betas=betas, advs=advs, blume=True)
    assert mb["beta"]["beta_adjusted_net_usd"] == pytest.approx(600 * (0.67 * 1.5 + 0.33) - 300 * (0.67 * 0.5 + 0.33))
    assert m["concentration"]["largest_share"] == pytest.approx(0.6) and m["concentration"]["top10_share"] == 1.0
    liq = m["liquidity"]
    days = {r["key"]: r["days"] for r in liq["rows"]}
    assert days["A"] == pytest.approx(600 / (0.2 * 1000)) and days["C"] == pytest.approx(100 / (0.2 * 50))
    assert days["B"] is None and liq["no_volume"][0]["key"] == "B"
    assert liq["slowest"] == {"label": "C", "days": pytest.approx(10.0)}
    within1 = (min(600, 1 * 0.2 * 1000) + min(100, 1 * 0.2 * 50)) / 700
    assert liq["share_within"]["1"] == pytest.approx(within1) and liq["share_within"]["10"] == pytest.approx(1.0)
    with pytest.raises(bm.BookError):
        bm.measures(n, participation=0, betas=betas, advs=advs)


def test_sectors_by_hand():
    n = {"ES": 100.0, "ZN": -50.0, "im-x": 30.0}
    m = bm.measures(n, betas={k: {"beta": 1.0, "rows": 252} for k in n}, advs={k: None for k in n})
    s = {r["sector"]: (r["gross_usd"], r["net_usd"]) for r in m["sectors"]}
    assert s == {"Equity": (100.0, 100.0), "Rates (Treasuries)": (50.0, -50.0), "Unclassified": (30.0, 30.0)}


def test_the_path_figures_by_hand():
    pnl = pd.Series([10.0, -30.0, 5.0, -20.0, 40.0], index=pd.to_datetime(
        ["2020-01-02", "2020-01-03", "2020-01-06", "2020-01-07", "2020-01-08"]))
    f = ep.path_figures(pnl)
    assert f["total_usd"] == 5.0 and f["worst_day_usd"] == -30.0 and f["worst_day"] == "2020-01-03"
    assert f["max_fall_usd"] == -45.0 and f["fall_from"] == "2020-01-02" and f["fall_to"] == "2020-01-07"


def test_direct_replay_refuses_without_full_coverage(monkeypatch):
    s_old = pd.Series(0.01, index=pd.bdate_range("2019-01-01", "2020-12-31"))
    s_new = pd.Series(0.01, index=pd.bdate_range("2020-03-01", "2020-12-31"))
    monkeypatch.setattr(risk, "load_series", lambda k, base=None: {"A": s_old, "B": s_new}[k])
    e = {"key": "2020", "name": "x", "from": "2020-02-19", "to": "2020-03-23"}
    r = ep.direct_replay({"A": 300.0, "B": -100.0}, e, True, [])
    assert r["computed"] is False and r["message"] == ep.DIRECT_COVER.format(x=1, y=2, z="75")
    ok = ep.direct_replay({"A": 300.0}, e, True, [])
    days = len(pd.bdate_range("2020-02-19", "2020-03-23"))
    assert ok["computed"] and ok["total_usd"] == pytest.approx(3.0 * days)


@needs_futures
def test_factor_replay_names_a_factor_missing_over_the_episode():
    col = {"equity": 100.0, "real_yield": 10.0}
    e = {"key": "x", "name": "x", "from": "1999-01-04", "to": "1999-02-26"}
    r = ep.factor_replay(col, e, True, [], None)
    assert r["computed"] is False and r["message"].startswith("Factor replay needs every factor over the episode: ")
    j = LOCAL.get("/api/factors/episodes", params={"hyp": "MES:c:long:2,ZN:c:short:1"}).json()
    assert [x["key"] for x in j["episodes"]] == ["2008", "2011", "2018", "2020", "2022"] and j["label"] == ep.LABEL
    e08 = j["episodes"][0]
    assert e08["factor"]["computed"] and e08["direct"]["computed"] and math.isfinite(e08["factor"]["total_usd"])


# ---------------------------------------------------------------------------
# 4(2)-(3): the model-based fallback and the asynchrony note
# ---------------------------------------------------------------------------

def test_the_asynchrony_note():
    assert ep.asynchrony(["ES", "ZN"], "daily")["note"] == ep.ASYNC_NOTE
    assert ep.asynchrony(["ES", "ZN"], "weekly") is None
    assert ep.asynchrony(["ES", "NQ"], "daily") is None              # both settle at 16:00 New York


@needs_futures
def test_the_model_based_fallback_for_a_short_history():
    j = LOCAL.get("/api/factors/book", params={"hyp": "MES:c:long:2,TN:c:short:1", "hacct": 100000,
                                               "window": 5000}).json()
    assert j["risk"] is None and j["settings"]["book_blocked"]
    mb = j["model_based"]
    assert mb["label"] == ep.MODEL_BASED.format(model="Macro (futures)", holdings="TN starts 2016-01-12")
    assert mb["factor_share"] + mb["specific_share"] == pytest.approx(1.0)
    v95 = next(r for r in mb["var_rows"] if r["alpha"] == 0.95 and r["horizon"] == "1-day")
    assert v95["var_usd"] == pytest.approx(1.6448536269514722 * mb["sigma_period_usd"])
    v = LOCAL.get("/api/factors/var", params={"hyp": "MES:c:long:2,TN:c:short:1", "window": 5000}).json()
    assert v["var"] is None and v["model_based"]["label"] == mb["label"]
