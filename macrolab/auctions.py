"""Roadmap item 17, milestone A-1 (decision 95(6)-(7)): US Treasury auctions from the Fiscal Data API.

Sources (found in the stage 1 probe, decision 94 Part E; the old `auctions_query` / `upcoming_auctions` tables stopped
on 2026-10-16):
- `v1/accounting/od/treasury_securities_auctions_v2`  ("Treasury Securities Auctions Data (Updated)"): one row per
  announced or auctioned security (CUSIP and issue date are its unique identifiers), with results once auctioned;
- `v1/accounting/od/upcoming_auctions_v2` ("Treasury Securities Upcoming Auctions (Updated)"): auctions to be held.

Storage (git-ignored, local, refreshed by the local triggers; decision 95(6)): `data/auctions/us.csv`, one row per
auction (key: CUSIP + competitive close date, since a security is auctioned again when reopened) and `us.meta.json`
(field names, Fiscal Data types and formats, units, counts, first and last record dates).

Conventions (decision 95(7)):
- close times are labelled "(EST)" by Fiscal Data and are New York local times: converted with America/New_York
  (daylight saving), never a fixed UTC-5;
- amounts in US dollars as published (integers); yields and rates in percent as published;
- the bid-to-cover ratio excludes SOMA amounts (Fiscal Data's definition);
- the curve comparison: a nominal note or bond's high yield against the US par curve, a TIPS high yield against the US
  real par curve, a bill's investment rate (its bond-equivalent, "coupon equivalent" yield) against the par curve, all
  at the remaining time to maturity from the issue date, PCHIP on that day's published par yields, no extrapolation;
  never a bill's discount rate, never an FRN, never a tail or a when-issued yield.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import re
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from scipy.interpolate import PchipInterpolator

from .series import DATA_DIR

NY = ZoneInfo("America/New_York")
AUCTION_DIR = DATA_DIR / "auctions"
API = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/"
AUCTIONS_EP = "v1/accounting/od/treasury_securities_auctions_v2"
UPCOMING_EP = "v1/accounting/od/upcoming_auctions_v2"
PAGE_SIZE = 1000                       # the full load: 399 + 13 rows on 2026-11-24, one page each
LATEST_PAGE = 100                      # each later run: one page of each table, newest close dates first


def url(endpoint: str, page: int = 1, size: int = PAGE_SIZE, latest: bool = False) -> str:
    q = f"page%5Bnumber%5D={page}&page%5Bsize%5D={size}"
    if latest:
        q = "sort=-comp_auction_close_date&" + q
    return API + endpoint + "?" + q


class AuctionError(RuntimeError):
    pass


# The stored columns: (column, Fiscal Data field or None when computed, unit).
COLUMNS: list[tuple[str, str | None, str]] = [
    ("country", None, "text"),
    ("security_id", "cusip", "CUSIP"),
    ("security_type", "security_type", "Bill, Note or Bond as published"),
    ("kind", None, "bill, cmb, note, bond, tips, frn (MacroLab, from security_type and the TIPS/FRN/CMB flags)"),
    ("security_desc", "security_desc", "text"),
    ("security_term", "security_term", "text, as published"),
    ("original_security_term", "original_security_term", "text, as published (the term when first issued; reopenings)"),
    ("reopening", "reopening", "Yes / No"),
    ("announcement_date", "announcemt_date", "date"),
    ("auction_date", "comp_auction_close_date", "date (the competitive close date)"),
    ("close_time_local", "comp_auction_close_time", "text as published, New York local time (labelled \"EST\")"),
    ("close_time_ny", None, "ISO 8601 with the America/New_York offset of that date"),
    ("noncomp_close_time_local", "noncomp_auction_close_time", "text as published, New York local time"),
    ("issue_date", "issue_date", "date"),
    ("maturity_date", "maturity_date", "date"),
    ("original_issue_date", "original_issue_date", "date (reopenings)"),
    ("status", None, "planned, announced or result"),
    ("offering_amount", "offering_amt", "US dollars"),
    ("coupon_rate", "int_rate", "percent"),
    ("high_yield", "high_yield", "percent (notes, bonds; TIPS: real yield)"),
    ("high_rate", "high_rate", "percent, bank discount basis (bills)"),
    ("investment_rate", "investment_rate", "percent, coupon-equivalent (bond-equivalent) yield (bills)"),
    ("high_discount_margin", "high_discnt_margin", "percent (FRNs)"),
    ("avg_yield", "avg_yield", "percent"),
    ("median_yield", "med_yield", "percent"),
    ("low_yield", "low_yield", "percent"),
    ("allotted_at_high_pct", "allotted_pctage_high_yield", "percent"),
    ("allotted_at_high_rate_pct", "allotted_pctage_high_rate", "percent"),
    ("allotted_at_high_dm_pct", "allotted_pct_hi_discnt_margin", "percent (FRNs: allotted at the high discount margin)"),
    ("bid_to_cover", "bid_to_cover_ratio", "ratio; excludes SOMA amounts (Fiscal Data definition)"),
    ("tendered", "grand_total_par_recog", "US dollars (grand total par recognized)"),
    ("accepted", "grand_total_par_awarded", "US dollars (grand total par awarded)"),
    ("indirect_awarded", "indir_bid_comp_par_awarded", "US dollars (indirect bidders, competitive)"),
    ("direct_awarded", "dir_bid_comp_par_awarded", "US dollars (direct bidders, competitive)"),
    ("primary_dealer_awarded", "prim_deal_comp_par_awarded", "US dollars (primary dealers, competitive)"),
    ("soma_awarded", "soma_noncomp_par_awarded", "US dollars (SOMA, noncompetitive)"),
    ("record_date", "record_date", "date (Fiscal Data record date)"),
    ("table", None, "auctions_v2 or upcoming_v2"),
]
NAMES = [c for c, _, _ in COLUMNS]
UNITS = {c: u for c, _, u in COLUMNS}
INT_COLS = ("offering_amount", "tendered", "accepted", "indirect_awarded", "direct_awarded", "primary_dealer_awarded",
            "soma_awarded")
RESULT_COLS = ("high_yield", "high_rate", "high_discount_margin")
KEY = ["security_id", "auction_date"]


def _v(x) -> str:
    return "" if x is None or x == "null" else str(x)


def kind_of(rec: dict) -> str:
    t = _v(rec.get("security_type"))
    desc = _v(rec.get("security_desc"))
    if _v(rec.get("floating_rate")) == "Yes" or desc.endswith("FRN"):
        return "frn"
    if _v(rec.get("inflation_protected")) == "Yes" or "TIPS" in desc:
        return "tips"
    if t == "Bill":
        return "cmb" if _v(rec.get("cash_management_bill")) == "Yes" or "CMB" in desc else "bill"
    return {"Note": "note", "Bond": "bond"}.get(t, t.lower())


def close_time_ny(day: str, local: str) -> str:
    """"01:00 PM" on a New York date -> ISO 8601 with that date's New York offset (EDT -04:00, EST -05:00). A trailing
    zone word ("ET", "EST", "EDT"; Fiscal Data began adding one on 2026-11-24) is read as New York time; any other text
    that is not a time gives "" (the row is kept, its New York time left empty) instead of failing the source."""
    if not day or not local:
        return ""
    text = re.sub(r"\s*\b(ET|EST|EDT|E\.T\.)\s*$", "", local.strip(), flags=re.I)
    try:
        t = dt.datetime.strptime(f"{day} {text}", "%Y-%m-%d %I:%M %p").replace(tzinfo=NY)
    except ValueError:
        return ""
    return t.isoformat()


def parse(payload: str | dict, table: str) -> pd.DataFrame:
    """One Fiscal Data answer (`data`, `meta`) -> rows in the stored columns. Refuses an answer without `data`."""
    j = json.loads(payload) if isinstance(payload, str) else payload
    if not isinstance(j, dict) or not isinstance(j.get("data"), list):
        raise AuctionError(f"{table}: no data array in the answer")
    rows = []
    for rec in j["data"]:
        if not _v(rec.get("cusip")) or not _v(rec.get("comp_auction_close_date")):
            raise AuctionError(f"{table}: a record without CUSIP or close date")
        r = {c: _v(rec.get(f)) if f else "" for c, f, _ in COLUMNS}
        r.update({"country": "us", "kind": kind_of(rec), "table": table})
        r["close_time_ny"] = close_time_ny(r["auction_date"], r["close_time_local"])
        has_result = any(r[c] for c in RESULT_COLS)
        r["status"] = "result" if has_result else ("announced" if r["offering_amount"] else "planned")
        rows.append(r)
    return pd.DataFrame(rows, columns=NAMES)


def merge(stored: pd.DataFrame | None, new: pd.DataFrame, today: dt.date) -> tuple[pd.DataFrame, dict[str, int]]:
    """Merge by CUSIP + close date. An auctions_v2 row replaces any row with the same key; an upcoming_v2 row never
    replaces an auctions_v2 row (the auctions table is the fuller record). Upcoming-only rows whose close date has
    passed are dropped (the upcoming table keeps some after the event; the auctions table holds the auction)."""
    stored = stored if stored is not None else pd.DataFrame(columns=NAMES)
    counts = {"added": 0, "updated": 0, "dropped_past_upcoming": 0}
    cur = {tuple(r[k] for k in KEY): r for r in stored.to_dict("records")}
    for r in new.to_dict("records"):
        k = tuple(r[c] for c in KEY)
        old = cur.get(k)
        if old is None:
            cur[k] = r
            counts["added"] += 1
        elif r["table"] == "upcoming_v2" and old["table"] == "auctions_v2":
            continue
        elif any(str(old.get(c, "")) != str(r[c]) for c in NAMES if c != "record_date"):
            cur[k] = r
            counts["updated"] += 1
    out = []
    known = {tuple(r[k] for k in KEY) for r in stored.to_dict("records")}
    for r in cur.values():
        if r["table"] == "upcoming_v2" and r["auction_date"] < today.isoformat():
            counts["dropped_past_upcoming"] += 1
            if tuple(r[k] for k in KEY) not in known:
                counts["added"] -= 1             # added and dropped in the same merge: not a new row
            continue
        out.append(r)
    df = pd.DataFrame(out, columns=NAMES).sort_values(["auction_date", "close_time_local", "security_id"],
                                                      ascending=[False, True, True], kind="mergesort")
    return df.reset_index(drop=True), counts


def csv_bytes(df: pd.DataFrame) -> bytes:
    buf = io.StringIO()
    df.to_csv(buf, index=False, lineterminator="\n")
    return buf.getvalue().encode("utf-8")


def needs_full_load(stored: pd.DataFrame | None) -> bool:
    """A full load when nothing is stored, or when the stored file lacks a current column (decision 97(4)-(5): new
    columns reach every stored row in one reload, never by hand)."""
    return stored is None or any(c not in stored.columns for c in NAMES)


def load(base: Path | None = None, country: str = "us") -> pd.DataFrame | None:
    p = Path(base if base is not None else AUCTION_DIR) / f"{country}.csv"
    if not p.exists():
        return None
    return pd.read_csv(p, dtype=str, keep_default_na=False)


def field_dictionary(meta: dict) -> dict[str, dict[str, str]]:
    """From an answer's `meta` (labels, dataTypes, dataFormats): what each stored Fiscal Data field is."""
    out = {}
    for c, f, u in COLUMNS:
        if f and f in meta.get("labels", {}):            # only the fields this table has
            out[f] = {"column": c, "label": meta.get("labels", {}).get(f), "type": meta.get("dataTypes", {}).get(f),
                      "format": meta.get("dataFormats", {}).get(f), "unit": u}
    return out


# ---------------------------------------------------------------------------
# The curve comparison (decision 95(7), brief C4)
# ---------------------------------------------------------------------------

END_TOLERANCE_YEARS = 0.01      # about 3.7 days: a 4-week bill (0.077 y) reads the 1-month point, a new 30-year bond
                                # issued a day late (30.001 y) the 30-year point; anything further is not compared


def remaining_years(issue: str, maturity: str) -> float:
    """Remaining time to maturity from the issue date, actual days / 365.25."""
    return (dt.date.fromisoformat(maturity) - dt.date.fromisoformat(issue)).days / 365.25


def curve_at(df: pd.DataFrame, day: str, years: float) -> dict[str, Any]:
    """The curve on `day` (or the nearest earlier stored date, stated) at `years`, PCHIP on that day's published
    tenors (as the comparison basis interpolates par yields), no extrapolation."""
    from . import curves as cv

    eligible = df.index[df.index <= pd.Timestamp(day)]
    if not len(eligible):
        return {"value": None, "reason": f"no stored curve on or before {day}"}
    d = eligible[-1]
    row = df.loc[d].dropna()
    xs = np.array([cv.tenor_years(c) for c in row.index], dtype=float)
    ys = row.to_numpy(dtype=float)
    order = np.argsort(xs)
    xs, ys = xs[order], ys[order]
    out = {"curve_date": d.strftime("%Y-%m-%d"), "moved": d.strftime("%Y-%m-%d") != day,
           "years": round(years, 4), "tenors": [float(x) for x in xs]}
    at = years
    if years < xs[0] - END_TOLERANCE_YEARS or years > xs[-1] + END_TOLERANCE_YEARS:
        return {**out, "value": None,
                "reason": f"{years:.3f} years is outside the curve's published maturities ({xs[0]:g} to {xs[-1]:g} years)"}
    if years < xs[0] or years > xs[-1]:
        at = xs[0] if years < xs[0] else xs[-1]
        out["held_at_end"] = (f"{years:.3f} years is within {END_TOLERANCE_YEARS} years of the curve's "
                              f"{'shortest' if years < xs[0] else 'longest'} published maturity ({at:g} years): read there")
    v = float(PchipInterpolator(xs, ys, extrapolate=False)(at))
    return {**out, "value": v}


# Decision 98(2): a bill's investment rate (simple interest) on the par curve's semi-annual basis.
BILL_CONVERSION_LABEL = "investment rate converted to semi-annual compounding"
BILL_NO_CONVERSION = "no conversion needed (over 182 days)"
BILL_FORMULA = "r_sa = 2 * ((1 + r * d / B) ** (B / (2 * d)) - 1); d = days from issue to maturity, B = 365 or 366"
BILL_REVIEW_REASON = "bill comparison under review (decision 98(2))"
ACCEPT_BP = 2.0                  # 98(2): the bill median auction - curve must be within +/- 2 bp to be shown
# Set from the diagnostic after the conversion (decision 98(2), 2026-11-24): see the build spec, roadmap item 17.
BILL_COMPARISON_SHOWN = True
CURVE_INPUTS_NOTE = ("Curve: Treasury par curve from bid-side indicative quotes at about 3:30 PM ET (Treasury "
                     "methodology); a gap of a basis point or two is expected from bid-side quoting and timing.")


def year_basis(issue: str, maturity: str) -> int:
    """366 when 29 February falls in (issue, maturity], else 365 (the basis Treasury's investment rate uses)."""
    a, b = dt.date.fromisoformat(issue), dt.date.fromisoformat(maturity)
    for y in range(a.year, b.year + 1):
        try:
            leap = dt.date(y, 2, 29)
        except ValueError:
            continue
        if a < leap <= b:
            return 366
    return 365


def bill_semiannual(rate_pct: float, days: int, basis: int) -> float:
    """Decision 98(2): r_sa = 2 * ((1 + r d / B)^(B / (2 d)) - 1), in percent; only for d <= 182."""
    r = rate_pct / 100
    return 2 * ((1 + r * days / basis) ** (basis / (2 * days)) - 1) * 100


def bill_acceptance(median_bp: float | None) -> bool:
    """Decision 98(2): bill comparisons are shown only when the converted bill median is within +/- 2 bp."""
    return median_bp is not None and abs(median_bp) <= ACCEPT_BP


def compare(row: dict, nominal: pd.DataFrame | None, real: pd.DataFrame | None,
            review: bool = True) -> dict[str, Any] | None:
    """The curve comparison field for one auction row (None for rows without results). Never a tail."""
    if row.get("status") != "result":
        return None
    kind = row.get("kind")
    try:
        iso = close_time_ny(row.get("auction_date") or "2000-01-01", row.get("close_time_local") or "")
        if not iso:
            raise ValueError("no close time")
        close = iso[11:16] + " ET"
    except ValueError:
        close = "(close time not published)"
    if kind == "frn":
        return {"value": None, "reason": "floating-rate note: no curve comparison (decision 95(7))"}
    if kind in ("bill", "cmb"):
        if not row.get("investment_rate"):
            return {"value": None, "reason": "bill without an investment rate: its discount rate is never set "
                                             "against a yield curve (decision 95(7))"}
        published = float(row["investment_rate"])
        days = (dt.date.fromisoformat(row["maturity_date"]) - dt.date.fromisoformat(row["issue_date"])).days
        basis = year_basis(row["issue_date"], row["maturity_date"])
        if days <= 182:
            auction_value = bill_semiannual(published, days, basis)
            conv = {"conversion": BILL_CONVERSION_LABEL, "formula": BILL_FORMULA, "days": days, "year_basis": basis}
        else:
            auction_value = published
            conv = {"conversion": BILL_NO_CONVERSION, "days": days, "year_basis": basis}
        conv["published_investment_rate"] = published
        auction_field = "investment_rate"
        if review and not BILL_COMPARISON_SHOWN:
            return {"value": None, "reason": BILL_REVIEW_REASON, **conv, "converted_value": auction_value}
    elif row.get("high_yield"):
        auction_value, auction_field = float(row["high_yield"]), "high_yield"
    else:
        return {"value": None, "reason": "no high yield published"}
    curve, df = ("US real par curve (TIPS)", real) if kind == "tips" else ("US par curve", nominal)
    if df is None:
        return {"value": None, "reason": f"{curve} not stored"}
    years = remaining_years(row["issue_date"], row["maturity_date"])
    got = curve_at(df, row["auction_date"], years)
    out = {"curve": curve, "auction_field": auction_field, "auction_value": auction_value, "unit": "percent",
           "maturity_basis": "remaining time to maturity from the issue date, actual days / 365.25",
           "interpolation": "PCHIP on that day's published par yields, no extrapolation",
           "label": f"end-of-day {'real ' if kind == 'tips' else ''}par curve vs auction close {close}",
           "curve_inputs": CURVE_INPUTS_NOTE, **got}
    if kind in ("bill", "cmb"):
        out.update(conv)
    return out


# ---------------------------------------------------------------------------
# The comparison diagnostic (decision 97(2))
# ---------------------------------------------------------------------------

BILL_BUCKETS = [("<= 6 weeks", 0, 45), ("~13 weeks (7-17)", 46, 125), ("~26 weeks (18-34)", 126, 245),
                ("~52 weeks (35+)", 246, 10_000)]
DIAG_KINDS = ("bill", "cmb", "note", "bond", "tips")


def _stats(x: list[float]) -> dict[str, Any]:
    if not x:
        return {"count": 0, "median": None, "mean": None, "p10": None, "p90": None}
    a = np.array(x, dtype=float)
    return {"count": int(len(a)), "median": float(np.median(a)), "mean": float(a.mean()),
            "p10": float(np.percentile(a, 10)), "p90": float(np.percentile(a, 90))}


def diagnostic(df: pd.DataFrame, nominal: pd.DataFrame | None, real: pd.DataFrame | None) -> dict[str, Any]:
    """Every stored comparison, summarised by kind: auction − curve in bp (count, median, mean, p10, p90), with how many
    were read at a curve end (`held_at_end`) and how many used an earlier curve date; bills and CMBs also by remaining
    maturity bucket. No comparison is changed here."""
    rows: dict[str, list] = {k: [] for k in DIAG_KINDS}
    for r in df.to_dict("records"):
        if r.get("kind") not in rows:
            continue
        c = compare(r, nominal, real, review=False)       # the diagnostic always measures (decision 98(2))
        if not c or c.get("value") is None:
            continue
        days = (dt.date.fromisoformat(r["maturity_date"]) - dt.date.fromisoformat(r["issue_date"])).days
        rows[r["kind"]].append({"bp": (c["auction_value"] - c["value"]) * 100, "held": bool(c.get("held_at_end")),
                                "moved": bool(c.get("moved")), "days": days, "row": r, "cmp": c})
    out: dict[str, Any] = {"kinds": {}, "bill_buckets": {}}
    for k, xs in rows.items():
        out["kinds"][k] = {**_stats([x["bp"] for x in xs]), "held_at_end": sum(x["held"] for x in xs),
                           "earlier_curve_date": sum(x["moved"] for x in xs)}
    for label, lo, hi in BILL_BUCKETS:
        xs = [x for k in ("bill", "cmb") for x in rows[k] if lo <= x["days"] <= hi]
        out["bill_buckets"][label] = {**_stats([x["bp"] for x in xs]), "held_at_end": sum(x["held"] for x in xs)}
    out["_rows"] = rows
    return out
