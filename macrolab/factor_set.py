"""Lab 3, L3-2a: the factor set and its panel (decision 119(3); blueprint v1.1 L3-2).

| key        | name         | unit      | source                                                                  |
|------------|--------------|-----------|-------------------------------------------------------------------------|
| equity     | Equity       | % return  | ES (the futures import)                                                 |
| real_yield | Real yield   | Δ bp      | Lab 2: US par real 10-year (Treasury), through curves_real               |
| breakeven  | Breakeven    | Δ bp      | Lab 2: US 10-year par breakeven (nominal par − real par), curves_real   |
| slope      | 2s10s slope  | Δ bp      | Lab 2: US 2s10s (10-year − 2-year par), through curves_slopes            |
| dollar     | Dollar       | % return  | DXY                                                                     |
| oil        | Oil          | % return  | CL (the futures import)                                                 |
| gold       | Gold         | % return  | GC (the futures import)                                                 |

The nominal 10-year level is left out: it is the sum of the real yield and the breakeven (114(1)(b)).

    p = panel(window=252, freq="daily", exclude_cl=True, ranges=[], extra={"NQ": nq_returns})

- Rates factors are read through Lab 2's loaders only (the Lab boundary rule). Δ bp = the change of the stored par yield
  (or slope) between consecutive panel dates × 100; a missing level on either date makes that change missing (no fill).
- Price factors and the `extra` series (decimal daily returns) are shown in % (× 100).
- The window (a number of trading days), the frequency and the exclusions are the page's (116(2)–(3)): the exclusions
  apply before the panel; the window's start is the window-th last date of the price series' trading calendar.
- Weekly (decision 149(3)-(4), `return_panel.weekly_panel`): each series aggregated on its own days, Saturday to
  Friday: price returns compounded, Δ factors summed (the change from the previous week's last level to this week's);
  then the weeks aligned (a week missing in any series dropped); a week the window covers only in part at either end is
  dropped and named.
- A date missing in any factor or `extra` series is dropped, and the count is reported.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from . import curves_real as cr
from . import curves_slopes as cs
from . import return_panel as rp
from . import risk

FACTORS = (
    {"key": "equity", "name": "Equity", "symbol": "EQ", "unit": "% return", "kind": "price", "series": "ES",
     "source": "ES (futures import; back-adjusted, settlement as close)"},
    {"key": "real_yield", "name": "Δ Real yield", "symbol": "\\Delta RY", "unit": "Δ bp", "kind": "bp",
     "source": "Lab 2: US par real 10-year (Treasury Daily Par Real Yield Curve Rates)"},
    {"key": "breakeven", "name": "Δ Breakeven", "symbol": "\\Delta BE", "unit": "Δ bp", "kind": "bp",
     "source": "Lab 2: US 10-year par breakeven (nominal par − real par; par-yield breakeven, not zero-coupon)"},
    {"key": "slope", "name": "Δ 2s10s slope", "symbol": "\\Delta SL", "unit": "Δ bp", "kind": "bp",
     "source": "Lab 2: US 2s10s (10-year − 2-year Treasury par yield)"},
    {"key": "dollar", "name": "Dollar", "symbol": "USD", "unit": "% return", "kind": "price", "series": "DXY",
     "source": "DXY (TradingView's series of the ICE US Dollar Index)"},
    {"key": "oil", "name": "Oil", "symbol": "OIL", "unit": "% return", "kind": "price", "series": "CL",
     "source": "CL (futures import; back-adjusted, settlement as close)"},
    {"key": "gold", "name": "Gold", "symbol": "GOLD", "unit": "% return", "kind": "price", "series": "GC",
     "source": "GC (futures import; back-adjusted, settlement as close)"},
)
KEYS = tuple(f["key"] for f in FACTORS)
# 145(2): the /factors page's default model is Equity alone (the page always passes `fs`); `use=None`
# still means all seven for API callers and tests.
PAGE_DEFAULT = ("equity",)
# 127 A5: how each factor is built, for the page's "How the factors are built" drawer (one source of truth: the page
# reads these through /api/factors/series; nothing is typed again in the page).
_PRICE_DEF = ("daily return of the back-adjusted series: Δadj / (unadjusted − Δadj) (decision 124(1)), in %; weekly: "
              "compounded Friday to Friday")
_RATE_DEF = ("change of the stored level between consecutive panel dates × 100, in basis points; no fill; weekly: "
             "Friday to Friday")
METHOD = {
    "equity": {"unit_words": "percent return", "series": "ES (E-mini S&P 500 futures, continuous)",
               "definition": _PRICE_DEF},
    "real_yield": {"unit_words": "change in basis points", "series": "US 10-year par real yield (Treasury)",
                   "definition": _RATE_DEF},
    "breakeven": {"unit_words": "change in basis points",
                  "series": "US 10-year par breakeven: nominal par yield minus real par yield (Treasury)",
                  "definition": _RATE_DEF},
    "slope": {"unit_words": "change in basis points",
              "series": "US 2s10s: 10-year minus 2-year Treasury par yield", "definition": _RATE_DEF},
    "dollar": {"unit_words": "percent return", "series": "DXY (ICE US Dollar Index, TradingView's series)",
               "definition": "daily return of the index close, in %; weekly: compounded Friday to Friday"},
    "oil": {"unit_words": "percent return", "series": "CL (WTI crude oil futures, continuous)", "definition": _PRICE_DEF},
    "gold": {"unit_words": "percent return", "series": "GC (gold futures, continuous)", "definition": _PRICE_DEF},
}
RATES_CLOSE = "about 15:30 (Treasury's par curve inputs)"


def close_ny(key: str) -> str:
    """The factor's close time in New York (114(1)(d)): the futures settlement times of the import, or the curve's."""
    from .futures_import import SETTLEMENT_NY
    f = BY_KEY[key]
    if "series" in f:
        t = SETTLEMENT_NY.get(f["series"])
        word = "session end on TradingView" if f["series"] == "DXY" else "settlement"
        return f"{t.strftime('%H:%M')}, approximate ({word})" if t else "not stated"
    return RATES_CLOSE


def methodology() -> list[dict]:
    """One row per factor: name, unit in words, source series, definition, close time (New York). The page adds the
    panel's window and N."""
    return [{"key": f["key"], "name": f["name"], "unit": f["unit"], **METHOD[f["key"]], "source": f["source"],
             "close_ny": close_ny(f["key"])} for f in FACTORS]
# 120(1): the instruments whose series is a factor's series (taken from FACTORS, not typed twice): ES -> equity,
# DXY -> dollar, CL -> oil, GC -> gold.
FACTOR_SERIES = {f["series"]: f["key"] for f in FACTORS if "series" in f}
BY_KEY = {f["key"]: f for f in FACTORS}
BP_NOTE = "Δ bp = the change of the stored par yield (percent) between consecutive panel dates × 100; no fill"


@dataclass
class FactorPanel:
    data: pd.DataFrame                         # the available factor columns (KEYS order) then the extras; display units
    frequency: str
    window: object                             # trading days (int) or a risk.Window
    start: dt.date | None
    dropped_dates: int
    excluded: list[str] = field(default_factory=list)
    exclusions: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    unavailable: list[dict] = field(default_factory=list)      # 132(4): factors whose series starts after the window
    late_extras: list[dict] = field(default_factory=list)      # extras (an instrument) starting after the window
    use: tuple[str, ...] = KEYS                                # 136(2): the chosen factors (KEYS order); a Model (138(6))

    @property
    def n(self) -> int:
        return len(self.data)

    @property
    def keys(self) -> list[str]:
        """The chosen factors (136) available for this window, in the factor set's order."""
        gone = {u["factor"] for u in self.unavailable}
        return [k for k in self.use if k not in gone]

    def echo(self) -> dict:
        w = risk.as_window(self.window)
        small = risk.small_sample(self.n, self.frequency)
        return {"window": w.days if not w.is_range else None, "window_label": w.label(),
                "from": w.start.isoformat() if w.is_range else None,
                "to": (w.end.isoformat() if w.end else None) if w.is_range else None,
                "frequency": self.frequency, "n": self.n,
                "start": self.data.index.min().date().isoformat() if self.n else None,
                "end": self.data.index.max().date().isoformat() if self.n else None,
                "dropped_dates": self.dropped_dates, "excluded_series": self.excluded, "exclusions": self.exclusions,
                "notes": self.notes, "small_sample": small, "warnings": small,
                "unavailable": self.unavailable, "available": self.keys,
                "factor_set": [{k: f[k] for k in ("key", "name", "symbol", "unit", "source")} for f in FACTORS],
                "factors_used": self.keys, "factors_chosen": list(self.use), "model_label": model_label(self.use),
                "rows": rows_of(self.use), "rows_label": ROWS_LABEL[rows_of(self.use)]}


# 138(6): the rows a factor subset runs on. "shared" (the default): the rows on which every factor available for the
# window has a value, then restricted to the chosen columns, so dropping a factor changes the model, not the sample.
# "all": every row on which the chosen factors (and the instrument) have a value (decision 136 A1's order).
ROWS = ("shared", "all")
ROWS_LABEL = {"shared": "shared by all factors", "all": "all available for the chosen factors"}
ALL_ROWS_SUFFIX = ", all available rows"


class Model(tuple):
    """The chosen factor keys (KEYS order) carrying the rows option (138(6)), so every function that takes the factor
    set takes its rows too. Equal to the plain tuple of its keys when rows is "shared" (the default)."""

    def __new__(cls, keys, rows: str = "shared"):
        if rows not in ROWS:
            raise ValueError(f"rows must be one of {', '.join(ROWS)}")
        m = super().__new__(cls, keys)
        m.rows = rows
        return m

    def __eq__(self, other):
        return tuple.__eq__(self, other) and rows_of(other) == self.rows

    def __ne__(self, other):
        return not self.__eq__(other)

    def __hash__(self):
        return tuple.__hash__(self) if self.rows == "shared" else hash((tuple(self), self.rows))

    def __repr__(self):
        return f"Model({tuple(self)!r}, rows={self.rows!r})"


def rows_of(use) -> str:
    return getattr(use, "rows", "shared")


def model_label(use) -> str:
    """136(2): "Model: all 7 factors" or "Model: k of 7 factors"; 138(6): ", all available rows" added when that
    option is on for a subset (with all seven the two options are identical)."""
    k = len(tuple(use))
    if k == len(KEYS):
        return f"Model: all {len(KEYS)} factors"
    return f"Model: {k} of {len(KEYS)} factors" + (ALL_ROWS_SUFFIX if rows_of(use) == "all" else "")


NO_FACTOR = "choose at least one factor for the model"


def normalise_use(use, rows: str | None = None) -> Model:
    """136(1): the chosen factor keys in KEYS order (None = all seven); an unknown key or an empty set is refused.
    138(6): `rows` ("shared" or "all"); None keeps the rows of a `Model` given, else "shared"."""
    rows = rows if rows is not None else rows_of(use)
    if use is None:
        return Model(KEYS, rows)
    if isinstance(use, str):
        use = [x for x in use.split(",") if x.strip()]
    chosen = {x.strip() for x in use}
    bad = sorted(chosen - set(KEYS))
    if bad:
        raise ValueError(f"unknown factor {', '.join(bad)} ({', '.join(KEYS)})")
    if not chosen:
        raise ValueError(NO_FACTOR)
    return Model((k for k in KEYS if k in chosen), rows)


NOT_IN_MODEL = "{name} is not in the model; add it to the factor set"


UNAVAILABLE = "{name}: not available for this window (series starts {date})"


def rate_levels(curves_dir: Path | None = None) -> dict[str, pd.Series]:
    """The three rates levels in percent, through Lab 2's loaders (the Lab boundary rule)."""
    kw = {"curves_dir": curves_dir} if curves_dir else {}
    be = cr.breakeven_frames("us", **kw)
    legs = cs.legs("us", "2s10s", **kw)
    return {"real_yield": be["real"]["10Y"].dropna(), "breakeven": be["value"]["10Y"].dropna(),
            "slope": (legs["long"] - legs["short"]).dropna()}


def _in_ranges(index: pd.DatetimeIndex, ranges, scope_keys: set[str]) -> np.ndarray:
    """Rows inside any exclusion range whose scope is 'all' or one of `scope_keys`."""
    mask = np.zeros(len(index), dtype=bool)
    for e in ranges:
        if e.scope == "all" or e.scope in scope_keys:
            mask |= (index >= pd.Timestamp(e.start)) & (index <= pd.Timestamp(e.end))
    return mask


def panel(window=risk.DEFAULT_WINDOW, freq: str = "daily", exclude_cl: bool = True, ranges=None,
          extra: dict[str, pd.Series] | None = None, base: Path | None = None,
          levels: dict[str, pd.Series] | None = None, use=None, rows: str | None = None) -> FactorPanel:
    """The seven factors (and any `extra` decimal daily return series) on one set of dates (119(3)). `window`: trading
    days or a risk.Window (132(4)). A factor whose series starts after the window's start is not available for that
    window: dropped from the panel and named (never allowed to shorten the window silently). `rows` (138(6)): "shared"
    (default) drops the missing dates across every available factor and the extras before restricting to `use`; "all"
    drops them across the chosen columns only."""
    if freq not in risk.FREQS:
        raise ValueError(f"frequency {freq!r} is not daily or weekly")
    w = risk.as_window(window)
    use = normalise_use(use, rows)               # 136(1); 138(6): the rows option travels with the factor set
    ranges = list(ranges or [])
    price_keys = {f["key"]: f["series"] for f in FACTORS if f["kind"] == "price"}
    raw = {}
    missing = []
    for key, s in price_keys.items():
        x = risk.load_series(s, base)
        if x is None:
            missing.append(s)
        else:
            raw[key] = x
    if missing:
        raise ValueError(f"factor series not imported: {', '.join(missing)} (run python -m macrolab.cli import-futures)")
    extra = dict(extra or {})
    # Exclusions before the panel (116(2)-(3)): ranges are keyed by series (ES, CL, …), so map the factors to theirs.
    by_series = {price_keys[k]: v for k, v in raw.items()}
    by_series.update(extra)
    cleaned, lines = risk.apply_exclusions(by_series, exclude_cl, ranges)
    prices = {k: cleaned[price_keys[k]] for k in price_keys}
    extras = {k: cleaned[k] for k in extra}
    cal = sorted(set().union(*[set(s.dropna().index) for s in prices.values()]))
    start, end = risk.window_bounds(w, cal)
    calendar = pd.DatetimeIndex(cal)
    lv = levels if levels is not None else rate_levels()
    # 132(4): each factor's first date from its stored series; after the window's start: not available, named.
    first = {k: raw[k].dropna().index.min().date() for k in raw}
    first.update({k: lv[k].dropna().index.min().date() for k in ("real_yield", "breakeven", "slope") if len(lv[k].dropna())})
    unavailable = [{"factor": k, "name": BY_KEY[k]["name"], "first_date": first[k].isoformat(),
                    "reason": UNAVAILABLE.format(name=BY_KEY[k]["name"], date=first[k].isoformat())}
                   for k in KEYS if start is not None and k in first and first[k] > start]
    gone_all = {u["factor"] for u in unavailable}          # 138(6): every factor not available for the window
    unavailable = [u for u in unavailable if u["factor"] in use]
    late = [{"key": k, "first_date": v.dropna().index.min().date().isoformat(),
             "reason": f"{k}: history starts {v.dropna().index.min().date().isoformat()}; excluded from this window"}
            for k, v in extra.items() if start is not None and len(v.dropna()) and v.dropna().index.min().date() > start]
    gone = {u["factor"] for u in unavailable}
    dropped_weeks, d_end, lagging, lead_weeks, first = [], None, [], [], None
    if freq == "daily":
        cols = {k: s.reindex(calendar) * 100 for k, s in prices.items()}
        for k in ("real_yield", "breakeven", "slope"):
            cols[k] = lv[k].reindex(calendar).diff() * 100          # Δ bp on the panel's dates, no fill
        for k, s in extras.items():
            cols[k] = s.reindex(calendar) * 100
        df = pd.DataFrame(cols)
        df = df[df.index >= pd.Timestamp(start)] if start else df
    else:
        # 142(1), amended by 147(c): D_end = the earliest last date (within the window's end) among the series that enter
        # the rows: shared rows, every factor available for the window and the extras; all rows, the chosen factors and
        # the extras. Every series (prices, extras, the rates levels) is read through D_end before the Friday grouping,
        # and only complete weeks are kept. Nothing is cut from any store.
        cal_dates = [d for d in calendar if end is None or d <= pd.Timestamp(end)]
        enter = ([k for k in KEYS if k not in gone_all] if use.rows == "shared" else [k for k in use if k not in gone])
        series_of = {**prices, **{k: lv[k] for k in ("real_yield", "breakeven", "slope")}}
        lasts = {BY_KEY[k]["name"]: rp.last_date(series_of[k], None, end) for k in enter}
        lasts.update({k: rp.last_date(s, None, end) for k, s in extras.items()})
        d_end, lagging = rp.end_date(lasts)
        if cal_dates and (d_end is None or d_end > cal_dates[-1].date()):
            d_end = cal_dates[-1].date()
        # 149(3)-(4): the one weekly aggregation (return_panel.weekly_panel) over the series that enter the rows: each on
        # its own days inside the window (prices and extras compounded; the rates' daily changes, each on the level's own
        # dates, summed: the change between consecutive week-end levels), then the weeks aligned; a partial leading week
        # and a trailing week not complete at D_end are left out and named.
        daily, how = {}, {}
        for k in [*enter, *extras]:
            if k in ("real_yield", "breakeven", "slope"):
                daily[k], how[k] = lv[k].dropna().diff(), "sum"
            else:
                daily[k] = prices[k] if k in prices else extras[k]
        first = start or (cal_dates[0].date() if cal_dates else None)
        df, lead_weeks, dropped_weeks = rp.weekly_panel(daily, how, first, d_end)
        df = df * 100
    if end is not None:
        df = df[df.index <= pd.Timestamp(end)]
    # "all" ranges also cover the rates factors (the price series were cleaned above).
    if ranges:
        df = df[~_in_ranges(df.index, ranges, set())]
    chosen_cols = [*[k for k in use if k not in gone], *extras]
    if use.rows == "shared":
        # 138(6): the rows every available factor (and the extras) has, then the chosen columns
        df = df[[*[k for k in KEYS if k not in gone_all], *extras]]
    else:
        df = df[chosen_cols]
    full = df.dropna(how="any")
    dropped = int(len(df) - len(full))
    if freq == "daily" and not w.is_range and len(full) > w.days:
        full = full.iloc[-w.days:]
    full = full[chosen_cols]
    notes = [BP_NOTE] + ([rp.WEEKLY_NOTE] if freq == "weekly" else [])
    if freq == "weekly" and lead_weeks:
        notes.append(rp.lead_note(lead_weeks, first))
    if freq == "weekly" and dropped_weeks:
        notes.append(rp.incomplete_note(dropped_weeks, d_end, rp.pointer(dropped_weeks[-1]), lagging))
    return FactorPanel(full, freq, window, start, dropped, [], lines, notes, unavailable, late, use)
