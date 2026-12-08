"""Decision 163: the five broad benchmarks as Fund Lab series (roadmap item 26), the own-regressor rule, and the TSMOM
wording (the 12 futures of our instrument book). No test asserts an empirical return."""

import json

import numpy as np
import pandas as pd
import pytest

from macrolab import cta_trend as ct, fetch_prices, lab1_refresh as l1, regression as rg, series as sr
from macrolab import tearsheet as ts

DAYS = pd.bdate_range(end="2026-11-25", periods=40)
KINDS = {"AQMIX": "MUTUALFUND"}


def hist(t, days=DAYS):
    closes = pd.Series(100 + np.arange(len(days)) * 0.3 + len(t), index=days, dtype=float, name="adj_close")
    return fetch_prices.PriceHistory(t, closes, "USD", f"{t} long name", KINDS.get(t, "ETF"))


def test_the_table_and_the_slugs():
    assert list(sr.BENCHMARKS) == ["spy", "qqq", "iwm", "agg", "efa"]
    assert [b["ticker"] for b in sr.BENCHMARKS.values()] == ["SPY", "QQQ", "IWM", "AGG", "EFA"]
    assert set(sr.BENCHMARKS).isdisjoint(l1.FUNDS)


def test_one_request_per_ticker():
    t = l1.yahoo_tickers()
    assert len(t) == len(set(t)) == 29                     # 9, plus IWM, AGG and EFA (163), plus IWD, IWF, QUAL, USMV, SMH
    #                                                        (186), plus the 12 industry ETFs (191(4.1))
    assert t[-2:] == ["AGG", "EFA"] and t.count("SPY") == 1 and t.count("QQQ") == 1 and t.count("IWM") == 1   # 186(3.2): IWM a factor


def test_the_five_build_through_the_same_writer(tmp_path):
    hists = {t: hist(t) for t in l1.yahoo_tickers()}
    items, last = l1.build_yahoo(hists, "2026-11-29T00:00:00Z", DAYS[-1].date(), tmp_path / "series", tmp_path / "factors")
    files = {p.name: b for p, b in items}
    for slug, b in sr.BENCHMARKS.items():
        s = json.loads(files[f"{slug}.json"])
        assert s["slug"] == slug and s["vehicle"] == "etf" and s["provenance"] == "public_daily"
        assert not sr.validate(s)
        assert s["notes"].startswith(f"Benchmark: {b['ticker']}, an ETF tracking the {b['index']}; total return from "
                                     "Yahoo's adjusted close") and "after the fund's expense ratio" in s["notes"]
        assert f"First close {DAYS[0]:%Y-%m-%d}" in s["notes"]
    # SPY's series and factor come from the one downloaded history
    spy_series = json.loads(files["spy.json"])
    spy_factor = pd.read_csv(pd.io.common.BytesIO(files["spy.csv"]))
    r_series = [x["r"] for x in spy_series["returns"]]
    closes = hists["SPY"].closes
    assert r_series == [round(float(v), 10) for v in (closes / closes.shift(1) - 1).dropna()]
    assert len(spy_factor) == len(closes)


def test_a_non_etf_is_refused():
    with pytest.raises(l1.Lab1Error, match="expected ETF"):
        l1.benchmark_series("iwm", fetch_prices.PriceHistory("IWM", hist("IWM").closes, "USD", "x", "MUTUALFUND"), "t")


def test_the_listing_groups_them(tmp_path):
    hists = {t: hist(t) for t in l1.yahoo_tickers()}
    items, _ = l1.build_yahoo(hists, "2026-11-29T00:00:00Z", DAYS[-1].date(), tmp_path / "series", tmp_path / "factors")
    for p, b in items:
        if p.suffix == ".json":
            (tmp_path / "s").mkdir(exist_ok=True)
            (tmp_path / "s" / p.name).write_bytes(b)
    rows = {r["slug"]: r for r in ts.series_list(tmp_path / "s")}
    assert {k for k, v in rows.items() if v["group"] == "benchmark"} == set(sr.BENCHMARKS)
    assert rows["aqmix"]["group"] == "fund" and rows["spy"]["benchmark"]["index"] == "S&P 500"


def test_own_regressor_rule_on_stored_data():
    if not sr.exists("spy") or not sr.exists("qqq"):
        pytest.skip("benchmark series not built on this machine (run update --source lab1_yahoo)")
    with pytest.raises(rg.RegressionError, match="SPY is the series itself; left out of this model; no regressor"):
        rg.run("spy", "monthly", "full", model="one")
    with pytest.raises(rg.RegressionError, match="SPY is the series itself"):
        rg.run("spy", "monthly", "full", model="hm")
    res = rg.run("spy", "monthly", "full", model="macro")
    assert res["own_note"] == "SPY is the series itself; left out of this model"
    assert "spy" not in res["factors"] and res["factors"] == [f for f in rg.MACRO_DEFAULT if f != "spy"]
    assert res["r2"] < 0.999
    q = rg.run("qqq", "monthly", "full", model="macro", factors=["spy", "qqq", "uup"])
    assert q["factors"] == ["spy", "uup"] and q["own_note"].startswith("QQQ is the series itself")
    assert rg.run("qqq", "monthly", "full", model="one")["own_note"] is None      # QQQ is not the market factor
    assert rg.run("iwm", "monthly", "full", model="one")["own_note"] is None
    assert rg.run("aqmix", "monthly", "full", model="one")["own_note"] is None


def test_tsmom_texts_name_the_instrument_book():
    t = ct.chart_texts()
    line = f"{t['lead']} {t['series']['TSMOM']}."
    assert line == ("Cumulative return of a trend factor built on the 12 futures in our instrument book: long what rose "
                    "over 12 months, short what fell, equal risk per sector; before costs.")
    # 211(3): the served text names the page, not the Lab number
    assert ("each of the 12 futures in our instrument book (Portfolio Risk's stored futures; AQR's published factor uses about 58 "
            "instruments) long if") in ct.how_to_read_chart()[0]
    assert rg._cta_book_note() == ("Built on the 12 futures in our instrument book (Portfolio Risk's), not a broad CTA universe; see "
                                   "AQR's TSMOM for the published 58-instrument factor.")
