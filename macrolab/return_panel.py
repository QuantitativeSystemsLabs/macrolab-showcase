"""Lab 3, L3-0: the shared return panel, used by Labs 1, 3 and 4 (decision 113(3)(a)(4); blueprint v1.1 §3 L3-0).

    p = build({"ES": es_returns, "ZN": zn_returns}, frequency="daily", start=date, first_dates={...},
              close_tz={...}, held={"ES"})

- Alignment: the series are aligned on dates; a date missing in any included series drops that date from the panel
  (returns are never filled), and the number of dropped dates is reported.
- Frequency: daily, or weekly (decision 149(3)-(4), `weekly_panel`): each series' returns compounded on its own days,
  (1 + r) multiplied within each week ending Friday (Δ factors summed), then the weeks aligned (a week missing in any
  series dropped); a week the window covers only in part at either end is dropped and named.
- The window exclusion rule (114(2)(g)): a series whose history starts after the window's start is excluded from that
  calculation, with the reason "<KEY>: history starts <date>; excluded from this window"; if an excluded series is held
  in the book, book-level risk for that window is not computed (`book_blocked`, with the reason).
- Non-synchronous closes: each series' closing time zone is carried as metadata (`close_tz`).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import futures_calendar as fc

FREQUENCIES = ("daily", "weekly")
WEEKLY_NOTE = ("weekly returns compound each series' own daily returns from Saturday to Friday (Δ factors are summed), "
               "then the weeks are aligned; a week without its Friday ends on the last available day of that week. With "
               "weekly returns, a week the window covers only in part (a From date after that week's first trading day) "
               "is left out and named (decisions 149, 150)")


# 142(2): the weekly-rows note points to the export line when the dropped week is the export that is due; set by the
# caller that knows the store (risk / factor_set), so this module reads no store itself.
_POINTER = {"fn": None}


def pointer(friday: dt.date) -> str:
    fn = _POINTER["fn"]
    return fn(friday) if fn else ""


@dataclass
class Panel:
    returns: pd.DataFrame                     # index: dates (week-ending Fridays for weekly), columns: series keys
    frequency: str
    dropped_dates: int
    excluded: list[dict] = field(default_factory=list)
    book_blocked: str | None = None
    close_tz: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    @property
    def n(self) -> int:
        return len(self.returns)


def _series(s: pd.Series) -> pd.Series:
    s = s.copy()
    s.index = pd.to_datetime(s.index)
    return s.sort_index()


INCOMPLETE_WEEK_NOTE = ("Weekly rows are complete Friday-to-Friday weeks only; the week ending {friday} is not complete "
                        "in the store (last date {d_end})")                                  # 142(1)


def week_end_day(friday: dt.date) -> dt.date | None:
    """The week's last scheduled trading day: its Friday, or the last business day before it in that week when the
    Friday is a holiday (Good Friday); None for a week with no business day (futures_calendar's calendar)."""
    for k in range(5):
        d = friday - dt.timedelta(days=k)
        if fc.is_business_day(d):
            return d
    return None


def complete_weeks(frame: pd.DataFrame | pd.Series, d_end: dt.date | None):
    """142(1)(b): keep only the weeks (rows labelled by their Friday F) that are complete with the store ending on
    `d_end`: d_end ≥ the week's last scheduled trading day (F, or the last business day before a holiday Friday), which
    also covers a calendar with a date after F. Returns (the kept rows, the dropped Fridays as dates)."""
    if d_end is None or not len(frame):
        return frame, []
    keep, dropped = [], []
    for ts in frame.index:
        f = ts.date()
        last = week_end_day(f)
        ok = last is not None and d_end >= last
        keep.append(ok)
        if not ok:
            dropped.append(f)
    return frame[np.array(keep, dtype=bool)], dropped


LAGGING_TEXT = "; lagging: {names} ({date})"                                                 # 147(c)


def end_date(lasts: dict[str, dt.date | None]) -> tuple[dt.date | None, list[str]]:
    """147(c): D_end = the earliest last date among the series that enter the rows; the series ending on it, when some
    other series reaches further, are named as lagging. Returns (D_end, the lagging names in the order given)."""
    lasts = {k: v for k, v in lasts.items() if v is not None}
    if not lasts:
        return None, []
    d, top = min(lasts.values()), max(lasts.values())
    return d, ([k for k, v in lasts.items() if v == d] if d < top else [])


def last_date(s: pd.Series, start=None, end=None) -> dt.date | None:
    """A series' last date with a value inside [start, end] (None when it has none)."""
    x = _series(s).dropna()
    if start is not None:
        x = x[x.index >= pd.Timestamp(start)]
    if end is not None:
        x = x[x.index <= pd.Timestamp(end)]
    return x.index.max().date() if len(x) else None


def incomplete_note(dropped: list[dt.date], d_end: dt.date, pointer: str = "", lagging: list[str] | None = None) -> str:
    if not dropped:
        return ""
    lag = LAGGING_TEXT.format(names=", ".join(lagging), date=d_end.isoformat()) if lagging else ""
    return INCOMPLETE_WEEK_NOTE.format(friday=dropped[-1].isoformat(), d_end=d_end.isoformat() + lag) + pointer


LEAD_NOTE = "the week ending {friday} is not complete in the window (window starts {start})"        # 149(3)


def week_start_day(friday: dt.date) -> dt.date | None:
    """149(3): the week's first scheduled trading day: the first futures_calendar business day from Monday to F."""
    for k in range(4, -1, -1):
        d = friday - dt.timedelta(days=k)
        if fc.is_business_day(d):
            return d
    return None


def weekly_panel(daily: dict[str, pd.Series], how: dict[str, str] | None = None, start: dt.date | None = None,
                 d_end: dt.date | None = None) -> tuple[pd.DataFrame, list[dt.date], list[dt.date]]:
    """The one weekly aggregation (decision 149(3)-(4)); weeks run Saturday to Friday, labelled by the Friday.

    Each series is aggregated on its own daily rows inside [start, d_end]: returns compounded, (1 + r) multiplied
    within the week (`how` "compound", the default); Δ factors summed (`how` "sum": the change from the previous week's
    last level to this week's last level). Only then are the weeks aligned: a week missing in any series drops that week
    (never filled). Then the leading rule (149(3): a week is kept only when `start` is on or before its first scheduled
    trading day) and the trailing rule (142(1): `d_end` on or after its last scheduled trading day).
    Returns (the weekly frame, the dropped leading Fridays, the dropped trailing Fridays)."""
    how = how or {}
    cols = {}
    for k, s in daily.items():
        x = _series(s).dropna()
        if start is not None:
            x = x[x.index >= pd.Timestamp(start)]
        if d_end is not None:
            x = x[x.index <= pd.Timestamp(d_end)]
        g = x.groupby(pd.Grouper(freq="W-FRI"))
        if how.get(k, "compound") == "sum":
            cols[k] = g.sum(min_count=1).dropna()
        else:
            cols[k] = g.apply(lambda v: float(np.prod(1 + v.to_numpy()) - 1) if len(v) else np.nan).dropna()
    if not cols:
        return pd.DataFrame(), [], []
    df = pd.concat(cols, axis=1, sort=True).dropna(how="any")
    lead = []
    if start is not None and len(df):
        keep = []
        for ts in df.index:
            first = week_start_day(ts.date())
            ok = first is not None and start <= first
            keep.append(ok)
            if not ok:
                lead.append(ts.date())
        df = df[np.array(keep, dtype=bool)]
    df, trail = complete_weeks(df, d_end)
    return df, lead, trail


def lead_note(dropped: list[dt.date], start: dt.date) -> str:
    return LEAD_NOTE.format(friday=dropped[0].isoformat(), start=start.isoformat()) if dropped else ""


def build(series: dict[str, pd.Series], frequency: str = "daily", start: dt.date | None = None,
          end: dt.date | None = None, first_dates: dict[str, dt.date] | None = None,
          close_tz: dict[str, str] | None = None, held: set[str] | None = None) -> Panel:
    if frequency not in FREQUENCIES:
        raise ValueError(f"frequency {frequency!r} is not daily or weekly")
    first_dates = first_dates or {k: _series(v).dropna().index.min().date() for k, v in series.items() if len(v)}
    excluded, keep = [], {}
    for k, s in series.items():
        fd = first_dates.get(k)
        if start is not None and fd is not None and fd > start:
            excluded.append({"key": k, "first_date": fd.isoformat(),
                             "reason": f"{k}: history starts {fd.isoformat()}; excluded from this window"})
        else:
            keep[k] = _series(s)
    blocked = None
    held_out = sorted(e["key"] for e in excluded if held and e["key"] in held)
    if held_out:
        blocked = ("book-level risk not computed for this window: " + "; ".join(
            e["reason"] for e in excluded if e["key"] in held_out) + " (held in the book)")
    if not keep:
        return Panel(pd.DataFrame(), frequency, 0, excluded, blocked, dict(close_tz or {}))
    df = pd.concat(keep, axis=1, sort=True)      # the union of dates in order (pandas' former default, now stated)
    if start is not None:
        df = df[df.index >= pd.Timestamp(start)]
    if end is not None:
        df = df[df.index <= pd.Timestamp(end)]
    full = df.dropna(how="any")
    dropped = len(df) - len(full)
    notes = []
    if frequency == "weekly":
        # 149(4): each series compounded on its own days inside the window, then the weeks aligned; 142(1), 147(c): read
        # through D_end, the earliest last date among the panel's series, a trailing week not complete there left out;
        # 149(3): a leading week the window covers only in part left out. Both named.
        d_end, lagging = end_date({k: last_date(s, start, end) for k, s in keep.items()})
        first = start if start is not None else (full.index.min().date() if len(full) else None)
        full, lead, dropped_weeks = weekly_panel(keep, None, first, d_end)
        notes.append(WEEKLY_NOTE)
        if lead:
            notes.append(lead_note(lead, first))
        if dropped_weeks:
            notes.append(incomplete_note(dropped_weeks, d_end, pointer(dropped_weeks[-1]), lagging))
    return Panel(full, frequency, dropped, excluded, blocked,
                 {k: (close_tz or {}).get(k, "") for k in full.columns}, notes)
