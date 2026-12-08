# MacroLab

Cross-asset macro and portfolio-risk workbench: sovereign rates, release monitoring, manager attribution, factor risk.

## The problem

An allocator paying hedge-fund fees cannot easily see how much of a manager's return is exposure available cheaply
(equities, trend following) and how much is skill. A macro analyst assembles curves, policy rates and economic
releases from five publishers' sites by hand, each in its own format and convention.

## The workflow

One local workbench that runs on a single computer, works offline once its data is stored, and shows the derivation
behind every figure it prints.

- **Manager Attribution.** A tear sheet for any fund or benchmark, with factor regressions (market, trend, Fama–French,
  ETF factor proxies) that split the return into exposure and alpha. Every statistic opens its formula with the
  numbers substituted. Any manager's returns can be imported and audited the same way: drop in its monthly returns and
  the full tear sheet, factor regressions and rolling windows follow.
- **Portfolio Risk.** Factor exposures, value at risk, expected shortfall, stress scenarios and the volatility regime
  for a book of futures, stocks or any imported daily series, entered by hand or opened from a saved holdings file.
  The risk model is a choice: Macro (rates, dollar, oil, gold and equity factors), Fama–French (three, four with
  momentum, five), ETF style factors, or the market plus each stock's sector. The book shows long, short, gross and
  net exposure, beta-adjusted net, sector exposure, concentration and days to liquidate, and can be held through
  past episodes (2008, August 2011, Q4 2018, February–March 2020, 2022, or any range). Exposures, stress and risk are
  computed on the same book and the same window. The page's controls sit in three groups (the book, the risk model,
  the instrument and window), with a one-line status of the stored futures prices.
- **Trend factor.** Portfolio Risk's trend card holds a time-series momentum factor built on the 12 futures with
  Moskowitz, Ooi and Pedersen's construction. A "Construction" drawer rebuilds it with other settings (the signal
  lookback, the volatility target, the volatility estimate's centre of mass and warm-up, sector-equal or
  instrument-equal weighting, any subset of the futures) over any dates the data cover, nothing saved, and resets to
  the published construction; where you have imported AQR's published factor yourself, it shows the correlation with
  it.
- **Portfolio Construction.** Combine any series MacroLab holds or you have imported (funds, ETFs, stocks, futures,
  Fama–French factors, the trend factor, saved portfolios) with fixed, equal, inverse-volatility or time-series momentum
  weights (each input long or short by the sign of its trailing excess return, scaled to a volatility target), a chosen
  rebalancing frequency and a trading cost, and see the result's statistics, weights, contributions and correlations.
  The weights chart stacks long weights above a zero line and short weights below it, each input in its own colour;
  hovering a date lists every input's signed weight with the book's gross and net. Under time-series momentum on
  monthly data the volatility estimate's centre of mass defaults to 3 months (the published 60 trading days) and its
  warm-up to 12 months.
  Every distinct configuration you evaluate is counted as a trial, so the Sharpe ratio is shown deflated for the number
  of configurations tried; a holdout period stays hidden until you choose to reveal it, and every reveal is logged. A
  portfolio can be saved and then opened in Manager Attribution or held in Portfolio Risk like any other series.
- **Path Simulator.** From any series MacroLab holds, a saved portfolio or a distribution you state (a mean, a
  volatility and Normal or fat Student-t tails), simulate thousands of account paths: a fan chart of where the account
  is likely to be, the spread of outcomes at the horizon and of the deepest drawdowns, and how often the account ends
  below its start, falls past a drawdown you name or below a ruin level, each with its simulation error. A series'
  history is resampled in blocks, so runs of calm and turbulent days stay together; the same settings and seed always
  give the same paths, and nothing is stored.
- **Rates.** Official sovereign curves for the US, UK, Germany, Japan, France and the euro area on one comparison
  basis, with cross-market spreads, policy rates, real yields and breakevens, and 2s10s and 5s30s slopes. Each curve
  states its publisher's convention.
- **Release Monitor.** High-impact releases for the week, with MacroLab's own stored official values beside the
  consensus feed. A mismatch between the two is marked.

## Bring your own data

The Import data page (`/import`) takes a CSV file of up to 20 MB and shows what it read before anything is saved:

- **A series of prices or returns** for any instrument (a stock, ETF, bond, index, currency, crypto asset or future),
  or a manager's or fund's returns. MacroLab guesses the delimiter, the date column and format, the value column,
  whether the values are prices or returns (and percent or decimal) and the frequency; each guess is a setting you can
  change. Rows it cannot read are listed with the reason and how to fix them. USD only in this version.
- **A holdings file** (identifier, quantity, unit, side), matched to the series MacroLab holds and saved as a named
  book.
- **Three templates** to start from: a price series, a manager's monthly returns and a holdings file, each with a short
  note on preparing the file.

**Many at once:** several files in one go, or one long file with columns date, ticker and close (or return), each
previewed as a row of one table and confirmed together (up to 1,000 series); a holdings file's unknown tickers can be
fetched from Yahoo for the lot. The weekly futures export is imported on the same page.

**Choosing at any scale:** every place that picks instruments or series uses one picker: type to search by ticker,
name, type or sector, paste a list of tickers, add a whole group (all stocks, a sector, a saved book's holdings) or open
a saved list. Portfolio Construction takes up to 1,000 inputs, a book up to 2,000 holdings; each limit is a setting.

Imported series appear in Manager Attribution under "Imported", in Portfolio Risk's instrument choices (daily series)
and, for stocks, in the Equity Lab. A saved book opens in Portfolio Risk by name, in shares, contracts or dollars. Imports are stored on the local machine only
and are never committed. The demo version is read-only and has no import page.

## The outcome

- An exposure-adjusted manager review in minutes, not a spreadsheet afternoon.
- One screen for global rates, policy and the week's releases.
- Reproducible numbers: every figure is computed from stored data by tested code, and the page shows how.

## Screenshots

![Manager Attribution](docs/screenshots/1_manager_attribution.png)

![Rates](docs/screenshots/2_rates.png)

![Portfolio Risk](docs/screenshots/3_portfolio_risk.png)

## Run it

On Windows, from the repository folder, with Python 3.14 and a virtual environment in `.venv`:

```powershell
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m macrolab.cli serve
```

`serve` runs the full version at http://127.0.0.1:8000 with live data and a background refresh.

```powershell
.\.venv\Scripts\python.exe -m macrolab.cli demo-snapshot
.\.venv\Scripts\python.exe -m macrolab.cli serve --demo
```

`demo-snapshot` copies the stored data into a frozen snapshot under `demo/`; `serve --demo` serves that snapshot at
http://127.0.0.1:8001, read-only, with no refresh. Both can run at once.

`powershell -ExecutionPolicy Bypass -File tools\install_shortcuts.ps1` adds two shortcuts to the Desktop and the Start
Menu: **MacroLab** (the full version) and **MacroLab Demo** (the snapshot). Each starts its server if needed and opens
it in Brave's app mode. The demo shortcut serves the tag's own checkout, `..\macrolab-demo` at `v1.0-demo-freeze`, so
later work on `main` never reaches it; to refresh the demo, move that checkout to a newer tag and copy a new snapshot
into its `demo\` folder.

## Built with

Python and FastAPI on the server; plain JavaScript and hand-drawn inline SVG in the page, with KaTeX for formulas and
Three.js for the 3D views (both vendored, so the page makes no network request). pandas, NumPy, SciPy and statsmodels
for the statistics; pytest and Node's built-in test runner for the tests; a headless Brave for the page checks.

## Tests

At `v1.1.1`: 3,261 pytest tests in the default run, 32 headless-browser tests (`pytest -m browser`), 22 slow
torture tests (`pytest -m torture_slow`) and 426 Node tests (`node --test "tests/js/*.test.mjs"`).

The torture suite (`tests/torture/`) builds a synthetic store in a temporary folder (1,000 stocks over ten years, 50
funds, futures, curves and factors) and runs servers on it that cannot reach the internet. It sends hostile values to
every API route, hostile files to the import page and extreme numbers to every calculation; checks invariants (doubling
a book doubles its dollar risk, the equal rule equals fixed weights of 1/K, the momentum rule never reads ahead); times
the app at that scale; and opens every page in a headless browser, in the full and the demo version, changing every
control once.

This copy leaves out data and some fixtures under their publishers' terms, so tests that read stored data are
skipped here, each with its reason.
In a copy without data: 1,721 passed, 344 skipped, 0 failed.

## Data and licences

MacroLab downloads only from each publisher's public files or documented interfaces, identifies itself honestly, and
stops at the first refusal. Sources used for personal analysis only are never committed or redistributed: they are
stored on the local machine and excluded from git.

- **Public domain or open licence, credited on the page:** US Treasury, Federal Reserve Board, Bureau of Labor
  Statistics and Bureau of Economic Analysis (US government works); New York Fed (its terms permit download and storage
  with its notice); Office for National Statistics (Open Government Licence v3.0); Eurostat (reuse with credit); OECD
  (reuse with credit); European Central Bank (public information purposes, the ECB named); Bank of England; Deutsche
  Bundesbank; Japan's Ministry of Finance (Public Data License 1.0).
- **Personal use only, stored locally and never redistributed:** Banque de France constant-maturity yields; FRED
  copies of H.15 series and the ICE BofA and Moody's credit spreads; Cboe's VIX history; Yahoo Finance prices; the
  Forex Factory calendar; Kenneth R. French's Data Library; AQR's Time Series Momentum factors; futures and stock
  exports from TradingView; BH Macro's shareholder reports.
- **Not included in any public copy:** the data folder, the demo snapshot and every downloaded or exported file.

## Operations

Launching, the scheduled refresh, each data source's details and the developer notes:
[docs/MacroLab_OPERATIONS.md](docs/MacroLab_OPERATIONS.md).
