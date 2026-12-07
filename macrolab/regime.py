"""Lab 3, L3-1: the regime monitor (decisions 113(3)(c), 114(2)(c); blueprint v1.1 §3 L3-1).

For each of the 12 families and DXY:
- realised volatility over a lookback of 1, 5, 21 or 63 days: the standard deviation of the daily returns (denominator
  L − 1), annualised × √252; the 1-day value is |r_t| × √252, labelled "1-day move (|return| × √252); not a volatility
  estimate" (decision 135(3));
- its percentile against the family's own history over a ranking span of 1, 3, 5 or 10 calendar years back from the
  reading's end date (decision 135(1)), or the full history: the share of the span's values (the same lookback, each
  window wholly inside the span) that are ≤ the reading's value;
- a family whose history does not cover the span is named and not ranked (134(4), 135(2)).
Default: 21-day ranked against 5 years.

Decision 134(4), custom windows (the ranking keeps its independence from the page window, 132(4)):
- the reading: the last L trading days ending at an as-of date (default each family's latest date), or a date range
  (From–To; L = the returns in it); a custom L must be at least 2;
- the ranking span H: the presets above (N calendar years since decision 135(1); before it N × 252 rolling values), or
  N days, months or years counted back in calendar time from the reading's end date (`c<N><d|m|y>`; months and years
  clamp to the month's last day: 31 Mar − 1 month = 28 or 29 Feb), or a date range, or the full history;
- the percentile is taken among every rolling L-day realised volatility whose window lies wholly inside H (the share of
  those values ≤ the reading's value);
- a warning, never blocking, when H / L < 20 (H counted in returns): overlapping windows carry roughly H / L independent
  observations; a family whose history does not cover H is named and not ranked; an H ending after the reading is
  labelled hindsight.

The matrix (decision 118(5)) covers the series the reader ticks (the 12 families and DXY; all by default), over the
page's window, frequency and exclusions (risk.window_panel); it needs no positions and ignores the book. Correlation, or
the covariance annualised (daily × 252, weekly × 52) in %² (returns in %), each series' annualised volatility (%) given
for the diagonal label; for covariance, the colour scale's maximum is the largest absolute off-diagonal value in view.
"""

from __future__ import annotations

import calendar as _cal
import datetime as dt
import math
import re
from pathlib import Path

import numpy as np
import pandas as pd

from . import futures_calendar as fc
from . import risk

LOOKBACKS = (1, 5, 21, 63)
RANKS = ("1y", "3y", "5y", "10y", "full")
DEFAULT_LOOKBACK, DEFAULT_RANK = 21, "5y"
YEAR = 252
ONE_DAY_NOTE = "1-day move (|return| × √252); not a volatility estimate"            # 135(3)
MATRIX_KINDS = ("corr", "cov")
SERIES = tuple(fc.ROOTS) + ("DXY",)
EMPTY_SELECTION = "No series selected: tick at least one (or “all”)."


PAIR_NOTE = ("All four numbers come from the matrix's own rows: the ticked series, the page's window, frequency and "
             "exclusions, rows aligned across every ticked series (a row missing in any is dropped). A series' volatility "
             "here can differ from its figure elsewhere on the page, which uses its own rows.")


def pair_block(r, cov, corr, keys, pair, p: int, shown) -> dict | None:
    """172(3): two ticked series' annualised volatilities, their correlation, ρσσ and the matrix's covariance cell, all
    from the matrix's own returns frame (unrounded; `cell` is the covariance as the matrix shows it)."""
    if not pair or len(pair) != 2 or pair[0] == pair[1] or any(x not in keys for x in pair):
        return None
    i, j = keys.index(pair[0]), keys.index(pair[1])
    c = cov.to_numpy()
    si, sj = math.sqrt(c[i, i]), math.sqrt(c[j, j])
    rho = float(corr.to_numpy()[i, j])
    return {"a": pair[0], "b": pair[1], "sigma_a": si, "sigma_b": sj, "rho": rho, "product": rho * si * sj,
            "cov": float(c[i, j]), "cell": float(shown[i][j]) if shown is not None else float(c[i, j]),
            "n": int(r.shape[0]), "annualisation": f"× {p}", "note": PAIR_NOTE}


def matrix_block(series: list[str], kind: str = "corr", window: int = risk.DEFAULT_WINDOW, freq: str = "daily",
                 exclude_cl: bool = True, ranges=None, base: Path | None = None, pair=None) -> tuple[dict, dict]:
    """The matrix of the chosen series (118(5)): correlation or annualised covariance in %²; with `pair` (two ticked
    series), the pair table of decision 172(3)."""
    if kind not in MATRIX_KINDS:
        raise ValueError("matrix must be corr or cov")
    bad = [k for k in series if k not in SERIES]
    if bad:
        raise ValueError(f"unknown series {', '.join(bad)} (the 12 families and DXY)")
    if not series:
        return {"kind": kind, "keys": [], "values": [], "vol_annual_pct": [], "empty": EMPTY_SELECTION}, {}
    panel, echo = risk.window_panel(list(series), window, freq, exclude_cl, ranges, base=base)
    r = panel.returns
    if panel.n <= 2 or r.shape[1] == 0:
        return {"kind": kind, "keys": [], "values": [], "vol_annual_pct": [], "empty": "Too few observations."}, echo
    p = risk.PERIODS[freq]
    cov = r.cov(ddof=1) * (100.0 ** 2) * p                       # %², annualised
    vol = np.sqrt(np.diag(cov.to_numpy()))
    m = (r.corr() if kind == "corr" else cov).round(12)
    out = {"kind": kind, "keys": list(m.columns), "values": m.to_numpy().tolist(), "vol_annual_pct": vol.tolist(),
           "annualisation": f"× {p} ({freq})", "n": panel.n}
    pb = pair_block(r, cov, r.corr(), list(m.columns), pair, p, cov.round(12).to_numpy().tolist())
    if pb is not None:
        pb["warnings"] = [w for w in (echo.get("warnings") or [])] if isinstance(echo, dict) else []
        out["pair"] = pb
    if kind == "cov":
        a = np.abs(cov.to_numpy())
        off = a[~np.eye(len(a), dtype=bool)]
        out["unit"] = "%² a year (returns in %)"
        out["scale_max"] = float(off.max()) if off.size and off.max() > 0 else 1.0
    else:
        out["unit"] = ""
        out["scale_max"] = 1.0
    return out, echo


def realised(r: pd.Series, lookback: int) -> pd.Series:
    """Annualised realised volatility over the lookback (NaN returns dropped first)."""
    r = r.dropna()
    if lookback == 1:
        return r.abs() * math.sqrt(YEAR)
    return r.rolling(lookback).std(ddof=1).dropna() * math.sqrt(YEAR)


# ---------------------------------------------------------------------------
# Decision 134(4): custom reading and ranking windows
# ---------------------------------------------------------------------------

SPAN = re.compile(r"^c(\d{1,5})([dmy])$")
UNIT_WORD = {"d": "day", "m": "month", "y": "year"}
COARSE = 20
WARN = "Only about {k} independent {L}-day windows in the ranking span: the percentile is coarse"
SHORT = "{code}: not enough history for this ranking span (history starts {start})"
HINDSIGHT = "the ranking span includes dates after the reading (hindsight ranking)"
TOO_FEW = "the reading needs at least 2 returns (realised volatility of fewer is not defined)"


def months_back(d: dt.date, months: int) -> dt.date:
    """d − months in calendar time, the day clamped to the target month's last day (31 Mar − 1 month = 28/29 Feb)."""
    y, m = divmod(d.year * 12 + (d.month - 1) - months, 12)
    return dt.date(y, m + 1, min(d.day, _cal.monthrange(y, m + 1)[1]))


def span_start(end: dt.date, n: int, unit: str) -> dt.date:
    """The calendar start of an N-day, -month or -year span ending at `end`."""
    if unit == "d":
        return end - dt.timedelta(days=n)
    return months_back(end, n if unit == "m" else 12 * n)


def _date(x) -> dt.date | None:
    if x is None or x == "":
        return None
    if isinstance(x, dt.date):
        return x
    try:
        return dt.date.fromisoformat(str(x))
    except ValueError:
        raise ValueError(f"{x!r} is not a date (YYYY-MM-DD)") from None


def parse_rank(rank: str, hfrom=None, hto=None) -> dict:
    """The ranking span: {"kind": "preset"|"span"|"range"|"full", ...}."""
    if rank in RANKS and rank != "full":
        return {"kind": "preset", "rank": rank}
    if rank == "full":
        return {"kind": "full", "rank": rank}
    m = SPAN.match(rank or "")
    if m:
        n = int(m.group(1))
        if n < 1:
            raise ValueError("the ranking span must be at least 1")
        return {"kind": "span", "rank": rank, "n": n, "unit": m.group(2)}
    if rank == "range":
        a, b = _date(hfrom), _date(hto)
        if a is None:
            raise ValueError("a ranking date range needs a From date")
        if b is not None and b < a:
            raise ValueError("the ranking range's end is before its start")
        return {"kind": "range", "rank": rank, "start": a, "end": b}
    raise ValueError(f"rank window must be one of {RANKS}, c<N><d|m|y> or range")


def rank_text(rk: dict) -> str:
    if rk["kind"] == "preset":
        n = int(rk["rank"][:-1])
        return f"{n} year{'s' if n > 1 else ''}"
    if rk["kind"] == "full":
        return "the full history"
    if rk["kind"] == "span":
        return f"{rk['n']} {UNIT_WORD[rk['unit']]}{'s' if rk['n'] > 1 else ''} (calendar time)"
    return f"{rk['start'].isoformat()} to {rk['end'].isoformat() if rk['end'] else 'the latest date'}"


def rank_one(code: str, r: pd.Series, lookback: int, asof=None, rfrom=None, rto=None, rk: dict | None = None) -> dict:
    """One family's reading and percentile under 134(4)."""
    r = r.dropna()
    rk = rk or {"kind": "preset", "rank": DEFAULT_RANK}
    if rfrom is not None:                                         # a date-range reading
        rr = r[(r.index.date >= rfrom) & (r.index.date <= (rto or r.index[-1].date()))]
        if len(rr) < 2:
            first = r.index[0].date() if len(r) else None
            why = (f"history starts {first.isoformat()}; no reading in this range" if first and first > rfrom else TOO_FEW)
            return {"value": None, "percentile": None, "rank_obs": 0, "not_ranked": f"{code}: {why}"}
        L, end = len(rr), rr.index[-1]
    else:
        L = lookback
        rs = r[r.index.date <= asof] if asof is not None else r
        if rs.empty:
            return {"value": None, "percentile": None, "rank_obs": 0, "not_ranked": f"{code}: no data on or before {asof}"}
        end = rs.index[-1]
    vol_to_end = realised(r[r.index <= end], L)
    if vol_to_end.empty or vol_to_end.index[-1] != end:
        return {"value": None, "percentile": None, "rank_obs": 0,
                "not_ranked": f"{code}: fewer than {L} returns to {end.date().isoformat()}"}
    today = float(vol_to_end.iloc[-1])
    pos = r.index.get_loc(end)
    reading_start = r.index[max(0, pos - L + 1)].date().isoformat()
    base = {"value": today, "date": end.date().isoformat(), "reading_start": reading_start, "L": L}
    first = r.index[0].date()
    # 135(1): the presets are N calendar years, the same path as the custom spans.
    e = end.date()
    if rk["kind"] == "full":
        hs, he = first, e
    elif rk["kind"] in ("span", "preset"):
        n, unit = (rk["n"], rk["unit"]) if rk["kind"] == "span" else (int(rk["rank"][:-1]), "y")
        hs, he = span_start(e, n, unit), e
    else:
        hs, he = rk["start"], (rk["end"] or r.index[-1].date())
    if first > hs:
        return {**base, "percentile": None, "rank_obs": 0,
                "not_ranked": SHORT.format(code=code, start=first.isoformat())}
    vol = realised(r[r.index.date <= he], L)
    idx = r.index
    starts = pd.Series(idx, index=idx).shift(L - 1) if L > 1 else pd.Series(idx, index=idx)
    st = starts.reindex(vol.index)
    keep = (st.dt.date >= hs).to_numpy() & (vol.index.date <= he)
    win = vol[keep]
    if win.empty:
        return {**base, "percentile": None, "rank_obs": 0, "not_ranked": f"{code}: no {L}-day window inside the ranking span"}
    pct = float((win.to_numpy() <= today).mean())
    out = {**base, "percentile": pct, "rank_obs": int(len(win)), "rank_start": hs.isoformat(),
           "rank_end": he.isoformat()}
    h_returns = int(((r.index.date >= hs) & (r.index.date <= he)).sum())
    if he > e:
        out["hindsight"] = HINDSIGHT
    k = h_returns / L
    if k < COARSE:
        out["warning"] = WARN.format(k=int(round(k)) if k >= 1 else f"{k:.1f}", L=L)
    return out


def monitor(lookback: int = DEFAULT_LOOKBACK, rank: str = DEFAULT_RANK, window: int = risk.DEFAULT_WINDOW,
            freq: str = "daily", exclude_cl: bool = True, ranges=None, base: Path | None = None,
            series: list[str] | None = None, matrix: str = "corr", asof=None, rfrom=None, rto=None,
            hfrom=None, hto=None, pair=None) -> dict:
    asof, rfrom, rto = _date(asof), _date(rfrom), _date(rto)
    if rfrom is None and rto is not None:
        raise ValueError("a reading date range needs a From date")
    if rfrom is not None and rto is not None and rto < rfrom:
        raise ValueError("the reading range's end is before its start")
    if rfrom is None and lookback not in LOOKBACKS and (not isinstance(lookback, int) or lookback < 2):
        raise ValueError(f"the reading must be one of {LOOKBACKS} days or at least 2 days: {TOO_FEW}")
    if rfrom is None and lookback > 20000:
        raise ValueError("the reading must be at most 20000 trading days")
    rk = parse_rank(rank, hfrom, hto)
    legacy = rfrom is None and asof is None and rk["kind"] == "preset" and lookback in LOOKBACKS
    chosen = list(SERIES) if series is None else list(series)
    keys = list(fc.ROOTS) + ["DXY"]
    raw = {k: s for k in keys if (s := risk.load_series(k, base)) is not None}
    cleaned, lines = risk.apply_exclusions(raw, exclude_cl, ranges or [])
    vols = []
    for k in keys:
        if k not in cleaned:
            vols.append({"key": k, "imported": False})
            continue
        vols.append({"key": k, "imported": True, **rank_one(k, cleaned[k], lookback, asof, rfrom, rto, rk)})
    # 134(4): a warning or the hindsight label common to every ranked family is said once in the header.
    ranked = [v for v in vols if v.get("imported") and v.get("percentile") is not None]
    common = []
    for fld in ("warning", "hindsight"):
        texts = {v.get(fld) for v in ranked}
        if ranked and len(texts) == 1 and None not in texts:
            common.append(texts.pop())
            for v in ranked:
                v.pop(fld, None)
    mat, echo = matrix_block(chosen, matrix, window, freq, exclude_cl, ranges, base, pair)
    corr = {"keys": mat["keys"], "matrix": mat["values"]} if matrix == "corr" else \
        {"keys": mat["keys"], "matrix": matrix_block(chosen, "corr", window, freq, exclude_cl, ranges, base)[0]["values"]}
    reading = ({"kind": "range", "start": rfrom.isoformat(), "end": rto.isoformat() if rto else None} if rfrom else
               {"kind": "days", "days": lookback, "asof": asof.isoformat() if asof else None})
    return {"lookback": lookback, "rank": rank, "defaults": {"lookback": DEFAULT_LOOKBACK, "rank": DEFAULT_RANK},
            "reading": reading, "ranking": {**{k: (v.isoformat() if isinstance(v, dt.date) else v) for k, v in rk.items()},
                                            "text": rank_text(rk)},
            "is_default": legacy and lookback == DEFAULT_LOOKBACK and rank == DEFAULT_RANK, "header_notes": common,
            "volatility": vols, "notes": [ONE_DAY_NOTE] if lookback == 1 and rfrom is None else [], "exclusions": lines,
            "series": chosen, "matrix": mat, "correlation": corr, "settings": echo}
