"""Lab 2 — Sovereign Yield Curves & Spreads, milestone L2-1: fetchers, parsers and storage.

Each country's official end-of-day curve is stored as a plain CSV under data/curves/<country>.csv
(one row per date, one column per published tenor, values in percent exactly as published) with a
sidecar <country>.meta.json: source, retrieval time, the quoting convention as stated in the source
file ("not stated in the file" when absent; never inferred), units and notes.

    python -m macrolab.cli fetch-curves [--country us|de|uk|jp] [--from-dir <folder>]

Downloads go to a temporary folder outside the repository; raw files (the Bank of England ZIPs in
particular) are never committed. --from-dir reads files already downloaded by hand instead. France
and Italy have no working source yet (see the meta notes and build spec Section 1).
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import math
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from . import net
from .series import DATA_DIR, utc_now_iso

CURVES_DIR = DATA_DIR / "curves"
USER_AGENT = "macrolab/0.1"  # we identify ourselves truthfully (Section 4.2)


class CurveError(RuntimeError):
    """A source could not be fetched or parsed. The run stops for that country (no workarounds)."""


# ---------------------------------------------------------------------------
# Country catalogue
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Country:
    code: str
    name: str
    instrument: str
    curve_type: str   # how the chart is labelled: par / spot (zero-coupon) / term structure / as published
    source: str
    available: bool = True
    note: str = ""


COUNTRIES: dict[str, Country] = {c.code: c for c in [
    Country("us", "United States", "Treasuries", "par",
            "US Treasury, Daily Treasury Par Yield Curve Rates (home.treasury.gov)"),
    Country("de", "Germany", "Bunds", "term structure (Svensson), zero-coupon",
            "Deutsche Bundesbank, term structure of interest rates on listed Federal securities "
            "(method by Svensson), BBSIS daily series R01XX to R30XX"),
    Country("uk", "United Kingdom", "Gilts", "spot (zero-coupon)",
            "Bank of England, UK government liability curve, nominal spot curve "
            "(GLC Nominal daily data)"),
    Country("jp", "Japan", "JGBs", "semi-annual compound yield to maturity (par or zero-coupon not stated)",
            "Ministry of Finance Japan, JGB Interest Rate (jgbcme.csv, historical/jgbcme_all.csv)"),
    # Decision 101(9), roadmap item 16a: the Banque de France's daily constant-maturity yields (CNO-TEC), an 11:00
    # Paris fixing, stored git-ignored by the local source fr_tec. Italy's curve card is removed with it (Italy stays in
    # the macro panels, the Macro comparison and the monthly ECB BTP-Bund spread).
    Country("fr", "France", "OATs", "constant-maturity yields (CNO-TEC), annual actuarial",
            "Banque de France, Webstat, constant-maturity yields (CNO-TEC) TEC1 to TEC30, selection 5385693"),
    # Roadmap item 16b (decision 102(5)): the ECB's euro-area curve of all central government bonds (stored as
    # ea_all.csv), with the AAA curve (ea_aaa.csv, not a country of its own) drawn as an overlay on its card.
    Country("ea", "Euro area", "(ECB)",
            "zero-coupon spot rates, Svensson, continuous compounding · all euro area central government bonds",
            "European Central Bank (ECB) Data Portal, dataset YC, euro area yield curves: spot rates, Svensson model, "
            "continuous compounding (YC.B.U2.EUR.4F.G_N_C.SV_C_YM.SR_<maturity>; AAA overlay G_N_A)"),
]}
AVAILABLE = [c for c, v in COUNTRIES.items() if v.available]


# ---------------------------------------------------------------------------
# Downloads (curl.exe, IPv4, honest User-Agent, --fail; as for FRED, Section 4.2)
# ---------------------------------------------------------------------------

US_PAR_URL = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/"
              "{year}/all?type=daily_treasury_yield_curve&field_tdr_date_value={year}&page&_format=csv")
US_FIRST_YEAR = 1990
BOE_LATEST_URL = "https://www.bankofengland.co.uk/-/media/boe/files/statistics/yield-curves/latest-yield-curve-data.zip"
BOE_ARCHIVE_URL = "https://www.bankofengland.co.uk/-/media/boe/files/statistics/yield-curves/glcnominalddata.zip"
BBK_URL = ("https://api.statistiken.bundesbank.de/rest/download/BBSIS/"
           "D.I.ZST.ZI.EUR.S1311.B.A604.R{m:02d}XX.R.A.A._Z._Z.A?format=csv&lang=en")
JP_CURRENT_URL = "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/jgbcme.csv"
JP_HISTORICAL_URL = "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/historical/jgbcme_all.csv"


def download(url: str, dest: Path) -> Path:
    """Fetch one file with curl (`net.run_curl`). Follows redirects (the Bundesbank download address answers
    301 to its data address). Raises CurveError on any failure."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    hdr = dest.with_name(dest.name + ".hdr")            # decision 188(1): a failure carries its Retry-After
    cmd = ["-4", "-sS", "-L", "--fail", "--max-time", "180", "-A", USER_AGENT, "-D", str(hdr), "-o", str(dest), url]
    result = net.run_curl(cmd, capture_output=True, text=True)
    headers = hdr.read_text(encoding="latin-1", errors="replace") if hdr.exists() else ""
    hdr.unlink(missing_ok=True)
    if result.returncode != 0 or not dest.exists() or dest.stat().st_size == 0:
        exc = CurveError(f"download failed ({result.returncode}): {url} {result.stderr.strip()}")
        exc.retry_after = net.header_value(headers, "Retry-After")
        raise exc
    return dest


# ---------------------------------------------------------------------------
# Parsers (pure functions on file contents; tested on checked-in excerpts)
# ---------------------------------------------------------------------------

US_TENORS = {"1 Mo": ("1M", 1 / 12), "1.5 Month": ("1.5M", 1.5 / 12), "2 Mo": ("2M", 2 / 12), "3 Mo": ("3M", 0.25),
             "4 Mo": ("4M", 4 / 12), "6 Mo": ("6M", 0.5), "1 Yr": ("1Y", 1.0), "2 Yr": ("2Y", 2.0),
             "3 Yr": ("3Y", 3.0), "5 Yr": ("5Y", 5.0), "7 Yr": ("7Y", 7.0), "10 Yr": ("10Y", 10.0),
             "20 Yr": ("20Y", 20.0), "30 Yr": ("30Y", 30.0)}


def _label(years: float) -> str:
    if years < 1:
        months = round(years * 12, 1)
        return f"{months:g}M"
    return f"{years:g}Y"


def parse_us_par(text: str) -> pd.DataFrame:
    """One Treasury par yield CSV (a year). Columns change over the years (e.g. 1.5 Month from 2025);
    blank cells are missing values. Returns percent as published, columns labelled 1M … 30Y."""
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    header = rows[0]
    if header[0] != "Date":
        raise CurveError(f"unexpected Treasury header {header[:3]}")
    unknown = [h for h in header[1:] if h not in US_TENORS]
    if unknown:
        raise CurveError(f"unexpected Treasury tenor columns {unknown}")
    records = {}
    for r in rows[1:]:
        if not r or not r[0]:
            continue
        day = dt.datetime.strptime(r[0], "%m/%d/%Y").date()
        records[day] = {US_TENORS[h][0]: (float(v) if v.strip() else math.nan) for h, v in zip(header[1:], r[1:])}
    return _frame(records)


def parse_bbk(text: str) -> tuple[pd.Series, dict[str, str]]:
    """One Bundesbank BBSIS CSV: metadata lines, then date,value[,flag]; "." means no value.
    Returns the valid values and the header metadata (title, unit, last update) as stated."""
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    meta = {}
    values = {}
    for r in rows[1:]:
        if not r:
            continue
        key = r[0]
        if len(key) == 10 and key[4] == "-" and key[7] == "-":
            if len(r) > 1 and r[1] not in (".", ""):
                values[dt.date.fromisoformat(key)] = float(r[1])
        elif key == "":
            meta["title"] = r[1] if len(r) > 1 else ""
        elif len(r) > 1:
            meta[key] = r[1]
    return pd.Series(values, dtype=float).sort_index(), meta


def parse_mof(text: str) -> pd.DataFrame:
    """Japan MoF JGB interest rate CSV (current month or historical): title line, header Date,1Y…40Y,
    rows like 2026/11/19; "-" is a missing value; footer notes are ignored."""
    lines = text.splitlines()
    try:
        hi = next(i for i, line in enumerate(lines) if line.startswith("Date,"))
    except StopIteration:
        raise CurveError("no Date header in the MoF file") from None
    header = lines[hi].split(",")[1:]
    records = {}
    for line in lines[hi + 1:]:
        cells = line.split(",")
        if not cells[0][:4].isdigit():
            continue
        day = dt.datetime.strptime(cells[0], "%Y/%m/%d").date()
        records[day] = {h: (float(v) if v not in ("", "-") else math.nan) for h, v in zip(header, cells[1:])}
    return _frame(records)


def parse_boe_spot(xlsx_bytes: bytes) -> pd.DataFrame:
    """Bank of England GLC nominal workbook: the sheet named "...spot curve" (not the short end), a
    "years:" row of maturities (0.5 to 40 in half years; 25 in early archive files), then one row per day.
    Rows with no values (holidays) are dropped. Values in percent as published."""
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes), read_only=True, data_only=True)
    names = [n for n in wb.sheetnames if "spot curve" in n.lower() and "short" not in n.lower()]
    if not names:
        raise CurveError(f"no spot curve sheet in {wb.sheetnames}")
    rows = list(wb[names[0]].iter_rows(values_only=True))
    hi = next((i for i, r in enumerate(rows) if r and isinstance(r[0], str) and r[0].strip().lower().startswith("years")), None)
    if hi is None:
        raise CurveError("no 'years:' row in the spot curve sheet")
    years = [float(c) for c in rows[hi][1:] if c not in (None, "")]
    records = {}
    for r in rows[hi + 1:]:
        if not isinstance(r[0], (dt.datetime, dt.date)):
            continue
        vals = r[1:len(years) + 1]
        if all(v in (None, "") for v in vals):
            continue
        day = r[0].date() if isinstance(r[0], dt.datetime) else r[0]
        records[day] = {_label(y): (float(v) if v not in (None, "") else math.nan) for y, v in zip(years, vals)}
    return _frame(records)


def boe_info_text(xlsx_bytes: bytes) -> str:
    """The workbook's 'info' sheet, verbatim (it carries the revision notes)."""
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes), read_only=True, data_only=True)
    if "info" not in wb.sheetnames:
        return ""
    return " ".join(str(c).strip() for r in wb["info"].iter_rows(values_only=True) for c in r if c not in (None, ""))


def _frame(records: dict) -> pd.DataFrame:
    df = pd.DataFrame.from_dict(records, orient="index")
    df.index = pd.DatetimeIndex(df.index, name="date")
    return df.sort_index()


# Decision 98(1): the US par curve's inputs as Treasury states them ("Treasury Yield Curve Methodology", read by Claude
# Chat on 2026-11-24). Written into the US curve meta by the code that writes the meta (full fetch and the refresh).
US_METHODOLOGY_URL = ("https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics/"
                      "treasury-yield-curve-methodology")             # decision 99(4)
US_METHODOLOGY_SOURCE = ("U.S. Treasury, \"Treasury Yield Curve Methodology\" (read by Claude Chat on 2026-11-24), "
                         + US_METHODOLOGY_URL)
US_CONVENTION = (
    "not stated in the file (the CSV has only a Date column and tenor columns). Treasury's methodology (\"Treasury Yield "
    "Curve Methodology\", read 2026-11-24, decision 98(1)): indicative, bid-side quotations (not transactions) for the "
    "most recently auctioned 4-, 6-, 8-, 13-, 17-, 26- and 52-week bills and 2- to 30-year coupons, obtained by the "
    "Federal Reserve Bank of New York at or near 3:30 PM each trading day; bill inputs are bid discount rates "
    "corresponding to their bond-equivalent yields; a monotone convex fit giving par rates, the inputs priced without "
    "error; usually published by 6:00 PM ET.")


def tenor_years(label: str) -> float:
    return float(label[:-1]) / 12 if label.endswith("M") else float(label[:-1])


def order_columns(df: pd.DataFrame) -> pd.DataFrame:
    return df[sorted(df.columns, key=tenor_years)]


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

# File names that differ from the curve code (item 16b: the euro-area card "ea" reads ea_all.csv; its AAA overlay is
# the code "ea_aaa", stored under that name).
STORE_NAMES = {"ea": "ea_all"}


def curve_path(code: str, curves_dir: Path = CURVES_DIR) -> Path:
    return Path(curves_dir) / f"{STORE_NAMES.get(code, code)}.csv"


def meta_path(code: str, curves_dir: Path = CURVES_DIR) -> Path:
    return Path(curves_dir) / f"{STORE_NAMES.get(code, code)}.meta.json"


def curve_bytes(df: pd.DataFrame) -> bytes:
    """The exact bytes of a stored curve CSV (the same format on every write, so unchanged rows stay byte-identical)."""
    out = order_columns(df.dropna(how="all")).copy()
    out.index = out.index.strftime("%Y-%m-%d")
    out.index.name = "date"
    return out.to_csv(float_format="%.10g", lineterminator="\n").encode("utf-8")


def curve_meta_fields(df: pd.DataFrame) -> dict[str, Any]:
    """The meta fields computed from the stored rows."""
    df = order_columns(df.dropna(how="all"))
    return {
        "rows": int(len(df)), "first_date": df.index[0].strftime("%Y-%m-%d"),
        "last_date": df.index[-1].strftime("%Y-%m-%d"),
        "tenors": [{"label": c, "years": tenor_years(c)} for c in df.columns],
        "tenor_first_valid": {c: df[c].first_valid_index().strftime("%Y-%m-%d") for c in df.columns},
        "missing_cells": int(df.isna().sum().sum()),
    }


def save_curve(code: str, df: pd.DataFrame, meta: dict[str, Any], curves_dir: Path = CURVES_DIR) -> Path:
    curves_dir = Path(curves_dir)
    curves_dir.mkdir(parents=True, exist_ok=True)
    df = order_columns(df.dropna(how="all"))
    curve_path(code, curves_dir).write_bytes(curve_bytes(df))
    meta = dict(meta)
    meta.update({
        "country": code, "rows": int(len(df)), "first_date": df.index[0].strftime("%Y-%m-%d"),
        "last_date": df.index[-1].strftime("%Y-%m-%d"),
        "tenors": [{"label": c, "years": tenor_years(c)} for c in df.columns],
        "tenor_first_valid": {c: df[c].first_valid_index().strftime("%Y-%m-%d") for c in df.columns},
        "missing_cells": int(df.isna().sum().sum()),
    })
    meta_path(code, curves_dir).write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return curve_path(code, curves_dir)


def load_curve(code: str, curves_dir: Path = CURVES_DIR) -> tuple[pd.DataFrame, dict[str, Any]]:
    path = curve_path(code, curves_dir)
    if not path.exists():
        raise CurveError(f"no stored curve for {code!r}; run fetch-curves")
    df = pd.read_csv(path, parse_dates=["date"], index_col="date")
    mp = meta_path(code, curves_dir)
    if not mp.exists():
        raise CurveError(f"the stored curve for {code!r} has no description file; run fetch-curves")
    meta = json.loads(mp.read_text(encoding="utf-8"))
    return df, meta


# ---------------------------------------------------------------------------
# Fetch one country (download to a temporary folder, or read --from-dir)
# ---------------------------------------------------------------------------

def _get(folder: Path, name: str, url: str, from_dir: bool) -> Path:
    path = folder / name
    if from_dir:
        if not path.exists():
            raise CurveError(f"{path} not found in --from-dir")
        return path
    return download(url, path)


def fetch_country(code: str, from_dir: Path | None = None, curves_dir: Path = CURVES_DIR,
                  today: dt.date | None = None) -> Path:
    if code not in AVAILABLE:
        raise CurveError(f"{code}: {COUNTRIES[code].note or 'no source'}")
    if code == "ea":                                  # item 16b: two curves, written by curves_ea
        from . import curves_ea
        return curves_ea.fetch(from_dir, curves_dir)
    today = today or dt.date.today()
    retrieved = utc_now_iso()
    with tempfile.TemporaryDirectory(prefix="macrolab_curves_") as tmp:
        folder = Path(from_dir) if from_dir else Path(tmp)
        local = from_dir is not None
        if code == "us":
            frames = []
            for year in range(US_FIRST_YEAR, today.year + 1):
                p = _get(folder / "us", f"par_{year}.csv", US_PAR_URL.format(year=year), local)
                frames.append(parse_us_par(p.read_text(encoding="utf-8-sig")))
            df = pd.concat(frames).sort_index()
            df = df[~df.index.duplicated(keep="last")]
            meta = {
                "source_url": US_PAR_URL.format(year="<year>"), "years_fetched": f"{US_FIRST_YEAR}-{today.year}",
                "convention_as_stated": US_CONVENTION, "methodology_source": US_METHODOLOGY_SOURCE,
                "units": "percent, as published", "type": "par",
                "notes": "Tenor columns differ by year (the 1990 file has 3 Mo to 30 Yr; 2026 has 1 Mo to 30 Yr "
                         "including 1.5 Month and 4 Mo); blank cells are stored as missing values. "
                         "tenor_first_valid gives each tenor's first date with a value, from the data.",
            }
        elif code == "de":
            cols = {}
            headers = {}
            for m in range(1, 31):
                p = _get(folder / "de", f"R{m:02d}XX.csv", BBK_URL.format(m=m), local)
                series, info = parse_bbk(p.read_text(encoding="utf-8-sig"))
                cols[f"{m}Y"] = series
                headers[f"{m}Y"] = info
            df = pd.DataFrame(cols)
            df.index = pd.DatetimeIndex(df.index, name="date")
            first = headers["10Y"]
            meta = {
                "source_url": BBK_URL.format(m=1).replace("R01XX", "R<mm>XX"),
                "series_title_as_stated": first.get("title", ""),
                "convention_as_stated": "not stated in the file (header lines: title, Decimals, Time format code, "
                                        "category, unit, unit multiplier, last update)",
                "units": f"{first.get('unit', '')} (percent), unit multiplier {first.get('unit multiplier', '')}",
                "last_update_as_stated": first.get("last update", ""),
                "type": "term structure (Svensson), as titled",
                "notes": "\".\" with flag \"No value available\" on non-trading days is dropped. Residual "
                         "maturities 1 to 20 years start 1997-08-07, 21 to 30 years 2000-08-01.",
            }
        elif code == "uk":
            archive = _get(folder / "uk", "glcnominalddata.zip", BOE_ARCHIVE_URL, local)
            latest = _get(folder / "uk", "latest-yield-curve-data.zip", BOE_LATEST_URL, local)
            frames, info = [], ""
            with zipfile.ZipFile(archive) as z:
                for name in sorted(z.namelist()):
                    if name.lower().endswith(".xlsx"):
                        frames.append(parse_boe_spot(z.read(name)))
            with zipfile.ZipFile(latest) as z:
                name = next(n for n in z.namelist() if "nominal" in n.lower())
                data = z.read(name)
                frames.append(parse_boe_spot(data))
                info = boe_info_text(data)
            df = pd.concat(frames).sort_index()
            df = df[~df.index.duplicated(keep="last")]  # the current-month file wins over the archive
            meta = {
                "source_url": [BOE_ARCHIVE_URL, BOE_LATEST_URL],
                "convention_as_stated": "not stated in the file (the workbook's info sheet gives no compounding "
                                        "convention; it points to the Bank of England's yield curve FAQ)",
                "info_sheet_as_stated": info,
                "units": "percent, as published", "type": "spot (zero-coupon), sheet 'spot curve'",
                "notes": "Published tenor grid: 0.5 to 40 years in half years (to 25 years in early archive "
                         "files). Holiday rows with no values are dropped. Raw ZIPs are not stored.",
            }
        elif code == "jp":
            hist = _get(folder / "jp", "jgbcme_all.csv", JP_HISTORICAL_URL, local)
            cur = _get(folder / "jp", "jgbcme.csv", JP_CURRENT_URL, local)
            frames = [parse_mof(hist.read_text(encoding="cp932")), parse_mof(cur.read_text(encoding="cp932"))]
            df = pd.concat(frames).sort_index()
            df = df[~df.index.duplicated(keep="last")]
            meta = {
                "source_url": [JP_HISTORICAL_URL, JP_CURRENT_URL],
                "convention_as_stated": "not stated in the file (title \"Interest Rate\", \"(Unit : %)\")",
                "units": "percent (\"Unit : %\")", "type": "interest rate; par or zero-coupon not stated in the file",
                "notes": "\"-\" is a missing value (for example 15 to 40 years in the early history). "
                         "The historical file and the current-month file are joined; the current one wins.",
            }
        elif code == "fr":
            from . import curves_fr
            p = _get(folder, "selection_5385693.csv", curves_fr.URL, local)
            df = curves_fr.parse(p.read_text(encoding="utf-8"))
            meta = curves_fr.meta(retrieved)
        else:
            raise CurveError(code)
    meta.update({"name": COUNTRIES[code].name, "instrument": COUNTRIES[code].instrument,
                 "source": COUNTRIES[code].source, "retrieved_utc": retrieved,
                 "fetched_from": net.fetched_from_label(from_dir)})
    return save_curve(code, df, meta, curves_dir)


# ---------------------------------------------------------------------------
# ECB monthly 10-year convergence rates, France, Italy and Germany (L2-2, decision D-1)
# ---------------------------------------------------------------------------

ECB_KEYS = {"FR": "IRS.M.FR.L.L40.CI.0000.EUR.N.Z", "IT": "IRS.M.IT.L.L40.CI.0000.EUR.N.Z",
            "DE": "IRS.M.DE.L.L40.CI.0000.EUR.N.Z"}
ECB_URL = "https://data-api.ecb.europa.eu/service/data/IRS/{flow_key}?format=csvdata&detail=dataonly"
ECB_FILE = "ecb_irs"


def ecb_url(key: str) -> str:
    return ECB_URL.format(flow_key=key.split(".", 1)[1])


def parse_ecb_csv(text: str, key: str) -> pd.Series:
    """ECB data API csvdata (detail=dataonly): KEY,...,TIME_PERIOD,OBS_VALUE. Monthly periods YYYY-MM."""
    rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))
    if not rows or "TIME_PERIOD" not in rows[0] or "OBS_VALUE" not in rows[0]:
        raise CurveError(f"{key}: unexpected ECB CSV layout")
    values = {}
    for r in rows:
        if r.get("KEY") != key:
            raise CurveError(f"unexpected series {r.get('KEY')!r} in the file for {key}")
        if r["OBS_VALUE"] not in ("", "NaN"):
            values[r["TIME_PERIOD"]] = float(r["OBS_VALUE"])
    return pd.Series(values, dtype=float).sort_index()


def fetch_ecb(from_dir: Path | None = None, curves_dir: Path = CURVES_DIR) -> Path:
    """Download (or read from --from-dir as IRS_FR.csv, IRS_IT.csv, IRS_DE.csv) and store data/curves/ecb_irs.csv."""
    retrieved = utc_now_iso()
    with tempfile.TemporaryDirectory(prefix="macrolab_ecb_") as tmp:
        folder = Path(from_dir) if from_dir else Path(tmp)
        cols = {}
        for c, key in ECB_KEYS.items():
            p = _get(folder, f"IRS_{c}.csv", ecb_url(key), from_dir is not None)
            cols[c] = parse_ecb_csv(p.read_text(encoding="utf-8-sig"), key)
    df = pd.DataFrame(cols)
    df.index.name = "month"
    curves_dir = Path(curves_dir)
    curves_dir.mkdir(parents=True, exist_ok=True)
    path = curves_dir / f"{ECB_FILE}.csv"
    df.to_csv(path, float_format="%.10g", lineterminator="\n")
    meta = {
        "source": "European Central Bank (ECB) Data Portal, dataflow IRS: long-term interest rate for convergence "
                  "purposes, 10 years maturity, denominated in euro",
        "credit": "Source: ECB",
        "series": ECB_KEYS, "source_url": [ecb_url(k) for k in ECB_KEYS.values()],
        "frequency": "monthly", "units": "percent per annum, as published (UNIT PC, multiplier 0)",
        "convention_as_stated": "not stated (the series' attributes give no compounding convention)",
        "source_agency_as_stated": "blank in the series attributes",
        "reuse_terms_url": "https://www.ecb.europa.eu/services/using-our-site/disclaimer/html/index.en.html",
        "first_month": {c: s.first_valid_index() for c, s in df.items()},
        "last_month": {c: s.last_valid_index() for c, s in df.items()},
        "retrieved_utc": retrieved, "fetched_from": net.fetched_from_label(from_dir),
    }
    (curves_dir / f"{ECB_FILE}.meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n",
                                                       encoding="utf-8")
    return path


def load_ecb(curves_dir: Path = CURVES_DIR) -> tuple[pd.DataFrame, dict[str, Any]]:
    path = Path(curves_dir) / f"{ECB_FILE}.csv"
    if not path.exists():
        raise CurveError("no stored ECB series; run fetch-curves --country ecb")
    df = pd.read_csv(path, index_col="month", dtype={"month": str})
    meta = json.loads((Path(curves_dir) / f"{ECB_FILE}.meta.json").read_text(encoding="utf-8"))
    return df, meta


# ---------------------------------------------------------------------------
# Queries for the API
# ---------------------------------------------------------------------------

def nearest_on_or_before(df: pd.DataFrame, day: dt.date | None) -> pd.Timestamp:
    """The requested date, or the nearest earlier date with data (stated by the API)."""
    if day is None:
        return df.index[-1]
    eligible = df.index[df.index <= pd.Timestamp(day)]
    if not len(eligible):
        raise CurveError(f"no data on or before {day}; the series starts {df.index[0]:%Y-%m-%d}")
    return eligible[-1]
