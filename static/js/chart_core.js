// Lab 2 chart core: pure functions shared by every yield and spread chart (no DOM). Tested in Node
// (tests/js/chart_core.test.mjs): monotone curve drawing, snapping, ticks, zoom ranges, the range navigator,
// business-day steps and tooltip placement.

// ---------------------------------------------------------------------------
// Monotone cubic curve (Fritsch–Carlson family; Steffen's limiter, as d3's curveMonotoneX).
// Each segment is a cubic Bezier that stays between its two end values: no hump that is not in the data.
// ---------------------------------------------------------------------------

const sign = (v) => (v > 0 ? 1 : v < 0 ? -1 : 0);

/** Tangents at each point (dy/dx). Interior: Steffen; ends: one-sided, limited so the end segment is monotone. */
export function monotoneTangents(pts) {
  const n = pts.length;
  const t = new Array(n).fill(0);
  if (n < 2) return t;
  const h = [], s = [];
  for (let i = 0; i < n - 1; i++) {
    h.push(pts[i + 1].x - pts[i].x);
    s.push(h[i] ? (pts[i + 1].y - pts[i].y) / h[i] : 0);
  }
  if (n === 2) { t[0] = t[1] = s[0]; return t; }
  for (let i = 1; i < n - 1; i++) {
    const p = (s[i - 1] * h[i] + s[i] * h[i - 1]) / (h[i - 1] + h[i]);
    t[i] = (sign(s[i - 1]) + sign(s[i])) * Math.min(Math.abs(s[i - 1]), Math.abs(s[i]), 0.5 * Math.abs(p)) || 0;
  }
  t[0] = (3 * s[0] - t[1]) / 2;
  t[n - 1] = (3 * s[n - 2] - t[n - 2]) / 2;
  // Keep the end tangents on the side of their segment's slope (and at most 3x it): no overshoot at the ends.
  for (const [i, k] of [[0, 0], [n - 1, n - 2]]) {
    if (sign(t[i]) !== sign(s[k])) t[i] = 0;
    else if (Math.abs(t[i]) > 3 * Math.abs(s[k])) t[i] = 3 * s[k];
  }
  return t;
}

/** Bezier segments [{p0, c1, c2, p1}] through the points (sorted by x). */
export function monotoneSegments(pts) {
  const t = monotoneTangents(pts);
  const segs = [];
  for (let i = 0; i < pts.length - 1; i++) {
    const a = pts[i], b = pts[i + 1], dx = (b.x - a.x) / 3;
    segs.push({ p0: a, c1: { x: a.x + dx, y: a.y + t[i] * dx }, c2: { x: b.x - dx, y: b.y - t[i + 1] * dx }, p1: b });
  }
  return segs;
}

/** SVG path for a smooth monotone curve through points already in pixel space. */
export function monotonePath(pts, digits = 2) {
  if (!pts.length) return "";
  const f = (v) => v.toFixed(digits);
  if (pts.length === 1) return `M${f(pts[0].x)},${f(pts[0].y)}`;
  return `M${f(pts[0].x)},${f(pts[0].y)}` + monotoneSegments(pts)
    .map((s) => `C${f(s.c1.x)},${f(s.c1.y)} ${f(s.c2.x)},${f(s.c2.y)} ${f(s.p1.x)},${f(s.p1.y)}`).join("");
}

/** Point on a Bezier segment at parameter u in [0, 1]. */
export function bezierAt(seg, u) {
  const v = 1 - u;
  const b = (k) => v * v * v * seg.p0[k] + 3 * v * v * u * seg.c1[k] + 3 * v * u * u * seg.c2[k] + u * u * u * seg.p1[k];
  return { x: b("x"), y: b("y") };
}

/** Straight-line path (time series). */
export function linePath(pts, digits = 1) {
  return pts.map((p, i) => `${i ? "L" : "M"}${p.x.toFixed(digits)},${p.y.toFixed(digits)}`).join("");
}

// ---------------------------------------------------------------------------
// Snapping, ticks, labels
// ---------------------------------------------------------------------------

/** Index of the value in a sorted array nearest to x (ties go to the earlier point). */
export function nearestIndex(sorted, x) {
  if (!sorted.length) return -1;
  let lo = 0, hi = sorted.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (sorted[mid] <= x) lo = mid; else hi = mid;
  }
  return Math.abs(sorted[hi] - x) < Math.abs(sorted[lo] - x) ? hi : lo;
}

/** Round ticks covering [lo, hi]: about `count` intervals with a step of 1, 2, 2.5 or 5 x 10^k. */
export function niceTicks(lo, hi, count = 5) {
  if (!(hi > lo)) { hi = lo + 1; lo -= 1; }
  const raw = (hi - lo) / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const n = raw / mag;
  const step = (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * mag;
  const start = Math.floor(lo / step + 1e-9) * step, end = Math.ceil(hi / step - 1e-9) * step;
  const ticks = [];
  const clean = (v) => parseFloat(v.toPrecision(12));
  for (let k = Math.round(start / step); k <= Math.round(end / step); k++) ticks.push(clean(k * step));
  return { lo: clean(start), hi: clean(end), step, ticks };
}

/** Tenor label from years: 0.25 -> "3M", 1.5 / 12 -> "1.5M", 2 -> "2Y", 2.5 -> "2.5Y". */
export function tenorLabel(years) {
  if (years < 1 - 1e-9) return `${Math.round(years * 12 * 10) / 10}M`;
  return `${Math.round(years * 100) / 100}Y`;
}

/** Maturity ticks for a curve chart reaching xMax years. */
export function maturityTicks(xMax) {
  const base = xMax > 30 ? [2, 5, 10, 15, 20, 25, 30, 40] : [2, 5, 7, 10, 20, 30];
  return base.filter((t) => t <= xMax + 1e-9);
}

// Decision 137: the maturity axis, linear (the default: equal distance = equal maturity) or log (display only; no stored,
// interpolated or hovered number changes with it).
export const X_SCALES = ["linear", "log"];
export const LOG_TICKS = [1 / 12, 0.25, 0.5, 1, 2, 3, 5, 7, 10, 20, 30, 40, 50];     // 1M, 3M, 6M, 1Y … 50Y
export const LOG_CAPTION = "maturity (log scale)";

/** A maturity scale (years -> px) with `.invert` (px -> years) and `.ticks` (years). "linear": x0 + yrs / hi · (x1 − x0),
 *  origin 0 (today's axis); "log": x0 + (ln yrs − ln lo) / (ln hi − ln lo) · (x1 − x0), lo the shortest maturity among
 *  the chart's series, hi the longest. A maturity ≤ 0 on the log axis is refused with an error. */
export function maturityScale(kind, lo, hi, x0, x1) {
  const w = x1 - x0;
  if (kind !== "log") {
    const f = (yrs) => x0 + (yrs / hi) * w;
    f.invert = (px) => ((px - x0) / w) * hi;
    f.kind = "linear";
    f.ticks = maturityTicks(hi);
    return f;
  }
  if (!(lo > 0) || !(hi > 0)) throw new RangeError(`log maturity axis: maturities must be above 0 (got ${lo})`);
  const a = Math.log(lo), span = Math.log(hi) - a || 1;
  const f = (yrs) => {
    if (!(yrs > 0)) throw new RangeError(`log maturity axis: maturity ${yrs} is not above 0`);
    return x0 + ((Math.log(yrs) - a) / span) * w;
  };
  f.invert = (px) => Math.exp(a + ((px - x0) / w) * span);
  f.kind = "log";
  f.ticks = LOG_TICKS.filter((t) => t >= lo - 1e-9 && t <= hi + 1e-9);
  return f;
}

/** Decision 137 (E2): a curve on the log axis, drawn as a polyline sampled from `monotoneAt` in years (the same function
 *  the hover's "interp." values use), one sample per `pxPerSample` px of screen width, plus every published point
 *  exactly. `pts`: [{years, value}] sorted by years; `xOf` years -> px; `yOf` value -> px. */
export function sampledMonotonePath(pts, xOf, yOf, pxPerSample = 2, digits = 2) {
  if (!pts.length) return "";
  const xy = pts.map((p) => ({ x: p.years, y: p.value }));
  const out = [[xOf(pts[0].years), yOf(pts[0].value)]];
  for (let i = 0; i + 1 < pts.length; i++) {
    const a = pts[i].years, b = pts[i + 1].years;
    const n = Math.max(1, Math.ceil(Math.abs(xOf(b) - xOf(a)) / pxPerSample));
    for (let k = 1; k < n; k++) {
      const yrs = Math.exp(Math.log(a) + ((Math.log(b) - Math.log(a)) * k) / n);      // even in screen x on the log axis
      out.push([xOf(yrs), yOf(monotoneAt(xy, yrs))]);
    }
    out.push([xOf(b), yOf(pts[i + 1].value)]);                                           // the published point, exactly
  }
  return out.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(digits)},${y.toFixed(digits)}`).join("");
}

// ---------------------------------------------------------------------------
// Dates: zoom ranges, time ticks, business days
// ---------------------------------------------------------------------------

const toDate = (iso) => new Date(`${iso.slice(0, 10)}T00:00:00Z`);
const toIso = (d) => d.toISOString().slice(0, 10);

export const ZOOMS = ["YTD", "1Y", "5Y", "10Y", "20Y", "All"];

// Decision 145(1): the long-history charts label their period buttons in words, so "20Y" is never read as a maturity;
// the maturity buttons stay "1Y" … "30Y" and sit in their own labelled "Maturity" row.
export const PERIOD_LABELS = Object.freeze({ YTD: "YTD", "1Y": "1 year", "5Y": "5 years", "10Y": "10 years",
  "20Y": "20 years", All: "All" });
export const HISTORY_MATURITIES = ["1", "2", "5", "10", "20", "30"];

/** 145(1): the maturity buttons a country's stored history supports, in order (from the API's `maturities`); before
 *  the first answer, the default 10-year alone. */
export function historyMaturityButtons(maturities) {
  if (!Array.isArray(maturities) || !maturities.length) return [{ tenor: "10", label: "10Y" }];
  return HISTORY_MATURITIES.filter((t) => maturities.some((m) => String(m.years) === t))
    .map((t) => ({ tenor: t, label: `${t}Y` }));
}

/** 145(1): the Source drawer's sentence on a maturity's gaps (more than a month without a value), never filled. */
export function historyGapNote(gaps, tenorText) {
  if (!Array.isArray(gaps) || !gaps.length) return "";
  const list = gaps.map((g) => `${g.from} to ${g.to}`).join("; ");
  return `Gaps in the ${tenorText} history (more than a month without a value), drawn as breaks and never interpolated: ${list}.`;
}

/** First date (ISO) of a zoom window ending at lastIso; null for "All". */
export function zoomStart(lastIso, key) {
  if (key === "All" || !lastIso) return null;   // decision 212: a chart with no stored dates shows everything (nothing)
  const d = toDate(lastIso);
  if (key === "YTD") return `${lastIso.slice(0, 4)}-01-01`;
  const years = { "1Y": 1, "5Y": 5, "10Y": 10, "20Y": 20 }[key];
  if (!years) throw new Error(`unknown zoom ${key}`);
  d.setUTCFullYear(d.getUTCFullYear() - years);
  return toIso(d);
}

/** [i0, i1] (inclusive) of the sorted ISO dates inside [startIso, endIso] (either may be null = open). */
export function rangeIndices(dates, startIso, endIso) {
  if (!dates.length) return [0, -1];
  let i0 = 0, i1 = dates.length - 1;
  if (startIso) while (i0 < dates.length && dates[i0] < startIso) i0++;
  if (endIso) while (i1 >= 0 && dates[i1] > endIso) i1--;
  return [i0, i1];
}

/** Navigator window in pixels for points i0..i1 of n, drawn across `width` (index scale, as the miniature). */
export function navigatorWindow(n, i0, i1, width) {
  if (n < 2) return { x0: 0, x1: width };
  const x = (i) => (i / (n - 1)) * width;
  return { x0: x(i0), x1: x(i1) };
}

/** Inverse: the index range of a window [x0, x1] in pixels on the navigator. */
export function navigatorIndices(n, x0, x1, width) {
  const i = (x) => Math.max(0, Math.min(n - 1, Math.round((x / width) * (n - 1))));
  return [i(Math.min(x0, x1)), i(Math.max(x0, x1))];
}

/** Ticks for a time axis: about `count` labels on round years (or months for short spans). */
export function timeTicks(firstIso, lastIso, count = 6) {
  const a = toDate(firstIso), b = toDate(lastIso);
  const years = (b - a) / (365.25 * 864e5);
  const out = [];
  if (years >= 2) {
    const steps = [1, 2, 5, 10, 20];
    const step = steps.find((s) => years / s <= count) || 25;
    for (let y = Math.ceil(a.getUTCFullYear() / step) * step; y <= b.getUTCFullYear(); y += step) {
      const iso = `${y}-01-01`;
      if (iso >= firstIso && iso <= lastIso) out.push({ iso, label: String(y) });
    }
  } else {
    const months = Math.max(1, Math.ceil((years * 12) / count));
    const d = new Date(Date.UTC(a.getUTCFullYear(), a.getUTCMonth() + 1, 1));
    const names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    while (d <= b) {
      if (d.getUTCMonth() % months === 0) out.push({ iso: toIso(d), label: `${names[d.getUTCMonth()]} ${String(d.getUTCFullYear()).slice(2)}` });
      d.setUTCMonth(d.getUTCMonth() + 1);
    }
  }
  return out;
}

/** The next (dir = +1) or previous (dir = -1) weekday after isoDate. */
export function stepBusinessDay(iso, dir) {
  const d = toDate(iso);
  do d.setUTCDate(d.getUTCDate() + dir); while (d.getUTCDay() === 0 || d.getUTCDay() === 6);
  return toIso(d);
}

// ---------------------------------------------------------------------------
// Tooltip card placement: beside the point (never over it), inside the chart box.
// ---------------------------------------------------------------------------

export function placeCard(px, py, cardW, cardH, boxW, boxH, gap = 12, spanY = null) {
  const clampX = (l) => Math.max(0, Math.min(boxW - cardW, l));
  const clampY = (t) => Math.max(0, Math.min(boxH - cardH, t));
  if (px + gap + cardW <= boxW) return { left: px + gap, top: clampY(py - cardH / 2), covers: false };
  if (px - gap - cardW >= 0) return { left: px - gap - cardW, top: clampY(py - cardH / 2), covers: false };
  // L2-8 step 3: a card wider than either side (many rows on a narrow chart) goes above or below every hovered mark.
  const [y0, y1] = spanY || [py, py];
  const left = clampX(px - cardW / 2);
  if (y0 - gap - cardH >= 0) return { left, top: y0 - gap - cardH, covers: false };
  if (y1 + gap + cardH <= boxH) return { left, top: y1 + gap, covers: false };
  // Nothing fits: the side with more room, kept inside the chart; the caller may retry with compact rows.
  return { left: px > boxW / 2 ? 0 : boxW - cardW, top: clampY(py - cardH / 2), covers: true };
}

// ---------------------------------------------------------------------------
// L2-3 additions: navigator edge handles, pins, step lines
// ---------------------------------------------------------------------------

/**
 * Resize a navigator window by dragging one edge ("left" or "right") to index `target`. The other edge stays put;
 * the window never becomes shorter than `minDays` calendar days (dates are sorted ISO strings) and stays in range.
 */
export function resizeWindow(dates, i0, i1, edge, target, minDays = 30) {
  const n = dates.length;
  const clamp = (i) => Math.max(0, Math.min(n - 1, Math.round(i)));
  const span = (a, b) => (toDate(dates[b]) - toDate(dates[a])) / 864e5;
  if (edge === "left") {
    let a = Math.min(clamp(target), i1);
    while (a > 0 && span(a, i1) < minDays) a--;
    return [a, i1];
  }
  if (edge === "right") {
    let b = Math.max(clamp(target), i0);
    while (b < n - 1 && span(i0, b) < minDays) b++;
    return [i0, b];
  }
  throw new Error(`unknown edge ${edge}`);
}

/** Add a pinned date: no duplicates, at most `cap` pins; returns { pins, added, reason }. */
// Decision 84(2)-(3), L2-8 step 2: one shared list of pinned dates for every country chart, at most MAX_PINS. Each pin
// holds a slot (0 .. MAX_PINS - 1) for life: its colour and dash come from the slot, never from its position, so removing
// one pin does not recolour the others. Colours are CSS variables --pin-1 .. --pin-5 (curves.css).
export const MAX_PINS = 5;

/** The colour (a CSS variable) of pin slot i. Decision 93(1): pinned curves are solid; colour says the date, the line
 *  style says what the line is (CURVE_STYLE), and the end label is the second cue (93(4)), so there is no per-pin dash. */
export function pinStyle(slot) {
  if (!Number.isInteger(slot) || slot < 0 || slot >= MAX_PINS) throw new RangeError(`pin slot ${slot} outside 0..${MAX_PINS - 1}`);
  return { color: `var(--pin-${slot + 1})`, dash: null };
}

// Decision 93(1): the visual grammar of every curve chart (country cards and comparison): colour = date, line style =
// what the line is. The one style table; curveChart and the overlay builders take every stroke from it.
export const CURVE_STYLE = {
  curve: { width: 2, dash: null },                   // a nominal curve, page date or pin: solid
  earlier: { width: 1.5, dash: null },               // the earlier-curve overlay (1W … 1Y): solid, thinner, muted
  real: { width: 1.4, dash: "1.5 3" },               // real curve (TIPS, gilts): dotted, thinner
  cpi: { width: 1.4, dash: "9 4" },                  // CPI: long-dashed horizontal line
  aaa: { width: 1.6, dash: "7 3 1.5 3" },            // item 16b: the ECB AAA curve on the euro-area card: dash-dot
  policyBand: { fillOpacity: 0.13, edgeWidth: 0.9, edgeOpacity: 0.85 },   // a policy range: shaded band, thin edges
  policyLine: { width: 1.3, dash: null, tick: 7 },   // a single policy rate: thin solid line with an end tick
};
const KIND_STYLE = { main: "curve", pin: "curve", compare: "curve", overlay: "earlier", real: "real", cpi: "cpi", aaa: "aaa" };

/** The style of a series kind (main, pin, compare, overlay, real, cpi) or a table key. */
export function styleOf(kind) { return CURVE_STYLE[KIND_STYLE[kind] || kind]; }

/** The SVG stroke for a style and colour. */
export function strokeCss(style, color) {
  return `stroke:${color};stroke-width:${style.width}${style.dash ? `;stroke-dasharray:${style.dash}` : ";stroke-dasharray:none"}`;
}

// Decision 93(1): on the comparison chart dates are told apart by a marker shape on the published points: the page
// date's curves keep circles; comparison pin slot k gets CMP_MARKERS[k + 1].
export const CMP_MARKERS = ["circle", "square", "triangle", "diamond"];
export function cmpMarker(slot) {
  if (!Number.isInteger(slot) || slot < 0 || slot >= MAX_CMP_PINS) throw new RangeError(`comparison pin slot ${slot} outside 0..${MAX_CMP_PINS - 1}`);
  return CMP_MARKERS[slot + 1];
}

/** An SVG marker of a shape centred on (x, y) with radius r. */
export function markerSvg(shape, x, y, r, color, cls = "pt") {
  const f = (v) => v.toFixed(2);
  if (shape === "square") return `<rect class="${cls}" x="${f(x - r)}" y="${f(y - r)}" width="${f(2 * r)}" height="${f(2 * r)}" style="fill:${color}"/>`;
  if (shape === "triangle") return `<polygon class="${cls}" points="${f(x)},${f(y - r * 1.2)} ${f(x + r * 1.1)},${f(y + r * 0.8)} ${f(x - r * 1.1)},${f(y + r * 0.8)}" style="fill:${color}"/>`;
  if (shape === "diamond") return `<polygon class="${cls}" points="${f(x)},${f(y - r * 1.3)} ${f(x + r * 1.1)},${f(y)} ${f(x)},${f(y + r * 1.3)} ${f(x - r * 1.1)},${f(y)}" style="fill:${color}"/>`;
  return `<circle class="${cls}" cx="${f(x)}" cy="${f(y)}" r="${f(r)}" style="fill:${color}"/>`;
}

// Decision 93(2): end labels. Dates as MM-DD, with the year when the dates on the chart span more than one year.
export function dateTagger(dates) {
  const years = new Set(dates.filter(Boolean).map((d) => d.slice(0, 4)));
  return (d) => (years.size > 1 ? d : d.slice(5));
}
export const POLICY_END = { fed: "Fed", boe: "Bank Rate", ecb: "ECB depo", boj: "BoJ" };
/** The short end-label text of a line: "07-24" (a pinned curve), "07-24 Real 2.26%", "07-24 CPI 2.98%",
 *  "07-24 Fed 5.25–5.50%"; without a tag (the page date's own overlays) just "CPI 4.13%" and so on. */
export function endLabelText(kind, { tag = "", value = null, lower = null, upper = null, bank = null, name = null } = {}) {
  const f = (v) => (v < 0 ? "−" : "") + Math.abs(v).toFixed(2);
  const pre = tag ? `${tag} ` : "";
  if (kind === "curve") return tag;
  if (kind === "real") return `${pre}Real ${f(value)}%`;
  if (kind === "aaa") return `${pre}AAA ${f(value)}%`;
  if (kind === "cpi") return `${pre}CPI ${f(value)}%`;
  const short = POLICY_END[bank] || name || "Policy";
  return lower !== null && upper !== null && lower !== undefined ? `${pre}${short} ${f(lower)}–${f(upper)}%` : `${pre}${short} ${f(value)}%`;
}

/** Decision 93(2): end labels. Each label goes to the free slot nearest its own line (searching down and up in steps of
 *  one label height, inside [top + h, bottom]), the most important first (priority: higher first; a pinned curve 3, the
 *  page date's policy and CPI 2, other overlays 1, edge labels 9). A label that can only sit more than `maxShift` from
 *  its line is cut to its short text (the date), least important first, and all are placed again; one that still sits
 *  that far is dropped (its value stays in the hover card) rather than shown away from its line. */
export function placeEndLabels(labels, { top = 0, bottom = 1e9, charW = 6.2, h = 12, maxShift = 18 } = {}) {
  const box = (l, y) => {
    const w = l.text.length * charW;
    const x0 = l.anchor === "end" ? l.x - w : l.anchor === "middle" ? l.x - w / 2 : l.x;
    return { x0, x1: x0 + w, y0: y - h + 2, y1: y + 2 };
  };
  const hit = (a, b) => a.x0 < b.x1 && b.x0 < a.x1 && a.y0 < b.y1 && b.y0 < a.y1;
  const place = (cur) => {
    const placed = [];
    const out = cur.map((l) => ({ ...l, y: null }));
    const order = cur.map((l, i) => i).sort((i, j) => (cur[j].priority ?? 0) - (cur[i].priority ?? 0) || cur[i].y - cur[j].y);
    for (const i of order) {
      const l = cur[i];
      const want = Math.min(Math.max(l.y, top + h), bottom);
      for (let k = 0; k < 60; k += 1) {
        const step = Math.ceil(k / 2) * (h + 1) * (k % 2 ? 1 : -1);
        const y = want + step;
        if (y < top + h || y > bottom) continue;
        const b = box(l, y);
        if (!placed.some((q) => hit(b, q))) { out[i].y = y; placed.push(b); break; }
      }
    }
    return out;
  };
  let cur = labels.map((l) => ({ ...l }));
  let out = place(cur);
  for (let round = 0; round < cur.length; round += 1) {
    const far = out.map((l, i) => ({ i, shift: l.y === null ? Infinity : Math.abs(l.y - cur[i].y) }))
      .filter(({ i, shift }) => shift > maxShift && cur[i].short && cur[i].text !== cur[i].short)
      .sort((a, b) => (cur[a.i].priority ?? 0) - (cur[b.i].priority ?? 0) || b.shift - a.shift);
    if (!far.length) break;
    cur[far[0].i] = { ...cur[far[0].i], text: cur[far[0].i].short };
    out = place(cur);
  }
  return out.map((l, i) => ({ ...l, dropped: l.y === null || (Math.abs(l.y - cur[i].y) > maxShift && (cur[i].priority ?? 0) < 9) }));
}

/** Decision 93(3): the legend of a curve chart: one style key for the kinds drawn, then one entry per date in its colour
 *  (overlay entries are not repeated per date). dates: [{label, color}]; drawn: {real, cpi, policyBand, policyLine}. */
export function curveLegend(dates, drawn = {}) {
  const key = [["curve", "solid = curve"], ["aaa", "dash-dot = AAA curve"], ["real", "dotted = real"], ["cpi", "dashed = CPI"],
    ["policyBand", "band = policy range"], ["policyLine", "line with end tick = policy rate"]]
    .filter(([k]) => k === "curve" || drawn[k]).map(([k, text]) => ({ kind: k, text }));
  return { key, entries: dates.map((d) => ({ label: d.label, color: d.color, title: d.title || "" })) };
}

/** Add a date to [{date, slot}] in the lowest free slot; refuses a duplicate or a full list. */
export function addSlotPin(pins, iso, cap = MAX_PINS) {
  if (pins.some((p) => p.date === iso)) return { pins, added: false, reason: "already pinned" };
  if (pins.length >= cap) return { pins, added: false, reason: `at most ${cap} pins` };
  const used = new Set(pins.map((p) => p.slot));
  let slot = 0;
  while (used.has(slot)) slot += 1;
  return { pins: [...pins, { date: iso, slot }], added: true, reason: "" };
}

export function removePin(pins, iso) {
  return pins.filter((p) => p.date !== iso);
}

/** The cache key of one pinned curve: a country's curve on a date. */
export function pinKey(country, iso) {
  return `${country}|${iso}`;
}

/** The (country, date) pairs not yet in the cache, in a stable order. */
export function missingPins(countries, pins, cache) {
  const out = [];
  for (const c of countries) for (const p of pins) if (!cache.has(pinKey(c, p.date))) out.push({ country: c, date: p.date });
  return out;
}

/** Run fn over items with at most `limit` running at once; results in input order (failures as undefined). */
export async function mapLimit(items, limit, fn) {
  const out = new Array(items.length);
  let next = 0;
  async function worker() {
    while (next < items.length) {
      const i = next++;
      try { out[i] = await fn(items[i], i); } catch { out[i] = undefined; }
    }
  }
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, worker));
  return out;
}

// L2-8 step 3 (decision 84(4)): the rows of a curve chart's hover card at one maturity, DOM-free. Groups in order:
// "main" (the chart's own curves: kind main or compare; a main curve without the tenor is left out, as before), "pin"
// (pinned curves by date, then input order; a pin without the tenor gives value null, shown "—"), "overlay" (the
// earlier-curve overlay and the real curve; null without the tenor). Nothing is interpolated (decision 21).
const HOVER_GROUP = { main: "main", compare: "main", pin: "pin", overlay: "overlay", real: "overlay", aaa: "overlay" };

export function hoverRows(series, yrs, tol = 1e-9, { interp = false, rank = false } = {}) {
  const at = (s) => s.points.find((p) => Math.abs(p.years - yrs) < tol);
  // Decision 107(10), S2 (opts.interp, the comparison chart): between a series' own points the value is read from the
  // drawn monotone curve and marked interp; "—" only outside the series' maturity range.
  const along = (s, key) => {
    const pts = s.points.filter((p) => p[key] !== null && p[key] !== undefined).map((p) => ({ x: p.years, y: p[key] }))
      .sort((a, b) => a.x - b.x);
    return monotoneAt(pts, yrs, tol);
  };
  const row = (s, group) => {
    const p = at(s);
    const base = { group, kind: s.kind, label: s.hoverLabel ?? s.label, color: s.color, dash: s.dash || null,
      digits: s.digits ?? 2, interp: false, nativeInterp: false };
    if (!interp) return p ? { ...base, value: p.value, native: p.native !== undefined ? p.native : null } : { ...base, value: null, native: null };
    // Decision 108(5): a value is "interp." unless the maturity is one of the country's published (stored native)
    // maturities, however it was computed; bootstrapped grid points count as interpolated. A native value read off the
    // native curve is marked too.
    if (p && p.native !== null && p.native !== undefined) return { ...base, value: p.value, native: p.native };
    const v = p ? p.value : along(s, "value");
    const nat = v === null ? null : along(s, "native");
    return { ...base, value: v, native: nat, interp: v !== null, nativeInterp: nat !== null };
  };
  // decision 86(1): every curve on the chart has a row; a main curve without the tenor shows "—" too
  let mains = series.filter((s) => HOVER_GROUP[s.kind] === "main").map((s) => row(s, "main"));
  // Decision 107(5), V5 (opts.rank, the comparison chart): countries from the highest yield to the lowest, no value
  // last, ties in the fixed order; pinned dates keep their date order, each date's countries ranked the same way.
  if (rank) mains = rankByValue(mains, (r) => r.value);
  const pinKeyOf = (s) => s.pinDate ?? s.label;
  const pinSorted = series.filter((s) => s.kind === "pin")
    .map((s, i) => ({ s, i })).sort((a, b) => (pinKeyOf(a.s) < pinKeyOf(b.s) ? -1 : pinKeyOf(a.s) > pinKeyOf(b.s) ? 1 : a.i - b.i));
  const pins = pinSorted.map(({ s }) => row(s, "pin"));
  const pinsKey = pinSorted.map(({ s }) => pinKeyOf(s));
  if (rank) {
    const byDate = new Map();
    pins.forEach((r, i) => { const k = pinsKey[i]; if (!byDate.has(k)) byDate.set(k, []); byDate.get(k).push(r); });
    pins.splice(0, pins.length, ...[...byDate.values()].flatMap((g) => rankByValue(g, (r) => r.value)));
  }
  const overlays = series.filter((s) => HOVER_GROUP[s.kind] === "overlay").map((s) => row(s, "overlay"));
  return [...mains, ...pins, ...overlays];
}

// Decision 86(2): short labels for the hover card only (legends keep the full labels). A date is appended only when it
// differs from the date the row is expected to have (the page's curve date; for an earlier-curve overlay, the exact
// shifted date).
// Decision 87(1): the policy row's short name in the card; the full name and "in force since" go in its tooltip.
export const POLICY_SHORT = { fed: "Fed funds target range", boe: "Bank Rate", ecb: "ECB deposit rate", boj: "BoJ target" };

// Decision 88(2): "in force since" is the date the rate last changed (`changed_on`, computed on the server).
/** Decision 89(1): the page date's policy legend entry, "<short name> since <changed_on>". */
export function policyLegend(pol) {
  const name = POLICY_SHORT[pol.bank] || pol.overlay_label;
  const since = pol.changed_on || pol.as_of;
  return since ? `${name} since ${since}` : name;
}

/** Decision 89(2): the hover note for a CPI line that is not drawn because it is stale (decision 43). */
export function staleCpiNote(cpi) {
  return `CPI: stale, last ${cpi.last}`;
}

export function policyTooltip(pol) {
  const since = pol.changed_on || pol.as_of;
  return `${pol.overlay_label}${since ? ` · in force since ${since}` : ""}`;
}

export function shortHoverLabel({ kind, date = null, expected = null, shift = null, country = null, name = null, bank = null }) {
  const dated = (text) => text + (date && expected && date !== expected ? ` (${date})` : "");
  if (kind === "main") return dated("Curve");
  if (kind === "overlay") return dated(`${shift} earlier`);
  if (kind === "real") return dated(country === "uk" ? "Real (gilts)" : "Real (TIPS)");
  if (kind === "aaa") return dated("AAA curve");
  if (kind === "breakeven") return country === "uk" ? "Implied inflation (RPI)" : "Breakeven";
  if (kind === "policy") return POLICY_SHORT[bank] ?? name;            // never a date in the card (87(1))
  if (kind === "pin") return date;
  return name ?? "";
}

// Decision 86(3), L2-8 step 4: comparison-chart pins. At most MAX_CMP_PINS dates; each keeps the country colours and
// gets its own dash from a stable slot (lowest free slot, kept for the pin's life; addSlotPin/removePin as above).
export const MAX_CMP_PINS = 3;

/** Legend entries for the comparison pins: one per (country, pinned date), grouped by date, countries in the given
 *  order. countries: [{country, short, color}]; pins: [{date, slot}]; available(date, country): whether drawn. */
export function cmpPinLegend(countries, pins, available = () => true) {
  const out = [];
  for (const p of [...pins].sort((a, b) => (a.date < b.date ? -1 : 1))) {
    for (const c of countries) {
      if (!available(p.date, c.country)) continue;
      out.push({ date: p.date, country: c.country, label: `${c.short} · ${p.date}`, color: c.color, marker: cmpMarker(p.slot) });
    }
  }
  return out;
}

/** Decision 87(2): the rows of the pinned-dates spread table: the dates (page date and pins) sorted and de-duplicated,
 *  one [from, to] per consecutive pair, plus [earliest, latest] when there are at least three dates. */
export function spreadPairs(dates) {
  const ds = [...new Set(dates.filter(Boolean))].sort();
  const out = [];
  for (let i = 1; i < ds.length; i += 1) out.push([ds[i - 1], ds[i]]);
  if (ds.length >= 3) out.push([ds[0], ds[ds.length - 1]]);
  return out;
}

export function addPin(pins, iso, cap) {
  if (pins.includes(iso)) return { pins, added: false, reason: "already pinned" };
  if (pins.length >= cap) return { pins, added: false, reason: `at most ${cap} pins` };
  return { pins: [...pins, iso], added: true, reason: "" };
}

/** Step-line points: each value is held flat until the next point, then jumps (x sorted). */
export function stepPoints(pts, xEnd = null) {
  const out = [];
  pts.forEach((p, i) => {
    if (i) out.push({ x: p.x, y: pts[i - 1].y });
    out.push(p);
  });
  if (pts.length && xEnd !== null && xEnd > pts[pts.length - 1].x) out.push({ x: xEnd, y: pts[pts.length - 1].y });
  return out;
}

/** The value in force at x on a step series (nearest point at or before x); null before the first point. */
export function stepValueAt(xs, ys, x) {
  let lo = 0, hi = xs.length - 1;
  if (!xs.length || x < xs[0]) return null;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (xs[mid] <= x) lo = mid; else hi = mid - 1;
  }
  return ys[lo];
}

// Decision 88(3): the pinned-dates spread table's columns. Visible by default: from, to, the three changes, W, d and
// the label; the legs and slopes at each date only with "Show levels".
export const SPREAD_BASE_COLUMNS = ["from", "to", "dshort", "dlong", "dslope", "w", "d", "label"];
export const SPREAD_LEVEL_COLUMNS = ["short", "long", "slope"];
export const SPREAD_ALL_COLUMNS = ["from", "to", ...SPREAD_LEVEL_COLUMNS, "dshort", "dlong", "dslope", "w", "d", "label"];
export const SPREAD_NARROW_COLUMNS = ["from", "to", "dslope", "label"];
/** Decision 90(8): the columns follow the card size. S and M: from, to, Δslope, label (Δshort, Δlong, W and d in the
 *  row tooltip and with "Show levels", which shows every column); L: every column. Without a size: decision 88(3). */
export function spreadColumns(showLevels, size = null) {
  if (size === "L" || (size && showLevels)) return [...SPREAD_ALL_COLUMNS];
  if (size === "S" || size === "M") return [...SPREAD_NARROW_COLUMNS];
  return showLevels ? [...SPREAD_ALL_COLUMNS] : [...SPREAD_BASE_COLUMNS];
}

// Decision 88(5), L2-8 step 6: overlays for each pinned date. The page date keeps its own overlays (shaded policy band,
// CPI line, dashed real curve); each pinned date adds its policy level as thin line(s) in the pin's colour and dash (a
// range as two lines), its CPI as a dashed line in the pin's colour, and its real curve dotted in the pin's colour.
// Decision 93(1): the dashes come from the style table (kept as names for the tests and the hover keys).
export const PIN_CPI_DASH = CURVE_STYLE.cpi.dash;
export const PIN_REAL_DASH = CURVE_STYLE.real.dash;
const near = (pts, yrs) => (pts || []).find((p) => Math.abs(p.years - yrs) < 1e-9);

/**
 * pins: [{date, slot}] (any order); perDate: {date: {curve, policy, cpi, real}} where curve is the pinned nominal curve
 * ({date, points}), policy a policy-on answer, cpi {value, label} and real a /api/curves/real answer (or null);
 * enabled: {policy, cpi, real}; country: "us", "uk", …
 * Returns {policies, hlines, real, legend, be(yrs, date)}: arrays only for enabled overlays with data.
 */
export function pinOverlayLayers(pins, perDate, enabled, country, dates = null, tagOf = (d) => d) {
  const out = { policies: [], hlines: [], real: [], legend: [], notes: [] };
  // Decision 90(5): only the pinned dates ticked under "Overlays for:" (all pins when no set is given)
  const sorted = [...pins].filter((p) => !dates || dates.has(p.date))
    .sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0));
  for (const pin of sorted) {
    const d = perDate[pin.date] || {};
    const st = pinStyle(pin.slot);
    const tag = (text) => `${pin.date} · ${text}`;
    if (enabled.policy && d.policy) {
      const short = POLICY_SHORT[d.policy.bank] || d.policy.overlay_label;
      const pol = d.policy;
      // decision 93(2): the end label, cut to the date when labels crowd (priority 1: an overlay)
      const end = { text: endLabelText("policy", { tag: tagOf(pin.date), value: pol.value, lower: pol.kind === "range" ? pol.lower : null,
        upper: pol.kind === "range" ? pol.upper : null, bank: pol.bank, name: pol.overlay_label }), short: tagOf(pin.date), priority: 1 };
      out.policies.push({ ...pol, pinDate: pin.date, color: st.color, dash: null, hoverLabel: tag(short), end });
      out.legend.push({ pinDate: pin.date, overlay: "policy", label: tag(short), color: st.color, dash: st.dash });
    }
    if (enabled.cpi && d.cpi && d.cpi.stale) {         // decision 89(2): not drawn, no legend entry, a note
      out.notes.push({ pinDate: pin.date, label: tag(staleCpiNote(d.cpi)), title: d.cpi.label });
    } else if (enabled.cpi && d.cpi && d.cpi.value !== null && d.cpi.value !== undefined) {
      out.hlines.push({ value: d.cpi.value, label: d.cpi.label, hoverLabel: tag("CPI"), title: d.cpi.label,
        color: st.color, dash: PIN_CPI_DASH, pinDate: pin.date, noText: true,
        end: { text: endLabelText("cpi", { tag: tagOf(pin.date), value: d.cpi.value }), short: tagOf(pin.date), priority: 1 } });
      out.legend.push({ pinDate: pin.date, overlay: "cpi", label: tag("CPI"), color: st.color, dash: PIN_CPI_DASH });
    }
    if (enabled.real && d.real && d.real.points && d.real.points.length) {
      const name = shortHoverLabel({ kind: "real", country });
      const pts = d.real.points.map((p) => ({ years: p.years, value: p.value }));
      out.real.push({ label: tag(`${d.real.label} ${d.real.date}`), hoverLabel: tag(name), pinDate: pin.date,
        color: st.color, kind: "real", dash: PIN_REAL_DASH, digits: 2, points: pts,
        end: { text: endLabelText("real", { tag: tagOf(pin.date), value: pts[pts.length - 1].value }), short: tagOf(pin.date), priority: 1 } });
      out.legend.push({ pinDate: pin.date, overlay: "real", label: tag(name), color: st.color, dash: PIN_REAL_DASH });
    }
  }
  /** The pinned date's breakeven (US: par nominal − par real, same date only) or RPI implied inflation (UK) at yrs. */
  out.be = (yrs, date) => {
    const d = perDate[date] || {};
    if (!enabled.real || !d.real) return null;
    const label = `${date} · ${shortHoverLabel({ kind: "breakeven", country })}`;
    if (country === "us") {
      if (!d.curve || d.real.date !== d.curve.date) return null;
      const n = near(d.curve.points, yrs), r = near(d.real.points, yrs);
      return n && r ? { label, value: n.value - r.value, bp: true, title: "breakeven (par)" } : null;
    }
    const i = near(d.real.inflation_points, yrs);
    return i ? { label, value: i.value, bp: false, title: "RPI implied inflation (BoE)" } : null;
  };
  return out;
}

/** The policy overlay as an array (decision 88(5)): the page date's entry first, then the pinned dates'. */
export function policyList(pol) {
  if (!pol) return [];
  return Array.isArray(pol) ? pol.filter(Boolean) : [pol];
}

// Decision 89(4) and 90(1)-(3), (5), (9): the shareable /curves state as query parameters, short and readable. Only
// values that differ from the default are written (a bare page has an empty query):
//   date=YYYY-MM-DD            the page date, once the reader chose one (absent: the latest date)
//   pins=d1,d2,…               pinned dates in slot order (at most MAX_PINS; the excess ignored)
//   cmp=d1,…                   comparison pins in slot order (at most MAX_CMP_PINS)
//   ov=policy,cpi,real         the overlays switched on (default: none)
//   cpi=revised                the CPI overlay's value (default: as known)
//   ovd=page,d1,… | none       the dates the overlays are drawn for (default: the page date only)
//   hide=us,jp                 hidden country charts (default: none)
//   basis=comparison           the Slopes section's basis (default: native)
//   pairs=us:5s30s,uk:3m10y    the spread pair per country (default: 2s10s)
//   y=us:3,6;cmp:2,6           fixed y-axis bounds in % per chart (default: Auto)
//   xs=us,cmp                  curve charts on the log maturity axis (decision 137; default: Linear)
// Old links: pinov=… (decision 89) is read once as "the page date and every pin" and written back as ovd.
// Unknown keys and bad values are ignored; a key with no valid value counts as absent (localStorage, then defaults).
export const URL_OVERLAYS = ["policy", "cpi", "real"];
export const URL_COUNTRIES = ["us", "uk", "de", "jp", "fr", "ea"];     // decision 101(9): Italy has no curve card; ea: 16b
export const URL_SPREAD_COUNTRIES = ["us", "uk", "de", "jp", "fr"];
export const URL_PAIRS = ["2s10s", "5s30s", "3m10y"];
export const MC_URL_CODES = ["us", "uk", "de", "fr", "it", "jp", "ea"];   // decision 94(5): the Macro comparison
export const CHART_KEY_RE = /^[a-z0-9][a-z0-9-]{0,31}$/;

/** A real calendar date written YYYY-MM-DD. */
export function isIsoDate(s) {
  if (typeof s !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(s)) return false;
  const [y, m, d] = s.split("-").map(Number);
  const t = new Date(Date.UTC(y, m - 1, d));
  return t.getUTCFullYear() === y && t.getUTCMonth() === m - 1 && t.getUTCDate() === d;
}

const listOf = (v) => (v || "").split(",").map((x) => x.trim()).filter(Boolean);
const dates = (v, cap) => [...new Set(listOf(v).filter(isIsoDate))].slice(0, cap);
const subset = (v, allowed) => {
  if (v === "none") return [];
  const out = [...new Set(listOf(v).filter((x) => allowed.includes(x)))];
  return out.length ? out : null;       // nothing valid: treated as absent
};

/** Valid fixed y-axis bounds: finite numbers with min < max (decision 90(9)); otherwise null. */
export function validBounds(min, max) {
  const a = typeof min === "string" ? (min.trim() === "" ? NaN : Number(min)) : min;
  const b = typeof max === "string" ? (max.trim() === "" ? NaN : Number(max)) : max;
  return Number.isFinite(a) && Number.isFinite(b) && a < b ? { min: a, max: b } : null;
}
const num = (v) => String(parseFloat(Number(v).toPrecision(10)));

/** Query string (with "?") from a state object, defaults left out. */
export function encodeState(st) {
  const q = [];
  if (st.date && isIsoDate(st.date)) q.push(`date=${st.date}`);
  const pinDates = (ps) => [...ps].sort((a, b) => a.slot - b.slot).map((p) => p.date);
  if (st.pins && st.pins.length) q.push(`pins=${pinDates(st.pins).join(",")}`);
  if (st.cmp && st.cmp.length) q.push(`cmp=${pinDates(st.cmp).join(",")}`);
  const on = st.ov ? URL_OVERLAYS.filter((k) => st.ov[k]) : [];
  if (on.length) q.push(`ov=${on.join(",")}`);
  if (st.cpi === "revised") q.push("cpi=revised");
  if (st.ovd) {
    const pinSet = new Set((st.pins || []).map((p) => p.date));
    const ds = [...st.ovd].filter((d) => d === "page" || pinSet.has(d));
    const ordered = [...(ds.includes("page") ? ["page"] : []), ...pinDates(st.pins || []).filter((d) => ds.includes(d))];
    const isDefault = ordered.length === 1 && ordered[0] === "page";
    if (!isDefault) q.push(`ovd=${ordered.length ? ordered.join(",") : "none"}`);
  }
  const hide = st.hide ? URL_COUNTRIES.filter((c) => st.hide.includes(c)) : [];
  if (hide.length) q.push(`hide=${hide.join(",")}`);
  if (st.basis === "comparison") q.push("basis=comparison");
  if (st.pairs) {
    const ps = URL_SPREAD_COUNTRIES.filter((c) => URL_PAIRS.includes(st.pairs[c]) && st.pairs[c] !== "2s10s")
      .map((c) => `${c}:${st.pairs[c]}`);
    if (ps.length) q.push(`pairs=${ps.join(",")}`);
  }
  // Decision 94(5): the Macro comparison's pair and values mode, only when not the default (US vs euro area, as known)
  if (st.mc && st.mc.length === 2 && MC_URL_CODES.includes(st.mc[0]) && MC_URL_CODES.includes(st.mc[1])
      && st.mc[0] !== st.mc[1] && !(st.mc[0] === "us" && st.mc[1] === "ea")) q.push(`mc=${st.mc.join(",")}`);
  if (st.mcv === "revised") q.push("mcv=revised");
  if (st.y) {
    const ys = Object.keys(st.y).sort().filter((k) => CHART_KEY_RE.test(k) && validBounds(st.y[k].min, st.y[k].max))
      .map((k) => `${k}:${num(st.y[k].min)},${num(st.y[k].max)}`);
    if (ys.length) q.push(`y=${ys.join(";")}`);
  }
  if (st.xs && st.xs.length) {
    const xs = [...new Set(st.xs)].filter((k) => CHART_KEY_RE.test(k)).sort();
    if (xs.length) q.push(`xs=${xs.join(",")}`);
  }
  return q.length ? `?${q.join("&")}` : "";
}

/** The state named in a query string. Only valid items are returned; pins and comparison pins keep the order given
 *  (slots are assigned in that order, as when pinning by hand) and are capped. */
export function decodeState(search) {
  let p;
  try { p = new URLSearchParams(search || ""); } catch { return {}; }
  const out = {};
  if (isIsoDate(p.get("date"))) out.date = p.get("date");
  if (p.has("pins")) { const d = dates(p.get("pins"), MAX_PINS); if (d.length) out.pins = d; }
  if (p.has("cmp")) { const d = dates(p.get("cmp"), MAX_CMP_PINS); if (d.length) out.cmp = d; }
  if (p.has("ov")) {
    const on = subset(p.get("ov"), URL_OVERLAYS);
    if (on) out.ov = Object.fromEntries(URL_OVERLAYS.map((k) => [k, on.includes(k)]));
  }
  if (p.get("cpi") === "revised" || p.get("cpi") === "as-known") out.cpi = p.get("cpi");
  if (p.has("ovd")) {
    const v = p.get("ovd");
    if (v === "none") out.ovd = [];
    else {
      const items = [...new Set(listOf(v).filter((x) => x === "page" || isIsoDate(x)))];
      const keep = items.filter((x) => x === "page" || (out.pins || []).includes(x));
      if (items.length) out.ovd = keep;
    }
  } else if (p.has("pinov")) {
    out.ovd = ["page", ...(out.pins || [])];       // an old decision 89 link: overlays for the page date and every pin
    out.fromPinov = true;
  }
  if (p.has("hide")) { const h = subset(p.get("hide"), URL_COUNTRIES); if (h) out.hide = h; }
  if (["native", "comparison"].includes(p.get("basis"))) out.basis = p.get("basis");
  if (p.has("pairs")) {
    const pairs = {};
    for (const item of listOf(p.get("pairs"))) {
      const [c, pair] = item.split(":");
      if (URL_SPREAD_COUNTRIES.includes(c) && URL_PAIRS.includes(pair)) pairs[c] = pair;
    }
    if (Object.keys(pairs).length) out.pairs = pairs;
  }
  if (p.has("mc")) {
    const mc = listOf(p.get("mc"));
    if (mc.length === 2 && MC_URL_CODES.includes(mc[0]) && MC_URL_CODES.includes(mc[1]) && mc[0] !== mc[1]) out.mc = mc;
  }
  if (p.get("mcv") === "revised" || p.get("mcv") === "as-known") out.mcv = p.get("mcv");
  if (p.has("y")) {
    const y = {};
    for (const item of (p.get("y") || "").split(";")) {
      const [k, v] = item.split(":");
      if (!CHART_KEY_RE.test(k || "") || !v) continue;
      const [a, b] = v.split(",");
      const bd = validBounds(a, b);
      if (bd) y[k] = bd;
    }
    if (Object.keys(y).length) out.y = y;
  }
  if (p.has("xs")) {
    const xs = [...new Set(listOf(p.get("xs")).filter((k) => CHART_KEY_RE.test(k)))];
    if (xs.length) out.xs = xs;
  }
  return out;
}

// Decision 90(9), L2-8 step 8: y-axis bounds. Auto keeps niceTicks over the data; Fixed uses exactly [min, max] with
// round ticks inside it; values outside are clipped at the plot edge and marked there.
export function axisTicks(lo, hi, count, bounds) {
  if (!bounds) return niceTicks(lo, hi, count);
  const t = niceTicks(bounds.min, bounds.max, count);
  const clean = (v) => parseFloat(v.toPrecision(12));
  const ticks = t.ticks.filter((v) => v >= bounds.min - 1e-9 && v <= bounds.max + 1e-9).map(clean);
  return { lo: bounds.min, hi: bounds.max, step: t.step, ticks, fixed: true };
}

/** Where a value sits against fixed bounds: "above", "below" or null (inside, or no bounds). */
export function outside(v, bounds) {
  if (!bounds || v === null || v === undefined || !Number.isFinite(v)) return null;
  return v > bounds.max + 1e-12 ? "above" : v < bounds.min - 1e-12 ? "below" : null;
}

/** The first index of each run of consecutive points outside the bounds, with its side: [{i, side}]. One chevron per
 *  run keeps long time series light; a curve's few points each start a run when isolated. */
export function outsideRuns(values, bounds) {
  const out = [];
  let prev = null;
  values.forEach((v, i) => {
    const side = outside(v, bounds);
    if (side && side !== prev) out.push({ i, side });
    prev = side;
  });
  return out;
}

// Decision 90(4): a pinned date whose curve comes from an earlier stored date reads the same everywhere.
export function pinLabel(pinDate, curveDate) {
  return curveDate && curveDate !== pinDate ? `${pinDate} (curve of ${curveDate})` : pinDate;
}

// Decision 90(6): short on-chart labels (the full wording stays in the legend and the tooltip).
export const POLICY_CHART_SHORT = { fed: "Fed", boe: "Bank Rate", ecb: "ECB depo", boj: "BoJ" };   // decision 93(2)
export function chartPolicyLabel(pol) {
  // decision 93(2): the same short names as the end labels ("Fed", "Bank Rate", "ECB depo", "BoJ")
  return endLabelText("policy", { value: pol.value, lower: pol.kind === "range" ? pol.lower : null,
    upper: pol.kind === "range" ? pol.upper : null, bank: pol.bank, name: pol.overlay_label });
}
export function chartCpiLabel(value, fmt = (v) => v.toFixed(2)) {
  return `CPI ${fmt(value)}%`;
}

/** Decision 90(6): a simple label placer. labels: [{y, x, anchor: "start"|"end", text}] in plot pixels; returns the
 *  same labels with y nudged so no two overlap (estimated width charW per character, height h), kept in [top, bottom].
 *  Labels are taken top to bottom; a label that would overlap a placed one moves below it, then above if it would
 *  leave the plot. */
export function placeLabels(labels, { top, bottom, charW = 6.2, h = 12 } = {}) {
  const box = (l) => {
    const w = l.text.length * charW;
    const x0 = l.anchor === "end" ? l.x - w : l.anchor === "middle" ? l.x - w / 2 : l.x;
    return { x0, x1: x0 + w, y0: l.y - h + 2, y1: l.y + 2 };
  };
  const hit = (a, b) => a.x0 < b.x1 && b.x0 < a.x1 && a.y0 < b.y1 && b.y0 < a.y1;
  const placed = [];
  const order = labels.map((l, i) => ({ ...l, i })).sort((a, b) => a.y - b.y);
  for (const l of order) {
    let y = Math.min(Math.max(l.y, top + h), bottom);
    let guard = 0;
    while (placed.some((q) => hit(box({ ...l, y }), box(q))) && guard < 40) {
      const blocker = placed.filter((q) => hit(box({ ...l, y }), box(q))).sort((a, b) => b.y - a.y)[0];
      y = blocker.y + h + 1;
      if (y > bottom) { y = Math.min(...placed.map((q) => q.y)) - h - 1; }
      guard += 1;
    }
    placed.push({ ...l, y });
  }
  return placed.sort((a, b) => a.i - b.i).map(({ i, ...l }) => l);
}

/** WCAG contrast ratio of two #rrggbb colours (decision 90(6): chart text at least 4.5:1). */
export function contrastRatio(fg, bg) {
  const lum = (hex) => {
    const c = hex.replace("#", "").match(/../g).map((x) => parseInt(x, 16) / 255)
      .map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  };
  const a = lum(fg), b = lum(bg);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

// Decision 91(1): a link reproduces the sender's view. When the address names at least one setting, every setting it
// does not name takes its default, never this browser's saved choice; a bare address (no parameter) uses the saved
// choices as before. The reader's own later changes are saved as usual.
export const URL_SETTING_KEYS = ["date", "pins", "cmp", "ov", "cpi", "ovd", "pinov", "hide", "basis", "pairs", "y", "mc", "mcv", "xs"];
export function isLinkState(search) {
  let p;
  try { p = new URLSearchParams(search || ""); } catch { return false; }
  return URL_SETTING_KEYS.some((k) => p.has(k));
}

/** The starting overlays, CPI mode, hidden charts and Slopes basis. stored: {policy, cpi, real, cpiMode, hide, basis}
 *  from localStorage (or null); url: decodeState(search). */
export function initialSettings(search, stored) {
  const url = decodeState(search);
  const defaults = { policy: false, cpi: false, real: false, cpiMode: "as-known", hide: [], basis: "native" };
  const base = isLinkState(search) ? defaults : { ...defaults, ...(stored || {}) };
  return {
    policy: url.ov ? url.ov.policy : base.policy, cpi: url.ov ? url.ov.cpi : base.cpi, real: url.ov ? url.ov.real : base.real,
    cpiMode: url.cpi || base.cpiMode, hide: url.hide || base.hide || [], basis: url.basis || base.basis,
  };
}

// ---------------------------------------------------------------------------
// Decision 107(5), (10): the comparison chart's ranking by yield, its hover snapping and the "interp." values
// ---------------------------------------------------------------------------

/** The value of the drawn monotone curve at x (the same Hermite segments as monotonePath, from monotoneTangents);
 *  null outside [first x, last x]. `pts`: [{x, y}] sorted by x. */
export function monotoneAt(pts, x, tol = 1e-9) {
  const n = pts.length;
  if (!n || x < pts[0].x - tol || x > pts[n - 1].x + tol) return null;
  const hit = pts.find((p) => Math.abs(p.x - x) < tol);
  if (hit) return hit.y;
  const t = monotoneTangents(pts);
  let i = 0;
  while (i < n - 2 && pts[i + 1].x < x) i += 1;
  const a = pts[i], b = pts[i + 1], h = b.x - a.x, u = (x - a.x) / h;
  const h00 = 2 * u ** 3 - 3 * u ** 2 + 1, h10 = u ** 3 - 2 * u ** 2 + u, h01 = -2 * u ** 3 + 3 * u ** 2, h11 = u ** 3 - u ** 2;
  return h00 * a.y + h10 * h * t[i] + h01 * b.y + h11 * h * t[i + 1];
}

/** Items ordered by value, highest first; items without a value last; ties keep their input (fixed) order. */
export function rankByValue(items, valueOf) {
  return items.map((it, i) => ({ it, i, v: valueOf(it) }))
    .sort((a, b) => {
      const an = a.v === null || a.v === undefined || Number.isNaN(a.v), bn = b.v === null || b.v === undefined || Number.isNaN(b.v);
      if (an !== bn) return an ? 1 : -1;
      if (!an && a.v !== b.v) return b.v - a.v;
      return a.i - b.i;
    }).map((x) => x.it);
}

/** Decision 107(6), V6: the conversion-sizes table grouped by maturity (2y, then 10y, then 30y, i.e. ascending), each
 *  group ordered by converted yield, highest first; `first` marks a group's first row (a thin rule above it). */
export function groupConversionRows(rows) {
  const tenors = [...new Set(rows.map((r) => r.tenor))].sort((a, b) => a - b);
  return tenors.flatMap((t) => rankByValue(rows.filter((r) => r.tenor === t), (r) => r.converted)
    .map((r, i) => ({ ...r, first: i === 0 })));
}

/** Decision 107(10), S2: the comparison hover snaps to whole years from 1 year to the longest maturity, and below
 *  1 year to the curves' own points. */
export function compareSnapYears(series) {
  const all = series.flatMap((s) => s.points.map((p) => p.years));
  if (!all.length) return [];
  const max = Math.max(...all);
  const sub = [...new Set(all.filter((y) => y < 1 - 1e-9))];
  const whole = [];
  for (let y = 1; y <= max + 1e-9; y += 1) whole.push(y);
  return [...sub, ...whole].sort((a, b) => a - b);
}
