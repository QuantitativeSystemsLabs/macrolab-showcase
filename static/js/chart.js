// Growth-of-$100 chart: hand-built inline SVG (no chart library), spec Section 7.
// Markup is written into the page's <svg> element, which the browser parses as SVG.

const DAY_MS = 86400000;
const TWO_YEARS_MS = 2 * 365.25 * DAY_MS;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function toTime(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  return Date.UTC(y, m - 1, d);
}

/** Round step for about `count` axis ticks between lo and hi. */
function niceStep(lo, hi, count) {
  const raw = (hi - lo) / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const norm = raw / mag;
  const nice = norm < 1.5 ? 1 : norm < 3 ? 2 : norm < 7 ? 5 : 10;
  return nice * mag;
}

/** X-axis ticks (decision 6): month ticks on windows under two years, year ticks otherwise. */
function xTicks(t0, t1, width) {
  const ticks = [];
  const start = new Date(t0);
  if (t1 - t0 < TWO_YEARS_MS) {
    const maxLabels = Math.max(3, Math.floor(width / 64));
    const months = Math.round((t1 - t0) / (30.44 * DAY_MS)) + 1;
    const every = Math.max(1, Math.ceil(months / maxLabels));
    let y = start.getUTCFullYear();
    let m = start.getUTCMonth() + 1;
    if (m > 11) { m = 0; y += 1; }
    for (let i = 0; ; i++) {
      const t = Date.UTC(y, m, 1);
      if (t > t1) break;
      if (t >= t0 && i % every === 0) {
        const label = m === 0 ? `Jan ’${String(y).slice(2)}` : MONTHS[m];
        ticks.push({ t, label });
      }
      m += 1;
      if (m > 11) { m = 0; y += 1; }
    }
  } else {
    const y0 = start.getUTCFullYear() + 1;
    const y1 = new Date(t1).getUTCFullYear();
    const maxLabels = Math.max(3, Math.floor(width / 56));
    const every = Math.max(1, Math.ceil((y1 - y0 + 1) / maxLabels));
    for (let y = y0; y <= y1; y++) {
      if ((y - y0) % every === 0) ticks.push({ t: Date.UTC(y, 0, 1), label: String(y) });
    }
  }
  return ticks;
}

/** animate: draw the line on load; false when redrawing after an edit or a resize. */
import { yBounds } from "./chart_controls.js";
import { plotClip, chevronsFor } from "./bounds_svg.js";

/** 206(1): the holdout band (a revealed holdout of a saved portfolio) as an SVG rectangle and its label, clipped to
 *  the chart's dates; "" when there is none or it lies outside the chart. */
export function holdoutBand(holdout, t0, t1, x, top, plotH) {
  if (!holdout || !holdout.from || !holdout.to) return "";
  const a = Math.max(toTime(holdout.from), t0), b = Math.min(toTime(holdout.to), t1);
  if (!(b > a)) return "";
  const xa = x(a), xb = x(b);
  const when = String(holdout.revealed_utc || "").slice(0, 10);
  return `<g class="holdout-band"><rect x="${xa.toFixed(2)}" y="${top}" width="${(xb - xa).toFixed(2)}" ` +
    `height="${plotH}"/><text class="holdout-label" x="${(xa + 4).toFixed(2)}" y="${top + 12}">holdout, revealed ` +
    `${when}</text></g>`;
}

export function drawChart(svg, growth, animateLine = true, holdout = null) {
  const yb = yBounds("fund-growth");      // decision 92(5): fixed bounds in $ of the growth of $100
  const width = Math.max(320, svg.clientWidth || 960);
  const height = svg.clientHeight || 340;
  const pad = { top: 16, right: 8, bottom: 28, left: 48 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;

  const times = growth.dates.map(toTime);
  const values = growth.wealth;
  const t0 = times[0];
  const t1 = times[times.length - 1];
  let lo = yb ? yb.min : Math.min(100, ...values);
  let hi = yb ? yb.max : Math.max(100, ...values);
  const step = niceStep(lo, hi, 4);
  if (!yb) {
    lo = Math.floor(lo / step) * step;
    hi = Math.ceil(hi / step) * step;
    if (hi === lo) hi = lo + step;
  }

  const x = (t) => pad.left + ((t - t0) / Math.max(1, t1 - t0)) * plotW;
  const y = (v) => pad.top + (1 - (v - lo) / (hi - lo)) * plotH;

  let line = "";
  for (let i = 0; i < values.length; i++) {
    line += `${i ? "L" : "M"}${x(times[i]).toFixed(2)},${y(values[i]).toFixed(2)}`;
  }
  const bottom = (pad.top + plotH).toFixed(2);
  const area = `${line}L${x(t1).toFixed(2)},${bottom}L${x(t0).toFixed(2)},${bottom}Z`;

  const grid = [];
  for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + 1e-9; v += step) {
    const yy = y(v).toFixed(2);
    grid.push(`<line x1="${pad.left}" x2="${pad.left + plotW}" y1="${yy}" y2="${yy}"/>`);
    grid.push(`<text class="tick" x="${pad.left - 8}" y="${yy}" dy="0.32em" text-anchor="end">$${Math.round(v)}</text>`);
  }
  const xt = xTicks(t0, t1, plotW).map(({ t, label }) =>
    `<text class="tick" x="${x(t).toFixed(2)}" y="${height - 6}" text-anchor="middle">${label}</text>`);
  const base = y(100).toFixed(2);
  const clip = plotClip(pad, plotW, plotH, yb);
  const chevrons = chevronsFor(times.map((t) => x(t)), values, yb, pad.top, pad.top + plotH, "#844C4C");
  const inRange = !yb || (100 >= yb.min && 100 <= yb.max);

  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.innerHTML = `
    <defs>
      <linearGradient id="area-fill" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="#844C4C" stop-opacity="0.28"/>
        <stop offset="100%" stop-color="#844C4C" stop-opacity="0"/>
      </linearGradient>
    </defs>${clip.defs}
    ${holdoutBand(holdout, t0, t1, x, pad.top, plotH)}
    <g class="grid">${grid.filter((g) => g.startsWith("<line")).join("")}</g>
    ${grid.filter((g) => g.startsWith("<text")).join("")}
    ${inRange ? `<line class="base" x1="${pad.left}" x2="${pad.left + plotW}" y1="${base}" y2="${base}"/>` : ""}
    <g${clip.attr}><path class="area" d="${area}" fill="url(#area-fill)"/>
    <path class="line" d="${line}"/></g>${chevrons}
    ${xt.join("")}`;

  // The line draws itself on load. Skipped when the reader prefers reduced motion, or when the
  // page is not visible (browsers pause animations in background tabs, which would leave the
  // line undrawn until the tab is shown).
  const path = svg.querySelector(".line");
  const animate = animateLine && !window.matchMedia("(prefers-reduced-motion: reduce)").matches
    && document.visibilityState === "visible" && path.animate && path.getTotalLength;
  if (animate) {
    const length = path.getTotalLength();
    path.style.strokeDasharray = `${length}`;
    const run = path.animate(
      [{ strokeDashoffset: length }, { strokeDashoffset: 0 }],
      { duration: 1400, easing: "cubic-bezier(.4,0,.2,1)" },
    );
    run.onfinish = run.oncancel = () => { path.style.strokeDasharray = ""; };
  } else {
    svg.querySelector(".area").style.animation = "none";
    svg.querySelector(".area").style.opacity = "1";
  }
}
