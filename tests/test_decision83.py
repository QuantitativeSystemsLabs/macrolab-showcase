"""Decision 83: private-fund series rebuilt locally from their committed source tables (83(1)), `source_decimals`
(83(3)) and L2-8 step 1, the collapsible source and methodology blocks (Part C). No network."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from macrolab import series as sr, sync, tearsheet as ts, update as up
from macrolab import lock as lk
from macrolab.importers import bh_macro as bh
from macrolab.importers import ensure, source_hash
from macrolab.series import PROJECT_ROOT
import needs as nd                                  # decision 214(1): skip without what a test reads


# ---------------------------------------------------------------------------
# 83(1): rebuild when missing or stale, by content hash
# ---------------------------------------------------------------------------

class Fake:
    """An importer whose source table lives in a temporary folder."""

    def __init__(self, tmp_path, fail=False):
        self.SLUG = "bh-macro-usd"
        self.SOURCE_CSV = tmp_path / "src.csv"
        shutil.copy(bh.SOURCE_CSV, self.SOURCE_CSV)
        self.SOURCE_FILES = [self.SOURCE_CSV, bh.YTD_CSV]          # decision 84(7): both tables hashed
        self.fail, self.writes = fail, 0

    def write(self, series_dir):
        if self.fail:
            raise ValueError("bad source table")
        self.writes += 1
        return bh.write(series_dir, self.SOURCE_CSV)


@nd.needs("sources/private/bh-macro-usd.csv", "sources/private/bh-macro-usd-ytd.csv")
def test_missing_then_current_then_stale(tmp_path):
    imp = Fake(tmp_path)
    d = tmp_path / "series"
    assert ensure(d, {imp.SLUG: imp}) == [{"slug": "bh-macro-usd", "action": "rebuilt", "reason": "missing"}]
    j = json.loads((d / "bh-macro-usd.json").read_text(encoding="utf-8"))
    from macrolab.importers import sources_hash
    assert j["source_sha256"] == sources_hash(imp.SOURCE_FILES) and imp.writes == 1
    before = (d / "bh-macro-usd.json").read_bytes()
    assert ensure(d, {imp.SLUG: imp})[0]["action"] == "current" and imp.writes == 1          # no write
    assert (d / "bh-macro-usd.json").read_bytes() == before
    text = imp.SOURCE_CSV.read_text(encoding="utf-8").replace("2026-10,0.41,estimated", "2026-10,0.42,estimated")
    imp.SOURCE_CSV.write_text(text, encoding="utf-8")
    res = ensure(d, {imp.SLUG: imp})[0]
    assert (res["action"], res["reason"]) == ("rebuilt", "source table changed") and imp.writes == 2
    assert json.loads((d / "bh-macro-usd.json").read_text(encoding="utf-8"))["returns"][-1]["r"] == 0.0042


def test_the_hash_ignores_line_endings(tmp_path):
    a, b = tmp_path / "a.csv", tmp_path / "b.csv"
    a.write_bytes(b"month,x\n2007-03,1\n")
    b.write_bytes(b"month,x\r\n2007-03,1\r\n")
    assert source_hash(a) == source_hash(b)


@nd.needs("sources/private/bh-macro-usd.csv", "sources/private/bh-macro-usd-ytd.csv")
def test_an_importer_error_is_reported_and_never_raised(tmp_path):
    res = ensure(tmp_path / "series", {"bh-macro-usd": Fake(tmp_path, fail=True)})
    assert res[0]["action"] == "error" and "bad source table" in res[0]["reason"]


def test_sync_rebuilds_after_the_pull_and_continues_on_error(tmp_path, monkeypatch):
    monkeypatch.setattr(lk, "LOCK_PATH", tmp_path / ".lock")
    env = up.Env(log_dir=tmp_path / "logs")

    def git(args):
        table = {"rev-parse": (0, "main"), "status": (0, ""), "fetch": (0, "")}
        if args[0] == "rev-list":
            return subprocess.CompletedProcess(args, 0, "0", "")
        code, out = table[args[0]]
        return subprocess.CompletedProcess(args, code, out, "")
    ran, lines = [], []
    runner = lambda owner, **k: ran.append(1) or up.RunResult("r", owner, "t", exit_code=0, notes=k["notes"])
    sync.refresh("scheduled", git=git, runner=runner, on_line=lines.append, env=env,
                 ensure_private=lambda: [{"slug": "bh-macro-usd", "action": "error", "reason": "ValueError: x"}])
    assert ran == [1] and any("private series bh-macro-usd" in l for l in lines)            # the sync went on
    log = next((tmp_path / "logs").glob("update-*.log")).read_text(encoding="utf-8")
    assert '"event": "private_series"' in log and '"action": "error"' in log


# ---------------------------------------------------------------------------
# 83(3): source_decimals
# ---------------------------------------------------------------------------

def test_source_decimals_reach_the_page(tmp_path, monkeypatch):
    d = tmp_path / "series"
    shutil.copytree(sr.SERIES_DIR, d, ignore=shutil.ignore_patterns("bh-macro-usd.json"))
    monkeypatch.setattr(sr, "SERIES_DIR", d)
    bh.write(d)
    assert ts.tearsheet("bh-macro-usd", series_dir=d)["source_decimals"] == 2
    assert ts.tearsheet("aqmix", series_dir=d)["source_decimals"] is None
    main = (PROJECT_ROOT / "static" / "js" / "main.js").read_text(encoding="utf-8")
    assert "current.source_decimals || 1" in main
    matrix = (PROJECT_ROOT / "static" / "js" / "matrix.js").read_text(encoding="utf-8")
    assert "return returnCell(c, edits, digits)" in matrix      # decision 92(4) adds the cell's period attribute


# ---------------------------------------------------------------------------
# L2-8 step 1: collapsible source and methodology blocks
# ---------------------------------------------------------------------------

STATIC = PROJECT_ROOT / "static"


def test_curves_section_methods_are_closed_disclosures():
    html = (STATIC / "curves.html").read_text(encoding="utf-8")
    # decision 94(5): the macro section became the Macro comparison; its Methodology is drawn by curves_macro_compare.js
    assert 'disclosure("mc-method", "Methodology"' in (STATIC / "js" / "curves_macro_compare.js").read_text(encoding="utf-8")
    keys = ["sec-curves", "sec-comparison", "sec-spreads", "sec-monthly", "sec-policy", "sec-real",
            "sec-slopes", "sec-history"]
    for k in keys:
        m = re.search(r'<details class="how disc" data-disc="%s"( open)?><summary>Methodology</summary><p class="caption"' % k, html)
        assert m and not m.group(1), k                                               # present and closed
    assert 'id="cv-note"' in re.search(r'data-disc="sec-curves">.*?</details>', html, re.S).group(0)


@pytest.mark.parametrize("path, key, label", [
    ("js/curves.js", "cv-source", "Source"), ("js/curves_compare.js", "cmp-basis", "Methodology"),
    ("js/curves_history.js", "hist-source", "Source"), ("js/curves_policy.js", "pol-source", "Source"),
    ("js/curves_breakeven.js", "be-source", "Source"), ("js/main.js", "fund-source", "Source")])
def test_dynamic_blocks_are_wrapped(path, key, label):
    js = (STATIC / path).read_text(encoding="utf-8")
    # decision 107(4): the /curves cards' Source disclosures carry the freshness dot (sourceDisclosure)
    assert f'disclosure("{key}", "{label}"' in js or (label == "Source" and f'sourceDisclosure("{key}"' in js)


def test_status_lines_stay_outside_the_disclosures():
    curves = (STATIC / "js" / "curves.js").read_text(encoding="utf-8")
    # Decision 107(4) replaces this for /curves: the freshness line is the first line inside "Source", and a coloured
    # dot carrying the full line stays visible beside "Source" (sourceDisclosure, filled by applyFreshness).
    disc = (STATIC / "js" / "disclosure.js").read_text(encoding="utf-8")
    src = disc[disc.index("export function sourceDisclosure"):]
    assert src.index("data-fresh-dot") < src.index('<p class="cv-fresh"')        # the dot in the summary, the line inside
    assert 'sourceDisclosure("cv-source", c.country' in curves
    be = (STATIC / "js" / "curves_breakeven.js").read_text(encoding="utf-8")
    assert 'sourceDisclosure("be-source", c.fresh' in be
    main = (STATIC / "js" / "main.js").read_text(encoding="utf-8")
    vis = main[main.index("const parts = ["):main.index('disclosure("fund-source"')]
    assert "Provenance:" in vis and "<strong>Estimated:</strong>" in vis                 # status stays visible
    assert 'tag.textContent = "SYNTHETIC"' in main


def test_fund_methodology_closed_and_calendar_source_wrapped():
    idx = (STATIC / "index.html").read_text(encoding="utf-8")
    assert '<details class="how rg-methodology" data-disc="rg-method">' in idx and "rg-methodology\" open" not in idx
    cal = (STATIC / "calendar.html").read_text(encoding="utf-8")
    block = re.search(r'<details class="how disc" data-disc="cal-source">.*?</details>', cal, re.S).group(0)
    assert 'id="cal-credit"' in block and "Forecast and previous as published" in block
    for page in ("js/main.js", "js/calendar.js"):
        # 139(5)(a): /fund and /calendar now open with every drawer closed, nothing remembered (as /curves, 129 C1)
        assert "initDisclosures(document, null);" in (STATIC / page).read_text(encoding="utf-8"), page
    # 129 C1: /curves opens with every drawer closed and remembers nothing between visits.
    assert "initDisclosures(document, null);" in (STATIC / "js/curves.js").read_text(encoding="utf-8")
