"""Lab 2, L2-5c-2: the UK macro panel from the ONS (Office for National Statistics), build spec decisions 54 and 55.

Series (CDID / dataset): CPI D7G7, core CPI DKO8 and services CPI D7NN (mm23), unemployment MGSX (lms), GDP IHYQ
(q/q %, from pgdp, pn2 and qna). Revised = the current series; as-known on date D = the newest stored release with a
release date on or before D, and within it the latest period (decision 55(1)): a version is known from the "Release
date" printed in its own CSV; if a CSV has none, from the "Date superseded" of the previous version (55(2)); never an
estimated date. IHYQ releases of the three datasets are merged by release date; on equal dates qna, then pn2, then
pgdp (55(3)). Before the first ONS release: the OECD edition (decision 42), labelled "Source: OECD"; core and services
have no OECD as-known, so "revised only".

    python -m macrolab.cli fetch-uk-macro [--raw-dir <folder>]     # one-off history (versions), then storage
    python -m macrolab.cli fetch-uk-macro --store-only --raw-dir <folder>

Storage (decision 54(6)): data/macro/uk/ons/<CDID>_<dataset>.csv (current series, its own frequency only) and
<CDID>_<dataset>_versions.csv (version, release_date, release_date_source, title, period, value; the last 36 periods
of each version), each with a .meta.json. Raw downloads go to a cache folder outside the repository.

Credit: "Source: Office for National Statistics licensed under the Open Government Licence v.3.0".
"""

from __future__ import annotations

import datetime as dt
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pandas as pd

from . import net
from .curves import USER_AGENT
from .series import DATA_DIR, RAW_ROOT, utc_now_iso
from .sources import ons

UK_DIR = DATA_DIR / "macro" / "uk" / "ons"
RAW_DIR = RAW_ROOT / "ons_raw"   # MACROLAB_RAW_DIR or %LOCALAPPDATA%\macrolab (decision 73 C1)
BASE_URL = "https://www.ons.gov.uk"
PAUSE_SECONDS = 2.0                  # decision 55(4)
KEEP_PERIODS = 36                    # decision 54(6)
DATASET_ORDER = {"qna": 0, "pn2": 1, "pgdp": 2}   # tie rule on equal release dates (decision 55(3))
ESTIMATE = {"pgdp": "preliminary estimate (PGDP)", "pn2": "first quarterly estimate (PN2)",
            "qna": "quarterly national accounts (QNA)"}


class UkError(RuntimeError):
    """An ONS download or file could not be used. Download runs stop on the first error (decision 55(4))."""


@dataclass(frozen=True)
class Series:
    cdid: str
    dataset: str
    path: str
    freq: str                        # M or Q (the series' own frequency)

    @property
    def stem(self) -> str:
        return f"{self.cdid}_{self.dataset}"


SERIES: list[Series] = [
    Series("D7G7", "mm23", "/economy/inflationandpriceindices/timeseries/d7g7/mm23", "M"),
    Series("DKO8", "mm23", "/economy/inflationandpriceindices/timeseries/dko8/mm23", "M"),
    Series("D7NN", "mm23", "/economy/inflationandpriceindices/timeseries/d7nn/mm23", "M"),
    Series("MGSX", "lms", "/employmentandlabourmarket/peoplenotinwork/unemployment/timeseries/mgsx/lms", "M"),
    Series("IHYQ", "pn2", "/economy/grossdomesticproductgdp/timeseries/ihyq/pn2", "Q"),
    Series("IHYQ", "qna", "/economy/grossdomesticproductgdp/timeseries/ihyq/qna", "Q"),
    Series("IHYQ", "pgdp", "/economy/grossdomesticproductgdp/timeseries/ihyq/pgdp", "Q"),
]
BY_STEM = {s.stem: s for s in SERIES}


@dataclass(frozen=True)
class Row:
    key: str
    name: str
    cdids: tuple[str, ...]           # IHYQ: one CDID, several datasets
    datasets: tuple[str, ...]
    freq: str
    unit: str
    definition: str
    oecd: str | None                 # the OECD indicator used before the first ONS release, or None (revised only)


ROWS: list[Row] = [
    Row("cpi", "CPI", ("D7G7",), ("mm23",), "M", "%",
        "CPI 12-month rate, all items (ONS D7G7, published %).", "cpi"),
    Row("core_cpi", "Core CPI", ("DKO8",), ("mm23",), "M", "%",
        "CPI 12-month rate excluding energy, food, alcoholic beverages and tobacco (ONS DKO8, published %).", None),
    Row("services_cpi", "Services CPI", ("D7NN",), ("mm23",), "M", "%",
        "CPI 12-month rate, services (ONS D7NN, published %).", None),
    Row("gdp", "Real GDP growth", ("IHYQ",), ("qna", "pn2", "pgdp"), "Q", "%",
        "Real GDP quarter-on-quarter growth (ONS IHYQ, CVM SA, published %), shown at a seasonally adjusted annual "
        "rate ((1 + q/100)^4 - 1) x 100 with the plain q/q rate beside it.", "gdp"),
    Row("unemployment", "Unemployment rate", ("MGSX",), ("lms",), "M", "% (level)",
        "Unemployment rate, aged 16 and over, seasonally adjusted (ONS MGSX, % of the economically active).",
        "unemployment"),
]
BY_KEY = {r.key: r for r in ROWS}


# ---------------------------------------------------------------------------
# Download (raw files in a cache folder outside the repository)
# ---------------------------------------------------------------------------

def curl_get(url: str, dest: Path) -> int:
    """One GET with curl (`net.run_curl`; -4, honest User-Agent). Returns the HTTP status; the body is kept only on 200."""
    part = dest.with_name(dest.name + ".part")
    r = net.run_curl(["-4", "-sS", "-L", "--max-time", "120", "-A", USER_AGENT, "-o", str(part),
                        "-w", "%{http_code}", url], capture_output=True, text=True)
    code = int(r.stdout.strip() or 0) if r.stdout.strip().isdigit() else 0
    if code == 200 and part.exists() and part.stat().st_size > 0:
        os.replace(part, dest)
    else:
        part.unlink(missing_ok=True)
    return code


def fetch_history(raw_dir: Path = RAW_DIR, get: Callable[[str, Path], int] = curl_get,
                  sleep: Callable[[float], None] = time.sleep, log: Callable[[str], None] = print,
                  series: list[Series] | None = None) -> dict[str, int]:
    """Current CSVs first, then every previous version newest first, per series and dataset; files already present
    are skipped (resume). Stops at the first non-200 answer (UkError). Returns request and byte counts."""
    raw_dir = Path(raw_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)
    stats = {"requests": 0, "bytes": 0, "skipped": 0}
    first = [True]

    def fetch(url: str, dest: Path) -> None:
        if dest.exists():
            stats["skipped"] += 1
            return
        if not first[0]:
            sleep(PAUSE_SECONDS)
        first[0] = False
        code = get(url, dest)
        stats["requests"] += 1
        if code != 200:
            raise UkError(f"ONS answered HTTP {code} for {url}; stopped after {stats['requests']} requests "
                          f"(a later run resumes)")
        stats["bytes"] += dest.stat().st_size

    todo = series or SERIES
    for s in todo:
        fetch(ons.GENERATOR + s.path, raw_dir / f"{s.stem}_current.csv")
    for s in todo:
        page = raw_dir / f"{s.stem}_previous.html"
        fetch(BASE_URL + s.path + "/previous", page)
        versions = sorted({v.version: v for v in ons.parse_previous_list(page.read_text(encoding="utf-8"))}.values(),
                          key=lambda v: -v.version)
        for v in versions:
            fetch(v.csv_url, raw_dir / f"{s.stem}_v{v.version}.csv")
        log(f"  {s.stem}: {len(versions)} versions (requests so far {stats['requests']}, "
            f"{stats['bytes'] / 1e6:.2f} MB)")
    return stats


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

def period_label(p: pd.Period) -> str:
    return f"{p.year}-{p.month:02d}" if p.freqstr.startswith("M") else f"{p.year}-Q{p.quarter}"


def parse_period(label: str, freq: str) -> pd.Period:
    return pd.Period(label.replace("-Q", "Q"), "Q") if freq == "Q" else pd.Period(label, "M")


def own(series: ons.OnsSeries, freq: str) -> pd.Series:
    return series.monthly if freq == "M" else series.quarterly


def _csv_bytes(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False, float_format="%.10g", lineterminator="\n").encode("utf-8")


def build_versions(s: Series, raw_dir: Path) -> tuple[pd.DataFrame, dict]:
    """Parse every stored version of a series; release dates from the CSV, else the previous version's "Date
    superseded" (decision 55(2)); versions with neither are skipped and reported."""
    raw_dir = Path(raw_dir)
    listing = {v.version: v for v in ons.parse_previous_list(
        (raw_dir / f"{s.stem}_previous.html").read_text(encoding="utf-8"))}
    rows, skipped, titles = [], [], {}
    for n in sorted(listing):
        f = raw_dir / f"{s.stem}_v{n}.csv"
        if not f.exists():
            skipped.append({"version": n, "reason": "not downloaded"})
            continue
        v = ons.parse_series_csv(f.read_text(encoding="utf-8"))
        if v.release_date is not None:
            rd, src = v.release_date, "csv"
        elif (n - 1) in listing:
            rd, src = listing[n - 1].superseded, "superseded_chain"
        else:
            skipped.append({"version": n, "reason": "no release date in the CSV and no previous version"})
            continue
        vals = own(v, s.freq).dropna()
        if vals.empty:
            skipped.append({"version": n, "reason": f"no {s.freq} values"})
            continue
        last_end = vals.index[-1].end_time.date()
        if last_end >= rd:                  # no look-ahead: a release cannot hold a period that has not ended
            skipped.append({"version": n, "reason": f"implausible: latest period {period_label(vals.index[-1])} "
                                                    f"does not end before the release date {rd}"})
            continue
        titles[n] = v.title
        for p, x in vals.iloc[-KEEP_PERIODS:].items():
            rows.append((n, rd.isoformat(), src, v.title, period_label(p), float(x)))
    df = pd.DataFrame(rows, columns=["version", "release_date", "release_date_source", "title", "period", "value"])
    return df, {"listing": listing, "skipped": skipped, "titles": titles}


def store(raw_dir: Path = RAW_DIR, base: Path = UK_DIR, series: list[Series] | None = None,
          accessed: str | None = None) -> list[Path]:
    """Write the current series and the versions files (byte-stable, atomic) with their metas. `accessed`
    (YYYY-MM-DD) fixes the retrieval date written to the metas (tests; decision 73 C3); default: now."""
    from .update import meta_bytes, write_files

    base = Path(base)
    base.mkdir(parents=True, exist_ok=True)
    written = []
    for s in series or SERIES:
        cur = ons.parse_series_csv((Path(raw_dir) / f"{s.stem}_current.csv").read_text(encoding="utf-8"))
        cs = own(cur, s.freq).dropna()
        cur_df = pd.DataFrame({"period": [period_label(p) for p in cs.index], "value": cs.to_numpy()})
        vdf, info = build_versions(s, raw_dir)
        rel = sorted(vdf["release_date"].unique())
        meta_common = {"series_path": s.path, "cdid": s.cdid, "dataset": s.dataset.upper(), "frequency": s.freq,
                       "unit": cur.unit, "credit": ons.CREDIT,
                       "retrieved_utc": f"{accessed}T00:00:00Z" if accessed else utc_now_iso()}
        cur_meta = {**meta_common, "title": cur.title, "release_date": cur.release_date.isoformat()
                    if cur.release_date else None, "next_release": cur.next_release,
                    "first_period": cur_df["period"].iloc[0], "last_period": cur_df["period"].iloc[-1]}
        changed = sorted({t for t in info["titles"].values() if t != cur.title})
        ver_meta = {**meta_common, "title": cur.title, "versions": int(vdf["version"].nunique()),
                    "first_release_date": rel[0] if rel else None, "last_release_date": rel[-1] if rel else None,
                    "periods_kept_per_version": KEEP_PERIODS, "skipped_versions": info["skipped"],
                    "titles_differing_from_current": changed,
                    "known_from_rule": "the Release date printed in the version's own CSV; if absent, the previous "
                                       "version's Date superseded (decision 55)"}
        p_cur, p_ver = base / f"{s.stem}.csv", base / f"{s.stem}_versions.csv"
        items = [(p_cur, _csv_bytes(cur_df)), (p_ver, _csv_bytes(vdf))]
        for p, m in ((p_cur, cur_meta), (p_ver, ver_meta)):
            mp = p.with_suffix(".meta.json")
            old = json.loads(mp.read_text(encoding="utf-8")) if mp.exists() else {}
            if old and {k: v for k, v in old.items() if k != "retrieved_utc"} == \
                    {k: v for k, v in m.items() if k != "retrieved_utc"}:
                m["retrieved_utc"] = old.get("retrieved_utc", m["retrieved_utc"])
            items.append((mp, meta_bytes(mp, m)))
        write_files(items)
        written += [p_cur, p_ver]
    return written


ROUTINE = [s for s in SERIES if s.dataset != "pgdp"]     # pgdp ended April 2018: not refreshed (decision 55, D6)


def roll_current(s: Series, text: str, base: Path = UK_DIR) -> tuple[list[tuple[Path, bytes]], dict]:
    """The `update` source `ons` (decision 55, D6): a downloaded current CSV. Same release date as stored: nothing to
    write. Newer: the stored current values become a new version (the next version number, its stored release date,
    the last 36 periods) and the download becomes current. Older, or another series: refused (UkError)."""
    from .update import meta_bytes

    base = Path(base)
    new = ons.parse_series_csv(text)
    if new.cdid != s.cdid:
        raise UkError(f"{s.stem}: the download is series {new.cdid}")
    if new.release_date is None:
        raise UkError(f"{s.stem}: no Release date in the current CSV")
    cur_p, ver_p = base / f"{s.stem}.csv", base / f"{s.stem}_versions.csv"
    cm_p, vm_p = cur_p.with_suffix(".meta.json"), ver_p.with_suffix(".meta.json")
    meta = json.loads(cm_p.read_text(encoding="utf-8"))
    old_rd = dt.date.fromisoformat(meta["release_date"]) if meta.get("release_date") else None
    stats = {"series": s.stem, "release_date": new.release_date.isoformat(), "new_release": False,
             "rows_added": 0, "rows_revised": 0}
    if old_rd is not None and new.release_date < old_rd:
        raise UkError(f"{s.stem}: the download (released {new.release_date}) is older than the stored release {old_rd}")
    if old_rd is not None and new.release_date == old_rd:
        return [], stats
    old = pd.read_csv(cur_p, dtype={"period": str})
    vers = pd.read_csv(ver_p, dtype={"period": str, "release_date": str}) if ver_p.exists() else pd.DataFrame(
        columns=["version", "release_date", "release_date_source", "title", "period", "value"])
    n = int(vers["version"].max()) + 1 if len(vers) else 1
    tail = old.iloc[-KEEP_PERIODS:]
    add = pd.DataFrame({"version": n, "release_date": old_rd.isoformat() if old_rd else "", "release_date_source": "csv",
                        "title": meta.get("title", ""), "period": tail["period"].to_numpy(),
                        "value": tail["value"].to_numpy()})
    vers = pd.concat([vers, add], ignore_index=True) if len(vers) else add
    cs = own(new, s.freq).dropna()
    cur_df = pd.DataFrame({"period": [period_label(p) for p in cs.index], "value": cs.to_numpy()})
    before = dict(zip(old["period"], old["value"]))
    stats["rows_added"] = int(sum(p not in before for p in cur_df["period"]))
    stats["rows_revised"] = int(sum(p in before and "%.10g" % before[p] != "%.10g" % v
                                    for p, v in zip(cur_df["period"], cur_df["value"])))
    stats["new_release"] = True
    meta.update({"title": new.title, "release_date": new.release_date.isoformat(), "next_release": new.next_release,
                 "first_period": cur_df["period"].iloc[0], "last_period": cur_df["period"].iloc[-1],
                 "retrieved_utc": utc_now_iso()})
    vmeta = json.loads(vm_p.read_text(encoding="utf-8")) if vm_p.exists() else {}
    rel = sorted(vers["release_date"].astype(str).unique())
    vmeta.update({"versions": int(vers["version"].nunique()), "last_release_date": rel[-1],
                  "retrieved_utc": utc_now_iso()})
    vers["version"] = vers["version"].astype(int)
    return [(cur_p, _csv_bytes(cur_df)), (ver_p, _csv_bytes(vers)), (cm_p, meta_bytes(cm_p, meta)),
            (vm_p, meta_bytes(vm_p, vmeta))], stats


# ---------------------------------------------------------------------------
# Loading releases
# ---------------------------------------------------------------------------

@dataclass
class Release:
    release_date: dt.date
    dataset: str
    version: str                     # "v87" or "current"
    title: str
    source: str                      # csv | superseded_chain
    values: pd.Series                # Period -> value (own frequency)


def load_releases(cdid: str, datasets: tuple[str, ...], freq: str, base: Path = UK_DIR) -> list[Release] | None:
    """Every stored release (versions plus the current file) of a CDID, ordered by release date and the tie rule.
    None when nothing is stored."""
    base = Path(base)
    out = []
    for ds in datasets:
        stem = f"{cdid}_{ds}"
        cur_p, ver_p = base / f"{stem}.csv", base / f"{stem}_versions.csv"
        if not cur_p.exists():
            continue
        meta = json.loads(cur_p.with_suffix(".meta.json").read_text(encoding="utf-8"))
        cur = pd.read_csv(cur_p, dtype={"period": str})
        if meta.get("release_date"):
            out.append(Release(dt.date.fromisoformat(meta["release_date"]), ds, "current", meta["title"], "csv",
                               pd.Series(cur["value"].to_numpy(), index=[parse_period(p, freq) for p in cur["period"]])))
        if ver_p.exists():
            v = pd.read_csv(ver_p, dtype={"period": str, "release_date": str})
            for n, g in v.groupby("version", sort=True):
                out.append(Release(dt.date.fromisoformat(g["release_date"].iloc[0]), ds, f"v{int(n)}",
                                   g["title"].iloc[0], g["release_date_source"].iloc[0],
                                   pd.Series(g["value"].to_numpy(), index=[parse_period(p, freq) for p in g["period"]])))
    if not out:
        return None
    return sorted(out, key=lambda r: (r.release_date, -DATASET_ORDER.get(r.dataset, 9)))


def release_on(releases: list[Release], day: dt.date) -> Release | None:
    """The release known on `day`: the newest with release_date <= day (ties: qna, then pn2, then pgdp)."""
    known = [r for r in releases if r.release_date <= day]
    return known[-1] if known else None


def current_release(releases: list[Release]) -> Release:
    """The newest release of all (revised values)."""
    return releases[-1]


# ---------------------------------------------------------------------------
# The panel
# ---------------------------------------------------------------------------

EQUIVALENT_TITLES_FILE = Path(__file__).parent / "sources" / "ons_equivalent_titles.json"


def load_equivalent_titles(path: Path = EQUIVALENT_TITLES_FILE) -> dict[str, set[str]]:
    """Decision 56(2): the hand-checked list of historical titles equal in meaning to the current one, per CDID.
    Refused (UkError) if a CDID is unknown or an entry has an empty title or reason."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    known = {x.cdid for x in SERIES}
    out: dict[str, set[str]] = {}
    for cdid, entries in raw.items():
        if cdid.startswith("_"):
            continue
        if cdid not in known:
            raise UkError(f"equivalent titles: unknown CDID {cdid!r}")
        for e in entries:
            if not str(e.get("title", "")).strip() or not str(e.get("reason", "")).strip():
                raise UkError(f"equivalent titles: {cdid} entry without a title or a reason")
            out.setdefault(cdid, set()).add(e["title"])
    return out


EQUIVALENT_TITLES = load_equivalent_titles()


def same_definition(cdid: str, old_title: str, current_title: str,
                    equivalent: dict[str, set[str]] | None = None) -> bool:
    eq = EQUIVALENT_TITLES if equivalent is None else equivalent
    return old_title == current_title or old_title in eq.get(cdid, set())


def _saar(q: float) -> float:
    return ((1 + q / 100) ** 4 - 1) * 100


def _f(x) -> float | None:
    return None if x is None or not np.isfinite(x) else float(x)


PGDP_LAST = dt.date(2018, 4, 27)     # the last preliminary (PGDP) release; before it, PN2 was the second estimate


def estimate_of(r: Release) -> str:
    """Decision 55(3): PGDP = preliminary (first) estimate; PN2 = second estimate up to April 2018, the first
    quarterly estimate after; QNA = quarterly national accounts."""
    if r.dataset == "pn2" and r.release_date <= PGDP_LAST:
        return "second estimate (PN2)"
    return ESTIMATE[r.dataset]


def _release_label(r: Release, row: Row) -> str:
    what = estimate_of(r) if row.key == "gdp" else f"ONS {r.dataset.upper()}"
    return f"{what}, released {r.release_date:%d %b %Y}".replace(" 0", " ")


def indicator_on(row: Row, day, base: Path = UK_DIR) -> dict[str, Any]:
    from . import macro_intl as mi
    from .macro_us import conservative_period

    day = pd.Timestamp(day)
    d = day.date()
    out: dict[str, Any] = {"key": row.key, "name": row.name, "definition": row.definition,
                           "frequency": "monthly" if row.freq == "M" else "quarterly", "unit": row.unit,
                           "series_ids": list(row.cdids), "credit": [ons.CREDIT]}
    releases = load_releases(row.cdids[0], row.datasets, row.freq, base)
    if releases is None:                                    # nothing from the ONS stored: the OECD row as before
        if row.oecd:
            o = mi.indicator_on("uk", mi.BY_KEY[row.oecd], day)
            o.update({"key": row.key, "name": row.name})
            return o
        return {**out, "reference_period": mi._label(conservative_period(day, row.freq), row.freq), "as_known": None,
                "status": "revised only: ONS data not downloaded", "revised": {"value": None,
                "status": "awaiting ONS data"}, "revision_pp": None}
    cur = current_release(releases)
    rel = release_on(releases, d)
    as_known, period, status = None, None, None
    if rel is not None:
        vals = rel.values.dropna()
        period = vals.index[-1]
        v = float(vals.iloc[-1])
        as_known = {"value": _saar(v) if row.key == "gdp" else v, "reference_period": period_label(period),
                    "source": "ONS", "dataset": rel.dataset.upper(), "series_id": row.cdids[0], "release":
                    rel.version, "release_date": rel.release_date.isoformat(), "release_date_source": rel.source,
                    "title": rel.title, "label": _release_label(rel, row)}
        if row.key == "gdp":
            as_known["plain_qoq"] = v
            as_known["estimate"] = estimate_of(rel)
        if rel.title != cur.title:
            as_known["label"] += f"; title then: {rel.title}"
    elif row.oecd:                                          # before the first ONS release: the OECD edition (42)
        o = mi.indicator_on("uk", mi.BY_KEY[row.oecd], day)
        if o["as_known"]:
            as_known = {**o["as_known"], "source": "OECD", "label": f"OECD edition {o['as_known']['edition_label']}"}
            out["credit"] = [ons.CREDIT, mi.CREDIT]
            period = (pd.Period(o["reference_period"].replace("-Q", "Q"), "Q") if row.freq == "Q"
                      else pd.Period(o["reference_period"], "M"))
        else:
            status = "revised only: no ONS release or OECD edition known on this date"
    else:
        status = "revised only: before the first stored ONS release (no OECD as-known for this row)"
    expected = pd.Period(conservative_period(day, row.freq), row.freq)
    if as_known:                                            # staleness (decision 43)
        if mi.stale_check(period_label(period), day, row.freq)["stale"]:
            as_known["stale"] = True
            as_known["stale_note"] = f"stale: latest {as_known['source']} period {period_label(period)}"
    if period is None:
        period = expected
    rv = cur.values.get(period, np.nan)
    revised: dict[str, Any] = {"value": _f(_saar(rv) if row.key == "gdp" and np.isfinite(rv) else rv),
                               "source": "ONS", "dataset": cur.dataset.upper(), "series_id": row.cdids[0],
                               "release": cur.version, "release_date": cur.release_date.isoformat(),
                               "title": cur.title,
                               "label": f"ONS {cur.dataset.upper()} (latest release), released "
                                        f"{cur.release_date:%d %b %Y}".replace(" 0", " ")}
    if row.key == "gdp":
        revised["plain_qoq"] = _f(rv)
    known = cur.values.dropna()
    if revised["value"] is None and len(known) and known.index[-1] < period:
        revised["status"] = f"ONS ends {period_label(known.index[-1])}"
    revision, note = None, None
    if as_known and revised["value"] is not None:
        if as_known["source"] != "ONS":
            note = f"different sources ({as_known['source']} vs ONS); revision not computed"
        elif not same_definition(row.cdids[0], as_known.get("title", ""), cur.title):
            note = "series definition changed; revision not computed"
        else:
            revision = revised["value"] - as_known["value"]
    out.update({"reference_period": period_label(period), "as_known": as_known, "status": status or "as-known",
                "revised": revised, "revision_pp": revision})
    if note:
        out["revision_note"] = note
    if not as_known:
        out["reference_rule"] = ("revised only; reference period chosen by a fixed conservative publication lag "
                                 "(monthly: two months back; quarterly: the quarter ending at least two full months back)")
    if row.key == "unemployment":
        out["footnote"] = mi.UK_UNEMP_FOOTNOTE
    return out


def panel(day, base: Path = UK_DIR) -> list[dict[str, Any]]:
    from . import macro_intl as mi
    from .macro_us import conservative_period

    out = []
    for r in ROWS:
        row = indicator_on(r, day, base)
        rel = load_releases(r.cdids[0], r.datasets, r.freq, base)
        if rel:
            cur = current_release(rel)
            expected = period_label(pd.Period(conservative_period(pd.Timestamp(day), r.freq), r.freq))

            def at(label, cur=cur, r=r):
                v = cur.values.get(parse_period(label, r.freq), np.nan)
                if not np.isfinite(v):
                    return None
                return {"value": _saar(v), "plain_qoq": float(v)} if r.key == "gdp" else {"value": float(v)}
            row = mi.move_if_stale(row, expected, at)
        out.append(row)
    return out
