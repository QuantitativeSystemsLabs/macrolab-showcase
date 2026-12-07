"""Series file format (spec Section 4.1) and the Militia design fixture as a series."""

import copy
import json
import math

import pytest

from macrolab import cli, series, stats
from macrolab.series import SeriesError


def good():
    return {
        "slug": "demo",
        "name": "Demo Fund",
        "track": "daily",
        "frequency": "daily",
        "vehicle": "mutual_fund",
        "returns_basis": "net_of_fees",
        "currency": "USD",
        "share_class": "I",
        "source": "hand-made test data",
        "provenance": "public_daily",
        "retrieved_utc": "2026-11-19T00:00:00Z",
        "notes": "",
        "returns": [
            {"date": "2026-11-16", "r": 0.0012},
            {"date": "2026-11-17", "r": -0.0030},
            {"date": "2026-11-18", "r": 0.0},
        ],
    }


def test_good_series_has_no_warnings():
    assert series.validate(good()) == []


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda s: s.pop("provenance"), "missing fields"),
        (lambda s: s.update(provenance="13f_holdings"), "provenance"),
        (lambda s: s.update(slug="Has Spaces"), "slug"),
        (lambda s: s.update(currency="usd"), "currency"),
        (lambda s: s.update(frequency="monthly"), "daily-track"),
        (lambda s: s.update(source=" "), "source"),
        (lambda s: s.update(provenance="manual_entry", notes=""), "notes"),
        (lambda s: s.update(retrieved_utc="19 Nov 2026"), "retrieved_utc"),
        (lambda s: s.update(returns=[]), "non-empty"),
        (lambda s: s["returns"].__setitem__(1, {"date": "2026-11-16", "r": 0.0}), "duplicate"),
        (lambda s: s["returns"].__setitem__(1, {"date": "2026-11-15", "r": 0.0}), "out-of-order"),
        (lambda s: s["returns"].__setitem__(1, {"date": "2026-11-17", "r": -1.0}), "100%"),
        (lambda s: s["returns"].__setitem__(1, {"date": "2026-11-17", "r": float("nan")}), "finite"),
        (lambda s: s["returns"].__setitem__(1, {"date": "2026-11-17", "r": "0.01"}), "finite"),
        (lambda s: s["returns"].__setitem__(1, {"date": "17/11/2026", "r": 0.0}), "YYYY-MM-DD"),
    ],
)
def test_validator_rejects(mutate, message):
    s = good()
    mutate(s)
    with pytest.raises(SeriesError, match=message):
        series.validate(s)


def test_large_daily_return_is_a_warning_not_an_error():
    s = good()
    s["returns"][1]["r"] = -0.20
    warnings = series.validate(s)
    assert len(warnings) == 1 and "2026-11-17" in warnings[0]


def test_save_and_load_round_trip(tmp_path):
    s = good()
    path, warnings = series.save(s, tmp_path)
    assert warnings == []
    text = path.read_text(encoding="utf-8")
    # one return per line keeps git diffs readable
    assert '{"date": "2026-11-17", "r": -0.003}' in text
    assert series.load("demo", tmp_path) == s
    assert series.list_slugs(tmp_path) == ["demo"]


def test_load_rejects_slug_mismatch(tmp_path):
    s = good()
    series.save(s, tmp_path)
    (tmp_path / "other.json").write_text((tmp_path / "demo.json").read_text(encoding="utf-8"), encoding="utf-8")
    with pytest.raises(SeriesError, match="slug"):
        series.load("other", tmp_path)


# --- Militia design fixture as a series --------------------------------------------------

def test_militia_fixture_series_is_valid_and_labelled():
    s = cli.militia_fixture_series()
    assert series.validate(s) == []
    assert s["provenance"] == "published_table"
    assert s["vehicle"] == "fixture"
    assert "DESIGN FIXTURE" in s["notes"]
    # Feb 2021 – Oct 2026: 11 + 4×12 + 10 = 69 months
    assert len(s["returns"]) == 69
    assert s["returns"][0] == {"date": "2021-02-28", "r": 0.097}
    assert s["returns"][-1] == {"date": "2026-10-31", "r": 0.019}


def test_militia_fixture_series_compounds_to_published_totals(militia):
    s = cli.militia_fixture_series()
    by_year = {}
    for row in s["returns"]:
        by_year.setdefault(row["date"][:4], []).append(row["r"])
    for year, rs in by_year.items():
        assert stats.cumulative_return(rs) * 100 == pytest.approx(militia["published"][year], abs=0.2)
    total = stats.cumulative_return([row["r"] for row in s["returns"]]) * 100
    assert total == pytest.approx(militia["published"]["cumulative"], rel=0.01)


def test_committed_fixture_file_matches_builder():
    """data/series/militia-fixture.json must be exactly what the builder produces."""
    path = series.SERIES_DIR / "militia-fixture.json"
    if not path.exists():
        pytest.skip("fixture file not generated yet (python -m macrolab.cli fixture)")
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk == cli.militia_fixture_series()
