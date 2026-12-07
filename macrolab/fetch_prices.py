"""Daily prices from Yahoo Finance via yfinance (spec Section 4.2).

We use the *adjusted* close: splits and distributions are folded into the price, so the
day-to-day change is a total return. For a mutual fund that is the NAV with distributions
reinvested; for an ETF it is the market price (which can differ slightly from NAV).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd


class FetchError(RuntimeError):
    """A download failed or returned nothing usable. The CLI stops on this."""


@dataclass
class PriceHistory:
    ticker: str
    closes: pd.Series          # adjusted closes, index = pandas Timestamps (dates, no time zone)
    currency: str | None       # as reported by Yahoo
    long_name: str | None      # as reported by Yahoo
    instrument_type: str | None  # Yahoo's label, e.g. "MUTUALFUND" or "ETF"


def download(ticker: str) -> PriceHistory:
    """Full adjusted-close history for one ticker. Raises FetchError if nothing comes back."""
    import yfinance as yf  # imported here so tests that never download don't need the network stack

    t = yf.Ticker(ticker)
    try:
        df = t.history(period="max", interval="1d", auto_adjust=True, actions=False, raise_errors=True)
    except Exception as exc:  # yfinance raises many different types; all mean the same thing here
        raise FetchError(f"Yahoo Finance returned an error for {ticker}: {exc}") from exc
    if df is None or df.empty or "Close" not in df:
        raise FetchError(
            f"No price history for {ticker}. Either the ticker does not exist on Yahoo Finance "
            f"or Yahoo could not be reached."
        )
    meta: dict[str, Any] = getattr(t, "history_metadata", None) or {}
    return PriceHistory(
        ticker=ticker,
        closes=drop_in_progress_day(clean_closes(df["Close"])),
        currency=meta.get("currency"),
        long_name=meta.get("longName"),
        instrument_type=meta.get("instrumentType"),
    )


def clean_closes(close: pd.Series) -> pd.Series:
    """Strip time zones and times from the index, drop empty rows, and check what is left."""
    s = pd.Series(close, dtype=float).copy()
    idx = pd.DatetimeIndex(s.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    s.index = idx.normalize()
    s = s.dropna()
    if s.index.has_duplicates:
        dups = s.index[s.index.duplicated()].strftime("%Y-%m-%d").tolist()
        raise FetchError(f"duplicate price dates: {dups[:5]}")
    s = s.sort_index()
    if (s <= 0).any():
        bad = s[s <= 0].index.strftime("%Y-%m-%d").tolist()
        raise FetchError(f"non-positive prices on {bad[:5]}")
    s.name = "adj_close"
    return s


MARKET_TZ = "America/New_York"
# 4:00 p.m. close plus 15 minutes for closing prices (and the closing auction) to settle on Yahoo.
FINAL_CLOSE_AFTER = (16, 15)


def drop_in_progress_day(closes: pd.Series, now: pd.Timestamp | None = None) -> pd.Series:
    """Drop today's row if it is fetched before 4:15 p.m. New York time (spec Section 4.2).

    During the trading day Yahoo reports a live price as today's 'close'; it is not a closing
    price and would be overwritten later. `now` is for tests; it defaults to the current time.
    """
    now = pd.Timestamp.now(tz=MARKET_TZ) if now is None else pd.Timestamp(now).tz_convert(MARKET_TZ)
    if closes.empty or closes.index[-1].date() != now.date():
        return closes
    if (now.hour, now.minute) >= FINAL_CLOSE_AFTER:
        return closes
    return closes.iloc[:-1]


def closes_to_returns(closes: pd.Series) -> pd.Series:
    """Simple daily returns r_t = P_t / P_{t−1} − 1. The first date has no return and is dropped."""
    r = closes / closes.shift(1) - 1.0
    r = r.iloc[1:]
    r.name = "r"
    return r
