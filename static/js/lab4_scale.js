// Lab 4 page (brief lab4-page item 4; chapter 1.1): the charts' geometry, and nothing else. Every number drawn comes
// from a page-data file or an event file; the only arithmetic in the page's JavaScript is here: scaling an axis
// (value to pixel), placing ticks and laying out marks. tests/test_lab4_page_web.py lists every arithmetic operation in
// static/js/lab4*.js and allows it only inside the functions named in SCALING below.
import { escapeHtml as esc } from "./format.js";

export const SCALING = ["linear", "logScale", "niceTicks", "logTicks", "dateTicks", "frame", "axisX", "axisY",
  "intervalChart", "ladderChart", "barsChart", "lineChart", "scatterChart", "candleChart", "poolChart",
  "depthChart", "tickLabel", "extent", "dateMs", "padExtent", "ordinal", "barWidth", "heatColours", "thirdsChart"];

const W = 640;
const M = { l: 70, r: 18, t: 14, b: 38 };

export function linear(d0, d1, r0, r1) {
  const span = d1 - d0 || 1;
  return (v) => r0 + ((v - d0) / span) * (r1 - r0);
}

export function logScale(d0, d1, r0, r1) {
  const a = Math.log10(d0), b = Math.log10(d1);
  return (v) => r0 + ((Math.log10(Math.max(v, d0)) - a) / (b - a)) * (r1 - r0);
}

export function extent(values) {
  const v = values.filter((x) => x !== null && x !== undefined && Number.isFinite(x));
  if (!v.length) return [0, 1];
  return [Math.min(...v), Math.max(...v)];
}

export function padExtent(lo, hi, frac = 0.06) {
  if (hi === lo) return [lo - 1, hi + 1];
  const p = (hi - lo) * frac;
  return [lo - p, hi + p];
}

export function niceTicks(lo, hi, n = 5) {
  const raw = (hi - lo) / n;
  const mag = 10 ** Math.floor(Math.log10(raw || 1));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) || mag * 10;
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) out.push(Math.abs(v) < step * 1e-9 ? 0 : v);
  return out;
}

export function logTicks(lo, hi) {
  const out = [];
  for (let e = Math.ceil(Math.log10(lo)); e <= Math.floor(Math.log10(hi)); e += 1) out.push(10 ** e);
  return out;
}

export function dateMs(iso) {
  return Date.parse(`${String(iso).slice(0, 10)}T00:00:00Z`);
}

export function dateTicks(lo, hi) {
  const y0 = new Date(lo).getUTCFullYear(), y1 = new Date(hi).getUTCFullYear();
  const step = Math.max(1, Math.ceil((y1 - y0) / 8));
  const out = [];
  for (let y = y0; y <= y1; y += step) out.push(Date.UTC(y, 0, 1));
  return out.filter((t) => t >= lo && t <= hi);
}

export function tickLabel(v) {
  const a = Math.abs(v);
  const s = a === 0 ? "0" : a >= 1000 ? v.toFixed(0) : a >= 10 ? v.toFixed(1) : a >= 1 ? v.toFixed(2) : a >= 0.01 ? v.toFixed(3) : v.toPrecision(2);
  return s.replace("-", "−");
}

export function ordinal(i) { return i + 1; }

export function barWidth(x, a, b) { return Math.max(1, x(b) - x(a) - 1); }

export function frame(h, left = M.l) {
  return { w: W, h, x0: left, x1: W - M.r, y0: h - M.b, y1: M.t };
}

export function axisX(f, x, ticks, label, fmt = tickLabel) {
  let s = `<line class="ax" x1="${f.x0}" x2="${f.x1}" y1="${f.y0}" y2="${f.y0}"/>`;
  for (const t of ticks) {
    const px = x(t);
    s += `<line class="tk" x1="${px}" x2="${px}" y1="${f.y0}" y2="${f.y0 + 4}"/><text class="tl" x="${px}" y="${f.y0 + 16}" text-anchor="middle">${esc(fmt(t))}</text>`;
  }
  if (label) s += `<text class="al" x="${(f.x0 + f.x1) / 2}" y="${f.h - 4}" text-anchor="middle">${esc(label)}</text>`;
  return s;
}

export function axisY(f, y, ticks, label, fmt = tickLabel) {
  let s = `<line class="ax" x1="${f.x0}" x2="${f.x0}" y1="${f.y0}" y2="${f.y1}"/>`;
  for (const t of ticks) {
    const py = y(t);
    s += `<line class="gr" x1="${f.x0}" x2="${f.x1}" y1="${py}" y2="${py}"/><text class="tl" x="${f.x0 - 6}" y="${py + 4}" text-anchor="end">${esc(fmt(t))}</text>`;
  }
  if (label) s += `<text class="al" x="12" y="${(f.y0 + f.y1) / 2}" text-anchor="middle" transform="rotate(-90 12 ${(f.y0 + f.y1) / 2})">${esc(label)}</text>`;
  return s;
}

const svg = (f, inner, title) =>
  `<svg class="l4-chart" viewBox="0 0 ${f.w} ${f.h}" role="img" aria-label="${esc(title || "chart")}">${inner}</svg>`;

/** Rows of a value with its interval (P0, P2, P5): a dot, a bar from lo to hi, a zero line and reference lines. */
export function intervalChart(rows, { refs = [], xlabel = "R", title = "" } = {}) {
  const longest = Math.max(0, ...rows.map((r) => String(r.label).length));
  const f = frame(Math.max(80, 30 * rows.length + 52), Math.max(M.l, 6.6 * longest + 16));
  const vals = rows.flatMap((r) => [r.value, r.lo, r.hi]).concat(refs.map((r) => r.at), [0]);
  const [lo, hi] = padExtent(...extent(vals));
  const x = linear(lo, hi, f.x0, f.x1);
  let s = axisX(f, x, niceTicks(lo, hi), xlabel);
  s += `<line class="zero" x1="${x(0)}" x2="${x(0)}" y1="${f.y1}" y2="${f.y0}"/>`;
  for (const r of refs) s += `<line class="ref" x1="${x(r.at)}" x2="${x(r.at)}" y1="${f.y1}" y2="${f.y0}"/><text class="rl" x="${x(r.at) + 4}" y="${f.y1 + 10}">${esc(r.label)}</text>`;
  rows.forEach((r, i) => {
    const py = f.y1 + 22 + i * 30;
    s += `<text class="rowl" x="${f.x0 - 8}" y="${py + 4}" text-anchor="end">${esc(r.label)}</text>`;
    if (r.lo !== null && r.lo !== undefined && r.hi !== null && r.hi !== undefined)
      s += `<line class="ci${r.muted ? " muted" : ""}" x1="${x(r.lo)}" x2="${x(r.hi)}" y1="${py}" y2="${py}"/>`;
    if (r.value !== null && r.value !== undefined) s += `<circle class="pt${r.muted ? " muted" : ""}" cx="${x(r.value)}" cy="${py}" r="4"><title>${esc(r.tip || "")}</title></circle>`;
  });
  return svg(f, s, title);
}

/** P1: each carried gate's p as a dot against its Holm step (a tick), on a log axis; gates after the stop greyed. */
export function ladderChart(rows, { title = "" } = {}) {
  const f = frame(Math.max(90, 30 * rows.length + 56));
  const x = logScale(1e-4, 1, f.x0, f.x1);
  let s = axisX(f, x, logTicks(1e-4, 1), "p: share of no-edge worlds this strong (log scale)", (t) => (t >= 0.01 ? String(t) : t.toExponential(0)));
  rows.forEach((r, i) => {
    const py = f.y1 + 18 + i * 30;
    s += `<text class="rowl" x="${f.x0 - 8}" y="${py + 4}" text-anchor="end">${esc(r.label)}</text>`;
    s += `<line class="step" x1="${x(r.step)}" x2="${x(r.step)}" y1="${py - 9}" y2="${py + 9}"><title>${esc(r.stepTip)}</title></line>`;
    s += `<circle class="pt${r.rejected ? " pass" : ""}${r.after ? " muted" : ""}" cx="${x(r.p)}" cy="${py}" r="5"><title>${esc(r.tip)}</title></circle>`;
  });
  return svg(f, s, title);
}

/** Histograms (P3, P8, P10): bars from edges and counts; an optional vertical marker, a shaded tail beyond it and a
 *  band of counts (P10's binomial band as a horizontal strip). */
export function barsChart(hist, { marker = null, markerLabel = "", shadeFrom = null, xlabel = "", ylabel = "count",
  band = null, title = "" } = {}) {
  const f = frame(220);
  const e = hist.edges || [];
  const c = hist.counts || [];
  const xs = [e[0], e.at(-1)].concat(marker === null ? [] : [marker]);
  const [lo, hi] = extent(xs);
  const x = linear(lo, hi, f.x0, f.x1);
  const top = Math.max(1, ...c, ...(band ? band : []));
  const y = linear(0, top * 1.08, f.y0, f.y1);
  let s = axisX(f, x, niceTicks(lo, hi), xlabel) + axisY(f, y, niceTicks(0, top * 1.08, 4), ylabel);
  if (band) s += `<rect class="band" x="${f.x0}" width="${f.x1 - f.x0}" y="${y(band[1])}" height="${y(band[0]) - y(band[1])}"><title>expected range ${band[0]} to ${band[1]}</title></rect>`;
  c.forEach((n, i) => {
    const shaded = shadeFrom !== null && e[i] >= shadeFrom;
    s += `<rect class="bar${shaded ? " tail" : ""}" x="${x(e[i])}" y="${y(n)}" width="${barWidth(x, e[i], e[i + 1])}" height="${f.y0 - y(n)}"><title>${esc(`${tickLabel(e[i])} to ${tickLabel(e[i + 1])}: ${n}`)}</title></rect>`;
  });
  if (marker !== null) s += `<line class="mark" x1="${x(marker)}" x2="${x(marker)}" y1="${f.y1}" y2="${f.y0}"/><text class="rl" x="${x(marker) + 4}" y="${f.y1 + 12}">${esc(markerLabel)}</text>`;
  return svg(f, s, title);
}

/** Lines (P5's cumulative d, P9's account paths, P10's power curve): series of [x, y] with x a date or a number. */
export function lineChart(series, { dates = false, xlabel = "", ylabel = "", refs = [], marks = [], points = [],
  band = null, title = "" } = {}) {
  const f = frame(240);
  const X = (v) => (dates ? dateMs(v) : v);
  const allx = series.flatMap((s) => s.points.map((p) => X(p[0]))).concat(points.map((p) => X(p[0])));
  const ally = series.flatMap((s) => s.points.map((p) => p[1])).concat(refs.map((r) => r.at), points.map((p) => p[1]),
    band ? band.flatMap((b) => [b[1], b[5]]) : []);
  const [xl, xh] = extent(allx);
  const [yl, yh] = padExtent(...extent(ally));
  const x = linear(xl, xh, f.x0, f.x1);
  const y = linear(yl, yh, f.y0, f.y1);
  let s = axisX(f, x, dates ? dateTicks(xl, xh) : niceTicks(xl, xh), xlabel, dates ? (t) => String(new Date(t).getUTCFullYear()) : tickLabel);
  s += axisY(f, y, niceTicks(yl, yh, 4), ylabel);
  for (const r of refs) s += `<line class="ref" x1="${f.x0}" x2="${f.x1}" y1="${y(r.at)}" y2="${y(r.at)}"/><text class="rl" x="${f.x1 - 4}" y="${y(r.at) - 4}" text-anchor="end">${esc(r.label)}</text>`;
  if (band && band.length) {                          // [date, p05, p25, p50, p75, p95]: two areas behind the lines
    for (const [lo, hi, cls] of [[1, 5, "band90"], [2, 4, "band50"]]) {
      const up = band.map((b) => `${x(X(b[0])).toFixed(1)},${y(b[hi]).toFixed(1)}`);
      const down = band.slice().reverse().map((b) => `${x(X(b[0])).toFixed(1)},${y(b[lo]).toFixed(1)}`);
      s += `<polygon class="${cls}" points="${up.concat(down).join(" ")}"/>`;
    }
  }
  for (const se of series) {
    const d = se.points.map((p, i) => `${i ? "L" : "M"}${x(X(p[0])).toFixed(1)},${y(p[1]).toFixed(1)}`).join("");
    s += `<path class="ln ${se.cls || ""}" d="${d}"><title>${esc(se.label)}</title></path>`;
  }
  for (const p of points) s += `<circle class="pt sim" cx="${x(X(p[0]))}" cy="${y(p[1])}" r="3.5"><title>${esc(p[2] || "")}</title></circle>`;
  for (const m of marks) s += `<line class="mark ${m.cls || ""}" x1="${x(X(m.at))}" x2="${x(X(m.at))}" y1="${f.y1}" y2="${f.y0}"><title>${esc(m.label)}</title></line>`;
  return svg(f, s, title);
}

/** Scatter with the identity line (P8: R against m_i; P10: Q-Q against uniform). No fitted line. */
export function scatterChart(points, { xlabel = "", ylabel = "", identity = true, square = false, title = "" } = {}) {
  const f = frame(square ? 320 : 260);
  let [xl, xh] = padExtent(...extent(points.map((p) => p[0])), 0.03);
  let [yl, yh] = padExtent(...extent(points.map((p) => p[1])), 0.03);
  if (square) { xl = 0; xh = 1; yl = 0; yh = 1; }
  const x = linear(xl, xh, f.x0, f.x1);
  const y = linear(yl, yh, f.y0, f.y1);
  let s = axisX(f, x, niceTicks(xl, xh), xlabel) + axisY(f, y, niceTicks(yl, yh, 4), ylabel);
  if (identity) {
    const a = Math.max(xl, yl), b = Math.min(xh, yh);
    s += `<line class="ref" x1="${x(a)}" y1="${y(a)}" x2="${x(b)}" y2="${y(b)}"/>`;
  }
  for (const p of points) s += `<circle class="dot" cx="${x(p[0]).toFixed(1)}" cy="${y(p[1]).toFixed(1)}" r="1.8"/>`;
  return svg(f, s, title);
}

/** P7, top: the event's 2-hour bars over its window with the level, entry, stop and target as lines and the sweep hour,
 *  sweep candle, reclaim and trigger as marks. */
export function candleChart(bars, lines, marks, { title = "" } = {}) {
  const f = frame(300);
  const t = bars.map((b) => Date.parse(`${b.bar_start}Z`));
  const t1 = bars.map((b) => Date.parse(`${b.bar_end}Z`));
  const [xl, xh] = extent(t.concat(t1));
  const pr = bars.flatMap((b) => [Number(b.high), Number(b.low)]).concat(lines.map((l) => l.at));
  const [yl, yh] = padExtent(...extent(pr), 0.05);
  const x = linear(xl, xh, f.x0, f.x1);
  const y = linear(yl, yh, f.y0, f.y1);
  let s = axisY(f, y, niceTicks(yl, yh, 5), "price (points)");
  s += `<line class="ax" x1="${f.x0}" x2="${f.x1}" y1="${f.y0}" y2="${f.y0}"/><text class="al" x="${(f.x0 + f.x1) / 2}" y="${f.h - 2}" text-anchor="middle">time (New York)</text>`;
  const days = [...new Set(bars.map((b) => b.bar_start.slice(0, 10)))];
  for (const d of days) {
    const px = x(Date.parse(`${d}T00:00Z`));
    if (px >= f.x0) s += `<line class="tk" x1="${px}" x2="${px}" y1="${f.y0}" y2="${f.y0 + 4}"/><text class="tl" x="${px}" y="${f.y0 + 16}" text-anchor="middle">${esc(d.slice(5))}</text>`;
  }
  bars.forEach((b, i) => {
    const o = Number(b.open), c = Number(b.close), cx = (x(t[i]) + x(t1[i])) / 2, w = Math.max(1.5, (x(t1[i]) - x(t[i])) * 0.6);
    s += `<line class="wick" x1="${cx}" x2="${cx}" y1="${y(Number(b.high))}" y2="${y(Number(b.low))}"/>`;
    s += `<rect class="body ${c >= o ? "up" : "down"}" x="${cx - w / 2}" width="${w}" y="${y(Math.max(o, c))}" height="${Math.max(1, Math.abs(y(o) - y(c)))}"><title>${esc(`${b.bar_start} to ${b.bar_end}: open ${b.open}, high ${b.high}, low ${b.low}, close ${b.close}`)}</title></rect>`;
  });
  for (const l of lines) s += `<line class="lv ${l.cls}" x1="${f.x0}" x2="${f.x1}" y1="${y(l.at)}" y2="${y(l.at)}"/><text class="rl" x="${f.x1 - 2}" y="${y(l.at) - 3}" text-anchor="end">${esc(l.label)}</text>`;
  marks.forEach((m, i) => {
    const px = x(Date.parse(`${m.at}Z`));
    s += `<line class="mark ${m.cls}" x1="${px}" x2="${px}" y1="${f.y1}" y2="${f.y0}"/><text class="rl" x="${px + 3}" y="${f.y1 + 10 + i * 11}">${esc(m.label)}</text>`;
  });
  return svg(f, s, title);
}

/** P7, below: the pool's 25 entries as dots at their entry times with their R_net; the event's R_net and m_i as lines. */
export function poolChart(pool, eventR, m, { title = "" } = {}) {
  const f = frame(220);
  const t = pool.map((p) => Date.parse(`${p.entry_time}Z`));
  const [xl, xh] = padExtent(...extent(t), 0.04);
  const [yl, yh] = padExtent(...extent(pool.map((p) => Number(p.r_net)).concat([eventR, m, 0])), 0.08);
  const x = linear(xl, xh, f.x0, f.x1);
  const y = linear(yl, yh, f.y0, f.y1);
  let s = axisY(f, y, niceTicks(yl, yh, 4), "R after costs");
  s += `<line class="ax" x1="${f.x0}" x2="${f.x1}" y1="${f.y0}" y2="${f.y0}"/><text class="al" x="${(f.x0 + f.x1) / 2}" y="${f.h - 4}" text-anchor="middle">25 comparison entries (the pool), at their entry times</text>`;
  s += `<line class="ref ev" x1="${f.x0}" x2="${f.x1}" y1="${y(eventR)}" y2="${y(eventR)}"/><text class="rl" x="${f.x1 - 2}" y="${y(eventR) - 3}" text-anchor="end">the event's result</text>`;
  s += `<line class="ref mi" x1="${f.x0}" x2="${f.x1}" y1="${y(m)}" y2="${y(m)}"/><text class="rl" x="${f.x0 + 4}" y="${y(m) - 3}">the pool's mean</text>`;
  pool.forEach((p, i) => { s += `<circle class="pt" cx="${x(t[i])}" cy="${y(Number(p.r_net))}" r="4"><title>${esc(`${p.entry_time}: ${p.r_net}`)}</title></circle>`; });
  return svg(f, s, title);
}

/** P4: D at each logged depth for one gate and the half-of-D-at-0.10 line its neighbours must clear (A2(11)); the
 *  halving is the line's placement on the axis. */
export function depthChart(points, d10, { title = "" } = {}) {
  const half = d10 === null || d10 === undefined ? null : d10 / 2;
  const f = frame(200);
  const xs = [0.05, 0.10, 0.15, 0.20];
  const x = linear(0.025, 0.225, f.x0, f.x1);
  const [yl, yh] = padExtent(...extent(points.map((p) => p[1]).concat([0, half])), 0.1);
  const y = linear(yl, yh, f.y0, f.y1);
  let s = axisX(f, x, xs, "sweep depth d (fraction of ATR)", (t) => t.toFixed(2)) + axisY(f, y, niceTicks(yl, yh, 4), "D (R)");
  s += `<line class="zero" x1="${f.x0}" x2="${f.x1}" y1="${y(0)}" y2="${y(0)}"/>`;
  if (half !== null) s += `<line class="ref" x1="${f.x0}" x2="${f.x1}" y1="${y(half)}" y2="${y(half)}"/><text class="rl" x="${f.x1 - 2}" y="${y(half) - 3}" text-anchor="end">half of D at 0.10</text>`;
  for (const p of points) if (p[1] !== null) s += `<circle class="pt${p[2] ? " pass" : ""}" cx="${x(p[0])}" cy="${y(p[1])}" r="5"/>`;
  return svg(f, s, title);
}

/** Brief h001-a15 (P4's v x depth grids, P11's year table): a fill colour per value, a diverging scale symmetric about 0
 *  over the values shown (blue above 0, orange-red below, white at 0); null stays blank. Layout only: the values are read. */
export function heatColours(values) {
  const flat = values.flat().filter((v) => v !== null && v !== undefined && Number.isFinite(v));
  const m = Math.max(1e-12, ...flat.map((v) => Math.abs(v)));
  const mix = (a, b, k) => Math.round(a + (b - a) * k);
  const col = (v) => {
    if (v === null || v === undefined || !Number.isFinite(v)) return "";
    const k = Math.min(1, Math.abs(v) / m);
    const end = v >= 0 ? [11, 61, 145] : [194, 65, 12];
    return `rgb(${mix(255, end[0], k)}, ${mix(255, end[1], k)}, ${mix(255, end[2], k)})`;
  };
  const ink = (v) => (v !== null && v !== undefined && Number.isFinite(v) && Math.abs(v) / m > 0.55 ? "#FFFFFF" : "#1A1816");
  return values.map((row) => row.map((v) => ({ fill: col(v), ink: ink(v) })));
}

/** Brief h001-a15 (P11): each gate's mean scaled month in TSMOM's worst, middle and best third, grouped bars with a
 *  standard-error whisker (mean ± se), and the no-edge band's 5th to 95th percentile behind each bar. */
export function thirdsChart(groups, { title = "" } = {}) {
  const longest = Math.max(0, ...groups.map((g) => String(g.label).length));
  const f = frame(Math.max(120, 40 * groups.length + 60), Math.max(M.l, 6.6 * longest + 16));
  const vals = groups.flatMap((g) => g.thirds.flatMap((t) => [t.mean, t.lo, t.hi, t.b05, t.b95])).concat([0]);
  const [lo, hi] = padExtent(...extent(vals));
  const x = linear(lo, hi, f.x0, f.x1);
  let s = axisX(f, x, niceTicks(lo, hi), "mean scaled month (decimal; 10% annual volatility)");
  s += `<line class="zero" x1="${x(0)}" x2="${x(0)}" y1="${f.y1}" y2="${f.y0}"/>`;
  const names = ["worst third", "middle third", "best third"];
  groups.forEach((g, i) => {
    const py = f.y1 + 18 + i * 40;
    s += `<text class="rowl" x="${f.x0 - 8}" y="${py + 10}" text-anchor="end">${esc(g.label)}</text>`;
    g.thirds.forEach((t, k) => {
      const yy = py + k * 10;
      if (t.b05 !== null && t.b05 !== undefined && t.b95 !== null && t.b95 !== undefined)
        s += `<rect class="band" x="${x(Math.min(t.b05, t.b95))}" y="${yy - 3}" width="${Math.max(1, Math.abs(x(t.b95) - x(t.b05)))}" height="6"/>`;
      if (t.mean !== null && t.mean !== undefined) {
        s += `<rect class="third t${k}" x="${Math.min(x(0), x(t.mean))}" y="${yy - 2}" width="${Math.max(1, Math.abs(x(t.mean) - x(0)))}" height="4"><title>${esc(`${g.label}, ${names[k]}: ${t.tip || ""}`)}</title></rect>`;
        if (t.lo !== null && t.lo !== undefined) s += `<line class="ci" x1="${x(t.lo)}" x2="${x(t.hi)}" y1="${yy}" y2="${yy}"/>`;
      }
    });
  });
  s += `<text class="rl" x="${f.x1 - 2}" y="${f.y1 + 10}" text-anchor="end">each gate: worst, middle and best third of TSMOM's months, top to bottom</text>`;
  return svg(f, s, title);
}
