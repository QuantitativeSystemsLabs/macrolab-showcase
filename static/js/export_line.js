// Decision 142(2): the weekly export reminder, on /factors (beside the page status) and on the home page's Factor Lab
// tile. Pure: the text is the API's (`export_status`, futures_import.export_status); this module picks the style.
// "due" is a reminder in the page's muted caption; "overdue" a warning; "current" shows nothing. It never blocks or
// changes a computation. Tested in Node (tests/js/decision142.test.mjs).

export const EXPORT_CLASS = { due: "export-due", overdue: "export-overdue" };

/** {text, cls} for a due or overdue status; null otherwise (current, none, or no answer). */
export function exportLine(status) {
  if (!status || !EXPORT_CLASS[status.state] || !status.text) return null;
  return { text: status.text, cls: EXPORT_CLASS[status.state], state: status.state };
}

// Decision 209(2): the data status, one quiet line in place of the reminder, on /factors and the home page's tile.
export const NO_FUTURES = "No futures prices stored: Portfolio Risk works on stocks, funds and imported series; futures " +
  "need a weekly export (see Import data).";
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const dayText = (iso) => { const [y, m, d] = iso.split("-").map(Number); return `${d} ${MONTHS[m - 1]} ${y}`; };

/** {text, level}: level "neutral" while the store is a week or less behind the latest week-end settlement, "amber"
 *  after that, "red" past three weeks; the days are calendar days from the store's last date to that week-end. */
export function dataStatus(status) {
  if (!status) return null;
  if (status.state === "none" || !status.store_last) return { text: NO_FUTURES, level: "neutral", behind: null };
  const behind = status.E && status.store_last < status.E
    ? Math.round((Date.parse(status.E) - Date.parse(status.store_last)) / 86400000) : 0;
  const level = behind <= 7 ? "neutral" : behind <= 21 ? "amber" : "red";
  return { text: `Futures prices: stored to ${dayText(status.store_last)}. MacroLab expects a new weekly futures export ` +
    "each week (after Friday's close); import it on the Import data page.", level, behind };
}

/** Write the data status into `node` (its text span when it has one), coloured by level. */
export function renderDataStatus(node, status) {
  if (!node) return;
  const s = dataStatus(status);
  const target = node.querySelector("[data-status-text]") || node;
  node.hidden = !s;
  node.classList.remove("data-status-amber", "data-status-red");
  if (!s) return;
  target.textContent = s.text;
  if (s.level !== "neutral") node.classList.add(`data-status-${s.level}`);
  node.dataset.level = s.level;
}

/** Show the line in `node` (a <p> or <span>), or hide it. */
export function renderExportLine(node, status) {
  if (!node) return;
  const line = exportLine(status);
  node.hidden = !line;
  node.className = line ? `caption export-line ${line.cls}` : "caption export-line";
  node.textContent = line ? line.text : "";
  if (line) node.dataset.state = line.state; else delete node.dataset.state;
}
