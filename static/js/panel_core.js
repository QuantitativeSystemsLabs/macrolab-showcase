// Decision 91(6), L2-8 step 9: the side panel's pure builders (Node-tested). The readings take the same macro-panel
// answers the page already shows (GET /api/curves/macro/<country>?date=<page date>), so the numbers are identical: the
// value as known on the page date, its reference period and decision 43's stale mark; the events come from the
// release calendar, counted from today (New York), not from the page date.

export const PANEL_COUNTRIES = [
  { code: "us", name: "United States", policy: "us" }, { code: "uk", name: "United Kingdom", policy: "uk" },
  { code: "de", name: "Germany", policy: "de" }, { code: "fr", name: "France", policy: "de" },
  { code: "it", name: "Italy", policy: "de" }, { code: "jp", name: "Japan", policy: "jp" },
  { code: "ea", name: "Euro area", policy: "de" },
];
// The policy answer is per central bank: Germany's address serves the ECB for France, Italy and the euro area.
export const POLICY_PATHS = [...new Set(PANEL_COUNTRIES.map((c) => c.policy))];
export const READING_KEYS = [["cpi", "CPI y/y"], ["core_cpi", "Core CPI y/y"], ["unemployment", "Unemployment"], ["gdp", "Real GDP"]];
export const PANEL_EVENT_CAP = 8;

/** The next high-impact events from `nowUtc` on, in time order, at most `cap`, grouped by New York day. */
export function upcomingEvents(events, nowUtc, cap = PANEL_EVENT_CAP) {
  const now = typeof nowUtc === "number" ? nowUtc : Date.parse(nowUtc);
  const next = events.filter((e) => e.impact === "High" && Date.parse(e.time_utc) >= now)
    .sort((a, b) => (a.time_utc < b.time_utc ? -1 : a.time_utc > b.time_utc ? 1 : 0)).slice(0, cap);
  const groups = [];
  for (const e of next) {
    let g = groups[groups.length - 1];
    if (!g || g.date !== e.date_ny) { g = { date: e.date_ny, events: [] }; groups.push(g); }
    g.events.push({ time: e.time_ny, currency: e.currency, country: e.country_from_title || "", title: e.title, uid: e.uid });
  }
  return groups;
}

/** The Sunday (New York week) that holds an ISO date, as the calendar stores weeks. */
export function weekStart(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  const t = new Date(Date.UTC(y, m - 1, d));
  t.setUTCDate(t.getUTCDate() - t.getUTCDay());
  return t.toISOString().slice(0, 10);
}

/**
 * One reading from a macro-panel row, as known on the page date (the macro panel's own rule):
 * - an as-known value: that value and its reference period, stale when the panel marks it stale (decision 43);
 * - a row moved to the expected period because the as-known value is stale (decision 57(1)): the stale as-known value,
 *   marked stale;
 * - no as-known value: the revised value, marked "revised only".
 */
export function readingFromRow(r) {
  if (!r) return null;
  const a = r.as_known;
  if (a) {
    const stale = Boolean(a.stale) || Boolean(r.overlay_stale && r.overlay_stale.as_known);
    return { value: a.value, period: a.reference_period, stale, note: stale ? `stale, last ${a.reference_period}` : "", basis: "as known" };
  }
  if (r.stale_as_known) {
    const s = r.stale_as_known;
    return { value: s.value, period: s.reference_period, stale: true, note: `stale, last ${s.reference_period}`, basis: "as known" };
  }
  if (r.revised && r.revised.value !== null && r.revised.value !== undefined) {
    return { value: r.revised.value, period: r.reference_period, stale: false, note: "revised only", basis: "revised" };
  }
  return { value: null, period: r.reference_period, stale: false, note: (r.status || "").split(":")[0], basis: "none" };
}

/** The panel rows for one country: CPI, core CPI (where stored), unemployment, real GDP, then the policy rate. */
export function readingRows(panel, policy) {
  const rows = [];
  for (const [key, label] of READING_KEYS) {
    const r = panel && panel.rows ? panel.rows.find((x) => x.key === key) : null;
    if (!r) continue;                                     // e.g. Japan has no core CPI stored
    const rd = readingFromRow(r);
    // A HICP row whose as-known value is the OECD's national CPI (decision 58(1)) is labelled for what it is.
    const measure = r.as_known && r.as_known.measure;
    const label = key === "cpi" && measure && measure !== "HICP" && /HICP/.test(r.name || "") ? "CPI y/y (national)" : labelFor(key, r.name);
    rows.push({ key, label, ...rd, ...(label !== labelFor(key, r.name) ? { title: `${measure}; the revised value is HICP` } : {}) });
  }
  if (policy) {
    const value = policy.kind === "range" ? [policy.lower, policy.upper] : policy.value;
    // Decision 92(3): the euro-area blocks (Germany, France, Italy, the euro area) name the ECB rate they show.
    const label = policy.bank === "ecb" ? "ECB deposit rate" : "Policy rate";
    rows.push({ key: "policy", label, value, period: policy.changed_on ? `since ${policy.changed_on}` : policy.as_of,
      stale: false, note: "", basis: "in force", title: policy.overlay_label });
  }
  return rows;
}

function labelFor(key, name) {
  // The euro-area countries' rows are HICP: the label says so, as the macro panel does.
  if (key === "cpi") return /HICP/.test(name || "") ? "HICP y/y" : "CPI y/y";
  if (key === "core_cpi") return /HICP/.test(name || "") ? "Core HICP y/y" : "Core CPI y/y";
  if (key === "gdp") return "Real GDP (SAAR)";
  return "Unemployment";
}

/** The number as the macro panel prints it (2 decimals, a true minus); a range as "3.75–4.00". */
export function fmtReading(v) {
  const one = (x) => (x < 0 ? "−" : "") + Math.abs(x).toFixed(2);
  if (v === null || v === undefined) return "—";
  return Array.isArray(v) ? `${one(v[0])}–${one(v[1])}` : one(v);
}
