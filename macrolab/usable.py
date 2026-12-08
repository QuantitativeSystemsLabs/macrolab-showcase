"""Decision 197, Part 3: one list of every series a Lab can use, built-in or imported.

    series(lab=None)   every usable series: {key, name, type, frequency, first, last, source, labs}

`source` is "built-in" (Manager Attribution's funds and benchmarks), "synthetic" (module D), "futures" (Portfolio Risk's
12 families and DXY), "equity" (the Equity Lab's stocks) or "import" (the Import data page). `labs` names where the series
can be used: "manager" (Manager Attribution), "risk" (Portfolio Risk), "equity" (the Equity Lab). With `lab`, only the
series that Lab can use.

Manager Attribution's list (`manager_rows`) and Portfolio Risk's instrument choices (`exposure.instruments`) read it; the
Portfolio Construction Lab and Lab 5 will. Built-in series are listed by their own code, unchanged.
"""

from __future__ import annotations

import functools
import json
from pathlib import Path
from typing import Any

from . import imports
from . import series as sr

LABS = {"manager": "Manager Attribution", "risk": "Portfolio Risk", "equity": "Equity Lab",
        "portfolio": "Portfolio Construction"}


@functools.lru_cache(maxsize=64)
def _futures_span(key: str, mtime: float) -> tuple[str | None, str | None]:
    from . import risk
    s = risk.load_series(key)
    if s is None or s.empty:
        return None, None
    return f"{s.index[0]:%Y-%m-%d}", f"{s.index[-1]:%Y-%m-%d}"


def _futures() -> list[dict]:
    from . import futures_calendar as fc
    from . import risk
    out = []
    for key in list(fc.ROOTS) + ["DXY"]:
        p = Path(risk.FUTURES_DIR) / f"{key}.json"
        if not p.exists():
            continue
        first, last = _futures_span(key, p.stat().st_mtime)
        out.append({"key": key, "name": key if key != "DXY" else "DXY (US Dollar Index)",
                    "type": "futures" if key != "DXY" else "index", "frequency": "daily", "first": first,
                    "last": last, "source": "futures", "labs": ["risk"]})
    return out


def _equities() -> list[dict]:
    out = []
    for p in sorted(Path(sr.EQUITIES_DIR).glob(f"{sr.EQUITY_PREFIX}*.json")):
        try:
            s = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            continue
        rets = s.get("returns") or []
        if not rets:
            continue
        out.append({"key": p.stem, "name": s.get("name") or p.stem, "type": "stock", "frequency": "daily",
                    "first": rets[0]["date"], "last": rets[-1]["date"], "source": "equity", "labs": ["equity", "risk"]})
    return out


def _lab1(synthetic: bool) -> list[dict]:
    from . import tearsheet as ts
    out = []
    for r in ts.series_list(synthetic=synthetic):
        kind = "synthetic" if synthetic else ("index" if r["vehicle"] == "index" else
                                              "etf" if r.get("group") == "benchmark" else "manager")
        # 202(4): the benchmark ETFs and the daily funds are Portfolio Risk holdings too (usd rows)
        risk_ok = not synthetic and r["frequency"] == "daily" and kind in ("etf", "manager")
        out.append({"key": r["slug"], "name": r["name"], "type": kind, "frequency": r["frequency"],
                    "first": r["first_date"], "last": r["last_date"], "source": "synthetic" if synthetic else "built-in",
                    "labs": ["manager", "risk"] if risk_ok else ["manager"]})
    return out


def _imports() -> list[dict]:
    labs = {"Manager Attribution": "manager", "Portfolio Risk": "risk", "Equity Lab": "equity"}
    out = []
    for rec in imports.records():
        s = imports.summary(rec)
        out.append({"key": rec["slug"], "name": rec["name"], "type": rec["type"], "frequency": rec["frequency"],
                    "first": s["first"], "last": s["last"], "source": "import",
                    "labs": [labs[x] for x in s["used_in"]]})
    return out


def _portfolios() -> list[dict]:
    """203(5)(2): saved portfolios (source "portfolio"): Manager Attribution, the Portfolio Construction Lab, and
    Portfolio Risk for a daily one."""
    from . import portfolio
    out = []
    for s in portfolio.saved():
        labs = ["manager", "portfolio"] + (["risk"] if s["frequency"] == "daily" else [])
        out.append({"key": s["slug"], "name": s["name"], "type": "portfolio", "frequency": s["frequency"],
                    "first": s["first"], "last": s["last"], "source": "portfolio", "labs": labs})
    return out


def series(lab: str | None = None) -> list[dict[str, Any]]:
    """Every usable series, or (with `lab`) those that Lab can use."""
    if lab is not None and lab not in LABS:
        raise ValueError(f"lab must be one of {', '.join(LABS)}")
    out: list[dict] = []
    if lab in (None, "manager", "risk"):
        out += _lab1(False) + (_lab1(True) if lab != "risk" else [])
    if lab in (None, "risk"):
        out += _futures()
    if lab in (None, "equity", "risk"):
        out += _equities()                                    # 198(2)(1): Equity Lab stocks are Portfolio Risk holdings
    out += _imports()
    out += _portfolios()
    return [x for x in out if lab is None or lab in x["labs"]]


def manager_rows() -> list[dict]:
    """Manager Attribution's imported rows (group "imported") and saved portfolios (group "portfolios", decision
    203(5)), in the shape of `tearsheet.series_list`."""
    from . import tearsheet as ts
    rows = []
    for u in series(lab="manager"):
        if u["source"] not in ("import", "portfolio"):
            continue
        s = sr.load(u["key"])
        port = u["source"] == "portfolio"
        rows.append({"slug": u["key"], "name": s["name"], "track": s["track"], "frequency": s["frequency"],
                     "vehicle": s["vehicle"], "provenance": s["provenance"], "first_date": u["first"],
                     "last_date": u["last"], "n": len(s["returns"]), "views": ts.views_for(s),
                     "group": "portfolios" if port else "imported", "type": u["type"],
                     "type_label": "Portfolio" if port else imports.TYPES.get(u["type"], u["type"])})
    return rows
