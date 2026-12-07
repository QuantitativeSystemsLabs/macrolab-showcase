"""Lab 3, L3-0: the futures importer and the DXY factor series (decisions 113(2)(c), 114(1)(a), 114(2)(h), 115;
blueprint v1.1 §2.2-§2.3).

Inputs: Anvith's TradingView exports in `sources/private/raw/futures/` (git-ignored, licensed data for personal use):
`<ROOT>_adj.csv` (back-adjust on) and `<ROOT>_raw.csv` (back-adjust off), daily, settlement as close, full history,
for the 12 roots; and `DXY.csv` (`TVC:DXY`, one file). Output: `data/futures/<ROOT>.json` and `data/futures/DXY.json`
(git-ignored, built on each machine).

Per root:
1. Drop unsettled bars: every bar dated on or after the export day when the export time (the file's modification time,
   or a stated parameter) is before that session's settlement (`SETTLEMENT_NY`, approximate) (decision 115, Part D).
2. Validate the pair: the same dates, increasing, no duplicates. Adjusted prices may be zero or negative under additive
   back-adjustment; a non-positive unadjusted price is real data (CL, 2020-04-20), kept and listed, and a return whose
   denominator is not positive is left undefined (null).
3. Measure the method first (114(1)(a)): additive when adj − raw is constant between rolls, proportional when adj / raw
   is constant. "Constant" means a day-on-day change of at most `TOLERANCE` × the unadjusted price, in price units, far
   below one tick and far above the floating-point noise in the exports. Each method's change days are counted; a
   method is consistent when its change days are at most `MAX_CHANGE_SHARE` of all days (rolls are at most monthly,
   CL's 12 a year being about 5%; at least one change day is always allowed); the consistent method with fewer change days wins (additive on a tie). A pair
   consistent with neither is refused, naming dates.
4. Roll days: the days that difference (additive) or ratio (proportional) changes. Each roll: its date (the first day on
   the new contract), the gap, the old contract (by `futures_calendar.contract_for` on the old contract's last day).
5. Returns (decision 124(1)): additive r_t = Δadj_t / (raw_t − Δadj_t), Δadj_t = adj_t − adj_{t−1}, exact on every
   day: after a roll adj = new + k, so the held (new) contract's price on t−1 is adj_{t−1} − (adj_t − raw_t) =
   raw_t − Δadj_t, which equals raw_{t−1} on a non-roll day. A day whose denominator raw_t − Δadj_t is not positive is
   refused: its return is undefined (null) and the day is listed with its root and date (only with negative prices).
   Proportional r_t = adj_t / adj_{t−1} − 1 (exact).
6. The roll guard (115(2), precise form): the old contract's last day, the roll date − 1 business day, must be strictly
   before the first position day (GC, Treasuries) or on or before the last trade day (CL, 6E, 6B); ES and NQ: no guard.
   A flag is reported with its dates and the business days past the guard; the series is never changed (115(2)).
"""

from __future__ import annotations

import datetime as dt
import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import futures_calendar as fc
from .series import DATA_DIR, PROJECT_ROOT

NY = ZoneInfo("America/New_York")
RAW_DIR = PROJECT_ROOT / "sources" / "private" / "raw" / "futures"
OUT_DIR = DATA_DIR / "futures"            # decision 176(2): follows MACROLAB_DATA_DIR like every other store
# TradingView's export columns: to confirm on Anvith's first export (decision 115 C1/D1).
COLUMNS = {"date": "time", "open": "open", "high": "high", "low": "low", "close": "close"}
COLUMNS_CONFIRMED = "2026-11-25: time,open,high,low,close; ISO dates (YYYY-MM-DD); confirmed on Anvith's 25 exports"
TOLERANCE = 1e-7                 # of the unadjusted price: a "constant" difference or ratio (method measurement)
MAX_CHANGE_SHARE = 0.10          # a method is consistent when at most this share of days are change days
# Approximate daily settlement times, New York (114(1)(d)); a bar of the export day is dropped when the export came
# earlier. DXY: TradingView's session end.
SETTLEMENT_NY = {"ES": dt.time(16, 0), "NQ": dt.time(16, 0), "CL": dt.time(14, 30), "GC": dt.time(13, 30),
                 "6E": dt.time(14, 0), "6B": dt.time(14, 0), "ZT": dt.time(15, 0), "ZF": dt.time(15, 0),
                 "ZN": dt.time(15, 0), "TN": dt.time(15, 0), "ZB": dt.time(15, 0), "UB": dt.time(15, 0),
                 "DXY": dt.time(17, 0)}
# A settlement price is published some time after the settlement period: a bar exported less than this margin after the
# settlement time is still treated as unsettled (GC was exported 3 minutes after its 13:30 settlement on 25 Nov 2026).
PUBLICATION_MARGIN = dt.timedelta(minutes=60)
# 142(2): the store is due once the week's last session has settled: the latest settlement (DXY 17:00) + the margin.
EXPORT_PUBLICATION = (dt.datetime.combine(dt.date(2000, 1, 1), max(SETTLEMENT_NY.values())) + PUBLICATION_MARGIN).time()
EXPORT_GRACE_TIME = dt.time(9, 0)            # due until 09:00 New York on the first business day after E
DUE_TEXT = ("Weekly export due: the {e} settlement is available; the store ends {last}. Export after the close "
            "(back-adjust on and off), put the files in the inbox and run import-futures.")
OVERDUE_TEXT = "Weekly export overdue since {e}: the store ends {last} ({k} business day{s} overdue)."   # 143(1)
POINTER_TEXT = " (the weekly export is due: see the export line at the top)"
_LAST_CACHE: dict[str, tuple[float, str]] = {}
ADDITIVE_NOTE = ("additive back-adjustment: r_t = Δadj_t / (raw_t − Δadj_t), the held contract's own return on every "
                 "day, roll days included (decision 124(1))")


class ImportError_(ValueError):
    """A file or pair is not usable; nothing is written."""


def read_csv(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    missing = [c for c in (COLUMNS["date"], COLUMNS["close"]) if c not in df.columns]
    if missing:
        raise ImportError_(f"{path.name}: missing column(s) {', '.join(missing)} (columns: {', '.join(df.columns)})")
    try:
        dates = pd.to_datetime(df[COLUMNS["date"]], format="%Y-%m-%d")
    except (ValueError, TypeError) as exc:
        raise ImportError_(f"{path.name}: dates are not YYYY-MM-DD ({exc})") from None
    out = pd.DataFrame({"close": pd.to_numeric(df[COLUMNS["close"]], errors="coerce").to_numpy()},
                       index=list(dates.dt.date))
    if out["close"].isna().any():
        raise ImportError_(f"{path.name}: non-numeric close on {out.index[out['close'].isna()][0]}")
    if out.index.has_duplicates:
        raise ImportError_(f"{path.name}: duplicate date {out.index[out.index.duplicated()][0]}")
    if not out.index.is_monotonic_increasing:
        raise ImportError_(f"{path.name}: dates are not increasing")
    return out


def export_time(*paths: Path) -> dt.datetime:
    """The export time: the earliest modification time of the files, New York."""
    return min(dt.datetime.fromtimestamp(Path(p).stat().st_mtime, NY) for p in paths)


def drop_unsettled(df: pd.DataFrame, key: str, exported: dt.datetime) -> tuple[pd.DataFrame, list[dt.date]]:
    """Bars dated on or after the export day are dropped when the export came before that session's settlement plus the
    publication margin (decision 115, Part D)."""
    ex = exported.astimezone(NY)
    settled = dt.datetime.combine(ex.date(), SETTLEMENT_NY[key], NY) + PUBLICATION_MARGIN
    if ex >= settled:
        cut = [d for d in df.index if d > ex.date()]
    else:
        cut = [d for d in df.index if d >= ex.date()]
    return df.drop(index=cut), cut


def _changes(adj: np.ndarray, raw: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Boolean change-day arrays (index t >= 1) for additive and proportional; tolerance in price units."""
    tol = TOLERANCE * np.abs(raw[1:])
    d = adj - raw
    add = np.abs(d[1:] - d[:-1]) > tol
    with np.errstate(divide="ignore", invalid="ignore"):
        q = adj / raw
        prop = np.abs(adj[1:] - q[:-1] * raw[1:]) > tol
    return add, prop


@dataclass
class Imported:
    root: str
    method: str
    dates: list[dt.date]
    returns: list[float]                       # from the second date
    raw: list[float]
    adj: list[float]
    rolls: list[dict] = field(default_factory=list)
    flags: list[dict] = field(default_factory=list)
    dropped_unsettled: list[dt.date] = field(default_factory=list)
    changes: dict = field(default_factory=dict)
    skipped_months: list[str] = field(default_factory=list)
    non_positive: list[str] = field(default_factory=list)       # dates of non-positive unadjusted prices
    refused: list[dict] = field(default_factory=list)           # additive days with raw_t − Δadj_t ≤ 0 (124(1))

    def report(self) -> dict:
        r = np.asarray([np.nan if x is None else x for x in self.returns], float)
        k = int(np.nanargmax(np.abs(r))) if np.isfinite(r).any() else 0
        return {"root": self.root, "method": self.method, "first_date": self.dates[0].isoformat(),
                "last_date": self.dates[-1].isoformat(), "bars": len(self.dates), "rolls": len(self.rolls),
                "change_days": self.changes, "guard_flags": self.flags,
                "largest_abs_return": {"date": self.dates[k + 1].isoformat(), "return": float(r[k])} if len(r) else None,
                "return_note": ADDITIVE_NOTE if self.method == "additive" else None,
                "refused_days": self.refused,
                "dropped_unsettled": [d.isoformat() for d in self.dropped_unsettled],
                "skipped_months": self.skipped_months, "non_positive_prices": self.non_positive,
                "undefined_returns": int(np.isnan(r).sum()), "calendar_note": fc.CALENDAR_NOTE}


def measure(adj: np.ndarray, raw: np.ndarray, dates: list[dt.date]) -> tuple[str, np.ndarray, dict]:
    """The method (additive or proportional) and its change days (114(1)(a))."""
    add, prop = _changes(adj, raw)
    n = len(add)
    counts = {"additive": int(add.sum()), "proportional": int(prop.sum())}
    allowed = max(MAX_CHANGE_SHARE * n, 1)                 # at least one roll, however short the series
    ok = {m: c <= allowed for m, c in counts.items()}
    if not ok["additive"] and not ok["proportional"]:
        bad = [dates[i + 1].isoformat() for i in np.flatnonzero(add & prop)[:5]]
        raise ImportError_(f"consistent with neither method: additive changes on {counts['additive']} of {n} days, "
                           f"proportional on {counts['proportional']}; for example {', '.join(bad)}")
    method = "additive" if ok["additive"] and (not ok["proportional"] or counts["additive"] <= counts["proportional"]) \
        else "proportional"
    return method, (add if method == "additive" else prop), counts


def import_pair(root: str, adj_df: pd.DataFrame, raw_df: pd.DataFrame, exported: dt.datetime | None = None) -> Imported:
    """One root's pair -> method, rolls, returns, guard flags. Raises ImportError_ when the pair is not usable."""
    root = fc.family(root)
    dropped: list[dt.date] = []
    if exported is not None:
        adj_df, d1 = drop_unsettled(adj_df, root, exported)
        raw_df, d2 = drop_unsettled(raw_df, root, exported)
        dropped = sorted(set(d1) | set(d2))
    if list(adj_df.index) != list(raw_df.index):
        diff = sorted(set(adj_df.index) ^ set(raw_df.index))
        raise ImportError_(f"{root}: the two files have different dates (for example {diff[0] if diff else '?'})")
    if len(adj_df) < 3:
        raise ImportError_(f"{root}: fewer than 3 bars")
    raw = raw_df["close"].to_numpy(float)
    adj = adj_df["close"].to_numpy(float)
    dates = list(adj_df.index)
    # A non-positive unadjusted settlement is real data (CL settled at about −37.63 on 2020-04-20): kept as published,
    # listed in the report; a return whose denominator is not positive is undefined (null), never computed.
    nonpos = [dates[i].isoformat() for i in np.flatnonzero(raw <= 0)]
    method, change, counts = measure(adj, raw, dates)
    refused: list[dict] = []
    with np.errstate(divide="ignore", invalid="ignore"):
        if method == "additive":
            dadj = adj[1:] - adj[:-1]
            den = raw[1:] - dadj                  # the held contract's price on t−1 (124(1))
            rets = dadj / den
            for i in np.flatnonzero(den <= 0):
                refused.append({"root": root, "date": dates[i + 1].isoformat(), "denominator": float(den[i]),
                                "reason": "raw_t − Δadj_t is not positive; return undefined (decision 124(1))"})
            rets[den <= 0] = np.nan
        else:
            rets = adj[1:] / adj[:-1] - 1
            rets[(adj[:-1] <= 0) | (raw[:-1] <= 0)] = np.nan
    out = Imported(root=root, method=method, dates=dates, returns=[None if np.isnan(x) else float(x) for x in rets],
                   raw=raw.tolist(), adj=adj.tolist(), dropped_unsettled=dropped, changes=counts,
                   non_positive=nonpos, refused=refused)
    olds = []
    for i in np.flatnonzero(change):
        t = i + 1
        roll_day = dates[t]
        if method == "additive":
            gap = float((adj[t] - raw[t]) - (adj[t - 1] - raw[t - 1]))
        else:
            gap = float(adj[t] / raw[t] - adj[t - 1] / raw[t - 1])
        last_held = fc.shift(roll_day, -1)
        oy, om = fc.contract_for(root, last_held)
        olds.append((oy, om))
        roll = {"date": roll_day.isoformat(), "old_contract": f"{oy}-{om:02d}", "old_last_day": last_held.isoformat(),
                "gap": gap}
        g = fc.guard_date(root, oy, om)
        if g is not None:
            kind, gd = g
            roll["guard"] = {"kind": kind, "date": gd.isoformat()}
            if not fc.guard_ok(kind, gd, last_held):
                out.flags.append({"roll_date": roll_day.isoformat(), "old_contract": f"{oy}-{om:02d}",
                                  "old_last_day": last_held.isoformat(), "guard_kind": kind,
                                  "guard_date": gd.isoformat(), "days_past": fc.days_past(gd, last_held, kind)})
        out.rolls.append(roll)
    months = fc.contract_months(root)
    for (y1, m1), (y2, m2) in zip(olds, olds[1:]):          # a contract month the series never held
        ny, nm = fc.previous_contract(root, y2, m2)
        if (ny, nm) != (y1, m1) and (y1, m1) < (ny, nm):
            out.skipped_months.append(f"{ny}-{nm:02d}")
    return out


# ---------------------------------------------------------------------------
# Incremental import (decision 125(8)): a short export merged exactly onto the stored history
# ---------------------------------------------------------------------------
MIN_OVERLAP = 20                 # business days the new file must share with the store
PREV_DIR = OUT_DIR / "_prev"     # one generation of the previous files (git-ignored with data/futures/)


class MergeRefused(ImportError_):
    """The new file cannot be merged onto the store; nothing is written (125(8))."""


def load_stored(key: str, out_dir: Path = OUT_DIR) -> dict | None:
    p = Path(out_dir) / f"{key}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def is_incremental(stored: dict | None, first_new: dt.date) -> bool:
    """Full or incremental, chosen by the file: incremental when a store exists and the file starts after its first
    date (125(8))."""
    return stored is not None and first_new > dt.date.fromisoformat(stored["dates"][0])


ROLL_LEAD = 5                    # business days before the latest stored roll the new file must start (126(2))
IDENTICAL_MSG = ("the two files are identical: back-adjust was probably off (or on) for both exports; export one with "
                 "back-adjust on and one with it off")


def export_from(stored: dict) -> dt.date:
    """The latest first date a new file may have (126(2)): min(latest stored roll − 5 business days, stored last date −
    20 business days); a series with no stored roll (DXY) uses the second alone."""
    last = dt.date.fromisoformat(stored["dates"][-1])
    d = fc.shift(last, -MIN_OVERLAP)
    if stored.get("rolls"):
        d = min(d, fc.shift(dt.date.fromisoformat(stored["rolls"][-1]["date"]), -ROLL_LEAD))
    return d


def check_includes_last_roll(root: str, stored: dict, first: dt.date) -> None:
    """126(2): an incremental file must start on or before the latest stored roll − 5 business days, so the overlap
    holds a roll (adj and raw differ on it, and c is checked across it). A root with no stored roll: MIN_OVERLAP alone."""
    if not stored.get("rolls"):
        return
    r = dt.date.fromisoformat(stored["rolls"][-1]["date"])
    limit = fc.shift(r, -ROLL_LEAD)
    if first > limit:
        raise MergeRefused(f"{root}: the new file starts {first.isoformat()}, after the latest stored roll "
                           f"{r.isoformat()} − {ROLL_LEAD} business days ({limit.isoformat()}): the overlap must include "
                           f"that roll; export from on or before {export_from(stored).isoformat()}")


def _overlap(key: str, s_dates: list[dt.date], new_dates: list[dt.date], stored: dict | None = None) -> tuple[int, int]:
    """Index of the new file's first date in the store and the overlap length; refuses no overlap, a gap and dates
    that differ on the overlap."""
    first, last = new_dates[0], s_dates[-1]
    start = export_from(stored) if stored else fc.shift(last, -MIN_OVERLAP)
    if first > last:
        raise MergeRefused(f"{key}: no overlap: the new file starts {first.isoformat()}, after the stored last date "
                           f"{last.isoformat()} (a gap); export a window starting on or before "
                           f"{start.isoformat()}")
    try:
        i = s_dates.index(first)
    except ValueError:
        raise MergeRefused(f"{key}: the new file's first date {first.isoformat()} is not a stored date") from None
    stored_part = s_dates[i:]
    new_part = new_dates[:len(stored_part)]
    if new_part != stored_part:
        bad = next((a for a, b in zip(stored_part, new_part) if a != b), stored_part[len(new_part)] if
                   len(new_part) < len(stored_part) else first)
        raise MergeRefused(f"{key}: the dates differ from the store on the overlap, first at {bad.isoformat()}")
    n = len(stored_part)
    if n < MIN_OVERLAP:
        raise MergeRefused(f"{key}: overlap of {n} business days from {first.isoformat()}, fewer than {MIN_OVERLAP}; "
                           f"export a window starting on or before {start.isoformat()}")
    return i, n


def merge_pair(root: str, stored: dict, adj_df: pd.DataFrame, raw_df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """The stored history and a short export -> the merged adj and raw frames (125(8)). On the overlap the new raw must
    equal the stored raw and adj_new − adj_stored must be one constant c (the roll gaps since the store's last date);
    the merged adj is adj_stored + c before the new file, the new file's own from its first date. Raises MergeRefused."""
    root = fc.family(root)
    if stored.get("method") != "additive":
        raise MergeRefused(f"{root}: the stored method is {stored.get('method')!r}; only additive histories are merged "
                           "(proportional merging is not built): import a full-history export instead")
    if list(adj_df.index) != list(raw_df.index):
        diff = sorted(set(adj_df.index) ^ set(raw_df.index))
        raise MergeRefused(f"{root}: the two files have different dates (for example {diff[0] if diff else '?'})")
    s_dates = [dt.date.fromisoformat(d) for d in stored["dates"]]
    s_raw, s_adj = np.asarray(stored["raw"], float), np.asarray(stored["adj"], float)
    new_dates = list(raw_df.index)
    i, n = _overlap(root, s_dates, new_dates, stored)
    check_includes_last_roll(root, stored, new_dates[0])
    n_raw, n_adj = raw_df["close"].to_numpy(float), adj_df["close"].to_numpy(float)
    tol = TOLERANCE * np.abs(s_raw[i:i + n])
    bad = np.flatnonzero(np.abs(n_raw[:n] - s_raw[i:i + n]) > tol)
    if len(bad):
        d = s_dates[i + bad[0]]
        raise MergeRefused(f"{root}: the new unadjusted settlement differs from the store on {d.isoformat()} "
                           f"({n_raw[bad[0]]} against {s_raw[i + bad[0]]})")
    diff = n_adj[:n] - s_adj[i:i + n]
    c = float(diff[0])
    bad = np.flatnonzero(np.abs(diff - c) > tol)
    if len(bad):
        d = s_dates[i + bad[0]]
        raise MergeRefused(f"{root}: adj_new − adj_stored is not constant on the overlap: {diff[bad[0]]:.10g} on "
                           f"{d.isoformat()} against {c:.10g} on {s_dates[i].isoformat()}")
    dates = s_dates[:i] + new_dates
    raw = np.concatenate([s_raw[:i], n_raw])
    adj = np.concatenate([s_adj[:i] + c, n_adj])
    info = {"mode": "incremental", "overlap_from": s_dates[i].isoformat(), "overlap_days": n, "offset_c": c,
            "rows_added": len(new_dates) - n}
    return (pd.DataFrame({"close": adj}, index=dates), pd.DataFrame({"close": raw}, index=dates), info)


def dxy_exported(stored: dict) -> pd.DataFrame:
    """DXY's rows as exported (147(b)): `all_dates`/`all_close` (every TradingView row, non-CME days included), or, for a
    file written before 147, `dates`/`close` (which then still held every row)."""
    d, c = (stored["all_dates"], stored["all_close"]) if "all_dates" in stored else (stored["dates"], stored["close"])
    return pd.DataFrame({"close": np.asarray(c, float)}, index=[dt.date.fromisoformat(x) for x in d])


def merge_dxy(stored: dict, df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """DXY: the same merge without the adj rule: close_new = close_stored on the overlap (125(8)), compared with the rows
    as exported (147(b): the stored non-CME rows included). Returns every exported row; the CME filter comes after."""
    ex = dxy_exported(stored)
    s_dates = list(ex.index)
    s_close = ex["close"].to_numpy(float)
    new_dates = list(df.index)
    i, n = _overlap("DXY", s_dates, new_dates)
    px = df["close"].to_numpy(float)
    bad = np.flatnonzero(np.abs(px[:n] - s_close[i:i + n]) > TOLERANCE * np.abs(s_close[i:i + n]))
    if len(bad):
        d = s_dates[i + bad[0]]
        raise MergeRefused(f"DXY: the new close differs from the store on {d.isoformat()} "
                           f"({px[bad[0]]} against {s_close[i + bad[0]]})")
    dates = s_dates[:i] + new_dates
    close = np.concatenate([s_close[:i], px])
    return (pd.DataFrame({"close": close}, index=dates),
            {"mode": "incremental", "overlap_from": s_dates[i].isoformat(), "overlap_days": n,
             "rows_added": len(new_dates) - n})


def import_root(root: str, adj_df: pd.DataFrame, raw_df: pd.DataFrame, stored: dict | None,
                exported: dt.datetime | None = None) -> tuple[Imported, dict]:
    """One root, full or incremental by the file (125(8)): unsettled bars dropped from the new file first, then the merge
    (incremental) and `import_pair` on the whole pair either way. Returns the import and the mode block."""
    root = fc.family(root)
    dropped: list[dt.date] = []
    if exported is not None:
        adj_df, d1 = drop_unsettled(adj_df, root, exported)
        raw_df, d2 = drop_unsettled(raw_df, root, exported)
        dropped = sorted(set(d1) | set(d2))
    if not len(raw_df):
        raise ImportError_(f"{root}: no settled bar in the new file")
    if adj_df.index.equals(raw_df.index) and (adj_df["close"].to_numpy() == raw_df["close"].to_numpy()).all():
        raise ImportError_(f"{root}: {IDENTICAL_MSG}")                                   # 126(2): always refused
    new_first = raw_df.index[0]
    if is_incremental(stored, new_first):
        adj_df, raw_df, info = merge_pair(root, stored, adj_df, raw_df)
    else:
        info = {"mode": "full", "overlap_days": None}
        if stored is not None and raw_df.index[-1] < dt.date.fromisoformat(stored["dates"][-1]):
            raise ImportError_(f"{root}: a full export ending {raw_df.index[-1].isoformat()} is older than the store "
                               f"(last date {stored['dates'][-1]}); nothing written")
    imp = import_pair(root, adj_df, raw_df)
    imp.dropped_unsettled = dropped
    info["first_date"], info["last_date"] = imp.dates[0].isoformat(), imp.dates[-1].isoformat()
    info["new_file_first_date"] = new_first.isoformat()
    if stored is not None:
        old_last = stored["dates"][-1]
        info["previous_last_date"] = old_last
        info.setdefault("rows_added", sum(d.isoformat() > old_last for d in imp.dates))
        info["new_rolls"] = [r["date"] for r in imp.rolls if r["date"] > old_last]
    else:
        info["rows_added"], info["new_rolls"] = len(imp.dates), [r["date"] for r in imp.rolls]
    return imp, info


def import_dxy_file(df: pd.DataFrame, stored: dict | None, exported: dt.datetime | None = None,
                    cme: "CmeDays | None" = None) -> tuple[dict, dict]:
    """DXY, full or incremental by the file; then the CME-day filter (147(b)) on every exported row."""
    dropped: list[dt.date] = []
    if exported is not None:
        df, dropped = drop_unsettled(df, "DXY", exported)
    new_first = df.index[0]
    if is_incremental(stored, new_first):
        df, info = merge_dxy(stored, df)
    else:
        info = {"mode": "full", "overlap_days": None}
        last = dxy_exported(stored).index[-1] if stored is not None else None
        if last is not None and df.index[-1] < last:
            raise ImportError_(f"DXY: a full export ending {df.index[-1].isoformat()} is older than the store "
                               f"(last date {last.isoformat()}); nothing written")
    dx = import_dxy(df, cme=cme)
    dx["dropped_unsettled"] = [d.isoformat() for d in dropped]
    info["first_date"], info["last_date"] = dx["dates"][0], dx["dates"][-1]
    info["new_file_first_date"] = new_first.isoformat()
    if stored is not None:
        info["previous_last_date"] = stored["dates"][-1]
        info.setdefault("rows_added", sum(d > stored["dates"][-1] for d in dx["dates"]))
    else:
        info["rows_added"] = len(dx["dates"])
    info["new_rolls"] = []
    info["dropped_non_cme"] = len(dx["dropped_non_cme"])
    return dx, info


# ---------------------------------------------------------------------------
# Decision 147(b): DXY on CME trading days only
# ---------------------------------------------------------------------------
# "CME trading days" are the dates the 12 futures families actually hold (their stored dates, plus those of the same
# run's imports), not futures_calendar's business days: CME trades on Columbus Day, Veterans Day and some Good Fridays,
# which that calendar counts as holidays (ES, ZN and 6E hold 2025-10-13, 2025-11-11 and 2026-04-03), so filtering on it
# would drop DXY on days every family has and widen the mismatch it is meant to remove. A DXY date is kept when a family
# holds it; before the first family date (no futures to align with) every DXY row is kept; after the last family date
# (a DXY export newer than the futures store) a futures_calendar business day is kept, and the next DXY import filters
# again from the rows as exported (`all_dates`/`all_close`).
DXY_CME_NOTE = ("DXY rows on days no CME futures family holds (for example US Thanksgiving) are dropped before returns "
                "are computed, so the next return runs from the previous CME trading day (decision 147(b)); the dropped "
                "closes are listed in dropped_non_cme")


@dataclass
class CmeDays:
    days: frozenset
    first: dt.date | None
    last: dt.date | None

    def keeps(self, d: dt.date) -> bool:
        if self.first is None or d < self.first:
            return True
        if d > self.last:
            return fc.is_business_day(d)
        return d in self.days


def cme_days(out_dir: Path = OUT_DIR, extra: dict[str, list[dt.date]] | None = None) -> CmeDays:
    """The union of the 12 families' dates (147(b)): the stored files in `out_dir`, a family in `extra` (this run's
    import) replacing its stored dates."""
    sets = {}
    for root in fc.ROOTS:
        if extra and root in extra:
            sets[root] = set(extra[root])
            continue
        j = load_stored(root, out_dir)
        if j is not None:
            sets[root] = {dt.date.fromisoformat(d) for d in j["dates"]}
    days = frozenset().union(*sets.values()) if sets else frozenset()
    return CmeDays(days, min(days) if days else None, max(days) if days else None)


def import_dxy(df: pd.DataFrame, exported: dt.datetime | None = None, cme: CmeDays | None = None) -> dict:
    """DXY (`TVC:DXY`): one series, no rolls; r_t = DXY_t / DXY_{t−1} − 1 (114(2)(h)) over CME trading days only
    (147(b)); every exported row kept as `all_dates`/`all_close`, the dropped ones listed in `dropped_non_cme`."""
    dropped: list[dt.date] = []
    if exported is not None:
        df, dropped = drop_unsettled(df, "DXY", exported)
    px_all = df["close"].to_numpy(float)
    if (px_all <= 0).any():
        raise ImportError_("DXY: a non-positive value")
    keep = np.array([True if cme is None else cme.keeps(d) for d in df.index], dtype=bool)
    kept = df[keep]
    px = kept["close"].to_numpy(float)
    rets = px[1:] / px[:-1] - 1
    out = {"key": "DXY", "symbol": "TVC:DXY", "dates": [d.isoformat() for d in kept.index], "close": px.tolist(),
           "returns": rets.tolist(), "dropped_unsettled": [d.isoformat() for d in dropped],
           "dropped_non_cme": [{"date": d.isoformat(), "close": float(c)} for d, c in df[~keep]["close"].items()],
           "all_dates": [d.isoformat() for d in df.index], "all_close": px_all.tolist(),
           "note": "factor series: TradingView's series of the ICE US Dollar Index (decision 114(2)(h))"}
    if cme is not None:
        out["cme_rule"] = DXY_CME_NOTE
    return out


def rebuild_dxy(out_dir: Path = OUT_DIR, write: bool = True) -> dict:
    """147(b), once for the stored history: DXY's returns rebuilt from its stored closes on CME trading days; no download.
    The previous file is copied to `_prev/`. Returns the before and after counts."""
    from .update import write_files
    out_dir = Path(out_dir)
    stored = load_stored("DXY", out_dir)
    if stored is None:
        raise ImportError_("DXY: nothing stored to rebuild")
    dx = import_dxy(dxy_exported(stored), cme=cme_days(out_dir))
    dx["dropped_unsettled"] = stored.get("dropped_unsettled", [])
    if write:
        path = out_dir / "DXY.json"
        prev = out_dir / "_prev"
        prev.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, prev / path.name)
        write_files([(path, json.dumps(dx).encode("utf-8"))])
    return {"rows_before": len(stored["dates"]), "rows_after": len(dx["dates"]),
            "dropped_non_cme": dx["dropped_non_cme"], "new": dx}


def to_json(imp: Imported) -> dict:
    return {"root": imp.root, "family_of": [k for k, v in fc.MICRO.items() if v == imp.root],
            "method": imp.method, "dates": [d.isoformat() for d in imp.dates], "raw": imp.raw, "adj": imp.adj,
            "returns": imp.returns, "rolls": imp.rolls, "report": imp.report(),
            "source": "TradingView export by Anvith (back-adjust on and off, settlement as close); personal use",
            "columns": COLUMNS_CONFIRMED}


def import_files(pairs: dict[str, tuple[Path, Path]], dxy: Path | None, out_dir: Path = OUT_DIR,
                 exported: dt.datetime | None = None, write: bool = True,
                 frames: dict[str, tuple[pd.DataFrame, pd.DataFrame]] | None = None) -> dict[str, dict]:
    """Each root's (adj, raw) files and DXY, full or incremental by the file (125(8)). A refused root is reported with
    its reason and nothing is written for it; the others proceed. Before a file is replaced, the previous one is copied
    to `_prev/` (one generation). Returns the reports, each with its `mode` block. `frames` may hold already-read frames
    (the inbox reads them to tell adj from raw)."""
    from .update import write_files
    out_dir = Path(out_dir)
    reports, items, run_dates = {}, [], {}
    for root, (a, r) in pairs.items():
        try:
            adj_df, raw_df = frames[root] if frames and root in frames else (read_csv(a), read_csv(r))
            imp, info = import_root(root, adj_df, raw_df, load_stored(root, out_dir), exported or export_time(a, r))
        except ImportError_ as exc:
            reports[root] = {"root": root, "refused": str(exc), "files": [Path(a).name, Path(r).name]}
            continue
        reports[root] = {**imp.report(), "mode": info}
        run_dates[root] = list(imp.dates)
        items.append((out_dir / f"{root}.json", json.dumps(to_json(imp)).encode("utf-8")))
    if dxy is not None:
        try:
            dx, info = import_dxy_file(read_csv(dxy), load_stored("DXY", out_dir), exported or export_time(dxy),
                                       cme=cme_days(out_dir, run_dates))                      # 147(b)
            reports["DXY"] = {"key": "DXY", "first_date": dx["dates"][0], "last_date": dx["dates"][-1],
                              "bars": len(dx["dates"]), "dropped_unsettled": dx["dropped_unsettled"],
                              "dropped_non_cme": [x["date"] for x in dx["dropped_non_cme"]], "mode": info}
            items.append((out_dir / "DXY.json", json.dumps(dx).encode("utf-8")))
        except ImportError_ as exc:
            reports["DXY"] = {"key": "DXY", "refused": str(exc), "files": [Path(dxy).name]}
    if write and items:
        out_dir.mkdir(parents=True, exist_ok=True)
        prev = out_dir / "_prev"
        for path, _ in items:
            if path.exists():
                prev.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, prev / path.name)
        write_files(items)
    return reports


# ---------------------------------------------------------------------------
# The inbox and the weekly routine (decision 125, Part B)
# ---------------------------------------------------------------------------
INBOX = RAW_DIR / "inbox"            # Anvith's weekly exports (git-ignored with sources/private/raw/)
MERGED_DIR = RAW_DIR / "merged"      # processed files, by export day
LAST_LOG = PROJECT_ROOT / "logs" / "futures_import_last.json"
# The name rule (decision 131(11); Anvith, 27 Nov 2026). Confirmed, the pattern in use: `<ROOT>_adj.csv`,
# `<ROOT>_raw.csv` and `DXY.csv`, the side taken from the name (confirmed on the export of 27 Nov 2026, e.g.
# `ES_adj.csv`). Fallback, untested on a real file: TradingView's default names, the ticker token of a continuous
# contract ("ES1!", "6E1!", e.g. "CME_MINI_ES1!, 1D.csv") or "DXY" (TVC:DXY), the side then found from the data.
NAME_RULE = ("confirmed 27 Nov 2026 (decision 131(11)): <ROOT>_adj.csv / <ROOT>_raw.csv / DXY.csv, e.g. ES_adj.csv; "
             "fallback, untested on a real file: the token <ROOT>1! (continuous contract) or DXY in the file name")
_TOKEN = re.compile(r"(?<![A-Z0-9])([0-9A-Z]{1,3})1!")
_DXY = re.compile(r"(?<![A-Z0-9])DXY(?![A-Z0-9])")
_TODAY = re.compile(r"^([0-9A-Z]{1,3})_(adj|raw)\.csv$", re.I)


def classify_name(name: str) -> tuple[str, str | None] | None:
    """A file name -> (root or "DXY", side "adj" / "raw" when the name says, else None); None when unrecognised."""
    m = _TODAY.match(name)
    if m and m.group(1).upper() in fc.ROOTS:
        return m.group(1).upper(), m.group(2).lower()
    if name.upper() == "DXY.CSV":
        return "DXY", None
    if not name.lower().endswith(".csv"):
        return None
    roots = {t for t in _TOKEN.findall(name.upper()) if t in fc.ROOTS}
    if len(roots) == 1 and not _DXY.search(name.upper()):
        return roots.pop(), None
    if not roots and _DXY.search(name.upper()) and "1!" not in name:
        return "DXY", None
    return None


class Undecided(ImportError_):
    """The data check cannot tell the sides apart (no store, both files match, neither matches); 147(a)."""


def identify_sides(root: str, frames: dict[Path, pd.DataFrame], stored: dict | None) -> tuple[Path, Path, str]:
    """Of a root's two files, which is adjusted and which unadjusted, from the data (125(8), Part B): the unadjusted one
    equals the stored raw on the overlap; the other must differ from the stored adj by one constant there. Returns
    (adj path, raw path, note). Raises ImportError_ with the reason (`Undecided` when the data cannot decide)."""
    (p1, f1), (p2, f2) = frames.items()
    if f1.index.equals(f2.index) and (f1["close"].to_numpy() == f2["close"].to_numpy()).all():
        raise ImportError_(f"{root}: {IDENTICAL_MSG}")                                   # 126(2): always refused
    if stored is None:
        raise Undecided(f"{root}: no stored history to tell the adjusted file from the unadjusted one: for a first "
                        f"import name them {root}_adj.csv and {root}_raw.csv")
    s = pd.DataFrame({"raw": stored["raw"], "adj": stored["adj"]},
                     index=[dt.date.fromisoformat(d) for d in stored["dates"]])

    def matches(f: pd.DataFrame, col: str, constant: bool) -> bool:
        common = f.index.intersection(s.index)
        if not len(common):
            return False
        d = f.loc[common, "close"].to_numpy(float) - s.loc[common, col].to_numpy(float)
        tol = TOLERANCE * np.abs(s.loc[common, "raw"].to_numpy(float))
        return bool((np.abs(d - (d[0] if constant else 0.0)) <= tol).all())

    m1, m2 = matches(f1, "raw", False), matches(f2, "raw", False)
    if m1 and m2:
        raise Undecided(f"{root}: both files equal the stored unadjusted settlements on the overlap, yet differ: "
                        "cannot tell which is adjusted")
    if not (m1 or m2):
        raise Undecided(f"{root}: neither file equals the stored unadjusted settlements on the overlap")
    (pa, fa), (pr, _) = ((p2, f2), (p1, f1)) if m1 else ((p1, f1), (p2, f2))
    if stored.get("method") == "additive" and not matches(fa, "adj", True):
        raise Undecided(f"{root}: {pa.name} is not the stored adjusted series plus one constant on the overlap")
    return pa, pr, f"unadjusted = {pr.name} (equals the stored raw on the overlap)"


SWAPPED_NOTE = "{root}: names swapped; sides taken from the data (`{raw}` matches the stored adjusted series)"
NAMES_CHECKED = "sides from the file names, confirmed by the data"
NAMES_UNCHECKED = "sides from the file names; the data check could not decide ({why})"


def named_sides(root: str, a: Path, r: Path, stored: dict | None) -> tuple[Path, Path, str, dict | None]:
    """147(a): a pair named by side (`<ROOT>_adj.csv` / `<ROOT>_raw.csv`) is still checked against the store. Names agree
    with the data: as named. Names contradict it: the sides from the data, with the swapped-names note. The data cannot
    decide (no store, both match, neither matches): as named, with the reason. Returns (adj path, raw path, note,
    frames {adj, raw} already read, or None). The files keep their names (never renamed)."""
    fa, fr = read_csv(a), read_csv(r)
    if stored is None:
        return a, r, NAMES_UNCHECKED.format(why="no store to check against"), {"adj": fa, "raw": fr}
    try:
        pa, pr, _ = identify_sides(root, {a: fa, r: fr}, stored)
    except Undecided as exc:
        why = str(exc).split(": ", 1)[-1]
        return a, r, NAMES_UNCHECKED.format(why=why), {"adj": fa, "raw": fr}
    if pa == a:
        return a, r, NAMES_CHECKED, {"adj": fa, "raw": fr}
    return r, a, SWAPPED_NOTE.format(root=root, raw=r.name), {"adj": fr, "raw": fa}


def export_day(paths: list[Path]) -> dt.date:
    return export_time(*paths).date()


NEXT_EXPORT_HEAD = ("Next export: daily, settlement as close; back-adjust on and off for each root; DXY once; each "
                    "window starting on or before the date below (126(2)):")


def next_export_lines(out_dir: Path = OUT_DIR) -> list[str]:
    """The reminder printed after every run (126(2), A2): per root and DXY the latest start date (`export_from`), then
    the earliest of them as one window for every file."""
    lines, starts = [NEXT_EXPORT_HEAD], []
    for k in list(fc.ROOTS) + ["DXY"]:
        j = load_stored(k, out_dir)
        if j is None:
            lines.append(f"  {k}: no store yet: a full-history export")
            continue
        d = export_from(j)
        starts.append(d)
        why = (f"latest stored roll {j['rolls'][-1]['date']} − {ROLL_LEAD}" if j.get("rolls") else "no stored roll")
        lines.append(f"  {k}: export from on or before {d.isoformat()} ({why}; stored to {j['dates'][-1]})")
    if starts:
        lines.append(f"One window for every file: start on or before {min(starts).isoformat()}.")
    return lines


def summary(reports: dict[str, dict], refused_files: list[dict], out_dir: Path = OUT_DIR, source: str = "") -> dict:
    """One summary per run (125(8), B3): per root the mode, the new last date, rows added, new rolls or the refusal."""
    rows = {}
    for k, r in reports.items():
        if "missing" in r:
            rows[k] = {"status": "missing", "files": r["missing"]}
        elif "refused" in r:
            rows[k] = {"status": "refused", "reason": r["refused"], "files": r.get("files", [])}
        else:
            m = r["mode"]
            rows[k] = {"status": "ok", "mode": m["mode"], "last_date": r["last_date"],
                       "rows_added": m.get("rows_added"), "new_rolls": m.get("new_rolls", []),
                       "new_file_first_date": m.get("new_file_first_date"), "overlap_days": m.get("overlap_days")}
            if "note" in r:
                rows[k]["note"] = r["note"]
    return {"source": source, "roots": rows, "refused_files": refused_files, "next_export": next_export_lines(out_dir)}


def summary_lines(s: dict) -> list[str]:
    out = [f"Source: {s['source']}"] if s.get("source") else []
    for k, r in s["roots"].items():
        if r["status"] == "ok":
            over = (f", overlap {r['overlap_days']} trading days" if r.get("overlap_days") is not None else "")
            out.append(f"  {k}: {r['mode']}, new file from {r.get('new_file_first_date')}{over}, last date "
                       f"{r['last_date']}, rows added {r['rows_added']}, new rolls "
                       f"{', '.join(r['new_rolls']) or 'none'}" + (f" ({r['note']})" if r.get("note") else ""))
        elif r["status"] == "refused":
            out.append(f"  {k}: refused: {r['reason']}")
        else:
            out.append(f"  {k}: missing {', '.join(r['files'])}")
    out += [f"  file refused: {x['file']}: {x['reason']}" for x in s["refused_files"]]
    out += s["next_export"]
    return out


def import_inbox(inbox: Path = INBOX, out_dir: Path = OUT_DIR, merged_dir: Path = MERGED_DIR,
                 exported: dt.datetime | None = None, write: bool = True, log_path: Path | None = LAST_LOG) -> dict:
    """The weekly routine (125(8), Part B): every file in the inbox, grouped by root from its name, adjusted and
    unadjusted told apart by the data, imported (full or incremental by the file); the processed files moved to
    `merged/<export day>/`; a refused root's files stay. Returns the summary (also written to `log_path`)."""
    inbox, out_dir = Path(inbox), Path(out_dir)
    files = sorted(p for p in inbox.iterdir() if p.is_file()) if inbox.is_dir() else []
    groups: dict[str, list[tuple[Path, str | None]]] = {}
    refused_files = []
    for p in files:
        c = classify_name(p.name)
        if c is None:
            refused_files.append({"file": p.name, "reason": "unrecognised name (no <ROOT>1! or DXY token)"})
        else:
            groups.setdefault(c[0], []).append((p, c[1]))
    pairs, frames, notes, reports, dxy = {}, {}, {}, {}, None
    for key, items in groups.items():
        names = [p.name for p, _ in items]
        if key == "DXY":
            if len(items) != 1:
                reports["DXY"] = {"key": "DXY", "refused": f"DXY: {len(items)} files ({', '.join(names)}); one expected",
                                  "files": names}
            else:
                dxy = items[0][0]
            continue
        if len(items) != 2:
            reports[key] = {"root": key, "refused": f"{key}: {len(items)} file(s) ({', '.join(names)}); two expected "
                                                    "(back-adjust on and off)", "files": names}
            continue
        sides = {s for _, s in items}
        try:
            if sides == {"adj", "raw"}:
                a = next(p for p, s in items if s == "adj")
                r = next(p for p, s in items if s == "raw")
                a, r, notes[key], fr2 = named_sides(key, a, r, load_stored(key, out_dir))      # 147(a)
                frames[key] = (fr2["adj"], fr2["raw"])
            elif None in sides and len(sides) == 1:
                fr = {p: read_csv(p) for p, _ in items}
                a, r, notes[key] = identify_sides(key, fr, load_stored(key, out_dir))
                frames[key] = (fr[a], fr[r])
            else:
                raise ImportError_(f"{key}: cannot pair the files ({', '.join(names)}): one is named by side and the "
                                   "other is not, or two name the same side")
            pairs[key] = (a, r)
        except ImportError_ as exc:
            reports[key] = {"root": key, "refused": str(exc), "files": names}
    reports.update(import_files(pairs, dxy, out_dir, exported, write, frames=frames))
    for k, n in notes.items():
        if k in reports and "refused" not in reports[k]:
            reports[k]["note"] = n
    order = [k for k in list(fc.ROOTS) + ["DXY"] if k in reports]
    s = summary({k: reports[k] for k in order}, refused_files, out_dir, source=str(inbox))
    if write:
        done = [p for k in order if "refused" not in reports[k]
                for p in ([dxy] if k == "DXY" else list(pairs[k]))]
        if done:
            dest = Path(merged_dir) / (exported.date() if exported else export_day(done)).isoformat()
            dest.mkdir(parents=True, exist_ok=True)
            for p in done:
                shutil.move(str(p), dest / p.name)
            s["moved_to"] = str(dest)
        if log_path is not None:
            Path(log_path).parent.mkdir(parents=True, exist_ok=True)
            Path(log_path).write_text(json.dumps(s, indent=1), encoding="utf-8")
    return s


def import_dir(folder: Path = RAW_DIR, out_dir: Path = OUT_DIR, exported: dt.datetime | None = None,
               write: bool = True) -> dict[str, dict]:
    """Every root's pair and DXY from `folder` under today's names (`<ROOT>_adj.csv`, `<ROOT>_raw.csv`, `DXY.csv`);
    returns the reports (and writes the JSON files)."""
    folder = Path(folder)
    pairs, reports = {}, {}
    for root in fc.ROOTS:
        a, r = folder / f"{root}_adj.csv", folder / f"{root}_raw.csv"
        if not (a.exists() and r.exists()):
            reports[root] = {"root": root, "missing": [p.name for p in (a, r) if not p.exists()]}
        else:
            pairs[root] = (a, r)
    d = folder / "DXY.csv"
    reports.update(import_files(pairs, d if d.exists() else None, out_dir, exported, write))
    if not d.exists():
        reports["DXY"] = {"key": "DXY", "missing": ["DXY.csv"]}
    return {k: reports[k] for k in list(fc.ROOTS) + ["DXY"]}


# ---------------------------------------------------------------------------
# Decision 142(2): the weekly export reminder (replaces 116(7)'s 8-day flag)
# ---------------------------------------------------------------------------

def store_last_dates(base: Path | None = None) -> dict[str, dt.date]:
    """Each root's last stored date (the 12 families and DXY), cached on the file's modification time."""
    folder = Path(base or OUT_DIR)
    out = {}
    for key in list(fc.ROOTS) + ["DXY"]:
        p = folder / f"{key}.json"
        if not p.exists():
            continue
        m = p.stat().st_mtime
        hit = _LAST_CACHE.get(str(p))
        if hit is None or hit[0] != m:
            hit = (m, json.loads(p.read_text(encoding="utf-8"))["dates"][-1])
            _LAST_CACHE[str(p)] = hit
        out[key] = dt.date.fromisoformat(hit[1])
    return out


def week_end_trading_day(friday: dt.date) -> dt.date | None:
    for k in range(5):
        d = friday - dt.timedelta(days=k)
        if fc.is_business_day(d):
            return d
    return None


def latest_week_end(now: dt.datetime) -> dt.date:
    """E: the latest week-end trading day (the Friday, or the week's last business day when the Friday is a holiday)
    whose publication time (EXPORT_PUBLICATION, New York) has passed."""
    friday = now.date() + dt.timedelta(days=(4 - now.date().weekday()) % 7)
    for _ in range(60):
        e = week_end_trading_day(friday)
        if e is not None and dt.datetime.combine(e, EXPORT_PUBLICATION, NY) <= now:
            return e
        friday -= dt.timedelta(days=7)
    raise ValueError("no week-end trading day found")


def _lagging_text(last: dict[str, dt.date]) -> tuple[list[dict], str]:
    top = max(last.values())
    by_date: dict[dt.date, list[str]] = {}
    for k, d in last.items():
        if d < top:
            by_date.setdefault(d, []).append(k)
    items = [{"roots": roots, "last": d.isoformat()} for d, roots in sorted(by_date.items())]
    return items, "; ".join(f"{', '.join(i['roots'])} ({i['last']})" for i in items)


def export_status(now: dt.datetime | None = None, base: Path | None = None,
                  last: dict[str, dt.date] | None = None) -> dict:
    """142(2): current, due or overdue against E; the roots that lag the others named. Never blocks or changes a
    computation."""
    now = (now or dt.datetime.now(NY)).astimezone(NY)
    last = dict(last if last is not None else store_last_dates(base))
    e = latest_week_end(now)
    if not last:
        return {"state": "none", "E": e.isoformat(), "store_last": None, "lagging": [], "business_days_behind": None,
                "text": ""}
    store_last = min(last.values())
    lagging, lag_text = _lagging_text(last)
    out = {"E": e.isoformat(), "store_last": store_last.isoformat(), "lagging": lagging, "business_days_behind": 0}
    if store_last >= e:
        out.update({"state": "current", "text": ""})
        return out
    due_until = dt.datetime.combine(fc.shift(e, 1), EXPORT_GRACE_TIME, NY)
    k = sum(1 for i in range(1, (now.date() - e).days + 1) if fc.is_business_day(e + dt.timedelta(days=i)))
    out["business_days_behind"] = k
    suffix = f" Lagging: {lag_text}." if lag_text else ""
    if now < due_until:
        out.update({"state": "due", "text": DUE_TEXT.format(e=e.isoformat(), last=store_last.isoformat()) + suffix})
    else:
        out.update({"state": "overdue", "text": OVERDUE_TEXT.format(e=e.isoformat(), last=store_last.isoformat(), k=k,
                                                                    s="" if k == 1 else "s") + suffix})
    return out


def export_pointer(friday: dt.date, base: Path | None = None, now: dt.datetime | None = None,
                   last: dict[str, dt.date] | None = None) -> str:
    """The weekly-rows note's pointer (142(2)): when the dropped week is the export that is due (E is in it)."""
    st = export_status(now, base, last)
    if st["state"] in ("due", "overdue") and st["E"]:
        e = dt.date.fromisoformat(st["E"])
        if friday - dt.timedelta(days=6) <= e <= friday:
            return POINTER_TEXT
    return ""
