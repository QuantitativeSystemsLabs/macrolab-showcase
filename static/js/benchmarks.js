// Decision 163 (roadmap item 26): the broad benchmarks on /fund. Pure helpers (Node-tested).

/** A benchmark's picker label, "SPY · S&P 500"; any other series keeps its name. */
export function benchmarkLabel(s) {
  const b = s && s.benchmark;
  if (b && b.label) return b.label;                          // decision 164: the US total market (no ticker)
  return b ? `${b.ticker} · ${b.index}` : (s && s.name) || "";
}

// Decision 186(2.7): the stocks' group in the picker, after the benchmarks, with the house rule beside its label.
export const STOCK_GROUP = "Stocks (TradingView exports)";
export const STOCK_RULE = "export with dividend adjustment on";

function esc(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

/** The stocks' <optgroup>: "GOOGL · Alphabet Inc. Class A", the house rule in the group's label. */
export function stockGroupHtml(stocks) {
  const opts = stocks.map((s) => {
    const t = String(s.slug).replace(/^stock-/, "").toUpperCase();
    return `<option value="${esc(s.slug)}">${esc(s.name && s.name.toUpperCase() !== t ? `${t} · ${s.name}` : t)}</option>`;
  }).join("");
  return `<optgroup label="${esc(`${STOCK_GROUP} (${STOCK_RULE})`)}">${opts}</optgroup>`;
}

/** Decision 191(1.5): an old /fund#fund=stock-<t> address opens the stock in the Equity Lab; null otherwise. */
export function stockRedirect(hash) {
  const m = /(?:^#|&)fund=stock-([a-z0-9-]+)/.exec(hash || "");
  return m ? `/research/equities#eq=${encodeURIComponent(m[1].toUpperCase().replace(/-/g, "."))}` : null;
}
