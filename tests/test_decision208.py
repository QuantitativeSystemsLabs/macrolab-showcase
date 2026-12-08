"""Decision 208(2): the time-series momentum rule's monthly centre of mass defaults to 3 months (the published 60
trading days); daily stays 60; the monthly signal lookback and warm-up stay 12; the page states the monthly defaults
in one line; an explicit setting still wins and a trial's settings (in its hash) are its own."""

from __future__ import annotations

from pathlib import Path

from macrolab import portfolio as pf

ROOT = Path(__file__).resolve().parent.parent
LINE = ("Monthly defaults: centre of mass 3 months (the published 60 trading days); warm-up 12 months, longer than the "
        "published 63 days so the estimate rests on at least 13 returns.")


def test_monthly_default_is_3_and_daily_60():
    m = pf.normalise({"inputs": ["a", "b"], "rule": "tsmom", "frequency": "monthly"})
    d = pf.normalise({"inputs": ["a", "b"], "rule": "tsmom", "frequency": "daily"})
    assert (m["tsmom_com"], m["tsmom_k"], m["tsmom_warmup"]) == (3, 12, 12)
    assert (d["tsmom_com"], d["tsmom_k"], d["tsmom_warmup"]) == (60, 252, 63)
    assert pf.normalise({"inputs": ["a"], "rule": "tsmom", "frequency": "monthly", "tsmom_com": ""})["tsmom_com"] == 3
    assert pf.normalise({"inputs": ["a"], "rule": "tsmom", "frequency": "monthly", "tsmom_com": 12})["tsmom_com"] == 12


def test_an_explicit_centre_of_mass_keeps_its_own_hash():
    base = {"inputs": ["a", "b"], "rule": "tsmom", "frequency": "monthly"}
    assert pf.config_hash(pf.normalise(base)) != pf.config_hash(pf.normalise({**base, "tsmom_com": 12}))
    assert pf.config_hash(pf.normalise(base)) == pf.config_hash(pf.normalise({**base, "tsmom_com": 3}))


def test_the_page_states_the_monthly_defaults():
    assert pf.TSMOM_MONTHLY_LINE == LINE
    html = (ROOT / "static" / "portfolio.html").read_text(encoding="utf-8")
    assert LINE in html
    assert 'placeholder="60 daily, 3 monthly"' in html
