"""Decision 154 (Phase A): the TSMOM engine, the CTA trend-state monitor and the 12-futures TSMOM factor; and the 153(2)
end-to-end reason test on a book holding MES and MCL (A6). Synthetic and exact unless stated."""

import json
import math

import numpy as np
import pandas as pd
import pytest

from macrolab import cta_trend as ct
from macrolab import return_panel as rp
from macrolab import risk
from test_decision119 import api, world                                         # noqa: F401  (pytest fixtures)
from test_l3_risk import write_series

REAL = (risk.FUTURES_DIR / "ES.json").exists() and (risk.FUTURES_DIR / "tsmom.json").exists()
D = ct.DELTA


def direct_sigma(r):
    """The direct weighted sum with the same start (r̄ = v = 0 before the first valid return)."""
    x = [v for v in r if not np.isnan(v)]
    n = len(x)
    means = [sum((1 - D) * D ** (j - i) * x[i] for i in range(j + 1)) for j in range(n)]
    v = sum((1 - D) * D ** (n - 1 - j) * (x[j] - means[j]) ** 2 for j in range(n))
    return math.sqrt(252 * v)


# ---- 154(2): σ̂ ----------------------------------------------------------------------------------------------------

def test_sigma_recursion_equals_the_direct_weighted_sum():
    r = np.random.default_rng(1).normal(0.0003, 0.012, 140)
    sig, nulls = ct.ewma_sigma(r)
    assert nulls == 0
    for n in (64, 100, 140):
        assert abs(sig[n - 1] - direct_sigma(r[:n])) < 1e-12


def test_sigma_undefined_before_64_valid_returns_and_a_null_skipped():
    r = np.random.default_rng(2).normal(0, 0.01, 80)
    sig, _ = ct.ewma_sigma(r)
    assert np.isnan(sig[:63]).all() and not np.isnan(sig[63])
    r2 = r.copy()
    r2[70] = np.nan
    sig2, nulls = ct.ewma_sigma(r2)
    assert nulls == 1 and sig2[70] == sig2[69]                         # carried on the null
    assert abs(sig2[-1] - direct_sigma(r2)) < 1e-12                     # the recursion skips it


def test_constant_series_gives_sigma_to_zero_and_no_infinite_weight(tmp_path):
    days = [d.date() for d in pd.bdate_range(end="2026-11-24", periods=400)]
    write_series(tmp_path, "ES", days, [0.0] * 400)
    f = ct.family_state("ES", risk.load_series("ES", tmp_path), tmp_path)
    assert f["sigma"] == 0 and f["reference_weight"] is None and f["vol_change_21d"] is None


# ---- 154(3): the signals --------------------------------------------------------------------------------------------

def _state(r, tmp_path):
    days = [d.date() for d in pd.bdate_range(end="2026-11-24", periods=len(r))]
    write_series(tmp_path, "ES", days, list(r))
    s = risk.load_series("ES", tmp_path)
    return ct.family_state("ES", s, tmp_path), np.asarray(r, float)


def test_constant_positive_drift(tmp_path):
    r = [0.001] * 300
    f, arr = _state(r, tmp_path)
    sig, _ = ct.ewma_sigma(arr)
    for k, name in ((21, "1M"), (63, "3M"), (252, "12M")):
        h = f["horizons"][name]
        assert abs(h["R"] - (1.001 ** k - 1)) < 1e-12
        assert abs(h["z"] - (1.001 ** k - 1) / (sig[-1] * math.sqrt(k / 252))) < 1e-9 * abs(h["z"])
        assert h["s"] == 1.0                                              # the clip binds
    assert f["alignment"]["text"] == "3 of 3 long" and f["composite"] == 1.0


def test_reversal(tmp_path):
    r = [0.003] * 189 + [-0.002] * 63
    f, arr = _state(r, tmp_path)
    sig, _ = ct.ewma_sigma(arr)
    assert f["alignment"]["text"] == "1 long, 2 short"
    s = []
    for k in (21, 63, 252):
        big = float(np.prod(1 + arr[-k:]) - 1)
        z = big / (sig[-1] * math.sqrt(k / 252))
        s.append(max(-2, min(2, z)) / 2)
    assert abs(f["composite"] - sum(s) / 3) < 1e-12


def test_flip_threshold_zeroes_the_next_window(tmp_path):
    r = np.random.default_rng(5).normal(0.0005, 0.01, 300)
    f, arr = _state(r, tmp_path)
    for k, name in ((21, "1M"), (63, "3M"), (252, "12M")):
        big = f["horizons"][name]["R"]
        rs = f["horizons"][name]["flip"]["r_star"]
        nxt = np.r_[arr, rs]
        assert abs(np.prod(1 + nxt[-k:]) - 1) < 1e-12
        for eps, sign in ((1e-6, 1), (-1e-6, -1)):
            after = np.prod(1 + np.r_[arr, rs + eps][-k:]) - 1
            assert np.sign(after) == sign
        assert f["horizons"][name]["flip"]["direction"] == ("below" if big > 0 else "above")


def test_vol_driven_change(tmp_path):
    a = 0.01
    base = [a if i % 2 else -a for i in range(300)]
    r = base[:-21] + [2 * x for x in base[-21:]]                        # the last 21 days at double dispersion
    f, arr = _state(r, tmp_path)
    sig, _ = ct.ewma_sigma(arr)
    assert f["vol_change_21d"] == sig[-22] / sig[-1] - 1
    assert abs(sig[-22] - direct_sigma(arr[:-21])) < 1e-12 and abs(sig[-1] - direct_sigma(arr)) < 1e-12
    assert f["vol_change_21d"] < 0                                     # a vol-targeting holder would have cut


# ---- 154(4): the factor ---------------------------------------------------------------------------------------------

def two_families(n=320, seed=9):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(end="2026-11-24", periods=n)
    return {"ES": pd.Series(rng.normal(0.0004, 0.01, n), index=idx), "ZN": pd.Series(rng.normal(-0.0002, 0.004, n), index=idx)}


def by_hand(series, members):
    """An independent implementation of 154(4)'s formula."""
    dates = sorted(set().union(*[s.index for k, s in series.items() if k in members]))
    out = {}
    for d in dates:
        tot, cnt = 0.0, 0
        for k in members:
            s = series[k]
            if d not in s.index or np.isnan(s[d]):
                continue
            i = s.index.get_loc(d)
            if i < 252:
                continue
            prev = s.iloc[:i].to_numpy()
            big = np.prod(1 + prev[-252:]) - 1
            sig, _ = ct.ewma_sigma(prev)
            if np.isnan(big) or np.isnan(sig[-1]) or sig[-1] <= 0:
                continue
            tot += np.sign(big) * 0.40 / sig[-1] * s[d]
            cnt += 1
        if cnt:
            out[d] = (tot / cnt, cnt)
    return out


def test_two_family_factor_by_hand():
    series = two_families()
    f = ct.factor(series)
    ref = by_hand(series, ["ES", "ZN"])
    assert list(f.index) == list(ref)
    for d, (v, c) in ref.items():
        assert abs(f.loc[d, "r"] - v) < 1e-12 and f.loc[d, "S"] == c


def test_no_look_ahead():
    series = two_families()
    t = series["ES"].index[290]
    before = ct.family_inputs(series["ES"])
    f0 = ct.factor(series)
    changed = {**series, "ES": series["ES"].copy()}
    changed["ES"][t] += 0.05
    after = ct.family_inputs(changed["ES"])
    upto = before.index <= t
    assert before.loc[upto, ["R252_prev", "sigma_prev"]].equals(after.loc[upto, ["R252_prev", "sigma_prev"]])
    assert not before.loc[before.index > t, "sigma_prev"].equals(after.loc[after.index > t, "sigma_prev"])
    f1 = ct.factor(changed)
    assert f0.loc[f0.index < t].equals(f1.loc[f1.index < t])         # nothing before t moves
    assert f0.loc[t, "r"] != f1.loc[t, "r"]                           # t's own return enters on t


def test_missing_day_zero_sign_and_empty_days():
    series = two_families()
    d = series["ZN"].index[300]
    series["ZN"] = series["ZN"].drop(d)                                 # ZN has no row that day
    f = ct.factor(series)
    assert f.loc[d, "S"] == 1
    assert f.index[0] == series["ES"].index[252]                        # days with Sₜ = 0 have no value
    # sign(0): a family whose 252-day return is exactly zero still counts in Sₜ with no contribution
    n = 600
    idx = pd.bdate_range(end="2026-11-24", periods=n)
    flat = pd.Series(np.r_[np.random.default_rng(3).normal(0, 0.01, 300), np.zeros(n - 300)], index=idx)
    g = ct.factor({"ES": flat})
    assert (g["S"].iloc[-10:] == 1).all() and (g["r"].iloc[-10:] == 0).all()


def test_each_sector_over_its_own_members():
    series = {**two_families(), "6E": two_families(seed=4)["ES"]}
    for members in (["ES"], ["ZN"], ["6E"]):
        a = ct.factor(series, members)
        b = ct.factor({k: series[k] for k in members})
        assert a.equals(b)


def test_weekly_equals_weekly_panel_compounding():
    series = two_families(600)
    f = ct.factor(series)
    sectors = {s: [None] * len(f) for s in ct.SECTORS}
    data = {"dates": [d.strftime("%Y-%m-%d") for d in f.index], "tsmom": list(f["r"]), "sectors": sectors}
    w = ct.windowed(data, 120, "weekly")
    daily = f["r"].iloc[-120:]
    ref, _, _ = rp.weekly_panel({"TSMOM": daily}, None, daily.index[0].date(), daily.index[-1].date())
    assert w["dates"] == [d.strftime("%Y-%m-%d") for d in ref.index]
    assert np.allclose(w["series"]["TSMOM"], ref["TSMOM"].to_numpy(), rtol=0, atol=1e-15)


# ---- the stored data (read-only; structure only) -------------------------------------------------------------------

@pytest.mark.skipif(not REAL, reason="no local futures import or TSMOM file (git-ignored; built on each machine)")
def test_stored_structure():
    m = ct.monitor()
    assert len(m["families"]) == 12 and all(f["sigma"] and f["sigma"] > 0 for f in m["families"])
    d = ct.read()
    assert d["dates"] == sorted(d["dates"]) and len(d["dates"]) == len(d["tsmom"]) == len(d["S"])
    assert all(1 <= s <= 12 for s in d["S"]) and set(d["sectors"]) == set(ct.SECTORS)
    assert d["meta"]["parameters"]["factor_vol"] == 0.40


# ---- A6, 153(2) end to end: a book holding MES and MCL (the hypothetical book since register 13.58) ------------------

def test_book_reasons_name_mes_and_mcl(api):
    r = api.get("/api/factors/stress?mode=1&shocks=equity:-10,oil:-20&window=120&hyp=MCL:c:short:3,MES:c:long:2").json()
    assert r["holdings"]["book"]["kind"] == "hypothetical"
    texts = [x["text"] for x in r["result"]["breakdown"]["reasons"]]
    assert any(t.startswith("MES (ES family) is the Equity factor's series") for t in texts), texts
    assert any(t.startswith("MCL (CL family) is the Oil factor's series") for t in texts), texts
