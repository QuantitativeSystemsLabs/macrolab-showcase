// Decision 130(2), R5: the typesetting helper. tex() with the vendored KaTeX (cache; never a blank), the Unicode-to-LaTeX
// conversion of flat symbols, and the split of a plain string into text and math parts.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { tex, toTex, splitMath, cacheSize, T, MATH_CHARS } from "../../static/js/math.js";

const require = createRequire(import.meta.url);
const katex = require("../../static/vendor/katex/katex.min.js");

test("tex renders inline KaTeX with MathML, cached by string", () => {
  const a = tex("\\lambda", katex);
  assert.match(a, /class="katex"/);
  assert.match(a, /<math/);                                          // HTML + MathML
  assert.doesNotMatch(a, /katex-display/);                           // inline, not display
  const n = cacheSize();
  assert.equal(tex("\\lambda", katex), a);
  assert.equal(cacheSize(), n);                                      // the second call is a cache hit
});

test("a failing KaTeX shows the LaTeX source, never a blank", () => {
  const broken = { renderToString() { throw new Error("boom"); } };
  assert.equal(tex("\\rho^{*}", broken), '<span class="tex-src">\\rho^{*}</span>');
  assert.match(tex("\\frac{1}{", katex), /\S/);                      // throwOnError false: KaTeX's own error markup
  assert.equal(tex("x<y", { renderToString() { throw new Error(); } }), '<span class="tex-src">x&lt;y</span>');
});

test("flat Unicode symbols to LaTeX", () => {
  const cases = { "R²": "R^{2}", "χ²₃": "\\chi^{2}_{3}", "ρ*": "\\rho^{*}", "√252": "\\sqrt{252}", "√h": "\\sqrt{h}",
    "ŷ": "\\hat{y}", "Σ⁻¹": "\\Sigma^{-1}", "x₁": "x_{1}", "%²": "\\%^{2}", "β": "\\beta", "Δ": "\\Delta", "ε": "\\varepsilon",
    "θ": "\\theta", "≤": "\\le", "⌈": "\\lceil", "y\u0302": "\\hat{y}", "r\u0304\u00b2": "\\bar{r}^{2}", "\u03bc\u0303": "\\tilde{\\mu}" };
  for (const [u, l] of Object.entries(cases)) {
    const parts = splitMath(u);
    assert.equal(parts.length, 1, u);
    assert.equal(parts[0].tex, l, u);
    assert.equal(toTex(u), l, u);
  }
});

test("splitMath keeps the words and typesets only the symbols", () => {
  const p = splitMath("Correlation pull (λ, 0–1)");
  assert.deepEqual(p.map((x) => x.text ?? `[${x.tex}]`), ["Correlation pull (", "[\\lambda]", ", 0–1)"]);
  const q = splitMath("R² 0.32, N 235; χ² with 2 degrees");
  assert.deepEqual(q.map((x) => x.text ?? `[${x.tex}]`), ["[R^{2}]", " 0.32, N 235; ", "[\\chi^{2}]", " with 2 degrees"]);
  assert.deepEqual(splitMath("Real yield, % per bp"), [{ text: "Real yield, % per bp" }]);
  assert.ok(MATH_CHARS.test("ε = y − ŷ") && !MATH_CHARS.test("Equity −10.00%"));
  assert.equal(T("\\lambda"), '<span data-tex="\\lambda"></span>');
});

test("labels carry inline TeX between \\( \\), and money with $ never collides", async () => {
  const { splitInline } = await import("../../static/js/math.js");
  assert.deepEqual(splitInline("Half-lengths, \\(c = 1\\)"), [{ text: "Half-lengths, " }, { tex: "c = 1" }]);
  assert.deepEqual(splitInline("Book volatility $134,535 a year"), [{ text: "Book volatility $134,535 a year" }]);
  assert.deepEqual(splitInline("\\(h = 56\\) trading days"), [{ tex: "h = 56" }, { text: " trading days" }]);
});
