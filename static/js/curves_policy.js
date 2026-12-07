// Lab 2, milestone L2-3: central-bank policy rates, one long-history chart per bank (Fed, Bank of England, ECB,
// Bank of Japan), macrotrends style: monthly averages as step lines; the Fed's target range as a shaded band and its
// single target (to 2008) as an exact step line at the change dates. Zoom buttons and navigator from zoomnav.js.

import { sourceDisclosure } from "./disclosure.js";
import { escapeHtml } from "./format.js";
import { policyChart } from "./charts.js";
import { createZoomNav } from "./zoomnav.js";
import { controlsHtml, sizeAttrs, yBounds, registerChart } from "./chart_controls.js";
import { applyFreshness } from "./curves_refresh.js";

const $ = (id) => document.getElementById(id);
const SETUP = {
  fed: { lines: [["effective", "var(--accent)", null]], band: ["target_lower", "target_upper", "Target range"],
         stepLines: [["target", "Target rate (to 2008)", "var(--cv-de)"]] },
  boe: { lines: [["bank_rate", "var(--accent)", null]] },
  ecb: { lines: [["deposit_facility", "var(--accent)", null], ["mro", "var(--cv-de)", "6 4"]] },
  boj: { lines: [["call_rate", "var(--accent)", null], ["basic_rate", "var(--cv-de)", "6 4"]],
         band: ["target_lower", "target_upper", "BoJ stated target range"],
         stepLines: [["target_upper", "BoJ stated target (statements)", "var(--ink)"]] },
};

async function getJson(path) {
  const r = await fetch(path);
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail || detail; } catch { /* keep statusText */ }
    throw new Error(`${r.status}: ${detail}`);
  }
  return r.json();
}

function summary(d) {
  const parts = Object.entries(d.columns).map(([c, x]) => {
    const since = x.change_dated || c.startsWith("target") || c === "bank_rate"
      ? `, in force since ${escapeHtml(x.last_change_date)}${x.previous !== null ? ` (from ${x.previous.toFixed(2)}%)` : ""}` : "";
    const ended = c === "target" ? " (series ended)" : "";
    const when = x.change_dated ? "" : ` on ${escapeHtml(x.latest_date)}`;
    return `<li><b>${escapeHtml(x.label)}</b>: ${x.latest.toFixed(c === "call_rate" ? 3 : 2)}%${when}${since}${ended}; from ${escapeHtml(x.first_date)}</li>`;
  }).join("");
  return `<ul class="pol-summary">${parts}</ul>
    ${sourceDisclosure("pol-source", d.bank, `<p class="caption">Source: ${escapeHtml(d.source)}. ${escapeHtml(d.notes)} Lines are monthly averages (${escapeHtml(d.monthly_rule)})${d.last_month_partial ? "; the last month is month to date" : ""}. Retrieved ${escapeHtml((d.retrieved_utc || "").slice(0, 10))}.</p>`)}`;
}

function eraTable(eras) {
  const fmt = (e) => (e.kind === "rate" ? (e.lower === e.upper ? `${e.upper.toFixed(2)}%` : `${e.lower.toFixed(2)}–${e.upper.toFixed(2)}%`) : "—");
  return `<details class="eras"><summary>Operating target by era (${eras.length} entries, quoted from BoJ statements)</summary>
    <table class="cmp-table"><thead><tr><th>From</th><th>Target</th><th>Instrument</th></tr></thead><tbody>${
      eras.map((e) => `<tr title="${escapeHtml(e.quote)} — ${escapeHtml(e.source_url)}"><td>${escapeHtml(e.start)}</td><td class="num">${fmt(e)}</td><td>${escapeHtml(e.instrument)}</td></tr>`).join("")}</tbody></table>
    <p class="caption">Where the target was a quantity, the chart shows the market call rate and the overlay labels it "market rate; the target was …". Hover a row for the quoted sentence and its address.</p></details>`;
}

function card(d) {
  return `<article class="pol-card" ${sizeAttrs(`pol-${d.bank}`, "grid")} data-bank="${d.bank}">
      <header class="cv-head"><h2>${escapeHtml(d.name)}</h2><span class="cv-inst">${escapeHtml(d.countries.map((c) => c.toUpperCase()).join(", "))}</span></header>
      <div class="ch-ctl-row">${controlsHtml(`pol-${d.bank}`, "grid", { y: true })}</div>
      <div class="hist-zoom" data-role="zoom" role="group" aria-label="Zoom"></div>
      <div class="pol-legend" data-role="legend"></div>
      <div class="chart-wrap" data-role="chart"></div>
      <div class="hist-nav" data-role="nav"></div>
      <div data-role="summary">${summary(d)}${d.eras ? eraTable(d.eras) : ""}</div>
    </article>`;
}

function legend(d, setup) {
  const items = setup.lines.map(([c, color, dash]) => `<span class="cv-key"><span class="key" style="border-top:2px ${dash ? "dashed" : "solid"} ${color}"></span>${escapeHtml(d.column_labels[c])} (monthly average)</span>`);
  if (setup.band) items.push(`<span class="cv-key"><span class="key-band"></span>${escapeHtml(setup.band[2])} (exact change dates)</span>`);
  for (const [, label, color] of setup.stepLines || []) items.push(`<span class="cv-key"><span class="key" style="border-top:2px solid ${color}"></span>${escapeHtml(label)} (exact change dates)</span>`);
  return items.join("");
}

/** Split a change-point series at nulls (eras with no stated rate) into runs that end where the next era starts. */
function runs(d) {
  const out = [];
  let cur = null;
  d.dates.forEach((iso, i) => {
    const v = d.values[i];
    if (v === null || v === undefined) {
      if (cur) { cur.end = prevDay(iso); out.push(cur); cur = null; }
      return;
    }
    if (!cur) cur = { dates: [], values: [], end: d.end };
    cur.dates.push(iso);
    cur.values.push(v);
  });
  if (cur) { cur.end = d.end; out.push(cur); }
  return out;
}

function prevDay(iso) {
  const t = new Date(`${iso}T00:00:00Z`);
  t.setUTCDate(t.getUTCDate() - 1);
  return t.toISOString().slice(0, 10);
}

function draw(el, d, setup, i0, i1) {
  const months = d.months.slice(i0, i1 + 1);
  const lines = setup.lines.map(([c, color, dash]) => ({ label: d.column_labels[c], color, dash, values: d.monthly[c].slice(i0, i1 + 1) }));
  const steps = [];
  if (setup.band) {
    const lo = runs(d.steps[setup.band[0]]), up = runs(d.steps[setup.band[1]]);
    lo.forEach((r, k) => steps.push({ kind: "band", lower: r, upper: up[k], label: setup.band[2] }));
  }
  for (const [c, label, color] of setup.stepLines || []) {
    if (d.steps[c]) for (const r of runs(d.steps[c])) steps.push({ kind: "line", data: r, label, color });
  }
  policyChart(el.querySelector('[data-role="chart"]'), months, lines, steps,
    { width: 560, height: 270, ariaLabel: `${d.name} policy rates`, partialLast: d.last_month_partial, lastMonth: d.months[d.months.length - 1],
      yBounds: yBounds(`pol-${d.bank}`) });
}

export async function initPolicy() {
  const grid = $("pol-grid");
  let banks;
  try {
    banks = await getJson("/api/curves/policy");
  } catch (err) {
    grid.innerHTML = `<p class="error">${escapeHtml(err.message)}</p>`;
    return;
  }
  const details = await Promise.all(banks.map((b) => getJson(`/api/curves/policy/${b.bank}`).catch((err) => ({ bank: b.bank, error: err.message }))));
  grid.innerHTML = details.map((d) => (d.error ? `<article class="pol-card"><p class="error">${escapeHtml(d.error)}</p></article>` : card(d))).join("");
  applyFreshness(grid);
  for (const d of details) {
    if (d.error) continue;
    const el = grid.querySelector(`[data-bank="${d.bank}"]`);
    const setup = SETUP[d.bank];
    el.querySelector('[data-role="legend"]').innerHTML = legend(d, setup);
    let win = null;
    const nav = createZoomNav(el.querySelector('[data-role="zoom"]'), el.querySelector('[data-role="nav"]'),
      (i0, i1) => { win = [i0, i1]; draw(el, d, setup, i0, i1); }, { defaultZoom: "All" });
    registerChart(`pol-${d.bank}`, () => { if (win) draw(el, d, setup, ...win); });
    nav.setData(d.months.map((m) => `${m}-01`), d.monthly[setup.lines[0][0]]);
  }
}
