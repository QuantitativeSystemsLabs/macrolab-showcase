// Lab 2, L2-5b: the "Refresh now" button and the freshness line under each chart (decisions 45, 48, 50).
// The button starts the same refresh the scheduled task runs (POST /api/update); while it runs the button is disabled;
// afterwards it shows one short summary per source and the page reloads the affected charts' data.

import { escapeHtml } from "./format.js";

const $ = (id) => document.getElementById(id);
let fresh = {}; // chart key -> freshness entry

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

function longDate(iso) {
  if (!iso || iso.length !== 10) return iso || "—";
  const [y, m, d] = iso.split("-").map(Number);
  return `${DAYS[new Date(Date.UTC(y, m - 1, d)).getUTCDay()]} ${d} ${MONTHS[m - 1]} ${y}`;
}

const shortDate = (iso) => (iso && iso.length === 10 ? `${Number(iso.slice(8))} ${MONTHS[Number(iso.slice(5, 7)) - 1]}` : iso || "—");
const hhmm = (local) => (local ? local.slice(11, 16) : "");

/** The freshness line's text and tone for one source (pure; exported for tests through the page script check). */
export function freshnessText(f) {
  if (f.line) return { text: f.line, tone: f.status === "failed" ? "warn" : "", title: `${f.name}: ${f.rule}` };
  const first = f.source === "ecb" ? `Last rate change ${longDate(f.last_stored)}`
    : f.source === "us_macro" ? `Latest period ${(f.last_stored || "—").slice(0, 7)}`
    : f.source === "ecb_irs" ? `Latest month ${f.last_stored || "—"}`
    : f.source === "ons" ? `Latest ONS release ${longDate(f.last_stored)}`
    : f.source === "eurostat" ? `Latest Eurostat update ${longDate(f.last_stored)}`
    : `${f.cloud ? "Stored to" : "Data to"} ${longDate(f.last_stored)}`;
  const parts = [first];
  let tone = "";
  if (f.cloud) {
    // Decision 78(1): refreshed on GitHub; this machine sees stored dates and its last pulled data commit, so no
    // "checked HH:MM" (a run with no new data is never committed, decision 74(1)).
    if (f.expected_latest) {
      parts.push(`expected ${shortDate(f.expected_latest)}`);
      if (f.status === "up to date") parts.push("up to date");
      // Decision 108(6): amber until the first cloud refresh after publication (+ 90 minutes), red after it
      else if (f.status === "awaiting cloud refresh") parts.push(`awaiting the next cloud refresh (≈${hhmm(f.cloud_slot_local)})`);
      else if (f.status === "behind") {
        parts.push(f.cloud_slot_local ? `behind (no data after the ${hhmm(f.cloud_slot_local)} cloud refresh)`
          : `${f.business_days_behind} business day${f.business_days_behind === 1 ? "" : "s"} behind`);
        tone = "warn";
      }
    }
    parts.push(`last data commit ${f.last_data_commit_local ? f.last_data_commit_local.slice(5, 16) : "—"}`);
    if (f.rule_basis === "assumed") parts.push("publication time assumed");
    return { text: parts.join(" · "), tone, title: `${f.name}: ${f.rule}` };
  }
  if (f.status === "failed") {
    parts.push(`last check failed ${hhmm(f.last_failure_local)} (${f.last_failure})`);
    tone = "warn";
  } else if (f.status === "scheduled checks") {
    parts.push(f.last_check_local ? `checked ${f.last_check_local.slice(5, 16)}` : "not yet checked");
    if (f.last_requests) parts.push(`${f.last_requests} request${f.last_requests === 1 ? "" : "s"}`);
  } else {
    parts.push(`expected ${shortDate(f.expected_latest)}`);
    if (f.status === "up to date") parts.push("up to date");
    // Decision 107(11), A5: "up to date" only when the stored date is the expected one
    else if (f.status === "no newer date published") {
      parts.push(`not yet published (checked ${hhmm(f.last_check_local)}; ${f.recheck_after_local ? `re-check after ${hhmm(f.recheck_after_local)}` : "no re-check left today"})`);
      return { text: parts.join(" · ") + (f.rule_basis === "assumed" ? " · publication time assumed" : ""), tone, title: `${f.name}: ${f.rule}` };
    }
    else {
      const n = f.business_days_behind;
      parts.push(`${n} business day${n === 1 ? "" : "s"} behind`);
      tone = "warn";
    }
    if (f.last_check_local) parts.push(`checked ${hhmm(f.last_check_local)}`);
  }
  if (f.rule_basis === "assumed") parts.push("publication time assumed");
  return { text: parts.join(" · "), tone, title: `${f.name}: ${f.rule}` };
}

export async function loadFreshness() {
  try {
    const r = await fetch("/api/curves/freshness");
    if (!r.ok) return fresh;
    const j = await r.json();
    fresh = Object.fromEntries(j.sources.map((s) => [s.chart, s]));
  } catch { /* the line stays empty */ }
  applyFreshness();
  return fresh;
}

/** Decision 107(4), A4: the colour of a source's freshness dot from the status already computed: up to date = green;
 *  expected but not yet published = amber; stale (behind, failed) = red; scheduled or other statuses = grey. */
export function freshDot(f) {
  if (!f) return "grey";
  if (f.status === "up to date") return "green";
  if (f.status === "no newer date published" || f.status === "awaiting cloud refresh") return "amber";
  if (f.status === "behind" || f.status === "failed") return "red";
  return "grey";
}

/** Fill every element marked data-fresh="<chart>" with that source's line, and every data-fresh-dot="<chart>" dot
 *  with its colour, title and aria-label (the full line). */
export function applyFreshness(root = document) {
  for (const el of root.querySelectorAll("[data-fresh]")) {
    const f = fresh[el.dataset.fresh];
    if (!f) { el.textContent = ""; continue; }
    const t = freshnessText(f);
    el.innerHTML = `${escapeHtml(t.text)}`;
    el.title = t.title;
    el.classList.toggle("warn", t.tone === "warn");
  }
  for (const dot of root.querySelectorAll("[data-fresh-dot]")) {
    const f = fresh[dot.dataset.freshDot];
    const text = f ? freshnessText(f).text : "freshness not loaded";
    dot.className = `fresh-dot fresh-${freshDot(f)}`;
    dot.title = text;
    dot.setAttribute("aria-label", text);
  }
}

async function status() {
  const r = await fetch("/api/update/status");
  return r.json();
}

/** Wire the button. `onDone(sourcesChanged)` reloads the page's data; sourcesChanged lists the sources with new rows. */
export function initRefresh(onDone) {
  const btn = $("cv-refresh");
  const out = $("cv-refresh-msg");
  if (!btn) return;
  const idle = () => { btn.disabled = false; btn.textContent = "Refresh now"; };
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    btn.textContent = "Refreshing…";
    out.textContent = "";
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
        await loadFreshness();
        onDone(s.sources.filter((x) => x.status === "ok").map((x) => x.source));
        return;
      }
    }
  });
}
