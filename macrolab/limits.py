"""Decision 210(2): the scale limits, each a setting with a default, stated in words when reached.

Each can be changed on a machine in `macrolab_local.json` under "limits" (for example {"limits": {"portfolio_inputs":
500}}); a value that is not a positive whole number is ignored and the default kept.
"""
from __future__ import annotations

from . import local_settings

DEFAULTS = {
    "portfolio_inputs": 1000,      # the Portfolio Construction Lab's inputs (was 30, decision 203)
    "book_holdings": 2000,         # a hypothetical or saved book's holdings in Portfolio Risk
    "geometry_instruments": 200,   # Geometry's instruments (Factor betas and the ranked strip)
    "bulk_series": 1000,           # series in one bulk import (several files, or one long file)
}
TEXT = {
    "portfolio_inputs": "The Portfolio Construction Lab takes at most {n} inputs (the setting portfolio_inputs): remove {x}.",
    "book_holdings": "A book holds at most {n} holdings (the setting book_holdings): this one has {m}.",
    "geometry_instruments": "Geometry shows at most {n} instruments (the setting geometry_instruments): {m} chosen.",
    "bulk_series": "One import takes at most {n} series (the setting bulk_series): this one holds {m}. Split it.",
}


def get(name: str) -> int:
    v = (local_settings.load().get("limits") or {}).get(name)
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else DEFAULTS[name]


def all_limits() -> dict:
    return {k: get(k) for k in DEFAULTS}


def message(name: str, m: int) -> str:
    n = get(name)
    return TEXT[name].format(n=n, m=m, x=m - n)
