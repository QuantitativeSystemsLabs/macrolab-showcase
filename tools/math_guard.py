"""Decision 130(2) B6, the R5 guard: open MacroLab's pages in headless Brave (127.0.0.1 only, through the DevTools
protocol), open every drawer, let the page typeset, and list every flat mathematical symbol left in the page text outside
KaTeX: Greek letters (U+0370-U+03FF), superscript and subscript characters (U+2070-U+209F, ¹ ² ³) and the combining
circumflex (U+0302). Places where KaTeX cannot go (decision 130 B4) are not scanned: <option>, <title> (tab and SVG
tooltips), form fields, <code>, <script>, <style>, attributes (title, aria-label, alt), and the hidden original of an SVG
text that was replaced by a typeset <foreignObject>.

    python tools/math_guard.py                     # the four pages on the running server (127.0.0.1:8000)
    python tools/math_guard.py --base http://127.0.0.1:8123

Exit 0 when no flat symbol is found, 1 otherwise (each finding printed with its page and text), 2 when no browser.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

# The Factor Lab twice: the empty book, and a hypothetical book in Mode 2 with two shocks (more readouts filled).
PAGES = ("/import", "/factors", "/factors?hon=1&hyp=MES:c:long:2,ZN:c:short:1,MCL:c:long:3&hacct=100000&sm=2&sf=equity,oil",
         "/fund", "/curves", "/calendar", "/", "/research/h001", "/research/h001/guide", "/research/h001/findings", "/research",
         "/research/feasibility",                                       # decision 186(1)
         "/research/equities",                                          # decision 191(5)
         "/research/portfolio",                                         # decision 203
         "/research/paths?key=spy",                                     # decision 205
         "/factors?hon=1&hyp=MES:c:long:2,ZN:c:short:1,eq-msft:usd:long:50000&hacct=100000&rm=carhart")   # 198
BRAVE = [Path(os.environ.get("LOCALAPPDATA", "")) / "BraveSoftware/Brave-Browser/Application/brave.exe",
         Path("C:/Program Files/BraveSoftware/Brave-Browser/Application/brave.exe")]
PORT = 9334

SCAN_JS = r"""
(async () => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  for (let i = 0; i < 60 && document.querySelectorAll('.fx-status').length &&
       [...document.querySelectorAll('.fx-status')].some((n) => /loading/.test(n.textContent)); i++) await sleep(250);
  await sleep(2500);
  document.querySelectorAll('details').forEach((d) => { d.open = true; });
  await sleep(3500);
  const BAD = /[\u0370-\u03FF\u2070-\u209F\u00B9\u00B2\u00B3\u0302\u0303\u0304]/;
  const SKIP = new Set(['SCRIPT', 'STYLE', 'OPTION', 'TEXTAREA', 'TITLE', 'title', 'CODE', 'INPUT', 'SELECT', 'NOSCRIPT']);
  const out = [];
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let t = w.nextNode(); t; t = w.nextNode()) {
    if (!BAD.test(t.data)) continue;
    let skip = false;
    for (let n = t.parentNode; n && n.nodeType === 1; n = n.parentNode) {
      if (SKIP.has(n.tagName) || (n.classList && n.classList.contains('katex')) ||
          (n.tagName.toLowerCase() === 'text' && n.dataset && n.dataset.texDone === '1')) { skip = true; break; }
    }
    if (!skip) out.push({ text: t.data.trim().slice(0, 120), parent: t.parentNode.tagName + (t.parentNode.id ? '#' + t.parentNode.id : '') });
  }
  // Decision 172(5): every abbreviation-like token in the visible text (two or more capitals), with one example each,
  // and every text naming VaR or shortfall that also holds the bare token ES (expected shortfall never written ES alone).
  // File paths and addresses are left out of the sweep (brief guard-robust; static/js/guard_tokens.js).
  const G = await import('/static/js/guard_tokens.js');
  const ab = {};
  const es = [];
  const w2 = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let t = w2.nextNode(); t; t = w2.nextNode()) {
    if (!/[A-Z]/.test(t.data)) continue;
    let skip = false;
    for (let n = t.parentNode; n && n.nodeType === 1; n = n.parentNode) {
      if (SKIP.has(n.tagName) || (n.classList && (n.classList.contains('katex') || n.classList.contains('no-gloss'))) ||
          n.id === 'gl-page' || (n.namespaceURI && n.namespaceURI !== document.documentElement.namespaceURI)) { skip = true; break; }
    }
    if (skip) continue;
    const box = t.parentNode.closest('p, li, td, th, dd, dt, summary, label, h1, h2, h3, h4') || t.parentNode;
    const ctx = (box.textContent || '').replace(/\s+/g, ' ').trim();
    for (const tok of G.abbrevTokens(t.data)) {
      if (!(tok in ab)) ab[tok] = ctx.slice(0, 100);
    }
    if (/(?<![A-Za-z0-9])ES(?![A-Za-z0-9])/.test(t.data) && (/(?<![A-Za-z])VaR(?![A-Za-z])/.test(ctx) || /shortfall/i.test(ctx)) && !/expected shortfall/i.test(t.data))
      es.push(ctx.slice(0, 120));
  }
  // Decision 172(6): every display formula, and every inline formula holding a relation, inside a .formula-block whose
  // dl.where defines each of its symbols (the extractor of static/js/where.js); the /fund metric popups opened in turn.
  const W = await import('/static/js/where.js');
  const where = [];
  const seenTex = new Set();
  const checkFormulas = (tag) => {
    for (const k of document.querySelectorAll('.katex')) {
      if (k.parentElement.closest('.katex') || k.closest('dl.where')) continue;
      const a = k.querySelector('annotation[encoding="application/x-tex"]');
      if (!a) { where.push({ tag, tex: null, problem: 'no TeX annotation (render with output htmlAndMathml)' }); continue; }
      const tex = a.textContent;
      const display = !!k.closest('.katex-display');
      if (!display && !W.hasRelation(tex)) continue;
      const syms = W.extractSymbols(tex);
      if (!syms.length || seenTex.has(tex)) continue;
      seenTex.add(tex);
      const block = k.closest('.formula-block');
      const dl = block && [...block.children].find((c) => c.matches('dl.where'));
      if (!dl) { where.push({ tag, tex, problem: 'no Where-list' }); continue; }
      const defined = [...dl.querySelectorAll('dt')].map((d) => d.getAttribute('data-sym') || d.getAttribute('data-tex'));
      const missing = W.missingSymbols(tex, defined);
      if (missing.length) where.push({ tag, tex, problem: 'symbols not defined: ' + missing.join(', ') });
      const unrec = [...dl.querySelectorAll('dd[data-missing]')].map((d) => d.previousElementSibling.getAttribute('data-tex'));
      if (unrec.length) where.push({ tag, tex, problem: 'meaning not recorded: ' + unrec.join(', ') });
    }
  };
  // A popup's formulas get their Where-lists after it opens (math.attachWhere, after the typesetting pass), so after
  // each click the guard waits at least 400 ms, then polls every 100 ms, up to 5,000 ms in all, until every formula
  // checkFormulas would check inside the popup sits in a .formula-block with its dl.where (brief guard-robust). A popup
  // that never completes is checked anyway and reported as before.
  const POPUP_MIN = 400, POPUP_STEP = 100, POPUP_MAX = 5000;
  const popupReady = () => {
    const pop = document.getElementById('popup') || document.body;
    for (const k of pop.querySelectorAll('.katex')) {
      if (k.parentElement.closest('.katex') || k.closest('dl.where')) continue;
      const a = k.querySelector('annotation[encoding="application/x-tex"]');
      if (!a) continue;
      const tex = a.textContent;
      if (!k.closest('.katex-display') && !W.hasRelation(tex)) continue;
      if (!W.extractSymbols(tex).length) continue;
      const block = k.closest('.formula-block');
      if (!block || ![...block.children].some((c) => c.matches('dl.where'))) return false;
    }
    return true;
  };
  checkFormulas('page');
  for (const b of document.querySelectorAll('[data-metric], [data-popup]')) {
    b.click();
    await sleep(POPUP_MIN);
    for (let waited = POPUP_MIN; waited < POPUP_MAX && !popupReady(); waited += POPUP_STEP) await sleep(POPUP_STEP);
    checkFormulas('popup ' + (b.dataset.metric || b.dataset.popup));
    const c = document.getElementById('popup-close');
    if (c) c.click();
  }
  return JSON.stringify({ findings: out, katex: document.querySelectorAll('.katex').length, abbrevs: ab, es_alone: es,
                          where });
})()
"""


ROOT = Path(__file__).resolve().parents[1]
GLOSSARY = ROOT / "macrolab" / "glossary.json"
EXEMPT = ROOT / "tools" / "abbrev_exempt.json"


def load_rules():
    """(glossary terms, exempt codes, exempt patterns) for the abbreviation sweep (decision 172(5))."""
    import re
    terms = json.loads(GLOSSARY.read_text(encoding="utf-8"))["terms"]
    ex = json.loads(EXEMPT.read_text(encoding="utf-8"))
    pats = [(re.compile(p["regex"]), p.get("pages")) for p in ex["patterns"]]
    return set(terms), set(ex["codes"]), pats


def stock_tokens(library: Path | None = None) -> set[str]:
    """Decision 191(5) (186(3.7) moved): the tickers in the Equity Lab's library (data/equities_library.json): each
    ticker itself and, for a dotted ticker (BRK.B), each of its parts; and the words of each stock's name as the library
    holds it (a company name such as NVIDIA is a name, not an abbreviation). Never a pattern of capitals."""
    if library is None:
        from macrolab import equities as _eq
        library = _eq.library_path()
    out: set[str] = set()
    try:
        stocks = json.loads(Path(library).read_text(encoding="utf-8")).get("stocks", {})
    except (OSError, ValueError):
        return out
    import re as _re
    for t, e in stocks.items():
        parts = str(t).upper().replace("-", ".").split(".")
        out.update(parts)
        out.update({".".join(parts), "-".join(parts)})
        out.update(w for w in _re.findall(r"[A-Za-z0-9][A-Za-z0-9.\-]*", str((e or {}).get("name") or "")))
    return out


def covered(token: str, page: str, rules, stocks: set[str] | None = None) -> bool:
    """A token is covered when it is a glossary term, an exempt code, matches an exempt pattern (for its page), on
    /research/equities or /factors (decision 198(2): Portfolio Risk holds the Equity Lab's stocks) a ticker in the Equity
    Lab's library (191(5)), or, when hyphenated, every part with two or more capitals is covered."""
    terms, codes, pats = rules
    if token in terms or token in codes:
        return True
    if page.split("?")[0].split("#")[0] in ("/research/equities", "/factors"):
        if stocks is None:
            stocks = stock_tokens()
        if token in stocks:
            return True
    for rx, pages in pats:
        if rx.match(token) and (pages is None or page.split("?")[0] in pages):
            return True
    if "-" in token:
        parts = [p for p in token.split("-") if sum(c.isupper() for c in p) >= 2]
        return all(covered(p, page, rules, stocks) for p in parts)
    return False


def abbrev_findings(res: dict, rules=None) -> dict:
    """{page: {token: example text}} of abbreviations neither in the glossary nor exempt."""
    rules = rules or load_rules()
    return {page: {t: ex for t, ex in r.get("abbrevs", {}).items() if not covered(t, page, rules)}
            for page, r in res.items()}


WHERE_EXEMPT = ROOT / "tools" / "where_exempt.json"


def where_findings(res: dict) -> dict:
    """{page: [finding]} of formulas without a complete Where-list, less tools/where_exempt.json (decision 172(6))."""
    import re
    ex = json.loads(WHERE_EXEMPT.read_text(encoding="utf-8"))["exempt"]
    rules = [(re.compile(e["tex"]), e.get("pages"), e["reason"]) for e in ex]

    def exempt(page, f):
        return any(f["tex"] and rx.search(f["tex"]) and (pg is None or page.split("?")[0] in pg) for rx, pg, _ in rules)

    return {page: [f for f in r.get("where", []) if not exempt(page, f)] for page, r in res.items()}


def brave_path() -> Path | None:
    for p in BRAVE:
        if p.exists():
            return p
    return None


async def _scan(pages, base, wait=20):
    import websockets
    out = {}
    for path in pages:
        urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{PORT}/json/new?about:blank", method="PUT"))
        targets = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/list"))
        page = [t for t in targets if t["type"] == "page"][0]
        async with websockets.connect(page["webSocketDebuggerUrl"], max_size=200_000_000) as ws:
            n = 0

            async def call(method, **params):
                nonlocal n
                n += 1
                await ws.send(json.dumps({"id": n, "method": method, "params": params}))
                while True:
                    m = json.loads(await ws.recv())
                    if m.get("id") == n:
                        return m.get("result", m)

            await call("Emulation.setDeviceMetricsOverride", width=1400, height=1000, deviceScaleFactor=1, mobile=False)
            await call("Page.enable")
            await call("Page.navigate", url=base + path)
            for _ in range(wait * 2):
                r = await call("Runtime.evaluate", expression="document.readyState", returnByValue=True)
                if r.get("result", {}).get("value") == "complete":
                    break
                await asyncio.sleep(0.5)
            r = await call("Runtime.evaluate", expression=SCAN_JS, awaitPromise=True, returnByValue=True)
            out[path] = json.loads(r["result"]["value"])
            await call("Page.close")
    return out


def scan(base: str = "http://127.0.0.1:8000", pages=PAGES) -> dict:
    """{page: {"findings": [...], "katex": n}}; raises FileNotFoundError when no Brave is installed."""
    if not base.startswith("http://127.0.0.1"):
        raise ValueError("the guard reads MacroLab's own pages on 127.0.0.1 only")
    b = brave_path()
    if b is None:
        raise FileNotFoundError("no Brave browser for the headless scan")
    prof = tempfile.mkdtemp(prefix="mlguard_")
    p = subprocess.Popen([str(b), "--headless=new", "--hide-scrollbars", f"--remote-debugging-port={PORT}",
                          f"--user-data-dir={prof}", "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
                          "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=1)
                break
            except Exception:
                time.sleep(0.5)
        return asyncio.run(_scan(pages, base))
    finally:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    a = ap.parse_args(argv)
    try:
        res = scan(a.base)
    except FileNotFoundError as exc:
        print(exc)
        return 2
    bad = 0
    for page, r in res.items():
        print(f"{page}: {len(r['findings'])} flat symbols outside KaTeX; {r['katex']} KaTeX elements")
        for f in r["findings"]:
            print(f"   {f['parent']}: {f['text']}")
        bad += len(r["findings"])
    for page, toks in abbrev_findings(res).items():
        print(f"{page}: {len(toks)} abbreviations not in the glossary or the exemptions; "
              f"{len(res[page]['es_alone'])} texts with ES beside VaR or shortfall")
        for t, ex in toks.items():
            print(f"   {t}: {ex}")
        for ex in res[page]["es_alone"]:
            print(f"   ES alone: {ex}")
        bad += len(toks) + len(res[page]["es_alone"])
    for page, fs in where_findings(res).items():
        print(f"{page}: {len(fs)} formulas without a complete Where-list")
        for f in fs:
            print(f"   [{f['tag']}] {f['problem']}: {f['tex']}")
        bad += len(fs)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
