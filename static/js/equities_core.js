// Decision 191 (brief equity-lab): the Equity Lab's pure parts (Node-tested): the library's columns, search, sort, tag
// filter and table, the stock labels for the timing models, and the analysis extras' tables. No performance column:
// the library shows no return, alpha, Sharpe ratio or drawdown (AI Systems register 13.65).

const MINUS = "−";

/** 191(3.1): the library's columns, in order. A test asserts them (no performance column). */
export const LIB_COLUMNS = [
  { key: "ticker", label: "Ticker" }, { key: "name", label: "Name" }, { key: "exchange", label: "Exchange" },
  { key: "industry", label: "Industry ETF" }, { key: "tags", label: "Tags" }, { key: "source", label: "Source" },
  { key: "basis", label: "Basis" }, { key: "first", label: "First date" }, { key: "last", label: "Last date" },
  { key: "rows", label: "Rows", num: true }, { key: "stale", label: "Stale" },
  { key: "beta", label: "Market beta (252 rows)", num: true },
];
export const FORBIDDEN = ["return", "alpha", "sharpe", "drawdown", "cagr", "volatility"];

// 191(4.6): the timing models' names for a single stock; the trend models under "More models", off by default
export const STOCK_MODEL_LABELS = {
  hm: "Up- and down-market beta (Henriksson–Merton)",
  tm: "Convexity of the market exposure (Treynor–Mazuy)",
};
export const MORE_MODELS = ["trend", "trend_aqr"];
export const TIMING_SENTENCE = "For a single stock these describe the shape of its payoff against the market, not a manager's timing.";

const SOURCE_TEXT = { yahoo: "Yahoo", tradingview: "TradingView" };

export function esc(t) {
  return String(t ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function num(x, d = 2) {
  if (x === null || x === undefined || !Number.isFinite(x)) return "—";
  const t = Math.abs(x).toFixed(d);
  return x < 0 && Number(t) !== 0 ? MINUS + t : t;
}

/** Search by ticker or name (case ignored), and a tag ("" = every tag). */
export function filterRows(rows, { search = "", tag = "" } = {}) {
  const q = search.trim().toLowerCase();
  return rows.filter((r) => (!q || r.ticker.toLowerCase().includes(q) || String(r.name || "").toLowerCase().includes(q))
    && (!tag || (r.tags || []).includes(tag)));
}

/** Sort by any column; empty values last whichever the direction; ties by ticker. */
export function sortRows(rows, key = "ticker", dir = 1) {
  const val = (r) => (key === "tags" ? (r.tags || []).join(",") : r[key]);
  return [...rows].sort((a, b) => {
    const x = val(a), y = val(b);
    const ex = x === null || x === undefined || x === "", ey = y === null || y === undefined || y === "";
    if (ex || ey) return ex === ey ? a.ticker.localeCompare(b.ticker) : (ex ? 1 : -1);
    const c = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y));
    return c ? c * dir : a.ticker.localeCompare(b.ticker);
  });
}

export function allTags(rows) {
  return [...new Set(rows.flatMap((r) => r.tags || []))].sort((a, b) => a.localeCompare(b));
}

function cell(r, c) {
  const v = r[c.key];
  if (c.key === "tags") return esc((v || []).join(", "));
  if (c.key === "source") return esc(SOURCE_TEXT[v] || v || "");
  if (c.key === "stale") return v === null || v === undefined ? "—" : (v ? '<span class="eq-stale">stale</span>' : "");
  if (c.key === "beta") return num(v, 2);
  if (c.key === "rows") return v === null || v === undefined ? "—" : String(v);
  if (c.key === "ticker") return `<a href="#eq=${encodeURIComponent(r.ticker)}" data-open="${esc(r.ticker)}">${esc(v)}</a>`;
  return v === null || v === undefined || v === "" ? "—" : esc(v);
}

/** The table: a select box, the columns, and a status line for a stock not stored here or not in the library. */
export function tableHtml(rows, { sortKey = "ticker", dir = 1, selected = new Set() } = {}) {
  const head = `<thead><tr><th><span class="no-gloss">Select</span></th>${LIB_COLUMNS.map((c) =>
    `<th class="${c.num ? "num" : ""}"><button type="button" class="eq-sort" data-sort="${c.key}">${esc(c.label)}` +
    `${c.key === sortKey ? (dir > 0 ? " ▲" : " ▼") : ""}</button></th>`).join("")}</tr></thead>`;
  const body = rows.map((r) => `<tr data-ticker="${esc(r.ticker)}"${r.status ? ' class="eq-missing"' : ""}>` +
    `<td><input type="checkbox" data-select="${esc(r.ticker)}" ${selected.has(r.ticker) ? "checked" : ""} aria-label="Select ${esc(r.ticker)}"></td>` +
    LIB_COLUMNS.map((c) => `<td class="${c.num ? "num" : ""}">${cell(r, c)}</td>`).join("") + "</tr>" +
    (r.status ? `<tr class="eq-status"><td></td><td colspan="${LIB_COLUMNS.length}">${esc(r.status)}</td></tr>` : "")).join("");
  return head + `<tbody>${body}</tbody>`;
}

/** 191(4.6): relabel the timing models for a stock and move the trend models under "More models" (off by default). */
export function stockModels(buttonsHtml, moreOpen = false) {
  let main = "", more = "";
  const re = /<button[^>]*data-model="([^"]+)"[^>]*>[\s\S]*?<\/button>/g;
  let m;
  while ((m = re.exec(buttonsHtml))) {
    let b = m[0];
    if (STOCK_MODEL_LABELS[m[1]]) b = b.replace(/>[^<]*<\/button>$/, `>${STOCK_MODEL_LABELS[m[1]]}</button>`);
    if (MORE_MODELS.includes(m[1])) more += b; else main += b;
  }
  return main + (more ? `<details class="eq-more"${moreOpen ? " open" : ""}><summary>More models</summary>${more}</details>` : "");
}

/** 191(4.2): the variance split as table rows (shares in %, negative shown as negative). */
export function splitRows(split) {
  if (!split) return "";
  const rows = split.rows.map((r) => `<tr><td>${esc(r.name)}</td><td class="num">${num(r.share * 100, 1)}%</td></tr>`).join("");
  return `${rows}<tr><td>Stock-specific (SSE / SST)</td><td class="num">${num(split.specific * 100, 1)}%</td></tr>` +
    `<tr class="eq-total"><td>Total</td><td class="num">${num(split.total * 100, 1)}%</td></tr>`;
}

/** 191(4.3): the 10 largest absolute residuals, in % and in residual standard deviations. */
export function largestRows(days) {
  return (days || []).map((d) => `<tr><td>${esc(d.date)}</td><td class="num">${num(d.residual * 100, 2)}%</td>` +
    `<td class="num">${num(d.in_sd, 1)}</td></tr>`).join("");
}

export function dollars(x) {
  if (!Number.isFinite(x)) return "—";
  if (x >= 1e9) return `$${(x / 1e9).toFixed(2)} bn`;
  if (x >= 1e6) return `$${(x / 1e6).toFixed(1)} m`;
  return `$${Math.round(x).toLocaleString("en-US")}`;
}

/** The address: #eq=<ticker>. */
export function tickerFromHash(hash) {
  const m = /(?:^#|&)eq=([^&]+)/.exec(hash || "");
  return m ? decodeURIComponent(m[1]).toUpperCase() : null;
}
