"""Decision 183 (brief l3-rolling, Part B): rolling factor betas. Each window's fit must equal exposure.regress on that
window (B.1 parity, 1e-10 absolute + 1e-9 relative); the machinery is checked on a planted-beta panel."""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
import pytest

from macrolab import exposure as ex, factor_set as fs, return_panel as rp, risk, rolling_betas as rb

ABS, REL = 1e-10, 1e-9


def _store():
    if risk.load_series("ES") is None or risk.load_series("ZN") is None:
        pytest.skip("futures store not imported on this machine")


def _close(a, b):
    return abs(a - b) <= ABS + REL * abs(b)


def _check(r, i, g):
    crit = ex.t_crit(g)
    assert g["n"] == r["n_rows"][i]
    for c in g["coefficients"]:
        if c["lag"]:
            continue
        b = r["betas"][c["factor"]]
        assert _close(b["beta"][i], c["beta"]) and _close(b["se"][i], c["se_nw"])
        assert _close(b["lo"][i], c["beta"] - crit * c["se_nw"]) and _close(b["hi"][i], c["beta"] + crit * c["se_nw"])


@pytest.mark.parametrize("use", [("equity", "real_yield", "dollar", "oil"), ("equity",)])
def test_daily_parity_at_three_window_ends(use):
    _store()
    r = rb.instrument("NQ", "daily", 126, use)
    for i in (0, r["n"] // 2, r["n"] - 1):
        d = dt.date.fromisoformat(r["dates"][i])
        _check(r, i, ex.regress("NQ", risk.Window(days=126, end=d), "daily", use=use, points=False))


def test_weekly_parity_at_three_window_ends():
    _store()
    use = tuple(fs.KEYS)
    r = rb.instrument("ZN", "weekly", 26, use)
    for i in (0, r["n"] // 2, r["n"] - 1):
        d = dt.date.fromisoformat(r["dates"][i])
        start = rp.week_start_day(d - dt.timedelta(weeks=25))
        _check(r, i, ex.regress("ZN", risk.Window(days=None, start=start, end=d), "weekly", use=use, points=False))


def test_book_parity_against_book_exposure():
    _store()
    use = ("equity", "real_yield", "dollar", "oil")
    n = {"ES": 72000.0, "ZN": -106000.0, "CL": 24000.0}
    b = rb.book(n, "daily", 126, use)
    for i in (0, b["n"] // 2, b["n"] - 1):
        g = ex.book_exposure(n, risk.Window(days=126, end=dt.date.fromisoformat(b["dates"][i])), "daily", use=use)
        for x in g["b"]:
            assert _close(b["betas"][x["factor"]]["beta"][i], x["b_usd"])


def test_no_look_ahead():
    _store()
    use = ("equity", "real_yield")
    lv = fs.rate_levels()
    r = rb.instrument("NQ", "daily", 63, use, levels=lv)
    t = r["dates"][r["n"] // 2]
    changed = {k: v.copy() for k, v in lv.items()}
    after = changed["real_yield"].index > pd.Timestamp(t)
    changed["real_yield"].loc[after] = changed["real_yield"].loc[after] + 0.5   # every level after t moves
    r2 = rb.instrument("NQ", "daily", 63, use, levels=changed)
    i, j = r["dates"].index(t), r2["dates"].index(t)
    for k in use:
        assert r["betas"][k]["beta"][i] == r2["betas"][k]["beta"][j]


def test_weekly_stepping_and_overlap_note():
    _store()
    r = rb.instrument("ZN", "weekly", 26, ("real_yield",))
    steps = [(dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days for a, b in zip(r["dates"], r["dates"][1:])]
    assert sum(s == 7 for s in steps) / len(steps) > 0.95 and all(s % 7 == 0 for s in steps)
    assert "overlap by 25" in r["overlap_note"] and r["window"] == 26


def test_window_choices_refused():
    with pytest.raises(rb.RollingError):
        rb.instrument("NQ", "daily", 90, ("equity",))


# --- the machinery on a planted panel (no store needed) ---------------------------------------------------------------

def _planted(n=1200, step=600, seed=183):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2010-01-04", periods=n)
    x = rng.normal(0, 1.0, n)
    beta = np.where(np.arange(n) < step, 0.5, 1.5)
    y = beta * x + rng.normal(0, 0.5, n)
    return pd.DataFrame({"equity": x, "__y": y}, index=idx), beta


def _roll(df, w):
    dates, rows, absent = [], [], []
    for e in range(w - 1, len(df)):
        rb._fit_window(df.iloc[e - w + 1:e + 1], ["equity"], False, df.index[e].date(), dates, rows, absent)
    return dates, rows, absent


def test_planted_beta_step_is_found_and_covered():
    """The step is found within one window on every panel; the band's coverage is pooled over 20 independent panels
    (overlapping windows make one panel's coverage share move together: on seed 183 alone, 92.8% before the step and
    82.3% after)."""
    w, step = 126, 600
    cov_b, cov_a = [], []
    for seed in range(20):
        df, beta = _planted(step=step, seed=1000 + seed)
        dates, rows, absent = _roll(df, w)
        assert not absent
        b = np.array([r["beta"]["equity"] for r in rows])
        ends = np.arange(w - 1, len(df))
        cross = ends[np.argmax(b > 1.0)]                   # the fitted line crosses the midpoint 1.0
        assert step <= cross <= step + w                   # within one window of the step
        lo = np.array([r["lo"]["equity"] for r in rows]); hi = np.array([r["hi"]["equity"] for r in rows])
        before, after = ends < step, (ends - w + 1) >= step   # windows wholly on one side of the step
        cov_b.append(np.mean((lo[before] <= 0.5) & (0.5 <= hi[before])))
        cov_a.append(np.mean((lo[after] <= 1.5) & (1.5 <= hi[after])))
    assert np.mean(cov_b) >= 0.90 and np.mean(cov_a) >= 0.90


def test_planted_fit_equals_ols_nw():
    df, _ = _planted(n=200)
    dates, rows, _ = _roll(df.iloc[:126], 126)
    f = __import__("macrolab.regression", fromlist=["ols_nw"]).ols_nw(df["__y"].iloc[:126].to_numpy(), df[["equity"]].iloc[:126])
    assert _close(rows[0]["beta"]["equity"], float(f["params"]["equity"]))
    assert _close(rows[0]["se"]["equity"], float(f["se_nw"]["equity"]))


def test_rank_gate_window_is_absent_with_its_reason():
    df, _ = _planted(n=130)
    df["oil"] = df["equity"] * 2.0                          # exactly collinear
    dates, rows, absent = [], [], []
    rb._fit_window(df.iloc[:126], ["equity", "oil"], False, df.index[125].date(), dates, rows, absent)
    assert not rows and absent and absent[0]["date"] == df.index[125].date().isoformat() and absent[0]["reason"]


def test_absent_runs():
    a = [{"date": "2020-01-01", "reason": "x"}, {"date": "2020-01-02", "reason": "x"}, {"date": "2020-01-03", "reason": "y"}]
    assert rb.runs(a) == [{"date": "2020-01-01", "to": "2020-01-02", "reason": "x", "count": 2},
                          {"date": "2020-01-03", "to": "2020-01-03", "reason": "y", "count": 1}]


# ---------------------------------------------------------------------------------------------------------------------
# Decision 184(1): _firsts follows the store it is given
# ---------------------------------------------------------------------------------------------------------------------

def _write_family(base, key, dates, returns):
    """A synthetic family file: the stored dates (one before the first return) and its returns, null before the
    family's own first date."""
    import json
    base.mkdir(parents=True, exist_ok=True)
    first = (dates[0] - pd.Timedelta(days=3)).date().isoformat()
    j = {"dates": [first] + [d.date().isoformat() for d in dates],
         "returns": [None if (r is None or np.isnan(r)) else float(r) for r in returns],
         "raw": [100.0] * (len(dates) + 1),
         "report": {"method": "additive", "rolls": 0, "guard_flags": [], "skipped_months": [], "non_positive_prices": []}}
    (base / f"{key}.json").write_text(json.dumps(j), encoding="utf-8")


def test_firsts_follow_the_store_given(tmp_path, monkeypatch):
    """A copied store whose Gold history starts later than every other series: the absent windows and the first fitted
    window follow the copy's dates, with the real store's path pointing at an empty folder."""
    days = pd.bdate_range("2021-01-04", periods=300)
    gold_start = days[150]
    rng = np.random.default_rng(184)
    n = len(days)
    eq, dol, oil, gold = (rng.normal(0, s, n) for s in (0.01, 0.004, 0.02, 0.009))
    gold[:150] = np.nan
    base = tmp_path / "copy"
    _write_family(base, "ES", days, eq)
    _write_family(base, "DXY", days, dol)
    _write_family(base, "CL", days, oil)
    _write_family(base, "GC", days, gold)
    _write_family(base, "NQ", days, 1.4 * eq + 0.3 * np.nan_to_num(gold) + rng.normal(0, 0.004, n))
    levels = {k: pd.Series(v + np.cumsum(rng.normal(0, 0.03, n)), index=days)
              for k, v in (("real_yield", 2.0), ("breakeven", 2.2), ("slope", 0.3))}
    monkeypatch.setattr(risk, "FUTURES_DIR", tmp_path / "no_real_store")      # the real store treated as absent
    r = rb.instrument("NQ", "daily", 63, ("equity", "gold"), base=base, levels=levels)
    assert r["n"] > 0
    assert r["window_start"][0] == gold_start.date().isoformat()             # first fitted window: Gold's first date
    assert r["dates"][0] == days[150 + 62].date().isoformat()
    assert r["absent"], "windows before Gold's start are absent"
    assert all(gold_start.date().isoformat() in a["reason"] for a in r["absent"])
    assert r["absent"][0]["date"] == days[62].date().isoformat()
    assert r["absent"][-1]["to"] == days[150 + 61].date().isoformat()
