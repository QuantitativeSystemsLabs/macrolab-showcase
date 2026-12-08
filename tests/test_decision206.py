"""Decision 206: two additions from paths-lab's audit (tsmom-lab Part 0).

(1) a saved portfolio's revealed holdout reaches Manager Attribution (the tear sheet's `holdout`, drawn as a band on the
growth chart); an unrevealed one does not; (2) "Save and simulate" (the button's flow is in the browser test; its
address here)."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from macrolab import factors as fx
from macrolab import portfolio as pf
from macrolab import series as sr
from macrolab import tearsheet as ts

ROOT = Path(__file__).resolve().parent.parent
needs_lab1 = pytest.mark.skipif(not fx.factor_path("dtb3").exists() or not all(sr.exists(k) for k in ("spy", "agg")),
                                reason="the Lab 1 files are local and git-ignored")
CFG = {"inputs": ["spy", "agg"], "rule": "equal", "rebalance": "monthly", "holdout_from": "2025-01-01",
       "holdout_to": "2026-10-30"}


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("MACROLAB_PORTFOLIO_DIR", str(tmp_path / "pf"))


@needs_lab1
def test_the_band_after_a_reveal_and_none_before(store):
    pf.save_portfolio(CFG, "Band", "band")
    t = ts.tearsheet("pf-band", view="daily", window="full")
    assert t["holdout"] is None and t["growth"]["dates"][-1] < "2025-01-01"
    r = pf.reveal(CFG)
    pf.save_portfolio(CFG, "Band", "band", replace=True)
    t = ts.tearsheet("pf-band", view="daily", window="full")
    st = pf.load_study()
    assert t["holdout"]["from"] >= "2025-01-01" and t["holdout"]["to"] <= "2026-10-30"
    assert t["holdout"]["revealed_utc"] == st["reveals"][-1]["time"] and r["reveals"] == 1
    assert t["growth"]["dates"][-1] == t["holdout"]["to"]


@needs_lab1
def test_a_portfolio_without_a_holdout_has_no_band(store):
    pf.save_portfolio({k: v for k, v in CFG.items() if not k.startswith("holdout")}, "Plain", "plain")
    assert ts.tearsheet("pf-plain", view="daily", window="full")["holdout"] is None


def test_the_band_drawn_and_the_simulate_address():
    script = r"""
import { holdoutBand } from "./static/js/chart.js";
import { simulateHref } from "./static/js/portfolio_core.js";
const t = (s) => Date.parse(s + "T00:00:00Z");
const x = (v) => (v - t("2024-01-01")) / 86400000;
const band = holdoutBand({from: "2025-01-01", to: "2025-12-31", revealed_utc: "2026-12-07T15:20:00Z"},
                         t("2024-01-01"), t("2026-01-01"), x, 16, 300);
console.log(band.includes("holdout, revealed 2026-12-07") && band.includes('x="366.00"') ? "BAND" : "NO " + band);
console.log(holdoutBand(null, 0, 1, x, 0, 1) === "" ? "NONE" : "BAD");
console.log(holdoutBand({from: "2030-01-01", to: "2030-02-01"}, t("2024-01-01"), t("2026-01-01"), x, 0, 1) === ""
            ? "OUTSIDE" : "BAD");
console.log(simulateHref("pf-a b"));
"""
    out = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT, capture_output=True, text=True)
    assert out.stdout.split() == ["BAND", "NONE", "OUTSIDE", "/research/paths?key=pf-a%20b"], out.stderr
