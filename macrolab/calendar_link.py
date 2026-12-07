"""Release calendar C-3 (build spec decision 61): calendar events linked to MacroLab's stored data.

`macrolab/calendar_map.json` is a hand-checked table keyed by exact (currency, title):
- `exact`: the feed's event and a stored series are the same statistic, from the same publisher, with the same
  measure. After the release, the value released **on the event's date** is shown as the actual, labelled with its
  source. ONS releases and Eurostat vintages carry exact release dates: if none matches the event date the status is
  "not yet stored", never a value from a later release. Eurostat's first-released HICP has estimated dates: the
  event's kind (flash or final) picks FLS or FIN, the estimate only orders them. FRED: the vintage whose release is the
  event date when vintages are stored, otherwise the latest stored value for the reference period (labelled so).
- `related`: a link to the panel only, no value.

Nothing here downloads anything (decision 61(6)).
"""

from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
from zoneinfo import ZoneInfo

from . import macro_ea, macro_intl, macro_uk
from . import macro_us as mu
from . import policy as pol

HERE = Path(__file__).parent
MAP_FILE = HERE / "calendar_map.json"

KINDS = ("exact", "related")
PANELS = ("macro", "policy")
AREA_ROWS = {
    "us": {i.key for i in mu.INDICATORS},
    "uk": set(macro_uk.BY_KEY),
    "ea": {r.key for r in macro_ea.ROWS}, "de": {r.key for r in macro_ea.ROWS},
    "fr": {r.key for r in macro_ea.ROWS}, "it": {r.key for r in macro_ea.ROWS},
    "jp": set(macro_intl.BY_KEY),
}
REF_LAGS = {"previous month": ("M", 1), "two months back": ("M", 2), "three months back": ("M", 3),
            "quarter just ended": ("Q", 1), "decision date": ("D", 0),
            # 166(C)(2): Eurostat's unemployment release falls at a month's end (the previous month) or early in the next
            # (two months back); the latest month that ended at least 27 days before the release matches 290 of the 292
            # stored vintages (the two misses, 2001-11-06 and 2007-01-04, are irregular releases).
            "month ended 27+ days before": ("E", 27)}
# Rate decisions (decision 62(1)): the stored policy file and column of each series.
POLICY_SERIES = {"policy:fed_upper": ("fed", "target_upper"), "policy:boe_bank_rate": ("boe", "bank_rate"),
                 "policy:ecb_dfr": ("ecb", "deposit_facility"), "policy:ecb_mrr": ("ecb", "mro")}
DECISION_WINDOW_DAYS = 14
MEASURES = {
    "ons": {"y/y as published", "level as published", "q/q as published"},
    "eurostat:hicp_first_released": {"y/y as published"},
    "eurostat:unemployment_vintages": {"level as published"},
    "eurostat:gdp_vintages": {"q/q plain from levels"},
    "fred": {"y/y from index", "m/m from index", "level as published", "q/q SAAR as published"},   # m/m: 109(4b)
    "policy": {"rate decision"},
}
STATUSES = ("released", "not yet stored", "upcoming", "related")
# What the feed's "previous" refers to (decision 62(2)), required on every exact entry: the prior period (newest release
# before the event), the flash of the same period (a final HICP release; seen 21 Nov 2026: EUR "Final CPI y/y" previous
# 4.0% = the October flash, while September's final was 3.8%), the earlier estimate of the same period (a second GDP
# estimate after the first), or the prior rate decision.
FEED_PREVIOUS = ("prior period", "same period, flash", "same period, earlier estimate", "prior decision")


class MapError(ValueError):
    """calendar_map.json has an entry MacroLab cannot use. Nothing from the table is used."""


@dataclass(frozen=True)
class Bases:
    uk: Path = macro_uk.UK_DIR
    eurostat: Path = macro_ea.MACRO_ROOT
    us: Path = mu.MACRO_DIR
    policy: Path = pol.POLICY_DIR


def _family(series: str) -> str:
    parts = series.split(":")
    if parts[0] == "eurostat" and len(parts) >= 2:
        return f"eurostat:{parts[1]}"
    return parts[0]


def _stored(e: dict, b: Bases) -> bool:
    fam, parts = _family(e["series"]), e["series"].split(":")
    if fam == "ons":
        row = macro_uk.BY_KEY.get(e["row"])
        cdid = parts[1] if len(parts) > 1 else ""
        return bool(row) and cdid in row.cdids and any((Path(b.uk) / f"{cdid}_{ds}.csv").exists() for ds in row.datasets)
    if fam.startswith("eurostat:"):
        return (macro_ea.ea_dir(e["area"], b.eurostat) / f"{parts[1]}.csv").exists()
    if fam == "fred":
        return len(parts) > 1 and parts[1] in mu.SERIES and (Path(b.us) / f"{parts[1]}.csv").exists()
    if fam == "policy":
        bank = POLICY_SERIES.get(e["series"], (None,))[0]
        return bank is not None and (Path(b.policy) / f"{bank}.csv").exists()
    return False


def validate(entries: list[dict], b: Bases | None = None) -> list[dict]:
    """Refuses an unknown kind, area, panel, row, measure or ref_lag, a duplicate (currency, title), a `related` entry
    with a series, an `exact` entry whose series is not stored, and the measure conventions of decision 61(4)."""
    b = b or Bases()
    seen = set()
    for i, e in enumerate(entries):
        who = f"entry {i} ({e.get('currency')} {e.get('title')!r})"
        for f in ("currency", "title", "kind", "area", "panel", "row", "reason"):
            if not str(e.get(f) or "").strip():
                raise MapError(f"{who}: missing {f}")
        key = (e["currency"], e["title"])
        if key in seen:
            raise MapError(f"{who}: duplicate")
        seen.add(key)
        if e["kind"] not in KINDS:
            raise MapError(f"{who}: unknown kind {e['kind']!r}")
        if e["area"] not in AREA_ROWS:
            raise MapError(f"{who}: unknown area {e['area']!r}")
        if e["panel"] not in PANELS:
            raise MapError(f"{who}: unknown panel {e['panel']!r}")
        rows = set(pol.BANKS) if e["panel"] == "policy" else AREA_ROWS[e["area"]]
        if e["row"] not in rows:
            raise MapError(f"{who}: unknown row {e['row']!r} for {e['area']} {e['panel']}")
        if e["kind"] == "related":
            if e.get("series") or e.get("ref_lag"):
                raise MapError(f"{who}: a related entry links to the panel only (no series, no ref_lag)")
            continue
        fp = e.get("feed_previous")
        if not fp:
            raise MapError(f"{who}: missing feed_previous (required on exact entries, decision 62(2))")
        if fp not in FEED_PREVIOUS:
            raise MapError(f"{who}: unknown feed_previous {fp!r}")
        if fp == "same period, flash" and not str(e.get("series", "")).endswith(":FIN"):
            raise MapError(f"{who}: 'same period, flash' applies to a final (FIN) HICP release only")
        if e.get("ref_lag") not in REF_LAGS:
            raise MapError(f"{who}: unknown ref_lag {e.get('ref_lag')!r}")
        fam = _family(str(e.get("series") or ""))
        if fam not in MEASURES:
            raise MapError(f"{who}: unknown series {e.get('series')!r}")
        if fam == "policy":
            # Decision 62(1): a rate decision names one of the stored policy series, on the decision date.
            if e["series"] not in POLICY_SERIES:
                raise MapError(f"{who}: unknown policy series {e['series']!r} ({', '.join(POLICY_SERIES)})")
            if e["panel"] != "policy" or e["row"] != POLICY_SERIES[e["series"]][0]:
                raise MapError(f"{who}: a rate decision belongs to the policy panel of its bank")
            if e["ref_lag"] != "decision date" or fp != "prior decision":
                raise MapError(f"{who}: a rate decision needs ref_lag 'decision date' and feed_previous 'prior decision'")
            if e.get("measure") != "rate decision":
                raise MapError(f"{who}: measure must be 'rate decision'")
            if not _stored(e, b):
                raise MapError(f"{who}: series {e['series']} is not stored")
            continue
        if e["panel"] != "macro":
            raise MapError(f"{who}: only rate decisions use the policy panel")
        if e["ref_lag"] == "decision date" or fp == "prior decision":
            raise MapError(f"{who}: 'decision date' and 'prior decision' are for rate decisions only")
        if fp == "same period, earlier estimate" and fam == "eurostat:hicp_first_released":
            raise MapError(f"{who}: HICP first releases are flash then final: use 'same period, flash'")
        if e.get("measure") not in MEASURES[fam]:
            raise MapError(f"{who}: measure {e.get('measure')!r} does not fit {fam}")
        if not _stored(e, b):
            raise MapError(f"{who}: series {e['series']} is not stored")
        freq = REF_LAGS[e["ref_lag"]][0]
        if (e["row"] == "gdp") != (freq == "Q"):
            raise MapError(f"{who}: ref_lag {e['ref_lag']!r} does not fit row {e['row']!r}")
        # Decision 61(4): US GDP is published annualised; other GDP titles are plain q/q.
        if e["row"] == "gdp":
            if e["area"] == "us" and e["measure"] != "q/q SAAR as published":
                raise MapError(f"{who}: US GDP is published as an annualised q/q rate (SAAR)")
            if e["area"] != "us" and "SAAR" in e["measure"]:
                raise MapError(f"{who}: GDP outside the US is published as a plain q/q rate")
        # BLS publishes CPI 12-month changes not seasonally adjusted: a y/y CPI entry needs an NSA index.
        if fam == "fred" and e["measure"] == "y/y from index" and e["series"].split(":")[1].startswith("CPI"):
            if mu.SERIES[e["series"].split(":")[1]].seasonal != "Not Seasonally Adjusted":
                raise MapError(f"{who}: BLS CPI y/y is not seasonally adjusted; {e['series']} is (make it related)")
    return entries


def load_map(path: Path | None = None, b: Bases | None = None) -> dict[tuple[str, str], dict]:
    doc = json.loads(Path(path or MAP_FILE).read_text(encoding="utf-8"))
    entries = validate(doc["entries"], b)
    return {(e["currency"], e["title"]): e for e in entries}


# ---------------------------------------------------------------------------
# Reference period and values
# ---------------------------------------------------------------------------

def reference_period(ref_lag: str, day: dt.date) -> pd.Period:
    freq, n = REF_LAGS[ref_lag]
    if freq == "M":
        return pd.Period(day, "M") - n
    if freq == "D":
        return pd.Period(day, "D")                        # a rate decision: the decision date itself
    if freq == "E":                                       # the latest month ended at least n days before the day
        d = day - dt.timedelta(days=n)
        p = pd.Period(d, "M")
        return p if d == p.end_time.date() else p - 1
    q = pd.Period(day, "Q") - 1                          # the latest quarter that has ended before the day
    return q


def _plabel(p: pd.Period) -> str:
    if p.freqstr.startswith("Q"):
        return f"{p.year}-Q{p.quarter}"
    return f"{p:%Y-%m-%d}" if p.freqstr == "D" else f"{p:%Y-%m}"


def _long(d: dt.date) -> str:
    return f"{d.day} {d:%b %Y}"


def _ons(e: dict, day: dt.date, period: pd.Period, b: Bases, latest: bool = False) -> dict | None:
    cdid = e["series"].split(":")[1]
    row = macro_uk.BY_KEY[e["row"]]
    rels = macro_uk.load_releases(cdid, row.datasets, row.freq, b.uk) or []
    pick = ([r for r in rels if r.release_date <= day] if latest else [r for r in rels if r.release_date == day])
    if not pick:
        return None
    r = pick[-1]
    v = r.values.get(period)
    if v is None or pd.isna(v):
        return None
    return {"value": float(v), "release": r.release_date.isoformat(),
            "source_label": f"ONS {r.dataset.upper()} {cdid}, released {_long(r.release_date)}"}


def _fpd(e: dict, day: dt.date, period: pd.Period, b: Bases, latest: bool = False) -> dict | None:
    _, _, coicop, kind = e["series"].split(":")
    got = macro_ea.load_vintages(e["area"], "hicp_first_released", b.eurostat)
    if got is None:
        return None
    df = got[0]
    f = df[(df["coicop"] == coicop) & (df["period"] == _plabel(period)) & (df["release"] == kind)]
    if f.empty:
        return None
    r = f.iloc[0]
    name = "full release (FIN)" if kind == "FIN" else "flash (FLS)"
    return {"value": float(r["value"]), "release": r["known_from"],
            "source_label": f"Eurostat prc_hicp_fpd {name}, {macro_ea.GEO[e['area']]}; release date estimated "
                            f"({_long(dt.date.fromisoformat(r['known_from']))})"}


def _vintage(e: dict, day: dt.date, period: pd.Period, b: Bases, latest: bool = False) -> dict | None:
    stem = e["series"].split(":")[1]
    got = macro_ea.load_vintages(e["area"], stem, b.eurostat)
    if got is None:
        return None
    df = got[0]
    d = day.isoformat()
    v = df[df["revdate"] <= d] if latest else df[df["revdate"] == d]
    if v.empty:
        return None
    rev = v["revdate"].max()
    v = v[v["revdate"] == rev].set_index("period")
    if stem == "gdp_vintages":
        p, q = _plabel(period), _plabel(period - 1)
        if p not in v.index or q not in v.index:
            return None
        val = (v.loc[p, "level"] / v.loc[q, "level"] - 1) * 100
    else:
        if _plabel(period) not in v.index:
            return None
        val = v.loc[_plabel(period), "value"]
    return {"value": float(val), "release": rev,
            "source_label": f"Eurostat {stem.replace('_', ' ')} ({macro_ea.GEO[e['area']]}), vintage {_long(dt.date.fromisoformat(rev))}"}


def _fred(e: dict, day: dt.date, period: pd.Period, b: Bases, latest: bool = False) -> dict | None:
    sid = e["series"].split(":")[1]
    freq = mu.SERIES[sid].frequency
    how = {"y/y from index": "yoy", "m/m from index": "mom", "level as published": "level",
           "q/q SAAR as published": "level"}[e["measure"]]
    ts = period.to_timestamp()
    vint = mu.load_vintages(sid, b.us)
    if vint is not None and not vint.empty:
        snap = mu.snapshot(vint, pd.Timestamp(day))
        rel = snap.attrs.get("release", {}).get(ts)
        if rel is None or (not latest and str(rel) != day.isoformat()):
            return None
        val = mu.transform(snap, how, freq).get(ts)
        if val is None or pd.isna(val):
            return None
        return {"value": float(val), "release": str(rel), "source_label": f"FRED {sid}, vintage {_long(dt.date.fromisoformat(str(rel)))}"}
    rev = mu.load_revised(sid, b.us)
    val = mu.transform(rev, how, freq).get(ts)
    if val is None or pd.isna(val):
        return None
    return {"value": float(val), "release": None,
            "source_label": f"FRED {sid}, latest stored value (no release date stored)"}


def _policy_frame(e: dict, b: Bases) -> tuple[pd.Series, dt.date | None, str, str]:
    """(rate by date, the last date the stored data covers, bank code, column). Daily files cover their last row. A
    change-dated file (ECB) covers only up to the New York date of its last successful check (meta
    last_update.checked_utc), so "unchanged" needs a check at least one calendar day after the decision (63(1))."""
    bank, col = POLICY_SERIES[e["series"]]
    df = pd.read_csv(Path(b.policy) / f"{bank}.csv", dtype={"date": str})
    sr = pd.Series(pd.to_numeric(df[col], errors="coerce").to_numpy(), index=pd.to_datetime(df["date"])).dropna()
    covered = sr.index.max().date() if len(sr) else None
    if col in pol.BANKS[bank].change_dated:
        mp = Path(b.policy) / f"{bank}.meta.json"
        checked = (json.loads(mp.read_text(encoding="utf-8")).get("last_update") or {}).get("checked_utc") if mp.exists() else None
        covered = (dt.datetime.fromisoformat(checked.replace("Z", "+00:00")).astimezone(NY).date()
                   if checked else None)
    return sr, covered, bank, col


def _in_force(sr: pd.Series, day: dt.date) -> float | None:
    s = sr[sr.index <= pd.Timestamp(day)]
    return float(s.iloc[-1]) if len(s) else None


def _rate_label(bank: str, col: str) -> str:
    if bank == "fed":
        return "Fed funds target range, upper bound"
    return "Bank Rate" if bank == "boe" else pol.BANKS[bank].columns[col]


def _policy(e: dict, day: dt.date, period: pd.Period, b: Bases, latest: bool = False) -> dict | None:
    """Decision 62(1): the decided rate. Fed: the upper bound on the day after the decision. BoE and ECB: the first
    change effective 0-14 days after the decision ("effective <date>"); with none, "unchanged" (the rate in force on
    the decision date) only when the stored data extends past the decision date; otherwise None (not yet stored)."""
    sr, covered, bank, col = _policy_frame(e, b)
    name = _rate_label(bank, col)
    if bank == "fed":
        nxt = day + dt.timedelta(days=1)
        if pd.Timestamp(nxt) not in sr.index:
            return None
        v, before = float(sr[pd.Timestamp(nxt)]), _in_force(sr, day)
        note = "unchanged" if before is not None and v == before else "changed"
        return {"value": v, "release": nxt.isoformat(), "decision": note,
                "source_label": f"{name}, effective {_long(nxt)} ({note})"}
    window = sr[(sr.index >= pd.Timestamp(day)) & (sr.index <= pd.Timestamp(day + dt.timedelta(days=DECISION_WINDOW_DAYS)))]
    prev = _in_force(sr, day - dt.timedelta(days=1))
    for when, v in window.items():
        if prev is None or float(v) != prev:
            return {"value": float(v), "release": when.date().isoformat(), "decision": "changed",
                    "source_label": f"{name}, effective {_long(when.date())}"}
        prev = float(v)
    if covered is None or covered <= day:
        return None                                       # nothing stored after the decision: never "unchanged"
    v = _in_force(sr, day)
    if v is None:
        return None
    return {"value": v, "release": None, "decision": "unchanged",
            "source_label": f"{name}, unchanged (stored to {_long(covered)})"}


def prior_decision(e: dict, day: dt.date, b: Bases) -> dict | None:
    """The rate decided at the previous decision: the rate in force on the day before the decision date."""
    sr, _, bank, col = _policy_frame(e, b)
    v = _in_force(sr, day - dt.timedelta(days=1))
    if v is None:
        return None
    return {"value": v, "release": None,
            "source_label": f"{_rate_label(bank, col)} in force on {_long(day - dt.timedelta(days=1))}"}


RESOLVERS = {"ons": _ons, "eurostat:hicp_first_released": _fpd, "eurostat:unemployment_vintages": _vintage,
             "eurostat:gdp_vintages": _vintage, "fred": _fred, "policy": _policy}


# ---------------------------------------------------------------------------
# Formatting and the event block
# ---------------------------------------------------------------------------

NUM = re.compile(r"^[+-]?\d+(?:\.(\d+))?")


def decimals(*texts: str, default: int = 1) -> int:
    """The feed's precision: the decimals of its forecast (else previous) text, e.g. '3.6%' -> 1, '4%' -> 0."""
    for t in texts:
        m = NUM.match((t or "").strip())
        if m:
            return len(m.group(1) or "")
    return default


def fmt(value: float, places: int, unit: str = "%") -> str:
    return f"{value:.{places}f}{unit}"


def panel_url(e: dict, day: dt.date) -> str:
    if e["panel"] == "policy":
        return f"/curves?date={day.isoformat()}#pol-title"
    if e["area"] == "ea":                       # decision 94(5): the euro area opens the Macro comparison (US vs EA)
        return f"/curves?date={day.isoformat()}&mc=us,ea#macro"
    anchor = f"macro-panel-{e['area']}"          # decision 94(4): the US panel sits under the US chart too
    return f"/curves?date={day.isoformat()}#{anchor}"


LONDON = ZoneInfo("Europe/London")
NY = ZoneInfo("America/New_York")


def london_date(ev: dict) -> dt.date:
    return dt.datetime.fromisoformat(ev["time_utc"].replace("Z", "+00:00")).astimezone(LONDON).date()


def parse_ons_date(text: str) -> dt.date | None:
    """ONS "Next release" text, e.g. "16 December 2026"; None when it cannot be read."""
    try:
        return dt.datetime.strptime((text or "").strip(), "%d %B %Y").date()
    except ValueError:
        return None


def date_check(e: dict, ev: dict, now: dt.datetime, b: Bases) -> dict | None:
    """Decision 62(5): an ONS event's London date against ONS's own dates. Upcoming: the "Next release" stored with the
    current file. Past: the release stored for that day, if any. Otherwise (no date stored, or not an ONS series)
    None. A disagreement is a warning only."""
    if _family(e.get("series", "")) != "ons":
        return None
    cdid = e["series"].split(":")[1]
    row = macro_uk.BY_KEY[e["row"]]
    lday = london_date(ev)
    t = dt.datetime.fromisoformat(ev["time_utc"].replace("Z", "+00:00"))
    if t <= now:
        rels = macro_uk.load_releases(cdid, row.datasets, row.freq, b.uk) or []
        if any(r.release_date == lday for r in rels):
            return {"basis": "release stored for that day (not an independent check)", "ons_date": lday.isoformat(), "agrees": True,
                    "london_date": lday.isoformat()}
        return None
    metas = []
    for ds in row.datasets:
        p = Path(b.uk) / f"{cdid}_{ds}.meta.json"
        if p.exists():
            m = json.loads(p.read_text(encoding="utf-8"))
            metas.append((m.get("release_date") or "", m.get("next_release") or ""))
    if not metas:
        return None
    text = max(metas)[1]
    if not text.strip():
        return None
    nd = parse_ons_date(text)
    if nd is None:
        return {"basis": "next release", "ons_date": None, "agrees": None, "london_date": lday.isoformat(),
                "note": f"ONS 'Next release' not readable: {text!r}; no check"}
    return {"basis": "next release", "ons_date": nd.isoformat(), "agrees": nd == lday, "london_date": lday.isoformat(),
            **({} if nd == lday else {"warning": f"ONS says next release {_long(nd)}"})}


def _previous(e: dict, day: dt.date, period: pd.Period, b: Bases) -> tuple[dict | None, pd.Period]:
    """Decision 62(2): the release the feed's "previous" refers to."""
    fp, resolve, before = e["feed_previous"], RESOLVERS[_family(e["series"])], day - dt.timedelta(days=1)
    if fp == "prior decision":
        return prior_decision(e, day, b), period
    if fp == "same period, flash":
        return resolve({**e, "series": e["series"][:-len("FIN")] + "FLS"}, day, period, b), period
    if fp == "same period, earlier estimate":
        return resolve(e, before, period, b, latest=True), period
    return resolve(e, before, period - 1, b, latest=True), period - 1          # prior period


def link(ev: dict, now: dt.datetime, table: dict, b: Bases | None = None) -> dict | None:
    """The `macrolab` block of one event (decisions 61, 62), or None when the title is not in the table."""
    e = table.get((ev["currency"], ev["title"]))
    if e is None:
        return None
    b = b or Bases()
    day = dt.date.fromisoformat(ev["date_ny"])
    out = {"kind": e["kind"], "panel_url": panel_url(e, day), "area": e["area"], "row": e["row"],
           "reason": e["reason"], "reference_period": None, "value": None, "unit": None, "value_text": None,
           "source_label": None, "release": None, "status": "related", "previous_check": None, "date_check": None}
    if e["kind"] == "related":
        return out
    fam = _family(e["series"])
    if fam == "ons":
        day = london_date(ev)               # ONS publishes at 07:00 UK: its release is matched by the London date
    period = reference_period(e["ref_lag"], day)
    places = decimals(ev.get("forecast_text"), ev.get("previous_text"))
    resolve = RESOLVERS[fam]
    out.update({"reference_period": _plabel(period), "unit": "%", "series": e["series"], "measure": e["measure"]})
    t = dt.datetime.fromisoformat(ev["time_utc"].replace("Z", "+00:00"))
    got = resolve(e, day, period, b) if t <= now else None
    if t > now:
        out["status"] = "upcoming"
    elif got is None:
        out["status"] = "not yet stored"
    else:
        out.update({"status": "released", "value": got["value"], "value_text": fmt(got["value"], places),
                    "source_label": got["source_label"], "release": got["release"]})
        if "decision" in got:
            out["decision"] = got["decision"]
    out["date_check"] = date_check(e, ev, now, b)
    # The feed's previous against the release it refers to, at the feed's decimals (decisions 61, 62(2)).
    prev_val = ev.get("previous_value")
    if prev_val is not None and ev.get("previous_unit") == "%":
        prev, pp = _previous(e, day, period, b)
        if prev is not None:
            p = decimals(ev.get("previous_text"))
            mine = round(prev["value"] + 0.0, p)
            out["previous_check"] = {"period": _plabel(pp), "refers_to": e["feed_previous"], "value": prev["value"],
                                     "value_text": fmt(prev["value"], p), "source_label": prev["source_label"],
                                     "differs": f"{mine:.{p}f}" != f"{float(prev_val):.{p}f}"}
    return out


STRIP_LIMIT = 6


def strip(events: list[dict], currencies: list[str], now: dt.datetime, limit: int = STRIP_LIMIT,
          table: dict | None = None, b: Bases | None = None) -> list[dict]:
    """The `/curves` strip (decision 62(3)): today's High-impact events (New York) in time order, past ones included and
    marked `past`, then tomorrow's; the given currencies; at most `limit`; MacroLab's actual where mapped."""
    from .calendar import NY
    today = now.astimezone(NY).date()
    nowz = now.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = []
    for d in (today, today + dt.timedelta(days=1)):
        day = [e for e in events if e["impact"] == "High" and e["currency"] in currencies and e["date_ny"] == d.isoformat()]
        for e in sorted(day, key=lambda e: (e["time_utc"], e["currency"], e["title"])):
            m = link(e, now, table, b) if table else None
            a = e.get("actual") or {}
            sp = a.get("surprise") or {}
            # Decision 110 B5: Forex Factory's actual, its surprise and better/worse code, as on /calendar; MacroLab's
            # official value stays on the hover (as `official_text`).
            out.append({**e, "past": e["time_utc"] < nowz, "today": d == today,
                        "actual_text": a.get("text"), "actual_source": "Forex Factory" if a.get("text") else None,
                        "better_worse": a.get("better_worse"), "surprise_text": sp.get("text"),
                        "official_text": m["value_text"] if m and m["status"] == "released" else None,
                        "official_source": m["source_label"] if m and m["status"] == "released" else None})
    return out[:limit]


# ---------------------------------------------------------------------------
# Decision 110 A9: the official cross-check of Forex Factory's actual (decisions 109(2)(e), 110(2), 110(5))
# ---------------------------------------------------------------------------

def _latest_official(e: dict, today: dt.date, period: pd.Period, b: Bases) -> dict | None:
    """The latest stored official value for the period: the newest release on or before today; for US series without a
    vintage covering the period, the publishers' revised file (BLS, BEA; decision 110(5))."""
    fam = _family(e["series"])
    got = RESOLVERS[fam](e, today, period, b, latest=True)
    if got is not None and fam == "fred" and got.get("release") is None:
        got = {**got, **_us_as_of(e["series"].split(":")[1], b)}
    if got is None and fam == "fred":
        sid = e["series"].split(":")[1]
        how = {"y/y from index": "yoy", "m/m from index": "mom", "level as published": "level",
               "q/q SAAR as published": "level"}[e["measure"]]
        val = mu.transform(mu.load_revised(sid, b.us), how, mu.SERIES[sid].frequency).get(period.to_timestamp())
        if val is not None and not pd.isna(val):
            got = {"value": float(val), "release": None, "source_label": f"{sid}, latest stored official value",
                   **_us_as_of(sid, b)}
    return got


def _us_as_of(sid: str, b: Bases) -> dict:
    """When the stored US revised file could last have taken a release: its retrieval time and, for BEA series, BEA's
    LastRevised date (a file fetched after the release time may still hold the earlier estimate)."""
    try:
        m = json.loads(mu._paths(sid, b.us)[2].read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError, AttributeError):
        return {}
    out = {"retrieved_utc": m.get("revised_retrieved_utc")}
    if m.get("bea_last_revised"):
        try:
            out["published_on"] = dt.datetime.strptime(m["bea_last_revised"], "%B %d, %Y").date().isoformat()
        except ValueError:
            pass
    return out


def _current(got: dict | None, ev: dict, day: dt.date) -> bool:
    """A "latest official" value counts only if it can include the event's release: a release date on or after the
    event's date, or (US revised files) a retrieval after the event's time and, for BEA, LastRevised on or after its
    date. Otherwise the check is "pending" (the official value stored is from an earlier release)."""
    if got is None:
        return False
    if got.get("release"):
        return str(got["release"]) >= day.isoformat()
    if "retrieved_utc" in got:
        t = got.get("retrieved_utc")
        if not t or t < ev["time_utc"]:
            return False
        return got.get("published_on", day.isoformat()) >= day.isoformat()
    return True


def _same(value: float, text: str, places: int, official: float) -> bool:
    return f"{round(official + 0.0, places):.{places}f}" == f"{value:.{places}f}"


def cross_check(ev: dict, actual: dict | None, now: dt.datetime, table: dict | None, b: Bases | None = None) -> dict | None:
    """For an `exact` linked event with a Forex Factory actual: "✓" when MacroLab's official value equals it at Forex
    Factory's published decimals, "≠" when not, "pending" when no official value is stored for the reference period.
    Basis "first release" when a value released on the event's date is stored, else "latest official" (110(5)). Where
    the entry's feed_previous is "prior period" and the page shows a revised previous, that is compared too (110(2))."""
    if not table or not actual or not actual.get("text"):
        return None
    e = table.get((ev["currency"], ev["title"]))
    if e is None or e["kind"] != "exact":
        return None
    b = b or Bases()
    fam = _family(e["series"])
    day = london_date(ev) if fam == "ons" else dt.date.fromisoformat(ev["date_ny"])
    today = now.astimezone(NY).date()
    period = reference_period(e["ref_lag"], day)
    resolve = RESOLVERS[fam]
    first = resolve(e, day, period, b)
    if fam == "policy":                                    # a rate decision: the decided rate (decision 62(1))
        basis, got = "decision", first
    elif first is not None and first.get("release") is not None:
        basis, got = "first release", first
    else:
        basis, got = "latest official", _latest_official(e, today, period, b)
    out = {"basis": basis, "period": _plabel(period), "series": e["series"], "mark": "pending",
           "official_value": None, "official_text": None, "source_label": None, "revision_check": None}
    value, unit = actual.get("value"), actual.get("unit")
    places = decimals(actual["text"], default=0)
    if basis == "latest official" and got is not None and not _current(got, ev, day):
        out.update({"official_value": got["value"], "official_text": fmt(got["value"], places),
                    "source_label": got["source_label"], "mark": "pending",
                    "note": "the official value stored predates this release"})
    elif got is not None and value is not None and unit == "%":
        out.update({"official_value": got["value"], "official_text": fmt(got["value"], places),
                    "source_label": got["source_label"],
                    "mark": "✓" if _same(value, actual["text"], places, got["value"]) else "≠"})
    elif got is not None:
        out.update({"official_value": got["value"], "official_text": fmt(got["value"], places),
                    "source_label": got["source_label"], "mark": "pending"})
    rev = actual.get("revision")
    if rev and rev.get("text") and e["feed_previous"] == "prior period" and rev.get("value") is not None:
        pp = period - 1
        prior = resolve(e, day, pp, b, latest=True)
        pbasis = f"release of {prior['release']}" if prior is not None and prior.get("release") else "latest official"
        if prior is None:
            prior = _latest_official(e, today, pp, b)
        rp = decimals(rev["text"], default=0)
        out["revision_check"] = {
            "period": _plabel(pp), "basis": pbasis,
            "official_value": prior["value"] if prior else None,
            "official_text": fmt(prior["value"], rp) if prior else None,
            "source_label": prior["source_label"] if prior else None,
            "mark": ("pending" if prior is None or rev.get("unit") != "%" else
                     "✓" if _same(rev["value"], rev["text"], rp, prior["value"]) else "≠")}
    return out
