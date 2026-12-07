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
  numbers substituted.
- **Portfolio Risk.** Factor exposures, value at risk, expected shortfall, stress scenarios and the volatility regime
  for a model portfolio of futures. Exposures, stress and risk are computed on the same book and the same window.
- **Rates.** Official sovereign curves for the US, UK, Germany, Japan, France and the euro area on one comparison
  basis, with cross-market spreads, policy rates, real yields and breakevens, and 2s10s and 5s30s slopes. Each curve
  states its publisher's convention.
- **Release Monitor.** High-impact releases for the week, with MacroLab's own stored official values beside the
  consensus feed. A mismatch between the two is marked.

## The outcome

- An exposure-adjusted manager review in minutes, not a spreadsheet afternoon.
- One screen for global rates, policy and the week's releases.
- Reproducible numbers: every figure is computed from stored data by tested code, and the page shows how.

## Screenshots

![Manager Attribution](docs/screenshots/1_manager_attribution.png)

![Rates](docs/screenshots/2_rates.png)

![Portfolio Risk](docs/screenshots/3_portfolio_risk.png)

Demo video: <LOOM_URL>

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
it in Brave's app mode.

## Built with

Python and FastAPI on the server; plain JavaScript and hand-drawn inline SVG in the page, with KaTeX for formulas and
Three.js for the 3D views (both vendored, so the page makes no network request). Tested with pytest and Node's built-in
test runner: 2,490 pytest tests, 2 headless-browser checks and 380 Node tests at `v1.0-demo-freeze`.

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

## Tests

At the tag, the full suite passes on the stored data: 2,490 pytest, 2 browser and 380 Node tests, 0 failed. This copy leaves out data and some fixtures under their publishers' terms, so tests that read stored data fail or skip here.
