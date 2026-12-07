"""Lab 2, milestone L2-4: US macro panel, revised and as-known.

Storage, under data/macro/us/:
- <SERIES>.csv           revised values (today's figures, from the original publishers since decisions 76-77)
- <SERIES>_vintages.csv  compact real-time rows: date, value, realtime_start, realtime_end ('' = still current)
- <SERIES>.meta.json     source, title, units, seasonal adjustment, frequency, first vintage date

Sourcing (decisions 73, 76, 77; 2026-11-23):
- Revised values come from the original publishers, written by the refresh workflow on GitHub Actions (`update`,
  source `us_macro`): the BLS public API (CPI, core CPI, CPI NSA, PPI final demand and finished goods, unemployment)
  and the BEA API (PCE and core PCE price indexes, real GDP growth and real GDP). CPIAUCNS 1913-01 to 1946-12 and the
  discontinued PPIFGS stay static FRED history (decision 77(3)). Each series' meta names its source.
- As-known values come from ALFRED vintages through the FRED API (a free key in FRED_API_KEY, read at the moment of the
  request, never printed, logged, stored or committed). This stays a manual step:

    python -m macrolab.cli fetch-us-macro --vintages              # as-known values (FRED API; needs FRED_API_KEY)

  ALFRED's no-key "Download Data" form reset the connection twice for our honest client (20 Nov 2026), so vintages
  come only from the FRED API. Without vintages the panel shows revised values and marks as-known "awaiting key".
- `fetch-us-macro` without --vintages is the original L2-4 rebuild from FRED CSVs (fetch_revised); the refresh no
  longer uses it, and running it would replace the publishers' files with FRED's.

Definitions (shown on the page):
- As-known on date D: only values whose real-time period contains D (realtime_start <= D < realtime_end); the latest
  reference period in that vintage; its release date is that value's realtime_start. No look-ahead.
- Revised: today's value for the same reference period; revision = revised - as-known, in percentage points.
- Inflation: year-on-year % = index_t / index_{t-12} - 1, computed within one vintage (never mixing vintages);
  month-on-month % shown smaller.
- GDP: quarter-on-quarter growth at a seasonally adjusted annual rate, as published (A191RL1Q225SBEA). Before that
  series' first vintage (2014-09-26) the as-known growth is computed within each GDPC1 vintage as
  ((x_t / x_{t-1})^4 - 1) x 100, labelled so.
- Unemployment: the level, in %.
- No vintage covering D: "revised only", with the reference period chosen by a fixed, conservative publication lag
  (monthly: the month ending at least one full month before D's month; quarterly: the quarter ending at least two full
  months before D), labelled so.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from . import net
from .curves import CurveError, USER_AGENT, download
from .fetch_fred import parse_csv
from .series import DATA_DIR, utc_now_iso

MACRO_DIR = DATA_DIR / "macro" / "us"
FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}"
FRED_API = ("https://api.stlouisfed.org/fred/series/observations?series_id={sid}&realtime_start=1776-07-04"
            "&realtime_end=9999-12-31&file_type=json&api_key={key}")
KEY_ENV = "FRED_API_KEY"
PAGE = 100000          # the FRED API's largest page
PAUSE_SECONDS = 1.0    # between requests


@dataclass(frozen=True)
class Series:
    sid: str
    title: str
    units: str
    seasonal: str
    frequency: str              # M or Q
    first_vintage: str | None   # from the ALFRED download page, 20 Nov 2026


SERIES: dict[str, Series] = {s.sid: s for s in [
    Series("CPIAUCSL", "Consumer Price Index for All Urban Consumers: All Items in U.S. City Average",
           "Index 1982-1984=100", "Seasonally Adjusted", "M", "1972-07-21"),
    Series("CPILFESL", "Consumer Price Index for All Urban Consumers: All Items Less Food and Energy in U.S. City Average",
           "Index 1982-1984=100", "Seasonally Adjusted", "M", "1996-12-12"),
    Series("CPIAUCNS", "Consumer Price Index for All Urban Consumers: All Items in U.S. City Average",
           "Index 1982-1984=100", "Not Seasonally Adjusted", "M", None),
    Series("PCEPI", "Personal Consumption Expenditures: Chain-type Price Index", "Index 2017=100",
           "Seasonally Adjusted", "M", "2000-08-01"),
    Series("PCEPILFE", "Personal Consumption Expenditures Excluding Food and Energy (Chain-Type Price Index)",
           "Index 2017=100", "Seasonally Adjusted", "M", "2000-08-01"),
    Series("PPIFIS", "Producer Price Index by Commodity: Final Demand", "Index Nov 2009=100", "Seasonally Adjusted",
           "M", "2014-02-19"),
    Series("WPSFD49207", "Producer Price Index by Commodity: Final Demand: Finished Goods", "Index 1982=100",
           "Seasonally Adjusted", "M", "2015-03-13"),
    Series("PPIFGS", "Producer Price Index by Commodity for Finished Goods (DISCONTINUED)", "Index 1982=100",
           "Seasonally Adjusted", "M", "1982-02-12"),
    Series("A191RL1Q225SBEA", "Real Gross Domestic Product",
           "Percent Change from Preceding Period, Seasonally Adjusted Annual Rate", "Seasonally Adjusted Annual Rate",
           "Q", "2014-09-26"),
    Series("GDPC1", "Real Gross Domestic Product", "Billions of Chained 2017 Dollars", "Seasonally Adjusted Annual Rate",
           "Q", "1991-12-04"),
    Series("UNRATE", "Unemployment Rate", "Percent", "Seasonally Adjusted", "M", "1960-03-15"),
]}


@dataclass(frozen=True)
class Indicator:
    key: str
    name: str
    transform: str                         # yoy | level | growth
    revised: list[tuple[str, str | None]]  # (series, used for reference periods from this date) newest last
    vintages: list[tuple[str, str]]        # (series, used for as-known dates D from this date) newest last
    definition: str


INDICATORS: list[Indicator] = [
    Indicator("cpi", "CPI", "yoy", [("CPIAUCSL", None)], [("CPIAUCSL", "1972-07-21")],
              "Headline CPI (all items, seasonally adjusted, CPIAUCSL): year-on-year % from index levels."),
    Indicator("core_cpi", "Core CPI", "yoy", [("CPILFESL", None)], [("CPILFESL", "1996-12-12")],
              "CPI less food and energy (CPILFESL, seasonally adjusted): year-on-year %."),
    Indicator("pce", "PCE prices", "yoy", [("PCEPI", None)], [("PCEPI", "2000-08-01")],
              "Personal Consumption Expenditures chain-type price index (PCEPI): year-on-year %."),
    Indicator("core_pce", "Core PCE prices", "yoy", [("PCEPILFE", None)], [("PCEPILFE", "2000-08-01")],
              "PCE price index less food and energy (PCEPILFE): year-on-year %."),
    Indicator("ppi", "PPI", "yoy", [("WPSFD49207", None), ("PPIFIS", "2009-11-01")],
              [("PPIFGS", "1982-02-12"), ("PPIFIS", "2014-02-19")],
              "Producer Price Index, final demand (PPIFIS, from Nov 2009; as-known from its first vintage, "
              "2014-02-19). Before that the headline was finished goods: as-known from PPIFGS (discontinued), revised "
              "from WPSFD49207 (finished goods, current). Labelled, never spliced silently."),
    Indicator("gdp", "Real GDP growth", "growth", [("A191RL1Q225SBEA", None)],
              [("GDPC1", "1991-12-04"), ("A191RL1Q225SBEA", "2014-09-26")],
              "Real GDP, % change from the preceding quarter at a seasonally adjusted annual rate, as published "
              "(A191RL1Q225SBEA). As-known before 2014-09-26: computed within each GDPC1 vintage."),
    Indicator("unemployment", "Unemployment rate", "level", [("UNRATE", None)], [("UNRATE", "1960-03-15")],
              "Civilian unemployment rate (UNRATE), %, seasonally adjusted."),
]


# ---------------------------------------------------------------------------
# Parsers
# ---------------------------------------------------------------------------

def parse_revised(text: str, sid: str) -> pd.Series:
    return parse_csv(text, sid).dropna()


def parse_api_vintages(payload: str | dict) -> pd.DataFrame:
    """FRED API series/observations JSON with a full real-time range -> compact rows
    (date, value, realtime_start, realtime_end); "." values dropped; realtime_end 9999-12-31 stored as ''."""
    j = json.loads(payload) if isinstance(payload, str) else payload
    rows = []
    for o in j.get("observations", []):
        if o.get("value") in (".", "", None):
            continue
        end = o["realtime_end"]
        rows.append({"date": o["date"], "value": float(o["value"]), "realtime_start": o["realtime_start"],
                     "realtime_end": "" if end.startswith("9999") else end})
    return pd.DataFrame(rows, columns=["date", "value", "realtime_start", "realtime_end"])


# ---------------------------------------------------------------------------
# As-known and revised
# ---------------------------------------------------------------------------

def snapshot(vint: pd.DataFrame, day) -> pd.Series:
    """The whole series as it was known on `day`: for each observation date, the value whose real-time period
    contains day (realtime_start <= day < realtime_end, open end = still current). Index = observation dates,
    sorted; attribute 'release' maps each date to its realtime_start."""
    d = pd.Timestamp(day).strftime("%Y-%m-%d")
    start = vint["realtime_start"].astype(str)
    end = vint["realtime_end"].fillna("").astype(str)
    v = vint[(start <= d) & ((end == "") | (d < end))]
    v = v.sort_values(["date", "realtime_start"]).drop_duplicates("date", keep="last")
    s = pd.Series(v["value"].to_numpy(dtype=float), index=pd.DatetimeIndex(v["date"]))
    s.attrs["release"] = dict(zip(pd.DatetimeIndex(v["date"]), v["realtime_start"]))
    return s.sort_index()


def first_vintage(vint: pd.DataFrame) -> str | None:
    return None if vint.empty else str(vint["realtime_start"].min())


def transform(levels: pd.Series, how: str, freq: str) -> pd.Series:
    """Apply the indicator's transform to one consistent series (one vintage, or the revised data)."""
    if how == "level" or how == "growth_published":
        return levels
    if how == "yoy":
        lag = 12 if freq == "M" else 4
        prev = levels.shift(lag, freq="MS" if freq == "M" else "QS")
        return (levels / prev.reindex(levels.index) - 1) * 100
    if how == "mom":
        prev = levels.shift(1, freq="MS")
        return (levels / prev.reindex(levels.index) - 1) * 100
    if how == "saar_from_level":
        prev = levels.shift(1, freq="QS")
        return ((levels / prev.reindex(levels.index)) ** 4 - 1) * 100
    raise ValueError(how)


def conservative_period(day, freq: str) -> pd.Timestamp:
    """Reference period used when no vintage covers `day` (revised only): monthly, the month ending at least one full
    month before day's month; quarterly, the latest quarter ending at least two full months before day."""
    day = pd.Timestamp(day)
    if freq == "M":
        return (day.to_period("M") - 2).to_timestamp()
    cutoff = day - pd.DateOffset(months=2)
    q = cutoff.to_period("Q")
    if q.end_time.normalize() > cutoff:   # that quarter has not ended by the cutoff: take the one before
        q -= 1
    return q.to_timestamp()


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

def _paths(sid: str, base: Path = MACRO_DIR) -> tuple[Path, Path, Path]:
    base = Path(base)
    return base / f"{sid}.csv", base / f"{sid}_vintages.csv", base / f"{sid}.meta.json"


def fetch_revised(from_dir: Path | None = None, base: Path = MACRO_DIR) -> list[Path]:
    """L2-4's original rebuild of the revised files from FRED CSVs (or saved CSVs in from_dir).

    Not used by the refresh: since decisions 76-77 the refresh workflow writes the revised files from the BLS and BEA
    APIs (update.py, source `us_macro`). Running this replaces those files and metas with FRED's copies; kept only as a
    manual fallback.
    """
    base = Path(base)
    base.mkdir(parents=True, exist_ok=True)
    out = []
    with tempfile.TemporaryDirectory(prefix="macrolab_macro_") as tmp:
        folder = Path(from_dir) if from_dir else Path(tmp)
        for sid, s in SERIES.items():
            path = folder / f"{sid}.csv"
            if from_dir is None:
                download(FRED_CSV.format(sid=sid), path)
            elif not path.exists():
                raise CurveError(f"{path} not found in --from-dir")
            series = parse_revised(path.read_text(encoding="utf-8"), sid)
            rev_path, vin_path, meta_path = _paths(sid, base)
            df = pd.DataFrame({"value": series})
            df.index = df.index.strftime("%Y-%m-%d")
            df.index.name = "date"
            df.to_csv(rev_path, float_format="%.10g", lineterminator="\n")
            meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
            meta.update({"series": sid, "title": s.title, "units": s.units, "seasonal_adjustment": s.seasonal,
                         "frequency": "monthly" if s.frequency == "M" else "quarterly",
                         "source": "FRED (Federal Reserve Bank of St. Louis), fredgraph CSV",
                         "first_observation": df.index[0], "last_observation": df.index[-1],
                         "first_vintage_listed_on_alfred": s.first_vintage,
                         "revised_retrieved_utc": utc_now_iso(),
                         "vintages_stored": vin_path.exists()})
            meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
            out.append(rev_path)
    return out


def _mask(text: str, key: str | None) -> str:
    return text.replace(key, "<FRED_API_KEY>") if key else text


def fetch_vintages(sids: list[str] | None = None, base: Path = MACRO_DIR) -> list[Path]:
    """FRED API vintages (all real-time periods) for the series that have them. Needs FRED_API_KEY in the
    environment; raises CurveError('awaiting key') otherwise. The key never leaves this function's request."""
    key = os.environ.get(KEY_ENV)
    if not key:
        raise CurveError("awaiting key: set the FRED_API_KEY environment variable (outside the repository)")
    out = []
    for sid in sids or [s for s, v in SERIES.items() if v.first_vintage]:
        frames, offset, total, size = [], 0, None, 0
        with tempfile.TemporaryDirectory(prefix="macrolab_vint_") as tmp:
            while total is None or offset < total:
                dest = Path(tmp) / f"{sid}_{offset}.json"
                url = FRED_API.format(sid=sid, key=key) + f"&limit={PAGE}&offset={offset}"
                # The URL (with the key) goes to curl on standard input, never on the command line or in a log.
                cmd = ["-4", "-sS", "--fail", "--max-time", "300", "-A", USER_AGENT, "-o", str(dest), "-K", "-"]
                r = net.run_curl(cmd, input=f'url = "{url}"\n', capture_output=True, text=True)
                if r.returncode != 0:
                    raise CurveError(_mask(f"FRED API failed for {sid}: {r.stderr.strip()}", key))
                payload = json.loads(dest.read_text(encoding="utf-8"))
                size += dest.stat().st_size
                total = int(payload.get("count", 0))
                frames.append(parse_api_vintages(payload))
                offset += PAGE
                time.sleep(PAUSE_SECONDS)
            df = pd.concat(frames, ignore_index=True) if frames else parse_api_vintages({"observations": []})
            if total is not None and len(df) > total:
                raise CurveError(f"{sid}: more rows than the API's count")
        rev_path, vin_path, meta_path = _paths(sid, base)
        df.to_csv(vin_path, index=False, lineterminator="\n")
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {"series": sid}
        meta.update({"vintages_stored": True, "first_vintage_stored": first_vintage(df),
                     "vintages_source": "FRED API series/observations, realtime 1776-07-04 to 9999-12-31",
                     "vintages_retrieved_utc": utc_now_iso(), "vintage_rows": int(len(df)),
                     "vintage_bytes_downloaded": size})
        meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        out.append(vin_path)
    return out


def load_revised(sid: str, base: Path = MACRO_DIR) -> pd.Series:
    rev_path = _paths(sid, base)[0]
    if not rev_path.exists():
        raise CurveError(f"no stored revised data for {sid}; run fetch-us-macro")
    df = pd.read_csv(rev_path, parse_dates=["date"], index_col="date")
    return df["value"].astype(float)


def load_vintages(sid: str, base: Path = MACRO_DIR) -> pd.DataFrame | None:
    vin_path = _paths(sid, base)[1]
    if not vin_path.exists():
        return None
    return pd.read_csv(vin_path, dtype={"date": str, "realtime_start": str, "realtime_end": str},
                       keep_default_na=False).astype({"value": float})


def load_meta(sid: str, base: Path = MACRO_DIR) -> dict:
    p = _paths(sid, base)[2]
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


# ---------------------------------------------------------------------------
# The panel
# ---------------------------------------------------------------------------

def _pick(rules: list[tuple[str, str | None]], when: pd.Timestamp) -> str | None:
    chosen = None
    for sid, start in rules:
        if start is None or when >= pd.Timestamp(start):
            chosen = sid
    return chosen


def _period_label(ts: pd.Timestamp, freq: str) -> str:
    return ts.strftime("%Y-%m") if freq == "M" else f"{ts.year}-Q{(ts.month - 1) // 3 + 1}"


def _revised_value(ind: Indicator, period: pd.Timestamp, freq: str, base: Path) -> tuple[float | None, float | None, str]:
    sid = _pick(ind.revised, period)
    lv = load_revised(sid, base)
    how = {"yoy": "yoy", "level": "level", "growth": "growth_published"}[ind.transform]
    val = transform(lv, how, freq).get(period, np.nan)
    mom = transform(lv, "mom", freq).get(period, np.nan) if ind.transform == "yoy" else np.nan
    f = lambda x: None if x is None or not np.isfinite(x) else float(x)
    return f(val), f(mom), sid


def indicator_on(ind: Indicator, day, base: Path = MACRO_DIR) -> dict[str, Any]:
    day = pd.Timestamp(day)
    freq = SERIES[ind.revised[-1][0]].frequency
    out: dict[str, Any] = {"key": ind.key, "name": ind.name, "definition": ind.definition,
                           "frequency": "monthly" if freq == "M" else "quarterly",
                           "unit": "%" if ind.transform != "level" else "% (level)"}
    vsid = _pick([(s, st) for s, st in ind.vintages], day)
    vint = load_vintages(vsid, base) if vsid else None
    as_known = None
    known_period = None
    status = None
    if vsid is None:
        status = "revised only: no vintage covers this date"
    elif vint is None:
        status = "awaiting key: as-known vintages not downloaded (FRED API key needed)"
    else:
        snap = snapshot(vint, day)
        if snap.empty:
            status = "revised only: no vintage covers this date"
        else:
            if ind.transform == "yoy":
                series_t = transform(snap, "yoy", freq)
            elif ind.transform == "growth":
                series_t = snap if vsid == "A191RL1Q225SBEA" else transform(snap, "saar_from_level", freq)
            else:
                series_t = snap
            series_t = series_t.dropna()
            if series_t.empty:
                status = "revised only: the vintage holds too little history for this transform"
            else:
                period = series_t.index[-1]
                known_period = period
                mom =transform(snap, "mom", freq).get(period, np.nan) if ind.transform == "yoy" else np.nan
                as_known = {"value": float(series_t.iloc[-1]), "mom": None if not np.isfinite(mom) else float(mom),
                            "reference_period": _period_label(period, freq),
                            "release_date": snap.attrs["release"][period], "vintage_series": vsid,
                            "computed": ind.transform == "growth" and vsid == "GDPC1"}
    period = known_period if as_known else conservative_period(day, freq)
    rv, rmom, rsid = _revised_value(ind, period, freq, base)
    out.update({
        "reference_period": _period_label(period, freq), "as_known": as_known, "status": status or "as-known",
        "revised": {"value": rv, "mom": rmom, "series": rsid,
                    **({"label": load_meta(rsid, base)["pending"]} if load_meta(rsid, base).get("pending") else {})},
        "revision_pp": None if not as_known or rv is None else rv - as_known["value"],
        "series_ids": sorted({s for s, _ in ind.revised} | {s for s, _ in ind.vintages}),
    })
    if not as_known:
        out["reference_rule"] = ("revised only; reference period chosen by a fixed conservative publication lag "
                                 "(monthly: two months back; quarterly: the quarter ending at least two full months "
                                 "back), release date not known without vintages")
    return out


def panel(day, base: Path = MACRO_DIR) -> list[dict[str, Any]]:
    return [indicator_on(ind, day, base) for ind in INDICATORS]


_BLS_SERIES = re.compile(r"series (\S+)$")
_BEA_TABLE = re.compile(r"NIPA Table (\S+), line (\d+) \((\S+)\)$")


def credit(base: Path = MACRO_DIR) -> str:
    """Decision 94(4), C1: the panel's credit, built from what is stored (each series' meta `source`, its
    `history_segments`, and whether vintages are stored), never hard-coded."""
    bls: list[str] = []
    bea: dict[str, list[str]] = {}
    fred: list[str] = []
    bls_note = ""
    vintages = False
    for sid in SERIES:
        meta = load_meta(sid, base)
        src = meta.get("source", "")
        vintages = vintages or _paths(sid, base)[1].exists()
        if src.startswith("U.S. Bureau of Labor Statistics"):
            m = _BLS_SERIES.search(src)
            if m and m.group(1) not in bls:
                bls.append(m.group(1))
            note = (meta.get("credit") or "").split(" BLS.gov ", 1)
            if len(note) == 2:
                bls_note = "BLS.gov " + note[1]
        elif src.startswith("U.S. Bureau of Economic Analysis"):
            m = _BEA_TABLE.search(src)
            if m:
                bea.setdefault(m.group(1), []).append(f"line {m.group(2)} ({m.group(3)})")
        elif src.startswith("FRED"):
            fred.append(f"{sid} (discontinued)" if "DISCONTINUED" in SERIES[sid].title else sid)
        for seg in meta.get("history_segments") or []:
            if str(seg.get("source", "")).startswith("FRED"):
                fred.append(f"{sid} {seg['from']} to {seg['to']}")
    parts = []
    if bls:
        parts.append("U.S. Bureau of Labor Statistics, Public Data API (" + ", ".join(bls) + ")")
    if bea:
        parts.append("U.S. Bureau of Economic Analysis, NIPA ("
                     + "; ".join(f"Table {t} {', '.join(lines)}" for t, lines in bea.items()) + ")")
    if fred:
        parts.append("static FRED history (Federal Reserve Bank of St. Louis): " + ", ".join(fred))
    text = "Revised values: " + "; ".join(parts) if parts else "Revised values: none stored"
    if vintages:
        text += ". As-known values: ALFRED real-time vintages (Federal Reserve Bank of St. Louis), from the FRED API"
    if bls_note:
        text += ". " + bls_note.rstrip(".")
    return text
