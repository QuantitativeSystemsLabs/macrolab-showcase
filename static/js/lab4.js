// Lab 4 page (brief lab4-page item 4; build spec Section 10.12): P0 to P11, in the guide's reading order (chapter 1.5).
// Brief h001-a15 (build spec 10.12.8): the page lives on the Research shelf; each panel is titled by its reading step and
// opens with three short lines, "What it shows", "How to read it" and "Warning sign", the longer text in a closed drawer.
// The page draws page-data files (research/lab4/pages/<run id>.json, written by `python -m macrolab.lab4 page-data`) and
// event files; it performs no arithmetic on results: every figure is read, and the only arithmetic, axis scaling and
// layout, lives in lab4_scale.js (tests/test_lab4_page_web.py checks both).
import { escapeHtml as esc, fmtSigned, fmtNum } from "./format.js";
import { startTypesetting, formulaBlock } from "./math.js";
import * as S from "./lab4_scale.js";

const GUIDE = "/research/h001/guide";
const LABEL = { G2nG3: "G2 ∩ G3" };
const FAMILY = ["G1", "G2", "G3", "G5", "G2nG3"];
// "G2nG3@v20@d0.05" -> "G2 ∩ G3, v = 20, d = 0.05" (brief h001-a15: the grid labels read in words)
const lab = (g) => LABEL[g] || String(g).replace("G2nG3", "G2 ∩ G3").replace(/@v(\d+)/, ", v = $1").replace(/@d([\d.]+)/, ", d = $1");
const f4 = (x) => (x === null || x === undefined ? "—" : fmtSigned(x, 4));
const p4 = (x) => (x === null || x === undefined ? "—" : fmtNum(x, 4));
const n0 = (x) => (x === null || x === undefined ? "—" : String(x));
const link = (sec, text) => `<a href="${GUIDE}#s${sec}">${text || `guide §${sec}`}</a>`;
const $ = (id) => document.getElementById(id);

// Chapter 1.6: the fixed phrases, and the captions that guard each misreading (guide §13).
const TXT = {
  ivLabel: "two-sided 90% CR1 interval; descriptive, not Holm-adjusted; the decision uses the bootstrap p",
  dSpan: "the data could not tell; see the outcome row",
  pAxis: "p: share of no-edge worlds this strong",
  roots: "nine roots: some will look strong by chance; not tested, not tradable alone",
  oneEvent: "one event of {N}; illustration only",
  ride: "a ride, not an expectancy; paths stopped at a strike are not averaged into any estimate",
  baselineLabel: "what an account trading no edge after costs lives through",
  nominal: "nominal only past zero cash",
  g0Halt: "G0, the negative control, failed in this segment; the other gates are not shown until the audit (guide §5.1)",
  g0Released: "G0 rejected; released by audit {id}; under a correct harness this happens in 5% of segments",
  g0Synthetic: "G0 rejected in this made-up dataset; on made-up markets every gate is computed anyway (A2(13) halts real segments only); under a correct harness this happens in 5% of datasets",
  inSample: "selection happens here; this is not evidence",
};

// Brief h001-a15 item 6.5: each panel's three lines, written from chapter Section 2's Shows, Read and Guards
const LINES = {
  p0: ["G0's D with its 90% interval, its one-sided p and whether it passes at 5%, unadjusted, with the segment's events and weeks.",
    "G0 must sit near zero; a pass is the licence to read anything below.",
    "A G0 p of 0.30 does not mean the machine is \"70% correct\": it means no alarm. A G0 that rejects stops the reading (guide §5.1)."],
  p1: ["The carried gates sorted by p, each p against its own Holm step, and where the ladder stops.",
    "A gate counts only if every gate before it also cleared its step.",
    "A raw p below 0.05 is not a pass. The axis is p: share of no-edge worlds this strong, never the chance that an edge is real."],
  p3: ["One gate's 9,999 bootstrap t* values, the real t as a line and the tail at or beyond it shaded.",
    "The shaded share is how often luck alone, with real week-to-week variation, produced a t this large: that share is p.",
    "p is the share of no-edge worlds this strong, not the chance that an edge is real."],
  p2: ["Each gate's D, its edge over random entries, with its 90% interval, and its E beside the +0.10R line; G4 apart, as a contrast.",
    "D answers \"better than random?\", E answers \"does it make money after costs?\"; the test needs D to pass Holm and E ≥ +0.10R.",
    "A D whose interval spans zero: the data could not tell; see the outcome row. D is not profitability."],
  p4: ["D at each logged sweep depth per gate with the plateau conditions; for G3 and G2 ∩ G3, D over every threshold v and depth, the chosen v's row outlined.",
    "A real effect should not live at one depth only: D at the neighbouring depths must be positive and at least half of D at 0.10.",
    "In-sample, selection happens here; this is not evidence. A knife-edge peak is not a finding."],
  p5: ["D and E per root with week-clustered intervals, the 5-year blocks, and the cumulative d by CME week.",
    "Where the pooled result comes from, and whether it builds steadily or arrives in a few weeks.",
    "Nine roots: some will look strong by chance; not tested, not tradable alone. The cumulative line is not an equity curve."],
  p6: ["Each gate's p under one-week (primary), two-week and trading-day clusters, side by side.",
    "The decision uses the first column only; \"fragile\" when one-week passes and two-week fails (A2(12)).",
    "Shopping for the clustering that passes. G5's three columns are always shown together."],
  p7: ["One event on its 2-hour bars, with its level, sweep, reclaim, trigger, stop and target, and below it its 25 comparison entries.",
    "d is the gap between the event's result line and the pool's mean line.",
    "One event of {N}; illustration only. Events are chosen by their place in the order, never by size."],
  p8: ["The histogram of d for one gate, and each event's R after costs against its pool's mean.",
    "The lumpy +3/−1 shape is expected; points above the identity line beat their pool.",
    "No fitted line and no p here: this chart shows how the events spread, nothing more."],
  p9: ["The drift gap at 3, 5 and 10 trading days, and the account paths under Risk Policy v5.3 in three modes over the band of made-up accounts.",
    "What the market did after entries, and what an account would have lived through.",
    "A ride, not an expectancy; paths stopped at a strike are not averaged into any estimate."],
  p11: ["Each gate's monthly results beside trend following (TSMOM) on the same nine markets: a year table, the correlation, and the months split by TSMOM's result.",
    "It answers \"does the reversal do well when trend following does badly?\", never \"is the edge real?\".",
    "Standard error about 0.13 at 60 months: a correlation near 0.2 cannot be told from zero. TSMOM before costs; the gates after costs."],
  p10: ["For each made-up run: p-value histograms, Q–Q points against uniform, the checks recorded, the design effect and the power curve.",
    "A working machine shows flat histograms, Q–Q points on the diagonal, and recovered D on the identity line where an edge was planted.",
    "Trusting real-data results from an unchecked machine; a result that does not reject is read against the power curve."],
};
const TITLES = {
  p0: "Step 1 · Is the testing machine sound? (G0)",
  p1: "Step 2 · Which gates clear the multiple-testing ladder?",
  p3: "Step 2 · How often luck alone gives a t this large",
  p2: "Step 3 · Better than random, and large enough to matter?",
  p4: "Step 4 · Does it hold at the neighbouring settings?",
  p5: "Step 5 · Does it rest on one market or one choice?",
  p6: "Step 5 · Does it rest on one market or one choice?",
  p7: "Illustration · One event and its comparison entries",
  p8: "Illustration · Every event against its comparison",
  p9: "Illustration · What the market and an account did",
  p11: "Comparison · Trend following",
  p10: "Machine checks",
};

function three(id, n) {
  const [a, b, c] = LINES[id];
  return `<dl class="l4-three"><dt>What it shows</dt><dd>${esc(a)}</dd><dt>How to read it</dt><dd>${esc(b)}</dd>${
    ""}<dt>Warning sign</dt><dd>${esc(c.replace("{N}", n === undefined ? "N" : String(n)))}</dd></dl>`;
}

function more(html) {
  return html ? `<details class="l4-more"><summary>Notes, effects and formulas</summary>${html}</details>` : "";
}

// a panel: its reading-step title, the evidence tag, the three lines, the body, then the closed drawer
function panel(id, page, body, drawer = "", n) {
  return `<h2>${esc(TITLES[id])}</h2>${page ? tag(page) : ""}${three(id, n)}${body}${more(drawer)}`;
}

let PAGE = null;
let INDEX = [];

function strip(page) {
  const h = page.header;
  const s = h.seeds || {};
  const cal = h.calendar_source || {};
  return `<b>${esc(page.tier)}</b> · run <code>${esc(page.run_id)}</code> · pre-registration ${
    ""}<code title="${esc(h.prereg_sha256)}">${esc(String(h.prereg_sha256).slice(0, 8))}</code> · configuration ${
    ""}<code title="${esc(h.config_hash)}">${esc(String(h.config_hash).slice(0, 8))}</code> · calendar ${
    ""}<code title="${esc(cal.sha256 || "")}">${esc(String(cal.sha256 || "—").slice(0, 8))}</code> · seeds G0 ${esc(n0(s.g0))} and bootstrap ${
    ""}${esc(n0(s.bootstrap))} · MacroLab <code title="${esc(h.macrolab_commit)}">${esc(String(h.macrolab_commit).slice(0, 8))}</code>`;
}

function tag(page) {
  return `<p class="l4-tag">${esc(page.tier)} · ${esc(page.run_id)} · pre-registration ${
    ""}<span title="${esc(page.header.prereg_sha256)}">${esc(String(page.header.prereg_sha256).slice(0, 8))}</span> · configuration ${
    ""}<span title="${esc(page.header.config_hash)}">${esc(String(page.header.config_hash).slice(0, 8))}</span> · seeds ${
    ""}${esc(n0((page.header.seeds || {}).g0))}, ${esc(n0((page.header.seeds || {}).bootstrap))}</p>`;
}

function ivRow(label, x, extra = {}) {
  const iv = x.interval || {};
  return { label, value: x.D, lo: iv.lo, hi: iv.hi, tip: `${label}: D ${f4(x.D)} R, 90% interval [${f4(iv.lo)}, ${f4(iv.hi)}]`, ...extra };
}

function spansZero(iv) {
  return iv && iv.lo !== null && iv.hi !== null && iv.lo <= 0 && iv.hi >= 0;
}

// ------------------------------------------------------------------------------------------------ P0 to P6
function p0(page) {
  const g = page.gates.G0;
  if (!g) return panel("p0", page, `<p class="l4-read">This run did not run G0.</p>`);
  const pass = page.g0.pass;
  return panel("p0", page, `
    <table class="l4-table"><tr><th>Events</th><th>Weeks</th><th>D (R)</th><th>90% CR1 interval (R)</th><th>One-sided p</th><th>At 5%, unadjusted</th></tr>
    <tr><td class="num">${n0(g.n)}</td><td class="num">${n0(g.weeks)}</td><td class="num">${f4(g.D)}</td>
    <td class="num">[${f4(g.interval.lo)}, ${f4(g.interval.hi)}]</td><td class="num">${p4(g.p)}</td>
    <td class="${pass ? "pass" : "fail"}">${pass ? "passes" : "rejects"}</td></tr></table>
    ${S.intervalChart([ivRow("G0", g)], { title: "G0's D with its interval" })}`,
    `<p class="l4-cap">Interval: ${esc(TXT.ivLabel)}.</p><p class="l4-read">${link("5.1")}, ${link("12", "guide §12 step 1")}.</p>`);
}

function p1(page) {
  const h = page.holm;
  const rows = h.rows.map((r) => ({ label: lab(r.gate), p: r.p, step: r.step, rejected: r.rejected,
    after: !r.rejected && h.stopped_at !== r.gate && h.stopped_at !== null,
    tip: `${lab(r.gate)}: p ${p4(r.p)} against its step ${p4(r.step)}`, stepTip: `step ${p4(r.step)}` }));
  const t = h.rows.map((r) => `<tr><td>${esc(lab(r.gate))}</td><td class="num">${p4(r.p)}</td><td class="num">${p4(r.step)}</td>
    <td class="${r.rejected ? "pass" : ""}">${r.rejected ? "rejected after Holm" : esc(r.note || "not rejected")}</td></tr>`).join("");
  return panel("p1", page, `
    ${S.ladderChart(rows, { title: "Holm ladder" })}
    <table class="l4-table"><tr><th>Gate (by p)</th><th>p</th><th>Its step</th><th>After Holm</th></tr>${t}</table>`,
    `<p class="l4-cap">The axis is ${esc(TXT.pAxis)}, never the chance that an edge is real. Steps: 0.05 divided by the gates left, ${h.k} carried.</p><p class="l4-read">${link("7")}.</p>`);
}

function p2(page) {
  const fam = page.family;
  const rowsD = fam.map((g) => ivRow(lab(g), page.gates[g]));
  const g4 = page.gates.G4;
  const rowsE = fam.map((g) => ({ label: lab(g), value: page.gates[g].E, tip: `${lab(g)}: E ${f4(page.gates[g].E)} R` }));
  const eff = fam.map((g) => {
    const x = page.gates[g];
    const r1 = x.row1 && x.row1.figure !== undefined && x.row1.figure !== null ? ` (170b: ${f4(x.row1.figure)} R for ${lab(g)})` : "";
    const span = spansZero(x.interval) ? ` D's interval spans zero: ${TXT.dSpan}.` : "";
    return `<li>${esc(lab(g))}: ${esc(page.labels.row1)}${esc(r1)}; E beside the gate's synthetic b ${f4((x.b || {}).value)} R (guide row 1; ${esc(((x.b || {}).source) || "")}).${esc(span)}</li>`;
  }).join("");
  const g4html = g4 ? `<h3 class="l4-read">G4, the breakout contrast, outside the family</h3>
    ${S.intervalChart([ivRow("G4", g4, { muted: true })], { title: "G4's D" })}
    <p class="l4-effect">G4: D ${f4(g4.D)} R, unadjusted p ${p4(g4.p)}, E ${f4(g4.E)} R. ${esc(page.labels.row18)}.</p>` : "";
  return panel("p2", page, `
    <div class="l4-grid"><div><p class="l4-read"><b>D</b>, the edge over random (R), with its interval</p>
    ${S.intervalChart(rowsD, { title: "D per gate" })}</div>
    <div><p class="l4-read"><b>E</b>, the net expectancy (R), beside the +0.10R line</p>
    ${S.intervalChart(rowsE, { refs: [{ at: 0.1, label: "+0.10R" }], title: "E per gate" })}</div></div>
    ${g4html}`,
    `<p class="l4-cap">D's interval: ${esc(TXT.ivLabel)}.</p><ul class="l4-effect">${eff}</ul>
    <p class="l4-read">${link("4")}, ${link("8")}, ${link("15", "guide §15 rows 1 and 18")}.</p>`);
}

function gatePicker(id, gates, selected) {
  return `<select id="${id}" aria-label="Gate">${gates.map((g) => `<option value="${g}"${g === selected ? " selected" : ""}>${esc(lab(g))}</option>`).join("")}</select>`;
}

function p3(page) {
  const gates = Object.keys(page.gates).filter((g) => page.gates[g].hist);
  const sel = gates.includes("G1") ? "G1" : gates[0];
  return panel("p3", page, `
    <div class="l4-controls"><label>Gate ${gatePicker("p3-gate", gates, sel)}</label></div>
    <div id="p3-chart"></div>`, `
    ${formulaBlock({ tex: String.raw`p = \frac{1 + \#\{t^{\ast}_b \ge \hat t\}}{B + 1}`, where: [
      { tex: "p", meaning: "the one-sided bootstrap p-value: the share of the bootstrap's no-edge worlds at least this strong", unit: "dimensionless" },
      { tex: String.raw`\hat t`, meaning: "the real CR1 t-statistic of D, clustered by CME week", unit: "dimensionless" },
      { tex: String.raw`t^{\ast}_b`, meaning: "the t-statistic of bootstrap replicate b, the null imposed", unit: "dimensionless" },
      { tex: "B", meaning: "the number of bootstrap replicates, 9,999", unit: "a count" },
      { tex: "b", meaning: "one bootstrap replicate", unit: "an index" },
      { tex: "t_b", meaning: "replicate b's t-statistic, the same as the starred symbol above", unit: "dimensionless" }] })}
    <p class="l4-read">A3(3). ${link("6")}.</p>`);
}

function drawP3(page) {
  const g = $("p3-gate") ? $("p3-gate").value : null;
  if (!g || !$("p3-chart")) return;
  const h = page.gates[g].hist;
  $("p3-chart").innerHTML = `${S.barsChart(h, { marker: h.t_hat, markerLabel: `real t ${fmtNum(h.t_hat, 2)}`, shadeFrom: h.t_hat,
    xlabel: "bootstrap t*", title: `bootstrap t* for ${lab(g)}` })}<p class="l4-cap">${esc(lab(g))}: p = ${p4(h.p)}, B = 9,999.</p>`;
}

// P4 (brief h001-a15 item 3.5): G3's and G2 ∩ G3's 4 x 4 grids, the chosen v's row outlined, its plateau drawn
function vdTable(g, x) {
  const vs = ["20", "25", "30", "35"];
  const ds = ["0.05", "0.10", "0.15", "0.20"];
  const vals = vs.map((v) => ds.map((d) => (x.D[v] || {})[d]));
  const col = S.heatColours(vals);
  const rows = vs.map((v, i) => `<tr class="${String(x.chosen_v) === v ? "chosen" : ""}"><th>v = ${esc(v)}${String(x.chosen_v) === v ? " (chosen)" : ""}</th>${
    ds.map((d, k) => `<td class="num" style="background:${col[i][k].fill};color:${col[i][k].ink}">${f4(vals[i][k])}</td>`).join("")}</tr>`).join("");
  let row;
  if (x.chosen_row) {
    const pts = ds.map((k) => [Number(k), x.chosen_row[k], x.primary.conditions.some((c) => String(c.at) === k && c.ok)]);
    row = `<p class="l4-read">${esc(lab(g))} at the chosen v = ${esc(String(x.chosen_v))}: ${x.primary.ok ? "d = 0.10 qualifies" : esc(x.primary.reasons.join("; "))}</p>
      ${S.depthChart(pts, x.chosen_row["0.10"], { title: `D by depth for ${lab(g)} at v = ${x.chosen_v}` })}`;
  } else row = `<p class="l4-read">${esc(lab(g))}: no v qualifies, so no row is read.</p>`;
  return `<div><p class="l4-read"><b>${esc(lab(g))}</b>: D (R) by VIX threshold v (rows) and sweep depth d (columns)</p>
    <table class="l4-table l4-heat"><tr><th></th>${ds.map((d) => `<th>d = ${esc(d)}</th>`).join("")}</tr>${rows}</table>${row}</div>`;
}

function p4p(page) {
  const pl = page.plateau;
  const insample = page.segment === "in_sample" ? `<p class="l4-red">${esc(TXT.inSample)}</p>` : "";
  const drawer = `<p class="l4-read">${link("9", "guide §9 (the plateau check)")}; Amendment 15 item 7: G3 and G2 ∩ G3 are read at the chosen v.</p>`;
  if (!pl.depth_grid_logged) return panel("p4", page, `${insample}<p class="l4-read">${esc(pl.message)}</p>`, drawer);
  const vd = pl.vd_grid_logged ? Object.keys(pl.vd_grid || {}) : [];
  const charts = Object.entries(pl.gates).filter(([g]) => !vd.includes(g)).map(([g, x]) => {
    const pts = ["0.05", "0.10", "0.15", "0.20"].map((k) => [Number(k), x.D[k], x.primary.conditions.some((c) => String(c.at) === k && c.ok)]);
    return `<div><p class="l4-read">${esc(lab(g))}: ${x.primary.ok ? "d = 0.10 qualifies" : esc(x.primary.reasons.join("; "))}</p>
      ${S.depthChart(pts, x.D["0.10"], { title: `D by depth for ${lab(g)}` })}</div>`;
  }).join("");
  const maps = vd.map((g) => vdTable(g, pl.vd_grid[g])).join("");
  const v = pl.g3_v;
  const vt = Object.entries(v.D).map(([k, d]) => `<td class="num${String(v.chosen) === k ? " pass" : ""}">${f4(d)}</td>`).join("");
  const vrow = vd.length ? "" : `<table class="l4-table"><tr><th>G3's v</th>${Object.keys(v.D).map((k) => `<th>${esc(k)}</th>`).join("")}</tr><tr><td>D (R) at d = 0.10</td>${vt}</tr></table>`;
  return panel("p4", page, `${insample}<div class="l4-grid">${charts}</div>${maps ? `<div class="l4-grid">${maps}</div>` : ""}${vrow}
    <p class="l4-cap">${esc(v.note)}; chosen v: ${esc(n0(v.chosen))}.</p>`, drawer);
}

function p5(page) {
  const ev = page.events;
  if (!ev.available) return panel("p5", page, `<p class="l4-read">${esc(ev.message)}</p>`);
  const gates = Object.keys(ev.gates);
  const sel = gates.includes("G1") ? "G1" : gates[0];
  return panel("p5", page, `
    <div class="l4-controls"><label>Gate ${gatePicker("p5-gate", gates, sel)}</label></div><div id="p5-body"></div>`,
    `<p class="l4-cap">${esc(TXT.roots)}. No per-root p-values.</p>
    <p class="l4-read">The cumulative line's axis is cumulative d in R, not dollars. ${link("11")}.</p>`);
}

function drawP5(page) {
  const g = $("p5-gate") ? $("p5-gate").value : null;
  if (!g || !$("p5-body")) return;
  const x = page.events.gates[g];
  const roots = Object.entries(x.per_root);
  const dRows = roots.map(([r, v]) => ({ label: r, value: v.D, lo: (v.D_interval || {}).lo, hi: (v.D_interval || {}).hi, tip: `${r}: D ${f4(v.D)} R, ${v.n} events` }));
  const eRows = roots.map(([r, v]) => ({ label: r, value: v.E, lo: (v.E_interval || {}).lo, hi: (v.E_interval || {}).hi, tip: `${r}: E ${f4(v.E)} R` }));
  const blocks = x.blocks.map((b) => `<tr><td>${esc(b.block)}</td><td class="num">${n0(b.n)}</td><td class="num">${f4(b.D)}</td><td>${esc(b.note || "")}</td></tr>`).join("");
  $("p5-body").innerHTML = `<div class="l4-grid"><div><p class="l4-read">D per root (R), week-clustered 90% intervals</p>${S.intervalChart(dRows, { title: "D per root" })}</div>
    <div><p class="l4-read">E per root (R), week-clustered 90% intervals</p>${S.intervalChart(eRows, { refs: [{ at: 0.1, label: "+0.10R" }], title: "E per root" })}</div></div>
    <table class="l4-table"><tr><th>Block</th><th>Events</th><th>D (R)</th><th></th></tr>${blocks}</table>
    ${S.lineChart([{ label: `cumulative d, ${lab(g)}`, points: x.cumulative_d, cls: "e" }], { dates: true, ylabel: "cumulative d in R", xlabel: "CME week", title: "cumulative d by week" })}`;
}

function p6(page) {
  const rows = page.family.concat(page.gates.G4 ? ["G4"] : []).map((g) => {
    const x = page.gates[g];
    const always = g === "G5" ? " (G5: all three always shown together, register 13.35)" : "";
    return `<tr><td>${esc(lab(g))}${esc(always)}</td><td class="num">${p4(x.p)}</td><td class="num">${p4(x.p_two_week)}</td><td class="num">${p4(x.p_day)}</td>
      <td class="${x.fragile ? "fail" : ""}">${x.fragile ? "fragile" : ""}</td></tr>`;
  }).join("");
  return panel("p6", page, `
    <table class="l4-table"><tr><th>Gate</th><th>p, one-week clusters (primary)</th><th>p, two-week clusters</th><th>p, trading-day clusters</th><th></th></tr>${rows}</table>`,
    `<p class="l4-read">${link("6")}.</p>`);
}

// ------------------------------------------------------------------------------------------------ P7 to P9
function p7(page) {
  const ev = page.events;
  if (!ev.available) return panel("p7", page, `<p class="l4-read">${esc(ev.message)}</p>`);
  const gates = Object.keys(ev.gates);
  const sel = gates.includes("G1") ? "G1" : gates[0];
  return panel("p7", page, `
    <div class="l4-controls"><label>Gate ${gatePicker("p7-gate", gates, sel)}</label>
    <label>Event (ordered by d, 0 = the lowest) <input type="number" id="p7-index" min="0" step="1"></label>
    <span id="p7-which"></span></div><div class="l4-card-white" id="p7-body"></div>`,
    `<p class="l4-read">The default event is the median d. The pool is the next 25 eligible trigger closes after the entry on the same root (A7(1); ${link("14", "guide Lesson 1, why the pool looks forward only")}). ${link("3")}, ${link("4")}.</p>`,
    ev.gates[sel] ? ev.gates[sel].n : undefined);
}

async function drawP7(page, reset) {
  const g = $("p7-gate") ? $("p7-gate").value : null;
  if (!g || !$("p7-body")) return;
  const x = page.events.gates[g];
  const inp = $("p7-index");
  inp.max = String(x.n);
  if (reset || inp.value === "") inp.value = String(x.median_index);
  const key = x.order_by_d[Number(inp.value)];
  if (!key) { $("p7-body").innerHTML = `<p class="l4-read">No event at that place.</p>`; return; }
  $("p7-which").textContent = `${TXT.oneEvent.replace("{N}", String(x.n))}: number ${S.ordinal(Number(inp.value))} in the order`;
  const r = await (await fetch(`/api/lab4/event/${encodeURIComponent(page.run_id)}?key=${encodeURIComponent(key)}`)).json();
  if (!r.ok) { $("p7-body").innerHTML = `<p class="l4-read">${esc(r.message)}</p>`; return; }
  const e = r.event;
  const info = `<table class="l4-table"><tr><th>Root</th><th>Direction</th><th>Entry (New York)</th><th>Exit</th><th>R after costs</th><th>Pool mean m (R)</th><th>d (R)</th><th>Pool size</th></tr>
    <tr><td>${esc(e.root)}</td><td>${esc(e.direction)}</td><td>${esc(e.entry_time)}</td><td>${esc(e.exit_kind)} ${esc(e.exit_time)}</td>
    <td class="num">${f4(Number(e.r_net))}</td><td class="num">${f4(Number(e.m))}</td><td class="num">${f4(Number(e.d))}</td><td class="num">${esc(e.pool_n)}</td></tr></table>`;
  let bars = `<p class="l4-read">Bars held on LABORATORY only: the price file is not on this machine, so the pool alone is shown.</p>`;
  if (r.prices) {
    const p = r.prices.event;
    const lines = [{ at: Number(p.entry), label: "entry", cls: "entry" }, { at: Number(p.stop), label: "stop", cls: "stop" },
      { at: Number(p.target), label: "target", cls: "target" }].concat(p.level ? [{ at: Number(p.level), label: "level", cls: "level" }] : []);
    const marks = [["sweep", "sweep hour"], ["sweep_candle", "sweep candle"], ["reclaim", "reclaim"]].filter(([k]) => p[k])
      .map(([k, l]) => ({ at: p[k], label: l, cls: "" })).concat([{ at: e.entry_time, label: "trigger (entry)", cls: "s2" }]);
    bars = `<ul class="l4-legend"><li><span class="k up"></span>up bar (close above open)</li><li><span class="k down"></span>down bar</li>${
      ""}<li><span class="k level"></span>level</li><li><span class="k entry"></span>entry</li><li><span class="k stop"></span>stop</li>${
      ""}<li><span class="k target"></span>target</li><li><span class="k mark"></span>sweep, sweep candle, reclaim and trigger (labelled)</li></ul>
      ${S.candleChart(r.prices.bars2h, lines, marks, { title: "the event's 2-hour bars" })}
      <p class="l4-cap">${esc(p.contract)}, ${esc(p.window_start)} to ${esc(p.window_end)}: 2-hour bars (New York time); the window is the CME week (the session for G5).</p>`;
  }
  $("p7-body").innerHTML = `${info}${bars}<p class="l4-read"><b>25 comparison entries (the pool)</b>: one dot per entry at its time, its R after costs on hover; the event's result and the pool's mean as labelled lines.</p>
    ${S.poolChart(r.pool, Number(e.r_net), Number(e.m), { title: "25 comparison entries (the pool)" })}`;
}

function p8(page) {
  const ev = page.events;
  if (!ev.available) return panel("p8", page, `<p class="l4-read">${esc(ev.message)}</p>`);
  const gates = Object.keys(ev.gates);
  const sel = gates.includes("G1") ? "G1" : gates[0];
  return panel("p8", page, `
    <div class="l4-controls"><label>Gate ${gatePicker("p8-gate", gates, sel)}</label></div><div id="p8-body"></div>`,
    `<p class="l4-read">The +3/−1 shape comes from a bracket of three R up and one R down. ${link("4")}, ${link("6")}.</p>`);
}

function drawP8(page) {
  const g = $("p8-gate") ? $("p8-gate").value : null;
  if (!g || !$("p8-body")) return;
  const x = page.events.gates[g];
  $("p8-body").innerHTML = `<div class="l4-grid"><div>${S.barsChart(x.d_hist, { xlabel: "d (R)", title: `d for ${lab(g)}` })}</div>
    <div>${S.scatterChart(x.scatter, { xlabel: "the pool's mean m (R)", ylabel: "the event's R after costs", title: "R against m" })}</div></div>`;
}

function p9(page) {
  const L = page.layers;
  if (!L.available) return panel("p9", page, `<p class="l4-read">${esc(L.message)}</p>`);
  const gates = Object.keys(L.gates);
  const sel = gates.includes("G1") ? "G1" : gates[0];
  return panel("p9", page, `
    <div class="l4-controls"><label>Gate ${gatePicker("p9-gate", gates, sel)}</label>
    <label>Account <select id="p9-mode" aria-label="Mode"><option value="successor">successor period</option><option value="terminate">terminate</option><option value="no_barrier">no barrier</option></select></label></div>
    <div id="p9-body"></div>`,
    `<p class="l4-cap">Equity layer: ${esc(TXT.ride)}. No growth rate, no Sharpe ratio, no final-equity figure.</p>
    <p class="l4-read">Risk Policy v5.3 in its three modes (register 6.3). ${link("11")}.</p>`);
}

function drawP9(page) {
  const g = $("p9-gate") ? $("p9-gate").value : null;
  const mode = $("p9-mode") ? $("p9-mode").value : "successor";
  if (!g || !$("p9-body")) return;
  const x = page.layers.gates[g];
  let drift;
  if (!x.drift_read) drift = `<p class="l4-read">G0's drift layer: not read (guide row 20).</p>`;
  else {
    const rows = [];
    for (const [h, v] of Object.entries(x.drift)) {
      rows.push({ label: `${h} days: gap`, value: v.mean_g, lo: v.boot_lo, hi: v.boot_hi, tip: `mean gap ${f4(v.mean_g)} R, comparison mean ${f4(v.mean_m)} R` });
      if (v.baseline) rows.push({ label: `${h} days: no-edge baseline`, value: v.baseline.mean, lo: v.baseline.p05, hi: v.baseline.p95, muted: true, tip: `no-edge baseline over ${v.baseline.datasets} made-up datasets: mean ${f4(v.baseline.mean)}, 5th to 95th percentile` });
    }
    const t = Object.entries(x.drift).map(([h, v]) => `<tr><td>${esc(h)} trading days</td><td class="num">${f4(v.mean_g)}</td><td class="num">${f4(v.mean_m)}</td>
      <td class="num">${v.baseline ? f4(v.baseline.mean) : "—"}</td><td class="num">${n0(v.n)}</td></tr>`).join("");
    drift = `<p class="l4-read">Drift layer: the gap between the gate's forward move and the same-direction unconditional move (costs cancelling, guide row 19), with the no-edge baseline beneath each horizon.</p>
      ${S.intervalChart(rows, { title: "drift gap by horizon" })}
      <table class="l4-table"><tr><th>Horizon</th><th>Gap ḡ (R)</th><th>Comparison m̄ (R)</th><th>No-edge ḡ (R)</th><th>Events</th></tr>${t}</table>`;
  }
  const s = x.strike_line;
  const line = `<p class="l4-read">E = ${f4(s.E)} R; a successor-period account trading it hit strike 1 ${n0(s.strike1)} times and strike 2 ${n0(s.strike2)} times (no-edge baseline: ${fmtNum(s.baseline_strike1, 2)}, ${fmtNum(s.baseline_strike2, 2)}).</p>
    <p class="l4-read">The nine single-root books: strike 1 in ${n0(s.roots_strike1)} and strike 2 in ${n0(s.roots_strike2)} of ${n0(s.roots)} (no-edge share of books: ${fmtNum(s.baseline_roots_strike1_share, 3)} and ${fmtNum(s.baseline_roots_strike2_share, 3)}).</p>`;
  const paths = (x.paths || {})[mode] || {};
  const series = Object.entries(paths).filter(([b]) => b === "pooled" || mode === "successor")
    .map(([b, pts]) => ({ label: b, points: pts.map((p) => [p[0], p[1]]), cls: b === "pooled" ? "e" : "b" }));
  const marks = (x.marks || []).filter((m) => m.mode === mode && m.book === "pooled")
    .map((m) => ({ at: m.date, label: `${m.kind} ${m.date}`, cls: m.kind === "strike2" ? "s2" : m.kind.startsWith("half") ? "hc" : "" }));
  const band = page.layers.band.held ? (x.band || {})[mode] : null;
  const eq = series.length ? S.lineChart(series, { dates: true, ylabel: "account value (USD, nominal)", marks, band, title: "account paths" }) : `<p class="l4-read">No account series saved for this run.</p>`;
  const nb = mode === "no_barrier" ? `<p class="l4-cap">${esc(TXT.nominal)}.</p>` : "";
  $("p9-body").innerHTML = `${drift}${line}
    <p class="l4-read">Equity layer, ${esc(mode.replace("_", " "))}: the pooled book${mode === "successor" ? " (dark) and the nine single-root books (grey)" : ""}; strikes and half-cuts on the pooled book marked.</p>
    ${eq}${nb}${page.layers.band.held
    ? `<p class="l4-cap">Shaded: ${esc(TXT.baselineLabel)} (the pooled book, ${esc(mode.replace("_", " "))} mode; the light band holds 90% of ${esc(n0(page.layers.band.datasets))} made-up no-edge accounts, the dark band 50%; ${esc(page.layers.band.file)}).</p>`
    : `<p class="l4-cap">The band, "${esc(TXT.baselineLabel)}": ${esc(page.layers.band.message)}</p>`}`;
}

// ------------------------------------------------------------------------------------------------ P11 (brief h001-a15)
const SEGS = { in_sample: "In-sample 2010–2015", validation: "Validation 2016–2020", final: "Final 2021 onwards" };

function p11(page) {
  const T = page.tsmom || {};
  if (!T.available) return panel("p11", page, `<p class="l4-read">${esc(T.message || "This run did not log the trend-following layer.")}</p>`);
  const segs = ["in_sample", "validation", "final"].filter((s) => T.segments[s]).concat(Object.keys(T.segments).filter((s) => !SEGS[s]));
  const drawer = `<p class="l4-read">${esc(T.caption)}. Price basis: ${esc(T.price_basis)}. TSMOM starts ${esc(n0(T.start))}.</p>
    <p class="l4-read">Stated differences from Moskowitz, Ooi and Pedersen (2012), Amendment 15 item 2:</p>
    <ul class="l4-effect">${(T.differences || []).map((d) => `<li>${esc(d)}</li>`).join("")}</ul>
    <p class="l4-read">Known limits: ${esc((T.limits || []).join("; "))}.</p>
    <p class="l4-cap">The band: ${T.band.held ? `${esc(T.band.label)} (${esc(n0(T.band.datasets))} made-up datasets; ${esc(T.band.file)})` : esc(T.band.message)}</p>
    <p class="l4-read">Descriptive only (Amendment 15 item 6): no p-value, never deciding. ${link("11")}.</p>`;
  return panel("p11", page, `<p class="l4-cap">${esc(T.caption)}.</p>
    <div class="l4-controls"><label>Segment <select id="p11-seg" aria-label="Segment">${segs.map((s) => `<option value="${esc(s)}">${esc(SEGS[s] || s)}</option>`).join("")}</select></label></div>
    <div id="p11-body"></div>`, drawer);
}

function drawP11(page) {
  const T = page.tsmom || {};
  if (!T.available || !$("p11-seg")) return;
  const f = T.segments[$("p11-seg").value];
  if (f.too_few_months) { $("p11-body").innerHTML = `<p class="l4-read">Too few complete months in this segment.</p>`; return; }
  const gates = Object.keys(f.gates);
  const vals = f.years.map((y) => [(f.tsmom.years || {})[y]].concat(gates.map((g) => (f.gates[g].years || {})[y])));
  const col = S.heatColours(vals);
  const yt = f.years.map((y, i) => `<tr><th>${esc(y)}</th>${vals[i].map((v, k) => `<td class="num" style="background:${col[i][k].fill};color:${col[i][k].ink}">${v === undefined ? "—" : f4(v)}</td>`).join("")}</tr>`).join("");
  const year = `<p class="l4-read"><b>Year by year</b>, each series compounded over the year on the common scale (decimal; 10% annual volatility)</p>
    <table class="l4-table l4-heat"><tr><th>Year</th><th>TSMOM</th>${gates.map((g) => `<th>${esc(lab(g))}</th>`).join("")}</tr>${yt}</table>`;
  const rows = [];
  for (const g of gates) {
    const x = f.gates[g];
    const b = (x.band || {}).pearson;
    if (b) rows.push({ label: `${lab(g)}: band`, value: b.p50, lo: b.p05, hi: b.p95, muted: true, tip: `${T.band.label}: median ${f4(b.p50)}, 5th to 95th percentile ${f4(b.p05)} to ${f4(b.p95)}` });
    rows.push({ label: lab(g), value: x.pearson, tip: `${lab(g)}: Pearson ${f4(x.pearson)}, Spearman ${f4(x.spearman)}, ${x.n_months} months` });
  }
  const corr = `<p class="l4-read"><b>Correlation with TSMOM</b> (Pearson), ${n0(f.months)} months, ${esc(f.first)} to ${esc(f.last)}; ${esc(T.se_note)}</p>
    ${S.intervalChart(rows, { xlabel: "correlation", title: "correlation with TSMOM" })}
    <p class="l4-cap">Grey, behind each gate: ${T.band.held ? esc(T.band.label) : esc(T.band.message)}</p>`;
  const keys = ["third_0", "third_1", "third_2"];
  const groups = gates.map((g) => {
    const x = f.gates[g];
    const b = x.band || {};
    return { label: lab(g), thirds: (x.thirds || []).map((t, k) => ({ mean: t.mean, lo: t.lo, hi: t.hi,
      b05: (b[keys[k]] || {}).p05, b95: (b[keys[k]] || {}).p95,
      tip: `mean ${f4(t.mean)}, standard error ${p4(t.se)}, ${t.n} months` })) };
  });
  const thirds = `<p class="l4-read"><b>When trend following fails</b>: each gate's mean scaled month in TSMOM's worst, middle and best third of months, with standard-error whiskers and the band behind</p>
    ${S.thirdsChart(groups, { title: "the thirds" })}`;
  const dash = (x, fn) => (x === undefined || x === null ? "—" : fn(x));
  const st = [["TSMOM", f.tsmom]].concat(gates.map((g) => [lab(g), f.gates[g]])).map(([n, x]) => `<tr><td>${esc(n)}</td>${
    ""}<td class="num">${f4(x.sharpe)}</td><td class="num">${f4(x.skew)}</td><td class="num">${f4(x.worst_drawdown)}</td><td class="num">${p4(x.share_positive)}</td>${
    ""}<td class="num">${dash(x.hit_rate, p4)}</td><td class="num">${dash(x.payoff, p4)}</td><td class="num">${dash(x.E, f4)}</td></tr>`).join("");
  const summary = `<table class="l4-table"><tr><th>Series</th><th>Sharpe ratio</th><th>Skew</th><th>Worst drawdown (decimal)</th><th>Positive months (share)</th><th>Hit rate</th><th>Payoff ratio</th><th>E (R)</th></tr>${st}</table>`;
  const cc = f.construction_check;
  const ccl = `<p class="l4-cap">Construction check, the correlation with MacroLab's 12-futures TSMOM factor over the same months: ${
    typeof cc === "string" ? esc(cc) : `${f4((cc || {}).correlation)} over ${n0((cc || {}).months)} months`}.</p>`;
  $("p11-body").innerHTML = `${year}${corr}${thirds}${summary}${ccl}`;
}

// ------------------------------------------------------------------------------------------------ P10
async function p10() {
  const runs = INDEX.filter((r) => r.segment === "synthetic");
  const opts = runOptions(runs);
  $("p10").innerHTML = panel("p10", null, `
    <div class="l4-controls"><label>Run <select id="p10-run" aria-label="Synthetic run">${opts}</select></label><label>Gate <select id="p10-gate" aria-label="Gate"></select></label></div>
    <div id="p10-body"></div>`, `<p class="l4-read">D near zero where nothing was planted. The power curve shows how large an effect the data can detect. ${link("5.1")}, ${link("8")}.</p>`);
  const def = runs.find((r) => r.run_id.includes("170b-martingale")) || runs[0];
  if (def) $("p10-run").value = def.run_id;
  $("p10-run").addEventListener("change", () => drawP10(true));
  $("p10-gate").addEventListener("change", () => drawP10(false));
  await drawP10(true);
}

async function drawP10(resetGate) {
  const rid = $("p10-run").value;
  const r = await (await fetch(`/api/lab4/page/${encodeURIComponent(rid)}`)).json();
  if (!r.ok) { $("p10-body").innerHTML = `<p class="l4-message">${esc(r.message)}</p>`; return; }
  const pg = r.page;
  const sc = pg.synthetic_checks;
  const gates = Object.keys(sc.gates);
  if (resetGate) $("p10-gate").innerHTML = gates.map((g) => `<option value="${g}">${esc(lab(g))}</option>`).join("");
  const g = $("p10-gate").value || gates[0];
  const x = sc.gates[g];
  const sims = [];
  for (const it of INDEX.filter((i) => i.case.startsWith("cond_drift"))) {
    const q = await (await fetch(`/api/lab4/page/${encodeURIComponent(it.run_id)}`)).json();
    const v = q.ok && q.page.synthetic_checks.gates[g];
    if (v) sims.push([v.D_mean, v.reject_share, `${it.run_id}: recovered D ${f4(v.D_mean)} R, rejected in ${v.rejections} of ${v.datasets}`]);
  }
  const pc = (pg.power || {})[g];
  const power = pc && pc.points.length ? S.lineChart([{ label: "analytic power", points: pc.points.map((p) => [p.effect, p.power]), cls: "e" }],
    { xlabel: "effect D (R)", ylabel: "power", points: sims, title: "power curve" }) : "";
  const failed = sc.checks ? sc.checks.summary.filter((c) => !c.pass) : [];
  const passed = sc.checks ? sc.checks.summary.filter((c) => c.pass) : [];
  const failRows = failed.map((c) => `<tr><td>${esc(c.check.replaceAll("G2nG3", "G2 ∩ G3"))}</td><td class="fail">fail${/G4/.test(c.check) ? " (register 13.35, guide row 18)" : ""}</td></tr>`).join("");
  const checks = sc.checks ? sc.checks.summary.map((c) => `<tr><td>${esc(c.check.replaceAll("G2nG3", "G2 ∩ G3"))}</td><td class="${c.pass ? "pass" : "fail"}">${c.pass ? "pass" : "fail"}${!c.pass && /G4/.test(c.check) ? " (register 13.35, guide row 18)" : ""}</td></tr>`).join("") : "";
  const b = Object.entries(x.b_by_root || {}).map(([k, v]) => `<tr><td>${esc(k)}</td><td class="num">${f4(v)}</td></tr>`).join("");
  $("p10-body").innerHTML = `<p class="l4-strip"><b>Synthetic (harness check)</b> · run <code>${esc(rid)}</code> · ${esc(pg.case)} · ${n0(sc.M)} datasets</p>
    <div class="l4-grid"><div>${S.barsChart(x.p_hist, { xlabel: "p (20 bins)", band: null, title: "p-value histogram" })}
    <p class="l4-cap">Rejections at 5%: ${n0(x.rejections)} of ${n0(x.datasets)}; exact equal-tailed 99% binomial band [${x.band[0]}, ${x.band[1]}]: ${x.band_pass ? "inside" : "outside"}. KS p ${p4(x.ks_p)}.</p></div>
    <div>${S.scatterChart(x.qq, { xlabel: "uniform quantile", ylabel: "p", square: true, title: "Q-Q against uniform" })}</div></div>
    <p class="l4-read">Familywise (Holm across the family): ${n0(sc.holm_familywise.count)} of ${n0(sc.holm_familywise.of)} datasets rejected some gate; limit ${n0(sc.holm_familywise.limit)}. Mean design effect (standard-error ratio) ${fmtNum(x.design_effect_mean, 3)}; mean D ${f4(x.D_mean)} R.</p>
    ${power}<p class="l4-cap">Power curve: ${esc(pc ? pc.label : "")}, prereg 7's formula with this run's event count and design effect; dots: the planted-drift runs' recovered D and share rejected.</p>
    ${b ? `<table class="l4-table"><tr><th>Root</th><th>b (R): hourly minus minute result</th></tr>${b}</table>` : ""}
    ${checks ? `<p class="l4-read">Checks recorded in ${esc(sc.checks.file)}: ${passed.length} pass, ${failed.length} fail.</p>
      ${failRows ? `<table class="l4-table"><tr><th>Failed check</th><th></th></tr>${failRows}</table>` : ""}
      <details class="l4-all"><summary>Every check (${sc.checks.summary.length})</summary><table class="l4-table"><tr><th>Check</th><th></th></tr>${checks}</table></details>` : `<p class="l4-read">No checks file names this run.</p>`}`;
}

// ------------------------------------------------------------------------------------------------ the page
function showTab(which) {
  for (const b of document.querySelectorAll(".l4-tabs button")) b.setAttribute("aria-pressed", String(b.dataset.tab === which));
  $("l4-segment").hidden = which !== "segment";
  $("l4-checks").hidden = which !== "checks";
}

async function loadRun(rid) {
  const r = await (await fetch(`/api/lab4/page/${encodeURIComponent(rid)}`)).json();
  if (!r.ok) {
    $("l4-message").hidden = false;
    $("l4-message").textContent = r.message;
    $("l4-segment").hidden = true;
    return;
  }
  $("l4-message").hidden = true;
  PAGE = r.page;
  const pg = PAGE;
  $("l4-strip").innerHTML = strip(pg);
  $("l4-run-note").textContent = pg.datasets === 1 ? "" : ` ${pg.datasets} made-up datasets; P0 to P9 show dataset ${pg.dataset_shown}${pg.events.available ? ", the dataset with event files" : ""}.`;
  const g0 = pg.g0;
  let g0s = "";
  if (g0.gate && !g0.pass) {
    const rule = g0.rule || {};
    if (pg.segment === "synthetic") g0s = `<p class="l4-red">${esc(TXT.g0Synthetic)}</p>`;
    else if (rule.label === "audit_release") g0s = `<p class="l4-red">${esc(TXT.g0Released.replace("{id}", rule.audit || "—"))}</p>`;
    else {
      $("l4-g0-strip").innerHTML = `<p class="l4-red">${esc(TXT.g0Halt)}</p>`;
      for (const id of ["p1", "p2", "p3", "p4", "p5", "p6", "p7", "p8", "p9", "p11"]) $(id).innerHTML = "";
      $("p0").innerHTML = p0(pg);
      return;
    }
  }
  $("l4-g0-strip").innerHTML = g0s;
  $("p0").innerHTML = p0(pg);
  $("p1").innerHTML = p1(pg);
  $("p2").innerHTML = p2(pg);
  $("p3").innerHTML = p3(pg);
  $("p4").innerHTML = p4p(pg);
  $("p5").innerHTML = p5(pg);
  $("p6").innerHTML = p6(pg);
  $("p7").innerHTML = p7(pg);
  $("p8").innerHTML = p8(pg);
  $("p9").innerHTML = p9(pg);
  $("p11").innerHTML = p11(pg);
  drawP3(pg); drawP5(pg); drawP8(pg); drawP9(pg); drawP11(pg);
  await drawP7(pg, true);
  for (const [id, fn] of [["p3-gate", () => drawP3(PAGE)], ["p5-gate", () => drawP5(PAGE)], ["p8-gate", () => drawP8(PAGE)],
    ["p9-gate", () => drawP9(PAGE)], ["p9-mode", () => drawP9(PAGE)], ["p7-gate", () => drawP7(PAGE, true)], ["p7-index", () => drawP7(PAGE, false)], ["p11-seg", () => drawP11(PAGE)]]) {
    if ($(id)) $(id).addEventListener("change", fn);
  }
}

// brief h001-a15 item 6.2: the readable names, grouped; the run id on hover and in the evidence strip
const GROUPS = ["Real data", "Machine checks: no-edge markets", "Machine checks: planted edge", "Reproduction and cloud parity",
  "Page specimen", "Unnamed"];

function runOptions(items, pick) {
  return GROUPS.map((g) => {
    const xs = items.filter((r) => (r.group || "Unnamed") === g);
    if (!xs.length) return "";
    return `<optgroup label="${esc(g)}">${xs.map((r) => `<option value="${esc(r.run_id)}" title="${esc(r.audited ? `audited: ${r.audited} · ${r.run_id}` : r.run_id)}"${r.run_id === pick ? " selected" : ""}>${esc(r.name || r.run_id)}</option>`).join("")}</optgroup>`;
  }).join("");
}

async function main() {
  startTypesetting(document.body);
  INDEX = (await (await fetch("/api/lab4/pages")).json()).pages || [];
  // chapter 1.2: a tab for each segment some run has logged; P10's synthetic checks on their own tab
  const segs = [...new Set(INDEX.map((r) => r.segment))];
  $("l4-tabs").innerHTML = `${segs.map((s) => `<button type="button" data-tab="segment" data-segment="${esc(s)}">${esc(s === "synthetic" ? "Synthetic (harness check)" : s)}</button>`).join("")}${
    ""}<button type="button" data-tab="checks">Machine checks</button>`;
  for (const b of document.querySelectorAll(".l4-tabs button")) b.addEventListener("click", () => showTab(b.dataset.tab));
  const withEvents = INDEX.filter((r) => r.events);
  const want = new URLSearchParams(location.search).get("run");
  const pick = (INDEX.find((r) => r.run_id === want) || withEvents.find(() => true) || INDEX.find(() => true) || {}).run_id;
  $("l4-run").innerHTML = runOptions(INDEX, pick);
  $("l4-run").addEventListener("change", () => {
    const u = new URL(location.href);
    u.searchParams.set("run", $("l4-run").value);
    history.replaceState(null, "", u);
    loadRun($("l4-run").value);
  });
  showTab("segment");
  if (pick) await loadRun(pick);
  else { $("l4-message").hidden = false; $("l4-message").textContent = "No page-data file yet: run `python -m macrolab.lab4 page-data <run id>`."; }
  await p10();
}

main().catch((e) => {          // a failure is shown, never left silent
  $("l4-message").hidden = false;
  $("l4-message").textContent = `The page could not finish drawing: ${e && e.message ? e.message : e}`;
  console.error(e);
});
