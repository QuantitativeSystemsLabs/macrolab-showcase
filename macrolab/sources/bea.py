"""U.S. Bureau of Economic Analysis (BEA) API: the key rule (decision 76(2)) and the NIPA fetcher for the four BEA series
of `us_macro` (decision 77(4), Stage 2b-3). The stored file names stay the FRED ids (no file format change, 76(7)).

Verified in the decision 76 BEA probe (run 45073905660, 22 November 2026): T20804 line 1 DPCERG and line 25 DPCCRG equal
PCEPI and PCEPILFE; T10101 line 1 A191RL equals A191RL1Q225SBEA; T10106 line 1 A191RX equals GDPC1 after BEA's millions
(UNIT_MULT 6) are converted to billions. The key is passed to curl on standard input, never on a command line, and is
never printed or logged.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

import pandas as pd

KEY_ENV = "BEA_API_KEY"
KEY_PATTERN = re.compile(r"[A-Za-z0-9-]{36}")
API = "https://apps.bea.gov/api/data"
BASE = f"{API}?method=GetData&DataSetName=NIPA&ResultFormat=JSON"
CREDIT = ("Source: U.S. Bureau of Economic Analysis, NIPA Table {table}, line {line} ({code}), retrieved {date} "
          "from https://apps.bea.gov/api/data")


class BeaKeyError(ValueError):
    pass


class BeaError(RuntimeError):
    pass


def check_key(raw: str | None) -> str:
    """Surrounding whitespace stripped; anything but 36 letters, digits and hyphens refused. The message names only the
    problem and the length, never the key."""
    if not raw:
        raise BeaKeyError(f"{KEY_ENV} is not set")
    key = raw.strip()
    if not KEY_PATTERN.fullmatch(key):
        bad = "characters other than letters, digits and hyphens" if re.search(r"[^A-Za-z0-9-]", key) \
            else "wrong length"
        raise BeaKeyError(f"{KEY_ENV} refused: {bad} (length {len(key)} after stripping, expected 36)")
    return key


@dataclass(frozen=True)
class Series:
    stored: str          # the stored file (FRED id)
    table: str
    freq: str            # "M" or "Q"
    line: str
    code: str
    cl_unit: str
    unit_mult: int
    stored_mult: int     # the stored unit as a power of ten (9 = billions); stored = BEA value * 10^(mult - stored)
    stored_units: str


# Decision 77(4). CL_UNIT for A191RL taken from the probe artifact's body (run 45073905660): "Percent change, annual rate".
SERIES: tuple[Series, ...] = (
    Series("PCEPI", "T20804", "M", "1", "DPCERG", "Level", 0, 0, "Index 2017=100, unscaled"),
    Series("PCEPILFE", "T20804", "M", "25", "DPCCRG", "Level", 0, 0, "Index 2017=100, unscaled"),
    Series("A191RL1Q225SBEA", "T10101", "Q", "1", "A191RL", "Percent change, annual rate", 0, 0,
           "Percent change from preceding period, seasonally adjusted annual rate, unscaled"),
    Series("GDPC1", "T10106", "Q", "1", "A191RX", "Level", 6, 9,
           "Billions of chained 2017 dollars (BEA publishes millions, UNIT_MULT 6; divided by 1,000)"),
)
TABLES: dict[str, str] = {s.table: s.freq for s in SERIES}      # table -> frequency, in request order


def url(table: str, years: str) -> str:
    """The request without the key (logged as is); `years` is "X" (all years) or a comma list."""
    return f"{BASE}&TableName={table}&Frequency={TABLES[table]}&Year={years}"


def keyed(u: str, key: str) -> str:
    return f"{u}&UserID={key}"


def fetch(u: str, dest, environ=None) -> None:
    """One GET of `u` with the key from BEA_API_KEY (checked by `check_key`) appended. The keyed address goes to curl
    on standard input (`-K -`), never on a command line; any message is stripped of the key before it is raised."""
    import os

    from .. import net
    from ..curves import USER_AGENT

    key = check_key((os.environ if environ is None else environ).get(KEY_ENV))
    cmd = ["-4", "-sS", "-L", "--fail", "--max-time", "180", "-A", USER_AGENT, "-o", str(dest), "-K", "-"]
    r = net.run_curl(cmd, input=f'url = "{keyed(u, key)}"\n', capture_output=True, text=True)
    if r.returncode != 0:
        raise BeaError(f"BEA request failed ({r.returncode}): {(r.stderr or '').replace(key, '<key>').strip()[:200]}")


def period_date(p: str) -> str:
    """'2026M09' -> '2026-09-01'; '2026Q3' -> '2026-07-01' (the stored first-day-of-period convention)."""
    m = re.fullmatch(r"(\d{4})M(\d{2})", p)
    if m:
        return f"{m[1]}-{m[2]}-01"
    q = re.fullmatch(r"(\d{4})Q([1-4])", p)
    if q:
        return f"{q[1]}-{3 * int(q[2]) - 2:02d}-01"
    raise BeaError(f"unknown BEA period {p!r}")


def scale(text: str, unit_mult: int, stored_mult: int) -> float | None:
    """'23,770,976' with UNIT_MULT 6 stored as billions (9) -> 23770.976. '(NA)' and empty -> None. Exact in decimal."""
    t = str(text).strip().replace(",", "")
    if t in ("", "(NA)", "---", "(D)"):
        return None
    try:
        return float(Decimal(t).scaleb(unit_mult - stored_mult))
    except InvalidOperation:
        raise BeaError(f"unreadable BEA DataValue {text!r}") from None


def last_revised(results: dict, table: str) -> str | None:
    for n in results.get("Notes") or []:
        if n.get("NoteRef") == table:
            m = re.search(r"LastRevised:\s*([A-Za-z]+ \d{1,2}, \d{4})", n.get("NoteText", ""))
            return m[1] if m else None
    return None


def _results(text: str) -> dict:
    try:
        j = json.loads(text)
    except ValueError:
        raise BeaError("not a BEA JSON answer") from None
    api = j.get("BEAAPI", {}) if isinstance(j, dict) else {}
    raw = api.get("Results")
    err = api.get("Error") or (raw.get("Error") if isinstance(raw, dict) else None)
    if err:
        e = err[0] if isinstance(err, list) else err
        raise BeaError(f"BEA error {e.get('APIErrorCode', '?')}: {str(e.get('APIErrorDescription', ''))[:200]}")
    res = api.get("Results")
    if isinstance(res, list):
        res = res[0] if res else {}
    if not isinstance(res, dict) or "Data" not in res:
        raise BeaError("BEA answer has no Data")
    return res


def parse(text: str, table: str) -> tuple[dict[str, pd.Series], dict[str, dict], list[str]]:
    """One table's answer -> ({stored id: values indexed by 'YYYY-MM-DD'}, {stored id: meta fields}, refusals).
    Rows are selected by both LineNumber and SeriesCode; a series whose line carries another SeriesCode, or whose
    CL_UNIT or UNIT_MULT differs from the expected value, is refused (one line in `refusals`, nothing for it)."""
    res = _results(text)
    rows = res["Data"]
    lr = last_revised(res, table)
    values, metas, refusals = {}, {}, []
    for s in (x for x in SERIES if x.table == table):
        on_line = [r for r in rows if r.get("TableName", table) == table and str(r.get("LineNumber")) == s.line]
        if not on_line:
            refusals.append(f"{s.stored}: {table} line {s.line} absent from the answer")
            continue
        codes = sorted({r.get("SeriesCode") for r in on_line})
        if codes != [s.code]:
            refusals.append(f"{s.stored}: {table} line {s.line} carries SeriesCode {codes}, expected {s.code}")
            continue
        units = sorted({(str(r.get("CL_UNIT")), str(r.get("UNIT_MULT"))) for r in on_line})
        if units != [(s.cl_unit, str(s.unit_mult))]:
            refusals.append(f"{s.stored}: CL_UNIT/UNIT_MULT {units}, expected {(s.cl_unit, s.unit_mult)}")
            continue
        vals, skipped = {}, 0
        for r in on_line:
            v = scale(r.get("DataValue", ""), s.unit_mult, s.stored_mult)
            if v is None:
                skipped += 1
                continue
            vals[period_date(str(r["TimePeriod"]))] = v
        ser = pd.Series(vals, dtype=float).sort_index()
        ser.index.name = "date"
        values[s.stored] = ser
        metas[s.stored] = {
            "publisher": "U.S. Bureau of Economic Analysis (BEA), NIPA",
            "bea_table": table, "bea_line": int(s.line), "bea_series_code": s.code,
            "bea_line_description": on_line[0].get("LineDescription"),
            "bea_cl_unit": s.cl_unit, "bea_unit_mult": s.unit_mult,
            "scaling": ("BEA value x 10^6 / 10^9: millions published, billions stored (decision 77(4))"
                        if s.unit_mult != s.stored_mult else "none (stored as published)"),
            "stored_units": s.stored_units,
            "bea_last_revised": lr, "bea_values_skipped": skipped}
    return values, metas, refusals
