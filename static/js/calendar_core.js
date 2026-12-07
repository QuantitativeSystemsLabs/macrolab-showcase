// Release calendar (C-1): pure filtering, sorting and grouping, tested in Node (tests/js/calendar_core.test.mjs).

export const CURRENCIES = ["USD", "EUR", "GBP", "JPY", "CAD", "AUD", "NZD", "CNY", "CHF"];
export const DEFAULT_CURRENCIES = ["USD", "EUR", "GBP", "JPY"];
export const IMPACTS = ["High", "Medium", "Low", "Holiday"];
// Decision 109(4c): "unlisted" is a title calendar_types.json does not list; ticked by default, and for filters saved
// before it existed (the known_types rule below).
export const TYPES = ["inflation", "growth", "labour", "central bank and speeches", "surveys", "housing", "other", "auction", "unlisted"];
// Decision 96 (A-2): the auction type has its own country filter; only countries with data can be ticked.
// Decision 99 (C1): Japan added; saved filters from before it existed start with it ticked.
export const AUCTION_COUNTRY_CODES = ["US", "JP", "DE"];
const AUCTION_COUNTRIES_A2 = ["US"];             // a saved filter without known_auction_countries predates JP and DE
export const EUR_COUNTRIES = ["DE", "FR", "IT", "ES", ""]; // "" = no country in the title (euro area or other)
export const IMPACT_RANK = { High: 0, Medium: 1, Low: 2, Holiday: 3 };

export function defaultFilters() {
  return { currency: [...DEFAULT_CURRENCIES], impact: [...IMPACTS], type: [...TYPES], country: [...EUR_COUNTRIES],
           auction_country: [...AUCTION_COUNTRY_CODES] };
}

// The types that existed before "housing" was added (decision 60(2)); saved filters without `known_types` date from then.
const TYPES_C1 = ["inflation", "growth", "labour", "central bank and speeches", "surveys", "other"];

// Stored filters are accepted only as lists of known values; anything else falls back to the default for that group.
// A type added since the filters were saved starts ticked, so a new type is never hidden by an old choice.
export function sanitizeFilters(stored) {
  const d = defaultFilters();
  if (!stored || typeof stored !== "object") return d;
  const ok = (key, allowed) =>
    Array.isArray(stored[key]) && stored[key].every((v) => typeof v === "string" && allowed.includes(v))
      ? [...stored[key]] : d[key];
  const known = Array.isArray(stored.known_types) ? stored.known_types : TYPES_C1;
  const type = ok("type", TYPES);
  const added = TYPES.filter((t) => !known.includes(t) && !type.includes(t));
  const knownAc = Array.isArray(stored.known_auction_countries) ? stored.known_auction_countries : AUCTION_COUNTRIES_A2;
  const ac = ok("auction_country", AUCTION_COUNTRY_CODES);
  const acAdded = AUCTION_COUNTRY_CODES.filter((c) => !knownAc.includes(c) && !ac.includes(c));
  return { currency: ok("currency", CURRENCIES), impact: ok("impact", IMPACTS),
           type: TYPES.filter((t) => type.includes(t) || added.includes(t)), country: ok("country", EUR_COUNTRIES),
           auction_country: AUCTION_COUNTRY_CODES.filter((c) => ac.includes(c) || acAdded.includes(c)) };
}

// What is saved in the browser: the filters plus the type list they were chosen from.
export function toStored(f) {
  return { ...f, known_types: [...TYPES], known_auction_countries: [...AUCTION_COUNTRY_CODES] };
}

export function passes(ev, f) {
  // Decision 96: an auction passes by its type and its country (not by currency or impact, which it has not).
  if (ev.kind === "auction") return f.type.includes("auction") && (f.auction_country || []).includes(ev.country);
  // A currency outside the known list is shown only when it is ticked, which cannot happen: such events are hidden.
  if (!f.currency.includes(ev.currency)) return false;
  if (!f.impact.includes(ev.impact)) return false;
  if (!f.type.includes(ev.type)) return false;
  if (ev.currency === "EUR" && !f.country.includes(ev.country_from_title || "")) return false;
  return true;
}

export function byTime(a, b) {
  return a.time_utc < b.time_utc ? -1 : a.time_utc > b.time_utc ? 1 : a.currency.localeCompare(b.currency) || a.title.localeCompare(b.title);
}

export function byImpactThenTime(a, b) {
  const r = (IMPACT_RANK[a.impact] ?? 9) - (IMPACT_RANK[b.impact] ?? 9);
  return r || byTime(a, b);
}

// Events of one New York date, High impact first.
export function dayList(events, dateNy, f) {
  return events.filter((e) => e.date_ny === dateNy && passes(e, f)).sort(byImpactThenTime);
}

// The week grouped by New York date, in time order: [[date, events], ...] for the seven days Sunday to Saturday.
export function weekGroups(events, weekStart, f) {
  const out = [];
  const start = new Date(weekStart + "T12:00:00Z");
  for (let i = 0; i < 7; i++) {
    const d = new Date(start.getTime() + i * 86400000).toISOString().slice(0, 10);
    out.push([d, events.filter((e) => e.date_ny === d && passes(e, f)).sort(byTime)]);
  }
  return out;
}

// The Sunday starting the week that holds an ISO date.
export function weekOf(iso) {
  const d = new Date(iso + "T12:00:00Z");
  return new Date(d.getTime() - d.getUTCDay() * 86400000).toISOString().slice(0, 10);
}

// Decision 107(1), V1: the /calendar week control is the /curves date control (‹, a date input, ›). Any date shows the
// week (Sunday to Saturday) that holds it; a date outside the stored weeks shows the nearest stored week, with a note;
// ‹ and › step one week and are greyed beyond the first and last stored weeks.
export function weekForDate(iso, weeks) {
  const want = weekOf(iso);
  const stored = [...(weeks || [])].sort();
  if (!stored.length) return { week: want, note: "No weeks stored yet." };
  const first = stored[0], last = stored[stored.length - 1];
  const range = `stored weeks ${first} to ${last}`;
  if (want < first) return { week: first, note: `${iso} is before the ${range}: showing the earliest stored week.` };
  if (want > last) return { week: last, note: `${iso} is after the ${range}: showing the latest stored week.` };
  return { week: want, note: "" };
}

export function stepWeek(week, dir, weeks) {
  const d = new Date(week + "T12:00:00Z");
  const next = new Date(d.getTime() + dir * 7 * 86400000).toISOString().slice(0, 10);
  return weekForDate(next, weeks).week;
}

export function weekNav(week, weeks) {
  const stored = [...(weeks || [])].sort();
  if (!stored.length) return { prev: false, next: false };
  return { prev: week > stored[0], next: week < stored[stored.length - 1] };
}

// ---- Decision 110: Forex Factory actuals (B1-B3) ----------------------------------------------------------------------

/** The better/worse code as published: 1 better (house green), 2 worse (house red), 0 or none neither. */
export function bwClass(code) {
  return code === 1 ? "bw-better" : code === 2 ? "bw-worse" : "";
}

/** The official cross-check mark after the actual: text, class and hover title (basis, official value, source). */
export function crossMark(cc) {
  if (!cc) return null;
  const head = cc.mark === "pending" ? "Official value pending" : cc.mark === "✓" ? "Equals the official value" : "Differs from the official value";
  const parts = [`${head} (${cc.basis}, ${cc.period})`];
  if (cc.official_text) parts.push(`MacroLab: ${cc.official_text}${cc.source_label ? ` (${cc.source_label})` : ""}`);
  if (cc.note) parts.push(cc.note);
  const rc = cc.revision_check;
  if (rc) parts.push(`Revised previous ${rc.mark} (${rc.period}${rc.official_text ? `: MacroLab ${rc.official_text}, ${rc.basis}` : ", pending"})`);
  return { text: cc.mark === "pending" ? "pending" : cc.mark,
           cls: cc.mark === "✓" ? "xc-ok" : cc.mark === "≠" ? "xc-diff" : "xc-pending", title: parts.join(" · ") };
}

/** 140(6): a revised previous on two lines inside its fixed 8.5em cell: the old value and "→" on the first, the new
 *  value on the second; null when there is no revision. */
export function previousLines(e) {
  const rev = e.actual && e.actual.revision && e.actual.revision.text;
  return rev ? [`${e.previous_text || "—"} →`, rev] : null;
}

/** Previous as published, with the page's revision: "1.8% → 1.9%" (decision 110(2)). */
export function previousText(e) {
  const rev = e.actual && e.actual.revision && e.actual.revision.text;
  const prev = e.previous_text || "—";
  return rev ? `${prev} → ${rev}` : prev;
}

/** What a row shows from the live data; a changed signature is redrawn in place (B3). */
export function rowSig(e) {
  const a = e.actual || {};
  return JSON.stringify([e.impact, e.forecast_text, e.previous_text, a.text, a.better_worse, a.revision && a.revision.text,
    a.surprise && a.surprise.text, e.cross_check && e.cross_check.mark, e.macrolab && e.macrolab.status]);
}

/** B3: poll the week every 3 s only while a watched release time is within the next 6 minutes (or being read). */
export const POLL_WINDOW_S = 360;
export function shouldPoll(watch) {
  return !!(watch && Array.isArray(watch.active) && watch.active.some((a) => a.seconds_to_release <= POLL_WINDOW_S));
}
