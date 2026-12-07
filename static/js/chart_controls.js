// Decision 90(7) and 90(9): the controls every chart carries. S / M / L (remembered per chart in this browser, guarded
// storage, never in the address) and, on /curves, the y-axis bounds: Auto, or Fixed with a min and max in % (in the
// address as y=<chart>:<min>,<max>;…, decision 90(9)). Each chart registers how to redraw itself; one delegated handler
// serves every control on the page.
//
// Modes (CSS in tearsheet.css): "wide" (a chart on its own: S 50 %, M 75 %, L full width; default L), "grid" and
// "tile" (a card in a grid: L spans the row, S narrows the chart; default M), "cv" (the /curves country cards: S, M, L
// span 2, 3 or 6 of the six columns; default M).

import { validBounds } from "./chart_core.js";
import { urlState, provide, syncUrl, isLink } from "./url_state.js";

export const CHART_SIZES = ["S", "M", "L"];
export const SIZE_KEY = "macrolab.chartSizes";
export const DEFAULT_SIZE = { wide: "L", grid: "M", tile: "M", cv: "M" };

let store = null;
try { store = window.localStorage; } catch { store = null; }
let sizes = {};
try { sizes = JSON.parse((store && store.getItem(SIZE_KEY)) || "{}") || {}; } catch { sizes = {}; }

const bounds = { ...(urlState.y || {}) };   // chart key -> {min, max} (fixed); absent = Auto
const fixedOpen = new Set(Object.keys(bounds));   // charts showing the Fixed fields (also while the input is invalid)
const redraws = new Map();
provide("y", () => ({ ...bounds }));

// Decision 137: the curve charts' maturity axis, Linear (default) or Log, kept in this browser and in the address
// (xs=us,cmp). A link names its own (91(1)): the browser's choice applies only to a bare page.
export const XSCALE_KEY = "macrolab.chartXScale";
let storedLog = [];
try { storedLog = JSON.parse((store && store.getItem(XSCALE_KEY)) || "[]") || []; } catch { storedLog = []; }
const logCharts = new Set(urlState.xs || (isLink ? [] : (Array.isArray(storedLog) ? storedLog : [])));
provide("xs", () => [...logCharts]);

/** "log" or "linear" for a chart's maturity axis. */
export function xScaleOf(key) { return logCharts.has(key) ? "log" : "linear"; }

function setXScale(key, kind) {
  if (kind === "log") logCharts.add(key); else logCharts.delete(key);
  try { if (store) store.setItem(XSCALE_KEY, JSON.stringify([...logCharts])); } catch { /* not kept */ }
  document.querySelectorAll(`[data-ch-x-for="${key}"] [data-ch-x]`).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.chX === kind)));
  syncUrl();
  const r = redraws.get(key);
  if (r) r();
}

/** The chart's size: the saved choice, else its mode's default. */
export function chartSize(key, mode = "grid") {
  return CHART_SIZES.includes(sizes[key]) ? sizes[key] : DEFAULT_SIZE[mode] || "M";
}

/** Fixed bounds for a chart ({min, max}) or null for Auto. */
export function yBounds(key) { return bounds[key] || null; }

/** How to redraw a chart after its size or bounds change. */
export function registerChart(key, redraw) { redraws.set(key, redraw); }

/** The attributes a chart (wide) or its card (grid, tile, cv) carries. */
export function sizeAttrs(key, mode) {
  return `data-ch-key="${key}" data-ch-mode="${mode}" data-ch-size="${chartSize(key, mode)}"`;
}

/** S / M / L buttons, and with y: true the Auto / Fixed bounds control. */
/** Decision 92(5): a page that keeps its own address (/fund, in the hash) sets the starting bounds and hears changes. */
const boundListeners = [];
export function setInitialBounds(obj) {
  for (const [k, b] of Object.entries(obj || {})) { bounds[k] = b; fixedOpen.add(k); }
}
export function onBoundsChange(fn) { boundListeners.push(fn); }
export function allBounds() { return { ...bounds }; }

export function controlsHtml(key, mode, { y = false, unit = "%", x = false } = {}) {
  const size = chartSize(key, mode);
  const sz = `<span class="ch-size" role="group" aria-label="Chart size" data-ch-size-for="${key}">${CHART_SIZES.map((s) =>
    `<button type="button" data-ch-size="${s}" aria-pressed="${s === size}" title="${{ S: "Small", M: "Medium", L: "Large" }[s]}">${s}</button>`).join("")}</span>`;
  const xs = xScaleOf(key);
  const xHtml = x ? `<span class="ch-x" role="group" aria-label="Maturity axis" data-ch-x-for="${key}"><span class="ch-y-lab">x:</span>` +
    `<button type="button" data-ch-x="linear" aria-pressed="${xs === "linear"}">Linear</button>` +
    `<button type="button" data-ch-x="log" aria-pressed="${xs === "log"}" title="maturity on a log scale (display only)">Log</button></span>` : "";
  if (!y) return `<span class="ch-ctl">${sz}${xHtml}</span>`;
  const b = bounds[key];
  const open = fixedOpen.has(key);
  const yHtml = `<span class="ch-y" role="group" aria-label="Y-axis bounds" data-ch-y-for="${key}">
      <span class="ch-y-lab">y:</span>
      <button type="button" data-ch-y="auto" aria-pressed="${!open}">Auto</button><button type="button" data-ch-y="fixed" aria-pressed="${open}">Fixed</button>
      <span class="ch-y-fields"${open ? "" : " hidden"}><input type="number" step="any" data-ch-y-min aria-label="y-axis minimum, %" value="${b ? b.min : ""}">–<input type="number" step="any" data-ch-y-max aria-label="y-axis maximum, ${unit || "value"}" value="${b ? b.max : ""}">${unit}</span>
      <span class="ch-y-note" role="status"></span></span>`;
  return `<span class="ch-ctl">${sz}${yHtml}${xHtml}</span>`;
}

/** Apply a size to every element of a chart and redraw it. */
function setSize(key, size) {
  sizes[key] = size;
  try { if (store) store.setItem(SIZE_KEY, JSON.stringify(sizes)); } catch { /* not kept */ }
  document.querySelectorAll(`[data-ch-key="${key}"]`).forEach((el) => el.setAttribute("data-ch-size", size));
  document.querySelectorAll(`[data-ch-size-for="${key}"] [data-ch-size]`).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.chSize === size)));
  window.dispatchEvent(new CustomEvent("macrolab:chart-size", { detail: { key, size } }));
  const r = redraws.get(key);
  if (r) r();
}

function setBounds(key, b) {
  if (b) bounds[key] = b; else delete bounds[key];
  syncUrl();
  for (const fn of boundListeners) fn(key, b);
  const r = redraws.get(key);
  if (r) r();
}

let ready = false;
/** One delegated handler for every chart control on the page (safe to call more than once). */
export function initChartControls() {
  if (ready) return;
  ready = true;
  document.addEventListener("click", (e) => {
    const sb = e.target.closest("[data-ch-size-for] [data-ch-size]");
    if (sb) { setSize(sb.closest("[data-ch-size-for]").dataset.chSizeFor, sb.dataset.chSize); return; }
    const xb = e.target.closest("[data-ch-x-for] [data-ch-x]");
    if (xb) { setXScale(xb.closest("[data-ch-x-for]").dataset.chXFor, xb.dataset.chX); return; }
    const yb = e.target.closest("[data-ch-y-for] [data-ch-y]");
    if (!yb) return;
    const group = yb.closest("[data-ch-y-for]");
    const key = group.dataset.chYFor;
    const fixed = yb.dataset.chY === "fixed";
    group.querySelectorAll("[data-ch-y]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.chY === yb.dataset.chY)));
    group.querySelector(".ch-y-fields").hidden = !fixed;
    group.querySelector(".ch-y-note").textContent = "";
    if (fixed) {
      fixedOpen.add(key);
      const v = validBounds(group.querySelector("[data-ch-y-min]").value, group.querySelector("[data-ch-y-max]").value);
      if (v) setBounds(key, v);
      else group.querySelector("[data-ch-y-min]").focus();
    } else {
      fixedOpen.delete(key);
      setBounds(key, null);
    }
  });
  document.addEventListener("change", (e) => {
    const inp = e.target.closest("[data-ch-y-for] input");
    if (!inp) return;
    const group = inp.closest("[data-ch-y-for]");
    const key = group.dataset.chYFor;
    const lo = group.querySelector("[data-ch-y-min]").value, hi = group.querySelector("[data-ch-y-max]").value;
    if (lo.trim() === "" || hi.trim() === "") { group.querySelector(".ch-y-note").textContent = ""; return; }
    const v = validBounds(lo, hi);
    group.querySelector(".ch-y-note").textContent = v ? "" : "ignored: min must be a number below max";
    if (v) setBounds(key, v);
  });
}
