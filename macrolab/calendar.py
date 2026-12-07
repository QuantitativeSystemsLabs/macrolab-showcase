"""Release calendar, step C-1 (build spec decisions 47, 58, 59): parser, storage and the data behind `/calendar`.

Source: Forex Factory's "Weekly Export" (Fair Economy, Inc.), JSON, linked from https://www.forexfactory.com/calendar,
for Anvith's personal use (decision 59). Every event has `title`, `country` (a currency code), `date` (ISO 8601 with
offset, New York time as published), `impact`, `forecast` and `previous`; the export has no actual values.

Storage is git-ignored (`data/calendar/`, decision 59(2)): `raw/<week-start>.json` (the export exactly as received),
`events.csv` (normalised, all stored weeks) and `calendar.meta.json`. Weeks run Sunday to Saturday (New York); a new
copy of a week replaces that week's rows, past weeks stay.

    python -m macrolab.cli fetch-calendar                     # live: the calendar page, then its JSON export link
    python -m macrolab.cli fetch-calendar --from-dir <folder>  # fallback (59(7)): files saved from a browser

MacroLab's client rules apply (decision 58(5), Section 4.2): its own User-Agent, one request at a time, stop on the
first refusal or challenge page, never a workaround; the export link is used exactly as published (with `version`).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

import pandas as pd

from . import net
from .curves import USER_AGENT
from .series import DATA_DIR, utc_now_iso

NY = ZoneInfo("America/New_York")
CAL_DIR = DATA_DIR / "calendar"
CALENDAR_PAGE = "https://www.forexfactory.com/calendar"
CREDIT = "Source: Forex Factory weekly export (Fair Economy, Inc.); for personal use"
FALLBACK = ("Fallback (decision 59(7)): open https://www.forexfactory.com/calendar in your browser, click \"JSON\" under "
            "\"Weekly Export\", save the file to a folder, then run "
            "python -m macrolab.cli fetch-calendar --from-dir <folder>")
REQUIRED = ("title", "country", "date", "impact")
FIELDS = ("title", "country", "date", "impact", "forecast", "previous")
IMPACT_ORDER = {"High": 0, "Medium": 1, "Low": 2, "Holiday": 3}
TYPES = ("inflation", "growth", "labour", "central bank and speeches", "surveys", "housing", "other")
COLUMNS = ["week", "uid", "title", "currency", "country_from_title", "impact", "type", "forecast_text", "forecast_value",
           "forecast_unit", "previous_text", "previous_value", "previous_unit", "time_raw", "time_utc"]
HERE = Path(__file__).parent
NUMBER = re.compile(r"^([+-]?\d+(?:\.\d+)?)(%|K|M|B|T)?$")


class CalendarError(RuntimeError):
    """A calendar file or download could not be used. Nothing is written."""


# ---------------------------------------------------------------------------
# Hand-checked tables (exact matches only; anything else stays empty or "other")
# ---------------------------------------------------------------------------

def load_tables(countries: Path | None = None, types: Path | None = None) -> tuple[dict[str, str], dict[tuple[str, str], str]]:
    c = json.loads((countries or HERE / "calendar_countries.json").read_text(encoding="utf-8"))
    t = json.loads((types or HERE / "calendar_types.json").read_text(encoding="utf-8"))
    prefixes = {k: v for k, v in c["prefixes"].items()}
    by_title: dict[tuple[str, str], str] = {}
    for currency, entries in t["types"].items():
        for title, kind in entries.items():
            if kind not in TYPES:
                raise CalendarError(f"calendar_types.json: unknown type {kind!r} for {currency} {title!r}")
            by_title[(currency, title)] = kind
    return prefixes, by_title


PREFIXES, TYPE_OF = load_tables()


def country_from_title(title: str, prefixes: dict[str, str] | None = None) -> str:
    """'German PPI m/m' -> 'DE' when 'German' is in the prefix table; otherwise empty (never guessed)."""
    first = title.split(" ", 1)[0]
    return (prefixes or PREFIXES).get(first, "")


UNLISTED = "unlisted"


def type_of(currency: str, title: str, table: dict | None = None) -> str:
    """The hand-checked type; a title not in calendar_types.json is "unlisted" (decision 109(4c)), shown muted."""
    return (table or TYPE_OF).get((currency, title), UNLISTED)


def unlisted_titles(events) -> list[tuple[str, str]]:
    """The distinct (currency, title) of stored events that calendar_types.json does not list (decision 109(4c))."""
    return sorted({(r["currency"], r["title"]) for r in events if (r["currency"], r["title"]) not in TYPE_OF})


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

def parse_number(text: str) -> tuple[float | None, str]:
    """'0.3%' -> (0.3, '%'); '25.5K' -> (25.5, 'K'); '-0.90T' -> (-0.9, 'T'); '28.8' -> (28.8, ''); anything else
    (empty, '<1.0%', '3.00|3.25', words) -> (None, '')."""
    m = NUMBER.match((text or "").strip())
    if not m:
        return None, ""
    return float(m.group(1)), m.group(2) or ""


def week_start(t: dt.datetime) -> dt.date:
    """The Sunday that starts the New York week containing `t`."""
    d = t.astimezone(NY).date()
    return d - dt.timedelta(days=(d.weekday() + 1) % 7)


@dataclass
class Parsed:
    week: dt.date
    events: pd.DataFrame
    duplicates: list[str]
    unlisted_titles: list[tuple[str, str]]   # not in calendar_types.json: typed "unlisted", listed for review


def parse_export(text: str | bytes) -> Parsed:
    """The weekly JSON export -> normalised rows. Refuses a file that is not a list of events with the required
    fields, or whose events span more than one Sunday-Saturday week (New York)."""
    try:
        doc = json.loads(text)
    except ValueError as exc:
        raise CalendarError(f"not JSON: {exc}") from None
    if not isinstance(doc, list) or not doc:
        raise CalendarError("not a Forex Factory weekly export: expected a non-empty list of events")
    rows, weeks, seen, dups, other = [], set(), set(), [], set()
    for i, e in enumerate(doc):
        if not isinstance(e, dict):
            raise CalendarError(f"event {i} is not an object")
        missing = [f for f in REQUIRED if not str(e.get(f) or "").strip()]
        if missing:
            raise CalendarError(f"event {i} lacks {missing}: not a Forex Factory weekly export")
        try:
            t = dt.datetime.fromisoformat(e["date"])
        except ValueError:
            raise CalendarError(f"event {i}: unreadable date {e['date']!r}") from None
        if t.tzinfo is None:
            raise CalendarError(f"event {i}: date {e['date']!r} has no offset")
        utc = t.astimezone(dt.timezone.utc)
        weeks.add(week_start(t))
        title, cur = e["title"].strip(), e["country"].strip()
        uid = hashlib.sha1(f"{title}|{cur}|{utc:%Y-%m-%dT%H:%M:%SZ}".encode()).hexdigest()[:16]
        if uid in seen:
            dups.append(f"{cur} {title} {utc:%Y-%m-%dT%H:%MZ}")
        seen.add(uid)
        kind = type_of(cur, title)
        if (cur, title) not in TYPE_OF:          # unlisted: typed "unlisted" and reported for review (109(4c))
            other.add((cur, title))
        fv, fu = parse_number(str(e.get("forecast") or ""))
        pv, pu = parse_number(str(e.get("previous") or ""))
        rows.append({"uid": uid, "title": title, "currency": cur, "country_from_title": country_from_title(title),
                     "impact": e["impact"].strip(), "type": kind, "forecast_text": str(e.get("forecast") or ""),
                     "forecast_value": fv, "forecast_unit": fu, "previous_text": str(e.get("previous") or ""),
                     "previous_value": pv, "previous_unit": pu, "time_raw": e["date"],
                     "time_utc": f"{utc:%Y-%m-%dT%H:%M:%SZ}"})
    if len(weeks) != 1:
        raise CalendarError(f"events span {len(weeks)} weeks ({', '.join(sorted(map(str, weeks)))}): not one weekly export")
    week = weeks.pop()
    df = pd.DataFrame(rows)
    df.insert(0, "week", week.isoformat())
    df = df.drop_duplicates("uid").sort_values(["time_utc", "currency", "title"]).reset_index(drop=True)
    return Parsed(week, df[COLUMNS], dups, sorted(other))


# ---------------------------------------------------------------------------
# Storage (git-ignored data/calendar/)
# ---------------------------------------------------------------------------

def _csv(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False, float_format="%.10g", lineterminator="\n").encode("utf-8")


def load_events(base: Path | None = None) -> pd.DataFrame:
    p = Path(base or CAL_DIR) / "events.csv"
    if not p.exists():
        return pd.DataFrame(columns=COLUMNS)
    return pd.read_csv(p, dtype=str, keep_default_na=False)


def store(raw: bytes, parsed: Parsed, meta_extra: dict[str, Any], base: Path | None = None,
          top: dict[str, Any] | None = None) -> list[Path]:
    """Write raw/<week>.json (as received), replace that week's rows in events.csv, update the meta. Atomic and
    byte-stable (update.write_files): storing the same export again leaves raw/ and events.csv untouched and only
    records the check in the meta (`unchanged_since`). The caller holds the update lock
    (every `fetch-*` command takes it in cli.main)."""
    from .update import meta_bytes, write_files

    base = Path(base or CAL_DIR)
    (base / "raw").mkdir(parents=True, exist_ok=True)
    wk = parsed.week.isoformat()
    old = load_events(base)
    new = parsed.events.copy()
    for c in ("forecast_value", "previous_value"):
        new[c] = new[c].map(lambda v: "" if v is None or pd.isna(v) else "%.10g" % v)
    merged = pd.concat([old[old["week"] != wk], new.astype(str)], ignore_index=True)
    merged = merged.sort_values(["week", "time_utc", "currency", "title"]).reset_index(drop=True)
    mp = base / "calendar.meta.json"
    meta = json.loads(mp.read_text(encoding="utf-8")) if mp.exists() else {}
    weeks = meta.get("weeks", {})
    raw_p = base / "raw" / f"{wk}.json"
    old_entry = weeks.get(wk, {})
    same = raw_p.exists() and raw_p.read_bytes() == raw and bool(old_entry)
    weeks[wk] = {"week_start": wk, "week_end": (parsed.week + dt.timedelta(days=6)).isoformat(),
                 "events": int(len(parsed.events)), "duplicates": parsed.duplicates,
                 "retrieved_utc": utc_now_iso(), **meta_extra}
    if same:   # the export had not changed: data files stay as they are; the meta records the check
        weeks[wk]["unchanged_since"] = old_entry.get("unchanged_since") or old_entry.get("retrieved_utc")
    meta = {**meta, **(top or {}), "source": CREDIT, "weeks": dict(sorted(weeks.items())), "latest_week": max(weeks)}
    return write_files([(raw_p, raw), (base / "events.csv", _csv(merged)), (mp, meta_bytes(mp, meta))])


def import_from_dir(folder: Path, base: Path | None = None) -> list[tuple[str, Parsed]]:
    """The fallback (decision 59(7)): every *.json in the folder, whatever its name; each is checked as a weekly
    export (refused files write nothing) and stored as a live fetch would be."""
    folder = Path(folder)
    files = sorted(folder.glob("*.json"))
    if not files:
        raise CalendarError(f"no .json files in {folder}")
    checked = []
    for f in files:                       # every file is checked before anything is written
        raw = f.read_bytes()
        try:
            checked.append((f.name, raw, parse_export(raw)))
        except CalendarError as exc:
            raise CalendarError(f"{f.name}: {exc}; nothing written") from None
    for name, raw, parsed in checked:
        store(raw, parsed, {"fetched_from": net.LOCAL_FILES, "file": name}, base)
    return [(name, parsed) for name, _, parsed in checked]


# ---------------------------------------------------------------------------
# Live fetch (each request approved by Anvith; decision 59(6))
# ---------------------------------------------------------------------------

CHALLENGE = re.compile(r"just a moment|cf-browser-verification|challenge-form|/cdn-cgi/challenge-platform/h/", re.I)
EXPORT_LINK = re.compile(r'href="(https://nfs\.faireconomy\.media/ff_calendar_thisweek\.json\?version=[0-9a-f]+)"')


LIVE_PLAN = [("calendar page", "GET " + CALENDAR_PAGE + " (for the current 'Weekly Export' JSON link)"),
             ("weekly export", "GET that JSON link, exactly as published (with its version code)")]


def export_link(page: str) -> str:
    """The "Weekly Export" JSON link exactly as published on the calendar page."""
    if "Weekly Export" not in page:
        raise CalendarError("no 'Weekly Export' panel on the calendar page")
    m = EXPORT_LINK.search(page)
    if not m:
        raise CalendarError("no JSON link in the 'Weekly Export' panel")
    return html.unescape(m.group(1))


def curl_get(url: str, dest: Path, headers: Path | None = None, extra: dict[str, str] | None = None) -> int:
    """One GET with MacroLab's honest client; returns the HTTP status (0 when no answer). `extra` request headers are
    only the conditional If-None-Match (decision 59(4))."""
    cmd = ["-4", "-sS", "-L", "--max-time", "60", "-A", USER_AGENT, "-o", str(dest), "-w", "%{http_code}"]
    if headers is not None:
        cmd[0:0] = ["-D", str(headers)]
    for k, v in (extra or {}).items():
        cmd += ["-H", f"{k}: {v}"]
    r = net.run_curl(cmd + [url], capture_output=True, text=True)
    return int(r.stdout.strip()) if r.stdout.strip().isdigit() else 0


def header_value(text: str, name: str) -> str | None:
    """A response header from curl's -D dump; after redirects, the last response's value."""
    found = re.findall(rf"^{name}:\s*(.+?)\s*$", text or "", re.I | re.M)
    return found[-1] if found else None


def is_challenge(text: str) -> bool:
    return bool(CHALLENGE.search(text or ""))


def link_version(link: str | None) -> str | None:
    m = re.search(r"[?&]version=([0-9a-f]+)", link or "")
    return m.group(1) if m else None


def link_state(meta: dict) -> dict:
    """The export link, ETag and page-read time the refresh works from. Top-level meta fields (written from C-2 on);
    for a store written by C-1 they are taken from the latest downloaded week's entry (each C-1 download read the
    calendar page first)."""
    weeks = meta.get("weeks", {})
    dl = [w for w in weeks.values() if w.get("export_link")]
    last = max(dl, key=lambda w: w.get("retrieved_utc") or "") if dl else {}
    c1 = "export_link" not in meta          # a store written only by C-1: every download there read the page first
    read_utc = meta.get("page_read_utc") or (
        last.get("retrieved_utc") if c1 and last.get("fetched_from") == "download" else None)
    read_week = meta.get("page_read_week")
    if read_week is None and read_utc:
        read_week = week_start(dt.datetime.fromisoformat(read_utc.replace("Z", "+00:00"))).isoformat()
    link = meta.get("export_link") or last.get("export_link")
    return {"export_link": link, "export_version": link_version(link),
            "etag": meta.get("etag") or last.get("etag"), "last_modified": meta.get("last_modified") or last.get("last_modified"),
            "page_read_utc": read_utc, "page_read_week": read_week, "week_last_stored": meta.get("latest_week")}


def fetch_live(tmp: Path, get: Callable[..., int] = curl_get, base: Path | None = None,
               log: Callable[[str], None] = print) -> Parsed:
    """Two requests: the calendar page (for the current export link), then that link. Stops on the first refusal or
    challenge page (CalendarError naming the fallback)."""
    tmp = Path(tmp)
    tmp.mkdir(parents=True, exist_ok=True)
    page_p = tmp / "calendar.html"
    code = get(CALENDAR_PAGE, page_p)
    size = page_p.stat().st_size if page_p.exists() else 0
    log(f"  calendar page: HTTP {code}, {size} bytes")
    page = page_p.read_text(encoding="utf-8", errors="replace") if page_p.exists() else ""
    if code != 200 or (CHALLENGE.search(page) and "Weekly Export" not in page):
        raise CalendarError(f"calendar page refused (HTTP {code}) or a challenge page; stopped. {FALLBACK}")
    link = export_link(page)
    raw_p, hdr_p = tmp / "week.json", tmp / "week.headers"
    code = get(link, raw_p, hdr_p)
    raw = raw_p.read_bytes() if raw_p.exists() else b""
    log(f"  weekly export: HTTP {code}, {len(raw)} bytes")
    if code != 200 or CHALLENGE.search(raw[:2000].decode("utf-8", "replace")):
        raise CalendarError(f"weekly export refused (HTTP {code}) or a challenge page; stopped. {FALLBACK}")
    hdr = hdr_p.read_text(encoding="latin-1") if hdr_p.exists() else ""
    etag, lm = header_value(hdr, "etag"), header_value(hdr, "last-modified")
    parsed = parse_export(raw)
    now = dt.datetime.now(dt.timezone.utc)
    store(raw, parsed, {"export_link": link, "etag": etag, "last_modified": lm, "fetched_from": "download"}, base,
          top={"export_link": link, "export_version": link_version(link), "etag": etag, "last_modified": lm,
               "page_read_utc": f"{now:%Y-%m-%dT%H:%M:%SZ}", "page_read_week": week_start(now).isoformat()})
    return parsed


# ---------------------------------------------------------------------------
# API views
# ---------------------------------------------------------------------------

def current_week(now: dt.datetime | None = None) -> str:
    return week_start(now or dt.datetime.now(dt.timezone.utc)).isoformat()


def weeks(base: Path | None = None) -> list[str]:
    ev = load_events(base)
    return sorted(ev["week"].unique().tolist()) if len(ev) else []


def _event(r: dict) -> dict:
    t = dt.datetime.fromisoformat(r["time_utc"].replace("Z", "+00:00")).astimezone(NY)
    return {**{k: r[k] for k in ("uid", "title", "currency", "country_from_title", "impact",
                                 "forecast_text", "previous_text", "time_raw", "time_utc")},
            "type": type_of(r["currency"], r["title"]),     # decision 109(4): read from the table now, not as stored
            "forecast_value": float(r["forecast_value"]) if r["forecast_value"] else None,
            "forecast_unit": r["forecast_unit"],
            "previous_value": float(r["previous_value"]) if r["previous_value"] else None,
            "previous_unit": r["previous_unit"],
            "date_ny": t.date().isoformat(), "time_ny": t.strftime("%H:%M"), "tz_ny": t.strftime("%Z"),
            "impact_rank": IMPACT_ORDER.get(r["impact"], 9), "timed": r["impact"] != "Holiday",
            "actual": None, "page_only": False}


def _page_only_event(r: dict) -> dict:
    """A page event with no export match (decision 110(1)): shown, marked "added after the export"."""
    t = dt.datetime.fromisoformat(r["time_utc"].replace("Z", "+00:00")).astimezone(NY)
    fv, fu = parse_number(r["forecast_text"])
    pv, pu = parse_number(r["previous_text"])
    return {"uid": "p" + r["page_id"], "title": r["title"], "currency": r["currency"],
            "country_from_title": country_from_title(r["title"]), "impact": r["impact"],
            "forecast_text": r["forecast_text"], "previous_text": r["previous_text"], "time_raw": r["time_utc"],
            "time_utc": r["time_utc"], "type": type_of(r["currency"], r["title"]),
            "forecast_value": fv, "forecast_unit": fu, "previous_value": pv, "previous_unit": pu,
            "date_ny": t.date().isoformat(), "time_ny": t.strftime("%H:%M"), "tz_ny": t.strftime("%Z"),
            "impact_rank": IMPACT_ORDER.get(r["impact"], 9), "timed": bool(r["timed"]), "actual": None,
            "page_only": True}


def with_actuals(events: list[dict], weeks: set[str], base: Path | None = None) -> list[dict]:
    """Decision 110: each export event gains its page row's actual (A7); the page's impact replaces the export's
    where the page has the event (110(3)); page-only events are added. Returns the full list, in time order."""
    from . import calendar_page as cp
    joined, page_only = cp.by_uid(base, weeks)
    out = list(events)
    for r in page_only:
        out.append(_page_only_event(r))
    for e in out:
        r = joined.get(e["uid"]) if not e["page_only"] else next(
            (x for x in page_only if "p" + x["page_id"] == e["uid"]), None)
        if r is None:
            continue
        if not e["page_only"] and r["impact"] and r["impact"] != e["impact"]:
            e["impact_export"] = e["impact"]
            e["impact"] = r["impact"]
            e["impact_rank"] = IMPACT_ORDER.get(r["impact"], 9)
        e["timed"] = bool(r["timed"])
        e["actual"] = cp.actual_block(r, e["forecast_text"])
    return sorted(out, key=lambda e: (e["time_utc"], e["currency"], e["title"]))


def _cross_checks(events: list[dict], now: dt.datetime, link_bases=None, map_path: Path | None = None) -> None:
    from . import calendar_link as cl
    try:
        table = cl.load_map(map_path, link_bases)
    except (cl.MapError, ValueError, KeyError):
        table = None
    for e in events:
        e["cross_check"] = cl.cross_check(e, e.get("actual"), now, table, link_bases) if table else None


def _with_links(events: list[dict], now: dt.datetime, link_bases=None, map_path: Path | None = None) -> str | None:
    """Adds each event's `macrolab` block (decision 61, B1); returns the map error, if the table cannot be used."""
    from . import calendar_link as cl
    try:
        table = cl.load_map(map_path, link_bases)
    except (cl.MapError, ValueError, KeyError) as exc:
        for e in events:
            e["macrolab"] = None
        return f"calendar_map.json not used: {exc}"
    for e in events:
        e["macrolab"] = cl.link(e, now, table, link_bases)
    return None


def week_view(week: str | None = None, base: Path | None = None, now: dt.datetime | None = None,
              link_bases=None, map_path: Path | None = None) -> dict:
    now = now or dt.datetime.now(dt.timezone.utc)
    ev = load_events(base)
    stored = sorted(ev["week"].unique().tolist()) if len(ev) else []
    wk = week or current_week(now)
    rows = ev[ev["week"] == wk]
    out = with_actuals([_event(r) for r in rows.to_dict("records")], {wk}, base)
    map_error = _with_links(out, now, link_bases, map_path) if out else None
    if out:
        _cross_checks(out, now, link_bases, map_path)
    earlier, later = [w for w in stored if w < wk], [w for w in stored if w > wk]
    today = now.astimezone(NY).date()
    meta_p = Path(base or CAL_DIR) / "calendar.meta.json"
    meta = json.loads(meta_p.read_text(encoding="utf-8")) if meta_p.exists() else {}
    return {"week": wk, "week_end": (dt.date.fromisoformat(wk) + dt.timedelta(days=6)).isoformat(),
            "stored": wk in stored, "fetched": bool(stored), "events": out,
            "today": today.isoformat(), "tomorrow": (today + dt.timedelta(days=1)).isoformat(),
            "previous_week": earlier[-1] if earlier else None, "next_week": later[0] if later else None,
            "weeks": stored, "credit": CREDIT, "fallback": FALLBACK,
            "week_meta": meta.get("weeks", {}).get(wk), "map_error": map_error,
            "actuals": actuals_status(base, now)}


def actuals_status(base: Path | None = None, now: dt.datetime | None = None) -> dict:
    """Decision 110 B4: the actuals part of the calendar's status, for the freshness line and the Source dot."""
    from . import calendar_page as cp
    now = now or dt.datetime.now(dt.timezone.utc)
    m = cp.read_meta(base)
    st = m.get("status")
    stopped = st == cp.STATUS_STOPPED and cp.stopped_today(m, now)
    return {"status": "stopped" if stopped else (st if st != cp.STATUS_STOPPED else cp.STATUS_OK if m.get("last_ok_read_utc") else None),
            "line": cp.status_line(m, now), "reason": m.get("reason") or None, "last_ok_read_utc": m.get("last_ok_read_utc"),
            "dot": "red" if stopped else "amber" if st == cp.STATUS_FORMAT else None,
            "fallback": cp.FALLBACK if stopped else None}


def strip_view(currencies: list[str] | None = None, base: Path | None = None, now: dt.datetime | None = None,
               link_bases=None, map_path: Path | None = None) -> dict:
    """The `/curves` strip (decision 62(3)): today's High-impact events (past ones muted, with MacroLab's actual where
    mapped), then tomorrow's, at most 6.
    Stored data only. `fetched` is False when no calendar is stored (the strip then shows nothing)."""
    from . import calendar_link as cl
    now = now or dt.datetime.now(dt.timezone.utc)
    ev = load_events(base)
    if not len(ev):
        return {"fetched": False, "events": [], "currencies": currencies or []}
    cur = currencies or ["USD", "EUR", "GBP", "JPY"]
    today = now.astimezone(NY).date()
    weeks = {week_start(dt.datetime.combine(d, dt.time(12), NY)).isoformat()
             for d in (today, today + dt.timedelta(days=1))}
    events = with_actuals([_event(r) for r in ev[ev["week"].isin(weeks)].to_dict("records")], weeks, base)
    try:
        table = cl.load_map(map_path, link_bases)
    except (cl.MapError, ValueError, KeyError):
        table = None                                      # the strip still lists events, without actuals
    return {"fetched": True, "currencies": cur, "events": cl.strip(events, cur, now, table=table, b=link_bases),
            "today": today.isoformat(), "tomorrow": (today + dt.timedelta(days=1)).isoformat()}
