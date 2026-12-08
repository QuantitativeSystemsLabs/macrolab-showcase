// Decision 127 (readability rules R1–R4, Section 7): pure helpers that turn the /factors API answers into compact
// label·value rows, one-line drawer statuses, the visible window line and the "Method and notes" lines. No DOM: tested
// in Node (tests/js/factors_read.test.mjs). R3: no helper ever returns "null", "undefined" or "NaN"; a missing input
// gives one plain line saying why.

import { fmtPct, fmtUsd } from "./factors_core.js";

const MINUS = "−";
export const NO_DATA = "No data for these settings.";
export const NO_POSITIONS = "No open positions";
export const WEEKLY_ROWS_PREFIX = "Weekly rows are complete Friday-to-Friday weeks only";            // 142(1)
const LEAK = /\b(null|undefined|NaN)\b/;

/** True when a text would show an internal value (R3). */
export function leaks(text) {
  return LEAK.test(String(text));
}

const finite = (x) => typeof x === "number" && Number.isFinite(x);

/** A plain number with the true minus sign, or "—" when missing. */
export function num(x, d = 2) {
  if (!finite(x)) return "—";
  const t = Math.abs(x).toFixed(d);
  return Number(t) === 0 ? t : (x < 0 ? MINUS : "") + t;
}

/** A signed number (+ or −), "—" when missing; zero unsigned (85(3)). */
export function signed(x, d = 2) {
  if (!finite(x)) return "—";
  const t = Math.abs(x).toFixed(d);
  return Number(t) === 0 ? t : (x < 0 ? MINUS : "+") + t;
}

export const usd = (x) => (finite(x) ? fmtUsd(x) : "—");
export const pct = (x, d = 2, o) => (finite(x) ? fmtPct(x, d, o) : "—");
const signedUsd = (x) => (!finite(x) ? "—" : (Math.round(x) > 0 ? "+" : "") + fmtUsd(x));
const unitWord = (u) => (u === "bp" || /bp/.test(u || "") ? "bp" : "%");

/** R4: the one visible line under a view or table: the window and N (empty when nothing is known). */
export function windowLine(settings, n) {
  if (!settings) return "";
  const range = settings.from ? `${settings.from} to ${settings.to || "the latest date"}` : null;
  if (!range && !finite(Number(settings.window))) return "";
  const nn = finite(n) ? n : settings.n;
  const span = settings.start && settings.end ? ` (${settings.start} to ${settings.end})` : "";
  const unit = settings.frequency === "weekly" ? "weekly returns" : "daily returns";
  // 132(4): the small-sample warnings (Section 5) and the factors not available for the window sit beside N, visible.
  const weeklyNote = settings.frequency === "weekly"
    ? (settings.notes || []).filter((t) => typeof t === "string" && t.startsWith(WEEKLY_ROWS_PREFIX)) : [];
  const extra = [...(settings.small_sample || []), ...(settings.unavailable || []).map((u) => u.reason), ...weeklyNote]
    .filter((t) => t && !leaks(t));
  return `Window: ${range || `${settings.window} trading days`}, ${unit}` + (finite(nn) ? ` · N = ${nn}${span}` : "") +
    extra.map((t) => ` · ${t}`).join("");
}

/** R4: the method lines (dropped dates, warnings, excluded series, exclusions, notes): the closed drawer's content. */
export function methodLines(settings) {
  const out = [];
  if (!settings) return out;
  if (settings.dropped_dates) {
    out.push(`${settings.dropped_dates} date${settings.dropped_dates === 1 ? "" : "s"} dropped (missing in a series)`);
  }
  for (const w of settings.warnings || []) out.push(w);
  for (const e of settings.excluded_series || []) if (e && e.reason) out.push(e.reason);
  if (settings.book_blocked) out.push(settings.book_blocked);
  for (const x of settings.exclusions || []) out.push(x);
  for (const x of settings.notes || []) out.push(x);
  return out.filter((t) => t && !leaks(t));
}

// ---------------------------------------------------------------------------------------------------------------
// Readouts (R1): {rows: [[label, value], ...]} or {empty: "one line"}
// ---------------------------------------------------------------------------------------------------------------

function rowsOrEmpty(rows, empty = NO_DATA) {
  const good = rows.filter((r) => r && r[1] !== "—" && !leaks(r[1]));
  return good.length ? { rows: good } : { empty };
}

/** Risk (L3-1): book volatility in USD and as % of the hypothetical account value. */
export function riskRows(r) {
  if (!r || !finite(r.sigma_annual_usd)) return { empty: NO_DATA };
  return rowsOrEmpty([
    ["Book volatility (USD a year)", usd(r.sigma_annual_usd)],
    ["Book volatility (% of hypothetical account value a year)", pct(r.sigma_annual, 2)],
  ]);
}

/** Exposures: the fit (R², adjusted R², N, lag). */
export function exposureFitRows(j) {
  if (!j || !finite(j.r2)) return { empty: NO_DATA };
  return rowsOrEmpty([
    ["Share of the instrument's variance explained (R²)", num(j.r2, 3)],
    ["Adjusted R²", num(j.r2_adj, 3)],
    ["Observations (N)", finite(j.n) ? String(j.n) : "—"],
    ["Newey–West lags", finite(j.nw_lags) ? String(j.nw_lags) : "—"],
  ]);
}

/** Book exposure (A4): the factor table's rows, the worked line and the variance split. */
export function bookExposure(j) {
  if (!j || !Array.isArray(j.b) || !j.b.length) return { empty: (j && (j.message || j.no_positions)) || NO_POSITIONS };
  const rows = j.b.map((b) => ({ factor: b.factor, name: b.name, unit: unitWord(b.unit) === "bp" ? "per +1 bp" : "per +1%",
    gain: signedUsd(b.b_usd) }));
  const top = [...j.b].filter((b) => finite(b.b_usd) && Math.round(b.b_usd) !== 0)
    .sort((a, b) => Math.abs(b.b_usd) - Math.abs(a.b_usd)).slice(0, 2);
  const worked = top.map((b) => `+1${unitWord(b.unit) === "bp" ? " bp" : "%"} ${b.name} → ${signedUsd(b.b_usd)}`).join("; ");
  const s = j.split || {};
  // Each part's volatility in USD a year: the book volatility × √(the part's share of the variance).
  const part = (share) => (finite(share) && finite(s.sigma_annual_usd) ? usd(s.sigma_annual_usd * Math.sqrt(Math.max(0, share))) : "—");
  const split = finite(s.factor_share) ? [
    ["Factor part", pct(s.factor_share, 1), part(s.factor_share)],
    ["Specific (stock-specific) part", pct(s.resid_share, 1), part(s.resid_share)],
  ] : [];
  return { rows, worked: worked || "Every exposure rounds to $0.", split,
    total: ["Book volatility (USD a year)", usd(s.sigma_annual_usd)] };
}

/** Regression plane: θ, R², each beta with its unit and t, N. */
/** The regression plane (138(1)): θ, cos²θ = the partial R² of the pair (k > 2) or R² (k = 2), the full model's R²,
 *  both betas from the full fit with their Newey–West t, the factors partialled out, N. */
export function planeRows(j) {
  if (!j || !finite(j.theta_deg)) return { empty: NO_DATA };
  const k = finite(j.k) ? j.k : 2;
  const rows = [["Angle between the instrument and the plane (θ)", `${num(j.theta_deg, 2)}°`]];
  if (j.partialled) {
    rows.push(["Partial R² of the pair (= \\(\\cos^2\\theta\\))", num(j.cos2_theta, 4)],
      [`Full model's R² (${k} factors)`, num(j.r2_full, 4)]);
  } else {
    rows.push(["R² (= \\(\\cos^2\\theta\\))", num(j.r2, 4)]);
  }
  rows.push(...(j.betas || []).map((b) => [`Beta on ${b.name} (${b.unit})${j.partialled ? ", full model" : ""}`, `${signed(b.beta, 4)} (t ${signed(b.t, 2)})`]));
  if (j.partialled && Array.isArray(j.others) && j.others.length) rows.push(["Partialled out", j.others.join(", ")]);
  if (j.lag_note) rows.push(["Dimson lags", j.lag_note]);                                   // 139(2)
  rows.push(["Observations (N)", finite(j.n) ? String(j.n) : "—"]);
  return rowsOrEmpty(rows);
}

/** Variance bowl: the two volatilities, the correlation, the long-axis angle, the weight range, the book point, N. */
export function bowlRows(j) {
  if (!j || !Array.isArray(j.vol_annual_pct)) return { empty: NO_DATA };
  const rows = [
    [`${j.a} volatility (% a year)`, `${num(j.vol_annual_pct[0], 2)}%`],
    [`${j.b} volatility (% a year)`, `${num(j.vol_annual_pct[1], 2)}%`],
    [`Correlation of ${j.a} and ${j.b}`, signed(j.correlation, 2)],
    ["Long axis of the contours (from the first weight's axis)", `${num(j.long_axis_deg, 0)}°`],
    ["Weights shown (fractions of the account value)", `${MINUS}${j.w_range} to ${j.w_range}` + (j.range_note ? " (widened to hold the book point)" : "")],
  ];
  if (j.book) {
    rows.push(["Book point (weights)", `${signed(j.book.w1, 3)}, ${signed(j.book.w2, 3)}`],
      ["Book volatility of these two (% a year)", `${num(j.book.sigma_pct, 2)}%`]);
  }
  rows.push(["Observations (N)", finite(j.n) ? String(j.n) : "—"]);
  return rowsOrEmpty(rows);
}

/** Covariance ellipsoid: eigenvalue shares, half-lengths for c = 1 and 2, coverage beside the normal values, N. */
export function ellipsoidRows(j) {
  if (!j || !Array.isArray(j.shares) || !j.shares.length) return { empty: NO_DATA };
  const u = j.scale === "corr" ? " s.d." : "%";
  const d = j.scale === "corr" ? 2 : 1;
  const pc = (x) => (finite(x) ? `${(x * 100).toFixed(1)}%` : "—");
  const cov = j.coverage || {};
  const rows = [
    ["Share of variance on each principal axis", j.shares.map((s) => pc(s)).join(", ")],
    ["Half-lengths, \\(c = 1\\)", (j.half_lengths && j.half_lengths["1"] || []).map((h) => `${num(h, d)}${u}`).join(", ")],
    ["Half-lengths, \\(c = 2\\)", (j.half_lengths && j.half_lengths["2"] || []).map((h) => `${num(h, d)}${u}`).join(", ")],
  ];
  for (const c of ["1", "2"]) {
    if (cov[c]) rows.push([`Points inside \\(c = ${c}\\) (normal)`, `${pc(cov[c].observed)} (${pc(cov[c].normal)})`]);
  }
  if (cov["3"]) rows.push(["Points outside \\(c = 3\\) (normal)", `${pc(cov["3"].observed_outside)} (${pc(cov["3"].normal_outside)})`]);
  rows.push(["Observations (N)", finite(j.n) ? String(j.n) : "—"]);
  return rowsOrEmpty(rows);
}

/** Factor betas (134(1)): each factor's standard deviation, the series count, N. No book (it is in Book exposure). */
export function compassRows(j) {
  if (!j || !Array.isArray(j.axes) || j.axes.length < 1) return { empty: NO_DATA };
  const sdUnit = (a) => (/bp/.test(a.factor_unit || "") ? " bp" : "%");
  const rows = j.axes.map((a) => [`${a.name}: one standard deviation`, `${num(a.factor_sd, 3)}${sdUnit(a)}`]);
  rows.push(["Series shown", String((j.points || []).filter((p) => finite(p.x)).length)]);
  rows.push(["Observations (N)", finite(j.n) ? String(j.n) : "—"]);
  return rowsOrEmpty(rows);
}

/** Stress Mode 3: unstressed and stressed volatility. The VaR/ES table is separate. */
export function mode3Rows(r) {
  if (!r || !finite(r.sigma_annual_usd)) return { empty: NO_DATA };
  const rows = [
    ["Book volatility, unstressed (USD a year)", usd(r.unstressed_sigma_annual_usd)],
    ["Book volatility, stressed (USD a year)", usd(r.sigma_annual_usd)],
  ];
  if (finite(r.sigma_annual_pct)) rows.push(["Book volatility, stressed (% a year)", pct(r.sigma_annual_pct, 2)]);
  rows.push(["Observations (N)", finite(r.n) ? String(r.n) : "—"]);
  return rowsOrEmpty(rows);
}

// ---------------------------------------------------------------------------------------------------------------
// One-line drawer statuses (A1)
// ---------------------------------------------------------------------------------------------------------------

const hypTag = (h) => (h && h.source === "hypothetical" ? " (hypothetical)" : "");

export const status = {
  book(j) {
    if (!j || !j.book) return "no book loaded";
    const n = j.book.positions.length;
    return `${n} row${n === 1 ? "" : "s"} (hypothetical)`;
  },
  risk(j) {
    if (j && !j.risk && j.model_based && finite(j.model_based.sigma_annual_usd)) {
      return `Book volatility ${usd(j.model_based.sigma_annual_usd)} a year (model-based)`;      // 198(4)(2)
    }
    if (!j || !j.risk) return j && j.book ? "no book risk" : "no book loaded";
    return `Book volatility ${usd(j.risk.sigma_annual_usd)} a year (hypothetical)`;
  },
  var(j, book) {
    // 151(7)(g): "no book loaded" when no book is active.
    if (j && !j.var && j.model_based && Array.isArray(j.model_based.var_rows)) {
      const r = j.model_based.var_rows.find((x) => x.alpha === 0.99 && x.horizon !== "10-day");
      return r ? `99% one-period VaR ${usd(r.var_usd)} (model-based)` : "model-based";       // 198(4)(2)
    }
    if (!j || !j.var) return book && book.kind === "none" ? "no book loaded" : "not available";
    const r = (j.var.rows || []).find((x) => x.method === "historical" && x.alpha === 0.99 && x.horizon !== "10-day");
    return r ? `99% one-period historical VaR ${usd(r.var_usd)}${book && book.kind === "hypothetical" ? " (hypothetical)" : ""}` : "computed";
  },
  exposures(j) {
    if (!j || j.error || !finite(j.r2)) return "not available";
    return `${j.key}: R² ${num(j.r2, 2)}, N ${j.n}`;
  },
  hypothetical(l32, rows) {
    if (!l32 || !l32.hon) return "off";
    const n = (rows || []).length;
    return `on: ${n} row${n === 1 ? "" : "s"}`;
  },
  bookExposure(j, book) {
    if (!j || j.error) return "not available";
    if (!Array.isArray(j.b) || !j.b.length) return book && book.kind === "none" ? "no book loaded" : "no open positions";
    return `Book volatility ${usd(j.split && j.split.sigma_annual_usd)} a year${hypTag(j.holdings)}`;
  },
  stress(j, book) {
    if (!j || j.error) return "not available";
    if (!j.result) return j.no_shock ? "no shock selected" : book && book.kind === "none" ? "no book loaded" : "no open positions";
    const r = j.result;
    if (j.mode === 3) return `Mode 3: stressed book volatility ${usd(r.sigma_annual_usd)} a year${hypTag(j.holdings)}`;
    return `Mode ${j.mode}: total ${signedUsd(r.total_usd)}${hypTag(j.holdings)}`;
  },
  geometry(view, j) {
    const name = { compass: "Factor betas", plane: "Regression plane", bowl: "Variance bowl", ellipsoid: "Covariance ellipsoid" }[view] || view;
    if (!j || j.error) return `${name}: not available`;
    return `${name}${finite(j.n) ? `, N ${j.n}` : ""}`;
  },
  regime(j) {
    if (!j || !finite(j.lookback)) return "not loaded";
    return regimeHead(j);
  },
  data(rows) {
    if (!Array.isArray(rows) || !rows.length) return "no series imported";
    const imp = rows.filter((r) => r.imported);
    const stale = imp.filter((r) => r.stale).length;
    const last = imp.map((r) => r.last_date).filter(Boolean).sort().pop();
    return `${imp.length} series` + (last ? `, newest ${last}` : "") + (stale ? `, ${stale} to re-export` : "");
  },
};

/** Decision 130(1): the plausibility horizon under d: "A 2-standard-deviation joint move over about h = 56 trading
 *  days" (weekly: weeks), or, for d ≤ 2, "within a 2-standard-deviation one-day move". */
export function horizonText(pl) {
  const hz = pl && pl.horizon;
  if (!hz || !(Number.isInteger(hz.periods))) return "";
  const weekly = pl.frequency === "weekly";
  if (hz.within_one) return `Within a 2-standard-deviation one-${weekly ? "week" : "day"} move.`;
  return `A 2-standard-deviation joint move over about \\(h = ${hz.periods}\\) ${weekly ? "weeks" : "trading days"}.`;
}

/** Decision 133(3): Mode 1's "Beta used (t)" per row, one line per shocked factor that moves it: "Real yield +0.0036 %
 *  per bp (t +0.17), not significant at 5%", or "Equity 1 (exact)" under the exact rule. */
export function betaUsedLines(row) {
  const used = (row && row.beta_used) || [];
  if (!used.length) return ["—"];
  return used.map((u) => {
    if (u.exact) return `${u.name} 1 (exact)`;
    const unit = u.unit === "bp" ? "% per bp" : "% per %";
    const t = finite(u.t) ? ` (t ${signed(u.t, 2)})` : "";
    const ns = u.significant === false ? ", not significant at 5%" : "";
    return `${u.name} ${signed(u.beta, 4)} ${unit}${t}${ns}`;
  });
}

/** Decision 134(2): the book's factor-exposure bars (the account's % move per 1 s.d. of each factor), centred on 0,
 *  each bar's half-width share of the largest |value| (0–50% of the track). Unavailable factors are named, not drawn. */
export function factorBarRows(fb) {
  if (!fb) return { rows: [], empty: NO_DATA };
  if (!fb.bars || !fb.bars.length) return { rows: [], empty: fb.message || NO_DATA, unavailable: fb.unavailable || [] };
  const top = Math.max(...fb.bars.map((b) => Math.abs(b.pct))) || 1;
  return {
    rows: fb.bars.map((b) => ({ factor: b.factor, name: b.name, pct: b.pct, text: `${signed(b.pct, 2)}%`,
      half: (Math.abs(b.pct) / top) * 50, side: b.pct < 0 ? "neg" : "pos" })),
    unit: fb.unit, unavailable: fb.unavailable || [], empty: "",
  };
}


// ---- 134(4): the regime monitor's reading and ranking, in words -------------------------------------------------

const UNIT = { d: "day", m: "month", y: "year" };
export const ONE_DAY = "1-day move (|return| × √252); not a volatility estimate";            // 135(3)

/** The ranking in words: "5 years", "6 months (calendar time)", "2021-01-01 to 2026-11-24", "the full history". */
export function rankWords(rank, ranking) {
  if (ranking && ranking.text && ranking.kind !== "preset") return ranking.text;
  if (rank === "full") return "the full history";
  const m = /^(\d+)y$/.exec(rank || "");
  if (m) return `${m[1]} year${m[1] === "1" ? "" : "s"}`;
  const c = /^c(\d+)([dmy])$/.exec(rank || "");
  if (c) return `${c[1]} ${UNIT[c[2]]}${c[1] === "1" ? "" : "s"} (calendar time)`;
  return String(rank || "");
}

/** The reading in words: "21 days", "21 days to 2024-06-28", "2008-09-15 to 2008-10-10". */
export function readingWords(j) {
  const r = j && j.reading;
  if (r && r.kind === "range") return `${r.start} to ${r.end || "the latest date"}`;
  const n = j.lookback;
  // 135(3): the 1-day preset is a move, not a volatility estimate.
  return (n === 1 ? ONE_DAY : `${n} days`) + (r && r.asof ? ` to ${r.asof}` : "");
}

/** The section status: "21 days against 5 years". */
export function regimeHead(j) {
  return `${readingWords(j)}${j.lookback === 1 && !(j.reading && j.reading.kind === "range") ? "," : ""} against ${rankWords(j.rank, j.ranking)}`;
}

/** The line above the bars. */
export function regimeLine(j) {
  const r = j.reading && j.reading.kind === "range" ? `over ${readingWords(j)}` : `over ${readingWords(j)}`;
  return `Realised volatility ${r}, ranked against ${rankWords(j.rank, j.ranking)}${j.is_default ? " (default)" : ""}.`;
}

/** A percentile in whole percent, or to one decimal where whole percent would round a value inside (0, 1) to 0% or
 *  100% (e.g. 99.92% reads "99.9%", not "100%"). */
export function pctlText(p) {
  if (!finite(p)) return "—";
  return p > 0 && p < 1 && (p >= 0.995 || p < 0.005) ? pct(p, 1) : pct(p, 0);
}

/** One family's bar text and hover: the percentile and value, with its own warning or hindsight mark (134(4)). */
export function regimeRow(v) {
  const marks = [v.warning, v.hindsight, v.note].filter(Boolean);
  const text = `${pctlText(v.percentile)} percentile · ${pct(v.value, 1)} a year` + (marks.length ? " *" : "");
  const tip = `${v.key}: ${pct(v.value, 1)} a year over ${v.L || ""} day${v.L === 1 ? "" : "s"} to ${v.date}; percentile ` +
    `${pctlText(v.percentile)} of ${v.rank_obs} values from ${v.rank_start} to ${v.rank_end || v.date}` +
    (marks.length ? `; ${marks.join("; ")}` : "");
  return { text, tip, marks };
}

// 145(4): Book exposure shows its holdings, the account value used with its source, and the gross exposure per factor
// family, before the factor table.
const usd0 = (x) => (finite(x) ? `${x < 0 ? "−" : ""}$${Math.abs(x).toLocaleString("en-US", { maximumFractionDigits: 0 })}` : "—");
const ACCOUNT_SOURCE = { hypothetical: "the hypothetical account", entered: "the account value entered above" };

export function holdingsRows(h) {
  return ((h && h.rows) || []).map((r) => {
    const code = r.code || r.root || r.family || "";
    const size = r.contracts != null ? `${r.contracts} contract${r.contracts === 1 ? "" : "s"}` : `${usd0(Math.abs(r.notional_usd))} (USD)`;
    const price = r.price ? `${r.price} (${r.price_date})` : r.price_used ? `${r.price_used} (${r.price_basis || "price used"})` : "—";
    return { code, cells: [code, r.side || "", size, price, usd0(r.notional_usd)] };
  });
}

export function accountLine(a) {
  if (!a || !finite(a.usd)) return "No account value: the bars and the gross multiples need one (enter one above).";
  return `Account value used: ${usd0(a.usd)}, ${ACCOUNT_SOURCE[a.source] || a.source}.`;
}

export function scopeLine(a) {
  const acct = a && finite(a.usd) ? usd0(a.usd) : "the";
  return `USD figures are the whole book's gain or loss for a +1% (or +1 bp) factor move; the bars are % of the ${acct} account per one standard deviation of the factor.`;
}

export function grossLine(g) {
  if (!g || !Array.isArray(g.rows) || !g.rows.length) return "";
  const x = (m) => (finite(m) ? `${m.toFixed(2)}×` : "—");
  const parts = g.rows.map((r) => `${r.family} ${usd0(r.gross_usd)} (${x(r.multiple)})`);
  return `Gross exposure (USD notional ÷ account): ${parts.join(" · ")}; total ${usd0(g.total_usd)} (${x(g.total_multiple)}).`;
}

// ---------------------------------------------------------------------------
// 151(5): table rules: units in the column header, not repeated in cells; a dash for not applicable
// ---------------------------------------------------------------------------

/** The unit a column header names: "USD" for "… (USD)" or "… (USD a year)", "%" for "… (%)", else null. */
export function headerUnit(header) {
  const h = String(header || "");
  if (/\(USD( a year| per [^)]*)?\)\s*$/.test(h)) return "USD";
  if (/\(%\)\s*$/.test(h)) return "%";
  return null;
}

/** A cell's text without the unit its header already names: "−$4,347" → "−4,347" under "(USD)", "−4.35%" → "−4.35"
 *  under "(%)"; text that is not a plain figure is left as it is; an empty cell is "—". */
export function stripUnit(text, unit) {
  const t = String(text == null ? "" : text).trim();
  if (!t) return "—";
  if (unit === "USD" && /^[−+-]?\$[\d,]+(\.\d+)?$/.test(t)) return t.replace("$", "");
  if (unit === "%" && /^[−+-]?[\d,]+(\.\d+)?%$/.test(t)) return t.slice(0, -1);
  return t;
}
