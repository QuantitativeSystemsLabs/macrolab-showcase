"""Decision 186(2) (brief research-tools Part 2): single US stocks from TradingView's daily export as Lab 1 series.

The export (checked on the GOOGL sample): a header `time,open,high,low,close,EMA,EMA,Volume,Volume MA,MA,MA,ADR%` (chart
indicators exported as extra columns, two names duplicated), ISO dates without time or zone, no final newline. Only
`time`, `open`, `high`, `low`, `close` and `Volume` are read, by name; every other column is ignored. Refused, naming
the reason: a file without those columns, a non-ISO date (TradingView's UNIX-time setting), a duplicate or out-of-order
date, a non-positive close, or a bar whose high and low do not bracket its open and close.

The series file is `data/series/stock-<ticker>.json` (git-ignored, like the funds), written through `series.save`:
vehicle `stock`, provenance `tradingview_export`, close-to-close simple returns, never filled. US listings only: a
TradingView exchange prefix other than NASDAQ, NYSE, AMEX, NYSEARCA or BATS is refused (the factors are US).

The unsettled bar: run directly on a local file, a bar dated the export day (New York, the file's modification time) is
dropped when the file was modified before 16:15 New York (the `lab1_yahoo` intraday rule); from the Drive inbox
(Part 5) a bar dated the same New York day as the file's modification time is always dropped, whatever the hour
(Google Drive can stamp a file with its sync time). The next export brings it in."""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import re
from pathlib import Path
from zoneinfo import ZoneInfo

from . import local_settings as _local
from . import series as sr

NY = ZoneInfo("America/New_York")
EXCHANGES = ("NASDAQ", "NYSE", "AMEX", "NYSEARCA", "BATS")
COLUMNS = ("time", "open", "high", "low", "close", "Volume")
SETTLED_AFTER = (16, 15)                    # the lab1_yahoo intraday rule (spec Section 4.2)
GAP_DAYS = 4                                # gaps of more than 4 calendar days are reported, never filled
RAW_DIR = sr.PROJECT_ROOT / "sources" / "private" / "raw" / "tradingview"
BASIS_NOTE = {"total": "total return: TradingView dividend adjustment on",
              "price": "price return: dividends excluded, so alpha is understated by the dividend yield"}
HOUSE_RULE = "export with dividend adjustment on"
NO_EXCHANGE = "the exchange is not in the file name; pass --exchange (one of NASDAQ, NYSE, AMEX, NYSEARCA, BATS)"
# TradingView's own export name: "NASDAQ_GOOGL, 1D_<hash>.csv" (the hash part optional)
NAME_RE = re.compile(r"^(?P<exchange>[A-Z]+)_(?P<ticker>[A-Z0-9][A-Z0-9.\-]*), 1D(?:_[^/\\]*)?\.csv$")
TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]*$")


class Refused(ValueError):
    """The export is not accepted; the message names the reason (and the file where it is known)."""


def slug_for(ticker: str) -> str:
    """The series slug: the ticker in lower case with "." mapped to "-", behind the Equity Lab's `eq-` prefix
    (BRK.B -> eq-brk-b; decision 191(1.2); `stock-` until then)."""
    t = ticker.strip().upper()
    if not TICKER_RE.match(t):
        raise Refused(f"ticker {ticker!r} is not a ticker (letters, digits, '.' or '-')")
    return sr.EQUITY_PREFIX + t.lower().replace(".", "-")


def parse_name(name: str) -> tuple[str, str]:
    """(exchange, ticker) from TradingView's file name; Refused, naming the file, when it does not parse."""
    m = NAME_RE.match(Path(name).name)
    if not m:
        raise Refused(f"{Path(name).name}: the name does not read as TradingView's '<EXCHANGE>_<TICKER>, 1D_….csv'")
    return m["exchange"], m["ticker"]


def check_exchange(exchange: str | None) -> None:
    if exchange is not None and exchange.upper() not in EXCHANGES:
        raise Refused(f"exchange {exchange} is not a US listing ({', '.join(EXCHANGES)}): the factors are US")


def read(text: str) -> list[dict]:
    """The bars, by name, each {date, open, high, low, close, volume}; Refused with the reason."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")              # decision 212: old Mac line ends
    try:
        rows = list(csv.reader(io.StringIO(text)))
    except csv.Error:
        raise Refused("the file could not be read as a table: a field is too long or a quote is not closed") from None
    if not rows:
        raise Refused("the file is empty")
    head = [h.strip() for h in rows[0]]
    idx = {}
    for c in COLUMNS:
        if c not in head:
            raise Refused(f"the file has no {c!r} column (columns read by name: {', '.join(COLUMNS)})")
        idx[c] = head.index(c)                          # the first column of that name (duplicates are indicators)
    bars, prev = [], None
    for n, row in enumerate(rows[1:], start=2):
        if not row or all(not x.strip() for x in row):
            continue
        t = row[idx["time"]].strip()
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", t):
            raise Refused(f"line {n}: date {t!r} is not YYYY-MM-DD (set TradingView's export to ISO dates, not UNIX time)")
        try:
            d = dt.date.fromisoformat(t)
        except ValueError:
            raise Refused(f"line {n}: date {t!r} is not a calendar date") from None
        if prev is not None and d <= prev:
            raise Refused(f"line {n}: {'duplicate' if d == prev else 'out-of-order'} date {d}")
        prev = d
        try:
            o, h, lo, c = (float(row[idx[k]]) for k in ("open", "high", "low", "close"))
            v = float(row[idx["Volume"]]) if row[idx["Volume"]].strip() else None
        except (ValueError, IndexError):
            raise Refused(f"line {n} ({d}): a price is not a number") from None
        if not c > 0:
            raise Refused(f"line {n} ({d}): close {c} is not positive")
        if not (lo <= min(o, c) and h >= max(o, c)):
            raise Refused(f"line {n} ({d}): high {h} and low {lo} do not bracket open {o} and close {c}")
        bars.append({"date": d, "open": o, "high": h, "low": lo, "close": c, "volume": v})
    if len(bars) < 2:
        raise Refused("the file holds fewer than two bars")
    return bars


def drop_unsettled(bars: list[dict], mtime: dt.datetime, inbox: bool) -> tuple[list[dict], str | None]:
    """Part 2.3: (bars, the dropped bar's date or None). Local file: a bar dated the export day (New York) is dropped when
    the file was modified before 16:15 New York. Inbox: a bar dated the same New York day as the modification is always
    dropped."""
    t = mtime.astimezone(NY)
    last = bars[-1]["date"]
    if last != t.date():
        return bars, None
    if inbox or (t.hour, t.minute) < SETTLED_AFTER:
        return bars[:-1], last.isoformat()
    return bars, None


def gaps(dates: list[dt.date]) -> list[dict]:
    """Gaps of more than GAP_DAYS calendar days between consecutive bars (reported, never filled)."""
    return [{"from": a.isoformat(), "to": b.isoformat(), "days": (b - a).days}
            for a, b in zip(dates, dates[1:]) if (b - a).days > GAP_DAYS]


def build(bars: list[dict], ticker: str, name: str, basis: str, file_name: str, file_sha: str, retrieved: str,
          exchange: str | None = None) -> dict:
    """The series dict (spec Section 4.1) from the bars: close-to-close simple returns r_t = c_t / c_(t−1) − 1."""
    if basis not in BASIS_NOTE:
        raise Refused(f"basis {basis!r} must be total or price")
    rets = [{"date": b["date"].isoformat(), "r": round(b["close"] / a["close"] - 1.0, 10)}
            for a, b in zip(bars, bars[1:])]
    first, last = bars[0]["date"].isoformat(), bars[-1]["date"].isoformat()
    where = f"{exchange}:{ticker}" if exchange else ticker
    return {
        "slug": slug_for(ticker), "name": name, "track": "daily", "frequency": "daily", "vehicle": "stock",
        "returns_basis": "gross_of_fees", "currency": "USD", "share_class": "n/a (stock)",
        "source": f"TradingView daily export of {where} (close-to-close simple returns of the exported close)",
        "provenance": "tradingview_export", "retrieved_utc": retrieved,
        "notes": (f"{BASIS_NOTE[basis]}. Ticker {ticker} (declared){f', exchange {exchange}' if exchange else ''}; "
                  f"file {file_name}, {len(bars)} rows from {first} to {last}, SHA-256 {file_sha}. Single stock: no fund "
                  "fee. Personal-use data, git-ignored."),
        "returns": rets,
    }


def import_file(path: Path, ticker: str, name: str | None = None, basis: str = "total", exchange: str | None = None,
                inbox: bool = False, series_dir: Path | None = None, now: dt.datetime | None = None,
                write: bool = True) -> dict:
    """Read, check and write one export; returns a report (slug, rows, first and last dates, the dropped unsettled bar,
    the gaps, the file's SHA-256, whether the series file changed). Refused on any check (nothing written)."""
    path = Path(path)
    # 187(4): the exchange comes from TradingView's file name or from `exchange`; with neither, the file is refused
    try:
        named_exchange, named = parse_name(path.name)
    except Refused:
        named_exchange = named = None
    if named is not None:
        if named.upper() != ticker.strip().upper():
            raise Refused(f"{path.name}: the file name's ticker {named} is not the declared {ticker}")
        if exchange is not None and exchange.upper() != named_exchange:
            raise Refused(f"{path.name}: the file name's exchange {named_exchange} is not the passed {exchange.upper()}")
        exchange = named_exchange
    elif exchange is None:
        raise Refused(f"{path.name}: {NO_EXCHANGE}")
    exchange = exchange.upper()
    check_exchange(exchange)
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    bars = read(data.decode("utf-8-sig"))
    mtime = dt.datetime.fromtimestamp(path.stat().st_mtime, tz=dt.timezone.utc)
    bars, dropped = drop_unsettled(bars, mtime, inbox)
    t = ticker.strip().upper()
    s = build(bars, t, name or t, basis, path.name, sha,
              (now or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"), exchange)
    series_dir = Path(series_dir or sr.EQUITIES_DIR)       # 191(1.2): the Equity Lab's store
    old = series_dir / f"{s['slug']}.json"
    changed = True
    if old.exists():
        import json
        prev = json.loads(old.read_text(encoding="utf-8"))
        if prev.get("returns") == s["returns"] and prev.get("notes") == s["notes"] and prev.get("name") == s["name"]:
            s["retrieved_utc"] = prev.get("retrieved_utc", s["retrieved_utc"])
            changed = False
    warnings = []
    if write and changed:
        _, warnings = sr.save(s, series_dir)
    dates = [b["date"] for b in bars]
    return {"slug": s["slug"], "ticker": t, "exchange": exchange, "rows": len(bars), "returns": len(s["returns"]),
            "first": dates[0].isoformat(), "last": dates[-1].isoformat(), "dropped_unsettled": dropped,
            "gaps": gaps(dates), "sha256": sha, "changed": changed, "warnings": warnings, "basis": basis}


# ---------------------------------------------------------------------------
# Decision 186(5): the inbox folder (set per machine, decision 196), read by the local refresh source `tradingview`
# ---------------------------------------------------------------------------

INBOX = _local.tradingview_inbox()              # local_settings: tradingview_inbox (decision 196)
MISSING_INBOX = "no TradingView inbox on this machine ({path}); nothing imported"


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def inbox_scan(inbox: Path | None = None, raw_dir: Path | None = None, series_dir: Path | None = None,
               name_for=None, now: dt.datetime | None = None) -> dict:
    """Every CSV in the inbox whose SHA-256 differs from its copy in `raw_dir` is copied there (`shutil.copy2`, so the
    modification time travels with it) and imported under Part 2's rules: exchange and ticker from TradingView's file
    name (refused, naming the file, when it does not parse), basis total, the inbox's unsettled-bar rule (a bar dated the
    file's New York modification day is dropped). `name_for(ticker)` gives a new series' name (Yahoo's long name), else
    the ticker; an existing series keeps its name. Nothing is ever written to the inbox. A missing folder (or drive) is
    one line, never a failure: {"missing": text}."""
    import json
    import shutil
    inbox = Path(inbox or INBOX)
    raw_dir = Path(raw_dir or RAW_DIR)
    series_dir = Path(series_dir or sr.EQUITIES_DIR)       # 191(2.2): into the store; never the library file
    try:
        present = inbox.is_dir()
    except OSError:
        present = False
    if not present:
        return {"missing": MISSING_INBOX.format(path=inbox), "imported": [], "refused": [], "unchanged": []}
    out = {"missing": None, "imported": [], "refused": [], "unchanged": []}
    for f in sorted(p for p in inbox.iterdir() if p.is_file() and p.suffix.lower() == ".csv"):
        copy = raw_dir / f.name
        if copy.exists() and _sha(copy) == _sha(f):
            out["unchanged"].append(f.name)
            continue
        try:
            exchange, ticker = parse_name(f.name)
            check_exchange(exchange)
        except Refused as exc:
            out["refused"].append({"file": f.name, "reason": str(exc)})
            continue
        raw_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, copy)                            # read from the inbox, written only to raw_dir
        slug = slug_for(ticker)
        old = series_dir / f"{slug}.json"
        name = None
        if old.exists():
            name = json.loads(old.read_text(encoding="utf-8")).get("name")
        if not name and name_for is not None:
            try:
                name = name_for(ticker)
            except Exception:  # noqa: BLE001 - no name from Yahoo: the ticker
                name = None
        try:
            rep = import_file(copy, ticker, name or ticker, "total", exchange, inbox=True, series_dir=series_dir,
                              now=now)
            from . import equities as _eq                   # 191(1.2): the liquidity sidecar beside the series
            _eq.write_tradingview_bars(copy, rep["slug"], True, series_dir)
        except Refused as exc:
            out["refused"].append({"file": f.name, "reason": str(exc)})
            continue
        out["imported"].append({"file": f.name, **rep})
    return out
