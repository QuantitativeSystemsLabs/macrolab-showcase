// Decision 94(5): the "Macro comparison" section of /curves (replaces the old US and euro-area macro section).
// - Two choosers, A and B (US, UK, DE, FR, IT, JP, EA; default US vs euro area; A = B refused: each chooser skips the
//   other's country), a swap button and a values toggle (as known, default; revised).
// - The table on the page date: each side's value and reference period, A − B in pp and the Note (labels (a)–(f),
//   macro_compare_core.js), from the macro-panel answers the page already loaded and the policy-on answers (cached).
// - Under it, a chart of A − B over time on revised values (GET /api/curves/macro-compare), one indicator at a time,
//   with "Show levels", the shared zoom and navigator, S/M/L and y-axis bounds.
// - State in the address: mc=<a>,<b> and mcv=revised only when not the default (decision 89(4) style).

import { escapeHtml, fmtSigned } from "./format.js";
import { disclosure } from "./disclosure.js";
import { multiTimeChart, fmtNum } from "./charts.js";
import { createZoomNav } from "./zoomnav.js";
import { controlsHtml, sizeAttrs, yBounds, registerChart } from "./chart_controls.js";
import { macroPanel, countryMacroHtml } from "./curves_macro.js";
import { applyFreshness } from "./curves_refresh.js";
import { provide, syncUrl, urlState } from "./url_state.js";
import {
  MC_COUNTRIES, MC_DEFAULT, MC_NAME, MC_SHORT, MC_POLICY_PATH, MC_COLOR, LABEL_RULES, compareRows, chartIndicators,
  choices, diffSeries, periodDate,
} from "./macro_compare_core.js";

const $ = (id) => document.getElementById(id);
const MINUS = "−";
const st = {
  a: (urlState.mc || MC_DEFAULT)[0], b: (urlState.mc || MC_DEFAULT)[1],
  mode: urlState.mcv === "revised" ? "revised" : "as-known",
  ind: "headline", levels: false, day: null, get: null, rows: [], hist: null, win: null, nav: null,
};
const histCache = new Map();

const num = (v, d = 2) => (v === null || v === undefined ? "—" : (v < 0 ? MINUS : "") + Math.abs(v).toFixed(d));

function selectHtml(id, value, other) {
  return `<select id="${id}" aria-label="${id === "mc-a" ? "Country A" : "Country B"}">${choices(other).map(([c, n]) =>
    `<option value="${c}"${c === value ? " selected" : ""}>${escapeHtml(n)}</option>`).join("")}</select>`;
}

function controls() {
  return `<div class="mc-controls">
      <label>A ${selectHtml("mc-a", st.a, st.b)}</label>
      <button type="button" id="mc-swap" title="Swap A and B">⇄ Swap</button>
      <label>B ${selectHtml("mc-b", st.b, st.a)}</label>
      <span class="cv-range" role="group" aria-label="Values">
        <button type="button" data-mc-mode="as-known" aria-pressed="${st.mode === "as-known"}">As known</button>
        <button type="button" data-mc-mode="revised" aria-pressed="${st.mode === "revised"}">Revised</button>
      </span>
    </div>`;
}

function sideCell(s, row) {
  if (!s) return '<td class="num">—</td><td></td>';
  const val = s.range ? `${num(s.lower)}–${num(s.upper)}%` : `${num(s.value)}%`;
  const per = row.key === "policy" ? (s.period ? `since ${s.period}` : "") : (s.period || "");
  return `<td class="num"><b>${val}</b></td><td class="mc-per">${escapeHtml(per)}${s.stale ? ' <span class="pn-stale">stale</span>' : ""}</td>`;
}

function tableHtml() {
  const A = MC_NAME[st.a], B = MC_NAME[st.b];
  const body = st.rows.map((r) => `<tr data-mc-row="${r.key}"${r.title ? ` title="${escapeHtml(r.title.trim())}"` : ""}>
      <th scope="row">${escapeHtml(r.label)}</th>${sideCell(r.a, r)}${sideCell(r.b, r)}
      <td class="num" data-mc-diff>${fmtSigned(r.diff, 2, "pp")}</td>
      <td class="mc-note">${r.notes.map((n) => `<span>${escapeHtml(n)}</span>`).join("<br>")}</td></tr>`).join("");
  return `<table class="cmp-table mc-table"><thead><tr><th>Indicator</th><th>${escapeHtml(A)}</th><th>period</th>
      <th>${escapeHtml(B)}</th><th>period</th><th>${MC_SHORT[st.a]} − ${MC_SHORT[st.b]}</th><th>Note</th></tr></thead>
      <tbody>${body}</tbody></table>
    <p class="caption">${st.mode === "revised" ? "Revised values (today's figures)" : `Values as known on ${escapeHtml(st.day)} (each side's latest release by then)`}; difference A − B in percentage points (pp). Hover a row for its definitions and the rule behind each note.</p>`;
}

function methodHtml() {
  return disclosure("mc-method", "Methodology", `<ul class="pol-summary">
      <li><b>As known / revised:</b> "As known" shows each side's value as it was known on the page date (the latest release by then, the macro panels' own rule); "Revised" shows today's figure for the period shown. The chart always uses revised values, because an as-known history needs a vintage per date.</li>
      <li><b>Difference:</b> A − B in percentage points (pp), never called a spread. A difference across measures (a national CPI against the HICP) is computed but is not like-for-like.</li>
      ${Object.values(LABEL_RULES).map((t) => `<li>${escapeHtml(t)}</li>`).join("")}
      <li><b>Policy rate:</b> the rate in force on the page date; Germany, France, Italy and the euro area use the ECB deposit facility rate.</li>
    </ul>`);
}

function creditHtml() {
  const c = [st.a, st.b].map((code) => {
    const p = macroPanel(code);
    return p && p.credit ? `${MC_NAME[code]}: ${p.credit}` : null;
  }).filter(Boolean);
  return c.length ? `<p class="caption mc-credit">${c.map(escapeHtml).join("<br>")}</p>` : "";
}

function chartShell() {
  const inds = chartIndicators(st.rows);
  if (!inds.some((i) => i.key === st.ind)) st.ind = inds.length ? inds[0].key : "headline";
  return `<div class="mc-chart" ${sizeAttrs("mc", "wide")}>
      <h3 class="cv-sub">${MC_SHORT[st.a]} − ${MC_SHORT[st.b]} over time (revised values)</h3>
      <div class="mc-ind cv-range" role="group" aria-label="Indicator">${inds.map((i) =>
        `<button type="button" data-mc-ind="${i.key}" aria-pressed="${i.key === st.ind}">${escapeHtml(i.label)}</button>`).join("")}
        <label class="mc-levels"><input type="checkbox" id="mc-levels"${st.levels ? " checked" : ""}> Show levels</label></div>
      <div class="ch-ctl-row">${controlsHtml("mc", "wide", { y: true, unit: "pp" })}</div>
      <div class="hist-zoom" id="mc-zoom" role="group" aria-label="Zoom"></div>
      <p class="hist-latest" id="mc-latest"></p>
      <div class="chart-wrap" id="mc-chart"></div>
      <p class="cv-legend" id="mc-legend"></p>
      <div class="hist-nav" id="mc-nav"></div>
      <p class="caption" id="mc-ends"></p>
    </div>`;
}

function draw(i0, i1) {
  const h = st.hist;
  if (!h || !h.periods.length) return;
  const dates = h.periods.slice(i0, i1 + 1).map(periodDate);
  const diff = diffSeries(h.a_values, h.b_values).slice(i0, i1 + 1);
  const lines = [{ label: `${MC_SHORT[st.a]} − ${MC_SHORT[st.b]}`, color: "var(--ink)", values: diff }];
  // Decision 95(4): each country in its own page colour; A solid, B dashed; the difference in ink.
  if (st.levels) {
    lines.push({ label: MC_NAME[st.a], color: MC_COLOR[st.a], values: h.a_values.slice(i0, i1 + 1) });
    lines.push({ label: MC_NAME[st.b], color: MC_COLOR[st.b], dash: "6 4", values: h.b_values.slice(i0, i1 + 1) });
  }
  const key = (l) => `<svg class="hv-key" width="22" height="8" aria-hidden="true"><line x1="0" y1="4" x2="22" y2="4" stroke="${l.color}" stroke-width="2"${l.dash ? ` stroke-dasharray="${l.dash}"` : ""}/></svg>`;
  $("mc-legend").innerHTML = lines.map((l, i) => `<span class="cv-key" data-mc-key="${i === 0 ? "diff" : i === 1 ? "a" : "b"}">${key(l)} ${escapeHtml(l.label)}${i === 0 ? " (pp)" : ` (%, ${i === 1 ? "solid" : "dashed"})`}</span>`).join(" ");
  const notes = (st.rows.find((r) => r.key === st.ind) || { notes: [] }).notes.filter((n) => !/^stale|different (months|quarters)|revised \(as-known/.test(n));
  multiTimeChart($("mc-chart"), dates, lines, {
    width: 760, height: 280, digits: 2, unit: "", zeroLine: true, gapDays: h.frequency === "quarterly" ? 100 : 40,
    yBounds: yBounds("mc"), ariaLabel: `${MC_NAME[st.a]} minus ${MC_NAME[st.b]}, ${h.indicator_name}, revised`,
    rowExtra: (i) => `<div class="hv-note">${escapeHtml(h.periods[i0 + i])} · ${MC_SHORT[st.a]} ${num(h.a_values[i0 + i])}% · ${MC_SHORT[st.b]} ${num(h.b_values[i0 + i])}% · A − B ${fmtSigned(diff[i], 2, "pp")}</div>`
      + (notes.length ? `<div class="hv-note">${escapeHtml(notes.join("; "))}</div>` : ""),
  });
  const last = diff.length - 1;
  $("mc-latest").innerHTML = last >= 0 ? `<b>${MC_SHORT[st.a]} − ${MC_SHORT[st.b]} ${fmtSigned(diff[last], 2, "pp")}</b> <span class="muted">in ${escapeHtml(h.periods[i0 + last])} · change over the range ${fmtSigned(diff[last] - diff[0], 2, "pp")}</span>` : "";
}

async function loadHistory() {
  const key = `${st.a},${st.b},${st.ind}`;
  const ends = $("mc-ends"), chart = $("mc-chart");
  try {
    if (!histCache.has(key)) {
      const r = await fetch(`/api/curves/macro-compare?a=${st.a}&b=${st.b}&indicator=${st.ind}`);
      if (!r.ok) throw new Error(`${r.status}: ${(await r.json().catch(() => ({}))).detail || r.statusText}`);
      histCache.set(key, await r.json());
    }
  } catch (err) {
    chart.innerHTML = `<p class="error">${escapeHtml(err.message)}</p>`;
    return;
  }
  const h = (st.hist = histCache.get(key));
  const end = (s) => (s.status === "stored" ? `${s.name} ${s.first} to ${s.last} (${s.source})` : `${s.name}: not in MacroLab`);
  ends.textContent = `History: ${end(h.a)} · ${end(h.b)}. ${h.note}`;
  if (!h.periods.length) {
    chart.innerHTML = '<p class="caption">No period that both sides publish.</p>';
    $("mc-latest").innerHTML = "";
    $("mc-nav").innerHTML = "";
    return;
  }
  st.nav.setData(h.periods.map(periodDate), diffSeries(h.a_values, h.b_values));
}

function renderBody() {
  const body = $("mc-body");
  if (!body || !st.day) return;
  const policies = {};
  for (const c of [st.a, st.b]) policies[c] = st.policies[MC_POLICY_PATH[c]];
  const panels = { [st.a]: macroPanel(st.a), [st.b]: macroPanel(st.b) };
  st.rows = compareRows(panels, policies, st.a, st.b, st.mode);
  body.innerHTML = `${controls()}${tableHtml()}${creditHtml()}${chartShell()}${methodHtml()}`;
  st.nav = createZoomNav($("mc-zoom"), $("mc-nav"), (i0, i1) => { st.win = [i0, i1]; draw(i0, i1); }, { defaultZoom: "10Y" });
  loadHistory();
  syncUrl();
}

/** Decision 95(3): the euro-area panel (as known, revised, revision), a collapsed disclosure under the comparison;
 *  decision 101(9): Italy's panel beside it, since Italy no longer has a curve card. */
function renderEaPanel() {
  const el = $("mc-ea");
  if (!el) return;
  el.innerHTML = disclosure("mc-ea-panel", "Euro-area panel (as known, revised, revision)", countryMacroHtml("ea"))
    + disclosure("mc-it-panel", "Italy panel (as known, revised, revision)", countryMacroHtml("it"));
  applyFreshness(el);
}

/** Fill the section for the page date; `get` is the page's cached JSON getter (policy-on answers are shared). */
export async function renderMacroCompare(day, get) {
  st.day = day;
  st.get = get;
  const paths = [...new Set(Object.values(MC_POLICY_PATH))];
  const ans = await Promise.all(paths.map((p) => get(`/api/curves/policy-on/${p}?date=${day}`).catch(() => null)));
  st.policies = Object.fromEntries(paths.map((p, i) => [p, ans[i]]));
  renderBody();
  renderEaPanel();
}

/** Open the section with `country` chosen (euro-area links, decision 94(5)): B = country unless A already is. */
export function showComparison(country) {
  if (country && st.a !== country && st.b !== country) {
    st.b = country;
    renderBody();
  }
  const d = $("mc-disc");
  if (d) d.open = true;
}

export function initMacroCompare() {
  provide("mc", () => [st.a, st.b]);
  provide("mcv", () => st.mode);
  registerChart("mc", () => { if (st.win && st.hist) draw(...st.win); });
  const d = $("mc-disc");
  if (d && (urlState.mc || urlState.mcv || location.hash === "#macro")) d.open = true;
  $("mc-body").addEventListener("change", (e) => {
    if (e.target.id === "mc-a" || e.target.id === "mc-b") {
      st[e.target.id === "mc-a" ? "a" : "b"] = e.target.value;
      renderBody();
    } else if (e.target.id === "mc-levels") {
      st.levels = e.target.checked;
      if (st.win) draw(...st.win);
    }
  });
  $("mc-body").addEventListener("click", (e) => {
    const t = e.target.closest("button");
    if (!t) return;
    if (t.id === "mc-swap") { [st.a, st.b] = [st.b, st.a]; renderBody(); return; }
    if (t.dataset.mcMode) { st.mode = t.dataset.mcMode; renderBody(); return; }
    if (t.dataset.mcInd) {
      st.ind = t.dataset.mcInd;
      for (const b of document.querySelectorAll("[data-mc-ind]")) b.setAttribute("aria-pressed", String(b.dataset.mcInd === st.ind));
      loadHistory();
    }
  });
  // Euro-area links inside the page (the side panel): open the comparison with the euro area chosen.
  document.addEventListener("click", (e) => {
    const a = e.target.closest("a[data-mc-show]");
    if (a) showComparison(a.dataset.mcShow);
  });
}
