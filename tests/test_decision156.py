"""Decision 156: the headline TSMOM factor as a Lab 1 regressor (Phase B). Synthetic and exact: a stubbed tear sheet and
stubbed factor files, so no test reads git-ignored data and none asserts an empirical result on a real fund."""

import json

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from macrolab import factors as fx, lab1_refresh as l1, regression as rg, tearsheet as ts
from macrolab.series import PROJECT_ROOT

DAYS = pd.bdate_range("2020-01-02", periods=300)


def world(monkeypatch, fund_r, rf, tsmom, spy_ret, dates=DAYS, view="daily", start_date=None):
    """A stub fund (its returns and T-bill), the SPY closes and the TSMOM series."""
    spy_close = pd.Series(100 * np.cumprod(1 + np.asarray(spy_ret)), index=dates)
    first = pd.Timestamp(dates[0]) - pd.offsets.BDay(1)
    closes = pd.concat([pd.Series([100.0], index=[first]), spy_close])

    def tearsheet(slug, view_=None, window="latest", start=None, end=None):
        return {"provenance": "public_daily", "view": view, "periods_per_year": 252 if view == "daily" else 12,
                "series": {"dates": [d.strftime("%Y-%m-%d") for d in dates], "r": list(fund_r), "rf": list(rf)},
                "retrieved_utc": "2030-01-01T00:00:00Z", "popup": {"start_date": (start_date or first).strftime("%Y-%m-%d")},
                "vehicle": "mutual_fund", "window": "full", "name": "Stub fund", "source": "stub", "frequency": view}

    monkeypatch.setattr(ts, "tearsheet", tearsheet)
    monkeypatch.setattr(fx, "load_factor", lambda fid, d=None: pd.DataFrame({"adj_close": closes}))
    monkeypatch.setattr(fx, "load_tsmom", lambda base=None: tsmom)


def rng(seed):
    return np.random.default_rng(seed)


def coef(res, term):
    return next(c for c in res["coefficients"] if c["term"] == term)


@pytest.mark.parametrize("rf_level", [0.0, 1.0])
def test_no_t_bill_subtraction_from_tsmom(monkeypatch, rf_level):
    g = rng(1)
    tsm = pd.Series(g.normal(0, 0.008, len(DAYS)), index=DAYS)
    spy = g.normal(0.0003, 0.01, len(DAYS))
    rf = rf_level * g.uniform(0.0, 0.0004, len(DAYS))                # time-varying, so a subtraction would show
    y = 2.0 * tsm.to_numpy() + 0.5 * (spy - rf)                      # fund excess = 2 × TSMOM + 0.5 × market excess
    world(monkeypatch, y + rf, rf, tsm, spy)
    res = rg.run("stub", view="daily", model="trend", dimson=False)
    assert abs(coef(res, "tsmom")["estimate"] - 2.0) < 1e-10
    assert abs(coef(res, "spy")["estimate"] - 0.5) < 1e-10
    assert res["r2"] > 1 - 1e-12


def test_dimson_lag_applies_to_tsmom(monkeypatch):
    g = rng(2)
    tsm = pd.Series(g.normal(0, 0.008, len(DAYS)), index=DAYS)
    spy = g.normal(0.0003, 0.01, len(DAYS))
    rf = np.zeros(len(DAYS))
    lag = np.concatenate([[0.0], tsm.to_numpy()[:-1]])
    y = 0.8 * lag + 0.3 * spy                                         # the fund prices TSMOM one day late
    world(monkeypatch, y, rf, tsm, spy)
    on = rg.run("stub", view="daily", model="trend", dimson=True)
    assert abs(coef(on, "tsmom_lag1")["estimate"] - 0.8) < 1e-10 and abs(coef(on, "tsmom")["estimate"]) < 1e-10
    sums = {s["factor"]: s["estimate"] for s in on["dimson_sums"]}
    assert abs(sums["tsmom"] - 0.8) < 1e-10
    off = rg.run("stub", view="daily", model="trend", dimson=False)
    assert abs(coef(off, "tsmom")["estimate"]) < 0.2                  # without the lag the same-day β̂ misses it


def test_daily_alignment_compounds_and_drops_unmatched_dates():
    idx = pd.bdate_range("2021-03-01", periods=8)
    r = pd.Series([0.01, -0.02, 0.03, 0.005, -0.01, 0.02, 0.0, 0.015], index=idx)
    fund = pd.DatetimeIndex([idx[1], idx[3], idx[4], idx[6], idx[7]])  # the fund skips idx 2 and idx 5
    r_missing = r.drop(idx[4])                                          # the factor has no row on a fund date
    v, um = fx.align_trend_daily(r_missing, fund, first_start=idx[0])
    assert abs(v[0] - (-0.02)) < 1e-15                                  # (idx0, idx1]
    assert abs(v[1] - ((1 + 0.03) * (1 + 0.005) - 1)) < 1e-15           # (idx1, idx3] compounded over its own days
    assert np.isnan(v[2]) and um.tolist() == [False, False, True, False, False]
    assert abs(v[3] - (1.02 * 1.0 - 1)) < 1e-15                         # (idx4, idx6]: from the last factor day on or before


def test_unmatched_dates_counted_in_the_regression(monkeypatch):
    g = rng(3)
    tsm = pd.Series(g.normal(0, 0.008, len(DAYS)), index=DAYS).drop(DAYS[[50, 120]])
    spy = g.normal(0.0003, 0.01, len(DAYS))
    y = 1.5 * tsm.reindex(DAYS).fillna(0).to_numpy() + 0.2 * spy
    world(monkeypatch, y, np.zeros(len(DAYS)), tsm, spy)
    res = rg.run("stub", view="daily", model="trend", dimson=False)
    # the first row's interval starts before the factor's first date: missing history (1), apart from the 2 no-row dates
    assert res["dropped"]["trend_no_row"] == 2 and res["dropped"]["factor_history"] == 1
    assert res["n"] == len(DAYS) - 3
    assert "never filled" in res["methodology"]["drops"]


def test_monthly_compounding_and_partial_months():
    idx = pd.bdate_range("2001-09-20", "2001-12-14")
    r = pd.Series(np.linspace(-0.01, 0.012, len(idx)), index=idx)
    m = fx.monthly_trend_returns(r, as_of=pd.Timestamp("2001-12-14"))
    for per, row in zip(m.index.to_period("M"), m.itertuples()):
        days = r[r.index.to_period("M") == per]
        assert abs(row.r - (np.prod(1 + days.to_numpy()) - 1)) < 1e-15
    assert m["complete"].tolist() == [False, True, True, False]           # 2001-09 partial, December still running
    fund = pd.DatetimeIndex(["2001-09-30", "2001-10-31", "2001-11-30", "2001-12-31"])
    a = fx.align_monthly(m, fund).to_numpy()
    assert np.isnan(a[0]) and np.isnan(a[3]) and not np.isnan(a[1:3]).any()


def test_rows_before_the_start_are_outside_with_the_reason(monkeypatch):
    g = rng(4)
    tsm = pd.Series(g.normal(0, 0.008, len(DAYS)), index=DAYS).iloc[40:]   # the factor starts 40 days after the fund
    spy = g.normal(0.0003, 0.01, len(DAYS))
    y = 1.0 * tsm.reindex(DAYS).fillna(0).to_numpy() + 0.1 * spy
    world(monkeypatch, y, np.zeros(len(DAYS)), tsm, spy)
    res = rg.run("stub", view="daily", model="trend", dimson=False)
    assert res["dropped"]["factor_history"] == 41                         # 40 before, and the first interval that starts before
    assert res["methodology"]["sample"]["first_used"] == DAYS[41].strftime("%Y-%m-%d")
    hist = next(f["history"] for f in res["methodology"]["factors"] if f["id"] == "tsmom")
    assert "outside the regression" in hist


def test_correlation_table_equals_the_direct_computation(monkeypatch):
    g = rng(5)
    tsm = pd.Series(g.normal(0, 0.008, len(DAYS)), index=DAYS)
    spy = 0.3 * tsm.to_numpy() + g.normal(0.0003, 0.01, len(DAYS))
    rf = g.uniform(0, 0.0003, len(DAYS))
    y = 0.7 * tsm.to_numpy() + 0.2 * (spy - rf) + g.normal(0, 0.003, len(DAYS))
    world(monkeypatch, y + rf, rf, tsm, spy)
    res = rg.run("stub", view="daily", model="trend", dimson=True)
    keep = slice(2, None)    # row 0: the Dimson first row; row 1: TSMOM's lag is row 0, whose interval starts before it
    X = {"tsmom": tsm.to_numpy(), "spy": spy - rf}
    lagged = {k + "_lag1": np.concatenate([[np.nan], v[:-1]]) for k, v in X.items()}
    cols = {**X, **lagged}
    want = {c: np.corrcoef(cols["tsmom"][keep], cols[c][keep])[0, 1] for c in ("tsmom_lag1", "spy", "spy_lag1")}
    got = {row["term"]: row["corr"] for row in res["trend_correlations"]["rows"]}
    assert set(got) == set(want)
    for c in want:
        assert abs(got[c] - want[c]) < 1e-12
    assert res["trend_correlations"]["label"] == "correlation with TSMOM (same rows)"


def test_tsmom_in_the_macro_set(monkeypatch):
    g = rng(6)
    tsm = pd.Series(g.normal(0, 0.008, len(DAYS)), index=DAYS)
    spy = g.normal(0.0003, 0.01, len(DAYS))
    y = 0.4 * tsm.to_numpy() + 0.9 * spy
    world(monkeypatch, y, np.zeros(len(DAYS)), tsm, spy)
    res = rg.run("stub", view="daily", model="macro", factors=["spy", "tsmom"], dimson=False)
    assert abs(coef(res, "tsmom")["estimate"] - 0.4) < 1e-10 and res["trend_correlations"]["rows"][0]["term"] == "spy"
    plain = rg.run("stub", view="daily", model="macro", factors=["spy"], dimson=False)
    assert plain["trend_correlations"] is None and "trend_no_row" not in plain["dropped"]


def test_edits_rerun_covers_the_tsmom_case(monkeypatch):
    """156(7): Lab 1's regressions run only in Python (decision 6: a cell edit re-runs the regression by POST);
    the edited path carries TSMOM."""
    g = rng(7)
    tsm = pd.Series(g.normal(0, 0.008, len(DAYS)), index=DAYS)
    spy = g.normal(0.0003, 0.01, len(DAYS))
    y = 2.0 * tsm.to_numpy() + 0.5 * spy
    world(monkeypatch, y, np.zeros(len(DAYS)), tsm, spy)
    base = rg.run("stub", view="daily", model="trend", dimson=False)
    edited = rg.run("stub", view="daily", model="trend", dimson=False, edits={10: float(y[10] + 0.05)})
    assert edited["edited"] and coef(edited, "tsmom")["estimate"] != coef(base, "tsmom")["estimate"]


def test_absent_tsmom_disables_and_refuses(monkeypatch):
    monkeypatch.setattr(fx, "load_tsmom", lambda base=None: None)
    e = rg.trend_entry()
    assert e["available"] is False and e["unavailable"] == fx.TSMOM_MISSING
    assert fx.TSMOM_MISSING == "TSMOM factor not built on this machine: run `import-futures --rebuild-tsmom`"
    with pytest.raises(rg.RegressionError, match="not built on this machine"):
        rg.run("anything", model="trend")
    with pytest.raises(rg.RegressionError, match="not built on this machine"):
        rg.run("anything", model="macro", factors=["spy", "tsmom"])
    from macrolab import app, series as sr
    monkeypatch.setattr(sr, "exists", lambda slug: True)
    c = TestClient(app.app)
    for q in ("model=trend", "model=macro&factors=spy,tsmom"):
        r = c.get(f"/api/returns/series/stub/regression?{q}")
        assert r.status_code == 400 and r.json()["detail"] == fx.TSMOM_MISSING
    assert c.get("/fund").status_code == 200


def test_absent_tsmom_leaves_the_catalog_and_pages_intact(monkeypatch):
    monkeypatch.setattr(fx, "load_tsmom", lambda base=None: None)
    from macrolab import app
    c = TestClient(app.app)
    cat = c.get("/api/returns/factors").json()
    tsm = next(f for f in cat if f["id"] == "tsmom")                 # decision 158 adds AQR's row after it
    assert [f["id"] for f in cat][:11] == rg.MACRO_DEFAULT + rg.MACRO_OPTIONAL and tsm["available"] is False
    assert c.get("/api/returns/series/aqmix/tearsheet").status_code == 200
    assert c.get("/api/returns/series/aqmix/regression?model=one").status_code == 200


def test_data_line_names_the_trend_factor_and_flags_lagging(tmp_path):
    import datetime as dt
    sd, fd = tmp_path / "series", tmp_path / "factors"
    sd.mkdir(), fd.mkdir()
    (sd / "aqmix.json").write_text(json.dumps({"returns": [{"date": "2026-11-27", "r": 0.0}]}), encoding="utf-8")
    now = dt.datetime(2026, 11, 30, 23, tzinfo=dt.timezone.utc)
    s = l1.data_status("aqmix", now, sd, fd, trend=True, tsmom_last="2026-11-27")
    assert "; trend factor 2026-11-27" in s["text"] and s["trend_last"] == "2026-11-27"
    assert not any(b["name"].startswith("trend factor") for b in s["behind"])
    lag = l1.data_status("aqmix", now, sd, fd, trend=True, tsmom_last="2026-11-20")
    assert any(b["name"].startswith("trend factor") and b["last"] == "2026-11-20" for b in lag["behind"])
    gone = l1.data_status("aqmix", now, sd, fd, trend=True, tsmom_last=None)
    assert "trend factor not built" in gone["text"]
    assert "trend factor" not in l1.data_status("aqmix", now, sd, fd)["text"]


def test_existing_models_and_presets_unchanged():
    assert rg.MACRO_DEFAULT == ["spy", "dfii10", "uup", "mtum", "uso"]
    assert list(rg.MODELS)[:4] == ["one", "macro", "hm", "tm"] and rg.MODELS["trend"] == "Trend (12-futures TSMOM proxy)"
    assert rg.TREND_FACTORS == ["tsmom", "spy"]
    assert fx.TSMOM.kind == "trend" and fx.TSMOM not in fx.PRICE_FACTORS


def test_lab_boundary_lab1_reads_the_stored_file_only():
    text = (PROJECT_ROOT / "macrolab" / "factors.py").read_text(encoding="utf-8")
    assert "cta_trend.headline" in text and "futures_import" not in text and "load_series" not in text
