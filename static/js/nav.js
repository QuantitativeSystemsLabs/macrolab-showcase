// The shared header (decision 69(3)): the freshness dot (green / amber / red, the group lines on hover) and the
// "Refresh now" button. The links and the current-page mark are filled in by the server from
// static/partials/header.html. When a refresh finishes, a "macrolab:refreshed" event carries the sources that changed,
// so a page (for example /curves) can reload what it shows.

import { dotState, groupLines, DOT_LABEL } from "./nav_core.js";

const $ = (id) => document.getElementById(id);

export async function loadDot() {
  const dot = $("ml-dot");
  if (!dot) return null;
  try {
    const r = await fetch("/api/curves/freshness");
    if (!r.ok) throw new Error(String(r.status));
    const j = await r.json();
    const state = dotState(j.sources);
    const lines = groupLines(j.sources).map((l) => l.text);
    dot.dataset.state = state;
    dot.title = [`Data: ${DOT_LABEL[state]}`, ...lines].join("\n");
    dot.setAttribute("aria-label", `Data freshness: ${DOT_LABEL[state]}`);
    window.dispatchEvent(new CustomEvent("macrolab:freshness", { detail: j }));
    return j;
  } catch {
    dot.dataset.state = "unknown";
    dot.title = "Data freshness not available";
    return null;
  }
}

async function status() {
  const r = await fetch("/api/update/status");
  return r.json();
}

function initRefreshButton() {
  const btn = $("ml-refresh");
  const out = $("ml-refresh-msg");
  if (!btn) return;
  const idle = () => { btn.disabled = false; btn.textContent = "Refresh now"; };
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    btn.textContent = "Refreshing…";
    out.textContent = "";
    out.classList.remove("warn");
    let started;
    try {
      const r = await fetch("/api/update", { method: "POST" });
      const j = await r.json();
      if (!r.ok) { out.textContent = j.detail || `HTTP ${r.status}`; idle(); return; }
      started = j.run_id;
    } catch (err) { out.textContent = err.message; idle(); return; }
    for (;;) {
      await new Promise((res) => setTimeout(res, 2000));
      let s;
      try { s = await status(); } catch { continue; }
      if (s.run_id === started && s.finished_utc && !(s.this_server_run && s.this_server_run.run_id === started)) {
        out.textContent = s.summary || (s.lines || []).slice(-1)[0] || "done";
        out.classList.toggle("warn", (s.exit_code || 0) !== 0);
        idle();
        await loadDot();
        window.dispatchEvent(new CustomEvent("macrolab:refreshed", {
          detail: { changed: (s.sources || []).filter((x) => x.status === "ok").map((x) => x.source), status: s },
        }));
        return;
      }
    }
  });
}

initRefreshButton();
loadDot();

// The Research menu (brief h001-a15 item 6.1): a native <details>, so click, Enter and Space open it; Escape and a click
// outside close it, Escape returning the focus to the menu's label.
const research = document.getElementById("ml-research");
if (research) {
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && research.open) {
      research.open = false;
      research.querySelector("summary").focus();
    }
  });
  document.addEventListener("click", (e) => { if (research.open && !research.contains(e.target)) research.open = false; });
}
