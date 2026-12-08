"""Decision 158 (Phase C): AQR's "Time Series Momentum: Factors, Monthly" workbook, imported by hand for personal analysis.

The workbook is downloaded by the user into `sources/private/raw/aqr/` (git-ignored). `import-aqr-tsmom --from-dir` parses
it, with no network request, into `data/factors/aqr_tsmom.csv` and `aqr_tsmom.meta.json` (both git-ignored; never
committed, copied elsewhere or sent anywhere: AQR's Terms of Use bar reproducing or distributing the information).

The parser finds the data sheet and its header row from their content (a row holding a cell "TSMOM" with the other
"TSMOM…" labels beside it, and dated numeric rows under it), never from fixed rows. The units are read from the file:
a column whose cells carry a percent number format holds Excel fractions (decimals); a column without one is taken as
percent when its median absolute value exceeds 0.5, else as decimals. Stored as decimal returns; missing values null.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import json
import math
from pathlib import Path
from typing import Any

import pandas as pd

from .series import FACTORS_DIR, PROJECT_ROOT

RAW_DIR = PROJECT_ROOT / "sources" / "private" / "raw" / "aqr"
CSV_NAME = "aqr_tsmom.csv"
META_NAME = "aqr_tsmom.meta.json"
HEADLINE = "TSMOM"
SLEEVE_CODES = {"EQ": "Equity", "FI": "Rates", "FX": "FX", "CM": "Commodities"}   # AQR sleeve -> our sector (158(3))
ATTRIBUTION = "Source: AQR Capital Management, LLC, Time Series Momentum: Factors, Monthly (www.aqr.com)"
USE_NOTE = "personal analysis; not redistributed"
PERCENT_MEDIAN = 0.5


class AqrError(ValueError):
    """The workbook cannot be read as AQR's TSMOM factors (a readable reason)."""


def _month(v) -> str | None:
    if isinstance(v, (dt.datetime, dt.date)):
        return f"{v.year:04d}-{v.month:02d}"
    if isinstance(v, str) and v.strip():
        try:
            t = pd.Timestamp(v.strip())
        except (ValueError, TypeError):
            return None
        return f"{t.year:04d}-{t.month:02d}"
    return None


def _is_header(values: list) -> bool:
    texts = [v.strip() for v in values if isinstance(v, str) and v.strip()]
    return HEADLINE in texts and sum(1 for v in texts if v.startswith(HEADLINE)) >= 2


def parse(path: Path) -> dict[str, Any]:
    """The data sheet, header labels, months, units (with the evidence) and the decimal values."""
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        for ws in wb.worksheets:
            rows = list(ws.iter_rows())
            for hi, row in enumerate(rows):
                if not _is_header([c.value for c in row]):
                    continue
                labels = {j: c.value.strip() for j, c in enumerate(row) if isinstance(c.value, str) and c.value.strip()}
                body = rows[hi + 1:]
                date_col = None
                for r in body:
                    for j, c in enumerate(r):
                        if j not in labels and _month(c.value) and isinstance(c.value, (dt.datetime, dt.date, str)):
                            date_col = j
                            break
                    if date_col is not None:
                        break
                if date_col is None:
                    continue
                cols = [j for j in sorted(labels) if labels[j].startswith(HEADLINE)]
                months, values, formats, blank = [], {labels[j]: [] for j in cols}, {labels[j]: [] for j in cols}, 0
                for r in body:
                    cells = list(r)
                    m = _month(cells[date_col].value) if date_col < len(cells) else None
                    if m is None:
                        if all(c.value in (None, "") for c in cells):
                            blank += 1
                        continue
                    months.append(m)
                    for j in cols:
                        c = cells[j] if j < len(cells) else None
                        v = c.value if c is not None else None
                        ok = isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))
                        values[labels[j]].append(float(v) if ok else None)
                        if ok:
                            formats[labels[j]].append(getattr(c, "number_format", "") or "")
                if not months:
                    continue
                if len(set(months)) != len(months) or months != sorted(months):
                    raise AqrError("the months are not unique and increasing")
                units = {}
                for name, vals in values.items():
                    nums = [abs(v) for v in vals if v is not None]
                    med = float(pd.Series(nums).median()) if nums else 0.0
                    pct_fmt = sum("%" in f for f in formats[name]) > len(formats[name]) / 2 if formats[name] else False
                    if pct_fmt:
                        unit, why = "decimal", f"cells formatted as percent ({formats[name][0]!r}): Excel stores fractions"
                    elif med > PERCENT_MEDIAN:
                        unit, why = "percent", f"no percent format; median |value| {med:.4g} > {PERCENT_MEDIAN}"
                    else:
                        unit, why = "decimal", f"no percent format; median |value| {med:.4g} ≤ {PERCENT_MEDIAN}"
                    units[name] = {"unit": unit, "evidence": why, "median_abs": med}
                    if unit == "percent":
                        values[name] = [None if v is None else v / 100.0 for v in vals]
                if HEADLINE not in values:
                    raise AqrError("no TSMOM column")
                return {"sheet": ws.title, "header_row": hi + 1, "labels": [labels[j] for j in cols],
                        "date_label": labels.get(date_col), "months": months, "values": values, "units": units,
                        "blank_rows": blank, "date_format": "Excel dates (month ends)"
                        if isinstance(body[0][date_col].value, (dt.datetime, dt.date)) else "text dates"}
        raise AqrError("no sheet holds a TSMOM header row with dated rows under it")
    finally:
        wb.close()


def sleeve_map(labels: list[str]) -> dict[str, str]:
    """AQR's sleeve labels as found (e.g. "TSMOM^EQ") -> our sector names (158(3))."""
    out = {}
    for lab in labels:
        code = lab.split("^", 1)[1].strip().upper() if "^" in lab else None
        if code in SLEEVE_CODES:
            out[lab] = SLEEVE_CODES[code]
    return out


def csv_bytes(parsed: dict) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["date"] + parsed["labels"])
    for i, m in enumerate(parsed["months"]):
        w.writerow([m] + ["" if parsed["values"][l][i] is None else f"{parsed['values'][l][i]:.12g}" for l in parsed["labels"]])
    return buf.getvalue().encode("utf-8")


def find_workbook(folder: Path) -> Path:
    found = sorted(p for p in Path(folder).glob("*.xlsx") if not p.name.startswith("~$"))
    if len(found) != 1:
        raise AqrError(f"expected exactly one .xlsx in {folder}, found {len(found)}")
    return found[0]


def import_dir(folder: Path = RAW_DIR, out_dir: Path | None = None) -> dict[str, Any]:
    """Parse the one workbook in `folder` and write the CSV and its meta. Idempotent: an unchanged source and CSV leave
    both files untouched (the meta's import time included)."""
    out_dir = Path(out_dir or FACTORS_DIR)
    src = find_workbook(folder)
    raw = src.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    parsed = parse(src)
    body = csv_bytes(parsed)
    cpath, mpath = out_dir / CSV_NAME, out_dir / META_NAME
    old = json.loads(mpath.read_text(encoding="utf-8")) if mpath.exists() else None
    if old and old.get("source", {}).get("sha256") == sha and cpath.exists() and cpath.read_bytes() == body:
        return {"changed": False, "csv": str(cpath), "meta": str(mpath), **_summary(parsed)}
    meta = {"source": {"file": src.name, "bytes": len(raw), "sha256": sha},
            "imported_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "sheet": parsed["sheet"], "header_row": parsed["header_row"], "labels": parsed["labels"],
            "date_format": parsed["date_format"], "units": parsed["units"],
            "conversion": "stored as decimal returns; percent columns divided by 100; missing values empty (null)",
            "first_month": parsed["months"][0], "last_month": parsed["months"][-1], "months": len(parsed["months"]),
            "sleeves": sleeve_map(parsed["labels"]), "attribution": ATTRIBUTION, "use": USE_NOTE,
            "construction": "12-month time series momentum, 1-month holding period, 58 instruments (AQR's workbook)"}
    out_dir.mkdir(parents=True, exist_ok=True)
    cpath.write_bytes(body)
    from .update import meta_bytes                       # the updater's own meta format (indent 2), as every data/ meta
    mpath.write_bytes(meta_bytes(mpath, meta))
    return {"changed": True, "csv": str(cpath), "meta": str(mpath), **_summary(parsed)}


def _summary(parsed: dict) -> dict:
    return {"sheet": parsed["sheet"], "labels": parsed["labels"], "first_month": parsed["months"][0],
            "last_month": parsed["months"][-1], "months": len(parsed["months"]),
            "units": {k: v["unit"] for k, v in parsed["units"].items()}}


def load(factors_dir: Path | None = None) -> pd.DataFrame | None:
    """The stored series: index pandas monthly Periods, one column per label, decimal returns; None if not imported."""
    p = Path(factors_dir or FACTORS_DIR) / CSV_NAME
    if not p.exists():
        return None
    df = pd.read_csv(p, dtype={"date": str})
    df.index = pd.PeriodIndex(df.pop("date"), freq="M")
    return df


def meta(factors_dir: Path | None = None) -> dict | None:
    p = Path(factors_dir or FACTORS_DIR) / META_NAME
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
