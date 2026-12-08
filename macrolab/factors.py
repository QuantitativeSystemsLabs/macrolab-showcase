"""Factor data: the catalog, the CSV files under data/factors/, and alignment to a fund's dates.

File formats (one CSV per factor):
- price factors  (SPY, QQQ, ...): date, adj_close, return            (return = simple daily return)
- FRED factors   (DGS10, VIX, ...): date, level_*, change_*, filled  (on SPY's trading days)
- dtb3           (risk-free):      date, discount_pct                (FRED's own dates, no fill;
                  the Section 5 risk-free rules are applied when it is used)
"""

from __future__ import annotations

from dataclasses import dataclass, replace as _replace
from pathlib import Path

import numpy as np
import pandas as pd

from . import stats
from .series import FACTORS_DIR


@dataclass(frozen=True)
class Factor:
    id: str            # file name under data/factors/
    kind: str          # "price" | "fred" | "riskfree"
    source_id: str     # Yahoo ticker or FRED series id
    name: str
    units: str
    description: str
    scale: float = 1.0  # FRED only: multiplier from level change to stored change (100: % -> bp)
    built: str = ""    # decision 193(3): the card's "Built as" line (filled below by kind where not given)

    @property
    def level_col(self) -> str:
        return "level_pct" if self.scale == 100 else "level_pts"

    @property
    def change_col(self) -> str:
        return "change_bp" if self.scale == 100 else "change_pts"


FACTORS: dict[str, Factor] = {f.id: f for f in [
    Factor("spy", "price", "SPY", "S&P 500 (SPY)", "% return",
           "SPDR S&P 500 ETF Trust, adjusted close (dividends reinvested): market total return."),
    Factor("qqq", "price", "QQQ", "Nasdaq-100 (QQQ)", "% return",
           "Invesco QQQ Trust, adjusted close (dividends reinvested)."),
    Factor("mtum", "price", "MTUM", "US momentum (MTUM)", "% return",
           "iShares MSCI USA Momentum Factor ETF, adjusted close. A long-only momentum tilt, "
           "not a long-short momentum factor."),
    Factor("uup", "price", "UUP", "US dollar (UUP)", "% return",
           "Invesco DB US Dollar Index Bullish Fund: long US dollar against a basket of major "
           "currencies via futures, adjusted close."),
    Factor("gld", "price", "GLD", "Gold (GLD)", "% return",
           "SPDR Gold Shares, adjusted close."),
    Factor("uso", "price", "USO", "Crude oil (USO)", "% return",
           "United States Oil Fund, adjusted close. Holds crude futures, so its return includes "
           "roll costs; it changed its roll method in 2020 (after the April 2020 negative-price "
           "episode), so returns before and after are not strictly comparable."),
    # Decision 186(3): the ETF proxy legs, through the same lab1_yahoo download and writer (IWM once: its series is built
    # from this download, as SPY's and QQQ's are, 186(3.2)).
    Factor("iwm", "price", "IWM", "Russell 2000 (IWM)", "% return",
           "iShares Russell 2000 ETF, adjusted close (dividends reinvested): US small caps."),
    Factor("iwd", "price", "IWD", "Russell 1000 Value (IWD)", "% return",
           "iShares Russell 1000 Value ETF, adjusted close: US large-cap value stocks, long only."),
    Factor("iwf", "price", "IWF", "Russell 1000 Growth (IWF)", "% return",
           "iShares Russell 1000 Growth ETF, adjusted close: US large-cap growth stocks, long only."),
    Factor("qual", "price", "QUAL", "MSCI USA Quality (QUAL)", "% return",
           "iShares MSCI USA Quality Factor ETF, adjusted close: a long-only quality tilt that overlaps the market."),
    Factor("usmv", "price", "USMV", "MSCI USA Minimum Volatility (USMV)", "% return",
           "iShares MSCI USA Min Vol Factor ETF, adjusted close: a long-only low-volatility tilt that overlaps the market."),
    Factor("smh", "price", "SMH", "Semiconductors (SMH)", "% return",
           "VanEck Semiconductor ETF, adjusted close: US-listed semiconductor companies."),
    # Decision 191(4.1): the industry ETFs of the Equity Lab's industry leg (SMH is above), through the same lab1_yahoo
    # download and writer; never Lab 1 tick boxes (the catalog lists MACRO_DEFAULT + MACRO_OPTIONAL only).
    Factor("xlk", "price", "XLK", "Technology (XLK)", "% return",
           "Technology Select Sector SPDR Fund, adjusted close: S&P 500 information technology stocks."),
    Factor("xlf", "price", "XLF", "Financials (XLF)", "% return",
           "Financial Select Sector SPDR Fund, adjusted close: S&P 500 financial stocks."),
    Factor("xlv", "price", "XLV", "Health care (XLV)", "% return",
           "Health Care Select Sector SPDR Fund, adjusted close: S&P 500 health care stocks."),
    Factor("xly", "price", "XLY", "Consumer discretionary (XLY)", "% return",
           "Consumer Discretionary Select Sector SPDR Fund, adjusted close: S&P 500 consumer discretionary stocks."),
    Factor("xlp", "price", "XLP", "Consumer staples (XLP)", "% return",
           "Consumer Staples Select Sector SPDR Fund, adjusted close: S&P 500 consumer staples stocks."),
    Factor("xle", "price", "XLE", "Energy (XLE)", "% return",
           "Energy Select Sector SPDR Fund, adjusted close: S&P 500 energy stocks."),
    Factor("xli", "price", "XLI", "Industrials (XLI)", "% return",
           "Industrial Select Sector SPDR Fund, adjusted close: S&P 500 industrial stocks."),
    Factor("xlb", "price", "XLB", "Materials (XLB)", "% return",
           "Materials Select Sector SPDR Fund, adjusted close: S&P 500 materials stocks."),
    Factor("xlu", "price", "XLU", "Utilities (XLU)", "% return",
           "Utilities Select Sector SPDR Fund, adjusted close: S&P 500 utility stocks."),
    Factor("xlre", "price", "XLRE", "Real estate (XLRE)", "% return",
           "Real Estate Select Sector SPDR Fund, adjusted close: S&P 500 real estate stocks (first close 2015)."),
    Factor("xlc", "price", "XLC", "Communication services (XLC)", "% return",
           "Communication Services Select Sector SPDR Fund, adjusted close: S&P 500 communication services stocks "
           "(first close 2018)."),
    Factor("igv", "price", "IGV", "Software (IGV)", "% return",
           "iShares Expanded Tech-Software Sector ETF, adjusted close: US software companies."),
    Factor("dfii10", "fred", "DFII10", "10-year real yield (TIPS)", "bp change",
           "10-year Treasury Inflation-Protected Securities yield, daily change in basis points.",
           scale=100),
    Factor("t10yie", "fred", "T10YIE", "10-year breakeven inflation", "bp change",
           "10-year nominal minus 10-year TIPS yield, daily change in basis points.", scale=100),
    Factor("dgs2", "fred", "DGS2", "2-year Treasury yield", "bp change",
           "2-year constant-maturity Treasury yield, daily change in basis points.", scale=100),
    Factor("dgs10", "fred", "DGS10", "10-year Treasury yield", "bp change",
           "10-year constant-maturity Treasury yield, daily change in basis points.", scale=100),
    Factor("vixcls", "fred", "VIXCLS", "VIX", "point change",
           "CBOE Volatility Index close, daily change in index points.", scale=1),
    Factor("dtb3", "riskfree", "DTB3", "3-month T-bill (risk-free)", "% discount rate",
           "3-month Treasury bill secondary-market rate, discount basis. Converted to a "
           "per-period return by the Section 5 rules when used."),
]}

# Decision 81(5): offered by the regression lab for synthetic series only (never in the factor catalog); its values
# come from the series' own stored market path, not from a file under data/factors/.
SYNTHETIC_MARKET = Factor("synmkt", "price", "synthetic", "Synthetic market (this series' simulated driver)",
                          "% return", "The market path stored in the synthetic series file (module D, decision 81(5)); "
                          "known truth for the series' beta. Not real data.")
FACTORS[SYNTHETIC_MARKET.id] = SYNTHETIC_MARKET

# Decision 156(1): the headline 12-futures TSMOM factor (decision 155(1)) as a Lab 1 regressor. It is an excess return
# (futures need no funding), so it is never reduced by the T-bill. Lab boundary (113(3)(a)(6)): Lab 1 reads Lab 3's
# stored tsmom.json through cta_trend.headline() only, never the futures family files; the shared return panel's
# exception (113(3)(a)(4)).
TSMOM = Factor("tsmom", "trend", "TSMOM", "Trend (12-futures TSMOM)", "% return",
               "The headline 12-futures time-series momentum factor (Moskowitz-Ooi-Pedersen construction, the four "
               "sectors weighted equally, decisions 154-155), from MacroLab's own futures store "
               "(data/futures/tsmom.json, built by import-futures). A futures excess return: no T-bill subtracted.")
FACTORS[TSMOM.id] = TSMOM
TSMOM_MISSING = "TSMOM factor not built on this machine: run `import-futures --rebuild-tsmom`"   # 156(6)
DIMSON_NOTE = ("CME settlements (CL 13:30 CT, Treasuries and FX 14:00 CT, ES about 15:00 CT) and fund NAVs (16:00 ET) "
               "are not simultaneous, so the Dimson lag applies to TSMOM as to every other regressor (decision 156(3))")


# Decision 158(2): AQR's TSMOM (monthly only), an extra Lab 1 regressor; a long/short excess return (no T-bill).
AQR_TSMOM = Factor("aqr_tsmom", "aqr", "AQR TSMOM", "Trend (AQR TSMOM)", "% return",
                   "AQR Capital Management's Time Series Momentum factor (Moskowitz-Ooi-Pedersen 2012; 12-month lookback, "
                   "1-month holding period, 58 instruments), monthly, imported by hand from AQR's workbook "
                   "(data/factors/aqr_tsmom.csv, git-ignored; personal analysis, not redistributed). A long/short excess "
                   "return: no T-bill subtracted. Published with a lag.")
FACTORS[AQR_TSMOM.id] = AQR_TSMOM
AQR_MISSING = "AQR TSMOM not imported on this machine: run `import-aqr-tsmom --from-dir sources/private/raw/aqr/`"
AQR_DAILY = "AQR TSMOM is monthly: switch to the Monthly view"


# Decision 164 (roadmap item 24): the Fama–French factors, from French's files (data/factors/ff*.csv, git-ignored).
# Each preset reads its own file: FF3 and Carhart 4 the 3-factor Mkt-RF, SMB and HML (their SMB from the B/M sort only),
# FF5 and FF5 + Mom the 5-factor ones (their SMB averages three sorts). Long/short excess returns: no T-bill subtracted.
FF_COLUMN = {"ff3_mktrf": ("ff3", "mkt_rf"), "ff3_smb": ("ff3", "smb"), "ff3_hml": ("ff3", "hml"),
             "ff5_mktrf": ("ff5", "mkt_rf"), "ff5_smb": ("ff5", "smb"), "ff5_hml": ("ff5", "hml"),
             "ff5_rmw": ("ff5", "rmw"), "ff5_cma": ("ff5", "cma"), "ff_mom": ("ffmom", "mom")}
FF_PLAIN = {"mkt_rf": "the US stock market's return over the one-month T-bill",
            "smb": "small minus big stocks", "hml": "value (high book-to-market) minus growth",
            "rmw": "profitable minus unprofitable", "cma": "conservative minus aggressive investment",
            "mom": "past 12-month winners minus losers, skipping the latest month"}
for _fid, _name in [("ff3_mktrf", "Mkt-RF (FF 3-factor file)"), ("ff3_smb", "SMB (FF 3-factor)"),
                    ("ff3_hml", "HML (FF 3-factor)"), ("ff5_mktrf", "Mkt-RF (FF 5-factor file)"),
                    ("ff5_smb", "SMB (FF 5-factor)"), ("ff5_hml", "HML (FF 5-factor)"), ("ff5_rmw", "RMW (FF 5-factor)"),
                    ("ff5_cma", "CMA (FF 5-factor)"), ("ff_mom", "Mom (Fama–French momentum)")]:
    FACTORS[_fid] = Factor(_fid, "ff", FF_COLUMN[_fid][0], _name, "% return",
                           f"Kenneth R. French's Data Library ({FF_COLUMN[_fid][0]} file): {FF_PLAIN[FF_COLUMN[_fid][1]]}. "
                           "A long/short excess return: no T-bill subtracted. Published with a lag; revised by CRSP.")
FF_IDS = list(FF_COLUMN)


# Decision 186(3): the ETF factor proxies, daily only and current (Yahoo adjusted closes). Market = SPY − the risk-free
# rate (the existing `spy` price factor); every other factor a long-short spread of two ETFs' daily total returns over
# the series' own interval, with no T-bill subtracted. Long-only ETF spreads, not Fama–French long-short factors.
ETF_LEGS = {"etf_size": ("iwm", "spy"), "etf_value": ("iwd", "iwf"), "etf_mom": ("mtum", "spy"),
            "etf_quality": ("qual", "spy"), "etf_lowvol": ("usmv", "spy"), "etf_semis": ("smh", "spy")}
ETF_PLAIN = {"etf_size": ("Size (IWM − SPY)", "small caps minus the S&P 500: Russell 2000 (IWM) minus SPY"),
             "etf_value": ("Value (IWD − IWF)", "large-cap value minus large-cap growth: IWD minus IWF"),
             "etf_mom": ("Momentum (MTUM − SPY)", "the MSCI USA Momentum tilt minus the S&P 500: MTUM minus SPY"),
             "etf_quality": ("Quality (QUAL − SPY)", "the MSCI USA Quality tilt minus the S&P 500: QUAL minus SPY"),
             "etf_lowvol": ("Low volatility (USMV − SPY)", "the MSCI USA Minimum Volatility tilt minus the S&P 500: USMV minus SPY"),
             "etf_semis": ("Semiconductors (SMH − SPY)", "semiconductor stocks minus the S&P 500: SMH minus SPY")}
for _fid, (_name, _what) in ETF_PLAIN.items():
    FACTORS[_fid] = Factor(_fid, "etf", "-".join(f.upper() for f in ETF_LEGS[_fid]), _name, "% return",
                           f"{_what}, daily total returns (Yahoo adjusted closes), no T-bill subtracted. A long-only ETF "
                           "spread, not a Fama–French long-short factor; QUAL, USMV and MTUM overlap the market and each "
                           "other, so expect high variance inflation factors.")
ETF_IDS = list(ETF_LEGS)
ETF_DAILY = "The ETF factor proxies are daily only: switch to the Daily view"
ETF_MISSING = "ETF factor proxies not downloaded on this machine: run `update --source lab1_yahoo`"


# Decision 191(4.1): the Equity Lab's industry leg, "<ETF> − SPY", an ETF spread (no T-bill subtracted), one per stock;
# the stated exception to "one factor set": it joins a Fama–French preset or the ETF preset when the stock carries one.
INDUSTRY_ETFS = ("xlk", "xlf", "xlv", "xly", "xlp", "xle", "xli", "xlb", "xlu", "xlre", "xlc", "smh", "igv")
INDUSTRY_LEGS = {f"ind_{e}": (e, "spy") for e in INDUSTRY_ETFS}
for _fid, (_a, _b) in INDUSTRY_LEGS.items():
    FACTORS[_fid] = Factor(_fid, "industry", f"{_a.upper()}-SPY", f"Industry ({_a.upper()} − SPY)", "% return",
                           f"{FACTORS[_a].name.split(' (')[0]} minus the S&P 500: {_a.upper()} minus SPY, daily total "
                           "returns (Yahoo adjusted closes), no T-bill subtracted; an ETF spread (decision 191(4.1)).")
INDUSTRY_IDS = list(INDUSTRY_LEGS)
INDUSTRY_MISSING = "Industry ETF {t} not downloaded on this machine: run `update --source lab1_yahoo`"


# Decision 193(3): every factor's "Built as" line, the hover card's third line, written here once (one source; the card
# never holds a second text). Text only: no id, unit, date or number of the catalog changes.
_PRICE_BUILT = ("the daily simple return of Yahoo's adjusted close (distributions reinvested); as a regressor on its own, "
                "minus the per-period 3-month T-bill (DTB3, Section 5); as a leg of an ETF spread, no T-bill subtracted")


def _built(f: Factor) -> str:
    if f.id == SYNTHETIC_MARKET.id:
        return "the series' own stored market path, one value per date (not real data)"
    if f.kind == "price":
        return _PRICE_BUILT
    if f.id == "vixcls":
        return ("the daily change of Cboe's VIX close (VIX_History.csv), in index points, placed on SPY's trading days; "
                "Cboe's rows on days SPY did not trade are dropped")
    if f.kind == "fred":
        return (f"the daily change of the H.15 series {f.source_id} (FRED's CSV), in basis points, placed on SPY's trading "
                "days; a carried-forward day and the day after it are left out of regressions (Section 4.2)")
    if f.kind == "riskfree":
        return ("the discount rate converted to a bond-equivalent yield, then to a per-period return, (1 + y)^(1/P) − 1 "
                "(Section 5)")
    if f.kind == "trend":
        return ("daily: compounded over the fund's own interval (a fund date with no factor row left out); monthly: "
                "compounded over calendar months; no T-bill subtracted")
    if f.kind == "aqr":
        return "monthly, matched by calendar month; months after AQR's last month left out; no T-bill subtracted"
    if f.kind == "ff":
        return ("French's percent returns divided by 100; daily: compounded over the series' own interval; monthly: by "
                "calendar month; no T-bill subtracted")
    if f.kind in ("etf", "industry"):
        a, b = (ETF_LEGS.get(f.id) or INDUSTRY_LEGS[f.id])
        return (f"{a.upper()} − {b.upper()}: {a.upper()}'s daily total return minus {b.upper()}'s over the series' own "
                "interval (Yahoo adjusted closes); no T-bill subtracted")
    return ""


for _fid, _f in list(FACTORS.items()):
    if not _f.built:
        FACTORS[_fid] = _replace(_f, built=_built(_f))
for _name in ("SYNTHETIC_MARKET", "TSMOM", "AQR_TSMOM"):
    globals()[_name] = FACTORS[globals()[_name].id]


def industry_id(etf: str | None) -> str | None:
    """The industry leg's factor id for an ETF ticker or id ("XLK", "xlk" -> "ind_xlk"); None for none or unknown."""
    if not etf:
        return None
    fid = f"ind_{str(etf).strip().lower()}"
    return fid if fid in INDUSTRY_LEGS else None


def etf_available(factors_dir: Path | None = None) -> bool:
    """186(3): every leg's file is stored (IWM, IWD, IWF, QUAL, USMV, SMH, MTUM, SPY; built by `lab1_yahoo`)."""
    from .series import FACTORS_DIR as _fd
    legs = {leg for pair in ETF_LEGS.values() for leg in pair}
    return all(factor_path(leg, factors_dir or _fd).exists() for leg in legs)


def load_aqr() -> pd.Series | None:
    """158(2): AQR's headline TSMOM by calendar month (a monthly PeriodIndex), or None when not imported here."""
    from . import aqr_tsmom
    df = aqr_tsmom.load()
    return None if df is None else df["TSMOM"]


def load_tsmom(base: Path | None = None) -> pd.Series | None:
    """156(1): the headline TSMOM daily returns, through Lab 3's loader; None when not built on this machine."""
    from . import cta_trend
    return cta_trend.headline(base)


def align_trend_daily(r: pd.Series, fund_dates, first_start=None) -> tuple[np.ndarray, np.ndarray]:
    """156(4), daily: the factor compounded over exactly the fund's own interval (previous fund date, this date],
    ∏(1 + r) − 1 over the factor's own days in it. NaN when the interval starts before the factor's first date (missing
    history, before 2001-09-20) or when the fund date has no factor row (never filled; the second array marks these)."""
    fund_dates = pd.DatetimeIndex(fund_dates)
    r = r.dropna()
    wealth = (1.0 + r).cumprod()
    starts = _interval_starts(fund_dates, r.index, first_start)
    end = wealth.reindex(fund_dates).to_numpy(dtype=float)
    pos = wealth.index.searchsorted(starts, side="right") - 1                  # last factor day on or before the start
    first = wealth.index[0]
    start = np.array([wealth.iloc[p] if (p >= 0 and pd.notna(s) and s >= first) else np.nan
                      for p, s in zip(pos, starts)], dtype=float)
    unmatched = np.isnan(end) & (fund_dates >= first)
    return end / start - 1.0, unmatched


def monthly_trend_returns(r: pd.Series, as_of) -> pd.DataFrame:
    """156(4), monthly: the daily factor compounded to calendar months over its own days; the current month and a first
    month that starts after its first equity-market business day (2001-09; decision 160(1)) are incomplete."""
    from . import futures_calendar as fc
    r = r.dropna()
    out = monthly_from_daily(r, as_of)
    d0 = r.index[0]
    first_day = pd.Timestamp(fc.first_business_day(d0.year, d0.month))
    if d0 > first_day:
        out.iloc[0, out.columns.get_loc("complete")] = False
    return out


PRICE_FACTORS = [f for f in FACTORS.values() if f.kind == "price" and f.id != SYNTHETIC_MARKET.id]
FRED_FACTORS = [f for f in FACTORS.values() if f.kind == "fred"]


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------

def factor_path(factor_id: str, factors_dir: Path = FACTORS_DIR) -> Path:
    return Path(factors_dir) / f"{factor_id}.csv"


def write_price_factor(factor: Factor, closes: pd.Series, factors_dir: Path = FACTORS_DIR) -> Path:
    df = pd.DataFrame({"adj_close": closes, "return": closes / closes.shift(1) - 1.0})
    return _write(df, factor.id, factors_dir)


def write_fred_factor(factor: Factor, on_calendar: pd.DataFrame, factors_dir: Path = FACTORS_DIR) -> Path:
    df = on_calendar.rename(columns={"level": factor.level_col, "change": factor.change_col})
    return _write(df[[factor.level_col, factor.change_col, "filled"]], factor.id, factors_dir)


def write_dtb3(levels: pd.Series, factors_dir: Path = FACTORS_DIR) -> Path:
    df = pd.DataFrame({"discount_pct": levels.dropna()})
    return _write(df, "dtb3", factors_dir)


def _write(df: pd.DataFrame, factor_id: str, factors_dir: Path) -> Path:
    path = factor_path(factor_id, factors_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    out = df.copy()
    out.index = pd.DatetimeIndex(out.index).strftime("%Y-%m-%d")
    out.index.name = "date"
    out.to_csv(path, float_format="%.10g", lineterminator="\n")
    return path


def load_factor(factor_id: str, factors_dir: Path = FACTORS_DIR) -> pd.DataFrame:
    df = pd.read_csv(factor_path(factor_id, factors_dir), parse_dates=["date"], index_col="date")
    if "filled" in df:
        df["filled"] = df["filled"].astype(int)
    return df


# ---------------------------------------------------------------------------
# Alignment to a fund's dates
# ---------------------------------------------------------------------------

def _interval_starts(fund_dates: pd.DatetimeIndex, calendar: pd.DatetimeIndex,
                     first_start=None) -> pd.DatetimeIndex:
    """For each fund return date t_i, the date its return is measured from.

    That is t_{i−1} for every row but the first. For the first row it is `first_start` when given:
    the fund's own previous date, i.e. the row before a window in the full series, so fund and factor
    cover exactly the same interval. Otherwise (the series' first return, whose previous close is not in
    the returns list) it is the last calendar date before t_0.
    """
    starts = list(fund_dates[:-1])
    if first_start is not None:
        first = pd.Timestamp(first_start)
    else:
        before = calendar[calendar < fund_dates[0]]
        first = before[-1] if len(before) else pd.NaT
    return pd.DatetimeIndex([first] + starts)


def align_price_factor(closes: pd.Series, fund_dates, first_start=None) -> pd.Series:
    """Factor return over exactly the same interval as each fund return.

    NaN when either end of the interval has no factor close (no filling for prices).
    `first_start`: the fund's own date before the first row, when known (see _interval_starts).
    """
    fund_dates = pd.DatetimeIndex(fund_dates)
    closes = closes.dropna()
    starts = _interval_starts(fund_dates, closes.index, first_start)
    end = closes.reindex(fund_dates).to_numpy()
    start = closes.reindex(starts).to_numpy()
    return pd.Series(end / start - 1.0, index=fund_dates, name="return")


def align_fred_factor(df: pd.DataFrame, factor: Factor, fund_dates, first_start=None) -> pd.DataFrame:
    """FRED change over the same interval as each fund return, with the exclusion flags.

    Columns: change (bp or points), filled, exclude.
    filled = 1 if the level at the end of the interval was carried forward (or the fund date is
    not a market day in the factor file). exclude = filled on this day OR on the previous row
    OR change unavailable — the rows the regression lab leaves out by default.
    """
    fund_dates = pd.DatetimeIndex(fund_dates)
    level = df[factor.level_col]
    starts = _interval_starts(fund_dates, df.index, first_start)
    end = level.reindex(fund_dates).to_numpy()
    start = level.reindex(starts).to_numpy()
    change = np.round((end - start) * factor.scale, 6)
    filled = df["filled"].reindex(fund_dates).fillna(1).astype(int)
    # The first row's start date is a market day before the fund's history; its fill flag counts too.
    start_filled = df["filled"].reindex(starts).fillna(1).astype(int).to_numpy()
    prev_filled = np.concatenate([[start_filled[0]], filled.to_numpy()[:-1]])
    exclude = (filled.to_numpy() == 1) | (prev_filled == 1) | np.isnan(change)
    return pd.DataFrame(
        {"change": change, "filled": filled.to_numpy(), "exclude": exclude.astype(int)},
        index=fund_dates,
    )


def exclusion_mask(filled) -> np.ndarray:
    """Rows to leave out: each filled day and the day after it (spec Section 4.2 gap rule)."""
    f = np.asarray(filled, dtype=int) == 1
    after = np.concatenate([[False], f[:-1]])
    return f | after


_RF_CACHE: dict[tuple, dict] = {}


class RiskFreeMissing(ValueError):
    """Decision 212: a date the stored 3-month T-bill (DTB3) does not cover; answered 400 in words, never 500."""


def risk_free_for(fund_dates, frequency: str, factors_dir: Path = FACTORS_DIR) -> np.ndarray:
    """Per-period risk-free returns for a fund's dates, by the Section 5 rules (in stats.py).

    Decision 212: each date's rate depends only on that date and the stored DTB3 file, so the rates already worked out
    are kept per file (its path, size and modification time) and frequency, and only new dates are aligned; a book of
    500 holdings no longer reloads and realigns the T-bill 500 times. The values are those `align_risk_free` gives."""
    path = Path(factors_dir) / "dtb3.csv"
    try:
        st = path.stat()
        key = (str(path.resolve()), st.st_size, st.st_mtime_ns, frequency)
    except OSError:
        key = None
    targets = [pd.Timestamp(d).date() for d in fund_dates]
    memo = _RF_CACHE.get(key) if key else None
    if memo is None:
        dtb3 = load_factor("dtb3", factors_dir)["discount_pct"]
        memo = {"dates": [d.date() for d in dtb3.index], "values": dtb3.to_numpy(), "rf": {}}
        if key:
            if len(_RF_CACHE) > 16:
                _RF_CACHE.clear()
            _RF_CACHE[key] = memo
    rf = memo["rf"]
    missing = sorted({t for t in targets if t not in rf})
    if missing:
        try:
            rf.update(zip(missing, stats.align_risk_free(memo["dates"], memo["values"], missing, frequency)))
        except ValueError as exc:
            raise RiskFreeMissing(f"The 3-month T-bill (DTB3) is not stored for these dates ({exc}); returns in excess "
                                  "of the T-bill need it. Choose a period inside the stored T-bill's history.") from None
    return np.array([rf[t] for t in targets], dtype=float)


# ---------------------------------------------------------------------------
# Monthly S&P 500
# ---------------------------------------------------------------------------

def monthly_from_daily(daily_returns: pd.Series, as_of) -> pd.DataFrame:
    """Compound daily returns into calendar-month returns: ∏(1 + r_d) − 1 within each month.

    Index: the last calendar day of each month. Columns: r, days, complete.
    The final month is complete only if `as_of` (the date the data was retrieved) is after
    that month's last calendar day; otherwise it is a month still in progress.
    """
    r = daily_returns.dropna()
    months = r.index.to_period("M")
    grouped = (1.0 + r).groupby(months)
    out = pd.DataFrame({"r": grouped.prod() - 1.0, "days": grouped.size()})
    out["complete"] = True
    last_period = out.index[-1]
    if pd.Timestamp(as_of).to_period("M") <= last_period:
        out.loc[last_period, "complete"] = False
    out.index = out.index.to_timestamp(how="end").normalize()
    out.index.name = "month_end"
    return out


def align_monthly(monthly: pd.DataFrame, fund_dates) -> pd.Series:
    """Match monthly factor returns to a monthly fund series by calendar month (NaN if missing
    or if the factor month is incomplete)."""
    by_month = monthly[monthly["complete"]]["r"]
    by_month.index = by_month.index.to_period("M")
    periods = pd.DatetimeIndex(fund_dates).to_period("M")
    return pd.Series(by_month.reindex(periods).to_numpy(), index=pd.DatetimeIndex(fund_dates), name="r")


# ---------------------------------------------------------------------------
# Factor panel for the regression lab (Milestone 5, build spec Section 9 decisions 2, 5 and 13)
# ---------------------------------------------------------------------------

def monthly_price_returns(closes: pd.Series, as_of) -> pd.DataFrame:
    """Calendar-month returns compounded from daily closes (as SPY's monthly file is built), with the
    first month marked incomplete when the history starts after that month's first trading day."""
    closes = closes.dropna()
    daily = closes / closes.shift(1) - 1.0
    out = monthly_from_daily(daily, as_of)
    first_return_month = daily.dropna().index[0].to_period("M")
    if closes.index[0].to_period("M") >= first_return_month:
        out.iloc[0, out.columns.get_loc("complete")] = False
    return out


def month_end_level(levels: pd.Series, month: pd.Period) -> float:
    """The last available level on or before the month's last day, within that month (NaN if none)."""
    end = month.to_timestamp(how="end").normalize()
    start = month.to_timestamp(how="start")
    window = levels[(levels.index >= start) & (levels.index <= end)].dropna()
    return float(window.iloc[-1]) if len(window) else float("nan")


def monthly_fred_changes(df: pd.DataFrame, factor: Factor, month_ends) -> np.ndarray:
    """Month-end level minus the previous month-end level, in bp (or VIX points), for each month end."""
    levels = df[factor.level_col]
    out = []
    for d in pd.DatetimeIndex(month_ends):
        m = d.to_period("M")
        out.append((month_end_level(levels, m) - month_end_level(levels, m - 1)) * factor.scale)
    return np.round(np.array(out, dtype=float), 6)


def factor_panel(fund_dates, view: str, factor_ids: list[str], rf: np.ndarray, as_of,
                 factors_dir: Path = FACTORS_DIR, first_start=None, extra: dict | None = None) -> dict:
    """Per-period factor values on the fund's own dates, for the regression lab.

    Price factors enter as excess returns over the same per-period T-bill as the fund (decision 2);
    FRED factors as changes in bp (VIX in points). Daily: each value covers exactly the fund's own
    interval. Monthly: price factors compounded into complete calendar months, FRED factors as month-end
    level changes. `first_start` (daily): the fund's own date before the first row, so the first row's
    interval is exactly the fund's. Returns {"values": {id: array}, "gap": {id: bool array}} where gap marks the daily
    FRED gap rule (a filled day and the day after it; decision 5). NaN marks missing factor history.
    """
    fund_dates = pd.DatetimeIndex(fund_dates)
    rf = np.asarray(rf, dtype=float)
    values, gap, unmatched = {}, {}, {}
    for fid in factor_ids:
        factor = FACTORS[fid]
        if factor.kind == "aqr":                                 # 158(2): monthly only, no T-bill, never spread onto days
            if view == "daily":
                raise ValueError(AQR_DAILY)
            s = (extra or {}).get(fid)
            if s is None:
                s = load_aqr()
            if s is None:
                raise ValueError(AQR_MISSING)
            periods = pd.DatetimeIndex(fund_dates).to_period("M")
            values[fid] = s.reindex(periods).to_numpy(dtype=float)
            unmatched[fid] = np.asarray(periods > s.dropna().index.max())       # fund months after AQR's last month
            gap[fid] = np.zeros(len(fund_dates), dtype=bool)
            continue
        if factor.kind == "ff":                                  # 164: no T-bill subtraction; never forward-filled
            from . import french
            family, col = FF_COLUMN[fid]
            if view == "daily":
                values[fid], unmatched[fid] = french.daily_values(f"{family}_daily", col, fund_dates, first_start,
                                                                  factors_dir)
            else:
                values[fid], unmatched[fid] = french.monthly_values(f"{family}_monthly", col, fund_dates, factors_dir)
            gap[fid] = np.zeros(len(fund_dates), dtype=bool)
            continue
        if factor.kind == "industry":                            # 191(4.1): the industry leg, <ETF> − SPY, no T-bill
            long_id, short_id = INDUSTRY_LEGS[fid]
            if view == "daily":
                ra = align_price_factor(load_factor(long_id, factors_dir)["adj_close"], fund_dates, first_start).to_numpy()
                rb = align_price_factor(load_factor(short_id, factors_dir)["adj_close"], fund_dates, first_start).to_numpy()
            else:
                ra = align_monthly(monthly_price_returns(load_factor(long_id, factors_dir)["adj_close"], as_of),
                                   fund_dates).to_numpy()
                rb = align_monthly(monthly_price_returns(load_factor(short_id, factors_dir)["adj_close"], as_of),
                                   fund_dates).to_numpy()
            values[fid] = ra - rb
            gap[fid] = np.zeros(len(fund_dates), dtype=bool)
            continue
        if factor.kind == "etf":                                 # 186(3): long leg minus short leg, no T-bill
            if view != "daily":
                raise ValueError(ETF_DAILY)
            long_id, short_id = ETF_LEGS[fid]
            ra = align_price_factor(load_factor(long_id, factors_dir)["adj_close"], fund_dates, first_start).to_numpy()
            rb = align_price_factor(load_factor(short_id, factors_dir)["adj_close"], fund_dates, first_start).to_numpy()
            values[fid] = ra - rb
            gap[fid] = np.zeros(len(fund_dates), dtype=bool)
            continue
        if factor.kind == "trend":                               # 156: no T-bill subtraction; own alignment
            r = (extra or {}).get(fid)
            if r is None:
                r = load_tsmom()
            if r is None:
                raise ValueError(TSMOM_MISSING)
            if view == "daily":
                values[fid], unmatched[fid] = align_trend_daily(r, fund_dates, first_start)
            else:
                values[fid] = align_monthly(monthly_trend_returns(r, as_of), fund_dates).to_numpy()
                unmatched[fid] = np.zeros(len(fund_dates), dtype=bool)
            gap[fid] = np.zeros(len(fund_dates), dtype=bool)
            continue
        df = (extra or {}).get(fid)
        if df is None:
            df = load_factor(fid, factors_dir)
        if factor.kind == "price":
            closes = df["adj_close"]
            if view == "daily" and extra and fid in extra:
                # the synthetic market is stored per date of the series itself: its return on each row, as is
                ret = df["return"].reindex(pd.DatetimeIndex(fund_dates)).to_numpy(dtype=float)
            elif view == "daily":
                ret = align_price_factor(closes, fund_dates, first_start).to_numpy()
            else:
                ret = align_monthly(monthly_price_returns(closes, as_of), fund_dates).to_numpy()
            values[fid] = ret - rf
            gap[fid] = np.zeros(len(fund_dates), dtype=bool)
        elif factor.kind == "fred":
            if view == "daily":
                aligned = align_fred_factor(df, factor, fund_dates, first_start)
                change = aligned["change"].to_numpy(dtype=float)
                values[fid] = change
                gap[fid] = (aligned["exclude"].to_numpy() == 1) & ~np.isnan(change)
            else:
                values[fid] = monthly_fred_changes(df, factor, fund_dates)
                gap[fid] = np.zeros(len(fund_dates), dtype=bool)
        else:
            raise ValueError(f"{fid} is not a regression factor")
    return {"values": values, "gap": gap, "unmatched": unmatched}
