// The guide on the Lab 4 page (brief lab4-page item 4.1; chapter 1.7). The server renders the Markdown; this script
// typesets its display formulas with the vendored KaTeX and gives the typesetter the guide's own symbol definitions
// (its Where bullets and its Section 16 table), so an inline relation is defined in the guide's words.
import { startTypesetting, texDisplay } from "./math.js";
import { SYMBOLS } from "./symbols.js";
import { extractSymbols } from "./where.js";

// Symbols the guide uses in a formula but defines nowhere in its Where bullets or its Section 16 table.
const EXTRA = {
  "D_{G0}": "G0's edge over random, D for the coin-flip control gate (guide §5.1), in R",
  "g_i": "event i's drift gap: its forward move before costs minus the comparison m_i (guide §15 row 19), in R",
  "f_i": "event i's forward move at the horizon after costs; f_i^gross before costs (guide §15 row 19), in R",
};

const data = document.getElementById("guide-symbols");
if (data) {
  const table = {};
  for (const [tex, meaning] of Object.entries(JSON.parse(data.textContent))) {
    table[tex] = [meaning, ""];
    // also under the form the formula reader extracts (R^{\text{net}}_i is read as R_i, \mathbb{E}[\cdot] as E)
    for (const sym of extractSymbols(tex)) if (!(sym in table)) table[sym] = [meaning, ""];
  }
  for (const [tex, meaning] of Object.entries(EXTRA)) if (!(tex in table)) table[tex] = [meaning, ""];
  SYMBOLS.guide = table;
}
for (const d of document.querySelectorAll(".lab4-display[data-display-tex]")) {
  d.innerHTML = texDisplay(d.getAttribute("data-display-tex"));
}
startTypesetting(document.body);
if (location.hash) {
  const t = document.getElementById(decodeURIComponent(location.hash.slice(1)));
  if (t) t.scrollIntoView();
}
