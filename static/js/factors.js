// Lab 3 (decisions 116–121, readability 127): /factors. Reads only MacroLab's own local API (/api/factors/...); never an
// outside host. Settings persist in this browser (localStorage, guarded) and in the address (only non-defaults;
// exclusion ranges only with "Copy link with exclusions", 116(3)). 127 A1: every section is a drawer, closed on load and
// never remembered; the address's #anchor opens the drawer it names. R1–R4: numbers in tables, words before symbols,
// no internal values, method and notes in a closed drawer under each view (factors_read.js).

import { initDisclosures } from "./disclosure.js";
import { startTypesetting, richText, formulaBlock, texDisplay } from "./math.js";
import { initRolling, refreshRolling, rollingQuery } from "./factors_rolling.js";   // decision 183
import {
  defaults, sanitize, validRange, apiQuery, SPAN, encodeState, decodeState, fmtPct, fmtUsd, FAMILIES, WINDOWS, SERIES,
  MATRIX_SIZES, DIVERGING, DIAG_BG, divergingColour, scaleValue, cellPx, tickPair, PAIR_TEX, pairWhere,
} from "./factors_core.js";
import { VIEWS as GEO_VIEWS, geoWidth, compassScale, ticks, signed, geoQuery, ellipsoidAxisLabel,
  SCALES as GEO_SCALES, compassDefault, stripRows, placeLabels, labelWidth, stripLeft, planeAxisName,
  scaledPoints, axisLabel, quadrantLines, RAW_NOTE, betaTitle, valueLabel, betaTableRows, betaLegend } from "./factors_geometry.js";
import {
  l32Defaults, sanitizeL32, encodeL32, decodeL32, exposureQuery, bookExposureQuery, stressQuery, validRow, PRESETS,
  MODE3, FACTOR_KEYS, HSIZES, rowOptions, sanitizeFs, modelLabel, PAGE_FS, localRefusal, varQuery, modelSummary, sampleChanged,
  setRiskModel, bookQuery, seriesQuery, episodesQuery, rowParam,
} from "./factors_l32_core.js";
import { exposureRows, betaRows, betaNote, sectorRows, liquidityRows, liquidityLine, modelBasedRows, episodeRows,
  EPISODE_LABEL } from "./factors_book.js";
import { activeBook, ioLine, emptyText, chainParts, breakdownRows, MARK, NO_BOOK } from "./factors_chain.js";
import { stabilityHtml, STABILITY_METHOD } from "./stability.js";
import { renderDataStatus } from "./export_line.js";
import { enhanceSelect, enhanceChecks } from "./picker.js";                                  // decision 210(1)
const geoMax = 200;           // 210(2): the default of the setting geometry_instruments (the server states the limit)
import { labelledTex, fittedTex, fitLine, coefficientRows, chartKind, fitSvg, sumsBar,
  SQUARES_MAX_POINTS, fittedModelTex, workedDay, workedDayTex, workedDayLines, symbolKeyRows } from "./factors_fit.js";
import {
  windowLine, methodLines, riskRows, exposureFitRows, bookExposure, planeRows, bowlRows, ellipsoidRows, compassRows,
  mode3Rows, status, num as rnum, NO_DATA, horizonText, betaUsedLines, factorBarRows, regimeLine, regimeRow,
  holdingsRows, accountLine, scopeLine, grossLine, headerUnit, stripUnit,
} from "./factors_read.js";
import { fmtNum } from "./format.js";
import { constructionQuery, renderConstruction, initConstruction } from "./factors_construction.js";   // 207(1)
import { trendRows, triggerRows, compositeBar, trendChartSvg, statRows, STAT_HEADERS, swatch, SECTOR_CELL, SECTOR_CELL_TITLE,
  trendSummary, chartSentence } from "./factors_trend.js";

const $ = (id) => document.getElementById(id);
const KEY = "macrolab.factors";
const SIZE_KEY = "macrolab.factors.sizes";          // 118(4): per browser, not in the address
const L32_KEY = "macrolab.factors.l32";              // 119: exposures, hypothetical book, stress (per browser and link)
let state = defaults();
let l32 = l32Defaults();
let factorMeta = {};
let factorMethod = [];
let contractsTable = {};                                // 128 B1: /api/factors/series' CONTRACTS (with size)
let instrumentKeys = [];                                // imported instruments (USD-notional rows)
let seriesKeys = [];                                    // every series the compass can show
let lastHoldings = {};                                  // the book's (or the hypothetical book's) notionals
let unavailable = {};                                   // 132(4): factor -> "not available for this window (…)"

/** 132(4): a factor not available for the window cannot be a compass axis: its option is disabled, with the reason. */
function markGeoOptions() {
  for (const id of ["fx-geo-f1", "fx-geo-f2"]) {
    for (const o of $(id).options) {
      const why = unavailable[o.value];
      o.disabled = !!why;
      o.title = why || "";
    }
  }
}

/** 136 A3: the geometry's factor pickers list the chosen factors only; a choice outside the set moves to the first
 *  chosen factor (Factor 2 to the next one, or keeps "none"). */
function fillGeoFactors() {
  // 138 B2: the plane's pickers list the series' regressors in the model (its own factor is left out when chosen)
  const own = geo.view === "plane" ? FACTOR_KEYS.find((k) => factorMeta[k] && factorMeta[k].series === geo.series) : null;
  const chosen = l32.fs.filter((k) => factorMeta[k] && k !== own);
  const fac = chosen.map((k) => [k, factorMeta[k].name]);
  const fill = (id, items) => $(id).replaceChildren(...items.map(([v, t]) => el("option", { value: v, text: t })));
  fill("fx-geo-f1", fac);
  fill("fx-geo-f2", [...fac, ["none", "none (ranked strip on Factor 1)"]]);
  if (!chosen.includes(geo.f1)) geo.f1 = chosen[0] || "equity";
  if (geo.f2 !== "none" && (!chosen.includes(geo.f2) || geo.f2 === geo.f1)) {
    geo.f2 = chosen.find((k) => k !== geo.f1) || "none";
  }
  $("fx-geo-f1").value = geo.f1; $("fx-geo-f2").value = geo.f2;
  markGeoOptions();
}

/** 136(2): the "Model: k of 7 factors" line in every dependent section when k < 7, and the controls' label. */
function syncModelLines() {
  const label = modelLabel(l32.fs, l32.frows);
  $("fx-fs-label").textContent = label;
  $("fx-mb-summary").textContent = modelSummary(l32.ex, l32.fs, state);
  // 151(3): "Model: … (set in the bar above)" in the Regression model, Book exposure, Stress and Geometry: the sticky
  // model bar is the one place the model is set.
  for (const n of document.querySelectorAll("[data-model-line] [data-model-text]")) n.textContent = label;
}

/** 151(3): the model bar's height (with the section links above it on a wide window) keeps anchored sections from
 *  hiding under it; at phone width the bar collapses to one row that opens the controls. */
function initModelBar() {
  const bar = $("fx-modelbar"), toc = $("fx-toc");
  const measure = () => {
    const tocH = getComputedStyle(toc).position === "sticky" ? toc.offsetHeight : 0;
    const barH = getComputedStyle(bar).position === "sticky" ? bar.offsetHeight : 0;   // 209(4): the bar scrolls
    document.documentElement.style.setProperty("--fx-toc-h", `${tocH}px`);
    document.documentElement.style.setProperty("--fx-sticky-h", `${tocH + barH}px`);
  };
  if (window.ResizeObserver) { const ro = new ResizeObserver(measure); ro.observe(bar); ro.observe(toc); }
  window.addEventListener("resize", measure);
  measure();
  // 153(1): the marker opens the Sample group's Exclusions control.
  $("fx-mb-excl").addEventListener("click", (ev) => {
    ev.preventDefault();
    const d = $("fx-excl");
    $("fx-more").open = true;                                        // 209(6): the exclusions sit in More settings
    d.open = true;
    d.scrollIntoView({ block: "center" });
    const s = d.querySelector("summary");
    if (s) s.focus({ preventScroll: true });
  });
  $("fx-mb-toggle").addEventListener("click", () => {
    const open = bar.classList.toggle("fx-mb-open");
    $("fx-mb-toggle").setAttribute("aria-expanded", String(open));
    measure();
  });
}

function renderFsBoxes() {
  const box = $("fx-fs-boxes");
  box.replaceChildren(...FACTOR_KEYS.map((k) => el("label", { class: "fx-fs-box" },
    el("input", { type: "checkbox", value: k, ...(l32.fs.includes(k) ? { checked: "" } : {}) }),
    ` ${(factorMeta[k] || { name: k }).name} `)));
}
let fromLink = false;
let sizes = { regime: "M", heat: "M", geo: "M" };
const GEO_KEY = "macrolab.factors.geo";                // 121(4): the geometry view and its pickers (per browser)
let geo = { view: "compass", f1: "equity", f2: "real_yield", series: "ZN", a: "ES", b: "ZN", c: "CL", scale: "cov" };
try { geo = { ...geo, ...(JSON.parse(localStorage.getItem(GEO_KEY) || "{}") || {}) }; } catch { /* defaults */ }
if (!GEO_VIEWS.includes(geo.view)) geo.view = "compass";
if (!GEO_SCALES.includes(geo.scale)) geo.scale = "cov";
let geo3d = null;
let geoTicket = 0;
let lastGeo = null;
let lastRegime = null;
let lastExposure = null;
let fitUi = { squares: "none", av: null };                // 136 B6: chart state (this visit only, not in the address)
try { sizes = { ...sizes, ...(JSON.parse(localStorage.getItem(SIZE_KEY) || "{}") || {}) }; } catch { /* defaults */ }
for (const k of ["regime", "heat", "geo"]) if (!MATRIX_SIZES.includes(sizes[k])) sizes[k] = "M";

function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") n.className = v; else if (k === "text") n.textContent = v; else n.setAttribute(k, v);
  }
  for (const k of kids) if (k != null) n.append(k);
  return n;
}

function load() {
  const linked = decodeState(location.search);
  const linked32 = decodeL32(location.search);
  if (linked || linked32) {                         // 91(1): a link's settings start from the defaults
    fromLink = true;
    l32 = linked32 || l32Defaults();
    return linked || defaults();
  }
  try { l32 = sanitizeL32(JSON.parse(localStorage.getItem(L32_KEY) || "null")); } catch { l32 = l32Defaults(); }
  try { return sanitize(JSON.parse(localStorage.getItem(KEY) || "null")); } catch { return defaults(); }
}

function save() {
  if (!fromLink) {
    try {
      localStorage.setItem(KEY, JSON.stringify(state));
      localStorage.setItem(L32_KEY, JSON.stringify(l32));
    } catch { /* storage unavailable: this visit only */ }
  }
  const q = encodeL32(l32, new URLSearchParams(encodeState(state))).toString();
  history.replaceState(null, "", location.pathname + (q ? "?" + q : "") + location.hash);
}

async function getJson(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return r.json();
}

// ---- drawers (127 A1) ---------------------------------------------------------------------------------------------

function drawerOf(id) {
  const s = $(id);
  return s ? s.querySelector(":scope > details.fx-drawer") : null;
}

function isOpen(id) {
  const d = drawerOf(id);
  return !!(d && d.open);
}

/** Open the drawer the address's #anchor (or a link) names; nothing is remembered between visits. */
function openFromHash(hash) {
  const id = decodeURIComponent((hash || "").replace(/^#/, ""));
  const d = id && drawerOf(id);
  if (d && !d.open) d.open = true;
}

function setStatus(section, text) {
  const n = $(`fx-st-${section}`);
  if (n) n.textContent = text || "";
}

function initDrawers() {
  for (const d of document.querySelectorAll("details.fx-drawer")) d.open = false;       // closed on load, always
  openFromHash(location.hash);
  window.addEventListener("hashchange", () => openFromHash(location.hash));
  $("fx-toc").addEventListener("click", (ev) => {
    const a = ev.target.closest("a[href^='#']");
    if (a) openFromHash(a.getAttribute("href"));
  });
  // "How the factors are built" links (Book exposure, Stress, Geometry) open the Regression model (exposures) section
  // (its anchor stays #exposures) and its factor table.
  document.addEventListener("click", (ev) => {
    const a = ev.target.closest("a.fx-open-method");
    if (!a) return;
    openFromHash("#exposures");
    $("fx-factor-method").open = true;
  });
  drawerOf("geometry").addEventListener("toggle", (ev) => { if (ev.target.open) refreshGeometry(); });
  drawerOf("regime").addEventListener("toggle", (ev) => { if (ev.target.open && lastRegime) renderMatrix(lastRegime); });
}

/** R2: formulas only in the Method drawers, rendered with the vendored KaTeX (the TeX source if it failed to load). */
function renderTex(root = document) {
  for (const n of root.querySelectorAll(".fx-tex[data-tex]")) {
    if (n.dataset.done) continue;
    try {
      if (window.katex) window.katex.render(n.dataset.tex, n, { displayMode: true, throwOnError: false, output: "htmlAndMathml" });
      else n.textContent = n.dataset.tex;
    } catch { n.textContent = n.dataset.tex; }
    n.dataset.done = "1";
  }
}

// ---- controls ------------------------------------------------------------

function syncControls() {
  const preset = WINDOWS.includes(state.window);
  const range = !!state.from;                                         // 132(4): a date-range window
  $("fx-window").value = range ? "range" : preset ? String(state.window) : "custom";
  $("fx-window-days").hidden = range || preset;
  $("fx-window-range").hidden = !range && $("fx-window").value !== "range";
  $("fx-from").value = state.from || "";
  $("fx-to").value = state.to || "";
  $("fx-window-days").value = String(state.window);
  for (const r of document.querySelectorAll('input[name="fx-freq"]')) r.checked = r.value === state.freq;
  $("fx-mb-summary").textContent = modelSummary(l32.ex, l32.fs, state);          // 152(5): the collapsed bar's row
  $("fx-mb-excl").hidden = !sampleChanged(state);                                // 153(1): the open bar's marker
  $("fx-cl").checked = state.cl;
  // 134(4): the regime's reading (days to an as-of date, or a date range) and ranking (preset, span, range, full).
  const lbPreset = [1, 5, 21, 63].includes(state.lookback);
  $("fx-lookback").value = state.rfrom ? "range" : lbPreset ? String(state.lookback) : "custom";
  $("fx-lookback-days").hidden = !!state.rfrom || lbPreset;
  $("fx-lookback-days").value = String(state.lookback);
  $("fx-asof-wrap").hidden = !!state.rfrom;
  $("fx-asof").value = state.asof || "";
  $("fx-reading-range").hidden = !state.rfrom && $("fx-lookback").value !== "range";
  $("fx-rfrom").value = state.rfrom || ""; $("fx-rto").value = state.rto || "";
  const span = SPAN.exec(state.rank || "");
  $("fx-rank").value = span ? "span" : state.rank;
  $("fx-rank-span").hidden = !span && $("fx-rank").value !== "span";
  if (span) { $("fx-rank-n").value = span[1]; $("fx-rank-unit").value = span[2]; }
  $("fx-rank-range").hidden = state.rank !== "range" && $("fx-rank").value !== "range";
  $("fx-hfrom").value = state.hfrom || ""; $("fx-hto").value = state.hto || "";
  for (const b of document.querySelectorAll("#fx-picker-boxes input")) b.checked = state.series.includes(b.value);
  for (const r of document.querySelectorAll('input[name="fx-mx"]')) r.checked = r.value === state.matrix;
  for (const g of document.querySelectorAll("[data-fx-size]")) {
    for (const b of g.querySelectorAll("button")) b.setAttribute("aria-pressed", String(b.dataset.size === sizes[g.dataset.fxSize]));
  }
  $("fx-regime").dataset.size = sizes.regime;
  $("fx-excl-count").textContent = String(state.ranges.length);
  const ul = $("fx-excl-list");
  ul.replaceChildren();
  state.ranges.forEach((r, i) => {
    const b = el("button", { type: "button", class: "pin-btn fx-ex-remove", "data-i": String(i), text: "remove" });
    ul.append(el("li", { "data-range": `${r.start},${r.end},${r.scope}` },
      `${r.start} to ${r.end} (${r.scope}): ${r.label} `, b));
  });
}

function changed() {
  fromLink = false;          // 91(1): a link's settings are not saved; the reader's own later changes are
  save();
  syncControls();
  refresh();
}

function initControls() {
  const scope = $("fx-ex-scope");
  for (const v of ["all", ...FAMILIES, "DXY"]) scope.append(el("option", { value: v, text: v }));
  $("fx-window").addEventListener("change", () => {
    const v = $("fx-window").value;
    if (v === "custom") { $("fx-window-days").hidden = false; $("fx-window-range").hidden = true; $("fx-window-days").focus(); return; }
    if (v === "range") { $("fx-window-range").hidden = false; $("fx-window-days").hidden = true; $("fx-from").focus(); return; }
    state.window = Number(v);
    state.from = ""; state.to = "";
    changed();
  });
  $("fx-window-days").addEventListener("change", () => {
    const n = Number($("fx-window-days").value);
    if (Number.isInteger(n) && n >= 2 && n <= 20000) { state.window = n; state.from = ""; state.to = ""; changed(); }
  });
  // 132(4): a date range From (required) to To (empty: the latest common date).
  const setRange = () => {
    const f = $("fx-from").value, t = $("fx-to").value;
    if (!f) return;
    if (t && t < f) { $("fx-to").setCustomValidity("To is before From"); $("fx-to").reportValidity(); return; }
    $("fx-to").setCustomValidity("");
    state.from = f; state.to = t;
    changed();
  };
  $("fx-from").addEventListener("change", setRange);
  $("fx-to").addEventListener("change", setRange);
  for (const r of document.querySelectorAll('input[name="fx-freq"]')) {
    r.addEventListener("change", () => { state.freq = r.value; changed(); });
  }
  $("fx-cl").addEventListener("change", () => { state.cl = $("fx-cl").checked; changed(); });
  // 134(4): the regime's reading and ranking controls.
  $("fx-lookback").addEventListener("change", () => {
    const v = $("fx-lookback").value;
    if (v === "custom") { $("fx-lookback-days").hidden = false; $("fx-reading-range").hidden = true; $("fx-asof-wrap").hidden = false; $("fx-lookback-days").focus(); return; }
    if (v === "range") { $("fx-reading-range").hidden = false; $("fx-lookback-days").hidden = true; $("fx-asof-wrap").hidden = true; $("fx-rfrom").focus(); return; }
    state.lookback = Number(v); state.rfrom = ""; state.rto = "";
    changed();
  });
  $("fx-lookback-days").addEventListener("change", () => {
    const n = Number($("fx-lookback-days").value);
    if (!(Number.isInteger(n) && n >= 2 && n <= 20000)) {
      $("fx-lookback-days").setCustomValidity("at least 2 trading days: realised volatility of fewer is not defined");
      $("fx-lookback-days").reportValidity(); return;
    }
    $("fx-lookback-days").setCustomValidity("");
    state.lookback = n; state.rfrom = ""; state.rto = ""; changed();
  });
  $("fx-asof").addEventListener("change", () => { state.asof = $("fx-asof").value; changed(); });
  const setReading = () => {
    const f = $("fx-rfrom").value, t = $("fx-rto").value;
    if (!f) return;
    if (t && t < f) { $("fx-rto").setCustomValidity("To is before From"); $("fx-rto").reportValidity(); return; }
    $("fx-rto").setCustomValidity("");
    state.rfrom = f; state.rto = t; state.asof = ""; changed();
  };
  $("fx-rfrom").addEventListener("change", setReading);
  $("fx-rto").addEventListener("change", setReading);
  $("fx-rank").addEventListener("change", () => {
    const v = $("fx-rank").value;
    if (v === "span") { $("fx-rank-span").hidden = false; $("fx-rank-range").hidden = true; $("fx-rank-n").focus(); return; }
    if (v === "range") { $("fx-rank-range").hidden = false; $("fx-rank-span").hidden = true; $("fx-hfrom").focus(); return; }
    state.rank = v; state.hfrom = ""; state.hto = ""; changed();
  });
  const setSpan = () => {
    const n = Number($("fx-rank-n").value);
    if (!(Number.isInteger(n) && n >= 1)) return;
    state.rank = `c${n}${$("fx-rank-unit").value}`; state.hfrom = ""; state.hto = ""; changed();
  };
  $("fx-rank-n").addEventListener("change", setSpan);
  $("fx-rank-unit").addEventListener("change", setSpan);
  const setRankRange = () => {
    const f = $("fx-hfrom").value, t = $("fx-hto").value;
    if (!f) return;
    if (t && t < f) { $("fx-hto").setCustomValidity("To is before From"); $("fx-hto").reportValidity(); return; }
    $("fx-hto").setCustomValidity("");
    state.rank = "range"; state.hfrom = f; state.hto = t; changed();
  };
  $("fx-hfrom").addEventListener("change", setRankRange);
  $("fx-hto").addEventListener("change", setRankRange);
  $("fx-ex-add").addEventListener("click", () => {
    const r = validRange({ start: $("fx-ex-start").value, end: $("fx-ex-end").value, scope: $("fx-ex-scope").value,
      label: $("fx-ex-label").value.trim() });
    if (!r) { $("fx-ex-msg").textContent = "ignored: a start date, an end date on or after it, and a scope are needed"; return; }
    $("fx-ex-msg").textContent = "";
    state.ranges.push(r);
    changed();
  });
  $("fx-excl-list").addEventListener("click", (ev) => {
    const b = ev.target.closest(".fx-ex-remove");
    if (!b) return;
    state.ranges.splice(Number(b.dataset.i), 1);
    changed();
  });
  const copy = async (withRanges) => {
    const q = encodeL32(l32, new URLSearchParams(encodeState(state, { withRanges }))).toString();
    const url = location.origin + location.pathname + (q ? "?" + q : "");
    try { await navigator.clipboard.writeText(url); $("fx-copy-status").textContent = "Copied"; }
    catch { $("fx-copy-status").textContent = url; }
  };
  // 118(5): the matrix picker (all ticked by default) and correlation / covariance.
  const boxes = $("fx-picker-boxes");
  for (const k of SERIES) {
    boxes.append(el("label", {}, el("input", { type: "checkbox", value: k, "data-series": k }), ` ${k} `));
  }
  boxes.addEventListener("change", () => {
    state.series = SERIES.filter((k) => boxes.querySelector(`input[value="${k}"]`).checked);
    changed();
  });
  enhanceChecks(boxes, { label: "Search series for the matrix" });                     // 210(1)
  $("fx-pick-all").addEventListener("click", () => { state.series = [...SERIES]; changed(); });
  $("fx-pick-none").addEventListener("click", () => { state.series = []; changed(); });
  for (const r of document.querySelectorAll('input[name="fx-mx"]')) {
    r.addEventListener("change", () => { state.matrix = r.value; changed(); });
  }
  // 118(4): S / M / L on the regime bars, the matrix and the geometry (redraw only; no request).
  for (const g of document.querySelectorAll("[data-fx-size]")) {
    g.addEventListener("click", (ev) => {
      const b = ev.target.closest("button[data-size]");
      if (!b) return;
      sizes[g.dataset.fxSize] = b.dataset.size;
      try { localStorage.setItem(SIZE_KEY, JSON.stringify(sizes)); } catch { /* this visit only */ }
      syncControls();
      if (lastRegime) renderMatrix(lastRegime);
      if (g.dataset.fxSize === "geo" && lastGeo) drawGeometry(lastGeo);
    });
  }
  if (window.ResizeObserver) {
    let w = 0;
    new ResizeObserver((es) => {
      const nw = Math.round(es[0].contentRect.width);
      if (nw !== w) { w = nw; if (lastRegime && sizes.heat === "L" && isOpen("regime")) renderMatrix(lastRegime); }
    }).observe($("regime"));
  }
  initL32();
  // 145(6): Reset all: every setting on this page back to its default (window, frequency, exclusions, the regime, the
  // factor set, the hypothetical book, stress, the geometry's pickers); sizes stay (they are a display preference).
  $("fx-reset-all").addEventListener("click", () => {
    state = defaults();
    l32 = l32Defaults();
    geo = { view: "compass", f1: "equity", f2: "real_yield", series: "ZN", a: "ES", b: "ZN", c: "CL", scale: "cov" };
    fitUi = { squares: "none", av: null };
    saveGeo();
    fillGeoFactors();
    syncL32();
    changed();
    changedL32();
  });
  $("fx-copy").addEventListener("click", () => copy(false));
  $("fx-copy-ex").addEventListener("click", () => copy(true));
}

// ---- shared pieces (R1, R4) ----------------------------------------------------------------------------------------

/** 161: a "How to read" drawer's lines, one per item (a short list); nothing when the payload has none. */
function setHowTo(id, lines) {
  const n = $(id);
  if (!n) return;
  n.replaceChildren(el("ul", { class: "fx-howto-list" }, ...(lines || []).map((t) => {
    const li = el("li");
    li.append(richText(t));                                           // at most one formula, as inline TeX
    return li;
  })));
}

function setNotes(id, lines) {
  const n = $(id);
  const good = (lines || []).filter((t) => t && !/\b(null|undefined|NaN)\b/.test(String(t)));
  n.replaceChildren(...(good.length ? good : ["No further notes."]).map((t) => el("p", { class: "fx-note fx-prose" }, richText(t))));
}

function setWindow(id, settings, n) {
  $(id).textContent = windowLine(settings, n);
}

/** A label·value table (R1), or the one line saying why it is empty (R3). */
function kvTable(id, res) {
  if (!res || res.empty) return el("p", { class: "fx-absent", id, text: (res && res.empty) || NO_DATA });
  const body = el("tbody");
  for (const [label, value] of res.rows) {
    body.append(el("tr", {}, el("th", { scope: "row" }, richText(label)), el("td", { class: "num", text: value })));
  }
  return el("table", { class: "fx-table fx-kv", id }, body);
}

/** 151(5): every table on the page: the unit stated once, in its column header (a cell "−$4,347" under "(USD)" reads
 *  "−4,347"), and a dash, not a blank, where a cell does not apply. Idempotent; run after each render. */
function tidyTables(root = document) {
  for (const t of root.querySelectorAll("table.fx-table")) {
    const units = [...t.querySelectorAll("thead th")].map((th) => headerUnit(th.textContent));
    for (const tr of t.querySelectorAll("tbody tr")) {
      [...tr.children].forEach((td, i) => {
        if (td.childElementCount) return;                             // typeset or structured cells are left alone
        const next = stripUnit(td.textContent, units[i]);
        if (next !== td.textContent) td.textContent = next;
      });
    }
  }
}

function table(id, headers, rows, numFrom = 1) {
  const head = el("tr", {}, ...headers.map((h, i) => el("th", { scope: "col", class: i >= numFrom ? "num" : "", text: h })));
  const body = el("tbody");
  for (const r of rows) body.append(el("tr", r.attrs || {}, ...r.cells.map((c, i) => el("td", { class: i >= numFrom ? "num" : "", text: c }))));
  return el("table", { class: "fx-table", id }, el("thead", {}, head), body);
}

// ---- Book (the hypothetical book; register 13.58) ---------------------------------------------------------------

function renderBook(j) {
  setStatus("book", status.book(j));
  if (!j || !j.book) {
    $("fx-state-line").textContent = "";
    $("fx-book").replaceChildren(el("p", { class: "fx-absent", id: "fx-no-book", text: (j && j.message) || NO_BOOK }));
    $("fx-book-kv").replaceChildren();
    setNotes("fx-book-notes", []);
    return;
  }
  const b = j.book;
  $("fx-state-line").textContent = `Book: ${BOOK_HYP_LABEL} (${b.label}).`;
  const rc = {};
  for (const c of (j.risk && j.risk.contributions) || []) rc[c.family] = c.rc_share;
  const head = el("tr", {}, ...["Code", "Family", "Side", "Size", "Price used", "Notional (USD)", "Weight",
    "Share of book volatility"].map((h, i) => el("th", { scope: "col", class: i >= 3 && i !== 4 ? "num" : "", text: h })));
  const body = el("tbody");
  const denom = b.denominator_usd;
  for (const p of b.positions) {
    const size = p.contracts != null ? `${p.contracts} contract${p.contracts === 1 ? "" : "s"}` :
      p.shares != null ? `${p.shares} share${p.shares === 1 ? "" : "s"}` : "USD notional";
    body.append(el("tr", { "data-root": p.code },
      el("td", { text: p.code }), el("td", { text: p.series }), el("td", { text: p.side }),
      el("td", { class: "num", text: size }),
      el("td", { text: p.price ? `${p.price} (${p.price_date})${p.stale ? " stale" : ""}` : "—", ...(p.note ? { title: p.note } : {}) }),
      el("td", { class: "num", text: fmtUsd(p.notional_usd) }),
      el("td", { class: "num", text: denom ? fmtPct(p.notional_usd / denom, 1) : "—" }),
      el("td", { class: "num", text: p.series in rc ? fmtPct(rc[p.series], 1) : "—" })));
  }
  $("fx-book").replaceChildren(el("table", { class: "fx-table", id: "fx-book-table" }, el("thead", {}, head), body));
  const rows = [
    ["Gross notional (USD)", fmtUsd(b.gross_notional_usd)],
    ["Net notional (USD)", fmtUsd(b.net_notional_usd)],
    ["Hypothetical account value (base for %)", denom ? fmtUsd(denom) : "none entered: USD only"],
  ];
  if (denom) rows.push(["Gross leverage (sum of absolute notionals ÷ base)", `${b.gross_leverage.toFixed(2)}×`],
    ["Net leverage", `${b.net_leverage.toFixed(2)}×`]);
  $("fx-book-kv").replaceChildren(kvTable("fx-book-summary", { rows }));
  renderMeasures(j.measures);
  setNotes("fx-book-notes", ["Rows: the hypothetical book entered below (Hypothetical book section), or a book saved on the Import data page.",
    "Beta-adjusted net: the sum of each holding's notional × its beta on SPY's excess return over its last 252 daily rows; a holding with fewer than 60 rows is left out, named.",
    "Days to liquidate: |notional| ÷ (participation rate × median daily dollar volume over the last 63 rows); the futures stores hold no volume.",
    "Shares: shares × the last stored close; a close older than 7 days is marked stale.",
    "Weight = signed notional ÷ the hypothetical account value; notional = contracts × multiplier × the family's latest settled price, or USD as typed."]);
}

// ---- Risk -----------------------------------------------------------------------------------------------------------

function renderRisk(j) {
  const r = j && j.risk;
  setStatus("risk", status.risk(j));
  setWindow("fx-risk-window", j && j.settings, r && r.n);
  const empty = (text) => {
    $("fx-risk-line").replaceChildren(el("p", { class: "fx-absent", text }));
    $("fx-rc").replaceChildren();
    setNotes("fx-risk-notes", methodLines(j && j.settings));
  };
  renderAsync(j);
  if (!j || !j.book) { empty((j && j.message) || NO_BOOK); return; }
  if (!r && j.model_based && j.model_based.label) {                 // 198(4)(2): the model-based figures
    $("fx-risk-line").replaceChildren(el("p", { class: "fx-banner", id: "fx-model-based", text: j.model_based.label }),
      kvTable("fx-risk-table", { rows: modelBasedRows(j.model_based) }));
    $("fx-rc").replaceChildren();
    setNotes("fx-risk-notes", [`Annualisation ${j.model_based.annualisation}.`,
      "Model-based: factor variance plus specific variance (residuals uncorrelated), as Book exposure states; a holding with a short history is fitted on its own history to the window's end.",
      ...methodLines(j.settings)]);
    return;
  }
  if (!r) { empty(j.reason || (j.settings && j.settings.book_blocked) || "Book-level risk is not available for these settings."); return; }
  $("fx-risk-line").replaceChildren(kvTable("fx-risk-table", riskRows(r)));
  const rows = r.contributions.map((c) => el("div", { class: "fx-rc-row", "data-family": c.family },
    el("span", { class: "fx-rc-key", text: c.family }),
    el("span", { class: "fx-rc-track" }, el("span", { class: c.rc_share < 0 ? "fx-rc-bar neg" : "fx-rc-bar",
      style: `width:${Math.min(100, Math.abs(c.rc_share) * 100).toFixed(1)}%` })),
    el("span", { class: "fx-rc-val", text: `${fmtPct(c.rc_share, 1)} of book volatility · ${fmtUsd(c.rc_annual_usd)} a year` })));
  $("fx-rc").replaceChildren(el("p", { class: "caption", text: "Share of book volatility by family (the shares add up to 100%):" }), ...rows);
  setNotes("fx-risk-notes", [`Annualisation ${r.annualisation}.`,
    "Shares are Euler contributions: each family's notional times its covariance with the book, divided by the book's variance.",
    `Percentages: ${r.denominator_label || "no hypothetical account value entered: USD only"}.`, ...methodLines(j.settings)]);
}

// ---- VaR ------------------------------------------------------------------------------------------------------------

/** 152(7): a historical VaR or ES cell, with a note line "thin tail: k observations" when the tail holds fewer than 5. */
function thinCell(text, r) {
  if (!r.thin_tail) return el("td", { class: "num", text });
  return el("td", { class: "num fx-thin" }, stripUnit(text, "USD"), el("span", { class: "fx-thin-note", text: `thin tail: ${r.tail_n} observation${r.tail_n === 1 ? "" : "s"}` }));
}

function renderVar(j, book) {
  setStatus("var", j.error ? "not available" : status.var(j, book));
  setWindow("fx-var-window", j.settings, j.var && j.var.n);
  if (!j.var && j.model_based && j.model_based.var_rows) {       // 198(4)(2): parametric VaR and ES on the model's σ
    const head = el("tr", {}, ...["Method", "Confidence", "Horizon", "VaR (%)", "VaR (USD)", "Expected shortfall (%)",
      "Expected shortfall (USD)"].map((h, i) => el("th", { scope: "col", class: i >= 3 ? "num" : "", text: h })));
    const body = el("tbody", {}, ...j.model_based.var_rows.map((r) => el("tr", { "data-row": `${r.method}-${r.alpha}-${r.horizon}` },
      el("td", { text: r.method }), el("td", { text: `${Math.round(r.alpha * 100)}%` }),
      el("td", { text: r.horizon + (r.label ? " (√10-scaled)" : "") }),
      el("td", { class: "num", text: fmtPct(r.var, 2) }), el("td", { class: "num", text: fmtUsd(r.var_usd) }),
      el("td", { class: "num", text: fmtPct(r.es, 2) }), el("td", { class: "num", text: fmtUsd(r.es_usd) }))));
    $("fx-var").replaceChildren(el("p", { class: "fx-banner", id: "fx-var-model-based", text: j.model_based.label }),
      el("table", { class: "fx-table", id: "fx-var-table" }, el("thead", {}, head), body));
    setNotes("fx-var-notes", ["Parametric: normal, mean taken as 0, on the model-based σ.", ...methodLines(j.settings)]);
    return;
  }
  if (!j.var) {
    // 151(7)(g): with no book the section says what to do.
    const why = j.error ? j.error : book && book.kind === "hypothetical" ? (j.reason || "Not available for these settings.") :
      emptyText(book);
    $("fx-var").replaceChildren(el("p", { class: "fx-absent", text: why }));
    setNotes("fx-var-notes", methodLines(j.settings));
    return;
  }
  const head = el("tr", {}, ...["Method", "Confidence", "Horizon", "VaR (%)", "VaR (USD)", "Expected shortfall (%)",
    "Expected shortfall (USD)", "Losses in the tail"].map((h, i) => el("th", { scope: "col", class: i >= 3 ? "num" : "", text: h })));
  const body = el("tbody");
  for (const r of j.var.rows) {
    body.append(el("tr", { "data-row": `${r.method}-${r.alpha}-${r.horizon}`, ...(r.label ? { title: r.label } : {}) },
      el("td", { text: r.method }), el("td", { text: `${Math.round(r.alpha * 100)}%` }),
      el("td", { text: r.horizon + (r.label ? " (√10-scaled)" : "") }),
      el("td", { class: "num", text: fmtPct(r.var, 2) }), thinCell(fmtUsd(r.var_usd), r),
      el("td", { class: "num", text: fmtPct(r.es, 2) }), thinCell(fmtUsd(r.es_usd), r),
      el("td", { class: "num", text: r.tail_count == null ? "—" : `${r.tail_count} of ${j.var.n}` })));
  }
  const parts = [el("p", { class: "caption fx-book-src", id: "fx-var-source", text: `Book: ${book ? book.label : ""}` }),
    el("table", { class: "fx-table", id: "fx-var-table" }, el("thead", {}, head), body)];
  const extra = ["10-day figures: √10-scaled (assumes independent, identically distributed daily returns)."];
  // 114(2)(d), 152(7): a tail of a handful of losses is marked in the VaR and ES cells ("thin tail: k observations").
  if (j.var.denominator_label && j.var.denominator_label !== "% of account value") {
    extra.unshift(`VaR and expected shortfall percentages: ${j.var.denominator_label}; the USD figures need no account value.`);
  }
  $("fx-var").replaceChildren(...parts);
  setNotes("fx-var-notes", [...j.var.notes, ...extra, ...methodLines(j.settings)]);
}

// ---- Regime ---------------------------------------------------------------------------------------------------------

function renderRegime(j) {
  setStatus("regime", status.regime(j));
  $("fx-regime-line").textContent = regimeLine(j);
  const rows = j.volatility.map((v) => {
    if (!v.imported) return el("div", { class: "fx-rc-row", "data-family": v.key }, el("span", { class: "fx-rc-key", text: v.key }),
      el("span", { class: "fx-rc-val", text: "not imported" }));
    // 134(4): a family not ranked is named with its reason, never ranked on a shorter span.
    if (v.percentile == null) return el("div", { class: "fx-rc-row", "data-family": v.key }, el("span", { class: "fx-rc-key", text: v.key }),
      el("span", { class: "fx-rc-val fx-not-ranked", text: v.not_ranked || "not ranked" }));
    const r = regimeRow(v);
    return el("div", { class: "fx-rc-row", "data-family": v.key, title: r.tip },
      el("span", { class: "fx-rc-key", text: v.key }),
      el("span", { class: "fx-rc-track" }, el("span", { class: "fx-rc-bar fx-pctl", style: `width:${(v.percentile * 100).toFixed(1)}%` })),
      el("span", { class: "fx-rc-val", text: r.text }));
  });
  $("fx-regime").replaceChildren(...(j.header_notes || []).map((t) => el("p", { class: "caption fx-prose fx-regime-note", text: `${t}.` })), ...rows);
  setWindow("fx-regime-window", j.settings, j.matrix && j.matrix.n);
  setNotes("fx-regime-notes", [...(j.notes || []), ...methodLines(j.settings)]);
  lastRegime = j;
  renderMatrix(j);
}

function covText(v) {
  const a = Math.abs(v);
  return (v < 0 ? "−" : "") + a.toFixed(a >= 100 ? 0 : a >= 10 ? 1 : 2);
}

// 118(4)-(6): the matrix of the chosen series at S, M or L; fixed −1..+1 colours (covariance scaled to the largest
// absolute off-diagonal value in view); the diagonal greyed and labelled with each series' annualised volatility.
function renderMatrix(j) {
  const m = j.matrix;
  const key = $("fx-heat-key");
  if (!m.keys.length) {
    $("fx-heat").replaceChildren(el("p", { class: "fx-absent", id: "fx-heat-empty", text: m.empty || "Too few observations." }));
    key.replaceChildren();
    return;
  }
  const k = m.keys.length;
  const avail = Math.max(0, $("regime").clientWidth - 70);        // the row label's column is about 70 px
  const px = cellPx(sizes.heat, k, avail);
  const font = Math.max(10, Math.round(px * 0.26));
  const cov = m.kind === "cov";
  const head = el("tr", {}, el("th", {}), ...m.keys.map((x) => el("th", { scope: "col", text: x })));
  const body = el("tbody");
  m.values.forEach((row, i) => body.append(el("tr", {}, el("th", { scope: "row", text: m.keys[i] }),
    ...row.map((v, c) => {
      const diag = i === c;
      const sig = `vol ${m.vol_annual_pct[i].toFixed(1)}%`;
      const { bg, fg } = diag ? { bg: DIAG_BG, fg: "#000000" } : divergingColour(scaleValue(v, m.kind, m.scale_max));
      const text = diag ? sig : (cov ? covText(v) : fmtNum(v, 2));
      const title = diag ? `${m.keys[i]}: annualised volatility ${m.vol_annual_pct[i].toFixed(2)}%` +
        (cov ? `; variance ${fmtNum(v, 2)} ${m.unit}` : "") :
        `${m.keys[i]} / ${m.keys[c]}: ${cov ? `${fmtNum(v, 3)} ${m.unit}` : fmtNum(v, 3)}`;
      const inPair = !diag && state.pair.length === 2 && state.pair.includes(m.keys[i]) && state.pair.includes(m.keys[c]);
      const td = el("td", { class: (diag ? "fx-heat-cell fx-diag" : "fx-heat-cell") + (inPair ? " fx-pair-cell" : ""), title, text,
        "data-a": m.keys[i], "data-b": m.keys[c],
        style: `background:${bg};color:${fg};width:${px}px;height:${px}px;font-size:${font}px` });
      if (!diag) td.addEventListener("click", () => { state.pair = [m.keys[i], m.keys[c]]; changed(); });   // 172(3)
      return td;
    }))));
  const tbl = el("table", { class: "fx-heat", id: "fx-heat-table", "data-size": sizes.heat, "data-cell": String(px) },
    el("colgroup", {}, el("col", {}), ...m.keys.map(() => el("col", { style: `width:${px}px` }))),
    el("thead", {}, head), body);
  const what = cov ? `Covariance, annualised (${m.annualisation}), ${m.unit}` : "Correlation";
  $("fx-heat").replaceChildren(tbl, el("p", { class: "caption", text:
    `${what}; N = ${m.n}. The diagonal shows each series' annualised volatility.` }));
  const lo = cov ? `−${covText(m.scale_max)}` : "−1", hi = cov ? `+${covText(m.scale_max)}` : "+1";
  key.replaceChildren(
    el("span", { class: "fx-key-scale" },
      el("span", { class: "fx-key-bar", style: `background:linear-gradient(to right, ${DIVERGING.neg}, ${DIVERGING.mid}, ${DIVERGING.pos})` }),
      el("span", { class: "fx-key-ticks" }, el("span", { id: "fx-key-lo", text: lo }), el("span", { id: "fx-key-mid", text: "0" }),
        el("span", { id: "fx-key-hi", text: hi }))),
    el("span", { class: "caption", id: "fx-key-note", text: cov ?
      `0 at the centre; scale: the largest absolute off-diagonal value in view, ${covText(m.scale_max)} ${m.unit}` :
      "0 at the centre; fixed scale from −1 to +1" }));
  renderPair(m);
}

// 172(3): the pair picker (the matrix's ticked series; at most two) and the pair table, on the matrix's own rows.
function renderPair(m) {
  const box = $("fx-pair");
  if (!box) return;
  const picks = el("div", { class: "fx-pair-picker", id: "fx-pair-picker" }, el("span", { class: "caption", text: "Pair (two series; or click a matrix cell): " }),
    ...m.keys.map((k) => {
      const cb = el("input", { type: "checkbox", value: k, "data-pair": k });
      cb.checked = state.pair.includes(k);
      cb.addEventListener("change", () => { state.pair = tickPair(state.pair, k); changed(); });
      return el("label", {}, cb, ` ${k} `);
    }));
  const pr = m.pair;
  if (!pr) {
    box.replaceChildren(picks, el("p", { class: "caption", id: "fx-pair-empty",
      text: state.pair.length === 2 ? "Tick both series in the matrix's own picker to see their pair." : "Tick two series to see their pair." }));
    return;
  }
  const f = (x, d) => fmtNum(x, d);
  const rows = [
    ["\\sigma_{i}", `${pr.a}'s annualised volatility`, `${f(pr.sigma_a, 4)}%`],
    ["\\sigma_{j}", `${pr.b}'s annualised volatility`, `${f(pr.sigma_b, 4)}%`],
    ["\\rho_{ij}", "their correlation", f(pr.rho, 6)],
    ["\\rho_{ij}\\,\\sigma_{i}\\,\\sigma_{j}", "the product", `${f(pr.product, 6)} %²`],
    ["\\sigma_{ij}", "the matrix's covariance cell", `${f(pr.cell, 6)} %² (agree to rounding)`],
  ];
  const tbl = el("table", { class: "fx-table fx-kv", id: "fx-pair-table" },
    el("tbody", {}, ...rows.map(([s, label, v]) => el("tr", {}, el("th", { scope: "row" }, el("span", { "data-tex": s }), ` ${label}`),
      el("td", { class: "num", text: v })))));
  const fb = el("div");
  fb.innerHTML = formulaBlock({ tex: PAIR_TEX, where: pairWhere(pr) });
  box.replaceChildren(picks, fb, tbl, el("p", { class: "caption", id: "fx-pair-note",
    text: `${pr.note} N = ${pr.n}.${(pr.warnings || []).length ? " " + pr.warnings.join(" ") : ""}` }));
}

// ---- Data -----------------------------------------------------------------------------------------------------------

function renderData(rows) {
  setStatus("data", status.data(rows));
  const head = el("tr", {}, ...["Series", "First", "Last", "Method", "Rolls", "Labelled", "Freshness"]
    .map((h) => el("th", { scope: "col", text: h })));
  const body = el("tbody");
  for (const r of rows) {
    if (!r.imported) { body.append(el("tr", { "data-key": r.key }, el("td", { text: r.key }), el("td", { colspan: "6", text: "not imported" }))); continue; }
    const labels = [];
    const n = (k, one, many) => `${k} ${k === 1 ? one : many}`;
    if (r.flags && r.flags.length) labels.push(`${n(r.flags.length, "roll", "rolls")}: held into first position day (pre-2009)`);
    if (r.zero_gap_rolls && r.zero_gap_rolls.length) labels.push(`${n(r.zero_gap_rolls.length, "month", "months")}: roll not detectable (zero gap); returns unaffected`);
    if (r.non_positive_prices && r.non_positive_prices.length) labels.push(`non-positive settlement ${r.non_positive_prices.join(", ")} (see the CL switch)`);
    if (r.label) labels.push(r.label);
    body.append(el("tr", { "data-key": r.key, class: r.stale ? "fx-stale" : "" },
      el("td", { text: r.key }), el("td", { text: r.first_date }), el("td", { text: r.last_date }),
      el("td", { text: r.method || "—" }), el("td", { class: "num", text: r.rolls == null ? "—" : String(r.rolls) }),
      el("td", { class: "fx-labels", text: labels.join("; ") || "—" }),
      el("td", { text: `${r.age_days} day${r.age_days === 1 ? "" : "s"} old` })));        // the reminder: 142(2)
  }
  $("fx-data").replaceChildren(rows.length ? el("table", { class: "fx-table", id: "fx-data-table" }, el("thead", {}, head), body)
    : el("p", { class: "fx-absent", text: "No series imported." }));
}

// ---- 154(5): the CTA trend state card (Regime section) --------------------------------------------------------------

let lastTrend = null;
const trendShow = new Set();                                         // the sectors drawn beside TSMOM (this visit)

// 172(4): the 12 futures named, under the sector rows: CME's contract name, exchange, sector, multiplier with its unit,
// the current outright tick and its value; source and checked date beneath. Nothing computed uses them.
function renderInstruments(ins) {
  const box = $("fx-trend-instruments");
  if (!box) return;
  if (!ins || !ins.rows || !ins.rows.length) { box.replaceChildren(); return; }
  const heads = ["Family", "CME contract name", "Exchange", "Sector", "Multiplier", "Outright tick", "Tick value (USD)"];
  const tbl = el("table", { class: "fx-table", id: "fx-trend-instr" },
    el("thead", {}, el("tr", {}, ...heads.map((h, i) => el("th", { scope: "col", class: i >= 5 ? "num" : "", text: h })))),
    el("tbody", {}, ...ins.rows.map((r) => el("tr", { "data-key": r.family },
      el("td", { text: r.family }), el("td", { text: r.name }), el("td", { text: r.exchange }), el("td", { text: r.sector }),
      el("td", { text: `${r.multiplier} (${r.unit})` }), el("td", { class: "num", text: r.tick }),
      el("td", { class: "num", text: r.tick_value_usd, title: r.tick_source })))));
  box.replaceChildren(el("h4", { class: "fx-h4", text: "The 12 futures" }), el("div", { class: "fx-scroll" }, tbl),
    el("p", { class: "caption", id: "fx-trend-instr-note", text: `${ins.note} Source: ${ins.source}.` }));
}

function renderTrend() {
  if (!lastTrend) return;
  const { m, t } = lastTrend;
  if (t && t.construction) renderConstruction(t.construction);
  const fams = (m && m.families) || [];
  const dates = [...new Set(fams.map((f) => f.last_date))];
  $("fx-trend-asof").textContent = fams.length ?
    `Signals on daily rows, as of each family's last stored date (${dates.join(", ")}); the page's window and exclusions do not change them.` :
    "No futures families imported.";
  const head = el("tr", {}, ...["Family", "Last date", "1M (%)", "3M (%)", "12M (%)", "Alignment", "Composite (−1 to +1)"]
    .map((h, i) => el("th", { scope: "col", class: i >= 2 && i <= 4 ? "num" : "", text: h })));
  const body = el("tbody");
  for (const r of trendRows(m)) {
    const bar = compositeBar(r.composite);
    const comp = el("td", { class: "fx-trend-comp" }, bar ?
      el("span", { class: "fx-trend-track" }, el("span", { class: `fx-trend-bar ${bar.side}`,
        style: bar.side === "neg" ? `right:50%;width:${bar.half.toFixed(1)}%` : `left:50%;width:${bar.half.toFixed(1)}%` })) : "",
      el("span", { class: "fx-trend-val", text: bar ? bar.text : "—" }));
    // 161(2): a sector row's Last date, 1M, 3M and 12M read "·" with the hover text (not "—", which means missing data)
    const dot = () => el("td", { class: "num fx-trend-dot", text: (m && m.sector_cell) || SECTOR_CELL,
      title: (m && m.sector_cell_title) || SECTOR_CELL_TITLE });
    const cells = r.kind === "sector" ? [dot(), dot(), dot()] :
      r.cells.map((c) => el("td", { class: "num", text: c.text, ...(c.title ? { title: c.title } : {}) }));
    body.append(el("tr", { class: r.kind === "sector" ? "fx-trend-sector" : "", "data-key": r.key },
      el("td", { text: r.label }), r.kind === "sector" ? dot() : el("td", { text: r.last ? r.last.slice(5) : "" }), ...cells,
      el("td", { text: r.alignment }), comp));
  }
  setStatus("trend", trendSummary(m));                                 // 161(1): the drawer's one-line summary
  setHowTo("fx-trend-howto-table", m && m.how_to_read && m.how_to_read.table);
  setHowTo("fx-trend-howto-vol", m && m.how_to_read && m.how_to_read.triggers);
  setHowTo("fx-trend-howto-chart", m && m.how_to_read && m.how_to_read.chart);
  $("fx-trend-table").replaceChildren(el("table", { class: "fx-table fx-trend-table", id: "fx-trend-tbl" }, el("thead", {}, head), body));
  renderInstruments(m && m.instruments);
  const trig = triggerRows(m);
  // 161(5): the column names come from the payload, the same names the "How to read" lines quote
  $("fx-trend-vol-table").replaceChildren(table("fx-trend-vol-tbl", (m && m.trigger_headers) || [], trig.map((x) => ({
    attrs: { "data-key": x.key, ...(x.rollNote ? { title: x.rollNote } : {}),
    ...(x.rollDue ? { "data-roll": "due" } : {}) }, cells: x.cells })), 1));
  // the chart and its statistics follow the bar's window and frequency
  const show = [...trendShow];
  $("fx-trend-chart-lead").textContent = chartSentence(m, show);       // 161(6): what each drawn line is
  for (const b of document.querySelectorAll("#fx-trend-sectors button")) b.setAttribute("aria-pressed", String(trendShow.has(b.dataset.sector)));
  for (const s of document.querySelectorAll("#fx-trend-sectors [data-swatch]")) {      // 155(4): the line's colour and dash
    const w = swatch(s.dataset.swatch);
    if (w) s.style.borderTop = `3px ${w.dash ? "dashed" : "solid"} ${w.colour}`;
  }
  if (!t || !t.available) {
    $("fx-trend-chart").replaceChildren(el("p", { class: "fx-absent", text: (t && t.message) || "No TSMOM factor stored." }));
    $("fx-trend-stats").replaceChildren(); $("fx-trend-window").textContent = "";
  } else {
    const room = $("fx-trend-chart").clientWidth;                     // the chart's own room (0 while the drawer is closed)
    const width = Math.min(760, room > 0 ? room : 640);
    $("fx-trend-chart").innerHTML = trendChartSvg(t, show, width);
    $("fx-trend-stats").replaceChildren(table("fx-trend-stats-tbl", STAT_HEADERS,
      statRows(t, show).map((r) => ({ attrs: { "data-key": r.key }, cells: r.cells })), 1));
    $("fx-trend-start").textContent = t.start ? `From ${t.start}, the first date on which all four sectors are live (decision 155(2)); ` +
      "the sector lines keep their own start dates." : "";
    $("fx-trend-window").textContent = t.dates.length ? `Window: ${t.dates[0]} to ${t.dates[t.dates.length - 1]}, ${t.freq} returns · N = ${t.n}` : "";
  }
  setNotes("fx-trend-notes", [...((m && m.notes) || []),
    "Statistics as computed (decision 155(3)): CAGR, the compound annual growth (geometric); volatility, the standard deviation × √252 (×√52 weekly); Sharpe, the arithmetic mean × 252 (×52) over that volatility, an excess return with no T-bill subtracted (futures need no funding); max drawdown on the compounded path.",
    "Weekly: the factor compounded per week (decision 149).", "Volatility and the signals: on daily rows, always."]);
}

async function refresh() {
  const q = apiQuery(state);
  try {
    const [book, reg, trend, ts] = await Promise.all([getJson(`/api/factors/book?${q}`),
      getJson(`/api/factors/regime?${apiQuery(state, { regime: true })}`),
      getJson("/api/factors/cta-trend"), getJson(`/api/factors/tsmom?${q}&${constructionQuery()}`)]);   // 154(5), 207(1)
    renderRegime(reg); renderData(book.data || []);              // Book and Risk: refreshL32 (they follow the hypothetical book)
    lastTrend = { m: trend, t: ts };
    renderTrend();
    tidyTables();
    renderDataStatus($("fx-export-line"), book.export_status);       // 209(2): the futures data status
  } catch (err) {
    $("fx-state-line").textContent = `Could not load: ${err.message}`;
  }
  await refreshL32();
  syncGeo();
  if (isOpen("geometry")) refreshGeometry(); else setStatus("geometry", `${status.geometry(geo.view, null).split(":")[0]}: open to draw`);
}

// ---- L3-2b: the geometry views (decision 121(4)) --------------------------------------------------------------

function saveGeo() {
  try { localStorage.setItem(GEO_KEY, JSON.stringify(geo)); } catch { /* this visit only */ }
}

function syncGeo() {
  for (const b of document.querySelectorAll("#fx-geo-tabs button[data-view]")) b.setAttribute("aria-pressed", String(b.dataset.view === geo.view));
  for (const el2 of document.querySelectorAll("#fx-geo-pickers [data-for], #fx-geo-inst[data-for]")) el2.hidden = !el2.dataset.for.split(" ").includes(geo.view);
  const chosen = currentInst();
  for (const b of document.querySelectorAll("#fx-geo-inst-boxes input")) b.checked = chosen.includes(b.value);
  for (const k of ["f1", "f2", "series", "a", "b", "c"]) if ($(`fx-geo-${k}`).value !== geo[k]) $(`fx-geo-${k}`).value = geo[k];
  for (const b of document.querySelectorAll("#fx-geo-scale button")) b.setAttribute("aria-pressed", String(b.dataset.scale === geo.scale));
  for (const b of document.querySelectorAll("#fx-geo-beta button")) b.setAttribute("aria-pressed", String(b.dataset.beta === l32.gb));
}

function initGeometry(seriesList) {
  const fill = (id, items) => $(id).replaceChildren(...items.map(([v, t]) => el("option", { value: v, text: t })));
  fillGeoFactors();                                                   // 136 A3: the chosen factors only
  // 128 B3: the compass's instrument picker (the matrix picker's pattern); default = the book's holdings, else
  // ES, NQ, CL, GC; "default" goes back to that rule.
  $("fx-geo-inst-boxes").replaceChildren(...seriesList.map((s) => el("label", {}, el("input", { type: "checkbox", value: s.key }), ` ${s.key} `)));
  const setInst = (list) => { geo.inst = list; saveGeo(); syncGeo(); refreshGeometry(); };
  $("fx-geo-inst-boxes").addEventListener("change", () =>
    setInst([...document.querySelectorAll("#fx-geo-inst-boxes input:checked")].map((x) => x.value)));
  enhanceChecks($("fx-geo-inst-boxes"), { label: "Search instruments for the Factor betas chart",
    max: geoMax, maxText: (n) => `Geometry shows at most ${geoMax} instruments (the setting geometry_instruments): ${n} were chosen; the first ${geoMax} kept.` });
  $("fx-geo-inst-all").addEventListener("click", () => setInst(seriesList.map((s) => s.key)));
  $("fx-geo-inst-none").addEventListener("click", () => setInst([]));
  $("fx-geo-inst-default").addEventListener("click", () => setInst(null));
  // 128 B5: preset views and the vertical-axis lock (3D views).
  $("fx-geo-presets").addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-preset]");
    if (b && geo3d && geo3d.view) geo3d.view(b.dataset.preset);
  });
  $("fx-geo-lock").addEventListener("change", () => { if (geo3d && geo3d.lockPolar) geo3d.lockPolar($("fx-geo-lock").checked); });
  fill("fx-geo-series", seriesList.map((s) => [s.key, s.key]));
  const inst = seriesList.filter((s) => s.kind !== "instrument").map((s) => [s.key, s.key]);
  for (const k of ["a", "b", "c"]) fill(`fx-geo-${k}`, inst);
  $("fx-geo-tabs").addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-view]");
    if (!b) return;
    geo.view = b.dataset.view;
    // The plane needs two factors: a strip's "none" becomes the first factor other than Factor 1.
    if (geo.view === "plane" && geo.f2 === "none") geo.f2 = l32.fs.find((k) => k !== geo.f1) || "none";
    fillGeoFactors();
    saveGeo(); syncGeo(); refreshGeometry();
  });
  for (const k of ["f1", "f2", "series", "a", "b", "c"]) {
    $(`fx-geo-${k}`).addEventListener("change", () => {
      geo[k] = $(`fx-geo-${k}`).value;
      if (k === "series" && geo.view === "plane") fillGeoFactors();     // 138 B2: the series' own regressors
      saveGeo(); refreshGeometry();
    });
  }
  $("fx-geo-reset").addEventListener("click", () => { if (geo3d) geo3d.reset(); });
  $("fx-geo-legend").addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-vec]");
    if (!b || !geo3d || !geo3d.toggle) return;
    const on = b.getAttribute("aria-pressed") !== "true";
    b.setAttribute("aria-pressed", String(on));
    geo3d.toggle(b.dataset.vec, on);
  });
  $("fx-geo-beta").addEventListener("click", (ev) => {           // 145(5): Standardised | Raw (redraw only)
    const b = ev.target.closest("button[data-beta]");
    if (!b) return;
    l32.gb = b.dataset.beta === "raw" ? "raw" : "std";
    fromLink = false; save(); syncGeo();
    if (lastGeo && !lastGeo.error) drawGeometry(lastGeo);
  });
  $("fx-geo-scale").addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-scale]");
    if (b) { geo.scale = b.dataset.scale; saveGeo(); syncGeo(); refreshGeometry(); }
  });
  syncGeo();
}

/** The compass's chosen instruments: the reader's pick, else the book's holdings, else ES, NQ, CL, GC (128 B3). */
function currentInst() {
  return Array.isArray(geo.inst) ? geo.inst : compassDefault(lastHoldings, seriesKeys);
}

function geometryQuery() {
  return geoQuery(stressQuery(apiQuery(state), l32), { ...geo, inst: currentInst() });
}

// The pickers' own check, so a half-made choice (two equal factors or instruments) sends no request.
function geoChoiceError() {
  if (geo.view === "compass" && l32.fs.length < 2 && geo.f2 !== "none") {
    return "Factor betas (2D) needs two factors in the model: tick at least two in the factor set";   // 136 A3
  }
  if ((geo.view === "compass" || geo.view === "plane") && geo.f1 === geo.f2) return "Pick two different factors.";
  if (geo.view === "plane" && geo.f2 === "none") return l32.fs.length < 2 ?
    "The regression plane (3D) needs two factors in the model: tick at least two in the factor set" :
    "The plane needs a second factor: pick Factor 2.";
  if (geo.view === "compass" && !currentInst().length) return "No instruments ticked: tick at least one (or “default”).";
  const inst = geo.view === "bowl" ? [geo.a, geo.b] : geo.view === "ellipsoid" ? [geo.a, geo.b, geo.c] : [];
  if (new Set(inst).size !== inst.length) return "Pick different instruments.";
  return "";
}

async function refreshGeometry() {
  if (!$("fx-geo-view") || !isOpen("geometry")) return;            // drawn only while its drawer is open
  // A stored picker outside the factor set (a link with fewer factors) is moved first; before the factor list has
  // loaded, nothing is sent (the refresh after it draws), so no request names a factor outside the model.
  const inModel = (k) => l32.fs.includes(k);
  if ((geo.view === "compass" || geo.view === "plane") && (!inModel(geo.f1) || (geo.f2 !== "none" && !inModel(geo.f2)))) {
    if (!Object.keys(factorMeta).length) return;
    fillGeoFactors();
  }
  const bad = geoChoiceError();
  if (bad) { lastGeo = { error: bad }; drawGeometry(lastGeo); return; }
  $("fx-geo-read").replaceChildren(el("p", { class: "caption", text: "Loading…" }));
  const ticket = ++geoTicket;                                       // an older answer never replaces a newer one
  const j = await getOrError(`/api/factors/geometry?${geometryQuery()}`);
  if (ticket !== geoTicket) return;
  lastGeo = j;
  drawGeometry(j);
}

function drawGeometry(j) {
  if (geo3d) { geo3d.dispose(); geo3d = null; }
  const host = $("fx-geo-view");
  $("fx-geo-legend").replaceChildren();
  $("fx-geo-title").textContent = ""; $("fx-geo-betas").replaceChildren();
  setStatus("geometry", status.geometry(geo.view, j));
  if (j.error || j.message) {
    host.replaceChildren(el("p", { class: "fx-absent", id: "fx-geo-message", text: j.error || j.message }));
    $("fx-geo-read").replaceChildren(); $("fx-geo-window").textContent = ""; setNotes("fx-geo-notes", []);
    return;
  }
  const width = geoWidth(sizes.geo, host.clientWidth || ($("geometry").clientWidth - 4));   // 154: the view's own room
  host.dataset.width = String(width);
  if (j.view === "compass") drawCompass(host, j, width);
  else draw3d(host, j, width);
  setWindow("fx-geo-window", j.settings, j.n);
  tidyTables($("geometry"));
  const extra = [];
  if (j.view === "plane") extra.push(j.draw_note + "; x₁ and x₂ are drawn as unit directions (they span the plane).");
  if (j.view === "bowl") extra.push(j.orientation_note, j.units, "Minimum at (0, 0).", ...(j.book && j.book.note ? [j.book.note] : []));
  if (j.view === "ellipsoid") extra.push(j.units, `Points: ${j.points_note}.`, j.coverage_note);
  setNotes("fx-geo-notes", [...(j.note ? [j.note] : []), ...extra, ...methodLines(j.settings)]);
}

function legend(items) {
  // 128 B4: an entry with a key (the plane's vectors) is a button that shows or hides that vector.
  $("fx-geo-legend").replaceChildren(...items.map(([c, t, key]) => key ?
    el("button", { type: "button", class: "fx-leg-btn", "data-vec": key, "aria-pressed": "true", title: "Show or hide this vector" },
      el("span", { class: "fx-key-sw", style: `background:${c}` }), richText(t)) :
    el("span", {}, el("span", { class: "fx-key-sw", style: `background:${c}` }), richText(t))));
}

// 128 B3: Factor 2 "none": the chosen instruments ranked by standardised beta on Factor 1, ±1 standard error. No book
// (134(1)); every label inside the plot box (134(3)).
let stripShowAll = false;      // 210(2): the ranked strip shows the 25 highest and lowest above 50 instruments

function drawStrip(host, j, width) {
  const raw = l32.gb === "raw";
  const allRows = stripRows(scaledPoints(j.points, l32.gb));
  const fold = allRows.length > 50 && !stripShowAll;
  const rows = fold ? [...allRows.slice(0, 25), ...allRows.slice(-25)] : allRows;
  if (!rows.length) { host.replaceChildren(el("p", { class: "fx-absent", text: "No instruments to rank: tick at least one." })); return; }
  const rowH = 24, right = 20, top = 26, h = top + rows.length * rowH + 30;
  const left = stripLeft(rows);                                       // the widest row label fits (134(3))
  const vals = rows.flatMap((r) => [r.lo, r.hi]).concat([0]);
  const lo = Math.min(...vals), hi = Math.max(...vals), pad = (hi - lo || 1) * 0.08;
  const X = (v) => left + ((v - (lo - pad)) / ((hi + pad) - (lo - pad))) * (width - left - right);
  const parts = [];
  for (const t of ticks(Math.max(Math.abs(lo), Math.abs(hi)) || 1)) {
    if (t < lo - pad || t > hi + pad) continue;
    parts.push(`<line class="fx-gridline" x1="${X(t)}" x2="${X(t)}" y1="${top - 6}" y2="${h - 24}"/>`,
      `<text x="${X(t)}" y="${h - 8}" text-anchor="middle">${signed(t, 2).replace("+", "")}</text>`);
  }
  parts.push(`<line class="fx-ax" x1="${X(0)}" x2="${X(0)}" y1="${top - 6}" y2="${h - 24}"/>`);
  rows.forEach((r, i) => {
    const y = top + i * rowH + rowH / 2;
    parts.push(`<text x="${left - 8}" y="${y + 4}" text-anchor="end">${r.label}</text>`,
      `<line class="fx-se" x1="${X(r.lo)}" x2="${X(r.hi)}" y1="${y}" y2="${y}"><title>${r.key}: ${signed(r.x, 3)} ± ${r.se.toFixed(3)}</title></line>`,
      // 151(4): each point labelled with its value ± standard error, beside its interval, inside the plot box
      `<text class="fx-val" x="${Math.min(X(r.hi) + 6, width - right - 4)}" y="${y - 6}" text-anchor="${X(r.hi) + 90 > width - right ? "end" : "start"}">${valueLabel({ x: r.x, se_x: r.exact ? 0 : r.se })}</text>`,
      r.exact ? `<rect class="fx-pt-exact" x="${X(r.x) - 4}" y="${y - 4}" width="8" height="8"><title>${r.key}: ${signed(r.x, 3)} (a factor's own series)</title></rect>`
        : `<circle class="${r.kind === "hollow" ? "fx-pt-hollow" : "fx-pt"}" cx="${X(r.x)}" cy="${y}" r="4"><title>${r.key}: ${signed(r.x, 3)} ± ${r.se.toFixed(3)}</title></circle>`);
  });
  parts.push(`<text x="${left}" y="14">${axisLabel(j.axes[0], l32.gb)}</text>`);    // 145(5): the axis in its unit
  const svg = `<svg class="fx-compass" id="fx-strip-svg" width="${width}" height="${h}" viewBox="0 0 ${width} ${h}" role="img" aria-label="Factor betas on ${j.axes[0].name}, ranked">${parts.join("")}</svg>`;
  host.innerHTML = allRows.length > 50 && stripShowAll ? `<div class="fx-strip-scroll">${svg}</div>` : svg;
  if (allRows.length > 50) {                                         // 210(2): the 25 highest and lowest, or all
    const b = el("button", { type: "button", class: "pin-btn", id: "fx-strip-all",
      text: stripShowAll ? "Show the 25 highest and lowest" : `Show all ${allRows.length} (the 25 highest and the 25 lowest shown)` });
    b.addEventListener("click", () => { stripShowAll = !stripShowAll; drawStrip(host, j, width); });
    host.append(el("p", {}, b));
  }
  if (raw) host.append(noteDrawer("About raw betas", null, el("p", { class: "caption fx-prose", id: "fx-raw-note", text: RAW_NOTE })));
  legend(betaLegend(rows, l32.gb));                                  // 151(4): only what is drawn
  renderBetaTable(j);
  $("fx-geo-read").replaceChildren(kvTable("fx-geo-table", compassRows(j)));
}

// 134(1): Factor betas (2D): the picked instruments at their standardised betas with ±1 standard-error crosses, the
// quadrant labels in words; no book. 134(3): every label inside the plot box.
function drawCompass(host, j, width) {
  if (j.strip) { drawStrip(host, j, width); return; }
  const raw = l32.gb === "raw";                                     // 145(5)
  const half = width / 2;
  const pts = scaledPoints(j.points, l32.gb).filter((p) => p.x != null);
  const ext = pts.map((p) => ({ x: Math.abs(p.x) + (p.se_x || 0), y: Math.abs(p.y) + (p.se_y || 0) }));
  const sc = compassScale(ext, null, half - 24);
  const P = (x, y) => sc.toPx(x, y).map((v) => v + 24);
  const box = { x0: 12, y0: 12, x1: width - 12, y1: width - 12 };
  const parts = [];
  for (const t of ticks(sc.max)) {
    const [gx] = P(t, 0), [, gy] = P(0, t);
    parts.push(`<line class="fx-gridline" x1="${gx}" x2="${gx}" y1="12" y2="${width - 12}"/>`,
      `<line class="fx-gridline" y1="${gy}" y2="${gy}" x1="12" x2="${width - 12}"/>`,
      `<text x="${gx}" y="${P(0, 0)[1] + 14}" text-anchor="middle">${signed(t, 2).replace("+", "")}</text>`);
  }
  const [ox, oy] = P(0, 0);
  parts.push(`<line class="fx-ax" x1="12" x2="${width - 12}" y1="${oy}" y2="${oy}"/>`, `<line class="fx-ax" y1="12" y2="${width - 12}" x1="${ox}" x2="${ox}"/>`);
  // Quadrant labels in words (134(1)), two lines in each corner, inside the box.
  if (j.quadrants) {
    const q = j.quadrants;
    const corner = { pp: [width - 16, 30, "end"], mp: [16, 30, "start"], mm: [16, width - 34, "start"], pm: [width - 16, width - 34, "end"] };
    for (const [k, [x, y, anchor]] of Object.entries(corner)) {
      if (!q[k]) continue;
      // 145(5): two separate text lines, the first ending " ·", so the words never run together ("risesrises")
      quadrantLines(q[k]).forEach((line, li) => parts.push(`<text class="fx-quad" data-quad="${k}" x="${x}" y="${y + li * 13}" text-anchor="${anchor}">${line}</text>`));
    }
  }
  const px = pts.map((p) => { const [x, y] = P(p.x, p.y); return { key: p.key, px: x, py: y, w: labelWidth(p.label || p.key) }; });
  const tickBoxes = ticks(sc.max).map((t) => ({ x: P(t, 0)[0] - 16, y: P(0, 0)[1] + 3, w: 32, h: 13 }));
  // 151(4): each label is "<code> value ± s.e."; where labels would collide they are left to the table (hover only).
  const two = true;
  for (let i = 0; i < px.length; i++) px[i].w = labelWidth(`${pts[i].label || pts[i].key} ${valueLabel(pts[i], two)}`);
  const lab = placeLabels(px, { obstacles: tickBoxes, bounds: box });   // above 8 points: hover only (128 B3)
  pts.forEach((p, i) => {
    const { px: x, py: y } = px[i];
    const L = lab[i];
    // ±1 standard error on both axes (134(1)).
    const [xl] = P(p.x - (p.se_x || 0), p.y), [xh] = P(p.x + (p.se_x || 0), p.y);
    const [, yl] = P(p.x, p.y - (p.se_y || 0)), [, yh] = P(p.x, p.y + (p.se_y || 0));
    const cross = (p.se_x || p.se_y) ? `<line class="fx-se" x1="${xl}" x2="${xh}" y1="${y}" y2="${y}"/><line class="fx-se" x1="${x}" x2="${x}" y1="${yl}" y2="${yh}"/>` : "";
    const text = `<text class="fx-lab${L.hidden ? " fx-lab-hover" : ""}" x="${x + L.dx}" y="${y + L.dy}">${p.label || p.key} ${valueLabel(p, two)}</text>`;
    // 132(2): solid square = an instrument on its own factor's axis (exact); hollow circle = an exact-mapped instrument
    // shown off its own axis at its Exposures-table betas (own factor left out); filled circle = a regression.
    const shape = p.exact ? `<rect class="fx-pt-exact" x="${x - 4}" y="${y - 4}" width="8" height="8"><title>${p.key}: ${p.note}</title></rect>`
      : `<circle class="${p.kind === "hollow" ? "fx-pt-hollow" : "fx-pt"}" cx="${x}" cy="${y}" r="4"><title>${p.key}: ${signed(p.x, 3)} ± ${(p.se_x || 0).toFixed(3)}, ${signed(p.y, 3)} ± ${(p.se_y || 0).toFixed(3)} (${p.note})</title></circle>`;
    parts.push(`<g class="fx-ptg">${cross}${shape}${text}</g>`);
  });
  const [ax, ay] = [j.axes[0], j.axes[1]];
  parts.push(`<text x="${width - 14}" y="${Math.min(width - 6, oy + 30)}" text-anchor="end">${axisLabel(ax, l32.gb)}</text>`,
    `<text x="${ox + 8}" y="${Math.max(48, Math.min(width - 50, 64))}">${axisLabel(ay, l32.gb)}</text>`);
  host.innerHTML = `<svg class="fx-compass" id="fx-compass-svg" width="${width}" height="${width}" viewBox="0 0 ${width} ${width}" role="img" aria-label="Factor betas">${parts.join("")}</svg>`;
  if (raw) host.append(noteDrawer("About raw betas", null, el("p", { class: "caption fx-prose", id: "fx-raw-note", text: RAW_NOTE })));
  legend(betaLegend(pts, l32.gb));                                   // 151(4): only what is drawn
  renderBetaTable(j);
  $("fx-geo-read").replaceChildren(kvTable("fx-geo-table", compassRows(j)));
}

/** 151(4): the title (mode and unit in full) and the table under Factor betas: raw β, s.e., t, standardised β, N. */
function renderBetaTable(j) {
  const shown = (j.points || []).filter((p) => !p.missing && p.x != null);
  $("fx-geo-title").textContent = betaTitle(l32.gb, j.axes, shown.length === 1 ? shown[0].key : null);
  const rows = betaTableRows(j.points, j.axes);
  $("fx-geo-betas").replaceChildren(table("fx-geo-beta-table", ["Instrument", "Factor", "Raw β (% per 1% or 1 bp)", "Standard error",
    "t-statistic", "Standardised β (% per 1 s.d.)", "N"], rows.map((r) => ({ attrs: { "data-key": r.key, "data-factor": r.factor }, cells: r.cells })), 2));
}

async function draw3d(host, j, width) {
  host.replaceChildren(el("p", { class: "caption", text: "Loading the 3D view…" }));
  let mod;
  try { mod = await import("./factors_3d.js"); } catch (err) { host.replaceChildren(el("p", { class: "fx-absent", text: `3D view unavailable: ${err.message}` })); return; }
  if (lastGeo !== j) return;                                          // a newer request replaced this one
  geo3d = mod.render(host, j.view, j, width);
  if ($("fx-geo-lock").checked && geo3d.lockPolar) geo3d.lockPolar(true);
  if (j.view === "plane") {
    legend([["#0B3D91", `x₁ ${planeAxisName(j, 0)} (direction)`, "x1"], ["#456B52", `x₂ ${planeAxisName(j, 1)} (direction)`, "x2"], ["#1A1816", `\\(y\\) ${j.series}`, "y"], ["#844C4C", "ŷ (in the plane)", "yhat"], ["#C2410C", "\\(\\varepsilon = y - \\hat{y}\\) (dashed, perpendicular)", "resid"]]);
    $("fx-geo-read").replaceChildren(kvTable("fx-geo-table", planeRows(j)));
  } else if (j.view === "bowl") {
    legend([["#C9B8A8", "variance of the two-instrument book, annualised (%²)"], ["#0B3D91", "contours on the floor"], ...(j.book ? [["#C2410C", "the book"]] : [])]);
    $("fx-geo-read").replaceChildren(kvTable("fx-geo-table", bowlRows(j)));
  } else {
    legend([["#0B3D91", "\\(c = 1\\)"], ["#844C4C", "\\(c = 2\\)"], ["#1A1816", "demeaned returns (points); " + ellipsoidAxisLabel(j.keys, j.scale)]]);
    $("fx-geo-read").replaceChildren(kvTable("fx-geo-table", ellipsoidRows(j)));
  }
}

// ---- L3-2a: exposures, the hypothetical book, book exposure, stress (decision 119) ----------------------------

async function getOrError(url) {
  const r = await fetch(url);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) return { error: j.detail || `HTTP ${r.status}` };
  return j;
}

async function changedL32() {
  fromLink = false;
  if (l32.book && bookSig !== null && l32.rows.map(rowParam).join(",") !== bookSig) {
    l32.book = null; bookSig = null; $("fx-book-msg").textContent = "";      // edited rows are hypothetical rows
  }
  if (!l32.rm && l32.rows.map(rowParam).join(",") !== rowsSig) {
    try { await loadModel(); } catch { /* keep the model */ }        // 198(1): the default follows the book's holdings
  }
  save();
  syncL32();
  await refreshL32();
  syncGeo();
  if (isOpen("geometry")) refreshGeometry();
}

function syncL32() {
  $("fx-ex-series").value = l32.ex;
  $("fx-hon").checked = l32.hon;
  $("fx-hyp-editor").classList.toggle("fx-off", !l32.hon);
  $("fx-hacct").value = l32.hacct == null ? "" : String(l32.hacct);
  $("fx-mb-acct").value = l32.hacct == null ? "" : String(l32.hacct);
  $("fx-frac").checked = l32.frac; $("fx-blume").value = l32.blume ? "1" : "0"; $("fx-part").value = String(l32.part);
  if ($("fx-book-pick").options.length) $("fx-book-pick").value = l32.book || "";
  setStatus("hypothetical", status.hypothetical(l32, l32.rows));
  // 128 B1: the Micro | Full-size toggle filters the code dropdown; a row keeps its code whatever the toggle says.
  $("fx-hyp-size-toggle").replaceChildren(el("span", { class: "fx-group", role: "group", "aria-label": "Contract size" },
    "Contracts: ", ...HSIZES.map((s) => el("button", { type: "button", class: "pin-btn", "data-hsize": s,
      "aria-pressed": String(l32.hsize === s), text: s === "micro" ? "Micro" : "Full-size" }))));
  const codeSelect = (r) => {
    const opts = rowOptions(contractsTable, l32.hsize, r.code);
    const extra = r.kind !== "c" ? instrumentKeys.filter((k) => !opts.some((o) => o.code === k)).map((k) => ({ code: k, label: k.startsWith("eq-") ? `${k.slice(3).toUpperCase()} (Equity Lab)` : `${k} (imported)` })) : [];
    const s = el("select", { class: "fx-h-code", "aria-label": "Instrument or contract code" },
      ...[...opts, ...extra].map((o) => el("option", { value: o.code, text: o.label })));
    s.value = r.code;
    return s;
  };
  const body = $("fx-hyp-rows");
  queueMicrotask(() => { for (const s of body.querySelectorAll(".fx-h-code")) enhanceSelect(s, { label: "Search instrument or contract code" }); });   // 210(1)
  body.replaceChildren(...l32.rows.map((r, i) => el("tr", { "data-i": String(i) },
    el("td", {}, codeSelect(r)),
    el("td", {}, (() => { const s = el("select", { class: "fx-h-kind", "aria-label": "Size in" },
      el("option", { value: "c", text: "contracts" }), el("option", { value: "sh", text: "shares" }),
      el("option", { value: "usd", text: "USD notional" })); s.value = r.kind; return s; })()),
    el("td", {}, (() => { const s = el("select", { class: "fx-h-side", "aria-label": "Side" },
      el("option", { value: "long", text: "long" }), el("option", { value: "short", text: "short" })); s.value = r.side; return s; })()),
    el("td", { class: "num" }, el("input", { type: "number", class: "fx-h-size", value: String(r.size), min: "0", "aria-label": "Size" })),
    el("td", {}, el("button", { type: "button", class: "pin-btn fx-h-remove", text: "remove" })))));
  for (const b of document.querySelectorAll("#fx-modes button")) b.setAttribute("aria-pressed", String(Number(b.dataset.mode) === l32.mode));
  $("fx-mode3").hidden = l32.mode !== 3;
  $("fx-m").value = String(l32.m); $("fx-lam").value = String(l32.lam); $("fx-rho").value = String(l32.rho);
  $("fx-acct").value = l32.acct == null ? "" : String(l32.acct);
  for (const b of document.querySelectorAll("#fx-fs-boxes input")) b.checked = l32.fs.includes(b.value);
  $("fx-fs-rows").value = l32.frows;
  syncModelLines();
  renderShocks();
}

// 127 A7: Mode 3 uses no factor shock, so its inputs are hidden there; modes 1 and 2 show them.
function renderShocks() {
  const box = $("fx-shocks");
  box.hidden = l32.mode === 3;
  if (l32.mode === 3) { box.replaceChildren(); return; }
  const rows = FACTOR_KEYS.filter((k) => l32.fs.includes(k)).map((k) => {     // 136 A3: chosen factors only
    const f = factorMeta[k] || { name: k, unit: "" };
    const unit = /bp/.test(f.unit) ? "bp" : "%";
    const on = l32.factors.includes(k);
    const why = unavailable[k];                                       // 132(4): not available for this window
    return el("label", { class: "fx-shock" + (on ? " fx-shock-on" : "") + (why ? " fx-off" : ""), ...(why ? { title: why } : {}) },
      el("input", { type: "checkbox", name: "fx-sf", value: k, ...(on && !why ? { checked: "" } : {}), ...(why ? { disabled: "" } : {}) }),
      ` ${f.name} `, el("input", { type: "number", class: "fx-shock-v", "data-k": k, value: String(l32.shocks[k]), step: "any",
        "aria-label": `${f.name} shock` }), ` ${unit}` + (l32.shocks[k] !== PRESETS[k] ? ` (preset ${PRESETS[k]})` : ""));
  });
  box.replaceChildren(el("p", { class: "caption fx-prose", text: l32.mode === 1 ?
    "Shocked factors (tick one or more; the others held at zero):" :
    "Shocked factors (tick one or more; the others move by their conditional means):" }),
  el("div", { class: "fx-shock-list" }, ...rows));
}

function readRows() {
  return [...document.querySelectorAll("#fx-hyp-rows tr")].map((tr) => ({
    code: tr.querySelector(".fx-h-code").value.trim(),
    // DXY is an index, not a contract: it is always a USD-notional row (121(1)(b)).
    kind: tr.querySelector(".fx-h-code").value === "DXY" ? "usd" : tr.querySelector(".fx-h-kind").value,
    side: tr.querySelector(".fx-h-side").value, size: Number(tr.querySelector(".fx-h-size").value) }));
}

function initL32() {
  $("fx-ex-series").addEventListener("change", () => { l32.ex = $("fx-ex-series").value; changedL32(); });
  $("fx-hon").addEventListener("change", () => { l32.hon = $("fx-hon").checked; changedL32(); });
  $("fx-hyp-size-toggle").addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-hsize]");
    if (b) { l32.rows = readRows().map(validRow).filter(Boolean); l32.hsize = b.dataset.hsize; changedL32(); }
  });
  $("fx-hyp-add").addEventListener("click", () => {
    l32.rows = readRows().map(validRow).filter(Boolean);
    l32.rows.push({ code: l32.hsize === "micro" ? "MES" : "ES", kind: "c", side: "long", size: 1 });
    l32.hon = true;
    changedL32();
  });
  $("fx-hyp-rows").addEventListener("change", () => {
    const raw = readRows();
    const ok = raw.map(validRow);
    $("fx-hyp-msg").textContent = ok.some((r) => !r) ?
      "ignored: a row needs a code, a positive size (whole contracts) and a side" : "";
    l32.rows = ok.filter(Boolean);
    changedL32();
  });
  $("fx-hyp-rows").addEventListener("click", (ev) => {
    const b = ev.target.closest(".fx-h-remove");
    if (!b) return;
    l32.rows.splice(Number(b.closest("tr").dataset.i), 1);
    changedL32();
  });
  $("fx-hacct").addEventListener("change", () => { const n = Number($("fx-hacct").value); l32.hacct = n > 0 ? n : null; changedL32(); });
  $("fx-modes").addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-mode]");
    if (b) { l32.mode = Number(b.dataset.mode); changedL32(); }
  });
  $("fx-shocks").addEventListener("change", (ev) => {
    if (ev.target.name === "fx-sf") {
      const ticked = [...document.querySelectorAll('#fx-shocks input[name="fx-sf"]:checked')].map((x) => x.value);
      l32.factors = FACTOR_KEYS.filter((k) => ticked.includes(k));
    }
    if (ev.target.classList.contains("fx-shock-v")) {
      const v = Number(ev.target.value);
      if (Number.isFinite(v)) l32.shocks[ev.target.dataset.k] = v;
    }
    changedL32();
  });
  for (const [id, key, lo, hi] of [["fx-m", "m", 0, Infinity], ["fx-lam", "lam", 0, 1], ["fx-rho", "rho", -1, 1]]) {
    $(id).addEventListener("change", () => {
      const v = Number($(id).value);
      if (Number.isFinite(v) && v >= lo && v <= hi && !(key === "m" && v <= 0)) l32[key] = v;
      changedL32();
    });
  }
  $("fx-m3-reset").addEventListener("click", () => { Object.assign(l32, MODE3); changedL32(); });
  $("fx-acct").addEventListener("change", () => { const n = Number($("fx-acct").value); l32.acct = n > 0 ? n : null; changedL32(); });
  $("fx-acct-reset").addEventListener("click", () => { l32.acct = null; changedL32(); });
  // 136(2): the page-level factor set (at least one factor stays ticked).
  $("fx-fs-boxes").addEventListener("change", (ev) => {
    const ticked = [...document.querySelectorAll("#fx-fs-boxes input:checked")].map((x) => x.value);
    if (!ticked.length) { ev.target.checked = true; $("fx-fs-label").textContent = "keep at least one factor in the model"; return; }
    setFs(ticked);
  });
  $("fx-fs-rows").addEventListener("change", () => { l32.frows = $("fx-fs-rows").value === "all" ? "all" : "shared"; changedL32(); });
  $("fx-fs-reset").addEventListener("click", () => { l32.frows = "shared"; setFs([...PAGE_FS]); });   // 145(2): Equity
}

function setFs(list) {
  l32.fs = sanitizeFs(list);
  l32.factors = l32.factors.filter((k) => l32.fs.includes(k));    // only factors in the model are shocked
  fitUi.av = null;
  fillGeoFactors();
  saveGeo();
  changedL32();
}

async function loadSeriesList() {
  if (l32.book) await openNamedBook(l32.book);                    // 198(2)(4): /factors?book=<id>
  const j = await getJson(`/api/factors/series?${seriesQuery(l32)}`);
  applySeries(j);
  renderBookPicker();
  contractsTable = j.contracts || {};
  instrumentKeys = j.series.filter((s) => s.kind === "instrument").map((s) => s.key);
  seriesKeys = j.series.map((s) => s.key);
  const sel = $("fx-ex-series");
  sel.replaceChildren(...j.series.map((s) => el("option", { value: s.key,
    text: s.kind !== "instrument" ? s.key : s.key.startsWith("eq-") ? `${s.key.slice(3).toUpperCase()} (stock, Equity Lab)`
      : `${s.key} (${s.instrument_type}, imported)` })));
  if (![...sel.options].some((o) => o.value === l32.ex)) l32.ex = "ES";
  enhanceSelect(sel, { label: "Search the instrument" });                               // 210(1)
  syncL32();
  initGeometry(j.series);
  renderFsBoxes();
  fillGeoFactors();
  syncModelLines();
}

const money = (x) => fmtUsd(x);
const num = rnum;

// 127 A5: "How the factors are built", generated from factor_set.py's metadata (one source of truth), with the panel's
// window and N from the exposure answer.
function renderFactorMethod(settings) {
  if (!factorMethod.length) { $("fx-factor-method-table").replaceChildren(el("p", { class: "fx-absent", text: NO_DATA })); return; }
  const rows = factorMethod.map((f) => ({ attrs: { "data-factor": f.key }, cells: [f.name, f.unit_words, f.series, f.definition, f.close_ny] }));
  $("fx-factor-method-table").replaceChildren(
    table("fx-factor-method-rows", ["Factor", "Unit", "Source series", "Return or change", "Close (New York)"], rows, 99),
    el("p", { class: "caption", text: "The window and N are under the coefficient table." }));
}

/** 151(5): explanatory text longer than about two lines sits in a closed drawer (the 139 style). */
function noteDrawer(summary, id, ...kids) {
  return el("details", { class: "fx-method fx-note", ...(id ? { id } : {}) }, el("summary", { text: summary }), ...kids);
}

function texDiv(tex, cls) {
  const d = el("div", { class: `fx-tex ${cls || ""}`.trim(), "data-tex": tex });
  return d;
}

function renderExposure(j) {
  lastExposure = j;
  setStatus("exposures", status.exposures(j) + ` · ${modelLabel(l32.fs, l32.frows)}`);
  if (j.error) {
    $("fx-expo").replaceChildren(el("p", { class: "fx-absent", id: "fx-expo-error", text: j.error }));
    for (const id of ["fx-eq", "fx-eq-fitted", "fx-wd-body", "fx-symkey", "fx-fit-main", "fx-fit-av", "fx-fit-sums"]) $(id).replaceChildren();
    $("fx-wd").replaceChildren();
    $("fx-fit").hidden = true;
    $("fx-expo-window").textContent = ""; setNotes("fx-expo-notes", []); renderFactorMethod(null);
    return;
  }
  // 151(1)(a): the model, each part labelled (wide: one line; phone width: one term a line); εₜ always written.
  $("fx-eq").replaceChildren(texDiv(labelledTex(j.coefficients, j.key), "fx-eq-stated fx-eq-wide"),
    texDiv(labelledTex(j.coefficients, j.key, true), "fx-eq-stated fx-eq-narrow"));
  // 151(1)(b): the fitted model with eₜ and the standard errors underneath; below it the fitted value r̂ₜ; the fit line.
  $("fx-eq-fitted").replaceChildren(texDiv(fittedModelTex(j), "fx-eq-fitted fx-eq-wide"), texDiv(fittedModelTex(j, 1), "fx-eq-fitted fx-eq-narrow"),
    el("p", { class: "caption fx-eq-sub", text: "The fitted value:" }),
    texDiv(fittedTex(j), "fx-eq-fitted fx-eq-wide"), texDiv(fittedTex(j, 1), "fx-eq-fitted fx-eq-narrow"),
    el("p", { class: "caption fx-eq-fit", id: "fx-eq-fit" }, richText(fitLine(j))));
  // 140(3): with one regressor, the stability readout and the influence line under the fit line.
  const stab = el("div", { id: "fx-stability" });
  stab.innerHTML = stabilityHtml(j.stability, j.influence);
  if (j.stability || j.influence) $("fx-eq-fitted").append(noteDrawer("Stability of the slope and the most influential day", "fx-stability-drawer", stab));
  renderWorkedDay(j);
  renderTex($("fx-blk-model")); renderTex($("fx-blk-fitted"));
  // 151(1)(d): the symbol key, one table, one row per symbol, every cell filled.
  const kb = el("tbody");
  for (const [sym, what, unit, val] of symbolKeyRows(j, factorMethod)) {
    kb.append(el("tr", {}, el("td", { class: "fx-sym" }, richText(`\\(${sym}\\)`)), el("td", { text: what }),
      el("td", { class: "fx-labels", text: unit }), el("td", { class: "fx-labels" }, richText(val))));
  }
  $("fx-symkey").replaceChildren(el("div", { class: "fx-scroll" }, el("table", { class: "fx-table", id: "fx-symkey-table" },
    el("thead", {}, el("tr", {}, ...["Symbol", "Meaning", "Unit", "Value"].map((h) => el("th", { scope: "col", text: h })))), kb)));
  // B5: the coefficient table: a Symbol column and an α̂ row first.
  // 151(5): each estimate's standard error and t in the adjacent columns (coefficientRows' cells, re-ordered for display).
  const ORDER = [0, 1, 2, 5, 6, 3, 4, 7, 8];
  const head = el("tr", {}, ...["Symbol", "Term", "Estimate", "Standard error (Newey–West)", "t-statistic", "Unit",
    "Beta per 1 s.d. of the factor", "Variance inflation factor", "One-factor β̂ (same rows)"].map((h, i) => el("th", { scope: "col", class: [0, 1, 5].includes(i) ? "" : "num", text: h })));
  const body = el("tbody");
  for (const r of coefficientRows(j)) {
    const cells = ORDER.map((k) => r.cells[k]);
    body.append(el("tr", { "data-factor": r.factor, class: r.flag ? "fx-flag" : "" },
      el("td", { class: "fx-sym" }, richText(`\\(${cells[0]}\\)`)),
      ...cells.slice(1).map((c, i) => el("td", { class: [0, 4].includes(i) ? "" : "num", text: c }))));
  }
  $("fx-expo").replaceChildren(el("div", { class: "fx-scroll" },
    el("table", { class: "fx-table", id: "fx-expo-table" }, el("thead", {}, head), body)));
  setWindow("fx-expo-window", j.settings, j.n);                    // the window line, once (131(2), 136(6))
  renderFit(j);
  renderWorkedDay(j);                                               // highlights the worked day's point on the chart
  setNotes("fx-expo-notes", [...j.notes, `Dependent: ${j.dependent}; ${j.target.excess}.`,
    "Beta per 1 s.d. of the factor = beta × the factor's standard deviation (Section 6).",
    ONE_FACTOR_NOTE, ...(j.stability ? [STABILITY_METHOD] : []), ...methodLines(j.settings)]);
  renderFactorMethod(j.settings);
}

// 140(4): the drawer note for the "One-factor β̂ (same rows)" column.
const ONE_FACTOR_NOTE = "One-factor β̂ (same rows): each regressor's own least-squares slope (with an intercept) on " +
  "the model's rows, with its Newey–West t; the gap between it and the model's estimate is what the other chosen " +
  "factors absorb. With a Dimson lag: the same-day slope, and none on the lag row.";

// 145(4): the holdings table (code, side, contracts or USD, the latest price and its date, the USD notional), the account
// value used with its source, the scope line and the gross exposure per factor family, before the factor table.
function renderBxHoldings(j) {
  const host = $("fx-bx-holdings");
  const rows = holdingsRows(j.holdings);
  if (!rows.length) { host.replaceChildren(); return; }
  const head = el("tr", {}, ...["Code", "Side", "Size", "Latest price (date)", "Notional (USD)"]
    .map((h, i) => el("th", { scope: "col", class: i >= 2 ? "num" : "", text: h })));
  const body = el("tbody", {}, ...rows.map((r) => el("tr", { "data-code": r.code },
    ...r.cells.map((c, i) => el("td", { class: i >= 2 ? "num" : "", text: c })))));
  host.replaceChildren(el("div", { class: "fx-scroll" }, el("table", { class: "fx-table", id: "fx-bx-holdings-table" },
    el("thead", {}, head), body)),
  el("p", { class: "caption fx-holdings-line", id: "fx-bx-account", text: accountLine(j.account) }),
  el("p", { class: "caption fx-holdings-line", id: "fx-bx-gross", text: grossLine(j.gross) }));
}

function holdingsLine(h) {
  // 151(7)(d): the book source, named in every section of the chain.
  if (h.source === "hypothetical") return `Book: ${BOOK_HYP_LABEL} (${h.label}).`;
  return "";
}
const BOOK_HYP_LABEL = "Hypothetical book";

function renderHypResolved(h) {
  if (!h || h.source !== "hypothetical") { $("fx-hyp-resolved").replaceChildren(); return; }
  const head = el("tr", {}, ...["Code", "Series", "Side", "Contracts", "Multiplier", "Price (date)", "Notional (USD)", "Note"]
    .map((x) => el("th", { scope: "col", text: x })));
  const body = el("tbody");
  for (const r of h.rows) {
    body.append(el("tr", { "data-code": r.code }, el("td", { text: r.code }), el("td", { text: r.series }), el("td", { text: r.side }),
      el("td", { class: "num", text: r.contracts == null ? "—" : String(r.contracts) }),
      el("td", { class: "num", text: r.multiplier ? `${r.multiplier} (${r.unit})` : "—" }),
      el("td", { class: "num", text: r.price ? `${r.price} (${r.price_date})` : "—" }),
      el("td", { class: "num", text: money(r.notional_usd) }), el("td", { class: "fx-labels", text: r.note || "" })));
  }
  $("fx-hyp-resolved").replaceChildren(el("table", { class: "fx-table", id: "fx-hyp-resolved-table" }, el("thead", {}, head), body),
    el("p", { class: "caption fx-prose", text: "Notional = contracts × multiplier × the family's latest settled price (the last close of the import), on the date shown." }));
}

// 127 A4: book exposure in plain terms.
function renderBookExposure(j, book) {
  setStatus("book-exposure", status.bookExposure(j, book));
  if (j.error) {
    $("fx-bx").replaceChildren(el("p", { class: "fx-absent", text: j.error }));
    $("fx-bx-source").textContent = ""; $("fx-bx-window").textContent = ""; setNotes("fx-bx-notes", []);
    return;
  }
  $("fx-bx-source").textContent = holdingsLine(j.holdings);
  renderBxHoldings(j);
  const be = bookExposure(j);
  if (be.empty) {
    $("fx-bx").replaceChildren(el("p", { class: "fx-absent", id: "fx-bx-empty", text: emptyText(book) }));
    $("fx-bx-source").textContent = "";
    $("fx-bx-window").textContent = ""; setNotes("fx-bx-notes", []);
    return;
  }
  const main = table("fx-bx-table", ["Factor", "If the factor moves +1% (or +1 bp), the book gains (USD)", "Unit"],
    be.rows.map((r) => ({ attrs: { "data-factor": r.factor }, cells: [r.name, r.gain, r.unit] })));
  main.querySelectorAll("tr").forEach((tr) => { const c = tr.children[2]; if (c) c.className = ""; });
  // 134(2): the book's factor exposure as bars, % of the account per 1 s.d. of each factor.
  const fbr = factorBarRows(j.factor_bars);
  const fbBlock = el("div", { class: "fx-fb", id: "fx-fb" },
    el("p", { class: "caption", text: `The book's factor exposure: ${(j.factor_bars && j.factor_bars.unit) || "% of account per 1 standard deviation of the factor"}` + ((j.factor_bars && j.factor_bars.denominator_label) ? ` (${j.factor_bars.denominator_label})` : "") }),
    ...(fbr.empty ? [el("p", { class: "fx-absent", text: fbr.empty })] : fbr.rows.map((r) => el("div", { class: "fx-fb-row", "data-factor": r.factor },
      el("span", { class: "fx-fb-key", text: r.name }),
      el("span", { class: "fx-fb-track" }, el("span", { class: `fx-fb-bar ${r.side}`, style: r.side === "neg" ? `right:50%;width:${r.half.toFixed(2)}%` : `left:50%;width:${r.half.toFixed(2)}%` })),
      el("span", { class: "fx-fb-val", text: r.text })))),
    ...(fbr.unavailable || []).map((t) => el("p", { class: "caption fx-prose", text: t })));
  const split = table("fx-bx-split", ["Part of the book's variance", "Share of variance", "Volatility (USD a year)"],
    be.split.map((r) => ({ cells: r })));
  const exactNotes = Object.values(j.per_instrument || {}).map((v) => v.note).filter(Boolean);
  $("fx-bx").replaceChildren(main, fbBlock, el("p", { class: "fx-worked", id: "fx-bx-worked", text: be.worked }), split,
    kvTable("fx-bx-total", { rows: [be.total] }));
  // 161(7): the scope sentence and the exact-mapping notes are explanations, so they sit in the "How to read" drawer
  $("fx-bx-howto-body").replaceChildren(el("ul", { class: "fx-howto-list" },
    el("li", { id: "fx-bx-scope", text: scopeLine(j.account) }),
    ...exactNotes.map((t) => el("li", { class: "fx-exact-note", text: t }))));
  setWindow("fx-bx-window", j.settings);
  const basis = Object.entries(j.per_instrument || {}).map(([k, v]) => `${k}: ${v.basis}.`);
  setNotes("fx-bx-notes", ["The gain per +1% (price factors) or +1 bp (rates factors) is the sum over instruments of notional × beta ÷ 100: Mode 1's P&L for that shock alone (decision 133(4)).",
    ...(j.mappings_note ? [j.mappings_note] : []),
    "Factor-exposure bars: \\(\\text{bar}_k = b_k \\times s_k / A \\times 100\\), with \\(b_k\\) the column above (USD per +1% or +1 bp), \\(s_k\\) the factor's standard deviation on the factor panel's window and \\(A\\) the account value (decision 134(2)).",
    j.split.note.charAt(0).toUpperCase() + j.split.note.slice(1) + ".", ...basis, `Annualisation ${j.split.annualisation}.`, ...methodLines(j.settings)]);
}

function renderStress(j, book) {
  setStatus("stress", status.stress(j, book));
  $("fx-mode-label").textContent = j.label ? `Mode ${j.mode}: ${j.label}.` : "";
  if (j.error) {
    $("fx-stress").replaceChildren(el("p", { class: "fx-absent", text: j.error }));
    $("fx-stress-window").textContent = ""; setNotes("fx-stress-notes", []);
    return;
  }
  const h = j.holdings || {};
  $("fx-acct").placeholder = h.prefill_usd ? String(h.prefill_usd) : "";
  $("fx-acct-note").textContent = l32.acct ? `% of entered account value ($${Number(l32.acct).toLocaleString("en-US", { minimumFractionDigits: 2 })})` :
    (h.prefill_label ? `prefilled: ${h.prefill_label}` + (h.prefill_usd ? ` ($${Number(h.prefill_usd).toLocaleString("en-US", { minimumFractionDigits: 2 })})` : "") : "no account value: USD only");
  if (!j.result) {
    $("fx-stress").replaceChildren(el("p", { class: "fx-absent", id: "fx-stress-empty",
      text: j.no_shock ? j.message : emptyText(book) }));
    $("fx-stress-window").textContent = ""; setNotes("fx-stress-notes", []);
    return;
  }
  const r = j.result;
  const pct = (x) => (x == null ? "—" : fmtPct(x, 2, { sign: true }));
  const parts = [el("p", { class: "caption", id: "fx-stress-source", text: holdingsLine(h) })];
  const notes = [`${j.scenario.charAt(0).toUpperCase()}${j.scenario.slice(1)}.`, `Percentages: ${r.denominator_label}.`];
  if (j.mode === 1 || j.mode === 2) {
    const shocks = r.shocks || { [r.factor]: r.shock };
    const unitOf = (k) => (/bp/.test((factorMeta[k] || {}).unit || "") ? " bp" : "%");
    const shockText = Object.entries(shocks).map(([k, s]) => `${(factorMeta[k] || { name: k }).name} ${signed(s, 2)}${unitOf(k)}`).join(", ");
    if (j.mode === 2) {
      const one = Object.keys(shocks).length === 1;
      parts.push(el("h3", { class: "fx-h3", text: "Implied factor moves (conditional mean)" }),
        table("fx-implied-table", one ? ["Factor", "Implied move", "Correlation with the shocked factor"] : ["Factor", "Implied move"],
          r.implied_moves.map((m) => ({ attrs: { "data-factor": m.factor },
            cells: [m.name, `${signed(m.move, 2)}${/bp/.test(m.unit) ? " bp" : "%"}` + (m.shocked ? " (shocked)" : ""),
              ...(one ? [m.shocked ? "(the shock)" : num(m.correlation, 2)] : [])] }))));
      notes.push("Implied moves: \\(E[F_o \\mid F_S = s] = \\Sigma_{oS}\\,\\Sigma_{SS}^{-1}\\,s\\): the covariance of each " +
        "unshocked factor with the shocked ones, times the inverse of the shocked factors' covariance, times the shocks, on the factor panel's window.");
      for (const m of r.implied_moves) if (!m.shocked || one) notes.push(m.basis + ".");
    }
    // 128 B2: how unusual the joint shock is, against the window's factor moves.
    const pl = r.plausibility;
    if (pl && Number.isFinite(pl.d)) {
      // 151(5): the headline number stays visible; the sentence and the horizon reading sit in a closed drawer.
      const prob = pl.p_exceed < 0.0001 ? "below 0.01%" : fmtPct(pl.p_exceed, 2);
      parts.push(el("p", { class: "caption", id: "fx-plausibility-head", text: `Size of this shock: ${num(pl.d, 2)} joint standard deviations (probability ${prob})` }));
      const hz = horizonText(pl);                                   // 130(1): the horizon reading under d
      parts.push(noteDrawer("How unusual is this shock", "fx-plausibility-drawer",
        el("p", { class: "caption fx-prose", id: "fx-plausibility", text:
        `Size of this shock: ${num(pl.d, 2)} joint standard deviations of the window's ${pl.frequency || "daily"} factor moves; ` +
        `a move at least this large has probability ${prob} under joint ` +
        `normality (χ² with ${pl.k} degree${pl.k === 1 ? "" : "s"} of freedom).` }),
        ...(hz ? [el("p", { class: "caption fx-prose", id: "fx-horizon" }, richText(hz))] : [])));
      notes.push("Horizon: \\(h = \\lceil (d/2)^2 \\rceil\\) periods, the time over which this shock is a 2-standard-deviation joint move. " +
        "\\(\\sqrt{h}\\) scaling assumes independent daily moves; trending (autocorrelated) moves make a multi-day stress more plausible than this reading.");
      notes.push("Size of the shock: \\(d = \\sqrt{s^{\\top}\\Sigma_{SS}^{-1}s}\\) over the shocked factors' covariance; for one factor \\(d = |s|\\) ÷ its standard deviation.");
    }
    const m1 = j.mode === 1;                                        // 133(3): Mode 1 shows the beta and t used
    parts.push(el("h3", { class: "fx-h3", text: shockText }),
      table("fx-stress-table", m1 ? ["Series", "Beta used (t)", "Notional (USD)", "P&L (USD)", "P&L (%)"] :
        ["Series", "Notional (USD)", "P&L (USD)", "P&L (%)"],
        [...r.rows.map((x) => ({ attrs: { "data-series": x.series }, cells: m1 ?
          [x.series, "", money(x.notional_usd), money(x.pnl_usd), pct(x.pnl_pct)] :
          [x.series, money(x.notional_usd), money(x.pnl_usd), pct(x.pnl_pct)] })),
          { attrs: { class: "fx-total" }, cells: m1 ? ["Total", "", "", money(r.total_usd), pct(r.total_pct)] :
            ["Total", "", money(r.total_usd), pct(r.total_pct)] }], m1 ? 2 : 1));
    if (m1) {
      for (const tr of parts[parts.length - 1].querySelectorAll("tr[data-series]")) {
        const row = r.rows.find((x) => x.series === tr.dataset.series);
        const td = tr.children[1];
        td.className = "fx-beta-used";
        for (const line of betaUsedLines(row)) td.append(el("span", { class: "fx-beta-line", text: line }));
      }
      if (r.rule_note) notes.push(r.rule_note);
      notes.push("Significance: Section 6's convention, the Newey–West t against the t-distribution with \\(T - k - 1\\) " +
        "degrees of freedom, two-sided 5% (the 95% interval crosses zero).");
    }
    // 152(2)-(3): the P&L by factor: the exposure this scenario uses × the move = P&L, summing to the total above;
    // Book exposure's single-factor column beside it, ‡ where the two differ, the reasons in a closed drawer.
    const bd = breakdownRows(r.breakdown);
    if (bd.length) {
      const unitTxt = (u) => (u === "bp" ? " bp" : "%");
      parts.push(el("h3", { class: "fx-h3", text: "By factor: exposure in this scenario × move = P&L" }),
        table("fx-stress-breakdown", ["Factor", "Move (% or bp)", "Exposure in this scenario (USD per +1% or +1 bp)",
          "Book exposure (USD per +1% or +1 bp)", "P&L (USD)"],
          [...bd.map((x) => ({ attrs: { "data-factor": x.factor, ...(x.marked ? { "data-marked": "1" } : {}) },
            cells: [x.name + (x.kind === "implied" ? " (implied)" : "") + (x.marked ? ` ${MARK}` : ""), `${signed(x.move, 2)}${unitTxt(x.unit)}`,
              money(x.exposure_usd), money(x.book_exposure_usd), money(x.pnl_usd)] })),
          { attrs: { class: "fx-total" }, cells: ["Total", "", "", "", money(r.breakdown.total_usd)] }], 1));
      const reasons = r.breakdown.reasons || [];
      if (reasons.length) {
        parts.push(noteDrawer("Why some exposures differ from Book exposure", "fx-breakdown-why",
          el("p", { class: "caption fx-prose", text: `${MARK} marks a factor whose exposure in this scenario differs from Book exposure's column:` }),
          el("ul", { class: "fx-notes", id: "fx-breakdown-reasons" }, ...reasons.map((x) => el("li", { text: `${x.text}.` })))));
      }
      notes.push(r.breakdown.note);
    }
    // 120(1): each leg's basis: an exact factor mapping (ES, CL, GC, DXY) or its regression on the factor set.
    if (!m1) for (const [k, v] of Object.entries(r.basis || {})) notes.push(`${k}: ${v}.`);
    notes.push(`Betas on the ${r.panel}, N = ${r.n}.`);
  } else {
    parts.push(kvTable("fx-m3-sigma", mode3Rows(r)));
    parts.push(table("fx-m3-table", ["Confidence", "Horizon", "VaR (USD)", "VaR (%)", "Expected shortfall (USD)", "Expected shortfall (%)"],
      r.var.map((v) => ({ cells: [`${Math.round(v.alpha * 100)}%`, v.horizon, money(v.var_usd), v.var_pct == null ? "—" : fmtPct(v.var_pct, 2),
        money(v.es_usd), v.es_pct == null ? "—" : fmtPct(v.es_pct, 2)] })), 2));
    notes.push(`Inputs: volatility multiplier ${r.m}, correlation pull ${r.lam}, target correlation ${r.rho}, on ${r.keys.join(", ")}.`,
      r.repair.repaired ? `The stressed correlation matrix was repaired to positive semi-definite (${r.repair.method}; smallest eigenvalue before ${num(r.repair.min_eigenvalue_before, 4)}).` :
        `The stressed correlation matrix is positive semi-definite (no repair needed; method on repair: ${r.repair.method}).`,
      `${r.var_note}.`, `Annualisation ${r.annualisation}; ${r.panel}, N = ${r.n}.`);
  }
  for (const tr of parts.flatMap((p) => (p.querySelectorAll ? [...p.querySelectorAll("tr[data-series]")] : []))) {
    const row = (r.rows || []).find((x) => x.series === tr.dataset.series);
    if (row && row.note) tr.children[0].append(el("span", { class: "fx-row-note", text: row.note }));
  }
  $("fx-stress").replaceChildren(...parts);
  setWindow("fx-stress-window", j.settings, r.n);
  setNotes("fx-stress-notes", [...notes, ...methodLines(j.settings)]);
}

// ---- 151(1)(c): a worked day -------------------------------------------------------------------------------------------

function renderWorkedDay(j) {
  const w = workedDay(j, l32.wd);
  const sel = $("fx-wd");
  const dates = (j.points && j.points.dates) || [];
  sel.replaceChildren(...[...dates].reverse().map((d) => el("option", { value: d, text: d })));
  if (!w) { $("fx-wd-body").replaceChildren(el("p", { class: "fx-absent", text: "No rows to show." })); return; }
  sel.value = w.date;
  const lines = workedDayLines(w);
  $("fx-wd-body").replaceChildren(el("p", { class: "caption", id: "fx-wd-date", text: `${j.key} on ${w.date}${w.date === dates[dates.length - 1] ? " (the last date of the rows)" : ""}:` }),
    texDiv(workedDayTex(w, j.key), "fx-eq-day fx-eq-wide"), texDiv(workedDayTex(w, j.key, 1), "fx-eq-day fx-eq-narrow"),
    ...lines.map((t, i) => el("p", { class: "caption fx-wd-line", id: i ? "fx-wd-check" : "fx-wd-sum", text: t })));
  renderTex($("fx-wd-body"));
  for (const c of document.querySelectorAll("#fx-fit-main circle.pt")) c.classList.toggle("pt-picked", Number(c.dataset.i) === w.index);
}

function pickWorkedDay(date) {
  l32.wd = date;
  fromLink = false;
  save();
  if (lastExposure && !lastExposure.error) renderWorkedDay(lastExposure);
}

// ---- 136 B6: the charts of the Regression model section ------------------------------------------------------------

function renderFit(j) {
  const kind = chartKind(j);
  $("fx-fit").hidden = kind === "none";
  for (const b of document.querySelectorAll("#fx-fit-squares button")) b.setAttribute("aria-pressed", String(b.dataset.squares === fitUi.squares));
  const pts = j.points;
  if (kind === "none" || !pts) return;
  const width = Math.min(760, Math.max(300, ($("exposures").clientWidth || 700) - 8));
  const squaresAll = pts.squares_all;
  const sqNote = fitUi.squares === "none" ? "Choose SST, SSR or SSE to draw each point's square." :
    squaresAll ? "Each square's side is that point's distance in y, drawn at the y-axis scale." :
      `Squares are drawn only when N ≤ ${SQUARES_MAX_POINTS} (N = ${j.n} here).`;
  const yName = `${j.key} return, %`;
  if (kind === "scatter") {
    const c = j.coefficients[0];
    const svg = fitSvg({ id: "fx-fit-scatter", xs: pts.x[c.factor], ys: pts.y, fitted: pts.yhat, ybar: j.ybar,
      line: { a: j.alpha, b: c.beta }, squares: fitUi.squares, squaresAll, dates: pts.dates, width,
      xLabel: `${c.name} (${c.unit.replace("% per ", "")})`, yLabel: yName,
      label: `slope = β̂ = ${signed(c.beta, 4)}`, aria: `${j.key} against ${c.name}` });
    $("fx-fit-main").replaceChildren(el("h3", { class: "fx-h3", text: `Scatter: ${j.key} on ${c.name}` }),
      Object.assign(el("div", { class: "rg-scatter", id: "fx-fit-scatter-wrap" }), { innerHTML: svg }),
      noteDrawer("About the chart", "fx-fit-caption-drawer", el("p", { class: "caption fx-prose", id: "fx-fit-caption", text: `Line: the fitted line r̂ = α̂ + β̂ × ${c.name}; dashed: r̄ = ${fmtNum(j.ybar, 4)}%. ${sqNote}` })));
    $("fx-fit-av").replaceChildren();
  } else {
    const svg = fitSvg({ id: "fx-fit-avf", xs: pts.yhat, ys: pts.y, fitted: pts.yhat, ybar: j.ybar, line: { a: 0, b: 1 },
      squares: fitUi.squares, squaresAll, dates: pts.dates, width, xLabel: `fitted r̂ (%)`, yLabel: `actual ${yName}`,
      label: `R² = ${fmtNum(j.r2, 3)}`, aria: `${j.key}: actual against fitted` });
    $("fx-fit-main").replaceChildren(el("h3", { class: "fx-h3", text: "Actual against fitted" }),
      Object.assign(el("div", { class: "rg-scatter", id: "fx-fit-avf-wrap" }), { innerHTML: svg }),
      noteDrawer("About the chart", "fx-fit-caption-drawer", el("p", { class: "caption fx-prose", id: "fx-fit-caption", text: "Solid: the 45° line (actual = fitted); dashed: r̄. Squares: SSE from each point " +
        "to the 45° line, SSR from r̂ to r̄, SST from r to r̄. Slope exactly 1 and R² = corr(r, r̂)² for OLS with a constant. " + sqNote })));
    const av = j.added_variable;
    if (av) {
      fitUi.av = av.column;
      const sel = el("select", { id: "fx-fit-av-pick", "aria-label": "Added-variable regressor" },
        ...av.columns.map((c) => el("option", { value: c, text: av.names[c] })));
      sel.value = av.column;
      const asvg = fitSvg({ id: "fx-fit-avp", xs: av.x, ys: av.y, fitted: av.yhat, ybar: 0, line: { a: 0, b: av.slope },
        squares: fitUi.squares, squaresAll, dates: pts.dates, width, xLabel: `${av.name}, not explained by the other factors`,
        yLabel: `${j.key}, not explained by them`, label: `slope = β̂ = ${signed(av.slope, 4)}`, aria: `Added-variable plot for ${av.name}` });
      $("fx-fit-av").replaceChildren(el("h3", { class: "fx-h3", text: "Added-variable plot" }),
        el("label", {}, "Regressor ", sel, av.default ? " (default: the largest |t|)" : ""),
        Object.assign(el("div", { class: "rg-scatter", id: "fx-fit-avp-wrap" }), { innerHTML: asvg }),
        noteDrawer("About the added-variable plot", "fx-av-caption-drawer", el("p", { class: "caption fx-prose", text: `Slope = β̂ of the full model (Frisch–Waugh–Lovell): ${signed(av.slope, 4)} here, ` +
          `${signed(av.beta_full, 4)} in the table; its SSE equals the full model's. Partial R² ${fmtNum(av.partial_r2, 4)}.` })),
        Object.assign(el("div", { id: "fx-fit-av-sums" }), { innerHTML: sumsBar(av.sst_partial, av.ssr_partial, av.sse, true) }));
      sel.addEventListener("change", () => { fitUi.av = sel.value; refreshL32(); });
    } else $("fx-fit-av").replaceChildren();
  }
  $("fx-fit-sums").innerHTML = `<h3 class="fx-h3">Sums of squares (the full model)</h3>` + sumsBar(j.sst, j.ssr, j.sse);
}

let l32Ticket = 0;
async function refreshL32() {
  const base = apiQuery(state);
  const ticket = ++l32Ticket;                                       // an older answer never replaces a newer one
  const refused = localRefusal(l32.ex, l32.fs, factorMeta);         // 145(2): no request that would only be refused
  const [ex, bx, st, v, bk] = await Promise.all([refused ? Promise.resolve({ error: refused }) : getOrError(`/api/factors/exposure?${exposureQuery(base, l32, fitUi.av)}`),
    getOrError(`/api/factors/book-exposure?${bookExposureQuery(base, l32)}`),
    getOrError(`/api/factors/stress?${stressQuery(base, l32)}`),
    getOrError(`/api/factors/var?${varQuery(base, l32)}`),                    // 151(7)(e): the active book
    getOrError(`/api/factors/book?${bookQuery(base, l32)}`)]);                // register 13.58: Book and Risk on it too
  if (ticket !== l32Ticket) return;
  refreshRolling();                                                  // decision 183: when its drawer is open
  lastHoldings = (st.holdings && st.holdings.notionals_usd) || {};
  // 132(4): the factors not available for this window (from the exposure answer's panel), for the shock boxes and the
  // compass's factor lists.
  const un = (ex.settings && ex.settings.unavailable) || [];
  const before = JSON.stringify(unavailable);
  unavailable = Object.fromEntries(un.map((u) => [u.factor, u.reason]));
  if (JSON.stringify(unavailable) !== before) { renderShocks(); markGeoOptions(); }
  if (l32.factors.some((k) => unavailable[k])) {                   // a shocked factor the window cannot hold: unticked
    l32.factors = l32.factors.filter((k) => !unavailable[k]);
    changedL32();
    return;
  }
  const book = activeBook(l32, (v && v.book) || (st.holdings && st.holdings.book));
  renderBook(bk.error ? null : bk); renderRisk(bk.error ? null : bk);
  renderExposure(ex);
  renderHypResolved(st.holdings);
  renderBookExposure(bx, book);
  renderStress(st, book);
  renderVar(v, book);
  renderChain(book, bx, st, v);
  if (isOpen("episodes")) refreshEpisodes();
  tidyTables();
}

// ---- 198: the equity book's measures, the asynchrony note, the risk model, named books and episodes ----------------

function renderMeasures(m) {
  const host = $("fx-measures");
  if (!m) { host.replaceChildren(); return; }
  const t = (id, headers, rows, numFrom) => table(id, headers, rows.map((r) => ({ attrs: { "data-key": r.key }, cells: r.cells })), numFrom);
  host.replaceChildren(
    el("h3", { class: "fx-h3", text: "Exposure" }), kvTable("fx-measure-exposure", { rows: exposureRows(m) }),
    el("h3", { class: "fx-h3", text: "Beta-adjusted net, by holding" }),
    el("div", { class: "fx-scroll" }, t("fx-measure-beta", ["Holding", "Notional (USD)", "Beta", "Rows", "Beta × notional (USD)"], betaRows(m), 1)),
    el("p", { class: "caption", id: "fx-measure-beta-note", text: betaNote(m) }),
    el("h3", { class: "fx-h3", text: "Sector" }),
    el("div", { class: "fx-scroll" }, t("fx-measure-sector", ["Sector", "Gross (USD)", "Net (USD)", "Share of gross", "Holdings"], sectorRows(m), 1)),
    el("h3", { class: "fx-h3", text: "Days to liquidate" }),
    el("div", { class: "fx-scroll" }, t("fx-measure-liq", ["Holding", "Notional (USD)", "Median daily dollar volume (USD)", "Days to liquidate"], liquidityRows(m), 1)),
    el("p", { class: "caption", id: "fx-measure-liq-line", text: liquidityLine(m) }));
}

function renderAsync(j) {
  const a = j && j.asynchrony;
  const host = $("fx-async");
  host.hidden = !a;
  if (!a) { host.replaceChildren(); return; }
  host.replaceChildren(a.note, " ", el("button", { type: "button", class: "pin-btn", id: "fx-async-weekly", text: "Switch to weekly" }));
}

let modelList = [];
let defaultModel = "macro";
let rowsSig = "";
let bookSig = null;                                     // the named book's rows as opened (an edit makes them hypothetical)

/** 198(1): the model select: the default for the book first, then every model (a missing one disabled, its sentence
 *  on hover). */
function renderModelSelect() {
  const sel = $("fx-model");
  const name = (k) => (modelList.find((m) => m.key === k) || { name: k }).name;
  sel.replaceChildren(el("option", { value: "", text: `Default: ${name(defaultModel)}` }),
    ...modelList.map((m) => el("option", { value: m.key, text: m.name + (m.missing ? " (data missing)" : ""),
      ...(m.missing ? { disabled: "", title: m.missing } : {}) })));
  sel.value = l32.rm || "";
}

async function renderBookPicker() {
  try {
    const j = await getJson("/api/factors/books");
    const sel = $("fx-book-pick");
    sel.replaceChildren(el("option", { value: "", text: "hypothetical rows" }),
      ...j.books.map((b) => el("option", { value: b.id, text: `${b.name} (${b.rows} rows)` })));
    sel.value = l32.book || "";
  } catch { /* no picker */ }
}

/** 198(2)(4): open a saved book: its rows matched again now; rows that no longer match are listed with links. */
async function openNamedBook(id) {
  const j = await getOrError(`/api/factors/named-book?book=${encodeURIComponent(id)}`);
  if (j.error) { $("fx-book-msg").textContent = j.error; l32.book = null; return; }
  l32.book = j.id;
  l32.rows = j.hyp.map((x) => { const [code, kind, side, size] = x.split(":"); return validRow({ code, kind, side, size: Number(size) }); }).filter(Boolean);
  l32.hon = true;
  bookSig = l32.rows.map(rowParam).join(",");
  const msg = $("fx-book-msg");
  msg.replaceChildren(`Book: ${j.name} (saved ${j.saved_utc.slice(0, 10)}), ${j.hyp.length} of ${j.rows} rows open.`);
  if (j.waiting.length) {
    msg.append(" Not matched now: ", ...j.waiting.flatMap((w, i) => [i ? ", " : "", w.identifier]), " (",
      el("a", { href: "/import", text: "import them" }), " or ", el("a", { href: "/research/equities", text: "add them in the Equity Lab" }), ").");
  }
}

/** 198(1): read the active model's factors (the chosen one, or the default for the book) and make them the page's. */
async function loadModel() {
  const j = await getJson(`/api/factors/series?${seriesQuery(l32)}`);
  applySeries(j);
}

function applySeries(j) {
  modelList = j.models || [];
  defaultModel = j.default_model || "macro";
  setRiskModel({ key: j.model ? j.model.key : "macro", factors: j.factors, presets: j.model ? j.model.presets : null });
  factorMeta = Object.fromEntries(j.factors.map((f) => [f.key, f]));
  factorMethod = j.factor_method || [];
  const before = l32.factors.length;
  l32.fs = sanitizeFs(l32.fs);
  l32.factors = l32.factors.filter((k) => l32.fs.includes(k));
  if (before && !l32.factors.length) l32.factors = [l32.fs[0]];   // another model: shock its first factor (the market)
  l32.shocks = { ...PRESETS, ...Object.fromEntries(Object.entries(l32.shocks).filter(([k]) => FACTOR_KEYS.includes(k))) };
  rowsSig = l32.rows.map(rowParam).join(",");
  renderModelSelect();
  renderFsBoxes();
  fillGeoFactors();
  syncModelLines();
}

let epTicket = 0;
let epCustom = null;
async function refreshEpisodes() {
  const ticket = ++epTicket;
  setStatus("episodes", "computing…");
  const j = await getOrError(`/api/factors/episodes?${episodesQuery(apiQuery(state), l32, epCustom)}`);
  if (ticket !== epTicket) return;
  if (j.error || !j.episodes || !j.episodes.length) {
    $("fx-episodes").replaceChildren(el("p", { class: "fx-absent", text: j.error || j.message || NO_BOOK }));
    setStatus("episodes", j.error ? "not available" : "no book loaded");
    return;
  }
  const head = el("tr", {}, ...["Episode", "Dates", "Factor replay (USD)", "Worst day (USD)", "Largest fall (USD)",
    "Direct replay (USD)", "Worst day (USD)", "Largest fall (USD)"].map((h, i) => el("th", { scope: "col", class: i >= 2 ? "num" : "", text: h })));
  const body = el("tbody", {}, ...episodeRows(j).map((r) => el("tr", { "data-episode": r.key },
    ...r.cells.map((c, i) => el("td", { class: i >= 2 && !/needs|starts|not computed|No /.test(c) ? "num" : "fx-labels", text: c })))));
  $("fx-episodes").replaceChildren(el("p", { class: "caption", text: `${j.model.name} risk model: ${EPISODE_LABEL}.` }),
    el("div", { class: "fx-scroll" }, el("table", { class: "fx-table", id: "fx-episodes-table" }, el("thead", {}, head), body)));
  const n = j.episodes.filter((e) => e.factor && e.factor.computed).length;
  setStatus("episodes", `${n} of ${j.episodes.length} episodes replayed (${j.model.name})`);
  setNotes("fx-ep-notes", ["Factor replay: the book's exposure column today (USD per +1% or +1 bp) times each factor's realised daily move over the episode, specific returns 0, notionals held constant.",
    "Direct replay: each holding's own daily returns over the episode times today's notional, where every holding covers the whole episode.",
    "Each: the episode's total, its worst day, and the largest peak-to-trough fall of the cumulative sum."]);
  tidyTables($("fx-episodes"));
}

function initEquityBook() {
  $("fx-model").addEventListener("change", async () => {
    l32.rm = $("fx-model").value || null;
    fitUi.av = null;
    await loadModel();
    l32.fs = [...PAGE_FS];                                          // a model switch starts from its own factor set
    l32.factors = l32.fs.length ? [l32.fs[0]] : [];
    renderFsBoxes(); fillGeoFactors();
    changedL32();
  });
  $("fx-book-pick").addEventListener("change", async () => {
    const id = $("fx-book-pick").value;
    if (id) await openNamedBook(id); else { l32.book = null; $("fx-book-msg").textContent = ""; }
    changedL32();
  });
  $("fx-mb-acct").addEventListener("change", () => { const n = Number($("fx-mb-acct").value); l32.hacct = n > 0 ? n : null; changedL32(); });
  $("fx-frac").addEventListener("change", () => { l32.frac = $("fx-frac").checked; changedL32(); });
  $("fx-blume").addEventListener("change", () => { l32.blume = $("fx-blume").value === "1"; changedL32(); });
  $("fx-part").addEventListener("change", () => {
    const v = Number($("fx-part").value);
    if (Number.isFinite(v) && v > 0 && v <= 100) l32.part = v; else $("fx-part").value = String(l32.part);
    changedL32();
  });
  $("fx-async").addEventListener("click", (ev) => {              // 198(4)(3): one click, never automatic
    if (!ev.target.closest("#fx-async-weekly")) return;
    state.freq = "weekly";
    changed();
  });
  const d = drawerOf("episodes");
  if (d) d.addEventListener("toggle", () => { if (d.open) refreshEpisodes(); });
  $("fx-ep-run").addEventListener("click", () => {
    const a = $("fx-ep-from").value, b = $("fx-ep-to").value;
    if (!a || !b || b <= a) { $("fx-ep-msg").textContent = "Choose a start and a later end date."; return; }
    $("fx-ep-msg").textContent = "";
    epCustom = { from: a, to: b };
    refreshEpisodes();
  });
}

/** 151(7)(b), (c), (d): the chain strip in the model bar and the input/output line of the four sections. */
function renderChain(book, bx, st, v) {
  const names = l32.fs.map((k) => (factorMeta[k] || { name: k }).name);
  for (const sec of ["hypothetical", "book-exposure", "stress", "var"]) $(`fx-io-${sec}`).textContent = ioLine(sec, book, names);
  const gross = bx && bx.gross ? bx.gross.total_usd : null;
  const parts = chainParts(book, bx && !bx.error ? bx : null, st && !st.error ? st : null, v && !v.error ? v : null, gross);
  const kids = [];
  parts.forEach((p, i) => {
    if (i) kids.push(el("span", { class: "fx-chain-arrow", "aria-hidden": "true", text: " → " }));
    kids.push(el("a", { href: p.href, class: "fx-chain-part", text: p.text }));
  });
  $("fx-chain").replaceChildren(...kids);
}

async function reloadConstruction() {
  // 207(1): only the factor's answer is fetched again; a refused setting is said under the controls
  $("fx-tc-error").textContent = "";
  const r = await fetch(`/api/factors/tsmom?${apiQuery(state)}&${constructionQuery()}`);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) { $("fx-tc-error").textContent = j.detail || `the server answered ${r.status}`; return; }
  if (lastTrend) lastTrend.t = j;
  renderTrend(); tidyTables($("fx-trend"));
}

function initTrend() {
  initConstruction(reloadConstruction);
  $("fx-trend-sectors").addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-sector]");
    if (!b) return;
    if (trendShow.has(b.dataset.sector)) trendShow.delete(b.dataset.sector); else trendShow.add(b.dataset.sector);
    renderTrend(); tidyTables($("fx-trend"));
  });
  const d = drawerOf("trend");                                        // the chart is sized when the drawer opens
  if (d) d.addEventListener("toggle", () => { if (d.open) { renderTrend(); tidyTables($("fx-trend")); } });
  // and redrawn when its room changes (a window resized or rotated), so it never runs past the page
  if (window.ResizeObserver) {
    let last = 0;
    new ResizeObserver(() => {
      const w = $("fx-trend").clientWidth;
      if (w && Math.abs(w - last) > 4) { last = w; renderTrend(); tidyTables($("fx-trend")); }
    }).observe($("fx-trend"));
  }
}

function initFit() {
  $("fx-wd").addEventListener("change", () => pickWorkedDay($("fx-wd").value));
  $("fx-fit-main").addEventListener("click", (ev) => {                 // 151(1)(c): a clicked point is the worked day
    const c = ev.target.closest("circle.pt[data-i]");
    if (!c || !lastExposure || !lastExposure.points) return;
    pickWorkedDay(lastExposure.points.dates[Number(c.dataset.i)]);
  });
  $("fx-fit-squares").addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-squares]");
    if (!b) return;
    fitUi.squares = b.dataset.squares;
    if (lastExposure && !lastExposure.error) renderFit(lastExposure);
  });
}

function init() {
  startTypesetting();                                   // 130(2), R5: symbols typeset with KaTeX
  initDisclosures(document, null);                      // 127 A1: nothing remembered between visits
  initDrawers();
  state = load();
  initControls();
  initModelBar();
  getJson("/api/factors/export-status").then((s) => renderDataStatus($("fx-export-line"), s))   // 209(2)
    .catch(() => renderDataStatus($("fx-export-line"), null));
  initTrend();
  initFit();
  initEquityBook();
  initRolling((opts) => rollingQuery(apiQuery(state), l32, opts), () => Boolean(l32.hon && l32.rows && l32.rows.length));
  if ($("fx-roll-formula")) {
    $("fx-roll-formula").innerHTML = texDisplay(String.raw`y_s = \alpha + \sum_k \beta_k x_{k,s} + \varepsilon_s`);
  }
  syncControls();
  save();
  if (document.readyState === "complete") renderTex(); else window.addEventListener("load", () => renderTex());
  loadSeriesList().then(refresh, () => refresh());
}

init();
