// Decision 154(5): the "CTA trend state" card in /factors' Regime section. Pure helpers (Node-tested): the table rows,
// the arrows and alignment, the diverging composite bar, the cumulative-return chart (SVG string) and its statistics.
// Every number comes from /api/factors/cta-trend and /api/factors/tsmom; nothing here recomputes a signal.

const M = "−";
const fin = (x) => typeof x === "number" && Number.isFinite(x);
const fx = (x, d) => (fin(x) ? (x < 0 && Number(Math.abs(x).toFixed(d)) !== 0 ? M : "") + Math.abs(x).toFixed(d) : "—");
const sg = (x, d) => (fin(x) ? (x > 0 && Number(x.toFixed(d)) !== 0 ? "+" : "") + fx(x, d) : "—");

export const SECTOR_ORDER = ["Equity", "Rates", "FX", "Commodities"];
export const SECTOR_COLOURS = { Equity: "var(--cv-us)", Rates: "var(--cv-ea)", FX: "var(--cv-uk)", Commodities: "var(--cv-jp)" };
// 155(1), (4): the headline (sector-equal) is always drawn; the toggles add the sectors and the instrument-equal variant
// (dashed, its own colour); every toggle carries a swatch of its line.
export const VARIANT = "TSMOM_IE";
export const TOGGLES = [...SECTOR_ORDER, VARIANT];
export const LINE_STYLE = { TSMOM: { colour: "var(--ink)", width: 2, dash: "" },
  [VARIANT]: { colour: "var(--chart-ink)", width: 1.6, dash: "6 4" },
  ...Object.fromEntries(SECTOR_ORDER.map((s) => [s, { colour: SECTOR_COLOURS[s], width: 1.4, dash: "" }])) };
export const TOGGLE_LABELS = { Equity: "Equity", Rates: "Rates", FX: "FX", Commodities: "Commodities",
  [VARIANT]: "Instrument-equal (variant)" };
export const ROLL_LABEL = "estimated next roll (median lead over the last 8 rolls)";
// 155(3): the statistics labelled exactly as computed
export const STAT_HEADERS = ["Series", "CAGR (%)", "Volatility, annualised √252 (%)",
  "Sharpe (arithmetic mean × 252 / annualised volatility; excess return, no T-bill subtraction)",
  "Max drawdown, compounded (%)", "N"];

/** A toggle button's swatch: the colour and dash of its line. */
export function swatch(key) {
  const s = LINE_STYLE[key];
  return s ? { colour: s.colour, dash: s.dash } : null;
}

/** A horizon's return in % with its arrow: "▲ +3.5", "▼ −6.1", "—" (with the reason as the title). */
export function retCell(h) {
  if (!h || !fin(h.R)) return { text: "—", title: (h && h.reason) || "" };
  const arrow = h.R > 0 ? "▲" : h.R < 0 ? "▼" : "•";
  return { text: `${arrow} ${sg(h.R * 100, 1)}`, title: `z ${fx(h.z, 2)}, signal ${sg(h.s, 2)}` };
}

/** The composite bar: half-width share in % of the cell (−1 … +1 around the centre) and its side. */
export function compositeBar(c) {
  if (!fin(c)) return null;
  const v = Math.max(-1, Math.min(1, c));
  return { side: v < 0 ? "neg" : "pos", half: Math.abs(v) * 50, text: sg(c, 2) };
}

// 161(2): a sector row's blank cells read "·" (not "—", which means missing data), with this hover text (from the payload)
export const SECTOR_CELL = "·";
export const SECTOR_CELL_TITLE = "sector rows summarise the families below: the mean of their composites";

/** 161(2): a sector row's Alignment: "short (mean of 2)", "long (mean of 6)", "— (none)". */
export function sectorAlignment(s) {
  if (!s || !s.count) return "— (none)";
  const word = s.alignment === "long" ? "long" : s.alignment === "short" ? "short" : "flat";
  return `${word} (mean of ${s.count})`;
}

/** 161(1): the drawer's one-line summary: "Equity −0.28 · Rates −0.19 · FX −0.59 · Commodities −0.23 (as of 2026-11-27)",
 * the composites from the payload, only formatted here. */
export function trendSummary(m) {
  if (!m || !Array.isArray(m.sectors) || !m.sectors.length) return "no futures families imported";
  const parts = SECTOR_ORDER.map((name) => m.sectors.find((s) => s.sector === name)).filter(Boolean)
    .map((s) => `${s.sector} ${fin(s.composite) ? sg(s.composite, 2) : "—"}`);
  const dates = ((m.families) || []).map((f) => f.last_date).filter(Boolean).sort();
  return parts.join(" · ") + (dates.length ? ` (as of ${dates[dates.length - 1]})` : "");
}

/** 161(6): the sentence under the chart's heading: what each drawn line is, from the payload's chart_text
 * (built from SERIES_LABELS and SECTORS on the server). */
export function chartSentence(m, show = []) {
  const ct = m && m.chart_text;
  if (!ct || !ct.series) return "";
  const extra = TOGGLES.filter((k) => show.includes(k)).map((k) => ct.series[k]).filter(Boolean);
  return `${ct.lead} ${ct.series.TSMOM}` + (extra.length ? `; beside it, ${extra.join("; ")}` : "") + ".";
}

/** Table 1's rows: the four sector summary rows, then the families grouped by sector. */
export function trendRows(m) {
  if (!m || !Array.isArray(m.families)) return [];
  const byKey = Object.fromEntries(m.families.map((f) => [f.key, f]));
  const out = [];
  for (const s of m.sectors || []) {
    out.push({ kind: "sector", key: s.sector, label: `${s.sector} (${s.count} of ${s.members.length})`, last: "",
      cells: [null, null, null], alignment: sectorAlignment(s), composite: s.composite });
  }
  for (const sec of SECTOR_ORDER) {
    const members = ((m.sectors || []).find((s) => s.sector === sec) || { members: [] }).members;
    for (const k of members) {
      const f = byKey[k];
      if (!f) continue;
      out.push({ kind: "family", key: k, sector: sec, label: k, last: f.last_date,
        cells: ["1M", "3M", "12M"].map((h) => retCell(f.horizons[h])), alignment: f.alignment.text, composite: f.composite });
    }
  }
  return out;
}

/** Table 2's rows: σ̂, the reference weight, the vol-driven change and the flip thresholds (% and price). */
export function triggerRows(m) {
  return ((m && m.families) || []).map((f) => {
    const flips = ["1M", "3M", "12M"].map((h) => {
      const x = f.horizons[h] && f.horizons[h].flip;
      if (!x) return "—";
      const word = x.direction === "below" ? "below" : x.direction === "above" ? "above" : "at";
      const price = fin(x.price) ? ` (${x.price.toFixed(x.price >= 100 ? 2 : 4)})` : "";
      return `${word} ${sg(x.r_star * 100, 2)}%${price}`;
    });
    const roll = f.next_roll && f.next_roll.due ? ` · ${ROLL_LABEL}: next business day` : "";
    return { key: f.key, cells: [f.key, fin(f.sigma) ? fx(f.sigma * 100, 1) : "—",
      fin(f.reference_weight) ? sg(f.reference_weight, 2) : "—",
      fin(f.vol_change_21d) ? sg(f.vol_change_21d * 100, 1) : "—", ...flips.map((t) => t + (t !== "—" ? roll : ""))],
      rollDue: !!(f.next_roll && f.next_roll.due), rollNote: f.next_roll ? `held ${f.next_roll.held}; ${ROLL_LABEL}: ${f.next_roll.expected}` : "" };
  });
}

/** Cumulative return paths (wealth − 1) from per-period returns; a null return carries the path. */
export function cumulative(returns) {
  let w = 1;
  return returns.map((r) => { if (fin(r)) w *= 1 + r; return fin(r) || w !== 1 ? w - 1 : null; });
}

/** The chart as an SVG string: TSMOM always, the toggled sectors beside it. */
export function trendChartSvg(t, show = [], width = 640) {
  const h = Math.round(Math.max(200, Math.min(320, width * 0.45)));
  const pad = { l: 52, r: 12, t: 12, b: 28 };
  if (!t || !t.dates || !t.dates.length) return "";
  const keys = ["TSMOM", ...TOGGLES.filter((s) => show.includes(s))];
  const paths = Object.fromEntries(keys.map((k) => [k, cumulative(t.series[k] || [])]));
  const vals = keys.flatMap((k) => paths[k].filter(fin)).concat([0]);
  const lo = Math.min(...vals), hi = Math.max(...vals), span = hi - lo || 0.01;
  const n = t.dates.length;
  const X = (i) => pad.l + (n === 1 ? 0 : (i / (n - 1)) * (width - pad.l - pad.r));
  const Y = (v) => pad.t + (1 - (v - (lo - span * 0.05)) / (span * 1.1)) * (h - pad.t - pad.b);
  const lines = keys.map((k) => {
    let d = "";
    paths[k].forEach((v, i) => { if (fin(v)) d += `${d ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`; });
    const st = LINE_STYLE[k];
    return `<path class="fx-trend-line" data-key="${k}" d="${d}" fill="none" stroke="${st.colour}" stroke-width="${st.width}"` +
      (st.dash ? ` stroke-dasharray="${st.dash}"` : "") + "/>";
  }).join("");
  const ticks = [lo, 0, hi].filter((v, i, a) => a.indexOf(v) === i).map((v) =>
    `<line class="fx-gridline" x1="${pad.l}" x2="${width - pad.r}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}"/>` +
    `<text class="tick" x="${pad.l - 6}" y="${(Y(v) + 4).toFixed(1)}" text-anchor="end">${sg(v * 100, 0)}%</text>`).join("");
  const xl = `<text class="tick" x="${pad.l}" y="${h - 8}">${t.dates[0]}</text>` +
    `<text class="tick" x="${width - pad.r}" y="${h - 8}" text-anchor="end">${t.dates[n - 1]}</text>`;
  return `<svg class="fx-trend-chart" id="fx-trend-svg" width="${width}" height="${h}" viewBox="0 0 ${width} ${h}" role="img" ` +
    `aria-label="Cumulative return of the 12-futures TSMOM factor">${ticks}${xl}${lines}</svg>`;
}

/** The statistics rows under the chart: annualised return, volatility, Sharpe, max drawdown, N. */
export function statRows(t, show = []) {
  if (!t || !t.stats) return [];
  return ["TSMOM", ...TOGGLES.filter((s) => show.includes(s))].filter((k) => t.stats[k]).map((k) => {
    const s = t.stats[k];
    return { key: k, cells: [k === "TSMOM" ? "TSMOM (12 futures, sector-equal)" : k === VARIANT ? "TSMOM (instrument-equal), a variant" : k, fin(s.ann_return) ? sg(s.ann_return * 100, 1) : "—",
      fin(s.ann_vol) ? fx(s.ann_vol * 100, 1) : "—", fin(s.sharpe) ? sg(s.sharpe, 2) : "—",
      fin(s.max_drawdown) ? fx(s.max_drawdown * 100, 1) : "—", String(s.n)] };
  });
}
