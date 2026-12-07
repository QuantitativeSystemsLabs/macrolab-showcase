// Lab 2, milestones L2-4 and L2-5: macro panels (revised and as-known) following the page date — the US from BLS and
// BEA (as-known: ALFRED vintages), the UK, Germany, France, Italy, Japan and the euro area from the OECD — and the CPI value each country
// chart's optional "CPI" overlay draws. Every number comes from /api/curves/macro/<country>.

import { fmtSigned } from "./format.js";
import { escapeHtml } from "./format.js";

const $ = (id) => document.getElementById(id);
const MINUS = "−";
export const MACRO_COUNTRIES = ["us", "uk", "de", "fr", "it", "jp", "ea"];
const data = {}; // country -> last panel

async function getJson(path) {
  const r = await fetch(path);
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail || detail; } catch { /* keep statusText */ }
    throw new Error(`${r.status}: ${detail}`);
  }
  return r.json();
}

const num = (v, d = 2) => (v === null || v === undefined ? "—" : (v < 0 ? MINUS : "") + Math.abs(v).toFixed(d));
const pp = (v) => fmtSigned(v, 2, "pp");   // decision 85(3)

function row(r) {
  const unit = r.unit.startsWith("%") ? "%" : "";
  const a = r.as_known;
  let ak;
  if (a) {
    const small = a.mom !== undefined && a.mom !== null ? ` <span class="small">m/m ${num(a.mom)}%</span>`
      : a.plain_qoq !== undefined && a.plain_qoq !== null ? ` <span class="small">q/q ${num(a.plain_qoq)}%</span>` : "";
    const when = a.label ? escapeHtml(a.label)
      : a.release_date ? `released ${escapeHtml(a.release_date)}${a.computed ? " · computed from GDPC1 vintage" : ""}`
      : `edition ${escapeHtml(a.edition_label)}${a.area && !["GBR", "DEU", "FRA", "ITA", "JPN"].includes(a.area) ? ` (${escapeHtml(a.area)})` : ""}, known from ${escapeHtml(a.known_from)}`;
    const stale = a.stale_note ? `<br><span class="small muted">${escapeHtml(a.stale_note)}</span>` : "";
    ak = `<b>${num(a.value)}${unit}</b>${small}<br><span class="small">${when}</span>${stale}`;
  } else if (r.stale_as_known) {          // decision 57(1): the row moved to the expected period
    ak = `<span class="small muted">${escapeHtml(r.status)}</span>`;
  } else {
    ak = `<span class="muted" title="${escapeHtml(r.status)}">${escapeHtml(r.status.split(":")[0])}</span>`;
  }
  const rvSmall = r.revised.mom !== undefined && r.revised.mom !== null ? ` <span class="small">m/m ${num(r.revised.mom)}%</span>`
    : r.revised.plain_qoq !== undefined && r.revised.plain_qoq !== null ? ` <span class="small">q/q ${num(r.revised.plain_qoq)}%</span>` : "";
  const rvSrc = r.revised.label ? `<br><span class="small muted">${escapeHtml(r.revised.label)}</span>`
    : r.revised.source && r.revised.source !== "KEI" ? `<br><span class="small">${escapeHtml(r.revised.source)}</span>` : "";
  const rv = r.revised.value === null
    ? (r.revised.status ? `<span class="muted">${escapeHtml(r.revised.status)}</span>` : "—")
    : `<b>${num(r.revised.value)}${unit}</b>${rvSmall}${rvSrc}`;
  const tip = `${r.definition}${r.series_ids ? ` Series: ${r.series_ids.join(", ")}.` : ""}${r.reference_rule ? ` ${r.reference_rule}.` : ""}${r.rounding_note ? ` Note: ${r.rounding_note}.` : ""}`;
  const foot = r.footnote ? `<br><span class="small">${escapeHtml(r.footnote)}</span>` : "";
  return `<tr title="${escapeHtml(tip)}"><th scope="row">${escapeHtml(r.name)}${foot}</th><td>${escapeHtml(r.reference_period)}${a ? "" : r.stale_as_known ? ' <span class="small muted">(as-known stale)</span>' : ' <span class="small muted">(revised only)</span>'}</td>
    <td class="num">${ak}</td><td class="num">${rv}</td><td class="num">${r.revision_note ? `<span class="small muted">${escapeHtml(r.revision_note)}</span>` : pp(r.revision_pp)}</td></tr>`;
}

function table(d) {
  return `<table class="cmp-table macro-table"><thead><tr><th>Indicator</th><th>Reference period</th><th>As known on ${escapeHtml(d.date)}</th><th>Revised (today)</th><th>Revision</th></tr></thead>
      <tbody>${d.rows.map(row).join("")}</tbody></table>`;
}

function method(m) {
  return `<details class="eras"><summary>How these are built</summary>
      <ul class="pol-summary">${Object.entries(m).map(([k, v]) => `<li><b>${escapeHtml(k.replace("_", "-"))}:</b> ${escapeHtml(v)}</li>`).join("")}</ul>
    </details>`;
}

/** Fetch every country's panel for the day (the CPI overlay needs them). */
/** Decision 91(6): the side panel reads the same panel answers the page shows (no second request). */
export function macroPanel(country) { return data[country]; }

export async function loadMacro(day) {
  await Promise.all(MACRO_COUNTRIES.map(async (c) => {
    try { data[c] = await getJson(`/api/curves/macro/${c}?date=${day}`); } catch (err) { data[c] = { error: err.message }; }
  }));
  return data;
}

/** The per-country panel placed under a country's curve chart (L2-5). */
export function countryMacroHtml(country) {
  const d = data[country];
  if (!d) return "";
  if (d.error) return `<p class="error">${escapeHtml(d.error)}</p>`;
  return `<details class="macro-panel" id="macro-panel-${escapeHtml(country)}"><summary>Macro on ${escapeHtml(d.date)} (${escapeHtml(d.name)})</summary>
      ${d.note ? `<p class="caption">${escapeHtml(d.note)}</p>` : ""}${table(d)}${method(d.methodology)}<p class="caption">${escapeHtml(d.credit)}. Hover a row for its definition.</p>
      ${country === "us" ? '<p class="cv-fresh" data-fresh="us_macro"></p>' : country === "uk" ? '<p class="cv-fresh" data-fresh="ons"></p>' : ["ea", "de", "fr", "it"].includes(country) ? '<p class="cv-fresh" data-fresh="eurostat"></p>' : ""}</details>`;
}

/** The headline CPI line for a country's curve overlay: as-known by default, revised on request (or when as-known is
 * not available, labelled so). Returns { value, label } or null. */
export function cpiLine(country, mode, d = data[country]) {
  // Decision 88(5): a pinned date passes its own panel (the same rule: as known on that date by default, else revised)
  if (!d || d.error) return null;
  const r = d.rows.find((x) => x.key === "cpi");
  if (!r) return null;
  // Decision 89(2): the server marks a stale line by decision 43's rule (overlay_stale); a stale line is not drawn.
  const os = r.overlay_stale || {};
  if (mode !== "revised" && r.as_known) {
    const when = r.as_known.label || (r.as_known.release_date ? `released ${r.as_known.release_date}` : `edition ${r.as_known.edition_label}`);
    return { value: r.as_known.value, label: `CPI y/y ${r.as_known.reference_period}, as known (${when})`,
      stale: Boolean(os.as_known), last: r.as_known.reference_period };
  }
  if (r.revised.value === null) return null;
  const why = mode !== "revised" && !r.as_known ? " (as-known unavailable: " + r.status.split(":")[0] + ")" : "";
  return { value: r.revised.value, label: `CPI y/y ${r.reference_period}, revised${why}`, stale: Boolean(os.revised),
    last: r.reference_period };
}
