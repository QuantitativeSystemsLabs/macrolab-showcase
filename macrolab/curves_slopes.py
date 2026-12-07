"""Lab 2, L2-7a (build spec decisions 66(5), 67): curve slopes and steepener/flattener labels.

Spreads, in basis points, long leg minus short leg on the same date (no fills: a spread exists only where both legs
exist, decision 65(4)):
- 2s10s = 10-year − 2-year; 5s30s = 30-year − 5-year.
Bases: "native" (each curve as published: US par, UK spot continuously compounded, Germany Svensson zero-coupon, Japan
as published) or "comparison" (MacroLab's zero-coupon, annual-compounding basis, curves_basis.convert; Japan there is
"par-treated, approximate", decision 16). US slopes use the Treasury par file only, from 1990-01-02 (decision 67(3)).

Label rule (decision 67(1)-(2)), over W curve observations on which the spread exists:
  d = 5 bp × √(W/20), rounded to the nearest 0.5 bp (ties to even: W = 120 gives 12.25 -> 12).
  Δs, Δl = the change of the short and long leg in bp; Δslope = Δl − Δs.
  1. |Δslope| ≤ d                                  -> no material change
  2. the legs move in opposite directions          -> steepening twist (Δslope > 0) / flattening twist (< 0)
  3. both legs falling or flat (Δs ≤ 0, Δl ≤ 0)    -> bull steepener / bull flattener
  4. both legs rising or flat                      -> bear steepener / bear flattener
A W longer than the history gives no label.
"""

from __future__ import annotations

import datetime as dt
import math
from pathlib import Path
from typing import Any, Callable

import pandas as pd

from . import curves as cv
from . import curves_basis as cb

SPREADS = {"2s10s": ("2Y", "10Y"), "5s30s": ("5Y", "30Y"), "3m10y": ("3M", "10Y")}
SPREAD_LABEL = {"2s10s": "10-year minus 2-year, bp", "5s30s": "30-year minus 5-year, bp",
                "3m10y": "10-year minus 3-month, bp"}
COUNTRIES = ("us", "uk", "de", "jp", "fr")             # France: decision 101(9), local and git-ignored


def stored_countries(curves_dir: Path = cv.CURVES_DIR) -> list[str]:
    """The slope countries whose curve is stored here (France exists only where its local source has run)."""
    return [c for c in COUNTRIES if cv.curve_path(c, curves_dir).exists()]
BASES = ("native", "comparison")
WINDOWS = (5, 20, 60, 120)
DEFAULT_W = 20
LABELS = ("no material change", "steepening twist", "flattening twist", "bull steepener", "bull flattener",
          "bear steepener", "bear flattener")
NATIVE_BASIS = {"us": "par (Treasury)", "uk": "spot, continuously compounded (BoE)",
                "de": "zero-coupon (Bundesbank Svensson)", "jp": "as published (MoF)",
                "fr": "constant-maturity yields (Banque de France CNO-TEC, 11:00 Paris fixing)"}
NOTES = {("jp", "comparison"): "par-treated, approximate (decision 16)",
         ("fr", "comparison"): "par-treated, approximate (decision 101(9))"}


def dead_band(w: int) -> float:
    """d = 5 bp × √(W/20), rounded to the nearest 0.5 bp (decision 67(1))."""
    return round(5.0 * math.sqrt(w / 20) * 2) / 2


def classify(ds: float, dl: float, d: float) -> str:
    """The label for leg changes Δs, Δl (bp) with dead band d (bp)."""
    dslope = dl - ds
    if abs(dslope) <= d + 1e-9:
        return "no material change"
    steep = dslope > 0
    if (ds < 0 < dl) or (dl < 0 < ds):
        return "steepening twist" if steep else "flattening twist"
    if ds <= 0 and dl <= 0:
        return "bull steepener" if steep else "bull flattener"
    return "bear steepener" if steep else "bear flattener"


# ---------------------------------------------------------------------------
# Legs and spreads
# ---------------------------------------------------------------------------

def _default_convert(code: str) -> cb.Converted:
    return cb.convert(code, cv.load_curve(code)[0])


def legs(country: str, spread: str, basis: str = "native", curves_dir: Path = cv.CURVES_DIR,
         convert: Callable[[str], cb.Converted] | None = None) -> pd.DataFrame:
    """Columns short, long (percent) on the dates the curve has; NaN where a leg is missing."""
    if country not in COUNTRIES:
        raise cv.CurveError(f"no slopes for {country!r} ({', '.join(COUNTRIES)})")
    if spread not in SPREADS:
        raise cv.CurveError(f"unknown spread {spread!r} ({', '.join(SPREADS)})")
    if basis not in BASES:
        raise cv.CurveError(f"unknown basis {basis!r} ({', '.join(BASES)})")
    s, l = SPREADS[spread]
    if basis == "native":
        df = cv.load_curve(country, curves_dir)[0]
        out = pd.DataFrame({"short": df[s] if s in df.columns else float("nan"),
                            "long": df[l] if l in df.columns else float("nan")}, index=df.index)
    else:
        conv = (convert or _default_convert)(country)
        a = conv.annual
        ys, yl = cv.tenor_years(s), cv.tenor_years(l)
        out = pd.DataFrame({"short": a[ys] if ys in a.columns else float("nan"),
                            "long": a[yl] if yl in a.columns else float("nan")}, index=a.index)
    return out.dropna(how="all")


def spread_series(lg: pd.DataFrame) -> pd.Series:
    """Long minus short in bp; NaN where either leg is missing (no fills)."""
    return (lg["long"] - lg["short"]) * 100


def _r(v, n=4):
    return None if v is None or v != v else round(float(v), n)


def slopes(spread: str, basis: str = "native", countries: list[str] | None = None, start: dt.date | None = None,
           end: dt.date | None = None, curves_dir: Path = cv.CURVES_DIR,
           convert: Callable[[str], cb.Converted] | None = None) -> dict[str, Any]:
    countries = countries or stored_countries(curves_dir)
    per, frames = {}, {}
    for c in countries:
        lg = legs(c, spread, basis, curves_dir, convert)
        sp = spread_series(lg)
        fv = sp.first_valid_index()
        if start:
            lg, sp = lg[lg.index >= pd.Timestamp(start)], sp[sp.index >= pd.Timestamp(start)]
        if end:
            lg, sp = lg[lg.index <= pd.Timestamp(end)], sp[sp.index <= pd.Timestamp(end)]
        frames[c] = (lg, sp)
        per[c] = {"first_valid": fv.strftime("%Y-%m-%d") if fv is not None else None,
                  "basis": NATIVE_BASIS[c] if basis == "native" else "zero-coupon, annual compounding (comparison)",
                  "note": NOTES.get((c, basis))}
    idx = sorted(set().union(*[set(sp.dropna().index) for _, sp in frames.values()])) if frames else []
    dates = pd.DatetimeIndex(idx)
    for c, (lg, sp) in frames.items():
        sp2, lg2 = sp.reindex(dates), lg.reindex(dates)
        per[c].update({"values": [_r(v, 2) for v in sp2], "short": [_r(v) for v in lg2["short"]],
                       "long": [_r(v) for v in lg2["long"]]})
    return {"spread": spread, "label": SPREAD_LABEL[spread], "basis": basis, "unit": "bp",
            "dates": [d.strftime("%Y-%m-%d") for d in dates], "countries": per,
            "notes": [f"{c.upper()}: {n}" for (c, b), n in NOTES.items() if b == basis and c in countries],
            "availability": "a value only where both legs exist on the same date; no fills (decision 65(4)); US from "
                            "1990-01-02 (Treasury par file, decision 67(3))"}


# ---------------------------------------------------------------------------
# Labels
# ---------------------------------------------------------------------------

def fmt_signed(x: float, digits: int = 0, unit: str = "bp") -> str:
    """Decision 85(3), as format.js `fmtSigned`: the magnitude rounded half away from zero at `digits` decimals; no sign
    when it rounds to zero ("0 bp"), never "+0" or "−0"."""
    from decimal import ROUND_HALF_UP, Decimal
    q = Decimal(f"{float(abs(x)):.12g}").quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)   # as toPrecision(12)
    sign = "" if q == 0 else ("−" if x < 0 else "+")
    return f"{sign}{q:.{digits}f}" + (f" {unit}" if unit else "")


def _bp(x: float, digits: int = 0) -> str:
    return fmt_signed(x, digits, "bp")


def rule_text(spread: str, w: int, d: float, t0: str, t1: str, ds: float, dl: float, label: str,
              digits: int = 0, dslope: float | None = None, d_raw: float | None = None) -> str:
    """The label rule in words. The spread table (decision 88(1)) passes the row's own rounded values, the table's
    precision (`digits` = 1), its Δslope and the unrounded dead band (88(4)), so the text matches the cells exactly."""
    s, l = SPREADS[spread]
    s_n, l_n = s.replace("Y", "-year").replace("M", "-month"), l.replace("Y", "-year")
    dslope = dl - ds if dslope is None else dslope
    head = (f"Over {w} business days ({t0} to {t1}): the {l_n} moved {_bp(dl, digits)} and the {s_n} "
            f"{_bp(ds, digits)}; the slope changed by {_bp(dslope, digits)}")
    band = f"±{d:g} bp" if d_raw is None else f"±{d:.1f} bp; d = {d_raw:.2f} → {d:.1f} bp"
    if label == "no material change":
        return f"{head}, within {band}: no material change."
    how = {"steepening twist": "the legs moved in opposite directions",
           "flattening twist": "the legs moved in opposite directions",
           "bull steepener": "both falling, the short end more", "bull flattener": "both falling, the long end more",
           "bear steepener": "both rising, the long end more", "bear flattener": "both rising, the short end more"}[label]
    return f"{head} (beyond {band}), {how}: {label}."


def inversion_state(sp: pd.Series) -> dict[str, Any]:
    """Positive (≥ 0) or inverted (< 0) at the last value, and the first date of the current run."""
    sp = sp.dropna()
    if not len(sp):
        return {"state": None, "since": None, "since_series_start": None}
    neg = sp < 0
    cur = bool(neg.iloc[-1])
    flips = neg[neg != cur]
    if len(flips):
        since = sp.index[sp.index > flips.index[-1]][0]
        at_start = False
    else:
        since, at_start = sp.index[0], True
    return {"state": "inverted" if cur else "positive", "since": since.strftime("%Y-%m-%d"),
            "since_series_start": at_start}


def label_one(lg: pd.DataFrame, spread: str, w: int, day: dt.date | None, d: float | None = None) -> dict[str, Any]:
    sp_all = spread_series(lg)
    valid = sp_all.dropna()
    if day is not None:
        valid = valid[valid.index <= pd.Timestamp(day)]
    d = dead_band(w) if d is None else d
    if not len(valid):
        return {"date": None, "moved": None, "level_bp": None, "label": None, "d_bp": d,
                "reason": f"no {spread} value on or before {day}"}
    at = valid.index[-1]
    out = {"date": at.strftime("%Y-%m-%d"), "moved": bool(day and at.date() != day), "level_bp": _r(valid.iloc[-1], 2),
           "w": w, "d_bp": d, **inversion_state(valid)}
    if len(valid) <= w:
        return {**out, "label": None, "delta_short_bp": None, "delta_long_bp": None, "delta_slope_bp": None,
                "reason": f"history shorter than W = {w} observations"}
    t0 = valid.index[-1 - w]
    a, b = lg.loc[t0], lg.loc[at]
    ds, dl = (b["short"] - a["short"]) * 100, (b["long"] - a["long"]) * 100
    lab = classify(ds, dl, d)
    return {**out, "from": t0.strftime("%Y-%m-%d"), "delta_short_bp": _r(ds, 2), "delta_long_bp": _r(dl, 2),
            "delta_slope_bp": _r(dl - ds, 2), "label": lab,
            "rule": rule_text(spread, w, d, t0.strftime("%Y-%m-%d"), at.strftime("%Y-%m-%d"), ds, dl, lab)}


# ---------------------------------------------------------------------------
# L2-8 step 5 (decision 87(2)): the spread between two pinned dates
# ---------------------------------------------------------------------------

def weekdays_between(t0: dt.date, t1: dt.date) -> int:
    """W for two dates (84(5), 87(2)): the weekdays strictly after t0 up to and including t1 (decision 50: business days
    are weekdays, no holiday lists). Decision 67 counts W as observations on which the spread exists; for an arbitrary
    pair of dates the weekday count is used instead, which is never smaller (holidays and missing days count)."""
    if t1 <= t0:
        return 0
    days = (t1 - t0).days
    full, rest = divmod(days, 7)
    n = full * 5
    for k in range(1, rest + 1):
        if (t0 + dt.timedelta(days=full * 7 + k)).weekday() < 5:
            n += 1
    return n


def has_tenor(country: str, spread: str, basis: str = "native", curves_dir: Path = cv.CURVES_DIR,
              convert: Callable[[str], cb.Converted] | None = None) -> bool:
    """Whether the stored curve (on this basis) has both legs of the spread on at least one date."""
    try:
        lg = legs(country, spread, basis, curves_dir, convert)
    except cv.CurveError:
        return False
    return bool(spread_series(lg).notna().any())


def between(country: str, spread: str, basis: str, t0: dt.date, t1: dt.date, curves_dir: Path = cv.CURVES_DIR,
            convert: Callable[[str], cb.Converted] | None = None) -> dict[str, Any]:
    """One row of the pinned-dates spread table: each date's curve (nearest earlier stored date, reported), the legs (%)
    and slope (bp) at each, Δshort, Δlong, Δslope (bp), W, d and the decision 67 label. A missing leg gives nulls and no
    label (decision 21)."""
    lg = legs(country, spread, basis, curves_dir, convert)

    def at(day: dt.date):
        idx = lg.index[lg.index <= pd.Timestamp(day)]
        if not len(idx):
            return None, None, None
        row = lg.loc[idx[-1]]
        s, l = row["short"], row["long"]
        return idx[-1].date(), (None if s != s else float(s)), (None if l != l else float(l))

    d0, s0, l0 = at(t0)
    d1, s1, l1 = at(t1)
    used0, used1 = d0 or t0, d1 or t1
    w = weekdays_between(used0, used1)
    dband = dead_band(w) if w else 0.0
    slope = lambda s, l: None if s is None or l is None else (l - s) * 100
    out = {"country": country, "spread": spread, "basis": basis, "requested_from": t0.isoformat(),
           "requested_to": t1.isoformat(), "from": d0.isoformat() if d0 else None, "to": d1.isoformat() if d1 else None,
           "from_moved": bool(d0 and d0 != t0), "to_moved": bool(d1 and d1 != t1),
           "short_from": _r(s0), "long_from": _r(l0), "short_to": _r(s1), "long_to": _r(l1),
           "slope_from_bp": _r(slope(s0, l0), 2), "slope_to_bp": _r(slope(s1, l1), 2), "w": w, "d_bp": dband,
           "d_rule": "d = 5 bp × √(W/20), rounded to the nearest 0.5 bp; W = weekdays after the earlier date up to "
                     "and including the later one",
           "note": NOTES.get((country, basis)),
           "basis_label": NATIVE_BASIS[country] if basis == "native" else "zero-coupon, annual compounding (comparison)"}
    ds = None if s0 is None or s1 is None else (s1 - s0) * 100
    dl = None if l0 is None or l1 is None else (l1 - l0) * 100
    out.update({"delta_short_bp": _r(ds, 2), "delta_long_bp": _r(dl, 2),
                "delta_slope_bp": None if ds is None or dl is None else _r(dl - ds, 2)})
    if ds is None or dl is None:
        return {**out, "label": None, "rule": None, "reason": "a leg is missing on one of the dates (no fill, decision 21)"}
    if w == 0:
        return {**out, "label": None, "rule": None, "reason": "both dates use the same stored curve"}
    lab = classify(ds, dl, dband)
    # 88(1): the words use the row's own (basis-converted, rounded) values at the table's precision; 88(4): unrounded d
    rule = rule_text(spread, w, dband, used0.isoformat(), used1.isoformat(), out["delta_short_bp"],
                     out["delta_long_bp"], lab, digits=1, dslope=out["delta_slope_bp"], d_raw=5.0 * math.sqrt(w / 20))
    return {**out, "label": lab, "rule": rule, "d_unrounded_bp": round(5.0 * math.sqrt(w / 20), 4)}


def labels(spread: str, basis: str = "native", w: int = DEFAULT_W, day: dt.date | None = None,
           countries: list[str] | None = None, d: float | None = None, curves_dir: Path = cv.CURVES_DIR,
           convert: Callable[[str], cb.Converted] | None = None) -> dict[str, Any]:
    if w not in WINDOWS:
        raise cv.CurveError(f"W must be one of {WINDOWS}")
    countries = countries or stored_countries(curves_dir)
    res = {}
    for c in countries:
        res[c] = {**label_one(legs(c, spread, basis, curves_dir, convert), spread, w, day, d),
                  "note": NOTES.get((c, basis))}
    return {"spread": spread, "basis": basis, "w": w, "d_bp": dead_band(w) if d is None else d,
            "d_rule": "d = 5 bp × √(W/20), rounded to the nearest 0.5 bp", "requested_date": day.isoformat() if day else None,
            "countries": res, "dead_bands": {str(x): dead_band(x) for x in WINDOWS}}
