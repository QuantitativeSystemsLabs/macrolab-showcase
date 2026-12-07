// L2-8 step 5 (decision 87(2)): the pinned-dates spread table under each country chart. Rows: the page date and every
// pinned date, sorted; one row per consecutive pair, plus earliest to latest when there are at least three dates
// (chart_core.spreadPairs). The values come from GET /api/curves/slopes/between (nearest earlier stored date per country,
// W in weekdays, d = 5 bp × √(W/20), the decision 67 label). The basis follows the Slopes section's choice (decision 17,
// stated above each table). Rows are cached per (country, pair, basis, from, to); only missing rows are requested.

import { escapeHtml, fmtSigned } from "./format.js";
import { spreadPairs, mapLimit, spreadColumns } from "./chart_core.js";
import { urlState, provide, syncUrl } from "./url_state.js";

export const SPREAD_COUNTRIES = ["us", "uk", "de", "jp", "fr"];         // France: decision 101(9)
const PAIRS = [{ key: "2s10s", text: "2s10s" }, { key: "5s30s", text: "5s30s" }, { key: "3m10y", text: "3m10y" }];
const rowCache = new Map();        // `${country}|${pair}|${basis}|${from}|${to}` -> row from the API
const available = new Map();       // `${country}|${pair}|${basis}` -> whether the stored curve has both legs
let requests = 0;
if (typeof window !== "undefined") window.__macrolabSpreadRequests = () => requests;
const chosen = { ...(urlState.pairs || {}) };   // country -> pair key (default 2s10s; decision 89(4): from the address)
provide("pairs", () => ({ ...chosen }));
let generation = 0;                // decision 88(1): only the latest render writes the tables (no stale basis)

// Decision 88(3): "Show levels" per table, remembered in this browser (guarded storage).
export const LEVELS_KEY = "macrolab.curves.spreadLevels";
let levels = {};
try { levels = JSON.parse(window.localStorage.getItem(LEVELS_KEY) || "{}") || {}; } catch { levels = {}; }
function keepLevels() {
  try { window.localStorage.setItem(LEVELS_KEY, JSON.stringify(levels)); } catch { /* not kept */ }
}

const rowKey = (c, pair, basis, a, b) => `${c}|${pair}|${basis}|${a}|${b}`;
const num = (v, d) => (v === null || v === undefined ? "—" : Number(v).toFixed(d));
const pct = (v) => (v === null || v === undefined ? "—" : `${Number(v).toFixed(2)}%`);

async function getJson(path) {
  const r = await fetch(path);
  if (!r.ok) throw new Error(`${r.status}`);
  return r.json();
}

/** Fetch the rows of one table that are not cached yet (one request per table). */
async function ensureRows(country, pair, basis, pairs) {
  const missing = pairs.filter(([a, b]) => !rowCache.has(rowKey(country, pair, basis, a, b)));
  if (!missing.length && available.has(`${country}|${pair}|${basis}`)) return;
  requests += 1;
  const q = missing;
  const j = await getJson(`/api/curves/slopes/between?country=${country}&pair=${pair}&basis=${basis}&pairs=${q.map(([a, b]) => `${a}:${b}`).join(",")}`);
  available.set(`${country}|${pair}|${basis}`, j.pair_available);
  available.set(`basis|${country}|${pair}|${basis}`, { label: j.pair_label, basis: j.basis_label, note: j.note });
  j.rows.forEach((r, i) => rowCache.set(rowKey(country, pair, basis, q[i][0], q[i][1]), r));
}

function tableHtml(country, pair, basis, pairs, offered, size) {
  const info = available.get(`basis|${country}|${pair}|${basis}`) || {};
  const [sLeg, lLeg] = pair === "2s10s" ? ["2Y", "10Y"] : pair === "5s30s" ? ["5Y", "30Y"] : ["3M", "10Y"];
  const show = Boolean(levels[country]);
  const cols = spreadColumns(show, size);           // decision 90(8): S and M narrow, L every column
  const buttons = offered.map((p) => `<button type="button" data-spread-pair="${p.key}" data-country="${country}" aria-pressed="${p.key === pair}">${p.text}</button>`).join("");
  const head = { from: "From", to: "To", short: sLeg, long: lLeg, slope: "Slope, bp", dshort: `Δ${sLeg}, bp`, dlong: `Δ${lLeg}, bp`,
    dslope: "Δslope, bp", w: "W", d: "d, bp", label: "Label" };
  const rows = pairs.map(([a, b]) => {
    const r = rowCache.get(rowKey(country, pair, basis, a, b));
    if (!r) return "";
    const tip = r.rule || r.reason || "";
    const cell = {
      from: `<td>${escapeHtml(r.from || a)}${r.from_moved ? "*" : ""}</td>`,
      to: `<td>${escapeHtml(r.to || b)}${r.to_moved ? "*" : ""}</td>`,
      short: `<td class="num">${pct(r.short_from)} → ${pct(r.short_to)}</td>`,
      long: `<td class="num">${pct(r.long_from)} → ${pct(r.long_to)}</td>`,
      slope: `<td class="num">${num(r.slope_from_bp, 1)} → ${num(r.slope_to_bp, 1)}</td>`,
      dshort: `<td class="num">${fmtSigned(r.delta_short_bp, 1)}</td>`,
      dlong: `<td class="num">${fmtSigned(r.delta_long_bp, 1)}</td>`,
      dslope: `<td class="num">${fmtSigned(r.delta_slope_bp, 1)}</td>`,
      w: `<td class="num">${r.w}</td>`,
      d: `<td class="num">${num(r.d_bp, 1)}</td>`,
      label: `<td class="sp-label" title="${escapeHtml(tip)}">${r.label ? escapeHtml(r.label) : '<span class="muted">—</span>'}</td>`,
    };
    // The columns not shown are in the row's tooltip (decision 90(8))
    const hiddenCols = [["dshort", `Δ${sLeg} ${fmtSigned(r.delta_short_bp, 1)} bp`], ["dlong", `Δ${lLeg} ${fmtSigned(r.delta_long_bp, 1)} bp`],
      ["w", `W ${r.w}`], ["d", `d ${num(r.d_bp, 1)} bp`]].filter(([k]) => !cols.includes(k)).map(([, t]) => t);
    return `<tr${hiddenCols.length ? ` title="${escapeHtml(hiddenCols.join(" · "))}"` : ""}>${cols.map((k) => cell[k]).join("")}</tr>`;
  }).join("");
  return `<div class="sp-head"><span class="sp-title">Spread between pinned dates</span> <span class="sp-pairs" role="group" aria-label="Spread pair">${buttons}</span>
      ${size === "L" ? "" : `<button type="button" class="sp-levels" data-spread-levels="${country}" aria-pressed="${show}">${show ? "Hide levels" : "Show levels"}</button>`}</div>
    <p class="caption sp-basis">${escapeHtml(info.label || pair)} · basis: ${escapeHtml(info.basis || basis)}${info.note ? ` · ${escapeHtml(info.note)}` : ""} (the Slopes section's basis choice)</p>
    <div class="sp-scroll"><table class="sp-table" data-columns="${cols.join(",")}"><thead><tr>${cols.map((k) => `<th>${head[k]}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table></div>
    <p class="caption">* nearest earlier stored date. W = weekdays after the earlier date up to and including the later; d = 5 bp × √(W/20), rounded to 0.5 bp (decision 67). Hover a label for the rule with its numbers.</p>`;
}

/** Fill every country's table for the page date and the pinned dates; hidden when there is no pin. */
export async function renderSpreadTables(day, pinDates, basis, sizeOf = () => null) {
  const nodes = [...document.querySelectorAll("[data-spread]")];
  if (!pinDates.length) {
    for (const n of nodes) { n.hidden = true; n.innerHTML = ""; }
    return;
  }
  const pairs = spreadPairs([day, ...pinDates]);
  const gen = ++generation;
  await mapLimit(nodes, 4, async (node) => {
    const country = node.dataset.spread;
    if (!SPREAD_COUNTRIES.includes(country)) { node.hidden = true; return; }
    try {
      // 3m10y is offered only where the stored curve on this basis publishes a 3-month tenor (84(6))
      if (!available.has(`${country}|3m10y|${basis}`)) await ensureRows(country, "3m10y", basis, []);
      const offered = PAIRS.filter((p) => p.key !== "3m10y" || available.get(`${country}|3m10y|${basis}`));
      const pair = offered.some((p) => p.key === chosen[country]) ? chosen[country] : "2s10s";
      await ensureRows(country, pair, basis, pairs);
      if (gen !== generation) return;          // a newer render (another basis, pin or pair) owns the table now
      node.innerHTML = tableHtml(country, pair, basis, pairs, offered, sizeOf(country));
      node.hidden = false;
    } catch (err) {
      node.innerHTML = `<p class="error">Spread table: ${escapeHtml(err.message)}</p>`;
      node.hidden = false;
    }
  });
}

/** The pair buttons (delegated from the grid). Returns true when a button was handled. */
export function onPairClick(e, rerender) {
  const lv = e.target.closest("[data-spread-levels]");
  if (lv) {
    levels[lv.dataset.spreadLevels] = !levels[lv.dataset.spreadLevels];
    keepLevels();
    rerender();
    return true;
  }
  const b = e.target.closest("[data-spread-pair]");
  if (!b) return false;
  chosen[b.dataset.country] = b.dataset.spreadPair;
  syncUrl();
  rerender();
  return true;
}
