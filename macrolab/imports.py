"""Decision 197: one import page for any user's data (`/import`), and the store every Lab reads.

A series (prices or returns of any instrument, or a manager's or fund's returns) or a holdings file is dropped in as a
CSV, previewed, named and confirmed. Nothing is written before the confirm. Every guess the parser makes (delimiter, date
column and format, value column, prices or returns, percent or decimal, frequency) is a setting with a default the user
can change; every refusal names the row and says how to fix it.

The store (local, git-ignored, under MACROLAB_DATA_DIR like every other store):

    data/imports/series/im-<id>.json         one imported series (the record below)
    data/imports/series/im-<id>.bars.csv     date, close, volume, when the file had prices and volume (the liquidity line)
    data/imports/books/<id>.json             one named book (a holdings file)

An imported series is seen by every Lab through adapters: `as_series` (a Section 4.1 series: Manager Attribution, the
Equity Lab's engine), `as_instrument` (Portfolio Risk's instrument fields), and `usable.series()` lists it.
`import-instrument` (the command line) shares `parse_table`.

Standard library, pandas and numpy only.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import json
import math
import re
from pathlib import Path
from typing import Any

from . import series as sr

FORMAT = 1
PREFIX = "im-"
MAX_BYTES = 20 * 1024 * 1024
TYPES = {"stock": "Stock", "etf": "ETF", "bond": "Bond", "index": "Index", "fx": "FX", "crypto": "Crypto",
         "futures": "Futures", "manager": "Manager or fund", "other": "Other"}
FREQUENCIES = {"daily": 4, "weekly": 10, "monthly": 35}       # calendar days beyond which a step is a gap
BASES = {"total": "Total return (dividends included)", "price": "Price only"}
INPUTS = ("price", "return")
UNITS = ("percent", "decimal")
PERIODS = {"daily": 252, "weekly": 52, "monthly": 12}       # Section 5's annualisation
VOL_BOUNDS = (0.005, 1.50)                                  # decision 201(1): a plausible annualised volatility
FEES = {"net_of_fees": "Net of fees", "gross_of_fees": "Gross of fees"}   # decision 201(3)
DATE_FORMATS = {"ymd": ("YYYY-MM-DD", "%Y-%m-%d"), "mdy": ("MM/DD/YYYY", "%m/%d/%Y"), "dmy": ("DD/MM/YYYY", "%d/%m/%Y")}
DELIMITERS = {",": "comma", ";": "semicolon", "\t": "tab", "|": "vertical bar"}
UNITS_HOLDINGS = ("shares", "contracts", "usd")
SIDES = ("long", "short")
DEFAULT_TZ = "America/New_York"
NON_USD = "Currencies other than USD are not supported yet: import USD prices or returns."
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
_VALUE_NAMES = ("adj close", "adj_close", "adjusted close", "close", "price", "nav", "return", "returns", "ret", "r",
                "value", "level")
_RETURN_NAMES = ("return", "returns", "ret", "r", "pct", "performance", "perf")


class ImportError_(ValueError):
    """A refusal the page shows as is: what is wrong, where, and how to fix it."""


def import_dir() -> Path:
    """The store: MACROLAB_IMPORT_DIR when set (a browser test's own folder), else data/imports under
    MACROLAB_DATA_DIR; read at call time."""
    import os
    return Path(os.environ["MACROLAB_IMPORT_DIR"]) if os.environ.get("MACROLAB_IMPORT_DIR") else sr.DATA_DIR / "imports"


def series_dir() -> Path:
    return import_dir() / "series"


def books_dir() -> Path:
    return import_dir() / "books"


# ---------------------------------------------------------------------------
# Reading the file
# ---------------------------------------------------------------------------

def _text(data: bytes) -> str:
    if len(data) > MAX_BYTES:
        raise ImportError_(f"The file is {len(data) / 1e6:.1f} MB; the limit is 20 MB. Split it or keep fewer columns.")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ImportError_("The file is not text. Save it as CSV (comma-separated values) and drop it again.")


def detect_delimiter(text: str) -> str:
    sample = "\n".join(text.splitlines()[:50])
    try:
        d = csv.Sniffer().sniff(sample, delimiters="".join(DELIMITERS)).delimiter
        if d in DELIMITERS:
            return d
    except csv.Error:
        pass
    counts = {d: sample.count(d) for d in DELIMITERS}
    best = max(counts, key=counts.get)
    return best if counts[best] else ","


CSV_UNREADABLE = ("The file could not be read as a table: a field is too long or a quote is not closed. Export it "
                  "again as a plain CSV file.")


def csv_rows(text: str, delimiter: str = ",") -> list[list[str]]:
    """Every row of the text as fields (decision 212: old Mac line ends read as rows; a field the csv module cannot
    read refused in words)."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    try:
        return list(csv.reader(io.StringIO(text), delimiter=delimiter))
    except csv.Error:
        raise ImportError_(CSV_UNREADABLE) from None


def read_rows(text: str, delimiter: str) -> tuple[list[str], list[list[str]], bool]:
    """(header, data rows, has_header); a file with no header gets "column 1", "column 2", ...."""
    rows = [r for r in csv_rows(text, delimiter) if any(c.strip() for c in r)]
    if not rows:
        raise ImportError_("The file is empty. Export the series with a date column and a value column.")
    first = [c.strip() for c in rows[0]]
    has_header = not any(_parse_any_date(c) for c in first) and not all(_number(c) is not None for c in first if c)
    width = max(len(r) for r in rows)
    if has_header:
        header = [c or f"column {i + 1}" for i, c in enumerate(first)] + \
                 [f"column {i + 1}" for i in range(len(first), width)]
        body = rows[1:]
    else:
        header, body = [f"column {i + 1}" for i in range(width)], rows
    return header, [[c.strip() for c in r] + [""] * (width - len(r)) for r in body], has_header


def _number(s: str) -> float | None:
    t = (s or "").strip().replace(",", "").replace("$", "").replace(" ", "")
    pct = t.endswith("%")
    t = t.rstrip("%")
    if t.startswith("(") and t.endswith(")"):
        t = "-" + t[1:-1]
    t = t.replace("−", "-")
    try:
        v = float(t)
    except ValueError:
        return None
    if not math.isfinite(v):
        return None
    return v / 100.0 if pct else v


def _has_pct(s: str) -> bool:
    return (s or "").strip().endswith("%")


def _parse_date(s: str, fmt_key: str) -> dt.date | None:
    s = (s or "").strip()
    if fmt_key == "ymd":
        s = s[:10]                                            # tolerate a trailing time of day
    try:
        return dt.datetime.strptime(s, DATE_FORMATS[fmt_key][1]).date()
    except ValueError:
        return None


def _parse_any_date(s: str) -> bool:
    return any(_parse_date(s, k) for k in DATE_FORMATS)


def detect_date(header: list[str], body: list[list[str]]) -> tuple[int, str | None, list[str]]:
    """(date column, its format or None when day and month cannot be told apart, the formats that fit)."""
    best_col, best_share = -1, 0.0
    for j in range(len(header)):
        vals = [r[j] for r in body[:500] if r[j]]
        if not vals:
            continue
        share = sum(_parse_any_date(v) for v in vals) / len(vals)
        if share > best_share:
            best_col, best_share = j, share
    if best_col < 0 or best_share < 0.5:
        raise ImportError_("No date column found. The file needs one column of dates (YYYY-MM-DD, MM/DD/YYYY or "
                           "DD/MM/YYYY).")
    vals = [r[best_col] for r in body if r[best_col]]
    counts = {k: sum(_parse_date(v, k) is not None for v in vals) for k in DATE_FORMATS}
    best = max(counts.values())
    # the format that reads the most dates (a few bad rows are refused one by one); a tie is an ambiguity
    fits = [k for k in DATE_FORMATS if counts[k] == best] if best >= 0.5 * len(vals) else []
    if "ymd" in fits:
        return best_col, "ymd", ["ymd"]
    if len(fits) == 1:
        return best_col, fits[0], fits
    if not fits:
        raise ImportError_(f"Column {header[best_col]!r}: the dates do not follow one format. Use YYYY-MM-DD, "
                           "MM/DD/YYYY or DD/MM/YYYY throughout.")
    return best_col, None, fits                               # ambiguous: every day and month at most 12


def detect_value(header: list[str], body: list[list[str]], date_col: int) -> tuple[int | None, list[int]]:
    """(the value column, every numeric column the user may pick instead)."""
    numeric = []
    for j in range(len(header)):
        if j == date_col:
            continue
        vals = [r[j] for r in body[:500] if r[j]]
        if vals and sum(_number(v) is not None for v in vals) / len(vals) >= 0.5:   # bad cells are refused one by one
            numeric.append(j)
    if not numeric:
        return None, []
    lower = [h.lower() for h in header]
    for name in _VALUE_NAMES:
        for j in numeric:
            if lower[j] == name:
                return j, numeric
    for j in numeric:
        if not any(w in lower[j] for w in ("volume", "multiplier", "quantity", "open", "high", "low")):
            return j, numeric
    return numeric[0], numeric


def detect_input(header_name: str, values: list[float], raw: list[str]) -> tuple[str, str | None]:
    """(prices or returns, and for returns percent or decimal)."""
    h = header_name.lower()
    vals = [v for v in values if v is not None]
    if any(_has_pct(x) for x in raw[:200]):
        return "return", "decimal"                            # "1.2%" read as 0.012 already
    if h in ("close", "adj close", "adj_close", "adjusted close", "price", "nav", "level", "last"):
        return "price", None                                  # a price column by its name (a bad cell is refused)
    is_return = any(w == h or h.startswith(w + " ") or h.endswith(" " + w) for w in _RETURN_NAMES) or \
        (vals and (min(vals) < 0 or sorted(abs(v) for v in vals)[len(vals) // 2] < 0.5))
    if not is_return:
        return "price", None
    med = sorted(abs(v) for v in vals)[len(vals) // 2] if vals else 0
    return "return", ("percent" if med > 0.2 or max((abs(v) for v in vals), default=0) > 1.0 else "decimal")


def detect_frequency(dates: list[dt.date]) -> str:
    steps = sorted((b - a).days for a, b in zip(dates, dates[1:]))
    if not steps:
        return "monthly"
    med = steps[len(steps) // 2]
    return "daily" if med <= 4 else "weekly" if med <= 10 else "monthly"


def _optional(header: list[str]) -> dict[str, int]:
    out = {}
    for j, h in enumerate(header):
        k = h.lower().strip()
        if k in ("volume", "vol") and "volume" not in out:
            out["volume"] = j
        elif k in ("sector", "industry") and "sector" not in out:
            out["sector"] = j
        elif k in ("multiplier", "contract multiplier", "point value") and "multiplier" not in out:
            out["multiplier"] = j
        elif k in ("currency", "ccy") and "currency" not in out:
            out["currency"] = j
    return out


def suggest_id(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return (s[:40].rstrip("-") or "series")


# ---------------------------------------------------------------------------
# The table: rows to returns, with every refusal named
# ---------------------------------------------------------------------------

def parse_table(data: bytes, settings: dict | None = None, strict: bool = False,
                month_end: bool = True) -> dict[str, Any]:
    """The file and the user's settings -> the guesses, the series and the refusals. Writes nothing.

    settings (each optional; a missing one is guessed): delimiter, date_column, date_format, value_column, input
    (price or return), unit (percent or decimal), frequency, currency (USD only).
    `strict` (the command line, import-instrument): the first refused row refuses the file (ImportError_ with
    `.refusal`); `month_end`: monthly dates moved to their month's end (the page; the command line keeps them)."""
    s = dict(settings or {})
    text = _text(data)
    delim = s.get("delimiter") or detect_delimiter(text)
    if delim not in DELIMITERS:
        raise ImportError_("Delimiter must be a comma, semicolon, tab or vertical bar.")
    header, body, has_header = read_rows(text, delim)
    if len(body) < 2 and not strict:
        raise ImportError_("The file has fewer than two rows of data. A series needs at least two dates.")
    dcol_guess, dfmt_guess, dfits = detect_date(header, body)
    dcol = _col(s.get("date_column"), header, dcol_guess)
    if dcol != dcol_guess:
        dcol_guess, dfmt_guess, dfits = dcol, None, [k for k in DATE_FORMATS
                                                    if any(_parse_date(r[dcol], k) for r in body)]
        if len(dfits) == 1 or "ymd" in dfits:
            dfmt_guess = "ymd" if "ymd" in dfits else dfits[0]
    dfmt = s.get("date_format") or dfmt_guess
    if dfmt is not None and dfmt not in DATE_FORMATS:
        raise ImportError_("Date format must be YYYY-MM-DD, MM/DD/YYYY or DD/MM/YYYY.")
    vcol_guess, numeric = detect_value(header, body, dcol)
    if vcol_guess is None and not s.get("value_column"):
        raise ImportError_("No numeric column found beside the dates. The file needs one column of prices or returns.")
    vcol = _col(s.get("value_column"), header, vcol_guess)
    if vcol_guess is None:
        vcol_guess = vcol
    opt = _optional(header)
    cur = (s.get("currency") or "USD").strip().upper()
    if cur != "USD":
        raise ImportError_(NON_USD)
    if "currency" in opt:
        others = sorted({r[opt["currency"]].upper() for r in body if r[opt["currency"]] and
                         r[opt["currency"]].upper() != "USD"})
        if others:
            raise ImportError_(NON_USD + f" (column {header[opt['currency']]!r} holds {', '.join(others[:3])})")

    raw_vals = [r[vcol] for r in body]
    nums = [_number(v) for v in raw_vals]
    inp_guess, unit_guess = detect_input(header[vcol], nums, raw_vals)
    inp = s.get("input") or inp_guess
    if inp not in INPUTS:
        raise ImportError_("Values must be prices or returns.")
    if inp == "return" and not s.get("unit") and not any(_has_pct(x) for x in raw_vals[:200]):
        unit_guess = _unit_by_volatility(body, dcol, dfmt, nums, s.get("frequency"), unit_guess)
    unit = s.get("unit") or unit_guess or "decimal"
    if inp == "return" and unit not in UNITS:
        raise ImportError_("Returns must be percent (1.2 means 1.2%) or decimal (0.012).")

    guesses = {"delimiter": delim, "date_column": header[dcol_guess], "date_format": dfmt_guess,
               "date_formats_possible": dfits, "value_column": header[vcol_guess], "input": inp_guess,
               "unit": unit_guess, "has_header": has_header}
    out: dict[str, Any] = {"header": header, "guesses": guesses, "numeric_columns": [header[j] for j in numeric],
                           "settings": {"delimiter": delim, "date_column": header[dcol], "date_format": dfmt,
                                        "value_column": header[vcol], "input": inp,
                                        "unit": unit if inp == "return" else None, "currency": "USD"},
                           "optional_columns": {k: header[j] for k, j in opt.items() if k != "currency"},
                           "first_rows": [dict(zip(header, r)) for r in body[:5]],
                           "last_rows": [dict(zip(header, r)) for r in body[-5:]],
                           "rows_read": len(body), "needs": []}
    if dfmt is None:
        out["needs"].append({"setting": "date_format", "choices": dfits,
                             "text": "Day and month cannot be told apart in these dates (every value is 12 or less): "
                                     "choose MM/DD/YYYY or DD/MM/YYYY."})
        return out

    first_row = 2 if has_header else 1
    refused, kept = [], []
    seen: dict[dt.date, int] = {}
    scale = 0.01 if (inp == "return" and unit == "percent") else 1.0
    for i, r in enumerate(body):
        line = first_row + i
        d = _parse_date(r[dcol], dfmt)
        if d is None:
            _refuse(refused, strict, line, "date", None, r[dcol], f"the date {r[dcol]!r} is not "
                    f"{DATE_FORMATS[dfmt][0]}: fix it or delete the row")
            continue
        v = _number(r[vcol])
        if v is None:
            _refuse(refused, strict, line, "number", d, r[vcol], f"{r[vcol]!r} is not a number: put a number in "
                    f"column {header[vcol]!r} or delete the row")
            continue
        if d in seen:
            _refuse(refused, strict, line, "duplicate", d, r[dcol], f"the date {d} already appears on row "
                    f"{seen[d]}: keep one of the two rows")
            continue
        if inp == "price" and v <= 0:
            _refuse(refused, strict, line, "price", d, r[vcol], f"a price of {v:g} is not positive: prices must be "
                    "above zero")
            continue
        if inp == "return" and not _has_pct(r[vcol]):
            v = v * scale
        if inp == "return" and v <= -1.0:
            _refuse(refused, strict, line, "return", d, r[vcol], "a return at or below −100% is not possible: check "
                    "whether the column is percent or decimal")
            continue
        seen[d] = line
        extra = {k: r[j] for k, j in opt.items() if k in ("volume", "sector", "multiplier")}
        kept.append((d, v, extra, line))
    kept.sort(key=lambda x: x[0])
    if len(kept) < (1 if strict else 2):
        raise ImportError_("Fewer than two rows could be read. " + (refused[0]["reason"].capitalize() + f" (row "
                           f"{refused[0]['row']})." if refused else ""))
    dates = [k[0] for k in kept]
    vals = [k[1] for k in kept]
    freq_guess = detect_frequency(dates)
    freq = s.get("frequency") or freq_guess
    if freq not in FREQUENCIES:
        raise ImportError_("Frequency must be daily, weekly or monthly.")
    if inp == "price":
        rdates, rets = dates[1:], [vals[i] / vals[i - 1] - 1 for i in range(1, len(vals))]
        keep = _straddles(kept, refused)
        rdates = [d for d, k in zip(rdates, keep) if k]
        rets = [r for r, k in zip(rets, keep) if k]
        if not rets:
            raise ImportError_("No return is left: every pair of prices spans a refused row. Fix the refused rows.")
    else:
        rdates, rets = dates, vals
    if freq == "monthly" and month_end:
        rdates = [_month_end(d) for d in rdates]
        if len(set(rdates)) != len(rdates):
            raise ImportError_("Two rows fall in the same month, so this is not a monthly series: choose daily or "
                               "weekly, or keep one row a month.")
    lim = FREQUENCIES[freq]
    gaps = [{"from": a.isoformat(), "to": b.isoformat(), "days": (b - a).days}
            for a, b in zip(dates, dates[1:]) if (b - a).days > lim]
    guesses["frequency"] = freq_guess
    out["settings"]["frequency"] = freq
    volume = [_number(k[2].get("volume", "")) for k in kept] if "volume" in opt else None
    mult = next((_number(k[2]["multiplier"]) for k in kept if _number(k[2].get("multiplier", "")) is not None), None) \
        if "multiplier" in opt else None
    sector = next((k[2]["sector"] for k in kept if k[2].get("sector")), None) if "sector" in opt else None
    vol = _annual_vol(rets, freq)
    if inp == "return":
        out["implied_vol"] = vol
        if vol is not None and not (VOL_BOUNDS[0] <= vol <= VOL_BOUNDS[1]):
            out["vol_warning"] = (f"At this setting the series' annualised volatility is {vol * 100:.1f}%: check "
                                  "whether the returns are percent or decimal.")
    out.update({"dates": [d.isoformat() for d in rdates], "returns": rets, "refused": refused, "gaps": gaps,
                "count": len(rets), "start": rdates[0].isoformat(), "end": rdates[-1].isoformat(),
                "prices": ({"dates": [d.isoformat() for d in dates], "close": vals, "volume": volume}
                           if inp == "price" else None),
                "volume_present": volume is not None and any(x is not None for x in volume),
                "multiplier": mult, "sector": sector})
    return out


def _annual_vol(rets: list[float], freq: str) -> float | None:
    """Annualised volatility σ × √P, σ the sample standard deviation (N − 1)."""
    if len(rets) < 2:
        return None
    m = sum(rets) / len(rets)
    var = sum((r - m) ** 2 for r in rets) / (len(rets) - 1)
    return math.sqrt(var) * math.sqrt(PERIODS[freq])


def _unit_by_volatility(body, dcol, dfmt, nums, freq_setting, guess):
    """Decision 201(1): percent when the decimal reading implies more than 150% a year and the percent reading lies
    within 0.5% to 150%; otherwise the guess stands (a setting the user can change)."""
    if dfmt is None:
        return guess
    rows = sorted((d, v) for d, v in ((_parse_date(r[dcol], dfmt), n) for r, n in zip(body, nums))
                  if d is not None and v is not None)
    if len(rows) < 3:
        return guess
    freq = freq_setting if freq_setting in PERIODS else detect_frequency([d for d, _ in rows])
    dec = _annual_vol([v for _, v in rows], freq)
    if dec is not None and dec > VOL_BOUNDS[1] and VOL_BOUNDS[0] <= dec / 100 <= VOL_BOUNDS[1]:
        return "percent"
    return guess


def _straddles(kept: list, refused: list) -> list[bool]:
    """Decision 201(2): for each return of a price series (consecutive kept rows in date order), False when the two
    prices straddle a refused row; each such return adds one named entry to `refused`."""
    dates = [k[0] for k in kept]
    lines = [k[3] for k in kept]
    keep = [True] * (len(dates) - 1)
    new = []
    for r in list(refused):
        i = None
        if r.get("date"):
            d = dt.date.fromisoformat(r["date"])
            if d in dates:
                continue                                      # a duplicate of a kept date spans nothing
            j = next((n for n, x in enumerate(dates) if x > d), None)
            if j is not None and j > 0:
                i = j - 1
        else:                                                 # an unreadable date: placed by its line in the file
            before = [n for n, ln in enumerate(lines) if ln < r["row"]]
            after = [n for n, ln in enumerate(lines) if ln > r["row"]]
            if before and after:
                a, b = sorted((max(before, key=lambda n: lines[n]), min(after, key=lambda n: lines[n])))
                if b == a + 1:
                    i = a
        if i is not None and keep[i]:
            keep[i] = False
            new.append({"row": r["row"], "kind": "straddle", "date": dates[i + 1].isoformat(), "value": "",
                        "reason": f"The return from {dates[i]} to {dates[i + 1]} spans refused row {r['row']} and is "
                                  "left out."})
    refused.extend(new)
    return keep


def _refuse(out: list, strict: bool, line: int, kind: str, date, value: str, reason: str) -> None:
    item = {"row": line, "kind": kind, "date": date.isoformat() if date else None, "value": value, "reason": reason}
    if strict:
        exc = ImportError_(f"row {line}: {reason}")
        exc.refusal = item
        raise exc
    out.append(item)


def _col(name: str | None, header: list[str], default: int) -> int:
    if not name:
        return default
    if name not in header:
        raise ImportError_(f"There is no column {name!r} in the file. Columns: {', '.join(header)}.")
    return header.index(name)


def _month_end(d: dt.date) -> dt.date:
    nxt = dt.date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return nxt - dt.timedelta(days=1)


def chart(rets: list[float], dates: list[str]) -> dict:
    """Growth of 100 from the returns (the preview's chart)."""
    w, out = 100.0, []
    for r in rets:
        w *= 1 + r
        out.append(round(w, 6))
    return {"dates": dates, "values": out, "label": "Growth of 100"}


# ---------------------------------------------------------------------------
# Preview, confirm, replace, delete: series
# ---------------------------------------------------------------------------

def _meta(s: dict) -> dict:
    t = (s.get("type") or "other").lower()
    if t not in TYPES:
        raise ImportError_("Type must be one of: " + ", ".join(TYPES.values()) + ".")
    basis = (s.get("basis") or "total").lower()
    if basis not in BASES:
        raise ImportError_("Basis must be total return or price only.")
    name = (s.get("name") or "").strip()
    ident = (s.get("id") or suggest_id(name)).strip().lower()
    if not ID_RE.match(ident):
        raise ImportError_("The identifier may hold lowercase letters, digits and hyphens only, up to 40 characters "
                           f"(suggested: {suggest_id(name or ident)}).")
    tz = (s.get("close_tz") or DEFAULT_TZ).strip()
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo(tz)
    except Exception:
        raise ImportError_(f"{tz!r} is not a time zone name such as America/New_York.") from None
    fees = (s.get("returns_basis") or ("net_of_fees" if t == "manager" else "gross_of_fees")).lower()
    if fees not in FEES:
        raise ImportError_("Returns must be net of fees or gross of fees.")
    return {"type": t, "basis": basis, "name": name, "id": ident, "close_tz": tz, "returns_basis": fees}


def preview(data: bytes, file_name: str, settings: dict | None = None) -> dict:
    s = dict(settings or {})
    t = parse_table(data, s)
    name = (s.get("name") or "").strip() or Path(file_name).stem
    meta = _meta({**s, "name": name})
    t.update({"file": Path(file_name).name, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
              "meta": meta, "suggested_id": suggest_id(name), "types": TYPES, "bases": BASES, "fees": FEES,
              "date_formats": {k: v[0] for k, v in DATE_FORMATS.items()}, "delimiters": DELIMITERS,
              "exists": (series_dir() / f"{PREFIX}{meta['id']}.json").exists(),
              "builtin_clash": _builtin_clash(meta["id"])})
    if "returns" in t:
        t["chart"] = chart(t["returns"], t["dates"])
    return t


def _builtin_clash(ident: str) -> bool:
    """A built-in file already under the import's slug (data/series/im-<id>.json), which the import would shadow."""
    return (sr.SERIES_DIR / f"{PREFIX}{ident}.json").exists()


def record(t: dict, meta: dict, file_name: str, sha: str, now: dt.datetime | None = None) -> dict:
    now = now or dt.datetime.now(dt.timezone.utc)
    return {"format": FORMAT, "slug": PREFIX + meta["id"], "id": meta["id"], "name": meta["name"],
            "type": meta["type"], "frequency": t["settings"]["frequency"], "basis": meta["basis"], "currency": "USD",
            "close_tz": meta["close_tz"], "input": t["settings"]["input"], "unit": t["settings"]["unit"],
            "settings": t["settings"], "file": {"name": Path(file_name).name, "sha256": sha},
            "imported_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "dates": t["dates"], "returns": t["returns"],
            "refused_rows": len(t["refused"]), "gaps": t["gaps"], "sector": t.get("sector"),
            "multiplier": t.get("multiplier"), "returns_basis": meta["returns_basis"]}


def confirm(data: bytes, file_name: str, settings: dict | None = None, replace: bool = False,
            now: dt.datetime | None = None) -> dict:
    s = dict(settings or {})
    t = parse_table(data, s)
    if t["needs"]:
        raise ImportError_(t["needs"][0]["text"])
    name = (s.get("name") or "").strip() or Path(file_name).stem
    meta = _meta({**s, "name": name})
    slug = PREFIX + meta["id"]
    folder = series_dir()
    path = folder / f"{slug}.json"
    if path.exists() and not replace:
        raise ImportError_(f"An import named {meta['id']!r} already exists. Choose Replace to import over it, or give "
                           "this one another identifier.")
    if _builtin_clash(meta["id"]):
        raise ImportError_(f"{meta['id']!r} is already a built-in series' name: choose another identifier.")
    rec = record(t, meta, file_name, hashlib.sha256(data).hexdigest(), now)
    if rec["frequency"] in ("daily", "monthly"):
        as_series(rec)                                        # a daily or monthly record must validate as a series
    folder.mkdir(parents=True, exist_ok=True)
    from .update import write_files
    files = [(path, (json.dumps(rec, indent=1, allow_nan=False) + "\n").encode("utf-8"))]
    bars = folder / f"{slug}.bars.csv"
    if t.get("prices"):                                     # 198(2): every price import keeps its closes (shares rows)
        from .equities import bars_csv
        p = t["prices"]
        vol = p.get("volume") or [None] * len(p["dates"])
        files.append((bars, bars_csv(p["dates"], p["close"], vol)))          # bars_csv writes None as empty
    elif bars.exists():
        bars.unlink()
    write_files(files)
    return {"written": f"imports/series/{slug}.json", "slug": slug, "replaced": replace,
            "record": summary(rec)}


def delete(ident: str) -> dict:
    ident = (ident or "").strip().lower()
    path = series_dir() / f"{PREFIX}{ident}.json"
    if not ID_RE.match(ident) or not path.exists():
        raise ImportError_(f"No import named {ident!r}.")
    path.unlink()
    bars = series_dir() / f"{PREFIX}{ident}.bars.csv"
    if bars.exists():
        bars.unlink()
    return {"deleted": PREFIX + ident}


def load_record(slug: str) -> dict:
    path = series_dir() / f"{slug}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def records() -> list[dict]:
    folder = series_dir()
    out = []
    for p in sorted(folder.glob(f"{PREFIX}*.json")):
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except ValueError:
            continue
    return out


def summary(rec: dict) -> dict:
    d = rec["dates"]
    return {"slug": rec["slug"], "id": rec["id"], "name": rec["name"], "type": rec["type"],
            "type_label": TYPES.get(rec["type"], rec["type"]), "frequency": rec["frequency"], "basis": rec["basis"],
            "first": d[0], "last": d[-1], "rows": len(d), "file": rec["file"]["name"],
            "imported_utc": rec["imported_utc"], "used_in": used_in(rec)}


def used_in(rec: dict) -> list[str]:
    out = []
    if rec["frequency"] in ("daily", "monthly"):
        out.append("Manager Attribution")
    if rec["frequency"] == "daily":
        out.append("Portfolio Risk")
    if rec["type"] == "stock" and rec["frequency"] == "daily":
        out.append("Equity Lab")
    return out


# ---------------------------------------------------------------------------
# Adapters: what each Lab reads
# ---------------------------------------------------------------------------

def as_series(rec: dict) -> dict:
    """A Section 4.1 series (Manager Attribution and the Equity Lab's engine); daily and monthly only."""
    if rec["frequency"] not in ("daily", "monthly"):
        raise sr.SeriesError(f"{rec['name']}: Manager Attribution shows daily and monthly series; this one is "
                             f"{rec['frequency']}")
    manager = rec["type"] == "manager"
    fees = rec.get("returns_basis") or ("net_of_fees" if manager else "gross_of_fees")   # 201(3); older records
    s = {"slug": rec["slug"], "name": rec["name"], "track": rec["frequency"], "frequency": rec["frequency"],
         "vehicle": "imported", "returns_basis": fees, "currency": "USD",
         "share_class": "n/a", "provenance": "user_import",
         "source": (f"Imported by the user from {rec['file']['name']} (SHA-256 {rec['file']['sha256'][:12]}…) on "
                    f"{rec['imported_utc'][:10]}; {TYPES.get(rec['type'], rec['type'])}, "
                    f"{BASES[rec['basis']].lower()}"),
         "retrieved_utc": rec["imported_utc"],
         "notes": (f"Returns as supplied, {FEES[fees].lower()}. "
                   + f"Imported series ({rec['input']}s in the file); "
                   + (f"{rec['refused_rows']} row(s) refused at import. " if rec["refused_rows"] else "")
                   + "Not checked against any publisher."),
         "returns": [{"date": d, "r": r} for d, r in zip(rec["dates"], rec["returns"])],
         "imported": {"type": rec["type"], "basis": rec["basis"], "file": rec["file"]}}
    sr.validate(s)
    return s


INSTRUMENT_TYPE = {"futures": "futures", "stock": "stock", "etf": "ETF", "bond": "bond"}


def as_instrument(rec: dict) -> dict:
    """Portfolio Risk's instrument fields (instrument_import's shape: return series, dates as the returns' dates)."""
    fut = rec["type"] == "futures"
    return {"slug": rec["slug"], "name": rec["name"], "instrument_type": INSTRUMENT_TYPE.get(rec["type"], "other"),
            "series": "return", "basis": rec["basis"], "frequency": rec["frequency"], "currency": "USD",
            "close_tz": rec["close_tz"], "return_unit": "decimal", "dates": rec["dates"], "returns": rec["returns"],
            "gaps": [(g["from"], g["to"]) for g in rec["gaps"]], "excess_return": fut,
            "excess_note": ("futures: already an excess return (no funding)" if fut else
                            "factor regressions use the return minus the risk-free rate (Section 5), stated per series"),
            "multiplier": rec.get("multiplier"), "imported": True}


def instrument(slug: str) -> dict | None:
    p = series_dir() / f"{slug}.json"
    if not slug.startswith(PREFIX) or not p.exists():
        return None
    return as_instrument(json.loads(p.read_text(encoding="utf-8")))


def stock_slug(ticker: str) -> str | None:
    """An imported daily stock whose identifier is the ticker (the Equity Lab's fallback)."""
    p = series_dir() / f"{PREFIX}{ticker.lower().replace('.', '-')}.json"
    if not p.exists():
        return None
    rec = json.loads(p.read_text(encoding="utf-8"))
    return rec["slug"] if rec["type"] == "stock" and rec["frequency"] == "daily" else None


# ---------------------------------------------------------------------------
# Holdings files and named books
# ---------------------------------------------------------------------------

def _match(ident: str) -> dict:
    """An identifier -> the series it names: a futures contract code or DXY (Portfolio Risk), an import, an Equity Lab
    stock, or a Manager Attribution series; else unmatched."""
    from . import futures_calendar as fc
    raw = ident.strip()
    up = raw.upper()
    if up == "DXY" or up in fc.ROOTS or up in fc.MICRO:
        return {"key": up, "kind": "futures", "label": f"{up} (Portfolio Risk futures)", "risk": True}
    for cand in (raw.lower(), PREFIX + raw.lower(), PREFIX + suggest_id(raw)):
        if cand.startswith(PREFIX) and (series_dir() / f"{cand}.json").exists():
            rec = load_record(cand)
            return {"key": cand, "kind": "import", "label": f"{rec['name']} (imported)",
                    "risk": rec["frequency"] == "daily"}
    eq = sr.EQUITIES_DIR / f"{sr.EQUITY_PREFIX}{raw.lower().replace('.', '-')}.json"
    if eq.exists():
        return {"key": eq.stem, "kind": "stock", "label": f"{up} (Equity Lab)", "risk": True}
    if sr.exists(raw.lower()):
        return {"key": raw.lower(), "kind": "series", "label": f"{raw.lower()} (Manager Attribution)", "risk": False}
    return {"key": None, "kind": None, "label": None, "risk": False}


def parse_holdings(data: bytes) -> dict:
    text = _text(data)
    delim = detect_delimiter(text)
    header, body, has_header = read_rows(text, delim)
    if not has_header:
        raise ImportError_("A holdings file needs a header row: identifier, quantity, unit, side.")
    lower = [h.lower().strip() for h in header]
    need = {"identifier": ("identifier", "id", "ticker", "symbol", "code"), "quantity": ("quantity", "qty", "size"),
            "unit": ("unit", "units"), "side": ("side", "direction")}
    cols = {}
    for k, names in need.items():
        j = next((lower.index(n) for n in names if n in lower), None)
        if j is None:
            raise ImportError_(f"The holdings file has no {k} column. Columns needed: identifier, quantity, unit "
                               "(shares, contracts or usd), side (long or short).")
        cols[k] = j
    rows, refused = [], []
    for i, r in enumerate(body):
        line = i + 2
        ident, q, unit, side = (r[cols[k]] for k in ("identifier", "quantity", "unit", "side"))
        unit, side = unit.lower(), side.lower()
        qv = _number(q)
        if not ident:
            refused.append({"row": line, "reason": "the identifier is empty: name the series"})
        elif qv is None or qv <= 0:
            refused.append({"row": line, "reason": f"quantity {q!r} must be a positive number (the side gives the "
                                                   "sign)"})
        elif unit not in UNITS_HOLDINGS:
            refused.append({"row": line, "reason": f"unit {unit!r} must be shares, contracts or usd"})
        elif side not in SIDES:
            refused.append({"row": line, "reason": f"side {side!r} must be long or short"})
        else:
            m = _match(ident)
            rows.append({"row": line, "identifier": ident, "quantity": qv, "unit": unit, "side": side, **m,
                         "matched": m["key"] is not None})
    if not rows and not refused:
        raise ImportError_("The holdings file has no rows.")
    return {"header": header, "rows": rows, "refused": refused,
            "unmatched": [r["identifier"] for r in rows if not r["matched"]]}


def risk_rows(book: dict) -> tuple[list[str], list[str]]:
    """The book's rows Portfolio Risk opens today (its hypothetical rows: usd rows of a Portfolio Risk series, contract
    rows of a futures code), and the identifiers that wait for decision 198."""
    from . import futures_calendar as fc
    ok, wait = [], []
    for r in book["rows"]:
        size = f"{r['quantity']:g}"
        if r["unit"] == "usd" and r["matched"] and r["risk"]:
            ok.append(f"{r['key']}:usd:{r['side']}:{size}")
        elif r["unit"] == "contracts" and r["kind"] == "futures" and r["key"] != "DXY" and r["key"] in fc.CONTRACTS:
            ok.append(f"{r['key']}:c:{r['side']}:{size}")
        elif r["unit"] == "contracts" and r["matched"] and r["kind"] == "import":
            ok.append(f"{r['key']}:c:{r['side']}:{size}")        # 198(2)(3): an imported futures series' multiplier
        elif r["unit"] == "shares" and r["matched"] and r["kind"] in ("import", "stock"):
            ok.append(f"{r['key']}:sh:{r['side']}:{size}")       # 198(2)(2): shares × the last stored close
        else:
            wait.append(r["identifier"])
    return ok, wait


def save_book(data: bytes, file_name: str, name: str, ident: str | None = None, replace: bool = False,
              now: dt.datetime | None = None) -> dict:
    h = parse_holdings(data)
    name = (name or "").strip() or Path(file_name).stem
    ident = (ident or suggest_id(name)).strip().lower()
    if not ID_RE.match(ident):
        raise ImportError_("The book's identifier may hold lowercase letters, digits and hyphens only.")
    path = books_dir() / f"{ident}.json"
    if path.exists() and not replace:
        raise ImportError_(f"A book named {ident!r} already exists. Choose Replace, or give this one another name.")
    now = now or dt.datetime.now(dt.timezone.utc)
    book = {"format": FORMAT, "id": ident, "name": name, "file": {"name": Path(file_name).name,
            "sha256": hashlib.sha256(data).hexdigest()}, "saved_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "rows": h["rows"], "refused": h["refused"]}
    books_dir().mkdir(parents=True, exist_ok=True)
    from .update import write_files
    write_files([(path, (json.dumps(book, indent=1) + "\n").encode("utf-8"))])
    return book_summary(book)


def book_summary(book: dict) -> dict:
    ok, wait = risk_rows(book)
    return {"id": book["id"], "name": book["name"], "rows": len(book["rows"]), "saved_utc": book["saved_utc"],
            "file": book["file"]["name"], "unmatched": [r["identifier"] for r in book["rows"] if not r["matched"]],
            "risk_rows": ok, "waiting": wait,
            "risk_link": f"/factors?book={book['id']}"}                 # 198(2)(4): opened by identifier


def books() -> list[dict]:
    out = []
    for p in sorted(books_dir().glob("*.json")):
        try:
            out.append(book_summary(json.loads(p.read_text(encoding="utf-8"))))
        except (ValueError, KeyError):
            continue
    return out


def delete_book(ident: str) -> dict:
    ident = (ident or "").strip().lower()
    path = books_dir() / f"{ident}.json"
    if not ID_RE.match(ident) or not path.exists():
        raise ImportError_(f"No book named {ident!r}.")
    path.unlink()
    return {"deleted": ident}


# ---------------------------------------------------------------------------
# Templates (invented example data)
# ---------------------------------------------------------------------------

TEMPLATES = {
    "price-series": {
        "file": "macrolab_template_price_series.csv",
        "title": "A price series",
        "how": ("One row per trading day, oldest or newest first. A date column (YYYY-MM-DD is safest) and a closing "
                "price column; a volume column is optional (it gives the liquidity line). Prices in USD. Use prices "
                "that include dividends (an adjusted close) and choose Total return, or plain prices and choose Price "
                "only."),
        "text": ("date,close,volume\n2026-01-05,100.00,120000\n2026-01-06,101.20,98000\n2026-01-07,100.70,105000\n"
                 "2026-01-08,102.10,111000\n2026-01-09,101.90,97000\n2026-01-12,103.05,123000\n"),
    },
    "manager-returns": {
        "file": "macrolab_template_manager_monthly_returns.csv",
        "title": "A manager's monthly returns",
        "how": ("One row per month, dated at the month's end (any day of the month is read as that month). Returns in "
                "percent (1.20 means 1.20%) or decimal (0.012); MacroLab guesses which and shows its guess. Net of "
                "fees, as the manager reports them. Choose the type Manager or fund."),
        "text": ("date,return\n2025-01-31,1.20\n2025-02-28,-0.45\n2025-03-31,0.80\n2025-04-30,2.15\n2025-05-31,-1.10\n"
                 "2025-06-30,0.65\n"),
    },
    "holdings": {
        "file": "macrolab_template_holdings.csv",
        "title": "A holdings file",
        "how": ("One row per position: an identifier (a futures code such as ES or MES, a ticker you have imported, or "
                "an imported series' identifier), a quantity, its unit (shares, contracts or usd) and its side (long or "
                "short). Every row opens in Portfolio Risk: usd as typed, contracts at the contract's multiplier, "
                "shares at the series' last stored close (decision 198)."),
        "text": "identifier,quantity,unit,side\nES,2,contracts,long\nZN,150000,usd,short\nexample-stock,100,shares,long\n",
    },
}


# ---------------------------------------------------------------------------
# Decision 210(4): importing many at once
# ---------------------------------------------------------------------------

_TICKER_NAMES = ("ticker", "symbol", "identifier", "id", "code", "series", "instrument", "security")


def split_long(data: bytes) -> dict[str, bytes]:
    """One long file (columns date, ticker and close, or date, ticker and return; any order, other columns ignored) →
    one small CSV per ticker, holding that ticker's date and value columns under the file's own header names, so each
    is read by `parse_table` with every rule of a single import. Refused in words when no ticker column is found or
    the file holds more series than the setting bulk_series."""
    from . import limits
    text = _text(data)
    delim = detect_delimiter(text)
    rows = [r for r in csv_rows(text, delim) if any(c.strip() for c in r)]
    if len(rows) < 2:
        raise ImportError_("The file holds no rows under its header. A long file needs a header (date, ticker, close "
                           "or return) and one row per date and ticker.")
    head = [c.strip() for c in rows[0]]
    low = [h.lower().lstrip("﻿") for h in head]
    tcol = next((i for i, h in enumerate(low) if h in _TICKER_NAMES), None)
    if tcol is None:
        raise ImportError_("No ticker column found: name one column ticker (or symbol) to import a long file, one row "
                           "per date and ticker.")
    others = [i for i in range(len(head)) if i != tcol]
    groups: dict[str, list[list[str]]] = {}
    for n, r in enumerate(rows[1:], start=2):
        if len(r) <= tcol or not r[tcol].strip():
            raise ImportError_(f"Row {n} has no ticker: every row of a long file names its ticker.")
        t = r[tcol].strip().upper()
        groups.setdefault(t, []).append([r[i] if i < len(r) else "" for i in others])
    if len(groups) > limits.get("bulk_series"):
        raise ImportError_(limits.message("bulk_series", len(groups)))
    out = {}
    for t, rs in groups.items():
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow([head[i] for i in others])
        w.writerows(rs)
        out[t] = buf.getvalue().encode("utf-8")
    return out


def is_long(data: bytes) -> bool:
    """True when the file has a ticker column (a long file of many series)."""
    try:
        text = _text(data)
    except ImportError_:
        return False
    first = text.splitlines()[0] if text.strip() else ""
    delim = detect_delimiter(text)
    return any(c.strip().lower().lstrip("﻿") in _TICKER_NAMES for c in first.split(delim))


def bulk_row(p: dict, ticker: str | None = None) -> dict:
    """One row of the bulk summary table: file (or ticker), rows, dates, the frequency and price-or-return guess, the
    plausibility warning and whether it can be confirmed as it stands."""
    g = p.get("guesses") or {}
    return {"file": p["file"], "ticker": ticker, "sha256": p["sha256"], "rows": p.get("count"),
            "first": p.get("start"), "last": p.get("end"), "frequency": (p.get("settings") or {}).get("frequency") or g.get("frequency"),
            "input": (p.get("settings") or {}).get("input") or g.get("input"), "unit": (p.get("settings") or {}).get("unit"),
            "warning": p.get("vol_warning") or "", "refused": len(p.get("refused") or []),
            "needs": [x["text"] for x in (p.get("needs") or [])], "suggested_id": p.get("suggested_id"),
            "exists": bool(p.get("exists")), "settings": p.get("settings") or {}, "name": (p.get("meta") or {}).get("name")}


def bulk_preview_long(data: bytes, file_name: str, settings: dict | None = None) -> tuple[dict, dict[str, bytes]]:
    """A long file split by ticker, each part previewed: ({rows, file, series}, {sha: bytes}). Writes nothing."""
    parts = split_long(data)
    rows, held = [], {}
    stem = Path(file_name).stem
    for t, b in parts.items():
        s = {**(settings or {}), "name": t, "id": suggest_id(t)}
        try:
            p = preview(b, f"{stem}_{t}.csv", s)
        except ImportError_ as exc:
            rows.append({"file": f"{stem}_{t}.csv", "ticker": t, "sha256": None, "error": str(exc)})
            continue
        held[p["sha256"]] = b
        rows.append(bulk_row(p, t))
    return {"file": Path(file_name).name, "kind": "long", "series": len(parts), "rows": rows}, held
