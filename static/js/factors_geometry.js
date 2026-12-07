// Lab 3, L3-2b (decision 121(4)): pure helpers for the geometry views on /factors: the compass's scale, the
// camera-independent world transform of the regression plane, the ellipsoid's drawn axes, the bowl's height scale and
// the view sizes. No DOM, no Three.js: tested in Node (tests/js/factors_geometry.test.mjs). The 3D scenes are in
// factors_3d.js, which imports Three.js only from /static/vendor/three/ (through the page's import map).

export const VIEWS = ["compass", "plane", "bowl", "ellipsoid"];
export const THREE_URL = "/static/vendor/three/three.module.js";
export const ORBIT_URL = "/static/vendor/three/OrbitControls.js";
export const GEO_SIZES = { S: 360, M: 560 };                     // L: the section's width

/** The drawing width in px for S, M or L (L fills the available width, never below M). */
export function geoWidth(size, avail) {
  // 155(6): L is the full room: at least M (560 px) when the room allows, never wider than the room.
  if (size === "L") return avail > 0 ? Math.floor(avail) : GEO_SIZES.M;
  const w = GEO_SIZES[size] || GEO_SIZES.M;
  // 154 (found in its 375 px check): S and M never wider than the room the section has, so the page never scrolls
  // sideways on a phone; with no measured room (a closed drawer) the fixed size stands.
  return avail > 0 ? Math.min(w, Math.max(240, Math.floor(avail))) : w;
}

/** Compass: one scale for both axes, so a unit is the same length horizontally and vertically, with 15% margin. */
export const COLLAPSED = 1e-6;

export function compassScale(points, book, half) {
  const vals = [];
  for (const p of points) if (p.x != null) vals.push(Math.abs(p.x), Math.abs(p.y));
  if (book) vals.push(Math.abs(book.x), Math.abs(book.y));
  // 132 B2: when every plotted value is 0 (the range collapses), a fixed ±1 (one standard deviation) range, so the
  // ticks read −1.00 … 1.00 rather than all "0.00".
  const top = Math.max(0, ...vals);
  const m = top < COLLAPSED ? 1 : top * 1.15;
  return { max: m, k: half / m, toPx: (x, y) => [half + (x * half) / m, half - (y * half) / m] };
}

/** Round axis ticks for ±max. */
export function ticks(max) {
  const raw = max / 3;
  const p = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((x) => x * p).find((x) => x >= raw) || raw;
  const out = [];
  for (let v = -Math.floor(max / step) * step; v <= max + 1e-12; v += step) out.push(Math.round(v / step) * step);
  return out;
}

/** The plane's basis coordinates (e₁, e₂, e₃) -> world (x, y-up, z): e₃ (the residual direction) points up, so the
 *  plane span(x₁, x₂) is the horizontal floor. A permutation, hence orthogonal: angles and lengths are kept. */
export function toWorld(v) {
  return [v[0], v[2], v[1]];
}

export function dot(a, b) {
  return a.reduce((s, x, i) => s + x * b[i], 0);
}

/** The plane view's world vectors (from the API's `draw`, already divided by |y|). y, ŷ and ε keep their scale (|y| =
 *  1); x₁ and x₂ are drawn as unit directions: they only span the plane, and their lengths (factor units, bp or %,
 *  against the instrument's %) carry no meaning in this picture. */
export function planeWorld(draw) {
  const out = {};
  for (const k of ["y", "yhat", "resid"]) out[k] = toWorld(draw[k]);
  for (const k of ["x1", "x2"]) {
    const v = toWorld(draw[k]);
    const n = Math.hypot(...v) || 1;
    out[k] = v.map((x) => x / n);
  }
  out.residFrom = out.yhat;                                          // ε is drawn from ŷ to y
  return out;
}

/** The ellipsoid's drawn axes: half-lengths c√λ along each eigenvector, times the fit scale. */
export function ellipsoidAxes(eigenvalues, eigenvectors, c, scale) {
  return eigenvalues.map((lam, i) => ({ dir: eigenvectors[i], half: c * Math.sqrt(Math.max(0, lam)) * scale }));
}

/** The scale that fits the c = 2 ellipsoid (its longest half-axis) into a radius of `radius` world units. */
export function ellipsoidFit(eigenvalues, radius = 1) {
  return radius / (2 * Math.sqrt(Math.max(...eigenvalues)));
}

/** The bowl's heights in world units: z / zmax × h (the floor at 0). */
export function bowlHeight(z, zmax, h = 1.6) {
  return zmax > 0 ? (z / zmax) * h : 0;
}

export const SCALES = ["cov", "corr"];                            // 122(4)(c): the ellipsoid's scale

/** The geometry request's query: the page's base query (window, frequency, exclusions, hypothetical book) plus the
 *  view, its pickers and, for the ellipsoid, the scale (122(4)(c)). */
export function geoQuery(base, g) {
  const p = new URLSearchParams(base);
  for (const k of ["mode", "factor", "shock", "shocks", "m", "lam", "rho"]) p.delete(k);
  if (g.view === "compass" && Array.isArray(g.inst)) p.set("inst", g.inst.join(","));
  p.set("view", g.view);
  for (const k of ["f1", "f2", "series", "a", "b", "c"]) p.set(k, g[k]);
  if (g.view === "ellipsoid") p.set("scale", SCALES.includes(g.scale) ? g.scale : "cov");
  return p.toString();
}

/** The ellipsoid's axis label: the instruments, in % (covariance) or in s.d. (correlation). */
export function ellipsoidAxisLabel(keys, scale) {
  return `axes x, y, z = ${keys.join(", ")} (${scale === "corr" ? "s.d." : "% a year"})`;
}

/** The coverage readout (122(4)(b)): observed share inside each surface beside the normal one; and the tail row,
 * the share outside c = 3 beside P(χ²₃ > 9) (124(3); no c = 3 surface is drawn). */
export function coverageText(cov) {
  const pc = (x) => `${(x * 100).toFixed(1)}%`;
  const rows = ["1", "2"].map((c) => `inside c = ${c}: ${pc(cov[c].observed)} of points (normal ${pc(cov[c].normal)})`);
  if (cov["3"]) rows.push(`outside c = 3: ${pc(cov["3"].observed_outside)} of points (normal ${pc(cov["3"].normal_outside)})`);
  return rows.join("; ");
}

/** The bowl's drawing scale (122(3)): weights from −wmax to wmax are drawn in the same ±2 world box, so the camera
 *  framing holds whatever the range; the readout states the range. */
export function bowlScale(wmax) {
  return 2 / (wmax || 2);
}

/** Signed number text with the true minus sign (85(3)). */
export function signed(x, d = 2) {
  if (x == null || Number.isNaN(x)) return "—";
  const t = Math.abs(x).toFixed(d);
  return Number(t) === 0 ? t : (x < 0 ? "−" : "+") + t;
}

// ---- 128 B3: the compass picker, ranked strip and labels ---------------------------------------------------------

export const COMPASS_DEFAULT = ["ES", "NQ", "CL", "GC"];
export const LABEL_LIMIT = 8;                                       // above this many points, labels on hover only

/** The picker's default: the book's (or the hypothetical book's) holdings, else ES, NQ, CL, GC; only known series. */
export function compassDefault(holdings, available) {
  const avail = new Set(available || []);
  const held = Object.keys(holdings || {}).filter((k) => avail.has(k));
  return held.length ? held : COMPASS_DEFAULT.filter((k) => avail.size === 0 || avail.has(k));
}

/** The ranked strip: the points sorted by standardised beta on Factor 1, largest first (ties by name), each with its
 *  ±1 standard error interval. */
export function stripRows(points) {
  return (points || []).filter((p) => p && Number.isFinite(p.x))
    .map((p) => ({ key: p.key, x: p.x, se: Number.isFinite(p.se_x) ? p.se_x : 0, lo: p.x - (p.se_x || 0), hi: p.x + (p.se_x || 0),
      exact: !!p.exact, kind: p.kind || (p.exact ? "exact" : "regression"), label: p.label || p.key }))
    .sort((a, b) => b.x - a.x || a.key.localeCompare(b.key));
}

/** Label placement without overlaps: each label (w × h px, by default to the upper right of its point) is tried at
 *  eight offsets, the first free one kept; above LABEL_LIMIT points every label is shown on hover only. With `bounds`
 *  ({x0, y0, x1, y1}, the plot box; 134(3)) a try is kept only when its box lies wholly inside, and a label shown on
 *  hover is clamped inside too. Returns [{key, dx, dy, hidden}] in the input order. */
export function placeLabels(pts, { w = 34, h = 12, limit = LABEL_LIMIT, obstacles = [], bounds = null } = {}) {
  const inside = (box) => !bounds || (box.x >= bounds.x0 && box.y >= bounds.y0 && box.x + box.w <= bounds.x1 && box.y + box.h <= bounds.y1);
  const fallback = (p) => {
    const pw = p.w || w;
    let dx = 6, dy = -6;
    if (bounds) {                                                    // clamp the hover label's box into the plot box
      const x = Math.min(Math.max(p.px + dx, bounds.x0), bounds.x1 - pw);
      const top = Math.min(Math.max(p.py + dy - h + 2, bounds.y0), bounds.y1 - h);
      dx = x - p.px; dy = top + h - 2 - p.py;
    }
    return { key: p.key, dx, dy, hidden: true };
  };
  if (pts.length > limit) return pts.map(fallback);
  const boxes = [...obstacles];                                      // 132 B2: e.g. the axis tick labels
  const hit = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
  const dots = pts.map((p) => ({ x: p.px - 4, y: p.py - 4, w: 8, h: 8 }));
  return pts.map((p) => {
    const pw = p.w || w;                                              // a label's own width when given (132(2))
    const tries = [[6, -6], [6, 14], [-6 - pw, -6], [-6 - pw, 14], [-pw / 2, -12], [-pw / 2, 20], [10, 4], [-10 - pw, 4]];
    for (const [dx, dy] of tries) {
      const box = { x: p.px + dx, y: p.py + dy - h + 2, w: pw, h };
      if (inside(box) && !boxes.some((b) => hit(box, b)) && !dots.some((d) => hit(box, d))) {
        boxes.push(box);
        return { key: p.key, dx, dy, hidden: false };
      }
    }
    return fallback(p);                                               // no free place: hover only, inside the box
  });
}

/** A label's width in px at the charts' 11.5 px sans (about 6.3 px a character, plus padding). */
export function labelWidth(text) {
  return 6.3 * String(text || "").length + 4;
}

/** 134(3): the ranked strip's left margin holds the widest row label (right-aligned at left − 8) inside the box. */
export function stripLeft(rows, min = 70) {
  return Math.max(min, Math.ceil(Math.max(0, ...(rows || []).map((r) => labelWidth(r.label || r.key))) + 12));
}

/** The label boxes of the strip's row labels (right-aligned at left − 8), for the clamp test. */
export function stripLabelBoxes(rows, left, top = 26, rowH = 24) {
  return (rows || []).map((r, i) => {
    const w = labelWidth(r.label || r.key);
    const y = top + i * rowH + rowH / 2;
    return { key: r.key, x: left - 8 - w, y: y - 8, w, h: 12 };
  });
}

// ---- 128 B5: 3D view presets --------------------------------------------------------------------------------------

export const PRESETS_3D = ["top", "front", "side", "iso"];

/** Camera position for a preset at distance `dist` from the target (y is up): top looks straight down (a hair off the
 *  axis so the orbit controls keep their up direction), front along +z, side along +x, isometric along (1, 1, 1). */
export function presetCamera(name, dist, target = [0, 0, 0]) {
  const d = dist || 3;
  const v = { top: [0, d, d * 1e-3], front: [0, 0, d], side: [d, 0, 0], iso: [d / Math.sqrt(3), d / Math.sqrt(3), d / Math.sqrt(3)] }[name];
  if (!v) return null;
  return v.map((x, i) => x + target[i]);
}
/** 138(1): an axis of the regression plane: the factor's name, with " | others" when the other k − 2 factors are
 *  partialled out. */
export function planeAxisName(j, i) {
  const b = (j && j.betas || [])[i];
  if (!b) return "—";
  return j.partialled ? `${b.name} | others` : b.name;
}

// 145(5): Factor betas (2D) on standardised betas (β × s(factor), % per one standard deviation; the default) or raw betas
// in their own units (% per % or % per bp) with ±1 Newey–West standard error. An instrument that maps exactly onto its
// own factor sits at 1 on that axis in Raw and at 1 × s(factor) in Standardised.
export const RAW_NOTE = "Raw axes carry different units, so the picture's shape depends on the units; standardised betas are comparable across factors.";

export function scaledPoints(points, scale) {
  if (scale !== "raw") return points || [];
  return (points || []).map((p) => (p && Number.isFinite(p.x_raw) ? { ...p, x: p.x_raw, y: p.y_raw, se_x: p.se_x_raw, se_y: p.se_y_raw } : p));
}

export function axisLabel(axis, scale) {
  return scale === "raw" ? (axis.raw_label || axis.label) : axis.label;
}

/** The quadrant label's two lines; the first ends with " ·", so the text reads "<x side> · <y side>" even when the
 *  lines are joined (the typesetter merges an SVG text's lines: "risesrises", found in Anvith's review). */
export function quadrantLines(q) {
  if (!q) return [];
  if (q.x && q.y) return [`${q.x} ·`, q.y];
  return [q.text || ""];
}

// ---- 151(4): Factor betas, clearer -----------------------------------------------------------------------------------

const M = "−";
const fx = (x, d) => (Number.isFinite(x) ? (x < 0 && Number(Math.abs(x).toFixed(d)) !== 0 ? M : "") + Math.abs(x).toFixed(d) : "—");
const sgn = (x, d) => (Number.isFinite(x) ? (x > 0 && Number(x.toFixed(d)) !== 0 ? "+" : "") + fx(x, d) : "—");

/** The move a raw beta is per: "1%" for a price factor, "1 bp" for a Δ factor (the factor's own unit). */
export function rawPer(axis) {
  return /bp/.test((axis && (axis.raw_unit || axis.factor_unit)) || "") ? "1 bp" : "1%";
}

/** 151(4): the chart title, stating the mode and the unit in full. `inst` one instrument's code, or null for several.
 *  "Standardised" is β × the factor's standard deviation (not a z-score of the instrument). */
export function betaTitle(scale, axes, inst = null) {
  const who = inst ? `${inst}'s` : "each instrument's";
  const sdText = (a) => `${a.name} (1 s.d. = ${fx(a.factor_sd, 3)}${/bp/.test(a.factor_unit || "") ? " bp" : "%"})`;
  if (scale === "raw") {
    return `Raw β: ${who} % move per ${axes.map((a) => `${rawPer(a)} move in ${a.name}`).join(", and per ")}`;
  }
  return `Standardised β: ${who} % move per 1 s.d. move in ${axes.map(sdText).join(" and in ")}`;
}

/** A point's value label, "−0.468 ± 0.086" (one axis) or "x, y" with their errors (two axes), in the chosen scale. */
export function valueLabel(p, two = false) {
  const one = (v, s) => (s ? `${sgn(v, 3)} ± ${fx(s, 3)}` : `${sgn(v, 3)}`);
  return two ? `${one(p.x, p.se_x)}; ${one(p.y, p.se_y)}` : one(p.x, p.se_x);
}

/** 151(4): the table under the chart: one row per instrument and axis: raw β, its standard error, t, the standardised
 *  β (= raw × the factor's s.d.) and N; "—" where it does not apply (an exact-mapped instrument has no s.e., t or N). */
export function betaTableRows(points, axes) {
  const out = [];
  for (const p of points || []) {
    if (p.missing || p.x == null) continue;
    axes.forEach((a, i) => {
      const raw = i ? p.y_raw : p.x_raw, se = i ? p.se_y_raw : p.se_x_raw;
      const t = p.exact || !se ? null : raw / se;
      out.push({ key: p.key, factor: a.factor, cells: [p.label || p.key, a.name, sgn(raw, 4), p.exact ? "—" : fx(se, 4),
        t == null ? "—" : sgn(t, 2), sgn(raw * a.factor_sd, 3), p.n == null ? "—" : String(p.n)] });
    });
  }
  return out;
}

/** 151(4): the legend lists only what is drawn. */
export function betaLegend(points, scale) {
  const kinds = new Set((points || []).filter((p) => p && p.x != null).map((p) => p.kind));
  const raw = scale === "raw";
  const items = [];
  if (kinds.has("regression")) items.push(["#0B3D91", raw ? "regression (raw β) ± 1 standard error (Newey–West)" : "regression (standardised β) ± 1 standard error"]);
  if (kinds.has("exact")) items.push(["#C2410C", raw ? "a factor's own series (1 on its own axis)" : "a factor's own series (1 standard deviation)"]);
  if (kinds.has("hollow")) items.push(["#C2410C", "hollow: regression with its own factor left out (Regression model table)"]);
  return items;
}
