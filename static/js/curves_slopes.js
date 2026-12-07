// Lab 2, L2-7b (decision 68): the Slopes section on /curves.
// Two charts (2s10s, 5s30s) with one line per country in the country colours, the union of the shown countries' dates
// (a country without a value on a date is a break), a bold zero line, the shared zoom (default 10Y) and navigator; a
// basis toggle (native / comparison) and a window W shared by both charts' tables; all choices kept in this browser.
// The curve cards' slope line stays native whatever this toggle says (68(1); curves.js).

import { urlState, isLink, provide, syncUrl } from "./url_state.js";
import { fmtSigned } from "./format.js";
import { track } from "./scroll_core.js";
import { escapeHtml } from "./format.js";
import { multiTimeChart, fmtNum } from "./charts.js";
import { createZoomNav } from "./zoomnav.js";
import { controlsHtml as chartControlsHtml, sizeAttrs, yBounds, registerChart } from "./chart_controls.js";
import { loadSlopePrefs, saveSlopePrefs, SLOPE_COUNTRIES, SLOPE_WINDOWS } from "./curves_toggles.js";

const $ = (id) => document.getElementById(id);
const SPREADS = [
  { key: "2s10s", short: "2Y", long: "10Y", name: "2s10s (10-year minus 2-year)" },
  { key: "5s30s", short: "5Y", long: "30Y", name: "5s30s (30-year minus 5-year)" },
];
const NAMES = { us: "US", uk: "UK", de: "Germany", jp: "Japan", fr: "France" };
const COLOR = { us: "var(--cv-us)", uk: "var(--cv-uk)", de: "var(--cv-de)", jp: "var(--cv-jp)", fr: "var(--cv-fr)" };
const BASIS_TITLE = { native: "native published basis", comparison: "comparison basis (zero-coupon, annual)" };
const JP_NOTE = "Japan and France on the comparison basis: par-treated, approximate (decisions 16, 101(9)).";
const HOW = "Over a window of W business days (5, 20, 60 or 120 observations on which the spread exists), Δshort and "
  + "Δlong are the changes of the two legs and Δslope = Δlong − Δshort, in bp. The dead band is d = 5 bp × √(W/20), "
  + "rounded to 0.5 bp (2.5, 5, 8.5, 12). In order: |Δslope| ≤ d is \"no material change\"; legs moving in opposite "
  + "directions are a \"steepening twist\" or \"flattening twist\"; otherwise both legs falling is a bull steepener or "
  + "bull flattener, both rising a bear steepener or bear flattener (a leg with zero change counts with the side that "
  + "moved). The state is positive (≥ 0) or inverted (< 0), with the first date of the current run.";

let store = null;
try { store = window.localStorage; } catch { store = null; }
const prefs = store ? loadSlopePrefs(store) : { basis: "native", w: 20, countries: [...SLOPE_COUNTRIES] };
if (isLink) prefs.basis = urlState.basis || "native";   // decision 91(1): a link's basis, or the default
provide("basis", () => prefs.basis);
const charts = {};          // spread -> { data, nav, win }
let lastDay = null;

const keep = () => {
  if (store) saveSlopePrefs(store, prefs);
  // L2-8 step 5: the pinned-dates spread tables follow this basis (decision 87(2))
  if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent("macrolab:slopes-basis", { detail: prefs.basis }));
  syncUrl();
};

/** The Slopes section's basis choice (native or comparison), used by the pinned-dates spread tables. */
export function currentSlopeBasis() { return prefs.basis; }

async function getJson(path) {
  const r = await fetch(path);
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail || detail; } catch { /* keep statusText */ }
    throw new Error(`${r.status}: ${detail}`);
  }
  return r.json();
}

function controlsHtml() {
  return `<span class="control-label">Basis</span>
    <span class="cv-range" role="group" aria-label="Slope basis">${["native", "comparison"].map((b) =>
      `<button type="button" data-sl-basis="${b}" aria-pressed="${prefs.basis === b}">${b}</button>`).join("")}</span>
    <span class="control-label">Countries</span>
    <span class="cv-range" role="group" aria-label="Countries">${SLOPE_COUNTRIES.map((c) =>
      `<button type="button" data-sl-country="${c}" aria-pressed="${prefs.countries.includes(c)}">${NAMES[c]}</button>`).join("")}</span>
    <span class="control-label">Window W</span>
    <span class="cv-range" role="group" aria-label="Label window">${SLOPE_WINDOWS.map((w) =>
      `<button type="button" data-sl-w="${w}" aria-pressed="${prefs.w === w}">${w}d</button>`).join("")}</span>
    <span class="sl-note" id="sl-jp-note" ${prefs.basis === "comparison" ? "" : "hidden"}>${escapeHtml(JP_NOTE)}</span>`;
}

function cardHtml(sp) {
  return `<article class="hist-card" ${sizeAttrs(`sl-${sp.key}`, "grid")} data-sl-card="${sp.key}">
      <header class="cv-head"><h2 data-role="title"></h2></header>
      <div class="ch-ctl-row">${chartControlsHtml(`sl-${sp.key}`, "grid", { y: true })}</div>
      <div class="hist-zoom" data-role="zoom" role="group" aria-label="Zoom"></div>
      <div class="chart-wrap" data-role="chart"></div>
      <div class="hist-nav" data-role="nav"></div>
      <div class="sl-table-wrap" data-role="table"></div>
      <ul class="sl-rules" data-role="rules"></ul>
    </article>`;
}

function draw(key, i0, i1) {
  const k = charts[key];
  const el = document.querySelector(`[data-sl-card="${key}"]`);
  const d = k.data;
  const sp = SPREADS.find((s) => s.key === key);
  const dates = d.dates.slice(i0, i1 + 1);
  const shown = SLOPE_COUNTRIES.filter((c) => prefs.countries.includes(c) && d.countries[c]);
  const lines = shown.map((c) => ({ label: NAMES[c], color: COLOR[c], values: d.countries[c].values.slice(i0, i1 + 1) }));
  multiTimeChart(el.querySelector('[data-role="chart"]'), dates, lines, {
    width: 560, height: 260, digits: 0, unit: " bp", zeroLine: true, yBounds: yBounds(`sl-${key}`),
    ariaLabel: `${sp.name}, ${BASIS_TITLE[d.basis]}`,
    rowExtra: (i) => shown.map((c) => {
      const s = d.countries[c].short[i0 + i], l = d.countries[c].long[i0 + i];
      return s === null || l === null ? "" : `<div class="hv-note">${NAMES[c]}: ${sp.short} ${fmtNum(s, 2)}% · ${sp.long} ${fmtNum(l, 2)}%</div>`;
    }).join(""),
  });
}

async function load(sp) {
  const el = document.querySelector(`[data-sl-card="${sp.key}"]`);
  el.querySelector('[data-role="title"]').textContent = `${sp.name}, ${BASIS_TITLE[prefs.basis]}`;
  try {
    charts[sp.key].data = await getJson(`/api/curves/slopes?spread=${sp.key}&basis=${prefs.basis}`);
  } catch (err) {
    el.querySelector('[data-role="chart"]').innerHTML = `<p class="error">${escapeHtml(err.message)}</p>`;
    return;
  }
  // The navigator follows the union of the shown countries' dates; its line is the first shown country.
  const d = charts[sp.key].data;
  const first = SLOPE_COUNTRIES.find((c) => prefs.countries.includes(c)) || "us";
  charts[sp.key].nav.setData(d.dates, d.countries[first].values);
}

const lvl = (v) => (v === null || v === undefined ? "—" : `${fmtNum(v, 1)}`);
const sgn = (v) => fmtSigned(v, 1);   // decision 85(3)

/** The change at two decimals against the dead band (decision 69(8)), for example "+4.97 bp (inside ±5.0 bp)". */
export function deltaTitle(v, d) {
  if (v === null || v === undefined) return "no change computed";
  const inside = Math.abs(v) <= d + 1e-9;
  return `${fmtSigned(v, 2, "bp")} (${inside ? "inside" : "beyond"} ±${d.toFixed(1)} bp)`;
}

/** The tables under both charts for the page date (nearest earlier, flagged), with the rule in words. */
export async function renderSlopeTables(day) {
  if (day) lastDay = day;
  if (!lastDay) return;
  for (const sp of SPREADS) {
    const el = document.querySelector(`[data-sl-card="${sp.key}"]`);
    if (!el) continue;
    try {
      const j = await getJson(`/api/curves/slopes/labels?spread=${sp.key}&basis=${prefs.basis}&w=${prefs.w}&date=${lastDay}`);
      const rows = SLOPE_COUNTRIES.filter((c) => prefs.countries.includes(c)).map((c) => {
        const r = j.countries[c];
        const date = r.date ? `${escapeHtml(r.date)}${r.moved ? " *" : ""}` : "—";
        const state = r.state ? `${r.state} since ${escapeHtml(r.since)}` : "—";
        return `<tr data-sl-row="${c}"><td>${NAMES[c]}</td><td>${date}</td><td>${lvl(r.level_bp)}</td><td title="${escapeHtml(deltaTitle(r.delta_slope_bp, j.d_bp))}">${sgn(r.delta_slope_bp)}</td>`
          + `<td class="sl-label">${escapeHtml(r.label || (r.level_bp === null ? "no value" : "no label"))}</td><td class="sl-state">${state}</td></tr>`;
      }).join("");
      el.querySelector('[data-role="table"]').innerHTML = `<table class="be-table" data-sl-table="${sp.key}">
          <caption>On ${escapeHtml(lastDay)}, W = ${j.w} business days, dead band ±${fmtNum(j.d_bp, 1)} bp${prefs.basis === "comparison" ? ", comparison basis" : ""} <span class="muted">(* nearest earlier date)</span></caption>
          <thead><tr><th>Country</th><th>Date</th><th>Level, bp</th><th>Δ over W, bp</th><th>Label</th><th>State</th></tr></thead>
          <tbody>${rows}</tbody></table>`;
      el.querySelector('[data-role="rules"]').innerHTML = SLOPE_COUNTRIES.filter((c) => prefs.countries.includes(c))
        .map((c) => (j.countries[c].rule ? `<li>${NAMES[c]}: ${escapeHtml(j.countries[c].rule)}</li>` : "")).join("")
        + `<li>Changes within ±${fmtNum(j.d_bp, 1)} bp are "no material change".</li>`;
    } catch (err) {
      el.querySelector('[data-role="table"]').innerHTML = `<p class="error">${escapeHtml(err.message)}</p>`;
    }
  }
}

function press() {
  document.querySelectorAll("[data-sl-basis]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.slBasis === prefs.basis)));
  document.querySelectorAll("[data-sl-country]").forEach((b) => b.setAttribute("aria-pressed", String(prefs.countries.includes(b.dataset.slCountry))));
  document.querySelectorAll("[data-sl-w]").forEach((b) => b.setAttribute("aria-pressed", String(Number(b.dataset.slW) === prefs.w)));
  const note = $("sl-jp-note");
  if (note) note.hidden = prefs.basis !== "comparison";
}

export function initSlopes() {
  const grid = $("sl-grid");
  if (!grid) return;
  $("sl-controls").innerHTML = controlsHtml();
  $("sl-how").textContent = HOW;
  grid.innerHTML = SPREADS.map(cardHtml).join("");
  for (const sp of SPREADS) {
    const el = grid.querySelector(`[data-sl-card="${sp.key}"]`);
    charts[sp.key] = {};
    charts[sp.key].nav = createZoomNav(el.querySelector('[data-role="zoom"]'), el.querySelector('[data-role="nav"]'),
      (i0, i1) => { charts[sp.key].win = [i0, i1]; draw(sp.key, i0, i1); }, { defaultZoom: "10Y" });
    registerChart(`sl-${sp.key}`, () => { if (charts[sp.key].win && charts[sp.key].data) draw(sp.key, ...charts[sp.key].win); });
    track(load(sp));
  }
  $("sl-controls").addEventListener("click", (e) => {
    const b = e.target.closest("[data-sl-basis], [data-sl-country], [data-sl-w]");
    if (!b) return;
    if (b.dataset.slBasis) {
      if (b.dataset.slBasis === prefs.basis) return;
      prefs.basis = b.dataset.slBasis;
      keep(); press();
      SPREADS.forEach(load);
      renderSlopeTables();
    } else if (b.dataset.slCountry) {
      const c = b.dataset.slCountry;
      if (prefs.countries.includes(c)) { if (prefs.countries.length > 1) prefs.countries = prefs.countries.filter((x) => x !== c); }
      else prefs.countries = SLOPE_COUNTRIES.filter((x) => x === c || prefs.countries.includes(x));
      keep(); press();
      for (const sp of SPREADS) if (charts[sp.key].win) draw(sp.key, ...charts[sp.key].win);
      renderSlopeTables();
    } else {
      prefs.w = Number(b.dataset.slW);
      keep(); press();
      renderSlopeTables();
    }
  });
}
