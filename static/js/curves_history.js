// Lab 2 — long-history yield charts (decision C1): one time chart per country of one tenor (10-year by default;
// 1, 2, 5, 20 and 30 years where stored, decision 145(1)), on the native basis, as stored. Zoom buttons and the range navigator come from
// zoomnav.js. The US history before the par file's start comes from FRED's H.15 constant-maturity series
// (decision B4), labelled and marked at the splice date. Hover as on every Lab 2 chart.

import { fmtSigned } from "./format.js";
import { disclosure } from "./disclosure.js";
import { track } from "./scroll_core.js";
import { escapeHtml } from "./format.js";
import { timeChart } from "./charts.js";
import { createZoomNav } from "./zoomnav.js";
import { PERIOD_LABELS, historyMaturityButtons, historyGapNote } from "./chart_core.js";
import { controlsHtml, sizeAttrs, yBounds, registerChart } from "./chart_controls.js";

const $ = (id) => document.getElementById(id);
const COUNTRIES = [["us", "United States", "Treasuries"], ["de", "Germany", "Bunds"], ["uk", "United Kingdom", "Gilts"], ["jp", "Japan", "JGBs"],
  ["fr", "France", "OATs (CNO-TEC, 11:00 Paris fixing)"]];               // decision 101(9)
// 145(1): the maturities come from the stored history (1, 2, 5, 10, 20, 30 years where stored); 10 by default.
const matButtons = (list, tenor) => list.map((b) => `<button type="button" data-tenor="${b.tenor}" aria-pressed="${b.tenor === tenor}">${b.label}</button>`).join("");
const panels = {}; // country -> { tenor, data, nav, error }

async function getJson(path) {
  const r = await fetch(path);
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail || detail; } catch { /* keep statusText */ }
    throw new Error(`${r.status}: ${detail}`);
  }
  return r.json();
}

function panelHtml(code, name, inst) {
  return `<article class="hist-card" ${sizeAttrs(`hist-${code}`, "grid")} data-hist="${code}">
      <header class="cv-head hist-head"><h2>${escapeHtml(name)} <span class="cv-inst">${escapeHtml(inst)}</span></h2>
        <div class="hist-row hist-mat"><span class="hist-lab">Maturity</span><div class="cv-range" role="group" aria-label="Maturity" data-role="mat">${matButtons(historyMaturityButtons(null), "10")}</div></div>
      </header>
      <div class="ch-ctl-row">${controlsHtml(`hist-${code}`, "grid", { y: true })}</div>
      <div class="hist-row hist-period"><span class="hist-lab">Period</span><div class="hist-zoom" data-role="zoom" role="group" aria-label="Period"></div></div>
      <p class="hist-latest" data-role="latest"></p>
      <div class="chart-wrap" data-role="chart"></div>
      <div class="hist-nav" data-role="nav"></div>
      ${disclosure("hist-source", "Source", '<p class="caption" data-role="note"></p>')}
    </article>`;
}

function draw(code, i0, i1) {
  const p = panels[code];
  const el = document.querySelector(`[data-hist="${code}"]`);
  const { dates, values, splice } = p.data;
  const d = dates.slice(i0, i1 + 1), v = values.slice(i0, i1 + 1);
  const markers = splice && splice.splice_date >= d[0] && splice.splice_date <= d[d.length - 1]
    ? [{ iso: splice.splice_date, label: "par file from here; FRED before" }] : [];
  const sourceOf = (iso) => (splice && iso < splice.splice_date ? "FRED H.15 constant maturity" : "Treasury par");
  timeChart(el.querySelector('[data-role="chart"]'), d, v, {
    width: 560, height: 260, unit: "%", digits: 2, label: `${p.data.tenor} yield`, markers,
    rowNote: code === "us" && splice ? sourceOf : null, yBounds: yBounds(`hist-${code}`),
    ariaLabel: `${p.name} ${p.data.tenor} yield history`,
  });
  const change = v.length ? (v[v.length - 1] - v[0]) * 100 : 0;
  el.querySelector('[data-role="latest"]').innerHTML = v.length
    ? `<b>${v[v.length - 1].toFixed(2)}%</b> <span class="muted">on ${escapeHtml(d[d.length - 1])} · ${escapeHtml(d[0])} to ${escapeHtml(d[d.length - 1])} · change ${fmtSigned(change, 0, "bp")}</span>`
    : "";
}

function note(code) {
  const p = panels[code];
  const { dates, splice } = p.data;
  const base = `History from ${escapeHtml(dates[0])}, ${dates.length.toLocaleString("en-GB")} daily values, native basis (${escapeHtml(p.data.type || "")}). Source: ${escapeHtml(p.data.source || "")}.`;
  const sp = splice ? ` Before ${escapeHtml(splice.splice_date)}: <b>${escapeHtml(splice.label)}</b>, ${escapeHtml(splice.fred_from)} to ${escapeHtml(splice.fred_to)} (Board of Governors H.15 via FRED), marked on the chart; on ${splice.overlap.matched_dates.toLocaleString("en-GB")} shared dates from 1990 the two agree to ${splice.overlap.max_abs_diff_bp.toFixed(2)} bp at most.` : "";
  const gaps = historyGapNote(p.data.gaps, `${p.data.tenor}`);
  return `${base}${sp} Gaps in the source (more than a month without a value) are left as breaks in the line.${gaps ? " " + escapeHtml(gaps) : ""}`;
}

async function load(code) {
  const p = panels[code];
  const el = document.querySelector(`[data-hist="${code}"]`);
  el.querySelectorAll("[data-tenor]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.tenor === p.tenor)));
  try {
    p.data = await getJson(`/api/curves/${code}/history?tenor=${p.tenor}`);
  } catch (err) {
    el.querySelector('[data-role="chart"]').innerHTML = `<p class="error">${escapeHtml(err.message)}</p>`;
    return;
  }
  // 145(1): the maturity buttons this country's stored history supports
  el.querySelector('[data-role="mat"]').innerHTML = matButtons(historyMaturityButtons(p.data.maturities), p.tenor);
  el.querySelector('[data-role="note"]').innerHTML = note(code);
  p.nav.setData(p.data.dates, p.data.values);
}

export function initHistory() {
  const grid = $("hist-grid");
  grid.innerHTML = COUNTRIES.map(([c, name, inst]) => panelHtml(c, name, inst)).join("");
  for (const [c, name] of COUNTRIES) {
    const el = grid.querySelector(`[data-hist="${c}"]`);
    panels[c] = { tenor: "10", name };
    panels[c].nav = createZoomNav(el.querySelector('[data-role="zoom"]'), el.querySelector('[data-role="nav"]'),
      (i0, i1) => { panels[c].win = [i0, i1]; draw(c, i0, i1); }, { defaultZoom: "10Y", labels: PERIOD_LABELS });
    registerChart(`hist-${c}`, () => { if (panels[c].win && panels[c].data) draw(c, ...panels[c].win); });
    track(load(c));
  }
  grid.addEventListener("click", (e) => {
    const t = e.target.closest("[data-tenor]");
    if (!t) return;
    const code = t.closest("[data-hist]").dataset.hist;
    if (t.dataset.tenor !== panels[code].tenor) { panels[code].tenor = t.dataset.tenor; load(code); }
  });
}
