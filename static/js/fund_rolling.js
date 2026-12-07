// Decision 181 (roadmap item 27): the "Rolling 12-month returns" section on /fund. Monthly basis, total return,
// compounded, no risk-free rate; the windows that end inside the selected period (their earlier months may lie before
// it: stored history, not look-ahead). Python serves the windows (tearsheet's rolling12); after an edited return cell
// the browser recomputes them with stats.js's twins (parity-tested).

import { rollingCompound, rollingSummary, markEstimated } from "./stats.js";
import { multiTimeChart, fmtNum } from "./charts.js";
import { createZoomNav } from "./zoomnav.js";
import { controlsHtml, chartSize, yBounds, registerChart } from "./chart_controls.js";
import { escapeHtml } from "./format.js";

const KEY = "fund-roll12";
const ui = { spy: false, nav: null, data: null, win: null };
const $ = (id) => document.getElementById(id);

/** The rolling windows for the returns on screen: Python's when nothing is edited; otherwise the monthly history with
 *  each edited month recompounded from its (whole) rows, then the same windows (pure; tested in Node). */
export function rollingOnScreen(roll, rows, edits) {
  if (!edits || !edits.size) {
    return { dates: roll.dates, values: roll.values, windows: roll.windows, summary: roll.summary };
  }
  const r = roll.r.slice();
  const touched = new Set();
  for (const i of edits.keys()) if (roll.row_month[i]) touched.add(roll.row_month[i]);
  for (const m of touched) {
    let w = 1;
    roll.row_month.forEach((mm, i) => { if (mm === m) w *= 1 + (edits.has(i) ? edits.get(i) : rows[i]); });
    const j = roll.months.indexOf(m);
    if (j >= 0) r[j] = w - 1;
  }
  const keep = new Set(roll.ends_in);
  // decision 182(1): the recomputation keeps the estimated-month mark
  const win = markEstimated(rollingCompound(roll.months, r, roll.k || 12).filter((x) => keep.has(x.end)),
                            roll.estimated_periods);
  return { dates: win.map((x) => x.end), values: win.map((x) => x.value),
           windows: win.map((x) => ({ start: x.start, end: x.end, estimated: x.estimated, estimated_months: x.estimated_months })),
           summary: rollingSummary(win) };
}

const pctText = (v) => (v === null || v === undefined ? "—" : `${v >= 0 ? "+" : "−"}${fmtNum(Math.abs(v) * 100, 2)}%`);
const signClass = (v) => (v > 0 ? "pos" : v < 0 ? "neg" : "");
/** The calendar month-end of 'YYYY-MM' (the date the window ends), for the chart's x axis and hover. */
export function monthEnd(m) {
  const [y, mo] = m.split("-").map(Number);
  const d = new Date(Date.UTC(y, mo, 0)).getUTCDate();
  return `${m}-${String(d).padStart(2, "0")}`;
}
const monthText = (m) => {
  const [y, mo] = m.split("-").map(Number);
  return `${["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][mo - 1]} ${y}`;
};

/** Decision 182(1): "includes an estimated month (YYYY-MM)" for a window holding one, else "". */
export function estimatedText(months) {
  if (!months || !months.length) return "";
  return months.length === 1 ? `includes an estimated month (${months[0]})`
    : `includes estimated months (${months.join(", ")})`;
}

/** The summary table's rows: [label, value, end month, share, n, estimated note] (pure; tested in Node). */
export function summaryRows(s) {
  if (!s || !s.n) return [];
  return [
    ["Worst", s.worst.value, s.worst.end, null, null, estimatedText(s.worst.estimated_months)],
    ["Best", s.best.value, s.best.end, null, null, estimatedText(s.best.estimated_months)],
    ["Median", s.median.value, null, null, null, ""],
    ["Latest", s.latest.value, s.latest.end, null, null, estimatedText(s.latest.estimated_months)],
    ["Share above zero", null, null, s.share_positive, null, ""],
    ["Windows (N)", null, null, null, s.n, ""],
  ];
}

function tableHtml(s, windows) {
  const rows = summaryRows(s);
  if (!rows.length) return '<p class="caption">No complete 12-month window ends in this period.</p>';
  return `<table class="r12-table"><thead><tr><th>Statistic</th><th>12-month return</th><th>Window ending</th></tr></thead><tbody>${
    rows.map(([lab, v, end, share, n, est]) => `<tr><th scope="row">${lab}</th><td class="num ${v !== null ? signClass(v) : ""}">${
      v !== null ? pctText(v) : share !== null && share !== undefined ? `${fmtNum(share * 100, 1)}%` : String(n)}</td><td>${end ? monthText(end) : "—"}${
      est ? ` <span class="r12-est">${escapeHtml(est)}</span>` : ""}</td></tr>`).join("")
  }</tbody></table>${(() => {
    const months = [...new Set((windows || []).flatMap((w) => w.estimated_months || []))].sort();
    return months.length ? `<p class="caption r12-est-note">Windows holding ${months.join(", ")} include ${months.length === 1 ? "a month" : "months"} the source marks as estimated (decision 82(4)); the values change when the source revises ${months.length === 1 ? "it" : "them"}.</p>` : "";
  })()}
  <p class="caption">The windows overlap by 11 months, so <span data-tex="N"></span> windows carry about <span data-tex="N/12"></span> non-overlapping years of evidence (here about ${fmtNum(s.n / 12, 1)}).</p>`;
}

function draw(i0, i1) {
  const d = ui.data;
  if (!d) return;
  const dates = d.dates.slice(i0, i1 + 1).map(monthEnd);
  const lines = [{ label: "Fund, rolling 12-month return", color: "var(--ink)", values: d.values.slice(i0, i1 + 1).map((v) => v * 100) }];
  if (ui.spy && d.bench) lines.push({ label: "SPY, rolling 12-month return", color: "var(--cv-de)", dash: "6 3",
                                       values: d.bench.slice(i0, i1 + 1).map((v) => (v === null ? null : v * 100)) });
  multiTimeChart($("r12-chart"), dates, lines, {
    width: 760, height: 260, digits: 2, unit: "%", zeroLine: true, gapDays: 45, yBounds: yBounds(KEY),
    ariaLabel: "Rolling 12-month total return",
    rowExtra: (i) => {
      const w = d.windows[i0 + i];
      const est = estimatedText(w.estimated_months);
      return `<div class="hv-note">window ${escapeHtml(monthText(w.start))} to ${escapeHtml(monthText(w.end))}</div>`
        + (est ? `<div class="hv-note r12-est">${escapeHtml(est)}</div>` : "");
    },
  });
}

/** Render (or re-render after an edit) from the tear sheet `data`, the series rows and the edits. */
export function renderRolling12(data, edits) {
  const sec = $("mod-roll12");
  if (!sec) return;
  const roll = data.rolling12;
  if (!roll) { sec.hidden = true; return; }
  sec.hidden = false;
  const on = rollingOnScreen(roll, data.series.r, edits);
  ui.data = { ...on, bench: roll.bench ? roll.bench.values : null };
  $("r12-table").innerHTML = tableHtml(on.summary, on.windows);
  $("r12-spy").disabled = !roll.bench;
  $("r12-note").textContent = edits && edits.size ? "Recomputed in your browser from the edited returns." : "";
  if (!on.dates.length) { $("r12-chart").innerHTML = '<p class="caption">No complete 12-month window ends in this period.</p>'; return; }
  ui.nav.setData(on.dates.map(monthEnd), on.values);
}

export function initRolling12() {
  const sec = $("mod-roll12");
  if (!sec) return;
  $("r12-controls").innerHTML = controlsHtml(KEY, "wide", { y: true, unit: "%" });
  const card = $("r12-card");
  card.dataset.chKey = KEY;
  card.dataset.chMode = "wide";
  card.dataset.chSize = chartSize(KEY, "wide");
  ui.nav = createZoomNav($("r12-zoom"), $("r12-nav"), (i0, i1) => { ui.win = [i0, i1]; draw(i0, i1); }, { defaultZoom: "All" });
  registerChart(KEY, () => { if (ui.win) draw(...ui.win); });
  $("r12-spy").addEventListener("click", () => {
    ui.spy = !ui.spy;
    $("r12-spy").setAttribute("aria-pressed", String(ui.spy));
    if (ui.win) draw(...ui.win);
  });
}

