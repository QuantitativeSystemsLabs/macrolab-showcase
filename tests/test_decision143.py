"""Decision 143, Part A: Lab 1's three local sources (`lab1_yahoo`, `lab1_fred`, `vix`; lab1_refresh.py and the update
engine), on fixtures only: no request leaves the test. The engine's fetchers are replaced by fakes."""

import datetime as dt
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from macrolab import factors as fx
from macrolab import fetch_prices
from macrolab import lab1_refresh as l1
from macrolab import update as up

NY = ZoneInfo("America/New_York")
UTC = dt.timezone.utc
FIXTURES = Path(__file__).parent / "fixtures" / "lab1"
ROOT = Path(__file__).resolve().parents[1]


def at(y, m, d, hh, mm=0):
    return dt.datetime(y, m, d, hh, mm, tzinfo=NY)


# ---- a small synthetic world: 30 business days ending Wednesday 2026-11-25 --------------------------------------------

DAYS = pd.bdate_range(end="2026-11-25", periods=30)
TICKERS = {"AQMIX": ("MUTUALFUND", "AQR Managed Futures Strategy I"), "DBMF": ("ETF", "iMGP DBi Managed Futures"),
           "KMLM": ("ETF", "KFA Mount Lucas"), "SPY": ("ETF", "SPDR S&P 500"), "QQQ": ("ETF", "QQQ"),
           "MTUM": ("ETF", "MTUM"), "UUP": ("ETF", "UUP"), "GLD": ("ETF", "GLD"), "USO": ("ETF", "USO"),
           # decision 163: the three new benchmark tickers (SPY and QQQ serve both their factor and their series)
           "IWM": ("ETF", "IWM"), "AGG": ("ETF", "AGG"), "EFA": ("ETF", "EFA"),
           # decision 186(3): the ETF proxy legs
           "IWD": ("ETF", "IWD"), "IWF": ("ETF", "IWF"), "QUAL": ("ETF", "QUAL"), "USMV": ("ETF", "USMV"),
           "SMH": ("ETF", "SMH"),
           # decision 191(4.1): the Equity Lab's industry ETFs
           **{t: ("ETF", t) for t in ("XLK", "XLF", "XLV", "XLY", "XLP", "XLE", "XLI", "XLB", "XLU", "XLRE", "XLC", "IGV")}}


def hist(ticker, days=DAYS):
    kind, name = TICKERS[ticker]
    closes = pd.Series(100 + np.arange(len(days)) * 0.5 + len(ticker), index=days, dtype=float, name="adj_close")
    return fetch_prices.PriceHistory(ticker, closes, "USD", name, kind)


def fred_text(sid, days=DAYS, skip=()):
    rows = [f"observation_date,{sid}"]
    for i, d in enumerate(days):
        rows.append(f"{d:%Y-%m-%d}," + ("." if d.strftime("%Y-%m-%d") in skip else f"{4 + i * 0.01:.2f}"))
    return "\n".join(rows) + "\n"


def cboe_text(days=DAYS):
    rows = ["DATE,OPEN,HIGH,LOW,CLOSE"] + [f"{d:%m/%d/%Y},20.0,21.0,19.0,{20 + i * 0.1:.2f}" for i, d in enumerate(days)]
    return "\n".join(rows) + "\n"


@pytest.fixture
def env(tmp_path):
    calls = []
    e = up.Env(curves_dir=tmp_path / "curves", policy_dir=tmp_path / "policy", macro_dir=tmp_path / "macro",
               calendar_dir=tmp_path / "cal", log_dir=tmp_path / "logs", lock_path=tmp_path / ".lock",
               series_dir=tmp_path / "series", factors_dir=tmp_path / "factors",
               yahoo=lambda t: (calls.append(("yahoo", t)), hist(t))[1],
               fred_csv=lambda s: (calls.append(("fred", s)), fred_text(s))[1],
               sleep=lambda s: None, now=lambda: at(2026, 11, 27, 12).astimezone(UTC))

    def jp_http(url, dest):
        calls.append(("http", url))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(cboe_text(), encoding="utf-8")
        return 200
    e.jp_http = jp_http
    e.calls = calls
    return e


def run(env, keys):
    return up.run("cli", sources=keys, env=env, on_line=lambda s: None)


# ---- the sources, their order and their expected dates (143(4), (5), (7)) --------------------------------------------

def test_sources_are_local_and_never_cloud():
    for k in ("lab1_yahoo", "lab1_fred", "vix"):
        assert k in up.SOURCES and k not in up.CLOUD_SOURCES and up.SOURCES[k].group == "lab1"
    assert up.order_lab1(["vix", "calendar", "lab1_fred", "lab1_yahoo"]) == ["lab1_yahoo", "calendar", "lab1_fred", "vix"]


def test_run_order_puts_lab1_yahoo_first(env):
    res = run(env, ["vix", "lab1_fred", "lab1_yahoo"])
    assert [o.source for o in res.outcomes] == ["lab1_yahoo", "lab1_fred", "vix"]
    assert all(o.status == "ok" for o in res.outcomes), [o.line(at(2026, 11, 27, 12)) for o in res.outcomes]
    first_fred = next(i for i, c in enumerate(env.calls) if c[0] == "fred")
    assert all(c[0] == "yahoo" for c in env.calls[:first_fred])


@pytest.mark.parametrize("key,now,expected", [
    ("lab1_yahoo", at(2026, 11, 25, 16, 14), "2026-11-24"),       # Yahoo: D from 16:15 New York on D
    ("lab1_yahoo", at(2026, 11, 25, 16, 15), "2026-11-25"),
    ("lab1_fred", at(2026, 11, 25, 16, 59), "2026-11-23"),        # H.15: D at 17:00 on the next business day
    ("lab1_fred", at(2026, 11, 25, 17, 0), "2026-11-24"),
    ("lab1_fred", at(2026, 11, 27, 17, 0), "2026-11-25"),         # 144(1): Thanksgiving is not a business day
    ("vix", at(2026, 11, 25, 17, 29), "2026-11-24"),              # Cboe: D from 17:30 on D
    ("vix", at(2026, 11, 25, 17, 30), "2026-11-25"),
])
def test_expected_dates(key, now, expected):
    assert up.expected_latest(up.SOURCES[key], now).isoformat() == expected


def test_rule_texts_state_the_evening_nav():
    assert "mutual-fund NAVs (AQMIX) usually post in the evening" in up.SOURCES["lab1_yahoo"].rule
    assert "17:00 New York on the next business day" in up.SOURCES["lab1_fred"].rule


# ---- what is written -----------------------------------------------------------------------------------------------------

def test_files_written_in_the_stored_formats(env):
    run(env, ["lab1_yahoo", "lab1_fred", "vix"])
    f, s = Path(env.factors_dir), Path(env.series_dir)
    assert sorted(p.name for p in s.glob("*.json")) == sorted(["aqmix.json", "dbmf.json", "kmlm.json",
                                                               # decision 163: the five benchmark series
                                                               "spy.json", "qqq.json", "iwm.json", "agg.json", "efa.json"])
    names = {p.name for p in f.glob("*.csv")}
    assert names == {f"{x}.csv" for x in "spy spy_monthly qqq mtum uup gld uso dfii10 t10yie dgs2 dgs10 dtb3 vixcls iwm iwd iwf qual usmv smh"
                                         " xlk xlf xlv xly xlp xle xli xlb xlu xlre xlc igv".split()}   # 191(4.1)
    assert (f / "spy.csv").read_text().splitlines()[0] == "date,adj_close,return"
    assert (f / "dgs10.csv").read_text().splitlines()[0] == "date,level_pct,change_bp,filled"
    assert (f / "vixcls.csv").read_text().splitlines()[0] == "date,level_pts,change_pts,filled"
    assert (f / "dtb3.csv").read_text().splitlines()[0] == "date,discount_pct"
    meta = json.loads(l1.meta_path("lab1_fred", f).read_text(encoding="utf-8"))
    assert meta["series_last"]["DGS10"] == "2026-11-25" and "VIXCLS" not in meta["series_last"]   # VIX from Cboe


def test_a_fred_date_beyond_spys_last_date_is_held_back(env):
    env.yahoo = lambda t: hist(t, DAYS[:-1])                      # SPY ends Tuesday 2026-11-24
    run(env, ["lab1_yahoo", "lab1_fred"])
    dgs10 = fx.load_factor("dgs10", env.factors_dir)
    assert dgs10.index.max() == pd.Timestamp("2026-11-24")        # FRED's 11-25 waits for the next run


def test_vix_parser_and_placement(env):
    s = l1.parse_cboe_vix(cboe_text())
    assert s.index[0] == DAYS[0] and s.iloc[-1] == pytest.approx(22.9)
    run(env, ["lab1_yahoo", "vix"])
    v = fx.load_factor("vixcls", env.factors_dir)
    assert v["level_pts"].iloc[-1] == pytest.approx(22.9) and v["change_pts"].iloc[-1] == pytest.approx(0.1)
    with pytest.raises(l1.Lab1Error, match="MM/DD/YYYY"):
        l1.parse_cboe_vix("DATE,OPEN,HIGH,LOW,CLOSE\n2026-11-25,1,1,1,1\n")
    with pytest.raises(l1.Lab1Error, match="unexpected columns"):
        l1.parse_cboe_vix("Date,Close\n11/25/2026,1\n")


def test_a_redirect_is_a_refusal_and_leaves_the_files(env):
    run(env, ["lab1_yahoo", "vix"])
    before = (Path(env.factors_dir) / "vixcls.csv").read_bytes()
    env.jp_http = lambda url, dest: 301
    env.now = lambda: at(2026, 11, 30, 18).astimezone(UTC)
    res = run(env, ["vix"])
    assert res.outcomes[0].status == "FAILED" and "HTTP 301" in res.outcomes[0].reason
    assert (Path(env.factors_dir) / "vixcls.csv").read_bytes() == before


def test_a_failed_run_leaves_the_files_untouched(env):
    run(env, ["lab1_yahoo", "lab1_fred", "vix"])
    snap = {p: p.read_bytes() for p in list(Path(env.factors_dir).glob("*")) + list(Path(env.series_dir).glob("*"))
            if p.suffix != ".json" or p.parent.name == "series"}

    def boom(t):
        if t == "GLD":
            raise fetch_prices.FetchError("Yahoo Finance returned an error for GLD")
        return hist(t, pd.bdate_range(end="2026-11-30", periods=31))
    env.yahoo = boom
    env.now = lambda: at(2026, 11, 30, 18).astimezone(UTC)
    res = run(env, ["lab1_yahoo"])
    assert res.outcomes[0].status == "FAILED"
    for p, b in snap.items():
        assert p.read_bytes() == b, p.name


def test_intraday_row_dropped_before_1615(env):
    today = pd.bdate_range(end="2026-11-27", periods=31)          # Yahoo reports a live price for Fri 11-27
    env.yahoo = lambda t: fetch_prices.PriceHistory(t, pd.Series(100.0, index=today, name="adj_close"), "USD",
                                                    TICKERS[t][1], TICKERS[t][0])
    run(env, ["lab1_yahoo"])                                       # now = Fri 2026-11-27 12:00 New York
    assert fx.load_factor("spy", env.factors_dir).index.max() == pd.Timestamp("2026-11-26")   # today's row dropped


def test_an_unchanged_second_run_writes_nothing(env):
    run(env, ["lab1_yahoo", "lab1_fred", "vix"])
    snap = {p: p.stat().st_mtime_ns for p in list(Path(env.factors_dir).glob("*.csv")) + list(Path(env.series_dir).glob("*"))}
    res = run(env, ["lab1_yahoo", "lab1_fred", "vix"])
    assert {o.status for o in res.outcomes} <= {"skipped", "no newer date"}
    assert {p: p.stat().st_mtime_ns for p in snap} == snap


def test_inactive_sources_are_not_in_the_local_run_and_not_listed():
    assert up.LAB1_ACTIVE is False or set(up.LAB1_SOURCES) <= set(up.LOCAL_SOURCES) | {"vix"}
    if not up.LAB1_ACTIVE:
        assert not set(up.LAB1_SOURCES) & set(up.LOCAL_SOURCES)


def test_parity_against_a_stored_vixcls():
    stored = pd.DataFrame({"level_pts": [20.0, 20.1, 20.1, 20.3], "change_pts": [None, 0.1, 0.0, 0.2],
                           "filled": [0, 0, 1, 0]}, index=pd.to_datetime(["2026-11-20", "2026-11-23", "2026-11-24", "2026-11-25"]))
    cboe = pd.Series([20.0, 20.1, 20.25, 20.3], index=stored.index)
    r = l1.parity(cboe, stored)
    assert r["overlap"] == 3 and r["mismatches"] == 0                # the filled row is left out
    r2 = l1.parity(cboe.where(cboe.index != pd.Timestamp("2026-11-25"), 20.4), stored)
    assert r2["mismatches"] == 1 and r2["first_mismatches"][0][0] == "2026-11-25"


# ---- 143(8): the /fund staleness line ----------------------------------------------------------------------------------

def _status_world(env, ends: dict):
    """Build the 16 files with lab1's own code, then cut chosen series back to the given last dates."""
    run(env, ["lab1_yahoo", "lab1_fred", "vix"])
    f = Path(env.factors_dir)
    for fid, last in ends.items():
        p = fx.factor_path(fid, f)
        df = pd.read_csv(p, index_col=0)
        df[df.index <= last].to_csv(p, lineterminator="\n")


def test_status_everything_current(env):
    _status_world(env, {})
    s = l1.data_status("aqmix", at(2026, 11, 25, 17), env.series_dir, env.factors_dir)   # C = Wed 11-25
    assert s["state"] == "current" and s["behind"] == [] and s["latest_completed"] == "2026-11-25"
    assert s["text"] == "Data through 2026-11-25: fund 2026-11-25; factors 2026-11-25"


def test_status_one_input_behind_is_named(env):
    _status_world(env, {"qqq": "2026-11-20"})
    s = l1.data_status("aqmix", at(2026, 11, 25, 17), env.series_dir, env.factors_dir)
    assert s["state"] == "behind" and s["behind"] == [{"name": "QQQ", "last": "2026-11-20"}]
    assert s["text"].endswith("; behind: QQQ (2026-11-20)")


def test_status_h15_one_day_lag_not_flagged(env):
    _status_world(env, {"dgs10": "2026-11-23", "spy": "2026-11-24"})   # C = 11-25; DGS10 two business days back
    s = l1.data_status("aqmix", at(2026, 11, 25, 17), env.series_dir, env.factors_dir)
    names = [b["name"] for b in s["behind"]]
    assert "DGS10" not in names and "SPY" not in names                  # SPY: one business day, allowed too
    _status_world(env, {"dgs10": "2026-11-20"})
    assert [b["name"] for b in l1.data_status("aqmix", at(2026, 11, 25, 17), env.series_dir, env.factors_dir)["behind"]] == ["DGS10"]


def test_latest_completed_day():
    assert l1.latest_completed(at(2026, 11, 25, 16, 14)).isoformat() == "2026-11-24"
    assert l1.latest_completed(at(2026, 11, 25, 16, 15)).isoformat() == "2026-11-25"
    assert l1.latest_completed(at(2026, 11, 27, 9)).isoformat() == "2026-11-25"           # Thanksgiving skipped
