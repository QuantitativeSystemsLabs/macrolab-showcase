"""Decision 180 (brief b2, memo item 6): the dollar-liquidity stores, local and git-ignored under ``data/liquidity/``.

Three published series, each a local source of the update engine (never in the cloud list; the precedent is the
Fiscal Data auctions store, decision 95(6)). Values are stored in the publisher's units and converted only for display:

- ``h41``: the Federal Reserve Board's H.4.1 XML zip (SDMX), six Wednesday series in millions of dollars;
- ``nyfed_repo``: the New York Fed's repo and reverse repo operation results, in dollars, by operation date;
- ``dts_tga``: the Daily Treasury Statement's Treasury General Account closing balance, in millions of dollars.

Merge rule (as the other incremental stores): the source's value wins and a change is logged to
``logs/liquidity_revisions.jsonl``; nothing is dropped; a missing value never overwrites a stored one.

The net-liquidity proxy (decision 179(2)) is computed at read time from one Wednesday's H.4.1 row and never stored:
L = total assets − Treasury General Account − reverse repurchase agreements (Others).
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET


class LiquidityError(RuntimeError):
    pass


def liquidity_dir() -> Path:
    from . import series as sr
    return sr.DATA_DIR / "liquidity"


REVISIONS_NAME = "liquidity_revisions.jsonl"
STORES = {"h41": "h41", "nyfed_repo": "nyfed_repo", "dts_tga": "dts_tga"}


def csv_path(name: str, base: Path) -> Path:
    return Path(base) / f"{name}.csv"


def meta_path(name: str, base: Path) -> Path:
    return Path(base) / f"{name}.meta.json"


# ---------------------------------------------------------------------------------------------------------------------
# The generic store: one row per date, text cells, never deletes
# ---------------------------------------------------------------------------------------------------------------------

def read_store(name: str, base: Path) -> dict[str, dict]:
    p = csv_path(name, base)
    if not p.exists():
        return {}
    return {r["date"]: dict(r) for r in csv.DictReader(io.StringIO(p.read_text(encoding="utf-8")))}


def csv_bytes(rows: dict[str, dict], columns: tuple[str, ...]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(("date",) + columns)
    for d in sorted(rows):
        w.writerow([d] + [rows[d].get(c, "") for c in columns])
    return buf.getvalue().encode("utf-8")


@dataclass
class MergeResult:
    rows: dict[str, dict]
    added: int = 0
    revised: int = 0
    revisions: list[dict] = field(default_factory=list)


def merge(stored: dict[str, dict], fetched: dict[str, dict], columns: tuple[str, ...], store: str,
          run_utc: str) -> MergeResult:
    """The source's value wins (a change is logged); a date or a cell the source no longer sends is kept; an empty
    fetched cell never overwrites a stored one."""
    rows = {d: dict(r) for d, r in stored.items()}
    res = MergeResult(rows)
    for d, new in sorted(fetched.items()):
        old = rows.get(d)
        if old is None:
            rows[d] = {"date": d, **{c: new.get(c, "") or "" for c in columns}}
            res.added += 1
            continue
        changed = False
        for c in columns:
            v = new.get(c, "") or ""
            if v == "" or v == old.get(c, ""):
                continue
            if old.get(c, ""):
                res.revisions.append({"store": store, "date": d, "column": c, "old": old[c], "new": v,
                                      "run_utc": run_utc})
                changed = True
            old[c] = v
        res.revised += changed
    lost = set(stored) - set(rows)
    if lost:                                            # impossible by construction
        raise LiquidityError(f"{store}: the merge would drop stored dates {sorted(lost)[:3]}")
    return res


def append_revisions(log_dir: Path, revisions: list[dict]) -> None:
    if not revisions:
        return
    p = Path(log_dir) / REVISIONS_NAME
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8", newline="\n") as f:
        for r in revisions:
            f.write(json.dumps(r) + "\n")


# ---------------------------------------------------------------------------------------------------------------------
# H.4.1 (Federal Reserve Board)
# ---------------------------------------------------------------------------------------------------------------------

H41_URL = "https://www.federalreserve.gov/releases/h41/data/FRB_h41_xml.zip"
H41_XML = "H41_data.xml"
H41_FIRST = "2002-12-18"
H41_UNIT_MULT = "1000000"
# The six series and the stored column for each (decision 180, Part 2.1)
H41_SERIES: dict[str, str] = {
    "RESPPA_N.WW": "total_assets_mn",
    "RESH4R_N.WW": "reserves_wed_mn",
    "RESH4R_XAW_N.WW": "reserves_avg_mn",
    "RESPPLLDT_N.WW": "tga_mn",
    "RESPPLLRD_N.WW": "rrp_others_mn",
    "RESPPLLRF_N.WW": "rrp_foreign_mn",
}
H41_COLUMNS = tuple(H41_SERIES.values())


@dataclass
class H41Parse:
    rows: dict[str, dict]
    series: dict[str, dict]              # key -> {column, description, unit, unit_mult, first, last, n}


def h41_parse(source) -> H41Parse:
    """Stream-parse H41_data.xml (from the zip at `source`, a path or bytes) keeping exactly the six series. A series
    missing, or with UNIT_MULT other than 1000000, refuses the parse."""
    with zipfile.ZipFile(io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else source) as zf:
        return _h41_stream(zf)


def _h41_stream(zf: zipfile.ZipFile) -> H41Parse:
    try:
        fh = zf.open(H41_XML)
    except KeyError:
        raise LiquidityError(f"H.4.1: {H41_XML} not in the zip") from None
    rows: dict[str, dict] = {}
    info: dict[str, dict] = {}
    current = None
    ann_type = None
    with fh:
        for event, el in ET.iterparse(fh, events=("start", "end")):
            tag = el.tag.rsplit("}", 1)[-1]
            if event == "start":
                if tag == "Series":
                    name = el.get("SERIES_NAME")
                    current = name if name in H41_SERIES else None
                    if current:
                        if current in info:
                            raise LiquidityError(f"H.4.1: series {current} appears twice")
                        if el.get("UNIT_MULT") != H41_UNIT_MULT:
                            raise LiquidityError(f"H.4.1: {current} has UNIT_MULT {el.get('UNIT_MULT')!r}, not "
                                                 f"{H41_UNIT_MULT} (millions); nothing written")
                        info[current] = {"column": H41_SERIES[current], "unit": el.get("UNIT"),
                                         "unit_mult": el.get("UNIT_MULT"), "currency": el.get("CURRENCY"),
                                         "description": None, "n": 0}
                continue
            if tag == "AnnotationType":
                ann_type = (el.text or "").strip()
            elif tag == "AnnotationText" and current and ann_type == "Short Description":
                info[current]["description"] = (el.text or "").strip()
            elif tag == "Obs" and current:
                d, v = el.get("TIME_PERIOD"), el.get("OBS_VALUE")
                if d and v not in (None, "") and d >= H41_FIRST:
                    float(v)
                    rows.setdefault(d, {"date": d})[H41_SERIES[current]] = v
                    i = info[current]
                    i["n"] += 1
                    i["first"] = min(i.get("first") or d, d)
                    i["last"] = max(i.get("last") or d, d)
                el.clear()
            elif tag == "Series":
                current = None
                el.clear()
    missing = [k for k in H41_SERIES if k not in info]
    if missing:
        raise LiquidityError(f"H.4.1: series not found: {', '.join(missing)}; nothing written")
    return H41Parse(rows, info)


def proxy(row: dict) -> int | None:
    """Decision 179(2): L = total assets − TGA − reverse repos (Others), one Wednesday's H.4.1 levels, millions."""
    try:
        return (int(row["total_assets_mn"]) - int(row["tga_mn"]) - int(row["rrp_others_mn"]))
    except (KeyError, TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------------------------------------------------
# New York Fed repo and reverse repo operations
# ---------------------------------------------------------------------------------------------------------------------

NYFED_SEARCH = "https://markets.newyorkfed.org/api/rp/results/search.json?startDate={start}&endDate={end}"
ON_RRP_FIRST = "2013-09-23"
# Decision 180(4), Part 1: the standing repo facility (SRF) took effect on 29 July 2021 (New York Fed, "Operating
# Policy Statement Regarding Repurchase Agreements", 28 July 2021); full allotment from 11 December 2025.
SRF_FIRST = "2021-07-29"
FULL_ALLOTMENT = "2025-12-11"
NYFED_COLUMNS = ("on_rrp_usd", "on_rrp_method", "srp_morning_usd", "srp_morning_method", "srp_afternoon_usd",
                 "srp_afternoon_method", "srp_other_usd", "srp_other_method")


def nyfed_url(start: dt.date | str, end: dt.date | str) -> str:
    return NYFED_SEARCH.format(start=start, end=end)


def repo_bucket(op: dict) -> str | None:
    """Which stored column an operation belongs to, or None when it is not stored:
    - a fixed-rate overnight reverse repo from 2013-09-23 -> on_rrp (small value exercises included);
    - an overnight repo from SRF_FIRST: close 08:30 -> morning; close 13:00 or later -> afternoon; otherwise other
      (small value exercises at 10:15, 10:30 or 10:45);
    - anything else (term operations, other types, repos before the facility) -> None."""
    if (op.get("term") or "").strip().lower() != "overnight":
        return None
    kind, method, d = op.get("operationType"), op.get("operationMethod"), op.get("operationDate") or ""
    close = (op.get("closeTime") or "").strip()
    if kind == "Reverse Repo" and method == "Fixed Rate" and d >= ON_RRP_FIRST:
        return "on_rrp"
    if kind == "Repo" and d >= SRF_FIRST:
        if close == "08:30":
            return "srp_morning"
        if close >= "13:00":
            return "srp_afternoon"
        return "srp_other"
    return None


def nyfed_parse(payload: dict | list) -> tuple[dict[str, dict], dict]:
    """Per operation date, the stored columns (dollars as integer text; methods as published). A second operation in
    the morning or afternoon slot of one date goes to `srp_other` (as a third operation does)."""
    ops = payload["repo"]["operations"] if isinstance(payload, dict) else payload
    rows: dict[str, dict] = {}
    seen: dict[tuple[str, str], int] = {}
    skipped: dict[str, int] = {}
    for op in sorted(ops, key=lambda o: (o.get("operationDate") or "", o.get("closeTime") or "",
                                         o.get("operationId") or "")):
        b = repo_bucket(op)
        if b is None:
            k = f"{op.get('operationType')} / {op.get('operationMethod')} / {op.get('term')}"
            skipped[k] = skipped.get(k, 0) + 1
            continue
        d = op["operationDate"]
        if b in ("srp_morning", "srp_afternoon") and seen.get((d, b)):
            b = "srp_other"
        seen[(d, b)] = seen.get((d, b), 0) + 1
        amt = int(op.get("totalAmtAccepted") or 0)
        r = rows.setdefault(d, {"date": d})
        r[f"{b}_usd"] = str(int(r.get(f"{b}_usd") or 0) + amt)
        methods = [m for m in (r.get(f"{b}_method") or "").split(" + ") if m]
        if op.get("operationMethod") not in methods:
            methods.append(op.get("operationMethod"))
        r[f"{b}_method"] = " + ".join(methods)
    return rows, {"skipped": skipped, "operations": len(ops)}


def srp_total(row: dict) -> int | None:
    """Standing repo operations' daily use: morning plus afternoon (decision 179(4))."""
    vals = [row.get("srp_morning_usd"), row.get("srp_afternoon_usd")]
    if not any(vals):
        return None
    return sum(int(v) for v in vals if v)


# ---------------------------------------------------------------------------------------------------------------------
# Daily Treasury Statement (Fiscal Data): the Treasury General Account's closing balance
# ---------------------------------------------------------------------------------------------------------------------

DTS_ENDPOINT = ("https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/"
                "operating_cash_balance")
DTS_FIELDS = "record_date,account_type,close_today_bal,open_today_bal"
DTS_FIRST = "2005-10-03"
DTS_PAGE = 10000
DTS_COLUMNS = ("close_mn", "label")
# (first date, last date, account_type, field holding the closing balance), decision 180, Part 2.3
DTS_ERAS = (
    (None, "2021-09-30", "Federal Reserve Account", "close_today_bal"),
    ("2021-10-01", "2022-04-15", "Treasury General Account (TGA)", "close_today_bal"),
    ("2022-04-18", None, "Treasury General Account (TGA) Closing Balance", "open_today_bal"),
)
# The other rows the table carries in the TGA's eras (read, not stored); any other label refuses the update.
DTS_COMPANIONS = {
    "Treasury General Account (TGA) Opening Balance", "Total TGA Deposits (Table II)",
    "Total TGA Withdrawals (Table II) (-)",
}
DTS_OTHER = {
    "Tax and Loan Note Accounts (Table V)", "Account Tax and Loan Note Accounts (Table V)",
    "Supplementary Financing Prog", "Supplementary Financing Program", "Supplementary Financing Programs",
    "Supplementary Financing Program Account", "Financial Institution Account", "Financial Institution Accoun",
    "Account Short-Term Cash Investments (Table V)", "Short-Term Cash Investments (Table V)",
}


def dts_url(start: str | None = None, page: int = 1) -> str:
    q = f"?fields={DTS_FIELDS}&sort=record_date&page%5Bsize%5D={DTS_PAGE}&page%5Bnumber%5D={page}"
    if start:
        q += f"&filter=record_date:gte:{start}"
    return DTS_ENDPOINT + q


def dts_era(d: str) -> tuple:
    for first, last, label, fld in DTS_ERAS:
        if (first is None or d >= first) and (last is None or d <= last):
            return first, last, label, fld
    raise LiquidityError(f"Daily Treasury Statement: {d} falls in no era (2021-09-30 to 2022-04-18 gap?)")


def dts_parse(records: list[dict]) -> dict[str, dict]:
    """The closing balance by era (decision 180, Part 2.3). A label the table is not known to carry, an era label on a
    date outside its era, a missing or non-numeric balance in the era's field, or two closing rows on one date refuse
    the update, naming the row."""
    rows: dict[str, dict] = {}
    era_labels = {e[2] for e in DTS_ERAS}
    for r in records:
        d, label = r.get("record_date") or "", (r.get("account_type") or "").strip()
        if label in DTS_OTHER:
            continue
        if label in DTS_COMPANIONS:
            if d < "2022-04-18":
                raise LiquidityError(f"Daily Treasury Statement: '{label}' on {d}, before its era (from 2022-04-18); "
                                     "nothing written")
            continue
        if label not in era_labels:
            raise LiquidityError(f"Daily Treasury Statement: unknown account_type '{label}' on {d}; nothing written")
        _, _, want, fld = dts_era(d)
        if label != want:
            raise LiquidityError(f"Daily Treasury Statement: '{label}' on {d} fits no era (expected '{want}'); "
                                 "nothing written")
        v = (r.get(fld) or "").strip()
        if not re.fullmatch(r"-?\d+(\.\d+)?", v):
            raise LiquidityError(f"Daily Treasury Statement: '{label}' on {d} has {fld} = {v!r}, not a balance; "
                                 "nothing written")
        if d in rows:
            raise LiquidityError(f"Daily Treasury Statement: two closing balances on {d}; nothing written")
        rows[d] = {"date": d, "close_mn": v, "label": label}
    return rows


# ---------------------------------------------------------------------------------------------------------------------
# The page's view (decision 180, Part 3): billions of dollars for display; the proxy computed here, never stored
# ---------------------------------------------------------------------------------------------------------------------

def _bn(text: str | None, scale: float) -> float | None:
    return round(int(text) / scale, 3) if text not in (None, "") else None


def _meta(name: str, base: Path) -> dict:
    p = meta_path(name, base)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def view(base: Path | None = None) -> dict:
    """GET /api/curves/liquidity: the weekly H.4.1 block (with the proxy) and the daily block (the TGA from the Daily
    Treasury Statement, ON RRP and standing repo operations from the New York Fed), in billions of dollars."""
    base = Path(base or liquidity_dir())
    h, n, t = (read_store(k, base) for k in ("h41", "nyfed_repo", "dts_tga"))
    wd = sorted(h)
    weekly = {
        "dates": wd, "frequency": "weekly, Wednesday levels (H.4.1)", "as_of": wd[-1] if wd else None,
        "units": "billions of dollars (published in millions)",
        "total_assets": [_bn(h[d].get("total_assets_mn"), 1e3) for d in wd],
        "reserves_wed": [_bn(h[d].get("reserves_wed_mn"), 1e3) for d in wd],
        "reserves_avg": [_bn(h[d].get("reserves_avg_mn"), 1e3) for d in wd],
        "tga": [_bn(h[d].get("tga_mn"), 1e3) for d in wd],
        "rrp_others": [_bn(h[d].get("rrp_others_mn"), 1e3) for d in wd],
        "proxy": [round(p / 1e3, 3) if (p := proxy(h[d])) is not None else None for d in wd],
    }
    dd = sorted(set(n) | set(t))
    srp = [(n.get(d) or {}) for d in dd]
    daily = {
        "dates": dd, "frequency": "daily (business days)", "units": "billions of dollars",
        "as_of": {"dts_tga": max(t) if t else None, "nyfed_repo": max(n) if n else None},
        "tga": [_bn((t.get(d) or {}).get("close_mn"), 1e3) for d in dd],
        "on_rrp": [_bn((n.get(d) or {}).get("on_rrp_usd"), 1e9) for d in dd],
        "srp": [(round(s / 1e9, 3) if (s := srp_total(r)) is not None else None) for r in srp],
        "srp_morning": [_bn(r.get("srp_morning_usd"), 1e9) for r in srp],
        "srp_afternoon": [_bn(r.get("srp_afternoon_usd"), 1e9) for r in srp],
        "srp_other": [_bn(r.get("srp_other_usd"), 1e9) for r in srp],
        "srp_first": SRF_FIRST,
        "markers": [{"date": FULL_ALLOTMENT, "label": "full allotment from 11 December 2025"}],
    }
    return {"weekly": weekly, "daily": daily,
            "metas": {k: {f: _meta(k, base).get(f) for f in ("source", "source_url", "units", "store_first",
                                                              "store_last", "rows")} for k in STORES},
            "proxy_tex": r"L_t = A_t - G_t - R_t",
            "srp_name": "standing repo operations (formerly the Standing Repo Facility)"}
