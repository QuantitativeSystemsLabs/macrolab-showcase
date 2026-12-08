"""Decision 119: L3-2a. The factor panel and exposures (Part A), the per-code expiry and contract tables, stress (Part B)
and the API (Part C). Synthetic futures files and synthetic rate levels in temporary folders: nothing here reads
git-ignored data, so the tests run on the GitHub runner too."""

import copy
import datetime as dt
import json
import math

import numpy as np
import pandas as pd
import pytest
import statsmodels.api as sm
from fastapi.testclient import TestClient

from macrolab import exposure as ex
from macrolab import factor_set as fs
from macrolab import futures_calendar as fc
from macrolab import instrument_import as ii
from macrolab import regression
from macrolab import risk
from macrolab.series import PROJECT_ROOT


D = dt.date
DAYS = pd.bdate_range(end="2026-11-24", periods=320)
PRICES = {"ES": 6000.0, "NQ": 21000.0, "CL": 70.0, "GC": 4000.0, "6E": 1.15, "6B": 1.30, "ZN": 112.5, "ZT": 104.0,
          "DXY": 100.0}


def write_family(base, key, returns, price):
    base.mkdir(parents=True, exist_ok=True)
    dates = [(DAYS[0] - pd.Timedelta(days=3)).date().isoformat()] + [d.date().isoformat() for d in DAYS]
    raw = [price] * len(dates)
    j = {"dates": dates, "returns": list(map(float, returns)), "raw": raw,
         "report": {"method": "additive", "rolls": 0, "guard_flags": [], "skipped_months": [], "non_positive_prices": []}}
    (base / f"{key}.json").write_text(json.dumps(j), encoding="utf-8")


@pytest.fixture()
def world(tmp_path, monkeypatch):
    """Synthetic factor drivers and instruments built from them, plus synthetic rate levels (percent)."""
    rng = np.random.default_rng(11)
    n = len(DAYS)
    f = {"equity": rng.normal(0, 0.01, n), "dollar": rng.normal(0, 0.004, n), "oil": rng.normal(0, 0.02, n),
         "gold": rng.normal(0, 0.009, n)}
    d_real, d_be, d_slope = rng.normal(0, 0.04, n), rng.normal(0, 0.02, n), rng.normal(0, 0.03, n)   # percent changes
    base = tmp_path / "futures"
    write_family(base, "ES", f["equity"], PRICES["ES"])
    write_family(base, "DXY", f["dollar"], PRICES["DXY"])
    write_family(base, "CL", f["oil"], PRICES["CL"])
    write_family(base, "GC", f["gold"], PRICES["GC"])
    write_family(base, "NQ", 1.4 * f["equity"] + rng.normal(0, 0.004, n), PRICES["NQ"])
    write_family(base, "ZN", -0.065 * d_real - 0.06 * d_be + rng.normal(0, 0.0005, n), PRICES["ZN"])
    write_family(base, "6E", -0.9 * f["dollar"] + rng.normal(0, 0.001, n), PRICES["6E"])
    write_family(base, "6B", -0.7 * f["dollar"] + rng.normal(0, 0.002, n), PRICES["6B"])
    levels = {"real_yield": pd.Series(2 + np.cumsum(d_real), index=DAYS),
              "breakeven": pd.Series(2.2 + np.cumsum(d_be), index=DAYS),
              "slope": pd.Series(0.3 + np.cumsum(d_slope), index=DAYS)}
    monkeypatch.setattr(fs, "rate_levels", lambda curves_dir=None: levels)
    monkeypatch.setattr(risk, "FUTURES_DIR", base)
    monkeypatch.setattr(ii, "OUT_DIR", tmp_path / "instruments")
    return base, levels, tmp_path


# ---------------------------------------------------------------------------
# Part A: the factor panel and exposures
# ---------------------------------------------------------------------------

def test_the_panel_units_and_window(world):
    base, levels, _ = world
    p = fs.panel(60, base=base)
    assert list(p.data.columns) == list(fs.KEYS) and p.n == 60
    d = p.data.index[-1]
    # Δ bp = the change of the stored level × 100 on consecutive panel dates; price factors in %.
    i = DAYS.get_loc(d)
    assert p.data.loc[d, "real_yield"] == pytest.approx((levels["real_yield"].iloc[i] - levels["real_yield"].iloc[i - 1]) * 100)
    es = risk.load_series("ES", base)
    assert p.data.loc[d, "equity"] == pytest.approx(es.loc[d] * 100)
    w = fs.panel(60, freq="weekly", base=base)
    assert w.frequency == "weekly" and all(x.weekday() == 4 for x in w.data.index[:-1])


def test_a_missing_level_drops_the_date_and_is_counted(world, monkeypatch):
    base, levels, _ = world
    holed = dict(levels)
    holed["slope"] = levels["slope"].drop(DAYS[-10])
    p = fs.panel(60, base=base, levels=holed)
    assert DAYS[-10] not in p.data.index and DAYS[-9] not in p.data.index      # its change and the next one's
    assert p.dropped_dates == 2


def test_the_betas_equal_lab1s_engine_on_the_same_rows(world):
    base, _, _ = world
    r = ex.regress("NQ", 120, base=base)
    p = fs.panel(120, extra={"__y": risk.load_series("NQ", base)}, base=base)
    X = p.data[list(fs.KEYS)]
    y = p.data["__y"].to_numpy()
    lags = regression.newey_west_lags(len(y))
    nw = sm.OLS(y, sm.add_constant(X, has_constant="add")).fit(cov_type="HAC", cov_kwds={"maxlags": lags, "use_correction": True})
    got = {c["factor"]: (c["beta"], c["se_nw"]) for c in r["coefficients"]}
    for k in fs.KEYS:
        assert got[k] == (float(nw.params[k]), float(nw.bse[k]))               # identical: the same engine
    assert r["nw_lags"] == lags and r["n"] == 120
    eq = next(c for c in r["coefficients"] if c["factor"] == "equity")
    assert eq["beta"] == pytest.approx(1.4, abs=0.05) and eq["std_beta"] == pytest.approx(eq["beta"] * X["equity"].std(ddof=1))


def test_the_rank_gate():
    rng = np.random.default_rng(3)
    real, be = rng.normal(size=100), rng.normal(size=100)
    X = pd.DataFrame({"real_yield": real, "breakeven": be, "nominal": real + be})
    with pytest.raises(ex.ExposureError) as exc:
        ex.rank_gate(X, {"real_yield": "Real yield", "breakeven": "Breakeven", "nominal": "Nominal 10-year"})
    msg = str(exc.value)
    assert "Real yield" in msg and "Breakeven" in msg and "Nominal 10-year" in msg and "linearly dependent" in msg
    ex.rank_gate(X[["real_yield", "breakeven"]])                               # the real set passes


def test_the_instrument_as_factor_exclusions_and_the_dxy_note(world):
    base, _, _ = world
    for key, out in (("ES", "equity"), ("CL", "oil"), ("GC", "gold"), ("DXY", "dollar")):
        r = ex.regress(key, 120, base=base)
        assert out not in r["factors_used"] and r["excluded_factor"] == out
        assert any("left out of its own factor" in n for n in r["notes"])
    nq = ex.regress("NQ", 120, base=base)
    assert "equity" in nq["factors_used"] and nq["excluded_factor"] is None
    for key in ("6E", "6B"):
        r = ex.regress(key, 120, base=base)
        assert "dollar" in r["factors_used"] and ex.DXY_NOTE in r["notes"]
        assert "57.6%" in ex.DXY_NOTE and "11.9%" in ex.DXY_NOTE
    assert ex.regress("ZN", 120, base=base)["dimson"] is False                   # New York-traded: no Dimson


def test_vif_flagging(world, monkeypatch):
    base, levels, _ = world
    near = dict(levels)
    near["breakeven"] = levels["real_yield"] * 0.98 + pd.Series(np.random.default_rng(5).normal(0, 0.0005, len(DAYS)), index=DAYS)
    r = ex.regress("NQ", 120, base=base, levels=near)
    flagged = {c["factor"] for c in r["coefficients"] if c["vif_flag"]}
    assert {"real_yield", "breakeven"} <= flagged and any("VIF above 10" in n for n in r["notes"])


def test_book_exposure_by_hand(world, monkeypatch):
    """Two instruments, two factors (the others' betas are fixed at zero here):
    A: β_equity = 2 % per %, β_dollar = 0.5 % per %, n_A = +100,000 USD
    B: β_oil = −1 % per %, β_real = 0.1 % per bp, n_B = −50,000 USD
    b_equity = 100,000 × 2 / 100 = 2,000 USD per 1%; b_dollar = 100,000 × 0.5 / 100 = 500 USD per 1%;
    b_oil = −50,000 × (−1) / 100 = 500 USD per 1%; b_real = −50,000 × 0.1 / 100 = −50 USD per 1 bp."""
    base, _, _ = world
    fake = {"A": {"equity": 2.0, "dollar": 0.5}, "B": {"oil": -1.0, "real_yield": 0.1}}

    def regress(key, *a, **k):
        return {"coefficients": [{"factor": f, "beta": b, "lag": 0} for f, b in fake[key].items()], "dimson_sums": [],
                "resid_sd": {"A": 0.5, "B": 1.2}[key], "r2": 0.5, "n": 100, "excluded_factor": None}
    monkeypatch.setattr(ex, "regress", regress)
    b = ex.book_exposure({"A": 100000.0, "B": -50000.0}, 120, base=base)
    got = {x["factor"]: x["b_usd"] for x in b["b"]}
    assert got["equity"] == pytest.approx(2000) and got["dollar"] == pytest.approx(500)
    assert got["oil"] == pytest.approx(500) and got["real_yield"] == pytest.approx(-50)
    assert got["gold"] == 0 and got["breakeven"] == 0
    assert dict((x["factor"], x["unit"]) for x in b["b"])["real_yield"] == "USD per 1 bp"
    # The split adds to the total: b′Σ_F b + Σ (n_i σ(ε_i) / 100)² (residuals uncorrelated, stated).
    cov = fs.panel(120, base=base).data[list(fs.KEYS)].cov(ddof=1).to_numpy()
    bv = np.array([got[k] for k in fs.KEYS])
    s = b["split"]
    assert s["factor_var_usd2"] == pytest.approx(bv @ cov @ bv, rel=1e-12)
    assert s["resid_var_usd2"] == pytest.approx((100000 * 0.5 / 100) ** 2 + (50000 * 1.2 / 100) ** 2, rel=1e-12)
    assert s["factor_var_usd2"] + s["resid_var_usd2"] == pytest.approx(s["total_var_usd2"], rel=1e-15)
    assert s["factor_share"] + s["resid_share"] == pytest.approx(1.0) and "uncorrelated" in s["note"]
    assert ex.book_exposure({}, 120, base=base)["no_positions"] == "No open positions"


def test_an_imported_stock_gives_excess_returns_minus_the_risk_free_rate(world):
    from macrolab import cli
    from macrolab import factors as lab1
    base, _, tmp = world
    prices = 100 * np.cumprod(1 + np.random.default_rng(9).normal(0, 0.01, len(DAYS) + 1))
    csv = tmp / "stock.csv"
    dates = [(DAYS[0] - pd.Timedelta(days=3)).date()] + [d.date() for d in DAYS]
    csv.write_text("date,close\n" + "\n".join(f"{d.isoformat()},{p:.6f}" for d, p in zip(dates, prices)), encoding="utf-8")
    assert cli.main(["import-instrument", str(csv), "--slug", "syn-stock", "--type", "stock", "--series", "price",
                     "--basis", "total"]) == 0
    y, desc = ex.load_target("syn-stock", base)
    raw = pd.Series(np.round(prices, 6)[1:] / np.round(prices, 6)[:-1] - 1, index=DAYS)
    rf = np.asarray(lab1.risk_free_for(list(DAYS), "daily"), float)
    assert np.allclose(y.to_numpy(), raw.to_numpy() - rf, rtol=0, atol=1e-15)
    assert "risk-free" in desc["excess"] and desc["declared"]["basis"] == "total"
    r = ex.regress("syn-stock", 120, base=base)
    assert r["target"]["kind"] == "instrument" and r["n"] == 120
    # decisions 198(2)(1), 202(4): the Equity Lab's stocks and Manager Attribution's daily ETFs and funds are
    # Portfolio Risk instruments too
    from macrolab import book_measures as bm
    assert [i["slug"] for i in ex.instruments() if not i["slug"].startswith("eq-") and not bm.is_builtin(i["slug"])] == ["syn-stock"]


# ---------------------------------------------------------------------------
# 119(9)-(10): contracts and the per-code expiry rules
# ---------------------------------------------------------------------------

def test_mcl_expires_one_business_day_before_cl():
    assert fc.last_trade_date("CL", 2027, 1) == D(2026, 12, 21)
    assert fc.last_trade_date_for("MCL", 2027, 1) == D(2026, 12, 18)
    assert fc.last_trade_date_for("MES", 2026, 12) == fc.last_trade_date("ES", 2026, 12)
    assert fc.CODE_RULES["MCL"]["delivery"] == "financially settled"


def test_rules_to_verify_are_marked():
    # Every code is verified since decision 121(2) (M6B last); the label mechanism is tested with a code patched to
    # "to verify". (The state-file validator's half of this test went with register 13.58.)
    import unittest.mock as um
    assert fc.rule_note("M6B") == ""
    with um.patch.dict(fc.CODE_RULES, {"M6B": {**fc.CODE_RULES["M6B"], "status": "to verify"}}):
        assert fc.rule_note("M6B") == "rule to verify"
    for code in ("MGC", "M6E", "MCL", "MES", "MNQ"):
        assert fc.rule_note(code) == ""


def test_the_contract_table_and_the_multiplier_check():
    assert fc.contract("MES")["multiplier"] == 5 and fc.contract("ZT")["multiplier"] == 2000
    assert fc.contract("MGC")["note"] == "" and fc.contract("MGC")["multiplier"] == 10       # verified, 120(5)
    assert all(c["status"] == "verified" for c in fc.CONTRACTS.values())
    assert all("source" in c and c["family"] in fc.ROOTS for c in fc.CONTRACTS.values())


def test_the_hypothetical_book_rows(world):
    base, _, _ = world
    rows = ex.parse_rows(["MES:c:long:2,ZN:c:short:1", "CL:usd:long:50000"])
    h = ex.hypothetical(rows, base)
    by = {r["code"]: r for r in h["rows"]}
    assert by["MES"]["notional_text"] == "60000.00" and by["MES"]["price_date"] == "2026-11-24"   # 2 × 5 × 6,000
    assert by["ZN"]["notional_text"] == "-112500.00"                                             # −1 × 1,000 × 112.5
    assert h["notionals_usd"] == {"ES": 60000.0, "ZN": -112500.0, "CL": 50000.0}
    big = ex.hypothetical(ex.parse_rows(["ES:c:long:2"]), base)
    assert big["notionals_usd"]["ES"] == 600000.0                                                # 2 × 50 × 6,000
    with pytest.raises(ex.ExposureError):
        ex.parse_rows(["MES:c:long:-2"])
    with pytest.raises(ex.ExposureError):
        ex.hypothetical(ex.parse_rows(["XYZ:c:long:1"]), base)


# ---------------------------------------------------------------------------
# Part B: stress (119(7))
# ---------------------------------------------------------------------------

from macrolab import stress as st                                                   # noqa: E402


def test_mode1_by_hand():
    # 2×2: Equity −10%. A: n = +100,000, β = 1.5 -> 100,000 × 1.5 × (−10) / 100 = −15,000;
    #      B: n = +40,000, β = −0.5 -> 40,000 × (−0.5) × (−10) / 100 = +2,000; total −13,000.
    r = st.mode1({"A": {"equity": 1.5}, "B": {"equity": -0.5}}, {"A": 100000.0, "B": 40000.0}, "equity", -10.0)
    assert [x["pnl_usd"] for x in r["rows"]] == [pytest.approx(-15000), pytest.approx(2000)]
    assert r["total_usd"] == pytest.approx(-13000) and r["unit"] == "% return"
    # 3×3: Real yield +50 bp, n = (50,000, −100,000, 20,000), β = (−0.06, −0.065, 0.01) % per bp:
    # −1,500; +3,250; +100; total +1,850.
    r3 = st.mode1({"A": {"real_yield": -0.06}, "B": {"real_yield": -0.065}, "C": {"real_yield": 0.01}},
                  {"A": 50000.0, "B": -100000.0, "C": 20000.0}, "real_yield", 50.0)
    assert [x["pnl_usd"] for x in r3["rows"]] == [pytest.approx(-1500), pytest.approx(3250), pytest.approx(100)]
    assert r3["total_usd"] == pytest.approx(1850) and r3["unit"] == "bp"


def test_mode2_by_hand():
    # 2×2: Σ_F = [[1.0, −0.2], [−0.2, 0.25]] (Equity, Dollar). Equity −10% -> E[Dollar] = (−0.2 / 1.0) × (−10) = +2.0.
    # A: β (1.5, 0.2), n 100,000 -> 100,000 × (1.5 × (−10) + 0.2 × 2) / 100 = −14,600.
    # B: β (0, −0.9), n 50,000 -> 50,000 × (−0.9 × 2) / 100 = −900. Total −15,500.
    cov = pd.DataFrame([[1.0, -0.2], [-0.2, 0.25]], index=["equity", "dollar"], columns=["equity", "dollar"])
    r = st.mode2({"A": {"equity": 1.5, "dollar": 0.2}, "B": {"dollar": -0.9}}, {"A": 100000.0, "B": 50000.0},
                 cov, "equity", -10.0)
    mv = {m["factor"]: m["move"] for m in r["implied_moves"]}
    assert mv == {"equity": -10.0, "dollar": pytest.approx(2.0)}
    assert [x["pnl_usd"] for x in r["rows"]] == [pytest.approx(-14600), pytest.approx(-900)]
    assert r["total_usd"] == pytest.approx(-15500)
    # 3×3: Σ_F = [[1, −2, 0.5], [−2, 16, 1], [0.5, 1, 4]] (Equity, Real yield, Oil). Real yield +50 bp ->
    # E[Equity] = (−2 / 16) × 50 = −6.25; E[Oil] = (1 / 16) × 50 = 3.125.
    # C: β (0.1, −0.06, 0.02), n 200,000 -> 2,000 × (−0.625 − 3 + 0.0625) = −7,125.
    k = ["equity", "real_yield", "oil"]
    cov3 = pd.DataFrame([[1, -2, 0.5], [-2, 16, 1], [0.5, 1, 4]], index=k, columns=k, dtype=float)
    r3 = st.mode2({"C": {"equity": 0.1, "real_yield": -0.06, "oil": 0.02}}, {"C": 200000.0}, cov3, "real_yield", 50.0)
    mv3 = {m["factor"]: m["move"] for m in r3["implied_moves"]}
    assert mv3 == {"equity": pytest.approx(-6.25), "real_yield": 50.0, "oil": pytest.approx(3.125)}
    assert r3["total_usd"] == pytest.approx(-7125)


def test_mode2_identity_the_shocked_factor_moves_by_s():
    rng = np.random.default_rng(2)
    cov = pd.DataFrame(np.cov(rng.normal(size=(7, 300))), index=fs.KEYS, columns=fs.KEYS)
    for k in fs.KEYS:
        assert st.implied_moves(cov, k, 37.5)[k] == 37.5


def test_mode3_by_hand():
    # 2×2: σ_A, σ_B, ρ from the sample; m = 1.5, λ = 0.5, ρ* = 0.8 -> ρ' = 0.5 ρ + 0.5 × 0.8;
    # σ'² = 1.5² (n_A² σ_A² + n_B² σ_B² + 2 n_A n_B σ_A σ_B ρ').
    rng = np.random.default_rng(4)
    a = rng.normal(0, 0.01, 400)
    r = pd.DataFrame({"A": a, "B": 0.3 * a + rng.normal(0, 0.005, 400)})
    n = {"A": 100000.0, "B": -60000.0}
    out = st.mode3(r, n, "daily", 1.5, 0.5, 0.8)
    c = np.cov(r.to_numpy(), rowvar=False, ddof=1)
    sa, sb = math.sqrt(c[0, 0]), math.sqrt(c[1, 1])
    rho2 = 0.5 * c[0, 1] / (sa * sb) + 0.4
    var = 1.5 ** 2 * (n["A"] ** 2 * sa ** 2 + n["B"] ** 2 * sb ** 2 + 2 * n["A"] * n["B"] * sa * sb * rho2)
    assert out["sigma_period_usd"] == pytest.approx(math.sqrt(var), rel=1e-12)
    assert out["sigma_annual_usd"] == pytest.approx(math.sqrt(var) * math.sqrt(252), rel=1e-12)
    assert out["var"][0]["var_usd"] == pytest.approx(1.6448536269514722 * math.sqrt(var), rel=1e-9)
    assert out["repair"]["repaired"] is False                       # a 2×2 mix of correlations stays PSD


def test_the_repair_on_a_non_psd_matrix():
    C = np.array([[1, 0.9, 0.9], [0.9, 1, -0.9], [0.9, -0.9, 1]])
    assert np.linalg.eigvalsh(C).min() < 0
    R, info = st.psd_repair(C)
    assert np.allclose(R, R.T, atol=0) and np.linalg.eigvalsh(R).min() >= -1e-12
    assert np.allclose(np.diag(R), 1.0, atol=1e-15) and info["repaired"] and info["clipped"] == 1
    assert info["method"] == "eigenvalue clipping and unit-diagonal rescaling"
    P = np.array([[1, 0.3, 0.2], [0.3, 1, 0.1], [0.2, 0.1, 1]])
    same, i2 = st.psd_repair(P)
    assert np.allclose(same, P, rtol=0, atol=1e-12) and not i2["repaired"]


def test_defaults_presets_and_percent_labels():
    assert st.STRESS_PRESETS == {"equity": -10.0, "real_yield": 50.0, "breakeven": -25.0, "slope": 25.0,
                                 "dollar": 3.0, "oil": -20.0, "gold": -5.0}
    assert set(st.STRESS_PRESETS) == set(fs.KEYS) and st.MODE3_DEFAULTS == {"m": 1.5, "lam": 0.5, "rho": 0.8}
    r = st.with_percent(st.mode1({"A": {"equity": 1.0}}, {"A": 100000.0}, "equity", -10.0), 200000.0,
                        "% of hypothetical account value")
    assert r["total_usd"] == pytest.approx(-10000) and r["total_pct"] == pytest.approx(-0.05)
    assert r["rows"][0]["pnl_pct"] == pytest.approx(-0.05) and r["scenario"] == "scenario, not a forecast"
    assert r["denominator_label"] == "% of hypothetical account value"
    usd_only = st.with_percent(st.mode1({"A": {"equity": 1.0}}, {"A": 1.0}, "equity", 1.0), None, None)
    assert usd_only["total_pct"] is None and usd_only["denominator_label"].endswith("results in USD only")
    with pytest.raises(st.StressError):
        st.stressed_correlation(np.eye(2), 1.5, 0.8)
    with pytest.raises(st.StressError):
        st.mode1({}, {}, "nominal", 1.0)


def test_no_breach_or_limit_wording():
    for name in ("stress.py", "exposure.py", "factor_set.py"):
        text = (PROJECT_ROOT / "macrolab" / name).read_text(encoding="utf-8").lower()
        assert "breach" not in text and "limit" not in text, name


# ---------------------------------------------------------------------------
# Part C: the API and the page
# ---------------------------------------------------------------------------

@pytest.fixture()
def api(world, monkeypatch, tmp_path):
    from macrolab import app as web
    return TestClient(web.app)


def test_the_routes_are_local_and_validate(api):
    from macrolab import app as web
    assert api.get("/api/factors/exposure?series=ZN&window=120").json()["key"] == "ZN"
    assert api.get("/api/factors/exposure?series=BTC").status_code == 400
    assert api.get("/api/factors/stress?mode=4").status_code == 400
    assert api.get("/api/factors/stress?mode=1&factor=nominal&hyp=ES:c:long:1").status_code == 400
    assert api.get("/api/factors/stress?hyp=ES:c:long:-1").status_code == 400
    assert api.get("/api/factors/stress?acct=-5&hyp=ES:c:long:1").status_code == 400
    j = api.get("/api/factors/series").json()
    assert [s["key"] for s in j["series"]][:13] == list(fc.ROOTS) + ["DXY"] and j["contracts"]["MGC"]["status"] == "verified"
    far = TestClient(web.app, client=("203.0.113.5", 1234))
    for path in ("/api/factors/series", "/api/factors/exposure", "/api/factors/book-exposure", "/api/factors/stress"):
        assert far.get(path).status_code == 403


def test_no_book_without_a_hypothetical_book(api):
    # Register 13.58: with no hypothetical rows there is no book; the sections say what to do.
    b = api.get("/api/factors/book-exposure").json()
    assert b["b"] == [] and b["no_positions"] == "No open positions" and b["message"] == risk.NO_BOOK
    s = api.get("/api/factors/stress").json()
    assert s["result"] is None and s["message"] == risk.NO_BOOK
    assert api.get("/api/factors/var").json()["reason"] == risk.NO_BOOK
    assert api.get("/api/factors/book").json()["message"] == risk.NO_BOOK


def test_the_hypothetical_book_scales_and_nothing_else_changes(api):
    small = api.get("/api/factors/stress?mode=1&factor=real_yield&window=120&hyp=MES:c:long:20,ZN:c:short:1,MCL:c:long:30"
                    "&hacct=100000").json()["result"]
    big = api.get("/api/factors/stress?mode=1&factor=real_yield&window=120&hyp=ES:c:long:20,ZN:c:short:10,CL:c:long:30"
                  "&hacct=1000000").json()["result"]
    # 20 ES = 10 × 20 MES (multiplier 50 vs 5); 10 ZN = 10 × 1 ZN; 30 CL = 10 × 30 MCL (1,000 vs 100 barrels):
    # every notional × 10, the account × 10.
    assert big["total_usd"] == pytest.approx(10 * small["total_usd"], rel=1e-12)
    assert big["total_pct"] == pytest.approx(small["total_pct"], rel=1e-12)
    assert small["denominator_label"] == "% of hypothetical account value" and small["shock"] == 50.0
    m3s = api.get("/api/factors/stress?mode=3&window=120&hyp=MES:c:long:20,ZN:c:short:1&hacct=100000").json()["result"]
    m3b = api.get("/api/factors/stress?mode=3&window=120&hyp=ES:c:long:20,ZN:c:short:10&hacct=1000000").json()["result"]
    assert m3b["sigma_annual_usd"] == pytest.approx(10 * m3s["sigma_annual_usd"], rel=1e-12)
    assert m3b["sigma_annual_pct"] == pytest.approx(m3s["sigma_annual_pct"], rel=1e-12)
    usd = api.get("/api/factors/stress?mode=1&window=120&hyp=MES:c:long:2").json()["result"]
    assert usd["total_pct"] is None and usd["denominator_label"].endswith("results in USD only")


def test_an_entered_account_value_changes_only_the_percentages(api):
    q = "/api/factors/stress?mode=2&window=120&hyp=MES:c:long:2,ZN:c:short:1&hacct=100000"
    a = api.get(q).json()
    b = api.get(q + "&acct=400000").json()
    assert b["result"]["total_usd"] == a["result"]["total_usd"]
    assert b["result"]["total_pct"] == pytest.approx(a["result"]["total_pct"] / 4, rel=1e-12)
    assert b["result"]["denominator_label"] == "% of entered account value ($400,000.00)"
    assert a["holdings"]["prefill_usd"] == 100000 and b["account_entered"] == 400000


def test_the_factors_page_wiring_for_l32():
    from macrolab import app as web
    c = TestClient(web.app)
    page = c.get("/factors").text
    for needle in ('id="exposures"', 'id="hypothetical"', 'id="book-exposure"', 'id="stress"', 'id="fx-ex-series"',
                   'id="fx-hon"', 'id="fx-modes"', 'id="fx-acct"', 'id="fx-acct-reset"', "Scenario, not a forecast.",
                   'href="#stress"'):
        assert needle in page, needle
    js = c.get("/static/js/factors.js").text
    for needle in ("/api/factors/exposure?", "/api/factors/book-exposure?", "/api/factors/stress?", "/api/factors/series"):
        assert needle in js, needle
    assert "breach" not in js.lower() and "http://" not in js and "https://" not in js
