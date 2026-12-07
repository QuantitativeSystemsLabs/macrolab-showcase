// The home page (decision 69(1)): tiles, the freshness lines per source group, today's and tomorrow's high-impact
// events (the /curves strip logic, decision 62(3)) and the last refresh run. Existing APIs only.

import { escapeHtml } from "./format.js";
import { groupLines } from "./nav_core.js";
import { renderStrip, savedCurrencies } from "./curves_strip.js";
import { renderExportLine } from "./export_line.js";

const $ = (id) => document.getElementById(id);

function renderFresh(j) {
  const ul = $("home-fresh");
  if (!j) { ul.innerHTML = '<li class="caption">Freshness not available.</li>'; return; }
  ul.innerHTML = groupLines(j.sources).map((l) =>
    `<li data-group="${l.group}" data-state="${l.state}"><span class="ml-dot" data-state="${l.state}"></span>${escapeHtml(l.text)}</li>`).join("");
}

async function loadEvents() {
  const node = $("cv-strip");
  try {
    const q = savedCurrencies().map((c) => `currency=${encodeURIComponent(c)}`).join("&");
    const r = await fetch(`/api/calendar/strip?${q}`);
    const j = r.ok ? await r.json() : null;
    renderStrip(node, j);
    $("home-events-empty").hidden = !(j && !j.fetched);
  } catch { node.hidden = true; }
}

async function loadLastRun() {
  try {
    const s = await (await fetch("/api/update/status")).json();
    $("home-last-run").textContent = s.finished_utc
      ? `Last refresh ${s.finished_utc.replace("T", " ").slice(0, 16)} UTC (${s.trigger || s.owner || "run"}): ${s.summary || "done"}`
      : "No refresh has run yet.";
  } catch { /* leave it empty */ }
}

// 142(2): the Factor Lab tile shows the weekly export reminder when it is due or overdue (nothing when current).
async function loadExportStatus() {
  try {
    const r = await fetch("/api/factors/export-status");
    renderExportLine($("home-factor-export"), r.ok ? await r.json() : null);
  } catch { /* no line */ }
}

window.addEventListener("macrolab:freshness", (e) => renderFresh(e.detail));
window.addEventListener("macrolab:refreshed", () => { loadLastRun(); loadEvents(); });
loadEvents();
loadLastRun();
loadExportStatus();
