"""Lab 2, milestone L2-5: macro panels for the UK, Germany, France, Italy, Japan and the euro area, revised and
as-known, from the OECD (Source: OECD).

As-known: dataflow OECD.SDD.STES,DSD_STES_REVISIONS@DF_STES_REVISIONS ("Short-term economic statistics revisions"),
one monthly EDITION (YYYYMM) per vintage from 1999. An edition is treated as known from the first day of the month
after its label (decision 2, 20 Nov 2026): no look-ahead. Revised: dataflow OECD.SDD.STES,DSD_KEI@DF_KEI (published
growth rates); euro-area unemployment, which KEI lacks, uses the latest OECD edition, labelled so.

The API refuses lastNObservations (HTTP 413), so editions are fetched in blocks of 60 with a start period 13 months
(4 quarters for GDP) before the block, one request at a time, at least 75 seconds apart and at most 50 in any rolling
hour (decision 44: the OECD states "a limit of 60 data downloads per hour"), stopping on the first refusal (HTTP 429, a
challenge page or any other error) with no backoff and no retry (decision 40).

    python -m macrolab.cli fetch-intl-macro [--country uk|de|fr|it|jp|ea] [--from-dir <folder>]

Reuse (decision 3): "Source: OECD". The live terms page answered HTTP 403 to our client; an archived copy of
oecd.org/termsandconditions (2023-10-08, quoted by a third-party reference page) reads: "You can extract from,
download, copy, adapt, print, distribute, share and embed Data for any purpose, even for commercial use. You must give
appropriate credit to the OECD".
"""

from __future__ import annotations

import csv
import io
import json
import re
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pandas as pd

from . import net
from .curves import CurveError, USER_AGENT
from .macro_us import conservative_period
from .series import DATA_DIR, utc_now_iso

MACRO_ROOT = DATA_DIR / "macro"
API = "https://sdmx.oecd.org/public/rest"
REV_FLOW = "OECD.SDD.STES,DSD_STES_REVISIONS@DF_STES_REVISIONS,"
KEI_FLOW = "OECD.SDD.STES,DSD_KEI@DF_KEI,"
CSV_ACCEPT = "application/vnd.sdmx.data+csv; charset=utf-8"
XML_ACCEPT = "application/vnd.sdmx.structure+xml;version=2.1"
CREDIT = "Source: OECD"
TERMS_NOTE = ("Reuse condition quoted from an archived copy of oecd.org/termsandconditions (2023-10-08), cited by a "
              "third-party reference page; the live page answered HTTP 403 to our client.")
BLOCK = 60
PAUSE_SECONDS = 75.0             # at least 75 seconds between requests (decision 44; was 10 s, decision 40)
HOURLY_CAP = 50                  # at most 50 requests in any rolling 60 minutes (decision 44)
BACKOFF_SECONDS: tuple[float, ...] = ()   # stop on the first refusal: no backoff loop (decision 40)
EMPTY_BODY = b"NoRecordsFound"            # SDMX empty result on HTTP 404: an empty block, not a refusal (decision 42)
STALE_MONTHS, STALE_QUARTERS = 6, 2       # stale when the lag is at least this (decision 43; replaces 42(3))

COUNTRIES = {"uk": ("United Kingdom", ["GBR"]), "de": ("Germany", ["DEU"]), "fr": ("France", ["FRA"]),
             "it": ("Italy", ["ITA"]), "jp": ("Japan", ["JPN"]),
             "ea": ("Euro area", ["EA11", "EA18", "EA19", "EA20"])}
KEI_AREA = {"uk": "GBR", "de": "DEU", "fr": "FRA", "it": "ITA", "jp": "JPN", "ea": "EA20"}


@dataclass(frozen=True)
class Indicator:
    key: str
    name: str
    freq: str          # M or Q
    rev_key: str       # FREQ.MEASURE.UNIT.ACTIVITY (after REF_AREA)
    kei_key: str       # FREQ.MEASURE.UNIT.ACTIVITY.ADJUSTMENT.TRANSFORMATION (after REF_AREA); "" = none
    lead: int          # periods before a block's first edition to request (history needed within an edition)
    definition: str


INDICATORS = [
    Indicator("cpi", "CPI", "M", "M.CP.IX._Z", "M.CP.GR.._Z.GY", 13,
              "Consumer prices: year-on-year % computed from the index within one OECD edition (as-known); revised "
              "= KEI published year-on-year growth."),
    Indicator("gdp", "Real GDP growth", "Q", "Q.B1GQ_Q.XDC._T", "Q.B1GQ_Q.GR..Y.G1", 4,
              "Real GDP: quarter-on-quarter growth at a seasonally adjusted annual rate ((x_t/x_t-1)^4 - 1) and the "
              "plain quarter-on-quarter rate, computed within one OECD edition; revised = KEI published q/q growth "
              "(annualised the same way)."),
    Indicator("unemployment", "Unemployment rate", "M", "M.UNEMP.PT_LF._T", "M.UNEMP.PT_LF..Y._Z", 1,
              "Unemployment rate, % of the labour force (level); revised = KEI (seasonally adjusted), euro area: the "
              "latest OECD edition, labelled."),
]
BY_KEY = {i.key: i for i in INDICATORS}
UK_UNEMP_FOOTNOTE = "UK unemployment is a three-month average published with a longer lag."


# ---------------------------------------------------------------------------
# Spaced requests: one at a time, at least 10 seconds apart, stop on the first refusal (decision 40)
# ---------------------------------------------------------------------------

def http_get(url: str, accept: str) -> tuple[int, bytes]:
    with tempfile.TemporaryDirectory(prefix="macrolab_oecd_") as tmp:
        dest = Path(tmp) / "out"
        r = net.run_curl(["-4", "-sS", "-L", "--max-time", "300", "-A", USER_AGENT, "-H",
                            f"Accept: {accept}", "-o", str(dest), "-w", "%{http_code}", url],
                           capture_output=True, text=True)
        code = int(r.stdout.strip() or 0)
        return code, dest.read_bytes() if dest.exists() else b""


class Requester:
    """One request at a time, at least `pause` (75) seconds apart and at most `hourly_cap` (50) in any rolling 60
    minutes: the 51st request within an hour is refused before it is sent (CurveError), never queued (decision 44).
    The first refusal (HTTP 429, a challenge page or
    any other non-200 answer) raises CurveError at once: no backoff, no retry (decision 40). The `backoff` argument
    stays empty by default and exists only for tests.

    Decision 42(1): a 404 whose body is exactly `NoRecordsFound` (whitespace stripped) is the SDMX empty result, not a
    refusal: it returns None, is logged as "empty" and adds nothing to `bytes`. A 404 with any other body still raises.
    Log entries are (url, HTTP code, note) with note "ok", "empty" or "error"."""

    def __init__(self, get: Callable[[str, str], tuple[int, bytes]] = http_get,
                 sleep: Callable[[float], None] = time.sleep, pause: float = PAUSE_SECONDS,
                 backoff: tuple[float, ...] = BACKOFF_SECONDS, hourly_cap: int = HOURLY_CAP,
                 clock: Callable[[], float] = time.monotonic):
        self.get, self.sleep, self.pause, self.backoff = get, sleep, pause, backoff
        self.hourly_cap, self.clock = hourly_cap, clock
        self.sent: list[float] = []      # clock times of requests sent (for the rolling-hour cap)
        self.count = 0
        self.bytes = 0
        self.log: list[tuple[str, int, str]] = []

    def __call__(self, url: str, accept: str = CSV_ACCEPT) -> bytes | None:
        for attempt in range(len(self.backoff) + 1):
            if self.count:
                self.sleep(self.pause)
            now = self.clock()
            self.sent = [t for t in self.sent if now - t < 3600.0]
            if len(self.sent) >= self.hourly_cap:
                raise CurveError(f"OECD hourly cap reached: {len(self.sent)} requests in the last 60 minutes "
                                 f"(limit {self.hourly_cap}, decision 44); {url} was not sent")
            self.sent.append(now)
            code, body = self.get(url, accept)
            self.count += 1
            if code == 404 and body.strip() == EMPTY_BODY:
                self.log.append((url, code, "empty"))
                return None
            self.log.append((url, code, "ok" if code == 200 else "error"))
            if code == 429 and attempt < len(self.backoff):
                self.sleep(self.backoff[attempt])
                continue
            if code != 200:
                raise CurveError(f"OECD answered HTTP {code} for {url}: {body[:120]!r}")
            self.bytes += len(body)
            return body
        raise CurveError(f"OECD kept answering HTTP 429 for {url}")


# ---------------------------------------------------------------------------
# Parsers
# ---------------------------------------------------------------------------

def parse_editions(text: str) -> list[str]:
    """EDITION values from an availableconstraint (structure XML) response."""
    m = re.search(r'<common:KeyValue id="EDITION">(.*?)</common:KeyValue>', text, re.S)
    return sorted(re.findall(r"<common:Value>([^<]+)", m.group(1))) if m else []


def parse_sdmx_csv(text: str) -> pd.DataFrame:
    """SDMX-CSV rows: keep the dimension columns, TIME_PERIOD and OBS_VALUE (numeric)."""
    df = pd.read_csv(io.StringIO(text.lstrip("﻿")), dtype=str, keep_default_na=False)
    if "TIME_PERIOD" not in df or "OBS_VALUE" not in df:
        raise CurveError(f"unexpected OECD CSV columns {list(df.columns)[:12]}")
    df = df[df["OBS_VALUE"] != ""].copy()
    df["OBS_VALUE"] = df["OBS_VALUE"].astype(float)
    return df


def period_ts(p: str) -> pd.Timestamp:
    """'2026-10' -> 2026-10-01; '2026-Q3' -> 2026-07-01."""
    if "-Q" in p:
        y, q = p.split("-Q")
        return pd.Timestamp(int(y), 3 * int(q) - 2, 1)
    return pd.Timestamp(p + "-01") if len(p) == 7 else pd.Timestamp(p)


def edition_ts(e: str) -> pd.Timestamp:
    return pd.Timestamp(int(e[:4]), int(e[4:6]), 1)


def known_from(e: str) -> pd.Timestamp:
    """An edition YYYYMM is known from the first day of the following month (no look-ahead)."""
    return edition_ts(e) + pd.offsets.MonthBegin(1)


# ---------------------------------------------------------------------------
# Fetch and store
# ---------------------------------------------------------------------------

def _dir(country: str, base: Path = MACRO_ROOT) -> Path:
    return Path(base) / country


def fetch_country(country: str, req: Requester, base: Path = MACRO_ROOT) -> list[Path]:
    name, areas = COUNTRIES[country]
    out = []
    d = _dir(country, base)
    d.mkdir(parents=True, exist_ok=True)
    for ind in INDICATORS:
        rows = []
        info = {}
        by_area: dict[str, list[str]] = {}
        for area in areas:                     # every availability query first, then the overlap check (42(6))
            avail = req(f"{API}/availableconstraint/{REV_FLOW}/{area}.{ind.rev_key}.", XML_ACCEPT)
            eds = parse_editions(avail.decode("utf-8")) if avail is not None else []
            if eds:
                by_area[area] = eds
        overlap = edition_overlap(by_area)
        if overlap:
            raise CurveError(f"{country} {ind.key}: editions listed under more than one area, nothing downloaded for "
                             f"this indicator: {overlap}")
        for area, eds in by_area.items():
            info[area] = {"first_edition": eds[0], "last_edition": eds[-1], "editions": len(eds), "empty_blocks": []}
            for i in range(0, len(eds), BLOCK):
                block = eds[i:i + BLOCK]
                first = edition_ts(block[0])
                if ind.freq == "M":
                    start = (first - pd.DateOffset(months=ind.lead)).strftime("%Y-%m")
                else:
                    start = (first - pd.DateOffset(months=3 * ind.lead)).to_period("Q").strftime("%Y-Q%q")
                url = f"{API}/data/{REV_FLOW}/{area}.{ind.rev_key}.{'+'.join(block)}?startPeriod={start}"
                body = req(url)
                if body is None:                # empty block (42(1)): recorded, counts as complete (42(2))
                    info[area]["empty_blocks"].append(f"{block[0]}-{block[-1]} (startPeriod {start})")
                    continue
                df = parse_sdmx_csv(body.decode("utf-8"))
                for r in df.itertuples(index=False):
                    rows.append((area, getattr(r, "EDITION"), getattr(r, "TIME_PERIOD"), getattr(r, "OBS_VALUE"),
                                 getattr(r, "BASE_PER", "")))
        out.append(_write_editions(country, ind, rows, info, base, "download"))
    return out


def edition_overlap(by_area: dict[str, list[str]]) -> dict[str, list[str]]:
    """Editions listed under more than one area: {edition: [areas]} (empty when the areas' editions are disjoint)."""
    seen: dict[str, list[str]] = {}
    for area, eds in by_area.items():
        for e in eds:
            seen.setdefault(e, []).append(area)
    return {e: a for e, a in sorted(seen.items()) if len(a) > 1}


def _write_editions(country: str, ind: Indicator, rows: list, info: dict, base: Path, fetched_from: str) -> Path:
    ed = pd.DataFrame(rows, columns=["area", "edition", "period", "value", "base_per"]).drop_duplicates()
    n_areas = ed.groupby("edition")["area"].nunique()
    if (n_areas > 1).any():                 # guard 42(6): one area per edition, or nothing is written
        bad = n_areas[n_areas > 1].index.tolist()
        raise CurveError(f"{country} {ind.key}: editions with more than one area, nothing written: {bad[:5]}")
    d = _dir(country, base)
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{ind.key}_editions.csv"
    ed.sort_values(["edition", "period"]).to_csv(path, index=False, float_format="%.10g", lineterminator="\n")
    meta = {"country": country, "name": COUNTRIES[country][0], "indicator": ind.key, "credit": CREDIT,
            "terms_note": TERMS_NOTE, "dataflow": REV_FLOW.rstrip(","), "key": f"<AREA>.{ind.rev_key}.<EDITION>",
            "areas": info, "adjustment_as_seen": "not stated: the revisions flow has no adjustment dimension or attribute",
            "known_from_rule": "an edition YYYYMM is known from the first day of the following month",
            "rows": int(len(ed)), "retrieved_utc": utc_now_iso(), "fetched_from": fetched_from}
    (d / f"{ind.key}_editions.meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return path


def fetch_kei(req: Requester, base: Path = MACRO_ROOT) -> list[Path]:
    out = []
    for ind in INDICATORS:
        areas = [a for c, a in KEI_AREA.items() if not (ind.key == "unemployment" and c == "ea")]
        url = f"{API}/data/{KEI_FLOW}/{'+'.join(areas)}.{ind.kei_key}"
        body = req(url)
        if body is None:                        # empty result (42(1)): nothing to store for this indicator
            continue
        df = parse_sdmx_csv(body.decode("utf-8"))
        out += _write_kei(ind, df, base, "download")
    return out


def _write_kei(ind: Indicator, df: pd.DataFrame, base: Path, fetched_from: str) -> list[Path]:
    out = []
    for c, area in KEI_AREA.items():
        sub = df[df["REF_AREA"] == area]
        if sub.empty:
            continue
        d = _dir(c, base)
        d.mkdir(parents=True, exist_ok=True)
        rev = sub[["TIME_PERIOD", "OBS_VALUE"]].rename(columns={"TIME_PERIOD": "period", "OBS_VALUE": "value"})
        rev = rev.drop_duplicates("period").sort_values("period")
        rev.to_csv(d / f"{ind.key}.csv", index=False, float_format="%.10g", lineterminator="\n")
        seen = {col: sorted(sub[col].unique().tolist()) for col in ("UNIT_MEASURE", "ADJUSTMENT", "TRANSFORMATION")
                if col in sub}
        meta = {"country": c, "indicator": ind.key, "credit": CREDIT, "terms_note": TERMS_NOTE,
                "dataflow": KEI_FLOW.rstrip(","), "key": f"{area}.{ind.kei_key}", "as_seen": seen,
                "first_period": rev["period"].iloc[0], "last_period": rev["period"].iloc[-1],
                "retrieved_utc": utc_now_iso(), "fetched_from": fetched_from}
        (d / f"{ind.key}.meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        out.append(d / f"{ind.key}.csv")
    return out


# ---------------------------------------------------------------------------
# --from-dir: OECD Data Explorer exports saved by hand (decision 40)
# ---------------------------------------------------------------------------
#
# Expected files in the folder (SDMX-CSV as exported by the OECD Data Explorer; label columns, if present, are
# ignored):
#   <AREA>_<MEASURE>_revisions.csv   e.g. ITA_CP_revisions.csv, JPN_UNEMP_revisions.csv, EA18_B1GQ_Q_revisions.csv
#       dataflow "Short-term economic statistics revisions" (DSD_STES_REVISIONS@DF_STES_REVISIONS), one area and one
#       measure, all editions wanted.
#   KEI_<MEASURE>.csv                e.g. KEI_CP.csv, KEI_UNEMP.csv, KEI_B1GQ_Q.csv
#       dataflow "Key short-term economic indicators" (DSD_KEI@DF_KEI), any of the six areas.
# Each file's DATAFLOW and dimension codes are checked against the expected dataflow and key; a file that does not
# match is refused (CurveError), never loaded.

REV_COLUMNS = ["DATAFLOW", "REF_AREA", "FREQ", "MEASURE", "UNIT_MEASURE", "ACTIVITY", "EDITION", "TIME_PERIOD",
               "OBS_VALUE"]
KEI_COLUMNS = ["DATAFLOW", "REF_AREA", "FREQ", "MEASURE", "UNIT_MEASURE", "ACTIVITY", "ADJUSTMENT", "TRANSFORMATION",
               "TIME_PERIOD", "OBS_VALUE"]
MEASURE_OF = {"cpi": "CP", "gdp": "B1GQ_Q", "unemployment": "UNEMP"}


def _check(df: pd.DataFrame, name: str, columns: list[str], flow: str, expect: dict[str, str]) -> None:
    missing = [c for c in columns if c not in df.columns]
    if missing:
        raise CurveError(f"{name}: missing columns {missing}; is this an OECD SDMX-CSV export?")
    flows = set(df["DATAFLOW"].str.split("(").str[0])
    if flows != {flow}:
        raise CurveError(f"{name}: dataflow {sorted(flows)} is not {flow}")
    for col, want in expect.items():
        if not want:
            continue
        got = set(df[col].astype(str))
        if got != {want}:
            raise CurveError(f"{name}: {col} is {sorted(got)[:5]}, expected {want}")


def read_revisions_file(path: Path, area: str, ind: Indicator) -> pd.DataFrame:
    df = parse_sdmx_csv(Path(path).read_text(encoding="utf-8-sig"))
    freq, measure, unit, activity = ind.rev_key.split(".")
    _check(df, Path(path).name, REV_COLUMNS, "OECD.SDD.STES:DSD_STES_REVISIONS@DF_STES_REVISIONS",
           {"REF_AREA": area, "FREQ": freq, "MEASURE": measure, "UNIT_MEASURE": unit, "ACTIVITY": activity})
    return df


def read_kei_file(path: Path, ind: Indicator) -> pd.DataFrame:
    df = parse_sdmx_csv(Path(path).read_text(encoding="utf-8-sig"))
    freq, measure, unit, activity, adj, trans = ind.kei_key.split(".")
    _check(df, Path(path).name, KEI_COLUMNS, "OECD.SDD.STES:DSD_KEI@DF_KEI",
           {"FREQ": freq, "MEASURE": measure, "UNIT_MEASURE": unit, "ACTIVITY": activity, "ADJUSTMENT": adj,
            "TRANSFORMATION": trans})
    for col in ("ACTIVITY", "ADJUSTMENT", "TRANSFORMATION"):
        if df.groupby("REF_AREA")[col].nunique().max() > 1:
            raise CurveError(f"{Path(path).name}: several {col} values for one area; export one series per area")
    return df


def load_from_dir(folder: Path, base: Path = MACRO_ROOT) -> list[Path]:
    """Load every expected file present in `folder`; refuse any that does not match its dataflow and key."""
    folder = Path(folder)
    if not folder.is_dir():
        raise CurveError(f"--from-dir {folder} is not a folder")
    out = []
    for ind in INDICATORS:
        kei = folder / f"KEI_{MEASURE_OF[ind.key]}.csv"
        if kei.exists():
            out += _write_kei(ind, read_kei_file(kei, ind), base, net.LOCAL_FILES)
    for country, (_, areas) in COUNTRIES.items():
        for ind in INDICATORS:
            rows, info = [], {}
            for area in areas:
                f = folder / f"{area}_{MEASURE_OF[ind.key]}_revisions.csv"
                if not f.exists():
                    continue
                df = read_revisions_file(f, area, ind)
                eds = sorted(df["EDITION"].unique())
                info[area] = {"first_edition": eds[0], "last_edition": eds[-1], "editions": len(eds)}
                for r in df.itertuples(index=False):
                    rows.append((area, getattr(r, "EDITION"), getattr(r, "TIME_PERIOD"), getattr(r, "OBS_VALUE"),
                                 getattr(r, "BASE_PER", "")))
            if rows:
                out.append(_write_editions(country, ind, rows, info, base, net.LOCAL_FILES))
    return out


# ---------------------------------------------------------------------------
# Load and compute
# ---------------------------------------------------------------------------

def load_editions(country: str, ind: str, base: Path = MACRO_ROOT) -> pd.DataFrame | None:
    p = _dir(country, base) / f"{ind}_editions.csv"
    if not p.exists():
        return None
    return pd.read_csv(p, dtype={"area": str, "edition": str, "period": str, "base_per": str}, keep_default_na=False)


def load_revised(country: str, ind: str, base: Path = MACRO_ROOT) -> pd.Series | None:
    p = _dir(country, base) / f"{ind}.csv"
    if not p.exists():
        return None
    df = pd.read_csv(p, dtype={"period": str})
    s = pd.Series(df["value"].to_numpy(dtype=float), index=[period_ts(x) for x in df["period"]])
    return s.sort_index()


def edition_on(eds: pd.DataFrame, day) -> str | None:
    """The latest edition known on `day` (known from the first day of the month after its label)."""
    day = pd.Timestamp(day)
    known = [e for e in sorted(eds["edition"].unique()) if known_from(e) <= day]
    return known[-1] if known else None


def edition_series(eds: pd.DataFrame, edition: str) -> pd.Series:
    sub = eds[eds["edition"] == edition]
    s = pd.Series(sub["value"].to_numpy(dtype=float), index=[period_ts(p) for p in sub["period"]])
    return s.groupby(level=0).last().sort_index()


def yoy(levels: pd.Series, freq: str) -> pd.Series:
    lag = pd.DateOffset(months=12)
    prev = pd.Series(levels.to_numpy(), index=levels.index + lag)
    return (levels / prev.reindex(levels.index) - 1) * 100


def qoq(levels: pd.Series) -> tuple[pd.Series, pd.Series]:
    prev = pd.Series(levels.to_numpy(), index=levels.index + pd.DateOffset(months=3))
    ratio = levels / prev.reindex(levels.index)
    return (ratio - 1) * 100, (ratio ** 4 - 1) * 100


def _label(ts: pd.Timestamp, freq: str) -> str:
    return ts.strftime("%Y-%m") if freq == "M" else f"{ts.year}-Q{(ts.month - 1) // 3 + 1}"


def lag_months(period: str, expected: str, freq: str) -> int:
    """Months from a reference period ("YYYY-MM" or "YYYY-Qn") to the expected one (quarters count 3 months)."""
    if freq == "Q":
        a, b = pd.Period(period.replace("-Q", "Q"), "Q"), pd.Period(expected.replace("-Q", "Q"), "Q")
        return 3 * (b - a).n
    return (pd.Period(expected, "M") - pd.Period(period, "M")).n


def stale_check(period: str | None, day, freq: str) -> dict[str, Any]:
    """Decision 43, the one staleness rule: a value is stale when its reference period is 6 months or more (2 quarters
    or more) behind the expected period for the date (`macro_us.conservative_period`). Used by every panel and, from
    decision 89(2), by the CPI overlay lines."""
    from .macro_us import conservative_period
    expected = _label(conservative_period(day, freq), freq)
    if not period:
        return {"stale": False, "expected": expected, "lag_months": None}
    lag = lag_months(period, expected, freq)
    return {"stale": lag >= STALE_MONTHS, "expected": expected, "lag_months": lag}


def mark_stale(rows: list[dict[str, Any]], day) -> list[dict[str, Any]]:
    """Decision 94(5): decision 43's rule on every row, for the Macro comparison ("stale: <side> <period>"): whether the
    as-known value (or the stale as-known value a row moved away from, decision 57(1)) and the revised value shown are
    6 months or more behind the expected period."""
    for r in rows:
        freq = "Q" if r.get("frequency") == "quarterly" else "M"
        a = r.get("as_known") or r.get("stale_as_known") or {}
        ak = stale_check(a.get("reference_period"), day, freq)
        rv = stale_check(r.get("reference_period"), day, freq)
        r["stale"] = {"as_known": bool(a) and (ak["stale"] or bool(a.get("stale")) or bool(r.get("stale_as_known"))),
                      "as_known_period": a.get("reference_period"), "revised": rv["stale"],
                      "revised_period": r.get("reference_period"), "expected": rv["expected"]}
    return rows


INFLATION_KEYS = ("cpi", "core_cpi", "services_cpi", "pce", "core_pce")
HARMONISED_COUNTRIES = ("uk", "ea", "de", "fr", "it")     # Eurostat HICP; the ONS CPI follows the HICP methodology


def measure_family_of(country: str, value: dict[str, Any] | None) -> str:
    """Decision 95(2): `harmonised`, `national` or `unknown` for one inflation value, from its source's metadata.
    - US and Japan: national CPIs (BLS, BEA; the OECD's Japanese CPI);
    - UK: harmonised (the ONS CPI, or the OECD edition of the UK CPI before the first stored ONS release);
    - euro area, DE, FR, IT: a value whose measure names HICP (Eurostat; the euro-area OECD series, decision 58(1)) is
      harmonised, one named "national CPI" (the OECD's DE/FR/IT CPI, decision 58(1)) is national, a Eurostat value is
      harmonised; anything else is unknown."""
    if country in ("us", "jp"):
        return "national"
    if country == "uk":
        return "harmonised"
    value = value or {}
    m = str(value.get("measure") or "")
    if "HICP" in m:
        return "harmonised"
    if "national CPI" in m:
        return "national"
    if value.get("source") == "Eurostat" or value.get("dataset", "").startswith("prc_hicp"):
        return "harmonised"
    return "unknown"


def mark_measure(country: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Decision 95(2): `measure_family` on every inflation row (the row's revised series) and on its as-known value."""
    for r in rows:
        if r.get("key") not in INFLATION_KEYS:
            continue
        r["measure_family"] = "national" if country in ("us", "jp") else "harmonised"
        for k in ("as_known", "stale_as_known"):
            if r.get(k):
                r[k]["measure_family"] = measure_family_of(country, r[k])
    return rows


def mark_cpi_overlay(rows: list[dict[str, Any]], day, freq: str = "M") -> list[dict[str, Any]]:
    """Decision 89(2): for the CPI row, whether the as-known and the revised value would be a stale overlay line.
    Decision 94(5): also marks every row's staleness (mark_stale) for the Macro comparison."""
    mark_stale(rows, day)
    for r in rows:
        if r.get("key") != "cpi":
            continue
        a = r.get("as_known") or {}
        ak = stale_check(a.get("reference_period"), day, freq)
        rv = stale_check(r.get("reference_period"), day, freq)
        r["overlay_stale"] = {"as_known": bool(a) and (ak["stale"] or bool(a.get("stale"))),
                              "as_known_period": a.get("reference_period"),
                              "revised": rv["stale"], "revised_period": r.get("reference_period"),
                              "expected": rv["expected"], "rule": "decision 43: 6 months or more behind the expected period"}
    return rows


def _f(x) -> float | None:
    return None if x is None or not np.isfinite(x) else float(x)


def indicator_on(country: str, ind: Indicator, day, base: Path = MACRO_ROOT) -> dict[str, Any]:
    day = pd.Timestamp(day)
    eds = load_editions(country, ind.key, base)
    out: dict[str, Any] = {"key": ind.key, "name": ind.name, "definition": ind.definition,
                           "frequency": "monthly" if ind.freq == "M" else "quarterly",
                           "unit": "%" if ind.key != "unemployment" else "% (level)", "credit": CREDIT}
    as_known, period, status = None, None, None
    if eds is None or eds.empty:
        status = "revised only: editions not downloaded"
    else:
        e = edition_on(eds, day)
        if e is None:
            status = "revised only: no OECD edition covers this date"
        else:
            area = eds.loc[eds["edition"] == e, "area"].iloc[0]
            lv = edition_series(eds, e)
            if ind.key == "cpi":
                t = yoy(lv, "M").dropna()
                extra = {}
            elif ind.key == "gdp":
                plain, saar = qoq(lv)
                t = saar.dropna()
                extra = {"plain": plain}
            else:
                t = lv.dropna()
                extra = {}
            if t.empty:
                status = "revised only: the edition holds too little history"
            else:
                period = t.index[-1]
                as_known = {"value": float(t.iloc[-1]), "reference_period": _label(period, ind.freq),
                            "edition": e, "edition_label": edition_ts(e).strftime("%b %Y"),
                            "known_from": known_from(e).strftime("%Y-%m-%d"), "area": area}
                if "plain" in extra:
                    as_known["plain_qoq"] = _f(extra["plain"].get(period, np.nan))
    expected = conservative_period(day, ind.freq)
    if as_known:                                       # staleness (decision 43)
        if stale_check(_label(period, ind.freq), day, ind.freq)["stale"]:
            as_known["stale"] = True
            as_known["stale_note"] = f"stale: latest OECD period {_label(period, ind.freq)}"
    if period is None:
        period = expected
    rev = load_revised(country, ind.key, base)
    revised: dict[str, Any] = {"value": None, "source": "KEI", "area": KEI_AREA[country]}
    if rev is None and not (ind.key == "unemployment" and country == "ea"):
        revised["status"] = "awaiting revised data"
    if ind.key == "unemployment" and country == "ea":
        revised["source"] = "latest OECD edition"
        if eds is None or eds.empty:
            revised["status"] = "awaiting editions"    # decision 41c
            revised["area"] = None
        else:
            latest = sorted(eds["edition"].unique())[-1]
            revised["area"] = eds.loc[eds["edition"] == latest, "area"].iloc[0]
            last = edition_series(eds, latest)
            revised["value"] = _f(last.get(period, np.nan))
    elif rev is not None:
        v = rev.get(period, np.nan)
        if ind.key == "gdp":
            revised["plain_qoq"] = _f(v)
            v = ((1 + v / 100) ** 4 - 1) * 100 if np.isfinite(v) else np.nan
        revised["value"] = _f(v)
        known = rev.dropna()
        if revised["value"] is None and not known.empty and known.index[-1] < period:
            revised["status"] = f"KEI ends {_label(known.index[-1], ind.freq)}"   # decision 42(3)
    revision, note = None, None
    if as_known and revised["value"] is not None:
        if as_known["area"] != revised["area"]:            # decision 42(5)
            note = f"different aggregates ({as_known['area']} vs {revised['area']}); revision not computed"
        else:
            revision = revised["value"] - as_known["value"]
    out.update({"reference_period": _label(period, ind.freq), "as_known": as_known,
                "status": status or "as-known", "revised": revised, "revision_pp": revision})
    if note:
        out["revision_note"] = note
    if not as_known:
        out["reference_rule"] = ("revised only; reference period chosen by a fixed conservative publication lag "
                                 "(monthly: two months back; quarterly: the quarter ending at least two full months back)")
    if ind.key == "unemployment" and country == "uk":
        out["footnote"] = UK_UNEMP_FOOTNOTE
    if ind.key != "unemployment":
        out["rounding_note"] = ("as-known rates are computed from levels, revised rates are published growth rates; "
                                "small rounding differences are expected")
    return out


def move_if_stale(out: dict[str, Any], expected: str, revised_at: Callable[[str], dict | None]) -> dict[str, Any]:
    """Decision 57(1), shared by every international panel: when the as-known value is stale (decision 43) and the
    revised source has a value for the expected period, the row moves to the expected period: the revised value is
    shown for it, the as-known cell reads "<source> as-known stale at <period>: <value>", and no revision is computed.
    Otherwise the row is returned unchanged. `revised_at(label)` gives the revised fields for a period, or None."""
    a = out.get("as_known")
    if not (a and a.get("stale")) or out.get("reference_period") == expected:
        return out
    rv = revised_at(expected)
    if not rv or rv.get("value") is None:
        return out
    src = a.get("source", "OECD")
    out["stale_as_known"] = a
    out["as_known"] = None
    out["status"] = f"{src} as-known stale at {a['reference_period']}: {a['value']:.2f}"
    out["reference_period"] = expected
    out["revised"] = {**{k: v for k, v in out["revised"].items() if k != "status"}, **rv}
    out["revision_pp"] = None
    out["revision_note"] = "as-known value stale; revision not computed"
    out.pop("reference_rule", None)
    return out


def kei_at(country: str, ind: Indicator, base: Path = MACRO_ROOT) -> Callable[[str], dict | None]:
    rev = load_revised(country, ind.key, base)

    def at(label: str) -> dict | None:
        if rev is None:
            return None
        v = rev.get(period_ts(label), np.nan)
        if not np.isfinite(v):
            return None
        if ind.key == "gdp":
            return {"value": ((1 + v / 100) ** 4 - 1) * 100, "plain_qoq": float(v)}
        return {"value": float(v)}
    return at


def panel(country: str, day, base: Path = MACRO_ROOT) -> list[dict[str, Any]]:
    if country not in COUNTRIES:
        raise CurveError(f"unknown country {country!r}")
    out = []
    for ind in INDICATORS:
        r = indicator_on(country, ind, day, base)
        expected = _label(conservative_period(pd.Timestamp(day), ind.freq), ind.freq)
        if not (ind.key == "unemployment" and country == "ea"):       # euro-area unemployment has no KEI series
            r = move_if_stale(r, expected, kei_at(country, ind, base))
        out.append(r)
    return out
