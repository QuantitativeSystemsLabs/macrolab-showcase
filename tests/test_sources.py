"""L2-5c-1: parsers for the ONS series CSVs, the ONS previous-versions pages and Eurostat JSON-stat answers. Fixtures
are trimmed copies of the samples downloaded with Anvith's approval on 2026-11-21 (and one hand-made JSON-stat file
for status flags, which no sample carried)."""

from __future__ import annotations

import datetime as dt
import json
import math
from pathlib import Path

import pandas as pd
import pytest

from macrolab.sources import eurostat as es
from macrolab.sources import ons

ONS = Path(__file__).parent / "fixtures" / "ons"
ES = Path(__file__).parent / "fixtures" / "eurostat"


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# ONS series CSV
# ---------------------------------------------------------------------------

def test_ons_monthly_series_with_annual_and_quarterly_blocks():
    s = ons.parse_series_csv(read(ONS / "d7g7_mm23_current.csv"))
    assert (s.cdid, s.dataset, s.unit) == ("D7G7", "MM23", "%")
    assert s.title == "CPI ANNUAL RATE 00: ALL ITEMS 2015=100"
    assert s.release_date == dt.date(2026, 11, 18) and s.next_release == "16 December 2026"
    assert s.frequencies() == ["A", "Q", "M"]
    assert s.annual.index[0] == pd.Period("1989", "Y") and s.annual[pd.Period("1989", "Y")] == 5.2
    assert s.quarterly[pd.Period("1989Q1", "Q")] == 5.0
    assert s.monthly.index[0] == pd.Period("1989-01", "M") and s.monthly[pd.Period("1989-01", "M")] == 4.9
    assert s.monthly.index[-1] == pd.Period("2026-10", "M") and s.monthly.iloc[-1] == 3.6


def test_ons_quarterly_only_series_from_two_datasets():
    pn2 = ons.parse_series_csv(read(ONS / "ihyq_pn2_current.csv"))
    qna = ons.parse_series_csv(read(ONS / "ihyq_qna_current.csv"))
    assert pn2.frequencies() == ["Q"] and qna.frequencies() == ["Q"]
    assert (pn2.dataset, pn2.release_date) == ("PN2", dt.date(2026, 11, 12))
    assert (qna.dataset, qna.release_date) == ("QNA", dt.date(2026, 9, 30))
    assert pn2.quarterly.index[0] == pd.Period("1955Q2", "Q")
    assert pn2.quarterly.index[-1] == pd.Period("2026Q3", "Q") and pn2.quarterly.iloc[-1] == 0.7   # first estimate
    assert qna.quarterly.index[-1] == pd.Period("2026Q2", "Q") and qna.quarterly.iloc[-1] == 0.5


def test_ons_previous_versions_carry_their_own_release_date():
    v132 = ons.parse_series_csv(read(ONS / "d7g7_mm23_v132.csv"))
    v66 = ons.parse_series_csv(read(ONS / "d7g7_mm23_v66.csv"))
    v1 = ons.parse_series_csv(read(ONS / "d7g7_mm23_v1.csv"))
    assert (v132.release_date, v132.monthly.index[-1]) == (dt.date(2026, 10, 21), pd.Period("2026-09", "M"))
    assert (v66.release_date, v66.monthly.index[-1]) == (dt.date(2021, 4, 21), pd.Period("2021-03", "M"))
    assert (v1.release_date, v1.monthly.index[-1]) == (dt.date(2015, 10, 13), pd.Period("2015-09", "M"))
    assert v1.unit == "" and v1.title.startswith("CPI All Items: Percentage change over 12 months")
    assert ons.parse_series_csv(read(ONS / "ihyq_pn2_v46.csv")).release_date == dt.date(2026, 8, 13)
    assert ons.parse_series_csv(read(ONS / "ihyq_qna_v44.csv")).release_date == dt.date(2026, 6, 30)


def test_ons_missing_value_and_bad_files():
    text = read(ONS / "mgsx_lms_current.csv").replace('"1971","4.1"', '"1971",""')
    s = ons.parse_series_csv(text)
    assert math.isnan(s.annual[pd.Period("1971", "Y")]) and s.cdid == "MGSX"
    with pytest.raises(ons.OnsError, match="unexpected row"):
        ons.parse_series_csv(text + '"2026 W45","1.0"\n')
    with pytest.raises(ons.OnsError, match="not an ONS series CSV"):
        ons.parse_series_csv('"1971","4.1"\n')


def test_ons_previous_versions_list():
    vs = ons.parse_previous_list(read(ONS / "d7g7_mm23_previous.html"))
    by = {v.version: v for v in vs}
    assert [v.version for v in vs] == [132, 131, 66, 65, 46, 45, 2, 1]                        # newest first, as listed
    assert by[132].superseded == dt.date(2026, 11, 18) and by[131].superseded == dt.date(2026, 10, 21)
    assert by[65].superseded == dt.date(2021, 4, 21) and by[1].superseded == dt.date(2015, 12, 15)
    assert by[132].reason == "Scheduled update/revision"
    assert by[132].csv_url == ("https://www.ons.gov.uk/generator?format=csv&uri="
                               "/economy/inflationandpriceindices/timeseries/d7g7/mm23/previous/v132")
    with pytest.raises(ons.OnsError):
        ons.parse_previous_list("<html>no table</html>")


def test_superseded_date_is_the_next_versions_release_date():
    """Decision 54(3): the list's "Date superseded" of v(N-1) equals the release date inside vN's CSV, and vN's own
    superseded date is later than its release date."""
    vs = {v.version: v for v in ons.parse_previous_list(read(ONS / "d7g7_mm23_previous.html"))}
    v66 = ons.parse_series_csv(read(ONS / "d7g7_mm23_v66.csv"))
    v132 = ons.parse_series_csv(read(ONS / "d7g7_mm23_v132.csv"))
    assert vs[65].superseded == v66.release_date and vs[66].superseded > v66.release_date
    assert vs[131].superseded == v132.release_date
    current = ons.parse_series_csv(read(ONS / "d7g7_mm23_current.csv"))
    assert vs[132].superseded == current.release_date
    pn2 = {v.version: v for v in ons.parse_previous_list(read(ONS / "ihyq_pn2_previous.html"))}
    assert pn2[46].superseded == ons.parse_series_csv(read(ONS / "ihyq_pn2_current.csv")).release_date
    assert pn2[45].superseded == ons.parse_series_csv(read(ONS / "ihyq_pn2_v46.csv")).release_date


# ---------------------------------------------------------------------------
# Eurostat JSON-stat
# ---------------------------------------------------------------------------

def test_jsonstat_repeated_filter_and_row_major_order():
    df = es.parse_jsonstat(read(ES / "minr_de_fr.json"))
    assert list(df.columns) == ["freq", "unit", "coicop18", "geo", "time", "value", "status"]
    got = {(r.geo, r.time): r.value for r in df.itertuples()}
    assert got == {("DE", "2026-08"): 2.9, ("DE", "2026-09"): 3.3, ("DE", "2026-10"): 2.9,
                   ("FR", "2026-08"): 2.6, ("FR", "2026-09"): 3.4, ("FR", "2026-10"): 3.7}


def test_jsonstat_missing_positions_are_left_out():
    j = json.loads(read(ES / "une_ea21.json"))
    df = es.parse_jsonstat(j)
    assert list(df["time"]) == ["2026-08", "2026-09"]                   # 2026-10 has no value yet
    assert j["extension"]["positions-with-no-data"]["time"] == [2]
    assert es.labels(j, "geo")["EA21"].startswith("Euro area")


def test_jsonstat_vintage_dimension():
    df = es.parse_jsonstat(read(ES / "lm_vtg_ea.json"))
    assert set(df["revdate"]) == {"2026-10-30"} and df["time"].iloc[-1] == "2026-09" and len(df) == 9
    assert df["value"].iloc[-1] == 6.5


def test_jsonstat_release_dimension():
    df = es.parse_jsonstat(read(ES / "fpd_ea.json"))
    assert set(df["release"]) == {"FIN"} and len(df) == 6                # no FLS values in 2024-01..06
    minr = es.parse_jsonstat(read(ES / "minr_ea_2024.json"))
    assert list(df["value"]) == list(minr["value"])                      # equal in all six months (A2 question 6)


def test_jsonstat_status_flags():
    # Hand-made (JSON-stat 2.0 allows status as an object by position, an array, or one string for all).
    base = {"class": "dataset", "id": ["geo", "time"], "size": [1, 3],
            "dimension": {"geo": {"category": {"index": {"EA": 0}}},
                          "time": {"category": {"index": {"2026-08": 0, "2026-09": 1, "2026-10": 2}}}},
            "value": {"0": 2.1, "1": 2.2, "2": 2.0}}
    df = es.parse_jsonstat({**base, "status": {"2": "p"}})
    assert list(df["status"]) == [None, None, "p"]
    assert list(es.parse_jsonstat({**base, "status": ["e", None, None]})["status"]) == ["e", None, None]
    assert set(es.parse_jsonstat({**base, "status": "e"})["status"]) == {"e"}
    assert list(es.parse_jsonstat({**base, "value": [2.1, None, 2.0]})["time"]) == ["2026-08", "2026-10"]
    with pytest.raises(es.EurostatError):
        es.parse_jsonstat({"class": "collection"})


def test_eurostat_credit():
    assert es.credit("prc_hicp_minr", "2026-11-21", "q/q annualised by MacroLab") == (
        "Source: Eurostat, prc_hicp_minr (https://doi.org/10.2908/PRC_HICP_MINR), accessed 2026-11-21; "
        "q/q annualised by MacroLab")
    assert ons.CREDIT == "Source: Office for National Statistics licensed under the Open Government Licence v.3.0"
