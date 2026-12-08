"""Decision 115 Part C (L3-0): the futures importer, DXY, the general instrument import, the return panel and the Lab
boundary check. Synthetic data only; no test reads git-ignored data."""

import datetime as dt
import re

import numpy as np
import pandas as pd
import pytest

from macrolab import futures_calendar as fc
from macrolab import futures_import as fi
from macrolab import instrument_import as ii
from macrolab import return_panel as rp
from macrolab.series import PROJECT_ROOT

D = dt.date
DAYS = [D(2026, 11, 2), D(2026, 11, 3), D(2026, 11, 4), D(2026, 11, 5), D(2026, 11, 6)]


def frame(dates, closes):
    return pd.DataFrame({"close": closes}, index=list(dates))


# ---------------------------------------------------------------------------
# The pair: method, rolls, returns (114(1)(a))
# ---------------------------------------------------------------------------
# Contract A trades 100, 101, 102 and would have been 102.5 on day 3; the series rolls to contract B on day 3 (110).
RAW = [100.0, 101.0, 102.0, 110.0, 111.0]
GAP = 110.0 - 102.5                                                   # B − A on the roll day: 7.5
ADD = [r + GAP for r in RAW[:3]] + RAW[3:]                           # additive back-adjust: 107.5, 108.5, 109.5, 110, 111
K = 110.0 / 102.5
PROP = [r * K for r in RAW[:3]] + RAW[3:]                            # proportional back-adjust


def test_additive_pair_method_roll_and_hand_returns():
    imp = fi.import_pair("ES", frame(DAYS, ADD), frame(DAYS, RAW))
    assert imp.method == "additive" and imp.changes["additive"] == 1
    assert [r["date"] for r in imp.rolls] == ["2026-11-05"] and imp.rolls[0]["gap"] == pytest.approx(-GAP)
    # r1 = 1/100; r2 = 1/101; r3 = Δadj / (raw_3 − Δadj) = 0.5 / 109.5 (B's own move 109.5 -> 110, decision 124(1));
    # r4 = 1/110
    assert imp.returns == pytest.approx([1 / 100, 1 / 101, 0.5 / 109.5, 1 / 110], abs=1e-15)
    assert "roll_day_limit" not in imp.rolls[0]
    assert imp.report()["return_note"].startswith("additive back-adjustment")


def test_proportional_pair_method_roll_and_exact_returns():
    imp = fi.import_pair("ES", frame(DAYS, PROP), frame(DAYS, RAW))
    assert imp.method == "proportional" and imp.changes["proportional"] == 1
    assert [r["date"] for r in imp.rolls] == ["2026-11-05"]
    # r3 = adj_3/adj_2 − 1 = 110 / (102·K) − 1 = 102.5/102 − 1, exact (no roll-day error)
    assert imp.returns == pytest.approx([1 / 100, 1 / 101, 102.5 / 102 - 1, 1 / 110], abs=1e-15)
    assert imp.report()["return_note"] is None


def test_a_pair_consistent_with_neither_method_is_refused_naming_dates():
    rng = np.random.default_rng(3)
    days = [d.date() for d in pd.bdate_range("2026-01-01", periods=60)]
    raw = 100 + np.cumsum(rng.normal(0, 1, 60))
    adj = raw + rng.normal(0, 3, 60)
    with pytest.raises(fi.ImportError_, match=r"consistent with neither method.*for example 2026-"):
        fi.import_pair("ES", frame(days, adj), frame(days, raw))


def test_validation_refusals():
    with pytest.raises(fi.ImportError_, match="different dates"):
        fi.import_pair("ES", frame(DAYS, ADD), frame(DAYS[:4] + [D(2026, 11, 9)], RAW))
    with pytest.raises(fc.UnknownRoot):
        fi.import_pair("BTC", frame(DAYS, ADD), frame(DAYS, RAW))


def test_a_non_positive_unadjusted_price_is_kept_and_its_next_return_undefined():
    # As CL on 2020-04-20: the settlement went below zero; the next day's return has no positive denominator.
    raw = [20.0, 18.0, -37.0, 10.0, 11.0]
    imp = fi.import_pair("CL", frame(DAYS, raw), frame(DAYS, raw))
    assert imp.returns[1] == pytest.approx((-37 - 18) / 18) and imp.returns[2] is None
    assert imp.report()["non_positive_prices"] == ["2026-11-04"] and imp.report()["undefined_returns"] == 1


def test_the_live_last_bar_is_dropped_before_measurement():
    # Exported 13:24 New York on the last date: before ES's 16:00 settlement (+ the 60-minute publication margin).
    adj = ADD[:-1] + [ADD[-1] + 9.25]                                  # the two files disagree on the live bar
    imp = fi.import_pair("ES", frame(DAYS, adj), frame(DAYS, RAW),
                         exported=dt.datetime(2026, 11, 6, 13, 24, tzinfo=fi.NY))
    assert imp.dropped_unsettled == [D(2026, 11, 6)] and imp.dates[-1] == D(2026, 11, 5)
    assert [r["date"] for r in imp.rolls] == ["2026-11-05"]                # no spurious roll on the last day
    late = fi.import_pair("ES", frame(DAYS, ADD), frame(DAYS, RAW),
                          exported=dt.datetime(2026, 11, 6, 17, 5, tzinfo=fi.NY))
    assert late.dropped_unsettled == [] and late.dates[-1] == D(2026, 11, 6)


def test_a_late_gc_roll_is_flagged_with_its_day_count():
    # GC Dec 2026: 1st business day of December is Tue 1 Dec; 2 before: Mon 30 Nov (1), Fri 27 Nov (2) (Thu 26 Nov is
    # Thanksgiving) -> first position day Fri 27 Nov. The series rolls to Feb on Wed 2 Dec, so the old contract's last
    # day is Tue 1 Dec: held on 27 Nov, 30 Nov and 1 Dec -> 3 business days past the guard.
    days = [D(2026, 11, 24), D(2026, 11, 25), D(2026, 11, 27), D(2026, 11, 30), D(2026, 12, 1), D(2026, 12, 2),
            D(2026, 12, 3)]
    raw = [4000.0, 4010.0, 4020.0, 4030.0, 4040.0, 4080.0, 4090.0]
    adj = [r + 30.0 for r in raw[:5]] + raw[5:]
    imp = fi.import_pair("GC", frame(days, adj), frame(days, raw))
    assert imp.flags == [{"roll_date": "2026-12-02", "old_contract": "2026-12", "old_last_day": "2026-12-01",
                          "guard_kind": "before_first_position_day", "guard_date": "2026-11-27", "days_past": 3}]
    # Rolling on Fri 27 Nov instead (the old contract's last day Wed 25 Nov, before the first position day): no flag.
    early_adj = [r + 30.0 for r in raw[:2]] + raw[2:]
    assert fi.import_pair("GC", frame(days, early_adj), frame(days, raw)).flags == []


def test_dxy_returns():
    days = DAYS[:4]
    dx = fi.import_dxy(frame(days, [100.0, 101.0, 99.99, 100.0]))
    assert dx["returns"] == pytest.approx([0.01, 99.99 / 101 - 1, 100 / 99.99 - 1], abs=1e-15)
    assert dx["symbol"] == "TVC:DXY" and dx["dates"][0] == "2026-11-02"


def test_read_csv_with_the_tradingview_layout(tmp_path):
    p = tmp_path / "ES_adj.csv"
    p.write_text("time,open,high,low,close\n2026-11-02,1,2,0.5,1.5\n2026-11-03,1.5,2,1,1.75", encoding="utf-8")
    df = fi.read_csv(p)
    assert list(df.index) == [D(2026, 11, 2), D(2026, 11, 3)] and df["close"].tolist() == [1.5, 1.75]
    p.write_text("date,close\n2026-11-02,1\n", encoding="utf-8")
    with pytest.raises(fi.ImportError_, match="missing column"):
        fi.read_csv(p)
    p.write_text("time,close\n2026-11-03,1\n2026-11-02,1\n", encoding="utf-8")
    with pytest.raises(fi.ImportError_, match="not increasing"):
        fi.read_csv(p)


# ---------------------------------------------------------------------------
# The general instrument import (§2.4)
# ---------------------------------------------------------------------------

def dec(**kw):
    base = dict(slug="aapl", name="Apple", instrument_type="stock", series="price", basis="total", frequency="daily",
                currency="USD", close_tz="America/New_York")
    return ii.Declared(**{**base, **kw})


def test_instrument_import_prices_and_returns():
    inst = ii.parse("date,close\n2026-11-02,100\n2026-11-03,101\n2026-11-04,100.99\n", dec())
    assert inst.returns == pytest.approx([0.01, 100.99 / 101 - 1]) and not inst.excess_return
    r = ii.parse("date,ret\n2026-11-02,1.5\n2026-11-03,-0.5\n", dec(series="return", return_unit="percent",
                                                                 instrument_type="futures"))
    assert r.returns == pytest.approx([0.015, -0.005]) and r.excess_return
    gap = ii.parse("date,close\n2026-11-02,100\n2026-11-12,101\n", dec())
    assert gap.gaps == [("2026-11-02", "2026-11-12")]                  # reported, not refused


@pytest.mark.parametrize("kw, text, msg", [
    ({"instrument_type": "crypto"}, "date,close\n2026-11-02,1\n", "instrument_type"),
    ({"series": "level"}, "date,close\n2026-11-02,1\n", "series"),
    ({"basis": "net"}, "date,close\n2026-11-02,1\n", "basis"),
    ({"frequency": "hourly"}, "date,close\n2026-11-02,1\n", "frequency"),
    ({"currency": "usd"}, "date,close\n2026-11-02,1\n", "currency"),
    ({"close_tz": "Mars/Base"}, "date,close\n2026-11-02,1\n", "close_tz"),
    ({"series": "return"}, "date,r\n2026-11-02,1\n", "return_unit"),
    ({"slug": "Bad Slug"}, "date,close\n2026-11-02,1\n", "slug"),
    ({}, "date,close\n02/11/2026,1\n", "not YYYY-MM-DD"),
    ({}, "date,close\n2026-11-02,1\n2026-11-02,2\n", "duplicate date"),
    ({}, "date,close\n2026-11-02,1\n2026-11-03,0\n", "non-positive price"),
    ({}, "date,close\n2026-11-02,x\n", "non-numeric"),
    ({"series": "return", "return_unit": "decimal"}, "date,r\n2026-11-02,-1.2\n", "at or below −100%"),
    ({}, "date\n2026-11-02\n", "one value column"),
])
def test_instrument_import_refusals(kw, text, msg):
    with pytest.raises(ii.Refused, match=re.escape(msg)):
        ii.parse(text, dec(**kw))


# ---------------------------------------------------------------------------
# The return panel
# ---------------------------------------------------------------------------

def s(dates, vals):
    return pd.Series(vals, index=pd.to_datetime(dates))


def test_alignment_drops_dates_missing_anywhere_and_counts_them():
    a = s(["2026-11-02", "2026-11-03", "2026-11-04"], [0.01, 0.02, 0.03])
    b = s(["2026-11-02", "2026-11-04"], [0.1, 0.3])
    p = rp.build({"A": a, "B": b}, close_tz={"A": "America/New_York", "B": "America/Chicago"})
    assert list(p.returns.index.strftime("%Y-%m-%d")) == ["2026-11-02", "2026-11-04"] and p.dropped_dates == 1
    assert p.close_tz == {"A": "America/New_York", "B": "America/Chicago"} and p.n == 2


def test_weekly_compounding_friday_to_friday_and_a_missing_friday():
    # Week 1: Mon 2 Nov to Fri 6 Nov, five returns of 1% -> 1.01^5 − 1. Week 2 has no Friday (Thu 12 Nov the last day):
    # three returns of 2% -> 1.02^3 − 1, labelled Fri 13 Nov.
    # 142(1): a week is kept only when complete; Mon 16 Nov follows, so the week of 13 Nov is complete and the
    # unfinished week of 20 Nov (one day in the store) is left out, with the note.
    dates = ["2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06", "2026-11-10", "2026-11-11",
             "2026-11-12", "2026-11-16"]
    vals = [0.01] * 5 + [0.02] * 3 + [0.03]
    p = rp.build({"A": s(dates, vals)}, frequency="weekly")
    assert list(p.returns.index.strftime("%Y-%m-%d")) == ["2026-11-06", "2026-11-13"]
    assert p.returns["A"].tolist() == pytest.approx([1.01 ** 5 - 1, 1.02 ** 3 - 1], abs=1e-15)
    assert p.notes[0] == rp.WEEKLY_NOTE and p.notes[1].startswith(
        "Weekly rows are complete Friday-to-Friday weeks only; the week ending 2026-11-20 is not complete in the store "
        "(last date 2026-11-16)")


def test_the_window_exclusion_rule():
    es = s(["2015-12-31", "2016-01-11", "2016-01-12"], [0.01, 0.02, 0.03])
    tn = s(["2016-01-11", "2016-01-12"], [0.001, 0.002])
    p = rp.build({"ES": es, "TN": tn}, start=D(2015, 12, 31), first_dates={"ES": D(1997, 9, 9), "TN": D(2016, 1, 11)})
    assert list(p.returns.columns) == ["ES"] and p.book_blocked is None
    assert p.excluded == [{"key": "TN", "first_date": "2016-01-11",
                           "reason": "TN: history starts 2016-01-11; excluded from this window"}]
    held = rp.build({"ES": es, "TN": tn}, start=D(2015, 12, 31), first_dates={"ES": D(1997, 9, 9), "TN": D(2016, 1, 11)},
                    held={"TN"})
    assert held.book_blocked.startswith("book-level risk not computed for this window: TN: history starts 2016-01-11")
    later = rp.build({"ES": es, "TN": tn}, start=D(2016, 1, 11), first_dates={"ES": D(1997, 9, 9), "TN": D(2016, 1, 11)})
    assert later.excluded == [] and list(later.returns.columns) == ["ES", "TN"]


# ---------------------------------------------------------------------------
# The Lab boundary rule (113(3)(a)(6))
# ---------------------------------------------------------------------------

OWN = {"futures", "instruments"}


@pytest.mark.parametrize("module", ["futures_calendar.py", "futures_import.py", "return_panel.py",
                                    "instrument_import.py", "risk.py", "regime.py",
                                    "factor_set.py", "exposure.py", "stress.py"])
def test_l3_modules_open_no_other_labs_data(module):
    text = (PROJECT_ROOT / "macrolab" / module).read_text(encoding="utf-8")
    folders = set(re.findall(r'"data"\s*/\s*"(\w+)"', text)) | set(re.findall(r"data/(\w+)", text))
    folders |= set(re.findall(r'DATA_DIR\s*/\s*"(\w+)"', text))
    assert folders <= OWN, f"{module} names another Lab's data folder: {sorted(folders - OWN)}"
    for other in ("curves", "policy", "macro", "factors", "calendar", "auctions", "synthetic"):   # "series" is also a field name
        assert f'"{other}"' not in text, (module, other)        # no path literal into another Lab's folder


# ---------------------------------------------------------------------------
# Local only: the user's 25 exports (git-ignored; skipped where absent, which includes the runner)
# ---------------------------------------------------------------------------

@pytest.mark.skipif(not all((fi.RAW_DIR / f"{r}_{k}.csv").exists() for r in fc.ROOTS for k in ("adj", "raw"))
                    or not (fi.RAW_DIR / "DXY.csv").exists(), reason="the TradingView exports are local and git-ignored")
def test_the_real_exports_import(tmp_path):
    # 147: against an empty store (the stored history now runs past these 25 Nov full exports, which 125(8) refuses
    # as older than the store)
    reports = fi.import_dir(out_dir=tmp_path, write=False, exported=dt.datetime(2026, 11, 25, 13, 24, tzinfo=fi.NY))
    assert all(reports[r]["method"] == "additive" for r in fc.ROOTS)          # as Claude Chat's pre-check found
    assert {reports[r]["dropped_unsettled"][0] for r in fc.ROOTS} == {"2026-11-25"}
    assert reports["TN"]["first_date"] == "2016-01-11" and reports["DXY"]["first_date"] == "1967-01-31"
    # Recent rolls pass the guard (115, Part D); every flag is from 2008 or earlier.
    for r in fc.ROOTS:
        assert all(f["roll_date"] < "2009-01-01" for f in reports[r]["guard_flags"]), r
    assert reports["CL"]["non_positive_prices"] == ["2020-04-20"]
