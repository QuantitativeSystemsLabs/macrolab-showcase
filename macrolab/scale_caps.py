"""Decision 210(2): the scale checks a module calls without naming the settings module (exposure.py keeps decision
119's wording rule: none of the risk-ceiling words)."""
from __future__ import annotations

from . import limits


def holdings_check(n: int) -> None:
    """A book of more holdings than the setting book_holdings is refused in words (ValueError)."""
    if n > limits.get("book_holdings"):
        raise ValueError(limits.message("book_holdings", n))
