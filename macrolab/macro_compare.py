"""Decision 94(5), D5: the Macro comparison's history (revised values only).

For two countries and one indicator: each side's revised history as the panels already use it (US BLS/BEA, UK ONS,
euro area / DE / FR / IT Eurostat, Japan OECD KEI; policy rates from data/policy/), the periods both publish (no
carry-forward, no interpolation) and the difference A - B in percentage points. Only stored data is read; a series not
stored for a country answers "not stored" for that side, never a fetch.

Labels: monthly "YYYY-MM", quarterly "YYYY-Qn". GDP is the seasonally adjusted annual rate, as each panel shows it
(plain q/q annualised ((1 + q/100)^4 - 1) x 100 where the source publishes q/q). The policy rate is the month-end rate
in force (the last stored day for the current month); a target range counts as its midpoint.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

COUNTRIES = {"us": "United States", "uk": "United Kingdom", "de": "Germany", "fr": "France", "it": "Italy",
             "jp": "Japan", "ea": "Euro area"}
INDICATORS = {"headline": "Headline inflation", "core": "Core inflation", "services": "Services inflation",
              "gdp": "Real GDP growth (SAAR)", "unemployment": "Unemployment rate", "policy": "Policy rate in force"}
PANEL_KEY = {"headline": "cpi", "core": "core_cpi", "services": "services_cpi", "gdp": "gdp",
             "unemployment": "unemployment"}
POLICY_BANK = {"us": "fed", "uk": "boe", "jp": "boj", "de": "ecb", "fr": "ecb", "it": "ecb", "ea": "ecb"}
NOTE = ("Revised values only (today's figures for every period): an as-known history would need a vintage per date. "
        "Periods both sides publish; no carry-forward.")
MIDPOINT = "a target range counts as its midpoint"

_cache: dict[tuple, Any] = {}


def _saar(q: pd.Series) -> pd.Series:
    return ((1 + q / 100) ** 4 - 1) * 100


def _label_ts(ts: pd.Timestamp, freq: str) -> str:
    return ts.strftime("%Y-%m") if freq == "M" else f"{ts.year}-Q{(ts.month - 1) // 3 + 1}"


def _clean(s: pd.Series) -> pd.Series:
    s = s.astype(float)
    return s[np.isfinite(s.to_numpy())]


def _us(key: str) -> dict | None:
    from . import macro_us as mu

    ind = next((i for i in mu.INDICATORS if i.key == key), None)
    if ind is None:
        return None
    sid = ind.revised[-1][0]
    freq = mu.SERIES[sid].frequency
    how = {"yoy": "yoy", "level": "level", "growth": "growth_published"}[ind.transform]
    s = _clean(mu.transform(mu.load_revised(sid), how, freq))
    s.index = [_label_ts(t, freq) for t in s.index]
    meta = mu.load_meta(sid)
    return {"series": s, "freq": freq, "definition": ind.definition, "name": ind.name,
            "source": meta.get("source", sid), "credit": meta.get("credit") or meta.get("source", sid)}


def _uk(key: str) -> dict | None:
    from . import macro_uk as mk
    from .sources import ons

    row = mk.BY_KEY.get(key)
    if row is None:
        return None
    rel = mk.load_releases(row.cdids[0], row.datasets, row.freq)
    if not rel:
        return None
    cur = mk.current_release(rel)
    s = _clean(cur.values)
    s.index = [mk.period_label(p) for p in s.index]
    if key == "gdp":
        s = _saar(s)
    return {"series": s, "freq": row.freq, "definition": row.definition, "name": row.name,
            "source": f"ONS {row.cdids[0]} ({cur.dataset.upper()}, released {cur.release_date.isoformat()})",
            "credit": ons.CREDIT}


def _eurostat(area: str, key: str) -> dict | None:
    from . import macro_ea as me

    row = next((r for r in me.ROWS if r.key == key), None)
    if row is None:
        return None
    got = me.load("ea", "unemployment_latest_vintage") if (area == "ea" and key == "unemployment") \
        else me.load(area, row.stem)
    if got is None:
        return None
    s, meta = got
    s = _clean(s)
    if key == "gdp":
        s = _saar(s)
    return {"series": s, "freq": row.freq, "definition": row.definition, "name": row.name,
            "source": f"Eurostat {meta['dataset']}" + (f", vintage {meta['revdate']}" if meta.get("revdate") else ""),
            "credit": meta.get("credit", "Source: Eurostat")}


def _oecd(country: str, key: str) -> dict | None:
    from . import macro_intl as mi

    ind = mi.BY_KEY.get(key)
    if ind is None:
        return None
    s = mi.load_revised(country, key)
    if s is None:
        return None
    s = _clean(s)
    s.index = [mi._label(t, ind.freq) for t in s.index]
    if key == "gdp":
        s = _saar(s)
    return {"series": s, "freq": ind.freq, "definition": ind.definition, "name": ind.name,
            "source": "OECD Key Short-Term Economic Indicators (KEI)", "credit": mi.CREDIT}


def _policy(country: str) -> dict | None:
    from . import policy as pol

    code = POLICY_BANK[country]
    if not pol.paths(code)[0].exists():
        return None
    rows, _, meta = pol.load(code)
    last = rows.index[-1]
    if code in ("ecb",):           # change-dated rows: covered to the New York date of the last check (decision 63(1))
        checked = (meta.get("last_update") or {}).get("checked_utc")
        if checked:
            ny = pd.Timestamp(checked).tz_convert("America/New_York").tz_localize(None).normalize()
            last = max(last, ny)
    months = pd.period_range(rows.index[0].to_period("M"), last.to_period("M"), freq="M")
    vals, ranged, labels = {}, False, []
    for m in months:
        day = min(m.to_timestamp(how="end").normalize(), last)        # never past the last stored day (decision 76(8))
        r = pol._rate_on(code, day, rows)
        if r is None:
            continue
        if r["label"] not in labels:
            labels.append(r["label"])
        if r["kind"] == "range":
            vals[str(m)] = (r["lower"] + r["upper"]) / 2
            ranged = True
        elif r.get("value") is not None:
            vals[str(m)] = r["value"]
    s = _clean(pd.Series(vals, dtype=float))
    name = pol.BANKS[code].name
    return {"series": s, "freq": "M", "name": "Policy rate in force",
            "definition": f"{name}: the rate in force at each month end ({'; '.join(labels)})"
                          + (f"; {MIDPOINT}" if ranged else "") + ".",
            "source": f"MacroLab data/policy/{code}.csv", "credit": f"{name} (stored policy rates)"}


def _file_stamp(country: str, indicator: str) -> tuple:
    """Cache key: the modification times of the folders read (a refresh invalidates the cache)."""
    from .series import DATA_DIR

    folder = DATA_DIR / ("policy" if indicator == "policy" else "macro")
    try:
        return tuple(sorted((p.name, p.stat().st_mtime) for p in folder.rglob("*.csv")
                            if indicator == "policy" or p.parts[-2] in (country, "eurostat", "ons")))
    except OSError:
        return ()


def history(country: str, indicator: str) -> dict | None:
    """One side's revised history, or None when MacroLab stores none for this country and indicator."""
    if country not in COUNTRIES or indicator not in INDICATORS:
        raise KeyError(f"{country!r} / {indicator!r}")
    key = (country, indicator, _file_stamp(country, indicator))
    if key in _cache:
        return _cache[key]
    if indicator == "policy":
        out = _policy(country)
    else:
        pk = PANEL_KEY[indicator]
        out = (_us(pk) if country == "us" else _uk(pk) if country == "uk" else _oecd(country, pk) if country == "jp"
               else _eurostat(country, pk))
    if out is not None and out["series"].empty:
        out = None
    _cache[key] = out
    return out


def compare(a: str, b: str, indicator: str, start: str | None = None, end: str | None = None) -> dict[str, Any]:
    """Both sides' revised histories on the periods both publish, and A - B in percentage points."""
    if a == b:
        raise ValueError("choose two different countries")
    sides, hist = {}, {}
    for code in (a, b):
        h = history(code, indicator)
        hist[code] = h
        if h is None:
            sides[code] = {"country": code, "name": COUNTRIES[code], "status": "not stored"}
        else:
            s = h["series"]
            sides[code] = {"country": code, "name": COUNTRIES[code], "status": "stored", "indicator_name": h["name"],
                           "definition": h["definition"], "source": h["source"], "credit": h["credit"],
                           "frequency": "monthly" if h["freq"] == "M" else "quarterly",
                           "first": s.index[0], "last": s.index[-1]}
    out: dict[str, Any] = {"a": sides[a], "b": sides[b], "indicator": indicator, "indicator_name": INDICATORS[indicator],
                           "basis": "revised", "note": NOTE, "periods": [], "a_values": [], "b_values": [], "diff": []}
    if hist[a] is None or hist[b] is None:
        return out
    common = hist[a]["series"].index.intersection(hist[b]["series"].index)
    periods = sorted(p for p in common if (start is None or p >= start) and (end is None or p <= end))
    av = [float(hist[a]["series"][p]) for p in periods]
    bv = [float(hist[b]["series"][p]) for p in periods]
    out.update({"periods": periods, "a_values": av, "b_values": bv, "diff": [x - y for x, y in zip(av, bv)],
                "frequency": sides[a]["frequency"]})
    return out


def availability() -> list[dict[str, Any]]:
    """Every country x indicator: stored history or not, first and last period (for the report and the page)."""
    out = []
    for ind in INDICATORS:
        for c in COUNTRIES:
            h = history(c, ind)
            out.append({"indicator": ind, "country": c, "stored": h is not None,
                        "first": h["series"].index[0] if h else None, "last": h["series"].index[-1] if h else None})
    return out


def period_date(label: str) -> dt.date:
    """'2026-10' -> 2026-10-01; '2026-Q3' -> 2026-07-01 (the chart's time axis)."""
    if "-Q" in label:
        y, q = label.split("-Q")
        return dt.date(int(y), 3 * int(q) - 2, 1)
    y, m = label.split("-")
    return dt.date(int(y), int(m), 1)
