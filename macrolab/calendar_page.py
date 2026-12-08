"""Forex Factory actual values from the calendar page (decisions 109(1)-(2), 110).

The weekly export has no actual values (decision 58). The calendar page (https://www.forexfactory.com/calendar, read for
the user's personal use, decision 109(1)) carries them in a script block, `window.calendarComponentStates[1] = { days:
[ ... ] }`, whose `days` array is JSON. This module parses that block, joins its events to the stored export events,
stores the actuals (git-ignored), and holds the one read function every trigger uses.

Storage (git-ignored, written by code only, decision 60(3)): `data/calendar/actuals.csv` (one row per page event) and
`actuals.meta.json` (the last read, its status, the read spacing, the stop for the New York day after a refusal, and
the export link found on the page), under their own lock `data/calendar/.actuals.lock` (never the update lock, so a read
never waits on the update engine, decision 110 A2). Latency log `logs/calendar_latency.jsonl` (decision 110 A6).

Client rules (Section 4.2, decision 109(1)): MacroLab's own User-Agent, no cookies, no browser imitation, one request at
a time, no redirect followed (a redirect counts as a refusal, decision 96(5)); live reads at least 5 s apart, button
reads at least 10 s apart; the first refusal or challenge page stops live reads for the rest of the New York day.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import pandas as pd

from . import calendar as cal
from . import lock as _lock
from . import net
from .curves import USER_AGENT

NY = cal.NY
PAGE_URL = cal.CALENDAR_PAGE
BLOCK = re.compile(r"window\.calendarComponentStates\[1\]\s*=\s*\{\s*days\s*:\s*")
REQUIRED = ("id", "name", "currency", "dateline", "impactName", "timeLabel", "actual", "forecast", "previous")
OPTIONAL = ("revision", "actualBetterWorse", "revisionBetterWorse", "ebaseId")
TRIGGERS = ("button", "watch", "load", "from-dir")
LIVE_SPACING = dt.timedelta(seconds=5)          # any two live reads
BUTTON_SPACING = dt.timedelta(seconds=10)       # two button reads
CATCH_UP_SPACING = dt.timedelta(seconds=60)     # A5: a load read only when the last live read is older than this
CATCH_UP_LIMIT = 3                               # decision 111(3): catch-up reads per event and New York day
IMPACTS = {"high": "High", "medium": "Medium", "low": "Low", "holiday": "Holiday"}
COLUMNS = ["week", "uid", "page_id", "ebase_id", "title", "currency", "date_ny", "time_ny", "time_utc", "time_label",
           "timed", "impact", "forecast_text", "previous_text", "actual_text", "actual_value", "actual_unit",
           "revision_text", "revision_value", "revision_unit", "actual_better_worse", "revision_better_worse",
           "first_seen_utc", "revised_utc", "page_only"]
CHANGE_FIELDS = ("actual_text", "revision_text", "forecast_text", "previous_text", "impact", "time_utc", "title",
                 "actual_better_worse", "revision_better_worse")
STATUS_OK = "ok"
STATUS_FORMAT = "format changed"
STATUS_STOPPED = "stopped"
LINE_FORMAT = "actuals: Forex Factory page format changed: actuals unavailable"
LINE_STOPPED = ("actuals: stopped for today after a refusal (fallback: save the page, "
                "`fetch-calendar --from-dir`)")
FALLBACK = ("Fallback (decision 109(2)(j)): open https://www.forexfactory.com/calendar in your browser, save the page "
            "(Ctrl+S, \"Webpage, HTML only\") to a folder, then run "
            "python -m macrolab.cli fetch-calendar --from-dir <folder>")
_THREAD_LOCK = threading.Lock()                  # one read at a time inside this process (the file lock is for others)


class PageFormatError(cal.CalendarError):
    """The page does not hold the expected data block: "format changed"; nothing is written."""


def base_dir(base: Path | None = None) -> Path:
    return Path(base or cal.CAL_DIR)


def lock_path(base: Path | None = None) -> Path:
    return base_dir(base) / ".actuals.lock"


def latency_path() -> Path:
    from .update import Env
    return Path(Env().log_dir) / "calendar_latency.jsonl"


# ---------------------------------------------------------------------------
# A1: the parser
# ---------------------------------------------------------------------------

def charset_of(headers: str | None, raw: bytes) -> str:
    """The declared charset: the Content-Type header's (ISO-8859-1 on 25 Nov 2026), else a <meta charset> in the page
    (a page saved from a browser), else UTF-8."""
    for text in ((headers or ""), raw[:4096].decode("ascii", "replace")):
        m = re.search(r"charset\s*=\s*[\"']?([A-Za-z0-9_\-:.]+)", text, re.I)
        if m:
            name = m.group(1)
            try:
                "".encode(name)
                return name
            except LookupError:
                pass
    return "utf-8"


def _array_end(s: str, i: int) -> int:
    """Index of the ']' closing the JSON array that starts at s[i] ('['), skipping strings."""
    depth, j, n = 0, i, len(s)
    while j < n:
        c = s[j]
        if c == '"':
            j += 1
            while j < n and s[j] != '"':
                j += 2 if s[j] == "\\" else 1
        elif c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
            if depth == 0:
                return j
        j += 1
    raise PageFormatError("the days array is not closed")


def days_block(text: str) -> str:
    """The first `window.calendarComponentStates[1] = { days: [...] }` array as text. Decision 110(4): every further copy
    must be identical, else "format changed"."""
    copies = []
    for m in BLOCK.finditer(text):
        i = m.end()
        if i >= len(text) or text[i] != "[":
            raise PageFormatError("no days array after window.calendarComponentStates[1]")
        copies.append(text[i:_array_end(text, i) + 1])
    if not copies:
        raise PageFormatError("no window.calendarComponentStates[1] block")
    if any(c != copies[0] for c in copies[1:]):
        raise PageFormatError(f"{len(copies)} copies of the data block differ")
    return copies[0]


def _bw(v) -> int | None:
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _num(text: str) -> tuple[float | None, str]:
    return cal.parse_number(text)


def parse_page(raw: bytes, headers: str | None = None) -> list[dict]:
    """The calendar page's events, normalised (decision 110 A1). Raises PageFormatError ("format changed") for a missing
    block, invalid JSON, differing copies or a missing required field; a challenge page is refused by the caller."""
    text = raw.decode(charset_of(headers, raw), errors="replace")
    block = days_block(text)
    try:
        days = json.loads(block)
    except ValueError as exc:
        raise PageFormatError(f"the days array is not JSON ({exc})") from None
    if not isinstance(days, list) or not days:
        raise PageFormatError("the days array is empty")
    out = []
    for d in days:
        if not isinstance(d, dict) or not isinstance(d.get("events"), list):
            raise PageFormatError("a day without an events list")
        for e in d["events"]:
            missing = [k for k in REQUIRED if not isinstance(e, dict) or k not in e]
            if missing:
                raise PageFormatError(f"an event without {', '.join(missing)}")
            if not isinstance(e["dateline"], (int, float)) or isinstance(e["dateline"], bool):
                raise PageFormatError(f"event {e.get('id')}: dateline is not a number")
            t = dt.datetime.fromtimestamp(int(e["dateline"]), dt.timezone.utc)
            tn = t.astimezone(NY)
            label = str(e["timeLabel"] or "")
            av, au = _num(str(e["actual"] or ""))
            rv, ru = _num(str(e.get("revision") or ""))
            out.append({
                "page_id": str(e["id"]), "ebase_id": "" if e.get("ebaseId") is None else str(e.get("ebaseId")),
                "title": str(e["name"]), "currency": str(e["currency"]),
                "date_ny": tn.date().isoformat(), "time_ny": tn.strftime("%H:%M"),
                "time_utc": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "time_label": label,
                "timed": bool(re.match(r"^\d", label)),
                "impact": IMPACTS.get(str(e["impactName"]).lower(), str(e["impactName"]).title()),
                "forecast_text": str(e["forecast"] or ""), "previous_text": str(e["previous"] or ""),
                "actual_text": str(e["actual"] or ""), "actual_value": av, "actual_unit": au,
                "revision_text": str(e.get("revision") or ""), "revision_value": rv, "revision_unit": ru,
                "actual_better_worse": _bw(e.get("actualBetterWorse")),
                "revision_better_worse": _bw(e.get("revisionBetterWorse")),
                "week": cal.week_start(t).isoformat()})
    return out


# ---------------------------------------------------------------------------
# A2: the store, and the join (decision 110(1))
# ---------------------------------------------------------------------------

def load_actuals(base: Path | None = None) -> pd.DataFrame:
    p = base_dir(base) / "actuals.csv"
    if not p.exists():
        return pd.DataFrame(columns=COLUMNS)
    return pd.read_csv(p, dtype=str, keep_default_na=False)


def read_meta(base: Path | None = None) -> dict:
    p = base_dir(base) / "actuals.meta.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def _write(base: Path, rows: pd.DataFrame | None, meta: dict) -> list[Path]:
    from .update import meta_bytes, write_files
    base.mkdir(parents=True, exist_ok=True)
    items = []
    if rows is not None:
        items.append((base / "actuals.csv", rows.to_csv(index=False, lineterminator="\n").encode("utf-8")))
    mp = base / "actuals.meta.json"
    items.append((mp, meta_bytes(mp, meta)))
    return write_files(items)


def join(page: list[dict], export: pd.DataFrame, old: pd.DataFrame) -> list[dict]:
    """Decision 110(1): an event read before keeps its export uid (matched by page id alone) while that uid is still
    in the export; otherwise (a week's first read, a new event, or a stored page-only event the export may now hold)
    it is matched on title, currency and New York date, a duplicate settled by the export's UTC time equal to the
    page's dateline. No match: page-only."""
    exp = export.copy()
    exp["date_ny"] = [dt.datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(NY).date().isoformat()
                      for t in exp["time_utc"]] if len(exp) else []
    uids = set(exp["uid"]) if len(exp) else set()
    prior = {r["page_id"]: r for r in old.to_dict("records")} if len(old) else {}
    taken: set[str] = set()
    for e in page:                                           # first pass: ids already joined
        p = prior.get(e["page_id"])
        if p and p.get("uid") and p["uid"] in uids and p["uid"] not in taken:
            e["uid"] = p["uid"]
            taken.add(e["uid"])
    for e in page:
        if e.get("uid"):
            continue
        c = exp[(exp["title"] == e["title"]) & (exp["currency"] == e["currency"]) & (exp["date_ny"] == e["date_ny"])
                & ~exp["uid"].isin(taken)] if len(exp) else exp
        if len(c) > 1:
            same = c[c["time_utc"] == e["time_utc"]]
            c = same if len(same) else c.sort_values("time_utc")
        e["uid"] = c.iloc[0]["uid"] if len(c) else ""
        if e["uid"]:
            taken.add(e["uid"])
    for e in page:
        e["page_only"] = "" if e["uid"] else "1"
    return page


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "1" if v else ""
    if isinstance(v, float):
        return "%.10g" % v
    return str(v)


@dataclass
class Merge:
    rows: pd.DataFrame
    new_actuals: list[dict] = field(default_factory=list)   # rows whose actual appeared in this read
    revised: list[dict] = field(default_factory=list)


def merge(page: list[dict], old: pd.DataFrame, now: dt.datetime) -> Merge:
    """The page's weeks replace their stored rows; other weeks stay. `first_seen_utc` is set when an actual first
    appears, `revised_utc` when a stored field changes afterwards; unchanged rows keep their bytes."""
    stamp = now.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    weeks = {e["week"] for e in page}
    prior = {r["page_id"]: r for r in old.to_dict("records")} if len(old) else {}
    out, new_act, revised = [], [], []
    for e in page:
        row = {c: _cell(e.get(c)) for c in COLUMNS}
        p = prior.get(row["page_id"])
        row["first_seen_utc"] = (p or {}).get("first_seen_utc", "")
        row["revised_utc"] = (p or {}).get("revised_utc", "")
        if row["actual_text"] and not row["first_seen_utc"]:
            row["first_seen_utc"] = stamp
            new_act.append(row)
        elif p and p.get("actual_text") and any(row[k] != p.get(k, "") for k in CHANGE_FIELDS):
            row["revised_utc"] = stamp
            revised.append(row)
        out.append(row)
    keep = old[~old["week"].isin(weeks)] if len(old) else old
    rows = pd.concat([keep, pd.DataFrame(out, columns=COLUMNS)], ignore_index=True) if len(out) else keep
    rows = rows.sort_values(["week", "time_utc", "currency", "title", "page_id"]).reset_index(drop=True)
    return Merge(rows=rows[COLUMNS], new_actuals=new_act, revised=revised)


# ---------------------------------------------------------------------------
# A3: the read (every trigger)
# ---------------------------------------------------------------------------

def _iso(t: dt.datetime) -> str:
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(s: str | None) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None
    except ValueError:
        return None


def stopped_today(meta: dict, now: dt.datetime) -> bool:
    return meta.get("stopped_date") == now.astimezone(NY).date().isoformat()


def wait_seconds(meta: dict, trigger: str, now: dt.datetime) -> int:
    """Seconds until a live read with this trigger is allowed (0 = now)."""
    waits = [0.0]
    last = _parse(meta.get("last_live_read_utc"))
    if last:
        waits.append((last + LIVE_SPACING - now).total_seconds())
    if trigger == "button":
        lb = _parse(meta.get("last_button_read_utc"))
        if lb:
            waits.append((lb + BUTTON_SPACING - now).total_seconds())
    return max(0, int(-(-max(waits) // 1)))


def status_line(meta: dict, now: dt.datetime | None = None) -> str | None:
    """The calendar freshness line's actuals part (decision 110 B4); None before any read."""
    st = meta.get("status")
    if st is None:
        return None
    if st == STATUS_STOPPED and (now is None or stopped_today(meta, now)):
        return LINE_STOPPED
    if st == STATUS_FORMAT:
        return LINE_FORMAT
    t = _parse(meta.get("last_ok_read_utc"))
    return f"actuals: read {t.astimezone(NY):%H:%M:%S}" if t else None


def live_get(url: str, dest: Path, headers: Path) -> int:
    """One GET, MacroLab's honest client: its own User-Agent, no cookies, no redirect followed (a 3xx is returned as
    such and counts as a refusal, decision 96(5))."""
    cmd = ["-4", "-sS", "--max-time", "30", "-A", USER_AGENT, "-D", str(headers), "-o", str(dest),
           "-w", "%{http_code}", url]
    r = net.run_curl(cmd, capture_output=True, text=True)
    return int(r.stdout.strip()) if r.stdout.strip().isdigit() else 0


def _latency(rows: list[dict], read_at: dt.datetime, previous_ok: dt.datetime | None, trigger: str,
             path: Path | None) -> int:
    """Decision 110 A6: per event whose actual appeared in this read, its scheduled time T, the last read that found it
    empty (T + x s; the previous successful read, which found it empty since the row had no actual then) and this
    read (T + y s). The bracket [x, y] is the measurement; the read schedule limits its resolution."""
    if not rows:
        return 0
    path = Path(path or latency_path())
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        for r in rows:
            t = _parse(r["time_utc"])
            f.write(json.dumps({
                "event": "actual_found", "trigger": trigger, "week": r["week"], "page_id": r["page_id"],
                "uid": r["uid"], "title": r["title"], "currency": r["currency"], "impact": r["impact"],
                "scheduled_utc": r["time_utc"], "timed": bool(r["timed"]), "actual": r["actual_text"],
                "last_empty_read_utc": _iso(previous_ok) if previous_ok else None,
                "found_read_utc": _iso(read_at),
                "x_s": round((previous_ok - t).total_seconds(), 1) if previous_ok and t else None,
                "y_s": round((read_at - t).total_seconds(), 1) if t else None}) + "\n")
    return len(rows)


def read_page_actuals(trigger: str, now: dt.datetime | None = None, base: Path | None = None,
                      get: Callable[[str, Path, Path], int] | None = None, page: bytes | None = None,
                      headers: str | None = None, latency_file: Path | None = None,
                      export: pd.DataFrame | None = None, catch_up_keys: list[str] | None = None) -> dict:
    """One read of the calendar page (decision 110 A3). `trigger`: button, watch, load (live) or from-dir (`page` holds
    the saved bytes). Returns {result, status, line, seconds_until, events, with_actual, new_actuals, ...}; result is
    one of ok, format changed, stopped (refused now or earlier today), spaced (too soon), busy (a read is running)."""
    if trigger not in TRIGGERS:
        raise ValueError(f"unknown trigger {trigger!r}")
    get = get or live_get                              # looked up at call time (tests replace it: no network)
    now = now or dt.datetime.now(dt.timezone.utc)
    base = base_dir(base)
    live = trigger != "from-dir"
    if not _THREAD_LOCK.acquire(blocking=False):
        return {"result": "busy", "line": "actuals: a read is running", "seconds_until": 1}
    try:
        try:
            held = _lock.acquire("cli" if not live else "server", f"calendar actuals ({trigger})", lock_path(base),
                                 now=now)
        except _lock.LockHeld:
            return {"result": "busy", "line": "actuals: a read is running", "seconds_until": 1}
        try:
            return _read_locked(trigger, now, base, get, page, headers, latency_file, export, live, catch_up_keys)
        finally:
            held.release()
    finally:
        _THREAD_LOCK.release()


def catch_up_counts(meta: dict, now: dt.datetime) -> dict[str, int]:
    """Decision 111(3): today's (New York) catch-up reads per event key (page id, or the uid without one yet); a new
    New York day starts from zero."""
    c = meta.get("catch_up_counts") or {}
    return dict(c.get("counts") or {}) if c.get("date") == now.astimezone(NY).date().isoformat() else {}


def _count_catch_up(meta: dict, now: dt.datetime, keys: list[str], rows: pd.DataFrame) -> None:
    """After a catch-up (`load`) read: each event it was made for that still has no actual counts one more read."""
    have = set()
    for r in rows.to_dict("records") if len(rows) else []:
        if r["actual_text"]:
            have |= {r["page_id"], "p" + r["page_id"]} | ({r["uid"]} if r["uid"] else set())
    counts = catch_up_counts(meta, now)
    for k in keys:
        if k not in have:
            counts[k] = counts.get(k, 0) + 1
    meta["catch_up_counts"] = {"date": now.astimezone(NY).date().isoformat(), "counts": counts,
                               "limit": CATCH_UP_LIMIT}


def _read_locked(trigger, now, base, get, page, headers, latency_file, export, live, catch_up_keys=None) -> dict:
    meta = read_meta(base)
    if live and stopped_today(meta, now):
        return {"result": "stopped", "status": STATUS_STOPPED, "line": LINE_STOPPED, "reason": meta.get("reason"),
                "seconds_until": None, "fallback": FALLBACK}
    if live:
        wait = wait_seconds(meta, trigger, now)
        if wait > 0:
            return {"result": "spaced", "status": meta.get("status"), "line": status_line(meta, now),
                    "seconds_until": wait}
        meta = {**meta, "last_live_read_utc": _iso(now), "last_trigger": trigger}
        if trigger == "button":
            meta["last_button_read_utc"] = _iso(now)
        _write(base, None, meta)                      # the spacing counts from the attempt, whatever its answer
        with tempfile.TemporaryDirectory() as tmp:
            body_p, hdr_p = Path(tmp) / "calendar.html", Path(tmp) / "calendar.headers"
            code = get(PAGE_URL, body_p, hdr_p)
            raw = body_p.read_bytes() if body_p.exists() else b""
            headers = hdr_p.read_text(encoding="latin-1") if hdr_p.exists() else ""
        text = raw[:200000].decode("latin-1")
        refused = None
        if code != 200:
            where = cal.header_value(headers, "location")
            refused = f"HTTP {code}" + (f" (redirect to {where})" if where else "")
        elif cal.is_challenge(text) and not BLOCK.search(text):
            refused = "a challenge page"
        if refused:
            meta.update({"status": STATUS_STOPPED, "reason": f"calendar page refused: {refused}",
                         "stopped_date": now.astimezone(NY).date().isoformat(), "stopped_utc": _iso(now)})
            _write(base, None, meta)
            return {"result": "stopped", "status": STATUS_STOPPED, "line": LINE_STOPPED, "reason": meta["reason"],
                    "seconds_until": None, "fallback": FALLBACK, "http": code}
    else:
        raw = page or b""
    try:
        events = parse_page(raw, headers)
    except PageFormatError as exc:
        meta.update({"status": STATUS_FORMAT, "reason": str(exc), "format_changed_utc": _iso(now)})
        _write(base, None, meta)
        return {"result": "format changed", "status": STATUS_FORMAT, "line": LINE_FORMAT, "reason": str(exc),
                "seconds_until": wait_seconds(meta, trigger, now) if live else 0}
    decoded = raw.decode(charset_of(headers, raw), errors="replace")
    try:
        link = cal.export_link(decoded)
        meta.update({"export_link": link, "export_version": cal.link_version(link), "page_read_utc": _iso(now)})
    except cal.CalendarError:
        link = None
    exp = export if export is not None else cal.load_events(base)
    old = load_actuals(base)
    joined = join(events, exp[exp["week"].isin({e["week"] for e in events})] if len(exp) else exp, old)
    m = merge(joined, old, now)
    previous_ok = _parse(meta.get("last_ok_read_utc"))
    logged = _latency(m.new_actuals, now, previous_ok, trigger, latency_file)
    with_actual = sum(1 for e in events if e["actual_text"])
    meta.update({"status": STATUS_OK, "reason": "", "last_ok_read_utc": _iso(now), "last_ok_trigger": trigger,
                 "events": len(events), "with_actual": with_actual,
                 "page_only": sum(1 for e in joined if e["page_only"]),
                 "weeks": sorted({e["week"] for e in events}), "charset": charset_of(headers, raw),
                 "export_link_found": bool(link), "source": "Forex Factory calendar page (Fair Economy, Inc.); "
                                                            "for personal use (decision 109(1))"})
    if not live:
        meta["fetched_from"] = net.LOCAL_FILES
    if trigger == "load" and catch_up_keys:
        _count_catch_up(meta, now, catch_up_keys, m.rows)
    _write(base, m.rows, meta)
    return {"result": "ok", "status": STATUS_OK, "line": status_line(meta, now), "trigger": trigger,
            "seconds_until": wait_seconds(meta, "button", now) if live else 0, "events": len(events),
            "with_actual": with_actual, "new_actuals": [r["title"] + " (" + r["currency"] + ")" for r in m.new_actuals],
            "revised": len(m.revised), "page_only": meta["page_only"], "latency_logged": logged,
            "export_link": link}


def import_pages(folder: Path, base: Path | None = None) -> list[dict]:
    """`fetch-calendar --from-dir` (decision 110 A10): every *.html in the folder, parsed by the page parser and stored
    with trigger from-dir. A page that is not usable is refused (nothing written for it)."""
    out = []
    for f in sorted(Path(folder).glob("*.htm*")):
        raw = f.read_bytes()
        if cal.is_challenge(raw[:200000].decode("latin-1")) and not BLOCK.search(raw.decode("latin-1")):
            raise cal.CalendarError(f"{f.name}: a challenge page; nothing written")
        try:
            parse_page(raw)
        except PageFormatError as exc:
            raise cal.CalendarError(f"{f.name}: format changed ({exc}); nothing written") from None
        r = read_page_actuals("from-dir", base=base, page=raw)
        out.append({"file": f.name, **r})
    return out


# ---------------------------------------------------------------------------
# A8: the surprise; the view of one event's actual
# ---------------------------------------------------------------------------

def surprise(actual_text: str, forecast_text: str) -> dict | None:
    """Decision 110 A8: actual − forecast when both are plain numbers with the same unit; shown at the forecast's
    published decimals with a sign, a value that rounds to zero without one (decision 85(3))."""
    from .calendar_link import decimals
    from .curves_slopes import fmt_signed
    av, au = cal.parse_number(actual_text)
    fv, fu = cal.parse_number(forecast_text)
    if av is None or fv is None or au != fu:
        return None
    places = decimals(forecast_text, default=0)
    diff = av - fv
    return {"value": round(diff, 10), "unit": au, "decimals": places, "text": fmt_signed(diff, places, "") + au}


def by_uid(base: Path | None = None, weeks: set[str] | None = None) -> tuple[dict[str, dict], list[dict]]:
    """Stored page rows: joined ones by export uid, and the page-only ones."""
    df = load_actuals(base)
    if weeks is not None and len(df):
        df = df[df["week"].isin(weeks)]
    rows = df.to_dict("records")
    return {r["uid"]: r for r in rows if r["uid"]}, [r for r in rows if not r["uid"]]


def actual_block(r: dict | None, forecast_text: str) -> dict | None:
    if not r:
        return None
    f = lambda s: float(s) if s not in ("", None) else None
    i = lambda s: int(s) if s not in ("", None) else None
    return {"text": r["actual_text"] or None, "value": f(r["actual_value"]), "unit": r["actual_unit"],
            "better_worse": i(r["actual_better_worse"]),
            "revision": ({"text": r["revision_text"], "value": f(r["revision_value"]), "unit": r["revision_unit"],
                          "better_worse": i(r["revision_better_worse"])} if r["revision_text"] else None),
            "surprise": surprise(r["actual_text"], forecast_text) if r["actual_text"] else None,
            "first_seen_utc": r["first_seen_utc"] or None, "revised_utc": r["revised_utc"] or None,
            "page_id": r["page_id"], "time_label": r["time_label"], "timed": bool(r["timed"]),
            "page_impact": r["impact"], "page_only": bool(r["page_only"])}


def qualifies(e: dict, currencies: set[str]) -> bool:
    """Decision 110(3): a timed event in the watched currencies with a non-empty forecast or previous, any impact.
    `e` holds currency, timed, forecast_text, previous_text."""
    return (e["currency"] in currencies and bool(e.get("timed"))
            and bool((e.get("forecast_text") or "").strip() or (e.get("previous_text") or "").strip()))
