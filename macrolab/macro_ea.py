"""Lab 2, L2-5c-3: euro area, Germany, France and Italy current values from Eurostat (build spec decisions 54 and 56).

Datasets (JSON-stat Statistics API, https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/<dataset>):
- prc_hicp_minr: HICP annual rates (RCH_A) for TOTAL, TOT_X_NRG_FOOD (core) and SERV (services), geo EA (changing
  composition), DE, FR, IT;
- namq_10_gdp: GDP q/q growth (CLV_PCH_PRE, SCA, B1GQ), geo EA, DE, FR, IT;
- une_rt_m: unemployment rate (PC_ACT, SA, TOTAL, T), geo EA21 (the only euro-area aggregate), DE, FR, IT;
- ei_lm_m_vtg: the latest euro-area (EA) unemployment vintage, the revised value for the euro area (decision 54(5)).

Revised values come from these; as-known values stay the OECD editions until L2-5c-4 (core and services: revised
only). A revision is computed only for the same source and aggregate, so OECD versus Eurostat reads "different
sources (OECD vs Eurostat); revision not computed".

    python -m macrolab.cli fetch-ea-macro [--dry-run]

Credit (decision 54(9)): "Source: Eurostat, <dataset> (https://doi.org/10.2908/<DATASET>), accessed <date>", plus
"q/q annualised by MacroLab" on GDP.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlencode

import numpy as np
import pandas as pd

from . import net
from .curves import USER_AGENT
from .series import DATA_DIR, utc_now_iso
from .sources import eurostat as es

MACRO_ROOT = DATA_DIR / "macro"
SDMX = "https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1/"
PAUSE_SECONDS = 2.0
AREAS = ["ea", "de", "fr", "it"]
GEO = {"ea": "EA", "de": "DE", "fr": "FR", "it": "IT"}
UNE_GEO = {"ea": "EA21", "de": "DE", "fr": "FR", "it": "IT"}
COICOP = {"hicp": "TOTAL", "core_hicp": "TOT_X_NRG_FOOD", "services_hicp": "SERV"}
PRESS_NOTE = "HICP differs from the national CPI usually quoted in the press."
# Decision 58(1): the OECD CPI for Germany, France and Italy is the national CPI, per the OECD CPI FAQ ("The CPI
# series published by the OECD are National Consumer Price Indices computed by National Statistical Office (NSO) of
# OECD member countries following their own methodology."), consistent with the stored values (mean gaps against HICP
# DE 0.25, FR 0.20, IT 0.18 pp; Germany Oct 2022 8.8 vs 11.6). The euro-area OECD series is HICP (mean gap 0.03 pp).
OECD_MEASURE = {"ea": "HICP", "de": "OECD national CPI", "fr": "OECD national CPI", "it": "OECD national CPI"}
EA21_NOTE = ("stored for reference; not shown (euro-area unemployment uses the latest EA vintage, decision 54(5))")


class EaError(RuntimeError):
    """A Eurostat answer could not be used; a download run stops on the first error."""


def ea_dir(area: str, base: Path = MACRO_ROOT) -> Path:
    return Path(base) / area / "eurostat"


# ---------------------------------------------------------------------------
# Requests (built by code; the count shown for approval is len(requests(...)), decision 56(4))
# ---------------------------------------------------------------------------

DATA_PARAMS: dict[str, tuple[str, list[tuple[str, str]]]] = {
    "prc_hicp_minr": ("prc_hicp_minr", [("freq", "M"), ("unit", "RCH_A"), ("coicop18", "TOTAL"),
                                        ("coicop18", "TOT_X_NRG_FOOD"), ("coicop18", "SERV"), ("geo", "EA"),
                                        ("geo", "DE"), ("geo", "FR"), ("geo", "IT")]),
    "namq_10_gdp": ("namq_10_gdp", [("freq", "Q"), ("unit", "CLV_PCH_PRE"), ("s_adj", "SCA"), ("na_item", "B1GQ"),
                                    ("geo", "EA"), ("geo", "DE"), ("geo", "FR"), ("geo", "IT")]),
    "une_rt_m": ("une_rt_m", [("freq", "M"), ("s_adj", "SA"), ("age", "TOTAL"), ("unit", "PC_ACT"), ("sex", "T"),
                              ("geo", "EA21"), ("geo", "DE"), ("geo", "FR"), ("geo", "IT")]),
    "ei_lm_m_vtg": ("ei_lm_m_vtg", [("freq", "M"), ("unit", "PC_ACT"), ("s_adj", "SA"), ("sex", "T"), ("age", "TOTAL"),
                                    ("geo", "EA")]),
}


def data_url(name: str, revdate: str | None = None) -> str:
    dataset, params = DATA_PARAMS[name]
    params = list(params) + ([("revdate", revdate)] if name == "ei_lm_m_vtg" else [])
    return es.API + dataset + "?" + urlencode([("format", "JSON"), ("lang", "EN")] + params)


def requests(latest_revdate: str) -> list[tuple[str, str]]:
    """The one-off download: the four data requests (name, url)."""
    return [(n, data_url(n, latest_revdate if n == "ei_lm_m_vtg" else None)) for n in DATA_PARAMS]


# L2-5c-4 (decision 57(5)): the as-known downloads.
ASKNOWN_PARAMS: dict[str, tuple[str, list[tuple[str, str]]]] = {
    "prc_hicp_fpd": ("prc_hicp_fpd", [("freq", "M"), ("unit", "RCH_A"), ("coicop18", "TOTAL"),
                                      ("coicop18", "TOT_X_NRG_FOOD"), ("coicop18", "SERV"), ("geo", "EA"), ("geo", "DE"),
                                      ("geo", "FR"), ("geo", "IT"), ("release", "FLS"), ("release", "FIN"),
                                      ("sinceTimePeriod", "2026-01")]),
    "ei_lm_m_vtg": ("ei_lm_m_vtg", [("freq", "M"), ("unit", "PC_ACT"), ("s_adj", "SA"), ("sex", "T"),
                                    ("age", "TOTAL"), ("geo", "EA"), ("geo", "DE"), ("geo", "FR"), ("geo", "IT")]),
    "ei_lm_m_vtgfix": ("ei_lm_m_vtgfix", [("freq", "M"), ("unit", "PC_ACT"), ("s_adj", "SA"), ("sex", "T"),
                                          ("age", "TOTAL"), ("geo", "EA"), ("geo", "DE"), ("geo", "FR"), ("geo", "IT")]),
    "ei_na_q_vtg": ("ei_na_q_vtg", [("freq", "Q"), ("s_adj", "SCA"), ("unit", "CLV05_MEUR"), ("geo", "EA")]),
}
SPLIT_ABOVE = 50_000               # estimated values per request above which the plan splits by geo (decision 58(2))
ALWAYS_SPLIT = ("ei_lm_m_vtg", "ei_lm_m_vtgfix")   # vintage datasets are always split by area (decision 58(2))


def asknown_url(name: str, extra: list[tuple[str, str]] | None = None, geos: list[str] | None = None) -> str:
    dataset, params = ASKNOWN_PARAMS[name]
    if geos is not None:
        params = [(k, v) for k, v in params if k != "geo"] + [("geo", g) for g in geos]
    return es.API + dataset + "?" + urlencode([("format", "JSON"), ("lang", "EN")] + params + (extra or []))


def asknown_requests(estimates: dict[str, int] | None = None) -> list[tuple[str, str]]:
    """The as-known data requests (name, url). Vintage datasets are always split by area; any other request whose
    estimated number of values is above SPLIT_ABOVE is split by geo too (decided by code; decisions 56(4), 58(2))."""
    out = []
    for n, (ds, params) in ASKNOWN_PARAMS.items():
        geos = [v for k, v in params if k == "geo"]
        if len(geos) > 1 and (n in ALWAYS_SPLIT or (estimates and estimates.get(n, 0) > SPLIT_ABOVE)):
            out += [(f"{n}_{g}", asknown_url(n, geos=[g])) for g in geos]
        else:
            out.append((n, asknown_url(n)))
    return out


def dataflow_url(dataset: str) -> str:
    return f"{SDMX}dataflow/ESTAT/{dataset.upper()}"


def constraint_url(dataset: str) -> str:
    return f"{SDMX}contentconstraint/ESTAT/{dataset.upper()}"


def parse_update_data(xml: str) -> str | None:
    """UPDATE_DATA from a dataflow's annotations (for example '2026-11-18T11:00:00+0100')."""
    for a in re.findall(r"<(?:c|common):Annotation>(.*?)</(?:c|common):Annotation>", xml, re.S):
        if re.search(r"<(?:c|common):AnnotationType>UPDATE_DATA<", a):
            m = re.search(r"<(?:c|common):AnnotationTitle>([^<]+)", a)
            return m.group(1).strip() if m else None
    return None


def revdates_after(xml: str, last: str) -> list[str]:
    """All revdates in a content constraint later than `last` (sorted)."""
    m = re.search(r'<(?:c|common):KeyValue id="revdate">(.*?)</(?:c|common):KeyValue>', xml, re.S)
    if not m:
        raise EaError("no revdate values in the content constraint")
    return sorted(v for v in re.findall(r"<(?:c|common):Value>([^<]+)", m.group(1)) if v > last)


def parse_latest_revdate(xml: str) -> str:
    m = re.search(r'<(?:c|common):KeyValue id="revdate">(.*?)</(?:c|common):KeyValue>', xml, re.S)
    if not m:
        raise EaError("no revdate values in the content constraint")
    return max(re.findall(r"<(?:c|common):Value>([^<]+)", m.group(1)))


def curl_get(url: str, dest: Path) -> int:
    part = dest.with_name(dest.name + ".part")
    r = net.run_curl(["-4", "-sS", "-L", "--max-time", "180", "-A", USER_AGENT, "-o", str(part),
                        "-w", "%{http_code}", url], capture_output=True, text=True)
    code = int(r.stdout.strip()) if r.stdout.strip().isdigit() else 0
    if code == 200 and part.exists() and part.stat().st_size > 0:
        part.replace(dest)
    else:
        part.unlink(missing_ok=True)
    return code


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

def _csv(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False, float_format="%.10g", lineterminator="\n").encode("utf-8")


def _period_label(t: str) -> str:
    return t                                              # JSON-stat periods: 'YYYY-MM' or 'YYYY-Qn' as published


def store_items(answers: dict[str, str], accessed: str, base: Path = MACRO_ROOT) -> list[tuple[Path, bytes]]:
    """From the four JSON-stat answers, the files to write (byte-stable via update.write_files)."""
    from .update import meta_bytes

    items: list[tuple[Path, bytes]] = []
    docs = {n: json.loads(t) for n, t in answers.items()}

    def put(area, stem, df, meta):
        d = ea_dir(area, base)
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"{stem}.csv"
        mp = d / f"{stem}.meta.json"
        old = json.loads(mp.read_text(encoding="utf-8")) if mp.exists() else {}
        volatile = ("retrieved_utc", "accessed", "credit", "last_update")
        if old and {k: v for k, v in old.items() if k not in volatile} == \
                {k: v for k, v in meta.items() if k not in volatile}:
            # unchanged data: keep the original access date and credit (byte-stable)
            meta = {**meta, "retrieved_utc": old.get("retrieved_utc"), "accessed": old.get("accessed"),
                    "credit": old.get("credit", meta["credit"])}
        if "last_update" in old:
            meta["last_update"] = old["last_update"]
        items.append((p, _csv(df)))
        items.append((mp, meta_bytes(mp, meta)))

    def common(name, doc, area_code, key):
        dataset = DATA_PARAMS[name][0]
        return {"dataset": dataset, "key": key, "doi": f"https://doi.org/10.2908/{dataset.upper()}",
                "title": doc.get("label"), "eurostat_updated": doc.get("updated"),
                "area": area_code, "area_label": es.labels(doc, "geo").get(area_code),
                "credit": es.credit(dataset, accessed, "q/q annualised by MacroLab" if dataset == "namq_10_gdp"
                                    else None),
                "accessed": accessed, "retrieved_utc": utc_now_iso()}

    def frame(df):
        out = df[["time", "value", "status"]].rename(columns={"time": "period"}).sort_values("period")
        out["status"] = out["status"].fillna("")
        return out.reset_index(drop=True)

    minr = es.parse_jsonstat(docs["prc_hicp_minr"]) if "prc_hicp_minr" in docs else None
    gdp = es.parse_jsonstat(docs["namq_10_gdp"]) if "namq_10_gdp" in docs else None
    une = es.parse_jsonstat(docs["une_rt_m"]) if "une_rt_m" in docs else None
    for area in AREAS:
        g = GEO[area]
        if minr is not None:
            for stem, code in COICOP.items():
                sub = minr[(minr["geo"] == g) & (minr["coicop18"] == code)]
                if sub.empty:
                    raise EaError(f"prc_hicp_minr has no {code} values for {g}")
                put(area, stem, frame(sub), common("prc_hicp_minr", docs["prc_hicp_minr"], g, f"M.RCH_A.{code}.{g}"))
        if gdp is not None:
            sub = gdp[gdp["geo"] == g]
            if sub.empty:
                raise EaError(f"namq_10_gdp has no values for {g}")
            put(area, "gdp", frame(sub), common("namq_10_gdp", docs["namq_10_gdp"], g, f"Q.CLV_PCH_PRE.SCA.B1GQ.{g}"))
        if une is not None:
            u = UNE_GEO[area]
            sub = une[une["geo"] == u]
            if sub.empty:
                raise EaError(f"une_rt_m has no values for {u}")
            m = common("une_rt_m", docs["une_rt_m"], u, f"M.SA.TOTAL.PC_ACT.T.{u}")
            if area == "ea":
                m["note"] = EA21_NOTE                                # decision 57(3)
            put(area, "unemployment", frame(sub), m)
    if "ei_lm_m_vtg" not in docs:
        return items
    v = es.parse_jsonstat(docs["ei_lm_m_vtg"])
    if v.empty or v["revdate"].nunique() != 1:
        raise EaError("ei_lm_m_vtg: expected exactly one revdate")
    vdf = v[["revdate", "time", "value"]].rename(columns={"time": "period"}).sort_values("period").reset_index(drop=True)
    meta = common("ei_lm_m_vtg", docs["ei_lm_m_vtg"], "EA", "M.PC_ACT.SA.T.TOTAL.EA.<revdate>")
    meta["revdate"] = str(vdf["revdate"].iloc[0])
    put("ea", "unemployment_latest_vintage", vdf, meta)
    return items


def fetch(raw_dir: Path, get: Callable[[str, Path], int] = curl_get, sleep: Callable[[float], None] = time.sleep,
          base: Path = MACRO_ROOT, accessed: str | None = None, log: Callable[[str], None] = print) -> dict:
    """The approved one-off download: the latest revdate from metadata, then the four data requests; stop on the
    first error. Then store."""
    from .update import write_files

    raw_dir = Path(raw_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)
    stats = {"requests": [], "bytes": 0}

    def one(name, url):
        if stats["requests"]:
            sleep(PAUSE_SECONDS)
        dest = raw_dir / name
        code = get(url, dest)
        size = dest.stat().st_size if code == 200 and dest.exists() else 0
        stats["requests"].append((name, code, size))
        stats["bytes"] += size
        log(f"  {name}: HTTP {code}, {size} bytes")
        if code != 200:
            raise EaError(f"Eurostat answered HTTP {code} for {url}; stopped")
        return dest.read_text(encoding="utf-8")

    rev = parse_latest_revdate(one("ei_lm_m_vtg_constraint.xml", constraint_url("ei_lm_m_vtg")))
    answers = {n: one(f"{n}.json", url) for n, url in requests(rev)}
    write_files(store_items(answers, accessed or dt.date.today().isoformat(), base))
    stats["latest_revdate"] = rev
    return stats


def store_from_raw(raw_dir: Path, base: Path = MACRO_ROOT, accessed: str | None = None) -> list[Path]:
    """Store from answers already downloaded (no requests)."""
    from .update import write_files

    answers = {n: (Path(raw_dir) / f"{n}.json").read_text(encoding="utf-8") for n in DATA_PARAMS}
    if accessed is None:
        accessed = dt.date.fromtimestamp((Path(raw_dir) / "prc_hicp_minr.json").stat().st_mtime).isoformat()
    items = store_items(answers, accessed, base)
    write_files(items)
    return [p for p, _ in items]


# The `update` source `eurostat` (decision 56, B4): the stored file whose meta carries each dataset's update time.
STAMP_FILE = {"prc_hicp_minr": ("ea", "hicp"), "namq_10_gdp": ("ea", "gdp"), "une_rt_m": ("ea", "unemployment"),
              "ei_lm_m_vtg": ("ea", "unemployment_latest_vintage")}


def stored_meta(dataset: str, base: Path = MACRO_ROOT) -> dict:
    area, stem = STAMP_FILE[dataset]
    p = ea_dir(area, base) / f"{stem}.meta.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


# ---------------------------------------------------------------------------
# L2-5c-4: as-known storage (decision 57(5))
# ---------------------------------------------------------------------------

KEEP_MONTHS, KEEP_QUARTERS = 36, 12        # last periods kept per vintage
FPD_FROM = "2026-01"                       # first-released HICP used from this reference month (decisions 54(4), 56(3))
VTGFIX_LAST = "2020-12-22"                 # last revdate of ei_lm_m_vtgfix; later revdates are ei_lm_m_vtg
ESTIMATED = "release date estimated (Eurostat's stated timing)"


def fls_known_from(period: str) -> dt.date:
    """Flash: the 3rd working day (Mon-Fri) of the month after the reference month."""
    p = pd.Period(period, "M") + 1
    d, n = p.start_time.date(), 0
    while True:
        if d.weekday() < 5:
            n += 1
            if n == 3:
                return d
        d += dt.timedelta(days=1)


def fin_known_from(period: str) -> dt.date:
    """Full release: the 18th calendar day after the end of the reference month."""
    return pd.Period(period, "M").end_time.date() + dt.timedelta(days=18)


def _trim(df: pd.DataFrame, keep: int) -> pd.DataFrame:
    df = df.sort_values(["revdate", "period"])
    return df.groupby("revdate", group_keys=False).tail(keep).reset_index(drop=True)


def asknown_items(fpd: str | None, vintages: dict[str, list[str]], gdp_vtg: str | None, accessed: str,
                  base: Path = MACRO_ROOT, existing: bool = False) -> list[tuple[Path, bytes]]:
    """The L2-5c-4 files from raw JSON-stat answers: hicp_first_released (per area), unemployment_vintages (per area;
    `vintages` maps geo -> answers from ei_lm_m_vtgfix and ei_lm_m_vtg) and ea/gdp_vintages. With `existing`, new
    vintages are added to the stored ones (the refresh)."""
    from .update import meta_bytes

    items: list[tuple[Path, bytes]] = []

    def meta_for(dataset, doc, key, extra):
        return {"dataset": dataset, "key": key, "doi": f"https://doi.org/10.2908/{dataset.upper()}",
                "title": doc.get("label"), "eurostat_updated": doc.get("updated"),
                "credit": es.credit(dataset, accessed), "accessed": accessed, "retrieved_utc": utc_now_iso(), **extra}

    def put(area, stem, df, meta):
        d = ea_dir(area, base)
        d.mkdir(parents=True, exist_ok=True)
        mp = d / f"{stem}.meta.json"
        old = json.loads(mp.read_text(encoding="utf-8")) if mp.exists() else {}
        volatile = ("retrieved_utc", "accessed", "credit", "last_update")
        if old and {k: v for k, v in old.items() if k not in volatile} == {k: v for k, v in meta.items() if k not in volatile}:
            meta = {**meta, "retrieved_utc": old.get("retrieved_utc"), "accessed": old.get("accessed"),
                    "credit": old.get("credit", meta["credit"])}
        if "last_update" in old:
            meta["last_update"] = old["last_update"]
        items.append((d / f"{stem}.csv", _csv(df)))
        items.append((mp, meta_bytes(mp, meta)))

    if fpd is not None:
        doc = json.loads(fpd)
        f = es.parse_jsonstat(doc)
        f = f[f["time"] >= FPD_FROM]
        for area in AREAS:
            sub = f[f["geo"] == GEO[area]]
            if sub.empty:
                raise EaError(f"prc_hicp_fpd has no values for {GEO[area]}")
            rows = []
            for r in sub.itertuples():
                kf = fls_known_from(r.time) if r.release == "FLS" else fin_known_from(r.time)
                rows.append((r.coicop18, r.time, r.release, r.value, kf.isoformat(), "estimated"))
            df = pd.DataFrame(rows, columns=["coicop", "period", "release", "value", "known_from", "known_from_basis"]
                              ).sort_values(["coicop", "period", "release"]).reset_index(drop=True)
            put(area, "hicp_first_released", df, meta_for("prc_hicp_fpd", doc, f"M.RCH_A.<coicop>.<release>.{GEO[area]}", {
                "from_period": FPD_FROM, "known_from_rule": "FLS: 3rd working day of the month after the reference "
                "month; FIN: 18th calendar day after the end of the reference month (" + ESTIMATED + ")"}))
    for geo, docs in vintages.items():
        area = {v: k for k, v in GEO.items()}[geo]
        frames, updated = [], []
        for text in docs:
            doc = json.loads(text)
            v = es.parse_jsonstat(doc)
            if (v["geo"] != geo).any():
                raise EaError(f"unemployment vintages: unexpected geo in the answer for {geo}")
            frames.append(v[["revdate", "time", "value"]].rename(columns={"time": "period"}))
            updated.append(doc.get("updated") or "")
        new = pd.concat(frames)
        if existing:
            got = load_vintages(area, "unemployment_vintages", base)
            if got is not None:
                new = pd.concat([got[0][~got[0]["revdate"].isin(new["revdate"])], new])
        df = _trim(new, KEEP_MONTHS)
        revs = sorted(df["revdate"].unique())
        put(area, "unemployment_vintages", df, {
            "dataset": "ei_lm_m_vtgfix + ei_lm_m_vtg", "key": f"M.PC_ACT.SA.T.TOTAL.{geo}.<revdate>",
            "doi": "https://doi.org/10.2908/EI_LM_M_VTG; https://doi.org/10.2908/EI_LM_M_VTGFIX",
            "eurostat_updated": max(updated), "area": geo, "vintages": len(revs), "first_revdate": revs[0],
            "last_revdate": revs[-1], "vtgfix_last_revdate": VTGFIX_LAST, "trim": f"last {KEEP_MONTHS} months per vintage",
            "known_from_rule": "revdate (REVDATE codelist: 'the date when the vintages (real-time data) were published')",
            "credit": es.credit("ei_lm_m_vtg", accessed) + "; " + es.credit("ei_lm_m_vtgfix", accessed),
            "accessed": accessed, "retrieved_utc": utc_now_iso()})
    if gdp_vtg is not None:
        doc = json.loads(gdp_vtg)
        g = es.parse_jsonstat(doc)
        new = g[["revdate", "time", "value"]].rename(columns={"time": "period", "value": "level"})
        if existing:
            got = load_vintages("ea", "gdp_vintages", base)
            if got is not None:
                new = pd.concat([got[0][~got[0]["revdate"].isin(new["revdate"])], new])
        df = _trim(new, KEEP_QUARTERS)
        revs = sorted(df["revdate"].unique())
        put("ea", "gdp_vintages", df, meta_for("ei_na_q_vtg", doc, "Q.<revdate>.SCA.CLV05_MEUR.EA", {
            "area": "EA", "vintages": len(revs), "first_revdate": revs[0], "last_revdate": revs[-1],
            "trim": f"last {KEEP_QUARTERS} quarters per vintage", "unit": "CLV05_MEUR (chain-linked volumes, 2005, million EUR)",
            "known_from_rule": "revdate"}))
    return items


def store_asknown_from_raw(raw_dir: Path, base: Path = MACRO_ROOT, accessed: str | None = None) -> list[Path]:
    from .update import write_files

    raw_dir = Path(raw_dir)
    accessed = accessed or dt.date.fromtimestamp((raw_dir / "prc_hicp_fpd.json").stat().st_mtime).isoformat()
    vint = {g: [(raw_dir / f"ei_lm_m_vtgfix_{g}.json").read_text(encoding="utf-8"),
                (raw_dir / f"ei_lm_m_vtg_{g}.json").read_text(encoding="utf-8")] for g in GEO.values()}
    items = asknown_items((raw_dir / "prc_hicp_fpd.json").read_text(encoding="utf-8"), vint,
                          (raw_dir / "ei_na_q_vtg.json").read_text(encoding="utf-8"), accessed, base)
    write_files(items)
    return [p for p, _ in items]


def load_vintages(area: str, stem: str, base: Path = MACRO_ROOT) -> tuple[pd.DataFrame, dict] | None:
    p = ea_dir(area, base) / f"{stem}.csv"
    if not p.exists():
        return None
    df = pd.read_csv(p, dtype={"revdate": str, "period": str, "coicop": str, "release": str, "known_from": str})
    return df, json.loads(p.with_suffix(".meta.json").read_text(encoding="utf-8"))


def eurostat_as_known(area: str, row: "Row", day: pd.Timestamp, base: Path = MACRO_ROOT) -> dict | None:
    """Decision 57(5): the newest Eurostat release known on the date, or None."""
    d = day.date().isoformat()
    if row.key in ("cpi", "core_cpi", "services_cpi"):
        got = load_vintages(area, "hicp_first_released", base)
        if got is None:
            return None
        f = got[0][(got[0]["coicop"] == COICOP[row.stem]) & (got[0]["known_from"] <= d)]
        if f.empty:
            return None
        period = f["period"].max()
        at = f[f["period"] == period]
        pick = at[at["release"] == "FIN"] if (at["release"] == "FIN").any() else at[at["release"] == "FLS"]
        r = pick.iloc[0]
        kind = "full release" if r["release"] == "FIN" else "flash"
        return {"value": float(r["value"]), "reference_period": period, "source": "Eurostat",
                "dataset": "prc_hicp_fpd", "release": r["release"], "known_from": r["known_from"],
                "known_from_basis": "estimated", "area": GEO[area], "measure": "HICP",
                "label": f"Eurostat first {kind} (prc_hicp_fpd {r['release']}), known from {r['known_from']}; {ESTIMATED}"}
    if row.key == "unemployment":
        got = load_vintages(area, "unemployment_vintages", base)
        if got is None:
            return None
        v = got[0][got[0]["revdate"] <= d]
        if v.empty:
            return None
        rev = v["revdate"].max()
        last = v[v["revdate"] == rev].sort_values("period").iloc[-1]
        ds = "ei_lm_m_vtgfix" if rev <= VTGFIX_LAST else "ei_lm_m_vtg"
        return {"value": float(last["value"]), "reference_period": last["period"], "source": "Eurostat",
                "dataset": ds, "release": rev, "known_from": rev, "area": GEO[area],
                "label": f"Eurostat {ds} vintage {rev}" + (f" ({GEO[area]})" if area == "ea" else "")}
    if row.key == "gdp" and area == "ea":
        got = load_vintages("ea", "gdp_vintages", base)
        if got is None:
            return None
        v = got[0][got[0]["revdate"] <= d]
        if v.empty:
            return None
        rev = v["revdate"].max()
        lv = v[v["revdate"] == rev].sort_values("period")
        if len(lv) < 2:
            return None
        q = (lv["level"].iloc[-1] / lv["level"].iloc[-2] - 1) * 100
        return {"value": _saar(q), "plain_qoq": float(q), "reference_period": lv["period"].iloc[-1],
                "source": "Eurostat", "dataset": "ei_na_q_vtg", "release": rev, "known_from": rev, "area": "EA",
                "label": f"Eurostat ei_na_q_vtg vintage {rev} (EA; q/q computed from levels)"}
    return None


# ---------------------------------------------------------------------------
# Loading and the panel
# ---------------------------------------------------------------------------

def load(area: str, stem: str, base: Path = MACRO_ROOT) -> tuple[pd.Series, dict] | None:
    p = ea_dir(area, base) / f"{stem}.csv"
    if not p.exists():
        return None
    df = pd.read_csv(p, dtype={"period": str, "status": str, "revdate": str}, keep_default_na=False,
                     na_values={"value": [""]})
    meta = json.loads(p.with_suffix(".meta.json").read_text(encoding="utf-8"))
    return pd.Series(df["value"].astype(float).to_numpy(), index=df["period"].to_list()), meta


def stored(base: Path = MACRO_ROOT) -> bool:
    return all((ea_dir(a, base) / "hicp.csv").exists() for a in AREAS)


@dataclass(frozen=True)
class Row:
    key: str
    name: str
    stem: str
    freq: str
    unit: str
    oecd: str | None
    definition: str


ROWS = [
    Row("cpi", "HICP", "hicp", "M", "%", "cpi", "HICP annual rate of change, all items (Eurostat prc_hicp_minr, TOTAL)."),
    Row("core_cpi", "Core HICP", "core_hicp", "M", "%", None,
        "HICP annual rate excluding energy, food, alcohol and tobacco (Eurostat prc_hicp_minr, TOT_X_NRG_FOOD)."),
    Row("services_cpi", "Services HICP", "services_hicp", "M", "%", None,
        "HICP annual rate, services (Eurostat prc_hicp_minr, SERV)."),
    Row("gdp", "Real GDP growth", "gdp", "Q", "%", "gdp",
        "Real GDP q/q growth (Eurostat namq_10_gdp, CLV_PCH_PRE, SCA), shown at a seasonally adjusted annual rate "
        "((1 + q/100)^4 - 1) x 100 (annualised by MacroLab) with the plain q/q beside it."),
    Row("unemployment", "Unemployment rate", "unemployment", "M", "% (level)", "unemployment",
        "Unemployment rate, % of the labour force, seasonally adjusted (Eurostat une_rt_m; euro area: the latest "
        "ei_lm_m_vtg vintage, geo EA)."),
]


def _f(x) -> float | None:
    return None if x is None or not np.isfinite(x) else float(x)


def _saar(q: float) -> float:
    return ((1 + q / 100) ** 4 - 1) * 100


def indicator_on(area: str, row: Row, day, base: Path = MACRO_ROOT) -> dict[str, Any]:
    from . import macro_intl as mi
    from .macro_us import conservative_period

    day = pd.Timestamp(day)
    out: dict[str, Any] = {"key": row.key, "name": row.name, "definition": row.definition,
                           "frequency": "monthly" if row.freq == "M" else "quarterly", "unit": row.unit}
    as_known, period, status, credit = None, None, None, []
    es_known = eurostat_as_known(area, row, day, base)
    if es_known is not None:                                     # L2-5c-4: Eurostat as-known first
        as_known, period = es_known, es_known["reference_period"]
        if mi.stale_check(period, day, row.freq)["stale"]:      # decision 43
            as_known["stale"] = True
            as_known["stale_note"] = f"stale: latest Eurostat period {period}"
    elif row.oecd:
        o = mi.indicator_on(area, mi.BY_KEY[row.oecd], day)
        if o["as_known"]:
            measure = OECD_MEASURE[area] if row.key == "cpi" else None
            label = (f"{measure}, " if measure and measure != "HICP" else "") + \
                f"OECD edition {o['as_known']['edition_label']}" + (f" ({o['as_known']['area']})" if area == "ea" else "")
            as_known = {**o["as_known"], "source": "OECD", "label": label}
            if measure:
                as_known["measure"] = measure
            period = o["reference_period"]
            credit.append(mi.CREDIT)
        else:
            status = o["status"]
        for k in ("footnote",):
            if k in o:
                out[k] = o[k]
    else:
        status = ("revised only: before the first Eurostat first release (prc_hicp_fpd from 2026-01)"
                  if row.key in ("core_cpi", "services_cpi") else "revised only: no as-known source on this date")
    if period is None:
        period = mi._label(conservative_period(day, row.freq), row.freq)
    if area == "ea" and row.key == "unemployment":
        got = load("ea", "unemployment_latest_vintage", base)
        dataset_area = "EA"
    else:
        got = load(area, row.stem, base)
        dataset_area = GEO[area] if row.key != "unemployment" else UNE_GEO[area]
    revised: dict[str, Any] = {"value": None, "source": "Eurostat", "area": dataset_area}
    if got is None:
        revised["status"] = "awaiting Eurostat data"
    else:
        s, meta = got
        v = s.get(period, np.nan)
        if row.key == "gdp":
            revised["plain_qoq"] = _f(v)
            v = _saar(v) if np.isfinite(v) else np.nan
        revised.update({"value": _f(v), "dataset": meta["dataset"], "key": meta["key"],
                        "area_label": meta.get("area_label"), "updated": meta.get("eurostat_updated"),
                        "label": f"Eurostat {meta['dataset']}" + (f", vintage {meta['revdate']}" if meta.get("revdate")
                                                                  else "") +
                                 (f" ({dataset_area})" if area == "ea" else "")})
        known = s.dropna()
        if revised["value"] is None and len(known) and str(known.index[-1]) < period:
            revised["status"] = f"Eurostat ends {known.index[-1]}"
        credit.insert(0, meta["credit"])
    revision, note = None, None
    if as_known and revised["value"] is not None:
        if row.key == "cpi" and as_known.get("measure") not in (None, "HICP"):
            note = "different measures (national CPI vs HICP); revision not computed"      # decision 58(1)
        elif as_known.get("source") != "Eurostat":
            note = f"different sources ({as_known.get('source')} vs Eurostat); revision not computed"
        elif row.key == "cpi" and as_known.get("measure", "HICP") != "HICP":
            note = "different measures; revision not computed"
        elif as_known.get("area") != revised["area"]:
            note = f"different aggregates ({as_known.get('area')} vs {revised['area']}); revision not computed"
        else:
            revision = revised["value"] - as_known["value"]
    out.update({"reference_period": period, "as_known": as_known, "status": status or "as-known",
                "revised": revised, "revision_pp": revision, "credit": credit})
    if note:
        out["revision_note"] = note
    if as_known and as_known.get("dataset") == "ei_na_q_vtg":
        out["rounding_note"] = "as-known computed from levels; revised is the published rate"
    if not as_known:
        out["reference_rule"] = ("revised only; reference period chosen by a fixed conservative publication lag "
                                 "(monthly: two months back; quarterly: the quarter ending at least two full months back)")
    return out


def revised_at(area: str, row: Row, base: Path = MACRO_ROOT) -> Callable[[str], dict | None]:
    got = load("ea", "unemployment_latest_vintage", base) if (area == "ea" and row.key == "unemployment") \
        else load(area, row.stem, base)

    def at(label: str) -> dict | None:
        if got is None:
            return None
        v = got[0].get(label, np.nan)
        if not np.isfinite(v):
            return None
        return {"value": _saar(v), "plain_qoq": float(v)} if row.key == "gdp" else {"value": float(v)}
    return at


def panel(area: str, day, base: Path = MACRO_ROOT) -> list[dict[str, Any]]:
    from . import macro_intl as mi
    from .macro_us import conservative_period

    out = []
    for r in ROWS:
        row = indicator_on(area, r, day, base)
        expected = mi._label(conservative_period(pd.Timestamp(day), r.freq), r.freq)
        out.append(mi.move_if_stale(row, expected, revised_at(area, r, base)))
    return out
