// Release-calendar strip under the /curves header (decisions 61, 62(3)): today's High-impact events (New York) in time
// order, past ones muted with MacroLab's actual where mapped, then tomorrow's, in the calendar's saved currencies (else
// USD, EUR, GBP, JPY), at most 6, each linking to /calendar.
// Stored data only (GET /api/calendar/strip); nothing is shown when no calendar is stored.

import { sanitizeFilters, bwClass } from "./calendar_core.js";

const KEY = "macrolab.calendar.filters";
const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

export function savedCurrencies() {
  try { return sanitizeFilters(JSON.parse(localStorage.getItem(KEY) || "null")).currency; }
  catch { return sanitizeFilters(null).currency; }
}

function el(tag, attrs = {}, text = "") {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (text) n.textContent = text;
  return n;
}

/** Fill the strip element from the API answer (exported for the page test). */
export function renderStrip(node, j) {
  node.replaceChildren();
  if (!j || !j.fetched) { node.hidden = true; return; }
  node.hidden = false;
  if (!j.events.length) {
    node.append(el("span", { class: "none" }, "No high-impact events today or tomorrow"), " ",
      el("a", { href: "/calendar" }, "→ Calendar"));
    return;
  }
  node.append(el("span", { class: "lbl" }, "High-impact today and tomorrow:"));
  j.events.forEach((e, i) => {
    if (i) node.append(el("span", { class: "sep" }, "·"));
    const [y, m, d] = e.date_ny.split("-").map(Number);
    const wd = DAYS[new Date(Date.UTC(y, m - 1, d)).getUTCDay()];
    // Decision 110 B5: Forex Factory's actual (better/worse colour) and the surprise; MacroLab's value on the hover.
    const tip = `${e.title} (${e.currency}), ${e.date_ny} ${e.time_ny} ${e.tz_ny} New York` +
      (e.actual_text ? `; actual ${e.actual_text} (Forex Factory)` : "") +
      (e.surprise_text ? `; surprise ${e.surprise_text} against forecast ${e.forecast_text}` : "") +
      (e.official_text ? `; MacroLab ${e.official_text}: ${e.official_source}` : "");
    const a = el("a", { href: "/calendar", title: tip, class: e.past ? "past" : "" });
    a.append(el("span", { class: "t" }, `${wd} ${e.time_ny}`), ` ${e.currency} ${e.title}`);
    if (e.actual_text) {
      a.append(el("span", { class: `act ${bwClass(e.better_worse)}`.trim(), "data-bw": String(e.better_worse ?? "") }, ` ${e.actual_text}`));
      if (e.surprise_text) a.append(el("span", { class: "sur" }, ` (${e.surprise_text})`));
    }
    node.append(a);
  });
  node.append(" ", el("a", { href: "/calendar" }, "→ Calendar"));
}

export async function initStrip() {
  const node = document.getElementById("cv-strip");
  if (!node) return;
  try {
    const q = savedCurrencies().map((c) => `currency=${encodeURIComponent(c)}`).join("&");
    const r = await fetch(`/api/calendar/strip?${q}`);
    renderStrip(node, r.ok ? await r.json() : null);
  } catch { node.hidden = true; }
}
