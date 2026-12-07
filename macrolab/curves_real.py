"""Lab 2, L2-6a (build spec decisions 63, 64): stored US real and UK real and implied-inflation curves.

- US: Treasury's Daily Treasury Par Real Yield Curve Rates, "based on the closing market bid prices on the most recently
  auctioned TIPS in the over-the-counter market" (5, 7, 10, 20, 30 years; par real yields; native basis only, decision
  64(2)). Archive `par-real-yield-curve-rates-2003-2023.csv` (address read from the archive page at download time) plus
  the current-year files. Stored as `data/curves/us_real.csv`.
- UK: the Bank of England's zero-coupon real and implied inflation spot curves (sheet "4. spot curve" of the GLC Real
  and GLC Inflation workbooks), 2.5 to 40 years in half years: "The yields (spot and forward) are continuously
  compounded and quoted on an annual basis". Real curves "are derived from UK index-linked bond prices", linked to RPI.
  Stored as `data/curves/uk_real.csv` and `uk_inflation.csv`; the implied inflation is the Bank's published curve,
  never recomputed (a check rebuilds it from nominal − real).

    python -m macrolab.cli fetch-curves --country us_real|uk_real [--from-dir <folder>]
"""

from __future__ import annotations

import csv
import datetime as dt
import html
import io
import re
import tempfile
import zipfile
from pathlib import Path
from typing import Any

import pandas as pd

from . import curves as cv
from . import net
from .series import utc_now_iso

US_REAL_ARCHIVE_PAGE = "https://home.treasury.gov/interest-rates-data-csv-archive"
US_REAL_ARCHIVE_NAME = "par-real-yield-curve-rates-2003-2023.csv"
US_REAL_TYPE = "daily_treasury_real_yield_curve"       # confirmed on Treasury's data page before any download
US_REAL_URL = cv.US_PAR_URL.replace("type=daily_treasury_yield_curve", f"type={US_REAL_TYPE}")
US_REAL_FIRST_CURRENT_YEAR = 2024                       # the archive file ends in 2023
BOE_REAL_ARCHIVE_URL = "https://www.bankofengland.co.uk/-/media/boe/files/statistics/yield-curves/glcrealddata.zip"
BOE_INFLATION_ARCHIVE_URL = ("https://www.bankofengland.co.uk/-/media/boe/files/statistics/yield-curves/"
                             "glcinflationddata.zip")
REAL_CODES = ("us_real", "uk_real", "uk_inflation")
TENOR = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*YR\s*$", re.I)

US_META = {
    "name": "United States", "instrument": "TIPS par real yields",
    "source": "U.S. Department of the Treasury, Daily Treasury Par Real Yield Curve Rates",
    "type": "par real yield (native basis; not on the zero-coupon comparison basis, decision 64(2))",
    "as_stated": {
        "construction": "\"based on the closing market bid prices on the most recently auctioned TIPS in the "
                        "over-the-counter market\"",
        "par": "\"par real yield on a Treasury Inflation Protected Security (TIPS)\"",
        "input_time": "\"indicative quotations obtained by the Federal Reserve Bank of New York at approximately "
                      "3:30 PM each business day\"",
        "first_publication": "\"Treasury began publishing this series on January 2, 2004\" (\"At that time Treasury "
                             "released 1 year of historical data\")",
        "address": "https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics?data=realyield",
    },
    "convention_as_stated": "not stated by Treasury for real yields (compounding and quoting basis)",
    "publication_rule": "day D by 18:00 New York on D, assumed (decision 50; Treasury: curves \"usually available "
                        "... by 6:00 PM Eastern Time each trading day, but may be delayed\")",
    "units": "percent, as published",
}
UK_COMMON = {
    "convention_as_stated": "\"The yields (spot and forward) are continuously compounded and quoted on an annual "
                            "basis.\" (https://www.bankofengland.co.uk/statistics/yield-curves, FAQ)",
    "units": "percent, as published (the workbooks hold percent values; the pages do not state the unit)",
    "rpi": "Index-linked gilts: \"Coupon payments and the redemption payment are revalued to reflect changes in the "
           "Retail Price Index\" (https://www.bankofengland.co.uk/statistics/details/further-details-about-yields-data)",
    "rpi_reform_caveat": "\"The UKSA proposal to align methods and data sources of RPI to CPIH in February 2030 is "
                         "likely to impact the fitting of the curve around this point\" "
                         "(https://www.bankofengland.co.uk/statistics/yield-curves)",
    "coverage_as_stated": "\"the real yield curves and implied inflation term structure are available from 2 January "
                          "1985\" (https://www.bankofengland.co.uk/statistics/yield-curves/terminology-and-concepts)",
    "short_end_as_stated": "\"No corresponding instrument is available to help model the short end of the real yield "
                           "curve\" (terminology-and-concepts)",
}
UK_META = {
    "uk_real": {"name": "United Kingdom", "instrument": "index-linked gilts, real spot curve",
                "source": "Bank of England, UK implied real spot curve (GLC Real)",
                "type": "real spot (zero-coupon), sheet '4. spot curve'", **UK_COMMON},
    "uk_inflation": {"name": "United Kingdom", "instrument": "RPI implied inflation (BoE)",
                     "source": "Bank of England, UK implied inflation spot curve (GLC Inflation)",
                     "type": "RPI implied inflation (BoE), zero-coupon, continuously compounded; the Bank's published "
                             "curve, not recomputed",
                     "derivation_as_stated": "\"the implied inflation term structure is calculated as the difference "
                                             "of instantaneous nominal forward rates\" and real forward rates "
                                             "(terminology-and-concepts)", **UK_COMMON},
}


# ---------------------------------------------------------------------------
# Parsers
# ---------------------------------------------------------------------------

def parse_us_real(text: str) -> tuple[pd.DataFrame, list[str]]:
    """One Treasury par real yield CSV. Every "<n> YR" column is kept (labelled "<n>Y"), so a maturity found only in
    older files is reported, never dropped; any other column refuses the file. Returns (percent as published, the
    tenor labels beyond 5, 7, 10, 20 and 30 years)."""
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    if not rows or rows[0][0].strip().lower() != "date":       # "Date" in yearly files, "date" in the archive
        raise cv.CurveError(f"unexpected Treasury real header {rows[0][:3] if rows else '(empty)'}")
    labels = []
    for h in rows[0][1:]:
        m = TENOR.match(h)
        if not m:
            raise cv.CurveError(f"unexpected Treasury real column {h!r}")
        labels.append(f"{float(m.group(1)):g}Y")
    records = {}
    for r in rows[1:]:
        if not r or not r[0].strip():
            continue
        day = _us_date(r[0].strip())
        records[day] = {lab: (float(v) if v.strip() not in ("", "N/A") else float("nan"))
                        for lab, v in zip(labels, r[1:] + [""] * (len(labels) - len(r) + 1))}
    df = cv._frame(records)
    extra = [c for c in labels if c not in ("5Y", "7Y", "10Y", "20Y", "30Y")]
    return cv.order_columns(df), extra


def _us_date(text: str) -> dt.date:
    """MM/DD/YYYY (yearly files) or YYYY-MM-DD; any other form refuses the file."""
    for f in ("%m/%d/%Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(text, f).date()
        except ValueError:
            pass
    raise cv.CurveError(f"unreadable Treasury real date {text!r}")


def archive_link(page: str, name: str = US_REAL_ARCHIVE_NAME) -> str:
    """The archive CSV's address as published on Treasury's archive page."""
    for m in re.finditer(r'href="([^"]+)"', page):
        url = html.unescape(m.group(1))
        if url.split("?")[0].endswith("/" + name) or url.split("?")[0].endswith(name):
            return url if url.startswith("http") else "https://home.treasury.gov" + ("" if url.startswith("/") else "/") + url
    raise cv.CurveError(f"{name} not linked on {US_REAL_ARCHIVE_PAGE}")


def boe_kind_files(names: list[str], kind: str) -> list[str]:
    """The workbook(s) of one kind (real or inflation) in a BoE ZIP, by name."""
    return sorted(n for n in names if n.lower().endswith(".xlsx") and kind in n.lower())


def parse_boe_kind(zip_path: Path, kind: str) -> tuple[pd.DataFrame, dict[str, list[str]]]:
    """All '4. spot curve' sheets of one kind in a ZIP, joined by column name (the grid may differ by file). Returns
    (frame, {file: tenor labels}) so a differing grid is reported."""
    frames, grids = [], {}
    with zipfile.ZipFile(zip_path) as z:
        names = boe_kind_files(z.namelist(), kind)
        if not names:
            raise cv.CurveError(f"no {kind} workbook in {Path(zip_path).name}")
        for n in names:
            f = cv.parse_boe_spot(z.read(n))
            grids[n] = list(f.columns)
            frames.append(f)
    df = pd.concat(frames).sort_index()
    return df[~df.index.duplicated(keep="last")], grids


# ---------------------------------------------------------------------------
# History, checks and storage
# ---------------------------------------------------------------------------

def tenor_history(df: pd.DataFrame) -> dict[str, dict[str, Any]]:
    """Per tenor: first and last valid date and the gaps (runs of dates with no value while another tenor has one)."""
    df = cv.order_columns(df.dropna(how="all"))
    out = {}
    for c in df.columns:
        s = df[c]
        first, last = s.first_valid_index(), s.last_valid_index()
        gaps = []
        if first is not None:
            inside = s.loc[first:last]
            miss = inside.isna().to_numpy()
            idx = inside.index
            i = 0
            while i < len(miss):
                if miss[i]:
                    j = i
                    while j + 1 < len(miss) and miss[j + 1]:
                        j += 1
                    gaps.append({"from": idx[i].strftime("%Y-%m-%d"), "to": idx[j].strftime("%Y-%m-%d"),
                                 "dates": int(j - i + 1)})
                    i = j + 1
                else:
                    i += 1
        out[c] = {"first": first.strftime("%Y-%m-%d") if first is not None else None,
                  "last": last.strftime("%Y-%m-%d") if last is not None else None, "gaps": gaps}
    return out


def fisher_check(nominal: pd.DataFrame, real: pd.DataFrame, inflation: pd.DataFrame,
                 tenors: tuple[str, ...] = ("5Y", "10Y", "20Y", "30Y")) -> dict[str, Any]:
    """Nominal spot − real spot − inflation spot, in percentage points, on common dates (decision 64, B3)."""
    out = {"tenors": list(tenors), "dates_compared": 0, "max_abs_pp": 0.0, "at": None, "over_0_01": []}
    for t in tenors:
        if t not in nominal or t not in real or t not in inflation:
            continue
        d = (nominal[t] - real[t] - inflation[t]).dropna()
        out["dates_compared"] = max(out["dates_compared"], int(len(d)))
        if len(d):
            i = d.abs().idxmax()
            if abs(d[i]) > out["max_abs_pp"]:
                out["max_abs_pp"], out["at"] = float(abs(d[i])), {"date": i.strftime("%Y-%m-%d"), "tenor": t,
                                                                  "gap_pp": float(d[i])}
            big = d[d.abs() > 0.01]
            out["over_0_01"] += [{"date": k.strftime("%Y-%m-%d"), "tenor": t, "gap_pp": float(v)} for k, v in big.items()]
    return out


def store_items(code: str, df: pd.DataFrame, meta: dict[str, Any], curves_dir: Path = cv.CURVES_DIR) -> list:
    """(path, bytes) for the curve and its meta, written by update.write_files (atomic, byte-stable)."""
    from .update import meta_bytes

    Path(curves_dir).mkdir(parents=True, exist_ok=True)
    df = cv.order_columns(df.dropna(how="all"))
    mp = cv.meta_path(code, curves_dir)
    m = {**meta, "country": code, **cv.curve_meta_fields(df), "tenor_history": tenor_history(df)}
    return [(cv.curve_path(code, curves_dir), cv.curve_bytes(df)), (mp, meta_bytes(mp, m))]


def fetch_us_real(from_dir: Path | None = None, curves_dir: Path = cv.CURVES_DIR, today: dt.date | None = None,
                  get=None, log=print, cache_dir: Path | None = None) -> dict[str, Any]:
    """The archive (its address read from the archive page) and the current-year files from 2024. `get(url, dest)`
    downloads one file and raises on failure; with --from-dir the files are read from <dir>/us_real/."""
    from .update import write_files

    today = today or dt.date.today()
    get = get or cv.download
    retrieved = utc_now_iso()
    with tempfile.TemporaryDirectory(prefix="macrolab_real_") as tmp:
        folder = Path(from_dir) / "us_real" if from_dir else (Path(cache_dir) if cache_dir else Path(tmp))
        folder.mkdir(parents=True, exist_ok=True)
        if from_dir:
            arch = folder / US_REAL_ARCHIVE_NAME
            arch_url = f"(from {folder})"
        else:
            page = get(US_REAL_ARCHIVE_PAGE, folder / "archive_page.html")
            arch_url = archive_link(Path(page).read_text(encoding="utf-8", errors="replace"))
            arch = get(arch_url, folder / US_REAL_ARCHIVE_NAME)
        frames, extra, sizes = [], set(), {}
        f, e = parse_us_real(Path(arch).read_text(encoding="utf-8-sig"))
        frames.append(f), extra.update(e)
        sizes[US_REAL_ARCHIVE_NAME] = Path(arch).stat().st_size
        for year in range(US_REAL_FIRST_CURRENT_YEAR, today.year + 1):
            name = f"real_{year}.csv"
            p = folder / name if from_dir else get(US_REAL_URL.format(year=year), folder / name)
            f, e = parse_us_real(Path(p).read_text(encoding="utf-8-sig"))
            frames.append(f), extra.update(e)
            sizes[name] = Path(p).stat().st_size
        df = pd.concat(frames).sort_index()
        df = df[~df.index.duplicated(keep="last")]
    meta = {**US_META, "source_url": {"archive": arch_url, "current_year": US_REAL_URL.format(year="<year>")},
            "archive_page": US_REAL_ARCHIVE_PAGE, "retrieved_utc": retrieved,
            "fetched_from": net.fetched_from_label(from_dir),
            "extra_tenors_found": sorted(extra, key=cv.tenor_years), "file_bytes": sizes}
    write_files(store_items("us_real", df, meta, curves_dir))
    return {"rows": len(df), "history": tenor_history(df), "extra": sorted(extra), "sizes": sizes}


def fetch_uk_real(from_dir: Path | None = None, curves_dir: Path = cv.CURVES_DIR, latest_zip: Path | None = None,
                  get=None) -> dict[str, Any]:
    """The two archives (and optionally a latest-yield-curve-data.zip already on disk, for the current month) into
    uk_real.csv and uk_inflation.csv. Grids are joined by column name and reported per file."""
    from .update import write_files

    get = get or cv.download
    retrieved = utc_now_iso()
    out: dict[str, Any] = {"grids": {}, "sizes": {}}
    items = []
    with tempfile.TemporaryDirectory(prefix="macrolab_real_") as tmp:
        folder = Path(from_dir) / "uk_real" if from_dir else Path(tmp)
        for code, kind, url, zname in (("uk_real", "real", BOE_REAL_ARCHIVE_URL, "glcrealddata.zip"),
                                       ("uk_inflation", "inflation", BOE_INFLATION_ARCHIVE_URL, "glcinflationddata.zip")):
            zp = folder / zname if from_dir else Path(get(url, folder / zname))
            out["sizes"][zname] = zp.stat().st_size
            df, grids = parse_boe_kind(zp, kind)
            out["grids"].update(grids)
            sources = [url]
            if latest_zip:
                cur, g2 = parse_boe_kind(Path(latest_zip), kind)
                out["grids"].update({f"latest: {k}": v for k, v in g2.items()})
                df = pd.concat([df, cur]).sort_index()
                df = df[~df.index.duplicated(keep="last")]          # the current-month file wins
                sources.append(cv.BOE_LATEST_URL)
            meta = {**UK_META[code], "source_url": sources, "retrieved_utc": retrieved,
                    "fetched_from": net.fetched_from_label(from_dir),
                    "latest_zip_used": Path(latest_zip).name if latest_zip else None,   # a file name, never a local folder (79, 81)
                    "notes": "Published grid 2.5 to 40 years in half years; rows whose first cell is not a date (such as "
                             "a stray '#VALUE!' row) are skipped; files are joined by column name. Raw ZIPs are not "
                             "stored."}
            items += store_items(code, df, meta, curves_dir)
            out[code] = {"rows": len(df), "first": df.index[0].strftime("%Y-%m-%d"),
                         "last": df.index[-1].strftime("%Y-%m-%d")}
    write_files(items)
    return out


# ---------------------------------------------------------------------------
# L2-6b (decision 65): breakevens, implied inflation and the real curve on a date
# ---------------------------------------------------------------------------

BE_TENORS = {"us": ["5Y", "7Y", "10Y", "20Y", "30Y"], "uk": ["5Y", "10Y", "20Y", "30Y"]}
BE_DEFAULT = ["5Y", "10Y"]                                       # decision 64(6)
BE_LABEL = {"us": "par-yield breakeven, not zero-coupon",
            "uk": "RPI implied inflation (BoE), zero-coupon, continuously compounded"}
BE_BASIS = {"us": "Treasury par nominal yield − Treasury par real yield, same maturity, same date (decision 64(2))",
            "uk": "the Bank of England's published implied inflation spot curve, as published (decision 64(3))"}
BE_SOURCE = {"us": "U.S. Department of the Treasury: Daily Treasury Par Yield Curve Rates and Daily Treasury Par Real "
                   "Yield Curve Rates",
             "uk": "Bank of England: UK implied inflation spot curve (GLC Inflation)"}
CAVEAT = {
    "us": "TIPS breakevens include liquidity and inflation-risk premia and reflect TIPS' deflation floor; they are not a "
          "pure inflation forecast.",
    "uk": "Implied inflation is RPI-based (index-linked gilts are linked to RPI), not CPI; it includes an inflation risk "
          "premium. The Bank expects the 2030 alignment of RPI with CPIH to affect the curve's fitting around that point.",
}
REAL_LABEL = {"us": "real (par, TIPS)", "uk": "real (zero-coupon, index-linked gilts)"}


def _r(v) -> float | None:
    return None if v is None or v != v else round(float(v), 6)


def breakeven_frames(country: str, curves_dir: Path = cv.CURVES_DIR) -> dict[str, pd.DataFrame]:
    """US: nominal par, real par and nominal − real on the dates both publish (missing where either is missing;
    decision 65(4)). UK: the stored implied inflation spot curve, as published."""
    if country == "us":
        n = cv.load_curve("us", curves_dir)[0]
        r = cv.load_curve("us_real", curves_dir)[0]
        idx = n.index.intersection(r.index)
        cols = [c for c in BE_TENORS["us"] if c in n.columns and c in r.columns]
        nom, real = n.loc[idx, cols], r.loc[idx, cols]
        return {"value": nom - real, "nominal": nom, "real": real}
    if country == "uk":
        i = cv.load_curve("uk_inflation", curves_dir)[0]
        return {"value": i[[c for c in BE_TENORS["uk"] if c in i.columns]]}
    raise cv.CurveError(f"no breakevens for {country!r} (US and UK only, decision 63(3))")


def breakevens(country: str, tenors: list[str] | None = None, start: dt.date | None = None,
               end: dt.date | None = None, curves_dir: Path = cv.CURVES_DIR) -> dict[str, Any]:
    if country not in BE_TENORS:
        raise cv.CurveError(f"no breakevens for {country!r} (US and UK only, decision 63(3))")
    allowed = BE_TENORS[country]
    tenors = tenors or BE_DEFAULT
    bad = [t for t in tenors if t not in allowed]
    if bad:
        raise cv.CurveError(f"tenors {bad} not available for {country} ({', '.join(allowed)})")
    frames = breakeven_frames(country, curves_dir)
    v = frames["value"][tenors]
    first_valid = {t: (v[t].first_valid_index().strftime("%Y-%m-%d") if v[t].first_valid_index() is not None else None)
                   for t in tenors}
    if start:
        v = v[v.index >= pd.Timestamp(start)]
    if end:
        v = v[v.index <= pd.Timestamp(end)]
    v = v.dropna(how="all")
    out = {"country": country, "tenors": tenors, "available_tenors": allowed,
           "dates": [d.strftime("%Y-%m-%d") for d in v.index],
           "series": {t: [_r(x) for x in v[t]] for t in tenors}, "unit": "%", "label": BE_LABEL[country],
           "basis": BE_BASIS[country], "source": BE_SOURCE[country], "caveat": CAVEAT[country],
           "first_valid": first_valid,
           "availability": ("only dates where both inputs have a value; no carry-forward, no interpolation; gaps are "
                            "breaks (decision 65(4))") if country == "us" else "as published"}
    if country == "us":
        n, r = frames["nominal"].loc[v.index, tenors], frames["real"].loc[v.index, tenors]
        out["bp"] = {t: [None if x is None else round(x * 100, 4) for x in out["series"][t]] for t in tenors}
        out["inputs"] = {t: {"nominal": [_r(x) for x in n[t]], "real": [_r(x) for x in r[t]]} for t in tenors}
    return out


def _common_on_or_before(frames: list[pd.DataFrame], day: dt.date | None) -> pd.Timestamp:
    idx = frames[0].dropna(how="all").index
    for f in frames[1:]:
        idx = idx.intersection(f.dropna(how="all").index)
    if day is not None:
        idx = idx[idx <= pd.Timestamp(day)]
    if not len(idx):
        raise cv.CurveError(f"no common date on or before {day}")
    return idx.max()


def real_on(country: str, day: dt.date | None, curves_dir: Path = cv.CURVES_DIR) -> dict[str, Any]:
    """The real curve on the date (or the nearest earlier one, flagged), and the page-date table: nominal, real and
    breakeven (US, par) or implied inflation (UK, spot) on the nearest earlier date all inputs publish."""
    if country not in ("us", "uk"):
        raise cv.CurveError(f"no real curve for {country!r} (US and UK only, decision 63(3))")
    real, meta = cv.load_curve(f"{country}_real", curves_dir)
    at = cv.nearest_on_or_before(real, day)
    row = real.loc[at]
    points = [{"label": c, "years": cv.tenor_years(c), "value": _r(row[c])} for c in real.columns if row[c] == row[c]]
    out = {"country": country, "date": at.strftime("%Y-%m-%d"), "requested_date": day.isoformat() if day else None,
           "moved": bool(day and at.date() != day), "label": REAL_LABEL[country], "points": points,
           "convention": meta.get("type"), "convention_as_stated": meta.get("convention_as_stated"),
           "source": meta.get("source"), "caveat": CAVEAT[country]}
    nominal = cv.load_curve(country, curves_dir)[0]
    frames = [nominal, real]
    if country == "uk":
        infl = cv.load_curve("uk_inflation", curves_dir)[0]
        if at in infl.index:
            irow = infl.loc[at]
            out["inflation_points"] = [{"label": c, "years": cv.tenor_years(c), "value": _r(irow[c])}
                                       for c in infl.columns if irow[c] == irow[c]]
        frames.append(infl)
    tday = _common_on_or_before(frames, day)
    rows = []
    for t in BE_TENORS[country]:
        n = _r(nominal.loc[tday, t]) if t in nominal.columns else None
        r = _r(real.loc[tday, t]) if t in real.columns else None
        if country == "us":
            be = None if n is None or r is None else round(n - r, 6)
            rows.append({"tenor": t, "nominal": n, "real": r, "breakeven": be,
                         "breakeven_bp": None if be is None else round(be * 100, 4)})
        else:
            i = _r(frames[2].loc[tday, t]) if t in frames[2].columns else None
            rows.append({"tenor": t, "nominal": n, "real": r, "inflation": i})
    out["table"] = {"date": tday.strftime("%Y-%m-%d"), "moved": bool(day and tday.date() != day), "rows": rows,
                    "kind": "par (Treasury)" if country == "us" else "spot (BoE), continuously compounded",
                    "label": BE_LABEL[country]}
    return out
