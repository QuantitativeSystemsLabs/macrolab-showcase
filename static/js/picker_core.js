// Decision 210(1): the shared picker's pure helpers (Node-tested). No DOM, no network.
// An item is {key, label, name, type, sector}; label is the short ticker the user types.

export const TYPE_LABELS = { future: "future", stock: "stock", fund: "fund", etf: "ETF", index: "index",
  factor: "factor", imported: "imported", portfolio: "saved portfolio" };
export const MAX_SHOWN = 50;          // results listed at once; more read "N more: keep typing"
export const CHIPS_SHOWN = 24;        // chips shown before "+N more"

const norm = (s) => String(s ?? "").toLowerCase().normalize("NFKD").replace(/[̀-ͯ]/g, "");

/** The text an item is searched on: its ticker, key, name, type and sector. */
export function itemText(it) {
  return norm(`${it.label} ${it.key} ${it.name} ${TYPE_LABELS[it.type] || it.type || ""} ${it.sector || ""}`);
}

/** Every word of the query must appear; exact ticker first, then tickers starting with the query, then the rest (in
 *  the items' own order). Returns {shown, total}: at most `limit` items, and how many matched in all. */
export function searchItems(items, query, limit = MAX_SHOWN, exclude = null) {
  const q = norm(query).trim();
  const words = q.split(/\s+/).filter(Boolean);
  const hits = [];
  for (const it of items) {
    if (exclude && exclude.has(it.key)) continue;
    if (!words.length) { hits.push([2, it]); continue; }
    const t = itemText(it);
    if (!words.every((w) => t.includes(w))) continue;
    const lab = norm(it.label), key = norm(it.key);
    hits.push([lab === q || key === q ? 0 : lab.startsWith(q) || key.startsWith(q) ? 1 : 2, it]);
  }
  hits.sort((a, b) => a[0] - b[0]);
  return { shown: hits.slice(0, limit).map((h) => h[1]), total: hits.length };
}

/** Tickers pasted as a list: separated by commas, semicolons, spaces, tabs or new lines; case ignored; order kept;
 *  duplicates once. */
export function parsePaste(text) {
  const out = [];
  const seen = new Set();
  for (const raw of String(text ?? "").split(/[\s,;]+/)) {
    const t = raw.replace(/^["']+|["']+$/g, "").trim();
    if (!t || seen.has(t.toLowerCase())) continue;
    seen.add(t.toLowerCase());
    out.push(t);
  }
  return out;
}

/** {keys, unmatched}: each pasted token matched to an item by its ticker or key (case ignored), else listed. */
export function resolvePaste(tokens, items) {
  const by = new Map();
  for (const it of items) {
    for (const k of [it.label, it.key]) if (k && !by.has(norm(k))) by.set(norm(k), it.key);
  }
  const keys = [];
  const unmatched = [];
  for (const t of tokens) {
    const k = by.get(norm(t));
    if (k) { if (!keys.includes(k)) keys.push(k); } else unmatched.push(t);
  }
  return { keys, unmatched };
}

/** The one-click groups present among the items: by type, by sector, a saved book's holdings, a saved list. Each
 *  {id, label, keys} holds only keys this picker offers. */
export function groupOptions(items, { groups = [], books = [], lists = [] } = {}) {
  const have = new Set(items.map((i) => i.key));
  const out = [];
  const typesOf = { fund: ["fund", "etf", "index"] };
  for (const g of groups) {
    const ts = typesOf[g.type] || [g.type];
    const keys = items.filter((i) => ts.includes(i.type)).map((i) => i.key);
    if (keys.length) out.push({ id: `type:${g.type}`, label: `${g.label} (${keys.length})`, keys });
  }
  const sectors = [...new Set(items.map((i) => i.sector).filter(Boolean))].sort();
  for (const s of sectors) {
    const keys = items.filter((i) => i.sector === s).map((i) => i.key);
    out.push({ id: `sector:${s}`, label: `Sector: ${s} (${keys.length})`, keys });
  }
  for (const b of books) {
    const keys = (b.keys || []).filter((k) => have.has(k));
    if (keys.length) out.push({ id: `book:${b.id}`, label: `Book: ${b.name} (${keys.length})`, keys });
  }
  for (const l of lists) {
    const keys = (l.keys || []).filter((k) => have.has(k));
    if (keys.length) out.push({ id: `list:${l.id}`, label: `List: ${l.name} (${keys.length})`, keys });
  }
  return out;
}

/** The chips to draw: the first `max` selected, and how many are folded into "+N more". */
export function chipsLayout(selected, max = CHIPS_SHOWN, expanded = false) {
  if (expanded || selected.length <= max) return { shown: selected.slice(), more: 0 };
  return { shown: selected.slice(0, max), more: selected.length - max };
}

/** The sentence after a paste: how many were added and, in words, the tickers not found. */
export function pasteSentence(added, unmatched) {
  const a = `Added ${added} series.`;
  if (!unmatched.length) return a;
  const shown = unmatched.slice(0, 20).join(", ") + (unmatched.length > 20 ? `, and ${unmatched.length - 20} more` : "");
  return `${a} Not found: ${shown}.`;
}
