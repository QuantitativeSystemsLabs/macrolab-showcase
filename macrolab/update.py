"""Lab 2, L2-5b: the incremental data refresh (build spec decisions 45 and 48–51).

    python -m macrolab.cli update [--source us de ...] [--scheduled] [--force] [--dry-run]

One engine, four triggers (decision 48): Task Scheduler at logon and hourly 07:00–18:00 (`--scheduled`), one
background run when `serve` starts, the "Refresh now" button on /curves, and the command line. It never commits:
Claude Code commits refreshed data at session close (CLAUDE.md).

For each source:
1. Skip if current (decisions 49 and 52): a daily curve (US, DE, UK, JP) is fetched only when its expected latest date
   (the publication rules below, converted to New York time) is after the last stored date. When a check after that
   publication time found nothing newer (a holiday, or a late source), it is re-checked every 3 hours, at most twice
   per source per calendar day. Scheduled sources (FRED US macro, the ECB rates, the ECB monthly IRS and the Fed, BoE
   and BoJ policy rates) have no expected date: they are checked at the first run at or after 07:00, 09:00 and 13:00
   New York time, each slot at most once a day (a run covering several due slots checks once and marks them all).
   A slot counts as done only after a check that did not fail; a failed check is retried at the next run, at most 3
   failed attempts per source per New York day (decision 53(b)). `--force` ignores the rules.
2. Download only the files that can hold newer dates, one request at a time, at least 2 seconds apart per host, with
   the same honest client as every fetch (curl.exe -4, --fail, User-Agent macrolab/0.1). No retry, no backoff, no
   change of client, headers or route (Section 4.2): a failing source is reported FAILED and the next run tries again.
3. Merge: stored rows before the first date of the download are kept; from that date on the download replaces them
   (revisions are taken). A download that is empty, has a column the stored file lacks, or misses a stored date in its
   own window is refused and nothing is written for that source.
4. Write byte-stable: the same formats as the fetch commands, each file's own line ending kept, and a file whose bytes
   would not change is not rewritten. Writes go to <file>.tmp and then os.replace; if Windows refuses the replace
   (PermissionError, for example a file in use) the source is FAILED ("file in use") and the old file is untouched.
5. Log: logs/update-YYYY-MM.log (JSON lines: every request, one summary per source, one per run, and the first time
   each new date was seen, which recalibrates the assumed publication rules after 20 business days).
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import re
import shutil
import tempfile
import time
import uuid
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

import pandas as pd

from . import calendar as cal
from . import curves as cv
from . import curves_ea as ea
from . import curves_real as cr
from . import lock as lk
from . import macro_us as mu
from . import net
from . import policy as pol
from .series import PROJECT_ROOT
from .sources import bea as beasrc
from .sources import bls as blsrc
from .sources import nyfed

NY, LONDON, FRANKFURT, TOKYO = (ZoneInfo(z) for z in ("America/New_York", "Europe/London", "Europe/Berlin",
                                                       "Asia/Tokyo"))
PARIS = ZoneInfo("Europe/Paris")                 # decision 101(9): the Banque de France fixing
LOG_DIR = PROJECT_ROOT / "logs"
HOST_GAP_SECONDS = 2.0          # at least 2 s between requests to the same host (brief B5)
RECHECK_HOURS = 3               # after a check that found nothing newer (decision 52(c))
MAX_RECHECKS = 2                # re-checks per source per calendar day (decision 52(c))
MAX_FAILED_ATTEMPTS = 3         # failed scheduled checks per source per New York day (decision 53(b))
SLOTS = (dt.time(7, 0), dt.time(9, 0), dt.time(13, 0))   # scheduled sources, New York time (decision 52(a))
CREDIT_HOUR = 9                 # decision 179 (brief b1, 2.3): the credit store's one daily check, New York time
# Decision 180 (brief b2, Part 2): the liquidity stores' check times, New York
H41_RELEASE_CHECK = (17, 0)     # Thursday (or the next business day after a Thursday holiday), release 16:30
H41_FALLBACK_HOUR = 9           # then once a day from 09:00 (a conditional GET; a 304 costs no download)
NYFED_REPO_CHECK = (14, 30)     # once a business day; the afternoon standing repo operation closes at 13:45
DTS_TGA_CHECK = (16, 30)        # once a business day
LIQUIDITY_SOURCES = ("h41", "nyfed_repo", "dts_tga")
BOE_ARCHIVE_BUSINESS_DAY = 3     # decision 51: "by close of business of the second working day of each month"
FRED_MACRO_SERIES = [s for s in mu.SERIES if s != "PPIFGS"]   # PPIFGS is discontinued: never refetched

# Decision 52(d): the Bundesbank's documented SDMX web service, one request for all 30 maturities ("Use + to specify
# multiple values in a single component"; startPeriod YYYY-MM-DD for daily data; format=sdmx_csv), Bundesbank SDMX
# Web Service API, https://statistiken.bundesbank.de/content/991448. Switched on only after the B4 comparison matched.
BBK_SDMX = True                 # B4 (2026-11-21): 450 of 450 values matched the stored de.csv text
BBK_MATURITIES = [f"R{m:02d}XX" for m in range(1, 31)]
BBK_SDMX_URL = ("https://api.statistiken.bundesbank.de/rest/data/BBSIS/D.I.ZST.ZI.EUR.S1311.B.A604."
                + "+".join(BBK_MATURITIES) + ".R.A.A._Z._Z.A?format=sdmx_csv&startPeriod={start}")
BBK_MISSING = {"", ".", "NaN", "NA", "nan"}


def bbk_sdmx_url(start: dt.date) -> str:
    return BBK_SDMX_URL.format(start=start.isoformat())


def parse_bbk_sdmx(text: str) -> pd.DataFrame:
    """The Bundesbank SDMX-CSV answer for the 30 Svensson maturities: one row per (series, date). Returns columns
    1Y..30Y (percent as published), dates as the index; refuses an answer that lacks any maturity."""
    text = text.lstrip("\ufeff")
    head = text.split("\n", 1)[0]
    delim = ";" if head.count(";") > head.count(",") else ","
    rows = list(csv.DictReader(io.StringIO(text), delimiter=delim))
    if not rows:
        raise UpdateError("the Bundesbank answer has no rows")
    cols = list(rows[0])
    if "TIME_PERIOD" not in cols or "OBS_VALUE" not in cols:
        raise UpdateError(f"unexpected Bundesbank SDMX-CSV columns {cols[:12]}")
    mat_col = next((c for c in cols if re.fullmatch(r"R\d\dXX", rows[0][c] or "")), None)
    values: dict[str, dict] = {}
    for r in rows:
        if mat_col:
            mat = r[mat_col]
        else:
            found = re.search(r"(?:^|\.)(R\d\dXX)(?:\.|$)", " ".join(str(v) for v in r.values()))
            mat = found.group(1) if found else None
        if mat not in BBK_MATURITIES:
            raise UpdateError(f"unexpected Bundesbank series in the answer: {mat!r}")
        v = (r["OBS_VALUE"] or "").strip()
        if v in BBK_MISSING:
            continue
        values.setdefault(f"{int(mat[1:3])}Y", {})[dt.date.fromisoformat(r["TIME_PERIOD"].strip())] = float(v)
    missing = [f"{m}Y" for m in range(1, 31) if f"{m}Y" not in values]
    if missing:
        raise UpdateError(f"the Bundesbank answer lacks maturities {missing}; nothing written")
    df = pd.DataFrame({f"{m}Y": pd.Series(values[f"{m}Y"], dtype=float) for m in range(1, 31)})
    df.index = pd.DatetimeIndex(df.index, name="date")
    return df.sort_index()


class UpdateError(RuntimeError):
    """A source could not be updated (download, parse, merge or write). Stops that source only."""


# ---------------------------------------------------------------------------
# Business days and publication rules
# ---------------------------------------------------------------------------

# Decision 144(1): the calendar a source's expected dates use. "weekdays" is decision 50's rule (no holiday list, every
# non-US source); "us" is futures_calendar's US federal holidays plus Good Friday, for sources published in the US whose
# publishers close on every federal holiday (Treasury, the Fed: `us`, `us_real`, `lab1_fred`); "equity" (decision
# 149(2)) is the equity-market calendar, the same set as futures_calendar.holidays (federal holidays less Columbus Day
# and Veterans Day, plus Good Friday; NYSE's regular holidays), for `lab1_yahoo` and `vix`, whose markets trade on both
# days. A holiday is not an expected publication day and does not count towards "behind".
CALENDARS = ("weekdays", "us", "equity")


def is_business_day(d: dt.date, calendar: str = "weekdays") -> bool:
    if calendar == "us":
        from . import futures_calendar as fc
        return fc.is_us_business_day(d)          # 148(1): federal holidays + Good Friday (144)
    if calendar == "equity":
        from . import futures_calendar as fc
        return fc.is_business_day(d)             # 149(2): the equity-market calendar
    return d.weekday() < 5          # weekdays only; no holiday lists (decision 50)


def next_business_day(d: dt.date, calendar: str = "weekdays") -> dt.date:
    d += dt.timedelta(days=1)
    while not is_business_day(d, calendar):
        d += dt.timedelta(days=1)
    return d


def business_days_between(after: dt.date, upto: dt.date, calendar: str = "weekdays") -> int:
    """Business days d with after < d <= upto (weekdays, or the US calendar, 144(1))."""
    n, d = 0, after + dt.timedelta(days=1)
    while d <= upto:
        n += is_business_day(d, calendar)
        d += dt.timedelta(days=1)
    return n


def business_day_of_month(d: dt.date) -> int:
    """1 for the month's first weekday, 2 for the second, ... (0 on a weekend before the first)."""
    return business_days_between(d.replace(day=1) - dt.timedelta(days=1), d)


def _at(d: dt.date, hour: int, minute: int, tz: ZoneInfo) -> dt.datetime:
    return dt.datetime.combine(d, dt.time(hour, minute), tz)


def _lab1_rule(kind: str) -> str:
    from . import lab1_refresh as l1
    return {"yahoo": l1.RULE_YAHOO, "fred": l1.RULE_FRED, "vix": l1.RULE_VIX, "ff": l1.RULE_FF}[kind]


def _ff_raw() -> Path:
    from . import french
    return french.RAW_DIR


def _lab1_keys() -> tuple[str, ...]:
    """The Lab 1 sources in their run order (143(5)); `vix` only while VIX is taken from Cboe (143(6))."""
    from . import lab1_refresh as l1
    return tuple(k for k in l1.SOURCES if k != "vix" or l1.VIX_FROM_CBOE)


def order_lab1(keys: list[str]) -> list[str]:
    """143(5): lab1_yahoo runs before lab1_fred and vix in one run, so SPY's calendar is current first."""
    rank = {k: i for i, k in enumerate(LAB1_SOURCES)}
    lab = sorted((k for k in keys if k in rank), key=rank.get)
    it = iter(lab)
    return [next(it) if k in rank else k for k in keys]


@dataclass(frozen=True)
class Source:
    key: str
    name: str
    group: str                      # curves | policy | macro
    chart: str                      # the page element the freshness line belongs to
    scheduled: bool = False         # checked at the SLOTS, no expected date (decision 52(a), (b))
    rule: str = ""
    basis: str = ""                 # stated | assumed | "" (scheduled sources)
    publish: Callable[[dt.date], dt.datetime] | None = None   # when day D's value is expected to be published
    calendar: str = "weekdays"      # 144(1): "us" for US-published sources (US federal holidays + Good Friday)


SOURCES: dict[str, Source] = {s.key: s for s in [
    Source("us", "US Treasury par curve", "curves", "us",
           rule="day D by 18:00 New York on D (posting time not stated; input quotes \"at approximately 3:30 PM\")",
           basis="assumed", publish=lambda d: _at(d, 18, 0, NY), calendar="us"),
    Source("de", "Bundesbank Svensson curve", "curves", "de",
           rule="day D by 12:00 Frankfurt on the next business day (no publication time found)",
           basis="assumed", publish=lambda d: _at(next_business_day(d), 12, 0, FRANKFURT)),
    Source("uk", "Bank of England spot curve", "curves", "uk",
           rule="day D by 12:00 London on the next business day (\"by noon on the following business day\")",
           basis="stated", publish=lambda d: _at(next_business_day(d), 12, 0, LONDON)),
    Source("jp", "MoF JGB interest rates", "curves", "jp",
           rule="day D at 09:30 Tokyo on the next business day (\"released at 9:30 a.m. on the next business day\")",
           basis="stated", publish=lambda d: _at(next_business_day(d), 9, 30, TOKYO)),
    Source("us_real", "US Treasury par real curve (TIPS)", "curves", "us_real",
           rule="day D by 18:00 New York on D (assumed, as the nominal curve; input quotes \"at approximately 3:30 PM\")",
           basis="assumed", publish=lambda d: _at(d, 18, 0, NY), calendar="us"),
    # Item 16b (decision 102(5), brief B3): the ECB's euro-area curves, released 12:00 CET each TARGET day with the
    # previous business day's prices; weekdays only (decision 50), so a TARGET holiday shows one stale day.
    Source("ecb_yc", "Euro area (ECB)", "curves", "ea",
           rule="day D by 12:00 Frankfurt on the next business day (\"released 12:00 CET each TARGET day\", with the "
                "previous business day's prices; no TARGET holiday list)",
           basis="stated", publish=lambda d: _at(next_business_day(d), 12, 0, FRANKFURT)),
    Source("fed", "Fed funds (FRED)", "policy", "fed", scheduled=True, rule="checked at the first run at or after 07:00, 09:00 and 13:00 New York time (no expected date)"),
    Source("boe", "Bank Rate", "policy", "boe", scheduled=True, rule="checked at the first run at or after 07:00, 09:00 and 13:00 New York time (no expected date)"),
    Source("boj", "BoJ call rate and basic rate", "policy", "boj", scheduled=True, rule="checked at the first run at or after 07:00, 09:00 and 13:00 New York time (no expected date)"),
    Source("ecb", "ECB key rates (dates of changes)", "policy", "ecb", scheduled=True, rule="checked at the first run at or after 07:00, 09:00 and 13:00 New York time (no expected date)"),
    Source("ecb_irs", "ECB monthly 10-year rates (FR, IT, DE)", "curves", "ecb_irs", scheduled=True,
           rule="checked at the first run at or after 07:00, 09:00 and 13:00 New York time (no expected date)"),
    Source("us_macro", "FRED US macro, revised values", "macro", "us_macro", scheduled=True, rule="checked at the first run at or after 07:00, 09:00 and 13:00 New York time (no expected date)"),
    Source("eurostat", "Eurostat EA, DE, FR, IT macro (HICP, GDP, unemployment)", "macro", "eurostat",
           scheduled=True, rule="checked at the first run at or after 07:00, 09:00 and 13:00 New York time (no expected "
                                "date); Eurostat's database is updated at 11:00 and 23:00 (CET)"),
    Source("ons", "ONS UK macro (CPI, core, services, GDP, unemployment)", "macro", "ons", scheduled=True,
           rule="checked at the first run at or after 07:00, 09:00 and 13:00 New York time (no expected date); ONS "
                "releases at 07:00 UK"),
    Source("fr_tec", "France (CNO-TEC)", "curves", "fr",
           rule="day D's 11:00 Paris fixing, published about 11:30 Paris on D (Banque de France Note Technique); one "
                "Webstat export a run, only when the stored last date is before the expected date; local, git-ignored "
                "(decision 101(9))",
           basis="stated", publish=lambda d: _at(d, 11, 30, PARIS)),
    Source("auctions_us", "US Treasury auctions (Fiscal Data)", "auctions", "auctions_us",
           rule="every local run (logon, hourly 07:00-18:00, server start, Refresh now): one page of each Fiscal Data "
                "table, newest close dates first; no extra post-close checks (decision 95(6))"),
    Source("auctions_jp", "JP auctions (Ministry of Finance)", "auctions", "auctions_jp",
           rule="every local run: this month's MoF auction calendar (and next month's in the last 7 days, when the "
                "calendar index lists it), then each announcement or result page not yet stored, at most 6 requests "
                "a run; no redirect followed (decisions 96(5), 98)"),
    Source("auctions_de", "DE auctions (Deutsche Bundesbank, Bund Bidding System)", "auctions", "auctions_de",
           rule="local runs on weekdays 07:00-17:00 Frankfurt time, and every Refresh now (decision 101(6)): the "
                "Bund Bidding System's outstanding-auctions page, then each listed item page not yet read and its "
                "JSON, at most 6 requests a run; no redirect followed (decisions 96(5), 100(6))"),
    Source("calendar", "Release calendar (Forex Factory weekly export)", "calendar", "calendar", scheduled=True,
           rule="checked at the first run at or after 07:00, 09:00 and 13:00 New York time (no expected date); "
                "conditional GET of the stored export link; the calendar page is read on the first check of each "
                "New York week (decision 60(4))"),
    # Decision 143(4)-(7): Lab 1's daily refresh, local and git-ignored (lab1_refresh.py); run in this order.
    Source("lab1_yahoo", "Manager Attribution prices (Yahoo: AQMIX, DBMF, KMLM, SPY, QQQ, MTUM, UUP, GLD, USO; the ETF proxy legs "
           "IWM, IWD, IWF, QUAL, USMV, SMH, decision 186(3))", "lab1", "lab1_yahoo",
           rule=_lab1_rule("yahoo"), basis="assumed", publish=lambda d: _at(d, 16, 15, NY), calendar="equity"),
    # Decision 186(5): the TradingView exports kept in the inbox folder (local_settings); every local run, no request
    Source("tradingview", "Stocks (TradingView exports, the Drive inbox)", "lab1", "tradingview", scheduled=True,
           rule="every local run: each CSV in the Drive folder TradingView_Exports whose SHA-256 differs from its copy "
                "in sources/private/raw/tradingview/ is copied there and imported as a stock series (decision 186(5)); "
                "a missing drive or folder is one line, never a failure; nothing is written to the Drive folder"),
    Source("lab1_fred", "Manager Attribution rates (FRED H.15: DFII10, T10YIE, DGS2, DGS10, DTB3)", "lab1", "lab1_fred",
           rule=_lab1_rule("fred"), basis="assumed", publish=lambda d: _at(next_business_day(d, "us"), 17, 0, NY),
           calendar="us"),
    Source("vix", "VIX (Cboe)", "lab1", "vix", rule=_lab1_rule("vix"), basis="assumed",
           publish=lambda d: _at(d, 17, 30, NY), calendar="equity"),
    # Decision 191(2.4): the Equity Lab's Yahoo stocks, once a New York day after 16:15; just before ff
    Source("equities", "Equity Lab stocks (Yahoo adjusted closes, the library's Yahoo stocks)", "lab1", "equities",
           scheduled=True,
           rule="once a New York day after 16:15: the library's Yahoo stocks, most stale first, at most 200 a run, "
                "through one yfinance multi-ticker download per batch of at most 50 tickers (one request each); its "
                "own retry waiting capped at 120 of the run's 300 seconds; file stocks change only through an upload "
                "or the inbox (decision 191(2.4))"),
    # Decision 164: the Fama–French factors (Kenneth R. French's Data Library), last in the run order; no expected date
    Source("ff", "Fama–French factors (Kenneth R. French's Data Library)", "lab1", "ff", scheduled=True,
           rule=_lab1_rule("ff")),
    # Decision 179 (brief b1): the credit spreads, a local store that never deletes a row; git-ignored, never committed
    # or read by a cloud job (ICE's and Moody's terms; AI Systems register 13.41, 13.57).
    Source("credit", "Credit spreads (FRED: BAMLH0A0HYM2, BAA10Y; local store, never deletes a row)", "credit", "credit",
           scheduled=True, calendar="us",
           rule=f"checked once a day, at the first run at or after {CREDIT_HOUR:02d}:00 New York time (no expected date); "
                "two FRED CSV requests; local and git-ignored (decision 179)"),
    # Decision 180 (brief b2): the liquidity stores, local and git-ignored (data/liquidity/)
    Source("h41", "Fed balance sheet (Board H.4.1 XML)", "liquidity", "h41", scheduled=True, calendar="us",
           rule="checked at the first run at or after 17:00 New York on the release Thursday (the next business day "
                "after a Thursday holiday), then once a day from 09:00; a conditional GET (304: no newer date); local "
                "(decision 180)"),
    Source("nyfed_repo", "Repo and reverse repo operations (New York Fed)", "liquidity", "nyfed_repo", scheduled=True,
           calendar="us",
           rule="checked once a business day at the first run at or after 14:30 New York; one search request from "
                "the last stored date minus 10 days; local (decision 180)"),
    Source("dts_tga", "Treasury General Account (Daily Treasury Statement)", "liquidity", "dts_tga", scheduled=True,
           calendar="us",
           rule="checked once a business day at the first run at or after 16:30 New York; one Fiscal Data request "
                "from the last stored date minus 10 days; local (decision 180)"),
]}


# Where each source may run (decision 73(2), Stage 2a): the refresh workflow on a GitHub runner is the only writer of
# the cloud sources; local machines run only the calendar (git-ignored, local per decision 59(2)); `fed` and
# `us_macro` are paused everywhere until their original publishers are built (Stage 2b).
PAUSED_REASON = "paused: moving to the original publishers (decision 73, Stage 2b)"
# `fed` left on 2026-11-22 after its approved full-history run from the New York Fed (decision 76(7), bot commit
# 872865a); `us_macro` left on 2026-11-23 after its approved BLS + BEA full-history run (decision 77, bot commit
# fb15eb7). The mechanism stays for any later cut-over (76(7)).
PAUSED_SOURCES: dict[str, str] = {}
# Decision 143: Lab 1's three local sources join the local run once activated (Part D); until then they run only
# when named in a test, so neither the hourly task nor a server start fetches them.
LAB1_SOURCES = ("lab1_yahoo", "tradingview", "lab1_fred", "vix", "equities", "ff")   # 164: ff last; 186(5): the Drive
#                                                                         inbox; 191(2.4): the Equity Lab before ff
LAB1_ACTIVE = True                       # 143, Part D: activated for the approved first run (27 Nov 2026)
LOCAL_SOURCES = (("calendar", "fr_tec", "auctions_us", "auctions_jp", "auctions_de")   # git-ignored and local
                 + (tuple(k for k in LAB1_SOURCES if k in _lab1_keys()) if LAB1_ACTIVE else ())
                 + ("credit",)                                                    # decision 179: never a cloud source
                 + LIQUIDITY_SOURCES)                                             # decision 180: never a cloud source  # (59(2), 95(6), 98,
#                                                                                       100(6), 143(4))
CLOUD_SOURCES: tuple[str, ...] = tuple(k for k in SOURCES if k not in PAUSED_SOURCES and k not in LOCAL_SOURCES
                                       and k not in LAB1_SOURCES)


def on_runner(environ=None) -> bool:
    """True on a GitHub Actions runner (GITHUB_ACTIONS == "true")."""
    environ = os.environ if environ is None else environ
    return environ.get("GITHUB_ACTIONS") == "true"


def select_sources(requested: list[str] | None, environ=None, local_override: bool = False
                   ) -> tuple[list[str], list[str]]:
    """(sources to run, one-line refusals). On a runner: the cloud sources; elsewhere: the calendar only, other
    sources refused unless `local_override` (emergencies, decision 73). Paused sources are refused everywhere."""
    runner = on_runner(environ)
    wanted = list(requested) if requested else (list(CLOUD_SOURCES) if runner else list(LOCAL_SOURCES))
    keys, refused = [], []
    for k in wanted:
        if k in PAUSED_SOURCES:
            refused.append(f"{k}: {PAUSED_SOURCES[k]}")
        elif runner and k not in CLOUD_SOURCES:
            refused.append(f"{k}: not run on a GitHub runner (local sources stay local, decisions 59(2), 95(6))")
        elif not runner and k not in LOCAL_SOURCES and not local_override:
            refused.append(f"{k}: refused on a local machine; the refresh workflow is the only writer of data/ "
                           f"(decision 73; --local-override for emergencies)")
        else:
            keys.append(k)
    return keys, refused


def expected_latest(src: Source, now: dt.datetime) -> dt.date | None:
    """The newest business day D whose stated (or assumed) publication moment has passed at `now`."""
    if src.publish is None:
        return None
    d = now.astimezone(NY).date() + dt.timedelta(days=1)
    for _ in range(20):
        if is_business_day(d, src.calendar) and src.publish(d) <= now:
            return d
        d -= dt.timedelta(days=1)
    return None


# ---------------------------------------------------------------------------
# Paths, stored state, metas
# ---------------------------------------------------------------------------

@dataclass
class Env:
    curves_dir: Path = field(default_factory=lambda: cv.CURVES_DIR)
    policy_dir: Path = field(default_factory=lambda: pol.POLICY_DIR)
    macro_dir: Path = field(default_factory=lambda: mu.MACRO_DIR)
    uk_dir: Path = field(default_factory=lambda: _uk_dir())
    ea_root: Path = field(default_factory=lambda: _ea_root())
    calendar_dir: Path = field(default_factory=lambda: cal.CAL_DIR)
    auctions_dir: Path = field(default_factory=lambda: _auctions_dir())
    log_dir: Path = field(default_factory=lambda: LOG_DIR)
    lock_path: Path = field(default_factory=lambda: lk.LOCK_PATH)
    fetch: Callable[[str, Path], Path] = cv.download          # (url, destination) -> path; raises on failure
    # (url, destination, response-header dump, request headers) -> HTTP status: the calendar needs 304 and the status
    http: Callable[..., int] = cal.curl_get
    # (url, destination) -> HTTP status, no redirect followed: the MoF pages (decision 98, A-3)
    jp_http: Callable[[str, Path], int] = field(default_factory=lambda: _jp_http())
    # (url, JSON body, destination) -> None; raises on failure: the BLS v1 POST (decision 76, Part C)
    post: Callable[[str, str, Path], None] = field(default_factory=lambda: bls_post)
    # (url without the key, destination) -> None; raises on failure: the keyed BEA GET (decision 77(4)); the key is
    # added inside, from BEA_API_KEY, and never reaches the log
    bea_fetch: Callable[[str, Path], None] = field(default_factory=lambda: beasrc.fetch)
    # (files) -> ISO time of the newest local commit touching them, or None (decision 78(1)); never raises
    git_last_commit: Callable[[list[Path]], str | None] = field(default_factory=lambda: git_last_commit)
    # Decision 143: Lab 1's folders and fetchers (yfinance: ticker -> PriceHistory; FRED: series id -> CSV text)
    series_dir: Path = field(default_factory=lambda: _lab1_dirs()[0])
    factors_dir: Path = field(default_factory=lambda: _lab1_dirs()[1])
    yahoo: Callable[[str], Any] = field(default_factory=lambda: _lab1_yahoo())
    fred_csv: Callable[[str], str] = field(default_factory=lambda: _lab1_fred())
    ff_raw_dir: Path = field(default_factory=lambda: _ff_raw())             # decision 164: the last French ZIPs
    credit_dir: Path = field(default_factory=lambda: _credit_dir())         # decision 179: data/credit/
    credit_from: str = "download"                                           # or "local files (--from-dir)"
    credit_init: bool = False             # decision 180(3): only `fetch-credit --init` creates a missing credit store
    liquidity_dir: Path = field(default_factory=lambda: _liquidity_dir())   # decision 180: data/liquidity/
    tradingview_inbox: Path = field(default_factory=lambda: _tv_inbox())    # decision 186(5): the Drive folder
    tradingview_raw: Path = field(default_factory=lambda: _tv_raw())        # its copies, git-ignored
    equities_dir: Path = field(default_factory=lambda: _eq_dir())           # decision 191: data/equities/
    equities_library: Path = field(default_factory=lambda: _eq_library())  # data/equities_library.json (tracked)
    equities_fetch: Callable[[list[str]], dict] = field(default_factory=lambda: _eq_fetch())   # tickers -> histories
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.timezone.utc)


def _eq_dir() -> Path:
    from . import equities
    return equities.store_dir()


def _eq_library() -> Path:
    from . import equities
    return equities.library_path()


def _eq_fetch():
    from . import equities
    return equities.yahoo_batch


def _tv_inbox() -> Path:
    from .stock_import import INBOX
    return INBOX


def _tv_raw() -> Path:
    from .stock_import import RAW_DIR
    return RAW_DIR


_GIT_CACHE: dict[tuple, str | None] = {}


def git_last_commit(paths: list[Path]) -> str | None:
    """Decision 78(1): `git log -1 --format=%cI -- <files>` in the local repository, with a short timeout; None when
    git fails, times out or no commit touches the files. Cached per HEAD, so a page load costs one rev-parse."""
    try:
        head = net.run_git(["rev-parse", "HEAD"], timeout=5)
        if head.returncode != 0:
            return None
        key = ((head.stdout or "").strip(), tuple(str(p) for p in paths))
        if key not in _GIT_CACHE:
            r = net.run_git(["log", "-1", "--format=%cI", "--", *[str(p) for p in paths]], timeout=5)
            _GIT_CACHE[key] = ((r.stdout or "").strip() or None) if r.returncode == 0 else None
        return _GIT_CACHE[key]
    except Exception:                                  # noqa: BLE001 - the line shows "—", never an error
        return None


def _lab1_dirs() -> tuple[Path, Path]:
    from . import series as sr
    return sr.SERIES_DIR, sr.FACTORS_DIR


def _lab1_yahoo():
    from . import fetch_prices
    return fetch_prices.download


def _lab1_fred():
    from . import fetch_fred
    return fetch_fred.download_csv


def _credit_dir() -> Path:
    from . import credit
    return credit.credit_dir()


def _liquidity_dir() -> Path:
    from . import liquidity
    return liquidity.liquidity_dir()


def _jp_http():
    from . import auctions_jp
    return auctions_jp.curl_status


def _auctions_dir() -> Path:
    from . import auctions
    return auctions.AUCTION_DIR


def _uk_dir() -> Path:
    from . import macro_uk
    return macro_uk.UK_DIR


def _ea_root() -> Path:
    from . import macro_ea
    return macro_ea.MACRO_ROOT


def meta_paths(key: str, env: Env) -> list[Path]:
    if key == "calendar":
        return [Path(env.calendar_dir) / "calendar.meta.json"]
    if key == "auctions_us":
        return [Path(env.auctions_dir) / "us.meta.json"]
    if key == "auctions_jp":
        return [Path(env.auctions_dir) / "jp.meta.json"]
    if key == "auctions_de":
        return [Path(env.auctions_dir) / "de.meta.json"]
    if key == "eurostat":
        from . import macro_ea
        return [macro_ea.ea_dir(a, env.ea_root) / f"{st}.meta.json" for a, st in macro_ea.STAMP_FILE.values()]
    if key == "ons":
        from . import macro_uk
        return [Path(env.uk_dir) / f"{x.stem}.meta.json" for x in macro_uk.ROUTINE]
    if key in ("us", "de", "uk", "jp", "us_real"):
        return [cv.meta_path(key, env.curves_dir)]
    if key == "fr_tec":
        return [cv.meta_path("fr", env.curves_dir)]
    if key == "ecb_yc":
        return [cv.meta_path("ea", env.curves_dir), cv.meta_path("ea_aaa", env.curves_dir)]
    if key == "ecb_irs":
        return [Path(env.curves_dir) / f"{cv.ECB_FILE}.meta.json"]
    if key in pol.BANKS:
        return [pol.paths(key, env.policy_dir)[2]]
    if key == "us_macro":
        return [Path(env.macro_dir) / f"{sid}.meta.json" for sid in FRED_MACRO_SERIES]
    if key == "equities":                                  # 191(2.4): the store's own meta (git-ignored)
        return [Path(env.equities_dir) / "equities.meta.json"]
    if key in LAB1_SOURCES:
        from . import lab1_refresh as l1
        return [l1.meta_path(key, env.factors_dir)]
    if key == "credit":
        from . import credit
        return [credit.meta_path(sid, env.credit_dir) for sid in credit.IDS]
    if key in LIQUIDITY_SOURCES:
        from . import liquidity
        return [liquidity.meta_path(key, env.liquidity_dir)]
    raise UpdateError(f"unknown source {key!r}")


def read_meta(path: Path) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def last_update(key: str, env: Env) -> dict:
    return read_meta(meta_paths(key, env)[0]).get("last_update", {})


def last_stored(key: str, env: Env) -> str | None:
    """The newest stored date (YYYY-MM-DD) or period (YYYY-MM for the monthly IRS) of a source."""
    m = read_meta(meta_paths(key, env)[0])
    if not m:
        return None
    if key in ("us", "de", "uk", "jp", "us_real", "fr_tec"):
        return m.get("last_date")
    if key == "ecb_yc":                     # the older of the two curves (both are written together)
        days = [read_meta(p).get("last_date") for p in meta_paths(key, env)]
        return min(days) if all(days) else None
    if key == "ecb_irs":
        return max(v for v in m.get("last_month", {}).values() if v) if m.get("last_month") else None
    if key in pol.BANKS:
        return m.get("last_date", {}).get(pol.BANKS[key].main)
    if key == "eurostat":
        days = [(read_meta(p).get("eurostat_updated") or "")[:10] for p in meta_paths(key, env)]
        return max(d for d in days if d) if any(days) else None
    if key == "ons":
        days = [read_meta(p).get("release_date") for p in meta_paths(key, env)]
        return max(d for d in days if d) if any(days) else None
    if key == "us_macro":
        days = [read_meta(p).get("last_observation") for p in meta_paths(key, env)]
        return max(d for d in days if d) if any(days) else None
    if key == "calendar":
        return m.get("latest_week")
    if key in ("auctions_us", "auctions_jp", "auctions_de"):
        return m.get("latest_result_date")
    if key == "credit":                     # the older of the two stores' last dates
        days = [read_meta(p).get("store_last") for p in meta_paths(key, env)]
        return min(days) if all(days) else None
    if key in LIQUIDITY_SOURCES:
        return m.get("store_last")
    if key == "tradingview":                              # 186(5): the newest last date among the imported stocks
        return m.get("last_import_date")
    if key == "equities":                                 # 191(2.4): the oldest last date among the fetched stocks
        return m.get("last_date")
    if key in LAB1_SOURCES:
        # 146(1): what the placed files hold (their oldest last own date), never a publisher date the writer dropped;
        # the meta's dates only when a file is missing.
        from . import lab1_refresh as l1
        held = l1.stored_last(key, env.series_dir, env.factors_dir)
        if held:
            return held
        days = [d for d in (m.get("series_last") or {}).values() if d]
        return min(days) if days else None
    return None


def _iso(t: dt.datetime) -> str:
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(s: str | None) -> dt.datetime | None:
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Skip if current (decision 49)
# ---------------------------------------------------------------------------

def read_state(env: Env) -> dict:
    """logs/update_state.json: per source, the last result, the slots done today and the re-checks used today."""
    try:
        return json.loads((Path(env.log_dir) / "update_state.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def write_state(env: Env, state: dict) -> None:
    d = Path(env.log_dir)
    d.mkdir(parents=True, exist_ok=True)
    (d / "update_state.json").write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _slot(t: dt.time) -> str:
    return f"{t:%H:%M}"


def due_slots(now: dt.datetime) -> list[str]:
    local = now.astimezone(NY).time()
    return [_slot(s) for s in SLOTS if local >= s]


def _today(now: dt.datetime) -> str:
    return now.astimezone(NY).date().isoformat()


def slots_done(env: Env, key: str, now: dt.datetime) -> list[str]:
    st = read_state(env).get(key, {}).get("slots", {})
    return st.get("done", []) if st.get("date") == _today(now) else []


def rechecks_used(env: Env, key: str, now: dt.datetime) -> int:
    st = read_state(env).get(key, {}).get("rechecks", {})
    return int(st.get("count", 0)) if st.get("date") == _today(now) else 0


def failures_today(env: Env, key: str, now: dt.datetime) -> int:
    st = read_state(env).get(key, {}).get("failures", {})
    return int(st.get("count", 0)) if st.get("date") == _today(now) else 0


def note_attempt(env: Env, key: str, now: dt.datetime, reason: str) -> None:
    """Before a daily source is fetched as a re-check: count the re-check (decision 52(c))."""
    if reason.startswith("re-check"):
        state = read_state(env)
        state.setdefault(key, {})["rechecks"] = {"date": _today(now), "count": rechecks_used(env, key, now) + 1}
        write_state(env, state)


def note_result(env: Env, key: str, now: dt.datetime, failed: bool) -> None:
    """After a scheduled source was tried (decision 53(b)): a check that did not fail marks every due slot done; a
    failed one leaves the slots open (the next run retries) and counts towards the 3 failed attempts a day."""
    if not SOURCES[key].scheduled:
        return
    state = read_state(env)
    entry = state.setdefault(key, {})
    if failed:
        entry["failures"] = {"date": _today(now), "count": failures_today(env, key, now) + 1}
    else:
        entry["slots"] = {"date": _today(now), "done": due_slots(now)}
    write_state(env, state)


DE_AUCTION_WINDOW = (7, 17)          # decision 101(6): weekdays 07:00-17:00 Frankfurt time, plus "Refresh now"


def de_window(now: dt.datetime, trigger: str | None = None) -> tuple[bool, str]:
    """Decision 101(6): `auctions_de` runs on weekdays from 07:00 to 17:00 Frankfurt time (CET or CEST), and on every
    "Refresh now" (trigger `button`)."""
    if trigger == "button":
        return True, "Refresh now"
    t = now.astimezone(FRANKFURT)
    if t.weekday() < 5 and DE_AUCTION_WINDOW[0] <= t.hour < DE_AUCTION_WINDOW[1]:
        return True, f"inside the Frankfurt window ({t:%H:%M %Z})"
    return False, f"outside the Frankfurt window, weekdays 07:00-17:00 ({t:%a %H:%M %Z}; decision 101(6))"


def decide(key: str, env: Env, now: dt.datetime, force: bool = False, trigger: str | None = None) -> tuple[bool, str]:
    """(fetch?, reason)."""
    src = SOURCES[key]
    if force:
        return True, "forced"
    if key == "auctions_de":
        return de_window(now, trigger)
    if key in ("auctions_us", "auctions_jp", "tradingview"):  # decisions 95(6), 98, 186(5): every local run
        return True, "every local run"
    if key == "credit":                                       # 179: one check a New York day, from 09:00
        local = now.astimezone(NY)
        if local.hour < CREDIT_HOUR:
            return False, f"waits for the first run at or after {CREDIT_HOUR:02d}:00 New York time"
        checked = _parse_iso(last_update(key, env).get("checked_utc"))
        if checked and checked.astimezone(NY).date() == local.date() and checked.astimezone(NY).hour >= CREDIT_HOUR:
            return False, f"checked today at {checked.astimezone(NY):%H:%M} (one check a day)"
        failed = failures_today(env, key, now)
        if failed >= MAX_FAILED_ATTEMPTS:
            return False, f"{failed} failed attempts today; waits for tomorrow"
        return True, "daily check"
    if key in LIQUIDITY_SOURCES:                              # decision 180: the liquidity stores' schedules
        return liquidity_decide(key, env, now)
    if key == "equities":                                     # 191(2.4): once a New York day after 16:15
        return equities_decide(env, now)
    if key == "ff":                                           # 164: at most one check a New York day
        lu = last_update(key, env)
        checked = _parse_iso(lu.get("checked_utc"))
        if checked and checked.astimezone(NY).date() == now.astimezone(NY).date() and last_stored(key, env):
            return False, f"checked today at {checked.astimezone(NY):%H:%M} (at most one check a day)"
        failed = failures_today(env, key, now)
        if failed >= MAX_FAILED_ATTEMPTS:
            return False, f"{failed} failed attempts today; waits for tomorrow"
        return True, "daily check (conditional GET)"
    lu = last_update(key, env)
    checked = _parse_iso(lu.get("checked_utc"))
    if key == "uk" and boe_archive_due(lu, now):
        return True, "Bank of England archive due (3rd business day of the month)"
    if src.scheduled:
        due = due_slots(now)
        if not due:
            return False, "scheduled source: waits for the first run at or after 07:00"
        done = slots_done(env, key, now)
        pending = [s for s in due if s not in done]
        if not pending:
            return False, f"scheduled source: slot {', '.join(done)} already checked today"
        failed = failures_today(env, key, now)
        if failed >= MAX_FAILED_ATTEMPTS:
            return False, f"scheduled source: {failed} failed attempts today; waits for tomorrow"
        retry = f", retry after {failed} failed attempt{'s' if failed != 1 else ''}" if failed else ""
        return True, f"scheduled check (slot {', '.join(pending)}{retry})"
    if key == "lab1_yahoo":                                   # decision 190(2): a missing file is not stored
        from . import lab1_refresh as l1
        missing = l1.missing_files(key, env.series_dir, env.factors_dir)
        if missing:
            return True, "not stored here: " + ", ".join(missing)
    stored = last_stored(key, env)
    expected = expected_latest(src, now)
    if stored is None and key == "us_real":
        return False, "not stored yet (the history comes from fetch-curves --country us_real)"
    if stored is None:
        return True, "nothing stored"
    if expected is None or dt.date.fromisoformat(stored) >= expected:
        return False, f"up to date (expected {expected})"
    if checked and lu.get("result") == "no newer date" and checked >= src.publish(expected):
        if now - checked < dt.timedelta(hours=RECHECK_HOURS):
            return False, f"no newer date published at last check {checked.astimezone(NY):%H:%M}; re-check after " \
                          f"{(checked + dt.timedelta(hours=RECHECK_HOURS)).astimezone(NY):%H:%M}"
        used = rechecks_used(env, key, now)
        if used >= MAX_RECHECKS:
            return False, f"no newer date published; re-check limit reached ({used} of {MAX_RECHECKS} today)"
        return True, f"re-check {used + 1} of {MAX_RECHECKS} (no newer date at {checked.astimezone(NY):%H:%M})"
    return True, f"expected {expected}, stored {stored}"


def boe_archive_due(lu: dict, now: dt.datetime) -> bool:
    """Decision 51: the full nominal archive once a month, on the first run on or after the 3rd business day."""
    today = now.astimezone(NY).date()
    return business_day_of_month(today) >= BOE_ARCHIVE_BUSINESS_DAY and lu.get("archive_month") != f"{today:%Y-%m}"


# ---------------------------------------------------------------------------
# Merge and byte-stable writes
# ---------------------------------------------------------------------------

def _fmt(v) -> str:
    return "" if pd.isna(v) else "%.10g" % v


def merge(stored: pd.DataFrame, new: pd.DataFrame) -> tuple[pd.DataFrame, int, int]:
    """Keep stored rows before the download's first date; take the download from there. Returns (merged, rows added,
    rows revised). Refuses an empty download, a new column, or a download that misses a stored date in its window."""
    new = new.dropna(how="all")
    if new.empty:
        raise UpdateError("the download has no rows")
    extra = [c for c in new.columns if c not in stored.columns]
    if extra:
        raise UpdateError(f"the download has columns the stored file lacks: {extra}")
    new = new.reindex(columns=stored.columns).sort_index()
    start = new.index.min()
    window = stored.index[stored.index >= start]
    lost = window.difference(new.index)
    if len(lost):
        raise UpdateError(f"the download misses {len(lost)} stored date(s) from {start} (first {lost[0]}); not merged")
    common = new.index.intersection(stored.index)
    blanked = int((stored.loc[common].notna() & new.loc[common].isna()).to_numpy().sum())
    if blanked:
        raise UpdateError(f"the download would blank {blanked} stored value(s); not merged")
    merged = pd.concat([stored[stored.index < start], new]).sort_index()
    revised = sum(1 for i in common
                  if [_fmt(v) for v in stored.loc[i]] != [_fmt(v) for v in new.loc[i]])
    return merged, int(len(new.index.difference(stored.index))), int(revised)


def merge_series(stored: pd.Series, new: pd.Series) -> tuple[pd.Series, int, int]:
    if stored.empty:
        return new.sort_index(), int(len(new)), 0
    m, a, r = merge(stored.to_frame("v"), new.to_frame("v"))
    return m["v"], a, r


def _eol(path: Path) -> bytes:
    try:
        with open(path, "rb") as f:
            head = f.read(65536)
    except FileNotFoundError:
        return b"\n"
    return b"\r\n" if b"\r\n" in head else b"\n"


def meta_bytes(path: Path, meta: dict) -> bytes:
    """JSON as the fetch commands write it (indent 2); non-ASCII kept raw when the file already holds raw non-ASCII.
    A stored local path in `fetched_from` is replaced by the --from-dir label (decision 79(2))."""
    meta = net.clean_fetched_from(meta)
    try:
        text = Path(path).read_bytes().decode("utf-8")
    except FileNotFoundError:
        text = ""
    raw = any(ord(ch) > 127 for ch in text)
    return (json.dumps(meta, indent=2, ensure_ascii=not raw) + "\n").encode("utf-8")


def write_files(items: list[tuple[Path, bytes]]) -> list[Path]:
    """Byte-stable, atomic-per-file writes (data files first, metas last, in the order given). `items` hold LF
    content; each file keeps its own line ending. Unchanged files are not touched. Returns the files changed."""
    staged: list[tuple[Path, Path]] = []
    try:
        for path, data in items:
            path = Path(path)
            eol = _eol(path)
            if eol != b"\n":
                data = data.replace(b"\n", eol)
            if path.exists() and path.read_bytes() == data:
                continue
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_bytes(data)
            staged.append((tmp, path))
        changed = []
        for i, (tmp, path) in enumerate(staged):
            try:
                os.replace(tmp, path)
            except PermissionError as exc:
                raise UpdateError(f"file in use: {path.name} ({exc.strerror or exc}); "
                                  f"{'nothing written' if not changed else 'written before it: ' + ', '.join(p.name for p in changed)}") from None
            changed.append(path)
        return changed
    finally:
        for tmp, _ in staged:
            tmp.unlink(missing_ok=True)


def _set_meta(meta: dict, fields: dict) -> dict:
    out = dict(net.clean_fetched_from(meta))
    out.update(fields)
    return net.clean_fetched_from(out)


# ---------------------------------------------------------------------------
# The run context: throttled, logged requests
# ---------------------------------------------------------------------------

@dataclass
class Outcome:
    source: str
    status: str = "ok"              # ok | no newer date | skipped | FAILED
    reason: str = ""
    rows_added: int = 0
    rows_revised: int = 0
    rows_material: int | None = None        # 164 (0)(2): rows whose return moved by more than lab1_refresh.MATERIAL
    material_first: list[str] = field(default_factory=list)
    last_date: str | None = None
    requests: int = 0
    bytes: int = 0
    secs: float = 0.0
    files: list[str] = field(default_factory=list)
    retries: int = 0                        # 188(1): waits before a retried request

    def line(self, at: dt.datetime) -> str:
        t = at.astimezone(NY).strftime("%Y-%m-%d %H:%M:%S %Z")
        if self.status == "skipped":
            detail = self.reason
        elif self.status == "FAILED":
            detail = f"{self.reason}  last {self.last_date}  {self.requests} req"
        else:
            rev = f", {self.rows_revised} revised" if self.rows_revised else ""
            if self.rows_material is not None and self.rows_revised:
                rev += f", material {self.rows_material}" + (f" ({', '.join(self.material_first)})"
                                                            if self.rows_material else "")
            detail = (f"+{self.rows_added} row{'s' if self.rows_added != 1 else ''}{rev}  last {self.last_date}  "
                      f"{self.requests} req  {self.bytes / 1e6:.1f} MB  {self.secs:.1f} s")
        if self.retries:                                    # 188(1)
            detail += f"  retried {self.retries}×"
        return f"{t}  {self.source:<8} {self.status:<13} {detail}"

    def short(self) -> str:
        if self.status == "ok":
            return f"{self.source} +{self.rows_added} row{'s' if self.rows_added != 1 else ''}" + \
                   (f", {self.rows_revised} revised" if self.rows_revised else "")
        if self.status == "no newer date":
            return f"{self.source} no newer date"
        if self.status == "skipped":
            return f"{self.source} up to date" if self.reason.startswith("up to date") else f"{self.source} skipped"
        return f"{self.source} FAILED {self.reason}"


class Ctx:
    def __init__(self, env: Env, run_id: str, folder: Path, full_history: bool = False,
                 parts: tuple[str, ...] | None = None):
        self.env, self.run_id, self.folder = env, run_id, folder
        self.last_host: dict[str, float] = {}
        self.outcome: Outcome | None = None
        self.full_history = full_history              # decision 76(7): the approved one-time history download
        self.parts = tuple(parts) if parts else MACRO_PARTS   # us_macro: ("bls",) for --full-history bls (77, B5)
        self.retry_spent = 0.0                        # 189(1): the run's retry waits so far (one budget per run)
        self.budget_spent = False
        self.source_spent: dict[str, float] = {}      # 191(2.4): a source's own retry waits (SOURCE_RETRY_CAP)
        self.cap_spent: set[str] = set()

    def _throttle(self, host: str) -> None:
        if host in self.last_host:
            wait = HOST_GAP_SECONDS - (self.env.clock() - self.last_host[host])
            if wait > 0:
                self.env.sleep(wait)

    def _retry(self, host: str, url: str, code: str, attempt: int, retry_after) -> bool:
        """188(1): one wait before retry `attempt` (1-based), logged and counted; through the environment's sleep.
        189(1): only when it fits in the run's retry budget (RETRY_BUDGET_SECONDS, the total of these waits; the
        throttle's waits do not count), taken in full; otherwise no wait, no retry, a `retry_budget_spent` event and
        False (the caller fails the source with "; retry budget spent")."""
        wait = retry_wait(attempt, retry_after, self.env.now())
        src = self.outcome.source
        cap = SOURCE_RETRY_CAP.get(src)
        if cap is not None and self.source_spent.get(src, 0.0) + wait > cap:   # 191(2.4): the source's own cap
            self.cap_spent.add(src)
            log(self.env, {"run": self.run_id, "source": src, "event": "retry_cap_spent", "host": host, "code": code,
                           "cap_seconds": cap, "seconds_so_far": self.source_spent.get(src, 0.0)})
            return False
        if self.retry_spent + wait > RETRY_BUDGET_SECONDS:
            self.budget_spent = True
            log(self.env, {"run": self.run_id, "source": self.outcome.source, "event": "retry_budget_spent",
                           "host": host, "code": code, "seconds_so_far": self.retry_spent})
            return False
        self.retry_spent += wait
        self.source_spent[src] = self.source_spent.get(src, 0.0) + wait
        self.outcome.retries += 1
        log(self.env, {"run": self.run_id, "source": self.outcome.source, "event": "retry", "host": host, "url": url,
                       "code": code, "attempt": attempt, "seconds": wait})
        self.env.sleep(wait)
        return True

    def _attempts(self, name: str, url: str, call: Callable[[Path], Any], method: str | None = None) -> Path:
        """188(1): the call, throttled per host; a temporary error (HTTP 429, 500, 502, 503, 504; curl exits 6, 7, 28)
        is retried up to RETRY_MAX times (waits 5, 15, 45 s, or the response's Retry-After capped at 60 s); every
        attempt one request and one log line; after the last retry the source fails as before, naming the host."""
        host = urlparse(url).hostname or ""
        dest = self.folder / self.outcome.source / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        extra = {"method": method} if method else {}
        for attempt in range(RETRY_MAX + 1):
            self._throttle(host)
            t0 = self.env.clock()
            self.outcome.requests += 1
            try:
                call(dest)
            except Exception as exc:                   # noqa: BLE001 - any failure stops this source only
                self.last_host[host] = self.env.clock()
                code = transient(exc)
                log(self.env, {"run": self.run_id, "source": self.outcome.source, "url": url, **extra,
                               "status": "error", "code": code or http_code(exc), "message": str(exc)[:300],
                               "secs": round(self.env.clock() - t0, 2)})
                if code and attempt < RETRY_MAX:
                    if self._retry(host, url, code, attempt + 1, getattr(exc, "retry_after", None)):
                        continue
                    raise UpdateError(_short_error(exc, host, budget=True)) from None
                raise UpdateError(_short_error(exc, host)) from None
            self.last_host[host] = self.env.clock()
            size = dest.stat().st_size if dest.exists() else 0
            self.outcome.bytes += size
            log(self.env, {"run": self.run_id, "source": self.outcome.source, "url": url, **extra, "status": "ok",
                           "bytes": size, "secs": round(self.env.clock() - t0, 2)})
            return dest
        raise AssertionError("unreachable")

    def post(self, name: str, url: str, body: str) -> Path:
        """One POST with a JSON body (BLS v1); the same throttle, retries, log and failure rule as `get`."""
        return self._attempts(name, url, lambda dest: self.env.post(url, body, dest), method="POST")

    def get(self, name: str, url: str, via: Callable[[str, Path], Any] | None = None) -> Path:
        """One GET, throttled per host and logged with `url` as given (`via` = another fetch function, for example
        the keyed BEA GET, which adds its key itself, so the log never holds it); temporary errors retried (188(1))."""
        return self._attempts(name, url, lambda dest: (via or self.env.fetch)(url, dest))


    def request(self, name: str, url: str, headers: dict[str, str] | None = None, via: Callable | None = None,
                retry_no_answer: bool = False, max_requests: int | None = None) -> tuple[int, Path, str]:
        """One GET that returns the status instead of raising (the calendar's conditional requests: 304 is not an
        error). Same throttle and log as `get`; the response headers come back as text. 188(1): a temporary status
        (429, 500, 502, 503, 504) or no answer from a curl timeout or failed connection is retried with the same
        headers (a conditional request stays conditional), except for the Forex Factory calendar, which stops on its
        first refusal (decision 59(3))."""
        host = urlparse(url).hostname or ""
        dest = self.folder / self.outcome.source / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        hdr = dest.with_name(dest.name + ".headers")
        retry_ok = self.outcome.source not in NO_RETRY_SOURCES
        http = via or self.env.http                    # 189(2): Japan's MoF pages pass their own fetch
        for attempt in range(RETRY_MAX + 1):
            self._throttle(host)
            t0 = self.env.clock()
            self.outcome.requests += 1
            temp = None
            try:
                code = http(url, dest, hdr, headers or {})
            except Exception as exc:                   # noqa: BLE001 - no answer counts as status 0
                code = 0
                temp = transient(exc)
                log(self.env, {"run": self.run_id, "source": self.outcome.source, "url": url, "status": "error",
                               "message": str(exc)[:300]})
            self.last_host[host] = self.env.clock()
            size = dest.stat().st_size if dest.exists() else 0
            self.outcome.bytes += size
            text = hdr.read_text(encoding="latin-1") if hdr.exists() else ""
            log(self.env, {"run": self.run_id, "source": self.outcome.source, "url": url, "http": code, "bytes": size,
                           "conditional": bool(headers), "secs": round(self.env.clock() - t0, 2)})
            temp = temp or (str(code) if str(code) in RETRY_CODES else None)
            if temp is None and retry_no_answer and code == 0:
                temp = "no answer"                     # 189(2): a curl timeout or failed connection gives no status
            room = max_requests is None or self.outcome.requests < max_requests
            if temp and retry_ok and attempt < RETRY_MAX and room:
                if self._retry(host, url, temp, attempt + 1, header_value(text, "Retry-After")):
                    continue
                what = f"HTTP {code}" if code else "no answer"
                raise UpdateError(f"{what} ({host}; retry budget spent)")
            return code, dest, text
        raise AssertionError("unreachable")


# Decision 188(1): temporary download errors are retried inside the run.
RETRY_CODES = ("429", "500", "502", "503", "504")
RETRY_EXITS = ("6", "7", "28")                   # curl: could not resolve, could not connect, timed out
RETRY_WAITS = (5, 15, 45)                        # seconds before retries 1, 2 and 3
RETRY_MAX = len(RETRY_WAITS)
RETRY_AFTER_MAX = 60                             # a Retry-After longer than this is capped
RETRY_BUDGET_SECONDS = 300                       # 189(1): the total retry waiting in one run, every source together
NO_RETRY_SOURCES = ("calendar",)                 # Forex Factory: stop on the first refusal (decision 59(3))
SOURCE_RETRY_CAP = {"equities": 120}             # 191(2.4): the Equity Lab's own retry waiting, of the run's 300 s
_EXIT_RE = re.compile(r"\((\d+)\)")


def http_code(exc: Exception) -> str | None:
    """The HTTP status in a download error's message ("... error: 503" from curl --fail, or "HTTP 503")."""
    msg = str(exc)
    for code in ("404", "403") + RETRY_CODES:
        if f"error: {code}" in msg or f"HTTP {code}" in msg:
            return code
    return None


def transient(exc: Exception) -> str | None:
    """188(1): the temporary error a download failed with, else None: an HTTP 429, 500, 502, 503 or 504 ("503"), or
    curl's exit 6, 7 or 28 ("exit 28"). Any other status (404 and 403 included) or error is never retried."""
    code = http_code(exc)
    if code:
        return code if code in RETRY_CODES else None
    exits = set(_EXIT_RE.findall(str(exc)))
    hit = [e for e in RETRY_EXITS if e in exits]
    return f"exit {hit[0]}" if hit else None


header_value = net.header_value


def retry_wait(attempt: int, retry_after, now: dt.datetime | None = None) -> float:
    """188(1): the wait before retry `attempt` (1-based): the response's Retry-After (seconds, or an HTTP date counted
    from `now`), capped at RETRY_AFTER_MAX; otherwise RETRY_WAITS[attempt − 1]."""
    if retry_after not in (None, ""):
        s = str(retry_after).strip()
        secs = None
        if s.isdigit():
            secs = float(s)
        else:
            from email.utils import parsedate_to_datetime
            try:
                when = parsedate_to_datetime(s)
                secs = (when - (now or dt.datetime.now(dt.timezone.utc))).total_seconds()
            except (TypeError, ValueError):
                secs = None
        if secs is not None:
            return float(min(max(secs, 0.0), RETRY_AFTER_MAX))
    return float(RETRY_WAITS[attempt - 1])


def _short_error(exc: Exception, host: str | None = None, budget: bool = False) -> str:
    """188(2): the failure line, naming the host of the request that failed (taken from the request, never parsed
    back out of the message); 189(1): "; retry budget spent" inside the parentheses when the run's budget stopped it."""
    msg = str(exc)
    code = http_code(exc)
    tag = "; retry budget spent" if budget else ""
    if code:
        return f"HTTP {code} ({host or 'source'}{tag})"
    exits = set(_EXIT_RE.findall(msg))
    where = f" ({host}{tag})" if host else ""
    if "28" in exits:
        return "timed out" + where
    if "6" in exits or "7" in exits:
        return "could not connect" + where
    return msg[:160]


def log(env: Env, record: dict) -> None:
    now = env.now()
    path = Path(env.log_dir) / f"update-{now.astimezone(NY):%Y-%m}.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps({"t": _iso(now), **record}, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------------------
# Per-source plans (for --dry-run) and updates
# ---------------------------------------------------------------------------

def _boe_datefrom(d: dt.date) -> str:
    return d.strftime("%d/%b/%Y")


def plan(key: str, env: Env, now: dt.datetime) -> list[tuple[str, str]]:
    """The requests a run would send now for this source (name, url); conditional ones are named in `plan_notes`."""
    stored = last_stored(key, env)
    today = now.astimezone(NY).date()
    if key == "us":
        y0 = dt.date.fromisoformat(stored).year if stored else today.year
        return [(f"par_{y}.csv", cv.US_PAR_URL.format(year=y)) for y in range(y0, today.year + 1)]
    if key == "de":
        if BBK_SDMX:
            start = (dt.date.fromisoformat(stored) - dt.timedelta(days=10)) if stored else dt.date(1997, 8, 1)
            return [("BBSIS_sdmx.csv", bbk_sdmx_url(start))]
        return [(f"R{m:02d}XX.csv", cv.BBK_URL.format(m=m)) for m in range(1, 31)]
    if key == "us_real":
        y0 = dt.date.fromisoformat(stored).year if stored else today.year
        return [(f"real_{y}.csv", cr.US_REAL_URL.format(year=y)) for y in range(y0, today.year + 1)]
    if key == "uk":
        reqs = [("latest-yield-curve-data.zip", cv.BOE_LATEST_URL)]
        if boe_archive_due(last_update(key, env), now):
            reqs.insert(0, ("glcnominalddata.zip", cv.BOE_ARCHIVE_URL))
            if uk_real_stored(env):           # decision 64(4): the real and inflation archives with the nominal one
                reqs[1:1] = [("glcrealddata.zip", cr.BOE_REAL_ARCHIVE_URL),
                             ("glcinflationddata.zip", cr.BOE_INFLATION_ARCHIVE_URL)]
        return reqs
    if key == "jp":
        return [("jgbcme.csv", cv.JP_CURRENT_URL)]
    if key == "ecb_irs":
        return [(f"IRS_{c}.csv", cv.ecb_url(k)) for c, k in cv.ECB_KEYS.items()]
    if key == "ecb_yc":                    # item 16b: one request per curve; the full history when nothing is stored
        start = (dt.date.fromisoformat(stored) - dt.timedelta(days=10)).isoformat() if stored else None
        return [(f"{ea.FILES[k]}.csv", ea.url(k, start)) for k in ("all", "aaa")]
    if key == "fed":                       # decision 76: the New York Fed, one request from the last published day
        last = fed_last_published(env)
        start = (last - dt.timedelta(days=10)) if last else nyfed.FIRST_DATE
        return [("effr.json", nyfed.url(start, today))]
    if key == "boe":
        start = (dt.date.fromisoformat(stored) - dt.timedelta(days=10)) if stored else dt.date(1975, 1, 1)
        return [("IUDBEDR.csv", pol.BOE_URL.replace("Datefrom=01/Jan/1975", f"Datefrom={_boe_datefrom(start)}"))]
    if key == "ecb":
        return [(f"{s}.csv", pol.ECB_URL.format(key=s)) for s in ("DFR", "MRR_FR")]
    if key == "boj":
        start = (dt.date.fromisoformat(stored) - dt.timedelta(days=10)) if stored else None
        api = pol.BOJ_API_URL + (f"&startDate={start:%Y%m}" if start else "")
        return [("STRDCLUCON.csv", api)] + [(f"{n}.csv", pol.BOJ_DISCOUNT_URL.format(name=n))
                                            for n in pol.BOJ_DISCOUNT_FILES]
    if key == "us_macro":                  # decisions 76-78: one BLS v1 POST, then one BEA GET per NIPA table
        years = ",".join(str(y) for y in macro_years(today))
        return [("bls.json", blsrc.API)] + [(f"bea_{t}.json", beasrc.url(t, years)) for t in beasrc.TABLES]
    if key == "ons":
        from . import macro_uk
        from .sources import ons
        return [(f"{x.stem}.csv", ons.GENERATOR + x.path) for x in macro_uk.ROUTINE]
    if key == "calendar":
        return calendar_plan(env, now)[0]
    if key == "auctions_us":
        return auctions_plan(env)
    if key == "auctions_jp":
        from . import auctions_jp as aj
        today = now.astimezone(TOKYO).date()
        return [("calendar.html", aj.calendar_url(today.year, today.month))]
    if key == "auctions_de":
        from . import auctions_de as ad
        return [("outstanding.html", ad.OUTSTANDING_URL)]
    if key == "fr_tec":
        from . import curves_fr
        return [("selection_5385693.csv", curves_fr.URL)]
    if key in LAB1_SOURCES:                                 # decision 143: what a run of the source requests
        from . import fetch_fred
        from . import factors as fx
        from . import lab1_refresh as l1
        if key == "lab1_yahoo":
            return [(f"{t}.json", l1.YAHOO_CHART_URL.format(ticker=t))
                    for t in l1.yahoo_tickers()]
        if key == "lab1_fred":
            return [(f"{s}.csv", fetch_fred.FRED_URL.format(series_id=s)) for s in l1.fred_ids()]
        if key == "ff":
            from . import french
            return [(z, french.url(n)) for n, z in french.FILES.items()]
        if key == "tradingview":                            # 186(5): a local folder, no request (a new ticker's
            return []                                       # name may cost one Yahoo request, counted when made)
        if key == "equities":                               # 191(2.4): one request per batch of at most 50
            todo, _ = equities_todo(env)
            return [(f"batch{i + 1}.json", equities_url(b)) for i, b in enumerate(equities_batches(todo))]
        return [("VIX_History.csv", l1.CBOE_VIX_URL)]
    if key in LIQUIDITY_SOURCES:                            # decision 180
        return liquidity_plan(key, env, now)
    if key == "credit":                                     # decision 179: two FRED CSVs
        from . import credit, fetch_fred
        return [(f"{s}.csv", fetch_fred.FRED_URL.format(series_id=s)) for s in credit.IDS]
    if key == "eurostat":
        from . import macro_ea
        return ([(f"{d}_dataflow.xml", macro_ea.dataflow_url(d))
                 for d in ("prc_hicp_minr", "namq_10_gdp", "une_rt_m", "prc_hicp_fpd")]
                + [("ei_lm_m_vtg_constraint.xml", macro_ea.constraint_url("ei_lm_m_vtg")),
                   ("ei_na_q_vtg_constraint.xml", macro_ea.constraint_url("ei_na_q_vtg"))])
    raise UpdateError(f"unknown source {key!r}")


PLAN_NOTES = {"jp": "plus historical/jgbcme_all.csv only if a business day is missing before the current-month file",
              "de": "one SDMX web-service request for all 30 maturities from startPeriod (decision 52(d))" if BBK_SDMX
              else "30 full series (rest/download; the SDMX web service is used once switched, decision 52(d))",
              "fed": "New York Fed EFFR search from the last published day - 10 days (decision 76); DFEDTAR and "
                     "FEDFUNDS are not refreshed",
              "us_macro": "one BLS v1 POST (6 series) and 3 BEA NIPA GETs (T20804, T10101, T10106), this year and the "
                          "five before (decision 78(2)); the BEA key is added at sending, never shown (decision 77)",
              "ecb": "full series (a few KB each); MRR_MBR ended 2008: not refetched",
              "ecb_irs": "full series (a few KB each)",
              "ecb_yc": "2 ECB data API requests (all and AAA, 12 maturities each) from the last stored date - 10 days; "
                        "the full history from 2004-09-06 when nothing is stored (item 16b)"}


def fed_last_published(env: Env) -> dt.date | None:
    """The newest day with a stored effective rate (DFF / EFFR): the start of the New York Fed's window."""
    try:
        rows, _, _ = pol.load("fed", env.policy_dir)
    except FileNotFoundError:
        return None
    eff = rows["effective"].dropna()
    return eff.index[-1].date() if len(eff) else None


MACRO_PARTS = ("bls", "bea")
# Decision 78(2): BLS revises 5 years of seasonally adjusted CPI and PPI each February, so normal us_macro runs fetch this
# year and the five before. BLS v1 allows 10 years per query ("Unregistered users may request up to 10 years per
# query.", https://www.bls.gov/developers/api_faqs.htm), so one POST still covers it.
MACRO_WINDOW_YEARS = 6


def macro_years(today: dt.date) -> list[int]:
    return list(range(today.year - MACRO_WINDOW_YEARS + 1, today.year + 1))
# `cli update --full-history <choice>` -> (source, parts): `bls` keeps the BLS-only run of decision 76; `us_macro` runs
# BLS and BEA together, so the cut-over is one bot commit (decision 77, B5)
FULL_HISTORY_CHOICES: dict[str, tuple[str, tuple[str, ...] | None]] = {
    "fed": ("fed", None), "bls": ("us_macro", ("bls",)), "us_macro": ("us_macro", MACRO_PARTS)}


def full_history_plan(key: str, now: dt.datetime, parts: tuple[str, ...] | None = None) -> list[tuple[str, str]]:
    """Decision 76(7): the approved one-time history requests, counted before sending. `fed`: the New York Fed from
    its first date in at most 3 windows; `us_macro`: BLS 10-year blocks from 1947 (6 series per query) and, with the
    BEA part (decision 77), one all-years request (`Year=X`) per NIPA table."""
    today = now.astimezone(NY).date()
    if key == "fed":
        return [(f"effr_{a:%Y%m%d}.json", nyfed.url(a, b)) for a, b in nyfed.windows(nyfed.FIRST_DATE, today)]
    if key == "us_macro":
        parts = parts or MACRO_PARTS
        out = []
        if "bls" in parts:
            out += [(f"bls_{a}_{b}.json", blsrc.API) for a, b in blsrc.blocks(blsrc.FULL_HISTORY_FROM, today.year)]
        if "bea" in parts:
            out += [(f"bea_{t}_all.json", beasrc.url(t, "X")) for t in beasrc.TABLES]
        return out
    raise UpdateError(f"no full-history mode for {key!r}")


FULL_HISTORY_LIMITS = {"fed": 3, "us_macro": 11}


def plan_note(key: str, env: Env, now: dt.datetime) -> str | None:
    if key == "calendar":
        return calendar_plan(env, now)[1]
    return PLAN_NOTES.get(key)


# ---------------------------------------------------------------------------
# The release calendar (decisions 59, 60(4))
# ---------------------------------------------------------------------------

CAL_EXPORT_FROM_PAGE = "<the JSON link read from the calendar page>"
CAL_FALLBACK = "Fallback: save the Weekly Export JSON and run fetch-calendar --from-dir"


def calendar_link_state(env: Env) -> dict:
    """The export link the check works from (decision 110 A3): the stored one, or the link the actuals reader found on
    the calendar page (data/calendar/actuals.meta.json, its own lock) when that read is newer. The engine records it in
    calendar.meta.json at its next check, under the update lock."""
    st = cal.link_state(read_meta(meta_paths("calendar", env)[0]))
    try:
        am = json.loads((Path(env.calendar_dir) / "actuals.meta.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        am = {}
    a_read, c_read = _parse_iso(am.get("page_read_utc")), _parse_iso(st["page_read_utc"])
    if am.get("export_link") and a_read and (c_read is None or a_read > c_read or not st["export_link"]):
        st = {**st, "export_link": am["export_link"], "export_version": cal.link_version(am["export_link"]),
              "page_read_utc": am["page_read_utc"], "page_read_week": cal.week_start(a_read).isoformat(),
              "link_from": "actuals"}
    return st


def calendar_plan(env: Env, now: dt.datetime) -> tuple[list[tuple[str, str]], str]:
    """The calendar check's requests and why. Decision 110 A3: the calendar page is read by the actuals reader, which
    stores the export link it finds; C-2's weekly page read is gone. The check reads the page itself only when no link
    is stored anywhere (a first run); then one GET of the export link, conditional on the stored ETag."""
    st = calendar_link_state(env)
    reqs, why = [], []
    if not st["export_link"]:
        reqs.append(("calendar.html", cal.CALENDAR_PAGE))
        why.append("no export link stored: read the calendar page")
    else:
        read = _parse_iso(st["page_read_utc"])
        why.append(f"export link from the calendar page read {read.astimezone(NY):%a %d %b %H:%M} New York"
                   if read else "stored export link")
    reqs.append(("export.json", CAL_EXPORT_FROM_PAGE if reqs else st["export_link"]))
    why.append(f"GET with If-None-Match {st['etag']}" if st["etag"] else "GET without If-None-Match (no ETag stored)")
    why.append(f"{len(reqs)} request{'s' if len(reqs) != 1 else ''}")
    return reqs, "; ".join(why)


def _cal_fail(reason: str) -> UpdateError:
    return UpdateError(f"{reason}; stopped. {CAL_FALLBACK}")


def _calendar_state(env: Env, now: dt.datetime, st: dict, result: str, reason: str = "") -> None:
    """logs/update_state.json, entry calendar.calendar: link, version, ETag, Last-Modified, week stored, last check and
    its result (ok, not modified, unchanged, failed), and the last calendar-page read (decision 60, B2)."""
    state = read_state(env)
    state.setdefault("calendar", {})["calendar"] = {**st, "last_check_utc": _iso(now), "result": result,
                                                    **({"reason": reason} if reason else {})}
    write_state(env, state)


def _calendar_update(ctx: Ctx, now: dt.datetime) -> None:
    """Decision 60(4), as changed by decision 110 A3: page read only with no link stored anywhere, then a conditional
    GET of the export link. 304: the check is recorded in the meta, no data file is touched. 200: parsed and stored (a
    new copy of a week replaces that week's rows; identical bytes only record `unchanged_since`). Anything else, or a
    challenge page: the source fails, nothing is written, the failure names the --from-dir fallback."""
    env, out = ctx.env, ctx.outcome
    base = Path(env.calendar_dir)
    mp = meta_paths("calendar", env)[0]
    meta = read_meta(mp)
    st = calendar_link_state(env)
    reqs, _ = calendar_plan(env, now)
    # The last page read is carried forward unchanged unless this check reads the page (a 200 without a page read
    # must not look like one).
    top: dict[str, Any] = {"page_read_utc": st["page_read_utc"], "page_read_week": st["page_read_week"]}
    link = st["export_link"]
    try:
        if reqs[0][1] == cal.CALENDAR_PAGE:
            code, page_p, _ = ctx.request("calendar.html", cal.CALENDAR_PAGE)
            page = page_p.read_text(encoding="utf-8", errors="replace") if page_p.exists() else ""
            if code != 200:
                raise _cal_fail(f"calendar page HTTP {code}")
            if cal.is_challenge(page) and "Weekly Export" not in page:
                raise _cal_fail("calendar page is a challenge page")
            try:
                new_link = cal.export_link(page)
            except cal.CalendarError as exc:
                raise _cal_fail(str(exc)) from None
            if link and new_link != link:
                log(env, {"run": ctx.run_id, "source": "calendar", "event": "export_link_changed", "old": link,
                          "new": new_link})
            link = new_link
            top.update({"page_read_utc": _iso(now), "page_read_week": cal.week_start(now).isoformat()})
        etag = st["etag"]
        code, body_p, hdr = ctx.request("export.json", link, {"If-None-Match": etag} if etag else None)
        top.update({"export_link": link, "export_version": cal.link_version(link)})
        if code == 304:
            lu = {"checked_utc": _iso(now), "result": "not modified", "week": meta.get("latest_week"),
                  "requests": out.requests}
            m = {**meta, **top, "last_update": lu}
            out.files = [str(p) for p in write_files([(mp, meta_bytes(mp, m))])]
            out.status, out.reason, out.last_date = "no newer date", "not modified (304)", meta.get("latest_week")
            _calendar_state(env, now, cal.link_state(m), "not modified")
            return
        if code != 200:
            raise _cal_fail(f"weekly export HTTP {code}")
        raw = body_p.read_bytes() if body_p.exists() else b""
        if cal.is_challenge(raw[:4000].decode("utf-8", "replace")):
            raise _cal_fail("weekly export is a challenge page")
        try:
            parsed = cal.parse_export(raw)
        except cal.CalendarError as exc:
            raise _cal_fail(f"weekly export not usable ({exc})") from None
        wk = parsed.week.isoformat()
        old_raw = base / "raw" / f"{wk}.json"
        same = old_raw.exists() and old_raw.read_bytes() == raw
        if not same:
            old = cal.load_events(base)
            old_wk = old[old["week"] == wk].set_index("uid")
            new_ev = parsed.events.set_index("uid")
            out.rows_added = int((~new_ev.index.isin(old_wk.index)).sum())
            both = new_ev.index.intersection(old_wk.index)
            if len(both):
                cols = ["title", "impact", "type", "forecast_text", "previous_text", "time_raw"]
                diff = new_ev.loc[both, cols].astype(str).ne(old_wk.loc[both, cols].astype(str)).any(axis=1)
                out.rows_revised = int(diff.sum())
        result = "unchanged" if same else "ok"
        new_etag = cal.header_value(hdr, "etag") or etag
        lm = cal.header_value(hdr, "last-modified")
        top.update({"etag": new_etag, "last_modified": lm, "week_last_stored": wk})
        lu = {"checked_utc": _iso(now), "result": result, "week": wk, "requests": out.requests,
              "rows_added": out.rows_added, "rows_revised": out.rows_revised}
        changed = cal.store(raw, parsed, {"export_link": link, "etag": new_etag, "last_modified": lm,
                                          "fetched_from": "download"}, base, top={**top, "last_update": lu})
        out.files = [str(p) for p in changed]
        out.status = "no newer date" if same else "ok"
        out.reason = "unchanged (identical 200)" if same else f"week of {wk} stored"
        out.last_date = last_stored("calendar", env)
        _calendar_state(env, now, cal.link_state(read_meta(mp)), result)
    except UpdateError as exc:
        _calendar_state(env, now, st, "failed", str(exc))
        raise


def uk_real_stored(env: Env) -> bool:
    return all(cv.curve_path(c, env.curves_dir).exists() for c in ("uk_real", "uk_inflation"))


# ---------------------------------------------------------------------------
# US Treasury auctions (roadmap item 17, A-1; decision 95(6)-(7))
# ---------------------------------------------------------------------------

AUCTION_MAX_PAGES = 10                   # the full load stops here (399 rows fit one page of 1,000 on 2026-11-24)


def auctions_plan(env: Env) -> list[tuple[str, str]]:
    """Nothing stored: the full load (page 1 of each table at 1,000 rows; later pages only if the answer says so).
    Otherwise one page of each table, newest close dates first."""
    from . import auctions as au
    full = au.needs_full_load(au.load(env.auctions_dir))
    size = au.PAGE_SIZE if full else au.LATEST_PAGE
    return [("auctions_v2-1.json", au.url(au.AUCTIONS_EP, size=size, latest=not full)),
            ("upcoming_v2-1.json", au.url(au.UPCOMING_EP, size=size, latest=not full))]


def _auctions_us_update(ctx: Ctx, now: dt.datetime) -> None:
    from . import auctions as au
    env = ctx.env
    base = Path(env.auctions_dir)
    base.mkdir(parents=True, exist_ok=True)
    mp = meta_paths("auctions_us", env)[0]
    stored = au.load(base)
    full = au.needs_full_load(stored)
    if stored is not None and full:          # a reload for new columns: rows not read again keep "" in them
        stored = stored.reindex(columns=au.NAMES, fill_value="")
    meta = read_meta(mp)
    before = meta.get("latest_result_date")
    frames, dictionary, tables = [], {}, {}
    for name, url in auctions_plan(env):
        table = "auctions_v2" if name.startswith("auctions") else "upcoming_v2"
        pages = [json.loads(ctx.get(name, url).read_text(encoding="utf-8"))]
        total = int((pages[0].get("meta") or {}).get("total-pages") or 1) if full else 1
        for n in range(2, min(total, AUCTION_MAX_PAGES) + 1):
            pages.append(json.loads(ctx.get(f"{table}-{n}.json", au.url(
                au.AUCTIONS_EP if table == "auctions_v2" else au.UPCOMING_EP, page=n)).read_text(encoding="utf-8")))
        if total > AUCTION_MAX_PAGES:
            raise UpdateError(f"{table}: {total} pages, more than the {AUCTION_MAX_PAGES} allowed; nothing written")
        try:
            frame = pd.concat([au.parse(j, table) for j in pages], ignore_index=True)
        except au.AuctionError as exc:
            raise UpdateError(str(exc)) from None
        frames.append(frame)
        dictionary[table] = au.field_dictionary(pages[0].get("meta") or {})
        rd = sorted(r for r in frame["record_date"] if r)
        read = {"rows_read": int(len(frame)), "total_count": (pages[0].get("meta") or {}).get("total-count"),
                "first_record_date": rd[0] if rd else None, "last_record_date": rd[-1] if rd else None,
                "read_utc": _iso(now)}
        tables[table] = {"endpoint": au.AUCTIONS_EP if table == "auctions_v2" else au.UPCOMING_EP,
                         ("full_load" if full else "latest_read"): read}
    today = now.astimezone(NY).date()
    df, counts = au.merge(stored, frames[0], today)
    df, c2 = au.merge(df, frames[1], today)
    added, updated = counts["added"] + c2["added"], counts["updated"] + c2["updated"]
    results = df[df["status"] == "result"]
    latest = results["auction_date"].max() if len(results) else None
    rd_all = sorted(r for r in df["record_date"] if r)
    fields = {
        "source": "U.S. Department of the Treasury, Fiscal Data API (api.fiscaldata.treasury.gov)",
        "tables": {k: {**meta.get("tables", {}).get(k, {}), **v} for k, v in tables.items()},
        "decision": "roadmap item 17, A-1; decisions 95(6)-(7); git-ignored, local",
        "key": "security_id (CUSIP) + auction_date (competitive close date): a reopened security is auctioned again",
        "units": au.UNITS,
        "field_dictionary": {**meta.get("field_dictionary", {}), **{k: v for d in dictionary.values() for k, v in d.items()}},
        "time_zone": "close times as published (labelled \"EST\" by Fiscal Data) are New York local times; "
                     "close_time_ny uses America/New_York (daylight saving), never a fixed UTC-5",
        "bid_to_cover_note": "excludes SOMA amounts (Fiscal Data definition)",
        "rows": int(len(df)), "by_status": {k: int(v) for k, v in df["status"].value_counts().items()},
        "by_kind": {k: int(v) for k, v in df["kind"].value_counts().items()},
        "first_record_date": rd_all[0] if rd_all else None, "last_record_date": rd_all[-1] if rd_all else None,
        "first_auction_date": df["auction_date"].min() if len(df) else None,
        "last_auction_date": df["auction_date"].max() if len(df) else None,
        "latest_result_date": latest, "full_load": bool(full) or meta.get("full_load", False),
        "retrieved_utc": meta.get("retrieved_utc") or _iso(now),
    }
    _finish(ctx, now, [(base / "us.csv", au.csv_bytes(df))], mp, meta, fields, added, updated, latest, before,
            {"requests": ctx.outcome.requests, "dropped_past_upcoming": counts["dropped_past_upcoming"] +
             c2["dropped_past_upcoming"], "mode": "full load" if full else "latest page"})


def _jp_get(ctx: Ctx, name: str, url: str) -> Path:
    """One MoF GET through `Ctx.request` (decision 189(2)): throttled, logged and retried like the other sources (a
    temporary status, or no answer from a timeout or failed connection, within the run's retry budget and
    auctions_jp.MAX_REQUESTS); anything but HTTP 200 (a redirect included) stops the source."""
    from . import auctions_jp as aj
    code, dest, _ = ctx.request(name, url, via=lambda u, d, h, hd: ctx.env.jp_http(u, d), retry_no_answer=True,
                                max_requests=aj.MAX_REQUESTS)
    if code != 200:
        raise UpdateError(f"HTTP {code} from {url}: stopped (refusals and redirects end the run, decision 96(5))")
    return dest


def _auctions_jp_update(ctx: Ctx, now: dt.datetime) -> None:
    """Decision 98, A-3: the MoF calendar for this month (next month's too in the last 7 days, when the index lists it),
    then announcement and result pages not yet stored, at most auctions_jp.MAX_REQUESTS a run."""
    from . import auctions_jp as aj
    env = ctx.env
    base = Path(env.auctions_dir)
    base.mkdir(parents=True, exist_ok=True)
    mp = meta_paths("auctions_jp", env)[0]
    stored = aj.load(base)
    meta = read_meta(mp)
    before = meta.get("latest_result_date")
    retrieved = _iso(now)
    today = now.astimezone(TOKYO).date()
    nxt = (today.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    index = None
    pages = [_jp_get(ctx, "calendar-0.html", aj.calendar_url(today.year, today.month)).read_text(encoding="utf-8", errors="replace")]
    # decision 100(5): in the last 7 days of a month the index and next month's page are read once per Tokyo day
    read_next = (nxt - today).days <= 7 and meta.get("next_month_read_on") != today.isoformat()
    if read_next and ctx.outcome.requests < aj.MAX_REQUESTS:
        index = _jp_get(ctx, "index.html", aj.INDEX_URL).read_text(encoding="utf-8", errors="replace")
        for u in aj.calendar_urls_for(today, index)[1:]:
            if ctx.outcome.requests < aj.MAX_REQUESTS:
                pages.append(_jp_get(ctx, "calendar-1.html", u).read_text(encoding="utf-8", errors="replace"))
    try:
        entries = [e for p in pages for e in aj.parse_calendar(p)]
    except aj.JpAuctionError as exc:
        raise UpdateError(str(exc)) from None
    have = {} if stored is None else {aj._key(r): r for r in stored.to_dict("records")}
    rows, skipped = [], 0
    for e in entries:
        key = aj._key({"kind": e["kind"], "security_id": e["security_id"], "auction_date": e["auction_date"]})
        old = have.get(key)
        if e["status"] == "result":
            if old and old.get("status") == "result" and (old.get("lowest_price") or old.get("stop_yield")
                                                          or old.get("highest_spread")):
                # stored; only the calendar line's names are merged in (no request): a result loaded from a file
                # may lack them. A result stored without price or yield is read again.
                rows.append({**{c: "" for c in aj.NAMES}, "country": "jp", "status": "result",
                             **{k: e.get(k, "") for k in ("kind", "security_id", "security_desc", "term",
                                                           "issue_number", "auction_date")}})
                continue
            if ctx.outcome.requests >= aj.MAX_REQUESTS:
                skipped += 1
                continue
            page = _jp_get(ctx, f"result-{len(rows)}.html", e["result_url"]).read_text(encoding="utf-8", errors="replace")
            try:
                r = aj.parse_result(page, e["result_url"], e)
            except (aj.JpAuctionError, ValueError) as exc:
                raise UpdateError(f"result page {e['result_url']}: {exc}") from None
            r["retrieved_utc"] = retrieved
            rows.append(r)
        else:
            ann = None
            # an announcement is read once (its page may hold no "About ... billion yen"), and once more when the
            # announcement parser has changed since (decision 100(3): the liquidity wording)
            reread = meta.get("announcement_parser") != aj.ANNOUNCEMENT_PARSER
            if e["status"] == "announced" and not (old and (old.get("offering_amount") or
                                                             (old.get("source_url") == e["announcement_url"]
                                                              and not reread))):
                if ctx.outcome.requests >= aj.MAX_REQUESTS:
                    skipped += 1
                else:
                    ann = aj.parse_announcement(_jp_get(ctx, f"announcement-{len(rows)}.html", e["announcement_url"])
                                                .read_text(encoding="utf-8", errors="replace"))
            rows.append(aj.entry_row(e, retrieved, ann))
    df, counts = aj.merge(stored, pd.DataFrame(rows, columns=aj.NAMES))
    latest = df[df["status"] == "result"]["auction_date"].max() if len(df) else None
    fields = aj.meta_fields(df, {"retrieved_utc": meta.get("retrieved_utc") or retrieved,
                                 "pages_left_for_later_runs": skipped,
                                 "announcement_parser": aj.ANNOUNCEMENT_PARSER if not skipped
                                 else meta.get("announcement_parser"),
                                 "next_month_read_on": today.isoformat() if index is not None
                                 else meta.get("next_month_read_on", "")})
    _finish(ctx, now, [(base / "jp.csv", aj.csv_bytes(df))], mp, meta, fields, counts["added"], counts["updated"],
            latest if latest == latest else None, before, {"requests": ctx.outcome.requests, "pages_left": skipped})


def _auctions_de_update(ctx: Ctx, now: dt.datetime) -> None:
    """Decision 100 (A-4): the outstanding-auctions page, then each listed item page not yet read and its JSON (2
    requests an item), at most auctions_de.MAX_REQUESTS a run; anything but HTTP 200 stops the source (96(5))."""
    from . import auctions_de as ad
    env = ctx.env
    base = Path(env.auctions_dir)
    base.mkdir(parents=True, exist_ok=True)
    mp = meta_paths("auctions_de", env)[0]
    stored = ad.load(base)
    meta = read_meta(mp)
    before = meta.get("latest_result_date")
    retrieved = _iso(now)
    read: dict = dict(meta.get("items_read") or {})
    page = _jp_get(ctx, "outstanding.html", ad.OUTSTANDING_URL).read_text(encoding="utf-8", errors="replace")
    paths = ad.item_paths(page)
    if not paths:
        raise UpdateError("the outstanding-auctions page lists no items (layout changed?)")
    rows, left = [], 0
    for i, path in enumerate(p for p in paths if p not in read):
        if ctx.outcome.requests + 2 > ad.MAX_REQUESTS:
            left += 1
            continue
        html = _jp_get(ctx, f"item{i}.html", ad.BASE + path).read_text(encoding="utf-8", errors="replace")
        link = ad.json_link(html)
        if not link:
            raise UpdateError(f"no JSON link on {ad.BASE + path}")
        data = _jp_get(ctx, f"item{i}.json", link).read_text(encoding="utf-8", errors="replace")
        try:
            rows += ad.parse_json(json.loads(data), ad.BASE + path, link, retrieved)
        except (ad.DeAuctionError, ValueError, KeyError) as exc:
            raise UpdateError(f"{link}: {exc}") from None
        read[path] = link
    df, counts = ad.merge(stored, pd.DataFrame(rows, columns=ad.NAMES))
    latest = df[df["status"] == "result"]["auction_date"].max() if len(df) else None
    fields = ad.meta_fields(df, {"retrieved_utc": meta.get("retrieved_utc") or retrieved, "items_read": read,
                                 "items_listed": paths, "pages_left_for_later_runs": left})
    _finish(ctx, now, [(base / "de.csv", ad.csv_bytes(df))], mp, meta, fields, counts["added"], counts["updated"],
            latest if latest == latest else None, before, {"requests": ctx.outcome.requests, "items_left": left})


def _uk_real_items(ctx: Ctx, files: dict[str, Path], now: dt.datetime) -> tuple[list, dict]:
    """Decision 64(4): uk_real and uk_inflation from the same latest ZIP (0 extra requests), plus their archives on
    archive day. The same merge and refusal rules as the nominal curve. Returns (write items, last_update extras)."""
    env = ctx.env
    items, extra = [], {}
    if not uk_real_stored(env):
        return items, {"real_inflation": "not stored yet (run fetch-curves --country uk_real)"}
    for code, kind, zname in (("uk_real", "real", "glcrealddata.zip"), ("uk_inflation", "inflation", "glcinflationddata.zip")):
        stored, meta = cv.load_curve(code, env.curves_dir)
        frames = []
        if zname in files:
            frames.append(cr.parse_boe_kind(files[zname], kind)[0])
        frames.append(cr.parse_boe_kind(files["latest-yield-curve-data.zip"], kind)[0])
        new = pd.concat(frames).sort_index()
        new = new[~new.index.duplicated(keep="last")]
        merged, added, revised = merge(stored, new)
        lu = {"checked_utc": _iso(now), "result": "ok" if (added or revised) else "no newer date", "rows_added": added,
              "rows_revised": revised, "last_date": merged.index[-1].strftime("%Y-%m-%d"), "via": "uk"}
        items += cr.store_items(code, merged, {**meta, "last_update": lu}, env.curves_dir)
        extra[code] = {"rows_added": added, "rows_revised": revised}
    return items, extra


def _download(ctx: Ctx, reqs: list[tuple[str, str]]) -> dict[str, Path]:
    return {name: ctx.get(name, url) for name, url in reqs}


def _curve_update(key: str, ctx: Ctx, now: dt.datetime) -> None:
    env, out = ctx.env, ctx.outcome
    stored, meta = cv.load_curve(key, env.curves_dir)
    lu_extra: dict[str, Any] = {}
    files = _download(ctx, plan(key, env, now))
    if key == "us":
        frames = [cv.parse_us_par(files[n].read_text(encoding="utf-8-sig")) for n in sorted(files)]
        new = pd.concat(frames).sort_index()
        new = new[~new.index.duplicated(keep="last")]
    elif key == "us_real":
        frames = [cr.parse_us_real(files[n].read_text(encoding="utf-8-sig"))[0] for n in sorted(files)]
        new = pd.concat(frames).sort_index()
        new = new[~new.index.duplicated(keep="last")]
    elif key == "de" and "BBSIS_sdmx.csv" in files:
        new = parse_bbk_sdmx(files["BBSIS_sdmx.csv"].read_text(encoding="utf-8-sig"))
    elif key == "de":
        new = pd.DataFrame({f"{m}Y": cv.parse_bbk(files[f"R{m:02d}XX.csv"].read_text(encoding="utf-8-sig"))[0]
                            for m in range(1, 31)})
        new.index = pd.DatetimeIndex(new.index, name="date")
    elif key == "uk":
        frames = []
        if "glcnominalddata.zip" in files:
            with zipfile.ZipFile(files["glcnominalddata.zip"]) as z:
                for name in sorted(z.namelist()):
                    if name.lower().endswith(".xlsx"):
                        frames.append(cv.parse_boe_spot(z.read(name)))
            lu_extra["archive_month"] = f"{now.astimezone(NY):%Y-%m}"
        with zipfile.ZipFile(files["latest-yield-curve-data.zip"]) as z:
            name = next(n for n in z.namelist() if "nominal" in n.lower())
            frames.append(cv.parse_boe_spot(z.read(name)))
        new = pd.concat(frames).sort_index()
        new = new[~new.index.duplicated(keep="last")]
        real_items, real_extra = _uk_real_items(ctx, files, now)   # computed (and refused) before anything is written
        lu_extra["real_inflation"] = real_extra
    elif key == "jp":
        new = cv.parse_mof(files["jgbcme.csv"].read_text(encoding="cp932"))
        last = stored.index[-1].date()
        if business_days_between(last, new.index.min().date() - dt.timedelta(days=1)) > 0:
            hist = cv.parse_mof(ctx.get("jgbcme_all.csv", cv.JP_HISTORICAL_URL).read_text(encoding="cp932"))
            new = pd.concat([hist, new]).sort_index()
            new = new[~new.index.duplicated(keep="last")]
    else:
        raise UpdateError(key)
    if "archive_month" not in lu_extra and key == "uk" and meta.get("last_update", {}).get("archive_month"):
        lu_extra["archive_month"] = meta["last_update"]["archive_month"]
    merged, added, revised = merge(stored, new)
    data = cv.curve_bytes(merged)
    fields = cv.curve_meta_fields(merged)
    if key == "us":                    # decision 98(1): Treasury's stated inputs, written by code on the next refresh
        fields.update({"convention_as_stated": cv.US_CONVENTION, "methodology_source": cv.US_METHODOLOGY_SOURCE})
    _finish(ctx, now, [(cv.curve_path(key, env.curves_dir), data)], cv.meta_path(key, env.curves_dir), meta, fields,
            added, revised, fields["last_date"], stored.index[-1].strftime("%Y-%m-%d"), lu_extra)
    if key == "uk" and real_items:
        ctx.outcome.files += [str(p) for p in write_files(real_items)]


def _fr_update(ctx: Ctx, now: dt.datetime) -> None:
    """Decision 101(9): one Webstat export (the whole history, newest first), no redirect followed (96(5)); merged by
    date, revised values replace stored ones and are counted."""
    from . import curves_fr
    env = ctx.env
    try:
        stored, meta = cv.load_curve("fr", env.curves_dir)
    except cv.CurveError:
        raise UpdateError("France is not stored yet: python -m macrolab.cli fetch-curves --country fr") from None
    text = _jp_get(ctx, "selection_5385693.csv", curves_fr.URL).read_text(encoding="utf-8")
    try:
        new = curves_fr.parse(text)
    except cv.CurveError as exc:
        raise UpdateError(str(exc)) from None
    merged, added, revised = merge(stored, new)
    fields = {**cv.curve_meta_fields(merged), "retrieved_utc": _iso(now)}
    _finish(ctx, now, [(cv.curve_path("fr", env.curves_dir), cv.curve_bytes(merged))], cv.meta_path("fr", env.curves_dir),
            meta, fields, added, revised, fields["last_date"], stored.index[-1].strftime("%Y-%m-%d"))


def _ecb_irs_update(ctx: Ctx, now: dt.datetime) -> None:
    env = ctx.env
    stored, meta = cv.load_ecb(env.curves_dir)
    files = _download(ctx, plan("ecb_irs", env, now))
    new = pd.DataFrame({c: cv.parse_ecb_csv(files[f"IRS_{c}.csv"].read_text(encoding="utf-8-sig"), k)
                        for c, k in cv.ECB_KEYS.items()})
    new.index.name = "month"
    merged, added, revised = merge(stored, new)
    merged.index.name = "month"
    data = merged.to_csv(float_format="%.10g", lineterminator="\n").encode("utf-8")
    fields = {"first_month": {c: s.first_valid_index() for c, s in merged.items()},
              "last_month": {c: s.last_valid_index() for c, s in merged.items()}}
    mp = Path(env.curves_dir) / f"{cv.ECB_FILE}.meta.json"
    last = max(v for v in fields["last_month"].values() if v)
    _finish(ctx, now, [(Path(env.curves_dir) / f"{cv.ECB_FILE}.csv", data)], mp, meta, fields, added, revised, last,
            max(v for v in meta["last_month"].values() if v))


def _ecb_yc_update(ctx: Ctx, now: dt.datetime) -> None:
    """Item 16b (decision 102(5)): both ECB curves; each merged by date (stored rows before the download kept), or
    written whole when nothing is stored; both computed (and refused) before anything is written."""
    env = ctx.env
    files = _download(ctx, plan("ecb_yc", env, now))
    Path(env.curves_dir).mkdir(parents=True, exist_ok=True)
    done = {}
    for kind in ("all", "aaa"):
        code = ea.CODES[kind]
        try:
            new = ea.parse(files[f"{ea.FILES[kind]}.csv"].read_text(encoding="utf-8-sig"), kind)
        except cv.CurveError as exc:
            raise UpdateError(str(exc)) from None
        if cv.curve_path(code, env.curves_dir).exists():
            stored, meta = cv.load_curve(code, env.curves_dir)
            merged, added, revised = merge(stored, new)
            before = stored.index[-1].strftime("%Y-%m-%d")
        else:
            merged, added, revised, meta, before = new, int(len(new)), 0, {}, None
        fields = {**ea.meta(kind, meta.get("retrieved_utc") or _iso(now)), **cv.curve_meta_fields(merged)}
        done[kind] = (code, merged, meta, fields, added, revised, before)
    code, merged, meta, fields, added, revised, _ = done["aaa"]
    mp = cv.meta_path(code, env.curves_dir)
    changed = write_files([(cv.curve_path(code, env.curves_dir), cv.curve_bytes(merged))])
    m = _set_meta(meta, fields)
    if changed:
        m["retrieved_utc"] = _iso(now)
    m = _set_meta(m, {"last_update": {"checked_utc": _iso(now), "result": "ok" if (added or revised) else "no newer date",
                                      "rows_added": added, "rows_revised": revised, "last_date": fields["last_date"]}})
    aaa_files = changed + write_files([(mp, meta_bytes(mp, m))])
    aaa = {"rows_added": added, "rows_revised": revised, "last_date": fields["last_date"]}
    code, merged, meta, fields, added, revised, before = done["all"]
    _finish(ctx, now, [(cv.curve_path(code, env.curves_dir), cv.curve_bytes(merged))], cv.meta_path(code, env.curves_dir),
            meta, fields, added, revised, fields["last_date"], before, {"aaa": aaa})
    ctx.outcome.files += [str(p) for p in aaa_files]


def _policy_update(key: str, ctx: Ctx, now: dt.datetime) -> None:
    env = ctx.env
    rows, monthly, meta = pol.load(key, env.policy_dir)
    have = pol.stored_series(key, rows, monthly)
    reqs = plan(key, env, now)
    files = _download(ctx, reqs)
    folder = next(iter(files.values())).parent
    names = {n for n, _ in reqs}
    only = [s for s in pol.SOURCE_SERIES[key]
            if (f"{s}.csv" in names) or (key == "boj" and s == "BASIC") or (key == "boe")]
    fresh = pol.download_series(key, folder, local=True, only=tuple(only))
    added = revised = 0
    merged = dict(have)
    for sid, s in fresh.items():
        merged[sid], a, r = merge_series(have.get(sid, pd.Series(dtype=float)), s)
        if sid in ("FEDFUNDS",):
            continue                      # monthly cross-check only; not counted as rows
        added += a
        revised += r
    today = now.astimezone(NY).date()
    new_rows, new_monthly, extra = pol.assemble(key, merged, today)
    rb, mb = pol.frames_bytes(new_rows, new_monthly)
    fields = {**pol.meta_fields(key, new_rows, today), **extra}
    dp, mp_, metap = pol.paths(key, env.policy_dir)
    lu_extra = {}
    if key == "fed":
        lu_extra["fedfunds_month"] = (f"{today:%Y-%m}" if "FEDFUNDS.csv" in names
                                      else meta.get("last_update", {}).get("fedfunds_month"))
    main = pol.BANKS[key].main
    _finish(ctx, now, [(dp, rb), (mp_, mb)], metap, meta, fields, added, revised,
            fields["last_date"].get(main), meta.get("last_date", {}).get(main), lu_extra)


BEA_PENDING = ("PCEPI", "PCEPILFE", "A191RL1Q225SBEA", "GDPC1")
BEA_PENDING_LABEL = "pending BEA (decision 76)"


def bls_post(url: str, body: str, dest: Path) -> None:
    """One BLS v1 POST through the honest client (decision 76, C1): the JSON body on standard input."""
    hdr = dest.with_name(dest.name + ".hdr")            # decision 188(1): a failure carries its Retry-After
    r = net.run_curl(["-4", "-sS", "-L", "--fail", "--max-time", "120", "-A", cv.USER_AGENT, "-X", "POST",
                      "-H", "Content-Type: application/json", "--data-binary", "@-", "-D", str(hdr), "-o", str(dest), url],
                     input=body, capture_output=True, text=True)
    headers = hdr.read_text(encoding="latin-1", errors="replace") if hdr.exists() else ""
    hdr.unlink(missing_ok=True)
    if r.returncode != 0:
        exc = UpdateError(f"BLS request failed ({r.returncode}): {(r.stderr or '').strip()[:200]}")
        exc.retry_after = net.header_value(headers, "Retry-After")
        raise exc


def _macro_update(ctx: Ctx, now: dt.datetime) -> None:
    """Decisions 76 and 77: the six BLS series from BLS v1 and the four BEA series from the BEA NIPA API, stored under
    their FRED file names. A normal run posts once to BLS and sends one GET per NIPA table (this year and last) and
    merges; the approved full-history run posts 10-year BLS blocks from 1947 and one all-years GET per table, and
    replaces each file from its first published period (CPIAUCNS before 1947 stays as static FRED history, 77(3)).
    Without the BEA part (`--full-history bls`) the four BEA files are untouched and labelled pending."""
    env = ctx.env
    today = now.astimezone(NY).date()
    reqs = full_history_plan("us_macro", now, ctx.parts) if ctx.full_history else plan("us_macro", env, now)
    bls_reqs = [r for r in reqs if r[0].startswith("bls")]
    bea_reqs = [r for r in reqs if r[0].startswith("bea")] if "bea" in ctx.parts else []
    if bea_reqs and env.bea_fetch is beasrc.fetch:        # the key first: no BLS request is spent without it
        try:
            beasrc.check_key(os.environ.get(beasrc.KEY_ENV))
        except beasrc.BeaKeyError as exc:
            raise UpdateError(f"{exc}; nothing requested") from None
    if ctx.full_history:
        bodies = [blsrc.body(a, b) for a, b in blsrc.blocks(blsrc.FULL_HISTORY_FROM, today.year)]
    else:
        ys = macro_years(today)
        bodies = [blsrc.body(ys[0], ys[-1])]
    values: dict[str, list[pd.Series]] = {}
    notes: dict[str, dict] = {}
    for (name, url), body in zip(bls_reqs, bodies):
        try:
            v, n = blsrc.parse(ctx.post(name, url, body).read_text(encoding="utf-8"))
        except blsrc.BlsError as exc:
            raise UpdateError(str(exc)) from None
        for sid, ser in v.items():
            values.setdefault(sid, []).append(ser)
            prev = notes.setdefault(sid, {"preliminary_periods": [], "unavailable_periods": [], "other_notes": {}})
            prev["preliminary_periods"] = sorted(set(prev["preliminary_periods"]) | set(n[sid]["preliminary_periods"]))
            prev["unavailable_periods"] += n[sid]["unavailable_periods"]
            prev["other_notes"].update(n[sid]["other_notes"])
    staged: list[tuple[Path, bytes]] = []
    metas: list[tuple[Path, dict]] = []
    added = revised = 0
    lasts, before = [], []
    retrieved = today.isoformat()
    for bls_id, (sid, sa) in blsrc.SERIES.items():
        rev_path, _, meta_path = mu._paths(sid, env.macro_dir)
        stored = pd.read_csv(rev_path, index_col="date", dtype={"date": str})
        new = pd.concat(values[bls_id]).sort_index()
        new = new[~new.index.duplicated(keep="last")]
        new_df = pd.DataFrame({"value": new})
        new_df.index = new_df.index.strftime("%Y-%m-%d")
        new_df.index.name = "date"
        if ctx.full_history:
            keep = stored[stored.index < new_df.index[0]]
            merged = pd.concat([keep, new_df])
            common = new_df.index.intersection(stored.index)
            a = int(len(new_df.index.difference(stored.index)))
            r = sum(1 for i in common if _fmt(stored.at[i, "value"]) != _fmt(new_df.at[i, "value"]))
            dropped = stored.index[stored.index >= new_df.index[0]].difference(new_df.index)
            if len(dropped):
                log(env, {"run": ctx.run_id, "source": "us_macro", "event": "full_history_dropped", "series": sid,
                          "dates": list(dropped)})
        else:
            merged, a, r = merge(stored, new_df)
        added, revised = added + a, revised + r
        merged.index.name = "date"
        staged.append((rev_path, merged.to_csv(float_format="%.10g", lineterminator="\n").encode("utf-8")))
        meta = read_meta(meta_path)
        fields = {"first_observation": merged.index[0], "last_observation": merged.index[-1],
                  "source": blsrc.SOURCE.format(sid=bls_id), "bls_series": bls_id,
                  "credit": blsrc.CREDIT.format(sid=bls_id, date=retrieved),
                  "seasonal_adjustment": sa, "seasonal_adjustment_basis": f"as stated by the BLS series code {bls_id}",
                  "bls_footnotes": notes.get(bls_id, {}), "revised_source_since": meta.get("revised_source_since")
                  or (retrieved if ctx.full_history else None)}
        if ctx.full_history and keep.shape[0]:
            first = pd.Timestamp(new_df.index[0])
            last_static = pd.Timestamp(keep.index[-1])
            fields.update({"static_before": new_df.index[0],
                           "static_label": f"FRED {sid}, static (before MacroLab's BLS download starts, "
                                           f"{blsrc.FULL_HISTORY_FROM}; decision 77(3))",
                           "history_segments": [
                               {"from": f"{pd.Timestamp(keep.index[0]):%Y-%m}", "to": f"{last_static:%Y-%m}",
                                "source": f"FRED {sid}, static history (decision 77(3))"},
                               {"from": f"{first:%Y-%m}", "source": f"BLS {bls_id}"}]})
        metas.append((meta_path, _set_meta(meta, fields)))
        lasts.append(merged.index[-1])
        before.append(stored.index[-1])
    pending_items = []
    refusals: list[str] = []
    if "bea" in ctx.parts:
        a, r, bea_lasts, bea_before = _bea_part(ctx, bea_reqs, retrieved, staged, metas, refusals)
        added, revised = added + a, revised + r
        lasts += bea_lasts
        before += bea_before
    else:
        for sid in BEA_PENDING:                            # stored values stay; labelled until the BEA part runs
            meta_path = mu._paths(sid, env.macro_dir)[2]
            meta = read_meta(meta_path)
            if meta.get("pending") != BEA_PENDING_LABEL:
                pending_items.append((meta_path, meta_bytes(meta_path, _set_meta(meta, {"pending": BEA_PENDING_LABEL}))))
    out = ctx.outcome
    out.rows_added, out.rows_revised, out.last_date = added, revised, max(lasts)
    changed_data = write_files(staged)
    status = "ok" if (added or revised) else "no newer date"
    lu = {"checked_utc": _iso(now), "result": status, "rows_added": added, "rows_revised": revised,
          "last_date": max(lasts)}
    meta_items = []
    for (mpth, meta), (dpth, _) in zip(metas, staged):
        # decision 78(5): the revised values were fetched from BLS or BEA in this run, changed or not
        m = _set_meta(meta, {"last_update": lu, "revised_retrieved_utc": _iso(now)})
        meta_items.append((mpth, meta_bytes(mpth, m)))
    changed = changed_data + write_files(meta_items) + write_files(pending_items)
    out.files = [str(p) for p in changed]
    out.status = status
    _new_date_event(ctx, "us_macro", max(before), max(lasts), now)
    if refusals:                       # the other series are written; the refused ones are untouched (decision 77(4))
        raise UpdateError("BEA refused: " + "; ".join(refusals))


def _bea_part(ctx: Ctx, reqs: list[tuple[str, str]], retrieved: str, staged: list, metas: list,
              refusals: list[str]) -> tuple[int, int, list[str], list[str]]:
    """Decision 77(4): one GET per NIPA table; each series picked by LineNumber and SeriesCode, its CL_UNIT and
    UNIT_MULT checked, GDPC1 scaled from millions to billions. Appends to `staged` and `metas`; a refused series is
    logged, listed in `refusals` and left untouched. Returns (rows added, rows revised, last dates, previous lasts)."""
    env = ctx.env
    values: dict[str, pd.Series] = {}
    fields_by: dict[str, dict] = {}
    for name, url in reqs:
        table = name.split(".")[0].split("_")[1]           # bea_T20804.json, bea_T20804_all.json -> T20804
        try:
            v, f, refused = beasrc.parse(ctx.get(name, url, via=env.bea_fetch).read_text(encoding="utf-8"), table)
        except (beasrc.BeaError, beasrc.BeaKeyError) as exc:
            raise UpdateError(str(exc)) from None
        values.update(v)
        fields_by.update(f)
        for msg in refused:
            log(env, {"run": ctx.run_id, "source": "us_macro", "event": "bea_refused", "message": msg})
        refusals += refused
    added = revised = 0
    lasts, before = [], []
    for s in beasrc.SERIES:
        if s.stored not in values:
            continue
        new = values[s.stored]
        if new.empty:
            refusals.append(f"{s.stored}: no values in the answer")
            continue
        rev_path, _, meta_path = mu._paths(s.stored, env.macro_dir)
        stored = pd.read_csv(rev_path, index_col="date", dtype={"date": str})
        new_df = pd.DataFrame({"value": new})
        new_df.index.name = "date"
        if fields_by[s.stored]["bea_values_skipped"]:
            log(env, {"run": ctx.run_id, "source": "us_macro", "event": "bea_values_skipped", "series": s.stored,
                      "count": fields_by[s.stored]["bea_values_skipped"]})
        if ctx.full_history:
            keep = stored[stored.index < new_df.index[0]]
            merged = pd.concat([keep, new_df])
            common = new_df.index.intersection(stored.index)
            a = int(len(new_df.index.difference(stored.index)))
            r = sum(1 for i in common if _fmt(stored.at[i, "value"]) != _fmt(new_df.at[i, "value"]))
            dropped = stored.index[stored.index >= new_df.index[0]].difference(new_df.index)
            if len(dropped):
                log(env, {"run": ctx.run_id, "source": "us_macro", "event": "full_history_dropped",
                          "series": s.stored, "dates": list(dropped)})
        else:
            merged, a, r = merge(stored, new_df)
        added, revised = added + a, revised + r
        merged.index.name = "date"
        staged.append((rev_path, merged.to_csv(float_format="%.10g", lineterminator="\n").encode("utf-8")))
        meta = {k: v for k, v in read_meta(meta_path).items() if k != "pending"}
        fields = {**fields_by[s.stored], "first_observation": merged.index[0], "last_observation": merged.index[-1],
                  "source": f"U.S. Bureau of Economic Analysis, NIPA Table {s.table}, line {s.line} ({s.code})",
                  "credit": beasrc.CREDIT.format(table=s.table, line=s.line, code=s.code, date=retrieved),
                  "revised_source_since": meta.get("revised_source_since") or (retrieved if ctx.full_history else None)}
        metas.append((meta_path, _set_meta(meta, fields)))
        lasts.append(merged.index[-1])
        before.append(stored.index[-1])
    return added, revised, lasts, before


FED_RANGE_CONVENTION = (
    "target_lower/target_upper: the New York Fed's EFFR record for each day, the range in force for that day's "
    "effective rate. On FOMC decision days FRED (DFEDTARL/DFEDTARU) shows the new range; they differ on 2015-12-16 and "
    "2016-12-14 (decision 77(2)).")


FED_NOTES = (
    "From 2000-07-03: the Federal Reserve Bank of New York's EFFR records (effective rate, and the FOMC target range or "
    "single target in force for that day), weekdays only; calendar days between two records carry the earlier record. "
    "Before 2000-07-03: FRED static history (DFF, DFEDTAR); DFEDTAR before 1994 comes from Thornton (2005), as FRED's "
    "notes state (decision 78(5)).")
FED_MONTHLY_RULE = ("mean over calendar days; weekends and holidays carry the previous published value (as FRED's "
                    "FEDFUNDS); decision 76(4)")


def _fed_update(ctx: Ctx, now: dt.datetime) -> None:
    """Decision 76, Part B: the Fed's target range and effective rate from the New York Fed's EFFR records.
    Normal runs merge one window; the approved full-history run replaces 2000-07-03 onwards and keeps everything
    before as static FRED history. DFEDTAR (single target, discontinued 2008-12-15) and FEDFUNDS are not refreshed."""
    env = ctx.env
    rows, monthly, meta = pol.load("fed", env.policy_dir)
    meta = {k: v for k, v in meta.items() if k != "fetched_from"}   # decision 78(5): no local paths in a committed meta
    have = pol.stored_series("fed", rows, monthly)
    reqs = full_history_plan("fed", now) if ctx.full_history else plan("fed", env, now)
    frames, dropped = [], []
    for name, url in reqs:
        try:
            recs, wk = nyfed.parse(ctx.get(name, url).read_text(encoding="utf-8"))
        except nyfed.NyFedError as exc:
            raise UpdateError(str(exc)) from None
        frames.append(recs)
        dropped += wk
    recs = pd.concat(frames).sort_index()
    recs = recs[~recs.index.duplicated(keep="last")]
    if recs.empty:
        raise UpdateError("the New York Fed returned no business-day records")
    for d in sorted(set(dropped)):
        log(env, {"run": ctx.run_id, "source": "fed", "event": "weekend_record_dropped", "date": d})
    cal_s = nyfed.calendar(recs)
    merged = dict(have)
    added = revised = 0
    sids = ("DFEDTARL", "DFEDTARU", "DFF") + (("DFEDTAR",) if ctx.full_history else ())
    for sid in sids:
        new = cal_s[sid]
        if new.empty:
            continue
        old = have.get(sid, pd.Series(dtype=float))
        if ctx.full_history:                           # replace from the first record; before it: static history
            cut = recs.index[0]
            merged[sid] = pd.concat([old[old.index < cut], new]).sort_index()
            common = new.index.intersection(old.index)
            added += int(len(new.index.difference(old.index)))
            revised += sum(1 for i in common if _fmt(old.at[i]) != _fmt(new.at[i]))
        else:
            merged[sid], a, r = merge_series(old, new)
            added, revised = added + a, revised + r
    today = now.astimezone(NY).date()
    new_rows, new_monthly, extra = pol.assemble("fed", merged, today)
    rb, mb = pol.frames_bytes(new_rows, new_monthly)
    fields = {**pol.meta_fields("fed", new_rows, today), **extra}
    cutover = meta.get("cutover_month") or (f"{today:%Y-%m}" if ctx.full_history else None)
    fields.update({
        "source": nyfed.SOURCE, "credit": nyfed.CREDIT,
        "api_url": nyfed.API.split("?")[0], "units": nyfed.UNITS,
        "static_before": nyfed.FIRST_DATE.isoformat() if (ctx.full_history or meta.get("static_before")) else None,
        "static_label": nyfed.STATIC_LABEL,
        "cutover_month": cutover,
        "effective_published_note": (f"FEDFUNDS (FRED), static to {cutover}, not continued (decision 76(4)); the "
                                     f"monthly series is MacroLab's mean of the calendar-day effective rate"),
        "weekend_records_dropped": sorted(set(meta.get("weekend_records_dropped", [])) | set(dropped)),
        "carry_rule": "calendar days between two published records take the earlier record's values; nothing after "
                      "the newest record (decision 76(8))",
        "target_range_convention": FED_RANGE_CONVENTION,
        "notes": FED_NOTES, "monthly_rule": FED_MONTHLY_RULE})
    dp, mp_, metap = pol.paths("fed", env.policy_dir)
    main = pol.BANKS["fed"].main
    _finish(ctx, now, [(dp, rb), (mp_, mb)], metap, meta, fields, added, revised,
            fields["last_date"].get(main), meta.get("last_date", {}).get(main), {"full_history": ctx.full_history})


def _finish(ctx: Ctx, now: dt.datetime, data_items: list[tuple[Path, bytes]], meta_path: Path, meta: dict,
            fields: dict, added: int, revised: int, last: str | None, last_before: str | None,
            lu_extra: dict | None = None) -> None:
    out = ctx.outcome
    out.rows_added, out.rows_revised, out.last_date = added, revised, last
    status = "ok" if (added or revised) else "no newer date"
    changed = write_files(data_items)
    m = _set_meta(meta, fields)
    if changed and "retrieved_utc" in m:
        m["retrieved_utc"] = _iso(now)
    m = _set_meta(m, {"last_update": {"checked_utc": _iso(now), "result": status, "rows_added": added,
                                      "rows_revised": revised, "last_date": last, **(lu_extra or {})}})
    changed += write_files([(meta_path, meta_bytes(meta_path, m))])
    out.files = [str(p) for p in changed]
    out.status = status
    _new_date_event(ctx, out.source, last_before, last, now)


def _new_date_event(ctx: Ctx, key: str, before: str | None, after: str | None, now: dt.datetime) -> None:
    """Log the first time a newer date was seen (calibrates the assumed publication rules, decision 50)."""
    if after and (before is None or after > before):
        log(ctx.env, {"run": ctx.run_id, "source": key, "event": "new_date", "date": after,
                      "first_seen_local": now.astimezone(NY).strftime("%Y-%m-%d %H:%M %Z")})


# ---------------------------------------------------------------------------
# Decision 143: Lab 1's local sources
# ---------------------------------------------------------------------------

def _lab1_finish(ctx: Ctx, now: dt.datetime, key: str, items: list[tuple[Path, bytes]], series_last: dict,
                 publisher_last: dict | None = None, extra_fields: dict | None = None) -> None:
    """Every file built and checked before any is written (all or nothing); then the byte-stable writes and the
    source's meta (its publisher last dates and the last check)."""
    from . import lab1_refresh as l1
    env = ctx.env
    mp = l1.meta_path(key, env.factors_dir)
    before = last_stored(key, env)
    try:
        added, revised, material, first = l1.counts(items)
    except l1.Lab1Error as exc:
        raise UpdateError(str(exc)) from None
    ctx.outcome.rows_material, ctx.outcome.material_first = material, first
    for p in [mp] + [p for p, _ in items]:           # a fresh machine (after 143(9)) has no folders yet
        Path(p).parent.mkdir(parents=True, exist_ok=True)
    meta = read_meta(mp)
    fields = {"source": SOURCES[key].name, "series_last": series_last, "rule": SOURCES[key].rule}
    if publisher_last is not None:
        fields["publisher_last"] = publisher_last              # 146(1): kept, never shown as the stored date
    fields.update(extra_fields or {})
    prev = l1.prev_copy(items)                        # 164 (0)(3): the stored version first, one generation
    extra = {"prev_copies": [str(p) for p in prev]}
    if material is not None:
        extra.update({"rows_material": material, "material_first": first, "material_threshold": l1.MATERIAL})
    _finish(ctx, now, items, mp, meta, fields, added, revised, min(series_last.values()), before, lu_extra=extra)


def _tradingview_update(ctx: Ctx, now: dt.datetime) -> None:
    """186(5): the Drive inbox. A missing drive or folder is one log line and a skipped source, never a failure; a file
    refused is named (the others proceed) and fails the source for that run (its copy is kept, so it is not retried
    until it changes)."""
    from . import lab1_refresh as l1
    from . import stock_import as si
    env, out = ctx.env, ctx.outcome

    def name_for(ticker: str):
        out.requests += 1                                   # one Yahoo request for a new ticker's long name
        h = env.yahoo(ticker)
        return getattr(h, "long_name", None)

    rep = si.inbox_scan(env.tradingview_inbox, env.tradingview_raw, env.equities_dir, name_for, now)   # 191(2.2)
    mp = l1.meta_path("tradingview", env.factors_dir)
    meta = read_meta(mp)
    if rep["missing"]:
        log(env, {"run": ctx.run_id, "source": "tradingview", "event": "inbox_missing", "text": rep["missing"]})
        out.status, out.reason = "skipped", rep["missing"]
        return
    before = meta.get("last_import_date")
    stocks = dict(meta.get("stocks") or {})
    for r in rep["imported"]:
        stocks[r["slug"]] = {"file": r["file"], "sha256": r["sha256"], "first": r["first"], "last": r["last"],
                             "rows": r["rows"], "dropped_unsettled": r["dropped_unsettled"], "gaps": r["gaps"],
                             "imported_utc": _iso(now)}
    last = max((s["last"] for s in stocks.values()), default=None)
    status = "FAILED" if rep["refused"] else ("ok" if rep["imported"] else "no newer date")
    m = _set_meta(meta, {"source": SOURCES["tradingview"].name, "inbox": str(env.tradingview_inbox), "stocks": stocks,
                         "last_import_date": last,
                         "last_update": {"checked_utc": _iso(now), "result": status.lower(),
                                         "imported": [r["file"] for r in rep["imported"]],
                                         "unchanged": len(rep["unchanged"]), "refused": rep["refused"]}})
    Path(mp).parent.mkdir(parents=True, exist_ok=True)
    out.files = [str(p) for p in write_files([(mp, meta_bytes(mp, m))])]
    out.rows_added = sum(r["returns"] for r in rep["imported"] if r["changed"])
    out.last_date = last
    if rep["refused"]:
        raise UpdateError("; ".join(f"{x['file']}: {x['reason']}" for x in rep["refused"])[:200])
    out.status = status
    _new_date_event(ctx, "tradingview", before, last, now)


def _lab1_yahoo_update(ctx: Ctx, now: dt.datetime) -> None:
    """143(7): the three funds and the six price factors (and spy_monthly) through yfinance; the intraday rule
    drops a row dated today before 16:15 New York."""
    from . import fetch_prices
    from . import lab1_refresh as l1
    from . import factors as fx
    env = ctx.env
    tickers = l1.yahoo_tickers()                       # 163(1): the funds, the price factors and the benchmarks
    hists = {}
    for t in tickers:
        path = ctx.get(f"{t}.json", l1.YAHOO_CHART_URL.format(ticker=t),
                       via=lambda u, d, t=t: d.write_text(l1.history_json(env.yahoo(t)), encoding="utf-8"))
        h = l1.history_from_json(path.read_text(encoding="utf-8"))
        h.closes = fetch_prices.drop_in_progress_day(h.closes, pd.Timestamp(now))
        hists[t] = h
    try:
        items, last = l1.build_yahoo(hists, _iso(now), now.astimezone(NY).date(), env.series_dir, env.factors_dir)
        legs = l1.etf_legs(hists)                       # 186(3): checked as benchmark_series checks a benchmark
    except Exception as exc:                            # noqa: BLE001 - a failed check fails the source, nothing written
        raise UpdateError(str(exc)[:200]) from None
    _lab1_finish(ctx, now, "lab1_yahoo", items, last, extra_fields={"etf_legs": legs})


def _header(text: str, name: str) -> str | None:
    """The last value of a response header (after any redirect) from curl's -D dump."""
    val = None
    for ln in text.splitlines():
        if ln.lower().startswith(name.lower() + ":"):
            val = ln.split(":", 1)[1].strip()
    return val


def _ff_update(ctx: Ctx, now: dt.datetime) -> None:
    """164: the six Fama–French ZIPs, each with a conditional GET (If-None-Match from the stored meta, when the last
    ZIP is cached); a 304 reuses the cached ZIP; every file parsed and both guards passed before anything is written;
    each download replaces the whole history (CRSP revises), reported as revised / material."""
    from . import french
    from . import lab1_refresh as l1
    env = ctx.env
    meta = read_meta(l1.meta_path("ff", env.factors_dir))
    known = meta.get("files") or {}
    raw = Path(env.ff_raw_dir)
    texts, files, new = {}, {}, 0
    for name, zname in french.FILES.items():
        cache = raw / zname
        fm = known.get(name) or {}
        cond = {}
        if cache.exists() and fm.get("etag"):
            cond["If-None-Match"] = fm["etag"]
        elif cache.exists() and fm.get("last_modified"):
            cond["If-Modified-Since"] = fm["last_modified"]
        code, dest, hdr = ctx.request(zname, french.url(name), cond or None)
        if code == 304 and cache.exists():
            data = cache.read_bytes()
            files[name] = {**fm, "checked_utc": _iso(now), "result": "not modified"}
        elif code == 200:
            data = dest.read_bytes()
            new += 1
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_bytes(data)
            files[name] = {"url": french.url(name), "last_modified": _header(hdr, "last-modified"),
                           "etag": _header(hdr, "etag"), "retrieved_utc": _iso(now), "checked_utc": _iso(now),
                           "result": "downloaded", "bytes": len(data)}
        else:
            raise UpdateError(f"{zname}: HTTP {code}")
        texts[name] = french.csv_from_zip(data)
    try:
        items, last, report = french.build(texts, _iso(now), env.series_dir, env.factors_dir)
    except french.FrenchError as exc:
        raise UpdateError(str(exc)[:200]) from None
    for name in files:
        files[name]["last_date"] = last[name]
        files[name]["crsp_build"] = report["crsp_build"].get(name)
    extra = {"files": files, "monthly_mkt_rf_gap": report["monthly"].get("mkt_rf_gap"),
             "hml_identical": {"monthly": report["monthly"]["hml_identical"], "daily": report["daily"]["hml_identical"]},
             "downloads": new, "credit": french.CREDIT}
    _lab1_finish(ctx, now, "ff", items, {n: d for n, d in last.items() if n.endswith("_daily")}, extra_fields=extra)


def _lab1_fred_update(ctx: Ctx, now: dt.datetime) -> None:
    """143(5): the H.15 series through FRED's CSV (the existing fetcher), placed on SPY's trading days."""
    from . import fetch_fred
    from . import lab1_refresh as l1
    env = ctx.env
    levels = {}
    for sid in l1.fred_ids():
        path = ctx.get(f"{sid}.csv", fetch_fred.FRED_URL.format(series_id=sid),
                       via=lambda u, d, sid=sid: d.write_text(env.fred_csv(sid), encoding="utf-8"))
        try:
            levels[sid] = fetch_fred.parse_csv(path.read_text(encoding="utf-8"), sid)
        except Exception as exc:                        # noqa: BLE001
            raise UpdateError(str(exc)[:200]) from None
    try:
        items, last = l1.build_fred(levels, l1.spy_calendar(env.factors_dir), env.factors_dir)
    except Exception as exc:                            # noqa: BLE001
        raise UpdateError(str(exc)[:200]) from None
    _lab1_finish(ctx, now, "lab1_fred", items, last)


def _lab1_vix_update(ctx: Ctx, now: dt.datetime) -> None:
    """143(6): Cboe's VIX file at its own address; anything but HTTP 200 (a redirect included) is a refusal."""
    from . import lab1_refresh as l1
    env = ctx.env
    path = _jp_get(ctx, "VIX_History.csv", l1.CBOE_VIX_URL)
    try:
        levels = l1.parse_cboe_vix(path.read_text(encoding="utf-8-sig"))
        items, last = l1.build_vix(levels, l1.spy_calendar(env.factors_dir), env.factors_dir)
    except Exception as exc:                            # noqa: BLE001
        raise UpdateError(str(exc)[:200]) from None
    _lab1_finish(ctx, now, "vix", items, last, l1.publisher_last_vix(levels))


def _ons_update(ctx: Ctx, now: dt.datetime) -> None:
    """Decision 55 (D6): 6 current ONS CSVs; a newer release date turns the stored current file into a version."""
    from . import macro_uk

    env, out = ctx.env, ctx.outcome
    files = _download(ctx, plan("ons", env, now))
    items, added, revised, new = [], 0, 0, []
    before = last_stored("ons", env)
    for x in macro_uk.ROUTINE:
        try:
            it, st = macro_uk.roll_current(x, files[f"{x.stem}.csv"].read_text(encoding="utf-8"), env.uk_dir)
        except macro_uk.UkError as exc:
            raise UpdateError(str(exc)) from None
        items += it
        added, revised = added + st["rows_added"], revised + st["rows_revised"]
        if st["new_release"]:
            new.append(f"{x.stem} {st['release_date']}")
    changed = write_files(items)
    status = "ok" if new else "no newer date"
    lu = {"checked_utc": _iso(now), "result": status, "rows_added": added, "rows_revised": revised,
          "new_releases": new}
    meta_items = []
    for mp in meta_paths("ons", env):
        meta_items.append((mp, meta_bytes(mp, _set_meta(read_meta(mp), {"last_update": lu}))))
    changed += write_files(meta_items)
    out.rows_added, out.rows_revised, out.last_date = added, revised, last_stored("ons", env)
    out.files = [str(p) for p in changed]
    out.status = status
    _new_date_event(ctx, "ons", before, out.last_date, now)


def _eurostat_update(ctx: Ctx, now: dt.datetime) -> None:
    """Decision 56 (B4): metadata first (3 dataflows' UPDATE_DATA, the vintage constraint's latest revdate); a data
    request only for a dataset whose update time (or latest vintage) differs from the stored one."""
    from . import macro_ea

    env, out = ctx.env, ctx.outcome
    files = _download(ctx, plan("eurostat", env, now))
    answers = {}
    for d in ("prc_hicp_minr", "namq_10_gdp", "une_rt_m"):
        upd = macro_ea.parse_update_data(files[f"{d}_dataflow.xml"].read_text(encoding="utf-8"))
        if upd is None or upd != macro_ea.stored_meta(d, env.ea_root).get("eurostat_updated"):
            answers[d] = ctx.get(f"{d}.json", macro_ea.data_url(d)).read_text(encoding="utf-8")
    rev = macro_ea.parse_latest_revdate(files["ei_lm_m_vtg_constraint.xml"].read_text(encoding="utf-8"))
    if rev > (macro_ea.stored_meta("ei_lm_m_vtg", env.ea_root).get("revdate") or ""):
        answers["ei_lm_m_vtg"] = ctx.get("ei_lm_m_vtg.json", macro_ea.data_url("ei_lm_m_vtg", rev)).read_text(
            encoding="utf-8")
    # L2-5c-4 (decision 57(5)): first-released HICP when its update time changes; only the new vintages.
    vcc = files["ei_lm_m_vtg_constraint.xml"].read_text(encoding="utf-8")
    gcc = files["ei_na_q_vtg_constraint.xml"].read_text(encoding="utf-8")
    fpd_text, vint, gdp_text = None, {}, None
    upd = macro_ea.parse_update_data(files["prc_hicp_fpd_dataflow.xml"].read_text(encoding="utf-8"))
    fpd_meta = (macro_ea.load_vintages("ea", "hicp_first_released", env.ea_root) or (None, {}))[1]
    if upd is None or upd != fpd_meta.get("eurostat_updated"):
        fpd_text = ctx.get("prc_hicp_fpd.json", macro_ea.asknown_url("prc_hicp_fpd")).read_text(encoding="utf-8")
    for area, geo in macro_ea.GEO.items():
        got = macro_ea.load_vintages(area, "unemployment_vintages", env.ea_root)
        last = got[1]["last_revdate"] if got else ""
        new = macro_ea.revdates_after(vcc, last)
        if new:
            vint[geo] = [ctx.get(f"ei_lm_m_vtg_{geo}_new.json", macro_ea.asknown_url(
                "ei_lm_m_vtg", extra=[("revdate", r) for r in new], geos=[geo])).read_text(encoding="utf-8")]
    got = macro_ea.load_vintages("ea", "gdp_vintages", env.ea_root)
    new = macro_ea.revdates_after(gcc, got[1]["last_revdate"] if got else "")
    if new:
        gdp_text = ctx.get("ei_na_q_vtg_new.json", macro_ea.asknown_url(
            "ei_na_q_vtg", extra=[("revdate", r) for r in new])).read_text(encoding="utf-8")
    before = last_stored("eurostat", env)
    old = {}
    for a in macro_ea.AREAS:
        for stem in ("hicp", "core_hicp", "services_hicp", "gdp", "unemployment"):
            got = macro_ea.load(a, stem, env.ea_root)
            if got is not None:
                old[(a, stem)] = got[0]
    try:
        items = macro_ea.store_items(answers, now.astimezone(NY).date().isoformat(), env.ea_root) if answers else []
    except macro_ea.EaError as exc:
        raise UpdateError(str(exc)) from None
    if fpd_text or vint or gdp_text:
        try:
            items += macro_ea.asknown_items(fpd_text, vint, gdp_text, now.astimezone(NY).date().isoformat(),
                                            env.ea_root, existing=True)
        except macro_ea.EaError as exc:
            raise UpdateError(str(exc)) from None
    changed = write_files(items)
    added = revised = 0
    for (a, stem), s0 in old.items():
        got = macro_ea.load(a, stem, env.ea_root)
        if got is None:
            continue
        s1 = got[0]
        added += int(sum(k not in s0.index for k in s1.index))
        revised += int(sum(k in s0.index and _fmt(s0[k]) != _fmt(v) for k, v in s1.items()))
    fetched = sorted(answers) + (["prc_hicp_fpd"] if fpd_text else []) + \
        [f"ei_lm_m_vtg {g}" for g in sorted(vint)] + (["ei_na_q_vtg"] if gdp_text else [])
    status = "ok" if (added or revised or "ei_lm_m_vtg" in answers or vint or gdp_text or fpd_text) else "no newer date"
    lu = {"checked_utc": _iso(now), "result": status, "rows_added": added, "rows_revised": revised,
          "datasets_fetched": fetched, "latest_revdate": rev, "requests": out.requests}
    meta_items = [(mp, meta_bytes(mp, _set_meta(read_meta(mp), {"last_update": lu})))
                  for mp in meta_paths("eurostat", env) if mp.exists()]
    changed += write_files(meta_items)
    out.rows_added, out.rows_revised, out.last_date = added, revised, last_stored("eurostat", env)
    out.files = [str(x) for x in changed]
    out.status = status
    _new_date_event(ctx, "eurostat", before, out.last_date, now)


def _credit_update(ctx: Ctx, now: dt.datetime) -> None:
    """Decision 179: both FRED series fetched and merged before anything is written (all or nothing); the merge never
    deletes a row; revisions go to logs/credit_revisions.jsonl.

    Decision 180(3), the guard: a series with no store on this machine is skipped (no request, nothing written) unless
    the run is `fetch-credit --init`; with --init a series that already has a store is left untouched. Decision 180(1):
    each meta's `last_update.last_date` is that series' own last stored date."""
    from . import credit, fetch_fred
    env = ctx.env
    base = Path(env.credit_dir)
    run_date, run_utc = now.astimezone(NY).date().isoformat(), _iso(now)
    before = last_stored("credit", env)
    items, metas, revisions, notes = [], [], [], []
    added = revised = 0
    for sid in credit.IDS:
        has_store = credit.csv_path(sid, base).exists()
        if not has_store and not env.credit_init:
            notes.append(f"{sid}: {credit.NO_STORE}")
            continue
        if has_store and env.credit_init:
            notes.append(f"{sid}: store exists; --init leaves it untouched")
            continue
        url = fetch_fred.FRED_URL.format(series_id=sid)
        path = ctx.get(f"{sid}.csv", url, via=lambda u, d, sid=sid: d.write_text(env.fred_csv(sid), encoding="utf-8"))
        try:
            fetched = credit.parse(path.read_text(encoding="utf-8"), sid)
            res = credit.merge(credit.read_store(sid, base), fetched, run_date, run_utc, sid)
        except Exception as exc:                        # noqa: BLE001
            raise UpdateError(str(exc)[:200]) from None
        added, revised = added + res.added, revised + res.revised
        revisions += res.revisions
        items.append((credit.csv_path(sid, base), credit.csv_bytes(res.rows)))
        metas.append((sid, credit.meta_fields(sid, res.rows, fetched, url, env.credit_from), res))
    out = ctx.outcome
    for n in notes:
        log(env, {"run": ctx.run_id, "event": "credit_guard", "note": n})
    if not metas:
        out.status, out.reason, out.last_date = "skipped", "; ".join(notes), before
        return
    base.mkdir(parents=True, exist_ok=True)
    changed = write_files(items)
    status = "ok" if (added or revised) else "no newer date"
    for sid, fields, res in metas:
        mp = credit.meta_path(sid, base)
        m = _set_meta(read_meta(mp), fields)
        m = _set_meta(m, {"last_update": {"checked_utc": _iso(now),
                                          "result": "ok" if (res.added or res.revised) else "no newer date",
                                          "rows_added": res.added, "rows_revised": res.revised,
                                          "last_date": fields["store_last"]}})
        changed += write_files([(mp, meta_bytes(mp, m))])
    credit.append_revisions(env.log_dir, revisions)
    last = last_stored("credit", env)
    out.rows_added, out.rows_revised, out.last_date, out.status = added, revised, last, status
    if notes:
        out.reason = "; ".join(notes)
    out.files = [str(p) for p in changed]
    _new_date_event(ctx, "credit", before, last, now)


# ---------------------------------------------------------------------------------------------------------------------
# Decision 180 (brief b2): the liquidity stores (local, git-ignored, data/liquidity/)
# ---------------------------------------------------------------------------------------------------------------------

def h41_release_day(d: dt.date) -> dt.date:
    """The H.4.1 release day of d's week: Thursday, or the next business day after a Thursday holiday (US calendar)."""
    thu = d - dt.timedelta(days=d.weekday()) + dt.timedelta(days=3)
    return thu if is_business_day(thu, "us") else next_business_day(thu, "us")


def liquidity_decide(key: str, env: Env, now: dt.datetime) -> tuple[bool, str]:
    """Decision 180, Part 2: h41 at the first run at or after 17:00 New York on the release day, then once a day from
    09:00; nyfed_repo once a business day from 14:30; dts_tga once a business day from 16:30."""
    local = now.astimezone(NY)
    today = local.date()
    checked = _parse_iso(last_update(key, env).get("checked_utc"))
    checked_local = checked.astimezone(NY) if checked else None
    failed = failures_today(env, key, now)
    if failed >= MAX_FAILED_ATTEMPTS:
        return False, f"{failed} failed attempts today; waits for tomorrow"
    if key == "h41":
        rel = h41_release_day(today)
        rel_at = _at(rel, *H41_RELEASE_CHECK, NY)
        if today == rel and now >= rel_at and (checked is None or checked < rel_at):
            return True, "release check (H.4.1, Thursday 16:30 release)"
        if local.hour < H41_FALLBACK_HOUR:
            return False, f"waits for the first run at or after {H41_FALLBACK_HOUR:02d}:00 New York time"
        if checked_local and checked_local.date() == today:
            return False, f"checked today at {checked_local:%H:%M} (once a day)"
        return True, "daily check (conditional GET)"
    hour, minute = NYFED_REPO_CHECK if key == "nyfed_repo" else DTS_TGA_CHECK
    if not is_business_day(today, "us"):
        return False, "not a business day"
    if (local.hour, local.minute) < (hour, minute):
        return False, f"waits for the first run at or after {hour:02d}:{minute:02d} New York time"
    if checked_local and checked_local.date() == today and (checked_local.hour, checked_local.minute) >= (hour, minute):
        return False, f"checked today at {checked_local:%H:%M} (once a business day)"
    return True, "daily check"


def _liq_start(env: Env, key: str) -> str | None:
    last = last_stored(key, env)
    return (dt.date.fromisoformat(last) - dt.timedelta(days=10)).isoformat() if last else None


def nyfed_windows(start: str, end: dt.date) -> list[tuple[str, str]]:
    """The full load in calendar-year windows (one request each); an incremental check is one window."""
    out, y = [], int(start[:4])
    while y <= end.year:
        a = start if y == int(start[:4]) else f"{y}-01-01"
        b = min(dt.date(y, 12, 31), end).isoformat()
        out.append((a, b))
        y += 1
    return out


def liquidity_plan(key: str, env: Env, now: dt.datetime) -> list[tuple[str, str]]:
    from . import liquidity as lq
    today = now.astimezone(NY).date()
    if key == "h41":
        return [("FRB_h41_xml.zip", lq.H41_URL)]
    start = _liq_start(env, key)
    if key == "nyfed_repo":
        wins = nyfed_windows(start or lq.ON_RRP_FIRST, today)
        return [(f"rp_{a}.json", lq.nyfed_url(a, b)) for a, b in wins]
    return [("dts_p1.json", lq.dts_url(start))]


def _liq_write(ctx: Ctx, key: str, fetched: dict[str, dict], columns: tuple[str, ...], fields: dict,
               now: dt.datetime) -> None:
    """Merge (never delete; a change logged), write the store and its meta, set the outcome."""
    from . import liquidity as lq
    env = ctx.env
    base = Path(env.liquidity_dir)
    before = last_stored(key, env)
    res = lq.merge(lq.read_store(key, base), fetched, columns, key, _iso(now))
    base.mkdir(parents=True, exist_ok=True)
    changed = write_files([(lq.csv_path(key, base), lq.csv_bytes(res.rows, columns))])
    status = "ok" if (res.added or res.revised) else "no newer date"
    mp = lq.meta_path(key, base)
    first, last = (min(res.rows), max(res.rows)) if res.rows else (None, None)
    m = _set_meta(read_meta(mp), {**fields, "store_first": first, "store_last": last, "rows": len(res.rows),
                                  "columns": list(columns), "revisions_log": f"logs/{lq.REVISIONS_NAME}",
                                  "merge_rule": "the source's value wins (a change is logged); nothing is dropped; "
                                                "an empty value never overwrites a stored one (decision 180)",
                                  "licence": "US government publication; stored locally, git-ignored"})
    m = _set_meta(m, {"last_update": {"checked_utc": _iso(now), "result": status, "rows_added": res.added,
                                      "rows_revised": res.revised, "last_date": last,
                                      "requests": ctx.outcome.requests}})
    changed += write_files([(mp, meta_bytes(mp, m))])
    lq.append_revisions(env.log_dir, res.revisions)
    out = ctx.outcome
    out.rows_added, out.rows_revised, out.last_date, out.status = res.added, res.revised, last, status
    out.files = [str(x) for x in changed]
    _new_date_event(ctx, key, before, last, now)


def _liq_checked(ctx: Ctx, key: str, now: dt.datetime, extra: dict | None = None) -> None:
    """A check that brought nothing (H.4.1's 304): only the meta's last_update (and the conditional headers)."""
    from . import liquidity as lq
    env = ctx.env
    base = Path(env.liquidity_dir)
    mp = lq.meta_path(key, base)
    m = _set_meta(read_meta(mp), extra or {})
    m = _set_meta(m, {"last_update": {"checked_utc": _iso(now), "result": "no newer date", "rows_added": 0,
                                      "rows_revised": 0, "last_date": m.get("store_last"),
                                      "requests": ctx.outcome.requests}})
    base.mkdir(parents=True, exist_ok=True)
    ctx.outcome.files = [str(x) for x in write_files([(mp, meta_bytes(mp, m))])]
    ctx.outcome.status, ctx.outcome.last_date = "no newer date", m.get("store_last")


def _h41_update(ctx: Ctx, now: dt.datetime) -> None:
    """Decision 180, Part 2.1: a conditional GET of the H.4.1 XML zip (If-None-Match and If-Modified-Since from the
    last 200 answer); 304 is "no newer date"; a 200 is stream-parsed, keeping exactly the six series."""
    from . import liquidity as lq
    env = ctx.env
    meta = read_meta(lq.meta_path("h41", env.liquidity_dir))
    cond = meta.get("conditional") or {}
    headers = {}
    if lq.csv_path("h41", env.liquidity_dir).exists():
        if cond.get("etag"):
            headers["If-None-Match"] = cond["etag"]
        if cond.get("last_modified"):
            headers["If-Modified-Since"] = cond["last_modified"]
    code, path, hdr = ctx.request("FRB_h41_xml.zip", lq.H41_URL, headers)
    if code == 304:
        _liq_checked(ctx, "h41", now)
        return
    if code != 200:
        raise UpdateError(f"H.4.1: HTTP {code or 'no answer'}; nothing written")
    try:
        parsed = lq.h41_parse(path)
    except (lq.LiquidityError, zipfile.BadZipFile, ET.ParseError) as exc:
        raise UpdateError(str(exc)[:200]) from None
    fields = {
        "source": "Board of Governors of the Federal Reserve System, H.4.1 Factors Affecting Reserve Balances "
                  "(release-page XML, SDMX)",
        "source_url": lq.H41_URL, "units": "millions of dollars (UNIT_MULT 1000000), as published",
        "frequency": "weekly, Wednesday", "first_kept": lq.H41_FIRST,
        "series": {k: {"column": v["column"], "description": v["description"], "unit_mult": v["unit_mult"],
                       "first": v.get("first"), "last": v.get("last"), "n": v["n"]} for k, v in parsed.series.items()},
        "proxy": "net-liquidity proxy L = total assets (RESPPA_N.WW) - Treasury General Account (RESPPLLDT_N.WW) - "
                 "reverse repos, Others (RESPPLLRD_N.WW), one Wednesday; computed at read time, never stored "
                 "(decision 179(2))",
        "conditional": {"etag": cal.header_value(hdr, "ETag"), "last_modified": cal.header_value(hdr, "Last-Modified"),
                        "read_utc": _iso(now)},
    }
    _liq_write(ctx, "h41", parsed.rows, lq.H41_COLUMNS, fields, now)


def _nyfed_repo_update(ctx: Ctx, now: dt.datetime) -> None:
    """Decision 180, Part 2.2: repo and reverse repo operation results, classified in code (repo_bucket)."""
    from . import liquidity as lq
    env = ctx.env
    rows: dict[str, dict] = {}
    skipped: dict[str, int] = {}
    n = 0
    for name, url in liquidity_plan("nyfed_repo", env, now):
        try:
            payload = json.loads(ctx.get(name, url).read_text(encoding="utf-8"))
            got, info = lq.nyfed_parse(payload)
        except (ValueError, KeyError, TypeError) as exc:
            raise UpdateError(f"New York Fed: unreadable answer ({str(exc)[:120]}); nothing written") from None
        for d, r in got.items():
            if d in rows:
                raise UpdateError(f"New York Fed: {d} in two windows; nothing written")
            rows[d] = r
        for k, v in info["skipped"].items():
            skipped[k] = skipped.get(k, 0) + v
        n += info["operations"]
    fields = {
        "source": "Federal Reserve Bank of New York, Markets Data API, repo and reverse repo operation results",
        "source_url": lq.NYFED_SEARCH.split("?")[0], "units": "dollars (totalAmtAccepted), as published",
        "frequency": "daily, by operation date",
        "classification": {
            "on_rrp": f"Reverse Repo, Fixed Rate, overnight, from {lq.ON_RRP_FIRST} (small value exercises included)",
            "srp_morning": f"Repo, overnight, close 08:30, from {lq.SRF_FIRST}",
            "srp_afternoon": f"Repo, overnight, close 13:00 or later, from {lq.SRF_FIRST}",
            "srp_other": "any other overnight repo of a date (small value exercises; a second morning or afternoon "
                         "operation)",
            "not_stored": "term operations; overnight repos before the facility (the Desk's earlier repo operations)",
        },
        "facility": {"start": lq.SRF_FIRST, "full_allotment_from": lq.FULL_ALLOTMENT,
                     "name": "standing repo operations (formerly the Standing Repo Facility)"},
        "last_read": {"operations": n, "skipped": skipped, "read_utc": _iso(now)},
    }
    _liq_write(ctx, "nyfed_repo", rows, lq.NYFED_COLUMNS, fields, now)


def _dts_tga_update(ctx: Ctx, now: dt.datetime) -> None:
    """Decision 180, Part 2.3: the Treasury General Account's closing balance from the Daily Treasury Statement."""
    from . import liquidity as lq
    env = ctx.env
    start = _liq_start(env, "dts_tga")
    records = []
    page, total = 1, 1
    while page <= total:
        payload = json.loads(ctx.get(f"dts_p{page}.json", lq.dts_url(start, page)).read_text(encoding="utf-8"))
        total = int((payload.get("meta") or {}).get("total-pages") or 1)
        if total > 10:
            raise UpdateError(f"Daily Treasury Statement: {total} pages; nothing written")
        records += payload.get("data") or []
        page += 1
    try:
        rows = lq.dts_parse(records)
    except lq.LiquidityError as exc:
        raise UpdateError(str(exc)[:200]) from None
    fields = {
        "source": "U.S. Department of the Treasury, Fiscal Data API, Daily Treasury Statement, Operating Cash Balance",
        "source_url": lq.DTS_ENDPOINT, "units": "millions of dollars, as published", "frequency": "daily",
        "eras": [{"from": a, "to": b, "account_type": c, "field": f} for a, b, c, f in lq.DTS_ERAS],
    }
    _liq_write(ctx, "dts_tga", rows, lq.DTS_COLUMNS, fields, now)


UPDATERS: dict[str, Callable[[Ctx, dt.datetime], None]] = {
    "us": lambda c, n: _curve_update("us", c, n), "de": lambda c, n: _curve_update("de", c, n),
    "uk": lambda c, n: _curve_update("uk", c, n), "jp": lambda c, n: _curve_update("jp", c, n),
    "fed": lambda c, n: _fed_update(c, n), "boe": lambda c, n: _policy_update("boe", c, n),
    "ecb": lambda c, n: _policy_update("ecb", c, n), "boj": lambda c, n: _policy_update("boj", c, n),
    "ecb_irs": _ecb_irs_update, "us_macro": _macro_update, "ons": _ons_update,
    "eurostat": _eurostat_update, "calendar": _calendar_update, "auctions_us": lambda c, n: _auctions_us_update(c, n),
    "auctions_jp": lambda c, n: _auctions_jp_update(c, n),
    "auctions_de": lambda c, n: _auctions_de_update(c, n),
    "us_real": lambda c, n: _curve_update("us_real", c, n),
    "fr_tec": lambda c, n: _fr_update(c, n),
    "ecb_yc": lambda c, n: _ecb_yc_update(c, n),
    "lab1_yahoo": lambda c, n: _lab1_yahoo_update(c, n),
    "lab1_fred": lambda c, n: _lab1_fred_update(c, n),
    "vix": lambda c, n: _lab1_vix_update(c, n),
    "ff": lambda c, n: _ff_update(c, n),                       # decision 164
    "tradingview": lambda c, n: _tradingview_update(c, n),     # decision 186(5)
    "equities": lambda c, n: _equities_update(c, n),           # decision 191(2.4)
    "credit": lambda c, n: _credit_update(c, n),               # decision 179
    "h41": lambda c, n: _h41_update(c, n),                     # decision 180
    "nyfed_repo": lambda c, n: _nyfed_repo_update(c, n),       # decision 180
    "dts_tga": lambda c, n: _dts_tga_update(c, n),             # decision 180
}


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------

@dataclass
class RunResult:
    run_id: str
    owner: str
    started_utc: str
    finished_utc: str | None = None
    exit_code: int | None = None
    lock_held: dict | None = None
    outcomes: list[Outcome] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)
    dry_run: bool = False
    trigger: str = ""                # start | button | scheduled | cli | actions (decision 52(f))
    notes: list[str] = field(default_factory=list)   # lines before the sources, e.g. the sync pull's outcome

    def as_dict(self) -> dict:
        d = asdict(self)
        d["summary"] = " · ".join([*self.notes, *(o.short() for o in self.outcomes)])
        return d


def run(owner: str = "cli", sources: list[str] | None = None, force: bool = False, dry_run: bool = False,
        env: Env | None = None, lock_obj: lk.Lock | None = None, on_line: Callable[[str], None] = print,
        run_id: str | None = None, trigger: str | None = None, local_override: bool = False,
        notes: list[str] | None = None, full_history: bool = False,
        parts: tuple[str, ...] | None = None) -> RunResult:
    """Run the update. A held lock: `scheduled`, `server` and `actions` skip (logged, exit 0); `cli` refuses (exit
    1). Paused sources (decision 73) are never run, whoever asks."""
    env = env or Env()
    now = env.now()
    # Paused sources never run, except in the approved full-history mode (decision 76(7)), which names them.
    keys = order_lab1([k for k in (list(SOURCES) if sources is None else sources)
                       if full_history or k not in PAUSED_SOURCES])
    rid = run_id or now.astimezone(NY).strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
    trigger = trigger or {"scheduled": "scheduled", "server": "start", "actions": "actions"}.get(owner, "cli")
    res = RunResult(rid, owner, _iso(now), dry_run=dry_run, trigger=trigger, notes=list(notes or []))
    res.lines += res.notes
    if dry_run:
        for k in keys:
            go, why = (True, "full history (decision 76(7))") if full_history else decide(k, env, now, force, trigger)
            reqs = (full_history_plan(k, now, parts) if full_history else plan(k, env, now)) if go else []
            pn = plan_note(k, env, now) if go else None
            note = f"  ({pn})" if pn else ""
            res.lines.append(f"{k:<8} {'FETCH' if go else 'skip':<5} {why}{note}")
            res.lines += [f"           {u}" for _, u in reqs]
        for line in res.lines:
            on_line(line)
        res.exit_code = 0
        return res
    own_lock = lock_obj is None
    if own_lock:
        try:
            lock_obj = lk.acquire(owner, f"update {' '.join(keys)}{' --force' if force else ''}", env.lock_path,
                                  trigger=trigger)
        except lk.LockHeld as held:
            res.lock_held = held.info
            msg = f"skipped: lock held by {held.info.get('owner')} since {held.info.get('started_utc')}"
            log(env, {"run": rid, "owner": owner, "trigger": trigger, "event": "run", "result": msg})
            res.lines.append(msg)
            on_line(msg)
            res.exit_code = 0 if owner in ("scheduled", "server", "actions") else 1
            res.finished_utc = _iso(env.now())
            _save_last(env, res)
            return res
    if lock_obj.info.get("cleared_stale"):
        log(env, {"run": rid, "event": "stale_lock_cleared", "lock": lock_obj.info["cleared_stale"]})
    log(env, {"run": rid, "owner": owner, "trigger": trigger, "event": "start", "sources": keys, "force": force,
              **({"local_override": True} if local_override else {})})
    _save_last(env, res, running=True)
    try:
        with tempfile.TemporaryDirectory(prefix="macrolab_update_") as tmp:
            ctx = Ctx(env, rid, Path(tmp), full_history=full_history, parts=parts)
            for k in keys:
                out = Outcome(k)
                ctx.outcome = out
                t0 = env.clock()
                go, why = (True, "full history (decision 76(7))") if full_history else decide(k, env, now, force, trigger)
                if not go:
                    out.status, out.reason, out.last_date = "skipped", why, last_stored(k, env)
                else:
                    try:
                        note_attempt(env, k, now, why)
                        UPDATERS[k](ctx, env.now())
                        # decision 180(3): the credit guard's notes stay on the line
                        out.reason = (f"{why}; {out.reason}" if k in ("credit", "tradingview", "equities") and out.reason  # 186(5)
                                      else why)
                    except Exception as exc:          # noqa: BLE001 - one source failing stops that source only
                        out.status, out.reason = "FAILED", (str(exc)[:200] if isinstance(exc, (UpdateError, cv.CurveError))
                                                            else f"{type(exc).__name__}: {str(exc)[:160]}")
                        out.last_date = last_stored(k, env)
                    note_result(env, k, now, out.status == "FAILED")
                    shutil.rmtree(Path(tmp) / k, ignore_errors=True)
                out.secs = round(env.clock() - t0, 2)
                res.outcomes.append(out)
                line = out.line(env.now())
                res.lines.append(line)
                on_line(line)
                log(env, {"run": rid, "event": "source", "summary": line, **asdict(out)})
                _save_last(env, res, running=True)
        failed = sum(o.status == "FAILED" for o in res.outcomes)
        res.exit_code = 2 if failed else 0
        counts = {s: sum(o.status == s for o in res.outcomes) for s in ("ok", "no newer date", "skipped", "FAILED")}
        tail = (f"{env.now().astimezone(NY):%Y-%m-%d %H:%M:%S %Z}  run      {counts['ok']} updated, {counts['no newer date']} no newer date, "
                f"{counts['skipped']} skipped, {counts['FAILED']} failed  exit {res.exit_code}")
        spent = getattr(locals().get("ctx"), "retry_spent", 0.0)         # 189(1)
        if spent:
            tail += f"  retry waits {spent:g} s"
        if getattr(locals().get("ctx"), "budget_spent", False):
            tail += "  retry budget spent"
        res.lines.append(tail)
        on_line(tail)
        log(env, {"run": rid, "owner": owner, "event": "run", "result": tail, "exit": res.exit_code})
        return res
    finally:
        res.finished_utc = _iso(env.now())
        if res.exit_code is None:
            res.exit_code = 2
        _save_last(env, res)
        if own_lock:
            lock_obj.release()


def _save_last(env: Env, res: RunResult, running: bool = False) -> None:
    """logs/update_last.json (the last run, read by the button) and logs/update_state.json (each source's last
    result across runs, read by the freshness line)."""
    d = Path(env.log_dir)
    d.mkdir(parents=True, exist_ok=True)
    body = {**res.as_dict(), "running": running}
    (d / "update_last.json").write_text(json.dumps(body, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if running:
        return
    state = read_state(env)
    for o in res.outcomes:
        entry = state.setdefault(o.source, {})
        entry.update({"time_utc": res.finished_utc, "status": o.status, "reason": o.reason, "last_date": o.last_date})
        if o.status == "FAILED":
            entry["last_failure"] = {"time_utc": res.finished_utc, "reason": o.reason}
    write_state(env, state)


def read_last(env: Env | None = None) -> dict | None:
    env = env or Env()
    try:
        return json.loads((Path(env.log_dir) / "update_last.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Freshness (decision 45, plan D5)
# ---------------------------------------------------------------------------

# Decision 109(5): a late cloud source turns red only at its first scheduled slot after the expected publication time plus
# 4 h 30 min. GitHub has started scheduled runs up to 4 h 18 min late (80(1)), and the evening slot (18:41 New York) falls
# outside the primary machine's hourly window (07:00-18:00), so no local fallback covers it before morning. The fallback itself
# keeps its 90 minutes (fallback.GRACE); this grace is for the dot only (it replaces 108(6)'s 90 minutes there).
CLOUD_RED_GRACE = dt.timedelta(hours=4, minutes=30)


def cloud_slot_after(t: dt.datetime, times: list[tuple[int, int]] | None = None) -> dt.datetime:
    """Decision 108(6): the first refresh.yml cron slot (UTC, read from the workflow as fallback.py reads it) at or
    after `t`."""
    from . import fallback
    times = times if times is not None else fallback.slots()
    t = t.astimezone(dt.timezone.utc)
    cands = [dt.datetime.combine(t.date() + dt.timedelta(days=d), dt.time(h, m), dt.timezone.utc)
             for d in range(0, 4) for h, m in times]
    return min(c for c in cands if c >= t)


def freshness(env: Env | None = None, now: dt.datetime | None = None) -> list[dict]:
    env = env or Env()
    now = now or env.now()
    state = read_state(env)
    here = set(CLOUD_SOURCES if on_runner() else LOCAL_SOURCES)
    out = []
    for key, src in SOURCES.items():
        if key in LAB1_SOURCES and key not in LOCAL_SOURCES:
            continue                                   # 143: not active on this machine yet
        stored = last_stored(key, env)
        lu = last_update(key, env)
        checked = _parse_iso(lu.get("checked_utc"))
        expected = expected_latest(src, now)
        behind = None
        if expected and stored and len(stored) == 10:
            behind = business_days_between(dt.date.fromisoformat(stored), expected, src.calendar)
        # logs/update_state.json describes runs on this machine only: a cloud source's old local result is ignored
        # (its checks run on GitHub and come back as committed metas, decision 73).
        last = state.get(key, {}) if key in here else {}
        fail = last.get("last_failure") or {}
        # Failed: the last attempt failed, or a scheduled source used up its 3 failed attempts today (decision 53(b)).
        failed_now = last.get("status") == "FAILED" or (
            src.scheduled and key in here and failures_today(env, key, now) >= MAX_FAILED_ATTEMPTS)
        cloud = key in CLOUD_SOURCES and key not in here       # decision 78(1): refreshed on GitHub, seen through git
        slot = None
        if key in PAUSED_SOURCES:
            status = "paused"
        elif failed_now:
            status = "failed"
        elif src.scheduled:
            status = "scheduled checks"
        elif behind == 0:
            status = "up to date"
        elif cloud and behind:
            # Decision 108(6): amber "awaiting the next cloud refresh" until the first cron slot at or after the first
            # missing day's publication time, plus the fallback's 90-minute grace (80(1)); red "behind" after that.
            missing = next_business_day(dt.date.fromisoformat(stored), src.calendar)
            slot = cloud_slot_after(src.publish(missing)) if src.publish else None
            status = "awaiting cloud refresh" if slot and now < slot + CLOUD_RED_GRACE else "behind"
        elif behind and checked and lu.get("result") == "no newer date" and checked >= src.publish(expected):
            status = "no newer date published"
        else:
            status = "behind"
        out.append({
            "source": key, "name": src.name, "group": src.group, "chart": src.chart, "scheduled": src.scheduled,
            "slots_done_today": slots_done(env, key, now) if src.scheduled and key in here else None,
            "last_stored": stored, "expected_latest": expected.isoformat() if expected else None,
            "business_days_behind": behind, "status": status, "rule": src.rule, "rule_basis": src.basis or None,
            "last_check_utc": lu.get("checked_utc"),
            "last_check_local": checked.astimezone(NY).strftime("%Y-%m-%d %H:%M") if checked else None,
            "last_result": last.get("status") or lu.get("result"),
            "last_failure": fail.get("reason") if failed_now else None,
            "last_failure_local": (_parse_iso(fail.get("time_utc")).astimezone(NY).strftime("%Y-%m-%d %H:%M")
                                   if failed_now and fail.get("time_utc") else None),
            "failed_attempts_today": failures_today(env, key, now) if src.scheduled and key in here else None,
            "last_requests": lu.get("requests"),
            "cloud": cloud,
        })
        if slot is not None:
            out[-1]["cloud_slot_local"] = slot.astimezone(NY).strftime("%Y-%m-%d %H:%M")
        if status == "no newer date published" and checked:
            # Decision 107(11), A5: "not yet published (checked HH:MM; re-check after HH:MM)", or no re-check left today
            left = rechecks_used(env, key, now) < MAX_RECHECKS
            out[-1]["recheck_after_local"] = ((checked + dt.timedelta(hours=RECHECK_HOURS)).astimezone(NY)
                                              .strftime("%Y-%m-%d %H:%M") if left else None)
        if cloud:
            out[-1].update(_commit_fields(env, meta_paths(key, env)))
        if key in PAUSED_SOURCES:
            out[-1].update({"paused_reason": PAUSED_SOURCES[key],
                            "line": f"{src.name}: {PAUSED_SOURCES[key]}; stored data to {stored or '—'}"})
        if key == "calendar":
            out[-1].update(calendar_freshness(out[-1], last.get("calendar") or {}, env.calendar_dir, now=now))
        if key == "credit":                          # decision 179: the store's and the FRED window's first dates
            from . import credit
            line = credit.freshness_line({sid: read_meta(p) for sid, p in zip(credit.IDS, meta_paths(key, env))})
            if out[-1]["status"] == "failed":
                line += f" · check failed {(out[-1].get('last_failure_local') or '')[11:16]} ({out[-1].get('last_failure')})"
            elif out[-1].get("last_check_local"):
                line += f" · checked {out[-1]['last_check_local'][11:16]}"
            out[-1]["line"] = line
        if key in LIQUIDITY_SOURCES:                 # decision 180
            m = read_meta(meta_paths(key, env)[0])
            line = (f"{src.name}: stored {m['store_first']} to {m['store_last']}" if m.get("store_first")
                    else f"{src.name}: not yet loaded")
            if out[-1]["status"] == "failed":
                line += f" · check failed {(out[-1].get('last_failure_local') or '')[11:16]} ({out[-1].get('last_failure')})"
            elif out[-1].get("last_check_local"):
                line += f" · checked {out[-1]['last_check_local'][11:16]}"
            out[-1]["line"] = line
        if key in ("auctions_us", "auctions_jp", "auctions_de"):
            out[-1].update(auctions_freshness(out[-1], read_meta(meta_paths(key, env)[0]),
                                              {"auctions_us": "US auctions", "auctions_jp": "JP auctions",
                                               "auctions_de": "DE auctions"}[key]))
        if key == "uk":
            for code, name in (("uk_real", "Bank of England real spot curve"),
                               ("uk_inflation", "Bank of England RPI implied inflation spot curve")):
                m = read_meta(cv.meta_path(code, env.curves_dir))
                if not m:
                    continue
                st = m.get("last_date")
                b = business_days_between(dt.date.fromisoformat(st), expected) if expected and st else None
                lu2 = m.get("last_update") or {}
                out.append({**out[-1], "source": code, "name": name, "chart": code, "refreshed_by": "uk",
                            **(_commit_fields(env, [cv.meta_path(code, env.curves_dir)]) if out[-1]["cloud"] else {}),
                            "last_stored": st, "business_days_behind": b,
                            "status": out[-1]["status"] if out[-1]["status"] in ("failed", "behind", "no newer date published",
                                                                               "awaiting cloud refresh")
                            else ("up to date" if b == 0 else "behind"),
                            "last_check_utc": lu2.get("checked_utc") or out[-1]["last_check_utc"]})
    return out


def _commit_fields(env: Env, paths: list[Path]) -> dict:
    """The last local commit touching a cloud source's files (decision 78(1)), UTC and New York local."""
    iso = env.git_last_commit([Path(p) for p in paths])
    t = _parse_iso(iso) if iso else None
    return {"last_data_commit_utc": _iso(t.astimezone(dt.timezone.utc)) if t else None,
            "last_data_commit_local": t.astimezone(NY).strftime("%Y-%m-%d %H:%M") if t else None}


def _day_label(iso: str | None) -> str:
    if not iso:
        return "—"
    d = dt.date.fromisoformat(iso)
    return f"{d:%a} {d.day} {d:%b}"


def auctions_freshness(entry: dict, meta: dict, name: str = "US auctions") -> dict:
    """An auction source's freshness line: "US auctions: latest result Tue 24 Nov · 405 stored · checked 10:02"
    (and "JP auctions: …")."""
    head = (f"{name}: latest result {_day_label(meta.get('latest_result_date'))} · {meta.get('rows', 0)} stored"
            if meta else f"{name}: not yet fetched")
    if entry["status"] == "failed":
        line = f"{head} · check failed {(entry.get('last_failure_local') or '')[11:16]} ({entry.get('last_failure')})"
    else:
        line = f"{head} · checked {entry['last_check_local'][11:16]}" if entry.get("last_check_local") else head
    return {"line": line, "status": "failed" if entry["status"] == "failed" else "scheduled checks"}


def calendar_freshness(entry: dict, cstate: dict, calendar_dir: Path | None = None,
                       now: dt.datetime | None = None) -> dict:
    """The calendar's freshness line (decision 60, B3): "Calendar: week of Sun 15 Nov · checked 07:02 (not modified)",
    or the failure with its reason and the --from-dir fallback."""
    week = f"Calendar: week of {_day_label(entry['last_stored'])}" if entry["last_stored"] else "Calendar: not yet fetched"
    # Decision 109(4c): the stored titles calendar_types.json does not list ("· N unlisted titles", before any fallback)
    n_unlisted = len(cal.unlisted_titles(cal.load_events(calendar_dir).to_dict("records"))) if calendar_dir else 0
    tail = f" · {n_unlisted} unlisted title{'s' if n_unlisted != 1 else ''}" if n_unlisted else ""
    if entry["status"] == "failed":
        when = (entry.get("last_failure_local") or "")[11:16]
        reason = (entry.get("last_failure") or "").split("; stopped.")[0]
        line = f"{week} · check failed {when} ({reason}){tail}. {CAL_FALLBACK}"
    else:
        checked = _parse_iso(cstate.get("last_check_utc")) or _parse_iso(entry.get("last_check_utc"))
        result = cstate.get("result") or entry.get("last_result")
        line = (f"{week} · checked {checked.astimezone(NY):%H:%M} ({result})" if checked else f"{week} · not yet checked") + tail
    # Decision 110 B4: the actuals reader's status ("actuals: read HH:MM:SS", format changed, stopped for the day)
    act = cal.actuals_status(calendar_dir, now=now) if calendar_dir else {}   # decision 176(1): the caller's time
    if act.get("line"):
        line = f"{line} · {act['line']}"
    return {"line": line, "week_last_stored": entry["last_stored"], "calendar_result": cstate.get("result"),
            "unlisted_titles": n_unlisted, "actuals": act,
            "export_version": cstate.get("export_version"), "etag": cstate.get("etag"),
            "page_read_utc": cstate.get("page_read_utc"), "fallback": CAL_FALLBACK}


# ---------------------------------------------------------------------------
# Decision 191(2.4): the Equity Lab's Yahoo stocks
# ---------------------------------------------------------------------------

EQ_AFTER = (16, 15)                              # once a New York day after the close (the lab1_yahoo intraday rule)
EQ_BATCH = 50                                    # tickers per yfinance multi-ticker download (one request)
EQ_MAX_RUN = 200                                 # stocks per run; the rest named and left for the next run


def equities_todo(env: Env) -> tuple[list[str], list[str]]:
    """(this run's tickers, those left for the next run): the library's Yahoo stocks, most stale first (not stored
    first, then by last stored date, then by ticker), at most EQ_MAX_RUN."""
    from . import equities as eq
    lib = eq.load_library(env.equities_library)
    ys = [t for t, e in lib["stocks"].items() if e.get("source") == "yahoo"]

    def last(t: str) -> str:
        p = Path(env.equities_dir) / f"{eq.slug_for(t)}.json"
        if not p.exists():
            return ""
        return json.loads(p.read_text(encoding="utf-8"))["returns"][-1]["date"]
    order = sorted(ys, key=lambda t: (last(t), t))
    return order[:EQ_MAX_RUN], order[EQ_MAX_RUN:]


def equities_batches(tickers: list[str]) -> list[list[str]]:
    return [tickers[i:i + EQ_BATCH] for i in range(0, len(tickers), EQ_BATCH)]


def equities_url(batch: list[str]) -> str:
    """The logged address of a batch (yfinance reads Yahoo's chart endpoint per ticker inside one download)."""
    return "https://query2.finance.yahoo.com/v8/finance/chart/" + ",".join(batch)


def equities_decide(env: Env, now: dt.datetime) -> tuple[bool, str]:
    local = now.astimezone(NY)
    if (local.hour, local.minute) < EQ_AFTER:
        return False, "waits for 16:15 New York (once a New York day after the close)"
    todo, _ = equities_todo(env)
    if not todo:
        return False, "no Yahoo stocks in the library"
    lu = last_update("equities", env)
    checked = _parse_iso(lu.get("checked_utc"))
    if (checked and checked.astimezone(NY).date() == local.date()
            and (checked.astimezone(NY).hour, checked.astimezone(NY).minute) >= EQ_AFTER and lu.get("result") != "failed"
            and not lu.get("left")):
        return False, f"checked today at {checked.astimezone(NY):%H:%M} (once a day after 16:15)"
    failed = failures_today(env, "equities", now)
    if failed >= MAX_FAILED_ATTEMPTS:
        return False, f"{failed} failed attempts today; waits for tomorrow"
    return True, "daily check after 16:15" + (f" ({len(lu['left'])} left from the last run)" if lu.get("left") else "")


def _eq_history_json(hs: dict) -> str:
    return json.dumps({t: {"adj": [[f"{d:%Y-%m-%d}", float(v)] for d, v in h.adj.items()],
                           "close": [[f"{d:%Y-%m-%d}", float(v)] for d, v in h.close.items()],
                           "volume": [[f"{d:%Y-%m-%d}", (None if pd.isna(v) else float(v))] for d, v in h.volume.items()]}
                       for t, h in hs.items()})


def _eq_history_from_json(text: str) -> dict:
    from . import equities as eq
    out = {}
    for t, j in json.loads(text).items():
        def ser(rows, name):
            return pd.Series([v for _, v in rows], index=pd.to_datetime([d for d, _ in rows]), dtype=float, name=name)
        out[t] = eq.EquityHistory(t, ser(j["adj"], "adj_close"), ser(j["close"], "close"), ser(j["volume"], "volume"))
    return out


def _equities_update(ctx: Ctx, now: dt.datetime) -> None:
    """191(2.4): the library's Yahoo stocks, most stale first, at most 200 a run, one yfinance download per batch of at
    most 50 (one request each, counted); each stock's series and sidecar written byte-stably (a stock's name stays the
    library's). The source's own retry waiting is capped at 120 s; past that it stops and names the tickers left."""
    from . import equities as eq
    env, out = ctx.env, ctx.outcome
    lib = eq.load_library(env.equities_library)
    todo, left_cap = equities_todo(env)
    before = last_stored("equities", env)
    items, lasts, missing, done = [], {}, [], []
    stopped, failed_batches = None, []
    for i, batch in enumerate(equities_batches(todo)):
        try:
            path = ctx.get(f"batch{i + 1}.json", equities_url(batch),
                           via=lambda u, d, b=batch: d.write_text(_eq_history_json(env.equities_fetch(b)),
                                                                  encoding="utf-8"))
        except UpdateError as exc:
            if "equities" in ctx.cap_spent or ctx.budget_spent:
                rest = [t for b in equities_batches(todo)[i:] for t in b]
                stopped = (f"retry cap {SOURCE_RETRY_CAP['equities']} s spent; left for the next run: "
                           + ", ".join(rest))
                break
            failed_batches.append(f"batch {i + 1} ({exc})")      # named; the next batch is still tried
            missing += batch
            continue
        hs = _eq_history_from_json(path.read_text(encoding="utf-8"))
        for t in batch:
            h = hs.get(t)
            if h is None or len(h.adj) < 2:
                missing.append(t)
                continue
            s, bars = eq.yahoo_series(h, _iso(now), pd.Timestamp(now), name=lib["stocks"][t].get("name"))
            d = Path(env.equities_dir)
            old = d / f"{s['slug']}.json"
            if old.exists():
                prev = json.loads(old.read_text(encoding="utf-8"))
                if prev.get("returns") == s["returns"]:
                    s["retrieved_utc"] = prev.get("retrieved_utc", s["retrieved_utc"])
                    if prev["returns"]:
                        pass
                out.rows_added += max(0, len(s["returns"]) - len(prev.get("returns") or []))
            else:
                out.rows_added += len(s["returns"])
            items += [(d / f"{s['slug']}.json", eq.series_bytes(s)), (eq.bars_path(s["slug"], d), bars)]
            lasts[t] = s["returns"][-1]["date"]
            done.append(t)
    Path(env.equities_dir).mkdir(parents=True, exist_ok=True)
    mp = meta_paths("equities", env)[0]
    meta = read_meta(mp)
    allast = dict(meta.get("stock_last") or {})
    allast.update(lasts)
    allast = {t: v for t, v in allast.items() if t in lib["stocks"]}
    left = (left_cap + ([t for t in todo if t not in done and t not in missing] if stopped else []))
    result = "failed" if (stopped or missing) else "ok"
    m = _set_meta(meta, {"source": SOURCES["equities"].name, "stock_last": allast,
                         "last_date": min(allast.values()) if allast else None,
                         "last_update": {"checked_utc": _iso(now), "result": result, "fetched": done,
                                         "not_fetched": missing, "left": left, "batches": len(equities_batches(todo))}})
    out.files = [str(p) for p in write_files(items + [(mp, meta_bytes(mp, m))])]
    out.last_date = m["last_date"]
    if stopped:
        raise UpdateError(stopped[:300])
    if missing:
        raise UpdateError(("; ".join(failed_batches) + "; " if failed_batches else "")
                          + ("not fetched: " + ", ".join(missing))[:300])
    if left_cap:
        out.reason = f"{len(left_cap)} left for the next run (at most {EQ_MAX_RUN} a run): " + ", ".join(left_cap[:20])
    out.status = "ok" if done else "no newer date"
    _new_date_event(ctx, "equities", before, out.last_date, now)
