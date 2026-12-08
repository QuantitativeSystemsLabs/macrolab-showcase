"""Decision 179 (brief b1, memo items 6-7): the credit-spread store, local and never deleting a row.

Two daily FRED series, fetched through `fetch_fred`'s request path (curl over IPv4, an honest User-Agent):

- ``BAMLH0A0HYM2``: ICE BofA US High Yield Index option-adjusted spread, percent, daily close. Since April 2026 FRED
  keeps only three years of it, so a date FRED stops publishing is kept here as it was last published.
- ``BAA10Y``: Moody's seasoned Baa corporate bond yield minus the 10-year Treasury constant maturity, percent, daily.

Storage: ``data/credit/<id>.csv`` (``date,value_pct,first_seen,last_seen``, LF) and ``data/credit/<id>.meta.json``,
git-ignored, never committed, never shared and read by no cloud job (decision 179(3); AI Systems register 13.41, 13.57).
Values are kept as the text FRED publishes. ``first_seen`` and ``last_seen`` are New York dates, so a second run on
the same day writes the same bytes.

Merge rule (never delete):
- a date the source still publishes takes the source's value and its ``last_seen`` moves to the run date; a changed
  value is a revision, logged to ``logs/credit_revisions.jsonl`` (date, old, new, run time), and the new value is kept;
- a date the source no longer publishes keeps its stored row unchanged;
- a missing marker (FRED writes an empty value, formerly ".") never overwrites a stored number, and never creates a row.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
from dataclasses import dataclass
from pathlib import Path

SERIES: dict[str, dict] = {
    "BAMLH0A0HYM2": {
        "name": "ICE BofA US High Yield Index option-adjusted spread",
        "publisher": "ICE Data Indices, LLC",
        "label": "high-yield option-adjusted spread (ICE BofA US High Yield Index)",
        "units": "percent",
        "frequency": "daily, close",
        "window_note": "FRED keeps only the last three years of observations (since April 2026)",
    },
    "BAA10Y": {
        "name": "Moody's seasoned Baa corporate bond yield relative to the 10-year Treasury constant maturity",
        "publisher": "Moody's via FRED (the spread computed by the Federal Reserve Bank of St. Louis)",
        "label": ("investment grade (Baa), seasoned long-maturity corporate bonds over the 10-year Treasury, so the "
                  "maturities differ"),
        "units": "percent",
        "frequency": "daily",
        "window_note": "full history from 1986-01-02",
    },
}
IDS = tuple(SERIES)
LICENCE = ("stored locally under the publisher's terms; not committed or shared, AI Systems register 13.41, 13.57; "
           "decision 179")
COLUMNS = ("date", "value_pct", "first_seen", "last_seen")
MISSING = {"", "."}
REVISIONS_NAME = "credit_revisions.jsonl"
NO_STORE = "no credit store: copy it from the primary machine, or run fetch-credit --init"   # decision 180(3)


class CreditError(RuntimeError):
    pass


def credit_dir() -> Path:
    from . import series as sr
    return sr.DATA_DIR / "credit"


def csv_path(sid: str, base: Path) -> Path:
    return Path(base) / f"{sid}.csv"


def meta_path(sid: str, base: Path) -> Path:
    return Path(base) / f"{sid}.meta.json"


def parse(text: str, sid: str) -> list[tuple[str, str | None]]:
    """FRED's CSV as published: [(YYYY-MM-DD, value text or None for a missing marker)], in date order."""
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    if not rows or len(rows[0]) != 2 or rows[0][1] != sid:
        raise CreditError(f"{sid}: unexpected FRED header {rows[0] if rows else None!r}")
    out, seen = [], set()
    for r in rows[1:]:
        if not r:
            continue
        if len(r) != 2:
            raise CreditError(f"{sid}: malformed row {r!r}")
        d, v = r[0].strip(), r[1].strip()
        dt.date.fromisoformat(d)
        if d in seen:
            raise CreditError(f"{sid}: duplicate date {d}")
        seen.add(d)
        if v in MISSING:
            out.append((d, None))
            continue
        float(v)                                    # a value must be a number; FRED's own text is kept
        out.append((d, v))
    return sorted(out)


def read_store(sid: str, base: Path) -> dict[str, dict]:
    p = csv_path(sid, base)
    if not p.exists():
        return {}
    rows = list(csv.DictReader(io.StringIO(p.read_text(encoding="utf-8"))))
    return {r["date"]: dict(r) for r in rows}


@dataclass
class MergeResult:
    rows: dict[str, dict]
    added: int
    revised: int
    kept_unpublished: int
    revisions: list[dict]


def merge(stored: dict[str, dict], fetched: list[tuple[str, str | None]], run_date: str, run_utc: str,
          sid: str) -> MergeResult:
    rows = {d: dict(r) for d, r in stored.items()}
    published = {d for d, v in fetched if v is not None}
    added = revised = 0
    revisions = []
    for d, v in fetched:
        if v is None:                                  # a missing marker never overwrites, never creates
            continue
        old = rows.get(d)
        if old is None:
            rows[d] = {"date": d, "value_pct": v, "first_seen": run_date, "last_seen": run_date}
            added += 1
            continue
        if float(old["value_pct"]) != float(v):
            revisions.append({"series": sid, "date": d, "old": old["value_pct"], "new": v, "run_utc": run_utc})
            old["value_pct"] = v
            revised += 1
        elif old["value_pct"] != v:                    # the same number written differently: FRED's text wins
            old["value_pct"] = v
        old["last_seen"] = run_date
    lost = set(stored) - set(rows)
    if lost:                                           # impossible by construction; stop 4 of the brief
        raise CreditError(f"{sid}: the merge would drop stored dates {sorted(lost)[:3]}")
    kept = sum(1 for d in stored if d not in published)
    return MergeResult(rows, added, revised, kept, revisions)


def csv_bytes(rows: dict[str, dict]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(COLUMNS)
    for d in sorted(rows):
        r = rows[d]
        w.writerow([r["date"], r["value_pct"], r["first_seen"], r["last_seen"]])
    return buf.getvalue().encode("utf-8")


def meta_fields(sid: str, rows: dict[str, dict], fetched: list[tuple[str, str | None]], url: str,
                fetched_from: str) -> dict:
    """The meta's content (the `last_update` block is added by the update engine)."""
    s = SERIES[sid]
    window = [d for d, v in fetched if v is not None]
    return {
        "series_id": sid, "name": s["name"], "publisher": s["publisher"], "label": s["label"],
        "units": s["units"], "frequency": s["frequency"], "source": "FRED (Federal Reserve Bank of St. Louis)",
        "source_url": url, "fetched_from": fetched_from, "licence": LICENCE, "window_note": s["window_note"],
        "missing_marker": "empty value (FRED; formerly '.')",
        "store_first": min(rows) if rows else None, "store_last": max(rows) if rows else None,
        "rows": len(rows),
        "window_first": window[0] if window else None, "window_last": window[-1] if window else None,
        "merge_rule": ("never delete: a date FRED still publishes takes its value (a change is logged to "
                       f"logs/{REVISIONS_NAME}); a date FRED no longer publishes is kept; a missing marker never "
                       "overwrites a stored number"),
    }


def append_revisions(log_dir: Path, revisions: list[dict]) -> None:
    if not revisions:
        return
    p = Path(log_dir) / REVISIONS_NAME
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8", newline="\n") as f:
        for r in revisions:
            f.write(json.dumps(r) + "\n")


def freshness_line(metas: dict[str, dict]) -> str:
    """'Credit spreads: BAMLH0A0HYM2 stored from 2023-12-05 (FRED window from 2023-12-05) to 2026-12-03; …'"""
    parts = []
    for sid in IDS:
        m = metas.get(sid) or {}
        if not m.get("store_first"):
            parts.append(f"{sid} not yet captured")
            continue
        parts.append(f"{sid} stored from {m['store_first']} (FRED window from {m.get('window_first') or '—'}) "
                     f"to {m['store_last']}")
    return "Credit spreads: " + "; ".join(parts)


def view(base: Path | None = None) -> dict:
    """GET /api/curves/credit (decision 180, Part 3.3): both stored series for the page, in percent, with their
    publishers and the licence sentence. Local only; the values never leave this machine's server."""
    base = Path(base or credit_dir())
    out = {}
    for sid in IDS:
        rows = read_store(sid, base)
        mp = meta_path(sid, base)
        m = json.loads(mp.read_text(encoding="utf-8")) if mp.exists() else {}
        ds = sorted(rows)
        out[sid] = {"dates": ds, "values": [float(rows[d]["value_pct"]) for d in ds], "label": SERIES[sid]["label"],
                    "name": SERIES[sid]["name"], "publisher": SERIES[sid]["publisher"], "units": "percent",
                    "store_first": m.get("store_first"), "store_last": m.get("store_last"),
                    "window_first": m.get("window_first"), "window_note": SERIES[sid]["window_note"]}
    return {"series": out, "licence": LICENCE,
            "hy_note": "history stored by MacroLab from 2023-12-05; FRED keeps three years"}
