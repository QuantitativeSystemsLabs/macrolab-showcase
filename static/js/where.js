// Decision 172(6): a "Where:" list under every formula. The symbol extractor (one implementation, used by the pages and
// by the guard tools/math_guard.py, which loads this module inside the page) and the coverage check.
//
// Symbols (build spec Section 5, "Formulas on pages"): every Greek letter and every single Latin letter outside \text,
// \mathrm and \operatorname, taken with its decoration (\hat, \bar, \tilde, ...) and its subscript as written;
// operators and functions (\sum, \max, \ln, \sqrt, ...) are not symbols. A subscript made only of index letters
// (i, j, k, t, with digits, signs and commas: r_t, r_{t-1}, x_{k,t}) names an indexed family, and defining the family
// once covers every member. A lone i, j, k or t that the same formula also uses as such an index (the bound variable of
// a sum) is the index itself, not a symbol. Pure: tested in Node (tests/js/decision172.test.mjs).

const GREEK = new Set(("alpha beta gamma delta epsilon varepsilon zeta eta theta vartheta iota kappa lambda mu nu xi pi " +
  "varpi rho varrho sigma varsigma tau upsilon phi varphi chi psi omega Gamma Delta Theta Lambda Xi Pi Sigma Upsilon " +
  "Phi Psi Omega").split(" "));
const DECOR = new Set(["hat", "bar", "tilde", "widehat", "widetilde", "overline", "dot", "ddot", "vec", "check", "breve"]);
const DROP_ARG = new Set(["text", "mathrm", "operatorname", "textrm", "textit", "textbf", "mbox", "mathsf", "mathtt",
  "label", "tag", "color", "textcolor", "href", "verb", "texttt", "textsf", "begin", "end"]);
const INDEX = /^[ijktl0-9+\-,\s]+$/;     // a subscript of index letters only (l a lag)
const LONE_INDEX = new Set(["i", "j", "k", "t"]);

/** Read one argument starting at s[i] (a braced group or a single token); returns [text, next index]. */
function arg(s, i) {
  while (s[i] === " ") i++;
  if (s[i] === "{") {
    let depth = 0;
    for (let j = i; j < s.length; j++) {
      if (s[j] === "{") depth++;
      else if (s[j] === "}" && --depth === 0) return [s.slice(i + 1, j), j + 1];
    }
    return [s.slice(i + 1), s.length];
  }
  if (s[i] === "\\") {
    const m = /^\\([A-Za-z]+|.)/.exec(s.slice(i));
    return [m[0], i + m[0].length];
  }
  return [s[i] || "", i + 1];
}

/** Canonical form: no spaces, no braces around single tokens, \hat\beta == \hat{\beta}. */
export function canon(tex) {
  return tex.replace(/\s+/g, "").replace(/\{([^{}])\}/g, "$1").replace(/\{(\\[A-Za-z]+)\}/g, "$1");
}

/** The family of a symbol: an index-only subscript replaced by "_*" (r_t, r_{t-1} -> r_*). */
export function family(sym) {
  const m = /^(.*?)_(.*)$/.exec(canon(sym));
  if (!m) return canon(sym);
  const sub = m[2].replace(/^\{|\}$/g, "");
  return INDEX.test(sub) ? `${m[1]}_*` : canon(sym);
}

/** Every symbol of a TeX string, in order of first appearance, each as written (decoration and subscript). */
export function extractSymbols(tex) {
  const s = String(tex || "");
  const raw = [];
  const indices = new Set();
  const scan = (src) => {
    let i = 0;
    while (i < src.length) {
      const c = src[i];
      if (c === "\\") {
        const m = /^\\([A-Za-z]+)/.exec(src.slice(i));
        if (!m) {                                    // \\ (a line break, with an optional [6pt]), \, \; \$ ...
          i += 2;
          if (src[i - 1] === "\\" && src[i] === "[") i = src.indexOf("]", i) + 1 || src.length;
          continue;
        }
        const name = m[1];
        i += m[0].length;
        if (DROP_ARG.has(name)) { [, i] = arg(src, i); continue; }
        if (DECOR.has(name)) {
          const [base, j] = arg(src, i);
          i = j;
          const inner = extractSymbols(base);
          if (inner.length === 1) i = take(`\\${name}{${inner[0]}}`, src, i);
          else scan(base);
          continue;
        }
        if (GREEK.has(name)) { i = take(`\\${name}`, src, i); continue; }
        continue;                                    // operators, functions, spacing, relations, \frac, \left ...
      }
      if (/[A-Za-z]/.test(c)) { i = take(c, src, i + 1); continue; }
      if (c === "_" || c === "^") {                  // limits or exponents of a non-symbol: scan their content
        const [a, j] = arg(src, i + 1);
        if (c === "_" && INDEX.test(a)) for (const ch of a) if (LONE_INDEX.has(ch)) indices.add(ch);
        scan(a);
        i = j;
        continue;
      }
      i++;
    }
  };
  const take = (base, src, i) => {
    let j = i;
    while (src[j] === " ") j++;
    if (src[j] === "^") {                            // a superscript (s^2, R^{(k)}, \beta^{\mathrm{std}}): its content
      const [sup, k] = arg(src, j + 1);              // is scanned; a subscript after it still belongs to the symbol
      let q = k;
      while (src[q] === " ") q++;
      if (src[q] !== "_") { raw.push(base); scan(sup); return k; }
      scan(sup);
      j = q;
    }
    if (src[j] === "_") {
      const [sub, k] = arg(src, j + 1);                // a named subscript (\mathrm{EQ}, p) is part of the symbol
      if (INDEX.test(sub)) { for (const ch of sub) if (LONE_INDEX.has(ch)) indices.add(ch); }
      raw.push(`${base}_{${sub}}`);
      return k;
    }
    raw.push(base);
    return i;
  };
  scan(s);
  const out = [];
  const seen = new Set();
  for (const sym of raw) {
    const c = canon(sym);
    if (LONE_INDEX.has(c) && indices.has(c)) continue;
    if (!seen.has(c)) { seen.add(c); out.push(sym); }
  }
  return out;
}

/** Does a formula hold a relation (=, ≈, ≤, ≥, <, >, ≡, ∝)? (Decision 172(6)(1) for inline formulas.) */
export function hasRelation(tex) {
  return /(^|[^\\])(=|<|>)|\\(le|leq|ge|geq|approx|equiv|propto|neq|ne|lt|gt|leqslant|geqslant)(?![A-Za-z])|[≈≤≥≡∝<>]/
    .test(String(tex || ""));
}

/** The symbols of a formula not matched by any of the given defined TeX strings. */
export function missingSymbols(tex, defined) {
  const exact = new Set(defined.map(canon));
  const fams = new Set(defined.map(family));
  return extractSymbols(tex).filter((s) => !exact.has(canon(s)) && !fams.has(family(s)));
}
