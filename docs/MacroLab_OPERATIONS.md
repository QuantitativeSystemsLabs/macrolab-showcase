# MacroLab: operations

## Start MacroLab (launcher)

- **One-time setup:** in PowerShell, from the repository folder, run
  `powershell -ExecutionPolicy Bypass -File tools\install_shortcuts.ps1`. It creates a "MacroLab" shortcut on the
  Desktop and in the Start Menu (re-running replaces them). To pin it, right-click the Start Menu entry and choose
  "Pin to taskbar".
- **What the shortcut does** (`tools/launch_macrolab.pyw`, no console window): if MacroLab already answers on port
  8000 it just opens the window; if not, it starts the server in the background, waits up to 30 seconds and then opens
  MacroLab in Brave's app mode (its own window, without tabs or a bookmarks bar). If another program answers on port
  8000, it says so and starts nothing. If the server does not answer in time, a message names the log
  (`logs\server.log`; the launcher's own log is `logs\launcher.log`). The server keeps running after the window is
  closed; switching the PC off stops it.
- **Addresses** (for normal Brave bookmarks): `http://127.0.0.1:8000/` (home), `/curves`, `/curves#slopes` (and
  `#macro`, `#comparison`, `#spreads`, `#policy`, `#real`, `#history`), `/calendar`, `/fund` (Lab 1 tear sheet).
- Every page has the same header: Home · Yield Curves · Calendar · Fund Lab · Factor Lab (planned), a freshness dot
  (green: all sources current; amber: one is behind; red: a check failed; hover for the details) and "Refresh now".

## Run it (Windows)

```powershell
.\.venv\Scripts\python.exe -m macrolab.cli serve
```

Then open http://127.0.0.1:8000 (the home page; the Lab 1 tear sheet is at /fund).

## Keeping the data fresh (Lab 2)

One command refreshes the stored Lab 2 data incrementally: the US, German, UK and Japanese curves, the four central
banks' policy rates, the ECB's monthly 10-year rates and FRED's US macro series. The OECD is never part of it.

```powershell
.\.venv\Scripts\python.exe -m macrolab.cli update            # what is due now
.\.venv\Scripts\python.exe -m macrolab.cli update --dry-run  # list the requests it would send; sends nothing
.\.venv\Scripts\python.exe -m macrolab.cli update --force    # ignore the skip rule (command line only)
```

It runs from four triggers, all with the same rules:

1. **Logon:** Windows Task Scheduler, about 2 minutes after you log on.
2. **Hourly, 07:00 to 18:00:** Task Scheduler, while you are logged on. Missed hours are not caught up, and the PC is never woken.
3. **Server start:** `serve` starts one refresh in the background, and the page does not wait for it (`serve --no-refresh` skips it).
4. **The "Refresh now" button** on `/curves`.

How a source is handled:
- **Skip rule:** a daily curve (US, Germany, UK, Japan) is fetched only when it should have something newer than what
  is stored, judged from its publication time. When a check after that time finds nothing newer, it is re-checked every
  3 hours, at most twice a day.
- **Three checks a day:** US macro, the ECB rates, the ECB monthly rates and the Fed, Bank Rate and BoJ policy rates
  have no expected date. They are checked at the first run at or after 07:00, 09:00 and 13:00 (New York time), each
  slot once a day. A failed check is retried at the next run, at most 3 failed attempts a day; after that the source
  waits for the next day and its freshness line shows the failure.
- **Failures:** a failing source is reported and left as it was. There is no retry and no workaround, and the next run tries again.
- **Freshness line:** under each curve chart, showing the last stored date, the expected latest date, and how many
  business days behind (weekdays; no holiday lists). "Publication time assumed" marks rules that are not stated by the
  source. Policy rates, US macro and the ECB monthly rates show "Data to <date> · checked <time>" and are never "behind".
- **Germany:** one request to the Bundesbank's SDMX web service for all 30 maturities, from shortly before the last
  stored date.
- **Log:** `logs/update-YYYY-MM.log`, one JSON line per request and per source.

The refresh never commits: refreshed data is committed at the end of a Claude Code session.

**Lock:** a refresh and a Claude Code session never write `data/` at the same time. The file `data/.update.lock` is
taken by every `update` and `fetch-*` command. A scheduled or server-start refresh skips when the lock is held; the
button says "Refresh already running".

```powershell
.\.venv\Scripts\python.exe -m macrolab.cli lock status
```

### Register the scheduled task (once)

The task definition is `tools\macrolab_update.xml`: `pythonw.exe -m macrolab.cli update --scheduled`, run in the
repository folder.

Register it:

```powershell
schtasks /Create /TN "MacroLab\Update" /XML "tools\macrolab_update.xml"
```

Check it (next run time, last result; 0 = ok, 2 = a source failed):

```powershell
schtasks /Query /TN "MacroLab\Update" /V /FO LIST
```

Run it once now:

```powershell
schtasks /Run /TN "MacroLab\Update"
```

Remove it:

```powershell
schtasks /Delete /TN "MacroLab\Update" /F
```

## Real yields and implied inflation (Lab 2, L2-6)

- **US:** Treasury's Daily Treasury Par Real Yield Curve Rates (TIPS par real yields, 5, 7, 10, 20 and 30 years; from
  2003, the 20-year from July 2004 and the 30-year from February 2010), stored on their native par basis in
  `data/curves/us_real.csv`. Treasury: "based on the closing market bid prices on the most recently auctioned TIPS in
  the over-the-counter market". Publication assumed by 18:00 New York (as the nominal curve).
- **UK:** the Bank of England's zero-coupon real and implied inflation spot curves (2.5 to 40 years, from 1985),
  `data/curves/uk_real.csv` and `uk_inflation.csv`. "The yields (spot and forward) are continuously compounded and
  quoted on an annual basis." Index-linked gilts are linked to RPI, so the implied inflation is RPI inflation, and the
  Bank warns that the 2030 alignment of RPI with CPIH "is likely to impact the fitting of the curve around this point".
- One-off history: `python -m macrolab.cli fetch-curves --country us_real` and `--country uk_real`; afterwards the
  `us_real` and `uk` refresh sources keep them current.
- **Breakevens on `/curves`** ("Real yields and breakevens", below the policy rates): US **par-yield breakevens** =
  Treasury par nominal yield − par real yield at the same maturity on the same date (5, 7, 10, 20, 30 years; not
  zero-coupon; shown only where both are published, never filled); UK **RPI implied inflation** = the Bank of England's
  published spot curve (5, 10, 20, 30 years; zero-coupon, continuously compounded). 5 and 10 years are shown by default.
  Caveats on the page: TIPS breakevens include liquidity and inflation-risk premia and reflect TIPS' deflation floor;
  UK implied inflation is RPI-based, includes an inflation risk premium, and the 2030 RPI/CPIH alignment is expected to
  affect the fitting. The "Real yield" overlay (off by default) draws the real curve, dashed, on the US and UK curve
  charts; the "On the page date" table lists nominal, real and breakeven (or implied inflation) per maturity. API:
  `GET /api/curves/breakevens?country=us|uk&tenors=5,10&from=&to=` and `GET /api/curves/real/us|uk?date=`.

## Curve slopes (Lab 2, L2-7)

- 2s10s (10-year − 2-year) and 5s30s (30-year − 5-year) in bp for the US, UK, Germany and Japan, on each curve's
  native basis (default) or MacroLab's comparison basis (zero-coupon, annual compounding; Japan there is "par-treated,
  approximate"). A spread exists only where both legs exist on the same date; the US uses the Treasury par file from
  1990-01-02, so its 5s30s has the 2002–2006 gap.
- Labels over a window of W business days (5, 20, 60 or 120; 20 by default), with Δshort, Δlong and Δslope = Δlong −
  Δshort in bp and a dead band d = 5 bp × √(W/20) rounded to 0.5 bp (2.5, 5, 8.5, 12): |Δslope| ≤ d is "no material
  change"; legs moving in opposite directions are a "steepening twist" or "flattening twist"; both legs falling (or one
  flat) is a bull steepener or bull flattener; both rising (or one flat) a bear steepener or bear flattener. Each curve
  card shows the 2s10s level, whether it is positive or inverted and since when, and the 20-day label.
- API: `GET /api/curves/slopes?spread=2s10s|5s30s&basis=native|comparison&countries=…&from=&to=` and
  `GET /api/curves/slopes/labels?spread=&basis=&w=20&date=`.
- The **Slopes** section on `/curves` (below "Real yields and breakevens") draws 2s10s and 5s30s for all four countries
  on one chart each, with a bold zero line (below it the curve is inverted), a native / comparison basis switch, country
  buttons and the usual zoom (10Y by default) and navigator. Under each chart a table gives each country's level, the
  change over the chosen window, the label and whether the slope is positive or inverted and since when, followed by
  the rule in words; your basis, window and country choices are remembered in your browser. The curve cards always show
  the native 2s10s line.

## Data sources and credits (Lab 2 macro panels)

- **United Kingdom:** the ONS (Office for National Statistics): CPI D7G7, core CPI DKO8, services CPI D7NN, GDP
  growth IHYQ (preliminary, first and quarterly national accounts estimates) and unemployment MGSX, with every
  previous version since 2015 for the values as known on each date. Credit: "Source: Office for National Statistics
  licensed under the Open Government Licence v.3.0". Before the first stored ONS release, OECD editions ("Source:
  OECD"). One-off history: `python -m macrolab.cli fetch-uk-macro`; afterwards the `ons` refresh source keeps it
  current.
- **US:** FRED and ALFRED (Federal Reserve Bank of St. Louis).
- **Euro area, Germany, France, Italy:** Eurostat for current (revised) values: HICP, core and services HICP
  (`prc_hicp_minr`), GDP growth (`namq_10_gdp`), unemployment (`une_rt_m`; the euro area from the latest
  `ei_lm_m_vtg` vintage). Credit: "Source: Eurostat, <dataset> (https://doi.org/10.2908/<DATASET>), accessed <date>",
  plus "q/q annualised by MacroLab" on GDP. As-known values: Eurostat first-released HICP (`prc_hicp_fpd`, from
  2026-01; release dates estimated from Eurostat's stated timing), unemployment vintages (`ei_lm_m_vtgfix` 2001–2020,
  `ei_lm_m_vtg` from 2021) and euro-area GDP vintages (`ei_na_q_vtg`, from 2014); OECD editions before those ("Source:
  OECD"; German, French and Italian OECD values labelled "OECD national CPI", as they are not HICP). One-off download:
  `python -m macrolab.cli fetch-ea-macro`; afterwards the `eurostat` refresh source keeps it current.
- **Japan:** the OECD ("Source: OECD").

## Release calendar (Lab 2)

- Page: http://127.0.0.1:8000/calendar (also linked from the header of the other two pages). It opens on "Today and
  tomorrow" in New York time, High impact first, then the week by day; filters for currency, impact, type and the
  country within the euro (from the event title) are remembered in your browser. It shows stored weeks only and never
  downloads anything itself.
- Data: Forex Factory's weekly export, for personal use only. Credit: "Source: Forex Factory weekly export (Fair
  Economy, Inc.); for personal use". It lives in `data/calendar/` (`raw/<week-start>.json`, `events.csv`,
  `calendar.meta.json`), which git ignores: it is never committed, pushed or shared.
- Refresh: the calendar is part of the normal refresh (`python -m macrolab.cli update`, the scheduled task, server
  start and the "Refresh now" button). It is checked at the first run at or after 07:00, 09:00 and 13:00 New York time:
  one conditional request to the stored export link (`If-None-Match` with the stored ETag), plus one read of the
  calendar page on the first check of each New York week (Sunday onwards) to pick up the current link. A "not
  modified" answer writes no data; a new week is added and past weeks are kept. `python -m macrolab.cli update
  --dry-run --source calendar` shows what the next check would send. The line under the page title (and under
  "Refresh now" on `/curves`) shows the stored week and the last check.
- Download this week by hand (two requests: the calendar page, then its JSON export link):
  `python -m macrolab.cli fetch-calendar` (`--dry-run` lists the requests).
- **Fallback, if Forex Factory refuses or shows a challenge page:** MacroLab stops that check and does not work around
  it (a scheduled check is tried again at the next run, at most 3 failed attempts a day; the freshness line then names
  this fallback). Open
  https://www.forexfactory.com/calendar in your browser, click "JSON" under "Weekly Export", save the file to a folder
  (any file name), then run `python -m macrolab.cli fetch-calendar --from-dir <folder>`, for example:

```powershell
.\.venv\Scripts\python.exe -m macrolab.cli fetch-calendar --from-dir %USERPROFILE%\Downloads\ff_export
```

  Every file is checked first (a file that is not a weekly export, or covers two weeks, is refused and nothing is
  written), then stored exactly as a download would be.

### Calendar events linked to MacroLab's data

- `macrolab/calendar_map.json` links calendar events, by exact currency and title, to MacroLab's macro panels. An
  `exact` entry (the same statistic, publisher and measure as a stored series) shows MacroLab's own value in the
  "Actual (MacroLab)" column once it is released, taken from the release published on the event's date, with its
  source on hover; otherwise the column says "upcoming" or "not yet stored". A `related` entry only links the title to
  the panel. A "≠" beside the feed's previous means MacroLab's stored value for that period differs at the feed's
  decimals.
- To add a title: wait until it appears in a stored week, then add an entry with `currency`, `title` (exactly as in
  the feed), `kind` (`exact` or `related`), `area` (us, uk, ea, de, fr, it, jp), `panel` (`macro`), `row` (cpi,
  core_cpi, services_cpi, gdp, unemployment, …), and a one-line `reason`; an `exact` entry also needs `series` (for
  example `ons:D7G7`, `eurostat:hicp_first_released:TOTAL:FLS`, `eurostat:unemployment_vintages`, `fred:UNRATE`),
  `measure`, `ref_lag` (previous month, two months back, three months back, quarter just ended) and, for a final HICP
  release, `"feed_previous": "same period, flash"`. The table is checked when the calendar loads; an entry it cannot use
  is reported on the page's status line and nothing from the table is used. Run the tests after any change.
- Rate decisions (when their titles appear): the actual is the decided rate, the first change taking effect within 14
  days of the decision ("effective <date>"; the ECB's changes take effect the following week), or "unchanged" once
  the stored rates go past the decision date with no change; the Fed's is the target range's upper bound the day
  after the decision. Every `exact` entry states in `feed_previous` what the feed's "previous" means ("prior period",
  "same period, flash", "same period, earlier estimate" or "prior decision"); the "≠" mark compares with exactly that.
- ONS date check: for a UK event linked to an ONS series, MacroLab compares the event's London date with the ONS
  "Next release" date stored with the series. After the event it only notes the release stored for that day ("not an
  independent check": it agrees by construction). A small grey
  note such as "ONS says next release 16 Dec 2026" appears under the title when they disagree; nothing else changes.
- `/curves` shows today's high-impact events under its header (earlier ones in grey, with MacroLab's actual where it
  has one), then tomorrow's, at most 6, in the calendar's saved currencies; `/curves?date=YYYY-MM-DD#macro-panel-uk`
  opens the page on a date and panel.

## Developer notes

- `MACROLAB_DATA_DIR`: when set, every module reads and writes that folder instead of `data/`. It exists only for the
  stored-data guard test (`tests/test_data_guard.py`), which runs the Lab 2 stored-data tests against a copy of `data/`
  with one more business day; leave it unset otherwise.

