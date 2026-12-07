"""FRED (Federal Reserve Economic Data) series from the public CSV endpoint (spec Section 4.2).

No API key is needed. Yields and VIX are used as first differences (basis points or points),
never as percentage changes.

Gap rule (spec Section 4.2, decided 2026-11-19): levels are placed on the stock-market calendar.
On a market day with no FRED value, the last level is carried forward and `filled` = 1. The
regression lab excludes filled days and the day after each (that day's change spans two days).
"""

from __future__ import annotations

import io
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd

from . import net
from .fetch_prices import FetchError

FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
USER_AGENT = "macrolab/0.1"

# Why curl.exe and not Python's requests (diagnosed 2026-11-19): FRED sits behind Akamai, has no
# IPv6 address, and silently stalls or resets Python HTTPS connections that carry a non-default
# User-Agent such as ours, while Windows' built-in curl with the same honest User-Agent gets an
# immediate 200. We identify ourselves truthfully and never imitate a browser.
# curl is found and started by `net.run_curl` (System32 curl, then the PATH; no console window).


def download_csv(series_id: str, timeout: float = 30.0) -> str:
    """Raw FRED CSV text for one series, via curl over IPv4 with an honest User-Agent."""
    url = FRED_URL.format(series_id=series_id)
    cmd = [
        "-4", "--fail", "--silent", "--show-error", "--location",
        "--max-time", str(int(timeout)), "--user-agent", USER_AGENT, url,
    ]
    try:
        proc = net.run_curl(cmd, capture_output=True, timeout=timeout + 10)
    except net.CurlNotFound as exc:
        raise FetchError(str(exc)) from None
    except subprocess.TimeoutExpired:
        raise FetchError(f"Could not reach FRED for {series_id}: no reply within {timeout:.0f}s") from None
    if proc.returncode != 0:
        msg = proc.stderr.decode("utf-8", "replace").strip()
        raise FetchError(f"Could not reach FRED for {series_id}: curl exit {proc.returncode}: {msg}")
    return _check_csv(proc.stdout.decode("utf-8-sig"), series_id, "FRED's reply")


def read_local_csv(series_id: str, directory: Path) -> str:
    """CSV text from a file saved from FRED by hand (e.g. DFII10.csv), for offline loading."""
    directory = Path(directory)
    matches = [p for p in directory.glob("*.csv") if p.stem.upper() == series_id.upper()]
    if not matches:
        raise FetchError(f"no {series_id}.csv in {directory}")
    return _check_csv(matches[0].read_text(encoding="utf-8-sig"), series_id, str(matches[0]))


def _check_csv(text: str, series_id: str, where: str) -> str:
    first_line = text.splitlines()[0] if text else ""
    if series_id not in first_line:
        raise FetchError(f"{where} for {series_id} is not the expected CSV (first line: {first_line[:80]!r})")
    return text


def parse_csv(text: str, series_id: str) -> pd.Series:
    """FRED CSV -> float Series indexed by date. FRED's '.' (no value that day) becomes NaN.

    Handles both header styles FRED has used: 'DATE,<ID>' and 'observation_date,<ID>'.
    """
    df = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)
    if series_id not in df.columns or len(df.columns) != 2:
        raise FetchError(f"unexpected FRED columns for {series_id}: {list(df.columns)}")
    date_col = [c for c in df.columns if c != series_id][0]
    values = pd.to_numeric(df[series_id].str.strip().replace({".": "", "": None}), errors="coerce")
    s = pd.Series(values.to_numpy(dtype=float), index=pd.to_datetime(df[date_col]), name=series_id)
    if s.index.has_duplicates:
        raise FetchError(f"duplicate dates in FRED {series_id}")
    return s.sort_index()


def to_market_calendar(levels: pd.Series, calendar: pd.DatetimeIndex, scale: float,
                       drop_off_calendar: bool = False) -> pd.DataFrame:
    """Place FRED levels on market days, carrying the last level forward where FRED has none.

    Returns columns: level, change (= Δlevel × scale), filled (1 if carried forward, else 0).
    Market days before the first FRED value are dropped. `scale` is 100 for yields quoted in
    percent (change in basis points) and 1 for VIX (change in points).

    `drop_off_calendar` (decision 144(2), Cboe's VIX): a level dated on a day that is not a market day (Cboe's row of
    Thanksgiving 2026-11-26, when VIX is not calculated) is dropped before placement, so it is never carried into a
    later market day as that day's level; the next market day's change is then always taken from the previous market
    day's level. FRED's series keep the earlier rule (decision 4.2's gap rule, unchanged).
    """
    valid = levels.dropna()
    if drop_off_calendar:
        valid = valid[valid.index.isin(pd.DatetimeIndex(calendar))]
    if valid.empty:
        raise FetchError(f"FRED series {levels.name} has no values")
    calendar = pd.DatetimeIndex(calendar).sort_values()
    calendar = calendar[calendar >= valid.index[0]]
    own = levels.reindex(calendar)
    filled = own.isna()
    level = valid.reindex(valid.index.union(calendar)).ffill().reindex(calendar)
    out = pd.DataFrame(
        {
            "level": level,
            "change": level.diff() * scale,
            "filled": filled.astype(int),
        },
        index=calendar,
    )
    out.index.name = "date"
    # Rounding removes float noise such as 1.0000000000000009 bp; FRED quotes to 2 decimals.
    out["change"] = out["change"].round(6)
    if np.isnan(out["level"]).any():
        raise FetchError(f"internal error: gaps left after carrying {levels.name} forward")
    return out
