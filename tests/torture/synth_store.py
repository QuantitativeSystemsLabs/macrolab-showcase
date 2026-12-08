"""Decision 212: a synthetic MacroLab store for the torture suite, in a temporary folder, never the live data/.

Every file is invented, seeded with NumPy (no new dependency), in the formats MacroLab reads: Lab 1's factor files and
benchmark series, Fama–French's daily files, the futures families and DXY, the US nominal and real curves (the Macro
model's rate factors), the 3-month T-bill, the industry and ETF-proxy legs, the Equity Lab's stocks (with their bars
and library) and imported manager series. `build(folder, n_stocks, n_funds, years)` writes it and returns its paths;
`server_env(folder)` is the environment a server needs to read it and write only inside it.
"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

END = "2026-11-27"
FUTURES = {"ES": (6000.0, "equity", 1.0), "NQ": (21000.0, "equity", 1.4), "CL": (70.0, "oil", 1.0),
           "GC": (4000.0, "gold", 1.0), "6E": (1.15, "dollar", -0.9), "6B": (1.30, "dollar", -0.7),
           "ZT": (104.0, "rates", 0.2), "ZF": (107.0, "rates", 0.45), "ZN": (112.5, "rates", 0.65),
           "TN": (114.0, "rates", 0.8), "ZB": (118.0, "rates", 1.1), "UB": (124.0, "rates", 1.4)}
LEGS = ("qqq", "iwm", "iwd", "iwf", "mtum", "qual", "usmv", "smh", "gld", "uso", "uup")
INDUSTRY = ("xlk", "xlf", "xlv", "xly", "xlp", "xle", "xli", "xlb", "xlu", "xlre", "xlc", "smh", "igv")
BENCH = {"spy": ("State Street SPDR S&P 500 ETF Trust", 1.0), "qqq": ("Invesco QQQ Trust", 1.2),
         "iwm": ("iShares Russell 2000 ETF", 1.1), "agg": ("iShares Core U.S. Aggregate Bond ETF", 0.05),
         "efa": ("iShares MSCI EAFE ETF", 0.85)}


def _csv(path: Path, df: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, lineterminator="\n", float_format="%.10g")


def _price_factor(path: Path, days, r) -> None:
    px = 100 * np.cumprod(1 + r)
    ret = np.concatenate([[np.nan], px[1:] / px[:-1] - 1])
    _csv(path, pd.DataFrame({"date": [d.date().isoformat() for d in days], "adj_close": px, "return": ret}))


def _level_factor(path: Path, days, level, unit: str, scale: float) -> None:
    ch = np.concatenate([[np.nan], np.diff(level) * scale])
    _csv(path, pd.DataFrame({"date": [d.date().isoformat() for d in days], f"level_{unit}": level.round(4),
                             f"change_{'bp' if unit == 'pct' else 'pts'}": ch, "filled": 0}))


def _series(path: Path, slug: str, name: str, days, r, vehicle: str, provenance: str, **extra) -> None:
    j = {"slug": slug, "name": name, "track": "daily", "frequency": "daily", "vehicle": vehicle,
         "returns_basis": extra.pop("returns_basis", "net_of_fees"), "currency": "USD",
         "share_class": extra.pop("share_class", "n/a"), "source": "synthetic (decision 212's torture suite)",
         "provenance": provenance, "retrieved_utc": f"{END}T22:00:00Z", "notes": "Synthetic data for the torture suite.",
         "returns": [{"date": d.date().isoformat(), "r": round(float(x), 10)} for d, x in zip(days, r)], **extra}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(j), encoding="utf-8")


def _family(base: Path, key: str, days, r, price: float) -> None:
    dates = [(days[0] - pd.Timedelta(days=3)).date().isoformat()] + [d.date().isoformat() for d in days]
    raw = list(price * np.cumprod(np.concatenate([[1.0], 1 + r])))
    j = {"dates": dates, "returns": [float(x) for x in r], "raw": raw,
         "report": {"method": "additive", "rolls": 0, "guard_flags": [], "skipped_months": [], "non_positive_prices": []}}
    base.mkdir(parents=True, exist_ok=True)
    (base / f"{key}.json").write_text(json.dumps(j), encoding="utf-8")


def build(folder: Path, n_stocks: int = 20, n_funds: int = 5, years: int = 4, seed: int = 212) -> dict:
    """Write the synthetic store under `folder` (data/ and the import store). Returns its paths and the stock tickers."""
    folder = Path(folder)
    data = folder / "data"
    rng = np.random.default_rng(seed)
    days = pd.bdate_range(end=END, periods=years * 252)
    n = len(days)
    m = rng.normal(0.0003, 0.011, n)                                       # the market
    drv = {"equity": m, "oil": rng.normal(0, 0.02, n), "gold": rng.normal(0, 0.009, n),
           "dollar": rng.normal(0, 0.004, n), "rates": rng.normal(0, 0.003, n)}
    # Lab 1: the T-bill, the market, the ETF and industry legs, the FRED levels
    _csv(data / "factors" / "dtb3.csv", pd.DataFrame({"date": [d.date().isoformat() for d in days], "discount_pct": 4.0}))
    _price_factor(data / "factors" / "spy.csv", days, m)
    for k in LEGS + INDUSTRY:
        _price_factor(data / "factors" / f"{k}.csv", days, rng.uniform(0.6, 1.3) * m + rng.normal(0, 0.006, n))
    real = 2 + np.cumsum(rng.normal(0, 0.03, n))
    be = 2.2 + np.cumsum(rng.normal(0, 0.015, n))
    two = 4 + np.cumsum(rng.normal(0, 0.03, n))
    ten = real + be
    for k, lv in (("dfii10", real), ("t10yie", be), ("dgs2", two), ("dgs10", ten)):
        _level_factor(data / "factors" / f"{k}.csv", days, lv, "pct", 100)
    _level_factor(data / "factors" / "vixcls.csv", days, 18 + np.cumsum(rng.normal(0, 0.3, n)).clip(-8, 30), "pts", 1)
    # Fama–French's daily files (decimal returns)
    rf = np.full(n, 0.00016)
    ff = {"mkt_rf": m - rf, "smb": rng.normal(0, 0.005, n), "hml": rng.normal(0, 0.005, n),
          "rmw": rng.normal(0, 0.003, n), "cma": rng.normal(0, 0.003, n), "mom": rng.normal(0, 0.007, n)}
    ds = [d.date().isoformat() for d in days]
    _csv(data / "factors" / "ff3_daily.csv", pd.DataFrame({"date": ds, **{k: ff[k] for k in ("mkt_rf", "smb", "hml")}, "rf": rf}))
    _csv(data / "factors" / "ff5_daily.csv", pd.DataFrame({"date": ds, **{k: ff[k] for k in ("mkt_rf", "smb", "hml", "rmw", "cma")}, "rf": rf}))
    _csv(data / "factors" / "ffmom_daily.csv", pd.DataFrame({"date": ds, "mom": ff["mom"]}))
    for name, cols in (("ff3", ("mkt_rf", "smb", "hml", "rf")), ("ff5", ("mkt_rf", "smb", "hml", "rmw", "cma", "rf")),
                       ("ffmom", ("mom",))):
        d = pd.DataFrame({c: (rf if c == "rf" else ff[c]) for c in cols}, index=days)
        mo = (1 + d).groupby(d.index.to_period("M")).prod() - 1
        mo.insert(0, "date", [str(p) for p in mo.index])
        _csv(data / "factors" / f"{name}_monthly.csv", mo.reset_index(drop=True))
    # Lab 2: the US nominal and real curves (the Macro model's rate factors)
    curve = pd.DataFrame({"date": ds, "3M": (two - 0.3).round(4), "6M": (two - 0.2).round(4), "1Y": (two - 0.1).round(4),
                          "2Y": two.round(4), "5Y": ((two + ten) / 2).round(4), "10Y": ten.round(4), "30Y": (ten + 0.3).round(4)})
    _csv(data / "curves" / "us.csv", curve)
    _csv(data / "curves" / "us_real.csv", pd.DataFrame({"date": ds, "5Y": (real - 0.2).round(4), "10Y": real.round(4),
                                                         "30Y": (real + 0.2).round(4)}))
    for code, frame in (("us", curve), ("us_real", None)):
        csv = pd.read_csv(data / "curves" / f"{code}.csv")
        cols = [c for c in csv.columns if c != "date"]
        meta = {"name": f"Synthetic {code} curve", "country": "us", "units": "percent", "type": "par",
                "source": "synthetic", "convention_as_stated": "synthetic", "retrieved_utc": f"{END}T22:00:00Z",
                "rows": len(csv), "first_date": ds[0], "last_date": ds[-1],
                "tenors": [{"label": c, "years": float(c[:-1]) / (12 if c.endswith("M") else 1)} for c in cols],
                "tenor_first_valid": {c: ds[0] for c in cols}, "missing_cells": 0}
        (data / "curves" / f"{code}.meta.json").write_text(json.dumps(meta), encoding="utf-8")
    # Lab 3: the futures families and DXY
    for k, (px, f, b) in FUTURES.items():
        _family(data / "futures", k, days, b * drv[f] + rng.normal(0, 0.002, n), px)
    _family(data / "futures", "DXY", days, drv["dollar"], 100.0)
    # Lab 1: the benchmark series
    for slug, (name, b) in BENCH.items():
        _series(data / "series" / f"{slug}.json", slug, name, days[1:], (b * m + rng.normal(0, 0.003, n))[1:], "etf",
                "public_daily", share_class="n/a (ETF)")
    # The Equity Lab: stocks with staggered starts, their bars and the library
    eq = data / "equities"
    eq.mkdir(parents=True, exist_ok=True)
    stocks, lib = [], {}
    for i in range(n_stocks):
        t = f"S{i:04d}"
        start = int(rng.integers(0, int(n * 0.7))) if i else 0
        ind = INDUSTRY[i % len(INDUSTRY)]
        r = rng.uniform(0.5, 1.6) * m[start:] + rng.normal(0, 0.012, n - start)
        slug = f"eq-{t.lower()}"
        _series(eq / f"{slug}.json", slug, f"Synthetic stock {i}", days[start + 1:], r[1:], "stock", "yahoo_equity",
                returns_basis="gross_of_fees", share_class="n/a (stock)")
        px = 50 * np.cumprod(1 + r)
        _csv(eq / f"{slug}.bars.csv", pd.DataFrame({"date": [d.date().isoformat() for d in days[start:]], "close": px,
                                                    "volume": rng.integers(100_000, 5_000_000, n - start)}))
        lib[t] = {"ticker": t, "exchange": "NYSE", "name": f"Synthetic stock {i}", "source": "yahoo", "basis": "total",
                  "industry": ind, "tags": ["synthetic"], "added": END}
        stocks.append(t)
    (data / "equities_library.json").write_text(json.dumps({"version": 1, "stocks": lib}, indent=1), encoding="utf-8")
    # Imported manager series (the import store)
    imp = folder / "imports"
    os.environ["MACROLAB_IMPORT_DIR"] = str(imp)
    try:
        from macrolab import imports as im
        for i in range(n_funds):
            r = rng.uniform(-0.2, 0.6) * m + rng.normal(0.0002, 0.006, n)
            body = "date,return\n" + "".join(f"{d.date().isoformat()},{x:.8f}\n" for d, x in zip(days, r))
            im.confirm(body.encode(), f"fund{i}.csv", {"type": "manager", "name": f"Synthetic fund {i}", "id": f"fund{i}",
                                                       "input": "return", "unit": "decimal"})
    finally:
        os.environ.pop("MACROLAB_IMPORT_DIR", None)
    return {"data": data, "imports": imp, "stocks": stocks, "funds": [f"im-fund{i}" for i in range(n_funds)],
            "days": days}


def server_env(folder: Path) -> dict:
    """The environment a server needs to read the synthetic store and write only inside the folder."""
    folder = Path(folder)
    return {**os.environ, "MACROLAB_DATA_DIR": str(folder / "data"), "MACROLAB_IMPORT_DIR": str(folder / "imports"),
            "MACROLAB_PORTFOLIO_DIR": str(folder / "portfolio"), "MACROLAB_LISTS_DIR": str(folder / "lists"),
            "MACROLAB_FUTURES_STAGING": str(folder / "staging"), "MACROLAB_TRADINGVIEW_INBOX": str(folder / "tvinbox"),
            "MACROLAB_ACTUALS_WATCH": "off", "MACROLAB_PERSONAL_PAGES": "0", "MACROLAB_RAW_DIR": str(folder / "raw"),
            # no refresh and no outbound request: the routes that would reach the internet answer 403 (app.py)
            "MACROLAB_OFFLINE": "1"}
