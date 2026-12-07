"""Lab 3, L3-1: a hypothetical book's risk, VaR and expected shortfall (decisions 113(3)(b)-(c), 114, 115, 116; blueprint
v1.1 §3 L3-1).

- The book is the hypothetical book (rows typed on the page; `exposure.hypothetical`): AI Systems register 13.58 removed
  RiskVector's state file as a source, so Lab 3 runs on hypothetical and entered books only.
- Returns come from Anvith's imported futures (`data/futures/<ROOT>.json`, futures_import) through `return_panel`.
- Exclusions apply before the panel is built:
  - the CL switch of 116(2), on by default;
  - the user's date ranges of 116(3).
- The window is a number of trading days (presets 30, 60, 252, 756), daily or weekly. Series whose history starts after
  the window's start are excluded (114(2)(g)); a held one blocks the book's risk.
- Σ is the sample covariance (denominator N − 1).
- σ_p = √(w′Σw), annualised × √252 (daily) or × √52 (weekly).
- Euler contributions RC_i = w_i (Σw)_i / σ_p sum exactly to σ_p.
- VaR and expected shortfall (114(2)(d)), from losses L_t = −r_p,t with r_p,t = Σ w_i r_i,t (today's weights applied to
  past returns):
  - historical: VaR_α = L_(⌈αN⌉), the ⌈αN⌉-th smallest loss; ES_α = the mean of the losses ≥ VaR_α, with that tail
    count;
  - parametric (normal, mean taken as 0): VaR_α = z_α σ_p; ES_α = σ_p φ(z_α) / (1 − α);
  - 10-day = 1-day × √10, labelled "√10-scaled (assumes independent, identically distributed daily returns)"
    (115(1)(a)); weekly frequency gives 1-week figures and no 10-day.
- USD first (decision 118(3)): with n the signed notionals in USD per family, σ_$ = √(n′Σn), the Euler contributions
  and VaR / ES are computed in dollars and need no account value; percentages divide by the hypothetical account value
  when one is entered.
"""

from __future__ import annotations

import datetime as dt
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from scipy.stats import norm

from . import futures_calendar as fc
from . import futures_import as fi
from . import return_panel as rp

# 142(2): the weekly-rows note points to the export line when the dropped week is the export that is due (the store is
# read where the Lab 3 panels read it; FUTURES_DIR looked up at call time).
rp._POINTER["fn"] = lambda friday: fi.export_pointer(friday, FUTURES_DIR)
from .series import PROJECT_ROOT

NY = ZoneInfo("America/New_York")
FUTURES_DIR = fi.OUT_DIR
# 151(7)(d), (g): which book a section runs on, named everywhere; the empty states say what to do.
BOOK_HYP = "Hypothetical book"
NO_BOOK = "No book: tick 'Use a hypothetical book' above, or enter positions."     # register 13.58 (decouple brief)
HYP_DENOM_LABEL = "% of hypothetical account value"
VAR_IMPORTED = ("VaR and expected shortfall are computed for the futures families and DXY only; this book holds an "
                "imported instrument ({keys})")
RISK_IMPORTED = ("Book volatility is computed for the futures families and DXY only; this book holds an imported "
                 "instrument ({keys})")


def active_book(hyp_rows: int = 0) -> dict:
    """151(7)(d) as amended by register 13.58: the hypothetical book when its box is ticked and it has rows (the page
    sends its rows only then); else none, with NO_BOOK's sentence."""
    if hyp_rows:
        return {"kind": "hypothetical", "label": BOOK_HYP, "rows": hyp_rows}
    return {"kind": "none", "label": "", "rows": 0, "empty": NO_BOOK}


WINDOW_PRESETS = (30, 60, 252, 756)
DEFAULT_WINDOW = 252
FREQS = ("daily", "weekly")
PERIODS = {"daily": 252, "weekly": 52}
ALPHAS = (0.95, 0.99)
CL_EXCLUSION = {"key": "cl-2020-04", "series": "CL", "start": "2020-04-20", "end": "2020-04-21",
                "label": "Exclude CL 20–21 Apr 2020 (May contract expiry, negative settlement)"}
CL_INCLUDED_LABEL = ("includes CL 20–21 Apr 2020 (May contract expiry, negative settlement): the 20 Apr return is "
                     "−305.97% (the May contract), the 21 Apr return −43.37% (the roll day: the June contract's own "
                     "move, decision 124(1))")
SQRT10_LABEL = "√10-scaled (assumes independent, identically distributed daily returns)"
HIST_NOTE = "today's weights applied to past returns"
ESTIMATE_NOTE = "scenario-free estimate, not a forecast"
FLAG_LABEL = "held into first position day (pre-2009)"                 # 116(1)
ZERO_GAP_LABEL = "roll not detectable (zero gap); returns unaffected"   # 116(4)
DXY_LABEL = "reconstructed before March 1973 (TradingView back-calculation)"   # 116(6)
DXY_BASE_DATE = dt.date(1973, 3, 1)
CLOSE_TZ = {"ES": "America/Chicago", "NQ": "America/Chicago", "CL": "America/New_York", "GC": "America/New_York",
            "6E": "America/Chicago", "6B": "America/Chicago", "ZT": "America/Chicago", "ZF": "America/Chicago",
            "ZN": "America/Chicago", "TN": "America/Chicago", "ZB": "America/Chicago", "UB": "America/Chicago",
            "DXY": "America/New_York"}


def today_ny() -> dt.date:
    """Today in New York: the Data section's export age (decision 166(A): tests freeze it)."""
    return dt.datetime.now(NY).date()


# ---------------------------------------------------------------------------
# Returns (A2)
# ---------------------------------------------------------------------------

def load_series(key: str, base: Path | None = None) -> pd.Series | None:
    """A family's (or DXY's) daily returns from the import (git-ignored); None when not imported. Undefined returns
    (null) stay NaN."""
    p = Path(base or FUTURES_DIR) / f"{key}.json"
    if not p.exists():
        return None
    j = json.loads(p.read_text(encoding="utf-8"))
    vals = [np.nan if x is None else x for x in j["returns"]]
    return pd.Series(vals, index=pd.to_datetime(j["dates"][1:]), name=key, dtype=float)


def data_report(base: Path | None = None, today: dt.date | None = None) -> list[dict]:
    """Per family and DXY: last date, method, rolls, labelled flags and zero-gap months. The age of the store is judged
    by the weekly export status (142(2), `futures_import.export_status`), which replaces 116(7)'s 8-day flag."""
    today = today or today_ny()
    out = []
    for key in list(fc.ROOTS) + ["DXY"]:
        p = Path(base or FUTURES_DIR) / f"{key}.json"
        if not p.exists():
            out.append({"key": key, "imported": False})
            continue
        j = json.loads(p.read_text(encoding="utf-8"))
        last = dt.date.fromisoformat(j["dates"][-1])
        row = {"key": key, "imported": True, "first_date": j["dates"][0], "last_date": last.isoformat(),
               "age_days": (today - last).days}
        if key == "DXY":
            row["label"] = DXY_LABEL if dt.date.fromisoformat(j["dates"][0]) < DXY_BASE_DATE else ""
        else:
            r = j["report"]
            row.update({"method": r["method"], "rolls": r["rolls"],
                        "flags": [{**f, "label": FLAG_LABEL} for f in r["guard_flags"]],
                        "zero_gap_rolls": [{"month": m, "label": ZERO_GAP_LABEL} for m in r["skipped_months"]],
                        "non_positive_prices": r.get("non_positive_prices", [])})
        out.append(row)
    return out


@dataclass
class Exclusion:
    start: dt.date
    end: dt.date
    scope: str                    # a family key, "DXY", or "all"
    label: str

    def text(self) -> str:
        return f"{self.start.isoformat()} to {self.end.isoformat()} ({self.scope}): {self.label}"


def parse_exclusion(s: str) -> Exclusion:
    """'YYYY-MM-DD,YYYY-MM-DD,SCOPE,label' (the label may contain commas)."""
    parts = s.split(",", 3)
    if len(parts) < 3:
        raise ValueError(f"exclusion {s!r}: start,end,scope[,label]")
    a, b = dt.date.fromisoformat(parts[0].strip()), dt.date.fromisoformat(parts[1].strip())
    if b < a:
        raise ValueError(f"exclusion {s!r}: the end is before the start")
    scope = parts[2].strip()
    if scope != "all" and scope not in fc.ROOTS and scope != "DXY":
        raise ValueError(f"exclusion {s!r}: scope must be a family, DXY or all")
    return Exclusion(a, b, scope, parts[3].strip() if len(parts) > 3 and parts[3].strip() else "excluded range")


def apply_exclusions(series: dict[str, pd.Series], exclude_cl: bool, ranges: list[Exclusion]) -> tuple[dict, list[str]]:
    """Drop the excluded dates from each series in scope (before the panel); returns the series and the lines to show."""
    out, lines = {}, []
    rngs = list(ranges)
    if exclude_cl:
        rngs.insert(0, Exclusion(dt.date.fromisoformat(CL_EXCLUSION["start"]), dt.date.fromisoformat(CL_EXCLUSION["end"]),
                                 "CL", CL_EXCLUSION["label"]))
    for k, s in series.items():
        keep = pd.Series(True, index=s.index)
        for e in rngs:
            if e.scope in ("all", k):
                keep &= ~((s.index >= pd.Timestamp(e.start)) & (s.index <= pd.Timestamp(e.end)))
        out[k] = s[keep]
    lines = [f"excluded: {e.text()}" for e in rngs]
    if not exclude_cl and "CL" in series:
        lines.append(CL_INCLUDED_LABEL)
    return out, lines


@dataclass(frozen=True)
class Window:
    """Decision 132(4), D2: the one window every panel builder takes: the last `days` trading days (to `end`, else to the
    latest date), or the date range [start, end] inclusive (end empty: the latest common date). Returns are dated: the
    return on each date in the window is included, the first date's too (it uses the previous stored close, before the
    window: a return is never computed inside the window from two closes the window does not hold); no return dated
    before the window's start is used."""
    days: int | None = DEFAULT_WINDOW
    start: dt.date | None = None
    end: dt.date | None = None

    @property
    def is_range(self) -> bool:
        return self.start is not None

    def label(self) -> str:
        if self.is_range:
            return f"{self.start.isoformat()} to {self.end.isoformat() if self.end else 'the latest date'}"
        return f"{self.days} trading days"


def as_window(window) -> Window:
    """An int (trading days, the presets and "custom days") or a Window; validated."""
    w = Window(days=window) if isinstance(window, int) and not isinstance(window, bool) else window
    if not isinstance(w, Window):
        raise ValueError("the window must be a number of trading days or a date range")
    if w.is_range:
        if w.end is not None and w.end < w.start:
            raise ValueError("the window's end date is before its start date")
    elif not isinstance(w.days, int) or w.days < 2:
        raise ValueError("the window must be a number of trading days, at least 2")
    return w


def window_bounds(w: Window, calendar: list) -> tuple[dt.date | None, dt.date | None]:
    """(start, end) of a window on a trading calendar (sorted timestamps): a range as given (end defaulting to the last
    date); N days: the N-th last calendar date up to `end` (or the first date when the calendar is shorter)."""
    if not calendar:
        return (w.start, w.end) if w.is_range else (None, None)
    last = calendar[-1].date() if hasattr(calendar[-1], "date") else calendar[-1]
    if w.is_range:
        return w.start, (w.end or last)
    cal = [c for c in calendar if w.end is None or c <= pd.Timestamp(w.end)]
    if not cal:
        return None, w.end
    return (cal[-w.days].date() if len(cal) >= w.days else cal[0].date()), w.end


# Section 5's small-sample rule as it reads for daily data ("under 36 monthly or 60 daily observations", Section 4.3),
# beside every N; weekly data has no Section 5 threshold of its own, so only 114(2)(a)'s N < 2 × series applies there.
SMALL_DAILY = 60


def small_sample(n: int, freq: str, k: int | None = None, noun: str = "instruments") -> list[str]:
    """132(4), D4: the warnings shown beside N (never blocking); no new threshold."""
    out = []
    if k and n < 2 * k:
        out.append(f"Only {n} observations for {k} {noun} (fewer than 2 × {k}; Section 5)")
    if freq == "daily" and 0 < n < SMALL_DAILY:
        out.append(f"Only {n} daily observations (fewer than {SMALL_DAILY}; Section 5)")
    return out


def window_panel(keys: list[str], window=DEFAULT_WINDOW, freq: str = "daily", exclude_cl: bool = True,
                 ranges: list[Exclusion] | None = None, held: set[str] | None = None,
                 base: Path | None = None) -> tuple[rp.Panel, dict]:
    """The window's return panel for `keys`, with every setting echoed (A2). `window`: trading days or a Window."""
    if freq not in FREQS:
        raise ValueError(f"frequency {freq!r} is not daily or weekly")
    w = as_window(window)
    raw = {k: s for k in keys if (s := load_series(k, base)) is not None}
    missing = [k for k in keys if k not in raw]
    first = {k: s.index.min().date() for k, s in raw.items()}
    series, lines = apply_exclusions(raw, exclude_cl, ranges or [])
    # The window's start: the window-th last date of the trading calendar (the union of the series' dates).
    cal = sorted(set().union(*[set(s.index) for s in series.values()])) if series else []
    start, end = window_bounds(w, cal)
    panel = rp.build(series, frequency=freq, start=start, end=end, first_dates=first,
                     close_tz={k: CLOSE_TZ.get(k, "") for k in series}, held=held)
    df = panel.returns
    if freq == "daily" and not w.is_range and len(df) > w.days:
        df = df.iloc[-w.days:]
    panel.returns = df.dropna(how="any")
    k = panel.returns.shape[1]
    small = small_sample(panel.n, freq, k)
    warnings = list(small)
    if missing:
        warnings.append(f"not imported: {', '.join(missing)} (run python -m macrolab.cli import-futures)")
    echo = {"window": w.days if not w.is_range else None, "window_label": w.label(),
            "from": w.start.isoformat() if w.is_range else None,
            "to": (w.end.isoformat() if w.end else None) if w.is_range else None, "small_sample": small,
            "frequency": freq, "exclude_cl": exclude_cl, "start": start.isoformat() if start else None,
            "end": panel.returns.index.max().date().isoformat() if panel.n else None, "n": panel.n,
            "dropped_dates": panel.dropped_dates, "excluded_series": panel.excluded, "book_blocked": panel.book_blocked,
            "exclusions": lines, "warnings": warnings, "notes": panel.notes}
    return panel, echo


# ---------------------------------------------------------------------------
# Risk (A3) and VaR / expected shortfall (A4)
# ---------------------------------------------------------------------------

def covariance(returns: pd.DataFrame) -> np.ndarray:
    """The sample covariance, denominator N − 1."""
    return np.atleast_2d(np.cov(returns.to_numpy(float), rowvar=False, ddof=1))


def portfolio_risk(w: np.ndarray, cov: np.ndarray) -> tuple[float, np.ndarray]:
    """σ_p = √(w′Σw) per period and the Euler contributions RC_i = w_i (Σw)_i / σ_p (Σ RC_i = σ_p)."""
    sw = cov @ w
    var = float(w @ sw)
    sigma = math.sqrt(var) if var > 0 else 0.0
    rc = w * sw / sigma if sigma > 0 else np.zeros_like(w)
    return sigma, rc


def historical(losses: np.ndarray, alpha: float) -> dict:
    """VaR_α = the ⌈αN⌉-th smallest loss; ES_α = the mean of the losses ≥ VaR_α; the tail count."""
    L = np.sort(np.asarray(losses, float))
    n = len(L)
    if n == 0:
        return {"var": None, "es": None, "tail": 0, "rank": None, "n": 0}
    rank = math.ceil(alpha * n - 1e-12)
    var = float(L[rank - 1])
    tail = L[L >= var]
    return {"var": var, "es": float(tail.mean()), "tail": int(len(tail)), "rank": rank, "n": n}


def parametric(sigma: float, alpha: float) -> dict:
    """Normal, mean taken as 0: VaR_α = z_α σ; ES_α = σ φ(z_α) / (1 − α)."""
    z = float(norm.ppf(alpha))
    return {"var": z * sigma, "es": sigma * float(norm.pdf(z)) / (1 - alpha), "z": z,
            "es_factor": float(norm.pdf(z)) / (1 - alpha)}


THIN_TAIL = 5                    # 152(7): fewer tail observations than this mark a historical VaR and ES "thin tail"


def var_table(returns: pd.DataFrame, notionals_usd: dict[str, float], freq: str, denominator: float | None) -> dict:
    """VaR and ES in USD from the dollar P&L Σ n_i r_i,t (118(3)); percentages divide by the denominator."""
    keys = list(returns.columns)
    n = np.array([notionals_usd.get(k, 0.0) for k in keys])
    losses = -(returns.to_numpy(float) @ n)
    sigma, _ = portfolio_risk(n, covariance(returns)) if len(keys) and len(returns) > 1 else (0.0, None)
    horizon = "1-day" if freq == "daily" else "1-week"
    pct = (lambda x: None if x is None or not denominator else x / denominator)
    rows = []
    for a in ALPHAS:
        h, p = historical(losses, a), parametric(sigma, a)
        for method, vals, tail in (("historical", h, h["tail"]), ("parametric", p, None)):
            row = {"method": method, "alpha": a, "horizon": horizon, "var_usd": vals["var"], "es_usd": vals["es"],
                   "var": pct(vals["var"]), "es": pct(vals["es"]), "tail_count": tail,
                   # 152(7): a historical figure resting on fewer than THIN_TAIL tail observations is marked
                   "thin_tail": tail is not None and tail < THIN_TAIL, "tail_n": tail}
            if method == "historical":
                row["rank"] = h["rank"]
            rows.append(row)
            if freq == "daily" and vals["var"] is not None:
                s = math.sqrt(10)
                rows.append({**row, "horizon": "10-day", "var_usd": vals["var"] * s, "es_usd": vals["es"] * s,
                             "var": pct(vals["var"] * s), "es": pct(vals["es"] * s), "label": SQRT10_LABEL})
    return {"rows": rows, "n": int(len(losses)), "notes": [HIST_NOTE, ESTIMATE_NOTE,
            "parametric: normal, mean taken as 0", "historical VaR is the ⌈αN⌉-th smallest loss; expected shortfall the mean of "
            "the losses at or beyond it"]}


# ---------------------------------------------------------------------------
# The responses (A6), on the hypothetical book (register 13.58)
# ---------------------------------------------------------------------------

def _hyp_book(hyp_items: list[str] | None, hyp_account: float | None, base: Path | None):
    """The hypothetical rows, their USD notionals per family and the active-book block; None when no rows."""
    from . import exposure as ex
    rows = ex.parse_rows(hyp_items)
    if not rows:
        return None
    return rows, ex.hypothetical(rows, base), active_book(len(rows))


def book_response(window: int = DEFAULT_WINDOW, freq: str = "daily", exclude_cl: bool = True,
                  ranges: list[Exclusion] | None = None, base: Path | None = None,
                  hyp_items: list[str] | None = None, hyp_account: float | None = None) -> dict:
    """The Book and Risk sections on the hypothetical book: its rows with notionals and weights, leverage, and the
    book's volatility with the Euler contributions (USD first; % of the hypothetical account value when one is
    entered). No rows: no book, with NO_BOOK's sentence."""
    hb = _hyp_book(hyp_items, hyp_account, base)
    if hb is None:
        return {"book": None, "active": active_book(0), "message": NO_BOOK, "risk": None}
    _, h, active = hb
    fam = h["notionals_usd"]
    denom = float(hyp_account) if hyp_account else None
    pct = (lambda x: x / denom if denom else None)
    gross, net = sum(abs(v) for v in fam.values()), sum(fam.values())
    b = {"positions": h["rows"], "family_notionals_usd": fam,
         "family_weights": {k: pct(v) for k, v in fam.items()} if denom else {},
         "denominator_usd": denom, "denominator_label": HYP_DENOM_LABEL if denom else None,
         "gross_notional_usd": gross, "net_notional_usd": net,
         "gross_leverage": pct(gross), "net_leverage": pct(net), "label": h["label"]}
    keys = sorted(k for k in fam if k in CLOSE_TZ)
    imported = sorted(k for k in fam if k not in CLOSE_TZ)
    panel, echo = window_panel(keys, window, freq, exclude_cl, ranges, held=set(fam), base=base)
    risk, reason = None, None
    if imported:
        reason = RISK_IMPORTED.format(keys=", ".join(imported))
    elif panel.n > 1 and not panel.book_blocked:
        cols = list(panel.returns.columns)
        n = np.array([fam[k] for k in cols])
        sigma_usd, rc_usd = portfolio_risk(n, covariance(panel.returns))      # USD first (118(3))
        ann = math.sqrt(PERIODS[freq])
        risk = {"sigma_period_usd": sigma_usd, "sigma_annual_usd": sigma_usd * ann,
                "sigma_period": pct(sigma_usd), "sigma_annual": pct(sigma_usd * ann),
                "denominator_label": b["denominator_label"], "annualisation": f"× √{PERIODS[freq]} ({freq})",
                "contributions": [{"family": k, "notional_usd": float(n[i]),
                                   "weight": pct(float(n[i])), "rc_period_usd": float(rc_usd[i]),
                                   "rc_annual_usd": float(rc_usd[i]) * ann,
                                   "rc_period": pct(float(rc_usd[i])), "rc_annual": pct(float(rc_usd[i]) * ann),
                                   "rc_share": float(rc_usd[i] / sigma_usd) if sigma_usd else 0.0}
                                  for i, k in enumerate(cols)]}
    else:
        reason = panel.book_blocked or "too few observations"
    return {"book": b, "active": active, "settings": echo, "risk": risk, "reason": reason}


def var_response(window: int = DEFAULT_WINDOW, freq: str = "daily", exclude_cl: bool = True,
                 ranges: list[Exclusion] | None = None, base: Path | None = None,
                 hyp_items: list[str] | None = None, hyp_account: float | None = None) -> dict:
    """VaR and ES on the active book (151(7)(e)), the hypothetical book; no rows: no book (register 13.58)."""
    hb = _hyp_book(hyp_items, hyp_account, base)
    if hb is None:
        return {"var": None, "book": active_book(0), "reason": NO_BOOK}
    _, h, active = hb
    notionals = h["notionals_usd"]
    imported = sorted(k for k in notionals if k not in CLOSE_TZ)
    panel, echo = window_panel(sorted(k for k in notionals if k in CLOSE_TZ), window, freq, exclude_cl,
                               ranges, held=set(notionals), base=base)
    if imported or panel.n < 2 or panel.book_blocked:
        why = (VAR_IMPORTED.format(keys=", ".join(imported)) if imported else
               (panel.book_blocked or "too few observations"))
        return {"settings": echo, "var": None, "reason": why, "book": active}
    denom = float(hyp_account) if hyp_account else None
    t = var_table(panel.returns, notionals, freq, denom)
    t["denominator_label"] = HYP_DENOM_LABEL if denom else None
    return {"settings": echo, "var": t, "book": active, "notionals_usd": notionals}
