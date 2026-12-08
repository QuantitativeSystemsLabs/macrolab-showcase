// Decision 203: the Portfolio Construction Lab's page. Reads only MacroLab's own local API (/api/portfolio/...).
import { startTypesetting, texDisplay } from "./math.js";
import { createPicker } from "./picker.js";
import { twoStep } from "./import_core.js";
import { SOURCE_LABELS, simulateHref, configFrom, stateProblem, summaryRows, growth, drawdowns, polyline, signedBands, weightsCard, trialRows, topWeights, topContributions, inputsStartingAfter,
  PALETTE } from "./portfolio_core.js";

const $ = (id) => document.getElementById(id);
const KEY = "macrolab.portfolio";

function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") n.className = v; else if (k === "text") n.textContent = v; else n.setAttribute(k, v);
  }
  for (const k of kids) if (k != null) n.append(k);
  return n;
}

let catalog = [];
let defaults = {};
let st = { study: "", inputs: [], weights: {}, rule: "equal", rebalance: "monthly", cost_bp: 5, gross: 1,
  lookback_rows: "", lookback_from: "", lookback_to: "", holdout_from: "", holdout_to: "" };
try { st = { ...st, ...(JSON.parse(localStorage.getItem(KEY) || "{}") || {}) }; } catch { /* defaults */ }
let last = null;
const arm = { reveal: { armedAt: null }, save: { armedAt: null } };

function save() {
  try { localStorage.setItem(KEY, JSON.stringify(st)); } catch { /* this visit only */ }
}

async function call(path, body) {
  const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body) } : {});
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || `the server answered ${r.status}`);
  return j;
}

const nameOf = (k) => (catalog.find((c) => c.key === k) || { name: k }).name;
const studyBody = () => ({ study_name: st.study || defaults.study || "Untitled study" });

// 210(1): the inputs are chosen with the shared picker; the page keeps its own selection (st.inputs).
let picker = null;
let maxInputs = 1000;
function renderList() {
  if (picker) picker.render();
}

function renderChosen() {
  $("pf-count").textContent = String(st.inputs.length);
  const body = $("pf-chosen").querySelector("tbody");
  body.replaceChildren(...st.inputs.map((k) => {
    const c = catalog.find((x) => x.key === k) || {};
    const w = el("input", { type: "number", step: "any", "data-k": k, value: String(st.weights[k] ?? ""), "aria-label": `Weight of ${k}` });
    if (st.rule !== "fixed") w.disabled = true;
    return el("tr", { "data-k": k }, el("td", { text: c.name || k }), el("td", { text: SOURCE_LABELS[c.source] || "" }),
      el("td", { class: "num" }, w), el("td", {}, el("button", { type: "button", class: "pin-btn pf-remove", "data-k": k, text: "remove" })));
  }));
}

function syncControls() {
  $("pf-study").value = st.study;
  $("pf-rule").value = st.rule; $("pf-rebalance").value = st.rebalance;
  $("pf-cost").value = String(st.cost_bp); $("pf-gross").value = String(st.gross); $("pf-lb").value = String(st.lookback_rows || "");
  $("pf-lb-wrap").hidden = st.rule !== "invvol";
  $("pf-tsmom-wrap").hidden = st.rule !== "tsmom";
  for (const [id, k] of [["pf-tk", "tsmom_k"], ["pf-tv", "tsmom_vol"], ["pf-tc", "tsmom_com"], ["pf-tw", "tsmom_warmup"],
    ["pf-tcap", "tsmom_cap"]]) $(id).value = st[k] ?? "";
  $("pf-gross-wrap").hidden = st.rule === "fixed";
  for (const [id, k] of [["pf-lf", "lookback_from"], ["pf-lt", "lookback_to"], ["pf-hf", "holdout_from"], ["pf-ht", "holdout_to"]]) $(id).value = st[k] || "";
  $("pf-holdout-status").textContent = st.holdout_from && st.holdout_to ? `${st.holdout_from} to ${st.holdout_to}, hidden until revealed` : "no holdout chosen";
  renderChosen();
}

function svgEls(svg, parts) {
  svg.innerHTML = parts.join("");
}

/** 208(1): the weights chart's hover card: the date's signed weights, then gross and net. */
let showAll = { weights: false, contrib: false };

function weightsHover(j, view) {
  const svg = $("pf-weights");
  const card = $("pf-weights-card");
  const names = view.names;
  const dates = j.weight_dates || j.dates;
  const W = view.weights;
  const n = (W || []).length;
  svg.onmousemove = (ev) => {
    if (n < 2) return;
    const box = svg.getBoundingClientRect();
    const xv = ((ev.clientX - box.left) / box.width) * 520;
    const i = Math.max(0, Math.min(n - 1, Math.round(((xv - 4) / 512) * (n - 1))));
    const c = weightsCard(dates, W, i, names);
    card.replaceChildren(el("div", { class: "pf-card-head", text: c.date }),
      el("table", {}, el("tbody", {}, ...c.rows.map(([a, b]) => el("tr", {}, el("th", { scope: "row", text: a }), el("td", { class: "num", text: b }))))));
    card.hidden = false;
    const left = ev.clientX - box.left + 14;
    card.style.left = `${Math.min(left, box.width - card.offsetWidth - 4)}px`;
    card.style.top = `${Math.max(0, ev.clientY - box.top - 10)}px`;
  };
  svg.onmouseleave = () => { card.hidden = true; };
}

function renderResults(j) {
  last = j;
  $("pf-results").hidden = false;
  $("pf-basis").textContent = `${j.frequency === "monthly" ? "Monthly" : "Daily"} returns on the inputs' common dates ` +
    `(${j.range.first} to ${j.range.last}; ${j.dropped_dates} dates dropped because an input had no value; nothing filled). ` +
    `Lookback ${j.lookback.from} to ${j.lookback.to}` + (j.holdout ? `; holdout ${j.holdout.from} to ${j.holdout.to} (hidden).` : ".");
  const body = $("pf-summary").querySelector("tbody");
  body.replaceChildren(...summaryRows(j.summary, j.deflated).map(([a, b]) => el("tr", {}, el("th", { scope: "row", text: a }), el("td", { class: "num", text: b }))));
  $("pf-dsr-sentence").textContent = j.deflated ? j.deflated.sentence : "";
  const wealth = growth(j.returns);
  const dd = drawdowns(wealth);
  svgEls($("pf-growth"), [`<polyline fill="none" stroke="#844C4C" stroke-width="1.6" points="${polyline(wealth, 520, 150)}"/>`,
    `<g transform="translate(0,150)"><polyline fill="none" stroke="#C2410C" stroke-width="1" points="${polyline(dd, 520, 70, 4, Math.min(...dd), 0)}"/></g>`]);
  renderWeights(j);
  renderScaleNotes(j);
  renderContrib(j);
  renderCorr(j);
  $("pf-notes").replaceChildren(...[j.convention, ...(j.notes || []), ...(j.weights_sampled ? [j.weights_sampled] : []),
    "Statistics follow build spec Section 5: annualised by × 252 (daily) or × 12 (monthly), Sharpe on excess returns over the 3-month T-bill.",
    "The deflated and probabilistic Sharpe ratios use the per-period Sharpe ratio, never the annualised one."].map((t) => el("p", { class: "fx-note fx-prose", text: t })));
  renderTail(j);
}

/** 210(3): the weights chart: every input at 30 or fewer; above that the 25 largest with the rest folded, "Show all". */
function renderWeights(j) {
  const view = topWeights(j, j.config.inputs.map(nameOf), showAll.weights);
  const sb = signedBands(view.weights, 520, 160);
  svgEls($("pf-weights"), [...sb.bands.map((b) => `<polygon class="pf-band pf-${b.side}" data-k="${b.k}" fill="${PALETTE[b.k % PALETTE.length]}" ` +
      `fill-opacity="${b.side === "short" ? 0.55 : 0.75}" points="${b.pts}"/>`),
    ...(sb.zero === null ? [] : [`<line class="pf-zero" x1="4" x2="516" y1="${sb.zero.toFixed(1)}" y2="${sb.zero.toFixed(1)}" stroke="#1A1816" stroke-width="1"/>`,
      `<text class="pf-zero-label" x="8" y="${(sb.zero - 3).toFixed(1)}" font-size="10" fill="#1A1816" stroke="#fff" stroke-width="3" paint-order="stroke">0 (longs above, shorts below)</text>`])]);
  weightsHover(j, view);
  $("pf-weights-key").replaceChildren(...view.keys.map((k, i) => el("span", { class: "pf-key" },
    el("span", { style: `display:inline-block;width:10px;height:10px;background:${PALETTE[i % PALETTE.length]};margin:0 4px 0 10px` }), view.names[i])));
  showAllButton("pf-weights-all", view.folded > 0 || showAll.weights, showAll.weights,
    `Show all ${j.config.inputs.length} inputs`, () => { showAll.weights = !showAll.weights; renderWeights(j); });
}

function showAllButton(id, needed, on, text, fn) {
  const b = $(id);
  b.hidden = !needed;
  b.textContent = on ? "Show the 25 largest" : text;
  b.onclick = fn;
}

/** 210(3): the youngest input (it sets the first common date) and "Drop inputs starting after …". */
function renderScaleNotes(j) {
  const y = j.youngest || [];
  const line = $("pf-youngest");
  line.hidden = !y.length;
  if (!y.length) return;
  $("pf-youngest-text").textContent = `The first common date is ${j.range.first}: ${y.map((x) => x.sentence).join("; ")}.`;
}

function renderContrib(j) {
  const view = topContributions(j.contributions, j.weight_order, showAll.contrib);
  const cb = $("pf-contrib").querySelector("tbody");
  cb.replaceChildren(...view.rows.map((c) => el("tr", {}, el("td", { text: nameOf(c.key) }),
    el("td", { class: "num", text: (c.weight_avg * 100).toFixed(1) + "%" }),
    el("td", { class: "num", text: (c.return_contribution * 100).toFixed(2) + "%" }),
    el("td", { class: "num", text: (c.risk_share * 100).toFixed(1) + "%" }),
    el("td", { class: "num", text: j.max_abs_weight ? j.max_abs_weight[c.key].toFixed(2) : "—" }))));
  showAllButton("pf-contrib-all", view.hidden > 0 || showAll.contrib, showAll.contrib,
    `Show all ${(j.contributions || []).length} inputs`, () => { showAll.contrib = !showAll.contrib; renderContrib(j); });
}

/** 210(3): the full table up to 30 inputs; above that the average pairwise correlation, its distribution and the 10
 *  most and least correlated pairs. */
function renderCorr(j) {
  const c = j.correlations;
  const f2 = (v) => (v == null ? "—" : v.toFixed(2).replace("-", "−"));
  if (c.values) {
    const ks = c.keys;
    $("pf-corr").replaceChildren(el("thead", {}, el("tr", {}, el("th"), ...ks.map((k) => el("th", { class: "num", text: k })))),
      el("tbody", {}, ...ks.map((k, i) => el("tr", {}, el("th", { scope: "row", text: k }),
        ...c.values[i].map((v) => el("td", { class: "num", text: f2(v) }))))));
    $("pf-corr-summary").hidden = true;
    return;
  }
  const s = c.summary;
  $("pf-corr").replaceChildren();
  const q = s.quantiles;
  const pair = (x) => el("tr", {}, el("td", { text: `${nameOf(x.a)} · ${nameOf(x.b)}` }), el("td", { class: "num", text: f2(x.rho) }));
  const maxc = Math.max(1, ...s.histogram.counts);
  const bars = s.histogram.counts.map((n, i) => `<rect x="${4 + i * 25.6}" y="${76 - (n / maxc) * 70}" width="23" height="${(n / maxc) * 70}" fill="#0B3D91" fill-opacity="0.7"/>`).join("");
  $("pf-corr-summary").hidden = false;
  $("pf-corr-summary").replaceChildren(
    el("p", { class: "caption", text: `${s.inputs} inputs, ${s.pairs} pairs: average pairwise correlation ${f2(s.mean)}; ` +
      `5th percentile ${f2(q.p5)}, quartiles ${f2(q.p25)} and ${f2(q.p75)}, median ${f2(q.median)}, 95th percentile ${f2(q.p95)}.` }),
    (() => { const d = el("div"); d.innerHTML = `<svg class="pf-chart pf-corr-hist" viewBox="0 0 520 92" role="img" aria-label="Distribution of the pairwise correlations, from −1 to +1">${bars}<line x1="4" x2="516" y1="76" y2="76" stroke="#4A443F"/><text x="4" y="90" font-size="10" fill="#4A443F">−1</text><text x="256" y="90" font-size="10" fill="#4A443F">0</text><text x="505" y="90" font-size="10" fill="#4A443F">+1</text></svg>`; return d; })(),
    el("div", { class: "pf-cols" },
      el("div", {}, el("h4", { class: "pf-h3", text: "The 10 most correlated pairs" }), el("table", { class: "pf-table no-gloss" }, el("tbody", {}, ...s.most.map(pair)))),
      el("div", {}, el("h4", { class: "pf-h3", text: "The 10 least correlated pairs" }), el("table", { class: "pf-table no-gloss" }, el("tbody", {}, ...s.least.map(pair))))));
}

function renderTail(j) {
  $("pf-study-line").textContent = `Study: ${j.study.name} · ${j.study.trials} trial${j.study.trials === 1 ? "" : "s"} · ` +
    `${j.trials_all_studies} across all studies on this machine` + (j.new_trial ? " · this configuration is a new trial" : " · already tried: no trial added");
  $("pf-reveal-warning").hidden = !j.reveal_warning;
  $("pf-reveal-warning").textContent = j.reveal_warning || "";
  loadTrials(j.study.id);
}

async function loadTrials(id) {
  try {
    const s = await call(`/api/portfolio/study?id=${encodeURIComponent(id)}`);
    $("pf-trials-table").querySelector("tbody").replaceChildren(...trialRows(s.trials).map((r) =>
      el("tr", { "data-hash": r.key }, ...r.cells.map((c, i) => el("td", { class: i === 6 ? "num" : "", text: c })))));
    $("pf-trials-line").textContent = `${s.name}: ${s.trials.length} trial${s.trials.length === 1 ? "" : "s"}, ` +
      `holdout revealed ${s.reveals.length} time${s.reveals.length === 1 ? "" : "s"}; ${s.trials_all_studies} trials across all studies.`;
  } catch { /* no study yet */ }
}

async function evaluate() {
  const why = stateProblem(st, maxInputs);
  $("pf-error").hidden = !why; $("pf-error").textContent = why;
  if (why) return;
  $("pf-msg").textContent = "computing…";
  try {
    renderResults(await call("/api/portfolio/evaluate", { config: configFrom(st), ...studyBody() }));
    $("pf-msg").textContent = "";
  } catch (err) {
    $("pf-msg").textContent = ""; $("pf-error").hidden = false; $("pf-error").textContent = err.message;
  }
}

async function reveal() {
  const t = twoStep(arm.reveal, Date.now());
  arm.reveal = t.state;
  if (!t.act) { $("pf-reveal").textContent = "Press again to reveal (logged)"; return; }
  $("pf-reveal").textContent = "Reveal holdout";
  try {
    const j = await call("/api/portfolio/reveal", { config: configFrom(st), confirm: true, ...studyBody() });
    $("pf-holdout-summary").querySelector("tbody").replaceChildren(...summaryRows(j.summary, { kind: "psr", value: j.psr.value })
      .map(([a, b]) => el("tr", {}, el("th", { scope: "row", text: a }), el("td", { class: "num", text: b }))));
    $("pf-psr-sentence").textContent = j.psr.sentence;
    $("pf-reveal-msg").textContent = `Holdout revealed ${j.reveals} time${j.reveals === 1 ? "" : "s"}.`;
    $("pf-reveal-warning").hidden = !j.warning && j.reveals < 2;
    $("pf-reveal-warning").textContent = "Each further look at the holdout makes it less independent of your choices.";
    loadTrials(j.study.id);
  } catch (err) { $("pf-reveal-msg").textContent = err.message; }
}

async function loadSaved() {
  const j = await call("/api/portfolio/saved");
  $("pf-saved").querySelector("tbody").replaceChildren(...j.saved.map((s) => el("tr", { "data-slug": s.slug },
    el("td", {}, el("a", { href: `/fund#fund=${s.slug}&view=${s.frequency}`, text: s.name }), " · ",
      el("a", { href: `/research/paths?key=${encodeURIComponent(s.slug)}`, text: "Simulate paths" })),
    el("td", { text: s.frequency }),
    el("td", { text: `${s.first} to ${s.last}` }), el("td", { text: s.inputs.join(", ") }),
    el("td", { text: s.holdout_revealed ? "revealed" : (s.range_note || "not revealed") + (s.cut_note ? ` (${s.cut_note})` : "") }),
    el("td", {}, el("button", { type: "button", class: "pin-btn pf-delete", "data-id": s.id, text: "Delete" })))));
}

async function savePortfolio(simulate = false) {
  const why = stateProblem(st, maxInputs);
  if (why) { $("pf-save-msg").textContent = why; return; }
  const go = (s) => { if (simulate) location.assign(simulateHref(s.slug)); };
  const name = $("pf-name").value.trim() || "Untitled portfolio";
  const body = { config: configFrom(st), name, id: $("pf-id").value.trim() || undefined, ...studyBody() };
  try {
    const s = await call("/api/portfolio/save", body);
    $("pf-save-msg").replaceChildren("Saved. ", el("a", { href: `/fund#fund=${s.slug}&view=${s.frequency}`, text: "Open in Manager Attribution" }));
    go(s);
  } catch (err) {
    if (/already exists/.test(err.message)) {
      const t = twoStep(arm.save, Date.now());
      arm.save = t.state;
      if (!t.act) { $("pf-save-msg").textContent = `${err.message} Press Save again within a few seconds to replace it.`; return; }
      const s = await call("/api/portfolio/save", { ...body, replace: true });
      $("pf-save-msg").replaceChildren("Replaced. ", el("a", { href: `/fund#fund=${s.slug}&view=${s.frequency}`, text: "Open in Manager Attribution" }));
      go(s);
    } else { $("pf-save-msg").textContent = err.message; }
  }
  loadSaved();
}

function bind() {
  $("pf-chosen").addEventListener("change", (ev) => {
    if (ev.target.dataset.k) { st.weights[ev.target.dataset.k] = ev.target.value; save(); }
  });
  $("pf-chosen").addEventListener("click", (ev) => {
    const b = ev.target.closest(".pf-remove");
    if (b) { st.inputs = st.inputs.filter((x) => x !== b.dataset.k); save(); syncControls(); renderList(); }
  });
  for (const [id, k, numeric] of [["pf-rule", "rule"], ["pf-rebalance", "rebalance"], ["pf-cost", "cost_bp", true],
    ["pf-gross", "gross", true], ["pf-lb", "lookback_rows", true], ["pf-lf", "lookback_from"], ["pf-lt", "lookback_to"],
    ["pf-hf", "holdout_from"], ["pf-ht", "holdout_to"], ["pf-study", "study"], ["pf-tk", "tsmom_k"],
    ["pf-tv", "tsmom_vol"], ["pf-tc", "tsmom_com"], ["pf-tw", "tsmom_warmup"], ["pf-tcap", "tsmom_cap"]]) {
    $(id).addEventListener("change", () => { st[k] = numeric && $(id).value !== "" ? Number($(id).value) : $(id).value; save(); syncControls(); });
  }
  $("pf-drop").addEventListener("click", () => {              // 210(3): drop the inputs that start after a date
    const firsts = Object.fromEntries(catalog.map((c) => [c.key, c.first]));
    const drop = inputsStartingAfter(st.inputs, firsts, $("pf-drop-date").value);
    if (!$("pf-drop-date").value) { $("pf-drop-msg").textContent = "Choose a date first."; return; }
    st.inputs = st.inputs.filter((k) => !drop.includes(k));
    save(); syncControls(); renderList();
    $("pf-drop-msg").textContent = drop.length ? `Dropped ${drop.length}: ${drop.slice(0, 12).map(nameOf).join(", ")}` +
      `${drop.length > 12 ? ` and ${drop.length - 12} more` : ""}. Evaluate again.` : "No chosen input starts after that date.";
  });
  $("pf-evaluate").addEventListener("click", evaluate);
  $("pf-reveal").addEventListener("click", reveal);
  $("pf-save-btn").addEventListener("click", () => savePortfolio(false));
  $("pf-save-sim").addEventListener("click", () => savePortfolio(true));
  $("pf-saved").addEventListener("click", async (ev) => {
    const b = ev.target.closest(".pf-delete");
    if (!b) return;
    if (b.dataset.armed !== "1") { b.dataset.armed = "1"; b.textContent = "Press again to delete"; return; }
    try { await call("/api/portfolio/delete", { id: b.dataset.id }); } catch (err) { $("pf-save-msg").textContent = err.message; }
    loadSaved();
  });
}

async function init() {
  startTypesetting();
  for (const n of document.querySelectorAll(".pf-tex[data-tex]")) n.innerHTML = texDisplay(n.dataset.tex);
  const j = await call("/api/portfolio/inputs");
  catalog = j.inputs; defaults = j.defaults;
  $("pf-rule").replaceChildren(...Object.entries(j.rules).map(([v, t]) => el("option", { value: v, text: t })));
  $("pf-rebalance").replaceChildren(...Object.entries(j.rebalances).map(([v, t]) => el("option", { value: v, text: t })));
  // 210(5): a selection travels in the address as a saved list's identifier (?list=<id>), never as its tickers
  const listId = new URLSearchParams(location.search).get("list");
  if (listId) {
    try {
      const l = await call(`/api/lists/${encodeURIComponent(listId)}`);
      st.inputs = l.keys.slice();
      $("pf-msg").textContent = `Inputs from the saved list "${l.name}" (${l.keys.length}).`;
    } catch (err) { $("pf-msg").textContent = `The address names a list that is not saved here: ${err.message}`; }
  }
  st.inputs = st.inputs.filter((k) => catalog.some((c) => c.key === k));
  maxInputs = j.max_inputs || maxInputs;
  picker = createPicker($("pf-picker"), { mode: "multi", label: "Search series to add as inputs",
    items: catalog.map((c) => ({ key: c.key, name: `${c.name} (${c.frequency})` })),
    get: () => st.inputs.slice(), set: (keys) => { st.inputs = keys; save(); syncControls(); },
    max: maxInputs, maxText: (n) => `At most ${maxInputs} inputs (the setting portfolio_inputs): ${n} were chosen; the first ${maxInputs} kept.`,
    onSaved: (l) => { history.replaceState(null, "", `${location.pathname}?list=${encodeURIComponent(l.id)}`); } });
  bind(); syncControls(); renderList();
  loadSaved();
  loadTrials((st.study || "untitled-study").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "untitled-study");
}

if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
