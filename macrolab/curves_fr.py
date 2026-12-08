"""Roadmap item 16a (decision 101(9)): France's daily constant-maturity yields (CNO-TEC) from the Banque de France.

Source (decision 94 A3, item 16): the Webstat CSV export of selection 5385693,
https://webstat.banque-france.fr/export/csv-columns/fr/selection/5385693 (no login). As read on 2026-11-24 (one request,
HTTP 200, 455,299 bytes): UTF-8 with a byte-order mark, semicolon-separated, decimal comma, CRLF line ends; six header
rows ("Titre :", "Code série :", "Unité :" Pourcent (PC), "Magnitude :" Unités (0), "Méthode d'observation :" Fin de
période (E), "Source :" Euronext (EUXT)); then one row per calendar day, newest first, from 2026-11-24 back to
2004-11-03 (8,056 rows), "-" on non-trading days and empty cells where a maturity was not yet computed (25 and 30 years
in the oldest rows). Ten series FM.D.FR.EUR.FR2.BB.FRMOYTEC<n>.HSTA, n = 1, 2, 3, 5, 7, 10, 15, 20, 25, 30.

Conventions (Banque de France Note Technique, revised 2020-05-07, read by Claude Chat): the annual actuarial yield of a
notional OAT of exactly n years, linear interpolation between the two OATs bracketing n; MTS mid-quotes (mean of bid and
ask) taken at 11:00 Paris; settlement J+2; published about 11:30 Paris. Not an end-of-day curve.

Terms: free, for information only, no redistribution, no derived data "ayant comme sous-jacent" the indices without
written permission; the owner's reading (2026-11-24): personal, local use is fine. Storage `data/curves/fr.csv` and
`fr.meta.json`, git-ignored, refreshed by the local source `fr_tec` (never by the GitHub workflow).
"""
from __future__ import annotations

import re
from typing import Any

import pandas as pd

from . import curves as cv

URL = "https://webstat.banque-france.fr/export/csv-columns/fr/selection/5385693"
SERIES = "FM.D.FR.EUR.FR2.BB.FRMOYTEC{n}.HSTA"
TENORS = (1, 2, 3, 5, 7, 10, 15, 20, 25, 30)
CONVENTION = ("constant-maturity yields (CNO-TEC), annual actuarial, linear interpolation between bracketing OATs; "
              "11:00 Paris MTS mid-quote fixing; published about 11:30 Paris")
TERMS = ("Banque de France terms: free, for information only, no redistribution and no derived data based on the "
         "indices without written permission; used for personal, local display only (decided 2026-11-24); stored "
         "git-ignored, never committed or published")
FIXING_NOTE = "11:00 Paris fixing"
SOURCE = ("Banque de France, Webstat, constant-maturity yields (Taux de l'Echéance Constante, CNO-TEC) TEC1 to TEC30, "
          "selection 5385693")


def parse(text: str) -> pd.DataFrame:
    """The Webstat CSV (BOM, semicolons, decimal comma, newest first) -> date rows (ascending), tenor columns "1Y" …
    "30Y", percent. Rows that are "-" or empty in every column (non-trading days) are not kept. Refuses a file whose
    header does not name the TEC series in percent."""
    text = text.lstrip("﻿")
    lines = [ln for ln in text.replace("\r\n", "\n").split("\n") if ln.strip()]
    head = {ln.split(";", 1)[0].strip(): ln.split(";")[1:] for ln in lines if not re.match(r"\d{4}-\d{2}-\d{2};", ln)}
    codes = next((v for k, v in head.items() if k.lower().startswith("code s")), None)
    units = next((v for k, v in head.items() if k.lower().startswith("unit")), None)
    if not codes:
        raise cv.CurveError("Webstat export: no 'Code série' row")
    cols = []
    for c in codes:
        m = re.fullmatch(r"FM\.D\.FR\.EUR\.FR2\.BB\.FRMOYTEC(\d+)\.HSTA", c.strip())
        if not m:
            raise cv.CurveError(f"Webstat export: unexpected series {c!r}")
        cols.append(f"{int(m.group(1))}Y")
    if not units or any("pourcent" not in u.lower() for u in units):
        raise cv.CurveError(f"Webstat export: unit is not Pourcent: {units}")
    rows = {}
    for ln in lines:
        if not re.match(r"\d{4}-\d{2}-\d{2};", ln):
            continue
        parts = ln.split(";")
        if len(parts) != len(cols) + 1:
            raise cv.CurveError(f"Webstat export: {len(parts) - 1} values on {parts[0]}, expected {len(cols)}")
        vals = [None if v.strip() in ("", "-") else float(v.strip().replace(",", ".")) for v in parts[1:]]
        if any(v is not None for v in vals):
            rows[parts[0]] = vals
    if not rows:
        raise cv.CurveError("Webstat export: no rows with values")
    df = pd.DataFrame.from_dict(rows, orient="index", columns=cols)
    df.index = pd.DatetimeIndex(df.index, name="date")
    return cv.order_columns(df.sort_index())


def meta(retrieved: str) -> dict[str, Any]:
    return {"name": "France", "instrument": "OATs", "source": SOURCE, "source_url": URL,
            "series": [SERIES.format(n=n) for n in TENORS], "type": "constant-maturity yields (CNO-TEC)",
            "convention_as_stated": CONVENTION, "units": "Pourcent (percent), as published",
            "fixing": FIXING_NOTE, "terms": TERMS, "retrieved_utc": retrieved,
            "notes": "Rows that are '-' in every maturity (weekends, holidays) are not stored; empty cells stay empty. "
                     "Decision 101(9); roadmap item 16a; git-ignored, local."}
