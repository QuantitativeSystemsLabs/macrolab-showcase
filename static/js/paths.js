// Decision 205: Lab 5, the path simulator's page. Reads only MacroLab's own local API (/api/paths/...). Nothing is
// stored: the settings live in the address, and a simulation is recomputed from them.
import { startTypesetting, texDisplay } from "./math.js";
import { createPicker } from "./picker.js";
import { DEFAULTS, queryFrom, stateFrom, stateProblem, fanShapes, histBars, probRows, medianRows, pct, num } from
  "./paths_core.js";

const $ = (id) => document.getElementById(id);
const FIELD_IDS = { mu: "pa-mu", sigma: "pa-sigma", freq: "pa-freq", tails: "pa-tails", nu: "pa-nu", block: "pa-block",
  rf: "pa-rf", leverage: "pa-leverage", paths: "pa-paths", years: "pa-years", start: "pa-start", dd: "pa-dd",
  ruin: "pa-ruin", seed: "pa-seed" };

let catalog = [];
let st = stateFrom(location.search);
let seq = 0;

function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") n.className = v; else if (k === "text") n.textContent = v; else n.setAttribute(k, v);
  }
  for (const k of kids) if (k != null) n.append(k);
  return n;
}

function svg(tag, attrs) {
  return `<${tag} ${Object.entries(attrs).map(([k, v]) => `${k}="${v}"`).join(" ")}/>`;
}

const nameOf = (k) => (catalog.find((c) => c.key === k) || { name: k }).name;

function syncControls() {
  for (const r of document.querySelectorAll('input[name="pa-source"]')) r.checked = r.value === (st.source === "stated" ? "stated" : "series");
  $("pa-series-box").hidden = st.source === "stated";
  $("pa-stated-box").hidden = st.source !== "stated";
  for (const [k, id] of Object.entries(FIELD_IDS)) $(id).value = st[k] ?? "";
  $("pa-nu-wrap").hidden = st.tails !== "t";
  $("pa-chosen").textContent = st.key ? `${nameOf(st.key)} (${st.key})` : "none";
}

// 210(1): the source is chosen with the shared picker (single choice); the page keeps st.key.
let picker = null;
function renderList() {
  if (picker) picker.render();
}

function readControls() {
  for (const [k, id] of Object.entries(FIELD_IDS)) st[k] = $(id).value;
}

function drawFan(res) {
  const s = fanShapes(res.fan, 640, 260);
  const parts = [svg("polygon", { class: "outer", points: s.outer }), svg("polygon", { class: "inner", points: s.inner })];
  for (const sp of res.samples) parts.push(svg("polyline", { class: "sample", points: s.sample(sp) }));
  parts.push(svg("polyline", { class: "median", points: s.median }));
  const y0 = s.y(res.settings.start).toFixed(1);
  parts.push(svg("line", { class: "start", x1: 6, x2: 634, y1: y0, y2: y0 }));
  $("pa-fan").innerHTML = parts.join("");
  $("pa-fan-axis").textContent = `the account from ${num(s.lo, 1)} (bottom) to ${num(s.hi, 1)} (top) over ` +
    `${num(res.settings.periods / res.settings.periods_per_year, 1)} years; dashed: the start (${num(res.settings.start, 0)}).`;
}

function drawHist(id, hist, fmt) {
  const h = histBars(hist, 320, 160);
  const parts = h.bars.map((b) => svg("rect", { class: "bar", x: b.x.toFixed(1), y: b.y.toFixed(1), width: b.w.toFixed(1),
    height: b.h.toFixed(1) }));
  for (const [k, x] of Object.entries(h.marks)) {
    parts.push(svg("line", { class: `mark${k === "median" ? " mid" : ""}`, x1: x.toFixed(1), x2: x.toFixed(1), y1: 6, y2: 154 }));
  }
  $(id).classList.add("pa-hist");
  $(id).innerHTML = parts.join("");
  $(`${id}-cap`).textContent = `Median ${fmt(hist.median)}; 5th percentile ${fmt(hist.p5)}; 95th percentile ` +
    `${fmt(hist.p95)} (the marked lines).`;
}

function render(res) {
  $("pa-results").hidden = false;
  const s = res.settings;
  const src = res.source.stated
    ? `a stated distribution: ${pct(res.source.mu, 1)} a year excess mean, ${pct(res.source.sigma, 1)} volatility, ` +
      `${res.source.tails === "t" ? `Student-t tails with ${num(res.source.nu, 1)} degrees of freedom` : "Normal tails"}`
    : `${res.source.name} (${res.source.key}), ${res.source.rows.toLocaleString("en-US")} ${s.frequency} rows from ` +
      `${res.source.first} to ${res.source.last}, resampled in blocks of mean length ${num(s.block, 0)}`;
  $("pa-basis").textContent = `${s.paths.toLocaleString("en-US")} paths of ${s.periods.toLocaleString("en-US")} ` +
    `${s.frequency} periods from ${src}; T-bill ${pct(s.rf_annual, 2)} a year added back; leverage ${num(s.leverage, 2)}; ` +
    `seed ${s.seed}.`;
  $("pa-warnings").replaceChildren(...res.warnings.map((w) => el("p", { class: "pa-warn", text: w })));
  drawFan(res);
  drawHist("pa-hist-terminal", res.terminal, (v) => num(v, 1));
  drawHist("pa-hist-maxdd", res.maxdd, (v) => pct(v, 1));
  $("pa-probs").querySelector("tbody").replaceChildren(...probRows(res).map((r) =>
    el("tr", {}, el("td", { text: r[0] }), ...r.slice(1).map((v) => el("td", { class: "num", text: v })))));
  $("pa-medians").querySelector("tbody").replaceChildren(...medianRows(res).map((r) =>
    el("tr", {}, el("td", { text: r[0] }), el("td", { class: "num", text: r[1] }), el("td", { class: "num", text: r[2] }))));
  const h = res.source.history;
  $("pa-history-note").textContent = h ? `The history's figures are the series' own total returns as they happened ` +
    `(${num(h.years, 1)} years, leverage 1, the T-bill of the time).` : "A stated distribution has no history.";
  $("pa-notes").replaceChildren(...[...res.notes,
    "Each path is resampled independently with the seed; the same settings and seed give the same paths.",
    "The probabilities' standard errors are the Monte Carlo error of the estimate, not a statement about the future."]
    .map((t) => el("p", { class: "fx-note fx-prose", text: t })));
}

async function run() {
  readControls();
  const why = stateProblem(st);
  $("pa-error").hidden = !why; $("pa-error").textContent = why;
  if (why) return;
  const q = queryFrom(st);
  history.replaceState(null, "", q ? `?${q}` : location.pathname);
  const mine = ++seq;
  $("pa-msg").textContent = "simulating…";
  try {
    const r = await fetch(`/api/paths/simulate?${q}`);
    const j = await r.json().catch(() => ({}));
    if (mine !== seq) return;
    if (!r.ok) throw new Error(j.detail || `the server answered ${r.status}`);
    $("pa-msg").textContent = "";
    render(j);
  } catch (err) {
    if (mine !== seq) return;
    $("pa-msg").textContent = ""; $("pa-error").hidden = false; $("pa-error").textContent = err.message;
  }
}

function bind() {
  for (const r of document.querySelectorAll('input[name="pa-source"]')) {
    r.addEventListener("change", () => { readControls(); st.source = r.value; syncControls(); });
  }
  $("pa-tails").addEventListener("change", () => { st.tails = $("pa-tails").value; $("pa-nu-wrap").hidden = st.tails !== "t"; });
  $("pa-run").addEventListener("click", run);
}

async function init() {
  startTypesetting();
  for (const n of document.querySelectorAll(".pf-tex[data-tex]")) n.innerHTML = texDisplay(n.dataset.tex);
  const j = await (await fetch("/api/paths/sources")).json();
  catalog = j.sources;
  if (st.rf === "") st.rf = (j.defaults.rf_annual * 100).toFixed(2);
  DEFAULTS.rf = st.rf;                                       // the default rate is not written into the address
  picker = createPicker($("pa-picker"), { mode: "single", label: "Search the series to simulate",
    items: catalog.map((c) => ({ key: c.key, name: `${c.name} (${c.frequency})` })),
    get: () => (st.key ? [st.key] : []), set: (keys) => { st.key = keys[0] || ""; syncControls(); } });
  bind(); syncControls(); renderList();
  if (st.key || st.source === "stated" && new URLSearchParams(location.search).toString()) run();
}

if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
