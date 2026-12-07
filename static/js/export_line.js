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

/** Show the line in `node` (a <p> or <span>), or hide it. */
export function renderExportLine(node, status) {
  if (!node) return;
  const line = exportLine(status);
  node.hidden = !line;
  node.className = line ? `caption export-line ${line.cls}` : "caption export-line";
  node.textContent = line ? line.text : "";
  if (line) node.dataset.state = line.state; else delete node.dataset.state;
}
