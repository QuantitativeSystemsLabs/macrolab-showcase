"""Decision 126(2): identical files are always refused, and an incremental file must start on or before the latest
stored roll − 5 business days (so the overlap holds a roll). Synthetic quarter-point series from the decision 125
tests; the local-only line check is skipped where the import is absent."""

import json

import pytest

from macrolab import futures_calendar as fc
from macrolab import futures_import as fi
from test_decision125 import (DATES, LATE, full_import, inbox_case, new_frames, path, stored_json, write_pair)


def test_identical_files_with_a_roll_in_the_new_part_are_refused():
    # The case 125's exception let through: back-adjust off for both exports, a roll after the stored last date.
    rolls = {100: 30.0}
    raw = path(rolls)
    stored = stored_json(raw, rolls, 79)
    _, r = new_frames(raw, rolls, 50)
    with pytest.raises(fi.ImportError_, match="ES: the two files are identical: back-adjust was probably off"):
        fi.import_root("ES", r.copy(), r.copy(), stored)


def test_identical_files_through_the_inbox_are_refused(tmp_path):
    inbox, out, raw, rolls = inbox_case(tmp_path)
    _, r = new_frames(raw, rolls, 50)
    for p in list(inbox.iterdir()):
        p.unlink()
    write_pair(inbox, "ES", r, r, name_adj="CME_MINI_ES1!, 1D.csv", name_raw="CME_MINI_ES1!, 1D (1).csv")
    s = fi.import_inbox(inbox, out, tmp_path / "merged", exported=LATE, log_path=None)
    assert s["roots"]["ES"]["status"] == "refused" and fi.IDENTICAL_MSG in s["roots"]["ES"]["reason"]


def test_identical_files_with_no_roll_anywhere_are_refused():
    raw = path({})
    stored = stored_json(raw, {}, 79)
    _, r = new_frames(raw, {}, 50)
    with pytest.raises(fi.ImportError_, match="identical"):
        fi.import_root("ES", r.copy(), r.copy(), stored)


ROLLS = {70: 5.0, 105: -8.25}           # one roll inside the store (to day 99), one after it


def test_a_start_after_the_latest_stored_roll_minus_5_is_refused_naming_the_dates():
    raw = path(ROLLS)
    stored = stored_json(raw, ROLLS, 99)
    limit = fc.shift(DATES[70], -5)
    assert limit == DATES[65]
    a, r = new_frames(raw, ROLLS, 66)                                 # overlap 34 days: MIN_OVERLAP alone would pass
    with pytest.raises(fi.MergeRefused) as exc:
        fi.import_root("ES", a, r, stored)
    msg = str(exc.value)
    assert msg.startswith(f"ES: the new file starts {DATES[66].isoformat()}, after the latest stored roll "
                          f"{DATES[70].isoformat()} − 5 business days ({limit.isoformat()})")
    assert f"export from on or before {limit.isoformat()}" in msg


def test_a_start_on_the_limit_merges_and_equals_a_full_import():
    raw = path(ROLLS)
    stored = stored_json(raw, ROLLS, 99)
    a, r = new_frames(raw, ROLLS, 65)
    imp, info = fi.import_root("ES", a, r, stored)
    full = full_import(raw, ROLLS)
    assert info["mode"] == "incremental" and info["overlap_days"] == 35 and info["new_rolls"] == [DATES[105].isoformat()]
    assert imp.adj == full.adj and imp.returns == pytest.approx(full.returns, rel=1e-15, abs=0)
    assert info["new_file_first_date"] == DATES[65].isoformat()


def test_a_root_with_no_stored_roll_uses_min_overlap_alone():
    rolls = {100: 30.0}
    raw = path(rolls)
    stored = stored_json(raw, rolls, 79)
    assert stored["rolls"] == []
    a, r = new_frames(raw, rolls, 60)                                 # overlap exactly 20
    imp, info = fi.import_root("ES", a, r, stored)
    assert info["overlap_days"] == 20 and imp.returns == pytest.approx(full_import(raw, rolls).returns, rel=1e-15)


def test_the_per_root_next_export_lines_and_the_one_window(tmp_path):
    out = tmp_path / "futures"
    out.mkdir()
    raw = path(ROLLS)
    (out / "ES.json").write_text(json.dumps(stored_json(raw, ROLLS, 99)), encoding="utf-8")
    dxy = fi.import_dxy(fi.pd.DataFrame({"close": [100.0 + i / 16 for i in range(100)]}, index=DATES[:100]))
    (out / "DXY.json").write_text(json.dumps(dxy), encoding="utf-8")
    es = min(fc.shift(DATES[99], -20), fc.shift(DATES[70], -5))
    dx = fc.shift(DATES[99], -20)
    lines = fi.next_export_lines(out)
    assert lines[0] == fi.NEXT_EXPORT_HEAD
    assert (f"  ES: export from on or before {es.isoformat()} (latest stored roll {DATES[70].isoformat()} − 5; "
            f"stored to {DATES[99].isoformat()})") in lines
    assert f"  DXY: export from on or before {dx.isoformat()} (no stored roll; stored to {DATES[99].isoformat()})" in lines
    assert "  NQ: no store yet: a full-history export" in lines
    assert lines[-1] == f"One window for every file: start on or before {min(es, dx).isoformat()}."


def test_every_stored_root_has_a_roll():
    stored = [fi.load_stored(k) for k in fc.ROOTS]
    if any(s is None for s in stored):
        pytest.skip("data/futures/ not imported on this machine (git-ignored)")
    assert all(s["rolls"] for s in stored)                        # 126(2): no root falls back to MIN_OVERLAP alone
