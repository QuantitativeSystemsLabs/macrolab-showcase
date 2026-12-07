"""Lab 2: US Treasury history before the par-curve file (decision B4, approved by Anvith 2026-11-20).

FRED's daily "Market Yield on U.S. Treasury Securities at <n> Constant Maturity, Quoted on an Investment Basis"
(Board of Governors, H.15) is stored separately as data/curves/us_fred_cmt.csv and never mixed silently with the
Treasury par file. For each tenor it is checked against the par file on every date both hold from 1990-01-02; a
tenor is spliced (FRED used only before the par file's first value for that tenor) only if no more than 1% of the
matched dates differ by more than 1 bp. The long-history charts and the history API label the FRED part
"FRED H.15 constant maturity (before 1990)" and mark the splice date.

    python -m macrolab.cli fetch-us-cmt [--from-dir <folder>]
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .curves import CURVES_DIR, CurveError, download, load_curve
from .fetch_fred import parse_csv
from . import net
from .series import utc_now_iso

SERIES = {"DGS3MO": "3M", "DGS6MO": "6M", "DGS1": "1Y", "DGS2": "2Y", "DGS3": "3Y", "DGS5": "5Y", "DGS7": "7Y",
          "DGS10": "10Y", "DGS20": "20Y", "DGS30": "30Y"}
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}"
OVERLAP_FROM = "1990-01-02"
MAX_SHARE_OVER_1BP = 0.01
LABEL = "FRED H.15 constant maturity (before 1990)"
FILE = "us_fred_cmt"


def overlap(par: pd.Series, cmt: pd.Series, start: str = OVERLAP_FROM) -> dict[str, Any]:
    """Compare the two on every date both hold from `start`: count, largest |diff| (bp), share equal at 2 decimals,
    share differing by more than 1 bp, and whether the tenor may be spliced."""
    a, b = par.dropna(), cmt.dropna()
    a, b = a[a.index >= pd.Timestamp(start)], b[b.index >= pd.Timestamp(start)]
    common = a.index.intersection(b.index)
    if not len(common):
        return {"matched_dates": 0, "max_abs_diff_bp": None, "share_exact_2dp": None, "share_over_1bp": None,
                "splice": False, "reason": "no matched dates"}
    x, y = a.loc[common].to_numpy(), b.loc[common].to_numpy()
    diff_bp = np.abs(x - y) * 100
    over = float(np.mean(diff_bp > 1 + 1e-9))
    exact = float(np.mean(np.round(x, 2) == np.round(y, 2)))
    ok = over <= MAX_SHARE_OVER_1BP
    return {"matched_dates": int(len(common)), "max_abs_diff_bp": round(float(diff_bp.max()), 6),
            "share_exact_2dp": round(exact, 6), "share_over_1bp": round(over, 6), "splice": ok,
            "first_matched": common[0].strftime("%Y-%m-%d"), "last_matched": common[-1].strftime("%Y-%m-%d"),
            "reason": "passes the 1 bp / 1% rule" if ok else "more than 1% of matched dates differ by more than 1 bp"}


def fetch(from_dir: Path | None = None, curves_dir: Path = CURVES_DIR) -> Path:
    with tempfile.TemporaryDirectory(prefix="macrolab_cmt_") as tmp:
        folder = Path(from_dir) if from_dir else Path(tmp)
        cols = {}
        for sid, label in SERIES.items():
            path = folder / f"{sid}.csv"
            if from_dir is None:
                download(FRED_URL.format(sid=sid), path)
            elif not path.exists():
                raise CurveError(f"{path} not found in --from-dir")
            cols[label] = parse_csv(path.read_text(encoding="utf-8"), sid)
    df = pd.DataFrame(cols)
    df = df.dropna(how="all")
    df.index.name = "date"
    par, _ = load_curve("us", curves_dir)
    checks = {label: overlap(par[label], df[label]) for label in SERIES.values()}
    for label, c in checks.items():
        c["par_first_date"] = par[label].first_valid_index().strftime("%Y-%m-%d")
        c["fred_first_date"] = df[label].first_valid_index().strftime("%Y-%m-%d")
    out = df.copy()
    out.index = out.index.strftime("%Y-%m-%d")
    path = Path(curves_dir) / f"{FILE}.csv"
    out.to_csv(path, float_format="%.10g", lineterminator="\n")
    meta = {
        "label": LABEL,
        "source": "Board of Governors of the Federal Reserve System (H.15), via FRED: " + ", ".join(SERIES),
        "series_title_as_stated": "Market Yield on U.S. Treasury Securities at <n> Constant Maturity, Quoted on an "
                                  "Investment Basis",
        "units": "percent, not seasonally adjusted, daily (FRED)",
        "fred_notes_as_stated": "For further information regarding treasury constant maturity data, please refer to "
                                "the H.15 Statistical Release notes and the Treasury Yield Curve Methodology.",
        "splice_rule": "FRED values are used only before the par file's first value for each tenor, and only for "
                       "tenors where at most 1% of matched dates from 1990-01-02 differ by more than 1 bp.",
        "series": SERIES, "overlap": checks, "retrieved_utc": utc_now_iso(),
        "fetched_from": net.fetched_from_label(from_dir),
    }
    (Path(curves_dir) / f"{FILE}.meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return path


def load(curves_dir: Path = CURVES_DIR) -> tuple[pd.DataFrame, dict]:
    path = Path(curves_dir) / f"{FILE}.csv"
    if not path.exists():
        raise CurveError("no stored FRED constant-maturity history; run fetch-us-cmt")
    return (pd.read_csv(path, parse_dates=["date"], index_col="date"),
            json.loads((Path(curves_dir) / f"{FILE}.meta.json").read_text(encoding="utf-8")))


def spliced(label: str, par: pd.Series, curves_dir: Path = CURVES_DIR) -> tuple[pd.Series, dict | None]:
    """The par history of one tenor, preceded by the FRED values before its first par date when that tenor passed
    the overlap check. Returns (series, splice info or None)."""
    par = par.dropna()
    try:
        cmt, meta = load(curves_dir)
    except CurveError:
        return par, None
    check = meta["overlap"].get(label)
    if not check or not check["splice"] or label not in cmt.columns:
        return par, None
    first = par.index[0]
    before = cmt[label].dropna()
    before = before[before.index < first]
    if before.empty:
        return par, None
    info = {"label": LABEL, "splice_date": first.strftime("%Y-%m-%d"),
            "fred_from": before.index[0].strftime("%Y-%m-%d"), "fred_to": before.index[-1].strftime("%Y-%m-%d"),
            "overlap": check}
    return pd.concat([before, par]), info
