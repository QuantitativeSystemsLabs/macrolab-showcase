"""Decision 147: (a) import sides always checked against the store; (b) DXY's returns on CME trading days only; (c)
weekly completeness from the panel's own end date (the earliest last date among the series that enter the rows).
Synthetic data except the stored-data cases, which need the local futures import (git-ignored; skipped where absent,
as on the refresh runner) and only read it."""

import datetime as dt
import json

import numpy as np
import pandas as pd
import pytest

from macrolab import factor_set as fs
from macrolab import futures_import as fi
from macrolab import return_panel as rp
from macrolab import risk

from test_decision125 import DATES, LATE, adj_as_of, frame, path, stored_json

REAL = (risk.FUTURES_DIR / "ES.json").exists()
real = pytest.mark.skipif(not REAL, reason="no local futures import (git-ignored; built on each machine)")
ROLLS = {60: -12.5}


def write_csv(p, dates, closes):
    pd.DataFrame({"time": [d.isoformat() for d in dates], "open": closes, "high": closes, "low": closes,
                  "close": closes}).to_csv(p, index=False)


def inbox_case(tmp_path, swapped: bool, with_store: bool = True):
    raw = path(ROLLS)
    inbox, out, merged = tmp_path / "inbox", tmp_path / "out", tmp_path / "merged"
    inbox.mkdir()
    out.mkdir()
    start = 50 if with_store else 0
    adj = adj_as_of(raw, ROLLS, len(DATES) - 1)
    a_name, r_name = ("ES_raw.csv", "ES_adj.csv") if swapped else ("ES_adj.csv", "ES_raw.csv")
    write_csv(inbox / a_name, DATES[start:], adj[start:])
    write_csv(inbox / r_name, DATES[start:], raw[start:])
    if with_store:
        (out / "ES.json").write_text(json.dumps(stored_json(raw, ROLLS, 79)), encoding="utf-8")
    s = fi.import_inbox(inbox, out, merged, exported=LATE, write=True, log_path=None)
    full = fi.import_pair("ES", frame(DATES, adj), frame(DATES, raw))
    return s, json.loads((out / "ES.json").read_text(encoding="utf-8")), full, merged


# ---- 147(a): sides always checked against the store -------------------------------------------------------------------

def test_a_swapped_named_pair_is_imported_with_the_sides_from_the_data(tmp_path):
    s, j, full, merged = inbox_case(tmp_path, swapped=True)
    r = s["roots"]["ES"]
    assert r["status"] == "ok" and r["mode"] == "incremental"
    assert r["note"] == ("ES: names swapped; sides taken from the data (`ES_raw.csv` matches the stored adjusted "
                         "series)")
    assert any("names swapped" in line for line in fi.summary_lines(s))
    assert j["raw"] == full.raw and j["adj"] == full.adj and j["dates"] == [d.isoformat() for d in full.dates]
    moved = sorted(p.name for p in merged.rglob("*.csv"))
    assert moved == ["ES_adj.csv", "ES_raw.csv"]                 # moved under their original names, never renamed


def test_an_agreeing_named_pair_is_unchanged(tmp_path):
    s, j, full, _ = inbox_case(tmp_path, swapped=False)
    assert s["roots"]["ES"]["status"] == "ok" and s["roots"]["ES"]["note"] == fi.NAMES_CHECKED
    assert j["raw"] == full.raw and j["adj"] == full.adj


def test_with_no_store_the_names_are_used_with_the_note(tmp_path):
    s, j, full, _ = inbox_case(tmp_path, swapped=False, with_store=False)
    r = s["roots"]["ES"]
    assert r["status"] == "ok" and r["mode"] == "full"
    assert r["note"] == "sides from the file names; the data check could not decide (no store to check against)"
    assert j["raw"] == full.raw


def test_identical_named_files_are_still_refused(tmp_path):
    raw = path(ROLLS)
    inbox, out = tmp_path / "inbox", tmp_path / "out"
    inbox.mkdir()
    out.mkdir()
    write_csv(inbox / "ES_adj.csv", DATES[50:], raw[50:])
    write_csv(inbox / "ES_raw.csv", DATES[50:], raw[50:])
    (out / "ES.json").write_text(json.dumps(stored_json(raw, ROLLS, 79)), encoding="utf-8")
    s = fi.import_inbox(inbox, out, tmp_path / "m", exported=LATE, write=True, log_path=None)
    assert s["roots"]["ES"]["status"] == "refused" and fi.IDENTICAL_MSG in s["roots"]["ES"]["reason"]


# ---- 147(b): DXY on CME trading days only -----------------------------------------------------------------------------

HOLE = 60                                     # a DXY row on a day no family holds (as 2026-11-26)


def dxy_world(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    fam = [d for i, d in enumerate(DATES) if i != HOLE]
    (out / "ES.json").write_text(json.dumps({"dates": [d.isoformat() for d in fam]}), encoding="utf-8")
    px = 100.0 + np.arange(len(DATES)) / 16
    px[HOLE] = 250.0                           # an absurd holiday close: it must enter no return
    return out, px


def test_dxy_drops_a_row_no_family_holds(tmp_path):
    out, px = dxy_world(tmp_path)
    dx = fi.import_dxy(frame(DATES, px), cme=fi.cme_days(out))
    assert DATES[HOLE].isoformat() not in dx["dates"]
    assert dx["dropped_non_cme"] == [{"date": DATES[HOLE].isoformat(), "close": 250.0}]
    i = dx["dates"].index(DATES[HOLE + 1].isoformat())
    assert dx["returns"][i - 1] == pytest.approx(px[HOLE + 1] / px[HOLE - 1] - 1, rel=1e-15)
    assert dx["all_dates"] == [d.isoformat() for d in DATES] and dx["all_close"] == px.tolist()
    assert max(dx["returns"]) < 0.01


def test_the_dxy_merge_keeps_the_rule(tmp_path):
    out, px = dxy_world(tmp_path)
    cme = fi.cme_days(out)
    stored = fi.import_dxy(frame(DATES[:80], px[:80]), cme=cme)        # the hole is inside the stored part
    dx, info = fi.import_dxy_file(frame(DATES[50:], px[50:]), stored, cme=cme)
    full = fi.import_dxy(frame(DATES, px), cme=cme)
    assert info["mode"] == "incremental" and info["overlap_days"] == 30 and info["dropped_non_cme"] == 1
    assert dx["dates"] == full["dates"] and dx["returns"] == full["returns"]


def test_the_merge_reads_a_store_written_before_147(tmp_path):
    out, px = dxy_world(tmp_path)
    old = fi.import_dxy(frame(DATES[:80], px[:80]))                    # no cme: every row, as before 147
    for k in ("all_dates", "all_close", "dropped_non_cme"):
        old.pop(k)
    dx, _ = fi.import_dxy_file(frame(DATES[50:], px[50:]), old, cme=fi.cme_days(out))
    assert DATES[HOLE].isoformat() not in dx["dates"] and len(dx["all_dates"]) == len(DATES)


def test_cme_days_follow_the_families_not_the_federal_calendar():
    columbus = dt.date(2025, 10, 13)                                   # a federal holiday CME trades
    c = fi.CmeDays(frozenset({dt.date(2025, 10, 10), columbus, dt.date(2025, 10, 14)}), dt.date(2025, 10, 10),
                   dt.date(2025, 10, 14))
    assert c.keeps(columbus) and not c.keeps(dt.date(2025, 10, 11))
    assert c.keeps(dt.date(2025, 10, 1))                               # before any family: kept
    assert c.keeps(dt.date(2025, 10, 15)) and not c.keeps(dt.date(2025, 11, 27))   # after: the business-day rule


def test_rebuild_from_the_stored_closes(tmp_path):
    out, px = dxy_world(tmp_path)
    (out / "DXY.json").write_text(json.dumps(fi.import_dxy(frame(DATES, px))), encoding="utf-8")
    r = fi.rebuild_dxy(out)
    assert r["rows_before"] == len(DATES) and r["rows_after"] == len(DATES) - 1
    assert (out / "_prev" / "DXY.json").exists()
    j = json.loads((out / "DXY.json").read_text(encoding="utf-8"))
    assert j == fi.import_dxy(frame(DATES, px), cme=fi.cme_days(out)) | {"dropped_unsettled": []}


@real
def test_stored_dxy_holds_only_cme_days():
    j = json.loads((risk.FUTURES_DIR / "DXY.json").read_text(encoding="utf-8"))
    if "all_dates" not in j:
        pytest.skip("DXY not yet rebuilt under 147(b) on this machine (import-futures --rebuild-dxy)")
    cme = fi.cme_days(risk.FUTURES_DIR)
    assert all(cme.keeps(dt.date.fromisoformat(d)) for d in j["dates"])
    assert "2026-11-26" not in j["dates"]


# ---- 147(c): weekly completeness from the panel's own end date ---------------------------------------------------------

def test_end_date_helper():
    d1, d2 = dt.date(2026, 11, 25), dt.date(2026, 11, 27)
    assert rp.end_date({"A": d2, "B": d1, "C": d1}) == (d1, ["B", "C"])
    assert rp.end_date({"A": d2, "B": d2}) == (d2, [])
    assert rp.end_date({}) == (None, [])


def test_an_instrument_panel_ending_on_different_dates_uses_the_earliest():
    s = pd.Series(0.001, index=pd.bdate_range("2026-10-01", "2026-11-27"))
    p = rp.build({"A": s, "B": s[s.index <= "2026-11-25"]}, "weekly")
    assert p.returns.index.max().date() == dt.date(2026, 11, 20)
    assert any("the week ending 2026-11-27 is not complete in the store (last date 2026-11-25; lagging: B "
               "(2026-11-25))" in n for n in p.notes)


def _cut_levels():
    return {k: s[s.index <= pd.Timestamp("2026-11-25")] for k, s in fs.rate_levels().items()}


@real
def test_shared_rows_end_at_the_rates_last_week():
    es = risk.load_series("ES")
    if es.index.max() < pd.Timestamp("2026-11-27"):
        pytest.skip("the futures store ends before 2026-11-27 on this machine")
    p = fs.panel(252, "weekly", use=("real_yield",), levels=_cut_levels(), extra={"ES": es})
    assert p.data.index.max() == pd.Timestamp("2026-11-20")
    assert any("the week ending 2026-11-27 is not complete in the store (last date 2026-11-25; lagging: Δ Real yield, "
               "Δ Breakeven, Δ 2s10s slope (2026-11-25))" in n for n in p.notes)


@real
def test_equity_only_all_rows_keeps_the_week_ending_11_27():
    es = risk.load_series("ES")
    if es.index.max() < pd.Timestamp("2026-11-27"):
        pytest.skip("the futures store ends before 2026-11-27 on this machine")
    es = es[es.index <= pd.Timestamp("2026-11-27")]           # decouple Part 1: ES pinned as the levels are
    p = fs.panel(252, "weekly", use=("equity",), rows="all", levels=_cut_levels(), extra={"ES": es})
    assert p.data.index.max() == pd.Timestamp("2026-11-27")
    assert not any("not complete in the store" in n for n in p.notes)   # 149(3): the leading-week note may appear


@real
def test_to_alone_is_the_last_n_days_ending_on_it():
    """The API's `to` without `from` (147): the last `window` trading days ending on `to`, as risk.Window(days, end=…)."""
    from fastapi.testclient import TestClient
    from macrolab import exposure as ex
    from macrolab.app import app
    j = TestClient(app).get("/api/factors/exposure?series=6B&window=252&to=2026-11-24").json()
    r = ex.regress("6B", risk.Window(252, end=dt.date(2026, 11, 24)), points=False)
    assert j["n"] == r["n"] == 247 and j["settings"]["end"] == "2026-11-24"
    assert j["coefficients"][0]["beta"] == pytest.approx(r["coefficients"][0]["beta"], rel=1e-12)
    assert j["settings"]["window_label"] == "252 trading days" and j["settings"]["to"] is None
