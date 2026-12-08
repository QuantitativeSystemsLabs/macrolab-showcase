// Decision 130(2), readability rule R5: every mathematical symbol on a page is typeset with the vendored KaTeX, inline,
// never as flat Unicode. One helper and one convention:
//   - tex(latex): KaTeX HTML for inline math (displayMode false, throwOnError false, HTML + MathML), cached by string;
//     if KaTeX is missing or fails, the LaTeX source is shown (never a blank);
//   - markup: <span data-tex="\lambda"></span> is rendered in place; and every text node written with flat Unicode
//     symbols (Greek letters, superscript and subscript digits, ŷ, ρ*, √, ⌈ ⌉, ≤, ≥) is converted to typeset spans, so
//     templates and API strings need no change: one pass after every DOM update (a MutationObserver, batched per frame);
//   - SVG text: a <text> holding a symbol becomes a <foreignObject> at the text's own box, in the SVG's coordinates (it
//     moves and scales with the chart and goes away with it; an HTML overlay would have to be re-positioned on every
//     redraw and resize);
//   - not typeset (decision 130 B4): <option> text, title tooltips, the tab title, form fields, <code>, <script>,
//     <style>, aria and alt text, and the API's plain-text fields.
// Pure parts (splitMath, toTex, tex with an injected KaTeX) are tested in Node (tests/js/math.test.mjs).
// Decision 172(6): after each pass every display formula, and every inline formula holding a relation, gets a "Where:"
// list (attachWhere): its symbols (where.js) defined from static/js/symbols.js by the contexts around it.

import { extractSymbols, hasRelation, canon, family, missingSymbols } from "./where.js";
import { lookup, alwaysFor } from "./symbols.js";

const GREEK = {
  "α": "\\alpha", "β": "\\beta", "γ": "\\gamma", "δ": "\\delta", "ε": "\\varepsilon", "ζ": "\\zeta", "η": "\\eta",
  "θ": "\\theta", "ι": "\\iota", "κ": "\\kappa", "λ": "\\lambda", "μ": "\\mu", "ν": "\\nu", "ξ": "\\xi", "π": "\\pi",
  "ρ": "\\rho", "σ": "\\sigma", "ς": "\\varsigma", "τ": "\\tau", "υ": "\\upsilon", "φ": "\\varphi", "χ": "\\chi",
  "ψ": "\\psi", "ω": "\\omega", "Γ": "\\Gamma", "Δ": "\\Delta", "Θ": "\\Theta", "Λ": "\\Lambda", "Ξ": "\\Xi",
  "Π": "\\Pi", "Σ": "\\Sigma", "Φ": "\\Phi", "Ψ": "\\Psi", "Ω": "\\Omega",
};
const SUP = { "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4", "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9",
  "⁺": "+", "⁻": "-", "⁼": "=", "⁽": "(", "⁾": ")", "ⁿ": "n", "ⁱ": "i" };
const SUB = { "₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4", "₅": "5", "₆": "6", "₇": "7", "₈": "8", "₉": "9",
  "₊": "+", "₋": "-", "₌": "=", "₍": "(", "₎": ")", "ₐ": "a", "ₑ": "e", "ₒ": "o", "ₓ": "x", "ₖ": "k", "ₙ": "n",
  "ₚ": "p", "ₛ": "s", "ₜ": "t", "ᵢ": "i", "ⱼ": "j" };
const SYM = { "√": "\\surd", "⌈": "\\lceil", "⌉": "\\rceil", "≤": "\\le", "≥": "\\ge", "ŷ": "\\hat{y}" };
const HAT = "̂";
// Combining accents on a base letter: hat, tilde, bar (r̄ is r + U+0304).
const ACCENTS = { "̂": "\\hat", "̃": "\\tilde", "̄": "\\bar" };
const ACC = Object.keys(ACCENTS).join("");

const G = Object.keys(GREEK).join("");
const SUPC = Object.keys(SUP).join("").replace("-", "\\-");
const SUBC = Object.keys(SUB).join("").replace("-", "\\-");
// A math token: √ with its radicand; or a base (a Greek letter, or a Latin letter, digit, %, ) or ] carrying a hat or a
// script) with its scripts and an optional * after a Greek letter; or a lone Greek letter, ŷ, ⌈, ⌉, ≤, ≥.
const TOKEN = new RegExp(
  `√(?:\\d+(?:\\.\\d+)?|[A-Za-z${G}])` +
  `|[${G}](?:[${ACC}])?(?:[${SUPC}]+|[${SUBC}]+)*\\*?` +
  `|ŷ(?:[${SUPC}]+|[${SUBC}]+)*` +
  `|[A-Za-z0-9%)\\]](?:[${ACC}](?:[${SUPC}]+|[${SUBC}]+)*|(?:[${SUPC}]+|[${SUBC}]+)+)` +
  "|[√⌈⌉≤≥]", "gu");
export const MATH_CHARS = new RegExp(`[${G}${SUPC}${SUBC}ŷ√⌈⌉≤≥${ACC}]`, "u");

/** One Unicode math token to LaTeX: "R²" -> "R^{2}", "χ²₃" -> "\chi^{2}_{3}", "ρ*" -> "\rho^{*}", "√252" ->
 *  "\sqrt{252}", "ŷ" -> "\hat{y}", "Σ⁻¹" -> "\Sigma^{-1}". */
export function toTex(tok) {
  if (tok.startsWith("√") && tok.length > 1) {
    const r = tok.slice(1);
    return `\\sqrt{${GREEK[r] || r}}`;
  }
  let i = 0;
  let base;
  const ch = [...tok];
  if (SYM[ch[0]]) { base = SYM[ch[0]]; i = 1; } else if (GREEK[ch[0]]) { base = GREEK[ch[0]]; i = 1; }
  else { base = ch[0] === "%" ? "\\%" : ch[0]; i = 1; }
  if (ACCENTS[ch[i]]) { base = `${ACCENTS[ch[i]]}{${base}}`; i += 1; }
  let out = base;
  while (i < ch.length) {
    if (SUP[ch[i]] !== undefined) {
      let s = "";
      while (i < ch.length && SUP[ch[i]] !== undefined) s += SUP[ch[i++]];
      out += `^{${s}}`;
    } else if (SUB[ch[i]] !== undefined) {
      let s = "";
      while (i < ch.length && SUB[ch[i]] !== undefined) s += SUB[ch[i++]];
      out += `_{${s}}`;
    } else if (ch[i] === "*") { out += "^{*}"; i += 1; } else { out += ch[i++]; }
  }
  return out;
}

/** Split a plain string into [{text}] and [{tex}] parts (one part per math token). */
export function splitMath(text) {
  const parts = [];
  let last = 0;
  TOKEN.lastIndex = 0;
  for (let m = TOKEN.exec(text); m; m = TOKEN.exec(text)) {
    if (m.index > last) parts.push({ text: text.slice(last, m.index) });
    parts.push({ tex: toTex(m[0]), src: m[0] });
    last = m.index + m[0].length;
  }
  if (last < text.length) parts.push({ text: text.slice(last) });
  return parts;
}

const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const cache = new Map();

function katexOf(k) {
  return k || (typeof window !== "undefined" ? window.katex : undefined);
}

/** KaTeX HTML for inline math, cached by string; the LaTeX source in a span when KaTeX is missing or fails. */
export function tex(latex, k) {
  const kx = katexOf(k);
  const key = String(latex);
  if (kx && cache.has(key)) return cache.get(key);
  let html;
  try {
    if (!kx) throw new Error("KaTeX not loaded");
    html = kx.renderToString(key, { displayMode: false, throwOnError: false, output: "htmlAndMathml" });
  } catch {
    return `<span class="tex-src">${esc(key)}</span>`;               // never a blank
  }
  cache.set(key, html);
  return html;
}

export function cacheSize() { return cache.size; }

/** Inline TeX in a label: "Half-lengths, \(c = 1\)" -> [{text}, {tex}] (LaTeX's own \( \) delimiters, so money
 *  written with "$" never collides). Used for Latin variables (c, y, h) that the Unicode pass cannot recognise. */
export function splitInline(str) {
  const out = [];
  const re = /\\\((.+?)\\\)/g;
  let last = 0;
  for (let m = re.exec(str); m; m = re.exec(str)) {
    if (m.index > last) out.push({ text: str.slice(last, m.index) });
    out.push({ tex: m[1] });
    last = m.index + m[0].length;
  }
  if (last < str.length) out.push({ text: str.slice(last) });
  return out;
}

/** A DOM fragment for a label with inline TeX (\( \)); plain text otherwise. */
export function richText(str, doc = document) {
  const frag = doc.createDocumentFragment();
  for (const p of splitInline(String(str))) {
    if (p.text !== undefined) frag.append(doc.createTextNode(p.text));
    else {
      const s = doc.createElement("span");
      s.className = "tex-inline";
      s.innerHTML = tex(p.tex);
      frag.append(s);
    }
  }
  return frag;
}

/** A template helper: the markup convention as a string. */
export function T(latex) {
  return `<span data-tex="${esc(latex)}"></span>`;
}

/** KaTeX HTML for a display formula (decision 172(6)), cached; the LaTeX source when KaTeX is missing or fails. */
export function texDisplay(latex, k) {
  const kx = katexOf(k);
  const key = "D:" + String(latex);
  if (kx && cache.has(key)) return cache.get(key);
  try {
    if (!kx) throw new Error("KaTeX not loaded");
    const html = kx.renderToString(String(latex), { displayMode: true, throwOnError: false, output: "htmlAndMathml" });
    cache.set(key, html);
    return html;
  } catch {
    return `<span class="tex-src">${esc(latex)}</span>`;
  }
}

/** Decision 172(6), the DOM contract: a formula followed by its "Where:" list, as an HTML string.
 *  spec = {tex, display (default true), where: [{tex, meaning, unit}]}; each <dt data-tex> is typeset in place by the
 *  page's pass, each <dd> states the meaning and the unit ("dimensionless", "a count", "a date" where no unit). */
export function formulaBlock(spec, k) {
  const display = spec.display !== false;
  const f = display ? texDisplay(spec.tex, k) : tex(spec.tex, k);
  const rows = (spec.where || []).map((w) =>
    `<div><dt data-tex="${esc(w.tex)}"></dt><dd>${esc(w.meaning)}${w.unit ? `; <span class="where-unit">${esc(w.unit)}</span>` : ""}</dd></div>`).join("");
  return `<div class="formula-block${display ? "" : " inline"}"><div class="formula">${f}</div>` +
    `<dl class="where"><span class="where-label">Where:</span>${rows}</dl></div>`;
}

// ---- the DOM pass (browser only) ----------------------------------------------------------------------------------

const SKIP = new Set(["SCRIPT", "STYLE", "OPTION", "TEXTAREA", "TITLE", "CODE", "INPUT", "SELECT", "NOSCRIPT"]);
// The HTML namespace is read from the document itself and the SVG one from the <text> element (no address literal in
// page code, 3b rule 9).
const htmlNs = () => document.documentElement.namespaceURI;

function skipped(node) {
  for (let n = node; n; n = n.parentElement) {
    if (n.classList && (n.classList.contains("katex") || n.classList.contains("tex-src") || n.classList.contains("no-tex"))) return true;
    if (SKIP.has(n.tagName) || (n.tagName && n.tagName.toLowerCase() === "title")) return true;
    if (n.isContentEditable) return true;
  }
  return false;
}

function fragmentFor(text, doc) {
  const frag = doc.createDocumentFragment();
  for (const p of splitMath(text)) {
    if (p.text !== undefined) frag.append(doc.createTextNode(p.text));
    else {
      const s = doc.createElement("span");
      s.className = "tex-inline";
      s.innerHTML = tex(p.tex);
      frag.append(s);
    }
  }
  return frag;
}

/** An SVG <text> holding a symbol becomes a <foreignObject> over the text's own box (text-anchor kept). */
function svgText(t) {
  if (t.dataset.texDone === "1") return;
  let bb;
  try { bb = t.getBBox(); } catch { return; }
  if (!bb || (!bb.width && !bb.height)) return;                    // not rendered yet (a closed drawer): retried later
  const cs = getComputedStyle(t);
  const anchor = t.getAttribute("text-anchor") || cs.textAnchor || "start";
  const w = Math.max(bb.width * 1.6, bb.width + 30);
  const h = Math.max(bb.height * 1.8, bb.height + 8);
  const x = anchor === "end" ? bb.x + bb.width - w : anchor === "middle" ? bb.x + bb.width / 2 - w / 2 : bb.x;
  const fo = t.ownerDocument.createElementNS(t.namespaceURI, "foreignObject");
  fo.setAttribute("x", String(x)); fo.setAttribute("y", String(bb.y - (h - bb.height) / 2));
  fo.setAttribute("width", String(w)); fo.setAttribute("height", String(h));
  fo.setAttribute("class", "tex-fo");
  const div = t.ownerDocument.createElementNS(htmlNs(), "div");
  div.setAttribute("style", `font-size:${cs.fontSize};font-family:${cs.fontFamily};font-weight:${cs.fontWeight};` +
    `color:${cs.fill && cs.fill !== "none" ? cs.fill : "inherit"};line-height:${h}px;white-space:nowrap;` +
    `text-align:${anchor === "end" ? "right" : anchor === "middle" ? "center" : "left"};pointer-events:none`);
  div.append(fragmentFor(t.textContent, t.ownerDocument));
  fo.append(div);
  t.after(fo);
  t.dataset.texDone = "1";
  t.style.visibility = "hidden";
}

/** One pass over `root`: [data-tex] elements, then text nodes holding flat Unicode symbols. */
export function typeset(root) {
  if (!root || typeof document === "undefined") return 0;
  let n = 0;
  const els = root.querySelectorAll ? root.querySelectorAll("[data-tex]:not([data-tex-done])") : [];
  for (const e of [...(root.matches && root.matches("[data-tex]:not([data-tex-done])") ? [root] : []), ...els]) {
    if (e.classList.contains("fx-tex")) continue;                    // display formulas: rendered by their page
    e.innerHTML = tex(e.getAttribute("data-tex"));
    e.setAttribute("data-tex-done", "1");
    n++;
  }
  const doc = root.ownerDocument || document;
  const walker = doc.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode: (t) => (MATH_CHARS.test(t.data) && !skipped(t.parentNode) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT),
  });
  const nodes = [];
  for (let t = walker.nextNode(); t; t = walker.nextNode()) nodes.push(t);
  for (const t of nodes) {
    const parent = t.parentNode;
    if (!parent) continue;
    const inSvg = parent.namespaceURI !== htmlNs();
    const svgEl = inSvg ? parent.closest("text") : null;
    if (svgEl) { svgText(svgEl); n++; continue; }
    if (inSvg) continue;
    t.replaceWith(fragmentFor(t.data, doc));
    n++;
  }
  attachWhere(root);
  return n;
}

/** The TeX source of a rendered KaTeX element (its MathML annotation). */
export function annotationOf(k) {
  const a = k.querySelector('annotation[encoding="application/x-tex"]');
  return a ? a.textContent : null;
}

/** The contexts of an element: data-where values and ids, nearest first (symbols.js). */
function contextsOf(el) {
  const out = [];
  for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
    if (n.dataset && n.dataset.where) out.push(n.dataset.where);
    if (n.id) out.push(n.id);
  }
  return out;
}

function whereRow(doc, e, sym) {
  const div = doc.createElement("div");
  const dt = doc.createElement("dt");
  const shown = e ? e.tex : sym;
  dt.setAttribute("data-tex", shown);
  if (canon(e ? e.sym : sym) !== canon(shown)) dt.setAttribute("data-sym", e ? e.sym : sym);
  dt.innerHTML = tex(shown);
  dt.setAttribute("data-tex-done", "1");
  const dd = doc.createElement("dd");
  if (e) {
    // decision 212: typeset here; a row added inside a typesetting pass (the observer paused) is never revisited
    dd.append(fragmentFor(e.meaning, doc));
    if (e.unit) {
      const u = doc.createElement("span");
      u.className = "where-unit";
      u.textContent = e.unit;
      dd.append("; ", u);
    }
  } else {
    dd.textContent = "meaning not recorded";
    dd.setAttribute("data-missing", "1");
  }
  div.append(dt, dd);
  return div;
}

/** Decision 172(6): give every formula that needs one a .formula-block with a dl.where defining its symbols. */
export function attachWhere(root) {
  if (!root || !root.querySelectorAll) return;
  const doc = root.ownerDocument || document;
  const ks = [...(root.matches && root.matches(".katex") ? [root] : []), ...root.querySelectorAll(".katex")];
  const up = root.closest && root.closest(".katex");
  if (up) ks.push(up);
  for (const k of ks) {
    if (!k.isConnected || k.parentElement.closest(".katex") || k.closest("dl.where, .no-where")) continue;
    const src = annotationOf(k);
    if (!src) continue;
    const display = !!k.closest(".katex-display");
    if (!display && !hasRelation(src)) continue;
    const syms = extractSymbols(src);
    if (!syms.length) continue;                      // nothing to define (a substituted line of numbers, a lone sign)
    let block = k.closest(".formula-block");
    if (!block) {
      const holder = display ? k.closest(".katex-display").parentElement
        : k.closest("li, dd, td, th, p, div, label, summary") || k.parentElement;
      if (display || /^(P|LABEL|SUMMARY)$/.test(holder.tagName)) {
        block = doc.createElement("div");
        block.className = "formula-block" + (display ? "" : " inline");
        holder.before(block);
        block.append(holder);
      } else {
        block = holder;
        block.classList.add("formula-block", "inline");
      }
    }
    let dl = [...block.children].find((c) => c.matches("dl.where"));
    if (!dl) {
      dl = doc.createElement("dl");
      dl.className = "where";
      const lab = doc.createElement("span");
      lab.className = "where-label";
      lab.textContent = "Where:";
      dl.append(lab);
      block.append(dl);
    }
    const ctx = contextsOf(k);
    const defined = () => [...dl.querySelectorAll("dt")].map((d) => d.getAttribute("data-sym") || d.getAttribute("data-tex"));
    for (const sym of missingSymbols(src, defined())) {
      if (!missingSymbols(sym, defined()).length) continue;     // defined by an entry added for an earlier symbol
      dl.append(whereRow(doc, lookup(sym, ctx, canon, family), sym));
    }
    for (const e of alwaysFor(ctx, canon, family)) {                // an operator's line, under a formula using it
      if (!src.includes(e.sym.replace(/_.*$/, ""))) continue;
      if (!defined().map(canon).includes(canon(e.sym))) dl.append(whereRow(doc, e));
    }
  }
}

let pending = new Set();
let scheduled = false;
export const stats = { passes: 0, ms: 0 };

function flush() {
  scheduled = false;
  const roots = [...pending];
  pending = new Set();
  const t0 = performance.now();
  observer && observer.disconnect();
  for (const r of roots) if (r && r.isConnected) typeset(r);        // a text node may be detached (null parent) by then
  observer && observer.observe(watchRoot, OPTS);
  stats.passes++;
  stats.ms += performance.now() - t0;
}

function schedule(node) {
  pending.add(node.nodeType === 3 ? node.parentNode : node);
  if (!scheduled) { scheduled = true; requestAnimationFrame(flush); }
}

let observer = null;
let watchRoot = null;
const OPTS = { childList: true, subtree: true, characterData: true };

/** Typeset the page now and after every DOM update (and when a closed drawer opens, for its SVG text). */
export function startTypesetting(root = document.body) {
  window.__mathStats = stats;                          // the typesetting time, read by the timing check (130 B7)
  const go = () => {
    watchRoot = root;
    const t0 = performance.now();
    typeset(root);
    stats.ms += performance.now() - t0;
    stats.passes++;
    observer = new MutationObserver((records) => {
      for (const r of records) {
        if (r.type === "characterData") schedule(r.target);
        else for (const a of r.addedNodes) if (a.nodeType === 1 || a.nodeType === 3) schedule(a);
      }
    });
    observer.observe(root, OPTS);
    document.addEventListener("toggle", (e) => { if (e.target.open) schedule(e.target); }, true);
  };
  if (window.katex) go(); else window.addEventListener("load", go, { once: true });
}
