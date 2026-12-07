// Decision 143(8): the /fund staleness line under the masthead: "Data through <date>: fund <d>; factors <d>", and any
// input more than one business day behind named. The rule runs on the server (lab1_refresh.data_status, with
// futures_calendar's business days); this module only chooses the style: muted when current, the warning colour when
// something is behind. It never blocks. Tested in Node (tests/js/decision143.test.mjs).

export function statusLine(j) {
  if (!j || !j.text) return null;
  return { text: j.text, cls: j.state === "behind" ? "fund-status fund-status-behind" : "fund-status" };
}

export function renderStatus(node, j) {
  if (!node) return;
  const s = statusLine(j);
  node.hidden = !s;
  node.className = s ? `caption ${s.cls}` : "caption fund-status";
  node.textContent = s ? s.text : "";
}
