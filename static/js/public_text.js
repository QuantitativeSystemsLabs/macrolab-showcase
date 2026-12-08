// Decision 211(3): served text names no internal reference. One rule, here and in macrolab/public_text.py (the same
// cases tested in both): a parenthetical's items that cite a decision, a register entry, the build spec, a brief, a Lab
// number or a bare reference such as 120(1) are dropped (the parenthetical too when nothing else is left), and a leading
// "Decision 43: " is dropped. Text that is not a reference is left exactly as it is.

const REF_WORD = /^(?:see |as in |per |under |by |from )?(?:the )?(?:build spec |AI Systems |MacroLab )?(?:(?:decisions?|register|registers|briefs?|amendments?|roadmap items?) [0-9][\w.()–\-, ]*|section 10[\w.()]*|lab \d+(?:'s)?|h-001)$/i;
const BARE = /^\d{2,3}(?:\([\w.]+\))+[a-z]?$/i;
const NUM = /^(?:(?:and |to )?\d{1,3}(?:\.\d+)?(?:\([\w.]+\))*(?: ?(?:and|to|–|-) ?\d{1,3}(?:\.\d+)?(?:\([\w.]+\))*)*|\(\w+\))$/;
const TRAIL = /[;,] *(?:see |as in )?(?:AI Systems )?(?:build spec )?(?:decisions?|registers?) \d(?:[\w()–-]|\.(?=\w))*(?:, \d(?:[\w()–-]|\.(?=\w))*)*(?=[;.,)]|$)/gi;

function isRef(item, prevRef) {
  const t = item.trim().replace(/^source:\s*/i, "").trim();
  if (!t) return false;
  if (REF_WORD.test(t) || BARE.test(t)) return true;
  return prevRef && NUM.test(t);
}

/** The parenthetical's content without its reference items; null when nothing but references was in it. */
function cleanInner(inner) {
  const src = /^\s*source:\s*/i.exec(inner);
  const body = src ? inner.slice(src[0].length) : inner;
  const out = [];
  let any = false;
  for (const semi of splitTop(body, ";")) {
    const keep = [];
    let prevRef = false;
    for (const comma of splitTop(semi, ",")) {
      const r = isRef(comma, prevRef);
      if (r) { any = true; prevRef = true; continue; }
      prevRef = false;
      keep.push(comma.trim());
    }
    if (keep.length) out.push(keep.join(", "));
  }
  if (!any) return inner;
  if (!out.length) return null;
  return (src ? src[0] : "") + out.join("; ");
}

function splitTop(s, sep) {
  const parts = [];
  let depth = 0, cur = "";
  for (const ch of s) {
    if (ch === "(") depth++;
    if (ch === ")") depth--;
    if (ch === sep && depth === 0) { parts.push(cur); cur = ""; } else cur += ch;
  }
  parts.push(cur);
  return parts;
}

/** The text with its internal references removed. */
export function publicText(text) {
  let s = String(text ?? "");
  if (!/(decision|register|brief|amendment|roadmap item|lab \d|h-001|build spec|section 10|\d{2,3}\(\w)/i.test(s)) return s;
  // parentheticals, innermost first (a reference such as 64(2) holds its own parentheses)
  let out = "";
  let i = 0;
  while (i < s.length) {
    const ch = s[i];
    if (ch !== "(") { out += ch; i++; continue; }
    let depth = 0, j = i;
    for (; j < s.length; j++) { if (s[j] === "(") depth++; else if (s[j] === ")") { depth--; if (depth === 0) break; } }
    if (j >= s.length) { out += s.slice(i); break; }
    const inner = s.slice(i + 1, j);
    const whole = s.slice(i, j + 1);
    const prev = out.slice(-1);
    const isNumRef = /\d$/.test(prev) && /^[\w.]+$/.test(inner);       // the "(2)" of 64(2): part of a reference
    if (isNumRef) { out += whole; i = j + 1; continue; }
    const c = cleanInner(publicText(inner));
    if (c === null) out = out.replace(/[  ]+$/, "");
    else out += `(${c})`;
    i = j + 1;
  }
  s = out;
  // a reference item after a comma or semicolon (", AI Systems register 13.41, 13.57; decision 179")
  s = s.replace(TRAIL, "");
  s = s.replace(/(?:^|(?<=[.!?] {1,2}))(?:(?:build spec )?decisions? [0-9][\w.()–\-, ]*|register [0-9][\w.()]*): +([a-z])/gi, (_, c) => c.toUpperCase());
  s = s.replace(/ +([.,;:])/g, "$1").replace(/\(\s*\)/g, "");
  return s;
}

/** A list of sources (items separated by ; or ,) without its reference items; "" when nothing else is left. */
export function publicList(text) {
  const c = cleanInner(publicText(String(text ?? "")));
  return c === null ? "" : c;
}

/** Scrub the page's text nodes and the attributes a reader sees (titles, labels, hover cards). */
const ATTRS = ["title", "aria-label", "placeholder", "data-card-head", "data-card-body", "data-card-built", "data-card-source"];

export function scrubNode(root) {
  if (!root) return;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, { acceptNode: (n) =>
    (n.parentElement && n.parentElement.closest("script, style, code, .katex, textarea")) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT });
  const texts = [];
  while (walker.nextNode()) texts.push(walker.currentNode);
  for (const t of texts) { const v = publicText(t.nodeValue); if (v !== t.nodeValue) t.nodeValue = v; }
  const els = root.querySelectorAll ? root.querySelectorAll(ATTRS.map((a) => `[${a}]`).join(",")) : [];
  for (const e of [root.nodeType === 1 ? root : null, ...els].filter(Boolean)) {
    for (const a of ATTRS) {
      const v = e.getAttribute && e.getAttribute(a);
      if (!v) continue;
      const w = a === "data-card-source" ? publicList(v) : publicText(v);     // a source line is a list
      if (w === "") e.removeAttribute(a); else if (w !== v) e.setAttribute(a, w);
    }
  }
}

/** Keep the page clean as it changes. */
export function startScrub() {
  scrubNode(document.body);
  let pending = new Set();
  const flush = () => { const nodes = [...pending]; pending = new Set(); for (const n of nodes) scrubNode(n.nodeType === 3 ? n.parentElement : n); };
  new MutationObserver((ms) => {
    const first = !pending.size;
    for (const m of ms) {
      if (m.type === "characterData") pending.add(m.target);
      else if (m.type === "attributes") pending.add(m.target);
      else for (const n of m.addedNodes) pending.add(n);
    }
    if (first) queueMicrotask(flush);
  }).observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS });
}
