// Decision 172(5): every abbreviation spelled out where it appears. One glossary (macrolab/glossary.json, served at
// /api/glossary) read by every page: each term in the page's visible text becomes <abbr> carrying the hover card's text,
// and a closed drawer at the end of the page, "Abbreviations used on this page", spells out each term found once.
// Contract roots keep their codes (CL is WTI crude oil, ES the E-mini S&P 500). Not touched: <option>, form fields,
// <code>, <script>, <style>, buttons, summaries, navigation bars, SVG text, KaTeX, and elements marked .no-gloss.
// Pure parts (termRegex, splitTerms) are tested in Node (tests/js/decision172.test.mjs).

const SKIP = new Set(["SCRIPT", "STYLE", "OPTION", "TEXTAREA", "TITLE", "CODE", "INPUT", "SELECT", "NOSCRIPT", "ABBR",
  "BUTTON", "SUMMARY", "NAV"]);

const escRe = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** One regular expression matching any term as a whole token (longest terms first). */
export function termRegex(terms) {
  const list = [...terms].sort((a, b) => b.length - a.length).map(escRe);
  if (!list.length) return null;
  return new RegExp(`(?<![A-Za-z0-9])(?:${list.join("|")})(?![A-Za-z0-9])`, "g");
}

/** Split text into [{text}] and [{term}] parts. */
export function splitTerms(text, re) {
  const out = [];
  if (!re) return [{ text }];
  let last = 0;
  re.lastIndex = 0;
  for (let m = re.exec(text); m; m = re.exec(text)) {
    if (m.index > last) out.push({ text: text.slice(last, m.index) });
    out.push({ term: m[0] });
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push({ text: text.slice(last) });
  return out;
}

/** The hover title of a term: "spelled out: definition". */
export function titleOf(entry) {
  return entry.definition ? `${entry.full}: ${entry.definition}` : entry.full;
}

let terms = null;
let re = null;
const seen = new Set();

function skipped(node) {
  for (let n = node; n && n.nodeType === 1; n = n.parentNode) {
    if (SKIP.has(n.tagName)) return true;
    if (n.namespaceURI && n.namespaceURI !== document.documentElement.namespaceURI) return true;   // SVG, MathML
    if (n.classList && (n.classList.contains("katex") || n.classList.contains("no-gloss") || n.id === "gl-page")) return true;
  }
  return false;
}

function pass(root) {
  if (!re || !root) return;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode: (t) => (/[A-Z]/.test(t.data) && !skipped(t.parentNode) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT),
  });
  const nodes = [];
  for (let t = walker.nextNode(); t; t = walker.nextNode()) nodes.push(t);
  let added = false;
  for (const t of nodes) {
    const parts = splitTerms(t.data, re);
    if (parts.length === 1 && parts[0].text !== undefined) continue;
    const frag = document.createDocumentFragment();
    for (const p of parts) {
      if (p.text !== undefined) { frag.append(document.createTextNode(p.text)); continue; }
      const a = document.createElement("abbr");
      a.className = "gl";
      // decision 193(1): the shared hover card replaces the title (static/js/hovercard.js); focusable for the keyboard
      a.dataset.cardHead = p.term;
      a.dataset.cardBody = titleOf(terms[p.term]);
      if (terms[p.term].source && terms[p.term].source !== "—") a.dataset.cardSource = terms[p.term].source;
      a.tabIndex = 0;
      a.textContent = p.term;
      frag.append(a);
      if (!seen.has(p.term)) { seen.add(p.term); added = true; }
    }
    t.replaceWith(frag);
  }
  if (added) drawer();
}

function drawer() {
  let d = document.getElementById("gl-page");
  if (!d) {
    d = document.createElement("details");
    d.id = "gl-page";
    d.className = "how gl-page";
    d.innerHTML = "<summary>Abbreviations used on this page</summary><dl class=\"gl-list\"></dl>";
    (document.querySelector("main") || document.body).append(d);
  }
  const dl = d.querySelector("dl");
  dl.replaceChildren(...[...seen].sort((a, b) => a.localeCompare(b)).map((k) => {
    const div = document.createElement("div");
    const dt = document.createElement("dt");
    dt.textContent = k;
    const dd = document.createElement("dd");
    dd.textContent = titleOf(terms[k]) + (terms[k].source && terms[k].source !== "—" ? ` (source: ${terms[k].source})` : "");
    div.append(dt, dd);
    return div;
  }));
}

let pending = false;
function schedule() {
  if (pending) return;
  pending = true;
  requestAnimationFrame(() => { pending = false; pass(document.body); });
}

export async function startGlossary() {
  try {
    const r = await fetch("/api/glossary");
    if (!r.ok) return;
    terms = (await r.json()).terms;
    re = termRegex(Object.keys(terms));
  } catch { return; }
  pass(document.body);
  new MutationObserver(schedule).observe(document.body, { childList: true, subtree: true, characterData: true });
}

// Decision 211(3): every page shows its text without internal references (decision, register, Lab numbers).
import { startScrub } from "./public_text.js";

if (typeof document !== "undefined" && typeof window !== "undefined" && !window.__publicText) {
  window.__publicText = true;
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", startScrub);
  else startScrub();
}

if (typeof document !== "undefined" && typeof window !== "undefined" && !window.__glossary) {
  window.__glossary = true;
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", startGlossary);
  else startGlossary();
}
