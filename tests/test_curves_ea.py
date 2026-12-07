"""Roadmap item 16b, Part B (decision 102(5)): the ECB euro-area curves (dataset YC), source ecb_yc."""

import datetime as dt
from pathlib import Path

import pytest

from macrolab import curves as cv
from macrolab import curves_basis as cb
from macrolab import curves_ea as ea
from macrolab import update as up

FIX = Path(__file__).parent / "fixtures" / "ecb_yc"


def u(*a):
    return dt.datetime(*a, tzinfo=dt.timezone.utc)


def text(kind):
    return (FIX / f"ea_{kind}.csv").read_text(encoding="utf-8")


def test_url_is_one_multi_key_request_per_curve():
    assert ea.url("all") == ("https://data-api.ecb.europa.eu/service/data/YC/B.U2.EUR.4F.G_N_C.SV_C_YM."
                             "SR_3M+SR_6M+SR_1Y+SR_2Y+SR_3Y+SR_5Y+SR_7Y+SR_10Y+SR_15Y+SR_20Y+SR_25Y+SR_30Y"
                             "?format=csvdata&detail=dataonly")
    assert ".G_N_A.SV_C_YM." in ea.url("aaa", "2026-11-14")
    assert ea.url("aaa", "2026-11-14").endswith("&startPeriod=2026-11-14")
    assert ea.series_key("aaa", "10Y") == "YC.B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y"


def test_parser_on_the_trimmed_first_answer():
    for kind in ("all", "aaa"):
        df = ea.parse(text(kind), kind)
        assert list(df.columns) == list(ea.TENORS)
        assert [d.strftime("%Y-%m-%d") for d in df.index] == ["2004-09-06", "2004-09-07", "2026-11-20", "2026-11-23",
                                                              "2026-11-24"]
        assert not df.isna().any().any()
    assert ea.parse(text("all"), "all").loc["2026-11-24", "10Y"] == 3.9262011459
    assert ea.parse(text("aaa"), "aaa").loc["2026-11-24", "10Y"] == 3.3120809567


def test_parser_refuses_the_other_curve_a_bad_layout_and_an_empty_answer():
    with pytest.raises(cv.CurveError, match="unexpected series"):
        ea.parse(text("aaa"), "all")
    with pytest.raises(cv.CurveError, match="layout"):
        ea.parse("date,value\n2026-11-24,3\n", "all")
    with pytest.raises(cv.CurveError, match="layout"):
        ea.parse("", "all")
    with pytest.raises(cv.CurveError, match="maturity"):
        ea.parse(text("all").replace("SR_10Y", "SR_40Y"), "all")


def test_continuous_to_annual_and_the_all_minus_aaa_spread():
    assert round(ea.to_annual(3.0), 6) == 3.045453
    assert ea.to_annual(0.0) == 0.0
    assert round(ea.to_annual(-0.5), 6) == -0.498752
    assert round(float(cb.continuous_to_annual(3.0)), 6) == 3.045453
    assert round(ea.spread_bp(3.0, 2.5), 2) == 51.39       # brief C2: 100 * (3.045453 - 2.531512)
    m = cb.METHODOLOGY["ea"]
    assert m["status"] == "stated" and "exp(z / 100) - 1" in m["conversion"]


def test_comparison_basis_converts_both_curves():
    df = ea.parse(text("all"), "all")
    conv = cb.convert("ea", df)
    assert conv.annual.loc["2026-11-24", 10.0] == pytest.approx(ea.to_annual(df.loc["2026-11-24", "10Y"]), rel=1e-12)
    assert cb.convert("ea_aaa", ea.parse(text("aaa"), "aaa")).methodology["status"] == "stated"
    assert cb.PAIRS["ea-aaa"] == ("ea", "ea_aaa")


def test_expected_date_is_the_previous_weekday_after_noon_frankfurt():
    s = up.SOURCES["ecb_yc"]
    assert s.basis == "stated" and s.name == "Euro area (ECB)" and s.chart == "ea"
    assert up.expected_latest(s, u(2026, 11, 25, 10, 59)) == dt.date(2026, 11, 23)    # Wed 11:59 CET: Monday
    assert up.expected_latest(s, u(2026, 11, 25, 11, 0)) == dt.date(2026, 11, 24)     # Wed 12:00 CET: Tuesday
    assert up.expected_latest(s, u(2026, 7, 14, 10, 0)) == dt.date(2026, 7, 13)       # Tue 12:00 CEST: Monday
    assert up.expected_latest(s, u(2026, 11, 30, 10, 0)) == dt.date(2026, 11, 26)     # Mon before noon: Thursday
    assert up.expected_latest(s, u(2026, 11, 28, 12, 0)) == dt.date(2026, 11, 26)     # Saturday: Thursday (Friday's on Monday)


def test_registered_as_a_cloud_source():
    assert "ecb_yc" in up.CLOUD_SOURCES and "ecb_yc" not in up.LOCAL_SOURCES
    assert up.select_sources(["ecb_yc"], {})[0] == []                          # refused on a local machine
    assert up.select_sources(["ecb_yc"], {"GITHUB_ACTIONS": "true"}) == (["ecb_yc"], [])
    assert cv.curve_path("ea").name == "ea_all.csv" and cv.curve_path("ea_aaa").name == "ea_aaa.csv"
    assert "ea" in cv.AVAILABLE


def _env(tmp_path, answers, now=u(2026, 11, 25, 12, 0)):
    calls = []

    def fetch(url, dest):
        calls.append(url)
        body = answers(url)
        if body is None:
            raise cv.CurveError(f"download failed (22): {url} curl: (22) The requested URL returned error: 503")
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_text(body, encoding="utf-8")
        return dest
    e = up.Env(curves_dir=tmp_path / "curves", policy_dir=tmp_path / "p", macro_dir=tmp_path / "m", uk_dir=tmp_path / "u",
               ea_root=tmp_path / "ea", calendar_dir=tmp_path / "c", auctions_dir=tmp_path / "a", log_dir=tmp_path / "logs",
               lock_path=tmp_path / "x.lock", fetch=fetch, sleep=lambda s: None, now=lambda: now)
    return e, calls


def by_kind(url):
    return text("aaa") if ".G_N_A." in url else text("all")


def test_first_run_stores_both_curves_then_merges_from_the_last_date(tmp_path):
    e, calls = _env(tmp_path, by_kind)
    o = up.run("cli", sources=["ecb_yc"], env=e, on_line=lambda s: None).outcomes[0]
    assert o.status == "ok" and o.rows_added == 5 and len(calls) == 2 and "startPeriod" not in calls[0]
    for code in ("ea", "ea_aaa"):
        df, meta = cv.load_curve(code, tmp_path / "curves")
        assert meta["last_date"] == "2026-11-24" and meta["compounding"] == "continuous"
        assert meta["composition_note"] == ea.COMPOSITION_NOTE and meta["timing_note"] == ea.TIMING_NOTE
        assert meta["series"]["10Y"].startswith("YC.B.U2.EUR.4F.G_N_")
    assert (tmp_path / "curves" / "ea_all.csv").exists() and (tmp_path / "curves" / "ea_aaa.csv").exists()
    # up to date at 12:00 UTC on Wednesday (expected Tuesday): no request
    e2, calls2 = _env(tmp_path, by_kind)
    assert up.run("cli", sources=["ecb_yc"], env=e2, on_line=lambda s: None).outcomes[0].status == "skipped"
    assert calls2 == []
    # Thursday after noon: from the last stored date - 10 days; nothing new in the answer
    e3, calls3 = _env(tmp_path, by_kind, now=u(2026, 11, 26, 12, 0))
    o3 = up.run("cli", sources=["ecb_yc"], env=e3, on_line=lambda s: None).outcomes[0]
    assert o3.status == "no newer date" and all(c.endswith("&startPeriod=2026-11-14") for c in calls3)


def test_refusal_stops_the_source_and_writes_nothing(tmp_path):
    e, _ = _env(tmp_path, lambda url: None if ".G_N_A." in url else text("all"))
    o = up.run("cli", sources=["ecb_yc"], env=e, on_line=lambda s: None).outcomes[0]
    assert o.status == "FAILED" and "503" in o.reason
    assert not (tmp_path / "curves" / "ea_all.csv").exists()
    e2, _ = _env(tmp_path, lambda url: "KEY,TIME_PERIOD\n")
    o2 = up.run("cli", sources=["ecb_yc"], env=e2, on_line=lambda s: None).outcomes[0]
    assert o2.status == "FAILED" and not (tmp_path / "curves" / "ea_aaa.csv").exists()


def test_fetch_curves_from_dir(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    for k in ("all", "aaa"):
        (folder / f"ea_{k}.csv").write_text(text(k), encoding="utf-8")
    cv.fetch_country("ea", from_dir=folder, curves_dir=tmp_path / "curves")
    df, meta = cv.load_curve("ea_aaa", tmp_path / "curves")
    assert len(df) == 5 and meta["fetched_from"] == "local files (--from-dir)"
