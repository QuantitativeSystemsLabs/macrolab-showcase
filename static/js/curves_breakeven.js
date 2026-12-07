// Lab 2, L2-6b (decision 65): real yields and breakevens on /curves.
// - The "Real yield" overlay on the US and UK curve charts: the real curve on the same date, dashed in the country
//   colour; the hover adds the breakeven (US par) or RPI implied inflation (UK) at that maturity when both are from
//   the curve's own date. US: Treasury's 5-30 year points only, no interpolation beyond them.
// - One breakeven chart per country (US par breakevens; UK RPI implied inflation), 5 and 10 years by default, the
//   other maturities with the buttons, with the shared zoom and navigator.
// - The "On the page date" tables.

import { shortHoverLabel } from "./chart_core.js";
import { fmtSigned } from "./format.js";
import { sourceDisclosure } from "./disclosure.js";
import { track } from "./scroll_core.js";
import { escapeHtml } from "./format.js";
import { multiTimeChart, fmtNum } from "./charts.js";
import { createZoomNav } from "./zoomnav.js";
import { controlsHtml, sizeAttrs, yBounds, registerChart } from "./chart_controls.js";

const $ = (id) => document.getElementById(id);
const TENOR_COLOR = { "5Y": "var(--cv-us)", "7Y": "var(--cv-jp)", "10Y": "var(--cv-de)", "20Y": "var(--cv-uk)", "30Y": "var(--muted-line)" };
const CARDS = [
  { code: "us", name: "United States", what: "par-yield breakeven (TIPS)", fresh: "us_real" },
  { code: "uk", name: "United Kingdom", what: "RPI implied inflation (BoE)", fresh: "uk_inflation" },
];
const DEFAULT_TENORS = ["5Y", "10Y"];   // decision 64(6)
const cards = {};

async function getJson(path) {
  const r = await fetch(path);
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail || detail; } catch { /* keep statusText */ }
    throw new Error(`${r.status}: ${detail}`);
  }
  return r.json();
}

const bp = (pp) => fmtSigned(pp * 100, 0, "bp");      // decision 85(3)

// ---------------------------------------------------------------------------
// The overlay
// ---------------------------------------------------------------------------

/** The real curve as a chart series for a nominal curve (or null), with the hover rows and a date note. */
export async function realOverlay(country, curve, get = getJson) {
  let r;
  try { r = await get(`/api/curves/real/${country}?date=${curve.date}`); } catch { return null; }
  if (!r) return null;
  const same = r.date === curve.date;
  const realAt = (yrs) => r.points.find((p) => Math.abs(p.years - yrs) < 1e-9);
  const nomAt = (yrs) => curve.points.find((p) => Math.abs(p.years - yrs) < 1e-9);
  const inflAt = (yrs) => (r.inflation_points || []).find((p) => Math.abs(p.years - yrs) < 1e-9);
  const extraRows = (yrs) => {
    if (!same) return "";
    if (country === "us") {
      const n = nomAt(yrs), p = realAt(yrs);
      if (!n || !p) return "";
      const be = n.value - p.value;
      return `<div class="hv-row hv-ref" data-be="1"><span class="hv-lab" title="breakeven (par)">${shortHoverLabel({ kind: "breakeven", country })}</span><b>${fmtNum(be, 2)}% (${fmtNum(be * 100, 0)} bp)</b></div>`;
    }
    const i = inflAt(yrs);
    return i ? `<div class="hv-row hv-ref" data-be="1"><span class="hv-lab" title="RPI implied inflation (BoE)">${shortHoverLabel({ kind: "breakeven", country })}</span><b>${fmtNum(i.value, 2)}%</b></div>` : "";
  };
  return {
    series: { label: `${r.label} ${r.date}`, color: "var(--accent)", kind: "real", digits: 2,   // style by kind (decision 93(1))
              points: r.points.map((p) => ({ years: p.years, value: p.value })) },
    extraRows,
    date: r.date,
    note: same ? "" : `real curve from ${r.date} (nearest earlier date)`,
  };
}

// ---------------------------------------------------------------------------
// The breakeven charts
// ---------------------------------------------------------------------------

function cardHtml(c) {
  return `<article class="hist-card" ${sizeAttrs(`be-${c.code}`, "grid")} data-be-card="${c.code}">
      <header class="cv-head"><h2>${escapeHtml(c.name)} <span class="cv-inst">${escapeHtml(c.what)}</span></h2>
        <div class="cv-range be-tenors" role="group" aria-label="Maturities" data-role="tenors"></div>
      </header>
      <div class="ch-ctl-row">${controlsHtml(`be-${c.code}`, "grid", { y: true })}</div>
      <div class="hist-zoom" data-role="zoom" role="group" aria-label="Zoom"></div>
      <p class="hist-latest" data-role="latest"></p>
      <div class="chart-wrap" data-role="chart"></div>
      <div class="hist-nav" data-role="nav"></div>
      ${sourceDisclosure("be-source", c.fresh, '<p class="caption" data-role="source"></p><p class="be-caveat" data-role="caveat"></p>')}
    </article>`;
}

function draw(code, i0, i1) {
  const k = cards[code];
  const el = document.querySelector(`[data-be-card="${code}"]`);
  const d = k.data;
  const dates = d.dates.slice(i0, i1 + 1);
  const shown = d.available_tenors.filter((t) => k.tenors.includes(t));
  const lines = shown.map((t) => ({ label: `${t}`, color: TENOR_COLOR[t], values: d.series[t].slice(i0, i1 + 1) }));
  multiTimeChart(el.querySelector('[data-role="chart"]'), dates, lines, {
    width: 560, height: 260, digits: 2, unit: "%", ariaLabel: `${k.name} ${d.label}`, yBounds: yBounds(`be-${code}`),
    rowExtra: code === "us" ? (i) => shown.map((t) => {
      const n = d.inputs[t].nominal[i0 + i], r = d.inputs[t].real[i0 + i];
      return n === null || r === null ? "" : `<div class="hv-note">${t}: nominal ${fmtNum(n, 2)}% − real ${fmtNum(r, 2)}%</div>`;
    }).join("") : null,
  });
  el.querySelector('[data-role="latest"]').innerHTML = lines.map((l) => {
    const idx = l.values.map((v, i) => (v === null ? null : i)).filter((i) => i !== null);
    if (!idx.length) return `<span class="muted">${escapeHtml(l.label)}: no value in this range</span>`;
    const a = l.values[idx[0]], b = l.values[idx[idx.length - 1]];
    return `<span data-tenor-latest="${l.label}"><b>${escapeHtml(l.label)} ${fmtNum(b, 2)}%</b> <span class="muted">on ${escapeHtml(dates[idx[idx.length - 1]])} · change ${bp(b - a)}</span></span>`;
  }).join(" · ");
}

function setTenorButtons(code) {
  const k = cards[code];
  const el = document.querySelector(`[data-be-card="${code}"] [data-role="tenors"]`);
  el.innerHTML = k.data.available_tenors.map((t) => `<button type="button" data-be-tenor="${t}" aria-pressed="${k.tenors.includes(t)}">${t}</button>`).join("");
}

async function load(c) {
  const el = document.querySelector(`[data-be-card="${c.code}"]`);
  const k = cards[c.code];
  try {
    const all = c.code === "us" ? "5,7,10,20,30" : "5,10,20,30";
    k.data = await getJson(`/api/curves/breakevens?country=${c.code}&tenors=${all}`);
  } catch (err) {
    el.querySelector('[data-role="chart"]').innerHTML = `<p class="error">${escapeHtml(err.message)}</p>`;
    return;
  }
  const d = k.data;
  setTenorButtons(c.code);
  el.querySelector('[data-role="source"]').textContent =
    `${d.label}. ${d.basis}. Source: ${d.source}. First values: ${d.available_tenors.map((t) => `${t} ${d.first_valid[t]}`).join(", ")}. ${d.availability === "as published" ? "" : "Gaps are breaks in the line."}`;
  el.querySelector('[data-role="caveat"]').textContent = d.caveat;
  k.nav.setData(d.dates, d.series["10Y"]);
}

export function initBreakevens() {
  const grid = $("be-grid");
  if (!grid) return;
  grid.innerHTML = CARDS.map(cardHtml).join("");
  for (const c of CARDS) {
    const el = grid.querySelector(`[data-be-card="${c.code}"]`);
    cards[c.code] = { name: c.name, tenors: [...DEFAULT_TENORS] };
    cards[c.code].nav = createZoomNav(el.querySelector('[data-role="zoom"]'), el.querySelector('[data-role="nav"]'),
      (i0, i1) => { cards[c.code].win = [i0, i1]; draw(c.code, i0, i1); }, { defaultZoom: "10Y" });
    registerChart(`be-${c.code}`, () => { if (cards[c.code].win && cards[c.code].data) draw(c.code, ...cards[c.code].win); });
    track(load(c));
  }
  grid.addEventListener("click", (e) => {
    const b = e.target.closest("[data-be-tenor]");
    if (!b) return;
    const code = b.closest("[data-be-card]").dataset.beCard;
    const k = cards[code];
    const t = b.dataset.beTenor;
    if (k.tenors.includes(t)) { if (k.tenors.length > 1) k.tenors = k.tenors.filter((x) => x !== t); }
    else k.tenors.push(t);
    setTenorButtons(code);
    if (k.win) draw(code, k.win[0], k.win[1]);
  });
}

// ---------------------------------------------------------------------------
// "On the page date"
// ---------------------------------------------------------------------------

const cell = (v, d = 2, suffix = "") => (v === null || v === undefined ? "—" : `${fmtNum(v, d)}${suffix}`);

export async function renderBeTables(day) {
  const box = $("be-tables");
  if (!box) return;
  const parts = await Promise.all(["us", "uk"].map(async (c) => {
    try {
      const r = await getJson(`/api/curves/real/${c}?date=${day}`);
      const t = r.table;
      const flag = t.moved ? ` <span class="cv-moved">(nearest earlier date)</span>` : "";
      const head = c === "us"
        ? "<tr><th>Maturity</th><th>Nominal par</th><th>Real par</th><th>Breakeven</th><th>bp</th></tr>"
        : "<tr><th>Maturity</th><th>Nominal spot</th><th>Real spot</th><th>RPI implied inflation</th></tr>";
      const rows = t.rows.map((x) => (c === "us"
        ? `<tr><td>${x.tenor}</td><td>${cell(x.nominal, 2, "%")}</td><td>${cell(x.real, 2, "%")}</td><td>${cell(x.breakeven, 2, "%")}</td><td>${cell(x.breakeven_bp, 0)}</td></tr>`
        : `<tr><td>${x.tenor}</td><td>${cell(x.nominal, 3, "%")}</td><td>${cell(x.real, 3, "%")}</td><td>${cell(x.inflation, 3, "%")}</td></tr>`)).join("");
      return `<table class="be-table" data-be-table="${c}"><caption>${c === "us" ? "United States" : "United Kingdom"}, ${escapeHtml(t.kind)}, on ${escapeHtml(t.date)}${flag}</caption><thead>${head}</thead><tbody>${rows}</tbody></table>`;
    } catch (err) {
      return `<p class="error">${escapeHtml(err.message)}</p>`;
    }
  }));
  box.innerHTML = parts.join("");
}
