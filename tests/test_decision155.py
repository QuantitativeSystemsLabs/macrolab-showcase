"""Decision 155: the sector-equal TSMOM headline, the instrument-equal variant and the start rule. Synthetic and exact.
Decision 154's factor tests (`test_decision154.py`) now test the variant (`cta_trend.factor` over every family)."""

import numpy as np
import pandas as pd

from macrolab import cta_trend as ct
from test_l3_risk import write_series

IDX = pd.bdate_range(end="2026-11-24", periods=600)


def fam(seed, mu=0.0003, sd=0.01, idx=IDX):
    return pd.Series(np.random.default_rng(seed).normal(mu, sd, len(idx)), index=idx)


def four():
    return {"ES": fam(1), "ZN": fam(2, -0.0001, 0.004), "6E": fam(3, 0.0, 0.005), "CL": fam(4, 0.0004, 0.02)}


def sectors_of(series):
    return {sec: ct.factor(series, members) for sec, members in ct.SECTORS.items()}


def test_headline_is_the_mean_of_the_live_sectors_k4_and_k3():
    series = four()
    d = IDX[400]
    series["6E"] = series["6E"].drop(d)                                 # FX not live on d: K = 3
    secs = sectors_of(series)
    idx = ct.factor(series).index
    head = ct.sector_equal(secs, idx)
    for day, k in ((IDX[399], 4), (d, 3), (IDX[500], 4)):
        vals = [secs[s].loc[day, "r"] for s in ct.SECTORS if day in secs[s].index]
        assert len(vals) == k == head.loc[day, "K"]
        assert abs(head.loc[day, "r"] - sum(vals) / k) < 1e-12


def test_near_duplicates_get_their_sector_share_not_their_count():
    base = fam(7, 0.0002, 0.004)
    rng = np.random.default_rng(8)
    series = {"ZT": base + rng.normal(0, 1e-5, len(IDX)), "ZF": base + rng.normal(0, 1e-5, len(IDX)),
              "ZN": base + rng.normal(0, 1e-5, len(IDX)), "ES": fam(9)}
    secs = sectors_of(series)
    idx = ct.factor(series).index
    head = ct.sector_equal(secs, idx)["r"]
    rates, eq = secs["Rates"]["r"].reindex(idx), secs["Equity"]["r"].reindex(idx)
    ok = rates.notna() & eq.notna()
    assert np.allclose(head[ok], 0.5 * rates[ok] + 0.5 * eq[ok], rtol=0, atol=1e-15)      # ½ and ½
    inst = ct.factor(series)["r"].reindex(idx)
    assert np.allclose(inst[ok], 0.75 * rates[ok] + 0.25 * eq[ok], rtol=0, atol=1e-15)     # the variant: ¾ and ¼


def test_start_is_computed_and_nothing_before_it(tmp_path):
    starts = {"ES": 0, "ZN": 40, "6E": 120, "CL": 10}                    # FX starts last
    for k, s0 in starts.items():
        idx = IDX[s0:]
        write_series(tmp_path, k, [d.date() for d in idx], fam(len(k) + s0, idx=idx).tolist())
    d = ct.build(tmp_path)
    secs = sectors_of(ct.load(tmp_path))
    expect = max(f.index[f["S"] >= 1].min() for f in secs.values())
    assert d["start"] == expect.strftime("%Y-%m-%d")
    i = d["dates"].index(d["start"])
    assert all(v is None for v in d["tsmom"][:i]) and all(v is None for v in d["tsmom_instrument_equal"][:i])
    assert d["tsmom"][i] is not None and d["tsmom_instrument_equal"][i] is not None
    assert d["sectors"]["Commodities"][:i].count(None) < i                 # the sectors keep their own starts
    variant = ct.factor(ct.load(tmp_path))["r"]
    got = pd.Series(d["tsmom_instrument_equal"][i:], index=pd.to_datetime(d["dates"][i:]), dtype=float)
    assert np.allclose(got, variant.loc[got.index], rtol=0, atol=1e-15)    # the variant is 154(4)'s formula


def test_no_look_ahead_in_the_headline():
    series = four()
    t = IDX[450]
    h0 = ct.sector_equal(sectors_of(series), ct.factor(series).index)
    changed = {**series, "ZN": series["ZN"].copy()}
    changed["ZN"][t] += 0.03
    h1 = ct.sector_equal(sectors_of(changed), ct.factor(changed).index)
    assert h0.loc[h0.index < t].equals(h1.loc[h1.index < t])
    assert h0.loc[t, "r"] != h1.loc[t, "r"]


def test_labels_as_computed():
    assert ct.STAT_LABELS["ann_return"].startswith("CAGR")
    assert ct.STAT_LABELS["ann_vol"] == "Volatility (annualised, √252)"
    assert ct.STAT_LABELS["sharpe"] == ("Sharpe (arithmetic mean × 252 / annualised volatility; excess return, "
                                        "no T-bill subtraction)")
    assert ct.STAT_LABELS["max_drawdown"] == "Max drawdown (compounded)"
    assert ct.ROLL_LABEL == "estimated next roll (median lead over the last 8 rolls)"
