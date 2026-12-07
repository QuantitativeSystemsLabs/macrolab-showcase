// Lab 2 charts (DOM): curve charts (maturity on x) and time charts (date on x), hand-built SVG, with one hover
// behaviour everywhere: snap to the nearest published point, a vertical guide, an enlarged point and a tooltip card
// beside it (never over it), kept inside the chart. Taps on touch screens show the same card.
// The geometry and maths live in chart_core.js (tested in Node).

import { escapeHtml } from "./format.js";
import {
  monotonePath, linePath, nearestIndex, tenorLabel, maturityTicks, timeTicks, placeCard, stepPoints, stepValueAt, hoverRows, shortHoverLabel, policyTooltip, policyList,
  axisTicks, outside, outsideRuns, placeLabels, placeEndLabels, styleOf, strokeCss, CURVE_STYLE, markerSvg, compareSnapYears,
  maturityScale, sampledMonotonePath, LOG_CAPTION } from "./chart_core.js";

import { plotClip, chevron } from "./bounds_svg.js";

const MINUS = "−";

// Decision 107 (S6): text keeps one reading size at S, M and L. Each chart is drawn in its container's own pixel width
// (one viewBox unit = one CSS pixel), so tick labels, axis titles and end labels stay at their CSS size and only the plot
// area scales; the height follows the base aspect ratio within 0.75x to 1.5x of the base height. A chart redraws itself
// when its container's width changes (S/M/L, the readings panel opening or closing, a window resize).
const resizeObs = typeof ResizeObserver !== "undefined" ? new ResizeObserver((entries) => {
  for (const e of entries) {
    const w = Math.round(e.contentRect.width);
    const wrap = e.target;
    if (wrap.__mlRedraw && w > 0 && Math.abs(w - (wrap.__mlW || 0)) > 2) requestAnimationFrame(() => wrap.__mlRedraw && wrap.__mlRedraw());
  }
}) : null;

/** The drawing size for a chart in `wrap` with base size (baseW, baseH); remembers how to redraw it. */
export function frameSize(wrap, baseW, baseH, redraw) {
  const cw = wrap && wrap.getBoundingClientRect ? Math.round(wrap.getBoundingClientRect().width) : 0;
  if (wrap && redraw) {
    wrap.__mlRedraw = redraw;
    if (resizeObs && !wrap.__mlObserved) { resizeObs.observe(wrap); wrap.__mlObserved = true; }
  }
  if (!cw) return { width: baseW, height: baseH };
  if (wrap) wrap.__mlW = cw;
  return { width: cw, height: Math.round(baseH * Math.min(1.5, Math.max(0.75, cw / baseW))) };
}
const dayMs = (iso) => Date.parse(`${iso.slice(0, 10)}T00:00:00Z`);

// Decision 90(9): fixed y-axis bounds (plotClip and chevron in bounds_svg.js); the hover card shows true values.
const clampTo = (yb) => (v) => (yb ? Math.min(Math.max(v, yb.min), yb.max) : v);
/** Labels placed so none overlaps another (decision 90(6)); each label carries its full wording as an SVG title. End
 *  labels (decision 93(2)) are cut to their date when they crowd. */
function labelsSvg(list, top, bottom) {
  return placeEndLabels(list, { top, bottom, charW: 7.6, h: 16, maxShift: 34 }).filter((l) => !l.dropped).map((l) =>
    `<text class="${l.cls}" x="${l.x.toFixed(1)}" y="${l.y.toFixed(1)}" text-anchor="${l.anchor}">${l.title ? `<title>${escapeHtml(l.title)}</title>` : ""}${escapeHtml(l.text)}</text>`).join("");
}

export function fmtNum(v, digits) {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  const t = Math.abs(v).toFixed(digits);
  return (v < 0 && Number(t) !== 0 ? MINUS : "") + t;
}

// ---------------------------------------------------------------------------
// Hover
// ---------------------------------------------------------------------------

/**
 * targets: sorted by x (viewBox units): [{ x, marks: [{ y, color }], html }].
 * plot: { top, bottom } in viewBox units (the guide line's extent).
 */
export function attachHover(wrap, svg, viewW, plot, targets) {
  wrap.querySelector(".hv-card")?.remove();
  svg.querySelector(".hv")?.remove();
  if (!targets.length) return;
  const xs = targets.map((t) => t.x);
  svg.insertAdjacentHTML("beforeend",
    `<g class="hv" visibility="hidden"><line class="hv-guide" y1="${plot.top}" y2="${plot.bottom}"/><g class="hv-pts"></g></g>`);
  const g = svg.querySelector(".hv"), guide = g.querySelector(".hv-guide"), ptsG = g.querySelector(".hv-pts");
  const card = document.createElement("div");
  card.className = "hv-card";
  card.hidden = true;
  wrap.appendChild(card);

  const show = (clientX) => {
    const box = svg.getBoundingClientRect();
    if (!box.width) return;
    const scale = box.width / viewW;
    const i = nearestIndex(xs, (clientX - box.left) / scale);
    const t = targets[i];
    guide.setAttribute("x1", t.x);
    guide.setAttribute("x2", t.x);
    ptsG.innerHTML = t.marks.map((m) => `<circle class="hv-point" cx="${t.x}" cy="${m.y}" r="4.5" style="fill:${m.color}"/>`).join("");
    g.setAttribute("visibility", "visible");
    card.innerHTML = typeof t.html === "function" ? t.html() : t.html;
    card.hidden = false;
    const offX = box.left - wrap.getBoundingClientRect().left, offY = box.top - wrap.getBoundingClientRect().top;
    const ys = t.marks.map((m) => m.y * scale);
    const py = ys.length ? (Math.min(...ys) + Math.max(...ys)) / 2 : box.height / 2;
    const span = ys.length ? [Math.min(...ys), Math.max(...ys)] : null;
    card.style.maxWidth = "";
    let pos = placeCard(t.x * scale, py, card.offsetWidth, card.offsetHeight, box.width, box.height, 14, span);
    if (pos.covers && !card.querySelector(".hv-compact")) {          // L2-8 step 3: retry once with compact rows
      card.innerHTML = `<div class="hv-compact">${card.innerHTML}</div>`;
      pos = placeCard(t.x * scale, py, card.offsetWidth, card.offsetHeight, box.width, box.height, 14, span);
    }
    if (pos.covers) {                                                // then narrow it to the larger side (labels ellipsised)
      card.style.maxWidth = `${Math.max(120, Math.max(t.x * scale, box.width - t.x * scale) - 14 - 2)}px`;
      pos = placeCard(t.x * scale, py, card.offsetWidth, card.offsetHeight, box.width, box.height, 14, span);
    }
    card.style.left = `${offX + pos.left}px`;
    card.style.top = `${offY + pos.top}px`;
  };
  const hide = () => { g.setAttribute("visibility", "hidden"); card.hidden = true; };
  svg.addEventListener("pointermove", (e) => show(e.clientX));
  svg.addEventListener("pointerdown", (e) => show(e.clientX));
  svg.addEventListener("pointerleave", (e) => { if (e.pointerType === "mouse") hide(); });
  wrap.addEventListener("keydown", (e) => { if (e.key === "Escape") hide(); });
}

// ---------------------------------------------------------------------------
// Curve chart: yield against maturity
// ---------------------------------------------------------------------------

/**
 * series: [{ label, color, points: [{ years, value, native?, published? }], kind: "main"|"overlay"|"pin"|"compare",
 *            digits, dash? }]. Points marked `published` (default true) get a marker and are snap targets.
 * opts: { width, height, ariaLabel, title(years) -> card heading, nativeDigits }
 */
export function curveChart(wrap, seriesIn, opts = {}) {
  // Decision 93(1): every line's style comes from CURVE_STYLE by its kind (the hover keys use the same dash).
  const series = seriesIn.map((s) => ({ ...s, dash: styleOf(s.kind).dash }));
  const { width, height } = frameSize(wrap, opts.width || 560, opts.height || 320, () => curveChart(wrap, seriesIn, opts));
  const pad = { top: 16, right: 18, bottom: 40, left: 52 };
  const plotW = width - pad.left - pad.right, plotH = height - pad.top - pad.bottom;
  const all = series.flatMap((s) => s.points);
  if (!all.length) { wrap.innerHTML = '<p class="caption">No data.</p>'; return; }
  const xMax = Math.max(...all.map((p) => p.years));
  // Decision 88(5): opts.policy is an array (a single object is still accepted): the page date's entry (no pinDate)
  // draws the shaded band or line; each pinned date's entry draws thin line(s) in the pin's colour and dash.
  const pols = policyList(opts.policy);
  const pagePol = pols.find((q) => !q.pinDate) || null;
  const pinPols = pols.filter((q) => q.pinDate);
  const hlines = opts.hlines || [];
  const levels = (q) => (q.kind === "range" ? [q.lower, q.upper] : [q.value]);
  const polVals = pols.flatMap(levels).concat(hlines.map((h) => h.value));
  const yb = opts.yBounds || null;
  const t = axisTicks(Math.min(...all.map((p) => p.value), ...polVals), Math.max(...all.map((p) => p.value), ...polVals), 5, yb);
  // Decision 137: Linear keeps today's mapping exactly; Log goes through chart_core.maturityScale (lo = the shortest
  // maturity among the chart's series, hi the longest). Display only: every value and hover row is the same on both.
  const logX = opts.xScale === "log";
  const xMin = Math.min(...all.map((p) => p.years));
  const xScale = logX ? maturityScale("log", xMin, xMax, pad.left, pad.left + plotW) : null;
  const x = logX ? xScale : (yrs) => pad.left + (yrs / xMax) * plotW;
  const yRaw = (v) => pad.top + (1 - (v - t.lo) / (t.hi - t.lo)) * plotH;
  const y = (v) => yRaw(clampTo(yb)(v));          // marks and labels stay inside the plot; lines use yRaw and the clip
  const clip = plotClip(pad, plotW, plotH, yb);
  const top = pad.top, bottom = pad.top + plotH;
  const decimals = Math.max(0, -Math.floor(Math.log10(t.step) + 1e-9));
  const grid = t.ticks.map((v) => `<line class="grid" x1="${pad.left}" x2="${pad.left + plotW}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}"/>`
    + `<text class="tick" x="${pad.left - 8}" y="${y(v).toFixed(1)}" dy="0.32em" text-anchor="end">${v.toFixed(decimals)}%</text>`).join("");
  const xt = (logX ? xScale.ticks : maturityTicks(xMax)).map((m) => `<line class="xtick" x1="${x(m).toFixed(1)}" x2="${x(m).toFixed(1)}" y1="${pad.top + plotH}" y2="${pad.top + plotH + 4}"/>`
    + `<text class="tick" x="${x(m).toFixed(1)}" y="${pad.top + plotH + 17}" text-anchor="middle">${tenorLabel(m)}</text>`).join("");
  const order = { pin: 0, overlay: 1, real: 2, aaa: 2, compare: 2, main: 3 };
  const lines = [...series].sort((a, b) => order[a.kind] - order[b.kind]).map((s) => {
    const pts = s.points.map((p) => ({ x: x(p.years), y: yRaw(p.value) }));
    const r = s.points.length > 40 ? 1.6 : 2.4;
    // the page date's published points are circles; a comparison pin's points take its date's shape (decision 93(1))
    const markers = s.marker
      ? s.points.filter((p) => p.marked !== false && !outside(p.value, yb)).map((p) => markerSvg(s.marker, x(p.years), y(p.value), r, s.color)).join("")
      : s.kind === "main" || s.kind === "compare"
        ? s.points.filter((p) => p.published !== false && !outside(p.value, yb)).map((p) => markerSvg("circle", x(p.years), y(p.value), r, s.color)).join("")
        : "";
    // 137 E2: on the log axis the curve is sampled from monotoneAt in years (the function the hover reads), so the drawn
    // line is the same function of maturity on both axes; the linear axis keeps monotonePath unchanged.
    const sorted = [...s.points].sort((a, b) => a.years - b.years);
    const d = logX ? sampledMonotonePath(sorted, x, yRaw) : monotonePath(pts);
    return `<path class="curve curve-${s.kind}" style="${strokeCss(styleOf(s.kind), s.color)}" d="${d}"/>${markers}`;
  }).join("");
  // Chevrons at the edge for every published point outside fixed bounds (decision 90(9)).
  const chevrons = yb ? series.flatMap((s) => outsideRuns(s.points.map((p) => p.value), yb)
    .map(({ i, side }) => chevron(x(s.points[i].years), side, top, bottom, s.color))).join("") : "";
  // End labels (decision 93(2)): each pinned curve, real curve, CPI line and policy rate that carries `end` gets a
  // short label at its right end in dark ink on the halo (90(6)); a line outside fixed bounds gets an edge label
  // instead, so it is never silently hidden (90(9)). The placer stacks them, then cuts the least important to the date.
  const labels = [];
  const xr = pad.left + plotW - 4;
  const endLabel = (v, end, title, x0) => {
    const side = outside(v, yb);
    if (side) labels.push({ cls: "ybound-label", text: `${side === "above" ? "▲" : "▼"} ${end.text}`, title, x: xr, anchor: "end",
      y: side === "above" ? top + 11 : bottom - 4, priority: 9 });
    else labels.push({ cls: "chart-label end-label", text: end.text, short: end.short, priority: end.priority ?? 1, title,
      x: x0, anchor: "end", y: yRaw(v) - 4 });
  };
  for (const s of series.filter((s) => s.end && s.points.length)) {
    const last = s.points.reduce((a, b) => (b.years > a.years ? b : a));
    endLabel(last.value, s.end, s.label, Math.min(x(last.years) - 2, xr));
  }
  for (const h of hlines.filter((h) => h.end)) endLabel(h.value, h.end, h.label, xr);
  for (const q of pols.filter((q) => q.end)) endLabel(q.kind === "range" ? q.upper : q.value, q.end, policyTooltip(q), xr);
  wrap.innerHTML = `<svg class="cv-chart" viewBox="0 0 ${width} ${height}" role="img" aria-label="${escapeHtml(opts.ariaLabel || "Yield curve")}">
      ${grid}<line class="axis" x1="${pad.left}" x2="${pad.left + plotW}" y1="${pad.top + plotH}" y2="${pad.top + plotH}"/>${xt}
      <text class="axis-label" x="${pad.left + plotW / 2}" y="${height - 3}" text-anchor="middle">${escapeHtml(logX ? (opts.xLabel || "maturity").replace(/^maturity/, LOG_CAPTION) : (opts.xLabel || "maturity"))}</text>
      ${clip.defs}<g class="plot"${clip.attr}>
      ${pagePol ? policyShape(pagePol, pad.left, pad.left + plotW, yRaw, pagePol.color || "var(--accent)") : ""}
      ${pinPols.map((q) => policyShape(q, pad.left, pad.left + plotW, yRaw, q.color, q.pinDate)).join("")}
      ${hlines.map((h) => `<line class="hline${h.pinDate ? " hline-pin" : ""}"${h.pinDate ? ` data-pin-overlay="cpi" data-pin="${escapeHtml(h.pinDate)}"` : ""} style="${strokeCss(CURVE_STYLE.cpi, h.color)}" x1="${pad.left}" x2="${pad.left + plotW}" y1="${yRaw(h.value).toFixed(1)}" y2="${yRaw(h.value).toFixed(1)}"/>`).join("")}
      ${lines}
      </g>${chevrons}${labelsSvg(labels, top, bottom)}
    </svg>`;
  const svg = wrap.querySelector("svg");
  // Snap targets: every maturity at which some series has a published point.
  // Decision 107(10), S2: the comparison chart (opts.compareHover) snaps to whole years (and the sub-year points).
  const years = opts.compareHover ? compareSnapYears(series)
    : [...new Set(series.flatMap((s) => s.points.filter((p) => p.published !== false).map((p) => p.years)))].sort((a, b) => a - b);
  // L2-8 step 3 (decision 84(4)): rows from chart_core.hoverRows; main, then pins by date, then overlays, a thin
  // separator between groups; a pin or overlay without the tenor shows "—" (nothing interpolated, decision 21).
  const swatch = (color, dash) => `<svg class="hv-key" width="16" height="8" aria-hidden="true"><line x1="0" y1="4" x2="16" y2="4" style="stroke:${color}${dash ? `;stroke-dasharray:${dash}` : ""}"/></svg>`;
  const targets = years.map((yrs) => {
    const marks = [], rows = [];
    let lastGroup = null;
    for (const r of hoverRows(series, yrs, 1e-9, { interp: !!opts.compareHover, rank: !!opts.compareHover })) {
      if (r.value !== null) marks.push({ y: y(r.value), color: r.color });
      const sep = lastGroup !== null && r.group !== lastGroup ? " hv-sep" : "";
      lastGroup = r.group;
      // decision 108(5): "3.923% interp. native 3.848% interp." where neither is a published value
      const native = r.native !== null ? ` <span class="hv-native">native ${fmtNum(r.native, opts.nativeDigits ?? 2)}%${r.nativeInterp ? " interp." : ""}</span>` : "";
      const interp = r.interp ? ' <span class="hv-native hv-interp">interp.</span>' : "";
      const value = r.value === null ? '<b class="hv-none">—</b>' : `<b>${fmtNum(r.value, r.digits)}%</b>${interp}${native}`;
      rows.push(`<div class="hv-row${r.group === "main" ? "" : " hv-ref"}${sep}" data-group="${r.group}">${swatch(r.color, r.dash)}<span class="hv-lab">${escapeHtml(r.label)}</span>${value}</div>`);
    }
    // The extra block, grouped by date (decision 88(5)): the page date's breakeven, CPI and policy, then each pinned
    // date's, with a thin separator between dates.
    const polValue = (q) => (q.kind === "range" ? `${fmtNum(q.lower, 2)}–${fmtNum(q.upper, 2)}%` : `${fmtNum(q.value, 2)}%`);
    const group = (date) => {
      const out = [];
      if (opts.extraRows) out.push(opts.extraRows(yrs, date));
      for (const h of hlines.filter((h) => (h.pinDate || null) === date)) {
        out.push(`<div class="hv-row hv-ref">${swatch(h.color, h.dash || "4 3")}<span class="hv-lab"${h.title ? ` title="${escapeHtml(h.title)}"` : ""}>${escapeHtml(h.hoverLabel || h.label)}</span><b>${fmtNum(h.value, 2)}%</b></div>`);
      }
      for (const n of (opts.notes || []).filter((n) => (n.pinDate || null) === date)) {   // decision 89(2)
        out.push(`<div class="hv-row hv-ref hv-note"><span class="hv-lab"${n.title ? ` title="${escapeHtml(n.title)}"` : ""}>${escapeHtml(n.label)}</span><b class="hv-none">—</b></div>`);
      }
      for (const q of pols.filter((q) => (q.pinDate || null) === date)) {
        const sw = q.pinDate ? swatch(q.color, q.dash) : '<span class="hv-sw hv-sw-policy"></span>';
        const lab = q.hoverLabel || shortHoverLabel({ kind: "policy", name: q.overlay_label, bank: q.bank });
        out.push(`<div class="hv-row hv-ref">${sw}<span class="hv-lab" title="${escapeHtml(policyTooltip(q))}">${escapeHtml(lab)}</span><b>${polValue(q)}</b></div>`);
      }
      return out.filter(Boolean);
    };
    const groups = [group(null), ...(opts.pinDates || []).map(group)].filter((g) => g.length);
    const extra = groups.flat();
    const extraHtml = groups.map((g, i) => (i ? g.map((r, j) => (j ? r : r.replace('class="hv-row hv-ref"', 'class="hv-row hv-ref hv-sep"'))) : g).join("")).join("");
    const many = rows.length + extra.filter(Boolean).length > 10;      // compact rows keep a full card inside the chart
    const html = `<div class="hv-head">${escapeHtml(opts.title ? opts.title(yrs) : tenorLabel(yrs))}</div>${rows.join("")}`
      + (extraHtml ? `<div class="hv-sep-block">${extraHtml}</div>` : "");
    return { x: x(yrs), marks, html: many ? `<div class="hv-compact">${html}</div>` : html };
  });
  attachHover(wrap, svg, width, { top: pad.top, bottom: pad.top + plotH }, targets);
}

/** A policy rate across a curve chart, in its date's colour (decision 93(1)): a range is a shaded band with thin edges, a
 *  single rate a thin solid line with a small tick at its right end. Its label is an end label. */
function policyShape(pol, x0, x1, y, color, pinDate = null) {
  const data = pinDate ? ` data-pin-overlay="policy" data-pin="${escapeHtml(pinDate)}"` : "";
  if (pol.kind === "range") {
    const b = CURVE_STYLE.policyBand;
    const top = y(pol.upper), bottom = y(pol.lower);
    const edge = (yy) => `<line class="policy-edge" x1="${x0}" x2="${x1}" y1="${yy.toFixed(1)}" y2="${yy.toFixed(1)}" style="stroke:${color};stroke-width:${b.edgeWidth};stroke-opacity:${b.edgeOpacity}"/>`;
    return `<g class="policy-band-g"${data}><rect class="policy-band" x="${x0}" y="${top.toFixed(1)}" width="${(x1 - x0).toFixed(1)}" height="${Math.max(1, bottom - top).toFixed(1)}" style="fill:${color};fill-opacity:${b.fillOpacity}"/>${edge(top)}${edge(bottom)}</g>`;
  }
  const l = CURVE_STYLE.policyLine;
  const yy = y(pol.value);
  return `<g class="policy-line-g"${data}><line class="policy-line" x1="${x0}" x2="${x1}" y1="${yy.toFixed(1)}" y2="${yy.toFixed(1)}" style="${strokeCss(l, color)}"/>`
    + `<line class="policy-tick" x1="${x1}" x2="${x1}" y1="${(yy - l.tick / 2).toFixed(1)}" y2="${(yy + l.tick / 2).toFixed(1)}" style="stroke:${color};stroke-width:${l.width}"/></g>`;
}

// ---------------------------------------------------------------------------
// Time chart: one series against date
// ---------------------------------------------------------------------------

/**
 * dates (ISO, sorted), values. opts: { width, height, color, digits, unit ("%" | " bp"), zero, ariaLabel,
 * label (card heading prefix), compact }.
 */
export function timeChart(wrap, dates, values, opts = {}) {
  const { width, height } = frameSize(wrap, opts.width || 560, opts.height || 240, () => timeChart(wrap, dates, values, opts));
  const compact = !!opts.compact;
  const pad = compact ? { top: 10, right: 12, bottom: 26, left: 44 } : { top: 14, right: 16, bottom: 30, left: 52 };
  const plotW = width - pad.left - pad.right, plotH = height - pad.top - pad.bottom;
  if (!dates.length) { wrap.innerHTML = '<p class="caption">No data in this range.</p>'; return; }
  const t0 = dayMs(dates[0]), t1 = dayMs(dates[dates.length - 1]);
  const x = (iso) => pad.left + (t1 === t0 ? plotW / 2 : ((dayMs(iso) - t0) / (t1 - t0)) * plotW);
  const yb = opts.yBounds || null;
  const t = axisTicks(Math.min(...values), Math.max(...values), compact ? 3 : 5, yb);
  const yRaw = (v) => pad.top + (1 - (v - t.lo) / (t.hi - t.lo)) * plotH;
  const y = (v) => yRaw(clampTo(yb)(v));
  const clip = plotClip(pad, plotW, plotH, yb);
  const decimals = Math.max(0, -Math.floor(Math.log10(t.step) + 1e-9));
  const unit = opts.unit ?? "%";
  const grid = t.ticks.map((v) => `<line class="grid${v === 0 && opts.zero ? " zero" : ""}" x1="${pad.left}" x2="${pad.left + plotW}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}"/>`
    + `<text class="tick" x="${pad.left - 6}" y="${y(v).toFixed(1)}" dy="0.32em" text-anchor="end">${fmtNum(v, decimals)}${unit === "%" ? "%" : ""}</text>`).join("");
  const xt = timeTicks(dates[0], dates[dates.length - 1], compact ? 3 : 7).map((k) => `<line class="xtick" x1="${x(k.iso).toFixed(1)}" x2="${x(k.iso).toFixed(1)}" y1="${pad.top + plotH}" y2="${pad.top + plotH + 4}"/>`
    + `<text class="tick" x="${x(k.iso).toFixed(1)}" y="${pad.top + plotH + 16}" text-anchor="middle">${k.label}</text>`).join("");
  const pts = dates.map((d, i) => ({ x: x(d), y: y(values[i]) }));
  const path = gappedPath(dates, dates.map((d, i) => ({ x: x(d), y: yRaw(values[i]) })), plotW, opts.gapDays ?? 31);
  const chevrons = yb ? outsideRuns(values, yb).map(({ i, side }) => chevron(x(dates[i]), side, pad.top, pad.top + plotH, opts.color || "var(--accent)")).join("") : "";
  wrap.innerHTML = `<svg class="cv-chart time-chart" viewBox="0 0 ${width} ${height}" role="img" aria-label="${escapeHtml(opts.ariaLabel || "Time series")}">
      ${grid}<line class="axis" x1="${pad.left}" x2="${pad.left + plotW}" y1="${pad.top + plotH}" y2="${pad.top + plotH}"/>${xt}
      ${(opts.markers || []).map((m) => `<line class="splice-mark" x1="${x(m.iso).toFixed(1)}" x2="${x(m.iso).toFixed(1)}" y1="${pad.top}" y2="${pad.top + plotH}"/>`
        + `<text class="splice-label" x="${(x(m.iso) + 4).toFixed(1)}" y="${pad.top + 10}">${escapeHtml(m.label)}</text>`).join("")}
      ${clip.defs}<path class="series" style="stroke:${opts.color || "var(--accent)"}" d="${path}"${clip.attr}/>${chevrons}
    </svg>`;
  const svg = wrap.querySelector("svg");
  const targets = pts.map((p, i) => ({
    x: p.x, marks: [{ y: p.y, color: opts.color || "var(--accent)" }],
    html: () => `<div class="hv-head">${escapeHtml(opts.dateLabel ? opts.dateLabel(dates[i]) : dates[i])}</div><div class="hv-row"><span class="hv-lab">${escapeHtml(opts.label || "")}</span><b>${fmtNum(values[i], opts.digits ?? 2)}${unit}</b></div>${opts.rowNote ? `<div class="hv-note">${escapeHtml(opts.rowNote(dates[i]))}</div>` : ""}`,
  }));
  attachHover(wrap, svg, width, { top: pad.top, bottom: pad.top + plotH }, targets);
}

/**
 * Path for a long time series: a new segment wherever consecutive dates are more than `gapDays` apart (a gap in
 * the source, such as the US 30-year from 2002 to 2006, is never bridged), and, when there are many more points
 * than pixels, only the first, lowest, highest and last point of each pixel column (the drawn shape is unchanged).
 */
export function gappedPath(dates, pts, plotW, gapDays = 31) {
  const out = [];
  let run = [];
  const flush = () => { if (run.length) out.push(linePath(thin(run, plotW))); run = []; };
  for (let i = 0; i < pts.length; i++) {
    if (i && (dayMs(dates[i]) - dayMs(dates[i - 1])) / 864e5 > gapDays) flush();
    run.push(pts[i]);
  }
  flush();
  return out.join("");
}

function thin(pts, plotW) {
  if (pts.length <= 3 * plotW) return pts;
  const kept = [];
  let col = null, bucket = [];
  const emit = () => {
    if (!bucket.length) return;
    let lo = bucket[0], hi = bucket[0];
    for (const p of bucket) { if (p.y < lo.y) lo = p; if (p.y > hi.y) hi = p; }
    const set = new Set([bucket[0], lo, hi, bucket[bucket.length - 1]]);
    kept.push(...bucket.filter((p) => set.has(p)));
  };
  for (const p of pts) {
    const c = Math.floor(p.x);
    if (c !== col) { emit(); bucket = []; col = c; }
    bucket.push(p);
  }
  emit();
  return kept;
}

// ---------------------------------------------------------------------------
// Policy-rate chart: monthly averages as step lines, plus an exact target band or line (change dates)
// ---------------------------------------------------------------------------

const monthStartMs = (ym) => Date.parse(`${ym}-01T00:00:00Z`);
const nextMonthMs = (ym) => { const [yy, mm] = ym.split("-").map(Number); return Date.UTC(yy, mm, 1); };

/**
 * months: ["YYYY-MM", ...] (the visible slice); lines: [{ label, color, values (same length), dash? }];
 * steps: [{ kind: "band", lower: {dates, values, end}, upper: {dates, values, end}, label } |
 *         { kind: "line", data: {dates, values, end}, label, color }] drawn exactly at their change dates;
 * opts: { width, height, ariaLabel, partialLast, lastMonth }.
 */
export function policyChart(wrap, months, lines, steps = [], opts = {}) {
  const { width, height } = frameSize(wrap, opts.width || 980, opts.height || 300, () => policyChart(wrap, months, lines, steps, opts));
  const pad = { top: 14, right: 16, bottom: 30, left: 52 };
  const plotW = width - pad.left - pad.right, plotH = height - pad.top - pad.bottom;
  if (!months.length) { wrap.innerHTML = '<p class="caption">No data in this range.</p>'; return; }
  const t0 = monthStartMs(months[0]), t1 = nextMonthMs(months[months.length - 1]);
  const x = (ms) => pad.left + ((ms - t0) / (t1 - t0)) * plotW;
  const isoMs = (iso) => Date.parse(`${iso}T00:00:00Z`);
  // A step series restricted to the window: the value in force at its start, then each change inside it.
  const clip = (d) => {
    const pts = [];
    let before = null;
    d.dates.forEach((iso, i) => {
      const ms = isoMs(iso);
      if (ms <= t0) before = d.values[i];
      else if (ms < t1) pts.push({ ms, v: d.values[i] });
    });
    const endMs = Math.min(t1, d.end ? isoMs(d.end) + 864e5 : t1);
    if (before !== null && (!d.end || isoMs(d.end) >= t0)) pts.unshift({ ms: t0, v: before });
    return { pts, endMs };
  };
  const clipped = steps.map((s) => (s.kind === "band" ? { ...s, lo: clip(s.lower), up: clip(s.upper) } : { ...s, c: clip(s.data) }));
  const vals = lines.flatMap((l) => l.values).concat(clipped.flatMap((s) => (s.kind === "band"
    ? s.lo.pts.map((p) => p.v).concat(s.up.pts.map((p) => p.v)) : s.c.pts.map((p) => p.v))))
    .filter((v) => v !== null && Number.isFinite(v));
  const yb = opts.yBounds || null;
  const t = axisTicks(Math.min(...vals, 0), Math.max(...vals), 5, yb);
  const yRaw = (v) => pad.top + (1 - (v - t.lo) / (t.hi - t.lo)) * plotH;
  const y = (v) => yRaw(clampTo(yb)(v));
  const pclip = plotClip(pad, plotW, plotH, yb);
  const decimals = Math.max(0, -Math.floor(Math.log10(t.step) + 1e-9));
  const grid = t.ticks.map((v) => `<line class="grid${v === 0 ? " zero" : ""}" x1="${pad.left}" x2="${pad.left + plotW}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}"/>`
    + `<text class="tick" x="${pad.left - 6}" y="${y(v).toFixed(1)}" dy="0.32em" text-anchor="end">${fmtNum(v, decimals)}%</text>`).join("");
  const xt = timeTicks(`${months[0]}-01`, `${months[months.length - 1]}-28`, 7).map((k) => `<line class="xtick" x1="${x(isoMs(k.iso)).toFixed(1)}" x2="${x(isoMs(k.iso)).toFixed(1)}" y1="${pad.top + plotH}" y2="${pad.top + plotH + 4}"/>`
    + `<text class="tick" x="${x(isoMs(k.iso)).toFixed(1)}" y="${pad.top + plotH + 16}" text-anchor="middle">${k.label}</text>`).join("");
  const toPx = (pts) => pts.map((p) => ({ x: x(p.ms), y: yRaw(p.v) }));
  const chevrons = yb ? lines.flatMap((l) => outsideRuns(l.values, yb).map(({ i, side }) => chevron(x((monthStartMs(months[i]) + nextMonthMs(months[i])) / 2), side, pad.top, pad.top + plotH, l.color)))
    .concat(clipped.flatMap((st) => (st.kind === "band" ? [st.up, st.lo] : [st.c]).flatMap((c) => outsideRuns(c.pts.map((q) => q.v), yb)
      .map(({ i, side }) => chevron(Math.max(x(c.pts[i].ms), pad.left + 4), side, pad.top, pad.top + plotH, st.kind === "band" ? "var(--muted-line)" : st.color))))).join("") : "";
  const shapes = clipped.map((s) => {
    if (s.kind === "band") {
      if (!s.up.pts.length || !s.lo.pts.length) return "";
      const up = stepPoints(toPx(s.up.pts), x(s.up.endMs));
      const lo = stepPoints(toPx(s.lo.pts), x(s.lo.endMs)).reverse();
      return `<path class="policy-band" d="${linePath(up.concat(lo))}Z"/>`;
    }
    return s.c.pts.length ? `<path class="policy-step" style="stroke:${s.color}" d="${linePath(stepPoints(toPx(s.c.pts), x(s.c.endMs)))}"/>` : "";
  }).join("");
  const linePaths = lines.map((l) => {
    const runs = [];
    let run = [];
    months.forEach((m, i) => {
      const v = l.values[i];
      if (v === null || !Number.isFinite(v)) { if (run.length) runs.push(run); run = []; return; }
      run.push({ ms: monthStartMs(m), v, end: nextMonthMs(m) });
    });
    if (run.length) runs.push(run);
    return runs.map((r) => `<path class="policy-line-m" style="stroke:${l.color}${l.dash ? `;stroke-dasharray:${l.dash}` : ""}" d="${linePath(stepPoints(toPx(r), x(r[r.length - 1].end)))}"/>`).join("");
  }).join("");
  wrap.innerHTML = `<svg class="cv-chart" viewBox="0 0 ${width} ${height}" role="img" aria-label="${escapeHtml(opts.ariaLabel || "Policy rate")}">
      ${grid}<line class="axis" x1="${pad.left}" x2="${pad.left + plotW}" y1="${pad.top + plotH}" y2="${pad.top + plotH}"/>${xt}
      ${pclip.defs}<g class="plot"${pclip.attr}>${shapes}${linePaths}</g>${chevrons}
    </svg>`;
  const svg = wrap.querySelector("svg");
  const targets = months.map((m, i) => {
    const xm = x((monthStartMs(m) + nextMonthMs(m)) / 2);
    const marks = lines.filter((l) => l.values[i] !== null && Number.isFinite(l.values[i])).map((l) => ({ y: y(l.values[i]), color: l.color }));
    return {
      x: xm, marks,
      html: () => {
        const endIso = new Date(nextMonthMs(m) - 864e5).toISOString().slice(0, 10);
        const rows = lines.map((l) => (l.values[i] === null || !Number.isFinite(l.values[i]) ? "" :
          `<div class="hv-row"><span class="hv-sw" style="background:${l.color}"></span><span class="hv-lab">${escapeHtml(l.label)}</span><b>${fmtNum(l.values[i], 2)}%</b></div>`)).join("");
        const inForce = steps.map((s) => {
          const at = (d) => (d.end && endIso > d.end && Date.parse(`${d.end}T00:00:00Z`) < monthStartMs(m) ? null : stepValueAt(d.dates, d.values, endIso));
          if (s.kind === "band") {
            const lo = at(s.lower), up = at(s.upper);
            return lo === null || up === null ? "" : `<div class="hv-row hv-ref"><span class="hv-sw hv-sw-policy"></span><span class="hv-lab">${escapeHtml(s.label)}, month end</span><b>${fmtNum(lo, 2)}–${fmtNum(up, 2)}%</b></div>`;
          }
          const v = at(s.data);
          return v === null ? "" : `<div class="hv-row hv-ref"><span class="hv-sw" style="background:${s.color}"></span><span class="hv-lab">${escapeHtml(s.label)}, month end</span><b>${fmtNum(v, 2)}%</b></div>`;
        }).join("");
        const partial = opts.partialLast && m === opts.lastMonth ? ' <span class="muted">(month to date)</span>' : "";
        return `<div class="hv-head">${escapeHtml(m)}${partial}</div>${rows}${inForce}<div class="hv-note">Lines: monthly averages</div>`;
      },
    };
  });
  attachHover(wrap, svg, width, { top: pad.top, bottom: pad.top + plotH }, targets);
}

// ---------------------------------------------------------------------------
// Multi-series time chart (L2-6b): several lines against date; null values and source gaps are breaks
// ---------------------------------------------------------------------------

/**
 * dates (ISO, sorted); lines: [{ label, color, values (same length, null = no value), dash? }];
 * opts: { width, height, digits, unit, ariaLabel, rowExtra(i) -> html, gapDays }.
 */
export function multiTimeChart(wrap, dates, lines, opts = {}) {
  const { width, height } = frameSize(wrap, opts.width || 560, opts.height || 260, () => multiTimeChart(wrap, dates, lines, opts));
  const pad = { top: 14, right: 16, bottom: 30, left: 52 };
  const plotW = width - pad.left - pad.right, plotH = height - pad.top - pad.bottom;
  const ok = (v) => v !== null && v !== undefined && Number.isFinite(v);
  // decision 183: a line's optional band (lo, hi arrays) counts toward the axis range
  const vals = lines.flatMap((l) => [...l.values.filter(ok), ...(l.lo || []).filter(ok), ...(l.hi || []).filter(ok)]);
  if (!dates.length || !vals.length) { wrap.innerHTML = '<p class="caption">No data in this range.</p>'; return; }
  const t0 = dayMs(dates[0]), t1 = dayMs(dates[dates.length - 1]);
  const x = (iso) => pad.left + (t1 === t0 ? plotW / 2 : ((dayMs(iso) - t0) / (t1 - t0)) * plotW);
  const lo = opts.zeroLine ? Math.min(0, ...vals) : Math.min(...vals);
  const hi = opts.zeroLine ? Math.max(0, ...vals) : Math.max(...vals);
  const yb = opts.yBounds || null;
  const t = axisTicks(lo, hi, 5, yb);
  const yRaw = (v) => pad.top + (1 - (v - t.lo) / (t.hi - t.lo)) * plotH;
  const y = (v) => yRaw(clampTo(yb)(v));
  const clip = plotClip(pad, plotW, plotH, yb);
  const decimals = Math.max(0, -Math.floor(Math.log10(t.step) + 1e-9));
  const unit = opts.unit ?? "%";
  const grid = t.ticks.map((v) => `<line class="grid${v === 0 ? " zero" : ""}" x1="${pad.left}" x2="${pad.left + plotW}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}"/>`
    + `<text class="tick" x="${pad.left - 6}" y="${y(v).toFixed(1)}" dy="0.32em" text-anchor="end">${fmtNum(v, decimals)}${unit === "%" ? "%" : ""}</text>`).join("")
    + (opts.zeroLine ? `<line class="zero-line" x1="${pad.left}" x2="${pad.left + plotW}" y1="${y(0).toFixed(1)}" y2="${y(0).toFixed(1)}"/>` : "");
  const xt = timeTicks(dates[0], dates[dates.length - 1], 7).map((k) => `<line class="xtick" x1="${x(k.iso).toFixed(1)}" x2="${x(k.iso).toFixed(1)}" y1="${pad.top + plotH}" y2="${pad.top + plotH + 4}"/>`
    + `<text class="tick" x="${x(k.iso).toFixed(1)}" y="${pad.top + plotH + 16}" text-anchor="middle">${k.label}</text>`).join("");
  const barW = Math.max(1, Math.min(6, (plotW / Math.max(1, dates.length)) * 0.8));
  const paths = lines.map((l) => {
    if (l.bars) {   // decision 180: a series drawn as bars from zero (the standing repo operations' daily use)
      const y0 = y(0);
      return `<g class="bars" style="fill:${l.color}">` + l.values.map((v, i) => (ok(v) && v !== 0
        ? `<rect x="${(x(dates[i]) - barW / 2).toFixed(1)}" y="${Math.min(y(v), y0).toFixed(1)}" width="${barW.toFixed(1)}" height="${Math.abs(y0 - y(v)).toFixed(1)}"/>`
        : "")).join("") + "</g>";
    }
    // A run ends at a missing value (unless the line asks to connect across them, decision 180: a value missing on
    // the other series' calendar is skipped, never filled); inside a run, gappedPath breaks at gaps of more than gapDays.
    const segs = [];
    let ds = [], ps = [];
    const flush = () => { if (ps.length) segs.push(gappedPath(ds, ps, plotW, opts.gapDays ?? 31)); ds = []; ps = []; };
    l.values.forEach((v, i) => {
      if (!ok(v)) { if (!l.connect) flush(); return; }
      ds.push(dates[i]);
      ps.push({ x: x(dates[i]), y: yRaw(v) });
    });
    flush();
    return `<path class="series" style="stroke:${l.color}${l.dash ? `;stroke-dasharray:${l.dash}` : ""}" d="${segs.join("")}"/>`;
  }).join("");
  // decision 183: a shaded band (a confidence interval) under a line, broken where either bound is missing
  const bands = lines.filter((l) => l.lo && l.hi).map((l) => {
    let d = "", run = [];
    const flush = () => {
      if (run.length > 1) d += "M" + run.map((i) => `${x(dates[i]).toFixed(1)},${yRaw(l.hi[i]).toFixed(1)}`).join("L")
        + "L" + run.slice().reverse().map((i) => `${x(dates[i]).toFixed(1)},${yRaw(l.lo[i]).toFixed(1)}`).join("L") + "Z";
      run = [];
    };
    l.values.forEach((_, i) => { if (ok(l.lo[i]) && ok(l.hi[i])) run.push(i); else flush(); });
    flush();
    return `<path class="band" style="fill:${l.color};fill-opacity:0.14;stroke:none" d="${d}"/>`;
  }).join("");
  const marks = (opts.markers || []).filter((m) => m.date >= dates[0] && m.date <= dates[dates.length - 1])
    .map((m) => `<line class="splice-mark" x1="${x(m.date).toFixed(1)}" x2="${x(m.date).toFixed(1)}" y1="${pad.top}" y2="${pad.top + plotH}"/>`
      + (x(m.date) > pad.left + plotW / 2
        ? `<text class="chart-label" x="${(x(m.date) - 4).toFixed(1)}" y="${pad.top + 11}" text-anchor="end">${escapeHtml(m.label)}</text>`
        : `<text class="chart-label" x="${(x(m.date) + 4).toFixed(1)}" y="${pad.top + 11}">${escapeHtml(m.label)}</text>`)).join("");
  wrap.innerHTML = `<svg class="cv-chart time-chart" viewBox="0 0 ${width} ${height}" role="img" aria-label="${escapeHtml(opts.ariaLabel || "Time series")}">
      ${grid}<line class="axis" x1="${pad.left}" x2="${pad.left + plotW}" y1="${pad.top + plotH}" y2="${pad.top + plotH}"/>${xt}${clip.defs}<g class="plot"${clip.attr}>${bands}${paths}</g>${marks}${yb ? lines.flatMap((l) => outsideRuns(l.values, yb).map(({ i, side }) => chevron(x(dates[i]), side, pad.top, pad.top + plotH, l.color))).join("") : ""}
    </svg>`;
  const svg = wrap.querySelector("svg");
  const targets = dates.map((d, i) => ({
    x: x(d),
    marks: lines.filter((l) => ok(l.values[i])).map((l) => ({ y: y(l.values[i]), color: l.color })),
    html: () => `<div class="hv-head">${escapeHtml(d)}</div>` + lines.map((l) => `<div class="hv-row"><span class="hv-sw" style="background:${l.color}"></span><span class="hv-lab">${escapeHtml(l.label)}</span><b>${ok(l.values[i]) ? `${fmtNum(l.values[i], opts.digits ?? 2)}${unit}` : "—"}</b></div>`).join("")
      + (opts.rowExtra ? opts.rowExtra(i) : ""),
  }));
  attachHover(wrap, svg, width, { top: pad.top, bottom: pad.top + plotH }, targets);
}
