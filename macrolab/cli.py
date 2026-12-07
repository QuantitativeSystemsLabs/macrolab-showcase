"""Command line for the data milestone.

    python -m macrolab.cli fetch      # funds + all factors (needs internet)
    python -m macrolab.cli fetch-fred # FRED factors only, on SPY's dates from disk
    python -m macrolab.cli fetch-fred --from-dir <folder>   # same, from saved FRED CSVs
    python -m macrolab.cli fixture    # rebuild the Militia design-fixture series (offline)
    python -m macrolab.cli summary    # what is on disk (offline)
    python -m macrolab.cli serve      # tear sheet at http://127.0.0.1:8000 (offline)
    python -m macrolab.cli parity-fixtures   # rewrite the JS-vs-Python parity fixtures (offline)

Any download failure stops the run with a plain message (spec Section 4.2: no workarounds).
"""

from __future__ import annotations

import argparse
import csv
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import demo as _demo

_demo.preflight(sys.argv[1:])       # decision 194(1.2): `serve --demo` sets MACROLAB_DATA_DIR before any data module

import pandas as pd  # noqa: E402

from . import factors as fx  # noqa: E402
from . import fetch_fred, fetch_prices, series  # noqa: E402
from .fetch_prices import FetchError  # noqa: E402

# Daily-track funds approved in the spec (Section 4.2). `vehicle` is what we expect; the fetch
# stops if Yahoo labels the instrument differently.
FUNDS = {
    "aqmix": {"ticker": "AQMIX", "vehicle": "mutual_fund", "share_class": "I"},
    "dbmf": {"ticker": "DBMF", "vehicle": "etf", "share_class": "n/a (ETF)"},
    "kmlm": {"ticker": "KMLM", "vehicle": "etf", "share_class": "n/a (ETF)"},
}
YAHOO_TYPE = {"mutual_fund": "MUTUALFUND", "etf": "ETF"}
SOURCE_TEXT = {
    "mutual_fund": "yfinance adjusted close (NAV with distributions reinvested)",
    "etf": "yfinance adjusted close (market price with distributions reinvested; an ETF's price "
           "can differ slightly from its NAV)",
}

MILITIA_CSV = series.PROJECT_ROOT / "tests" / "fixtures" / "militia_monthly.csv"


def fund_series(slug: str, hist: fetch_prices.PriceHistory, retrieved: str) -> dict:
    cfg = FUNDS[slug]
    expected = YAHOO_TYPE[cfg["vehicle"]]
    if hist.instrument_type and hist.instrument_type != expected:
        raise FetchError(f"{hist.ticker}: Yahoo says {hist.instrument_type}, expected {expected}")
    if hist.currency != "USD":
        raise FetchError(f"{hist.ticker}: currency is {hist.currency!r}, expected USD")
    r = fetch_prices.closes_to_returns(hist.closes)
    return {
        "slug": slug,
        "name": hist.long_name or hist.ticker,
        "track": "daily",
        "frequency": "daily",
        "vehicle": cfg["vehicle"],
        "returns_basis": "net_of_fees",
        "currency": hist.currency,
        "share_class": cfg["share_class"],
        "source": SOURCE_TEXT[cfg["vehicle"]],
        "provenance": "public_daily",
        "retrieved_utc": retrieved,
        "notes": f"Ticker {hist.ticker}. First close {hist.closes.index[0]:%Y-%m-%d}; "
                 f"returns start the next trading day.",
        "returns": [{"date": f"{d:%Y-%m-%d}", "r": round(float(v), 10)} for d, v in r.items()],
    }


def cmd_fetch(_args) -> int:
    retrieved = series.utc_now_iso()
    today = datetime.now(timezone.utc).date()

    print("Funds (Yahoo Finance)")
    for slug, cfg in FUNDS.items():
        hist = fetch_prices.download(cfg["ticker"])
        s = fund_series(slug, hist, retrieved)
        path, warnings = series.save(s)
        print(f"  {cfg['ticker']:6} {hist.long_name!r}  type={hist.instrument_type}  "
              f"{s['returns'][0]['date']} → {s['returns'][-1]['date']}  N={len(s['returns'])}  → {path.name}")
        for w in warnings:
            print(f"         warning: {w}")

    print("Price factors (Yahoo Finance)")
    spy_closes = None
    for f in fx.PRICE_FACTORS:
        hist = fetch_prices.download(f.source_id)
        path = fx.write_price_factor(f, hist.closes)
        if f.id == "spy":
            spy_closes = hist.closes
        print(f"  {f.source_id:6} {hist.closes.index[0]:%Y-%m-%d} → {hist.closes.index[-1]:%Y-%m-%d}  "
              f"rows={len(hist.closes)}  → {path.name}")
    assert spy_closes is not None
    calendar = spy_closes.index

    spy_monthly = fx.monthly_from_daily(fetch_prices.closes_to_returns(spy_closes), as_of=today)
    fx._write(spy_monthly, "spy_monthly", fx.FACTORS_DIR)
    print(f"  SPY monthly (compounded from daily): {len(spy_monthly)} months, "
          f"last month complete={bool(spy_monthly['complete'].iloc[-1])}  → spy_monthly.csv")

    return fetch_fred_all(calendar)


def cmd_fetch_fred(args) -> int:
    """FRED only, using SPY's trading days already on disk as the market calendar.

    With --from-dir, reads <SERIES_ID>.csv files saved from FRED by hand instead of downloading.
    """
    if not fx.factor_path("spy").exists():
        raise FetchError("data/factors/spy.csv is missing; run the full fetch first")
    from_dir = Path(args.from_dir) if args.from_dir else None
    if from_dir and not from_dir.is_dir():
        raise FetchError(f"--from-dir {from_dir} is not a folder")
    return fetch_fred_all(fx.load_factor("spy").index, from_dir)


def fetch_fred_all(calendar: pd.DatetimeIndex, from_dir: Path | None = None) -> int:
    """Get all six FRED series, check them, and only then write any file (all or nothing)."""
    def get(series_id: str) -> pd.Series:
        text = (fetch_fred.read_local_csv(series_id, from_dir) if from_dir
                else fetch_fred.download_csv(series_id))
        return fetch_fred.parse_csv(text, series_id)

    where = f"files in {from_dir}" if from_dir else "FRED"
    print(f"FRED series from {where} (placed on SPY's trading days)")
    prepared = [(f, fetch_fred.to_market_calendar(get(f.source_id), calendar, f.scale)) for f in fx.FRED_FACTORS]
    dtb3 = get("DTB3")
    if dtb3.dropna().empty:
        raise FetchError("DTB3 has no values")

    for f, on_cal in prepared:
        path = fx.write_fred_factor(f, on_cal)
        print(f"  {f.source_id:7} {on_cal.index[0]:%Y-%m-%d} → {on_cal.index[-1]:%Y-%m-%d}  "
              f"rows={len(on_cal)}  filled={int(on_cal['filled'].sum())}  → {path.name}")
    path = fx.write_dtb3(dtb3)
    valid = dtb3.dropna()
    print(f"  DTB3    {valid.index[0]:%Y-%m-%d} → {valid.index[-1]:%Y-%m-%d}  quotes={len(valid)}  "
          f"(raw FRED dates; risk-free rules applied when used)  → {path.name}")
    return 0


def militia_fixture_series() -> dict:
    rows = []
    with open(MILITIA_CSV, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            month_end = pd.Period(year=int(row["year"]), month=int(row["month"]), freq="M").to_timestamp(how="end")
            rows.append({"date": f"{month_end:%Y-%m-%d}", "r": round(float(row["return_pct"]) / 100.0, 6)})
    return {
        "slug": "militia-fixture",
        "name": "Militia Capital published monthly table (design fixture)",
        "track": "monthly",
        "frequency": "monthly",
        "vehicle": "fixture",
        "returns_basis": "net_of_fees",
        "currency": "USD",
        "share_class": "not stated",
        "source": "militiacapital.com published monthly table, as of 2026-10-31 "
                  "(copied into tests/fixtures/militia_monthly.csv)",
        "provenance": "published_table",
        "retrieved_utc": "2026-10-31T00:00:00Z",
        "notes": "DESIGN FIXTURE, not a fund record. Used for compounding and drawdown tests only, "
                 "not for matching Militia's statistics. Months are rounded to 0.1%, so compounded "
                 "yearly totals match the published ones only to about ±0.2 percentage points. "
                 "Dates are month-ends.",
        "returns": rows,
    }


def cmd_fixture(_args) -> int:
    path, warnings = series.save(militia_fixture_series())
    print(f"wrote {path}  N={len(militia_fixture_series()['returns'])}")
    for w in warnings:
        print(f"  warning: {w}")
    return 0


def cmd_summary(_args) -> int:
    print("Series")
    for slug in series.list_slugs():
        s = series.load(slug)
        r = s["returns"]
        print(f"  {slug:16} {s['frequency']:8} {s['provenance']:16} "
              f"{r[0]['date']} → {r[-1]['date']}  N={len(r)}")
    print("Factors")
    for p in sorted(fx.FACTORS_DIR.glob("*.csv")):
        df = pd.read_csv(p)
        extra = f"  filled={int(df['filled'].sum())}" if "filled" in df else ""
        print(f"  {p.stem:12} {df.iloc[0, 0]} → {df.iloc[-1, 0]}  rows={len(df)}{extra}")
    return 0


def cmd_fetch_curves(args) -> int:
    """Lab 2 (L2-1): fetch the official end-of-day curves into data/curves/ (or read --from-dir)."""
    from . import curves

    codes = [args.country] if args.country else curves.AVAILABLE + ["ecb"]
    from_dir = Path(args.from_dir) if args.from_dir else None
    status = 0
    if args.country in ("us_real", "uk_real"):          # L2-6a (decision 64): real and implied-inflation curves
        from . import curves_real as cr
        try:
            if args.country == "us_real":
                import os
                cache = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "macrolab" / "real_raw" / "us_real"
                r = cr.fetch_us_real(from_dir=from_dir, cache_dir=None if from_dir else cache)
                print(f"  us_real: {r['rows']} rows; extra tenors {r['extra'] or 'none'}; files {r['sizes']}")
                for t, h in r["history"].items():
                    print(f"    {t}: {h['first']} -> {h['last']}, gaps {len(h['gaps'])}")
            else:
                r = cr.fetch_uk_real(from_dir=from_dir, latest_zip=Path(args.latest_zip) if args.latest_zip else None)
                print(f"  uk_real: {r['uk_real']}; uk_inflation: {r['uk_inflation']}; files {r['sizes']}")
        except curves.CurveError as exc:
            print(f"  {args.country}: STOPPED: {exc}", file=sys.stderr)
            return 1
        return 0
    for code in codes:
        try:
            if code == "ecb":
                path = curves.fetch_ecb(from_dir=from_dir / "ecb" if from_dir else None)
                df, meta = curves.load_ecb()
                print(f"  ecb: months {df.index[0]} -> {df.index[-1]}  rows={len(df)}  series={list(df.columns)}  "
                      f"-> {path.relative_to(series.PROJECT_ROOT)}")
                continue
            path = curves.fetch_country(code, from_dir=from_dir)
            df, meta = curves.load_curve(code)
            print(f"  {code}: {meta['first_date']} -> {meta['last_date']}  rows={meta['rows']}  "
                  f"tenors={len(meta['tenors'])}  -> {path.relative_to(series.PROJECT_ROOT)}")
        except curves.CurveError as exc:
            print(f"  {code}: STOPPED: {exc}", file=sys.stderr)
            status = 1
    return status


def cmd_fetch_policy(args) -> int:
    """Lab 2 (L2-3): central-bank policy rates into data/policy/ (or read --from-dir <folder>/<bank>/)."""
    from . import policy

    codes = [args.bank] if args.bank else list(policy.BANKS)
    from_dir = Path(args.from_dir) if args.from_dir else None
    status = 0
    for code in codes:
        try:
            path = policy.fetch(code, from_dir=from_dir)
            rows, monthly, meta = policy.load(code)
            print(f"  {code}: rows={len(rows)} months={len(monthly)} first={meta['first_date']} "
                  f"-> {path.relative_to(series.PROJECT_ROOT)}")
        except policy.CurveError as exc:
            print(f"  {code}: STOPPED: {exc}", file=sys.stderr)
            status = 1
    return status


def cmd_fetch_us_cmt(args) -> int:
    """Lab 2: FRED Treasury constant-maturity history for the US curve before 1990, with the overlap check."""
    from . import us_cmt

    path = us_cmt.fetch(from_dir=Path(args.from_dir) if args.from_dir else None)
    meta = us_cmt.load()[1]
    for t, o in meta["overlap"].items():
        print(f"  {t:4} matched={o['matched_dates']:5}  max|diff|={o['max_abs_diff_bp']:.2f} bp  "
              f"exact={o['share_exact_2dp']:.4f}  >1bp={o['share_over_1bp']:.4f}  splice={o['splice']}")
    print(f"  -> {path.relative_to(series.PROJECT_ROOT)}")
    return 0


def cmd_fetch_us_macro(args) -> int:
    """Lab 2 (L2-4): US macro panel. --vintages fetches the as-known vintages through the FRED API (needs FRED_API_KEY in
    the environment; the key is never printed). Without --vintages only --from-dir (saved FRED CSVs) is accepted:
    the revised files come from BLS and BEA through the refresh workflow (decision 95(5))."""
    from . import macro_us

    if args.vintages:
        try:
            for p in macro_us.fetch_vintages():
                print(f"  vintages -> {p.relative_to(series.PROJECT_ROOT)}")
        except macro_us.CurveError as exc:
            print(f"  STOPPED: {exc}", file=sys.stderr)
            return 1
        return 0
    if not args.from_dir:
        # Decision 95(5): a live FRED download would overwrite the publishers' BLS/BEA files and metas.
        print("  REFUSED: fetch-us-macro without --vintages needs --from-dir (decision 95(5)). The revised US files "
              "come from the original publishers (BLS, BEA) through the refresh workflow on GitHub Actions; a live "
              "FRED download would overwrite them and their metas with FRED copies.", file=sys.stderr)
        return 2
    for p in macro_us.fetch_revised(from_dir=Path(args.from_dir)):
        print(f"  revised -> {p.relative_to(series.PROJECT_ROOT)}")
    return 0


def cmd_fetch_intl_macro(args) -> int:
    """Lab 2 (L2-5): OECD editions (as-known) and KEI (revised) for uk, de, fr, it, jp and the euro area; one request
    at a time, at least 10 seconds apart, stopping on the first refusal (decision 40)."""
    from . import macro_intl as mi

    if args.from_dir:
        try:
            for p in mi.load_from_dir(Path(args.from_dir)):
                print(f"  loaded -> {p.relative_to(series.PROJECT_ROOT)}")
        except mi.CurveError as exc:
            print(f"  REFUSED: {exc}", file=sys.stderr)
            return 1
        return 0
    req = mi.Requester()
    countries = [args.country] if args.country else list(mi.COUNTRIES)
    try:
        if not args.country:   # revised values (KEI) first (decision 40)
            for p in mi.fetch_kei(req):
                print(f"  revised -> {p.relative_to(series.PROJECT_ROOT)}", flush=True)
        for c in countries:
            for p in mi.fetch_country(c, req):
                print(f"  editions -> {p.relative_to(series.PROJECT_ROOT)}  (requests so far {req.count}, "
                      f"{req.bytes / 1e6:.2f} MB)", flush=True)
    except mi.CurveError as exc:
        print(f"  STOPPED: {exc}", file=sys.stderr)
        return 1
    finally:
        print(f"  total requests {req.count}, {req.bytes / 1e6:.2f} MB, HTTP 429 answers "
              f"{sum(1 for _, c, _ in req.log if c == 429)}, empty blocks {sum(1 for *_, n in req.log if n == 'empty')}")
    return 0


def cmd_parity_fixtures(args) -> int:
    """Rewrite the JavaScript-versus-Python parity fixtures from the stats module (Milestone 3b). `--rolling-only`
    (decision 181) writes only tests/fixtures/parity/rolling12.json, leaving parity.json as it is."""
    from . import parity

    paths = [parity.write_rolling()] if getattr(args, "rolling_only", False) else [parity.write(), parity.write_rolling()]
    for path in paths:
        print(f"wrote {path.relative_to(series.PROJECT_ROOT)}")
    return 0


def cmd_fetch_uk_macro(args) -> int:
    """Lab 2, L2-5c-2: ONS current series and every previous version (one request every 2 s, stop on the first
    error, resume skips files already downloaded), then storage in data/macro/uk/ons/ (decisions 54, 55)."""
    from . import macro_uk

    raw = Path(args.raw_dir) if args.raw_dir else macro_uk.RAW_DIR
    if not args.store_only:
        try:
            stats = macro_uk.fetch_history(raw)
        except macro_uk.UkError as exc:
            print(f"  STOPPED: {exc}", file=sys.stderr)
            return 1
        print(f"  downloaded: {stats['requests']} requests, {stats['bytes'] / 1e6:.2f} MB, {stats['skipped']} files "
              f"already present (raw files in {raw})")
    for p in macro_uk.store(raw, accessed=args.accessed):
        print(f"  stored -> {p.relative_to(series.DATA_DIR)}")
    return 0


def cmd_fetch_ea_macro(args) -> int:
    """Lab 2, L2-5c-3: Eurostat current values for the euro area, Germany, France and Italy (decision 56)."""
    import os

    from . import macro_ea

    if args.dry_run:
        reqs = [("ei_lm_m_vtg content constraint (metadata)", macro_ea.constraint_url("ei_lm_m_vtg"))]
        reqs += macro_ea.requests("<latest revdate>")
        for n, u in reqs:
            print(f"  {n}: {u}")
        print(f"  {len(reqs)} requests")
        return 0
    raw = series.RAW_ROOT / "eurostat_raw"                     # MACROLAB_RAW_DIR or %LOCALAPPDATA% (decision 73 C1)
    if args.store_only:
        paths = macro_ea.store_from_raw(raw, accessed=args.accessed)
        if (raw / "prc_hicp_fpd.json").exists():                 # L2-5c-4 as-known answers present
            paths += macro_ea.store_asknown_from_raw(raw, accessed=args.accessed)
        for p in paths:
            print(f"  stored -> {p.relative_to(series.DATA_DIR)}")
        return 0
    try:
        stats = macro_ea.fetch(raw)
    except macro_ea.EaError as exc:
        print(f"  STOPPED: {exc}", file=sys.stderr)
        return 1
    print(f"  {len(stats['requests'])} requests, {stats['bytes'] / 1e3:.1f} KB; latest vintage {stats['latest_revdate']}")
    return 0


def cmd_calendar_unlisted(args) -> int:
    """Decision 166(C)(3): the stored titles not in calendar_types.json, so typing a new batch is one command and one
    table edit. Reads the local calendar only; no request."""
    from . import calendar as cal
    if not (cal.CAL_DIR / "events.csv").exists():
        print("No release calendar stored on this machine.")
        return 0
    titles = cal.unlisted_titles(cal.load_events().to_dict("records"))
    for cur, title in titles:
        print(f"{cur} | {title}")
    print(f"{len(titles)} unlisted title{'' if len(titles) == 1 else 's'} (add them to macrolab/calendar_types.json)")
    return 0


def cmd_fetch_calendar(args) -> int:
    """Lab 2, release calendar C-1: Forex Factory's weekly export (decisions 58, 59), live or from saved files."""
    import os

    from . import calendar as cal

    def show(name, parsed):
        print(f"  {name}: week {parsed.week} to {parsed.week + __import__('datetime').timedelta(days=6)}, "
              f"{len(parsed.events)} events, {len(parsed.duplicates)} duplicates, "
              f"{len(parsed.unlisted_titles)} unlisted titles (typed 'other')")

    try:
        if args.from_dir:
            folder = Path(args.from_dir)
            if list(folder.glob("*.json")):
                for name, parsed in cal.import_from_dir(folder):
                    show(name, parsed)
            # Decision 110 A10: a saved calendar page (*.html) goes to the actuals store (trigger from-dir)
            from . import calendar_page as cp
            for r in cp.import_pages(folder):
                print(f"  {r['file']}: {r['result']}, {r.get('events', 0)} events, {r.get('with_actual', 0)} with an "
                      f"actual, {r.get('page_only', 0)} page-only")
            if not list(folder.glob("*.json")) and not list(folder.glob("*.htm*")):
                raise cal.CalendarError(f"no .json or .html files in {folder}")
            return 0
        if args.dry_run:
            for i, (_, what) in enumerate(cal.LIVE_PLAN, 1):
                print(f"  {i}. {what}")
            print(f"  {len(cal.LIVE_PLAN)} requests")
            return 0
        tmp = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "macrolab" / "calendar_raw"
        show("download", cal.fetch_live(tmp))
        return 0
    except cal.CalendarError as exc:
        print(f"  STOPPED: {exc}", file=sys.stderr)
        return 1


def cmd_update(args) -> int:
    """Lab 2, L2-5b: the incremental refresh (decisions 45, 48-51). Writes data/, never commits."""
    from . import update

    runner = update.on_runner()
    if args.full_history:                       # decision 76(7): one approved run on a GitHub runner
        key, parts = update.FULL_HISTORY_CHOICES[args.full_history]
        if not runner:
            print("  refused: --full-history runs only on a GitHub runner (the refresh workflow)", file=sys.stderr)
            return 1
        reqs = update.full_history_plan(key, update.Env().now(), parts)
        if len(reqs) > update.FULL_HISTORY_LIMITS[key]:
            print(f"  refused: {len(reqs)} requests planned for {key}, more than {update.FULL_HISTORY_LIMITS[key]}",
                  file=sys.stderr)
            return 1
        res = update.run("actions", sources=[key], dry_run=args.dry_run, full_history=True, parts=parts)
        return res.exit_code or 0
    keys, refused = update.select_sources(args.source, local_override=args.local_override)
    for msg in refused:
        print(f"  refused: {msg}", file=sys.stderr)
    if not keys:
        return 1 if refused else 0
    owner = "actions" if runner else ("scheduled" if args.scheduled else "cli")
    res = update.run(owner, sources=keys, force=args.force, dry_run=args.dry_run,
                     local_override=bool(args.local_override and not runner))
    if refused and not res.exit_code:
        res.exit_code = 1
    if res.lock_held and owner == "cli":
        print("  refused: another refresh or session holds the lock (python -m macrolab.cli lock status)",
              file=sys.stderr)
    return res.exit_code or 0


def cmd_sync(args) -> int:
    """Decision 73, Stage 2a: fast-forward main from GitHub (only when safe), then the local calendar update. The
    scheduled task runs `pythonw -m macrolab.cli sync --scheduled`."""
    from . import sync

    owner = "scheduled" if args.scheduled else "cli"
    res = sync.refresh(owner, trigger="scheduled" if args.scheduled else "cli")
    if args.scheduled:                      # decision 80(1): dispatch a dropped scheduled refresh (Beelink only)
        from . import fallback
        try:
            fallback.check()
        except Exception as exc:            # noqa: BLE001 - the fallback must never fail the sync
            print(f"fallback check failed: {exc}")
    return res.exit_code or 0


def cmd_generate_synthetic(args) -> int:
    """Decision 80, M7-1: write data/synthetic/<archetype>-<seed>[-spy].json (module D, Section 8 D)."""
    from . import synthetic as syn

    try:
        path, changed = syn.write(args.archetype, args.seed, args.driver)
    except (syn.SyntheticError, FileNotFoundError) as exc:
        print(f"  refused: {exc}", file=sys.stderr)
        return 1
    print(f"  {path} ({'written' if changed else 'unchanged, identical bytes'})")
    return 0


def cmd_generate_panel(args) -> int:
    """Decision 81, M7-2: write data/synthetic/panels/<name>-<seed>.json (Lab 3's prototype reads it as is)."""
    from . import synthetic as syn

    try:
        path, changed = syn.write_panel(args.name, args.seed)
    except (syn.SyntheticError, FileNotFoundError) as exc:
        print(f"  refused: {exc}", file=sys.stderr)
        return 1
    print(f"  {path} ({'written' if changed else 'unchanged, identical bytes'}, {path.stat().st_size:,} bytes)")
    return 0


def cmd_synthetic_fixture(args) -> int:
    """Decision 81(3): write tests/fixtures/synthetic/reference.json; on the Beelink only, like the parity fixtures."""
    import json
    import os

    from . import synthetic as syn

    if (os.environ.get("COMPUTERNAME") or "").upper() != syn.REFERENCE_MACHINE:
        print("  refused: the synthetic reference fixture is regenerated only on the Beelink (LABORATORY)",
              file=sys.stderr)
        return 1
    syn.REFERENCE_PATH.parent.mkdir(parents=True, exist_ok=True)
    syn.REFERENCE_PATH.write_text(json.dumps(syn.reference_values(), indent=1) + chr(10), encoding="utf-8")
    print(f"  {syn.REFERENCE_PATH}")
    return 0


def cmd_import_futures(args) -> int:
    """Lab 3, L3-0 (decision 115): import Anvith's TradingView exports (24 futures files and DXY.csv) into data/futures/.
    No request: the files come from his exports. The report lists the method, rolls and every roll-guard flag."""
    import datetime as _d
    import json as _json
    from . import futures_import as fi
    exported = None
    if args.exported:
        exported = _d.datetime.fromisoformat(args.exported).replace(tzinfo=fi.NY)
    write = not args.dry_run
    if args.rebuild_tsmom:                                            # decision 154(4): the TSMOM factor, from the store
        return _write_tsmom(write)
    if args.rebuild_dxy:                                              # decision 147(b): once, from the stored closes
        try:
            r = fi.rebuild_dxy(write=write)
        except (fi.ImportError_, OSError) as exc:
            print(f"  refused: {exc}; nothing written", file=sys.stderr)
            return 1
        d = [x["date"] for x in r["dropped_non_cme"]]
        print(f"DXY rebuilt on CME trading days: {r['rows_before']} rows before, {r['rows_after']} after; "
              f"{len(d)} non-CME rows dropped" + (f" ({', '.join(d[:3])} … {', '.join(d[-3:])})" if d else "")
              + ("" if write else " (dry run: nothing written)"))
        return 0
    inbox_files = fi.INBOX.is_dir() and any(p.is_file() for p in fi.INBOX.iterdir())
    try:
        if not args.from_dir and inbox_files:
            s = fi.import_inbox(exported=exported, write=write)       # decision 125, Part B: the weekly routine
        else:
            folder = Path(args.from_dir) if args.from_dir else fi.RAW_DIR
            reports = fi.import_dir(folder, exported=exported, write=write)
            for k, r in reports.items():
                if "missing" not in r and "refused" not in r and k != "DXY":
                    print(f"  {k}: {r['method']}, {r['first_date']} to {r['last_date']}, {r['rolls']} rolls, "
                          f"{len(r['guard_flags'])} guard flags")
            s = fi.summary(reports, [], source=str(folder))
            if write:
                fi.LAST_LOG.parent.mkdir(parents=True, exist_ok=True)
                fi.LAST_LOG.write_text(_json.dumps(s, indent=1), encoding="utf-8")
    except (fi.ImportError_, ValueError, OSError) as exc:
        print(f"  refused: {exc}; nothing written", file=sys.stderr)
        return 1
    if args.dry_run:
        print("Dry run: nothing written, no file moved.")
    for line in fi.summary_lines(s):
        print(line)
    if s.get("moved_to"):
        print(f"Processed files moved to {s['moved_to']}")
    bad = [k for k, r in s["roots"].items() if r["status"] != "ok"] or s["refused_files"]
    if write:
        _write_tsmom(True)                                            # 154(4): at the end of every import run
    return 1 if bad else 0


def _write_tsmom(write: bool) -> int:
    """Decision 154(4): data/futures/tsmom.json (git-ignored), the 12-futures TSMOM factor and its sectors."""
    from . import cta_trend as ct
    if not write:
        d = ct.build()
        print(f"TSMOM factor (dry run): {d['dates'][0] if d['dates'] else '-'} to {d['dates'][-1] if d['dates'] else '-'}, "
              f"{len(d['dates'])} days; nothing written")
        return 0
    r = ct.write()
    print(f"TSMOM factor written: {r['path']} ({r['first_date']} to {r['last_date']}, {r['rows']} days)")
    return 0


def cmd_import_instrument(args) -> int:
    """Lab 3 (decisions 113(3)(e), 119(5)): import any return or price series into data/instruments/<slug>.json
    (git-ignored) with its declared fields (blueprint v1.1 §2.4). No request: the file is Anvith's."""
    from . import instrument_import as ii
    d = ii.Declared(slug=args.slug, name=args.name or args.slug, instrument_type=args.type, series=args.series,
                    basis=args.basis, frequency=args.frequency, currency=args.currency, close_tz=args.close_tz,
                    return_unit=args.return_unit)
    try:
        inst = ii.import_file(Path(args.file), d)
    except (ii.Refused, OSError) as exc:
        print(f"  refused: {exc}; nothing written", file=sys.stderr)
        return 1
    print(f"  {d.slug}: {len(inst.returns)} returns, {inst.dates[0]} to {inst.dates[-1]}; "
          f"{'excess return (futures)' if inst.excess_return else 'regressions use the return minus the risk-free rate'}"
          + (f"; {len(inst.gaps)} gaps" if inst.gaps else ""))
    return 0


def cmd_import_stock(args) -> int:
    """Decision 186(2): a TradingView daily export of a US stock; since 191(1.2) into the Equity Lab's store,
    data/equities/eq-<ticker>.json with its liquidity sidecar (git-ignored). Prices only: the library file is written
    only by the page."""
    from . import equities as eq
    from . import stock_import as si
    try:
        rep = si.import_file(Path(args.file), args.ticker, args.name, args.basis, args.exchange)
        eq.write_tradingview_bars(Path(args.file), rep["slug"], False, eq.store_dir())
    except (si.Refused, OSError) as exc:
        print(f"  refused: {exc}; nothing written", file=sys.stderr)
        return 1
    print(f"  {rep['slug']}: {rep['rows']} rows, {rep['first']} to {rep['last']}, {rep['returns']} returns "
          f"({'written' if rep['changed'] else 'unchanged'}); basis {rep['basis']}"
          + (f"; unsettled bar {rep['dropped_unsettled']} dropped" if rep["dropped_unsettled"] else ""))
    for g in rep["gaps"]:
        print(f"  gap: {g['from']} to {g['to']} ({g['days']} calendar days; not filled)")
    for w in rep["warnings"]:
        print(f"  warning: {w}")
    return 0


def cmd_equities_migrate(args) -> int:
    """Decision 191(1.5): every stock-<t>.json in data/series/ moves to the Equity Lab's store as eq-<t>."""
    from . import equities as eq
    for r in eq.migrate():
        print("  " + (f"{r['slug']} -> {r['to']}: {r['rows']} rows, returns equal {r['returns_equal']}; Drive: "
                      f"{r['drive']}" if r["migrated"] else f"{r['slug']}: not migrated ({r['reason']})"))
    return 0


def cmd_import_private(args) -> int:
    """Milestone 6 (decision 82): write data/series/<slug>.json from its committed source table under sources/private/."""
    from .importers import bh_macro

    importers = {bh_macro.SLUG: bh_macro.write}
    try:
        path, changed = importers[args.slug]()
    except (ValueError, FileNotFoundError) as exc:
        print(f"  refused: {exc}", file=sys.stderr)
        return 1
    print(f"  {path} ({'written' if changed else 'unchanged, identical bytes'})")
    return 0


def cmd_import_aqr_tsmom(args) -> int:
    """Decision 158(1): parse AQR's TSMOM workbook (downloaded by hand) into data/factors/aqr_tsmom.csv and its meta;
    no network. Git-ignored; personal analysis, never redistributed."""
    from . import aqr_tsmom as aqr
    try:
        out = aqr.import_dir(Path(args.from_dir))
    except (aqr.AqrError, FileNotFoundError) as exc:
        print(f"  refused: {exc}", file=sys.stderr)
        return 1
    print(f"  sheet {out['sheet']!r}; columns {', '.join(out['labels'])}; {out['first_month']} to {out['last_month']} "
          f"({out['months']} months); units {out['units']}")
    print(f"  {out['csv']} ({'written' if out['changed'] else 'unchanged'})")
    return 0


def cmd_lock(args) -> int:
    """Take, release or show the data/ lock (decision 45, plan D3; CLAUDE.md session close)."""
    import json

    from . import lock

    if args.action == "status":
        info = lock.read()
        if info is None:
            print("no lock")
        else:
            stale = lock.is_stale(info)
            print(json.dumps(info) + ("  (stale: pid not running and older than 2 hours)" if stale else ""))
        return 0
    if args.action == "acquire":
        try:
            got = lock.acquire(args.owner, "lock acquire")
        except lock.LockHeld as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return 1
        print(f"lock taken by {args.owner} at {got.info['started_utc']}")
        return 0
    if args.pid is not None:                           # 192(0)(a): only a lock held by exactly this pid
        print(f"lock of pid {args.pid} released" if lock.release(pid=args.pid) else f"no lock held by pid {args.pid}")
        return 0
    print("lock released" if lock.release() else "no lock to release")
    return 0


def cmd_demo_snapshot(args) -> int:
    """Decision 194(1.1): the frozen copy of data/ the demo serves (takes the update lock; never overwrites)."""
    from . import lock
    try:
        out = _demo.snapshot()
    except _demo.DemoError as exc:
        print(f"demo-snapshot refused: {exc}", file=sys.stderr)
        return 2
    except lock.LockHeld as exc:
        print(f"demo-snapshot refused: the update lock is held ({exc}); try again when the refresh ends.",
              file=sys.stderr)
        return 2
    print(f"snapshot {out['folder']}: {out['file_count']} files, {out['total_bytes']:,} bytes; "
          f"DEMO_MANIFEST.json SHA-256 {out['manifest_sha256']}")
    return 0


def cmd_serve(args) -> int:
    """Run the tear sheet locally (Milestone 3a). Listens on this computer only (127.0.0.1). Starts one background
    refresh (owner "server", decision 48c) unless --no-refresh; the page never waits for it."""
    import uvicorn

    if getattr(args, "demo", False):
        # decision 194(1.2): the snapshot was set before import by _demo.preflight; refuse if it was not (cli.main
        # called from an interpreter that had already imported the data modules)
        try:
            folder = _demo.resolve()
        except _demo.DemoError as exc:
            print(f"MacroLab demo refused: {exc}", file=sys.stderr)
            return 2
        if not _demo.is_demo() or series.DATA_DIR.resolve() != folder:
            print("MacroLab demo refused: start it as `python -m macrolab.cli serve --demo` (the snapshot must be set "
                  "before MacroLab's modules are loaded).", file=sys.stderr)
            return 2
        args.no_refresh = True
        if args.port is None:
            args.port = _demo.DEMO_PORT
        print(f"  demo: serving the snapshot {folder.name} (read-only, no refresh)")
    elif args.port is None:
        args.port = 8000
    if not args.no_refresh:
        from . import app as web

        started = web.start_refresh("server", "start")
        print(f"  background refresh: {started.get('run_id') or started.get('message')}")
    from . import calendar_watch as cw              # decision 110 A4: the release watch lives in the server process
    print("  calendar release watch: " + ("on" if cw.WATCH.start() else "off (MACROLAB_ACTUALS_WATCH)"))
    print(f"MacroLab tear sheet: open http://127.0.0.1:{args.port}  (Ctrl+C to stop)")
    uvicorn.run("macrolab.app:app", host="127.0.0.1", port=args.port, log_level="warning")
    return 0


def cmd_fetch_auctions_jp(args) -> int:
    """Decision 98 (A-3): load Japanese auctions from saved MoF pages and the three history files in --from-dir (no
    requests). The live refresh is the local source auctions_jp."""
    import datetime as _d
    from . import auctions as au, auctions_jp as aj, update as up
    folder = Path(args.from_dir)
    if not folder.is_dir():
        print(f"not a folder: {folder}", file=sys.stderr)
        return 2
    retrieved = _d.datetime.now(_d.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    base = au.AUCTION_DIR                              # the update lock is taken by main() for every fetch-* command
    base.mkdir(parents=True, exist_ok=True)
    df, report = aj.load_from_dir(folder, retrieved, aj.load(base))
    mp = base / "jp.meta.json"
    meta = up.read_meta(mp)
    meta.update(aj.meta_fields(df, {"retrieved_utc": meta.get("retrieved_utc") or retrieved,
                                    "fetched_from": "local files (--from-dir)", "history": report["files"],
                                    "history_agreement": report["agreement"], "load_counts": report["counts"]}))
    changed = up.write_files([(base / "jp.csv", aj.csv_bytes(df)), (mp, up.meta_bytes(mp, meta))])
    print(f"  {len(df)} rows; {meta['by_status']}; {meta['by_kind']}; files changed: {len(changed)}")
    for d in report["agreement"]:
        print(f"  agreement {d['key']}: {'agree' if d['agree'] else d['diffs']}")
    return 0


def cmd_fetch_credit(args) -> int:
    """Decision 179 (brief b1): the credit-spread store (BAMLH0A0HYM2, BAA10Y) through the update engine's `credit`
    source, live (2 FRED requests) or from saved FRED CSVs (--from-dir: BAMLH0A0HYM2.csv, BAA10Y.csv). Local only;
    the merge never deletes a stored row. main() holds the update lock for every fetch-* command."""
    from . import fetch_fred, lock, update as up
    env = up.Env()
    if args.from_dir:
        folder = Path(args.from_dir)
        if not folder.is_dir():
            print(f"not a folder: {folder}", file=sys.stderr)
            return 2
        env.fred_csv = lambda sid: fetch_fred.read_local_csv(sid, folder)
        env.credit_from = "local files (--from-dir)"
    env.credit_init = bool(args.init)       # decision 180(3): only --init creates a missing store
    held = lock.Lock(lock.LOCK_PATH, lock.read() or {})     # main() releases it
    res = up.run("cli", sources=["credit"], force=True, env=env, lock_obj=held, trigger="cli")
    return res.exit_code or 0


def cmd_fetch_auctions_de(args) -> int:
    """Decision 100 (A-4): load German auctions from saved Bund Bidding System item pages and their JSON files in
    --from-dir (no requests). The live refresh is the local source auctions_de."""
    import datetime as _d
    from . import auctions as au, auctions_de as ad, update as up
    folder = Path(args.from_dir)
    if not folder.is_dir():
        print(f"not a folder: {folder}", file=sys.stderr)
        return 2
    retrieved = _d.datetime.now(_d.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    base = au.AUCTION_DIR                              # the update lock is taken by main() for every fetch-* command
    base.mkdir(parents=True, exist_ok=True)
    df, counts, read = ad.load_from_dir(folder, retrieved, ad.load(base))
    mp = base / "de.meta.json"
    meta = up.read_meta(mp)
    meta.update(ad.meta_fields(df, {"retrieved_utc": meta.get("retrieved_utc") or retrieved,
                                    "fetched_from": "local files (--from-dir)",
                                    "items_read": {**(meta.get("items_read") or {}), **read}, "load_counts": counts}))
    changed = up.write_files([(base / "de.csv", ad.csv_bytes(df)), (mp, up.meta_bytes(mp, meta))])
    print(f"  {len(df)} rows; {meta['by_status']}; {meta['by_kind']}; items {len(read)}; files changed: {len(changed)}")
    return 0


def cmd_auction_diagnostic(args) -> int:
    """Decision 97(2): auction − curve (bp) for every stored US comparison, by kind and by bill maturity bucket;
    --country jp: the Japanese auctions against the MoF JGB curve (decision 98)."""
    from . import auctions as au
    from . import curves as cv
    if getattr(args, "country", "us") == "de":
        from . import auctions_de as ad
        dd = ad.load()
        if dd is None:
            print("no German auctions stored (data/auctions/de.csv)", file=sys.stderr)
            return 1
        aaa = cv.load_curve("ea_aaa")[0] if cv.curve_path("ea_aaa").exists() else None
        res = ad.diagnostic(dd, cv.load_curve("de")[0], aaa)
        f = lambda x: "     -" if x is None else f"{x:+6.2f}"
        for k, v in res["by_kind"].items():
            print(f"  {k:<8} {v['count']:>5} {f(v['median'])} {f(v['mean'])} {f(v['p10'])} {f(v['p90'])}")
        for reason, n in res["no_comparison"].items():
            print(f"  no comparison ({n}): {reason}")
        return 0
    if getattr(args, "country", "us") == "jp":
        from . import auctions_jp as aj
        dj = aj.load()
        if dj is None:
            print("no Japanese auctions stored (data/auctions/jp.csv)", file=sys.stderr)
            return 1
        for since in (None, "2016-01-01"):
            print(f"since {since or 'the first stored auction'}:")
            for k, v in aj.diagnostic(dj, cv.load_curve("jp")[0], since).items():
                f = lambda x: "     -" if x is None else f"{x:+6.2f}"
                print(f"  {k:<8} {v['count']:>5} {f(v['median'])} {f(v['mean'])} {f(v['p10'])} {f(v['p90'])}"
                      f"  held {v['held_at_end']}")
        return 0

    df = au.load()
    if df is None:
        print("no auctions stored (data/auctions/us.csv)", file=sys.stderr)
        return 1
    d = au.diagnostic(df, cv.load_curve("us")[0], cv.load_curve("us_real")[0])
    f = lambda v: "     -" if v is None else f"{v:+6.2f}"
    print(f"{'kind':<20} {'n':>4} {'median':>7} {'mean':>7} {'p10':>7} {'p90':>7}  held_at_end  earlier_curve")
    for k, v in d["kinds"].items():
        print(f"{k:<20} {v['count']:>4} {f(v['median']):>7} {f(v['mean']):>7} {f(v['p10']):>7} {f(v['p90']):>7}"
              f"  {v['held_at_end']:>11}  {v['earlier_curve_date']:>13}")
    print("bills and CMBs by remaining maturity:")
    for k, v in d["bill_buckets"].items():
        print(f"  {k:<18} {v['count']:>4} {f(v['median']):>7} {f(v['mean']):>7} {f(v['p10']):>7} {f(v['p90']):>7}"
              f"  {v['held_at_end']:>11}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="macrolab.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("serve", help="run the tear sheet at http://127.0.0.1:8000")
    p.add_argument("--port", type=int, default=None, help="default 8000; 8001 with --demo")
    p.add_argument("--no-refresh", action="store_true", help="do not start the background refresh")
    p.add_argument("--demo", action="store_true",
                   help="decision 194(1): the frozen snapshot demo/CURRENT names, read-only, no refresh, port 8001")
    p.set_defaults(func=cmd_serve)
    p = sub.add_parser("demo-snapshot", help="decision 194(1.1): copy data/ to demo/data_<YYYYMMDD>/ for serve --demo")
    p.set_defaults(func=cmd_demo_snapshot)
    p = sub.add_parser("update", help="Lab 2: incremental refresh of curves, policy rates, ECB IRS and US macro")
    from . import update as _up                         # 192(0)(d): every source key, never a hard-coded list
    p.add_argument("--source", nargs="+", choices=list(_up.SOURCES))
    p.add_argument("--scheduled", action="store_true", help="run as the scheduled task (skips if the lock is held)")
    p.add_argument("--force", action="store_true", help="ignore the skip-if-current rule (command line only)")
    p.add_argument("--dry-run", action="store_true", help="list the requests a run would send now; send nothing")
    p.add_argument("--full-history", choices=["fed", "bls", "us_macro"],
                   help="decisions 76(7), 77: the approved one-time history download (GitHub runner only); "
                        "us_macro = BLS and BEA together, bls = BLS only")
    p.add_argument("--local-override", action="store_true",
                   help="emergencies only (decision 73): run cloud sources on this machine; the run log records it")
    p.set_defaults(func=cmd_update)
    p = sub.add_parser("generate-synthetic", help="write a synthetic series (module D, decision 80) to data/synthetic/")
    p.add_argument("archetype", choices=["low-exposure", "high-beta", "short-volatility"])
    p.add_argument("--seed", type=int, required=True)
    p.add_argument("--driver", choices=["simulated", "spy"], default="simulated",
                   help="the market driver: simulated (default) or the stored SPY returns, labelled so")
    p.set_defaults(func=cmd_generate_synthetic)
    p = sub.add_parser("import-futures", help="Lab 3: import the TradingView futures exports and DXY (decision 115)")
    p.add_argument("--from-dir", help="the export folder (default sources/private/raw/futures/)")
    p.add_argument("--exported", help="the export time, New York (YYYY-MM-DDTHH:MM); default the files' times")
    p.add_argument("--dry-run", action="store_true", help="read, check and summarise; write and move nothing")
    p.add_argument("--rebuild-dxy", action="store_true",
                   help="rebuild DXY's returns from its stored closes on CME trading days (decision 147(b)); no file read")
    p.add_argument("--rebuild-tsmom", action="store_true",
                   help="rebuild data/futures/tsmom.json, the 12-futures TSMOM factor, from the store (decision 154(4))")
    p.set_defaults(func=cmd_import_futures)
    p = sub.add_parser("import-instrument", help="Lab 3: import any return or price series with its declared fields")
    p.add_argument("file", help="a CSV: a date column (YYYY-MM-DD) and one value column")
    p.add_argument("--slug", required=True)
    p.add_argument("--name")
    p.add_argument("--type", required=True, choices=["futures", "stock", "ETF", "bond", "other"])
    p.add_argument("--series", required=True, choices=["price", "return"])
    p.add_argument("--basis", required=True, choices=["total", "price"])
    p.add_argument("--frequency", default="daily", choices=["daily", "weekly", "monthly"])
    p.add_argument("--currency", default="USD")
    p.add_argument("--close-tz", dest="close_tz", default="America/New_York")
    p.add_argument("--return-unit", dest="return_unit", choices=["percent", "decimal"])
    p.set_defaults(func=cmd_import_instrument)
    p = sub.add_parser("import-aqr-tsmom", help="Lab 1: import AQR's TSMOM factors workbook (decision 158; no network)")
    p.add_argument("--from-dir", required=True, help="the folder holding the one .xlsx (sources/private/raw/aqr/)")
    p.set_defaults(func=cmd_import_aqr_tsmom)
    p = sub.add_parser("import-stock", help="Equity Lab: a US stock's TradingView daily export into data/equities/ "
                                            "(decisions 186, 191)")
    p.add_argument("file", help="the TradingView CSV (sources/private/raw/tradingview/)")
    p.add_argument("--ticker", required=True)
    p.add_argument("--name", help="the series name (default: the ticker)")
    p.add_argument("--basis", default="total", choices=["total", "price"],
                   help="total: TradingView's dividend adjustment on (the default); price: off")
    p.add_argument("--exchange", choices=["NASDAQ", "NYSE", "AMEX", "NYSEARCA", "BATS"],
                   help="the listing's exchange; required when the file name does not give it (decision 187(4))")
    p.set_defaults(func=cmd_import_stock)
    p = sub.add_parser("equities-migrate", help="Equity Lab: move data/series/stock-*.json into data/equities/ (191(1.5))")
    p.set_defaults(func=cmd_equities_migrate)
    p = sub.add_parser("import-private", help="write a private-fund series from its source table (Milestone 6)")
    p.add_argument("slug", choices=["bh-macro-usd"])
    p.set_defaults(func=cmd_import_private)
    p = sub.add_parser("generate-panel", help="write a synthetic multi-factor panel with known truth (decision 81)")
    p.add_argument("name", choices=["default"])
    p.add_argument("--seed", type=int, required=True)
    p.set_defaults(func=cmd_generate_panel)
    p = sub.add_parser("synthetic-fixture", help="write the cross-machine synthetic reference fixture (Beelink only)")
    p.set_defaults(func=cmd_synthetic_fixture)
    p = sub.add_parser("sync", help="fast-forward main from GitHub, then the local calendar update (decision 73)")
    p.add_argument("--scheduled", action="store_true", help="run as the scheduled task (skips if the lock is held)")
    p.set_defaults(func=cmd_sync)
    p = sub.add_parser("fetch-uk-macro", help="Lab 2: ONS UK series and their previous versions (L2-5c-2)")
    p.add_argument("--raw-dir", help="folder for the raw ONS downloads (default: %%LOCALAPPDATA%%\\macrolab\\ons_raw)")
    p.add_argument("--store-only", action="store_true", help="build data/macro/uk/ons/ from the raw folder; no requests")
    p.add_argument("--accessed", help="YYYY-MM-DD written as the retrieval date (tests; default: now)")
    p.set_defaults(func=cmd_fetch_uk_macro)
    p = sub.add_parser("fetch-ea-macro", help="Lab 2: Eurostat euro-area, DE, FR, IT current values (L2-5c-3)")
    p.add_argument("--dry-run", action="store_true", help="list the requests; send nothing")
    p.add_argument("--store-only", action="store_true", help="store from the raw answers already downloaded")
    p.add_argument("--accessed", help="YYYY-MM-DD written as the access date (tests; default: the raw files' date)")
    p.set_defaults(func=cmd_fetch_ea_macro)
    p = sub.add_parser("fetch-calendar", help="Lab 2: Forex Factory weekly export, personal local use (C-1)")
    p.add_argument("--from-dir", help="import export files saved from a browser (no requests)")
    p.add_argument("--dry-run", action="store_true", help="list the requests; send nothing")
    p.set_defaults(func=cmd_fetch_calendar)
    p = sub.add_parser("calendar-unlisted", help="Lab 2: list the stored calendar titles without a type (decision 166)")
    p.set_defaults(func=cmd_calendar_unlisted)
    p = sub.add_parser("lock", help="take, release or show the data/ lock")
    p.add_argument("action", choices=["acquire", "release", "status"])
    p.add_argument("--owner", default="claude-code", choices=["scheduled", "cli", "server", "claude-code"])
    p.add_argument("--pid", type=int, help="release: only a lock held by exactly this pid (decision 192(0)(a))")
    p.set_defaults(func=cmd_lock)
    p = sub.add_parser("fetch-auctions-jp", help="Auctions (decision 98, A-3): Japanese auctions from saved MoF pages")
    p.add_argument("--from-dir", required=True, help="folder with cal_/ann_/res_*.html and the three .xls files")
    p.set_defaults(func=cmd_fetch_auctions_jp)
    p = sub.add_parser("fetch-auctions-de", help="Auctions (decision 100, A-4): German auctions from saved pages")
    p.add_argument("--from-dir", required=True, help="folder with saved item pages (*.html) and <stem>-<x…-data>.json")
    p.set_defaults(func=cmd_fetch_auctions_de)
    p = sub.add_parser("fetch-credit", help="Decision 179: the credit-spread store (BAMLH0A0HYM2, BAA10Y), local")
    p.add_argument("--from-dir", help="load BAMLH0A0HYM2.csv and BAA10Y.csv saved from FRED instead of downloading")
    p.add_argument("--init", action="store_true",
                   help="decision 180(3): create a missing store (copy data/credit/ from the Beelink first; an existing "
                        "store is left untouched)")
    p.set_defaults(func=cmd_fetch_credit)
    p = sub.add_parser("auction-diagnostic", help="Auctions (decision 97(2)): auction minus curve by kind, in bp")
    p.add_argument("--country", choices=["us", "jp", "de"], default="us")
    p.set_defaults(func=cmd_auction_diagnostic)
    p = sub.add_parser("fetch-us-macro", help="Lab 2: US macro panel (revised; --vintages needs FRED_API_KEY)")
    p.add_argument("--from-dir", help="read <SERIES>.csv files saved from FRED instead of downloading")
    p.add_argument("--vintages", action="store_true", help="fetch as-known vintages through the FRED API")
    p.set_defaults(func=cmd_fetch_us_macro)
    p = sub.add_parser("fetch-intl-macro", help="Lab 2: OECD macro editions and KEI for uk, de, fr, it, jp, ea")
    p.add_argument("--country", choices=["uk", "de", "fr", "it", "jp", "ea"])
    p.add_argument("--from-dir", help="load OECD Data Explorer exports (<AREA>_<MEASURE>_revisions.csv, "
                                      "KEI_<MEASURE>.csv) from this folder instead of downloading")
    p.set_defaults(func=cmd_fetch_intl_macro)
    p = sub.add_parser("fetch-policy", help="Lab 2: central-bank policy rates into data/policy/")
    p.add_argument("--bank", choices=["fed", "boe", "ecb", "boj"])
    p.add_argument("--from-dir", help="read already downloaded files (fed/, boe/, ecb/, boj/ subfolders) instead")
    p.set_defaults(func=cmd_fetch_policy)
    p = sub.add_parser("fetch-us-cmt", help="Lab 2: FRED Treasury constant-maturity history (US curve before 1990)")
    p.add_argument("--from-dir", help="read DGS3MO.csv ... DGS30.csv from this folder instead of downloading")
    p.set_defaults(func=cmd_fetch_us_cmt)
    p = sub.add_parser("fetch-curves", help="Lab 2: fetch official end-of-day yield curves into data/curves/")
    p.add_argument("--country", choices=["us", "de", "uk", "jp", "fr", "ea", "ecb", "us_real", "uk_real"])
    p.add_argument("--from-dir", help="read already downloaded files (us/, de/, uk/, jp/, ecb/, us_real/, uk_real/ "
                                      "subfolders) instead")
    p.add_argument("--latest-zip", help="uk_real: a latest-yield-curve-data.zip already on disk for the current month")
    p.set_defaults(func=cmd_fetch_curves)
    p = sub.add_parser("parity-fixtures", help="rewrite tests/fixtures/parity/parity.json (and rolling12.json) from the stats module")
    p.add_argument("--rolling-only", action="store_true", help="decision 181: write only rolling12.json")
    p.set_defaults(func=cmd_parity_fixtures)
    sub.add_parser("fetch").set_defaults(func=cmd_fetch)
    p = sub.add_parser("fetch-fred", help="FRED factors only, on SPY's trading days from disk")
    p.add_argument("--from-dir", help="load DFII10.csv, T10YIE.csv, … DTB3.csv from this folder instead of downloading")
    p.set_defaults(func=cmd_fetch_fred)
    sub.add_parser("fixture").set_defaults(func=cmd_fixture)
    sub.add_parser("summary").set_defaults(func=cmd_summary)
    args = parser.parse_args(argv)
    try:
        if args.cmd.startswith("fetch"):       # every fetch command takes the data/ lock (L2-5b, plan D3)
            from . import lock

            try:
                with lock.held("cli", args.cmd):
                    return args.func(args)
            except lock.LockHeld as exc:
                print(f"\nREFUSED: {exc}", file=sys.stderr)
                return 1
        return args.func(args)
    except FetchError as exc:
        print(f"\nSTOPPED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
