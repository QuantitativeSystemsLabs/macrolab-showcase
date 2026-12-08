"""Decision 101(9), roadmap item 16a: France's daily CNO-TEC curve from the Banque de France Webstat export (parser,
store, local refresh, expected date, comparison basis, git-ignored storage). Synthetic CSV in the export's layout."""
import datetime as dt
import json
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from macrolab import curves as cv
from macrolab import curves_basis as cb
from macrolab import curves_fr as fr
from macrolab import update as up
from macrolab.series import PROJECT_ROOT
import needs as nd                                  # decision 214(1): skip without what a test reads

TENORS = (1, 10, 15, 2, 20, 25, 3, 30, 5, 7)              # the export's column order


def export(rows: dict[str, list[str]]) -> str:
    """A Webstat export: BOM, six header rows, semicolons, decimal comma, newest first, CRLF."""
    head = ["Titre :;" + ";".join(f"Taux de l'Echéance Constante - {n} an{'s' if n > 1 else ''}" for n in TENORS),
            "Code série :;" + ";".join(f"FM.D.FR.EUR.FR2.BB.FRMOYTEC{n}.HSTA" for n in TENORS),
            "Unité :;" + ";".join(["Pourcent (PC)"] * 10), "Magnitude :;" + ";".join(["Unités (0)"] * 10),
            "Méthode d'observation :;" + ";".join(["Fin de période (E)"] * 10),
            "Source :;" + ";".join(["Euronext (EUXT)"] * 10)]
    body = [f"{d};" + ";".join(v) for d, v in sorted(rows.items(), reverse=True)]
    return "﻿" + "\r\n".join(head + body) + "\r\n"


def row(x: float) -> list[str]:
    return [f"{x + n / 100:.3f}".replace(".", ",") for n in TENORS]


def test_parser_bom_decimal_comma_dashes_newest_first():
    text = export({"2026-11-24": row(3.0), "2026-11-23": row(3.1), "2026-11-22": ["-"] * 10,
                   "2006-10-02": row(2.0)[:7] + [""] + row(2.0)[8:]})
    df = fr.parse(text)
    assert list(df.index.strftime("%Y-%m-%d")) == ["2006-10-02", "2026-11-23", "2026-11-24"]   # ascending, no Sunday
    assert list(df.columns) == ["1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "15Y", "20Y", "25Y", "30Y"]
    assert df.loc["2026-11-24", "10Y"] == 3.1 and df.loc["2026-11-24", "1Y"] == 3.01
    assert np.isnan(df.loc["2006-10-02", "30Y"])                                               # empty cell kept empty


def test_parser_refuses_another_series_or_unit():
    good = export({"2026-11-24": row(3.0)})
    with pytest.raises(cv.CurveError):
        fr.parse(good.replace("FRMOYTEC10.HSTA", "FRMOYTEC10.XXXX"))
    with pytest.raises(cv.CurveError):
        fr.parse(good.replace("Pourcent (PC)", "Points (PT)", 1))


def test_expected_date_cet_cest_weekend():
    s = up.SOURCES["fr_tec"]
    u = lambda *a: dt.datetime(*a, tzinfo=dt.timezone.utc)
    assert up.expected_latest(s, u(2026, 11, 24, 10, 29)) == dt.date(2026, 11, 23)   # Tue 11:29 CET: Monday
    assert up.expected_latest(s, u(2026, 11, 24, 10, 31)) == dt.date(2026, 11, 24)   # Tue 11:31 CET: today
    assert up.expected_latest(s, u(2026, 7, 14, 9, 29)) == dt.date(2026, 7, 13)       # Tue 11:29 CEST
    assert up.expected_latest(s, u(2026, 7, 14, 9, 31)) == dt.date(2026, 7, 14)       # Tue 11:31 CEST
    assert up.expected_latest(s, u(2026, 11, 28, 12, 0)) == dt.date(2026, 11, 27)     # Saturday: Friday
    assert up.expected_latest(s, u(2026, 11, 23, 9, 0)) == dt.date(2026, 11, 20)      # Monday morning: Friday


def _env(tmp_path, body, code=200, now=dt.datetime(2026, 11, 24, 12, 0, tzinfo=dt.timezone.utc)):
    calls = []

    def http(url, dest):
        calls.append(url)
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_text(body, encoding="utf-8")
        return code
    e = up.Env(curves_dir=tmp_path / "curves", policy_dir=tmp_path / "p", macro_dir=tmp_path / "m", uk_dir=tmp_path / "u",
               ea_root=tmp_path / "ea", calendar_dir=tmp_path / "c", auctions_dir=tmp_path / "a", log_dir=tmp_path / "logs",
               lock_path=tmp_path / "x.lock", jp_http=http, sleep=lambda s: None, now=lambda: now)
    return e, calls


def test_local_refresh_one_request_merge_and_revision(tmp_path):
    first = fr.parse(export({"2026-11-20": row(3.0), "2026-11-23": row(3.1)}))
    cv.save_curve("fr", first, fr.meta("t"), tmp_path / "curves")
    e, calls = _env(tmp_path, export({"2026-11-20": row(3.0), "2026-11-23": row(3.2), "2026-11-24": row(3.3)}))
    res = up.run("cli", sources=["fr_tec"], env=e, on_line=lambda s: None)
    o = res.outcomes[0]
    assert o.status == "ok" and calls == [fr.URL] and (o.rows_added, o.rows_revised) == (1, 1)
    df, meta = cv.load_curve("fr", tmp_path / "curves")
    assert df.index[-1] == pd.Timestamp("2026-11-24") and df.loc["2026-11-23", "10Y"] == 3.3
    assert meta["last_date"] == "2026-11-24" and meta["convention_as_stated"] == fr.CONVENTION
    e2, calls2 = _env(tmp_path, "")                                                    # up to date: no request
    assert up.run("cli", sources=["fr_tec"], env=e2, on_line=lambda s: None).outcomes[0].status != "FAILED"
    assert calls2 == []
    e3, _ = _env(tmp_path, "", code=302, now=dt.datetime(2026, 11, 25, 12, 0, tzinfo=dt.timezone.utc))
    r3 = up.run("cli", sources=["fr_tec"], env=e3, on_line=lambda s: None)
    assert r3.outcomes[0].status == "FAILED" and "HTTP 302" in r3.outcomes[0].reason
    assert "fr_tec" in up.LOCAL_SOURCES and "fr_tec" not in up.CLOUD_SOURCES


def test_bootstrap_flat_in_flat_out_and_methodology():
    flat = pd.DataFrame([{f"{n}Y": 3.0 for n in TENORS}], index=pd.DatetimeIndex(["2026-11-24"], name="date"))
    c = cb.convert("fr", cv.order_columns(flat))
    assert float(np.nanmax(np.abs(c.annual.to_numpy() - 3.0))) < 1e-12
    assert list(c.annual.columns)[:3] == [1.0, 2.0, 3.0] and c.annual.columns[-1] == 30.0
    m = cb.METHODOLOGY["fr"]
    assert m["status"] == "approximate" and m["label"].startswith("approximate: par-treated")


@nd.needs(".git", ".gitignore")
def test_france_curve_is_git_ignored_and_italy_has_no_curve_card():
    r = subprocess.run(["git", "check-ignore", "-q", "data/curves/fr.csv"], cwd=PROJECT_ROOT)
    assert r.returncode == 0
    r = subprocess.run(["git", "check-ignore", "-q", "data/curves/fr.meta.json"], cwd=PROJECT_ROOT)
    assert r.returncode == 0
    assert "fr" in cv.AVAILABLE and "it" not in cv.COUNTRIES
