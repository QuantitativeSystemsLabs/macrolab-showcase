"""Decision 164 (roadmap item 24): the Fama–French factors for the Fund Lab, from Kenneth R. French's Data Library.

Six files (164(A)(1)): the 3-factor files (FF3 and Carhart 4 use their SMB, built from the B/M sort only), the 5-factor
2×3 files (FF5 and FF5 + Mom; their SMB averages three sorts) and the momentum files, monthly and daily. Each is a ZIP
holding one CSV: some text, a header line starting with a comma, then rows dated YYYYMM (monthly) or YYYYMMDD (daily) in
percent; the monthly table is followed by "Annual Factors" and every file ends with a copyright line. Only the monthly
and daily tables are read, never the annual one. −99.99 and −999 mean missing.

The page states no terms: the files stay git-ignored (`data/factors/ff*.csv`), never committed or redistributed (as Lab
1's other downloaded files, decision 143). Each download replaces the whole history: CRSP revises ("Historical returns
can change")."""

from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from . import series as sr

BASE_URL = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"
PAGE_URL = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html"
# stored name -> French's ZIP (read from the library page, 29 Nov 2026)
FILES = {
    "ff3_monthly": "F-F_Research_Data_Factors_CSV.zip",
    "ff3_daily": "F-F_Research_Data_Factors_daily_CSV.zip",
    "ff5_monthly": "F-F_Research_Data_5_Factors_2x3_CSV.zip",
    "ff5_daily": "F-F_Research_Data_5_Factors_2x3_daily_CSV.zip",
    "ffmom_monthly": "F-F_Momentum_Factor_CSV.zip",
    "ffmom_daily": "F-F_Momentum_Factor_daily_CSV.zip",
}
COLUMNS = {"ff3": ["mkt_rf", "smb", "hml", "rf"], "ff5": ["mkt_rf", "smb", "hml", "rmw", "cma", "rf"], "ffmom": ["mom"]}
NAMES = {"mkt-rf": "mkt_rf", "smb": "smb", "hml": "hml", "rmw": "rmw", "cma": "cma", "rf": "rf", "mom": "mom"}
MISSING = (-99.99, -999.0)
META_NAME = "ff.meta.json"
MONTHLY_MKT_GAP_MAX_PP = 0.10    # 164 part 2 (2): monthly Mkt-RF may differ between the files; refused above 0.10 pp
RAW_DIR = sr.RAW_ROOT / "ff_raw"   # the last downloaded ZIPs (per machine), reused on a 304 answer
CREDIT = "Kenneth R. French's Data Library (Fama–French factors; CRSP data)"

US_MARKET_SLUG = "us-market"   # 164: series slugs take hyphens, not underscores
US_MARKET_NAME = "US total market (CRSP, via Fama–French)"
US_MARKET_NOTE = ("CRSP value-weighted US market (NYSE, AMEX, Nasdaq), total return, via Kenneth R. French's Data "
                  "Library; published with a lag; history revised by CRSP.")
US_MARKET_SOURCE = "Kenneth R. French's Data Library: Mkt-RF + RF from the 3-factor files (CRSP)"


class FrenchError(ValueError):
    pass


def url(name: str) -> str:
    return BASE_URL + FILES[name]


def csv_from_zip(data: bytes) -> str:
    """The one CSV inside French's ZIP, as text."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = [n for n in z.namelist() if n.lower().endswith(".csv")]
        if len(names) != 1:
            raise FrenchError(f"expected one CSV in the ZIP, found {names}")
        return z.read(names[0]).decode("latin-1")


_DATE = {"monthly": re.compile(r"^\d{6}$"), "daily": re.compile(r"^\d{8}$")}


def parse(text: str, freq: str) -> pd.DataFrame:
    """The monthly or daily table: the header line is found (the first line starting with a comma, followed by a dated
    row), never a fixed line number; reading stops at the first line that is not a dated row (a blank line, "Annual
    Factors", the copyright footer). Values in percent are divided by 100; −99.99 and −999 become NaN. Columns are
    renamed by their header (`Mom` with or without trailing spaces)."""
    if freq not in _DATE:
        raise FrenchError(f"unknown frequency {freq!r}")
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    pat = _DATE[freq]
    head = None
    for i, ln in enumerate(lines[:-1]):
        if ln.lstrip().startswith(",") and pat.match(lines[i + 1].split(",")[0].strip()):
            head = i
            break
    if head is None:
        raise FrenchError(f"no {freq} table header found")
    cols = []
    for c in lines[head].split(",")[1:]:
        key = c.strip().lower()
        if key not in NAMES:
            raise FrenchError(f"unknown column {c!r}")
        cols.append(NAMES[key])
    dates, rows = [], []
    for ln in lines[head + 1:]:
        cells = [c.strip() for c in ln.split(",")]
        if not pat.match(cells[0]):
            break
        if len(cells) - 1 != len(cols):
            raise FrenchError(f"row {cells[0]} has {len(cells) - 1} values for {len(cols)} columns")
        dates.append(cells[0])
        rows.append([float(c) for c in cells[1:]])
    if not rows:
        raise FrenchError(f"the {freq} table is empty")
    vals = np.array(rows, dtype=float)
    for m in MISSING:
        vals[np.isclose(vals, m)] = np.nan
    if freq == "monthly":
        idx = pd.PeriodIndex([f"{d[:4]}-{d[4:]}" for d in dates], freq="M")
    else:
        idx = pd.DatetimeIndex(pd.to_datetime(dates, format="%Y%m%d"))
    df = pd.DataFrame(vals / 100.0, index=idx, columns=cols)
    if df.index.has_duplicates or not df.index.is_monotonic_increasing:
        raise FrenchError(f"the {freq} dates are not strictly increasing")
    return df


def guard(ff3: pd.DataFrame, ff5: pd.DataFrame, freq: str = "daily") -> dict:
    """164 part 2 (0): the 3- and 5-factor files compared on every common date, in percent to the files' 2 decimals.
    Daily: Mkt-RF and RF must agree (strict). Monthly: RF strict; Mkt-RF may differ (French's two monthly constructions
    differ by a few basis points): the gap is recorded (count, largest, its month) and the load is refused only when a
    gap exceeds MONTHLY_MKT_GAP_MAX_PP. HML is reported (identical or not), never assumed."""
    common = ff3.index.intersection(ff5.index)
    if not len(common):
        raise FrenchError("the 3- and 5-factor files share no date")
    out = {"common": int(len(common))}
    for col in ("mkt_rf", "rf"):
        a = np.round(ff3.loc[common, col].to_numpy() * 100, 2)
        b = np.round(ff5.loc[common, col].to_numpy() * 100, 2)
        gap = np.abs(a - b)
        bad = np.flatnonzero(~np.isclose(a, b, atol=1e-9, equal_nan=True))
        if col == "mkt_rf" and freq == "monthly":
            big = np.flatnonzero(gap > MONTHLY_MKT_GAP_MAX_PP + 1e-9)
            if len(big):
                raise FrenchError(f"monthly mkt_rf differs between the 3- and 5-factor files by more than "
                                  f"{MONTHLY_MKT_GAP_MAX_PP:g} pp on {len(big)} month(s), first {common[big[0]]} "
                                  f"({gap[big[0]]:.2f} pp)")
            i = int(np.nanargmax(gap)) if len(gap) else 0
            out["mkt_rf_gap"] = {"months": int(len(bad)), "largest_pp": round(float(gap[i]), 2) if len(bad) else 0.0,
                                 "month": str(common[i]) if len(bad) else None, "max_allowed_pp": MONTHLY_MKT_GAP_MAX_PP}
            continue
        if len(bad):
            raise FrenchError(f"{col} differs between the 3- and 5-factor files on {len(bad)} {freq} date(s), first "
                              f"{common[bad[0]]}")
    h = np.round(ff3.loc[common, "hml"].to_numpy() * 100, 2) - np.round(ff5.loc[common, "hml"].to_numpy() * 100, 2)
    diff = np.flatnonzero(np.abs(h) > 1e-9)
    out["hml_identical"] = not len(diff)
    out["hml_differs"] = int(len(diff))
    out["hml_max_pp"] = float(np.nanmax(np.abs(h))) if len(h) else 0.0
    return out


_CRSP = re.compile(r"using the (\d{6}) CRSP database")


def crsp_build(text: str) -> str | None:
    """The CRSP build month a file states ("This file was created using the 202609 CRSP database"), as YYYY-MM."""
    m = _CRSP.search(text)
    return f"{m.group(1)[:4]}-{m.group(1)[4:]}" if m else None


def frame_csv(df: pd.DataFrame) -> bytes:
    """A stored factor file: `date` (YYYY-MM monthly, YYYY-MM-DD daily), then the columns as decimals (%.10g), LF."""
    out = df.copy()
    out.index = [str(p) if isinstance(df.index, pd.PeriodIndex) else p.strftime("%Y-%m-%d") for p in df.index]
    out.index.name = "date"
    buf = io.StringIO()
    out.to_csv(buf, float_format="%.10g", lineterminator="\n")
    return buf.getvalue().encode("utf-8")


def load(name: str, factors_dir: Path | None = None) -> pd.DataFrame | None:
    """A stored file (monthly: PeriodIndex; daily: DatetimeIndex), or None when not built on this machine."""
    p = Path(factors_dir or sr.FACTORS_DIR) / f"{name}.csv"
    if not p.exists():
        return None
    df = pd.read_csv(p, index_col=0, dtype={"date": str})
    if name.endswith("_monthly"):
        df.index = pd.PeriodIndex(df.index, freq="M")
    else:
        df.index = pd.DatetimeIndex(pd.to_datetime(df.index))
    return df


def us_market_series(ff3_daily: pd.DataFrame, retrieved: str) -> dict:
    """164(1)(3), (A)(4): Mkt = (Mkt-RF) + RF per French day, through the existing series writer (a benchmark)."""
    mkt = (ff3_daily["mkt_rf"] + ff3_daily["rf"]).dropna()
    return {
        "slug": US_MARKET_SLUG, "name": US_MARKET_NAME, "track": "daily", "frequency": "daily", "vehicle": "index",
        "returns_basis": "gross_of_fees", "currency": "USD", "share_class": "n/a (index)", "source": US_MARKET_SOURCE,
        "provenance": "french_library", "retrieved_utc": retrieved,
        "notes": f"{US_MARKET_NOTE} First day {mkt.index[0]:%Y-%m-%d}.",
        "returns": [{"date": f"{d:%Y-%m-%d}", "r": round(float(v), 10)} for d, v in mkt.items()],
    }


def build(texts: dict[str, str], retrieved: str, series_dir: Path, factors_dir: Path
          ) -> tuple[list[tuple[Path, bytes]], dict, dict]:
    """(items, last dates, guard report) from the six CSV texts: every file parsed and both guards passed before any
    item is returned (all or nothing)."""
    import tempfile
    frames = {}
    for name, text in texts.items():
        freq = "monthly" if name.endswith("_monthly") else "daily"
        df = parse(text, freq)
        family = name.split("_")[0]
        missing = [c for c in COLUMNS[family] if c not in df.columns]
        if missing:
            raise FrenchError(f"{FILES[name]}: missing column(s) {missing}")
        frames[name] = df[COLUMNS[family]]
    report = {"monthly": guard(frames["ff3_monthly"], frames["ff5_monthly"], "monthly"),
              "daily": guard(frames["ff3_daily"], frames["ff5_daily"], "daily")}
    report["crsp_build"] = {n: crsp_build(t) for n, t in texts.items()}
    items = [(Path(factors_dir) / f"{n}.csv", frame_csv(df)) for n, df in frames.items()]
    s = us_market_series(frames["ff3_daily"], retrieved)
    old = Path(series_dir) / f"{US_MARKET_SLUG}.json"
    if old.exists():
        prev = json.loads(old.read_text(encoding="utf-8"))
        if prev.get("returns") == s["returns"]:
            s["retrieved_utc"] = prev.get("retrieved_utc", retrieved)
    with tempfile.TemporaryDirectory(prefix="macrolab_ff_") as tmp:
        path, _ = sr.save(s, Path(tmp))
        items.append((Path(series_dir) / path.name, path.read_bytes().replace(b"\r\n", b"\n")))
    last = {n: str(df.index[-1]) if isinstance(df.index, pd.PeriodIndex) else df.index[-1].strftime("%Y-%m-%d")
            for n, df in frames.items()}
    return items, last, report


# ---------------------------------------------------------------------------
# The regression side (164, Part B)
# ---------------------------------------------------------------------------

def last_month(factors_dir: Path | None = None) -> str | None:
    df = load("ff3_monthly", factors_dir)
    return str(df.index[-1]) if df is not None and len(df) else None


def monthly_values(name: str, col: str, fund_dates, factors_dir: Path | None = None) -> tuple[np.ndarray, np.ndarray]:
    """By calendar month (as AQR's monthly factor, 158(2)); never forward-filled. Second array: fund months after
    French's last month (unmatched, counted)."""
    df = load(name, factors_dir)
    if df is None:
        raise FrenchError(MISSING_TEXT)
    periods = pd.DatetimeIndex(fund_dates).to_period("M")
    s = df[col]
    return s.reindex(periods).to_numpy(dtype=float), np.asarray(periods > s.dropna().index.max())


def daily_values(name: str, col: str, fund_dates, first_start=None, factors_dir: Path | None = None
                 ) -> tuple[np.ndarray, np.ndarray]:
    """On the fund's own dates: the factor compounded over exactly the fund's interval, ∏(1 + f) − 1 over French's days
    in it (`factors.align_trend_daily`, the same interval rule as the price factors' `align_price_factor` and TSMOM's);
    never forward-filled. Second array: fund dates after French's last day (unmatched, counted)."""
    from . import factors as fx
    df = load(name, factors_dir)
    if df is None:
        raise FrenchError(MISSING_TEXT)
    s = df[col].dropna()
    v, _ = fx.align_trend_daily(s, fund_dates, first_start)
    after = np.asarray(pd.DatetimeIndex(fund_dates) > s.index.max())
    v = np.where(after, np.nan, v)
    return v, after


MISSING_TEXT = "Fama–French factors not downloaded on this machine: run `update --source ff`"


def rf_values(family: str, fund_dates, view: str, first_start=None, factors_dir: Path | None = None
              ) -> tuple[np.ndarray, np.ndarray]:
    """French's one-month T-bill (RF) from the preset's own file, on the fund's dates (164(1)(2)): monthly by calendar
    month, daily compounded over the fund's interval; NaN where French has no value (never filled)."""
    if view == "daily":
        return daily_values(f"{family}_daily", "rf", fund_dates, first_start, factors_dir)
    return monthly_values(f"{family}_monthly", "rf", fund_dates, factors_dir)


def available(factors_dir: Path | None = None) -> bool:
    d = Path(factors_dir or sr.FACTORS_DIR)
    return all((d / f"{n}.csv").exists() for n in FILES)
