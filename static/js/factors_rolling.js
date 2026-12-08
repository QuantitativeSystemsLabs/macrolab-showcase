// Decision 183 (brief l3-rolling): the "Rolling betas" section on /factors. The instrument (from the model bar) or the
// hypothetical book, its factor betas fitted window after window (each window's fit is the Regression model
// (exposures) section's), one line per factor with its 95% band, the shared zoom and navigator; the factor set follows
// the page's. Fetched only while the section's drawer is open (a full history takes a few seconds).

import { multiTimeChart, fmtNum } from "./charts.js";
import { createZoomNav } from "./zoomnav.js";
import { controlsHtml, chartSize, yBounds, registerChart } from "./chart_controls.js";
import { escapeHtml } from "./format.js";
import { rowParam, modelPart } from "./factors_l32_core.js";

const KEY = "fx-rolling";
const COLORS = ["var(--cv-us)", "var(--cv-de)", "var(--cv-jp)", "var(--cv-uk)", "var(--cv-fr)", "var(--cv-ea)", "var(--cv-it)"];
const ui = { target: "instrument", freq: "daily", window: 126, hidden: new Set(), data: null, nav: null, win: null,
             ticket: 0, query: null };
const $ = (id) => document.getElementById(id);

/** The request's query (pure; tested in Node): cl and excl from the page, the factor set, the target. */
export function rollingQuery(base, l32, opts) {
  const b = new URLSearchParams(base);
  const p = new URLSearchParams();
  for (const k of ["cl", "excl"]) for (const v of b.getAll(k)) p.append(k, v);
  p.set("fs", (l32.fs && l32.fs.length ? l32.fs : ["equity"]).join(","));
  if (l32.frows === "all") p.set("rows", "all");
  if (opts.target === "book" && l32.hon && l32.rows && l32.rows.length) {
    p.set("hyp", l32.rows.map(rowParam).join(","));
  } else p.set("series", l32.ex);
  p.set("freq", opts.freq);
  p.set("window", String(opts.freq === "weekly" ? 26 : opts.window));
  modelPart(l32, p);                                               // 198(1): the risk model the page shows
  if (l32.frac) p.set("frac", "1");
  return p.toString();
}

/** The chart's lines: one per factor not hidden, its band where the answer has one (pure; tested in Node). */
export function rollingLines(data, hidden = new Set()) {
  return Object.entries(data.betas).map(([k, b], i) => ({ key: k, label: b.name, unit: b.unit, color: COLORS[i % COLORS.length],
    values: b.beta, lo: b.lo || null, hi: b.hi || null })).filter((l) => !hidden.has(l.key));
}

function legendHtml(data) {
  return Object.entries(data.betas).map(([k, b], i) => `<button type="button" class="fx-roll-leg" data-roll-factor="${k}" aria-pressed="${!ui.hidden.has(k)}"><span class="hv-sw" style="background:${COLORS[i % COLORS.length]}"></span> ${escapeHtml(b.name)} <span class="muted">(${escapeHtml(b.unit)})</span></button>`).join(" ");
}

function absentHtml(list) {
  if (!list || !list.length) return "";
  return `<details class="how"><summary>Windows left out (${list.reduce((a, x) => a + (x.count || 1), 0)})</summary><ul class="caption">${
    list.map((a) => `<li>${escapeHtml(a.date)}${a.to && a.to !== a.date ? ` to ${escapeHtml(a.to)}` : ""} (${a.count || 1} window${(a.count || 1) === 1 ? "" : "s"}): ${escapeHtml(a.reason)}</li>`).join("")}</ul></details>`;
}

function draw(i0, i1) {
  const d = ui.data;
  if (!d) return;
  const sl = (a) => (a ? a.slice(i0, i1 + 1) : null);
  const lines = rollingLines(d, ui.hidden).map((l) => ({ ...l, values: sl(l.values), lo: sl(l.lo), hi: sl(l.hi) }));
  const book = !!d.book;
  multiTimeChart($("fx-roll-chart"), d.dates.slice(i0, i1 + 1), lines, {
    width: 760, height: 280, digits: book ? 0 : 4, unit: book ? " USD" : "", zeroLine: true, gapDays: d.freq === "weekly" ? 20 : 10,
    yBounds: yBounds(KEY), ariaLabel: book ? "Rolling book exposure" : "Rolling factor betas",
    rowExtra: (i) => {
      const j = i0 + i;
      const head = book ? `<div class="hv-note">window of ${d.window} ${d.freq === "weekly" ? "weeks" : "trading days"} ending ${escapeHtml(d.dates[j])}</div>`
        : `<div class="hv-note">window ${escapeHtml(d.window_start[j])} to ${escapeHtml(d.dates[j])}, n = ${d.n_rows[j]}</div>`;
      return head + (book ? "" : lines.map((l) => `<div class="hv-note">${escapeHtml(l.label)}: 95% interval ${fmtNum(l.lo[i], 4)} to ${fmtNum(l.hi[i], 4)}</div>`).join(""));
    },
  });
}

async function load() {
  const q = ui.query();
  const ticket = ++ui.ticket;
  $("fx-roll-status").textContent = "computing…";
  let j;
  try {
    const r = await fetch(`/api/factors/rolling-betas?${q}`);
    j = await r.json();
    if (!r.ok) throw new Error(j.detail || r.statusText);
  } catch (err) {
    if (ticket !== ui.ticket) return;
    ui.data = null;
    $("fx-roll-chart").innerHTML = `<p class="caption">${escapeHtml(err.message)}</p>`;
    $("fx-roll-status").textContent = "";
    $("fx-roll-legend").innerHTML = $("fx-roll-absent").innerHTML = $("fx-roll-note").textContent = "";
    return;
  }
  if (ticket !== ui.ticket) return;
  ui.data = j;
  $("fx-roll-status").textContent = "";
  const st = $("fx-st-rolling");                                    // the drawer's one-line status
  if (st) st.textContent = `${j.book ? "hypothetical book" : j.key}: ${j.n} windows of ${j.window} ${j.freq === "weekly" ? "weeks" : "trading days"}`;
  $("fx-roll-legend").innerHTML = legendHtml(j);
  $("fx-roll-note").textContent = j.book ? `${j.note} ${capitalise(j.overlap_note)}.` : `${capitalise(j.overlap_note)}.`;
  $("fx-roll-absent").innerHTML = absentHtml(j.absent);
  const first = Object.values(j.betas)[0];
  if (!j.dates.length) { $("fx-roll-chart").innerHTML = '<p class="caption">No complete window.</p>'; return; }
  ui.nav.setData(j.dates, first ? first.beta : []);
}

const capitalise = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);

/** Re-read the page's settings and redraw when the section is open (the model bar or the book changed). */
export function refreshRolling() {
  const d = $("rolling") && $("rolling").querySelector(":scope > details.fx-drawer");
  if (!d || !d.open || !ui.query) return;
  load();
}

/** `query()` returns the request's query string for the current page settings. */
export function initRolling(makeQuery, bookAvailable) {
  const sec = $("rolling");
  if (!sec) return;
  ui.query = () => makeQuery({ target: ui.target, freq: ui.freq, window: ui.window });
  const card = $("fx-roll-card");
  card.dataset.chKey = KEY; card.dataset.chMode = "wide"; card.dataset.chSize = chartSize(KEY, "wide");
  $("fx-roll-controls").innerHTML = controlsHtml(KEY, "wide", { y: true, unit: "β" });
  ui.nav = createZoomNav($("fx-roll-zoom"), $("fx-roll-nav"), (i0, i1) => { ui.win = [i0, i1]; draw(i0, i1); }, { defaultZoom: "All" });
  registerChart(KEY, () => { if (ui.win) draw(...ui.win); });
  const syncTarget = () => {
    const can = bookAvailable();
    $("fx-roll-target").querySelector("option[value=book]").disabled = !can;
    if (!can && ui.target === "book") { ui.target = "instrument"; $("fx-roll-target").value = "instrument"; }
  };
  $("fx-roll-target").addEventListener("change", (e) => { ui.target = e.target.value; refreshRolling(); });
  $("fx-roll-freq").addEventListener("change", (e) => {
    ui.freq = e.target.value;
    $("fx-roll-window").disabled = ui.freq === "weekly";
    refreshRolling();
  });
  $("fx-roll-window").addEventListener("change", (e) => { ui.window = Number(e.target.value); refreshRolling(); });
  $("fx-roll-legend").addEventListener("click", (e) => {
    const b = e.target.closest("[data-roll-factor]");
    if (!b) return;
    const k = b.dataset.rollFactor;
    if (ui.hidden.has(k)) ui.hidden.delete(k); else ui.hidden.add(k);
    b.setAttribute("aria-pressed", String(!ui.hidden.has(k)));
    if (ui.win) draw(...ui.win);
  });
  sec.querySelector(":scope > details.fx-drawer").addEventListener("toggle", (ev) => {
    if (ev.target.open) { syncTarget(); load(); }
  });
  return syncTarget;
}
