"""Decision 173: the fix round from Claude Chat's audit of decision 172.

(1) The Fama-French market column's TeX held a tab where the t of \\text belonged ("Mktext-RF" on the page); no TeX
string, and no source file, holds a control character. (2) The decomposition tests skip only on a missing input.
(3) Expected shortfall's glossary wording follows Section 5. (4) The /fund regression methodology's units name the %.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from macrolab import regression as rg

REPO = Path(__file__).resolve().parents[1]
CONTROL = re.compile("[\x00-\x08\x09\x0b\x0c\x0e-\x1f]")
FF_SIX = {"ff5_mktrf": "Mkt-RF", "ff5_smb": "SMB", "ff5_hml": "HML", "ff5_rmw": "RMW", "ff5_cma": "CMA", "ff_mom": "Mom"}


# ---------------------------------------------------------------- (1) the symbol and control characters
def test_the_ff_symbols_hold_no_control_character():
    for fid in FF_SIX:
        for col in (fid, fid + "_lag1"):
            sym = rg.column_symbol(col, "ff5mom")
            assert not CONTROL.search(sym), (col, sym)
    assert rg.FF_SYMBOL["mkt_rf"] == "\\mathrm{Mkt\\text{-}RF}"


def _strings(obj, path=""):
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from _strings(v, f"{path}.{k}")
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            yield from _strings(v, f"{path}[{i}]")


@pytest.mark.parametrize("model", ["ff3", "carhart", "ff5", "ff5mom"])
@pytest.mark.parametrize("kw", [{"view": "daily", "dimson": True}, {"view": "daily", "dimson": False},
                                {"view": "monthly"}])
def test_no_tex_string_of_a_fama_french_model_holds_a_control_character(model, kw):
    from test_decision172 import run_or_skip
    r = run_or_skip("aqmix", model=model, **kw)
    dec = r["decomposition"]
    for row in dec["rows"]:
        assert not CONTROL.search(row["symbol"]), row
    bad = [(p, s) for p, s in _strings(r) if "\\" in s and CONTROL.search(s)]   # every TeX string the API returns
    assert bad == []


KATEX_SCRIPT = r"""
const { createRequire } = require("node:module");
const req = createRequire(process.argv[1] + "/x.js");
const katex = req("./static/vendor/katex/katex.min.js");
const syms = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const out = {};
for (const [k, s] of Object.entries(syms)) {
  const html = katex.renderToString(s, { output: "html", throwOnError: true });
  out[k] = html.replace(/<[^>]*>/g, "").replace(/&#x27;|&amp;/g, "").replace(/[​\s]/g, "");
}
process.stdout.write(JSON.stringify(out));
"""


def test_katex_renders_the_six_fama_french_names():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is not installed")
    syms = {fid: rg.column_symbol(fid, "ff5mom") for fid in FF_SIX}
    r = subprocess.run([node, "-e", KATEX_SCRIPT, str(REPO)], input=json.dumps(syms), capture_output=True, text=True,
                       encoding="utf-8", cwd=REPO)
    assert r.returncode == 0, r.stderr
    text = json.loads(r.stdout)
    for fid, name in FF_SIX.items():
        assert text[fid] == name + "t", (fid, text[fid])        # the name, then its subscript t


SCAN_ROOTS = ("macrolab", "static", "tools", "tests")
SCAN_EXT = {".py", ".js", ".mjs", ".json", ".html", ".css"}
# Files that hold a control character legitimately, each with its reason (decision 173(1)).
CONTROL_EXEMPT = {
    "tests/fixtures/auctions/jp/cal_2611.html":
        "a Ministry of Finance calendar page saved as received: three links' href values begin with a tab, which the "
        "parser must strip (decision 99)",
}
LATIN1 = {"tests/fixtures/calendar_page/synthetic.html"}   # ISO-8859-1 by design (decision 110 A1)


def test_no_source_file_holds_a_control_character():
    hits = []
    for root in SCAN_ROOTS:
        for p in (REPO / root).rglob("*"):
            rel = p.relative_to(REPO).as_posix()
            if p.suffix not in SCAN_EXT or not p.is_file() or rel.startswith("static/vendor/") or rel in CONTROL_EXEMPT:
                continue
            text = p.read_bytes().decode("latin-1" if rel in LATIN1 else "utf-8")
            for n, line in enumerate(text.splitlines(), 1):
                if CONTROL.search(line):
                    hits.append((rel, n, hex(ord(CONTROL.search(line).group()))))
    assert hits == []
    for rel in CONTROL_EXEMPT:                    # an exemption must still be needed
        assert CONTROL.search((REPO / rel).read_text(encoding="utf-8")), rel


# ---------------------------------------------------------------- (2) the skip rule
def test_run_or_skip_skips_only_a_missing_input(monkeypatch):
    from macrolab import factors as fx
    from test_decision172 import run_or_skip

    def boom(exc):
        def run(*a, **k):
            raise exc
        return run

    monkeypatch.setattr(rg, "run", boom(rg.RegressionError(fx.TSMOM_MISSING)))
    with pytest.raises(pytest.skip.Exception):
        run_or_skip("aqmix", model="trend")
    monkeypatch.setattr(rg, "run", boom(rg.CollinearError(fx.TSMOM_MISSING, columns=[], rank=1, k=2)))
    with pytest.raises(rg.CollinearError):
        run_or_skip("aqmix", model="trend")
    monkeypatch.setattr(rg, "run", boom(rg.RegressionError("This model cannot run here: only 3 usable rows")))
    with pytest.raises(rg.RegressionError):
        run_or_skip("aqmix", model="one")


# ---------------------------------------------------------------- (3) and (4) the wording
def test_expected_shortfall_follows_section_5():
    g = json.loads((REPO / "macrolab" / "glossary.json").read_text(encoding="utf-8"))
    terms = g.get("terms", g)
    es, cvar = terms["ES (expected shortfall)"], terms["CVaR"]
    assert "at or below VaR" in es["definition"] and "at or beyond VaR" in es["definition"]
    assert "beyond VaR;" not in es["definition"] and es["source"] == "build spec Section 5; decision 116"
    assert cvar["definition"].endswith("the mean of the returns at or below VaR")


def test_the_regression_methodology_units_name_the_percent():
    s = (REPO / "static" / "js" / "symbols.js").read_text(encoding="utf-8")
    reg = s[s.index('  "mod-reg": {'):s.index("  },", s.index('  "mod-reg": {'))]
    assert not re.search(r'"decimal per (period|unit of the [a-z]+)"', reg)
    assert reg.count("(the tables show it in %)") >= 10 and reg.count("(the tables show % per unit)") == 4
    other = s.replace(reg, "")
    assert "(the tables show" not in other                   # no other context changes
