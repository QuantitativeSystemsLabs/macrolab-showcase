"""Bank of Japan operating target by era (side task S1, 20 Nov 2026), each entry quoted from the BoJ's own policy
statements (Monetary Policy Releases, www.boj.or.jp/en/mopo/mpmdeci/). Dates are the effective dates the statements
give, or the decision dates where a statement says "effective immediately" or gives no other date.

kind:
- "rate": the guideline names a level (lower == upper) or a range for the uncollateralized overnight call rate, or
  (2016-2024) the short-term policy interest rate applied to Policy-Rate Balances;
- "quantity": the operating target was a quantity (current-account balances, the monetary base), so the chart and
  overlay show the market call rate labelled "market rate; the target was <instrument>";
- "discount": before the first call-rate guideline on the pages read (1998-09-09), the official discount rate is shown,
  labelled as such; the operating target before that date is not stated on the BoJ pages read.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

BASE = "https://www.boj.or.jp/en/mopo/mpmdeci/"


@dataclass(frozen=True)
class Era:
    start: str            # effective date (ISO)
    kind: str             # rate | quantity | discount
    instrument: str
    lower: float | None
    upper: float | None
    quote: str
    source: str           # path under BASE


ERAS: list[Era] = [
    Era("1955-08-10", "discount", "official discount rate (operating target not stated on the BoJ pages read)",
        None, None, "Official Discount Rates (1) from August 10, 1955 (boj.or.jp discount-rate CSVs)",
        "../../statistics/boj/other/discount/index.htm"),
    Era("1998-09-09", "rate", "uncollateralized overnight call rate", 0.25, 0.25,
        "The Bank of Japan will encourage the uncollateralized overnight call rate to move on average around 0.25%",
        "mpr_1998/k980909c.htm"),
    Era("1999-02-12", "rate", "uncollateralized overnight call rate (as low as possible)", 0.15, 0.15,
        "encourage the uncollateralized overnight call rate to move as low as possible ... initially aim to guide the "
        "above call rate to move around 0.15%", "mpr_1999/k990212c.htm"),
    Era("2000-08-11", "rate", "uncollateralized overnight call rate", 0.25, 0.25,
        "The Bank of Japan will encourage the uncollateralized overnight call rate to move on average around 0.25%",
        "mpr_2000/k000811.htm"),
    Era("2001-03-19", "quantity", "outstanding balance of current accounts at the Bank of Japan", None, None,
        "The main operating target for money market operations be changed from the current uncollateralized overnight "
        "call rate to the outstanding balance of the current accounts at the Bank of Japan", "mpr_2001/k010319a.htm"),
    Era("2006-03-09", "rate", "uncollateralized overnight call rate (effectively zero)", 0.0, 0.0,
        "The Bank of Japan will encourage the uncollateralized overnight call rate to remain at effectively zero "
        "percent", "mpr_2006/k060309.htm"),
    Era("2006-07-14", "rate", "uncollateralized overnight call rate", 0.25, 0.25,
        "The Bank of Japan will encourage the uncollateralized overnight call rate to remain at around 0.25 percent",
        "mpr_2006/k060714.pdf"),
    Era("2007-02-21", "rate", "uncollateralized overnight call rate", 0.5, 0.5,
        "The Bank of Japan will encourage the uncollateralized overnight call rate to remain at around 0.5 percent",
        "mpr_2007/k070221.pdf"),
    Era("2008-10-31", "rate", "uncollateralized overnight call rate", 0.3, 0.3,
        "The Bank of Japan will encourage the uncollateralized overnight call rate to be at around 0.3 percent",
        "mpr_2008/k081031.pdf"),
    Era("2008-12-19", "rate", "uncollateralized overnight call rate", 0.1, 0.1,
        "The Bank of Japan will encourage the uncollateralized overnight call rate to be at around 0.1 percent",
        "mpr_2008/k081219.pdf"),
    Era("2010-10-05", "rate", "uncollateralized overnight call rate (range)", 0.0, 0.1,
        "The Bank of Japan will encourage the uncollateralized overnight call rate to remain at around 0 to 0.1 percent",
        "mpr_2010/k101005.pdf"),
    Era("2013-04-04", "quantity", "monetary base", None, None,
        "the main operating target for money market operations is changed from the uncollateralized overnight call "
        "rate to the monetary base", "mpr_2013/k130404a.pdf"),
    Era("2016-01-29", "rate", "short-term policy interest rate on Policy-Rate Balances (monetary base also targeted)",
        -0.1, -0.1, "A negative interest rate of minus 0.1 percent will be applied to [Policy-Rate Balances]; the "
        "monetary base will increase at an annual pace of about 80 trillion yen", "mpr_2016/k160129a.pdf"),
    Era("2016-09-21", "rate", "short-term policy interest rate on Policy-Rate Balances (yield curve control; 10-year "
        "JGB yields around zero percent)", -0.1, -0.1,
        "The short-term policy interest rate: Policy-Rate Balances in current accounts held by financial institutions "
        "at the Bank ... 10-year JGB yields will remain more or less at the current level (around zero percent)",
        "mpr_2016/k160921a.pdf"),
    Era("2024-03-21", "rate", "uncollateralized overnight call rate (range)", 0.0, 0.1,
        "The Bank will encourage the uncollateralized overnight call rate to remain at around 0 to 0.1 percent",
        "state_2024/k240319a.htm"),
    Era("2024-08-01", "rate", "uncollateralized overnight call rate", 0.25, 0.25,
        "The Bank will encourage the uncollateralized overnight call rate to remain at around 0.25 percent",
        "state_2024/k240731a.htm"),
    Era("2025-01-27", "rate", "uncollateralized overnight call rate", 0.5, 0.5,
        "The Bank will encourage the uncollateralized overnight call rate to remain at around 0.5 percent",
        "state_2025/k250124a.htm"),
    Era("2025-12-22", "rate", "uncollateralized overnight call rate", 0.75, 0.75,
        "The Bank will encourage the uncollateralized overnight call rate to remain at around 0.75 percent",
        "state_2025/k251219a.htm"),
    Era("2026-06-17", "rate", "uncollateralized overnight call rate", 1.0, 1.0,
        "The Bank will encourage the uncollateralized overnight call rate to remain at around 1.0 percent",
        "mpr_2026/k260616a.pdf"),
    Era("2026-09-24", "rate", "uncollateralized overnight call rate", 1.25, 1.25,
        "The Bank will encourage the uncollateralized overnight call rate to remain at around 1.25 percent",
        "mpr_2026/k260918a.pdf"),
]


def era_on(day) -> Era | None:
    """The era in force on `day` (nearest start on or before); None before 1955-08-10."""
    day = pd.Timestamp(day)
    hit = None
    for e in ERAS:
        if pd.Timestamp(e.start) <= day:
            hit = e
        else:
            break
    return hit


def target_steps() -> dict[str, dict]:
    """Stated target as change points for the chart: lower and upper (None in quantity and discount eras)."""
    dates = [e.start for e in ERAS]
    return {"target_lower": {"dates": dates, "values": [e.lower for e in ERAS]},
            "target_upper": {"dates": dates, "values": [e.upper for e in ERAS]}}


def as_records() -> list[dict]:
    return [{"start": e.start, "kind": e.kind, "instrument": e.instrument, "lower": e.lower, "upper": e.upper,
             "quote": e.quote, "source_url": BASE + e.source if not e.source.startswith("..") else
             "https://www.boj.or.jp/en/statistics/boj/other/discount/index.htm"} for e in ERAS]
