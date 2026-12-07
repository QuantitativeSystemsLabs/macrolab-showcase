"""The release watch and the load catch-up (decision 110 A4, A5; 109(2)(b)).

The watch runs inside the server process (started by `serve`, never by tests or imports). For today's release times
(New York) of the events that qualify under decision 110(3) (timed, in the watched currencies, with a forecast or a
previous), it reads the calendar page at about T+5, T+20, T+60, T+120 and T+300 s, and stops a time T once every
qualifying event at T has an actual. A time already more than 300 s past when the watch first sees it gets one catch-up
read under the load rule (A5), not a schedule. Every read goes through `calendar_page.read_page_actuals`, which keeps
the spacing and the stop for the New York day.

The watched currencies come from the `/calendar` page (decision 110(6)): it posts its saved currency filter, stored in
`data/calendar/watch.json` (git-ignored, written by code); before any post: USD, EUR, GBP, JPY.

`MACROLAB_ACTUALS_WATCH=off` in the server's environment turns the watch and the load catch-up off (button reads and
`--from-dir` still work); used while verifying, so no read happens that was not asked for.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import calendar as cal
from . import calendar_page as cp

OFFSETS = (5, 20, 60, 120, 300)                  # seconds after the release time
DEFAULT_CURRENCIES = ["USD", "EUR", "GBP", "JPY"]   # the page's default (decision 59)
CURRENCY = re.compile(r"^[A-Z]{3}$")


def enabled() -> bool:
    return os.environ.get("MACROLAB_ACTUALS_WATCH", "").strip().lower() not in ("off", "0", "false", "no")


# ---------------------------------------------------------------------------
# watch.json (decision 110(6))
# ---------------------------------------------------------------------------

def watch_path(base: Path | None = None) -> Path:
    return cp.base_dir(base) / "watch.json"


def currencies(base: Path | None = None) -> list[str]:
    try:
        got = json.loads(watch_path(base).read_text(encoding="utf-8")).get("currencies")
    except (FileNotFoundError, ValueError, AttributeError):
        return list(DEFAULT_CURRENCIES)
    return [c for c in got if isinstance(c, str) and CURRENCY.match(c)] if isinstance(got, list) else list(DEFAULT_CURRENCIES)


def set_currencies(cur: list[str], base: Path | None = None, now: dt.datetime | None = None) -> list[str]:
    """Store the page's saved currencies. Refuses anything that is not a list of three-letter codes."""
    from .update import meta_bytes, write_files
    if not isinstance(cur, list) or not all(isinstance(c, str) and CURRENCY.match(c) for c in cur):
        raise ValueError("currencies must be a list of three-letter codes such as USD")
    clean = sorted(set(cur))
    p = watch_path(base)
    old = currencies(base) if p.exists() else None
    if old == clean:
        return clean
    p.parent.mkdir(parents=True, exist_ok=True)
    now = now or dt.datetime.now(dt.timezone.utc)
    write_files([(p, meta_bytes(p, {"currencies": clean, "updated_utc": cp._iso(now),
                                    "note": "posted by /calendar from its saved currency filter (decision 110(6))"}))])
    return clean


# ---------------------------------------------------------------------------
# Today's qualifying events
# ---------------------------------------------------------------------------

def todays_events(now: dt.datetime, base: Path | None = None, cur: list[str] | None = None) -> list[dict]:
    """Today's (New York) events that qualify under decision 110(3), with whether each has an actual."""
    today = now.astimezone(cal.NY).date()
    wk = cal.week_start(now).isoformat()
    ev = cal.load_events(base)
    rows = [cal._event(r) for r in ev[ev["week"] == wk].to_dict("records")] if len(ev) else []
    events = cal.with_actuals(rows, {wk}, base)
    cs = set(cur if cur is not None else currencies(base))
    # Only events dated today (New York; decision 111(3)). `key`: the page id once the page has the event, else the uid.
    return [{"uid": e["uid"], "title": e["title"], "currency": e["currency"], "time_utc": e["time_utc"],
             "key": (e.get("actual") or {}).get("page_id") or e["uid"],
             "has_actual": bool(e.get("actual") and e["actual"].get("text"))}
            for e in events if e["date_ny"] == today.isoformat() and cp.qualifies(e, cs)]


def pending_past(now: dt.datetime, base: Path | None = None, grace_s: int = 5) -> list[dict]:
    """Qualifying events today whose time has passed (by `grace_s`) without an actual, and which have not yet had
    3 catch-up reads today that found their actual still empty (decision 111(3))."""
    lim = now - dt.timedelta(seconds=grace_s)
    counts = cp.catch_up_counts(cp.read_meta(base), now)
    return [e for e in todays_events(now, base)
            if not e["has_actual"] and cp._parse(e["time_utc"]) <= lim and counts.get(e["key"], 0) < cp.CATCH_UP_LIMIT]


# ---------------------------------------------------------------------------
# A5: the catch-up read on page load
# ---------------------------------------------------------------------------

def catch_up_keys(now: dt.datetime, base: Path | None = None) -> list[str]:
    """A5 with decision 111(3): the events a catch-up read would be for (empty: no read). Today's qualifying events past
    without an actual, under the 3-read limit, when the last live read is more than 60 s old and reads are not stopped."""
    meta = cp.read_meta(base)
    if cp.stopped_today(meta, now):
        return []
    last = cp._parse(meta.get("last_live_read_utc"))
    if last and now - last <= cp.CATCH_UP_SPACING:
        return []
    return [e["key"] for e in pending_past(now, base)]


def catch_up_due(now: dt.datetime, base: Path | None = None) -> bool:
    return bool(catch_up_keys(now, base))


def maybe_catch_up(now: dt.datetime | None = None, base: Path | None = None,
                   read: Callable[..., dict] | None = None, background: bool = True) -> bool:
    """Called when /calendar or /curves loads. Starts one `load` read (in the background) when A5 says so."""
    if not enabled():
        return False
    now = now or dt.datetime.now(dt.timezone.utc)
    try:
        keys = catch_up_keys(now, base)
    except Exception:                                  # a broken store must never break the page
        return False
    if not keys:
        return False
    read = read or (lambda trigger: cp.read_page_actuals(trigger, base=base, catch_up_keys=keys))
    if background:
        threading.Thread(target=read, args=("load",), name="calendar-load-read", daemon=True).start()
    else:
        read("load")
    return True


# ---------------------------------------------------------------------------
# A4: the release watch
# ---------------------------------------------------------------------------

@dataclass
class Slot:
    time_utc: str
    next: int = 0                     # index into OFFSETS of the next read
    done: bool = False
    catch_up: bool = False            # first seen more than 300 s late: one A5 read, no schedule
    events: int = 0
    pending: int = 0
    reads: list[str] = field(default_factory=list)


class Watch:
    """One per server. `step(now)` does at most one read and returns its result (or None); `status(now)` feeds
    GET /api/calendar/watch. The clock and the read are parameters so tests drive it with a fake clock."""

    def __init__(self, base: Path | None = None, read: Callable[[str, dt.datetime], dict] | None = None,
                 clock: Callable[[], dt.datetime] | None = None):
        self.base = base
        self._keys: list[str] = []
        self.read = read or (lambda trigger, now: cp.read_page_actuals(
            trigger, now=now, base=base, catch_up_keys=self._keys if trigger == "load" else None))
        self.clock = clock or (lambda: dt.datetime.now(dt.timezone.utc))
        self.slots: dict[str, Slot] = {}
        self.signature: tuple | None = None
        self.last: dict | None = None
        self.reading = False                    # decision 112(2): a read in progress (the launcher defers a restart)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # -- plan ---------------------------------------------------------------
    def _signature(self, now: dt.datetime) -> tuple:
        def mtime(p: Path):
            try:
                return p.stat().st_mtime_ns
            except FileNotFoundError:
                return None
        b = cp.base_dir(self.base)
        return (now.astimezone(cal.NY).date().isoformat(), mtime(b / "events.csv"), mtime(watch_path(self.base)),
                mtime(b / "actuals.csv"))

    def _evaluate(self, now: dt.datetime) -> None:
        """Counts per release time; a time is done once every qualifying event there has an actual."""
        ev = todays_events(now, self.base)
        by: dict[str, list[dict]] = {}
        for e in ev:
            by.setdefault(e["time_utc"], []).append(e)
        for t, xs in by.items():
            if t not in self.slots:
                ts = cp._parse(t)
                late = (now - ts).total_seconds() > OFFSETS[-1]
                self.slots[t] = Slot(t, next=len(OFFSETS) if late else 0, catch_up=late)
            s = self.slots[t]
            s.events, s.pending = len(xs), sum(1 for e in xs if not e["has_actual"])
            if s.pending == 0:
                s.done, s.catch_up = True, False
        for t in [t for t in self.slots if t not in by]:          # no longer qualifying (currencies changed, etc.)
            del self.slots[t]

    def plan(self, now: dt.datetime) -> None:
        sig = self._signature(now)
        if sig != self.signature:
            if self.signature is None or sig[0] != self.signature[0]:
                self.slots = {}                                     # a new New York day
            self.signature = sig
            self._evaluate(now)

    # -- step ---------------------------------------------------------------
    def due(self, now: dt.datetime) -> tuple[str | None, list[Slot]]:
        """('watch', slots) when a scheduled read is due, ('load', slots) for a catch-up, (None, [])."""
        sched = []
        for s in self.slots.values():
            if s.done or s.next >= len(OFFSETS):
                continue
            t = cp._parse(s.time_utc)
            passed = [i for i, o in enumerate(OFFSETS) if t + dt.timedelta(seconds=o) <= now]
            if passed and passed[-1] >= s.next:
                sched.append(s)
        if sched:
            return "watch", sched
        cu = [s for s in self.slots.values() if s.catch_up and not s.done]
        if cu:
            self._keys = catch_up_keys(now, self.base)
            if self._keys:
                return "load", cu
        return None, []

    def step(self, now: dt.datetime | None = None) -> dict | None:
        now = now or self.clock()
        self.plan(now)
        if cp.stopped_today(cp.read_meta(self.base), now):
            return None
        trigger, slots = self.due(now)
        if trigger is None:
            return None
        self.reading = True
        try:
            res = self.read(trigger, now)
        finally:
            self.reading = False
        self.last = {**res, "at_utc": cp._iso(now), "trigger": trigger}
        if res.get("result") in ("spaced", "busy"):
            return res                                              # not advanced: tried again on a later step
        for s in slots:
            if trigger == "watch":
                t = cp._parse(s.time_utc)
                s.next = max(i for i, o in enumerate(OFFSETS) if t + dt.timedelta(seconds=o) <= now) + 1
            else:
                s.catch_up = False
            s.reads.append(f"{trigger} {cp._iso(now)}")
        self._evaluate(now)
        return res

    def next_read(self, now: dt.datetime) -> str | None:
        best = None
        for s in self.slots.values():
            if s.done or s.next >= len(OFFSETS):
                continue
            at = cp._parse(s.time_utc) + dt.timedelta(seconds=OFFSETS[s.next])
            best = at if best is None or at < best else best
        return cp._iso(best) if best else None

    def status(self, now: dt.datetime | None = None) -> dict:
        now = now or self.clock()
        self.plan(now)
        active = []
        for s in sorted(self.slots.values(), key=lambda s: s.time_utc):
            if s.done or s.next >= len(OFFSETS):
                continue
            t = cp._parse(s.time_utc)
            active.append({"time_utc": s.time_utc, "time_ny": t.astimezone(cal.NY).strftime("%H:%M"),
                           "events": s.events, "pending": s.pending,
                           "next_read_utc": cp._iso(t + dt.timedelta(seconds=OFFSETS[s.next])),
                           "seconds_to_release": round((t - now).total_seconds())})
        meta = cp.read_meta(self.base)
        return {"running": bool(self._thread and self._thread.is_alive()), "enabled": enabled(), "reading": self.reading,
                "currencies": currencies(self.base), "active": active, "next_read_utc": self.next_read(now),
                "offsets_s": list(OFFSETS), "last_read": self.last,
                "actuals": {"status": meta.get("status"), "line": cp.status_line(meta, now)}}

    # -- thread -------------------------------------------------------------
    def start(self) -> bool:
        if not enabled() or (self._thread and self._thread.is_alive()):
            return False

        def loop():
            while not self._stop.is_set():
                try:
                    self.step()
                except Exception as exc:                            # the watch must never stop the server
                    self.last = {"result": "error", "reason": str(exc), "at_utc": cp._iso(self.clock())}
                self._stop.wait(1.0)

        self._thread = threading.Thread(target=loop, name="calendar-watch", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()


WATCH = Watch()
