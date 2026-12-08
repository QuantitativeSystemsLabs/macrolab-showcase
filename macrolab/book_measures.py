"""Decision 198(2)-(3): any usable daily series in Portfolio Risk's book, and the equity book's measures.

    resolve(code)          a row's code -> the series key it names (a futures contract, DXY, an Equity Lab stock, an
                           import), or None
    returns(key)           a holding's daily total returns (decimal): the futures store, the Equity Lab, an import
    close_tz(key)          the series' closing time zone, from its record
    last_close(key)        the last stored close and its date (the Equity Lab's bars sidecar, or an import's), or None
                           for a series that holds returns only
    measures(...)          long, short, gross and net; beta-adjusted net; sector gross and net; concentration; days to
                           liquidate

Equity Lab stocks are New York closes; imports carry their own closing time zone. Futures notionals are priced by the
contract table (decision 119(9)); an imported futures series by contracts × its multiplier × its last close.
"""

from __future__ import annotations

import contextvars
import datetime as dt
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from . import futures_calendar as fc
from . import series as sr

NY_TZ = "America/New_York"
STALE_DAYS = 7                                   # equities.STALE_FILE_DAYS: a price older than this marks the row stale
BETA_ROWS = 252
BETA_MIN_ROWS = 60
ADV_ROWS = 63
DEFAULT_PARTICIPATION = 0.20
LIQ_DAYS = (1, 5, 10)
RETURNS_ONLY = "This series holds returns only, not prices: enter it in dollars (usd)."
WHOLE_SHARES = "{code}: shares must be a whole number (tick Fractional shares to allow a part of a share)"
NO_VOLUME = "no volume stored"
TOO_FEW = "too few rows"
UNCLASSIFIED = "Unclassified"
BLUME = "Blume-adjusted (0.67 β + 0.33)"
BETA_RULE = ("β: each holding's one-factor beta on SPY's excess return over its last 252 daily rows (same-day least "
             "squares with an intercept; the stock's return minus the 3-month T-bill, a futures return as it is); the "
             "same rule for every holding, whatever the risk model")

# 198(2)(2): a request's "Fractional shares" setting (the page's tick box), read by `exposure.hypothetical`.
FRACTIONAL: contextvars.ContextVar = contextvars.ContextVar("fractional_shares", default=False)


class BookError(ValueError):
    """A row the book cannot hold (HTTP 400)."""


# ---------------------------------------------------------------------------
# Which series a code names
# ---------------------------------------------------------------------------

def _equity_path(slug: str) -> Path:
    return Path(sr.EQUITIES_DIR) / f"{slug}.json"


def _import_record(slug: str) -> dict | None:
    from . import imports
    p = imports.series_dir() / f"{slug}.json"
    return json.loads(p.read_text(encoding="utf-8")) if slug.startswith(sr.IMPORT_PREFIX) and p.exists() else None


def resolve(code: str) -> str | None:
    """A row's code -> a series key: a futures family (micro codes through it) or DXY, an Equity Lab stock (eq-<t>, or
    its ticker), an import (im-<id>, or its identifier); None when nothing matches."""
    raw = (code or "").strip()
    up = raw.upper()
    if up == "DXY" or up in fc.ROOTS:
        return up
    if up in fc.MICRO:
        return fc.family(up)
    low = raw.lower()
    if low.startswith(sr.EQUITY_PREFIX) and _equity_path(low).exists():
        return low
    if low.startswith(sr.IMPORT_PREFIX) and _import_record(low) is not None:
        return low
    eq = sr.EQUITY_PREFIX + low.replace(".", "-")
    if _equity_path(eq).exists():
        return eq
    im = sr.IMPORT_PREFIX + low.replace(".", "-")
    if _import_record(im) is not None:
        return im
    if is_builtin(low):                                         # 202(4): SPY, QQQ, … and the daily funds
        return low
    return None


_BUILTIN: dict = {"stamp": None, "keys": frozenset()}


def is_builtin(key: str) -> bool:
    """202(4): a Manager Attribution daily ETF or fund, or (203(5)) a saved daily portfolio: a returns series that
    Portfolio Risk takes as a usd row. The list is read again whenever a file in either folder changes."""
    from . import portfolio
    stamp = ()
    for folder in (Path(sr.SERIES_DIR), portfolio.saved_dir()):
        if folder.is_dir():
            stamp += tuple(sorted((str(p), p.stat().st_mtime) for p in folder.glob("*.json")))
    if _BUILTIN["stamp"] != stamp:
        from . import usable
        _BUILTIN["keys"] = frozenset(u["key"] for u in usable._lab1(False) + usable._portfolios()
                                     if "risk" in u["labs"])
        _BUILTIN["stamp"] = stamp
    return key in _BUILTIN["keys"]


def kind_of(key: str) -> str:
    if key in fc.ROOTS:
        return "futures"
    if key == "DXY":
        return "index"
    if key.startswith(sr.EQUITY_PREFIX):
        return "stock"
    rec = _import_record(key)
    return (rec or {}).get("type") or "other"


def label_of(key: str) -> str:
    if key.startswith(sr.EQUITY_PREFIX):
        return key[len(sr.EQUITY_PREFIX):].upper()
    if key.startswith(sr.IMPORT_PREFIX):
        return key[len(sr.IMPORT_PREFIX):]
    return key


# ---------------------------------------------------------------------------
# Returns, closing time zone, last close, volume
# ---------------------------------------------------------------------------

def returns(key: str) -> pd.Series | None:
    """A non-futures holding's daily total returns (decimal); None when not stored. Not daily: refused, naming it."""
    if not key.startswith((sr.EQUITY_PREFIX, sr.IMPORT_PREFIX)) and is_builtin(key):
        s = sr.load(key)
        rets = s["returns"]
        return pd.Series([x["r"] for x in rets], index=pd.to_datetime([x["date"] for x in rets]), name=key,
                         dtype=float)
    if key.startswith(sr.EQUITY_PREFIX):
        p = _equity_path(key)
        if not p.exists():
            return None
        from .filememo import parsed

        def build(path):
            rets = json.loads(path.read_text(encoding="utf-8"))["returns"]
            return pd.Series([x["r"] for x in rets], index=pd.to_datetime([x["date"] for x in rets], format="ISO8601"),
                             name=key, dtype=float)
        return parsed(p, build)                           # decision 212: parsed once per change of the file
    rec = _import_record(key)
    if rec is None:
        return None
    if rec["frequency"] != "daily":
        raise BookError(f"{label_of(key)}: a {rec['frequency']} series; Portfolio Risk uses daily series only")
    return pd.Series(rec["returns"], index=pd.to_datetime(rec["dates"]), name=key, dtype=float)


def close_tz(key: str) -> str:
    from . import risk
    if key in risk.CLOSE_TZ:
        return risk.CLOSE_TZ[key]
    if key.startswith(sr.EQUITY_PREFIX):
        return NY_TZ
    rec = _import_record(key)
    return (rec or {}).get("close_tz") or NY_TZ


def _bars(key: str) -> pd.DataFrame | None:
    if key.startswith(sr.EQUITY_PREFIX):
        p = Path(sr.EQUITIES_DIR) / f"{key}.bars.csv"
    elif key.startswith(sr.IMPORT_PREFIX):
        from . import imports
        p = imports.series_dir() / f"{key}.bars.csv"
    else:
        return None
    if not p.exists():
        return None
    from .filememo import parsed
    b = parsed(p, lambda path: pd.read_csv(path, index_col=0, parse_dates=True,          # decision 212: once per
                                           date_format="ISO8601"))                        # change; dates are ISO
    return b if not b.empty else None


def last_close(key: str) -> tuple[float, str] | None:
    """The last stored close and its date: the bars sidecar, or an import's prices; None for returns only."""
    b = _bars(key)
    if b is not None and "close" in b:
        c = b["close"].dropna()
        if len(c):
            return float(c.iloc[-1]), f"{c.index[-1]:%Y-%m-%d}"
    rec = _import_record(key)
    if rec and rec.get("input") == "price" and rec.get("last_close") is not None:
        return float(rec["last_close"]), rec["dates"][-1]
    return None


def adv_usd(key: str) -> float | None:
    """ADV$: the median of close × volume over the last 63 rows with volume; None without volume."""
    b = _bars(key)
    if b is None or "volume" not in b:
        return None
    tail = b.dropna(subset=["close", "volume"])
    tail = tail[tail["volume"] > 0].tail(ADV_ROWS)
    if tail.empty:
        return None
    return float(np.median(tail["close"].to_numpy(float) * tail["volume"].to_numpy(float)))


def stale(date: str, today: dt.date | None = None) -> bool:
    today = today or dt.date.today()
    return (today - dt.date.fromisoformat(date)).days > STALE_DAYS


# ---------------------------------------------------------------------------
# Sector and beta
# ---------------------------------------------------------------------------

def sector_of(key: str) -> str:
    """Stocks by the Equity Lab's industry or the import's sector column; futures by exposure.GROSS_FAMILY; else
    Unclassified."""
    from . import exposure as ex
    if key in ex.GROSS_FAMILY:
        return ex.GROSS_FAMILY[key]
    if key.startswith(sr.EQUITY_PREFIX):
        from . import equities
        t = equities.norm_ticker(key[len(sr.EQUITY_PREFIX):].replace("-", "."))
        try:
            ind = (equities.load_library()["stocks"].get(t) or {}).get("industry")
        except Exception:                                    # noqa: BLE001 - no library on this machine
            ind = None
        return _industry_name(ind) if ind else UNCLASSIFIED
    rec = _import_record(key)
    if rec and rec.get("sector"):
        return str(rec["sector"]).strip()
    return UNCLASSIFIED


def _industry_name(etf: str) -> str:
    from . import factors as fx
    f = fx.FACTORS.get(str(etf).lower())
    return f.name if f is not None else str(etf).upper()


def _spy_excess() -> pd.Series | None:
    from . import factors as fx
    try:
        spy = fx.load_factor("spy")["return"].dropna()
    except (FileNotFoundError, KeyError):
        return None
    rf = fx.risk_free_for(list(spy.index), "daily")
    return spy - np.asarray(rf, float)


def _excess(key: str, r: pd.Series) -> pd.Series:
    if key in fc.ROOTS:
        return r                                             # futures returns are already excess returns
    if key.startswith(sr.IMPORT_PREFIX) and ((_import_record(key) or {}).get("type") == "futures"):
        return r
    from . import factors as fx
    return r - np.asarray(fx.risk_free_for(list(r.index), "daily"), float)


def market_beta(key: str, spy_x: pd.Series | None = None) -> dict:
    """{"beta", "rows", "first", "last"}: the holding's excess return on SPY's over its last 252 rows; "too few rows"
    below 60."""
    from . import risk
    r = risk.load_series(key)
    spy_x = spy_x if spy_x is not None else _spy_excess()
    if r is None or spy_x is None:
        return {"beta": None, "rows": 0, "reason": "no returns stored" if r is None else "SPY not stored"}
    y = _excess(key, r.dropna())
    df = pd.concat({"y": y, "x": spy_x}, axis=1, sort=True).dropna().tail(BETA_ROWS)
    n = int(len(df))
    if n < BETA_MIN_ROWS:
        return {"beta": None, "rows": n, "reason": TOO_FEW}
    x = df["x"].to_numpy(float)
    yy = df["y"].to_numpy(float)
    xc = x - x.mean()
    b = float(xc @ (yy - yy.mean()) / (xc @ xc))
    return {"beta": b, "rows": n, "first": f"{df.index[0]:%Y-%m-%d}", "last": f"{df.index[-1]:%Y-%m-%d}"}


# ---------------------------------------------------------------------------
# The measures (198(3))
# ---------------------------------------------------------------------------

def measures(notionals: dict[str, float], account: float | None = None, blume: bool = False,
             participation: float = DEFAULT_PARTICIPATION, betas: dict | None = None,
             advs: dict | None = None) -> dict:
    """The book's long, short, gross and net exposure, beta-adjusted net, sector gross and net, concentration and days
    to liquidate; USD first, % of the account value when one is entered. `betas` and `advs` may be supplied (tests)."""
    if not (0 < participation <= 1):
        raise BookError("the participation rate must be above 0% and at most 100%")
    pct = (lambda x: x / account if account else None)
    n = {k: float(v) for k, v in notionals.items()}
    long_ = sum(v for v in n.values() if v > 0)
    short = sum(v for v in n.values() if v < 0)
    gross = sum(abs(v) for v in n.values())
    net = long_ + short
    expo = {"long_usd": long_, "short_usd": short, "gross_usd": gross, "net_usd": net,
            "long": pct(long_), "short": pct(short), "gross": pct(gross), "net": pct(net)}
    # beta-adjusted net
    spy_x = None if betas is not None else _spy_excess()
    rows, left_out, badj = [], [], 0.0
    for k, v in n.items():
        mb = (betas[k] if betas is not None else market_beta(k, spy_x))
        raw = mb.get("beta")
        used = None if raw is None else (0.67 * raw + 0.33 if blume else raw)
        row = {"key": k, "label": label_of(k), "notional_usd": v, "beta_raw": raw, "beta": used,
               "rows": mb.get("rows"), "reason": mb.get("reason")}
        if used is None:
            left_out.append({"key": k, "label": label_of(k), "reason": mb.get("reason") or TOO_FEW})
        else:
            row["beta_usd"] = v * used
            badj += v * used
        rows.append(row)
    beta_block = {"rows": rows, "beta_adjusted_net_usd": badj, "beta_adjusted_net": pct(badj), "left_out": left_out,
                  "basis": BLUME if blume else "raw", "rule": BETA_RULE}
    # sectors
    sect: dict[str, dict] = {}
    for k, v in n.items():
        s = sector_of(k)
        d = sect.setdefault(s, {"sector": s, "gross_usd": 0.0, "net_usd": 0.0, "keys": []})
        d["gross_usd"] += abs(v)
        d["net_usd"] += v
        d["keys"].append(label_of(k))
    sectors = sorted(sect.values(), key=lambda d: (-d["gross_usd"], d["sector"]))
    for d in sectors:
        d["gross"], d["net"] = pct(d["gross_usd"]), pct(d["net_usd"])
        d["gross_share"] = d["gross_usd"] / gross if gross else None
    # concentration
    sized = sorted(((abs(v), k) for k, v in n.items()), reverse=True)
    conc = {"top10_share": (sum(a for a, _ in sized[:10]) / gross) if gross else None,
            "largest_share": (sized[0][0] / gross) if gross and sized else None,
            "largest": label_of(sized[0][1]) if sized else None, "positions": len(sized)}
    # days to liquidate
    liq_rows, no_vol = [], []
    for k, v in n.items():
        adv = advs[k] if advs is not None else adv_usd(k)
        if not adv:
            no_vol.append({"key": k, "label": label_of(k), "reason": NO_VOLUME})
            liq_rows.append({"key": k, "label": label_of(k), "notional_usd": v, "adv_usd": None, "days": None,
                             "reason": NO_VOLUME})
            continue
        liq_rows.append({"key": k, "label": label_of(k), "notional_usd": v, "adv_usd": adv,
                         "days": abs(v) / (participation * adv)})
    with_vol = [r for r in liq_rows if r["days"] is not None]
    g_vol = sum(abs(r["notional_usd"]) for r in with_vol)
    within = {str(d): (sum(min(abs(r["notional_usd"]), d * participation * r["adv_usd"]) for r in with_vol) / g_vol
                       if g_vol else None) for d in LIQ_DAYS}
    slow = max(with_vol, key=lambda r: r["days"]) if with_vol else None
    liq = {"participation": participation, "rows": liq_rows, "slowest": slow and {"label": slow["label"],
           "days": slow["days"]}, "share_within": within, "no_volume": no_vol, "adv_rows": ADV_ROWS}
    return {"exposure": expo, "beta": beta_block, "sectors": sectors, "concentration": conc, "liquidity": liq,
            "account_usd": account}


def is_finite(x) -> bool:
    return x is not None and math.isfinite(x)
