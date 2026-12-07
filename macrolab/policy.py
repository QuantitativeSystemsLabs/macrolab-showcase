"""Lab 2, milestone L2-3: central-bank policy rates (Federal Reserve, Bank of England, ECB, Bank of Japan).

Each bank is stored as data/policy/<bank>.csv (daily rows, or change dates where that is what the source publishes),
data/policy/<bank>_monthly.csv (monthly averages computed here) and <bank>.meta.json (sources, units, conventions).

    python -m macrolab.cli fetch-policy [--bank fed|boe|ecb|boj] [--from-dir <folder>]

Monthly average: for a series published every day (FRED's daily series, Bank Rate, the BoJ call rate) the mean of
the values published in that month; for a series published as change dates (ECB key rates, the BoJ basic rate) the
mean over the month's calendar days of the rate in force. The current month is flagged partial.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .curves import CurveError, USER_AGENT, download  # same honest client (curl.exe -4, --fail)
from . import net
from .series import DATA_DIR, utc_now_iso

POLICY_DIR = DATA_DIR / "policy"

FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}"
BOE_URL = ("https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp?csv.x=yes&Datefrom=01/Jan/1975"
           "&Dateto=now&SeriesCodes=IUDBEDR&CSVF=TN&UsingCodes=Y&VPD=Y&VFD=N")
ECB_URL = "https://data-api.ecb.europa.eu/service/data/FM/B.U2.EUR.4F.KR.{key}.LEV?format=csvdata&detail=dataonly"
BOJ_DISCOUNT_URL = "https://www.boj.or.jp/en/statistics/boj/other/discount/{name}.csv"
BOJ_API_URL = "https://www.stat-search.boj.or.jp/api/v1/getDataCode?format=csv&lang=en&db=FM01&code=STRDCLUCON"
BOJ_DISCOUNT_FILES = ["cdab0040", "cdab0050", "cdab0100", "cdab0101"]


@dataclass(frozen=True)
class Bank:
    code: str
    name: str
    countries: tuple[str, ...]
    main: str                       # the column shown as "the" policy rate
    columns: dict[str, str]         # column -> label
    change_dated: tuple[str, ...] = ()   # columns published as change dates (step), not daily
    source: str = ""
    notes: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


BANKS: dict[str, Bank] = {b.code: b for b in [
    Bank("fed", "Federal Reserve", ("us",), "target_upper",
         {"target_lower": "Fed funds target range, lower limit", "target_upper": "Fed funds target range, upper limit",
          "target": "Fed funds target rate (single target, to 15 Dec 2008)", "effective": "Effective federal funds rate"},
         source="Board of Governors of the Federal Reserve System, via FRED: DFEDTARL, DFEDTARU (daily from "
                "2008-12-16), DFEDTAR (daily 1982-09-27 to 2008-12-15, discontinued), DFF (effective rate, daily); "
                "FEDFUNDS (monthly averages of daily figures, published) kept for a cross-check",
         notes="FRED: 'The data updated each day is the data effective as of that day.' DFEDTAR before 1994 comes "
               "from Thornton (2005), as FRED's notes state."),
    Bank("boe", "Bank of England", ("uk",), "bank_rate", {"bank_rate": "Official Bank Rate"},
         source="Bank of England Database, series IUDBEDR, via the database's documented CSV download",
         notes="Business days, as published."),
    Bank("ecb", "European Central Bank", ("de", "fr", "it", "ea"), "deposit_facility",
         {"deposit_facility": "Deposit facility rate", "mro": "Main refinancing operations rate"},
         change_dated=("deposit_facility", "mro"),
         source="ECB Data Portal, FM dataset: FM.B.U2.EUR.4F.KR.DFR.LEV (deposit facility), "
                "FM.B.U2.EUR.4F.KR.MRR_FR.LEV (MRO fixed rate) and FM.B.U2.EUR.4F.KR.MRR_MBR.LEV (MRO minimum bid "
                "rate, variable-rate tenders 2000-06-28 to 2008-10-14); dates of changes, as published",
         notes="Rows are the dates of changes the ECB publishes. MRO combines the fixed rate and, while tenders were "
               "variable-rate (2000-06-28 to 2008-10-14), the minimum bid rate. Euro area from 1999; before 1999 the "
               "national central banks' rates are not loaded (proposal only)."),
    Bank("boj", "Bank of Japan", ("jp",), "call_rate",
         {"call_rate": "Uncollateralized overnight call rate (daily average, a market rate)",
          "basic_rate": "Basic discount rate and basic loan rate (formerly the official discount rate)"},
         change_dated=("basic_rate",),
         source="Bank of Japan: BOJ Time-Series Data Search API, FM01 STRDCLUCON (call rate, daily average, from "
                "1998-01-05); boj.or.jp discount-rate CSVs cdab0040, cdab0050, cdab0100, cdab0101 (effective dates of "
                "changes, from 1955-08-10)",
         notes="Which rate was the Bank of Japan's operating target changed over time; the call rate is a market rate "
               "and is labelled so. The basic rate is taken from the first column of each discount-rate file "
               "(discount rate of commercial bills to 2001; basic discount rate and basic loan rate since 2001-01-04)."),
]}

COUNTRY_BANK = {c: b.code for b in BANKS.values() for c in b.countries}


# ---------------------------------------------------------------------------
# Parsers (pure; tested on checked-in excerpts)
# ---------------------------------------------------------------------------

def parse_fred(text: str, sid: str) -> pd.Series:
    from .fetch_fred import parse_csv
    return parse_csv(text, sid).dropna()


def parse_boe(text: str) -> pd.Series:
    """BoE database CSV (CSVF=TN): 'DATE,IUDBEDR' then rows like '02 Jan 1975,11.5'."""
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    if not rows or [c.strip().upper() for c in rows[0]] != ["DATE", "IUDBEDR"]:
        raise CurveError(f"unexpected Bank of England header {rows[:1]}")
    values = {}
    for r in rows[1:]:
        if len(r) >= 2 and r[1].strip():
            values[dt.datetime.strptime(r[0].strip(), "%d %b %Y").date()] = float(r[1])
    return _series(values)


def parse_ecb_changes(text: str, key: str) -> pd.Series:
    """ECB csvdata (dataonly) for one FM key: TIME_PERIOD, OBS_VALUE rows (dates of changes)."""
    rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))
    values = {}
    for r in rows:
        if r.get("KEY") and not r["KEY"].endswith(f".{key}.LEV"):
            raise CurveError(f"unexpected ECB series {r['KEY']} for {key}")
        if r.get("OBS_VALUE") not in (None, "", "NaN"):
            values[dt.date.fromisoformat(r["TIME_PERIOD"])] = float(r["OBS_VALUE"])
    if not values:
        raise CurveError(f"no values in the ECB file for {key}")
    return _series(values)


DATE_DOTS = re.compile(r"^\d{4}\.\d{2}\.\d{2}$")


def parse_boj_discount(text: str) -> pd.Series:
    """One BoJ discount-rate CSV (Shift-JIS decoded): rows 'YYYY.MM.DD,<rate>,...'; the first column is the
    discount rate of commercial bills (to 2001) or the basic discount rate and basic loan rate (from 2001)."""
    values = {}
    for r in csv.reader(io.StringIO(text)):
        if r and DATE_DOTS.match(r[0].strip()) and len(r) > 1 and r[1].strip():
            values[dt.datetime.strptime(r[0].strip(), "%Y.%m.%d").date()] = float(r[1])
    if not values:
        raise CurveError("no dated rows in the BoJ discount-rate file")
    return _series(values)


def parse_boj_api_csv(text: str, code: str = "STRDCLUCON") -> pd.Series:
    """BoJ API getDataCode CSV (English): header rows, then 'SERIES_CODE,...,SURVEY_DATES,VALUES' and one row per
    date; 'null' (no trading) is dropped."""
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    status = next((r for r in rows if r and r[0] == "STATUS"), None)
    if not status or status[1].strip() != "200":
        raise CurveError(f"BoJ API status {status}")
    hi = next((i for i, r in enumerate(rows) if r and r[0] == "SERIES_CODE"), None)
    if hi is None:
        raise CurveError("no SERIES_CODE header in the BoJ API file")
    head = rows[hi]
    di, vi = head.index("SURVEY_DATES"), head.index("VALUES")
    values = {}
    for r in rows[hi + 1:]:
        if not r or r[0] != code:
            continue
        if r[vi].strip().lower() != "null":
            values[dt.datetime.strptime(r[di], "%Y%m%d").date()] = float(r[vi])
    return _series(values)


def _series(values: dict) -> pd.Series:
    s = pd.Series(values, dtype=float)
    s.index = pd.DatetimeIndex(s.index, name="date")
    return s.sort_index()


# ---------------------------------------------------------------------------
# Derived: steps, monthly averages, rate in force, last change
# ---------------------------------------------------------------------------

def step_daily(changes: pd.Series, end: pd.Timestamp) -> pd.Series:
    """Calendar-daily series holding each value from its date until the next change (inclusive of end)."""
    changes = changes.dropna().sort_index()
    days = pd.date_range(changes.index[0], max(end, changes.index[-1]), freq="D")
    return changes.reindex(days.union(changes.index)).ffill().reindex(days)


def monthly_average(daily: pd.Series) -> pd.Series:
    """Mean of the values in each calendar month, indexed 'YYYY-MM'."""
    s = daily.dropna()
    m = s.groupby(s.index.to_period("M")).mean()
    m.index = m.index.strftime("%Y-%m")
    return m


def in_force(series: pd.Series, day) -> tuple[pd.Timestamp, float] | None:
    """The value on `day`, or on the nearest earlier date with a value (None before the first value)."""
    s = series.dropna()
    s = s[s.index <= pd.Timestamp(day)]
    if s.empty:
        return None
    return s.index[-1], float(s.iloc[-1])


def run_start(series: pd.Series, day) -> pd.Timestamp | None:
    """Decision 88(2): the first date of the run of identical values that contains `day` (nearest on or before): the
    date the rate in force on `day` last changed. Daily and change-dated series alike; None before the first value."""
    s = series.dropna()
    s = s[s.index <= pd.Timestamp(day)]
    if s.empty:
        return None
    other = s[s != s.iloc[-1]]
    return s.index[s.index > other.index[-1]][0] if len(other) else s.index[0]


def _changed_on(*cols: tuple[pd.Series, Any]) -> str | None:
    starts = [run_start(c, d) for c, d in cols]
    return None if any(x is None for x in starts) else max(starts).strftime("%Y-%m-%d")


def last_change(series: pd.Series) -> tuple[pd.Timestamp, float, float | None]:
    """(date the current value took effect, current value, previous value)."""
    s = series.dropna()
    cur = s.iloc[-1]
    diff = s[s != cur]
    if diff.empty:
        return s.index[0], float(cur), None
    prev_date = diff.index[-1]
    after = s[s.index > prev_date]
    return after.index[0], float(cur), float(diff.iloc[-1])


def change_points(series: pd.Series) -> pd.Series:
    """Only the dates on which the value differs from the previous one (the first value included)."""
    s = series.dropna()
    return s[s.ne(s.shift())]


# ---------------------------------------------------------------------------
# Build each bank's frames
# ---------------------------------------------------------------------------

def _get(folder: Path, name: str, url: str, local: bool) -> Path:
    path = folder / name
    if local:
        if not path.exists():
            raise CurveError(f"{path} not found in --from-dir")
        return path
    return download(url, path)


# Source series behind each bank's stored columns (for the incremental update, L2-5b).
SOURCE_SERIES = {
    "fed": ("DFEDTARL", "DFEDTARU", "DFEDTAR", "DFF", "FEDFUNDS"),
    "boe": ("IUDBEDR",),
    "ecb": ("DFR", "MRR_FR", "MRR_MBR"),
    "boj": ("STRDCLUCON", "BASIC"),
}


def download_series(code: str, folder: Path, local: bool, only: tuple[str, ...] | None = None,
                    urls: dict[str, str] | None = None) -> dict[str, pd.Series]:
    """Download (or read) and parse each source series of a bank. `only` limits the series; `urls` overrides the
    download address of a series (the update's shorter windows)."""
    urls = urls or {}
    out: dict[str, pd.Series] = {}
    for sid in only or SOURCE_SERIES[code]:
        if code == "fed":
            url = urls.get(sid, FRED_URL.format(sid=sid))
            out[sid] = parse_fred(_get(folder, f"{sid}.csv", url, local).read_text(encoding="utf-8"), sid)
        elif code == "boe":
            out[sid] = parse_boe(_get(folder, "IUDBEDR.csv", urls.get(sid, BOE_URL), local).read_text(encoding="utf-8-sig"))
        elif code == "ecb":
            url = urls.get(sid, ECB_URL.format(key=sid))
            out[sid] = parse_ecb_changes(_get(folder, f"{sid}.csv", url, local).read_text(encoding="utf-8"), sid)
        elif code == "boj" and sid == "STRDCLUCON":
            out[sid] = parse_boj_api_csv(_get(folder, "STRDCLUCON.csv", urls.get(sid, BOJ_API_URL), local)
                                         .read_text(encoding="utf-8-sig"))
        elif code == "boj" and sid == "BASIC":
            parts = [parse_boj_discount(_get(folder, f"{n}.csv", BOJ_DISCOUNT_URL.format(name=n), local)
                                        .read_bytes().decode("cp932")) for n in BOJ_DISCOUNT_FILES]
            basic = pd.concat(parts).sort_index()
            out[sid] = basic[~basic.index.duplicated(keep="last")]
        else:
            raise CurveError(f"unknown series {sid!r} for {code!r}")
    return out


def stored_series(code: str, rows: pd.DataFrame, monthly: pd.DataFrame) -> dict[str, pd.Series]:
    """The source series as stored (the inverse of `assemble`), for merging new downloads into."""
    def col(c):
        return rows[c].dropna() if c in rows else pd.Series(dtype=float)
    if code == "fed":
        pub = monthly["effective_published"].dropna().copy() if "effective_published" in monthly else pd.Series(dtype=float)
        pub.index = pd.DatetimeIndex(pd.to_datetime([f"{m}-01" for m in pub.index]), name="date")
        return {"DFEDTARL": col("target_lower"), "DFEDTARU": col("target_upper"), "DFEDTAR": col("target"),
                "DFF": col("effective"), "FEDFUNDS": pub}
    if code == "boe":
        return {"IUDBEDR": col("bank_rate")}
    if code == "ecb":
        return {"DFR": col("deposit_facility"), "MRR_FR": col("mro_fixed"), "MRR_MBR": col("mro_min_bid")}
    if code == "boj":
        return {"STRDCLUCON": col("call_rate"), "BASIC": col("basic_rate")}
    raise CurveError(f"unknown bank {code!r}")


def assemble(code: str, s: dict[str, pd.Series], today: dt.date) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Returns (stored rows, monthly averages, meta extras) from the parsed source series."""
    end = pd.Timestamp(today)
    if code == "fed":
        daily = pd.DataFrame({"target_lower": s["DFEDTARL"], "target_upper": s["DFEDTARU"],
                              "target": s["DFEDTAR"], "effective": s["DFF"]})
        monthly = pd.DataFrame({c: monthly_average(daily[c]) for c in daily.columns})
        pub = s["FEDFUNDS"].copy()
        pub.index = pub.index.strftime("%Y-%m")
        monthly["effective_published"] = pub
        both = monthly[["effective", "effective_published"]].dropna()
        complete = both.iloc[:-1] if _partial(daily["effective"]) and len(both) else both
        diff = (complete["effective"] - complete["effective_published"]).abs()
        extra = {"fedfunds_check": {
            "months_compared": int(len(diff)), "max_abs_diff_pct_points": round(float(diff.max()), 6),
            "months_differing_by_more_than_0.005": int((diff > 0.005 + 1e-12).sum()),
            "note": "Monthly mean of DFF computed here against FRED's published FEDFUNDS (averages of daily figures)."}}
        return daily, monthly, extra
    if code == "boe":
        daily = pd.DataFrame({"bank_rate": s["IUDBEDR"]})
        return daily, pd.DataFrame({"bank_rate": monthly_average(s["IUDBEDR"])}), {}
    if code == "ecb":
        dfr, mfr, mbr = s["DFR"], s["MRR_FR"], s["MRR_MBR"]
        mro = _mro(mfr, mbr)
        rows = pd.DataFrame({"deposit_facility": dfr, "mro": mro, "mro_fixed": mfr, "mro_min_bid": mbr})
        monthly = pd.DataFrame({c: monthly_average(step_daily(rows[c].dropna(), end)) for c in ("deposit_facility", "mro")})
        return rows, monthly, {"rows_are": "dates of changes, as published"}
    if code == "boj":
        call, basic = s["STRDCLUCON"], s["BASIC"]
        rows = pd.DataFrame({"call_rate": call, "basic_rate": basic})
        monthly = pd.DataFrame({"call_rate": monthly_average(call),
                                "basic_rate": monthly_average(step_daily(basic, end))})
        return rows, monthly, {"basic_rate_rows_are": "effective dates of changes, as published"}
    raise CurveError(f"unknown bank {code!r}")


def build(code: str, folder: Path, local: bool, today: dt.date) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Returns (stored rows, monthly averages, meta extras)."""
    if code not in SOURCE_SERIES:
        raise CurveError(f"unknown bank {code!r}")
    return assemble(code, download_series(code, folder, local), today)


def _mro(fixed: pd.Series, min_bid: pd.Series) -> pd.Series:
    """MRO rate in force: the fixed rate, except while tenders were variable-rate (minimum bid rate published)."""
    start, stop = min_bid.index[0], pd.Timestamp("2008-10-15")
    out = pd.concat([fixed[fixed.index < start], min_bid[min_bid.index < stop], fixed[fixed.index >= stop]])
    return out[~out.index.duplicated(keep="last")].sort_index()


def _partial(daily: pd.Series) -> bool:
    last = daily.dropna().index[-1]
    return last.month == (last + pd.Timedelta(days=1)).month


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

def paths(code: str, base: Path = POLICY_DIR) -> tuple[Path, Path, Path]:
    base = Path(base)
    return base / f"{code}.csv", base / f"{code}_monthly.csv", base / f"{code}.meta.json"


def frames_bytes(rows: pd.DataFrame, monthly: pd.DataFrame) -> tuple[bytes, bytes]:
    """The exact bytes of <bank>.csv and <bank>_monthly.csv (the same format on every write: byte-stable)."""
    out = rows.copy()
    out.index = out.index.strftime("%Y-%m-%d")
    out.index.name = "date"
    m = monthly.sort_index()
    m.index.name = "month"
    return (out.to_csv(float_format="%.10g", lineterminator="\n").encode("utf-8"),
            m.to_csv(float_format="%.10g", lineterminator="\n").encode("utf-8"))


def meta_fields(code: str, rows: pd.DataFrame, today: dt.date) -> dict:
    """The meta fields computed from the data (everything except retrieval time, origin and the extras)."""
    bank = BANKS[code]
    main = (rows[bank.main].dropna() if bank.main not in bank.change_dated
            else step_daily(rows[bank.main].dropna(), pd.Timestamp(today)))
    return {
        "bank": code, "name": bank.name, "countries": list(bank.countries), "source": bank.source, "notes": bank.notes,
        "columns": bank.columns, "change_dated_columns": list(bank.change_dated), "main": bank.main,
        "units": "percent per annum, as published",
        "monthly_rule": ("mean of the values published in the month" if bank.main not in bank.change_dated else
                         "mean over the month's calendar days of the rate in force"),
        "first_date": {c: rows[c].first_valid_index().strftime("%Y-%m-%d") for c in rows.columns if rows[c].notna().any()},
        "last_date": {c: rows[c].last_valid_index().strftime("%Y-%m-%d") for c in rows.columns if rows[c].notna().any()},
        "last_month_partial": _partial(main),
    }


def fetch(code: str, from_dir: Path | None = None, base: Path = POLICY_DIR, today: dt.date | None = None) -> Path:
    today = today or dt.date.today()
    with tempfile.TemporaryDirectory(prefix="macrolab_policy_") as tmp:
        folder = Path(from_dir) / code if from_dir else Path(tmp)
        rows, monthly, extra = build(code, folder, from_dir is not None, today)
    daily_path, monthly_path, meta_path = paths(code, base)
    daily_path.parent.mkdir(parents=True, exist_ok=True)
    rb, mb = frames_bytes(rows, monthly)
    daily_path.write_bytes(rb)
    monthly_path.write_bytes(mb)
    meta = {**meta_fields(code, rows, today),
            "retrieved_utc": utc_now_iso(), "fetched_from": net.fetched_from_label(from_dir),
            "user_agent": USER_AGENT, **extra}
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return daily_path


def load(code: str, base: Path = POLICY_DIR) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    if code not in BANKS:
        raise CurveError(f"unknown bank {code!r}")
    daily_path, monthly_path, meta_path = paths(code, base)
    if not daily_path.exists():
        raise CurveError(f"no stored policy rates for {code!r}; run fetch-policy")
    rows = pd.read_csv(daily_path, parse_dates=["date"], index_col="date")
    monthly = pd.read_csv(monthly_path, index_col="month", dtype={"month": str})
    return rows, monthly, json.loads(meta_path.read_text(encoding="utf-8"))


def rate_on(code: str, day, rows: pd.DataFrame) -> dict[str, Any] | None:
    """The policy rate in force on `day` (nearest on or before) for the curve-chart overlay, with `changed_on`: the
    date it last changed (decision 88(2); for a range, both bounds unchanged since then)."""
    out = _rate_on(code, day, rows)
    if out is None:
        return None
    day = pd.Timestamp(day)
    if code == "fed":
        if out["kind"] == "range":
            ch = _changed_on((rows["target_lower"], day), (rows["target_upper"], day))
        else:
            col = "target" if out["label"] == "Fed funds target rate" else "effective"
            ch = _changed_on((rows[col], day))
    elif code == "boj" and out["label"].startswith("BoJ target"):
        ch = out["era"]                       # a stated target (boj_eras): the era's start
    elif code == "boj":
        col = "basic_rate" if out["label"].startswith("Official discount") else "call_rate"
        ch = _changed_on((rows[col], day))
    else:
        ch = _changed_on((rows[BANKS[code].main], day))
    return {**out, "changed_on": ch}


def _rate_on(code: str, day, rows: pd.DataFrame) -> dict[str, Any] | None:
    day = pd.Timestamp(day)
    if code == "fed":
        lo, up = in_force(rows["target_lower"], day), in_force(rows["target_upper"], day)
        if lo and up and day >= pd.Timestamp("2008-12-16"):
            return {"kind": "range", "lower": lo[1], "upper": up[1], "as_of": up[0].strftime("%Y-%m-%d"),
                    "label": "Fed funds target range"}
        t = in_force(rows["target"], day)
        if t:
            return {"kind": "single", "value": t[1], "as_of": t[0].strftime("%Y-%m-%d"), "label": "Fed funds target rate"}
        e = in_force(rows["effective"], day)
        return e and {"kind": "single", "value": e[1], "as_of": e[0].strftime("%Y-%m-%d"),
                      "label": "Effective federal funds rate (no target series before 1982-09-27)"}
    if code == "boj":
        from .boj_eras import era_on
        era = era_on(day)
        if era is None:
            return None
        if era.kind == "rate":
            kind = "single" if era.lower == era.upper else "range"
            out = {"kind": kind, "as_of": era.start, "label": f"BoJ target: {era.instrument}", "era": era.start}
            out.update({"value": era.upper} if kind == "single" else {"lower": era.lower, "upper": era.upper})
            return out
        if era.kind == "discount":
            hit = in_force(rows["basic_rate"], day)
            return hit and {"kind": "single", "value": hit[1], "as_of": hit[0].strftime("%Y-%m-%d"),
                            "label": "Official discount rate (operating target not stated on the BoJ pages read)",
                            "era": era.start}
        hit = in_force(rows["call_rate"], day)
        return hit and {"kind": "single", "value": hit[1], "as_of": hit[0].strftime("%Y-%m-%d"),
                        "label": f"Call rate: market rate; the target was {era.instrument}", "era": era.start}
    col = BANKS[code].main
    hit = in_force(rows[col], day)
    if not hit:
        return None
    return {"kind": "single", "value": hit[1], "as_of": hit[0].strftime("%Y-%m-%d"), "label": BANKS[code].columns[col]}
