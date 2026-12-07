// Return matrix: YEAR | JAN … DEC | TOTAL (monthly), or the 12 × 31 daily grid (3a decision 3).
// Cells holding a counted return carry data-i (their row in the API's "series" block) and can be
// edited by double-click (3b rules 3 and 4). With edits, totals compound the edited values.

import { cell, signClass, escapeHtml, pct, fmtSigned } from "./format.js";
import { cumulativeReturn } from "./stats.js";

const ROW_DELAY_MS = 45;

function rowStyle(i, animate) {
  return animate ? ` style="animation-delay:${i * ROW_DELAY_MS}ms"` : ' style="animation:none;opacity:1"';
}

/** The value a cell shows: its edit if there is one. */
function valueOf(c, edits) {
  return c.i !== undefined && edits.has(c.i) ? edits.get(c.i) : c.r;
}

function returnCell(c, edits, digits) {
  const v = valueOf(c, edits);
  const edited = c.i !== undefined && edits.has(c.i);
  // one more decimal than shown for the default one-decimal cells; a declared source precision is shown as printed (83(3))
  const title = edited ? ` title="Edited · original ${pct(c.r, digits === 1 ? 2 : digits)}"` : ' title="Double-click to edit"';
  return `<td class="${signClass(v)} editable${edited ? " edited" : ""}" data-i="${c.i}"${title}>${cell(v, digits)}</td>`;
}

/** Decision 84(7): the yearly total's tooltip when the source prints a YTD. Pure; exported for the Node tests. */
export function totalTitle(total, printed, digits, monthsCounted) {
  const partial = monthsCounted < 12 ? `${monthsCounted} months compounded (partial year)` : "";
  if (printed === undefined || printed === null || total === null || total === undefined) return partial;
  const comp = total * 100;
  const diff = comp - Number(printed);
  const parts = [`Compounded ${comp.toFixed(digits)} %`, `printed YTD ${printed} %`, `difference ${fmtSigned(diff, 2, "pp")}`];
  return (partial ? partial + " · " : "") + parts.join(" · ");
}

function monthly(table, matrix, edits, animate, digits = 1, printedYtd = null) {
  const head = `<thead><tr><th>YEAR</th>${matrix.columns.map((c) => `<th>${c.toUpperCase()}</th>`).join("")}<th class="total">TOTAL</th></tr></thead>`;
  const rows = matrix.rows.map((row, i) => {
    const p = (c) => `${row.year}-${String(c.month).padStart(2, "0")}`;
    const cells = row.cells.map((c) => {
      if (c.status === "empty") return `<td class="empty" data-p="${p(c)}">—</td>`;
      if (c.status === "partial") return `<td class="partial" data-p="${p(c)}" title="Partial month: shown, not counted">${cell(c.r, digits)}</td>`;
      if (c.status === "outside") return `<td class="outside" data-p="${p(c)}" title="Outside the chosen period: shown, not counted">${cell(c.r, digits)}</td>`;
      return returnCell(c, edits, digits).replace("<td ", `<td data-p="${p(c)}" `);
    }).join("");
    const counted = row.cells.filter((c) => c.status === "return").map((c) => valueOf(c, edits));
    const total = edits.size && counted.length ? cumulativeReturn(counted) : row.total;
    // decision 92(7): the printed YTD is compared only for a year wholly inside the chosen period
    const printed = printedYtd && (row.window || "all") === "all" ? printedYtd[String(row.year)] : undefined;
    const text = printedYtd ? totalTitle(total, printed, digits, row.months_counted)
      : (row.months_counted < 12 ? `${row.months_counted} months compounded` : "");
    const title = text ? ` title="${escapeHtml(text)}"` : "";
    // a declared source precision applies to the yearly total too (84(7)); other series keep one decimal
    const totalDigits = printedYtd || digits !== 1 ? digits : 1;
    const win = row.window || "all";
    return `<tr class="win-${win}"${rowStyle(i, animate)}><td class="label" data-year="${row.year}" title="Click to start or end the period at ${row.year}">${row.year}</td>${cells}<td class="total ${signClass(total)}"${title}>${win === "none" ? '<span class="muted">—</span>' : cell(total, totalDigits)}</td></tr>`;
  }).join("");
  table.className = "matrix";
  table.innerHTML = head + `<tbody>${rows}</tbody>`;
}

function daily(table, matrix, edits, animate) {
  const head = `<thead><tr><th>MONTH</th>${matrix.columns.map((d) => `<th>${d}</th>`).join("")}<th class="total">MONTH</th></tr></thead>`;
  const rows = matrix.rows.map((row, i) => {
    const cells = row.cells.map((c) => {
      if (c.status === "return") return returnCell(c, edits, 2);
      if (c.status === "closed") return '<td class="closed" title="No trading">·</td>';
      return `<td class="${c.status}"></td>`;
    }).join("");
    const days = row.cells.filter((c) => c.status === "return").map((c) => valueOf(c, edits));
    const total = edits.size && days.length ? cumulativeReturn(days) : row.total;
    const totalClass = row.partial ? "partial" : signClass(total);
    const title = row.partial ? ' title="Part of the month only (window edge or month in progress)"' : "";
    const ym = `${row.year}-${String(row.month).padStart(2, "0")}`;
    return `<tr${rowStyle(i, animate)}><td class="label" data-month="${ym}" title="Click to start or end the period at ${escapeHtml(row.label)}">${escapeHtml(row.label)}</td>${cells}<td class="total ${totalClass}"${title}>${cell(total, 2)}</td></tr>`;
  }).join("");
  table.className = "matrix daily";
  table.innerHTML = head + `<tbody>${rows}</tbody>`;
}

/** animate: rows reveal one by one (first render only, not after every edit). `digits`: monthly cells' decimals, the
 *  series' `source_decimals` when it declares one (decision 83(3)), else 1. */
export function renderMatrix(table, matrix, edits = new Map(), animate = true, digits = 1, printedYtd = null) {
  if (matrix.kind === "daily") daily(table, matrix, edits, animate);
  else monthly(table, matrix, edits, animate, digits, printedYtd);
}

/** Parse what the reader typed: a percent such as "-4", "−4", "4.5%" -> decimal, or an error message. */
export function parseEdit(text) {
  const cleaned = String(text).trim().replace(/[−–]/g, "-").replace(/%$/, "").trim();
  if (!/^[-+]?(\d+(\.\d*)?|\.\d+)$/.test(cleaned)) return { error: `"${text}" is not a number. Type a percent, e.g. -4 for −4%.` };
  const pctValue = Number(cleaned);
  if (pctValue <= -100) return { error: "A return of −100% or below would wipe out the fund; it is refused." };
  return { value: pctValue / 100 };
}
