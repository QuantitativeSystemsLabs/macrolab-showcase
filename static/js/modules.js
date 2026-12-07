// Study modules below the matrix (Milestone 4, spec Section 8):
//   A. Variance squares: each period's share of the annual variance drawn as a square, in true scale.
//   B. Distribution: histogram against a normal curve with the same mean and standard deviation.
// `mod` is the API's "modules" block (unedited) or computeModules for the edited returns.

import { yBounds } from "./chart_controls.js";
import { plotClip, chevronsFor } from "./bounds_svg.js";
import { escapeHtml } from "./format.js";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const SQ = 1e4; // decimal² -> %²

function pct(x, d = 2) {
  if (x === null || x === undefined || !Number.isFinite(x)) return "n/a";
  const t = (Math.abs(x) * 100).toFixed(d) + "%";
  return x < 0 ? "−" + t : t;
}

function pct2(area, d = 2) {
  if (!Number.isFinite(area)) return "n/a";
  const t = `${(Math.abs(area) * SQ).toFixed(d)} %²`;
  return area < 0 ? "−" + t : t;
}

const GROUPING_TITLE = { day: "Day", week: "Week", month: "Month", quarter: "Quarter", year: "Year" };
const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

function quarterOf(iso) {
  const [y, m] = iso.split("-").map(Number);
  return `${y}-Q${Math.floor((m - 1) / 3) + 1}`;
}

function weekday(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  return WEEKDAYS[new Date(Date.UTC(y, m - 1, d)).getUTCDay()];
}

/** Full name of a group for tooltips. */
function groupName(label, unit) {
  if (unit === "year") return label;
  if (unit === "quarter") return label;
  const [y, m, d] = label.split("-").map(Number);
  if (unit === "month") return `${MONTHS[m - 1]} ${y}`;
  if (unit === "week") return `Week of ${weekday(label)} ${d} ${MONTHS[m - 1]} ${y}`;
  return `${weekday(label)} ${d} ${MONTHS[m - 1]} ${y}`;
}

/** Short label under a square (shown when a screen holds at most 24 squares). */
function shortName(label, unit) {
  if (unit === "year") return label;
  if (unit === "quarter") return label.split("-")[1];
  const [, m, d] = label.split("-").map(Number);
  if (unit === "month") return MONTHS[m - 1];
  if (unit === "week") return `${d} ${MONTHS[m - 1]}`;
  return String(d);
}

/** One period's name: a day ("Tue 27 Oct 2026") in the daily view, a month ("Oct 2026") in the monthly view. */
function periodName(iso, daily) {
  const [y, m, d] = iso.split("-").map(Number);
  return daily ? `${weekday(iso)} ${d} ${MONTHS[m - 1]} ${y}` : `${MONTHS[m - 1]} ${y}`;
}

const FLAT_NOTE = " (flat: area = r̄² × P/(N − 1), not zero)";

// ---------------------------------------------------------------------------
// A. Variance squares
// ---------------------------------------------------------------------------

/** Day-level pages: one per calendar quarter (Milestone 4 rule 13). Returns [{ key, rows }]. */
function dayPages(rows) {
  const pages = [];
  for (const row of rows) {
    const key = quarterOf(row.label);
    if (!pages.length || pages[pages.length - 1].key !== key) pages.push({ key, rows: [] });
    pages[pages.length - 1].rows.push(row);
  }
  return pages;
}

/**
 * The selected square (Milestone 4 rule 17), resolved against the current grouping:
 * { title, area, start, stop, single, index } or null. ui.selected is { kind: "group", label } or
 * { kind: "period", index }.
 */
function resolveSelection(ui, rows, unit, v, dates, daily) {
  const sel = ui.selected;
  if (!sel) return null;
  if (sel.kind === "group") {
    const g = rows.find((row) => row.label === sel.label);
    if (!g) return null;
    const single = g.stop - g.start === 1;
    return { title: single ? periodName(dates[g.start], daily) : groupName(g.label, unit), area: g.area,
      start: g.start, stop: g.stop, single, index: g.start, groupLabel: g.label };
  }
  const i = sel.index;
  if (!(i >= 0 && i < v.period_areas.length)) return null;
  const g = rows.find((row) => row.start <= i && i < row.stop);
  return { title: periodName(dates[i], daily), area: v.period_areas[i], start: i, stop: i + 1, single: true,
    index: i, groupLabel: g ? g.label : null };
}

/** ui: { adjusted, expanded, grouping, page, selected } ; r and dates: the returns on screen. */
export function renderVariance(root, mod, ui, r, dates) {
  const v = mod.variance;
  const order = v.grouping_order;
  const daily = order[0] === "day";
  const unit = v.groupings[ui.grouping] ? ui.grouping : v.default_grouping;
  const rows = v.groupings[unit];
  const plain = v.annual_var;
  const rbar = mod.distribution.mean;
  const adjustedOk = Number.isFinite(v.adjusted_var) && v.adjusted_var > 0;
  const shown = ui.adjusted && adjustedOk ? v.adjusted_var : plain;
  const largest = shown;
  const sideMax = Math.min(260, Math.max(160, root.clientWidth - 40));
  const k = sideMax / Math.sqrt(largest); // pixels per unit of side length (decimal)
  const side = (area) => Math.max(1, Math.sqrt(area) * k);

  // Grouping selector (rule 11).
  root.querySelector("#vs-grouping").innerHTML = order.map((g) =>
    `<button type="button" data-grouping="${g}" aria-pressed="${g === unit}">${GROUPING_TITLE[g]}</button>`).join("");

  // Day level in pages, one per calendar quarter (rule 13); other groupings on one screen.
  let visible = rows;
  let pager = "";
  let pageRange = null;
  if (unit === "day") {
    const pages = dayPages(rows);
    const last = pages.length - 1;
    const p = ui.page === null || ui.page === undefined || ui.page > last ? last : Math.max(0, ui.page);
    ui.page = p;
    visible = pages[p].rows;
    pageRange = [visible[0].start, visible[visible.length - 1].stop];
    const [y, q] = pages[p].key.split("-");
    pager = `<button type="button" data-page="${p - 1}" ${p === 0 ? "disabled" : ""}>‹ Previous</button>
      <span class="vs-page-label">${q} ${y} · page ${p + 1} of ${pages.length} · ${visible.length} days</span>
      <button type="button" data-page="${p + 1}" ${p === last ? "disabled" : ""}>Next ›</button>`;
  }
  const pagerEl = root.querySelector("#vs-pager");
  pagerEl.innerHTML = pager;
  pagerEl.hidden = !pager;

  const sel = resolveSelection(ui, rows, unit, v, dates, daily);
  const labelled = visible.length <= 24;
  // Squares holding more than one period open their period squares below (rule 15); every square selects (rule 17).
  const items = visible.map((g) => {
    const s = side(g.area);
    const n = g.stop - g.start;
    const isFlat = n === 1 && r[g.start] === 0;
    const picked = sel && ui.selected.kind === "group" && sel.groupLabel === g.label ? " picked" : "";
    const tip = n === 1
      ? `${periodName(dates[g.start], daily)}: return ${pct(r[g.start])}, area ${pct2(g.area, 3)}${isFlat ? FLAT_NOTE : ""}. Click to select.`
      : `${groupName(g.label, unit)}: ${pct2(g.area)} (${n} periods). Click to select and open its squares.`;
    const label = labelled
      ? `<span class="vs-cell-label" style="width:${Math.max(s, 18).toFixed(0)}px">${escapeHtml(shortName(g.label, unit))}</span>`
      : "";
    return `<span class="vs-item"><button type="button" class="vs-group${isFlat ? " flat" : ""}${picked}" data-sel="group"
      data-label="${escapeHtml(g.label)}" data-expand="${n > 1 ? 1 : 0}" title="${escapeHtml(tip)}"
      style="width:${s.toFixed(2)}px;height:${s.toFixed(2)}px"></button>${label}</span>`;
  }).join("");

  // Big square (rule 17): the annual outline, with the selected square drawn inside at the same scale.
  const annualSide = Math.sqrt(shown) * k;
  const box = annualSide;
  const selSide = sel ? side(sel.area) : 0;
  const share = sel ? sel.area / plain : null;
  const facts = sel
    ? `<div class="vs-sel-title">${escapeHtml(sel.title)}</div>
      ${sel.single ? `<div><dt>Return r<sub>t</sub></dt><dd>${pct(r[sel.index], 3)}</dd></div>
        <div><dt>Deviation r<sub>t</sub> − r̄</dt><dd>${pct(r[sel.index] - rbar, 3)}</dd></div>` : ""}
      <div><dt>Area</dt><dd>${pct2(sel.area, sel.area * SQ < 0.1 ? 4 : 2)}</dd></div>
      <div><dt>Share of the annual variance</dt><dd>${(share * 100).toFixed(share < 0.001 ? 4 : 2)}%</dd></div>
      <div><dt>Side = √area</dt><dd>${pct(Math.sqrt(sel.area), 3)}</dd></div>
      <p class="vs-side-note">Not a volatility on its own: areas add up to the annual variance, sides do not.</p>
      <div><dt>Diagonal = √2 × side</dt><dd>${pct(Math.SQRT2 * Math.sqrt(sel.area), 3)}</dd></div>
      ${ui.adjusted && adjustedOk ? `<p class="vs-side-note">The outline is the adjusted annual square; the selection keeps its plain area, so its share is of the plain variance (${pct2(plain)}).</p>` : ""}
      <button type="button" class="link" data-clear-sel>Show annual</button>`
    : `<div><dt>Area (annual variance)</dt><dd>${pct2(shown)}</dd></div>
      <div><dt>Side (annual volatility)</dt><dd>${pct(Math.sqrt(shown))}</dd></div>
      <div><dt>Diagonal = √2 × side</dt><dd>${pct(Math.SQRT2 * Math.sqrt(shown))}</dd></div>`;
  const annual = `
    <div class="vs-annual-box" style="width:${box.toFixed(1)}px;height:${box.toFixed(1)}px">
      <div class="vs-annual-square${sel ? " outline-only" : ""}" style="width:${annualSide.toFixed(1)}px;height:${annualSide.toFixed(1)}px">
        <svg class="vs-diagonal" viewBox="0 0 100 100" preserveAspectRatio="none"><line x1="0" y1="100" x2="100" y2="0"/></svg>
        <span class="vs-annual-area">${pct2(shown)}</span>
      </div>
      ${sel ? `<div class="vs-selected" style="width:${selSide.toFixed(2)}px;height:${selSide.toFixed(2)}px" title="${escapeHtml(sel.title)}: ${pct2(sel.area, 3)}"><svg class="vs-diagonal" viewBox="0 0 100 100" preserveAspectRatio="none"><line x1="0" y1="100" x2="100" y2="0"/></svg></div>` : ""}
    </div>
    <dl class="vs-facts">${facts}
    </dl>`;

  // Stacked bar: every group of this grouping, end to end, adds up to the plain annual area (rule 14).
  let x = 0;
  const pos = [];
  const segs = rows.map((g, i) => {
    const w = (g.area / plain) * 100;
    pos.push(x);
    const on = sel && sel.groupLabel === g.label;
    const seg = `<span class="vs-seg${i % 2 ? " alt" : ""}${on ? " selected" : ""}" style="left:${x.toFixed(4)}%;width:${w.toFixed(4)}%" title="${escapeHtml(groupName(g.label, unit))}: ${pct2(g.area)}"></span>`;
    x += w;
    return seg;
  }).join("");
  let highlight = "";
  if (pageRange) {
    const a = rows.findIndex((g) => g.start === pageRange[0]);
    const b = rows.findIndex((g) => g.stop === pageRange[1]);
    const left = pos[a];
    const right = b + 1 < pos.length ? pos[b + 1] : x;
    highlight = `<span class="vs-page-mark" style="left:${left.toFixed(4)}%;width:${(right - left).toFixed(4)}%" title="This page"></span>`;
  }
  const sum = rows.reduce((s, g) => s + g.area, 0);
  let barNote = `The ${rows.length} ${unit} areas, end to end, add up to ${pct2(sum)}, exactly the annual variance P·s² = ${pct2(plain)}.` +
    (pageRange ? " The outlined stretch is this page." : "");
  if (ui.adjusted) {
    barNote += adjustedOk
      ? ` The autocorrelation-adjusted variance is ${pct2(v.adjusted_var)}, so the annual square differs from the sum by ${pct2(v.adjusted_var - plain)}.`
      : " The autocorrelation-adjusted variance is not available for this sample, so the plain figure is shown.";
  }

  let detail = "";
  const g = rows.find((row) => row.label === ui.expanded && row.stop - row.start > 1);
  if (g) {
    const sub = daily ? "day" : "month";
    const squares = [];
    for (let i = g.start; i < g.stop; i++) {
      const a = v.period_areas[i];
      const s = side(a);
      const picked = ui.selected && ui.selected.kind === "period" && ui.selected.index === i ? " picked" : "";
      squares.push(`<button type="button" class="vs-period${r[i] === 0 ? " flat" : ""}${picked}" data-sel="period" data-index="${i}"
        style="width:${s.toFixed(2)}px;height:${s.toFixed(2)}px"
        title="${periodName(dates[i], daily)}: return ${pct(r[i])}, area ${pct2(a, 3)}${r[i] === 0 ? FLAT_NOTE : ""}. Click to select."></button>`);
    }
    detail = `<p class="vs-detail-title">${escapeHtml(groupName(g.label, unit))}: ${g.stop - g.start} ${sub} squares, total ${pct2(g.area)} (same scale as above). Click a square to select it; hover for its return and area.</p>
      <div class="vs-periods">${squares.join("")}</div>`;
  }

  root.querySelector("#vs-groups").innerHTML = items;
  root.querySelector("#vs-annual").innerHTML = annual;
  root.querySelector("#vs-bar").innerHTML = `<div class="vs-bar-track">${segs}${highlight}</div><p class="caption">${barNote}</p>`;
  root.querySelector("#vs-detail").innerHTML = detail;
  root.querySelector("#vs-adjusted").disabled = !adjustedOk;
  return { shown, plain, adjustedOk, unit, selected: sel };
}

// ---------------------------------------------------------------------------
// B. Distribution
// ---------------------------------------------------------------------------

function normalPdf(x, m, s) {
  return Math.exp(-0.5 * ((x - m) / s) ** 2) / (s * Math.sqrt(2 * Math.PI));
}

function niceStep(span, count) {
  const raw = span / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const n = raw / mag;
  return (n < 1.5 ? 1 : n < 3 ? 2 : n < 7 ? 5 : 10) * mag;
}

export function renderDistribution(svg, mod, n) {
  const yb = yBounds("fund-dist");        // decision 92(5): fixed bounds on the count axis
  const d = mod.distribution;
  const w = d.width;
  const width = Math.max(320, svg.clientWidth || 900);
  const height = 300;
  const pad = { top: 54, right: 12, bottom: 30, left: 40 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;
  const binLo = d.k0 * w;
  const binHi = (d.k0 + d.counts.length) * w;
  const sd = d.sd > 0 ? d.sd : w;
  const lo = Math.min(binLo, d.mean - 3 * sd);
  const hi = Math.max(binHi, d.mean + 3 * sd);
  const x = (v) => pad.left + ((v - lo) / (hi - lo)) * plotW;
  const peakNormal = n * w * normalPdf(d.mean, d.mean, sd);
  const yMax = yb ? yb.max : Math.max(...d.counts, d.sd > 0 ? peakNormal : 0) * 1.05;
  const yMin = yb ? yb.min : 0;
  const y = (c) => pad.top + plotH - ((c - yMin) / (yMax - yMin)) * plotH;

  const bars = d.counts.map((c, j) => {
    const a = (d.k0 + j) * w;
    const b = a + w;
    const tail = b <= d.var + 1e-15 ? " tail" : "";
    return `<rect class="bar${tail}" x="${x(a).toFixed(2)}" y="${y(c).toFixed(2)}" width="${Math.max(0.5, x(b) - x(a) - 1).toFixed(2)}" height="${(pad.top + plotH - y(c)).toFixed(2)}"><title>${pct(a)} to ${pct(b)}: ${c} ${c === 1 ? "period" : "periods"}</title></rect>`;
  }).join("");

  let curve = "";
  if (d.sd > 0) {
    const pts = [];
    for (let i = 0; i <= 200; i++) {
      const v = lo + ((hi - lo) * i) / 200;
      pts.push(`${i ? "L" : "M"}${x(v).toFixed(2)},${y(n * w * normalPdf(v, d.mean, sd)).toFixed(2)}`);
    }
    curve = `<path class="normal" d="${pts.join("")}"/>`;
  }

  const marks = [
    { v: d.mean, label: "mean", cls: "m-mean" },
    { v: d.median, label: "median", cls: "m-median" },
    { v: d.mean - d.sd, label: "−1s", cls: "m-sd" },
    { v: d.mean + d.sd, label: "+1s", cls: "m-sd" },
    { v: d.mean - 2 * d.sd, label: "−2s", cls: "m-sd" },
    { v: d.mean + 2 * d.sd, label: "+2s", cls: "m-sd" },
    { v: d.var, label: "VaR 5%", cls: "m-var" },
    { v: d.cvar, label: "CVaR", cls: "m-cvar" },
  ].filter((m) => Number.isFinite(m.v)).sort((a, b) => a.v - b.v);
  // Stagger labels over three rows so neighbours do not overlap.
  const lastX = [-1e9, -1e9, -1e9];
  const markHtml = marks.map((m) => {
    const px = x(m.v);
    let row = lastX.findIndex((lx) => px - lx > 54);
    if (row < 0) row = 2;
    lastX[row] = px;
    const ty = 14 + row * 14;
    return `<line class="mark ${m.cls}" x1="${px.toFixed(2)}" x2="${px.toFixed(2)}" y1="${ty + 4}" y2="${pad.top + plotH}"/>
      <text class="mark-label ${m.cls}" x="${px.toFixed(2)}" y="${ty}" text-anchor="middle">${m.label}</text>`;
  }).join("");

  const step = niceStep(hi - lo, Math.max(3, Math.floor(plotW / 80)));
  const ticks = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-12; v += step) {
    ticks.push(`<text class="tick" x="${x(v).toFixed(2)}" y="${height - 8}" text-anchor="middle">${pct(Math.abs(v) < 1e-12 ? 0 : v, step < 0.001 ? 2 : step < 0.01 ? 1 : 0)}</text>`);
  }
  const cStep = niceStep(yMax - yMin, 3);
  const yTicks = [];
  for (let c = Math.ceil(yMin / cStep - 1e-9) * cStep; c <= yMax + 1e-9; c += cStep) {
    yTicks.push(`<line class="grid" x1="${pad.left}" x2="${pad.left + plotW}" y1="${y(c).toFixed(2)}" y2="${y(c).toFixed(2)}"/>
      <text class="tick" x="${pad.left - 6}" y="${y(c).toFixed(2)}" dy="0.32em" text-anchor="end">${Math.round(c)}</text>`);
  }

  const clip = plotClip(pad, plotW, plotH, yb);
  const barX = d.counts.map((_, j) => x((d.k0 + j + 0.5) * w));
  const chevrons = chevronsFor(barX, d.counts, yb, pad.top, pad.top + plotH, "#844C4C");
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.innerHTML = `${clip.defs}${yTicks.join("")}<g${clip.attr}>${bars}${curve}</g>${chevrons}${markHtml}${ticks.join("")}
    <line class="axis" x1="${pad.left}" x2="${pad.left + plotW}" y1="${pad.top + plotH}" y2="${pad.top + plotH}"/>`;
}

export function renderDistributionStats(root, mod, extra) {
  const d = mod.distribution;
  const unit = extra.unit;
  root.innerHTML = `
    <div><dt>N</dt><dd>${extra.n}</dd></div>
    <div><dt>Mean</dt><dd>${pct(d.mean, 3)}</dd></div>
    <div><dt>Median</dt><dd>${pct(d.median, 3)}</dd></div>
    <div><dt>Std dev s (per period)</dt><dd>${pct(d.sd, 3)}</dd></div>
    <div><dt>Skewness / Excess kurtosis</dt><dd>${Number.isFinite(extra.skew) ? extra.skew.toFixed(2) : "n/a"} / ${Number.isFinite(extra.kurt) ? extra.kurt.toFixed(2) : "n/a"}</dd></div>
    <div><dt>Up / Down / Flat ${unit}</dt><dd>${d.up} / ${d.down} / ${d.flat}</dd></div>
    <div><dt><button type="button" class="link" data-popup="value_at_risk">VaR 5%</button></dt><dd>${pct(d.var, 2)}</dd></div>
    <div><dt><button type="button" class="link" data-popup="cvar">CVaR 5%</button></dt><dd>${pct(d.cvar, 2)}</dd></div>
    <div><dt>Bin width</dt><dd>${pct(d.width, d.width < 0.01 ? 2 : 1)}</dd></div>`;
}
