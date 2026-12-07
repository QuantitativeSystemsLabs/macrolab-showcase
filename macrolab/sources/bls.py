"""U.S. Bureau of Labor Statistics, Public Data API v1 (decisions 75, 76; Stage 2b-2). Replaces FRED's copies of six
BLS series in `data/macro/us/` (the stored file names stay the FRED ids, so no file format changes).

Verified on 22 November 2026 (2b-1 probe): all six equal the stored FRED values on every month 2017-01 to 2026-10;
October 2025 is "-" (footnote X / 9, "Data unavailable due to the 2025 lapse in appropriations") and absent in FRED;
PPI's latest four months carry footnote P (preliminary). v1 limits: 10 years and 25 series per query, 25 queries a day.
"""

from __future__ import annotations

import json

import pandas as pd

API = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
# BLS series id -> stored file (FRED id), with the seasonal adjustment the series code states
SERIES = {"CUSR0000SA0": ("CPIAUCSL", "Seasonally Adjusted"),
          "CUSR0000SA0L1E": ("CPILFESL", "Seasonally Adjusted"),
          "CUUR0000SA0": ("CPIAUCNS", "Not Seasonally Adjusted"),
          "WPSFD4": ("PPIFIS", "Seasonally Adjusted"),
          "WPSFD49207": ("WPSFD49207", "Seasonally Adjusted"),
          "LNS14000000": ("UNRATE", "Seasonally Adjusted")}
BY_STORED = {stored: sid for sid, (stored, _) in SERIES.items()}
MAX_YEARS = 10                    # v1: years per query
FULL_HISTORY_FROM = 1947          # decision 76 C4: CPIAUCNS before 1947 stays static FRED history (see the report)
SOURCE = "U.S. Bureau of Labor Statistics, Public Data API v1, series {sid}"
CREDIT = ("Source: U.S. Bureau of Labor Statistics, series {sid}, retrieved {date} from https://www.bls.gov. "
          "BLS.gov cannot vouch for the data or analyses derived from these data after the data have been retrieved "
          "from BLS.gov.")


class BlsError(RuntimeError):
    pass


def body(start_year: int, end_year: int, series: list[str] | None = None) -> str:
    return json.dumps({"seriesid": series or list(SERIES), "startyear": str(start_year), "endyear": str(end_year)})


def blocks(first_year: int, last_year: int) -> list[tuple[int, int]]:
    """10-year query blocks covering first_year..last_year, newest last."""
    out, a = [], first_year
    while a <= last_year:
        out.append((a, min(a + MAX_YEARS - 1, last_year)))
        a += MAX_YEARS
    return out


def parse(text: str) -> tuple[dict[str, pd.Series], dict[str, dict]]:
    """A v1 answer -> ({BLS id: monthly values indexed by month start}, {BLS id: footnotes}). A status other than
    REQUEST_SUCCEEDED (for example the daily-threshold message) raises BlsError with BLS's message."""
    try:
        j = json.loads(text)
    except ValueError:
        raise BlsError("not a BLS JSON answer") from None
    if j.get("status") != "REQUEST_SUCCEEDED":
        raise BlsError(f"BLS status {j.get('status')}: {' '.join(j.get('message') or [])[:300]}")
    values, notes = {}, {}
    for s in j.get("Results", {}).get("series", []):
        sid, rows = s["seriesID"], {}
        fn = {"preliminary_periods": [], "unavailable_periods": [], "other_notes": {}}
        for x in s.get("data", []):
            if not str(x.get("period", "")).startswith("M") or x["period"] == "M13":
                continue
            month = pd.Timestamp(int(x["year"]), int(x["period"][1:]), 1)
            label = month.strftime("%Y-%m")
            texts = [(f.get("code"), f.get("text")) for f in x.get("footnotes", []) if f and f.get("code")]
            if str(x.get("value", "")).strip() in ("-", ""):
                fn["unavailable_periods"].append({"period": label, "note": "; ".join(t for _, t in texts if t)})
                continue
            rows[month] = float(x["value"])
            for code, txt in texts:
                if code == "P":
                    fn["preliminary_periods"].append(label)
                else:
                    fn["other_notes"][label] = f"{code}: {txt}"
        ser = pd.Series(rows, dtype=float).sort_index()
        ser.index = pd.DatetimeIndex(ser.index, name="date")
        values[sid] = ser
        fn["preliminary_periods"].sort()
        fn["unavailable_periods"].sort(key=lambda d: d["period"])
        notes[sid] = fn
    missing = [sid for sid in SERIES if sid not in values]
    if missing:
        raise BlsError(f"BLS answer lacks series {missing}")
    return values, notes
