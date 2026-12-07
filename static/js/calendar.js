// Release calendar page (C-1, decisions 47, 58, 59). Reads stored weeks only (GET /api/calendar); never fetches from
// Forex Factory. Filters persist in this browser (localStorage, wrapped in try/catch).

import { initDisclosures, forgetOpenState } from "./disclosure.js";
import { startTypesetting } from "./math.js";

export const NEXT_WEEK_NOTE = "Next week's events appear when the publisher posts them (usually at the weekend).";
import {
  CURRENCIES, IMPACTS, TYPES, EUR_COUNTRIES, sanitizeFilters, toStored, dayList, weekGroups, weekOf, weekForDate, stepWeek, weekNav,
  bwClass, crossMark, previousText, previousLines, rowSig, shouldPoll,
} from "./calendar_core.js";
import {
  AUCTION_COUNTRIES, SOURCE_LINE, SOMA_NOTE, toCalendarEvent, rateLine, awardShares, comparisonLines, fmtBn, fmtDollars,
  somaParts, allottedAtHigh, isJp, jpBrief, jpDetailLines, jpComparisonLines, JP_SOURCE_LINE, JP_TIME_NOTE,
  isDe, deDeadlineNote, deBrief, deDetailLines, deComparisonLines, DE_SOURCE_LINE,
} from "./auction_core.js";

const $ = (id) => document.getElementById(id);
const KEY = "macrolab.calendar.filters";
const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const COUNTRY_LABEL = { DE: "DE", FR: "FR", IT: "IT", ES: "ES", "": "No country in title" };

let filters = loadFilters();
let state = { week: null, todayData: [], view: null, weeks: [], auctions: [] };   // auctions: calendar entries (A-2)

function loadFilters() {
  try { return sanitizeFilters(JSON.parse(localStorage.getItem(KEY) || "null")); }
  catch { return sanitizeFilters(null); }
}
function saveFilters() {
  try { localStorage.setItem(KEY, JSON.stringify(toStored(filters))); } catch { /* storage unavailable: filters last for this visit */ }
}

function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") n.className = v; else if (k === "text") n.textContent = v; else n.setAttribute(k, v);
  }
  for (const k of kids) if (k != null) n.append(k);
  return n;
}

function longDate(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  const wd = DAYS[new Date(Date.UTC(y, m - 1, d)).getUTCDay()];
  return `${wd} ${d} ${MONTHS[m - 1]} ${y}`;
}

async function getJson(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return r.json();
}

// ---- filters -------------------------------------------------------------

function buildFilter(id, group, values, label = (v) => v, title = () => "") {
  const fs = $(id);
  fs.querySelectorAll("label").forEach((n) => n.remove());
  for (const v of values) {
    const box = el("input", { type: "checkbox", "data-group": group, value: v });
    box.checked = filters[group].includes(v);
    box.addEventListener("change", () => {
      const set = new Set(filters[group]);
      box.checked ? set.add(v) : set.delete(v);
      filters[group] = values.filter((x) => set.has(x));
      saveFilters();
      if (group === "currency") postWatchCurrencies();     // decision 110(6): the server's watch follows the filter
      render();
    });
    fs.append(el("label", title(v) ? { title: title(v) } : {}, box, label(v)));
  }
}

function buildFilters() {
  buildFilter("f-currency", "currency", CURRENCIES);
  buildFilter("f-impact", "impact", IMPACTS);
  buildFilter("f-type", "type", TYPES, (v) => (v === "auction" ? "Auction" : v));
  buildFilter("f-country", "country", EUR_COUNTRIES, (v) => COUNTRY_LABEL[v]);
  // Decision 96: the auction countries; only those with data can be ticked, the others greyed with the reason.
  // Decision 99 (C1): each country's source as the hover title (JP: the MoF credit).
  const data = AUCTION_COUNTRIES.filter((c) => c.state === "data");
  buildFilter("f-auction", "auction_country", data.map((c) => c.code), (v) => v,
    (v) => (v === "US" ? "U.S. Treasury, Fiscal Data" : data.find((c) => c.code === v)?.reason || ""));
  for (const c of AUCTION_COUNTRIES.filter((x) => x.state !== "data")) {
    const box = el("input", { type: "checkbox", disabled: "disabled", "data-auction-state": c.state });
    $("f-auction").append(el("label", { class: "cal-disabled", title: c.reason }, box,
      `${c.code} (${c.state === "coming" ? "coming" : "not available"})`));
  }
}

// The auctions of a New York date that pass the filters.
function auctionsOn(date) {
  return state.auctions.filter((e) => e.date_ny === date && dayPasses(e));
}
function dayPasses(e) {
  return filters.type.includes("auction") && (filters.auction_country || []).includes(e.country);
}
// Decision 99 (C2): untimed Japanese auctions carry the end of their New York day, so they follow the timed entries.
const byUtc = (a, b) => (a.time_utc < b.time_utc ? -1 : a.time_utc > b.time_utc ? 1
  : a.kind === "auction" && b.kind === "auction" ? a.title.localeCompare(b.title) : 0);

// ---- tables --------------------------------------------------------------

// Decision 61 (B2): a mapped title links to its MacroLab panel at the event's date; related events say so.
function titleCell(e) {
  const m = e.macrolab;
  if (!m) return el("td", { text: e.title });
  const a = el("a", { class: "ml-link", href: m.panel_url, title: `MacroLab panel: ${m.reason}`, text: e.title });
  // Decision 62(5): a muted warning when ONS's own date for this release differs from the event's London date.
  const dc = m.date_check;
  const warn = dc && dc.agrees === false
    ? el("span", { class: "ml-datewarn", "data-date-check": "differs",
                   title: `Event on ${dc.london_date} (London); ONS ${dc.basis}: ${dc.ons_date}`, text: ` ${dc.warning}` })
    : null;
  return el("td", {}, a, m.kind === "related" ? el("span", { class: "ml-related", text: " related series" }) : null, warn);
}

// Decision 110(1): a page event the export did not hold.
const ADDED = "added after the export";
function titleWithMark(e) {
  const td = titleCell(e);
  if (e.page_only) td.append(el("span", { class: "ml-related page-only", title: "On the Forex Factory calendar page, not in the weekly export", text: ` ${ADDED}` }));
  return td;
}

// Decision 110 B1: Forex Factory's actual (from the calendar page), coloured by its better/worse code as published, then
// the official cross-check mark (basis, MacroLab's value and source on hover).
function actualCell(e) {
  const a = e.actual;
  const td = el("td", { class: "num ff-actual" });
  if (!a || !a.text) return td;
  const cls = bwClass(a.better_worse);
  td.append(el("span", { class: `act ${cls}`.trim(), "data-bw": String(a.better_worse ?? ""),
    title: `Forex Factory${a.first_seen_utc ? `, first seen ${a.first_seen_utc.replace("T", " ").slice(0, 19)} UTC` : ""}`, text: a.text }));
  const m = crossMark(e.cross_check);
  if (m) td.append(el("span", { class: `xc ${m.cls}`, "data-mark": e.cross_check.mark, title: m.title, text: ` ${m.text}` }));
  return td;
}

// Decision 110 A8: actual − forecast, at the forecast's decimals.
function surpriseCell(e) {
  const s = e.actual && e.actual.surprise;
  return el("td", { class: "num ff-surprise", ...(s ? { title: `${e.actual.text} − ${e.forecast_text}` } : {}), text: s ? s.text : "" });
}

// The feed's previous with the page's revision ("1.8% → 1.9%", decision 110(2)); a small mark when it differs from
// MacroLab's stored value at the feed's decimals.
function previousCell(e) {
  const pc = e.macrolab && e.macrolab.previous_check;
  const rev = e.actual && e.actual.revision;
  const td = el("td", { class: "num" });
  const lines = previousLines(e);
  if (lines) {
    // 140(6): two lines inside the cell (the column stays 8.5em): "old →" / "new"
    td.append(el("span", { class: "prev-line", text: lines[0] }),
      el("span", { class: `prev-line rev ${bwClass(rev.better_worse)}`.trim(),
        title: "Revised previous (Forex Factory calendar page)", text: lines[1] }));
  } else td.textContent = previousText(e);
  if (pc && pc.differs) {
    td.append(el("span", { class: "ml-differs", "data-differs": "1",
      title: `Differs from feed's previous: MacroLab ${pc.period} ${pc.value_text} (${pc.source_label})`, text: " ≠" }));
  }
  return td;
}

// Decision 96 (A-2): one auction row; a click opens its details (the result, the curve comparison, the source).
function auctionRow(e) {
  const r = e.row;
  const time = e.untimed
    ? el("span", { title: e.time_raw }, "—", el("span", { class: "auc-notime",
      text: isDe(r) ? `bid deadline ${deDeadlineNote(r)}` : JP_TIME_NOTE }))          // decision 106(1) for German rows
    : el("abbr", { title: `As published: ${e.time_raw}`, text: e.tz_ny ? `${e.time_ny} ${e.tz_ny}` : e.time_ny });
  const jp = isJp(r);
  const de = isDe(r);
  const title = el("td", {}, el("button", { type: "button", class: "auc-toggle", "aria-expanded": "false",
    text: e.title }), jp ? null : el("span", { class: "auc-cusip", text: ` ${e.security_id}` }),   // JP: the title names it
  // (DE: the ISIN, as the US CUSIP)
  el("span", { class: "auc-status", "data-status": r.status, text: ` · ${e.status_words}` }));
  const brief = de ? deBrief(r) : jp ? jpBrief(r) : r.status === "result" ? rateLine(r)
    : (r.status === "announced" ? fmtBn(r.offering_amount) : "");
  return el("tr", { class: "auc-row", id: e.uid, "data-uid": e.uid },
    el("td", { class: "time" }, time),
    el("td", {}, el("span", { class: "cur", text: de ? "EUR" : jp ? "JPY" : "USD" }),
      el("span", { class: "ctry", title: "Auction country", text: e.country })),
    el("td", {}, el("span", { class: "imp auc-mark", "aria-hidden": "true" }), el("span", { class: "imp-label", text: "Auction" })),
    title, el("td", { class: "type", text: "auction" }),
    el("td", { class: "num auc-brief", colspan: "4", text: brief }));
}

function detailLine(label, value, title = "") {
  return el("li", title ? { title } : {}, el("span", { class: "auc-k", text: `${label}: ` }), value);
}

// Decision 99 (C3): a Japanese auction's details: the published figures, the comparison, the MoF credit.
function jpAuctionDetail(e) {
  const r = e.row;
  const ul = el("ul", { class: "auc-detail" });
  for (const [label, value, title] of jpDetailLines(r)) ul.append(detailLine(label, value, title));
  for (const line of jpComparisonLines(r)) {
    ul.append(line.note ? el("li", { class: "auc-note", text: line.text })
      : detailLine("Curve", line.text, line.title || ""));
  }
  ul.append(el("li", { class: "auc-note", text: JP_SOURCE_LINE }));
  return el("tr", { class: "auc-detail-row", hidden: "hidden" }, el("td", { colspan: "9" }, ul));
}

// Decision 100 (D2): a German auction's details: the published figures, the comparison, the Bundesbank credit.
function deAuctionDetail(e) {
  const ul = el("ul", { class: "auc-detail" });
  for (const [label, value, title] of deDetailLines(e.row)) ul.append(detailLine(label, value, title));
  for (const line of deComparisonLines(e.row)) {
    ul.append(line.note ? el("li", { class: "auc-note", text: line.text }) : detailLine("Curve", line.text, line.title || ""));
  }
  ul.append(el("li", { class: "auc-note", text: DE_SOURCE_LINE }));
  return el("tr", { class: "auc-detail-row", hidden: "hidden" }, el("td", { colspan: "9" }, ul));
}

function auctionDetail(e) {
  if (isDe(e.row)) return deAuctionDetail(e);
  if (isJp(e.row)) return jpAuctionDetail(e);
  const r = e.row;
  const ul = el("ul", { class: "auc-detail" });
  ul.append(detailLine("Security", `${r.security_desc}${r.reopening === "Yes" ? ` (reopening; first issued ${r.original_issue_date || "—"})` : ""}, CUSIP ${r.security_id}, issue ${r.issue_date}, maturity ${r.maturity_date}`));
  ul.append(detailLine("Announced", `${r.announcement_date || "—"}; offering ${fmtBn(r.offering_amount) || "not yet announced"}`, fmtDollars(r.offering_amount)));
  ul.append(detailLine("Close", `${e.time_ny} ${e.tz_ny} New York (competitive); non-competitive ${r.noncomp_close_time_local || "—"}`));
  if (r.status === "result") {
    ul.append(detailLine("Result", rateLine(r)));
    const at = allottedAtHigh(r);
    if (at) ul.append(detailLine("Allotted at high", at));
    const sp = somaParts(r);           // decision 97(1): SOMA is outside the offering; the bid-to-cover excludes it
    if (r.bid_to_cover) ul.append(detailLine("Bid-to-cover", `${r.bid_to_cover} (${SOMA_NOTE})`, sp.b2cTitle));
    ul.append(detailLine("Tendered and accepted", `${fmtBn(r.tendered) || "—"} tendered · ${fmtBn(r.accepted) || "—"} accepted (both including SOMA)`,
      `tendered ${fmtDollars(r.tendered)}; accepted ${fmtDollars(r.accepted)}`));
    if (sp.line) ul.append(detailLine("SOMA (Federal Reserve) awarded", sp.line, fmtDollars(r.soma_awarded)));
    const sh = awardShares(r);
    if (sh.parts.length) ul.append(detailLine("Competitive awards", sh.parts.map((x) => x.text).join(" · "), sh.denominator));
    const [main, diff, label, ...notes] = comparisonLines(r);
    if (main) ul.append(detailLine("Curve", diff ? `${main}; ${diff}` : main, label || ""));
    if (label) ul.append(el("li", { class: "auc-note", text: label }));
    for (const n of notes) ul.append(el("li", { class: "auc-note", text: n }));       // decision 98(2)-(3)
  }
  ul.append(el("li", { class: "auc-note", text: SOURCE_LINE }));
  return el("tr", { class: "auc-detail-row", hidden: "hidden" }, el("td", { colspan: "9" }, ul));
}

function eventRow(e) {
  const time = el("abbr", { title: `As published: ${e.time_raw} (UTC ${e.time_utc})`, text: `${e.time_ny} ${e.tz_ny}` });
  const cur = el("td", {}, el("span", { class: "cur", text: e.currency }),
    e.country_from_title ? el("span", { class: "ctry", title: "Country from the event title", text: e.country_from_title }) : null);
  const imp = el("td", e.impact_export ? { title: `Impact from the calendar page; the export said ${e.impact_export}` } : {},
    el("span", { class: `imp imp-${e.impact}`, "aria-hidden": "true" }), el("span", { class: "imp-label", text: e.impact }));
  return el("tr", { "data-uid": e.uid, "data-sig": rowSig(e) },
    el("td", { class: "time" }, time), cur, imp, titleWithMark(e),
    el("td", { class: e.type === "unlisted" ? "type muted" : "type", text: e.type,
      ...(e.type === "unlisted" ? { title: "Not in MacroLab's hand-checked title table (decision 109(4c))" } : {}) }),
    actualCell(e), surpriseCell(e),
    el("td", { class: "num", text: e.forecast_text || "—" }),
    previousCell(e));
}

function eventTable(events) {
  const head = el("tr", {}, ...["Time (NY)", "Currency", "Impact", "Event", "Type", "Actual", "Surprise", "Forecast", "Previous"].map((h, i) =>
    el("th", { scope: "col", class: i === 4 ? "type" : i >= 5 ? "num" : "", text: h })));
  const tbody = el("tbody");
  for (const e of events) {
    if (e.kind === "auction") { tbody.append(auctionRow(e), auctionDetail(e)); continue; }
    tbody.append(eventRow(e));
  }
  return el("table", { class: "cal-table" }, el("thead", {}, head), tbody);
}

// Decision 110 B3: rows whose live fields changed are redrawn in place (no full re-render while a release is read).
function updateRows(events) {
  let n = 0;
  for (const e of events) {
    const sig = rowSig(e);
    for (const tr of document.querySelectorAll(`tr[data-uid="${CSS.escape(e.uid)}"]`)) {
      if (tr.dataset.sig === sig) continue;
      tr.replaceWith(eventRow(e));
      n += 1;
    }
  }
  return n;
}

function block(container, title, events, emptyText, cls = "", id = null) {
  container.append(el("h3", { class: `cal-day ${cls}`.trim(), text: title, ...(id ? { id } : {}) }));
  container.append(events.length ? eventTable(events) : el("p", { class: "cal-empty", text: emptyText }));
}

// ---- render --------------------------------------------------------------

function render() {
  const v = state.view;
  const today = $("cal-today");
  const week = $("cal-weekview");
  today.replaceChildren();
  week.replaceChildren();
  if (!v) return;

  if (!v.fetched) {
    $("cal-status").textContent = "Calendar not yet fetched.";
    today.append(el("p", { class: "cal-empty", text: "Calendar not yet fetched." }));
    week.append(el("p", { class: "cal-empty", text: v.fallback }));
    $("cal-week").textContent = "—";
    $("cal-prev").disabled = $("cal-next").disabled = true;
    return;
  }

  // Today and tomorrow (New York), High impact first.
  for (const [d, label] of [[v.today, "Today"], [v.tomorrow, "Tomorrow"]]) {
    const stored = state.todayWeeks[weekOf(d)];
    const empty = stored ? "No events match the filters." : "No events stored for this week.";
    const n = stored ? stored.filter((e) => e.date_ny === d).length : 0;
    const list = [...(stored ? dayList(stored, d, filters) : []), ...auctionsOn(d).sort(byUtc)];
    block(today, `${label} · ${longDate(d)}`, list,
      stored && n === 0 && !list.length ? "No events on this day." : empty, label === "Today" ? "" : "");
  }

  // The week, by day.
  $("cal-week").textContent = `${longDate(v.week)} – ${longDate(v.week_end)}`;
  // Decision 107(1), V1: the date control; ‹ › step one week within the stored weeks
  const nav = weekNav(v.week, v.weeks);
  $("cal-prev").disabled = !nav.prev;
  $("cal-next").disabled = !nav.next;
  if (!$("cal-date").value || weekOf($("cal-date").value) !== v.week) $("cal-date").value = v.week;
  $("cal-week-note").textContent = (state.weekNote || `Stored weeks: ${v.weeks.length} (${v.weeks[0]} to ${v.weeks[v.weeks.length - 1]}).`) +
    // 129 C3: the publisher's export holds one week; the next-week file answered 404 to the one probe.
    (v.week === v.weeks[v.weeks.length - 1] ? ` ${NEXT_WEEK_NOTE}` : "");
  if (!v.stored) week.append(el("p", { class: "cal-empty", text: "No release-calendar events stored for this week." }));
  // Decision 96: the auctions are shown whether or not the week's release calendar is stored.
  for (const [d, events] of weekGroups(v.stored ? v.events : [], v.week, filters)) {
    const list = [...events, ...auctionsOn(d)].sort(byUtc);
    const total = (v.stored ? v.events.filter((e) => e.date_ny === d).length : 0) + state.auctions.filter((e) => e.date_ny === d).length;
    block(week, longDate(d), list, total ? "No events match the filters." : "No events on this day.",
      d === v.today ? "today" : "", `day-${d}`);      // decision 91(6): the /curves side panel links here
  }
  if (v.map_error) $("cal-status").dataset.mapError = v.map_error;
  const m = v.week_meta;
  $("cal-status").textContent = m
    ? `Week of ${longDate(v.week)}: ${m.events} events, stored ${m.retrieved_utc.replace("T", " ").slice(0, 16)} UTC` +
      (m.fetched_from && m.fetched_from !== "download" ? ` from a saved file (${m.file})` : "") + "."
    : (v.stored ? "" : `Stored weeks: ${v.weeks.length}.`);
}

async function showWeek(week) {
  state.view = await getJson(week ? `/api/calendar?week=${week}` : "/api/calendar");
  if (!week && !state.view.stored && state.view.weeks.length) {
    // The current week is not stored yet: open on the latest stored week instead.
    state.view = await getJson(`/api/calendar?week=${state.view.weeks[state.view.weeks.length - 1]}`);
  }
  render();
}

// The same freshness line as on /curves (decision 60, B3); read only, never starts a refresh.
async function loadFreshness() {
  try {
    const j = await getJson("/api/curves/freshness");
    for (const [id, key] of [["cal-fresh", "calendar"], ["cal-fresh-auctions", "auctions_us"],     // decision 96 (B4)
      ["cal-fresh-auctions-jp", "auctions_jp"], ["cal-fresh-auctions-de", "auctions_de"]]) {          // decisions 99, 100
      const f = j.sources.find((s) => s.source === key);
      const line = $(id);
      if (!f || !line) continue;
      line.textContent = f.line;
      line.title = `${f.name}: ${f.rule}`;
      line.classList.toggle("warn", f.status === "failed");
      if (key === "calendar") {
        // Decision 110 B4: the dot: amber when the page format changed, red when reads stopped for the day.
        const act = f.actuals || {};
        const dot = el("span", { class: `fresh-dot ${act.dot ? `fresh-${act.dot}` : "fresh-none"}`, "data-fresh-dot": act.dot || "",
          title: act.line || "actuals: not yet read", "aria-label": act.line || "actuals: not yet read" });
        line.prepend(dot, " ");
        if (act.fallback) line.title = `${line.title} · ${act.fallback}`;
      }
    }
  } catch { /* the lines stay empty */ }
}

// ---- Decision 110: Refresh (actuals only), the watched currencies, live polling ----------------------------------

let refreshTimer = null;
function holdButton(seconds) {
  const b = $("cal-refresh");
  clearInterval(refreshTimer);
  let left = Math.max(0, seconds | 0);
  const tick = () => {
    b.disabled = left > 0;
    b.textContent = left > 0 ? `Refresh (${left} s)` : "Refresh";
    b.dataset.wait = String(Math.max(left, 0));
    if (left <= 0) clearInterval(refreshTimer);
    left -= 1;
  };
  tick();
  if (left >= 0) refreshTimer = setInterval(tick, 1000);
}

// The read's new actuals: up to five named, the rest counted.
function newList(xs) {
  if (!xs || !xs.length) return "";
  return ` · new: ${xs.slice(0, 5).join(", ")}${xs.length > 5 ? ` and ${xs.length - 5} more` : ""}`;
}

async function refreshActuals() {
  const b = $("cal-refresh");
  b.disabled = true;
  $("cal-refresh-result").textContent = "Reading the calendar page…";
  try {
    const r = await fetch("/api/calendar/refresh-actuals", { method: "POST" });
    const j = await r.json();
    const what = j.result === "ok"
      ? `${j.line} · ${j.with_actual} of ${j.events} events with an actual${newList(j.new_actuals)}`
      : j.result === "spaced" ? `Too soon: wait ${j.seconds_until} s` : (j.line || j.result);
    $("cal-refresh-result").textContent = what;
    $("cal-refresh-result").dataset.result = j.result;
    holdButton(j.seconds_until == null ? 0 : j.seconds_until);
    if (j.result === "ok") { await reloadLive(); loadFreshness(); }
  } catch (err) {
    $("cal-refresh-result").textContent = `Refresh failed: ${err.message}`;
    holdButton(0);
  }
}

async function postWatchCurrencies() {
  try {
    await fetch("/api/calendar/watch-currencies", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ currencies: filters.currency }) });
  } catch { /* the watch keeps its last list */ }
}

// The current week again, rows changed in place; today/tomorrow too.
async function reloadLive() {
  if (!state.view) return 0;
  const j = await getJson(`/api/calendar?week=${state.view.week}`);
  const ids = (v) => (v && v.events ? v.events.map((e) => e.uid).join(",") : "");
  const sameRows = ids(j) === ids(state.view);
  if (j.week === state.view.week) state.view = j;
  for (const wk of Object.keys(state.todayWeeks || {})) {
    if (wk === j.week && j.stored) state.todayWeeks[wk] = j.events;
  }
  if (!sameRows) { render(); return -1; }            // an event was added (page-only) or dropped: draw the tables again
  return updateRows(j.events || []);
}

let pollTimer = null;
async function watchLoop() {
  let watch = null;
  try { watch = await getJson("/api/calendar/watch"); } catch { watch = null; }
  const live = shouldPoll(watch);
  document.body.dataset.polling = live ? "1" : "0";
  clearTimeout(pollTimer);
  if (live) {
    try { await reloadLive(); } catch { /* next tick */ }
    pollTimer = setTimeout(watchLoop, 3000);           // B3: every 3 s while a release time is near
  } else {
    pollTimer = setTimeout(watchLoop, 60000);          // otherwise only the local watch status, once a minute
  }
}

// Decision 96 (A-2): the stored US auctions, read once (GET /api/auctions); never fetched from Fiscal Data here.
// Decision 99 (C2): and the stored Japanese ones (from 2025, about 450 rows; never fetched from the MoF here).
async function loadAuctions() {
  const get = async (q) => { try { return (await getJson(`/api/auctions?${q}`)).rows || []; } catch { return []; } };
  const [us, jp, de] = await Promise.all([get("country=us"), get("country=jp&from=2025-01-01"), get("country=de")]);
  state.auctions = [...us, ...jp.map((r) => ({ ...r, country: "jp" })), ...de.map((r) => ({ ...r, country: "de" }))]
    .map(toCalendarEvent);
}

async function init() {
  startTypesetting();     // 130(2), R5: symbols typeset with KaTeX
  forgetOpenState();      // 139(5)(a): every drawer closed on load, nothing remembered between visits
  initDisclosures(document, null);
  buildFilters();
  loadFreshness();
  // Decision 107(1), V1: any date shows the week that holds it (the nearest stored week outside them, with a note)
  const goWeek = (wk, note = "") => { state.weekNote = note; showWeek(wk); };
  $("cal-prev").addEventListener("click", () => state.view && goWeek(stepWeek(state.view.week, -1, state.view.weeks)));
  $("cal-next").addEventListener("click", () => state.view && goWeek(stepWeek(state.view.week, 1, state.view.weeks)));
  $("cal-date").addEventListener("change", () => {
    const iso = $("cal-date").value;
    if (!iso || !state.view) return;
    const r = weekForDate(iso, state.view.weeks);
    goWeek(r.week, r.note);
  });
  // Decision 96: a click on an auction's title opens or closes its details.
  document.addEventListener("click", (ev) => {
    const b = ev.target.closest(".auc-toggle");
    if (!b) return;
    const row = b.closest("tr").nextElementSibling;
    if (!row || !row.classList.contains("auc-detail-row")) return;
    row.hidden = !row.hidden;
    b.setAttribute("aria-expanded", String(!row.hidden));
  });
  $("cal-refresh").addEventListener("click", refreshActuals);
  await loadAuctions();
  try {
    const cur = await getJson("/api/calendar");
    $("cal-credit").textContent = cur.credit;
    // Today and tomorrow may fall in two weeks (Saturday -> Sunday).
    state.todayWeeks = {};
    for (const d of [cur.today, cur.tomorrow]) {
      const wk = weekOf(d);
      if (wk in state.todayWeeks) continue;
      const data = wk === cur.week ? cur : await getJson(`/api/calendar?week=${wk}`);
      state.todayWeeks[wk] = data.stored ? data.events : null;
    }
    state.view = cur;
    postWatchCurrencies();
    // Decision 110 A5: a catch-up read started by this load lands in a few seconds: one reload then.
    if (cur.catch_up_started) setTimeout(() => reloadLive().then(loadFreshness).catch(() => {}), 4000);
    // Decision 91(6): /calendar?week=<Sunday>#day-<date> (the /curves side panel) opens that stored week at that day.
    const params = new URLSearchParams(location.search);
    const askedWeek = params.get("week");
    const askedDate = params.get("date");      // decision 96: /calendar?week=<Sunday>&date=<date>#auction-<cusip>-<date>
    const auctionWeek = askedDate && /^\d{4}-\d{2}-\d{2}$/.test(askedDate) ? weekOf(askedDate) : null;
    if (auctionWeek && auctionWeek !== cur.week) await showWeek(auctionWeek);
    else if (askedWeek && /^\d{4}-\d{2}-\d{2}$/.test(askedWeek) && askedWeek !== cur.week && cur.weeks.includes(askedWeek)) await showWeek(askedWeek);
    else if (!cur.stored && cur.weeks.length && !auctionWeek) await showWeek(null); else render();
    let hash = "";
    try { hash = decodeURIComponent(location.hash.slice(1)); } catch { hash = ""; }
    const target = /^(day|auction)-/.test(hash) ? document.getElementById(hash) : null;
    if (target) {
      if (target.classList.contains("auc-row")) {           // open the auction's details
        const det = target.nextElementSibling;
        if (det) { det.hidden = false; target.querySelector(".auc-toggle")?.setAttribute("aria-expanded", "true"); }
      }
      target.scrollIntoView({ block: "start" });
    }
    watchLoop();
  } catch (err) {
    $("cal-status").textContent = `Could not load the calendar: ${err.message}`;
  }
}

init();
