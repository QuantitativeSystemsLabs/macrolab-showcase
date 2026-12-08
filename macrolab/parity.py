"""Shared fixtures for the JavaScript-versus-Python parity tests (spec Section 3, 3b rule 8).

    python -m macrolab.cli parity-fixtures     # rewrites tests/fixtures/parity/parity.json

Each case holds the inputs the page would send to static/js/stats.js (computeAll) and the values
Python's `stats` module gives for them. tests/js/parity.test.mjs (run by `node --test`) asserts the
JavaScript matches within 1e-10 + 1e-9·|py|. A value Python cannot produce (too few observations,
division by zero) is stored as null, and JavaScript must then give a non-finite number.

A few display-only intermediates that `stats` does not expose (sums of squares, central moments,
correlation cross-products) are computed here with numpy, independently of the JavaScript.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Callable

import numpy as np

from . import stats
from . import series as sr
from . import tearsheet as ts

FIXTURE_PATH = sr.PROJECT_ROOT / "tests" / "fixtures" / "parity" / "parity.json"
HAND_PATH = sr.PROJECT_ROOT / "tests" / "fixtures" / "hand_examples.json"


def _clean(value: Any) -> Any:
    """JSON-safe: NaN and infinities become null; numpy types become plain Python."""
    if isinstance(value, (list, tuple, np.ndarray)):
        return [_clean(v) for v in value]
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if value is None:
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _try(fn: Callable[[], Any]) -> Any:
    try:
        return _clean(fn())
    except (ValueError, ZeroDivisionError, FloatingPointError):
        return None


def expected(inp: dict[str, Any]) -> dict[str, Any]:
    """Python's answer for every key that computeAll returns."""
    r = np.asarray(inp["r"], dtype=float)
    rf = np.asarray(inp["rf"], dtype=float)
    P, q, n = inp["P"], inp["q"], len(inp["r"])
    dates = None
    if inp.get("dates"):
        from datetime import date
        dates = [date.fromisoformat(d) for d in inp["dates"]]
    x = stats.excess_returns(r, rf)
    d = r - r.mean()

    with np.errstate(all="ignore"):
        dd = stats.drawdowns(r, dates)
        idx = dd.max_drawdown_index
        peak_value = dd.high_water_mark[idx + 1]
        peak_index = int(np.flatnonzero(dd.wealth[: idx + 2] == peak_value)[-1])
        mdd_spell = next((sp for sp in dd.spells if sp.start <= idx <= sp.end), None)
        longest = dd.longest_spell
        sortino_res = stats.sortino_ratio(r, rf, P)
        drag = stats.volatility_drag(r, P) if n >= 2 else None

        out = {
            "n": n,
            "cumulative": _try(lambda: stats.cumulative_return(r)),
            "cagr": _try(lambda: stats.cagr(r, P)),
            "mean": _try(lambda: stats.arithmetic_mean(r)),
            "annMean": _try(lambda: stats.annualized_mean(r, P)),
            "sumSqDev": _try(lambda: float(np.sum(d * d))),
            "sd": _try(lambda: stats.volatility(r)),
            "annVol": _try(lambda: stats.annualized_volatility(r, P)),
            "halfVariance": _try(lambda: drag["half_variance"]),
            "approxGeometric": _try(lambda: drag["approx_geometric"]),
            "dragGap": _try(lambda: drag["actual_gap"]),
            "se": _try(lambda: stats.standard_error_of_mean(r)),
            "ciLow": _try(lambda: stats.mean_confidence_interval(r)[0]),
            "ciHigh": _try(lambda: stats.mean_confidence_interval(r)[1]),
            "meanExcess": _try(lambda: stats.arithmetic_mean(x)),
            "sdExcess": _try(lambda: stats.volatility(x)),
            "annMeanExcess": _try(lambda: stats.annualized_mean(x, P)),
            "annVolExcess": _try(lambda: stats.annualized_volatility(x, P)),
            "sharpe": _try(lambda: stats.sharpe_ratio(r, rf, P)),
            "sumSqDown": _try(lambda: float(np.sum(np.minimum(x, 0.0) ** 2))),
            "downside": _try(lambda: stats.downside_deviation(r, rf)),
            "annDownside": _try(lambda: stats.downside_deviation(r, rf) * math.sqrt(P)),
            "sortino": _clean(sortino_res.value),
            "downPeriods": sortino_res.down_periods,
            "adjustedSortino": _try(lambda: stats.adjusted_sortino(sortino_res.value)),
            "wealth": _clean(dd.wealth),
            "drawdown": _clean(dd.drawdown),
            "maxDrawdown": _clean(dd.max_drawdown),
            "mddIndex": idx,
            "peakIndex": peak_index,
            "peakValue": _clean(peak_value),
            "troughValue": _clean(dd.wealth[idx + 1]),
            "mddOngoing": bool(mdd_spell.ongoing) if mdd_spell else False,
            "longestPeriods": longest.periods if longest else 0,
            "longestDays": (longest.calendar_days if longest else 0),
            "longestOngoing": bool(longest.ongoing) if longest else False,
            "calmar": _try(lambda: stats.calmar_ratio(r, P)),
            "m2": _try(lambda: float(np.mean(d ** 2))),
            "m3": _try(lambda: float(np.mean(d ** 3))),
            "m4": _try(lambda: float(np.mean(d ** 4))),
            "skewness": _try(lambda: stats.skewness(r)),
            "excessKurtosis": _try(lambda: stats.excess_kurtosis(r)),
            "autocorrs": _try(lambda: stats.autocorrelations(r, q)) or [None] * q,
            "adjVar": _try(lambda: stats.autocorr_adjusted_annual_variance(r, P, q)),
        }
        out["adjVol"] = None if out["adjVar"] is None else _try(lambda: math.sqrt(out["adjVar"]))

        spy = inp.get("spy")
        if spy is not None:
            y = np.array([np.nan if v is None else v for v in spy], dtype=float)
            ok = ~np.isnan(y)
            xs, ys = r[ok], y[ok]
            dx, dy = xs - xs.mean(), ys - ys.mean()
            out.update({
                "corr": _try(lambda: stats.correlation(xs, ys)) if ok.sum() >= 3 else None,
                "corrN": int(ok.sum()),
                "corrSxy": _try(lambda: float(np.sum(dx * dy))),
                "corrSxx": _try(lambda: float(np.sum(dx * dx))),
                "corrSyy": _try(lambda: float(np.sum(dy * dy))),
            })
    return out


def expected_modules(inp: dict[str, Any]) -> dict[str, Any]:
    """Python's modules block (variance squares and distribution) for computeModules' input."""
    with np.errstate(all="ignore"):
        out = ts.modules(np.asarray(inp["r"], dtype=float), inp["groupings"], inp["P"], inp["frequency"], inp["q"])
    return json.loads(json.dumps(out, default=_clean), parse_constant=lambda _: None)


def _with_expected(name: str, note: str, inp: dict[str, Any]) -> dict[str, Any]:
    return {"name": name, "note": note, "input": inp, "expected": expected(inp),
            "expected_modules": _clean_tree(expected_modules(inp))}


def _clean_tree(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _clean_tree(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean_tree(v) for v in value]
    if isinstance(value, (str, bool)) or value is None:
        return value
    return _clean(value)


def _synthetic_groupings(n: int, frequency: str) -> dict[str, list[str]]:
    """Labels for cases without dates: consecutive runs standing in for calendar groups."""
    if frequency == "daily":
        return {"day": [str(i) for i in range(n)], "week": [str(i // 5) for i in range(n)],
                "month": [str(i // 21) for i in range(n)]}
    return {"month": [str(i) for i in range(n)], "quarter": [str(i // 3) for i in range(n)],
            "year": [str(i // 12) for i in range(n)]}


def _case(name: str, r, rf, P: int, q: int, dates=None, spy=None, note: str = "",
          groupings=None, frequency: str | None = None) -> dict[str, Any]:
    inp = {
        "r": _clean(r), "rf": _clean(rf), "spy": None if spy is None else _clean(spy), "P": P, "q": q,
        "dates": dates, "tcrit": _clean(stats.t_critical(len(r))),
        "frequency": frequency or ("daily" if P == 252 else "monthly"),
    }
    inp["groupings"] = groupings or _synthetic_groupings(len(r), inp["frequency"])
    return _with_expected(name, note, inp)


def _from_tearsheet(name: str, slug: str, view: str, window: str = "latest", start: str | None = None,
                    end: str | None = None) -> dict[str, Any]:
    data = ts.tearsheet(slug, view, window, start=start, end=end)
    s = data["series"]
    period = f" {start} to {end}" if start or end else ""
    return _case(name, s["r"], s["rf"], data["periods_per_year"], data["popup"]["q"],
                 s["dates"], s["spy"], note=f"tear sheet inputs: {slug} {view} {window}{period}",
                 groupings=s["group_labels"], frequency=data["frequency_label"])


def build() -> dict[str, Any]:
    hand = json.loads(HAND_PATH.read_text(encoding="utf-8"))
    four = hand["four_months"]
    spells = hand["two_spells"]
    cases = [
        _case("hand_four_months", four["returns"], [four["rf_per_period"]] * len(four["returns"]),
              four["periods_per_year"], 5, note="tests/fixtures/hand_examples.json; too short for autocorrelations"),
        _case("hand_two_spells", spells["returns"], [0.0] * len(spells["returns"]), 12, 5,
              dates=spells["dates"], note="two underwater spells with calendar days"),
        _from_tearsheet("manager_monthly", "synthetic-manager", "monthly", "full"),   # decision 199(3)
        _from_tearsheet("aqmix_daily_latest", "aqmix", "daily", "latest"),
        _from_tearsheet("aqmix_daily_full", "aqmix", "daily", "full"),
        _from_tearsheet("aqmix_monthly", "aqmix", "monthly", "full"),
        _from_tearsheet("dbmf_daily_latest", "dbmf", "daily", "latest"),
        _from_tearsheet("kmlm_monthly", "kmlm", "monthly", "full"),
        # decision 92(4): chosen periods, applied by the server before anything is computed
        _from_tearsheet("manager_monthly_window", "synthetic-manager", "monthly", "full", "2022-01", "2023-12"),
        _from_tearsheet("aqmix_daily_window", "aqmix", "daily", "full", "2024-01-02", "2024-03-28"),
        _from_tearsheet("aqmix_monthly_window", "aqmix", "monthly", "full", "2015-07", "2016-06"),
    ]
    edited = json.loads(json.dumps(next(c for c in cases if c["name"] == "manager_monthly")["input"]))
    edited["r"][10] = -0.04  # a −4% month injected, as a cell edit would
    cases.append(_with_expected("manager_monthly_edited", "December 2021 replaced by −4%", edited))
    # Returns sitting exactly on histogram bin edges, where value / width rounds just below the
    # integer (e.g. −0.07 / 0.01 = −7.000000000000001): both languages must snap them up (rule 6).
    edges = [-0.07, -0.14, 0.15, 0.03, -0.03, 0.0299, -0.0001, 0.05, 0.10, -0.02, 0.07, 0.0]
    cases.append(_case("bin_edges", edges, [0.0] * len(edges), 12, 5,
                       note="whole-percent returns on exact bin edges (Milestone 4 rule 6)"))
    up = [0.02, 0.01] * 6
    cases.append(_case("no_drawdown", up, [0.001] * 12, 12, 5, note="every month up: Calmar and Sortino undefined"))
    # Exact zeros, so the variance is exactly 0 in both languages (a constant like 0.01 leaves float
    # noise in the deviations, and the autocorrelation of noise is not a meaningful comparison).
    cases.append(_case("flat", [0.0] * 10, [0.0] * 10, 12, 5,
                       note="zero variance: Sharpe, Sortino, skewness and autocorrelations undefined"))
    return {
        "_about": "Written by `python -m macrolab.cli parity-fixtures` from macrolab.stats. Do not edit by hand.",
        "tolerance": {"abs": 1e-10, "rel": 1e-9},
        "cases": cases,
    }


def recompute(stored: dict[str, Any]) -> dict[str, Any]:
    """Decision 143(4): the Python results recomputed from each stored case's own inputs. Lab 1's inputs (the AQMIX,
    DBMF and KMLM cases) are now refreshed every day on each machine, so `build()` moves with the data; what the
    freshness test guards is the formulas, which this checks without reading `data/`."""
    out = dict(stored)
    out["cases"] = [{**c, "expected": expected(c["input"]), "expected_modules": _clean_tree(expected_modules(c["input"]))}
                    for c in stored["cases"]]
    return out


def write(path: Path = FIXTURE_PATH) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(build(), indent=1, allow_nan=False) + "\n", encoding="utf-8", newline="\n")
    return path


# ---------------------------------------------------------------------------
# Decision 181: the rolling 12-month returns' parity cases, in their own file so parity.json is unchanged
# ---------------------------------------------------------------------------

ROLLING_PATH = sr.PROJECT_ROOT / "tests" / "fixtures" / "parity" / "rolling12.json"


def _months(first: str, n: int) -> list[str]:
    y, m = map(int, first.split("-"))
    i = y * 12 + m - 1
    return [f"{(i + k) // 12:04d}-{(i + k) % 12 + 1:02d}" for k in range(n)]


def rolling_build() -> dict[str, Any]:
    """Static inputs only (no file under data/ is read, so the fixture never moves with a refresh)."""
    rng = np.random.default_rng(181)
    mgr = sr.load("synthetic-manager")                 # decision 199(3)
    cases = [
        {"name": "thirteen_months", "months": _months("2024-01", 13),
         "r": [0.01, -0.02, 0.03, 0.0, 0.015, -0.005, 0.02, 0.01, -0.01, 0.005, 0.0, 0.025, -0.03]},
        {"name": "gap_inside", "months": _months("2020-01", 30),
         "r": [None if k == 14 else float(v) for k, v in enumerate(rng.normal(0.005, 0.03, 30))]},
        {"name": "even_n", "months": _months("2019-01", 15), "r": [float(v) for v in rng.normal(0.0, 0.02, 15)]},
        {"name": "manager_monthly", "months": [row["date"][:7] for row in mgr["returns"]],
         "r": [float(row["r"]) for row in mgr["returns"]], "estimated": ["2026-10"]},
        {"name": "estimated_inside", "months": _months("2018-01", 30), "estimated": ["2019-03", "2019-04"],
         "r": [float(v) for v in rng.normal(0.004, 0.02, 30)]},
        {"name": "long_random", "months": _months("2001-07", 240), "r": [float(v) for v in rng.normal(0.006, 0.04, 240)]},
    ]
    return {"tolerance": {"abs": 1e-10, "rel": 1e-9}, "cases": rolling_recompute({"cases": cases})["cases"]}


def rolling_recompute(stored: dict[str, Any]) -> dict[str, Any]:
    out = dict(stored)
    cases = []
    for c in stored["cases"]:
        w = stats.mark_estimated(stats.rolling_compound(c["months"], c["r"], 12), c.get("estimated", []))
        cases.append({"name": c["name"], "months": c["months"], "r": c["r"], "estimated": c.get("estimated", []),
                      "windows": w, "summary": stats.rolling_summary(w)})
    out["cases"] = cases
    return out


def write_rolling(path: Path = ROLLING_PATH) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rolling_build(), indent=1, allow_nan=False) + "\n", encoding="utf-8", newline="\n")
    return path
