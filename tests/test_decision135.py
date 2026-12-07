"""Decision 135, Part A: the regime presets are N calendar years (the custom spans' path); the 1-day preset is labelled a
move, not a volatility estimate. Part B: one page-level account-value control for the Stress results and the Book
exposure bars; Book, Risk and VaR keep the hypothetical account value (register 13.58)."""

import json
from pathlib import Path

import pytest

from macrolab import regime, risk

from test_decision119 import api, world        # noqa: F401  (pytest fixtures)

REAL = (risk.FUTURES_DIR / "ES.json").exists() and (risk.FUTURES_DIR / "ZN.json").exists()
BEFORE = Path(__file__).resolve().parent.parent / "logs" / "decision135_before.json"   # written before the change


# ---- Part A ---------------------------------------------------------------------------------------------------------

def test_presets_parse_and_read_as_calendar_years():
    for n in (1, 3, 5, 10):
        rk = regime.parse_rank(f"{n}y")
        assert rk["kind"] == "preset"
        assert regime.rank_text(rk) == f"{n} year{'s' if n > 1 else ''}"


@pytest.mark.skipif(not REAL, reason="no local futures import")
def test_the_5_year_preset_equals_the_5_calendar_year_span():
    a = regime.monitor(series=[])
    b = regime.monitor(rank="c5y", series=[])
    for x, y in zip(a["volatility"], b["volatility"]):
        assert x["key"] == y["key"]
        assert x["percentile"] == pytest.approx(y["percentile"], rel=1e-12) and x["rank_obs"] == y["rank_obs"]
        assert x["rank_start"] == y["rank_start"]


@pytest.mark.skipif(not REAL, reason="no local futures import")
def test_before_and_after_table(capsys):
    """Reported, not asserted: every family's default reading before (N × 252 values) and after (5 calendar years)."""
    after = {v["key"]: v for v in regime.monitor(series=[])["volatility"]}
    before = json.loads(BEFORE.read_text()) if BEFORE.exists() else {}
    with capsys.disabled():
        print()
        for k, v in after.items():
            b = before.get(k)
            print(f"B135 {k}: vol {v['value']:.4%}; before {b[1]:.4%} ({b[2]} values)" if b else f"B135 {k}: (no before)",
                  f"after {v['percentile']:.4%} ({v['rank_obs']} values from {v['rank_start']})")


@pytest.mark.skipif(not REAL, reason="no local futures import")
def test_tn_against_the_10_year_preset_to_2020_01_31_is_named_not_ranked():
    tn = next(v for v in regime.monitor(rank="10y", series=[], asof="2020-01-31")["volatility"] if v["key"] == "TN")
    assert tn["percentile"] is None
    assert tn["not_ranked"].startswith("TN: not enough history for this ranking span (history starts 2016-")


def test_the_one_day_label():
    assert regime.ONE_DAY_NOTE == "1-day move (|return| × √252); not a volatility estimate"
    html = (Path(__file__).resolve().parent.parent / "static" / "factors.html").read_text(encoding="utf-8")
    # 139(5)(d): the picker reads "1-day move"; the full label stays in the readout, the status and the note (its title)
    assert '<option value="1" title="1-day move (|return| × √252); not a volatility estimate">1-day move</option>' in html


def test_the_one_day_note_in_the_api(world):
    base, _, _ = world
    assert regime.monitor(lookback=1, base=base)["notes"] == [regime.ONE_DAY_NOTE]



# ---- Part B: one account-value control (135(4)) ----------------------------------------------------------------------

Q = "window=120&hyp=NQ:usd:long:100000,ZN:usd:short:50000&hacct=1000000"


def test_bars_and_stress_percentages_scale_with_the_control_usd_unchanged(api):
    b1 = api.get(f"/api/factors/book-exposure?{Q}").json()
    b2 = api.get(f"/api/factors/book-exposure?{Q}&acct=250000").json()
    assert b1["factor_bars"]["denominator_usd"] == 1_000_000 and b2["factor_bars"]["denominator_usd"] == 250_000
    assert b2["factor_bars"]["denominator_label"] == "% of entered account value ($250,000.00)"
    for x, y in zip(b1["factor_bars"]["bars"], b2["factor_bars"]["bars"]):
        assert y["pct"] == pytest.approx(x["pct"] * 4, rel=1e-12)
    assert [x["b_usd"] for x in b1["b"]] == [x["b_usd"] for x in b2["b"]]                 # USD unchanged
    assert b1["split"] == b2["split"]
    s1 = api.get(f"/api/factors/stress?{Q}&mode=1&shocks=equity:-10").json()["result"]
    s2 = api.get(f"/api/factors/stress?{Q}&mode=1&shocks=equity:-10&acct=250000").json()["result"]
    assert s2["total_usd"] == pytest.approx(s1["total_usd"], rel=1e-12)
    assert s2["total_pct"] == pytest.approx(s1["total_pct"] * 4, rel=1e-12)
    assert api.get(f"/api/factors/book-exposure?{Q}&acct=-5").status_code == 400


def test_risk_and_var_do_not_follow_the_control(api):
    for route in ("book", "var"):
        a = api.get(f"/api/factors/{route}?window=120&sample=true").json()
        b = api.get(f"/api/factors/{route}?window=120&sample=true&acct=250000").json()
        a.get("state", {}).pop("checked_utc", None); b.get("state", {}).pop("checked_utc", None)
        assert a == b, route
