"""Decision 154 (Phase A): time-series momentum (TSMOM) on the 12 stored futures families: the CTA (commodity trading
advisor) trend-state monitor and a daily 12-futures TSMOM factor, Moskowitz–Ooi–Pedersen (2012) construction on lagged
information. Pure computation over Lab 3's stored family returns, read through `risk.load_series` and
`risk.apply_exclusions` (the default sample: CL's 20–21 April 2020 exclusion on); no outside request.

Not one of Lab 3's seven factors (`factor_set.py` is untouched) and not shockable in Stress; market context only, never
a position size.

- Volatility (154(2)): an EWMA with δ = 60/61 (centre of mass 60 days), per family on its own daily returns:
  r̄ₜ = (1 − δ) rₜ + δ r̄ₜ₋₁ and vₜ = (1 − δ)(rₜ − r̄ₜ)² + δ vₜ₋₁, σ̂ₜ = √(252 vₜ) (Section 5's ×252; the paper used
  261), started at the first valid return from r̄ = v = 0 and undefined for the first 63 valid returns. A null return
  is skipped (σ̂ and r̄ carried) and counted.
- The monitor (154(3)): R⁽ᵏ⁾ over the last k rows (k = 21, 63, 252), z = R / (σ̂ √(k/252)), s = clip(z, −2, 2)/2, the
  composite s̄ = mean(s), the alignment, a stylised reference weight s̄ · 0.10 / σ̂, the 21-day vol-driven change
  σ̂ₜ₋₂₁/σ̂ₜ − 1, and each horizon's flip threshold r* = (1 + r_{t−k+1}) / (1 + R⁽ᵏ⁾) − 1.
- The factor (154(4)): rₜ = (1/Sₜ) Σ_{i∈Aₜ} sign(R⁽²⁵²⁾ᵢ,ₜ₋₁) (0.40/σ̂ᵢ,ₜ₋₁) rᵢ,ₜ, every input from the family's
  previous row; Aₜ the families with a return on t and with R⁽²⁵²⁾ and σ̂ on their previous row; sign(0) = 0 still
  counts in Sₜ; a day with Sₜ = 0 has no value. The four sectors use the same formula over their members.
"""

from __future__ import annotations

import datetime as dt
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from . import futures_calendar as fc
from . import risk

CENTRE_OF_MASS = 60                   # days (Moskowitz–Ooi–Pedersen 2012)
DELTA = CENTRE_OF_MASS / (CENTRE_OF_MASS + 1)   # 60/61; decision 162(3): derived, not typed twice
ANN = 252                             # Section 5 (the paper used 261)
WARMUP = 63                           # σ̂ undefined for the first 63 valid returns
HORIZONS = (21, 63, 252)
HORIZON_NAMES = {21: "1M", 63: "3M", 252: "12M"}
CLIP = 2.0                            # stylised: s = clip(z, −2, 2) / 2
REF_VOL = 0.10                        # stylised 10% vol-target trend follower
FACTOR_VOL = 0.40                     # Moskowitz–Ooi–Pedersen's 40% per-instrument scaling
VOL_CHANGE_DAYS = 21
SECTORS = {"Equity": ["ES", "NQ"], "Rates": ["ZT", "ZF", "ZN", "TN", "ZB", "UB"], "FX": ["6E", "6B"],
           "Commodities": ["CL", "GC"]}
FAMILIES = [k for v in SECTORS.values() for k in v]
SECTOR_OF = {k: s for s, v in SECTORS.items() for k in v}
TSMOM_PATH = risk.FUTURES_DIR / "tsmom.json"
REF_LABEL = "stylised 10% vol-target trend follower; not a position size"
ROLL_LABEL = "estimated next roll (median lead over the last 8 rolls)"                       # 155(5)
STYLISED = ("the clip at ±2, the composite, the 10% reference weight and the flip thresholds are stylised conventions, "
            "not Moskowitz–Ooi–Pedersen")
NOT_AQR = ("12 US-listed futures; Moskowitz–Ooi–Pedersen's construction on lagged information; not AQR's 58-instrument "
           "factor")
SAMPLE_NOTE = ("the default sample (CL's 20–21 April 2020 exclusion on, decisions 114, 115); the page's exclusion controls "
               "do not rebuild the factor")
ANN_NOTE = "annualised ×252 and ×√252 (Section 5); Moskowitz–Ooi–Pedersen used 261 days"
# 159(2): the FX sleeve's limitation, the figure from decision 158's validation (logs/tsmom_validation_2026-11-28.txt)
FX_NOTE = ("FX holds two currency futures (6E, 6B) against AQR's twelve pairs; its correlation with AQR's currency sleeve is +0.59 "
           "over 2001-10 to 2026-05 (commodities +0.60) and +0.45 over the last 60 months (2021-06 to 2026-05), the weakest of the "
           "four sleeves there")


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------

def load(base: Path | None = None) -> dict[str, pd.Series]:
    """The 12 families' daily returns (decimal) on the default sample; a family not imported is left out."""
    series = {k: s for k in FAMILIES if (s := risk.load_series(k, base)) is not None}
    out, _ = risk.apply_exclusions(series, True, [])
    return out


def raw_last(key: str, base: Path | None = None) -> tuple[float | None, str | None]:
    p = Path(base or risk.FUTURES_DIR) / f"{key}.json"
    if not p.exists():
        return None, None
    j = json.loads(p.read_text(encoding="utf-8"))
    raw = j.get("raw") or []
    return (float(raw[-1]) if raw else None), j["dates"][-1]


# ---------------------------------------------------------------------------
# 154(2): EWMA volatility
# ---------------------------------------------------------------------------

def ewma_sigma(r: np.ndarray, delta: float = DELTA, ann: int = ANN, warmup: int = WARMUP) -> tuple[np.ndarray, int]:
    """σ̂ (annualised, decimal) at every row; NaN while fewer than `warmup` + 1 valid returns have been seen; a NaN
    return is skipped (σ̂ carried). Returns (σ̂, the count of skipped nulls)."""
    r = np.asarray(r, float)
    out = np.full(len(r), np.nan)
    mean = var = 0.0
    seen = nulls = 0
    for i, x in enumerate(r):
        if np.isnan(x):
            nulls += 1
        else:
            mean = (1 - delta) * x + delta * mean
            var = (1 - delta) * (x - mean) ** 2 + delta * var
            seen += 1
        if seen > warmup:
            out[i] = math.sqrt(ann * var)
    return out, nulls


# ---------------------------------------------------------------------------
# 154(3): the monitor's signals
# ---------------------------------------------------------------------------

def window_return(r: np.ndarray, k: int) -> tuple[float | None, str | None]:
    """R⁽ᵏ⁾ over the last k rows, or (None, reason)."""
    if len(r) < k:
        return None, f"fewer than {k} rows"
    w = r[-k:]
    if np.isnan(w).any():
        return None, "a null return inside the window"
    return float(np.prod(1 + w) - 1), None


def flip_threshold(r: np.ndarray, k: int, big_r: float) -> float:
    """r* such that R⁽ᵏ⁾ₜ₊₁ = 0: the oldest return r_{t−k+1} leaves the window and r* enters."""
    return (1 + float(r[-k])) / (1 + big_r) - 1


def alignment(values: list[float | None]) -> dict:
    pos = sum(1 for v in values if v is not None and v > 0)
    neg = sum(1 for v in values if v is not None and v < 0)
    n = sum(1 for v in values if v is not None)
    # 161(3): the signs of the horizon returns, counted in words ("3 of 3 short", "1 long, 2 short", ", 1 flat")
    flat = n - pos - neg
    if n == 0:
        text = "—"
    elif pos == n:
        text = f"{n} of {n} long"
    elif neg == n:
        text = f"{n} of {n} short"
    else:
        text = ", ".join(f"{c} {w}" for c, w in ((pos, "long"), (neg, "short"), (flat, "flat")) if c)
    return {"long": pos, "short": neg, "n": n, "text": text}


def next_roll(key: str, rolls: list[dict], last: dt.date) -> dict | None:
    """The family's next roll, estimated (stylised): the held contract follows the last roll's old contract; its roll
    is expected the median number of business days before its last trade day seen over the last 8 rolls. `due` when
    the next business day is on or after that date."""
    if not rolls:
        return None
    leads = []
    for x in rolls[-8:]:
        y, m = map(int, x["old_contract"].split("-"))
        ltd = fc.last_trade_date(key, y, m)
        rd = dt.date.fromisoformat(x["date"])
        n, d = 0, rd
        while d < ltd:
            d, n = fc.shift(d, 1), n + 1
        leads.append(n)
    lead = int(np.median(leads))
    y, m = map(int, rolls[-1]["old_contract"].split("-"))
    held = fc.contract_for(key, fc.last_trade_date(key, y, m) + dt.timedelta(days=1))
    expected = fc.shift(fc.last_trade_date(key, *held), -lead)
    nxt = fc.shift(last, 1)
    return {"held": f"{held[0]}-{held[1]:02d}", "expected": expected.isoformat(), "lead_business_days": lead,
            "next_business_day": nxt.isoformat(), "due": nxt >= expected,
            "note": ROLL_LABEL}


def family_state(key: str, s: pd.Series, base: Path | None = None) -> dict:
    r = s.to_numpy(float)
    sig, nulls = ewma_sigma(r)
    sigma = None if np.isnan(sig[-1]) else float(sig[-1])
    raw, _ = raw_last(key, base)
    horizons = {}
    for k in HORIZONS:
        big_r, why = window_return(r, k)
        if big_r is None or sigma is None:
            horizons[HORIZON_NAMES[k]] = {"k": k, "R": big_r, "z": None, "s": None, "flip": None,
                                         "reason": why or "no volatility estimate yet"}
            continue
        z = big_r / (sigma * math.sqrt(k / ANN)) if sigma > 0 else None
        sk = None if z is None else max(-CLIP, min(CLIP, z)) / CLIP
        rs = flip_threshold(r, k, big_r)
        horizons[HORIZON_NAMES[k]] = {
            "k": k, "R": big_r, "z": z, "s": sk, "reason": None,
            "flip": {"r_star": rs, "direction": "below" if big_r > 0 else "above" if big_r < 0 else "at",
                     "price": None if raw is None else raw * (1 + rs), "price_note": "if no roll tomorrow"}}
    ss = [h["s"] for h in horizons.values()]
    comp = float(np.mean(ss)) if all(x is not None for x in ss) else None
    weight = None if comp is None or sigma is None or sigma < 1e-12 else comp * REF_VOL / sigma
    prev = sig[-1 - VOL_CHANGE_DAYS] if len(sig) > VOL_CHANGE_DAYS else np.nan
    vol_change = None if sigma is None or sigma < 1e-12 or np.isnan(prev) else float(prev / sigma - 1)
    p = Path(base or risk.FUTURES_DIR) / f"{key}.json"
    rolls = json.loads(p.read_text(encoding="utf-8")).get("rolls", []) if p.exists() else []
    last = s.index[-1].date()
    return {"key": key, "sector": SECTOR_OF[key], "last_date": last.isoformat(), "sigma": sigma,
            "nulls_skipped": nulls, "horizons": horizons, "composite": comp,
            "alignment": alignment([h["R"] for h in horizons.values()]), "reference_weight": weight,
            "reference_weight_label": REF_LABEL, "vol_change_21d": vol_change, "raw_last": raw,
            "next_roll": next_roll(key, rolls, last)}


def sector_rows(fams: list[dict]) -> list[dict]:
    out = []
    for sec, members in SECTORS.items():
        vals = [f["composite"] for f in fams if f["key"] in members and f["composite"] is not None]
        mean = float(np.mean(vals)) if vals else None
        out.append({"sector": sec, "members": members, "count": len(vals), "composite": mean,
                    "alignment": "long" if mean and mean > 0 else "short" if mean and mean < 0 else "—"})
    return out


# ---------------------------------------------------------------------------
# 154(4): the 12-futures TSMOM factor
# ---------------------------------------------------------------------------

def family_inputs(s: pd.Series, k: int = 252, delta: float = DELTA, warmup: int = WARMUP) -> pd.DataFrame:
    """Per row of the family: its return, and the lagged weight inputs (R⁽ᵏ⁾ and σ̂ on the previous row; the column
    keeps its name R252_prev whatever k is). Decision 207(1): k, δ and the warm-up are arguments, today's constants
    their defaults."""
    r = s.to_numpy(float)
    sig, _ = ewma_sigma(r, delta, ANN, warmup)
    r252 = (1 + s).rolling(k, min_periods=k).apply(np.prod, raw=True) - 1         # NaN when a null is inside
    return pd.DataFrame({"r": r, "R252_prev": r252.shift(1).to_numpy(), "sigma_prev": np.r_[np.nan, sig[:-1]]},
                        index=s.index)


def factor(series: dict[str, pd.Series], members: list[str] | None = None, k: int = 252, vol: float = FACTOR_VOL,
           delta: float = DELTA, warmup: int = WARMUP) -> pd.DataFrame:
    """The TSMOM return per date (the union of the members' dates) and Sₜ; dates with Sₜ = 0 are dropped. Decision
    207(1): the lookback k, the volatility target, δ and the warm-up are arguments, today's constants their defaults."""
    keys = [m for m in (members or FAMILIES) if m in series]
    if not keys:
        return pd.DataFrame(columns=["r", "S"])
    contrib, count = [], []
    for key in keys:
        x = family_inputs(series[key], k, delta, warmup)
        ok = x["r"].notna() & x["R252_prev"].notna() & x["sigma_prev"].notna() & (x["sigma_prev"] > 0)
        c = (np.sign(x["R252_prev"]) * vol / x["sigma_prev"] * x["r"]).where(ok)
        contrib.append(c.rename(key))
        count.append(ok.astype(int).where(ok).rename(key))
    C = pd.concat(contrib, axis=1, sort=True)
    N = pd.concat(count, axis=1, sort=True).sum(axis=1, min_count=1).fillna(0)
    out = pd.DataFrame({"S": N.astype(int)})
    out["r"] = C.sum(axis=1, min_count=1) / N.where(N > 0)
    return out[out["S"] > 0][["r", "S"]]


START_RULE = "the first date on which every sector has at least one family in the factor (S_g,t ≥ 1)"     # 155(2)
HEADLINE_NOTE = ("the headline weights the four sectors equally: the mean of the sectors live that day (decision 155(1)); "
                 "\"TSMOM (instrument-equal)\" is the variant, every family equally")


def sector_equal(sectors: dict[str, pd.DataFrame], index: pd.Index) -> pd.DataFrame:
    """155(1): rₜ = (1/Kₜ) Σ over the live sectors of the sector series (each 154(4)'s formula within the sector); a
    sector is live when S_g,t ≥ 1; Kₜ the live count. Before the start (155(2)) no value."""
    R = pd.DataFrame({g: f["r"].reindex(index) for g, f in sectors.items()})
    K = R.notna().sum(axis=1)
    out = pd.DataFrame({"r": R.mean(axis=1, skipna=True), "K": K})
    out.loc[K == 0, "r"] = np.nan
    return out


def start_date(sectors: dict[str, pd.DataFrame], n_sectors: int | None = None) -> pd.Timestamp | None:
    """155(2): the first date on which every sector has S_g,t ≥ 1 (computed, never typed). `n_sectors` (207(1)): the
    sectors expected, all four by default."""
    firsts = [f.index[f["S"] >= 1].min() for f in sectors.values() if len(f)]
    if len(firsts) < (len(SECTORS) if n_sectors is None else n_sectors) or any(pd.isna(x) for x in firsts):
        return None
    common = None
    for f in sectors.values():
        live = set(f.index[f["S"] >= 1])
        common = live if common is None else common & live
    return min(common) if common else None


def build(base: Path | None = None) -> dict:
    out = assemble(load(base))
    out["meta"] = {"parameters": params(), "inputs_last": out.pop("_inputs_last"),
                   "computed_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "commit": _commit(),
                   "sample": SAMPLE_NOTE, "note": NOT_AQR, "headline": HEADLINE_NOTE, "start": out["start"],
                   "start_rule": START_RULE}
    return out


def assemble(series: dict[str, pd.Series], families: list[str] | None = None, k: int = 252, vol: float = FACTOR_VOL,
             delta: float = DELTA, warmup: int = WARMUP, weighting: str = "sector") -> dict:
    """The factor, its variant and its sectors from the families' returns: `build`'s composition (155), with 207(1)'s
    settings as arguments (today's constants the defaults). A sector with no chosen family is left out (its name in
    `sectors_empty`); the start is the first date every remaining sector is live. Under "instrument" weighting the
    headline is the instrument-equal series."""
    fams = [f for f in (families or FAMILIES) if f in series]
    total = factor(series, fams, k, vol, delta, warmup)              # 154(4): the instrument-equal variant
    chosen = {sec: [m for m in members if m in fams] for sec, members in SECTORS.items()}
    sectors = {sec: factor(series, members, k, vol, delta, warmup) for sec, members in chosen.items() if members}
    empty = [sec for sec, members in chosen.items() if not members]
    idx = total.index
    head = sector_equal(sectors, idx)
    start = start_date(sectors, len(sectors))
    before = idx < start if start is not None else np.ones(len(idx), dtype=bool)
    hv = head["r"].where(~before)
    iv = total["r"].where(~before)
    after = ~before
    k_lt4 = [d.strftime("%Y-%m-%d") for d in idx[after & (head["K"].to_numpy() < len(sectors))]]
    if weighting == "instrument":
        hv = iv
    out = {"dates": [d.strftime("%Y-%m-%d") for d in idx],
           "tsmom": [None if np.isnan(v) else float(v) for v in hv],
           "tsmom_instrument_equal": [None if np.isnan(v) else float(v) for v in iv],
           "K": [int(v) for v in head["K"]], "S": [int(v) for v in total["S"]], "sectors": {}, "sector_counts": {},
           "start": start.strftime("%Y-%m-%d") if start is not None else None, "start_rule": START_RULE,
           "k_below_4_days": k_lt4}
    for sec, f in sectors.items():
        g = f.reindex(idx)
        out["sectors"][sec] = [None if np.isnan(v) else float(v) for v in g["r"]]
        out["sector_counts"][sec] = [0 if np.isnan(v) else int(v) for v in g["S"]]
    out["_inputs_last"] = {f: s.index[-1].strftime("%Y-%m-%d") for f, s in series.items()}
    if empty:
        out["sectors_empty"] = empty
    return out


# ---------------------------------------------------------------------------
# 207(1): the construction as settings
# ---------------------------------------------------------------------------

CONSTRUCTION_DEFAULTS = {"k": 252, "vol": FACTOR_VOL, "com": CENTRE_OF_MASS, "warmup": WARMUP, "weighting": "sector",
                         "families": list(FAMILIES)}
CONSTRUCTION_LIMITS = {"k": (21, 504), "vol": (0.05, 1.00), "com": (10, 250), "warmup": (21, 252)}
CONSTRUCTION_LABELS = {"k": "signal lookback (rows)", "vol": "volatility target per instrument",
                       "com": "volatility estimate's centre of mass (days)", "warmup": "volatility warm-up (valid returns)",
                       "weighting": "weighting", "families": "families"}
WEIGHTINGS = {"sector": "sector-equal (the published headline)", "instrument": "instrument-equal"}
PAPER_NOTE = ("Moskowitz, Ooi and Pedersen (2012) used 58 instruments, 1985 to 2009, and 261 trading days a year: their "
              "published figures are not directly comparable with a 12-futures construction.")
_BUILT: dict = {}


class TrendSettingsError(ValueError):
    """A construction setting outside its range, said in words with the range (HTTP 400)."""


def construction(q: dict) -> dict:
    """The construction's settings from a query: k, vol (percent), com, warmup, weighting, families (comma-separated);
    a missing one is today's constant. Out-of-range values are refused in words."""
    c = dict(CONSTRUCTION_DEFAULTS)
    for key, cast in (("k", int), ("com", int), ("warmup", int)):
        if q.get(key) not in (None, ""):
            try:
                c[key] = cast(float(q[key]))
            except (TypeError, ValueError):
                raise TrendSettingsError(f"The {CONSTRUCTION_LABELS[key]} must be a whole number.") from None
    if q.get("vol") not in (None, ""):
        try:
            c["vol"] = float(q["vol"]) / 100
        except (TypeError, ValueError):
            raise TrendSettingsError("The volatility target must be a number of percent.") from None
    for key, (lo, hi) in CONSTRUCTION_LIMITS.items():
        if not lo <= c[key] <= hi:
            shown = (f"{lo:.0%} to {hi:.0%}" if key == "vol" else f"{lo} to {hi}")
            raise TrendSettingsError(f"The {CONSTRUCTION_LABELS[key]} must be from {shown}.")
    if q.get("weighting") not in (None, ""):
        if q["weighting"] not in WEIGHTINGS:
            raise TrendSettingsError("Weighting: sector-equal ('sector') or instrument-equal ('instrument').")
        c["weighting"] = q["weighting"]
    if q.get("families") not in (None, ""):
        fams = [f.strip().upper() for f in str(q["families"]).split(",") if f.strip()]
        unknown = [f for f in fams if f not in FAMILIES]
        if unknown:
            raise TrendSettingsError(f"Not a futures family of the factor: {', '.join(unknown)} (choose among "
                                     f"{', '.join(FAMILIES)}).")
        if len(set(fams)) < 2:
            raise TrendSettingsError("Choose at least two families.")
        c["families"] = [f for f in FAMILIES if f in fams]
    return c


def changed(c: dict) -> list[str]:
    """The settings that differ from the published construction, in words."""
    out = []
    d = CONSTRUCTION_DEFAULTS
    if c["k"] != d["k"]:
        out.append(f"signal lookback {c['k']} rows (published 252)")
    if abs(c["vol"] - d["vol"]) > 1e-12:
        out.append(f"volatility target {c['vol']:.0%} (published 40%)")
    if c["com"] != d["com"]:
        out.append(f"volatility centre of mass {c['com']} days (published 60)")
    if c["warmup"] != d["warmup"]:
        out.append(f"volatility warm-up {c['warmup']} returns (published 63)")
    if c["weighting"] != d["weighting"]:
        out.append(f"weighting {WEIGHTINGS[c['weighting']]} (published sector-equal)")
    if c["families"] != d["families"]:
        out.append(f"families {', '.join(c['families'])} (published all 12)")
    return out


def build_with(c: dict, base: Path | None = None) -> dict:
    """207(1): the factor rebuilt on the fly with the given settings, nothing written; cached in memory, keyed on the
    settings and the families' files (a rebuild takes about a second)."""
    folder = Path(base or risk.FUTURES_DIR)
    stamp = tuple((f, (folder / f"{f}.json").stat().st_mtime_ns if (folder / f"{f}.json").exists() else 0)
                  for f in FAMILIES)
    key = (c["k"], round(c["vol"], 12), c["com"], c["warmup"], c["weighting"], tuple(c["families"]), str(folder), stamp)
    if key not in _BUILT:
        if len(_BUILT) > 16:
            _BUILT.clear()
        data = assemble(load(base), c["families"], c["k"], c["vol"], c["com"] / (c["com"] + 1), c["warmup"],
                        c["weighting"])
        data.pop("_inputs_last", None)
        _BUILT[key] = data
    return _BUILT[key]


def full_months(first: dt.date, last: dt.date) -> pd.PeriodIndex:
    """The calendar months wholly inside [first, last]: a month counts when `first` is on or before its first business
    day and `last` on or after its last (the futures calendar)."""
    from . import futures_calendar as fc
    months = pd.period_range(pd.Timestamp(first).to_period("M"), pd.Timestamp(last).to_period("M"), freq="M")
    keep = []
    for m in months:
        fb = fc.first_business_day(m.year, m.month)
        nxt = (m + 1)
        lb = fc.shift(fc.first_business_day(nxt.year, nxt.month), -1)
        if first <= fb and last >= lb:
            keep.append(m)
    return pd.PeriodIndex(keep, freq="M")


def aqr_correlation(data: dict, first: dt.date, last: dt.date, factors_dir: Path | None = None) -> dict | None:
    """207(1)(3): the monthly correlation of the headline with AQR's TSMOM and of each sector with AQR's matching sleeve,
    over the calendar months wholly inside the window and AQR's history, only when the user has imported their own AQR
    workbook (decision 158; never redistributed). None otherwise."""
    from . import aqr_tsmom
    a = aqr_tsmom.load(factors_dir)
    if a is None:
        return None
    months = full_months(first, last)
    months = months[months <= a.index.max()]
    idx = pd.to_datetime(data["dates"])

    def monthly(values):
        s = pd.Series([np.nan if v is None else float(v) for v in values], index=idx, dtype=float).dropna()
        s = s[(s.index >= pd.Timestamp(first)) & (s.index <= pd.Timestamp(last))]
        return ((1.0 + s).groupby(s.index.to_period("M")).prod() - 1.0).reindex(months)

    def corr(ours, theirs):
        j = pd.concat([ours, theirs.reindex(months)], axis=1).dropna()
        return {"corr": float(np.corrcoef(j.iloc[:, 0], j.iloc[:, 1])[0, 1]) if len(j) >= 3 else None, "months": len(j)}

    out = {"headline": corr(monthly(data["tsmom"]), a[aqr_tsmom.HEADLINE]),
           "sleeves": {sec: corr(monthly(data["sectors"][sec]), a[lab])
                       for lab, sec in aqr_tsmom.sleeve_map(list(a.columns)).items() if sec in data["sectors"]},
           "first_month": str(months[0]) if len(months) else None, "last_month": str(months[-1]) if len(months) else None,
           "source": aqr_tsmom.ATTRIBUTION, "use": aqr_tsmom.USE_NOTE}
    return out


def params() -> dict:
    return {"delta": DELTA, "centre_of_mass_days": CENTRE_OF_MASS, "annualisation": ANN, "warmup_valid_returns": WARMUP,
            "horizons": list(HORIZONS), "clip": CLIP, "reference_vol": REF_VOL, "factor_vol": FACTOR_VOL,
            "factor_lookback": 252, "vol_change_days": VOL_CHANGE_DAYS, "sectors": SECTORS}


def _commit() -> str:
    from .net import run_git                                     # no console window; no subprocess outside net.py
    try:
        return run_git(["rev-parse", "--short", "HEAD"], timeout=5).stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def write(base: Path | None = None) -> dict:
    """Written by code only (data/futures is git-ignored): at the end of every import-futures run and by
    import-futures --rebuild-tsmom."""
    from .update import write_files
    data = build(base)
    path = Path(base or risk.FUTURES_DIR) / "tsmom.json"
    write_files([(path, json.dumps(data).encode("utf-8"))])
    return {"path": str(path), "start": data["start"], "first_date": data["dates"][0] if data["dates"] else None,
            "last_date": data["dates"][-1] if data["dates"] else None, "rows": len(data["dates"])}


def read(base: Path | None = None) -> dict | None:
    p = Path(base or risk.FUTURES_DIR) / "tsmom.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def headline(base: Path | None = None) -> pd.Series | None:
    """156(1): the one loader other Labs use: the headline (sector-equal) TSMOM's daily returns from its start, read
    from the stored tsmom.json (never the family files); None when the file is not built on this machine. The variant
    and the sector series are never returned here."""
    data = read(base)
    if not data or not data.get("dates"):
        return None
    s = pd.Series([np.nan if v is None else float(v) for v in data["tsmom"]], index=pd.to_datetime(data["dates"]),
                  name="tsmom", dtype=float).dropna()
    return s if len(s) else None


# ---------------------------------------------------------------------------
# The window and its statistics (the page's chart)
# ---------------------------------------------------------------------------

# 155(3): the statistics labelled exactly as computed
STAT_LABELS = {"ann_return": "CAGR (compound annual growth)", "ann_vol": "Volatility (annualised, √252)",
               "sharpe": "Sharpe (arithmetic mean × 252 / annualised volatility; excess return, no T-bill subtraction)",
               "max_drawdown": "Max drawdown (compounded)", "n": "N"}
SERIES_LABELS = {"TSMOM": "TSMOM (12 futures, sector-equal)", "TSMOM_IE": "TSMOM (instrument-equal), a variant",
                 **{s: s for s in SECTORS}}


def stats(r: pd.Series, periods: int) -> dict:
    """Annualised return (compound), volatility (s × √P), Sharpe (arithmetic mean × P over s × √P; an excess return,
    no T-bill subtracted) and max drawdown, with N."""
    r = r.dropna()
    n = len(r)
    if n < 2:
        return {"n": n, "ann_return": None, "ann_vol": None, "sharpe": None, "max_drawdown": None}
    w = (1 + r).cumprod()
    cagr = float(w.iloc[-1] ** (periods / n) - 1)
    sd = float(r.std(ddof=1))
    vol = sd * math.sqrt(periods)
    sharpe = float(r.mean() * periods / vol) if vol > 0 else None
    peak = np.maximum.accumulate(np.r_[1.0, w.to_numpy()])
    dd = float((np.r_[1.0, w.to_numpy()] / peak - 1).min())
    return {"n": n, "ann_return": cagr, "ann_vol": vol, "sharpe": sharpe, "max_drawdown": dd}


def windowed(data: dict, window: int = risk.DEFAULT_WINDOW, freq: str = "daily", start: dt.date | None = None,
             end: dt.date | None = None) -> dict:
    """The factor and sectors over the page's window: the last `window` rows (to `end`), or the range [start, end];
    weekly compounds each series per week under 149's rules (`return_panel.weekly_panel`, "compound")."""
    from . import return_panel as rp
    idx = pd.to_datetime(data["dates"])
    nanl = (lambda v: [np.nan if x is None else x for x in v])
    cols = {"TSMOM": pd.Series(nanl(data["tsmom"]), index=idx, dtype=float)}
    if "tsmom_instrument_equal" in data:                             # 155(1): the variant, drawable beside the headline
        cols["TSMOM_IE"] = pd.Series(nanl(data["tsmom_instrument_equal"]), index=idx, dtype=float)
    for sec, v in data["sectors"].items():
        cols[sec] = pd.Series([np.nan if x is None else x for x in v], index=idx, dtype=float)
    df = pd.DataFrame(cols)
    if end is not None:
        df = df[df.index <= pd.Timestamp(end)]
    df = df[df.index >= pd.Timestamp(start)] if start is not None else df.iloc[-window:]
    if df.empty:
        return {"dates": [], "series": {}, "stats": {}, "n": 0}
    if freq == "weekly":
        first, last = df.index[0].date(), df.index[-1].date()
        out = {}
        for k in df.columns:
            w, _, _ = rp.weekly_panel({k: df[k]}, None, first, last)
            out[k] = w[k] if k in w else pd.Series(dtype=float)
        df = pd.DataFrame(out)
    p = risk.PERIODS[freq]
    return {"dates": [d.strftime("%Y-%m-%d") for d in df.index],
            "series": {k: [None if np.isnan(x) else float(x) for x in df[k]] for k in df.columns},
            "stats": {k: stats(df[k], p) for k in df.columns}, "n": int(df["TSMOM"].notna().sum()), "freq": freq}


# ---------------------------------------------------------------------------
# 161: the card's plain-English text, built from the constants (never typed twice)
# ---------------------------------------------------------------------------

SECTOR_CELL = "·"
SECTOR_CELL_TITLE = "sector rows summarise the families below: the mean of their composites"


def _num(x: float) -> str:
    return f"{x:g}"


def trigger_headers() -> list[str]:
    """Table 2's column names, as shown on the page (the "How to read" lines quote them)."""
    return ["Family", "Volatility σ̂ (% a year)", "Reference weight (stylised)",
            f"Vol-driven change, {VOL_CHANGE_DAYS} days (%)",
            *[f"Flips {HORIZON_NAMES[k]} if next return is" for k in HORIZONS]]


def how_to_read_table(fams: list[dict] | None = None) -> list[str]:
    """161(4): one line per column of the trend-state table."""
    h = HORIZONS
    names = ", ".join(HORIZON_NAMES[k] for k in h)
    clip = _num(CLIP)
    # the mixed family (long and short) whose composite is nearest zero, from the same payload, if within 0.15
    mixed = [f for f in fams or [] if f.get("composite") is not None and abs(f["composite"]) < 0.15
             and (f.get("alignment") or {}).get("long") and (f.get("alignment") or {}).get("short")]
    example = f" ({min(mixed, key=lambda f: abs(f['composite']))['key']} today)" if mixed else ""
    return [
        f"{names} (%): the family's compounded return over the last {h[0]}, {h[1]} and {h[2]} stored rows: the "
        "return of holding the front contract and rolling it (the price jump between contracts removed, the roll yield "
        "kept), not the front-month price change; the arrow is its sign.",
        f"Alignment: how many of the {len(h)} horizon returns are positive (long) or negative (short); it counts signs "
        "only, not sizes.",
        "Composite (−1 to +1): each horizon's return divided by the volatility expected over that horizon, "
        rf"\( z = R / (\hat\sigma\sqrt{{k/{ANN}}}) \), clipped at ±{clip} and divided by {clip}, then averaged over the {len(h)} horizons; so a "
        "small move in a low-volatility contract can count as much as a large move in a volatile one, and a family can be "
        f"mixed long and short with a composite near zero{example}.",
        "Sector rows: the mean of their families' composites; no sector return is computed.",
        f"Stylised: the clip, the composite and the {_num(REF_VOL * 100)}% reference weight are conventions of this page, "
        "not Moskowitz–Ooi–Pedersen (see the Methodology below).",
    ]


def how_to_read_triggers() -> list[str]:
    """161(5): one line per column of "Volatility and triggers", quoting the column names as shown."""
    hd = trigger_headers()
    com = CENTRE_OF_MASS
    ref = _num(REF_VOL * 100)
    flips = " / ".join(HORIZON_NAMES[k] for k in HORIZONS)
    return [
        f"{hd[1]}: the EWMA volatility of the family's daily returns (centre of mass {com} days, δ = {com}/{com + 1}), "
        f"annualised ×{ANN}.",
        f"{hd[2]}: composite × {ref}% / σ̂, what a stylised {ref}% vol-target trend follower would hold per unit of "
        "capital; not a position size.",
        f"{hd[3]}: σ̂ {VOL_CHANGE_DAYS} rows ago over σ̂ now, minus 1; a positive value means volatility has fallen, so a "
        "vol-targeting follower would be adding exposure (a negative value: cutting it).",
        f"Flips {flips} if next return is: the one-day return tomorrow that would bring that horizon's return to zero as "
        "its oldest day leaves the window (“below” for a positive return, “above” for a negative one); the price in "
        "brackets is the last settlement moved by that return, if no roll tomorrow.",
        f"Next roll: {ROLL_LABEL}; named on the row when a roll is expected the next business day (hover a row for the "
        "held contract and the date).",
    ]


CHART_LEAD = "Cumulative return of"
BOOK_NOTE = "in our instrument book"


def _and(items: list[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def chart_texts() -> dict:
    """161(6): what each line of the TSMOM chart is, from SERIES_LABELS and SECTORS."""
    n = len(FAMILIES)
    months = 252 // 21
    rates = len(SECTORS.get("Rates", []))
    out = {"TSMOM": (f"a trend factor built on the {n} futures {BOOK_NOTE}: long what rose over {months} months, "
                     "short what fell, equal risk per sector; before costs"),
           "TSMOM_IE": (f"{SERIES_LABELS['TSMOM_IE']}: the same rule with every future weighted equally (the {rates} "
                        "Treasuries then dominate)")}
    for sec, members in SECTORS.items():
        out[sec] = f"{sec}: the trend rule on {_and(members)} only"
    return {"lead": CHART_LEAD, "series": out, "headline_detail": headline_detail()}


def headline_detail() -> str:
    """162(2): the headline's full description, the first line of "How to read the chart"."""
    months = 252 // 21
    return (f"{SERIES_LABELS['TSMOM']}: the cumulative return over the window (growth of 1, minus 1) of a rules-based trend "
            f"portfolio that holds each of the {len(FAMILIES)} futures {BOOK_NOTE} (Portfolio Risk's stored futures; AQR's "
            f"published factor uses about 58 instruments) long if its past {months}-month return is "
            f"positive and short if negative, sized to equal volatility, with the {len(SECTORS)} sectors "
            f"({_and(list(SECTORS))}) weighted equally; before trading and roll costs")


def how_to_read_chart() -> list[str]:
    return [
        f"The headline line: {headline_detail()}.",
        "A rising line: the trend rule made money over that stretch; a falling line: it lost money.",
        "CAGR: the compound annual growth of the line over the window.",
        f"Volatility: the standard deviation of the returns, annualised (×√{ANN} daily, ×√52 weekly).",
        "Sharpe: the average return a year over that volatility; no T-bill is subtracted (futures need no funding).",
        "Max drawdown: the largest fall of the compounded line from a previous peak.",
        "Gross of trading and roll costs: a factor to compare funds with, not a tradable track record.",
    ]


INSTRUMENTS_NOTE = ("Current CME specification, checked {date}; tick sizes have changed over the history of some contracts. "
                    "Nothing on this page is computed from them.")


def instruments() -> dict:
    """172(4): the 12 futures named: CME's contract name, exchange, sector, multiplier with its unit, the current outright
    tick and its dollar value, from futures_calendar.json's CONTRACTS (each checked against CME's specification page)."""
    rows = []
    for k in FAMILIES:
        c = fc.contract(k)
        rows.append({"family": k, "name": c["name"], "exchange": c["exchange"], "sector": SECTOR_OF[k],
                     "multiplier": str(c["multiplier"]), "unit": c["unit"], "tick": c["tick"],
                     "tick_value_usd": c["tick_value_usd"], "tick_source": c["tick_source"],
                     "tick_checked": c["tick_checked"]})
    dates = sorted({r["tick_checked"] for r in rows})
    return {"rows": rows, "note": INSTRUMENTS_NOTE.format(date=", ".join(dates)),
            "source": "CME Group contract specifications pages (cmegroup.com/markets/…/contractSpecs), read on "
                      + ", ".join(dates)}


def monitor(base: Path | None = None) -> dict:
    series = load(base)
    fams = [family_state(k, series[k], base) for k in FAMILIES if k in series]
    data = read(base)
    summary = None
    if data and data["dates"]:
        summary = {"first_date": data.get("start") or data["dates"][0], "last_date": data["dates"][-1],
                   "rows": sum(1 for v in data["tsmom"] if v is not None), "computed_utc": data["meta"]["computed_utc"],
                   "start": data.get("start"), "start_rule": data.get("start_rule"), "headline": HEADLINE_NOTE}
    return {"families": fams, "sectors": sector_rows(fams), "factor": summary, "parameters": params(),
            "notes": [STYLISED, HEADLINE_NOTE, NOT_AQR, FX_NOTE, SAMPLE_NOTE, ANN_NOTE], "sample": "default",
            "how_to_read": {"table": how_to_read_table(fams), "triggers": how_to_read_triggers(),
                            "chart": how_to_read_chart()},
            "trigger_headers": trigger_headers(), "chart_text": chart_texts(),
            "sector_cell": SECTOR_CELL, "sector_cell_title": SECTOR_CELL_TITLE, "instruments": instruments()}
