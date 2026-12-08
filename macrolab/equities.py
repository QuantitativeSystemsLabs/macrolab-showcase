"""Decision 191 (brief equity-lab): Lab 6, the Equity Lab (`/research/equities`).

Single US stocks with their own store and library:

- **Store** `data/equities/` (git-ignored, built on each machine): one Section 4.1 series file per stock, slug
  `eq-<ticker>` (lower case, "." -> "-"), vehicle `stock`, provenance `yahoo_equity` or `tradingview_export`; a sidecar
  `eq-<t>.bars.csv` (date, close, volume) holds the liquidity line's inputs (`series.save` writes only the required
  fields); `_beta_cache.json` keeps each stock's one-factor market beta over its last 252 rows, recomputed only when the
  stock's last date changes.
- **Library** `data/equities_library.json` (tracked in git; definitions only, never prices): per stock the ticker,
  exchange, name, source, basis, industry ETF, tags and date added. Only the page writes it; the inbox and the refresh
  write prices only.
- **The engine is the Fund Lab's**: `series.load` finds an `eq-` slug in the store (191(1.3)), so `regression.run`,
  `tearsheet` and `lab1_refresh` serve a stock unchanged; nothing here computes a regression or a statistic of its own
  except the median dollar volume (191(4.5)).

No performance column anywhere in the library (AI Systems register 13.65): no return, alpha, Sharpe ratio or drawdown.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pandas as pd

from . import series as sr
from . import stock_import as si

LIBRARY_NAME = "equities_library.json"
SOURCES = ("yahoo", "tradingview")
SOURCE_LABEL = {"yahoo": "Yahoo adjusted close", "tradingview": "TradingView export"}
PROVENANCE = {"yahoo": "yahoo_equity", "tradingview": "tradingview_export"}
TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,14}$")
LIQUIDITY_ROWS = 63                       # 191(4.5): the median of close × volume over the last 63 rows only
BETA_ROWS = 252                           # 191(3.1): the one-factor market beta over the last 252 rows
STALE_FILE_DAYS = 7                       # a file stock is stale when its last date is older than 7 calendar days
COLUMNS = ("ticker", "name", "exchange", "industry", "tags", "source", "basis", "first", "last", "rows", "stale",
           "beta")
# 191(3.3): never a performance column; a test asserts the library's columns against this list
FORBIDDEN_COLUMNS = ("return", "alpha", "sharpe", "drawdown", "cagr", "volatility")
UPLOAD_MAX = 5 * 1024 * 1024
COMMIT_LINE = "Library changed on this machine: commit data/equities_library.json"
COMMIT_COMMAND = 'git add data/equities_library.json; git commit -m "Equity Lab library"; git push'
PULL_PENDING = "not in the library on this machine (pull pending)"
NOT_STORED = "not stored on this machine"
NOT_STORED_YAHOO = "not stored on this machine (fetched at the next refresh)"
NOT_STORED_FILE = "not stored on this machine (waits for the inbox)"
IMPORTED = "imported on the Import data page"             # decision 197(3): an imported daily stock


# Yahoo's exchange codes, named as TradingView and import-stock name the US listings (decision 187(4))
YAHOO_EXCHANGE = {"NMS": "NASDAQ", "NGM": "NASDAQ", "NCM": "NASDAQ", "NAS": "NASDAQ", "NYQ": "NYSE", "NYS": "NYSE",
                  "ASE": "AMEX", "PCX": "NYSEARCA", "BTS": "BATS"}


class EquityError(ValueError):
    """A request the Equity Lab refuses; the message names the reason."""


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

def store_dir() -> Path:
    return Path(sr.EQUITIES_DIR)


def library_path() -> Path:
    return Path(sr.DATA_DIR) / LIBRARY_NAME


def norm_ticker(ticker: str) -> str:
    t = str(ticker or "").strip().upper()
    if not TICKER_RE.match(t):
        raise EquityError(f"{ticker!r} is not a ticker (letters, digits, '.' or '-')")
    return t


def slug_for(ticker: str) -> str:
    """eq-<ticker>, lower case, "." -> "-" (BRK.B -> eq-brk-b)."""
    return sr.EQUITY_PREFIX + norm_ticker(ticker).lower().replace(".", "-")


def bars_path(slug: str, folder: Path | None = None) -> Path:
    return Path(folder or store_dir()) / f"{slug}.bars.csv"


# ---------------------------------------------------------------------------
# The library file (tracked; written only by the page's actions)
# ---------------------------------------------------------------------------

def load_library(path: Path | None = None) -> dict:
    p = Path(path or library_path())
    if not p.exists():
        return {"version": 1, "stocks": {}}
    lib = json.loads(p.read_text(encoding="utf-8"))
    lib.setdefault("stocks", {})
    return lib


def library_bytes(lib: dict) -> bytes:
    stocks = {t: {k: lib["stocks"][t][k] for k in sorted(lib["stocks"][t])} for t in sorted(lib["stocks"])}
    return (json.dumps({"version": 1, "stocks": stocks}, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def save_library(lib: dict, path: Path | None = None) -> Path:
    p = Path(path or library_path())
    p.parent.mkdir(parents=True, exist_ok=True)
    data = library_bytes(lib)
    if not p.exists() or p.read_bytes() != data:
        tmp = p.with_suffix(".json.tmp")
        tmp.write_bytes(data)
        tmp.replace(p)
    return p


def entry(ticker: str, exchange: str | None, name: str, source: str, basis: str, added: str,
          industry: str | None = None, tags: list[str] | None = None) -> dict:
    if source not in SOURCES:
        raise EquityError(f"source {source!r} must be yahoo or tradingview")
    return {"ticker": norm_ticker(ticker), "exchange": exchange, "name": name, "source": source, "basis": basis,
            "industry": industry, "tags": sorted(set(tags or [])), "added": added}


def library_changed(run_git: Callable | None = None) -> dict:
    """191(1.4): whether the library file differs from git's committed copy on this machine (then the page shows
    COMMIT_LINE with COMMIT_COMMAND)."""
    from . import net
    run = run_git or net.run_git
    try:
        # decision 194, Part 1: git is asked about the library file actually read (series.DATA_DIR), so a copy outside
        # the repository (MACROLAB_DATA_DIR, the demo snapshot) is not compared with the live file: git refuses, no line
        r = run(["status", "--porcelain", "--", str(library_path())], timeout=5)
        changed = r.returncode == 0 and bool((r.stdout or "").strip())
    except Exception:                                   # noqa: BLE001 - no git: no line
        changed = False
    return {"changed": changed, "line": COMMIT_LINE if changed else None,
            "command": COMMIT_COMMAND if changed else None}


# ---------------------------------------------------------------------------
# The store: series files and their sidecars
# ---------------------------------------------------------------------------

def bars_csv(dates: list, close: list, volume: list) -> bytes:
    lines = ["date,close,volume"]
    for d, c, v in zip(dates, close, volume):
        vv = "" if v is None or (isinstance(v, float) and not np.isfinite(v)) else f"{float(v):.10g}"
        lines.append(f"{pd.Timestamp(d):%Y-%m-%d},{float(c):.10g},{vv}")
    return ("\n".join(lines) + "\n").encode("utf-8")


def read_bars(slug: str, folder: Path | None = None) -> pd.DataFrame | None:
    p = bars_path(slug, folder)
    if not p.exists():
        return None
    return pd.read_csv(p, index_col=0, parse_dates=True)


def stored(folder: Path | None = None) -> list[str]:
    """The stocks' slugs in the store (series files only; sidecars and caches excluded)."""
    f = Path(folder or store_dir())
    return sorted(p.stem for p in f.glob(f"{sr.EQUITY_PREFIX}*.json")) if f.is_dir() else []


def series_bytes(s: dict) -> bytes:
    with __import__("tempfile").TemporaryDirectory(prefix="macrolab_eq_") as tmp:
        path, _ = sr.save(s, Path(tmp))
        return path.read_bytes().replace(b"\r\n", b"\n")


def write_stock(s: dict, bars: bytes, folder: Path | None = None) -> list[Path]:
    """The series file and its sidecar, byte-stable (unchanged files are not rewritten)."""
    from .update import write_files
    f = Path(folder or store_dir())
    f.mkdir(parents=True, exist_ok=True)
    return write_files([(f / f"{s['slug']}.json", series_bytes(s)), (bars_path(s["slug"], f), bars)])


def liquidity(slug: str, source: str | None, basis: str | None, folder: Path | None = None) -> dict | None:
    """191(4.5): the median of close × volume over the last 63 rows only, from the sidecar; for a TradingView export with
    dividend adjustment on, the line says the close is adjusted for dividends (dollar volume slightly understated)."""
    b = read_bars(slug, folder)
    if b is None or b.empty:
        return None
    tail = b.dropna(subset=["volume"]).tail(LIQUIDITY_ROWS)
    if tail.empty:
        return None
    med = float(np.median(tail["close"].to_numpy(float) * tail["volume"].to_numpy(float)))
    note = None
    if source == "tradingview" and (basis or "total") == "total":
        note = ("the exported close is adjusted for dividends (TradingView's dividend adjustment on), so dollar volume "
                "is slightly understated")
    elif source == "yahoo":
        note = "close adjusted for splits only (Yahoo, auto_adjust off)"
    return {"median_dollar_volume": med, "rows": int(len(tail)), "first": f"{tail.index[0]:%Y-%m-%d}",
            "last": f"{tail.index[-1]:%Y-%m-%d}", "note": note,
            "text": f"Median daily dollar volume (close × volume) over the last {len(tail)} rows"}


# ---------------------------------------------------------------------------
# By ticker (Yahoo)
# ---------------------------------------------------------------------------

@dataclass
class EquityHistory:
    ticker: str
    adj: pd.Series                       # adjusted close (splits and dividends): returns
    close: pd.Series                     # close adjusted for splits only (auto_adjust=False): liquidity
    volume: pd.Series
    currency: str | None = None
    long_name: str | None = None
    quote_type: str | None = None
    exchange: str | None = None
    extra: dict = field(default_factory=dict)


def _frame_history(ticker: str, df: pd.DataFrame, meta: dict | None = None) -> EquityHistory:
    from . import fetch_prices as fp
    meta = meta or {}
    if df is None or df.empty or "Adj Close" not in df or "Close" not in df:
        raise EquityError(f"{ticker}: no price history from Yahoo Finance")
    adj = fp.clean_closes(df["Adj Close"])
    close = fp.clean_closes(df["Close"])
    vol = pd.Series(df["Volume"], dtype=float).copy() if "Volume" in df else pd.Series(index=close.index, dtype=float)
    idx = pd.DatetimeIndex(vol.index)
    vol.index = (idx.tz_localize(None) if idx.tz is not None else idx).normalize()
    return EquityHistory(ticker, adj, close, vol.reindex(close.index), meta.get("currency"), meta.get("longName"),
                         meta.get("instrumentType"),
                         YAHOO_EXCHANGE.get(meta.get("exchangeName"), meta.get("exchangeName")))


def yahoo_one(ticker: str) -> EquityHistory:
    """One ticker's full history and Yahoo's metadata (quoteType, currency, long name, exchange)."""
    import yfinance as yf
    t = yf.Ticker(ticker)
    try:
        df = t.history(period="max", interval="1d", auto_adjust=False, actions=False, raise_errors=True)
    except Exception as exc:                            # noqa: BLE001 - every yfinance error means the same here
        raise EquityError(f"{ticker}: Yahoo Finance returned an error: {exc}") from None
    meta = getattr(t, "history_metadata", None) or {}
    return _frame_history(ticker, df, meta)


def yahoo_batch(tickers: list[str]) -> dict[str, EquityHistory]:
    """191(2.4): one yfinance multi-ticker download (auto_adjust off: Adj Close, Close and Volume); a ticker with no
    rows is left out of the answer (the caller names it)."""
    import yfinance as yf
    try:
        df = yf.download(tickers, period="max", interval="1d", auto_adjust=False, actions=False, group_by="ticker",
                         threads=False, progress=False)
    except Exception as exc:                            # noqa: BLE001
        raise EquityError(f"Yahoo Finance returned an error: {exc}") from None
    out = {}
    for t in tickers:
        try:
            sub = df[t] if isinstance(df.columns, pd.MultiIndex) else df
            out[t] = _frame_history(t, sub.dropna(how="all"))
        except (KeyError, EquityError, Exception):      # noqa: BLE001 - named by the caller as not fetched
            continue
    return out


def check_yahoo(h: EquityHistory) -> None:
    """191(2.1): accepted only with quoteType EQUITY and currency USD; refused naming the ticker and what Yahoo says."""
    if (h.quote_type or "").upper() != "EQUITY":
        raise EquityError(f"{h.ticker}: Yahoo says quoteType {h.quote_type or 'unknown'}, not EQUITY (stocks only)")
    if (h.currency or "") != "USD":
        raise EquityError(f"{h.ticker}: Yahoo says currency {h.currency or 'unknown'}, not USD")


def yahoo_series(h: EquityHistory, retrieved: str, now: pd.Timestamp | None = None,
                 name: str | None = None) -> tuple[dict, bytes]:
    """The series (returns from the adjusted close, as the benchmarks; the intraday rule drops an unsettled row) and
    the sidecar (the split-only close and volume)."""
    from . import fetch_prices as fp
    adj = fp.drop_in_progress_day(h.adj, now)
    close = h.close.reindex(adj.index)
    r = fp.closes_to_returns(adj)
    if r.empty:
        raise EquityError(f"{h.ticker}: fewer than two closes")
    t = norm_ticker(h.ticker)
    s = {
        "slug": slug_for(t), "name": name or h.long_name or t, "track": "daily", "frequency": "daily",
        "vehicle": "stock", "returns_basis": "gross_of_fees", "currency": "USD", "share_class": "n/a (stock)",
        "source": f"yfinance adjusted close of {t} (splits and dividends adjusted: total return)",
        "provenance": "yahoo_equity", "retrieved_utc": retrieved,
        "notes": (f"Stock {t} ({h.exchange or 'exchange not reported'}); total return from Yahoo's adjusted close; "
                  f"first close {adj.index[0]:%Y-%m-%d}, returns start the next trading day. Single stock: no fund fee. "
                  "Personal-use data, git-ignored (decision 191)."),
        "returns": [{"date": f"{d:%Y-%m-%d}", "r": round(float(v), 10)} for d, v in r.items()],
    }
    return s, bars_csv(list(adj.index), list(close.to_numpy(float)), list(h.volume.reindex(adj.index).to_numpy(float)))


def parse_tickers(text: str) -> list[str]:
    """One ticker or many, separated by commas or spaces; each normalised; duplicates once."""
    out = []
    for raw in re.split(r"[,\s]+", str(text or "").strip()):
        if raw:
            t = norm_ticker(raw)
            if t not in out:
                out.append(t)
    if not out:
        raise EquityError("type one ticker or more (commas or spaces between them)")
    return out


def preview_yahoo(tickers: list[str], fetch: Callable[[str], EquityHistory] = yahoo_one,
                  lib: dict | None = None) -> list[dict]:
    """191(2.1): each ticker fetched and checked; a preview (long name, exchange, first and last dates, rows) or the
    refusal; a ticker already in the library says so, naming both sources (191(2.3))."""
    lib = lib if lib is not None else load_library()
    out = []
    for t in tickers:
        try:
            h = fetch(t)
            check_yahoo(h)
        except EquityError as exc:
            out.append({"ticker": t, "ok": False, "reason": str(exc)})
            continue
        except Exception as exc:                        # noqa: BLE001 - a network or parse error, named
            out.append({"ticker": t, "ok": False, "reason": f"{t}: {exc}"})
            continue
        prev = lib["stocks"].get(t)
        out.append({"ticker": t, "ok": True, "name": h.long_name or t, "exchange": h.exchange,
                    "first": f"{h.adj.index[0]:%Y-%m-%d}", "last": f"{h.adj.index[-1]:%Y-%m-%d}",
                    "rows": int(len(h.adj)), "exists": prev is not None,
                    "replace_text": (replace_text(t, prev["source"], "yahoo") if prev else None),
                    "_history": h})
    return out


def replace_text(ticker: str, old: str, new: str) -> str:
    return (f"{ticker} is already in the library from the {SOURCE_LABEL[old]}; replace it with the "
            f"{SOURCE_LABEL[new]}? (one source per ticker)")


def add_yahoo(h: EquityHistory, now: dt.datetime | None = None, replace: bool = False,
              lib_path: Path | None = None, folder: Path | None = None) -> dict:
    """Confirmed: the stock written to the store and its library entry added (a ticker that exists is replaced only
    with `replace`)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    check_yahoo(h)
    t = norm_ticker(h.ticker)
    lib = load_library(lib_path)
    prev = lib["stocks"].get(t)
    if prev and not replace:
        raise EquityError(replace_text(t, prev["source"], "yahoo"))
    s, bars = yahoo_series(h, now.strftime("%Y-%m-%dT%H:%M:%SZ"), pd.Timestamp(now))
    if prev and prev["source"] != "yahoo":
        _remove_store(s["slug"], folder)
    write_stock(s, bars, folder)
    keep = prev or {}
    lib["stocks"][t] = entry(t, h.exchange, s["name"], "yahoo", "total", keep.get("added") or f"{now:%Y-%m-%d}",
                             keep.get("industry"), keep.get("tags"))
    save_library(lib, lib_path)
    return {"ticker": t, "slug": s["slug"], "rows": len(s["returns"]) + 1, "first": f"{h.adj.index[0]:%Y-%m-%d}",
            "last": s["returns"][-1]["date"]}


# ---------------------------------------------------------------------------
# By file (TradingView): the upload route's preview and its confirmation
# ---------------------------------------------------------------------------

def drive_name(exchange: str, ticker: str, sha: str) -> str:
    """191(2.2): TradingView's own pattern, so the other machine's inbox parses it."""
    return f"{exchange.upper()}_{norm_ticker(ticker)}, 1D_{sha[:8]}.csv"


def preview_upload(data: bytes, file_name: str, lib: dict | None = None) -> dict:
    """The file parsed under import-stock's rules (decisions 186, 187); nothing written. Exchange and ticker from
    TradingView's file name when it parses (editable on the page)."""
    if len(data) > UPLOAD_MAX:
        raise EquityError(f"the file is larger than {UPLOAD_MAX // (1024 * 1024)} MB")
    try:
        exchange, ticker = si.parse_name(file_name)
    except si.Refused:
        exchange = ticker = None
    try:
        bars = si.read(data.decode("utf-8-sig"))
    except si.Refused as exc:
        raise EquityError(f"{Path(file_name).name}: {exc}") from None
    except UnicodeDecodeError:
        raise EquityError(f"{Path(file_name).name}: not a UTF-8 text file") from None
    lib = lib if lib is not None else load_library()
    prev = lib["stocks"].get(ticker) if ticker else None
    return {"file": Path(file_name).name, "exchange": exchange, "ticker": ticker, "rows": len(bars),
            "first": bars[0]["date"].isoformat(), "last": bars[-1]["date"].isoformat(), "basis": "total",
            "house_rule": si.HOUSE_RULE, "sha256": hashlib.sha256(data).hexdigest(),
            "exists": prev is not None,
            "replace_text": replace_text(ticker, prev["source"], "tradingview") if prev else None}


def confirm_upload(data: bytes, file_name: str, exchange: str, ticker: str, basis: str = "total",
                   name: str | None = None, replace: bool = False, now: dt.datetime | None = None,
                   lib_path: Path | None = None, folder: Path | None = None, raw_dir: Path | None = None,
                   inbox: Path | None = None) -> dict:
    """Confirmed: the raw copy, the import (the store and its sidecar), the library entry, and a copy into the Drive
    inbox when the drive and folder exist, named in TradingView's pattern (191(2.2), amending 186's "nothing is ever
    written to the Drive folder" for this one case)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    exchange = (exchange or "").strip().upper()
    if not exchange:
        raise EquityError(si.NO_EXCHANGE)
    try:
        si.check_exchange(exchange)
    except si.Refused as exc:
        raise EquityError(str(exc)) from None
    t = norm_ticker(ticker)
    lib = load_library(lib_path)
    prev = lib["stocks"].get(t)
    if prev and not replace:
        raise EquityError(replace_text(t, prev["source"], "tradingview"))
    sha = hashlib.sha256(data).hexdigest()
    raw = Path(raw_dir or si.RAW_DIR)
    raw.mkdir(parents=True, exist_ok=True)
    copy = raw / drive_name(exchange, t, sha)
    copy.write_bytes(data)
    rep = import_tradingview(copy, t, name or (prev or {}).get("name") or t, basis, exchange, inbox_rule=False,
                             now=now, folder=folder)
    if prev and prev["source"] != "tradingview" and folder is None:
        pass                                            # the store file was replaced by the import (same slug)
    keep = prev or {}
    lib["stocks"][t] = entry(t, exchange, name or keep.get("name") or t, "tradingview", basis,
                             keep.get("added") or f"{now:%Y-%m-%d}", keep.get("industry"), keep.get("tags"))
    save_library(lib, lib_path)
    drive = copy_to_inbox(copy, inbox)
    return {**rep, "raw_copy": str(copy), "drive_copy": drive}


def copy_to_inbox(path: Path, inbox: Path | None = None) -> dict:
    """The Drive copy (191(2.2)): only when the drive and the inbox folder exist; a file with the same bytes already in
    the inbox is not copied again (named)."""
    box = Path(inbox or si.INBOX)
    try:
        present = box.is_dir()
    except OSError:
        present = False
    if not present:
        return {"copied": False, "reason": f"no Drive inbox on this machine ({box})"}
    sha = si._sha(path)
    for f in box.iterdir():
        if f.is_file() and f.suffix.lower() == ".csv" and si._sha(f) == sha:
            return {"copied": False, "reason": f"the inbox already holds this file as {f.name}", "name": f.name}
    dest = box / path.name
    shutil.copy2(path, dest)
    return {"copied": True, "name": dest.name}


def import_tradingview(path: Path, ticker: str, name: str, basis: str, exchange: str, inbox_rule: bool,
                       now: dt.datetime | None = None, folder: Path | None = None) -> dict:
    """import-stock's rules (decisions 186, 187) into the store, with the sidecar from the export's close and volume."""
    f = Path(folder or store_dir())
    try:
        rep = si.import_file(path, ticker, name, basis, exchange, inbox=inbox_rule, series_dir=f, now=now)
    except si.Refused as exc:
        raise EquityError(str(exc)) from None
    write_tradingview_bars(path, rep["slug"], inbox_rule, f)
    return rep


def write_tradingview_bars(path: Path, slug: str, inbox_rule: bool, folder: Path) -> None:
    from .update import write_files
    data = Path(path).read_bytes()
    bars = si.read(data.decode("utf-8-sig"))
    mtime = dt.datetime.fromtimestamp(Path(path).stat().st_mtime, tz=dt.timezone.utc)
    bars, _ = si.drop_unsettled(bars, mtime, inbox_rule)
    write_files([(bars_path(slug, folder), bars_csv([b["date"] for b in bars], [b["close"] for b in bars],
                                                    [b["volume"] for b in bars]))])


# ---------------------------------------------------------------------------
# The library table
# ---------------------------------------------------------------------------

def _beta_cache_path(folder: Path) -> Path:
    return Path(folder) / "_beta_cache.json"


def market_beta(slug: str) -> float | None:
    """191(3.1): the one-factor market beta over the stock's last 252 rows, through the Fund Lab's engine (the latest
    252-row window, Dimson off); an exposure, not a performance figure."""
    from . import regression as rg
    try:
        res = rg.run(slug, view="daily", window="latest", model="one", dimson=False)
    except Exception:                                   # noqa: BLE001 - too short or factors missing: no beta
        return None
    return next((c["estimate"] for c in res["coefficients"] if c["term"] == "spy"), None)


def rows(lib: dict | None = None, folder: Path | None = None, today: dt.date | None = None,
         beta: Callable[[str], float | None] = market_beta, latest_completed=None) -> list[dict]:
    """The library table (191(3.1)): every library entry and every stored stock. No performance column."""
    from . import lab1_refresh as l1
    lib = lib if lib is not None else load_library()
    f = Path(folder or store_dir())
    have = set(stored(f))
    cache_p = _beta_cache_path(f)
    try:
        cache = json.loads(cache_p.read_text(encoding="utf-8")) if cache_p.exists() else {}
    except ValueError:
        cache = {}
    changed = False
    today = today or dt.date.today()
    prev_trading = latest_completed or l1.latest_completed(dt.datetime.now(dt.timezone.utc), "equity")
    out = []
    seen = set()
    for t, e in sorted(lib["stocks"].items()):
        slug = slug_for(t)
        seen.add(slug)
        row = {"ticker": t, "slug": slug, "name": e.get("name") or t, "exchange": e.get("exchange"),
               "industry": e.get("industry"), "tags": list(e.get("tags") or []), "source": e.get("source"),
               "basis": e.get("basis"), "first": None, "last": None, "rows": None, "stale": None, "beta": None,
               "status": None}
        if slug in have:
            s = json.loads((f / f"{slug}.json").read_text(encoding="utf-8"))
            rets = s["returns"]
            row["first"], row["last"], row["rows"] = _first_close(slug, f, rets), rets[-1]["date"], len(rets) + 1
            last = dt.date.fromisoformat(row["last"])
            row["stale"] = (_before_previous(last, prev_trading) if e.get("source") == "yahoo"
                            else (today - last).days > STALE_FILE_DAYS)
            c = cache.get(slug)
            if c and c.get("last") == row["last"]:
                row["beta"] = c.get("beta")
            else:
                row["beta"] = beta(slug)
                cache[slug] = {"last": row["last"], "beta": row["beta"]}
                changed = True
        else:
            row["status"] = NOT_STORED_YAHOO if e.get("source") == "yahoo" else NOT_STORED_FILE
        out.append(row)
    for slug in sorted(have - seen):                    # in the store, not in this machine's library
        s = json.loads((f / f"{slug}.json").read_text(encoding="utf-8"))
        rets = s["returns"]
        out.append({"ticker": slug[len(sr.EQUITY_PREFIX):].upper(), "slug": slug, "name": s["name"], "exchange": None,
                    "industry": None, "tags": [], "source": "yahoo" if s["provenance"] == "yahoo_equity" else "tradingview",
                    "basis": None, "first": rets[0]["date"], "last": rets[-1]["date"], "rows": len(rets) + 1,
                    "stale": None, "beta": None, "status": PULL_PENDING})
    from . import imports                                # decision 197(3): the Import data page's daily stocks
    for u in imports.records():
        if u["type"] != "stock" or u["frequency"] != "daily" or norm_ticker(u["id"]) in lib["stocks"]:
            continue
        out.append({"ticker": norm_ticker(u["id"]), "slug": u["slug"], "name": u["name"], "exchange": None,
                    "industry": None, "tags": [], "source": "imported", "basis": u["basis"], "first": u["dates"][0],
                    "last": u["dates"][-1], "rows": len(u["dates"]), "stale": None, "beta": None, "status": IMPORTED})
    if changed and os.environ.get("MACROLAB_DEMO") != "1":    # decision 194(1.3): the demo writes nothing
        f.mkdir(parents=True, exist_ok=True)
        cache_p.write_text(json.dumps(cache, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return out


def _first_close(slug: str, folder: Path, rets: list) -> str:
    """The first close's date (the sidecar's first row): the rows count closes, one more than the returns."""
    p = bars_path(slug, folder)
    if p.exists():
        with open(p, encoding="utf-8") as fh:
            fh.readline()
            line = fh.readline()
        if line:
            return line.split(",")[0]
    return rets[0]["date"]


def _before_previous(last: dt.date, latest_completed: dt.date) -> bool:
    """A Yahoo stock is stale when its last date is before the previous New York trading day (the trading day before
    the latest completed one)."""
    from . import futures_calendar as fc
    return last < fc.shift(latest_completed, -1)


# ---------------------------------------------------------------------------
# Edits from the page: tags, industry, delete
# ---------------------------------------------------------------------------

def edit(tickers: list[str], action: str, value: str | None = None, lib_path: Path | None = None,
         folder: Path | None = None) -> dict:
    from . import factors as fx
    lib = load_library(lib_path)
    ts = [norm_ticker(t) for t in tickers]
    missing = [t for t in ts if t not in lib["stocks"]]
    if missing:
        raise EquityError(f"not in the library: {', '.join(missing)}")
    if action in ("tag_add", "tag_remove"):
        tag = str(value or "").strip()
        if not tag or len(tag) > 40:
            raise EquityError("a tag is 1 to 40 characters")
        for t in ts:
            tags = set(lib["stocks"][t].get("tags") or [])
            tags = tags | {tag} if action == "tag_add" else tags - {tag}
            lib["stocks"][t]["tags"] = sorted(tags)
    elif action == "industry":
        v = (value or "").strip().lower() or None
        if v is not None and fx.industry_id(v) is None:
            raise EquityError(f"industry must be one of {', '.join(e.upper() for e in fx.INDUSTRY_ETFS)} or none")
        for t in ts:
            lib["stocks"][t]["industry"] = v.upper() if v else None
    elif action == "delete":                            # the library and the store; the raw file is kept
        for t in ts:
            del lib["stocks"][t]
            _remove_store(slug_for(t), folder)
    else:
        raise EquityError(f"unknown action {action!r}")
    save_library(lib, lib_path)
    return {"tickers": ts, "action": action, "value": value}


def _remove_store(slug: str, folder: Path | None = None) -> None:
    f = Path(folder or store_dir())
    for p in (f / f"{slug}.json", bars_path(slug, f)):
        if p.exists():
            p.unlink()


# ---------------------------------------------------------------------------
# A stock's analysis: the Fund Lab's regression with the stock's industry leg and liquidity line
# ---------------------------------------------------------------------------

def analysis(ticker: str, view: str = "daily", window: str = "full", model: str = "one", factors=None,
             dimson: bool | None = None, av: str | None = None, start: str | None = None, end: str | None = None,
             roll: int | None = None, lib: dict | None = None, off: list[str] | None = None) -> dict:
    from . import regression as rg
    t = norm_ticker(ticker)
    lib = lib if lib is not None else load_library()
    e = lib["stocks"].get(t) or {}
    slug = slug_for(t)
    bars_folder = None
    if not (store_dir() / f"{slug}.json").exists():
        from . import imports                             # decision 197(3): an imported daily stock
        slug = imports.stock_slug(t)
        if slug is None:
            raise EquityError(f"{t}: {NOT_STORED}")
        bars_folder = imports.series_dir()
    res = rg.run(slug, view=view, window=window, model=model, factors=factors, dimson=dimson, av=av, start=start,
                 end=end, roll=roll, industry=e.get("industry"), off=off)
    res["liquidity"] = liquidity(slug, e.get("source"), e.get("basis"), bars_folder)
    res["library"] = {k: e.get(k) for k in ("ticker", "exchange", "name", "source", "basis", "industry", "tags")}
    if bars_folder is not None and not e:
        res["library"].update({"ticker": t, "source": "imported", "name": res.get("name")})
    return res


# ---------------------------------------------------------------------------
# Migration (191(1.5)): stock-googl becomes eq-googl
# ---------------------------------------------------------------------------

def migrate(now: dt.datetime | None = None, lib_path: Path | None = None, folder: Path | None = None,
            series_dir: Path | None = None, raw_dir: Path | None = None, inbox: Path | None = None) -> list[dict]:
    """Every `stock-<t>.json` in data/series/ moves to the store as `eq-<t>`, re-imported from its raw copy under the
    same rules (its returns unchanged), with its library entry; the old file is removed; the raw file is copied into the
    Drive inbox under TradingView's pattern (so the other machine imports it)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    sd = Path(series_dir or sr.SERIES_DIR)
    raw = Path(raw_dir or si.RAW_DIR)
    out = []
    for old in sorted(sd.glob("stock-*.json")):
        s = json.loads(old.read_text(encoding="utf-8"))
        m = re.search(r"Ticker (\S+) \(declared\)(?:, exchange (\w+))?; file (.+?), \d+ rows", s.get("notes", ""))
        if not m:
            out.append({"slug": old.stem, "migrated": False, "reason": "no ticker and file in its notes"})
            continue
        ticker, exchange, fname = m.group(1), m.group(2), m.group(3)
        src = raw / fname
        if not src.exists():
            out.append({"slug": old.stem, "migrated": False, "reason": f"raw copy {fname} not found"})
            continue
        inbox_rule = "inbox" in fname.lower() or bool(si.NAME_RE.match(fname))
        rep = import_tradingview(src, ticker, s["name"], "total" if s["notes"].startswith("total") else "price",
                                 exchange, inbox_rule=inbox_rule, now=now, folder=folder)
        new = json.loads((Path(folder or store_dir()) / f"{rep['slug']}.json").read_text(encoding="utf-8"))
        same = new["returns"] == s["returns"]
        if not same:
            raise EquityError(f"{old.stem}: the re-import's returns differ from the stored series; nothing removed")
        lib = load_library(lib_path)
        t = norm_ticker(ticker)
        lib["stocks"][t] = entry(t, exchange, s["name"], "tradingview",
                                 "total" if s["notes"].startswith("total") else "price", f"{now:%Y-%m-%d}")
        save_library(lib, lib_path)
        drive = copy_to_inbox_named(src, exchange, t, inbox)
        old.unlink()
        out.append({"slug": old.stem, "migrated": True, "to": rep["slug"], "rows": rep["rows"], "returns_equal": same,
                    "drive": drive})
    return out


def copy_to_inbox_named(src: Path, exchange: str, ticker: str, inbox: Path | None = None) -> dict:
    """The raw file into the Drive inbox as `<EXCHANGE>_<TICKER>, 1D_<first 8 of SHA-256>.csv` (copy_to_inbox's rule:
    not again when the inbox already holds the same bytes)."""
    import tempfile
    sha = si._sha(src)
    with tempfile.TemporaryDirectory(prefix="macrolab_eq_") as tmp:
        named = Path(tmp) / drive_name(exchange, ticker, sha)
        shutil.copy2(src, named)
        return copy_to_inbox(named, inbox)
