"""Decision 143(4)–(7): Lab 1's daily refresh, three local sources run by the local updater (logon, hourly 07:00–18:00,
server start, "Refresh now"). The files are git-ignored and built on each machine, like the futures store; the cloud
route is not used (FRED does not answer GitHub's runners and there is no FRED API bridge, decisions 71–73(1)).

- `lab1_yahoo`: AQMIX, DBMF and KMLM (`data/series/<slug>.json`); SPY, QQQ, MTUM, UUP, GLD, USO and `spy_monthly`,
  through the existing yfinance fetcher and its intraday rule (a row dated today before 16:15 New York is dropped).
- `lab1_fred`: DFII10, T10YIE, DGS2, DGS10 and DTB3, through the existing FRED fetcher (`curl.exe -4`, an honest
  User-Agent); VIXCLS too while VIX is not taken from Cboe (143(6)).
- `vix`: Cboe's daily file, called at its own address (a redirect is a refusal, decision 96(5)).

No stored format changes (143(5)): the files are written by the existing writers (`series.save`, `write_price_factor`,
`write_fred_factor`, `write_dtb3`) into a temporary folder, then copied byte-stably; FRED levels and VIX are placed on
SPY's trading days with the existing gap rule (`fetch_fred.to_market_calendar`), so a publisher date beyond SPY's last
date waits for the next run. Each source keeps a small meta beside the files (`data/factors/<source>.meta.json`,
git-ignored, written by code) with its publisher last dates and the last check."""

from __future__ import annotations

import io
import json
import tempfile
from pathlib import Path

import pandas as pd

from . import factors as fx
from . import fetch_fred, fetch_prices
from . import series as sr

SOURCES = ("lab1_yahoo", "tradingview", "lab1_fred", "vix", "equities", "ff")   # the run order (143(5)): SPY's
#                         calendar first; 186(5): the Drive inbox next; 191(2.4): the Equity Lab's stocks; 164: ff last

# 143(6): VIX from Cboe once the parity check passes (Part C); otherwise VIXCLS stays a FRED series in `lab1_fred`.
VIX_FROM_CBOE = True
CBOE_VIX_URL = "https://cdn-api.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
CBOE_HEADER = ["DATE", "OPEN", "HIGH", "LOW", "CLOSE"]
YAHOO_CHART_URL = "https://query2.finance.yahoo.com/v8/finance/chart/{ticker}"    # what yfinance reads (logged)

FUNDS = {"aqmix": "AQMIX", "dbmf": "DBMF", "kmlm": "KMLM"}
BENCHMARKS = {slug: b["ticker"] for slug, b in sr.BENCHMARKS.items()}      # decision 163: the five benchmark series


def yahoo_tickers() -> list[str]:
    """Every ticker `lab1_yahoo` requests, once each: the funds, the price factors, then the benchmarks not already
    there (163(1): SPY's and QQQ's series come from the factor's own download; IWM, AGG and EFA are new)."""
    out = list(FUNDS.values()) + [f.source_id for f in fx.PRICE_FACTORS]
    return out + [t for t in BENCHMARKS.values() if t not in out]


def etf_legs(hists: dict) -> dict:
    """186(3): the ETF proxy legs' checks (benchmark_series's: Yahoo says ETF, the currency is USD) and, per ticker, the
    first close, Yahoo's quoteType and the currency (kept in the source's meta)."""
    out = {}
    for k in ETF_FACTORS:
        t = fx.FACTORS[k].source_id
        h = hists[t]
        if h.instrument_type and h.instrument_type != "ETF":
            raise Lab1Error(f"{t}: Yahoo says {h.instrument_type}, expected ETF")
        if h.currency != "USD":
            raise Lab1Error(f"{t}: currency is {h.currency!r}, expected USD")
        out[t] = {"first_close": h.closes.index[0].strftime("%Y-%m-%d"), "quote_type": h.instrument_type,
                  "currency": h.currency, "last_close": h.closes.index[-1].strftime("%Y-%m-%d")}
    return out


def benchmark_series(slug: str, hist: fetch_prices.PriceHistory, retrieved: str) -> dict:
    """163(1): a benchmark's series file, from the same downloaded history and writer as the funds."""
    b = sr.BENCHMARKS[slug]
    if hist.instrument_type and hist.instrument_type != "ETF":
        raise Lab1Error(f"{hist.ticker}: Yahoo says {hist.instrument_type}, expected ETF")
    if hist.currency != "USD":
        raise Lab1Error(f"{hist.ticker}: currency is {hist.currency!r}, expected USD")
    r = fetch_prices.closes_to_returns(hist.closes)
    first = hist.closes.index[0].strftime("%Y-%m-%d")
    return {
        "slug": slug, "name": hist.long_name or hist.ticker, "track": "daily", "frequency": "daily", "vehicle": "etf",
        "returns_basis": "net_of_fees", "currency": hist.currency, "share_class": "n/a (ETF)",
        "source": "yfinance adjusted close (market price with distributions reinvested; an ETF's price can differ "
                  "slightly from its NAV)",
        "provenance": "public_daily", "retrieved_utc": retrieved,
        "notes": (f"Benchmark: {hist.ticker}, an ETF tracking the {b['index']}; total return from Yahoo's adjusted close "
                  f"(distributions reinvested), after the fund's expense ratio. First close {first}; returns start the "
                  "next trading day."),
        "returns": [{"date": f"{d:%Y-%m-%d}", "r": round(float(v), 10)} for d, v in r.items()],
    }

RULE_YAHOO = ("day D's closes from 16:15 New York on D (the intraday rule drops an earlier row dated today); "
              "mutual-fund NAVs (AQMIX) usually post in the evening, after the 18:00 run, so they land at the next "
              "logon or 07:00 run; local, git-ignored (decision 143(4), (7))")
RULE_FRED = ("day D's H.15 values from 17:00 New York on the next business day (assumed; FRED's CSV, the Board's "
             "designated channel); placed on SPY's trading days; local, git-ignored (decision 143(4), (5), (7))")
RULE_FF = ("Kenneth R. French's Data Library, six ZIPs (the 3-factor, 5-factor 2x3 and momentum files, monthly and "
           "daily), checked at most once a New York day with a conditional GET (If-None-Match); each download replaces "
           "the whole history (CRSP revises); published with a lag; local, git-ignored (decision 164)")
RULE_VIX = ("day D's Cboe VIX close from 17:30 New York on D (assumed); Cboe's own file, no redirect followed; placed "
            "on SPY's trading days; local, git-ignored (decision 143(4), (6), (7))")


ETF_FACTORS = ("iwm", "iwd", "iwf", "qual", "usmv", "smh")     # 186(3): the ETF proxy legs (with SPY and MTUM)
# 191(4.1): the Equity Lab's industry ETFs (SMH is an ETF proxy leg above); in lab1_yahoo's own file set, so the
# missing-file rule (190(2)) downloads them on a machine where they are absent
INDUSTRY_FACTORS = ("xlk", "xlf", "xlv", "xly", "xlp", "xle", "xli", "xlb", "xlu", "xlre", "xlc", "igv")


class Lab1Error(RuntimeError):
    pass


def fred_ids(vix_from_cboe: bool | None = None) -> list[str]:
    """The FRED series `lab1_fred` fetches: the factor series (VIXCLS only while VIX is not from Cboe), then DTB3."""
    cboe = VIX_FROM_CBOE if vix_from_cboe is None else vix_from_cboe
    return [f.source_id for f in fx.FRED_FACTORS if not (cboe and f.id == "vixcls")] + ["DTB3"]


def meta_path(key: str, factors_dir: Path) -> Path:
    return Path(factors_dir) / f"{key}.meta.json"


# ---------------------------------------------------------------------------
# Yahoo: a price history round-trips through a small JSON file (the run's temporary folder)
# ---------------------------------------------------------------------------

def history_json(h: fetch_prices.PriceHistory) -> str:
    return json.dumps({"ticker": h.ticker, "currency": h.currency, "long_name": h.long_name,
                       "instrument_type": h.instrument_type,
                       "closes": [[d.strftime("%Y-%m-%d"), float(v)] for d, v in h.closes.items()]})


def history_from_json(text: str) -> fetch_prices.PriceHistory:
    j = json.loads(text)
    closes = pd.Series([v for _, v in j["closes"]], index=pd.to_datetime([d for d, _ in j["closes"]]),
                       dtype=float, name="adj_close")
    if closes.empty:
        raise Lab1Error(f"{j['ticker']}: no closes")
    return fetch_prices.PriceHistory(j["ticker"], closes, j.get("currency"), j.get("long_name"),
                                     j.get("instrument_type"))


# ---------------------------------------------------------------------------
# Cboe's VIX file
# ---------------------------------------------------------------------------

def parse_cboe_vix(text: str) -> pd.Series:
    """Cboe's `VIX_History.csv`: header DATE,OPEN,HIGH,LOW,CLOSE, dates MM/DD/YYYY; the level is CLOSE (points).
    Anything else is refused."""
    df = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)
    if list(df.columns) != CBOE_HEADER:
        raise Lab1Error(f"Cboe VIX file: unexpected columns {list(df.columns)} (expected {CBOE_HEADER})")
    try:
        dates = pd.to_datetime(df["DATE"].str.strip(), format="%m/%d/%Y")
    except (ValueError, TypeError) as exc:
        raise Lab1Error(f"Cboe VIX file: a date is not MM/DD/YYYY ({exc})") from None
    close = pd.to_numeric(df["CLOSE"].str.strip(), errors="coerce")
    if close.isna().any():
        raise Lab1Error("Cboe VIX file: a CLOSE is not a number")
    s = pd.Series(close.to_numpy(float), index=pd.DatetimeIndex(dates), name="VIX")
    if s.index.has_duplicates:
        raise Lab1Error("Cboe VIX file: duplicate dates")
    return s.sort_index()


def parity(cboe: pd.Series, stored: pd.DataFrame) -> dict:
    """143(6): Cboe's CLOSE against the stored VIXCLS level, to 2 decimals, on every date both have, VIXCLS's
    carried-forward (`filled = 1`) rows left out. Returns the overlap and every mismatch."""
    own = stored[stored["filled"] == 0]["level_pts"]
    common = own.index.intersection(cboe.index)
    a = cboe.reindex(common).round(2)
    b = own.reindex(common).round(2)
    bad = [(d.strftime("%Y-%m-%d"), float(x), float(y)) for d, x, y in zip(common, a, b) if abs(x - y) > 1e-9]
    return {"overlap": int(len(common)), "first": common.min().strftime("%Y-%m-%d") if len(common) else None,
            "last": common.max().strftime("%Y-%m-%d") if len(common) else None, "mismatches": len(bad),
            "first_mismatches": bad[:10], "cboe_last": cboe.index.max().strftime("%Y-%m-%d")}


# ---------------------------------------------------------------------------
# Building the files (the existing writers, in a temporary folder) and comparing with what is stored
# ---------------------------------------------------------------------------

def _bytes(path: Path) -> bytes:
    """The written file's content with LF line endings (`update.write_files` takes LF content; `data/` is stored LF)."""
    return Path(path).read_bytes().replace(b"\r\n", b"\n")


def build_yahoo(hists: dict[str, fetch_prices.PriceHistory], retrieved: str, today, series_dir: Path,
                factors_dir: Path) -> tuple[list[tuple[Path, bytes]], dict]:
    """The 10 files from the downloaded histories, written by the existing writers; a fund file keeps its stored
    `retrieved_utc` when its returns are unchanged (byte-stable). Returns (items, per-ticker last dates)."""
    from .cli import fund_series                       # the existing fund-file builder and its checks
    items, last = [], {}
    with tempfile.TemporaryDirectory(prefix="macrolab_lab1_") as tmp:
        t = Path(tmp)
        for slug, ticker in FUNDS.items():
            s = fund_series(slug, hists[ticker], retrieved)
            old = Path(series_dir) / f"{slug}.json"
            if old.exists():
                prev = json.loads(old.read_text(encoding="utf-8"))
                if prev.get("returns") == s["returns"]:
                    s["retrieved_utc"] = prev.get("retrieved_utc", retrieved)
            path, _ = sr.save(s, t / "series")
            items.append((Path(series_dir) / path.name, _bytes(path)))
            last[ticker] = s["returns"][-1]["date"]
        for slug, ticker in BENCHMARKS.items():                   # 163(1): the benchmark series, same writer
            s = benchmark_series(slug, hists[ticker], retrieved)
            old = Path(series_dir) / f"{slug}.json"
            if old.exists():
                prev = json.loads(old.read_text(encoding="utf-8"))
                if prev.get("returns") == s["returns"]:
                    s["retrieved_utc"] = prev.get("retrieved_utc", retrieved)
            path, _ = sr.save(s, t / "series")
            items.append((Path(series_dir) / path.name, _bytes(path)))
            last[ticker] = s["returns"][-1]["date"]
        for f in fx.PRICE_FACTORS:
            closes = hists[f.source_id].closes
            path = fx.write_price_factor(f, closes, t / "factors")
            items.append((Path(factors_dir) / path.name, _bytes(path)))
            last[f.source_id] = closes.index[-1].strftime("%Y-%m-%d")
        spy = hists["SPY"].closes
        monthly = fx.monthly_from_daily(fetch_prices.closes_to_returns(spy), as_of=today)
        path = fx._write(monthly, "spy_monthly", t / "factors")
        items.append((Path(factors_dir) / path.name, _bytes(path)))
    return items, last


def build_fred(levels: dict[str, pd.Series], calendar: pd.DatetimeIndex, factors_dir: Path,
               vix_from_cboe: bool | None = None) -> tuple[list[tuple[Path, bytes]], dict]:
    """The FRED factor files placed on SPY's trading days (the existing gap rule) and DTB3 on FRED's own dates."""
    cboe = VIX_FROM_CBOE if vix_from_cboe is None else vix_from_cboe
    items, last = [], {}
    with tempfile.TemporaryDirectory(prefix="macrolab_lab1_") as tmp:
        t = Path(tmp)
        for f in fx.FRED_FACTORS:
            if cboe and f.id == "vixcls":
                continue
            s = levels[f.source_id]
            path = fx.write_fred_factor(f, fetch_fred.to_market_calendar(s, calendar, f.scale), t)
            items.append((Path(factors_dir) / path.name, _bytes(path)))
            last[f.source_id] = s.dropna().index.max().strftime("%Y-%m-%d")
        dtb3 = levels["DTB3"]
        if dtb3.dropna().empty:
            raise Lab1Error("DTB3 has no values")
        path = fx.write_dtb3(dtb3, t)
        items.append((Path(factors_dir) / path.name, _bytes(path)))
        last["DTB3"] = dtb3.dropna().index.max().strftime("%Y-%m-%d")
    return items, last


def build_vix(levels: pd.Series, calendar: pd.DatetimeIndex, factors_dir: Path) -> tuple[list[tuple[Path, bytes]], dict]:
    """`vixcls.csv` from Cboe's CLOSE, in the same format (level_pts, change_pts, filled), on SPY's trading days."""
    f = fx.FACTORS["vixcls"]
    with tempfile.TemporaryDirectory(prefix="macrolab_lab1_") as tmp:
        path = fx.write_fred_factor(f, fetch_fred.to_market_calendar(levels, calendar, f.scale,
                                                                        drop_off_calendar=True), Path(tmp))
        item = (Path(factors_dir) / path.name, _bytes(path))
    # 146(1): the placed file's last own date (Cboe rows on non-SPY days are dropped, 144(2)); Cboe's own last date is
    # `publisher_last` in the meta, never shown as the stored date.
    placed = pd.read_csv(io.BytesIO(item[1]), index_col=0)
    own = placed[placed["filled"] == 0] if "filled" in placed else placed
    return [item], {"VIX": str(own.index.max())[:10]}


def publisher_last_vix(levels: pd.Series) -> dict:
    """146(1): Cboe's own last date (kept in the meta as `publisher_last`; may be a non-trading day)."""
    return {"VIX": levels.dropna().index.max().strftime("%Y-%m-%d")}


def spy_calendar(factors_dir: Path) -> pd.DatetimeIndex:
    p = fx.factor_path("spy", factors_dir)
    if not p.exists():
        raise Lab1Error("data/factors/spy.csv is missing: lab1_yahoo builds it first (the run order, 143(5))")
    return fx.load_factor("spy", factors_dir).index


# Decision 164 (0)(2): Yahoo re-derives adjusted closes on refresh, so stored returns move by about 1e-6 on any date
# (observed up to 2.1e-6); a return that moves by more than MATERIAL is a revision of substance. One constant, for
# lab1_yahoo and the Fama–French source.
MATERIAL = 1e-5
RETURN_COLUMNS = ("r", "return", "mkt_rf", "smb", "hml", "rmw", "cma", "rf", "mom")   # return columns (164: French's too)
MATERIAL_NAMED = 3                           # the first three material rows are named


def counts(items: list[tuple[Path, bytes]]) -> tuple[int, int, int | None, list[str]]:
    """(rows added, rows revised, rows material, the first material rows as "<file> <date>") across the files, against
    what is stored (the series JSON by its returns). Revised: any column's text changed. Material (164): a return
    column moved by more than MATERIAL; None when no file holds a return column."""
    added = revised = 0
    material, named, has_return = 0, [], False
    for path, data in items:
        path = Path(path)
        if path.suffix == ".csv":
            new = pd.read_csv(io.BytesIO(data), index_col=0, dtype=str)
            old = pd.read_csv(path, index_col=0, dtype=str) if path.exists() else new.iloc[0:0]
        else:
            new = pd.DataFrame(json.loads(data.decode("utf-8"))["returns"]).set_index("date").astype(str)
            old = (pd.DataFrame(json.loads(path.read_text(encoding="utf-8"))["returns"]).set_index("date").astype(str)
                   if path.exists() else new.iloc[0:0])
        lost = old.index.difference(new.index)
        if len(lost) and path.exists():
            raise Lab1Error(f"{path.name}: the download misses {len(lost)} stored date(s) (first {lost[0]}); not written")
        added += int(len(new.index.difference(old.index)))
        common = new.index.intersection(old.index)
        revised += int((new.loc[common].fillna("") != old.loc[common].reindex(columns=new.columns).fillna("")).any(axis=1).sum())
        cols = [c for c in RETURN_COLUMNS if c in new.columns and c in old.columns]
        if cols:
            has_return = True
            a = new.loc[common, cols].apply(pd.to_numeric, errors="coerce")
            b = old.loc[common, cols].apply(pd.to_numeric, errors="coerce")
            moved = ((a - b).abs() > MATERIAL).any(axis=1)
            material += int(moved.sum())
            named += [f"{path.name} {d}" for d in moved[moved].index[:MATERIAL_NAMED]]
    return added, revised, (material if has_return else None), named[:MATERIAL_NAMED]


def prev_copy(items: list[tuple[Path, bytes]]) -> list[Path]:
    """164 (0)(3): before a write, each stored file the run will change is copied to `_prev/` beside it (one
    generation, git-ignored, as the futures import keeps `data/futures/_prev/`). A run that changes nothing copies
    nothing. Returns the copies made."""
    import shutil
    out = []
    for path, data in items:
        path = Path(path)
        if not path.exists() or path.read_bytes().replace(b"\r\n", b"\n") == data:
            continue
        dest = path.parent / "_prev" / path.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
        out.append(dest)
    return out


# ---------------------------------------------------------------------------
# Decision 143(8): the /fund staleness line
# ---------------------------------------------------------------------------

YAHOO_FACTORS = ("spy", "qqq", "mtum", "uup", "gld", "uso")
STOCK_KIND = {"yahoo_equity": "stock (Yahoo adjusted close)", "tradingview_export": "stock (TradingView export)"}
H15_FACTORS = ("dfii10", "t10yie", "dgs2", "dgs10", "dtb3")
COMPLETED_AFTER = (16, 15)                       # a New York business day is completed at 16:15 (the Yahoo rule)


def latest_completed(now, calendar: str = "us") -> "dt.date":
    """The latest completed New York business day: today from 16:15, else the business day before. `calendar` "us"
    (federal holidays plus Good Friday; the H.15 series) or "equity" (149(2): the equity-market calendar, for the funds,
    the Yahoo price factors and VIX)."""
    import datetime as dt
    from zoneinfo import ZoneInfo
    from . import futures_calendar as fc
    t = now.astimezone(ZoneInfo("America/New_York"))
    d = t.date()
    is_bd = fc.is_business_day if calendar == "equity" else fc.is_us_business_day
    if is_bd(d) and (t.hour, t.minute) >= COMPLETED_AFTER:
        return d
    d -= dt.timedelta(days=1)
    while not is_bd(d):
        d -= dt.timedelta(days=1)
    return d


def _own_last(factor_id: str, factors_dir: Path):
    """A factor's own last date: the last row (prices, DTB3), or the last row the publisher filled (FRED, VIX)."""
    p = fx.factor_path(factor_id, factors_dir)
    if not p.exists():
        return None
    df = fx.load_factor(factor_id, factors_dir)
    if "filled" in df:
        df = df[df["filled"] == 0]
    return df.index.max().date() if len(df) else None


# 146(1): the files each source writes, for its shown stored date: what the placed files hold (their last own dates),
# never a publisher date the writer dropped (Cboe's holiday rows, FRED dates beyond SPY's last day).
SOURCE_FILES = {"lab1_yahoo": (tuple(FUNDS) + tuple(BENCHMARKS), YAHOO_FACTORS + ETF_FACTORS + INDUSTRY_FACTORS), "lab1_fred": ((), H15_FACTORS),
                "vix": ((), ("vixcls",)), "ff": (("us-market",), ("ff3_daily", "ff5_daily", "ffmom_daily"))}


def missing_files(key: str, series_dir: Path | None = None, factors_dir: Path | None = None) -> list[str]:
    """Decision 190(2): the files of a source's own file set (SOURCE_FILES) not present on this machine, by name
    (series "<slug>.json", factors "<id>.csv"), in the set's order."""
    series_dir = Path(series_dir or sr.SERIES_DIR)
    factors_dir = Path(factors_dir or sr.FACTORS_DIR)
    slugs, factor_ids = SOURCE_FILES[key]
    out = [f"{s}.json" for s in slugs if not (series_dir / f"{s}.json").exists()]
    out += [fx.factor_path(k, factors_dir).name for k in factor_ids if not fx.factor_path(k, factors_dir).exists()]
    return out


def stored_last(key: str, series_dir: Path | None = None, factors_dir: Path | None = None):
    """146(1): a Lab 1 source's stored date, the oldest last own date among its placed files; None when a file is
    missing (the caller falls back to the meta)."""
    import datetime as dt
    series_dir = Path(series_dir or sr.SERIES_DIR)
    factors_dir = Path(factors_dir or sr.FACTORS_DIR)
    slugs, factor_ids = SOURCE_FILES[key]
    days = []
    for slug in slugs:
        fp = series_dir / f"{slug}.json"
        if not fp.exists():
            return None
        days.append(dt.date.fromisoformat(json.loads(fp.read_text(encoding="utf-8"))["returns"][-1]["date"]))
    for k in factor_ids:
        d = _own_last(k, factors_dir)
        if d is None:
            return None
        days.append(d)
    return min(days).isoformat() if days else None


def data_status(slug: str, now=None, series_dir: Path | None = None, factors_dir: Path | None = None,
                trend: bool = False, tsmom_last=..., aqr: bool = False, aqr_last=..., ff: bool = False,
                ff_last=..., etf: bool = False) -> dict:
    """143(8): "Data through <date>: fund <d>; factors <d>"; an input whose last date is more than one business day
    before the latest completed New York business day is named as behind (the H.15 series' normal one-business-day
    publication lag is not flagged). Never blocks."""
    import datetime as dt
    from . import futures_calendar as fc
    now = now or dt.datetime.now(dt.timezone.utc)
    series_dir = Path(series_dir or sr.SERIES_DIR)
    factors_dir = Path(factors_dir or sr.FACTORS_DIR)
    c = latest_completed(now, "equity")           # 149(2): funds, Yahoo price factors and VIX on the equity calendar
    one = fc.shift(c, -1)                         # allowed: C or the business day before
    two = fc.us_shift(latest_completed(now, "us"), -2)   # H.15: US calendar, one more business day of lag
    fund_last, vehicle, provenance = None, None, None
    fp = series_dir / f"{slug}.json"
    if not fp.exists() and slug.startswith(sr.EQUITY_PREFIX):          # 191(1.3): the Equity Lab's store
        fp = Path(sr.EQUITIES_DIR) / f"{slug}.json"
    if not fp.exists() and slug.startswith(sr.IMPORT_PREFIX):          # decision 197: an imported series
        from . import imports
        fp = imports.series_dir() / f"{slug}.json"
    if not fp.exists() and slug.startswith(sr.PORTFOLIO_PREFIX):       # decision 203: a saved portfolio
        from . import portfolio
        fp = portfolio.saved_path(slug)
    if fp.exists():
        _s = json.loads(fp.read_text(encoding="utf-8"))
        if "returns" in _s and isinstance(_s["returns"][0], dict):
            fund_last = dt.date.fromisoformat(_s["returns"][-1]["date"])
        else:                                                           # an import or portfolio record: dates beside returns
            fund_last = dt.date.fromisoformat(_s["dates"][-1])
        port = slug.startswith(sr.PORTFOLIO_PREFIX)
        vehicle = _s.get("vehicle", "portfolio" if port else "imported" if "dates" in _s else None)
        provenance = _s.get("provenance", "portfolio_lab" if port else "user_import" if "dates" in _s else None)
    names = {**{k: fx.FACTORS[k].source_id for k in YAHOO_FACTORS + H15_FACTORS}, "vixcls": "VIX"}
    lasts = {k: _own_last(k, factors_dir) for k in names}
    behind = []
    if fund_last and (slug in FUNDS or slug in BENCHMARKS) and fund_last < one:
        behind.append({"name": FUNDS.get(slug) or BENCHMARKS[slug], "last": fund_last.isoformat()})
    for k, d in lasts.items():
        limit = two if k in H15_FACTORS else one
        if d is None or d < limit:
            behind.append({"name": names[k], "last": d.isoformat() if d else None})
    known = [d for d in lasts.values() if d]
    factors_last = min(known) if known else None
    through = min([d for d in (fund_last, factors_last) if d], default=None)
    kind = (STOCK_KIND.get(provenance, "stock") if vehicle == "stock"     # 191(1.2): a stock's source by provenance
            else "benchmark" if (slug in BENCHMARKS or slug in sr.FRENCH_BENCHMARKS) else "fund")
    text = (f"Data through {through.isoformat() if through else '—'}: {kind} "
            f"{fund_last.isoformat() if fund_last else '—'}; "
            f"factors {factors_last.isoformat() if factors_last else '—'}")
    trend_last = None
    if trend:                                     # 156(6): the trend factor's date, lagging when behind the fund
        if tsmom_last is ...:
            r = fx.load_tsmom()
            tsmom_last = r.index[-1].date() if r is not None else None
        trend_last = dt.date.fromisoformat(str(tsmom_last)) if tsmom_last else None
        text += f"; trend factor {trend_last.isoformat() if trend_last else 'not built'}"
        if trend_last is None or (fund_last and trend_last < fund_last):
            behind.append({"name": "trend factor (updated by import-futures)",
                           "last": trend_last.isoformat() if trend_last else None})
    aqr_month, aqr_lag = None, None
    if aqr:                                       # 159(3): AQR's lag named once, in its own segment
        if aqr_last is ...:
            s = fx.load_aqr()
            aqr_last = str(s.dropna().index[-1]) if s is not None and len(s.dropna()) else None
        aqr_month = str(aqr_last) if aqr_last else None
        complete = last_complete_month(fund_last)
        if aqr_month is None:
            aqr_lag = -1
            text += "; AQR TSMOM not imported"
        elif complete and aqr_month < complete:
            aqr_lag = (pd.Period(complete, "M") - pd.Period(aqr_month, "M")).n
            text += (f"; AQR TSMOM {aqr_month} (published with a lag; {aqr_lag} "
                     f"{'month' if aqr_lag == 1 else 'months'} behind the fund)")
        else:
            text += f"; AQR TSMOM {aqr_month}"
    ff_month, ff_lag = None, None
    if ff or slug in sr.FRENCH_BENCHMARKS:        # 164: French's lag named once, as AQR's (159(3))
        if ff_last is ...:
            from . import french
            ff_last = french.last_month(factors_dir)
        ff_month = str(ff_last) if ff_last else None
        complete = last_complete_month(fund_last)
        if ff_month is None:
            ff_lag = -1
            text += "; Fama–French not downloaded"
        elif complete and ff_month < complete:
            ff_lag = (pd.Period(complete, "M") - pd.Period(ff_month, "M")).n
            text += (f"; Fama–French {ff_month} (published with a lag; {ff_lag} "
                     f"{'month' if ff_lag == 1 else 'months'} behind the fund)")
        else:
            text += f"; Fama–French {ff_month} (published with a lag)"
    etf_last = None
    if etf:                                       # 186(3): the ETF proxy legs' date, named lagging as the others
        legs = {k: _own_last(k, factors_dir) for k in ETF_FACTORS}
        known_legs = [d for d in legs.values() if d]
        etf_last = min(known_legs) if len(known_legs) == len(legs) else None
        text += f"; ETF proxies {etf_last.isoformat() if etf_last else 'not downloaded'}"
        for k, d in legs.items():
            if d is None or d < one:
                behind.append({"name": fx.FACTORS[k].source_id, "last": d.isoformat() if d else None})
    if behind:
        text += "; behind: " + ", ".join(f"{b['name']} ({b['last'] or 'missing'})" for b in behind)
    return {"state": "behind" if behind or aqr_lag is not None or ff_lag is not None else "current",
            "ff_lag_months": ff_lag, "ff_last": ff_month, "aqr_lag_months": aqr_lag, "text": text, "latest_completed": c.isoformat(),
            "fund_last": fund_last.isoformat() if fund_last else None,
            "factors_last": factors_last.isoformat() if factors_last else None,
            "inputs": {names[k]: (d.isoformat() if d else None) for k, d in lasts.items()}, "behind": behind,
            "trend_last": trend_last.isoformat() if trend_last else None, "aqr_last": aqr_month,
            "etf_last": etf_last.isoformat() if etf_last else None}


def last_complete_month(d) -> str | None:
    """158(2), amended by 160(1): a fund's last complete calendar month (YYYY-MM): its last date's month when no
    equity-market business day (`futures_calendar.is_business_day`, decision 149(2)) follows that date inside the month,
    else the month before. A month whose last weekday is an exchange holiday (Good Friday, Memorial Day) is complete on
    its last trading day; a calendar-dated month end (a Saturday) stays complete."""
    if d is None:
        return None
    import datetime as dt
    from . import futures_calendar as fc
    t = pd.Timestamp(d).date()
    month = pd.Period(t, "M")
    day = t + dt.timedelta(days=1)
    while day.month == t.month:
        if fc.is_business_day(day):
            return str(month - 1)
        day += dt.timedelta(days=1)
    return str(month)
