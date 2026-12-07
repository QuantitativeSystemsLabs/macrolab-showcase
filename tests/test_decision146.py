"""Decision 146: `vix`'s shown stored date is what the placed file holds, Cboe's own date kept as `publisher_last` (1);
the Regression model section opens on NQ (3)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from macrolab import app as web
from macrolab import lab1_refresh as l1
from macrolab import risk
from macrolab import update as up

from test_decision143 import at, env, run   # noqa: F401  (the synthetic Lab 1 world and its fixture)

ROOT = Path(__file__).resolve().parents[1]


# ---- 146(1) ----------------------------------------------------------------------------------------------------------

def test_vix_shows_the_placed_files_date_not_cboes(env):
    run(env, ["lab1_yahoo"])
    cal = l1.spy_calendar(env.factors_dir)
    rows = ["DATE,OPEN,HIGH,LOW,CLOSE"] + [f"{d:%m/%d/%Y},1,1,1,{20 + i * 0.1:.2f}" for i, d in enumerate(cal)]
    rows.append("11/26/2026,1,1,1,26.80")                               # Cboe's holiday row
    lv = l1.parse_cboe_vix("\n".join(rows) + "\n")
    items, last = l1.build_vix(lv, cal, env.factors_dir)
    assert last == {"VIX": cal[-1].strftime("%Y-%m-%d")}                 # the placed file's last date
    assert l1.publisher_last_vix(lv) == {"VIX": "2026-11-26"}           # Cboe's own date, kept, never shown


def test_vix_meta_keeps_publisher_last_and_the_shown_date_is_held(env):
    def jp_http(url, dest):
        cal = l1.spy_calendar(env.factors_dir)
        rows = ["DATE,OPEN,HIGH,LOW,CLOSE"] + [f"{d:%m/%d/%Y},1,1,1,{20 + i * 0.1:.2f}" for i, d in enumerate(cal)]
        rows.append("11/26/2026,1,1,1,26.80")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("\n".join(rows) + "\n", encoding="utf-8")
        return 200
    env.jp_http = jp_http
    run(env, ["lab1_yahoo", "vix"])
    meta = up.read_meta(l1.meta_path("vix", env.factors_dir))
    assert meta["publisher_last"] == {"VIX": "2026-11-26"} and meta["series_last"] == {"VIX": "2026-11-25"}
    assert up.last_stored("vix", env) == "2026-11-25"
    rows = {e["source"]: e for e in up.freshness(env, at(2026, 11, 27, 12))}
    assert rows["vix"]["last_stored"] == "2026-11-25" and rows["vix"]["status"] == "up to date"


def test_stored_data_vix_shows_2026_11_25():
    """This machine's stored files (skipped where Lab 1's git-ignored files are absent)."""
    held = l1.stored_last("vix")
    if held is None:
        pytest.skip("Lab 1's vixcls.csv is not built on this machine (decision 143(4))")
    rows = {e["source"]: e for e in up.freshness(now=at(2026, 11, 27, 12))}
    assert rows["vix"]["last_stored"] == held
    meta = up.read_meta(l1.meta_path("vix", Path(l1.sr.FACTORS_DIR)))
    if meta.get("publisher_last"):
        assert meta["publisher_last"]["VIX"] >= held


def test_held_date_falls_back_to_the_meta_when_a_file_is_missing(env, tmp_path):
    assert l1.stored_last("vix", tmp_path / "s", tmp_path / "f") is None


# ---- 146(3) ----------------------------------------------------------------------------------------------------------

def test_the_page_default_instrument_is_nq():
    core = (ROOT / "static/js/factors_l32_core.js").read_text(encoding="utf-8")
    assert 'export const DEFAULT_EX = "NQ";' in core and "ex: DEFAULT_EX," in core
    assert 'ex: p.get("ex") || DEFAULT_EX,' in core


def test_default_page_exposure_call_answers_nq_on_equity():
    if not (risk.FUTURES_DIR / "NQ.json").exists() or not (risk.FUTURES_DIR / "ES.json").exists():
        pytest.skip("no local futures import (git-ignored; built on each machine)")
    c = TestClient(web.app)
    j = c.get("/api/factors/exposure?window=252&freq=daily&cl=true&series=NQ&fs=equity&to=2026-11-24").json()   # 147: pinned
    assert j["key"] == "NQ" and j["n"] == 247  # 147(b): 235 before DXY's holiday rows were dropped
    b = {x["factor"]: x["beta"] for x in j["coefficients"] if x["lag"] == 0}
    assert list(b) == ["equity"]
    assert b["equity"] == pytest.approx(1.4464, rel=1e-4)   # 147(b): 1.4593 before
