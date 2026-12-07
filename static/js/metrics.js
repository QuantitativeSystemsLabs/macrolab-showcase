// The metric grid (spec Section 7): 2 × 3, plus the third row behind "More metrics" (3b rule 7).
// Unedited, the values are Python's; after an edit they come from the JavaScript recomputation
// (3b rule 1). Clicking a metric opens its derivation popup.

import { pct, ratio, escapeHtml } from "./format.js";
import { subYear } from "./period_core.js";

export const MAIN = ["annualized_return", "sharpe", "std_dev", "max_drawdown", "sortino", "sp500_corr"];
export const MORE = ["adjusted_sortino", "calmar", "skew_kurt"];

/** Metric objects shaped like the API's, with values from a JavaScript computeAll result. */
export function metricsFromJs(js, data) {
  const m = structuredClone(data.metrics);
  m.annualized_return.value = js.cagr;
  m.sharpe.value = js.sharpe;
  m.std_dev.value = js.annVol;
  Object.assign(m.max_drawdown, {
    value: js.maxDrawdown, ongoing: js.mddOngoing,
    longest_underwater_periods: js.longestPeriods, longest_underwater_days: js.longestDays,
    longest_underwater_ongoing: js.longestOngoing,
  });
  Object.assign(m.sortino, { value: js.sortino, down_periods: js.downPeriods, small_sample_warning: js.downPeriods < 30 });
  Object.assign(m.sp500_corr, { value: js.corr, n_overlap: js.corrN });
  m.adjusted_sortino.value = js.adjustedSortino;
  m.calmar.value = js.calmar;
  Object.assign(m.skew_kurt, { value: js.skewness, value2: js.excessKurtosis });
  return m;
}

function finite(v) {
  return v === null || v === undefined || !Number.isFinite(v) ? null : v;
}

function valueText(m) {
  if (m.unit === "pct") return pct(finite(m.value), 1);
  if (m.unit === "pair") return `${ratio(finite(m.value), 2)} / ${ratio(finite(m.value2), 2)}`;
  return ratio(finite(m.value), 2);
}

function subText(id, m, data) {
  const unit = data.view === "daily" ? "days" : "months";
  const sy = subYear(data.n, data.periods_per_year, data.view);         // decision 92(4)
  if (sy.sub && id === "annualized_return") return `<span class="metric-annualised">${pct(finite(m.value), 1)} ${escapeHtml(sy.label)}</span>`;
  if (sy.sub && (id === "std_dev" || id === "sharpe" || id === "sortino")) {
    const base = id === "sortino" ? (m.small_sample_warning ? `<span class="flag">${m.down_periods} down ${unit} (under 30)</span>` : `${m.down_periods} down ${unit}`) : "";
    return `${base}${base ? " · " : ""}<span class="metric-annualised">${escapeHtml(sy.label)}</span>`;
  }
  switch (id) {
    case "max_drawdown": {
      const parts = [];
      if (m.ongoing) parts.push('<span class="flag">ongoing</span>');
      const days = m.longest_underwater_days;
      if (m.longest_underwater_periods) {
        parts.push(`longest underwater ${m.longest_underwater_periods} ${unit}` +
          (days !== null && days !== undefined ? ` (${days} calendar days)` : "") +
          (m.longest_underwater_ongoing && !m.ongoing ? ", ongoing" : ""));
      }
      return parts.join(" · ");
    }
    case "sortino":
      return m.small_sample_warning
        ? `<span class="flag">${m.down_periods} down ${unit} (under 30)</span>`
        : `${m.down_periods} down ${unit}`;
    case "sp500_corr":
      return `${m.n_overlap} shared ${unit}`;
    case "sharpe":
      return "excess over 3-month T-bill";
    case "std_dev":
      return "total returns, annualized";
    case "annualized_return":
      return "compound (CAGR)";
    case "adjusted_sortino":
      return "Sortino / √2";
    case "calmar":
      return "CAGR / |max drawdown|";
    case "skew_kurt":
      return m.small_sample_warning
        ? `<span class="flag">small sample (N = ${data.n})</span>`
        : "G1 / G2, bias-adjusted";
    default:
      return "";
  }
}

function cell(id, m, data) {
  // Decision 92(4): under a year the return card's headline is the cumulative return over the period.
  const cum = id === "annualized_return" && subYear(data.n, data.periods_per_year, data.view).sub;
  return `<button type="button" class="metric" data-metric="${id}" title="${escapeHtml(m.basis)}">
      <span class="metric-row">
        <span class="metric-label">${cum ? "Cumulative Return" : escapeHtml(m.label)}</span>
        <span class="metric-value">${cum ? pct(finite(m.cumulative), 1) : valueText(m)}</span>
      </span>
      <span class="metric-sub">${subText(id, m, data)}</span>
    </button>`;
}

export function renderMetrics(main, more, metrics, data) {
  main.innerHTML = MAIN.map((id) => cell(id, metrics[id], data)).join("");
  more.innerHTML = MORE.map((id) => cell(id, metrics[id], data)).join("");
}
