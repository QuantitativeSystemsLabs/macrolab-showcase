"""L2-6a (build spec decision 64): US real and UK real and implied-inflation curves, on synthetic fixtures (no network).

Fixture values are made up; the file layouts copy the published ones (Treasury real CSV: Date, "5 YR" … "30 YR",
MM/DD/YYYY, newest first; Bank of England GLC workbooks: sheet "4. spot curve" with a "years:" row)."""

import datetime as dt
import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from macrolab import curves as cv
from macrolab import curves_real as cr
from macrolab import update as up
from tests.test_update import NY, at, make_env

HEADER = 'Date,"5 YR","7 YR","10 YR","20 YR","30 YR"\n'


def us_csv(rows: list[tuple[str, list]], header: str = HEADER) -> str:
    return header + "".join(f"{d},{','.join('' if v is None else str(v) for v in vals)}\n" for d, vals in rows)


# ---------------------------------------------------------------------------
# US parser
# ---------------------------------------------------------------------------

def test_us_real_parser_newest_first_to_sorted_percent():
    df, extra = cr.parse_us_real(us_csv([("11/19/2026", [2.64, 2.76, 2.88, 3.12, 3.24]),
                                         ("11/18/2026", [2.66, 2.76, 2.88, 3.12, 3.25])]))
    assert list(df.columns) == ["5Y", "7Y", "10Y", "20Y", "30Y"] and extra == []
    assert list(df.index.strftime("%Y-%m-%d")) == ["2026-11-18", "2026-11-19"]
    assert df.loc["2026-11-19", "10Y"] == 2.88


def test_us_real_extra_and_missing_columns_are_kept_and_reported():
    old = 'Date,"5 YR","7 YR","10 YR","20 YR"\n'
    df, extra = cr.parse_us_real(us_csv([("01/03/2003", [1.9, 2.1, 2.3, 2.6])], old))
    assert list(df.columns) == ["5Y", "7Y", "10Y", "20Y"] and extra == []          # no 30-year column: missing
    df, extra = cr.parse_us_real(us_csv([("01/03/2003", [1.5, 1.9, 2.1, 2.3, 2.6, 2.8])],
                                        'Date,"2 YR","5 YR","7 YR","10 YR","20 YR","30 YR"\n'))
    assert extra == ["2Y"] and "2Y" in df.columns                                   # kept, never dropped
    df, _ = cr.parse_us_real(us_csv([("01/03/2003", [None, 1.9, 2.1, None, 2.6])]))
    assert np.isnan(df.loc["2003-01-03", "5Y"]) and np.isnan(df.loc["2003-01-03", "20Y"])


def test_us_real_archive_layout_lowercase_header_and_iso_dates():
    df, _ = cr.parse_us_real('date,5 yr,7 yr,10 yr,20 yr,30 yr\n2023-12-29,1.9,1.9,1.9,2.0,2.1\n')
    assert list(df.columns) == ["5Y", "7Y", "10Y", "20Y", "30Y"] and df.index[0] == pd.Timestamp("2023-12-29")
    with pytest.raises(cv.CurveError, match="unreadable"):
        cr.parse_us_real('date,5 yr\n29.12.2023,1.9\n')


@pytest.mark.parametrize("header", ['Date,"5 YR","LT Real Average"\n', 'When,"5 YR"\n'])
def test_us_real_unknown_columns_refuse_the_file(header):
    with pytest.raises(cv.CurveError):
        cr.parse_us_real(header + "11/19/2026,2.6,1\n")


def test_archive_link_read_from_the_page():
    page = ('<a href="/system/files/276/par-real-yield-curve-rates-2003-2009.csv">2003-2009</a>'
            '<a href="/system/files/276/par-real-yield-curve-rates-2003-2023.csv">2003-2023</a>')
    assert cr.archive_link(page) == "https://home.treasury.gov/system/files/276/par-real-yield-curve-rates-2003-2023.csv"
    with pytest.raises(cv.CurveError, match="not linked"):
        cr.archive_link('<a href="/x.csv">x</a>')


def test_us_real_url_uses_the_real_type():
    assert "type=daily_treasury_real_yield_curve" in cr.US_REAL_URL.format(year=2026)
    assert "/2026/" in cr.US_REAL_URL.format(year=2026)


# ---------------------------------------------------------------------------
# BoE parser
# ---------------------------------------------------------------------------

def boe_xlsx(title: str, years: list[float], rows: list[tuple], value_row: list | None = None) -> bytes:
    import openpyxl
    wb = openpyxl.Workbook()
    wb.active.title = "info"
    ws = wb.create_sheet("4. spot curve")
    ws.append([None, title])
    ws.append([])
    ws.append(["Maturity"])
    ws.append(["years:", *years])
    ws.append(["#VALUE!", *(value_row or [None] * len(years))])
    for d, vals in rows:
        ws.append([d, *vals])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def boe_zip(path: Path, files: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    return path


GRID = [2.5, 3, 5, 10, 20, 30, 40]


def test_boe_parser_skips_the_value_error_row(tmp_path):
    x = boe_xlsx("UK implied inflation spot curve", GRID,
                 [(dt.datetime(2026, 11, 19), [3.8, 3.7, 3.4, 3.18, 3.1, 3.05, 3.0])],
                 value_row=[9.9] * len(GRID))                            # the stray row with numbers
    z = boe_zip(tmp_path / "latest.zip", {"GLC Inflation daily data current month.xlsx": x})
    df, grids = cr.parse_boe_kind(z, "inflation")
    assert len(df) == 1 and df.loc["2026-11-19", "10Y"] == 3.18 and 9.9 not in df.to_numpy()
    assert grids == {"GLC Inflation daily data current month.xlsx": ["2.5Y", "3Y", "5Y", "10Y", "20Y", "30Y", "40Y"]}


def test_boe_archive_with_a_differing_grid_joins_by_name(tmp_path):
    old = boe_xlsx("UK implied real spot curve", [2.5, 5, 10, 25], [(dt.datetime(1985, 1, 2), [3.1, 3.2, 3.3, 3.4])])
    new = boe_xlsx("UK implied real spot curve", GRID, [(dt.datetime(2026, 11, 2), [0.7, 0.9, 1.3, 2.1, 2.6, 2.8, 2.9])])
    z = boe_zip(tmp_path / "glcrealddata.zip", {"GLC Real daily data_1985 to 1989.xlsx": old,
                                                "GLC Real daily data_2025 to present.xlsx": new,
                                                "readme.txt": b"not a workbook"})
    df, grids = cr.parse_boe_kind(z, "real")
    assert grids["GLC Real daily data_1985 to 1989.xlsx"] == ["2.5Y", "5Y", "10Y", "25Y"]
    assert df.loc["1985-01-02", "25Y"] == 3.4 and np.isnan(df.loc["1985-01-02", "40Y"])
    assert df.loc["2026-11-02", "10Y"] == 2.1 and np.isnan(df.loc["2026-11-02", "25Y"])
    with pytest.raises(cv.CurveError, match="no inflation workbook"):
        cr.parse_boe_kind(z, "inflation")


def test_nominal_minus_real_equals_inflation_on_fixtures():
    idx = pd.DatetimeIndex(["2026-11-18", "2026-11-19"], name="date")
    real = pd.DataFrame({"5Y": [1.5, 1.54], "10Y": [2.1, 2.12], "20Y": [2.5, 2.52], "30Y": [2.6, 2.61]}, index=idx)
    infl = pd.DataFrame({"5Y": [3.41, 3.40], "10Y": [3.18, 3.181113133934735], "20Y": [3.1, 3.11], "30Y": [3.0, 3.02]},
                        index=idx)
    nominal = real + infl
    chk = cr.fisher_check(nominal, real, infl)
    assert chk["max_abs_pp"] < 1e-9 and chk["dates_compared"] == 2 and chk["over_0_01"] == []
    nominal.loc["2026-11-19", "10Y"] += 0.02
    chk = cr.fisher_check(nominal, real, infl)
    assert chk["at"]["date"] == "2026-11-19" and chk["at"]["tenor"] == "10Y"
    assert chk["over_0_01"] == [{"date": "2026-11-19", "tenor": "10Y", "gap_pp": pytest.approx(0.02)}]


def test_tenor_history_first_last_and_gaps():
    idx = pd.DatetimeIndex(["2003-01-02", "2003-01-03", "2003-01-06", "2003-01-07", "2003-01-08"], name="date")
    df = pd.DataFrame({"5Y": [1, 1, 1, 1, 1], "30Y": [np.nan, 2, np.nan, np.nan, 2], "20Y": [np.nan] * 4 + [3.0]},
                      index=idx)
    h = cr.tenor_history(df)
    assert h["5Y"] == {"first": "2003-01-02", "last": "2003-01-08", "gaps": []}
    assert h["30Y"]["first"] == "2003-01-03" and h["30Y"]["gaps"] == [{"from": "2003-01-06", "to": "2003-01-07", "dates": 2}]
    assert h["20Y"] == {"first": "2003-01-08", "last": "2003-01-08", "gaps": []}


# ---------------------------------------------------------------------------
# Fetch and store (fake downloader)
# ---------------------------------------------------------------------------

def fake_us_get(calls):
    page = '<a href="/system/files/276/par-real-yield-curve-rates-2003-2023.csv">2003-2023</a>'
    files = {"interest-rates-data-csv-archive": page,
             "par-real-yield-curve-rates-2003-2023.csv": us_csv([("12/29/2023", [1.9, 1.9, 1.9, 2.0, 2.1]),
                                                                 ("01/02/2003", [2.0, 2.2, 2.4, 2.7, None])]),
             "2024/all": us_csv([("12/31/2024", [1.8, 1.9, 2.0, 2.2, 2.3])]),
             "2025/all": us_csv([("12/31/2025", [1.4, 1.6, 1.9, 2.3, 2.6])]),
             "2026/all": us_csv([("11/19/2026", [2.64, 2.76, 2.88, 3.12, 3.24])])}

    def get(url, dest):
        calls.append(url)
        key = next(k for k in files if k in url)
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_text(files[key], encoding="utf-8")
        return Path(dest)
    return get


def test_fetch_us_real_reads_the_archive_page_then_one_request_per_file(tmp_path):
    calls = []
    r = cr.fetch_us_real(curves_dir=tmp_path, today=dt.date(2026, 11, 21), get=fake_us_get(calls))
    assert len(calls) == 5 and calls[0] == cr.US_REAL_ARCHIVE_PAGE
    assert calls[1] == "https://home.treasury.gov/system/files/276/par-real-yield-curve-rates-2003-2023.csv"
    df, meta = cv.load_curve("us_real", tmp_path)
    assert (meta["first_date"], meta["last_date"], meta["rows"]) == ("2003-01-02", "2026-11-19", 5)
    assert meta["tenor_first_valid"]["30Y"] == "2023-12-29" and r["history"]["30Y"]["first"] == "2023-12-29"
    assert "most recently auctioned TIPS" in meta["as_stated"]["construction"] and "assumed" in meta["publication_rule"]
    # Byte-stable: the same files again change nothing but the retrieval time in the meta.
    before = (tmp_path / "us_real.csv").read_bytes()
    cr.fetch_us_real(curves_dir=tmp_path, today=dt.date(2026, 11, 21), get=fake_us_get([]))
    assert (tmp_path / "us_real.csv").read_bytes() == before


def test_fetch_us_real_stops_on_the_first_error(tmp_path):
    calls = []

    def get(url, dest):
        calls.append(url)
        raise cv.CurveError("download failed (22): HTTP 403")
    with pytest.raises(cv.CurveError, match="403"):
        cr.fetch_us_real(curves_dir=tmp_path, get=get)
    assert calls == [cr.US_REAL_ARCHIVE_PAGE] and not (tmp_path / "us_real.csv").exists()


def write_uk_dir(tmp_path):
    d = tmp_path / "in" / "uk_real"
    d.mkdir(parents=True)
    days = [dt.datetime(2026, 10, 29), dt.datetime(2026, 10, 30)]
    boe_zip(d / "glcrealddata.zip", {"GLC Real daily data_2025 to present.xlsx":
                                     boe_xlsx("UK implied real spot curve", GRID, [(days[0], [0.7] * 7), (days[1], [0.8] * 7)])})
    boe_zip(d / "glcinflationddata.zip", {"GLC Inflation daily data_2025 to present.xlsx":
                                          boe_xlsx("UK implied inflation spot curve", GRID,
                                                   [(days[0], [3.5] * 7), (days[1], [3.6] * 7)])})
    latest = boe_zip(tmp_path / "latest.zip", {
        "GLC Real daily data current month.xlsx": boe_xlsx("real", GRID, [(dt.datetime(2026, 11, 2), [0.74] * 7)]),
        "GLC Inflation daily data current month.xlsx": boe_xlsx("inflation", GRID, [(dt.datetime(2026, 11, 2), [3.92] * 7)]),
        "GLC Nominal daily data current month.xlsx": boe_xlsx("nominal", [0.5, *GRID], [(dt.datetime(2026, 11, 2), [4.2] * 8)])})
    return tmp_path / "in", latest


def test_fetch_uk_real_from_dir_with_the_latest_zip(tmp_path):
    src, latest = write_uk_dir(tmp_path)
    out = cr.fetch_uk_real(from_dir=src, curves_dir=tmp_path / "curves", latest_zip=latest)
    real, meta = cv.load_curve("uk_real", tmp_path / "curves")
    infl, imeta = cv.load_curve("uk_inflation", tmp_path / "curves")
    assert (out["uk_real"]["first"], out["uk_real"]["last"]) == ("2026-10-29", "2026-11-02")
    assert real.loc["2026-11-02", "10Y"] == 0.74 and infl.loc["2026-11-02", "10Y"] == 3.92
    assert "continuously compounded" in meta["convention_as_stated"] and "CPIH in February 2030" in meta["rpi_reform_caveat"]
    assert imeta["type"].startswith("RPI implied inflation (BoE), zero-coupon, continuously compounded")
    assert meta["tenor_first_valid"]["40Y"] == "2026-10-29"


# ---------------------------------------------------------------------------
# Refresh
# ---------------------------------------------------------------------------

def seed_us_real(env):
    idx = pd.DatetimeIndex(["2026-11-18", "2026-11-19"], name="date")
    df = pd.DataFrame({"5Y": [2.66, 2.64], "7Y": [2.76, 2.76], "10Y": [2.88, 2.88], "20Y": [3.12, 3.12],
                       "30Y": [3.25, 3.24]}, index=idx)
    up.write_files(cr.store_items("us_real", df, dict(cr.US_META), env.curves_dir))


def test_us_real_refresh_one_request_and_merge(tmp_path):
    calls = []

    def fetch(url, dest):
        calls.append(url)
        Path(dest).write_text(us_csv([("11/20/2026", [2.6, 2.7, 2.85, 3.1, 3.2]), ("11/19/2026", [2.64, 2.76, 2.88, 3.12, 3.24]),
                                      ("11/18/2026", [2.66, 2.76, 2.88, 3.12, 3.25])]), encoding="utf-8")
        return Path(dest)
    env = make_env(tmp_path, fetch=fetch, now=at(2026, 11, 20, 18, 30))
    seed_us_real(env)
    assert len(up.plan("us_real", env, env.now())) == 1
    res = up.run("cli", sources=["us_real"], env=env, on_line=lambda s: None)
    o = res.outcomes[0]
    assert (o.status, o.rows_added, o.requests) == ("ok", 1, 1) and "type=daily_treasury_real_yield_curve" in calls[0]
    assert cv.load_curve("us_real", env.curves_dir)[1]["last_date"] == "2026-11-20"


def test_us_real_refresh_refuses_a_download_missing_a_stored_date(tmp_path):
    def fetch(url, dest):
        Path(dest).write_text(us_csv([("11/20/2026", [2.6, 2.7, 2.85, 3.1, 3.2]), ("11/18/2026", [2.66, 2.76, 2.88, 3.12, 3.25])]),
                              encoding="utf-8")
        return Path(dest)
    env = make_env(tmp_path, fetch=fetch, now=at(2026, 11, 20, 18, 30))
    seed_us_real(env)
    before = (env.curves_dir / "us_real.csv").read_bytes()
    res = up.run("cli", sources=["us_real"], env=env, on_line=lambda s: None)
    assert res.outcomes[0].status == "FAILED" and "misses 1 stored date" in res.outcomes[0].reason
    assert (env.curves_dir / "us_real.csv").read_bytes() == before


def test_us_real_waits_for_its_history(tmp_path):
    env = make_env(tmp_path, now=at(2026, 11, 20, 18, 30))
    assert up.decide("us_real", env, env.now()) == (
        False, "not stored yet (the history comes from fetch-curves --country us_real)")


def seed_uk(env, tmp_path):
    src, latest = write_uk_dir(tmp_path)
    cr.fetch_uk_real(from_dir=src, curves_dir=env.curves_dir)
    idx = pd.DatetimeIndex(["2026-10-29", "2026-10-30"], name="date")
    nominal = pd.DataFrame({cv._label(y): [4.2, 4.3] for y in [0.5, *GRID]}, index=idx)
    (env.curves_dir / "uk.csv").write_bytes(cv.curve_bytes(nominal))
    (env.curves_dir / "uk.meta.json").write_text(json.dumps({**cv.curve_meta_fields(nominal),
                                                             "last_update": {"archive_month": "2026-11"}}), encoding="utf-8")
    return latest


def test_uk_plan_counts(tmp_path):
    env = make_env(tmp_path, now=at(2026, 11, 23, 13))
    names = lambda: [n for n, _ in up.plan("uk", env, env.now())]
    (env.curves_dir / "uk.meta.json").write_text(json.dumps({"last_date": "2026-11-19",
                                                             "last_update": {"archive_month": "2026-11"}}), encoding="utf-8")
    assert names() == ["latest-yield-curve-data.zip"]                       # no real data stored: as before
    env.now = lambda: at(2026, 12, 3, 13)                                   # archive day (3rd business day)
    assert names() == ["glcnominalddata.zip", "latest-yield-curve-data.zip"]
    seed_uk(env, tmp_path)
    env.now = lambda: at(2026, 11, 23, 13)
    assert names() == ["latest-yield-curve-data.zip"]                       # daily: 0 extra requests
    env.now = lambda: at(2026, 12, 3, 13)
    assert names() == ["glcnominalddata.zip", "glcrealddata.zip", "glcinflationddata.zip",
                       "latest-yield-curve-data.zip"]                       # archive day: 2 extra


def test_uk_refresh_updates_real_and_inflation_from_the_latest_zip(tmp_path):
    env = make_env(tmp_path, now=at(2026, 11, 23, 13))
    latest = seed_uk(env, tmp_path)
    calls = []

    def fetch(url, dest):
        calls.append(url)
        Path(dest).write_bytes(Path(latest).read_bytes())
        return Path(dest)
    env.fetch = fetch
    res = up.run("cli", sources=["uk"], force=True, env=env, on_line=lambda s: None)
    o = res.outcomes[0]
    assert o.status == "ok" and o.requests == 1 and calls == [cv.BOE_LATEST_URL]
    assert cv.load_curve("uk_real", env.curves_dir)[0].index[-1] == pd.Timestamp("2026-11-02")
    assert cv.load_curve("uk_inflation", env.curves_dir)[1]["last_update"]["via"] == "uk"
    assert any(f.endswith("uk_real.csv") for f in o.files) and any(f.endswith("uk_inflation.csv") for f in o.files)


def test_freshness_entries(tmp_path):
    env = make_env(tmp_path, now=at(2026, 11, 23, 13))
    seed_us_real(env)
    seed_uk(env, tmp_path)
    f = {x["source"]: x for x in up.freshness(env, env.now())}
    assert f["us_real"]["last_stored"] == "2026-11-19" and f["us_real"]["rule_basis"] == "assumed"
    assert f["uk_real"]["refreshed_by"] == "uk" and f["uk_real"]["last_stored"] == "2026-10-30"
    assert f["uk_inflation"]["chart"] == "uk_inflation"
