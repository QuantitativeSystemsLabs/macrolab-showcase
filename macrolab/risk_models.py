"""Decision 198(1): Portfolio Risk's risk models, one registry.

| key     | model                       | factors                                                                 |
|---------|-----------------------------|-------------------------------------------------------------------------|
| macro   | Macro (futures)             | Equity, Δ real yield, Δ breakeven, Δ 2s10s slope, Dollar, Oil, Gold      |
| ff3     | Fama–French 3               | Mkt−RF, SMB, HML (the 3-factor file)                                     |
| carhart | Carhart 4                   | Mkt−RF, SMB, HML (the 3-factor file), Mom                               |
| ff5     | Fama–French 5               | Mkt−RF, SMB, HML, RMW, CMA (the 5-factor file)                          |
| ff5mom  | Fama–French 5 + Mom         | the 5-factor file and Mom                                               |
| etf     | ETF style                   | the market (SPY excess return) and the ETF factor proxies (ETF_LEGS)    |
| sector  | Market + sector (restricted)| the market and the industry legs (ETF − SPY) of the stocks held         |

Macro is `factor_set`'s own seven factors and panel, unchanged; the default whenever the book holds no stock. The
default for a book holding any stock is Carhart 4. A model is active for a request through `factor_set.using(model)`;
`factor_set`'s constants (FACTORS, KEYS, BY_KEY, FACTOR_SERIES) then answer for it.

Every non-macro factor is a daily return series (decimal; the panel shows it in %), already an excess return or a
long-short spread: French's factors as published (divided by 100), the market SPY's return minus the per-day 3-month
T-bill (Section 5), each ETF or industry leg one ETF's daily return minus the other's (no T-bill subtracted).
"""

from __future__ import annotations

import functools
import json
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from . import series as sr

MACRO = "macro"
MODEL_KEYS = ("macro", "ff3", "carhart", "ff5", "ff5mom", "etf", "sector")
STOCK_DEFAULT = "carhart"                    # 198(1)(2): the default for a book holding any stock
NAMES = {"macro": "Macro (futures)", "ff3": "Fama–French 3 (FF3)", "carhart": "Carhart 4 (FF3 + Mom)",
         "ff5": "Fama–French 5 (FF5)", "ff5mom": "Fama–French 5 + Mom", "etf": "ETF style",
         "sector": "Market + sector (restricted)"}
OUT_OF_SCOPE = ("Out of scope: options and other non-linear instruments, currencies other than USD, and intraday "
                "data (register 13.71(4)).")
MARKET_KEY = "mkt"
# 198(1)(5): an instrument whose series is a factor's series maps onto it exactly: SPY onto the market (ETF style and
# Market + sector), whether held as an Equity Lab stock, an import or a series named SPY.
SPY_SERIES = {"SPY": MARKET_KEY, "spy": MARKET_KEY, "eq-spy": MARKET_KEY, "im-spy": MARKET_KEY}   # 202(4): "spy" built-in

_FF = {
    "mkt_rf": {"name": "Mkt−RF", "symbol": "MKT", "what": "the US stock market's return minus the one-month T-bill"},
    "smb": {"name": "SMB", "symbol": "SMB", "what": "small minus big: small-cap stocks minus large-cap stocks"},
    "hml": {"name": "HML", "symbol": "HML", "what": "high minus low: value stocks (high book-to-market) minus growth"},
    "rmw": {"name": "RMW", "symbol": "RMW", "what": "robust minus weak: high operating profitability minus low"},
    "cma": {"name": "CMA", "symbol": "CMA", "what": "conservative minus aggressive: low asset growth minus high"},
    "mom": {"name": "Mom", "symbol": "MOM", "what": "momentum: the past year's winners minus its losers"},
}
_FF_SETS = {"ff3": ("ff3", ["mkt_rf", "smb", "hml"], False), "carhart": ("ff3", ["mkt_rf", "smb", "hml"], True),
            "ff5": ("ff5", ["mkt_rf", "smb", "hml", "rmw", "cma"], False),
            "ff5mom": ("ff5", ["mkt_rf", "smb", "hml", "rmw", "cma"], True)}
# 198(1)(7): the stress presets per model (scenario sizes in %; editable on the page)
FF_PRESETS = {"mkt_rf": -10.0, "smb": -3.0, "hml": -3.0, "rmw": -2.0, "cma": -2.0, "mom": -5.0}
MARKET_PRESET = -10.0
ETF_PRESET = -3.0
SECTOR_PRESET = -5.0
FF_END = "Fama–French factors end {date}: this model is estimated to that date."
SECTOR_NOTE = ("Restricted: each stock is regressed on the market and its own industry leg only (its coefficient on "
               "every other leg is exactly 0, by construction); a stock with no industry, a future or any other series "
               "on the market alone.")
NO_INDUSTRY = "{key} has no industry: it loads on the market alone"
# 198(2): the nearest sector ETF for a sector name in an imported file's sector column (or the ETF's own ticker)
SECTOR_WORDS = (("semicon", "smh"), ("software", "igv"), ("tech", "xlk"), ("information", "xlk"), ("financ", "xlf"),
                ("bank", "xlf"), ("health", "xlv"), ("pharma", "xlv"), ("biotech", "xlv"), ("discretion", "xly"),
                ("staple", "xlp"), ("energy", "xle"), ("oil", "xle"), ("industr", "xli"), ("material", "xlb"),
                ("utilit", "xlu"), ("real estate", "xlre"), ("reit", "xlre"), ("communic", "xlc"), ("media", "xlc"),
                ("telecom", "xlc"))


@dataclass
class RiskModel:
    key: str
    name: str
    factors: tuple
    presets: dict
    method: dict
    page_default: tuple
    notes: list = field(default_factory=list)
    est_end: str | None = None
    missing: str | None = None
    held_industry: dict = field(default_factory=dict)     # sector model: instrument -> its industry leg (or None)

    @property
    def keys(self) -> tuple:
        return tuple(f["key"] for f in self.factors)

    @property
    def by_key(self) -> dict:
        return {f["key"]: f for f in self.factors}

    @property
    def factor_series(self) -> dict:
        if self.key == MACRO:
            return {f["series"]: f["key"] for f in self.factors if "series" in f}
        return dict(SPY_SERIES) if MARKET_KEY in self.keys else {}

    @property
    def is_macro(self) -> bool:
        return self.key == MACRO

    def series(self) -> dict[str, pd.Series]:
        """The model's factors as decimal daily return series (non-macro models)."""
        return _load(self.key, tuple(self.keys))

    def public(self) -> dict:
        return {"key": self.key, "name": self.name, "factors": [dict(f) for f in self.factors],
                "presets": self.presets, "method": self.method, "page_default": list(self.page_default),
                "notes": self.notes, "est_end": self.est_end, "missing": self.missing}


def _factors_dir() -> Path:
    return sr.FACTORS_DIR


def _ff_factor(k: str, file: str) -> dict:
    f = _FF[k]
    src = {"ff3": "the 3-factor daily file", "ff5": "the 5-factor (2×3) daily file", "ffmom": "the momentum daily file"}
    return {"key": k, "name": f["name"], "symbol": f["symbol"], "unit": "% return", "kind": "price",
            "source": f"Kenneth R. French's Data Library, {src[file]}"}


def _ff_model(key: str) -> RiskModel:
    from . import french
    file, cols, mom = _FF_SETS[key]
    factors = [_ff_factor(c, file) for c in cols] + ([_ff_factor("mom", "ffmom")] if mom else [])
    missing = None if french.available(_factors_dir()) else french.MISSING_TEXT
    end = None
    if not missing:
        df = french.load(f"{file}_daily", _factors_dir())
        end = df.index.max().date().isoformat() if df is not None and len(df) else None
        if mom:
            m = french.load("ffmom_daily", _factors_dir())
            if m is not None and len(m):
                end = min(end, m.index.max().date().isoformat()) if end else m.index.max().date().isoformat()
    method = {f["key"]: {"unit_words": "percent return", "series": f["source"],
                         "definition": f"{_FF[f['key']]['what']}; French's daily percent return divided by 100, shown "
                                       "in %; already an excess or long-short return (no T-bill subtracted); weekly: "
                                       "compounded Saturday to Friday"} for f in factors}
    return RiskModel(key, NAMES[key], tuple(factors), {f["key"]: FF_PRESETS[f["key"]] for f in factors}, method,
                     tuple(f["key"] for f in factors), [FF_END.format(date=end)] if end else [], end, missing)


def _market_factor() -> dict:
    return {"key": MARKET_KEY, "name": "Market (SPY)", "symbol": "MKT", "unit": "% return", "kind": "price",
            "series": "SPY", "source": "SPY's daily total return (Yahoo adjusted close) minus the 3-month T-bill (DTB3)"}


def _leg_factor(fid: str) -> dict:
    from . import factors as fx
    f = fx.FACTORS[fid]
    return {"key": fid, "name": f.name, "symbol": f.source_id.replace("-", "−"), "unit": "% return", "kind": "price",
            "source": f.description}


def _etf_model() -> RiskModel:
    from . import factors as fx
    factors = [_market_factor()] + [_leg_factor(fid) for fid in fx.ETF_LEGS]
    missing = None if fx.etf_available(_factors_dir()) else fx.ETF_MISSING
    presets = {f["key"]: (MARKET_PRESET if f["key"] == MARKET_KEY else ETF_PRESET) for f in factors}
    method = {f["key"]: {"unit_words": "percent return", "series": f["source"],
                         "definition": ("SPY's daily return minus the per-day 3-month T-bill (Section 5), in %"
                                        if f["key"] == MARKET_KEY else
                                        "one ETF's daily total return minus the other's (no T-bill subtracted), in %")
                         + "; weekly: compounded Saturday to Friday"} for f in factors}
    return RiskModel("etf", NAMES["etf"], tuple(factors), presets, method, tuple(f["key"] for f in factors), [],
                     None, missing)


def industry_of(key: str) -> str | None:
    """198(1)(4): a stock's industry leg id ("ind_xlk"): the Equity Lab library's industry for an Equity Lab stock, the
    import's sector column mapped to the nearest sector ETF for an imported stock; None otherwise."""
    from . import factors as fx
    if key.startswith(sr.EQUITY_PREFIX):
        from . import equities
        t = equities.norm_ticker(key[len(sr.EQUITY_PREFIX):].replace("-", "."))
        try:
            e = equities.load_library()["stocks"].get(t) or {}
        except Exception:                                    # noqa: BLE001 - no library on this machine
            e = {}
        return fx.industry_id(e.get("industry"))
    if key.startswith(sr.IMPORT_PREFIX):
        from . import imports
        p = imports.series_dir() / f"{key}.json"
        if not p.exists():
            return None
        rec = json.loads(p.read_text(encoding="utf-8"))
        if rec.get("type") != "stock":
            return None
        return sector_etf(rec.get("sector"))
    return None


def sector_etf(sector: str | None) -> str | None:
    """A sector name (or an ETF ticker) -> the nearest industry leg id, or None."""
    from . import factors as fx
    if not sector:
        return None
    s = str(sector).strip().lower()
    if fx.industry_id(s):
        return fx.industry_id(s)
    for word, etf in SECTOR_WORDS:
        if word in s:
            return fx.industry_id(etf)
    return None


def _sector_model(held: list[str] | None, legs_asked=None) -> RiskModel:
    """The market and the industry legs of the held stocks, plus any leg the request's factor set names (an instrument
    examined on its own keeps the book's legs in the model; it still loads on its own leg only, 198(1)(4))."""
    from . import factors as fx
    held_ind = {k: industry_of(k) for k in (held or [])}
    wanted = set(held_ind.values()) | set(legs_asked or ())
    legs = [fid for fid in fx.INDUSTRY_LEGS if fid in wanted]
    factors = [_market_factor()] + [_leg_factor(fid) for fid in legs]
    need = {"spy"} | {fx.INDUSTRY_LEGS[fid][0] for fid in legs}
    miss = [t for t in sorted(need) if not fx.factor_path(t, _factors_dir()).exists()]
    missing = (fx.INDUSTRY_MISSING.format(t=", ".join(x.upper() for x in miss)) if miss else None)
    presets = {f["key"]: (MARKET_PRESET if f["key"] == MARKET_KEY else SECTOR_PRESET) for f in factors}
    method = {f["key"]: {"unit_words": "percent return", "series": f["source"],
                         "definition": ("SPY's daily return minus the per-day 3-month T-bill (Section 5), in %"
                                        if f["key"] == MARKET_KEY else
                                        "the sector ETF's daily total return minus SPY's (no T-bill subtracted), in %")
                         + "; weekly: compounded Saturday to Friday"} for f in factors}
    return RiskModel("sector", NAMES["sector"], tuple(factors), presets, method, tuple(f["key"] for f in factors),
                     [SECTOR_NOTE], None, missing, held_ind)


def get(key: str | None, held: list[str] | None = None, legs=None) -> RiskModel:
    """The model by key (None: macro). `held`: the instruments of the request (the sector model's legs); `legs`: the
    industry legs the request's factor set names (Market + sector only)."""
    from . import factor_set as fs
    key = key or MACRO
    if key not in MODEL_KEYS:
        raise ValueError(f"risk model must be one of {', '.join(MODEL_KEYS)}")
    if key == MACRO:
        return fs.MACRO_MODEL
    if key in _FF_SETS:
        return _ff_model(key)
    if key == "etf":
        return _etf_model()
    return _sector_model(held, legs)


def is_stock(key: str) -> bool:
    if key.startswith(sr.EQUITY_PREFIX):
        return True
    if key.startswith(sr.IMPORT_PREFIX):
        from . import imports
        p = imports.series_dir() / f"{key}.json"
        return p.exists() and json.loads(p.read_text(encoding="utf-8")).get("type") in ("stock", "etf")
    return False


def default_for(keys) -> str:
    """198(1)(1)-(2): Macro whenever the book holds no stock; Carhart 4 when it holds any."""
    return STOCK_DEFAULT if any(is_stock(k) for k in (keys or [])) else MACRO


def listing(held: list[str] | None = None) -> list[dict]:
    """Every model with its availability (a missing model is listed with its sentence, never an error)."""
    out = []
    for k in MODEL_KEYS:
        m = get(k, held)
        out.append({"key": k, "name": m.name, "missing": m.missing, "factors": [f["key"] for f in m.factors],
                    "est_end": m.est_end})
    return out


# ---------------------------------------------------------------------------
# The factor series (decimal daily returns), cached by the files' modification times
# ---------------------------------------------------------------------------

def _mtimes(paths) -> tuple:
    return tuple((str(p), p.stat().st_mtime if p.exists() else None) for p in paths)


def _load(model_key: str, keys: tuple) -> dict[str, pd.Series]:
    from . import factors as fx
    from . import french
    d = _factors_dir()
    if model_key in _FF_SETS:
        file, _, mom = _FF_SETS[model_key]
        paths = [d / f"{file}_daily.csv"] + ([d / "ffmom_daily.csv"] if mom else [])
    else:
        tickers = {"spy"} | {t for k in keys if k != MARKET_KEY
                             for t in (fx.ETF_LEGS.get(k) or fx.INDUSTRY_LEGS[k])}
        paths = [fx.factor_path(t, d) for t in sorted(tickers)] + [fx.factor_path("dtb3", d)]
    return dict(_load_cached(model_key, keys, _mtimes(paths)))


@functools.lru_cache(maxsize=32)
def _load_cached(model_key: str, keys: tuple, _stamp: tuple) -> tuple:
    from . import factors as fx
    from . import french
    d = _factors_dir()
    out = {}
    if model_key in _FF_SETS:
        file, cols, mom = _FF_SETS[model_key]
        df = french.load(f"{file}_daily", d)
        for c in cols:
            out[c] = df[c].astype(float).dropna().rename(c)
        if mom:
            m = french.load("ffmom_daily", d)
            out["mom"] = m["mom"].astype(float).dropna().rename("mom")
        return tuple((k, out[k]) for k in keys)

    def ret(t):
        f = fx.load_factor(t, d)
        return f["return"].astype(float).dropna()
    spy = ret("spy")
    for k in keys:
        if k == MARKET_KEY:
            rf = fx.risk_free_for(list(spy.index), "daily", d)
            out[k] = (spy - pd.Series(rf, index=spy.index)).dropna().rename(k)
        else:
            a, b = fx.ETF_LEGS.get(k) or fx.INDUSTRY_LEGS[k]
            ra, rb = ret(a), ret(b) if b != "spy" else spy
            out[k] = (ra - rb.reindex(ra.index)).dropna().rename(k)
    return tuple((k, out[k]) for k in keys)
