// Decision 91(6), L2-8 step 9: the side panel on /curves, "Upcoming and latest".
// - Upcoming: the next high-impact events from MacroLab's release calendar, counted from today (New York), at most 8,
//   grouped by day, each linking to that day on /calendar; the calendar's own freshness line below.
// - Latest readings for the US, UK, Germany, France, Italy, Japan and the euro area, as known on the page date: the same
//   macro-panel answers the page already loaded (curves_macro.macroPanel), so the numbers are identical, with decision
//   43's stale mark; the policy rate in force on the page date (policy-on, one request per central bank, cached).
// Layout: from 1,440 px wide a fixed column in the right margin (the page content keeps its 1,016 px and moves left);
// below that a closed disclosure "Upcoming and latest" above the country charts.

import { escapeHtml } from "./format.js";
import { PANEL_COUNTRIES, POLICY_PATHS, upcomingEvents, readingRows, fmtReading, weekStart } from "./panel_core.js";
import { macroPanel } from "./curves_macro.js";
import { applyFreshness } from "./curves_refresh.js";
import { nextAuctions, panelLine, calendarHref } from "./auction_core.js";

export const PANEL_BREAKPOINT = 1440;
const $ = (id) => document.getElementById(id);
const ANCHOR = {};          // decision 94(4): every country, the US included, has #macro-panel-<code>
let calendar = null;          // { today, events, stored, error } loaded once

function longDay(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
}

async function loadCalendar(get) {
  if (calendar) return calendar;
  const cur = await get("/api/calendar");
  if (!cur) return (calendar = { error: "Calendar not available." });
  let events = cur.stored ? cur.events.slice() : [];
  if (cur.next_week) {                                    // a stored later week (the export holds one week at a time)
    const nxt = await get(`/api/calendar?week=${cur.next_week}`);
    if (nxt && nxt.stored) events = events.concat(nxt.events);
  }
  return (calendar = { today: cur.today, events, stored: cur.stored, week: cur.week, weekEnd: cur.week_end, nextStored: !!cur.next_week });
}

function eventsHtml(cal) {
  if (cal.error) return `<p class="caption">${escapeHtml(cal.error)}</p>`;
  const head = `<h3 class="pn-h">Upcoming (today: ${escapeHtml(cal.today)})</h3>`;
  if (!cal.stored) return `${head}<p class="caption">No calendar stored for this week (${escapeHtml(cal.week)}).</p><p class="cv-fresh" data-fresh="calendar"></p>`;
  const groups = upcomingEvents(cal.events, Date.now());
  const body = groups.length ? groups.map((g) => `<div class="pn-day"><a class="pn-day-h" href="/calendar?week=${weekStart(g.date)}#day-${g.date}">${escapeHtml(longDay(g.date))}</a>
      <ul class="pn-events">${g.events.map((e) => `<li><span class="pn-time">${escapeHtml(e.time)}</span> <span class="pn-ccy">${escapeHtml(e.country || e.currency)}</span> ${escapeHtml(e.title)}</li>`).join("")}</ul></div>`).join("")
    : `<p class="caption">No more high-impact events stored for the week to ${escapeHtml(cal.weekEnd)}.</p>`;
  // 129 C3: the publisher's export holds one week at a time; say when the next one comes.
  const next = cal.nextStored ? "" : `<p class="caption">Next week's events appear when the publisher posts them (usually at the weekend).</p>`;
  return `${head}${body}${next}<p class="cv-fresh" data-fresh="calendar"></p>`;
}

function readingsHtml(day, policies) {
  const blocks = PANEL_COUNTRIES.map((c) => {
    const panel = macroPanel(c.code);
    if (!panel || panel.error) return `<div class="pn-country"><h4>${escapeHtml(c.name)}</h4><p class="caption">${escapeHtml(panel ? panel.error : "not loaded")}</p></div>`;
    const rows = readingRows(panel, policies[c.policy]);
    // Decision 94(5): the euro area has no curve chart; its link opens the Macro comparison with the euro area chosen.
    const ea = c.code === "ea";
    const href = ea ? "#macro" : `#${ANCHOR[c.code] || `macro-panel-${c.code}`}`;
    return `<div class="pn-country"><h4><a href="${href}"${ea ? ' data-mc-show="ea"' : ""} title="Open the ${escapeHtml(c.name)} ${ea ? "macro comparison" : "macro panel"}">${escapeHtml(c.name)}</a></h4>
      <table class="pn-table">${rows.map((r) => `<tr${r.title ? ` title="${escapeHtml(r.title)}"` : ""}><th scope="row">${escapeHtml(r.label)}</th>
        <td class="num">${fmtReading(r.value)}${r.value === null ? "" : "%"}</td>
        <td class="pn-per">${escapeHtml(r.period || "")}${r.note ? `<br><span class="${r.stale ? "pn-stale" : "muted"}">${escapeHtml(r.note)}</span>` : ""}</td></tr>`).join("")}</table></div>`;
  }).join("");
  return `<h3 class="pn-h">Latest readings (as known on ${escapeHtml(day)})</h3><div class="pn-grid">${blocks}</div>`;
}

/** Decision 96 (B3): the next 3 auctions (planned or announced) by close time, each linking to its /calendar entry;
 *  decision 99 (C4): US and Japan merged by date, untimed Japanese lines after the timed lines of the same date. */
function auctionsHtml(rows, nowMs) {
  const head = '<h3 class="pn-h">Upcoming auctions</h3>';
  const next = nextAuctions(rows || [], nowMs, 3);
  if (!next.length) return `${head}<p class="caption">No upcoming auctions stored</p>`;
  return `${head}<ul class="pn-events pn-auctions">${next.map((r) => `<li><a href="${calendarHref(r, weekStart(r.auction_date))}">${escapeHtml(panelLine(r))}</a></li>`).join("")}</ul>
    <p class="cv-fresh" data-fresh="auctions_us"></p><p class="cv-fresh" data-fresh="auctions_jp"></p>
    <p class="cv-fresh" data-fresh="auctions_de"></p>`;
}

/** Fill the panel for the page date; `get` is the page's cached JSON getter (one request per address). */
export async function renderPanel(day, get) {
  const body = $("cv-panel-body");
  if (!body) return;
  const rowsOf = (q, jp) => get(`/api/auctions?${q}`).then((a) => ((a && a.rows) || []).map((r) => (jp ? { ...r, country: "jp" } : r)))
    .catch(() => []);
  const [cal, auc, ...pols] = await Promise.all([loadCalendar(get),
    Promise.all([rowsOf("country=us&status=announced"), rowsOf("country=us&status=planned"),
      rowsOf("country=jp&status=announced", true), rowsOf("country=jp&status=planned", true),
      rowsOf("country=de&status=announced").then((l) => l.map((r) => ({ ...r, country: "de" })))])
      .then((l) => ({ rows: l.flat() })),
    ...POLICY_PATHS.map((p) => get(`/api/curves/policy-on/${p}?date=${day}`))]);
  const policies = Object.fromEntries(POLICY_PATHS.map((p, i) => [p, pols[i]]));
  body.innerHTML = `<p class="caption pn-note">Readings follow the page date; events follow today.</p>
    ${eventsHtml(cal)}${auctionsHtml(auc.rows, Date.now())}${readingsHtml(day, policies)}`;
  applyFreshness(body);
}

/** Decision 107(2), V2: the readings panel is closed by default and takes no width; "Readings ▸" in the page header
 *  opens it ("Readings ◂" closes it). Open on a wide window it is the fixed column in the right margin; on a narrow one
 *  an open block above the country charts. The choice is remembered in this browser (guarded storage) and is not part
 *  of shared links (as 91(1)). Opening it moves neither the page date nor the pins. */
export const READINGS_KEY = "macrolab.curves.readings";
export function readingsOpen(store) {
  try { return store.getItem(READINGS_KEY) === "open"; } catch { return false; }
}
export function saveReadings(store, open) {
  try { store.setItem(READINGS_KEY, open ? "open" : "closed"); } catch { /* not kept */ }
}

export function initPanel() {
  const panel = $("cv-panel");
  const btn = $("cv-readings");
  if (!panel) return;
  let store = null;
  try { store = window.localStorage; } catch { store = null; }
  let open = false;                      // 129 C1: closed on every visit; the choice is not remembered
  const mq = window.matchMedia ? window.matchMedia(`(min-width: ${PANEL_BREAKPOINT}px)`) : { matches: false, addEventListener() {} };
  const apply = () => {
    panel.hidden = !open;
    panel.open = open;
    document.body.classList.toggle("cv-wide-panel", open && mq.matches);
    if (btn) {
      btn.textContent = open ? "Readings for the page date ◂" : "Readings for the page date ▸";
      btn.setAttribute("aria-expanded", String(open));
    }
  };
  apply();
  mq.addEventListener("change", apply);
  if (btn) btn.addEventListener("click", () => { open = !open; apply(); });
  panel.addEventListener("toggle", () => { if (!panel.open && open && !mq.matches) { open = false; apply(); } });
}

/** After a refresh the calendar may have changed. */
export function resetPanelCalendar() { calendar = null; }
