"""Roadmap item 16b (decision 102(5)): the euro-area yield curves of the ECB (dataset YC).

Two curves, each from one ECB data API request (the multi-key form, 12 maturities):

- all euro area central government bonds: ``YC.B.U2.EUR.4F.G_N_C.SV_C_YM.SR_<maturity>`` -> data/curves/ea_all.csv
- AAA-rated euro area central government bonds: ``YC.B.U2.EUR.4F.G_N_A.SV_C_YM.SR_<maturity>`` -> data/curves/ea_aaa.csv

"Yield curve spot rate", Svensson model, continuous compounding, yield error minimisation (SV_C_YM); percent per
annum; business-daily from 2004-09-06; released each TARGET day at 12:00 CET with the previous business day's prices.
Stored as published (continuously compounded zero rates, percent; 10 significant digits, as every curve file).
A cloud source (`ecb_yc`) on the refresh workflow; the page shows the all-governments curve with the AAA curve as an
overlay (curve code ``ea``; the AAA file is ``ea_aaa``).
"""

from __future__ import annotations

import csv
import io
import math
from typing import Any

import pandas as pd

from . import curves as cv

API = "https://data-api.ecb.europa.eu/service/data/YC/"
KIND_KEYS = {"all": "B.U2.EUR.4F.G_N_C.SV_C_YM", "aaa": "B.U2.EUR.4F.G_N_A.SV_C_YM"}
CODES = {"all": "ea", "aaa": "ea_aaa"}          # curve codes; ea is stored as ea_all.csv (curves.STORE_NAMES)
FILES = {"all": "ea_all", "aaa": "ea_aaa"}
TENORS = ("3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "15Y", "20Y", "25Y", "30Y")
FIRST_DATE = "2004-09-06"
NAMES = {"all": "all euro area central government bonds", "aaa": "AAA-rated euro area central government bonds"}
MODEL = "Svensson model, continuous compounding, yield error minimisation (SV_C_YM)"
COMPOSITION_NOTE = "euro area, changing composition; the AAA set changes with ratings"
TIMING_NOTE = "released 12:00 CET each TARGET day, previous business day's prices"
# Decision 105(2): TIME_PERIOD is the date of the end-of-day prices; the curve is released the next TARGET day
DATE_NOTE = "end-of-day prices of that date; released 12:00 CET the next TARGET day"
TERMS_NOTE = ("ECB statistics: \"for public information purposes only\"; personal display and analysis; reuse names "
              "the ECB as the source and states any change")
CREDIT = "Source: ECB"


def series_key(kind: str, tenor: str) -> str:
    return f"YC.{KIND_KEYS[kind]}.SR_{tenor}"


def url(kind: str, start: str | None = None) -> str:
    """One request for all 12 maturities of one curve (the API's '+' multi-key form); `start` = startPeriod."""
    keys = "+".join(f"SR_{t}" for t in TENORS)
    q = "format=csvdata&detail=dataonly" + (f"&startPeriod={start}" if start else "")
    return f"{API}{KIND_KEYS[kind]}.{keys}?{q}"


def parse(text: str, kind: str) -> pd.DataFrame:
    """ECB csvdata (detail=dataonly): KEY, ..., TIME_PERIOD, OBS_VALUE, one row per series and day. Refuses another
    layout, a series of the other curve, a maturity outside TENORS and an empty answer."""
    rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))
    if not rows or not {"KEY", "TIME_PERIOD", "OBS_VALUE"} <= set(rows[0]):
        raise cv.CurveError(f"ECB YC ({kind}): unexpected CSV layout or empty answer")
    prefix = f"YC.{KIND_KEYS[kind]}.SR_"
    records: dict[str, dict[str, float]] = {}
    for r in rows:
        key = r["KEY"]
        if not key.startswith(prefix):
            raise cv.CurveError(f"ECB YC ({kind}): unexpected series {key!r}")
        tenor = key[len(prefix):]
        if tenor not in TENORS:
            raise cv.CurveError(f"ECB YC ({kind}): unexpected maturity {tenor!r}")
        v = r["OBS_VALUE"].strip()
        if v in ("", "NaN"):
            continue
        records.setdefault(r["TIME_PERIOD"], {})[tenor] = float(v)
    if not records:
        raise cv.CurveError(f"ECB YC ({kind}): no values")
    df = pd.DataFrame.from_dict(records, orient="index")
    df.index = pd.DatetimeIndex(df.index, name="date")
    return cv.order_columns(df.sort_index())


def to_annual(z_pct: float) -> float:
    """Continuous -> annual compounding, percent: 100 * (exp(z / 100) - 1) (B4)."""
    return 100 * math.expm1(z_pct / 100)


def spread_bp(z_all_pct: float, z_aaa_pct: float) -> float:
    """All minus AAA in bp: both converted to annual compounding first, then differenced (C2)."""
    return 100 * (to_annual(z_all_pct) - to_annual(z_aaa_pct))


def meta(kind: str, retrieved: str) -> dict[str, Any]:
    """The meta of one stored curve (written by code; decision 60(3))."""
    return {
        "country": CODES[kind], "name": "Euro area" if kind == "all" else "Euro area (AAA)",
        "instrument": NAMES[kind],
        "source": f"European Central Bank (ECB) Data Portal, dataset YC: euro area yield curves, {NAMES[kind]}, "
                  "yield curve spot rates",
        "credit": CREDIT,
        "series": {t: series_key(kind, t) for t in TENORS}, "source_url": url(kind),
        "type": "spot (zero-coupon) rates",
        "model": MODEL, "compounding": "continuous",
        "convention_as_stated": "zero-coupon spot rates of the Svensson model, continuous compounding (SV_C_YM: stated "
                                "in the series key)",
        "units": "percent per annum, as published (stored to 10 significant digits)",
        "frequency": "business-daily (TARGET days)", "sector": "central government bonds only (ESA 2010 S.1311)",
        "composition_note": COMPOSITION_NOTE, "timing_note": TIMING_NOTE, "terms": TERMS_NOTE,
        "reuse_terms_url": "https://www.ecb.europa.eu/services/using-our-site/disclaimer/html/index.en.html",
        "date_note": DATE_NOTE,
        "retrieved_utc": retrieved,
    }


def fetch(from_dir=None, curves_dir=None):
    """`fetch-curves --country ea [--from-dir <folder>]`: both curves, full history (2 requests), or ea_all.csv and
    ea_aaa.csv (the API's answers saved under those names) from a folder. Returns the path of ea_all.csv."""
    import tempfile
    from pathlib import Path
    from . import net
    from .series import utc_now_iso
    curves_dir = Path(curves_dir) if curves_dir else cv.CURVES_DIR
    retrieved = utc_now_iso()
    frames = {}
    with tempfile.TemporaryDirectory(prefix="macrolab_ecb_yc_") as tmp:
        folder = Path(from_dir) if from_dir else Path(tmp)
        for kind in ("all", "aaa"):
            p = cv._get(folder, f"{FILES[kind]}.csv", url(kind), from_dir is not None)
            frames[kind] = parse(p.read_text(encoding="utf-8-sig"), kind)
    out = None
    for kind, df in frames.items():
        m = {**meta(kind, retrieved), "fetched_from": net.fetched_from_label(from_dir)}
        path = cv.save_curve(CODES[kind], df, m, curves_dir)
        out = out or path
    return out
