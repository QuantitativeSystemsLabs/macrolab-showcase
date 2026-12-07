"""Decision 191 (brief equity-lab): Lab 6, the Equity Lab. Synthetic data only; Yahoo is mocked throughout."""

from __future__ import annotations

import datetime as dt
import json
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from macrolab import equities as eq
from macrolab import factors as fx
from macrolab import lab1_refresh as l1
from macrolab import regression as rg
from macrolab import series as sr
from macrolab import stock_import as si
from macrolab import tearsheet as ts
from macrolab import update as up

ROOT = Path(__file__).resolve().parents[1]
NY = ZoneInfo("America/New_York")
NOW = dt.datetime(2026, 12, 5, 22, 0, tzinfo=dt.timezone.utc)          # 17:00 New York, after the close


@pytest.fixture
def lab(tmp_path, monkeypatch):
    """A temporary store and library (the real ones untouched)."""
    data = tmp_path / "data"
    store = data / "equities"
    store.mkdir(parents=True)
    monkeypatch.setattr(sr, "DATA_DIR", data)
    monkeypatch.setattr(sr, "EQUITIES_DIR", store)
    ts.clear_cache()
    yield {"data": data, "store": store, "lib": data / eq.LIBRARY_NAME, "tmp": tmp_path}
    ts.clear_cache()


def hist(ticker, n=300, quote="EQUITY", currency="USD", start="2025-01-02", seed=1):
    days = pd.bdate_range(start=start, periods=n)
    rng = np.random.default_rng(seed)
    adj = pd.Series(100 * np.cumprod(1 + rng.normal(0, 0.01, n)), index=days, name="adj_close")
    close = adj * 1.02
    vol = pd.Series(1e6 + np.arange(n) * 10.0, index=days)
    return eq.EquityHistory(ticker, adj, close, vol, currency, f"{ticker} Inc.", quote, "NASDAQ")


def tv_csv(days, closes):
    rows = ["time,open,high,low,close,Volume"] + [f"{d},{c},{c + 1},{c - 1},{c},{1000 + i}" for i, (d, c) in
                                                  enumerate(zip(days, closes))]
    return "\n".join(rows)


# ---- the ticker path ---------------------------------------------------------------------------------------------------

def test_tickers_parse_and_refusals(lab):
    assert eq.parse_tickers("nvda, MSFT  nvda brk.b") == ["NVDA", "MSFT", "BRK.B"]
    with pytest.raises(eq.EquityError):
        eq.parse_tickers("  ")
    fetched = {"NVDA": hist("NVDA"), "SPY": hist("SPY", quote="ETF"), "SAP": hist("SAP", currency="EUR")}
    p = {x["ticker"]: x for x in eq.preview_yahoo(["NVDA", "SPY", "SAP", "ZZZQ"], fetch=lambda t: (
        fetched[t] if t in fetched else (_ for _ in ()).throw(eq.EquityError(f"{t}: no price history")) ), lib={"stocks": {}})}
    assert p["NVDA"]["ok"] and p["NVDA"]["rows"] == 300 and p["NVDA"]["exchange"] == "NASDAQ"
    assert not p["SPY"]["ok"] and "SPY" in p["SPY"]["reason"] and "ETF" in p["SPY"]["reason"]
    assert not p["SAP"]["ok"] and "EUR" in p["SAP"]["reason"]
    assert not p["ZZZQ"]["ok"] and "ZZZQ" in p["ZZZQ"]["reason"]


def test_add_yahoo_writes_store_sidecar_and_library(lab):
    r = eq.add_yahoo(hist("NVDA"), now=NOW)
    s = sr.load("eq-nvda")                                              # the eq- fallback (191(1.3))
    assert r["slug"] == "eq-nvda" and s["provenance"] == "yahoo_equity" and s["vehicle"] == "stock"
    assert len(s["returns"]) == 299 and (lab["store"] / "eq-nvda.bars.csv").exists()
    lib = json.loads(lab["lib"].read_text(encoding="utf-8"))
    assert lib["stocks"]["NVDA"]["source"] == "yahoo" and lib["stocks"]["NVDA"]["industry"] is None


def test_yahoo_exchange_codes_named():
    df = pd.DataFrame({"Adj Close": [1.0, 1.1], "Close": [1.0, 1.1], "Volume": [5, 6]},
                      index=pd.to_datetime(["2026-01-02", "2026-01-05"]))
    h = eq._frame_history("NVDA", df, {"exchangeName": "NMS", "instrumentType": "EQUITY", "currency": "USD"})
    assert h.exchange == "NASDAQ"


# ---- one source per ticker -----------------------------------------------------------------------------------------------

def test_one_source_per_ticker(lab):
    eq.add_yahoo(hist("GOOGL"), now=NOW)
    days = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2026-01-02", periods=40)]
    data = tv_csv(days, [100 + i for i in range(40)]).encode()
    with pytest.raises(eq.EquityError) as e:
        eq.confirm_upload(data, "NASDAQ_GOOGL, 1D_x.csv", "NASDAQ", "GOOGL", raw_dir=lab["tmp"] / "raw",
                          inbox=lab["tmp"] / "absent", now=NOW)
    assert "Yahoo adjusted close" in str(e.value) and "TradingView export" in str(e.value)
    eq.confirm_upload(data, "NASDAQ_GOOGL, 1D_x.csv", "NASDAQ", "GOOGL", replace=True, raw_dir=lab["tmp"] / "raw",
                      inbox=lab["tmp"] / "absent", now=NOW)
    assert sr.load("eq-googl")["provenance"] == "tradingview_export"
    assert json.loads(lab["lib"].read_text())["stocks"]["GOOGL"]["source"] == "tradingview"


# ---- the upload route --------------------------------------------------------------------------------------------------

def _client():
    from macrolab.app import app
    return TestClient(app, base_url="http://127.0.0.1:8000")


def test_upload_route_type_host_size_preview_confirm(lab, monkeypatch):
    days = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2026-01-02", periods=40)]
    data = tv_csv(days, [100 + i for i in range(40)]).encode()
    c = _client()
    name = "NYSE_ZZZT, 1D_ab.csv"
    assert c.post(f"/api/equities/upload?name={name}", content=data,
                  headers={"Content-Type": "multipart/form-data"}).status_code == 415
    assert c.post(f"/api/equities/upload?name={name}", content=data,
                  headers={"Content-Type": "text/csv", "Host": "localhost:8000"}).status_code == 403
    big = b"x" * (eq.UPLOAD_MAX + 1)
    assert c.post(f"/api/equities/upload?name={name}", content=big, headers={"Content-Type": "text/csv"}).status_code == 413
    p = c.post(f"/api/equities/upload?name={name}", content=data, headers={"Content-Type": "text/csv"})
    assert p.status_code == 200
    pv = p.json()
    assert pv["exchange"] == "NYSE" and pv["ticker"] == "ZZZT" and pv["rows"] == 40 and pv["basis"] == "total"
    assert not (lab["store"] / "eq-zzzt.json").exists()                     # nothing written by the preview
    inbox = lab["tmp"] / "inbox"
    inbox.mkdir()
    monkeypatch.setattr(si, "INBOX", inbox)
    monkeypatch.setattr(si, "RAW_DIR", lab["tmp"] / "raw")
    r = c.post("/api/equities/upload/confirm", json={"sha256": pv["sha256"], "exchange": "NYSE", "ticker": "ZZZY",
                                                    "name": "Zed Y", "basis": "total"})   # the ticker edited
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["slug"] == "eq-zzzy" and out["drive_copy"]["copied"]
    assert out["drive_copy"]["name"] == f"NYSE_ZZZY, 1D_{pv['sha256'][:8]}.csv"
    assert si.parse_name(out["drive_copy"]["name"]) == ("NYSE", "ZZZY")     # the other machine's inbox parses it
    assert json.loads(lab["lib"].read_text())["stocks"]["ZZZY"]["name"] == "Zed Y"


def test_drive_copy_without_the_drive(lab):
    days = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2026-01-02", periods=40)]
    data = tv_csv(days, [100 + i for i in range(40)]).encode()
    out = eq.confirm_upload(data, "x.csv", "NASDAQ", "QQQQ", raw_dir=lab["tmp"] / "raw", inbox=lab["tmp"] / "absent",
                            now=NOW)
    assert not out["drive_copy"]["copied"] and "no Drive inbox" in out["drive_copy"]["reason"]
    with pytest.raises(eq.EquityError):
        eq.confirm_upload(data, "x.csv", "", "QQQX", raw_dir=lab["tmp"] / "raw", inbox=lab["tmp"] / "absent")


# ---- the library ---------------------------------------------------------------------------------------------------------

def test_no_performance_column():
    for c in eq.COLUMNS:
        assert not any(f in c.lower() for f in eq.FORBIDDEN_COLUMNS), c
    js = (ROOT / "static" / "js" / "equities_core.js").read_text(encoding="utf-8")
    cols = js[js.index("export const LIB_COLUMNS"):js.index("export const FORBIDDEN")]
    for f in eq.FORBIDDEN_COLUMNS:
        assert f not in cols.lower().replace("beta", ""), f


def test_tags_industry_delete_commit_and_pull_pending(lab):
    eq.add_yahoo(hist("AAA"), now=NOW)
    eq.add_yahoo(hist("BBB", seed=2), now=NOW)
    eq.edit(["AAA", "BBB"], "tag_add", "tech")
    eq.edit(["AAA"], "industry", "xlk")
    lib = json.loads(lab["lib"].read_text())["stocks"]
    assert lib["AAA"]["tags"] == ["tech"] and lib["AAA"]["industry"] == "XLK"
    with pytest.raises(eq.EquityError):
        eq.edit(["AAA"], "industry", "QQQ")
    eq.edit(["BBB"], "tag_remove", "tech")
    eq.edit(["BBB"], "delete")
    assert "BBB" not in json.loads(lab["lib"].read_text())["stocks"] and not (lab["store"] / "eq-bbb.json").exists()
    # a store file with no library entry, and an entry with no store file
    eq.write_stock(eq.yahoo_series(hist("CCC"), "2026-12-05T22:00:00Z", pd.Timestamp(NOW))[0], b"date,close,volume\n")
    lib = eq.load_library()
    lib["stocks"]["DDD"] = eq.entry("DDD", "NYSE", "Ddd", "tradingview", "total", "2026-12-05")
    eq.save_library(lib)
    rows = {r["ticker"]: r for r in eq.rows(beta=lambda s: 1.0, today=dt.date(2026, 12, 5),
                                            latest_completed=dt.date(2026, 12, 4))}
    assert rows["CCC"]["status"] == eq.PULL_PENDING and rows["DDD"]["status"] == eq.NOT_STORED_FILE
    assert set(rows["AAA"]) >= set(eq.COLUMNS)

    class R:
        returncode, stdout = 0, " M data/equities_library.json\n"
    c = eq.library_changed(run_git=lambda *a, **k: R())
    assert c["changed"] and c["line"] == eq.COMMIT_LINE and "git add data/equities_library.json" in c["command"]
    R.stdout = ""
    assert not eq.library_changed(run_git=lambda *a, **k: R())["changed"]


def test_beta_cache_recomputed_only_when_the_last_date_changes(lab):
    eq.add_yahoo(hist("AAA"), now=NOW)
    calls = []
    eq.rows(beta=lambda s: calls.append(s) or 1.5, latest_completed=dt.date(2026, 12, 4))
    eq.rows(beta=lambda s: calls.append(s) or 1.5, latest_completed=dt.date(2026, 12, 4))
    assert calls == ["eq-aaa"]


def test_300_stocks_library(lab):
    lib = {"version": 1, "stocks": {}}
    base = eq.yahoo_series(hist("AAA", n=60), "2026-12-05T22:00:00Z", pd.Timestamp(NOW))[0]
    for i in range(300):
        t = f"T{i:03d}"
        s = dict(base, slug=eq.slug_for(t), name=f"Stock {i}")
        eq.write_stock(s, b"date,close,volume\n")
        lib["stocks"][t] = eq.entry(t, "NYSE", s["name"], "yahoo", "total", "2026-12-05", tags=["even" if i % 2 else "odd"])
    eq.save_library(lib)
    t0 = time.perf_counter()
    rows = eq.rows(beta=lambda s: 1.0, latest_completed=dt.date(2026, 12, 4))
    secs = time.perf_counter() - t0
    assert len(rows) == 300 and secs < 30
    print(f"300 stocks: rows() {secs:.2f} s")


# ---- the analysis: the industry leg, the split, the largest days, the adjusted beta ----------------------------------

needs = pytest.mark.skipif(not all(fx.factor_path(k).exists() for k in ("spy", "xlk", "xlc") + tuple(
    leg for p in fx.ETF_LEGS.values() for leg in p)) or not (sr.FACTORS_DIR / "dtb3.csv").exists(),
    reason="the Yahoo factor files are not built on this machine (lab1_yahoo, git-ignored)")


def _synthetic_stock(lab, b_mkt=0.9, b_ind=0.6, etf="xlk", noise=0.002, ticker="SYN", industry="XLK"):
    """A stock built from the stored SPY and industry ETF closes: y = rf + b_mkt (SPY − rf) + b_ind (ETF − SPY) + ε."""
    spy = fx.load_factor("spy")["adj_close"]
    ind = fx.load_factor(etf)["adj_close"]
    idx = spy.index.intersection(ind.index)[-800:]
    rs, ri = spy.reindex(idx).pct_change(), ind.reindex(idx).pct_change()
    rf = pd.Series(fx.risk_free_for(idx, "daily"), index=idx)
    rng = np.random.default_rng(7)
    y = rf + b_mkt * (rs - rf) + b_ind * (ri - rs) + rng.normal(0, noise, len(idx))
    y = y.dropna()
    s = {"slug": eq.slug_for(ticker), "name": ticker, "track": "daily", "frequency": "daily", "vehicle": "stock",
         "returns_basis": "gross_of_fees", "currency": "USD", "share_class": "n/a (stock)", "source": "synthetic test",
         "provenance": "yahoo_equity", "retrieved_utc": "2026-12-05T22:00:00Z", "notes": "",
         "returns": [{"date": f"{d:%Y-%m-%d}", "r": round(float(v), 12)} for d, v in y.items()]}
    eq.write_stock(s, eq.bars_csv(list(y.index), [100.0] * len(y), [1e6] * len(y)))
    lib = eq.load_library()
    lib["stocks"][ticker] = eq.entry(ticker, "NASDAQ", ticker, "yahoo", "total", "2026-12-05", industry=industry)
    eq.save_library(lib)
    return s


@needs
def test_industry_leg_recovers_known_betas_and_names_itself(lab):
    _synthetic_stock(lab)
    r = eq.analysis("SYN", model="etf")
    b = {c["factor"]: c["estimate"] for c in r["coefficients"]}
    assert "ind_xlk" in r["factors"] and abs(b["ind_xlk"] - 0.6) < 0.05 and abs(b["spy"] - 0.9) < 0.05
    assert "+ industry XLK − SPY, an ETF spread" in r["factor_set"]
    one = eq.analysis("SYN", model="one")                               # the leg joins FF or ETF presets only
    assert "ind_xlk" not in one["factors"] and "industry" not in one["factor_set"]


@needs
def test_industry_leg_starts_at_the_etfs_first_close(lab):
    first = fx.load_factor("xlc").index[0]
    assert first.year == 2018
    vals = fx.factor_panel(pd.bdate_range(first - pd.Timedelta(days=20), periods=40), "daily", ["ind_xlc"],
                           np.zeros(40), dt.date(2026, 12, 5))["values"]["ind_xlc"]
    assert np.isnan(vals[:10]).all() and np.isfinite(vals[-5:]).all()


@needs
def test_benchmark_leg_refused():
    if not (sr.SERIES_DIR / "spy.json").exists():
        pytest.skip("no SPY series")
    with pytest.raises(rg.RegressionError, match="SPY is the series itself or one leg"):
        rg.run("spy", "daily", "latest", "etf", industry="xlk")


@needs
def test_variance_split_sums_to_one_and_matches_numpy(lab):
    _synthetic_stock(lab, noise=0.01)
    r = eq.analysis("SYN", model="etf")
    sp = r["stock"]["split"]
    assert sp["total"] == pytest.approx(1.0, abs=1e-12)
    # independent computation: shares β̂_k Cov(x_k, ŷ) / Var(y) from a fresh least-squares fit
    rr = rg.run("eq-syn", "daily", "full", "etf", industry="xlk")
    assert abs(sum(x["share"] for x in sp["rows"]) - rr["ssr"] / rr["sst"]) < 1e-10
    assert sp["specific"] == pytest.approx(rr["sse"] / rr["sst"], abs=1e-12)


def test_variance_split_independent_numpy():
    rng = np.random.default_rng(3)
    X = pd.DataFrame({"spy": rng.normal(0, 0.01, 500), "etf_size": rng.normal(0, 0.005, 500)})
    X["etf_size"] += 0.5 * X["spy"]                                     # correlated regressors
    y = 0.0002 + 1.1 * X["spy"] - 0.4 * X["etf_size"] + rng.normal(0, 0.008, 500)
    A = np.column_stack([np.ones(500), X.to_numpy()])
    beta = np.linalg.lstsq(A, y.to_numpy(), rcond=None)[0]
    params = pd.Series(beta, index=["const", "spy", "etf_size"])
    sp = rg.variance_split(y.to_numpy(), X, params, "etf")
    yhat = A @ beta
    want = {c: params[c] * np.cov(X[c], yhat, ddof=1)[0, 1] / np.var(y, ddof=1) for c in X}
    got = {r["factor"]: r["share"] for r in sp["rows"]}
    assert all(abs(got[c] - want[c]) < 1e-12 for c in X)
    assert sp["total"] == pytest.approx(1.0, abs=1e-12)
    assert got["etf_size"] < 0 or got["spy"] > 0                         # a share can be negative; shown as it is


@needs
def test_largest_days_and_adjusted_beta_scope(lab):
    _synthetic_stock(lab, noise=0.01)
    one = eq.analysis("SYN", model="one")
    st = one["stock"]
    assert len(st["largest_days"]) == 10
    sizes = [abs(d["residual"]) for d in st["largest_days"]]
    assert sizes == sorted(sizes, reverse=True)
    assert st["largest_days"][0]["in_sd"] == pytest.approx(st["largest_days"][0]["residual"] / st["s_e"])
    adj = st["adjusted_beta"]
    beta = next(c["estimate"] for c in one["coefficients"] if c["factor"] == "spy")
    assert adj["adjusted"] == pytest.approx(0.67 * beta + 0.33) and "Blume (1975)" in adj["label"]
    assert eq.analysis("SYN", model="etf")["stock"]["adjusted_beta"] is None       # never a multi-factor loading


def test_liquidity_line_and_note(lab):
    eq.write_stock(eq.yahoo_series(hist("AAA", n=100), "2026-12-05T22:00:00Z", pd.Timestamp(NOW))[0],
                   eq.bars_csv(list(pd.bdate_range("2026-01-02", periods=100)), [10.0] * 100, list(range(1, 101))))
    liq = eq.liquidity("eq-aaa", "tradingview", "total")
    assert liq["rows"] == 63 and liq["median_dollar_volume"] == pytest.approx(10.0 * np.median(range(38, 101)))
    assert "adjusted for dividends" in liq["note"]
    assert "splits only" in eq.liquidity("eq-aaa", "yahoo", "total")["note"]


def test_labels_by_provenance():
    assert ts.vehicle_label({"vehicle": "stock", "provenance": "yahoo_equity"}) == "Stock (Yahoo adjusted close)"
    assert ts.vehicle_label({"vehicle": "stock", "provenance": "tradingview_export"}) == "Stock (TradingView export)"
    assert ts.vehicle_label({"vehicle": "etf", "provenance": "public_daily"}) == ts.VEHICLE_LABEL["etf"]
    assert l1.STOCK_KIND["yahoo_equity"] == "stock (Yahoo adjusted close)"


# ---- the migration -----------------------------------------------------------------------------------------------------

def test_migration_moves_stock_to_eq(lab):
    days = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2026-01-02", periods=40)]
    raw = lab["tmp"] / "raw"
    raw.mkdir()
    f = raw / "NASDAQ_ZZZT, 1D.csv"
    f.write_text(tv_csv(days, [100 + i for i in range(40)]))
    series = lab["tmp"] / "series"
    rep = si.import_file(f, "ZZZT", "Zed", "total", series_dir=series)
    (series / f"{rep['slug']}.json").rename(series / "stock-zzzt.json")
    old = json.loads((series / "stock-zzzt.json").read_text())
    old["slug"] = "stock-zzzt"
    (series / "stock-zzzt.json").write_text(json.dumps(old))
    inbox = lab["tmp"] / "inbox"
    inbox.mkdir()
    out = eq.migrate(series_dir=series, raw_dir=raw, inbox=inbox)
    assert out[0]["migrated"] and out[0]["returns_equal"] and not (series / "stock-zzzt.json").exists()
    assert sr.load("eq-zzzt")["returns"] == old["returns"]
    assert json.loads(lab["lib"].read_text())["stocks"]["ZZZT"]["exchange"] == "NASDAQ"
    assert out[0]["drive"]["copied"] and out[0]["drive"]["name"].startswith("NASDAQ_ZZZT, 1D_")
    assert eq.migrate(series_dir=series, raw_dir=raw, inbox=inbox) == []


def test_fund_redirect_and_no_stocks_group():
    js = (ROOT / "static" / "js" / "main.js").read_text(encoding="utf-8")
    assert "stockRedirect(location.hash)" in js and 'real.filter((s) => s.group !== "stock")' in js
    assert "stockGroupHtml(" not in js


# ---- the refresh source -------------------------------------------------------------------------------------------------

def _env(lab, fetch):
    return up.Env(series_dir=lab["tmp"] / "s", factors_dir=lab["tmp"] / "f", log_dir=lab["tmp"] / "logs",
                  lock_path=lab["tmp"] / ".lock", equities_dir=lab["store"], equities_library=lab["lib"],
                  equities_fetch=fetch, sleep=lambda s: None, now=lambda: NOW)


def _library(lab, n):
    lib = {"version": 1, "stocks": {f"T{i:03d}": eq.entry(f"T{i:03d}", "NYSE", f"S{i}", "yahoo", "total", "2026-12-01")
                                    for i in range(n)}}
    lib["stocks"]["FILE"] = eq.entry("FILE", "NYSE", "F", "tradingview", "total", "2026-12-01")
    eq.save_library(lib, lab["lib"])


def test_refresh_is_local_and_before_ff():
    assert up.LAB1_SOURCES.index("equities") == up.LAB1_SOURCES.index("ff") - 1
    assert "equities" in up.LOCAL_SOURCES and "equities" not in up.CLOUD_SOURCES


def test_refresh_daily_rule(lab):
    _library(lab, 3)
    env = _env(lab, lambda b: {t: hist(t, n=10) for t in b})
    before = dt.datetime(2026, 12, 5, 20, 0, tzinfo=dt.timezone.utc)       # 15:00 New York
    assert not up.equities_decide(env, before)[0]
    assert up.equities_decide(env, NOW)[0]
    up.run("cli", ["equities"], env=env)
    run, why = up.equities_decide(env, NOW + dt.timedelta(minutes=30))
    assert not run and "checked today" in why


def test_refresh_batches_and_the_200_cap(lab):
    _library(lab, 250)
    calls = []
    env = _env(lab, lambda b: calls.append(list(b)) or {t: hist(t, n=10) for t in b})
    res = up.run("cli", ["equities"], env=env)
    o = res.outcomes[0]
    assert [len(c) for c in calls] == [50, 50, 50, 50] and o.requests == 4
    assert "FILE" not in [t for c in calls for t in c]                    # file stocks change only by upload or inbox
    assert o.status == "ok" and "50 left for the next run" in o.reason
    meta = json.loads((lab["store"] / "equities.meta.json").read_text())
    assert len(meta["last_update"]["left"]) == 50 and not json.loads(lab["lib"].read_text()) == {}
    assert len(list(lab["store"].glob("eq-*.json"))) == 200


def test_refresh_retry_cap_120_seconds(lab):
    _library(lab, 120)
    waits = []
    env = _env(lab, lambda b: (_ for _ in ()).throw(RuntimeError("HTTP 503")))
    env.sleep = lambda s: waits.append(s)
    res = up.run("cli", ["equities"], env=env)
    o = res.outcomes[0]
    assert o.status == "FAILED" and "retry cap 120 s spent; left for the next run" in o.reason
    retry = [w for w in waits if w >= 5]                                   # the per-host throttle's 2 s waits aside
    assert retry == [5, 15, 45, 5, 15] and sum(retry) <= 120              # the next 45 would pass 120
