// Decision 198(3)-(5): pure helpers for the equity book's measures, the model-based fallback and the historical
// episodes on /factors (Node-tested). No DOM, no network. R3: no helper returns "null", "undefined" or "NaN".

import { fmtUsd, fmtPct } from "./factors_core.js";

const fin = (x) => typeof x === "number" && Number.isFinite(x);
const usd = (x) => (fin(x) ? fmtUsd(x) : "—");
const pct = (x, d = 1) => (fin(x) ? fmtPct(x, d) : "—");
const days = (x) => (fin(x) ? (x < 0.1 ? "under 0.1" : x.toFixed(1)) : "—");

export const OUT_OF_SCOPE = "Out of scope: options and other non-linear instruments, currencies other than USD, and " +
  "intraday data (register 13.71(4)).";
export const EPISODE_LABEL = "scenario, not a forecast; today's book held through a past episode";

/** The exposure block as label·value rows (USD, then % of the account value when one is entered). */
export function exposureRows(m) {
  if (!m || !m.exposure) return [];
  const e = m.exposure;
  const withPct = (u, p) => (m.account_usd ? `${usd(u)} (${pct(p)})` : usd(u));
  return [["Long", withPct(e.long_usd, e.long)], ["Short", withPct(e.short_usd, e.short)],
    ["Gross", withPct(e.gross_usd, e.gross)], ["Net", withPct(e.net_usd, e.net)],
    ["Beta-adjusted net", withPct(m.beta.beta_adjusted_net_usd, m.beta.beta_adjusted_net)],
    ["Top 10 positions' share of gross", pct(m.concentration.top10_share)],
    ["Largest position's share of gross", m.concentration.largest ? `${pct(m.concentration.largest_share)} (${m.concentration.largest})` : "—"]];
}

/** The per-holding beta table: Holding | Notional (USD) | β | Rows | β × notional (USD). */
export function betaRows(m) {
  if (!m || !m.beta) return [];
  return m.beta.rows.map((r) => ({ key: r.key, cells: [r.label, usd(r.notional_usd),
    fin(r.beta) ? r.beta.toFixed(2) : (r.reason || "too few rows"), r.rows == null ? "—" : String(r.rows),
    fin(r.beta_usd) ? usd(r.beta_usd) : "left out"] }));
}

export function betaNote(m) {
  if (!m || !m.beta) return "";
  const out = m.beta.left_out.length ? ` Left out of the sum: ${m.beta.left_out.map((x) => `${x.label} (${x.reason})`).join(", ")}.` : "";
  return `β basis: ${m.beta.basis === "raw" ? "raw" : m.beta.basis}.${out}`;
}

/** Sector | Gross (USD) | Net (USD) | Share of gross | Holdings. */
export function sectorRows(m) {
  if (!m || !m.sectors) return [];
  return m.sectors.map((s) => ({ key: s.sector, cells: [s.sector, usd(s.gross_usd), usd(s.net_usd), pct(s.gross_share),
    s.keys.join(", ")] }));
}

/** Holding | Notional (USD) | ADV$ (USD) | Days to liquidate. */
export function liquidityRows(m) {
  if (!m || !m.liquidity) return [];
  return m.liquidity.rows.map((r) => ({ key: r.key, cells: [r.label, usd(r.notional_usd),
    fin(r.adv_usd) ? usd(r.adv_usd) : (r.reason || "no volume stored"), fin(r.days) ? days(r.days) : "—"] }));
}

export function liquidityLine(m) {
  if (!m || !m.liquidity) return "";
  const l = m.liquidity;
  const p = `${Math.round(l.participation * 1000) / 10}%`;
  const w = l.share_within || {};
  const shares = ["1", "5", "10"].map((d) => `${d} day${d === "1" ? "" : "s"} ${pct(w[d], 0)}`).join(", ");
  const slow = l.slowest ? `Slowest holding: ${l.slowest.label}, ${days(l.slowest.days)} days. ` : "";
  const none = l.no_volume.length ? ` No volume stored: ${l.no_volume.map((x) => x.label).join(", ")} (outside these shares).` : "";
  return `At a participation rate of ${p} of median daily dollar volume: ${slow}Share of gross sellable within ${shares}.${none}`;
}

/** The model-based figures (198(4)(2)) as label·value rows. */
export function modelBasedRows(mb) {
  if (!mb || !fin(mb.sigma_annual_usd)) return [];
  return [["Book volatility, model-based (USD a year)", usd(mb.sigma_annual_usd)],
    ["Factor share of variance", pct(mb.factor_share)], ["Specific (stock-specific) share of variance", pct(mb.specific_share)]];
}

/** Episode | Dates | Factor replay: total, worst day, largest fall | Direct replay: total, worst day, largest fall. */
export function episodeRows(j) {
  if (!j || !j.episodes) return [];
  const cell = (r) => (r && r.computed ? [usd(r.total_usd), `${usd(r.worst_day_usd)} (${r.worst_day})`, usd(r.max_fall_usd)]
    : [r && r.message ? r.message : "not computed", "—", "—"]);
  return j.episodes.map((e) => ({ key: e.key, cells: [e.name, `${e.from} to ${e.to}`, ...cell(e.factor), ...cell(e.direct)] }));
}
