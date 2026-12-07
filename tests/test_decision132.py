"""Decision 132(4), Part D: date-range windows and factor availability. The window object (the last N trading days, or
[from, to] inclusive) is taken by every panel builder; a factor whose series starts after the window's start is not
available: dropped and named, never shortening the window silently; small-sample warnings (Section 5 and 114(2)(a))
beside N. Synthetic data always; the brief's real examples where the local import exists."""

import datetime as dt

import pytest

from macrolab import exposure as ex
from macrolab import factor_set as fs
from macrolab import geometry as geo
from macrolab import risk
from macrolab import stress as st

from test_decision119 import DAYS, api, world        # noqa: F401  (pytest fixtures)
from test_decision132_torture import REAL

D = dt.date


def test_window_object_and_bounds():
    assert risk.as_window(252) == risk.Window(days=252)
    w = risk.as_window(risk.Window(days=None, start=D(2005, 4, 15), end=D(2005, 11, 26)))
    assert w.is_range and w.label() == "2005-04-15 to 2005-11-26"
    with pytest.raises(ValueError, match="before its start"):
        risk.as_window(risk.Window(days=None, start=D(2005, 4, 15), end=D(2005, 1, 1)))
    with pytest.raises(ValueError, match="at least 2"):
        risk.as_window(1)


def test_presets_unchanged_by_the_window_object(world):
    """An int and Window(days=N) give the same panel, betas and book exposure (rel 1e-12)."""
    a, b = fs.panel(120), fs.panel(risk.Window(days=120))
    assert a.data.equals(b.data)
    r1, r2 = ex.regress("NQ", 120), ex.regress("NQ", risk.Window(days=120))
    assert [c["beta"] for c in r1["coefficients"]] == pytest.approx([c["beta"] for c in r2["coefficients"]], rel=1e-12)
    p1, e1 = risk.window_panel(["ES", "ZN"], 120)
    p2, e2 = risk.window_panel(["ES", "ZN"], risk.Window(days=120))
    assert p1.returns.equals(p2.returns) and e1["window"] == e2["window"] == 120


def test_a_date_range_holds_exactly_its_dates_and_its_first_return(world):
    start, end = DAYS[150].date(), DAYS[219].date()
    w = risk.Window(days=None, start=start, end=end)
    p = fs.panel(w)
    assert p.data.index.min().date() == start and p.data.index.max().date() == end and p.n == 70
    # The first date's return is the stored return dated `from` (it uses the previous stored close, before the window).
    es = risk.load_series("ES")
    assert p.data["equity"].iloc[0] == pytest.approx(es.loc[str(start)] * 100, rel=1e-12)
    wp, echo = risk.window_panel(["ES", "ZN"], w)
    assert wp.returns.index.min().date() == start and wp.returns.index.max().date() == end
    assert echo["from"] == start.isoformat() and echo["to"] == end.isoformat() and echo["window"] is None


def test_a_factor_starting_after_the_window_is_unavailable_and_named(world, monkeypatch):
    levels = fs.rate_levels()
    late = levels["real_yield"][levels["real_yield"].index >= DAYS[200]]               # real yield starts later
    monkeypatch.setattr(fs, "rate_levels", lambda curves_dir=None: {**levels, "real_yield": late})
    w = risk.Window(days=None, start=DAYS[100].date(), end=DAYS[300].date())
    p = fs.panel(w)
    assert [u["factor"] for u in p.unavailable] == ["real_yield"] and "real_yield" not in p.data.columns
    assert p.unavailable[0]["reason"] == f"Δ Real yield: not available for this window (series starts {DAYS[200].date()})"
    assert p.data.index.min().date() == DAYS[100].date()                                # the window is not shortened
    r = ex.regress("NQ", w)
    assert "real_yield" not in r["factors_used"] and p.unavailable[0]["reason"] in r["notes"]
    b = ex.book_exposure({"NQ": 100000.0}, w)
    assert "real_yield" not in [x["factor"] for x in b["b"]] and b["unavailable"][0]["factor"] == "real_yield"
    with pytest.raises(st.StressError, match="Δ Real yield: not available for this window"):
        st.response(1, shocks="real_yield:50", hyp=["NQ:usd:long:100000"], window=w)
    ok = st.response(2, shocks="equity:-10", hyp=["NQ:usd:long:100000"], window=w)["result"]
    assert "real_yield" not in {m["factor"] for m in ok["implied_moves"]}
    with pytest.raises(geo.GeometryError, match="not available"):
        geo.compass("real_yield", "dollar", w)


def test_small_sample_warnings_beside_n(world):
    assert risk.small_sample(35, "daily") == ["Only 35 daily observations (fewer than 60; Section 5)"]
    assert risk.small_sample(35, "weekly") == []                       # no Section 5 weekly threshold; no new one
    assert risk.small_sample(5, "daily", 3)[0] == "Only 5 observations for 3 instruments (fewer than 2 × 3; Section 5)"
    p = fs.panel(risk.Window(days=None, start=DAYS[-40].date()))
    assert p.echo()["small_sample"] == [f"Only {p.n} daily observations (fewer than 60; Section 5)"]


def test_api_takes_from_and_to(api):
    a, b = DAYS[150].date().isoformat(), DAYS[219].date().isoformat()
    j = api.get(f"/api/factors/exposure?series=NQ&from={a}&to={b}").json()
    assert j["n"] == 70 and j["settings"]["window_label"] == f"{a} to {b}"
    assert api.get(f"/api/factors/exposure?series=NQ&from={b}&to={a}").status_code == 400
    assert api.get("/api/factors/exposure?series=NQ&from=2005-13-40").status_code == 400
    alone = api.get(f"/api/factors/exposure?series=NQ&window=60&to={b}").json()           # 147: `to` alone = the last
    assert alone["settings"]["end"] == b and alone["settings"]["window_label"] == "60 trading days"   # N days to `to`
    for route in ("book", "var", "regime", "book-exposure", "stress?mode=3&hyp=NQ:usd:long:1000", "geometry?view=bowl"):
        sep = "&" if "?" in route else "?"
        assert api.get(f"/api/factors/{route}{sep}from={a}&to={b}").status_code == 200, route


@pytest.mark.skipif(not REAL, reason="no local futures import")
def test_real_6e_2005_and_the_2000_window():
    w = risk.Window(days=None, start=D(2005, 4, 15), end=D(2005, 11, 26))
    r = ex.regress("6E", w)
    assert r["n"] > 100 and not r["settings"]["unavailable"]           # US par real starts 2003-01-02
    assert "real_yield" in r["factors_used"] and "breakeven" in r["factors_used"]
    first = fs.rate_levels()["real_yield"].dropna().index.min().date()
    assert first == D(2003, 1, 2)
    w2 = risk.Window(days=None, start=D(2000, 1, 3), end=D(2000, 12, 29))
    p = fs.panel(w2)
    reasons = [u["reason"] for u in p.unavailable]
    assert reasons == ["Δ Real yield: not available for this window (series starts 2003-01-02)",
                       "Δ Breakeven: not available for this window (series starts 2003-01-02)"]
    assert "equity" in p.keys
    with pytest.raises(ex.ExposureError, match="6E: history starts 2000-09-13; excluded from this window"):
        ex.regress("6E", w2)
