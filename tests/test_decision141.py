"""Decision 141, Part A: the weekly stability window (26 rows, 141(1)), the influence line's basis when the Dimson lag
is in (141(2)) and its t note (141(5)). The stored-data cases need the local futures import (git-ignored) and skip
without it."""

import json

import numpy as np
import pandas as pd
import pytest

from macrolab import exposure as ex
from macrolab import instrument_import as ii
from macrolab import regression
from macrolab import risk

from test_decision119 import world        # noqa: F401  (pytest fixture)

REAL = (risk.FUTURES_DIR / "ES.json").exists()
real = pytest.mark.skipif(not REAL, reason="no local futures import (git-ignored; built on each machine)")
PINNED = risk.Window(252, end=__import__("datetime").date(2026, 11, 24))   # 147: the 252 days the stored-data figures were written for
BASIS = "on the same-day one-factor fit on the same rows; the Dimson lag left out, as in the scatter"
T_NOTE = "the t without those rows is Newey–West on the remaining rows, treated as consecutive"


def test_stability_window_by_frequency():
    assert [regression.stability_window(f) for f in ("daily", "weekly", "monthly")] == [63, 26, 24]
    assert regression.ROLLING_WINDOW == {"daily": 63, "weekly": 26, "monthly": 24}


@real
def test_weekly_es_on_real_yield_alone():
    r = ex.regress("ES", PINNED, freq="weekly", use=("real_yield",), points=False)
    st, n = r["stability"], r["n"]
    assert st["window"] == 26 and st["W"] == n - 25 and st["J"] == n // 26 < 8
    assert st["flag"] is False and st["few_windows_text"] == f"Too few independent windows ({n // 26}) to judge stability."
    inf = r["influence"]
    assert inf["basis"] == "" and inf["t_note"] == T_NOTE           # ES closes in New York: no Dimson lag
    daily = ex.regress("ES", PINNED, use=("real_yield",), points=False)["stability"]
    assert daily["window"] == 63 and daily["W"] == 185               # daily: 247 − 63 + 1 (173 before 147(b))


def test_influence_basis_on_a_tokyo_close_instrument(world):
    es = risk.load_series("ES")
    rng = np.random.default_rng(21)
    y = (0.5 * es + 0.3 * es.shift(1) + pd.Series(rng.normal(0, 0.002, len(es)), index=es.index)).dropna()
    inst = {"slug": "tokyo-syn", "name": "synthetic Tokyo", "instrument_type": "futures", "series": "return",
            "basis": "total", "frequency": "daily", "currency": "JPY", "close_tz": "Asia/Tokyo", "return_unit": "decimal",
            "dates": [d.date().isoformat() for d in y.index], "returns": y.tolist(), "excess_return": True}
    ii.OUT_DIR.mkdir(parents=True, exist_ok=True)
    (ii.OUT_DIR / "tokyo-syn.json").write_text(json.dumps(inst), encoding="utf-8")
    r = ex.regress("tokyo-syn", 120, use=("equity",), points=False)
    assert r["dimson"] is True
    assert r["influence"]["basis"] == BASIS and r["stability"]["basis"] == BASIS
    assert r["influence"]["t_note"] == T_NOTE


def test_lab1_influence_basis_follows_the_dimson_lag():
    on = regression.run("aqmix", view="daily", model="one", dimson=True)
    off = regression.run("aqmix", view="daily", model="one", dimson=False)
    assert on["influence"]["basis"] == BASIS and off["influence"]["basis"] == ""
    assert on["influence"]["t_note"] == off["influence"]["t_note"] == T_NOTE
