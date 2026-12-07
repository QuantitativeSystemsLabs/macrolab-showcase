"""Roadmap item 17, A-4 (decisions 96(6), 97(7), 100(6)): German federal securities auctions from the Bundesbank's
Bund Bidding System pages.

Source: the "Outstanding auctions" page (www.bundesbank.de/en/service/banks-and-companies/bbs-bund-bidding-system/
outstanding-auctions) lists only the current publications (an announcement, an invitation to bid, an allotment); each
item page links a small JSON file. No archive is listed, so the store starts from the first item read and grows as the
local refresh sees new items. Storage `data/auctions/de.csv` and `de.meta.json`, git-ignored and local (97(7)).

JSON as read (probe of 2026-11-24, `logs/probe/auctions/de_a4/`): `header` (tenderId, transmissionTime,
publicationOf, issue, publicationType: Ankündigung/Announcement, Ausschreibung/Invitation to bid, Zuteilung/Allotment,
unitIndicator "Per cent"), `details` (quotation Kurs/Price or Rendite/Yield, multiIsin, intendedIssueVolume),
`dates` (biddingPeriodFrom/Until with offset, bidInvitationDate, valueDate), per product `productSecurities` (isin,
securitiesDesignation, productClass), `productDates.maturityDate`, `productInterest` (coupon, couponPeriod, interestAccrue,
couponDate, firstCouponDate; Bubills: maturity in days), `productSpecifications` (currentIssueVolume,
envisagedIncrease, totalIssueVolume) and, in an allotment, `productAllotment`. Amounts carry no unit in the JSON; the
item pages show them as "mn EUR" (decision 96(6)), so they are stored in million euros.

Conventions established by recomputation (decision 100(6)):
- Bubills: the money-market yield ACT/360, y = (100 / P − 1) × 360 / d, d = days from the value date to maturity,
  reproduces both published weighted average yields of X20260113 from their average prices (2.773 and 2.98).
- Coupon securities: annual coupons, ACT/ACT (ICMA), settlement on the value date, accrued interest from the start of
  interest accrual. No coupon-bond allotment was listed on 2026-11-24, so this convention is not yet confirmed on
  published data: each row's comparison is shown only when the convention reproduces that row's own published average
  yield from its own average price (`convention_check`).
"""
from __future__ import annotations

import datetime as dt
import io
import json
import math
import re
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy.interpolate import PchipInterpolator

from . import auctions as au

BASE = "https://www.bundesbank.de"
OUTSTANDING_URL = BASE + "/en/service/banks-and-companies/bbs-bund-bidding-system/outstanding-auctions"
ITEM_PREFIX = "/en/service/banks-and-companies/bbs-bund-bidding-system/outstanding-auctions/"
MAX_REQUESTS = 6
CREDIT = "Source: Deutsche Bundesbank"
FILTER_TITLE = "Deutsche Bundesbank (Bund Bidding System)"
TIME_NOTE = "time not published"
# Decision 106(1): an allotment whose tender's announcement or invitation is not stored has a deadline MacroLab has not
# read ("not stored"); "not published" only when an announcement was read and holds no bidding period.
NOT_STORED_NOTE = "not stored (tender announcement not read)"
DEADLINE_NOT_STORED = "bid deadline " + NOT_STORED_NOTE
DEADLINE_NOT_PUBLISHED = "bid deadline not published"
BERLIN = "Europe/Berlin"
CURVE_LABEL_TEMPLATE = ("Bundesbank zero curve (Svensson), bond priced off the curve vs auction (result published "
                        "{time})")
BUBILL_CONVENTION = "money-market yield, ACT/360: y = (100 / P - 1) x 360 / d"
BOND_CONVENTION = "annual compounding, ACT/ACT (ICMA), settlement on the value date, accrued from interest accrual"
SHORT_END_NOTE = ("cash flows before 1 year discounted at the 1-year zero rate (the curve is published from 1 year); "
                  "times in years: coupon securities on their ACT/ACT (ICMA) times, Bubills days / 365.25; discount "
                  "factors (1 + z)^-t (annual compounding, decision 14)")
NO_REAL_CURVE = "MacroLab stores no German real curve"
RETENTION_LABEL = "Retention Quote (Own Account of the Federal Government)"


class DeAuctionError(Exception):
    pass


UNITS = {
    "country": "text",
    "security_id": "ISIN",
    "tender_id": "Bundesbank auction ID (e.g. X20260113); a multi-ISIN tender has one row per ISIN",
    "kind": "bund, bobl, schatz, bubill, green, linker, or the product class as published",
    "security_desc": "securitiesDesignation (English) as published",
    "product_class": "productClass (English) as published",
    "publication_type": "Announcement, Invitation to bid or Allotment (header.publicationType, English)",
    "quotation": "Price or Yield (details.quotation): how bids are made and the stop is published",
    "status": "planned, announced or result",
    "reopening": "Yes when the product class says Reopening",
    "auction_date": "date of the bid deadline (Frankfurt); for an allotment without bidding dates, the publication date",
    "bid_from_local": "bidding period start, Frankfurt time as published (CET/CEST)",
    "close_time_local": "bid deadline, Frankfurt time as published (CET/CEST), e.g. 11:30",
    "close_time_utc": "bid deadline in UTC",
    "close_time_note": "\"time not published\" when an announcement was read without a bidding period; \"not stored "
                       "(tender announcement not read)\" for an allotment whose tender announcement is not stored (106(1))",
    "value_date": "date",
    "maturity_date": "date",
    "coupon_rate": "percent a year (annual coupons)",
    "interest_accrue": "date interest begins to accrue",
    "first_coupon_date": "date",
    "intended_volume": "million euros: the tender's intended issue volume (multi-ISIN announcements)",
    "envisaged_increase": "million euros: envisaged increase volume, including the retention quote",
    "current_issue_volume": "million euros, before this auction",
    "total_bid_amount": "million euros",
    "competitive_bids": "million euros (price or yield bids)",
    "noncompetitive_bids": "million euros",
    "allotment": "million euros",
    "stop_yield": "percent: marginalPriceOfAllotment when the quotation is Yield (highest accepted yield)",
    "stop_price": "per 100 face: marginalPriceOfAllotment when the quotation is Price (lowest accepted price)",
    "average_price": "per 100 face: weighted average allotted price",
    "average_yield": "percent: weighted average allotted yield",
    "allotment_rate_marginal_pct": "percent: allotment rate for bids at the marginal price or yield",
    "allotment_rate_noncomp_pct": "percent: allotment rate for non-competitive bids",
    "bid_to_cover": "the published cover ratio (coverRatio)",
    "retention": f"million euros: {RETENTION_LABEL}",
    "increase": "million euros",
    "previous_issue_volume": "million euros",
    "total_issue_volume": "million euros",
    "result_published_utc": "header.transmissionTime of the allotment, UTC",
    "result_published_local": "the same, Frankfurt time as published (e.g. 2026-11-23 11:32 CET)",
    "announced_utc": "header.transmissionTime of the first announcement or invitation read, UTC",
    "source_url": "the item page the JSON was linked from",
    "json_url": "the JSON file's address",
    "retrieved_utc": "ISO time",
}
NAMES = list(UNITS)


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

def item_paths(page: str) -> list[str]:
    """The item pages listed on "Outstanding auctions", in page order, without repeats."""
    out = []
    for p in re.findall(r'href="(' + re.escape(ITEM_PREFIX) + r'[^"#?]+)"', page):
        if p not in out:
            out.append(p)
    return out


def json_link(item_page: str) -> str | None:
    m = re.search(r'href="([^"]+\.json)"', item_page)
    if not m:
        return None
    return m.group(1) if m.group(1).startswith("http") else BASE + m.group(1)


def canonical(item_page: str) -> str:
    m = re.search(r'<link rel="canonical" href="([^"]+)"', item_page)
    return m.group(1) if m else ""


def _en(v: Any) -> str:
    return (v or {}).get("en", "") if isinstance(v, dict) else str(v or "")


def kind_of(product_class: str, designation: str) -> str:
    t = f"{product_class} {designation}".lower()
    if "inflation" in t or "index-linked" in t or "€i" in t:
        return "linker"
    if "green" in t:
        return "green"
    if "discount paper" in t or "bubill" in t:
        return "bubill"
    if "treasury note" in t or "schatz" in t:
        return "schatz"
    if "federal note" in t or "bobl" in t:
        return "bobl"
    if "federal bond" in t or "bund" in t:
        return "bund"
    return product_class or "other"


def _num(v: Any) -> str:
    if v is None or v == "":
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return repr(v) if isinstance(v, float) else str(v)            # repr keeps every published digit (99.14467)


def _local(iso: str) -> tuple[str, str, str]:
    """ISO time with offset -> (date, "HH:MM CET|CEST", UTC ISO)."""
    t = dt.datetime.fromisoformat(iso)
    zone = "CEST" if t.utcoffset() == dt.timedelta(hours=2) else "CET" if t.utcoffset() == dt.timedelta(hours=1) else \
        t.strftime("%z")
    return t.date().isoformat(), f"{t:%H:%M} {zone}", t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_json(data: dict, source_url: str = "", json_url: str = "", retrieved: str = "") -> list[dict[str, Any]]:
    """One Bund Bidding System JSON -> one row per product (ISIN)."""
    h, det, dates = data.get("header") or {}, data.get("details") or {}, data.get("dates") or {}
    if not h.get("tenderId") or not data.get("products"):
        raise DeAuctionError("JSON without tenderId or products")
    pub = _en(h.get("publicationType"))
    status = {"Allotment": "result", "Invitation to bid": "announced", "Announcement": "announced"}.get(pub)
    if status is None:
        raise DeAuctionError(f"unknown publicationType {pub!r}")
    quotation = _en(det.get("quotation"))
    t_date, t_local, t_utc = _local(h["transmissionTime"]) if h.get("transmissionTime") else ("", "", "")
    rows = []
    for p in data["products"]:
        sec = p.get("productSecurities") or {}
        intr = p.get("productInterest") or {}
        spec = p.get("productSpecifications") or {}
        al = p.get("productAllotment") or {}
        pclass, desig = _en(sec.get("productClass")), _en(sec.get("securitiesDesignation"))
        r = {c: "" for c in NAMES}
        r.update({"country": "de", "security_id": sec.get("isin", ""), "tender_id": h["tenderId"],
                  "kind": kind_of(pclass, desig), "security_desc": desig, "product_class": pclass,
                  "publication_type": pub, "quotation": quotation, "status": status,
                  "reopening": "Yes" if "reopening" in pclass.lower() or _en(h.get("issue")) == "Reopening" else "",
                  "value_date": dates.get("valueDate", ""),
                  "maturity_date": (p.get("productDates") or {}).get("maturityDate", ""),
                  "coupon_rate": _num(intr.get("coupon")), "interest_accrue": intr.get("interestAccrue", ""),
                  "first_coupon_date": intr.get("firstCouponDate", ""),
                  "intended_volume": _num(det.get("intendedIssueVolume")),
                  "envisaged_increase": _num(spec.get("envisagedIncrease")),
                  "current_issue_volume": _num(spec.get("currentIssueVolume")),
                  "source_url": source_url, "json_url": json_url, "retrieved_utc": retrieved})
        if dates.get("biddingPeriodUntil"):
            d, local, utc = _local(dates["biddingPeriodUntil"])
            r.update({"auction_date": d, "close_time_local": local, "close_time_utc": utc})
            if dates.get("biddingPeriodFrom"):
                r["bid_from_local"] = _local(dates["biddingPeriodFrom"])[1]
        else:
            r.update({"auction_date": t_date, "close_time_note": NOT_STORED_NOTE if status == "result" else TIME_NOTE})
        if status == "result":
            marginal = _num(al.get("marginalPriceOfAllotment"))
            r.update({"total_bid_amount": _num(al.get("totalBidAmount")),
                      "competitive_bids": _num(al.get("totalVolumeCompetitiveBids")),
                      "noncompetitive_bids": _num(al.get("totalVolumeNonCompetitiveBids")),
                      "allotment": _num(al.get("totalAmountOfAllotment")),
                      "stop_yield": marginal if quotation == "Yield" else "",
                      "stop_price": marginal if quotation == "Price" else "",
                      "average_price": _num(al.get("weightedAverageAllotedPrice")),
                      "average_yield": _num(al.get("weightedAverageAllotedYield")),
                      "allotment_rate_marginal_pct": _num(al.get("allotmentRateBidsLowestPrice")),
                      "allotment_rate_noncomp_pct": _num(al.get("allotmentRateNonCompetitiveBids")),
                      "bid_to_cover": _num(al.get("coverRatio")), "retention": _num(al.get("retentionQuote")),
                      "increase": _num(al.get("increase")), "previous_issue_volume": _num(al.get("previousIssueVolume")),
                      "total_issue_volume": _num(al.get("totalIssueVolume")),
                      "result_published_utc": t_utc, "result_published_local": f"{t_date} {t_local}"})
        else:
            r["announced_utc"] = t_utc
            r["total_issue_volume"] = _num(spec.get("totalIssueVolume"))
        rows.append(r)
    return rows


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------

def deadline_note(row: dict) -> str:
    """Decision 106(1), derived from the join result (101(8)) at read time: "bid deadline 11:30 CET" when a deadline is
    stored; for an allotment with no stored announcement or invitation (no `announced_utc`), "bid deadline not stored
    (tender announcement not read)"; otherwise (an announcement read without a bidding period) "bid deadline not
    published". Never a usual time as a fallback."""
    if row.get("close_time_local"):
        return f"bid deadline {row['close_time_local']}"
    if row.get("status") == "result" and not row.get("announced_utc"):
        return DEADLINE_NOT_STORED
    return DEADLINE_NOT_PUBLISHED


def _time_note(row: dict) -> str:
    """The stored `close_time_note` the writer records (106(1)); empty when a deadline is stored."""
    if row.get("close_time_local"):
        return ""
    return NOT_STORED_NOTE if deadline_note(row) == DEADLINE_NOT_STORED else TIME_NOTE


def _key(r: dict) -> tuple:
    return (r["tender_id"], r["security_id"])


def merge(stored: pd.DataFrame | None, new: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    """By auction ID and ISIN; a later publication fills and overwrites published fields, a result never goes back.
    Decision 101(8): an allotment whose auction ID matches no stored row joins a stored announcement or invitation of
    the same ISIN and auction date (so it takes that row's bid deadline), keeping the allotment's own auction ID."""
    stored = stored if stored is not None else pd.DataFrame(columns=NAMES)
    cur = {_key(r): r for r in stored.reindex(columns=NAMES, fill_value="").to_dict("records")}
    counts = {"added": 0, "updated": 0}
    rank = {"planned": 0, "announced": 1, "result": 2}
    for r in new.reindex(columns=NAMES, fill_value="").to_dict("records"):
        k = _key(r)
        old = cur.get(k)
        if old is None and r["status"] == "result":
            twin = next((kk for kk, v in cur.items() if v["security_id"] == r["security_id"]
                         and v["auction_date"] == r["auction_date"] and v["status"] != "result"), None)
            if twin is not None:
                old = cur.pop(twin)
                old["tender_id"] = r["tender_id"]
                cur[k] = old
        if old is None:
            r["close_time_note"] = _time_note(r)
            cur[k] = r
            counts["added"] += 1
            continue
        if rank.get(r["status"], 0) < rank.get(old.get("status"), 0):
            continue
        keep_first = {"announced_utc"} if old.get("announced_utc") else set()
        merged = {**old, **{c: v for c, v in r.items() if v not in ("", None) and c not in keep_first}}
        merged["close_time_note"] = _time_note(merged)              # decision 106(1), from the join result
        if any(str(old.get(c, "")) != str(merged.get(c, "")) for c in NAMES if c != "retrieved_utc"):
            cur[k] = merged
            counts["updated"] += 1
    df = pd.DataFrame(list(cur.values()), columns=NAMES)
    df = df.sort_values(["auction_date", "tender_id", "security_id"], ascending=[False, True, True]).reset_index(drop=True)
    return df, counts


def load(base: Path | None = None) -> pd.DataFrame | None:
    p = Path(base if base is not None else au.AUCTION_DIR) / "de.csv"
    if not p.exists():
        return None
    return pd.read_csv(p, dtype=str, keep_default_na=False).reindex(columns=NAMES, fill_value="")


def csv_bytes(df: pd.DataFrame) -> bytes:
    buf = io.StringIO()
    df.reindex(columns=NAMES, fill_value="").to_csv(buf, index=False, lineterminator="\n")
    return buf.getvalue().encode("utf-8")


def meta_fields(df: pd.DataFrame, extra: dict | None = None) -> dict[str, Any]:
    res = df[df["status"] == "result"]
    return {"source": "Deutsche Bundesbank, Bund Bidding System (outstanding auctions, per-auction JSON)",
            "credit": CREDIT, "decision": "roadmap item 17, A-4; decisions 96(6), 97(7), 100(6); git-ignored, local",
            "units": UNITS, "amount_unit": "million euros (the JSON names no unit; the item pages show mn EUR)",
            "history": "the page lists only outstanding publications; the store starts from the first item read",
            "bubill_convention": BUBILL_CONVENTION, "bond_convention": BOND_CONVENTION,
            "bond_convention_status": "checked per row against the row's own published average yield",
            "rows": int(len(df)), "by_status": {k: int(v) for k, v in df["status"].value_counts().items()},
            "by_kind": {k: int(v) for k, v in df["kind"].value_counts().items()},
            "first_auction_date": df["auction_date"].min() if len(df) else None,
            "last_auction_date": df["auction_date"].max() if len(df) else None,
            "latest_result_date": res["auction_date"].max() if len(res) else None, **(extra or {})}


def load_from_dir(folder: Path, retrieved: str, stored: pd.DataFrame | None = None) -> tuple[pd.DataFrame, dict, dict]:
    """Saved item pages (`*.html` with a canonical address under the outstanding-auctions path) and the JSON files
    saved beside them (`<page stem>-<json name>`): no requests. Returns (rows, counts, {item path: json url})."""
    rows, read = [], {}
    for page in sorted(Path(folder).glob("*.html")):
        html = page.read_text(encoding="utf-8", errors="replace")
        url = canonical(html)
        link = json_link(html)
        if not url.startswith(BASE + ITEM_PREFIX) or not link:
            continue
        saved = page.with_name(f"{page.stem}-{link.rsplit('/', 1)[1]}")
        if not saved.exists():
            continue
        rows += parse_json(json.loads(saved.read_text(encoding="utf-8")), url, link, retrieved)
        read[url[len(BASE):]] = link
    df, counts = merge(stored, pd.DataFrame(rows, columns=NAMES))
    return df, counts, read


# ---------------------------------------------------------------------------
# Yields (decision 100(6): conventions by recomputation)
# ---------------------------------------------------------------------------

def _d(s: str) -> dt.date:
    return dt.date.fromisoformat(s)


def bubill_yield(price: float, value_date: str, maturity: str) -> float:
    """Money-market yield ACT/360 in percent: (100 / P − 1) × 360 / d × 100."""
    return (100 / price - 1) * 360 / (_d(maturity) - _d(value_date)).days * 100


def bubill_price(y_pct: float, value_date: str, maturity: str) -> float:
    return 100 / (1 + y_pct / 100 * (_d(maturity) - _d(value_date)).days / 360)


def _years_back(d: dt.date, n: int) -> dt.date:
    try:
        return d.replace(year=d.year - n)
    except ValueError:                       # 29 February
        return d.replace(year=d.year - n, day=28)


def bond_cash_flows(row: dict) -> dict[str, Any]:
    """Annual coupons on the maturity's day and month, ACT/ACT (ICMA): accrued interest and the first coupon over the
    notional periods from the interest-accrual start; settlement on the value date."""
    c = float(row["coupon_rate"])
    v, m = _d(row["value_date"]), _d(row["maturity_date"])
    regular = [m]
    while regular[-1] > v:
        regular.append(_years_back(m, len(regular)))
    regular = sorted(regular)                 # regular[0] <= v < regular[1]
    start = _d(row["interest_accrue"]) if row.get("interest_accrue") else regular[0]
    first = _d(row["first_coupon_date"]) if row.get("first_coupon_date") else regular[1]
    notional = sorted(set([_years_back(m, k) for k in range(0, (m.year - min(start, v).year) + 2)]))

    def accrual(a: dt.date, b: dt.date) -> float:
        """Coupon fraction for interest from a to b, summed over the notional periods (ICMA)."""
        tot = 0.0
        for p0, p1 in zip(notional, notional[1:]):
            lo, hi = max(a, p0), min(b, p1)
            if hi > lo:
                tot += (hi - lo).days / (p1 - p0).days
        return tot

    # accrued interest: from the interest-accrual start while the first coupon is still to come, else from the last
    # coupon date
    acc_from = start if first > v else regular[0]
    accrued = c * accrual(acc_from, v) if v > acc_from else 0.0
    after = [d for d in regular if d > v]                       # the regular dates after settlement
    flows, times = [], []
    frac = (after[0] - regular[0]).days
    frac = (after[0] - v).days / frac
    for k, d in enumerate(after):
        if d < first:
            continue                                            # inside a long first coupon period: nothing paid
        amt = c * accrual(start, d) if d == first else c
        if d == after[-1]:
            amt += 100
        flows.append((d, amt))
        times.append(frac + k)
    return {"accrued": accrued, "flows": flows, "times": times}


def bond_price_from_yield(y_pct: float, row: dict) -> float:
    cf = bond_cash_flows(row)
    y = y_pct / 100
    dirty = sum(a / (1 + y) ** t for (_, a), t in zip(cf["flows"], cf["times"]))
    return dirty - cf["accrued"]


def bond_yield(price: float, row: dict) -> float:
    from scipy.optimize import brentq
    return brentq(lambda y: bond_price_from_yield(y, row) - price, -10.0, 50.0, xtol=1e-12, rtol=1e-14, maxiter=500)


def _decimals(text: str) -> int:
    return len(text.split(".")[1]) if "." in text else 0


def convention_check(row: dict) -> dict[str, Any]:
    """Decision 100(6): the row's own published average yield recomputed from its own average price; reproduced when
    within half a unit of the published yield's last decimal (plus 1e-9)."""
    if not row.get("average_price") or not row.get("average_yield"):
        return {"ok": None, "reason": "no published average price and yield"}
    p, y = float(row["average_price"]), float(row["average_yield"])
    if row["kind"] == "bubill":
        got, conv = bubill_yield(p, row["value_date"], row["maturity_date"]), BUBILL_CONVENTION
    elif row["kind"] in ("bund", "bobl", "schatz", "green") and row.get("coupon_rate"):
        got, conv = bond_yield(p, row), BOND_CONVENTION
    else:
        return {"ok": None, "reason": f"no convention for {row['kind']}"}
    dec = _decimals(row["average_yield"])
    tol = 0.5 * 10 ** -max(dec, 2) + 1e-9
    out = {"ok": abs(got - y) <= tol, "computed": got, "published": y, "diff_bp": (got - y) * 100,
           "tolerance_bp": tol * 100, "convention": conv}
    if dec <= 2:            # brief of 25 Nov 2026, A1: the gate confirms the convention only to ±0.5 bp
        out["resolution"] = (f"checked against a yield published to {dec} decimals (the gate confirms the convention "
                             f"to ±{tol * 100:.1f} bp)")
    return out


# ---------------------------------------------------------------------------
# The curve comparison (decision 100, C4)
# ---------------------------------------------------------------------------

def _zero_curve(curve: pd.DataFrame, day: str) -> tuple[str, np.ndarray, np.ndarray] | None:
    from . import curves as cv
    eligible = curve.index[curve.index <= pd.Timestamp(day)]
    if not len(eligible):
        return None
    d = eligible[-1]
    row = curve.loc[d].dropna()
    xs = np.array([cv.tenor_years(c) for c in row.index], dtype=float)
    ys = row.to_numpy(dtype=float)
    o = np.argsort(xs)
    return d.strftime("%Y-%m-%d"), xs[o], ys[o]


def zero_rate(xs: np.ndarray, ys: np.ndarray, t: float) -> float:
    """PCHIP on the day's tenors; before the first tenor the first tenor's rate (SHORT_END_NOTE); beyond the last only
    within the end tolerance (checked by the caller)."""
    if t <= xs[0]:
        return float(ys[0])
    if t >= xs[-1]:
        return float(ys[-1])
    return float(PchipInterpolator(xs, ys, extrapolate=False)(t))


def price_off_curve(row: dict, xs: np.ndarray, ys: np.ndarray) -> float:
    """The clean price of the auctioned security from the zero curve: each cash flow discounted at (1 + z)^-t, t its
    ACT/ACT (ICMA) time from the value date (the yield's own times, so a flat curve gives the flat rate; Bubills
    days / 365.25); minus the accrued interest of `bond_cash_flows` (consistent with the yield)."""
    v = _d(row["value_date"])
    if row["kind"] == "bubill":
        t = (_d(row["maturity_date"]) - v).days / 365.25
        return 100 * (1 + zero_rate(xs, ys, t) / 100) ** -t
    cf = bond_cash_flows(row)
    dirty = sum(a * (1 + zero_rate(xs, ys, t) / 100) ** -t for (_, a), t in zip(cf["flows"], cf["times"]))
    return dirty - cf["accrued"]


# Decision 105(2): the ECB's TIME_PERIOD is the date of the end-of-day prices (released 12:00 CET the next TARGET day)
AAA_LABEL_TEMPLATE = "ECB AAA curve of {day} (end-of-day prices) vs auction ({deadline}; result published {time})"
AAA_METHOD = ("P = 100 x exp(-z x t), z the ECB AAA spot rate (continuous compounding) at t = days / 365.25 from the value "
              "date to maturity, by PCHIP on the day's maturities (3 months to 30 years); then the money-market yield "
              "ACT/360, (100 / P - 1) x 360 / d, with the same d (decision 101(4), item 16b)")


def compare_bubill_aaa(row: dict, aaa: pd.DataFrame | None, chk: dict[str, Any]) -> dict[str, Any]:
    """Item 16b, brief C4 (decision 101(4)): a Bubill priced off the ECB AAA curve of the auction date (nearest earlier
    stored, stated); bills shorter than the curve's first maturity (3 months) get no comparison, with the reason."""
    if aaa is None:
        return {"value": None, "reason": "ECB AAA curve not stored", "check": chk}
    z = _zero_curve(aaa, row["auction_date"])
    if z is None:
        return {"value": None, "reason": f"no stored ECB AAA curve on or before {row['auction_date']}", "check": chk}
    day, xs, ys = z
    d = (_d(row["maturity_date"]) - _d(row["value_date"])).days
    t = d / 365.25
    out = {"curve": "ECB AAA curve (euro area)", "curve_date": day, "moved": day != row["auction_date"],
           "years": round(t, 4), "year_fraction": f"t = {d} days / 365.25 = {t:.4f} years", "days": d,
           "tenors": [float(x) for x in xs], "check": chk, "unit": "percent", "auction_field": "average_yield",
           "auction_value": float(row["average_yield"]), "average_basis": "published",   # 105(1): Bubills, 3 decimals
           "method": AAA_METHOD, "convention": chk["convention"],
           "label": AAA_LABEL_TEMPLATE.format(
               day=day, time=(row.get("result_published_local") or "")[11:] or "time not read",
               deadline=deadline_note(row))}
    if t < xs[0] - au.END_TOLERANCE_YEARS:
        return {**out, "value": None,
                "reason": f"{t:.3f} years is shorter than the ECB AAA curve's first maturity ({xs[0] * 12:g} months)"}
    if t > xs[-1] + au.END_TOLERANCE_YEARS:
        return {**out, "value": None, "reason": f"{t:.3f} years is beyond the ECB AAA curve ({xs[-1]:g} years)"}
    if t < xs[0] or t > xs[-1]:
        out["held_at_end"] = (f"{t:.3f} years is within {au.END_TOLERANCE_YEARS} years of the curve's "
                              f"{'shortest' if t < xs[0] else 'longest'} published maturity: read there")
    zr = zero_rate(xs, ys, t)
    price = 100 * float(np.exp(-zr / 100 * t))
    return {**out, "zero_rate": zr, "model_price": price, "value": bubill_yield(price, row["value_date"], row["maturity_date"])}


def compare(row: dict, curve: pd.DataFrame | None, aaa: pd.DataFrame | None = None) -> dict[str, Any] | None:
    if row.get("status") != "result":
        return None
    if row["kind"] == "linker":
        return {"value": None, "reason": NO_REAL_CURVE}
    if row["kind"] not in ("bund", "bobl", "schatz", "green", "bubill"):
        return {"value": None, "reason": f"no curve comparison for {row['kind']}"}
    chk = convention_check(row)
    if chk["ok"] is None:
        return {"value": None, "reason": chk["reason"]}
    stop = stop_yield_computed(row, chk) if chk["ok"] else {}
    if chk["ok"] and row["kind"] == "bubill":          # item 16b: Bubills against the ECB AAA curve (101(4))
        return compare_bubill_aaa(row, aaa, chk)
    if not chk["ok"]:
        return {"value": None, "check": chk,
                "reason": (f"the yield convention ({chk['convention']}) did not reproduce the published average yield "
                           f"({chk['computed']:.4f}% vs {chk['published']}%); comparison withheld (decision 100(6))")}
    if curve is None:
        return {"value": None, "reason": "Bundesbank zero curve not stored", "check": chk, **stop}
    z = _zero_curve(curve, row["auction_date"])
    if z is None:
        return {"value": None, "reason": f"no stored curve on or before {row['auction_date']}", "check": chk, **stop}
    day, xs, ys = z
    years = au.remaining_years(row["value_date"], row["maturity_date"])
    avg, basis = average_yield_for_comparison(row, chk)            # decision 105(1)
    out = {"curve": "Bundesbank zero curve (Svensson)", "curve_date": day, "moved": day != row["auction_date"],
           "years": round(years, 4), "tenors": [float(x) for x in xs], "check": chk, "unit": "percent",
           "auction_field": "average_yield (recomputed)" if basis == "recomputed" else "average_yield",
           "auction_value": avg, "average_basis": basis,
           "label": CURVE_LABEL_TEMPLATE.format(time=(row.get("result_published_local") or "")[11:] or "time not read"),
           "method": SHORT_END_NOTE, "convention": chk["convention"], **stop}
    if years < xs[0] - au.END_TOLERANCE_YEARS or years > xs[-1] + au.END_TOLERANCE_YEARS:
        return {**out, "value": None,
                "reason": f"{years:.3f} years is outside the curve's published maturities ({xs[0]:g} to {xs[-1]:g} years)"}
    if years < xs[0] or years > xs[-1]:
        out["held_at_end"] = (f"{years:.3f} years is within {au.END_TOLERANCE_YEARS} years of the curve's "
                              f"{'shortest' if years < xs[0] else 'longest'} published maturity: read there")
    model = price_off_curve(row, xs, ys)
    value = (bubill_yield(model, row["value_date"], row["maturity_date"]) if row["kind"] == "bubill"
             else bond_yield(model, row))
    return {**out, "model_price": model, "value": value}


COUPON_KINDS = ("bund", "bobl", "schatz", "green")


def average_yield_for_comparison(row: dict, chk: dict[str, Any] | None = None) -> tuple[float, str]:
    """Decision 105(1): the average yield every derived comparison uses, and its basis. A coupon auction whose published
    average yield has 2 decimals or fewer and whose convention check passes uses the recomputed yield ("recomputed": a
    2-decimal yield carries up to ±0.5 bp of rounding); otherwise the published one ("published"; Bubills, 3 decimals)."""
    chk = chk if chk is not None else convention_check(row)
    if row["kind"] in COUPON_KINDS and chk.get("ok") and _decimals(str(row["average_yield"])) <= 2:
        return float(chk["computed"]), "recomputed"
    return float(row["average_yield"]), "published"


def stop_yield_computed(row: dict, chk: dict[str, Any] | None = None) -> dict[str, Any]:
    """Decision 101(5): for a price-quoted coupon auction whose convention check passed, the yield at the lowest accepted
    price (`stop_price`) under the same convention, and average − stop in bp, the average on the basis of decision 105(1)
    (`average_yield_used`, `average_basis`). Empty otherwise."""
    if row.get("quotation") != "Price" or not row.get("stop_price") or not row.get("coupon_rate") \
            or row["kind"] not in COUPON_KINDS:
        return {}
    y = bond_yield(float(row["stop_price"]), row)
    avg, basis = average_yield_for_comparison(row, chk)
    return {"stop_yield_computed": y, "average_yield_used": avg, "average_basis": basis,
            "average_minus_stop_bp": (avg - y) * 100}


def diagnostic(df: pd.DataFrame, curve: pd.DataFrame | None, aaa: pd.DataFrame | None = None) -> dict[str, Any]:
    rows: dict[str, list] = {}
    reasons: dict[str, int] = {}
    for r in df.to_dict("records"):
        if r["status"] != "result":
            continue
        c = compare(r, curve, aaa)
        if not c or c.get("value") is None:
            key = (c or {}).get("reason", "no comparison")
            reasons[key] = reasons.get(key, 0) + 1
            continue
        rows.setdefault(r["kind"], []).append((c["auction_value"] - c["value"]) * 100)
    return {"by_kind": {k: au._stats(v) for k, v in rows.items()}, "no_comparison": reasons}
