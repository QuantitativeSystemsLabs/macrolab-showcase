// Lab 2 — Yield Curves & Spreads, milestone L2-2: comparison chart on one basis (zero-coupon, annual
// compounding), conversion sizes, basis and conventions, daily spreads and the monthly ECB spreads.
// Every number comes from /api/curves/compare and /api/curves/spreads[...]; nothing is converted here.
// Charts use the shared behaviour in charts.js (monotone curves, snapping hover card).

import { fmtSigned } from "./format.js";
import { disclosure } from "./disclosure.js";
import { track } from "./scroll_core.js";
import { escapeHtml } from "./format.js";
import { curveChart, timeChart } from "./charts.js";
import { tenorLabel, groupConversionRows, MAX_CMP_PINS, cmpMarker, cmpPinLegend, addSlotPin, removePin, mapLimit, markerSvg, dateTagger, CURVE_STYLE, strokeCss } from "./chart_core.js";
import { urlState, provide, syncUrl } from "./url_state.js";
import { controlsHtml, sizeAttrs, yBounds, registerChart, xScaleOf } from "./chart_controls.js";

const $ = (id) => document.getElementById(id);
const MINUS = "−";
const COLORS = { us: "var(--cv-us)", de: "var(--cv-de)", uk: "var(--cv-uk)", jp: "var(--cv-jp)", fr: "var(--cv-fr)", ea: "var(--cv-ea)" };
const SHORT = { us: "US", de: "DE", uk: "UK", jp: "JP", fr: "FR", ea: "EA" };
const PAIR_NAMES = { "us-de": "US − DE", "us-uk": "US − UK", "us-jp": "US − JP", "de-uk": "DE − UK",
  "fr-de": "FR − DE", "it-de": "IT − DE", "ea-aaa": "Euro area all − AAA" };
// Item 16b (brief C2): the euro area's all-governments minus AAA spread, one card with its own maturity buttons
export const EA_TENORS = [2, 5, 10, 30];
export const EA_NOTE = "A measure of the euro area's sovereign risk premium: the extra yield of the whole government bond market over its AAA-rated part; the AAA set changes with ratings.";
export const EA_METHOD = "Both curves converted to annual compounding, then differenced.";
// Decision 101(9): FR − DE daily at 2, 5 and 10 years (30 behind the toggle), where France is stored
const DEFAULT_SET = [["us-de", 2], ["us-de", 10], ["us-uk", 2], ["us-uk", 10], ["us-jp", 10], ["de-uk", 10],
  ["fr-de", 2], ["fr-de", 5], ["fr-de", 10]];
const THIRTY_SET = [["us-de", 30], ["us-uk", 30], ["us-jp", 30], ["de-uk", 30], ["fr-de", 30]];
const RANGES = { "1M": { months: 1 }, "3M": { months: 3 }, "1Y": { months: 12 }, "5Y": { months: 60 }, Max: null };
const MONTHLY_RANGES = { "1Y": { months: 12 }, "5Y": { months: 60 }, Max: null };

const state = { range: "1Y", monthlyRange: "5Y", show30: false, daily: {}, monthly: {}, compare: null, day: null,
  pins: [], pinData: {}, eaTenor: 10 };
let cmpPinRequests = 0;            // comparison pin requests sent (read by the browser check)
if (typeof window !== "undefined") window.__macrolabCmpPinRequests = () => cmpPinRequests;
const CMP_FETCH_LIMIT = 4;
const COUNTRY_ORDER = ["us", "de", "uk", "jp", "fr", "ea"];
// Decision 102(2): the FR-DE daily cards say on the card itself what the two sides are
export const FR_DE_NOTE = "France: 11:00 Paris fixing, par-treated (approximate); Germany: Bundesbank end of day.";

async function getJson(path) {
  const r = await fetch(path);
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail || detail; } catch { /* keep statusText */ }
    throw new Error(`${r.status}: ${detail}`);
  }
  return r.json();
}

const signedBp = (v, digits = 1) => fmtSigned(v, digits, "bp");   // decision 85(3)
const pct3 = (v) => (v === null || v === undefined) ? "—" : `${v.toFixed(3)}%`;

function startIso(lastIso, shift) {
  if (!shift) return null;
  const [y, m, d] = lastIso.split("-").map(Number);
  const t = new Date(Date.UTC(y, m - 1, d || 1));
  t.setUTCMonth(t.getUTCMonth() - shift.months);
  return t.toISOString().slice(0, lastIso.length === 7 ? 7 : 10);
}

// ---------------------------------------------------------------------------
// Comparison chart
// ---------------------------------------------------------------------------

function statusBadge(status) {
  return `<span class="badge badge-${escapeHtml(status)}">${escapeHtml(status)}</span>`;
}

function renderCompare(data) {
  const ok = data.countries.filter((c) => !c.error);
  const pinned = [...state.pins].sort((a, b) => (a.date < b.date ? -1 : 1))
    .map((p) => ({ date: p.date, slot: p.slot, data: state.pinData[p.date] })).filter((x) => x.data);
  const flagged = ok.filter((c) => c.differs_from_chosen);
  const legend = ok.map((c) => `<span class="cmp-key"><span class="swatch" style="background:${COLORS[c.country]}"></span>${escapeHtml(c.name)} · ${escapeHtml(c.date)}${c.differs_from_chosen ? ' <span class="cv-moved">(nearest earlier date)</span>' : ""}</span>`).join("")
    + pinLegendHtml(pinned);
  // Decision 107(6), V6: grouped by maturity, each group by converted yield (highest first), a rule between groups
  const rows = groupConversionRows(data.conversion_table).map((r) => `<tr${r.first ? ' class="grp-first"' : ""}><td>${escapeHtml(SHORT[r.country])}</td><td>${r.tenor}y</td>
      <td class="num">${pct3(r.native)}</td><td class="num">${pct3(r.converted)}</td><td class="num">${signedBp(r.diff_bp, 1)}</td></tr>`).join("");
  const basis = ok.map((c) => {
    const m = c.methodology;
    const urls = [].concat(m.source_url || []).map((u) => `<span class="url">${escapeHtml(u)}</span>`).join(" · ");
    const gaps = c.pchip_linear_gaps_bp && c.pchip_linear_gaps_bp.tenors ? `<p class="caption">PCHIP − linear interpolation check (bp, latest ${escapeHtml(c.pchip_linear_gaps_bp.latest_date)} / largest over the year from ${escapeHtml(c.pchip_linear_gaps_bp.year_from)}): ${
      Object.entries(c.pchip_linear_gaps_bp.tenors).map(([t, g]) => `${t}y ${signedBp(g.latest_bp, 2)} / ${g.max_abs_last_year_bp === null ? "—" : g.max_abs_last_year_bp.toFixed(2) + " bp"}`).join(" · ")}${m.skipped_dates !== undefined ? ` · dates skipped (fewer than 6 tenors): ${m.skipped_dates}` : ""}</p>` : "";
    return `<div class="basis-row">
        <h4><span class="swatch" style="background:${COLORS[c.country]}"></span>${escapeHtml(c.name)} ${statusBadge(m.status)}</h4>
        <p><b>Native:</b> ${escapeHtml(m.native)}. <b>Label:</b> ${escapeHtml(m.label)}.</p>
        <p class="quote">${m.quote_is_paraphrase ? escapeHtml(m.quote) : `“${escapeHtml(m.quote)}”`}</p>
        <p><b>Conversion:</b> ${escapeHtml(m.conversion)}</p>
        ${m.note ? `<p><b>Note:</b> ${escapeHtml(m.note)}</p>` : ""}
        <p class="caption">${urls}</p>${gaps}
      </div>`;
  }).join("");
  const dateLine = data.date_basis === "chosen date"
    ? `Comparison date: <b>${escapeHtml(data.date)}</b> (chosen above).${flagged.length ? ` ${flagged.map((c) => SHORT[c.country]).join(", ")} use${flagged.length === 1 ? "s" : ""} the nearest earlier date (flagged).` : ""}`
    : `Comparison date: <b>${escapeHtml(data.date)}</b>, the latest date all ${ok.length} curves publish, so every curve is from the same day. Choosing a date above moves the comparison to it.`;
  $("cmp-body").innerHTML = `
    <p class="cmp-date">${dateLine}</p>
    <div class="cmp-legend">${legend}</div>
    <div class="ch-ctl-row">${controlsHtml("cmp", "wide", { y: true, x: true })}</div>
    <div class="chart-wrap cmp-wrap" id="cmp-chart" ${sizeAttrs("cmp", "wide")}></div>
    <p class="caption">Hover or tap: every country at that maturity (whole years; below 1 year the curves' own points), highest yield first, converted value (zero-coupon, annual compounding) and the native published value in grey. A value at a maturity the country does not publish (bootstrapped grid points included) is marked "interp."; between its own points it is read from the drawn curve; "—" only outside its maturity range. Markers are at published tenors only.</p>
    <h3 class="cv-sub">Conversion sizes, comparison date</h3>
    <table class="cmp-table"><thead><tr><th>Country</th><th>Maturity</th><th>Native</th><th>Converted</th><th>Difference</th></tr></thead><tbody>${rows}</tbody></table>
    ${disclosure("cmp-basis", "Methodology", `<p class="caption">Native: as each source publishes (US and Japan par or yield to maturity, UK continuously compounded zero, Germany zero). Converted: zero-coupon, annual compounding. Germany is unchanged by construction.</p>
    <h3 class="cv-sub">Basis and conventions</h3>
    <div class="basis">${basis}</div>`)}`;
  const series = ok.map((c) => ({
    label: `${SHORT[c.country]}${c.differs_from_chosen ? ` (${c.date})` : ""}`,
    color: COLORS[c.country], kind: "compare", digits: 3,
    points: c.points.map((p) => ({ years: p.years, value: p.value, native: p.native, published: p.native !== null })),
  }));
  // Decision 93(1)-(2): a pinned date's curves are solid in the country colours; the date shows as a marker shape on
  // every point and as an end label.
  const tagOf = dateTagger([data.date, ...pinned.map((p) => p.date)]);
  for (const p of pinned) {
    for (const c of p.data.countries.filter((x) => !x.error)) {
      series.push({
        label: `${SHORT[c.country]} · ${p.date}${c.date !== p.date ? ` (${c.date})` : ""}`,
        hoverLabel: `${SHORT[c.country]} · ${p.date}${c.date !== p.date ? ` (${c.date})` : ""}`, pinDate: p.date, country: c.country,
        color: COLORS[c.country], kind: "pin", marker: cmpMarker(p.slot), digits: 3,
        end: { text: tagOf(p.date), short: tagOf(p.date), priority: 3 },
        points: c.points.map((q) => ({ years: q.years, value: q.value, native: q.native, published: false, marked: q.native !== null && q.native !== undefined })),
      });
    }
  }
  curveChart($("cmp-chart"), series, { width: 1000, height: 400, nativeDigits: 3, compareHover: true, ariaLabel: "Zero-coupon curves, annual compounding",
    xLabel: "maturity · yield in % (zero-coupon, annual compounding)", title: (yrs) => `${tenorLabel(yrs)} · ${data.date}`,
    yBounds: yBounds("cmp"), xScale: xScaleOf("cmp") });               // decision 137
  registerChart("cmp", () => renderCompare(state.compare));
}

// ---------------------------------------------------------------------------
// Small multiples (daily and monthly spreads)
// ---------------------------------------------------------------------------

function sliceRange(dates, values, shift) {
  if (!dates.length) return { dates, values };
  const from = startIso(dates[dates.length - 1], shift);
  if (!from) return { dates, values };
  const i = dates.findIndex((d) => d >= from);
  return { dates: dates.slice(i), values: values.slice(i) };
}

function multipleCard(key, title, series, shift, extra, prefix = "spr") {
  const ck = `${prefix}-${key}`;
  const { dates, values } = sliceRange(series.dates || series.months, series.values, shift);
  if (!values.length) return { html: `<article class="spread-card"><h4>${escapeHtml(title)}</h4><p class="caption">No data in this range.</p></article>` };
  const last = values[values.length - 1];
  const change = last - values[0];
  return {
    key, ck, dates, values, title,
    html: `<article class="spread-card" ${sizeAttrs(ck, "tile")}>
      <h4>${escapeHtml(title)}</h4>
      <div class="ch-ctl-row">${controlsHtml(ck, "tile", { y: true })}</div>
      <p class="spread-latest"><b>${signedBp(last)}</b> <span class="muted">on ${escapeHtml(dates[dates.length - 1])} · change over range ${signedBp(change)}</span></p>
      <div class="chart-wrap" data-spark="${key}"></div>
      <p class="caption">${extra}</p>
    </article>`,
  };
}

function drawCards(container, cards, monthly) {
  container.innerHTML = cards.map((c) => c.html).join("");
  for (const c of cards) {
    if (!c.dates) continue;
    const dates = monthly ? c.dates.map((m) => `${m}-01`) : c.dates;
    timeChart(container.querySelector(`[data-spark="${c.key}"]`), dates, c.values,
      { width: 340, height: 150, compact: true, unit: " bp", digits: 1, zero: true, label: c.title,
        gapDays: monthly ? 62 : 31, dateLabel: monthly ? (d) => d.slice(0, 7) : null, ariaLabel: `${c.title} spread over time`,
        yBounds: yBounds(c.ck) });
    registerChart(c.ck, () => (monthly ? renderMonthly() : renderDaily()));
  }
}

function rangeButtons(ranges, current, attr) {
  return Object.keys(ranges).map((k) => `<button type="button" ${attr}="${k}" aria-pressed="${k === current}">${k}</button>`).join("");
}

async function renderDaily() {
  const set = DEFAULT_SET.concat(state.show30 ? THIRTY_SET : []);
  await Promise.all(set.map(async ([pair, tenor]) => {
    const key = `${pair}-${tenor}`;
    if (!state.daily[key]) {
      try { state.daily[key] = await getJson(`/api/curves/spreads?pair=${pair}&tenor=${tenor}`); }
      catch (err) { state.daily[key] = { error: err.message }; }
    }
  }));
  $("spr-range").innerHTML = rangeButtons(RANGES, state.range, "data-range");
  const cards = set.map(([pair, tenor]) => {
    const key = `${pair}-${tenor}`;
    const s = state.daily[key];
    const title = `${PAIR_NAMES[pair]} ${tenor}y`;
    if (s.error) return { html: `<article class="spread-card"><h4>${escapeHtml(title)}</h4><p class="error">${escapeHtml(s.error)}</p></article>` };
    const dropped = Object.entries(s.dropped).map(([k, v]) => `${v} ${k.replace("_only", "").toUpperCase()}-only dates`).join(", ");
    const frDe = pair === "fr-de" ? ` ${escapeHtml(FR_DE_NOTE)}` : "";
    return multipleCard(key, title, s, RANGES[state.range], `Zero-coupon, annual compounding. Dates both publish; dropped (full history): ${escapeHtml(dropped)}.${frDe}`);
  });
  const ea = await eaCard();
  if (ea) cards.push(ea);
  drawCards($("spr-grid"), cards, false);
}

/** Item 16b (brief C2): the "all minus AAA" card; nothing where the euro-area curves are not stored. */
async function eaCard() {
  const key = `ea-aaa-${state.eaTenor}`;
  if (!state.daily[key]) {
    try { state.daily[key] = await getJson(`/api/curves/spreads?pair=ea-aaa&tenor=${state.eaTenor}`); }
    catch (err) { state.daily[key] = { error: err.message }; }
  }
  const s = state.daily[key];
  if (s.error && s.error.startsWith("404")) return null;
  const title = `${PAIR_NAMES["ea-aaa"]} ${state.eaTenor}y`;
  if (s.error) return { html: `<article class="spread-card"><h4>${escapeHtml(title)}</h4><p class="error">${escapeHtml(s.error)}</p></article>` };
  const buttons = EA_TENORS.map((t) => `<button type="button" data-ea-tenor="${t}" aria-pressed="${t === state.eaTenor}">${t}y</button>`).join("");
  // Decision 107 (V7): the size (and y-bounds) key is the card's, not the tenor's, so S/M/L survives a tenor switch
  const card = multipleCard("ea-aaa", title, s, RANGES[state.range],
    `${escapeHtml(EA_METHOD)} ECB spot rates (Svensson; end-of-day prices). ${escapeHtml(EA_NOTE)} Source: ECB.`);
  if (card.html) card.html = card.html.replace("<h4>", `<div class="cv-range ea-tenors" role="group" aria-label="Maturity">${buttons}</div><h4>`);
  return card;
}

async function renderMonthly() {
  await Promise.all(["fr-de", "it-de"].map(async (pair) => {
    if (!state.monthly[pair]) {
      try { state.monthly[pair] = await getJson(`/api/curves/spreads/monthly?pair=${pair}`); }
      catch (err) { state.monthly[pair] = { error: err.message }; }
    }
  }));
  $("mon-range").innerHTML = rangeButtons(MONTHLY_RANGES, state.monthlyRange, "data-mrange");
  const cards = ["fr-de", "it-de"].map((pair) => {
    const s = state.monthly[pair];
    const title = `${PAIR_NAMES[pair]} 10y, monthly`;
    if (s.error) return { html: `<article class="spread-card"><h4>${escapeHtml(title)}</h4><p class="error">${escapeHtml(s.error)}</p></article>` };
    return multipleCard(`m-${pair}`, title, s, MONTHLY_RANGES[state.monthlyRange], "As published, not converted. Source: ECB.");
  });
  drawCards($("mon-grid"), cards, true);
}

const shapeKey = (shape, color = "var(--ink)") => `<svg class="pin-dash" width="22" height="10" aria-hidden="true"><line x1="0" y1="5" x2="22" y2="5" style="${strokeCss(CURVE_STYLE.curve, color)}"/>${markerSvg(shape, 11, 5, 3, color, "pin-shape")}</svg>`;

/** Decision 86(3), 93(1): one legend entry per (country, pinned date), grouped by date, in the country colour with the date's marker shape. */
function pinLegendHtml(pinned) {
  const drawn = new Set(pinned.flatMap((p) => p.data.countries.filter((c) => !c.error).map((c) => `${p.date}|${c.country}`)));
  const countries = COUNTRY_ORDER.map((c) => ({ country: c, short: SHORT[c], color: COLORS[c] }));
  const entries = cmpPinLegend(countries, pinned, (d, c) => drawn.has(`${d}|${c}`));
  const byDate = {};
  for (const e of entries) (byDate[e.date] ||= []).push(e);
  return Object.entries(byDate).map(([d, es]) => `<span class="cmp-pin-group" data-pin-date="${escapeHtml(d)}">${es.map((e) =>
    `<span class="cmp-key">${shapeKey(e.marker, e.color)}${escapeHtml(e.label)}</span>`).join("")}</span>`).join("");
}

function renderCmpPins() {
  $("cmp-pins").innerHTML = [...state.pins].sort((a, b) => (a.date < b.date ? -1 : 1)).map((p) =>
    `<span class="pin-chip">${shapeKey(cmpMarker(p.slot))}Pinned ${escapeHtml(p.date)}<button type="button" data-cmp-unpin="${escapeHtml(p.date)}" aria-label="Remove comparison pin ${escapeHtml(p.date)}">×</button></span>`).join("");
  const cur = state.compare ? state.compare.date : null;
  $("cmp-pin").disabled = state.pins.length >= MAX_CMP_PINS || !cur || state.pins.some((p) => p.date === cur);
  $("cmp-pin").title = state.pins.length >= MAX_CMP_PINS ? `Up to ${MAX_CMP_PINS} comparison pins; remove one first`
    : `Keep this date's comparison curves as references (up to ${MAX_CMP_PINS}, each with its own marker shape)`;
  const note = $("cmp-pin-note");
  if (note) note.textContent = `Up to ${MAX_CMP_PINS} pinned dates; each draws every country on that date (nearest earlier date per country) in the same colours, one marker shape per date (circles: the chart's own date).`;
}

/** Fetch only the comparison pins not yet cached, at most CMP_FETCH_LIMIT at a time; never refetched on re-render. */
async function loadPinData() {
  const missing = state.pins.map((p) => p.date).filter((d) => !(d in state.pinData));
  await mapLimit(missing, CMP_FETCH_LIMIT, async (d) => {
    cmpPinRequests += 1;
    state.pinData[d] = await getJson(`/api/curves/compare?date=${d}`).catch(() => null);
  });
}

/** Comparison on a chosen date (null: the latest date every compared country publishes). */
export async function renderCompareFor(day) {
  try {
    state.day = day;
    state.compare = await getJson(`/api/curves/compare${day ? `?date=${day}` : ""}`);
    await loadPinData();
    renderCmpPins();
    renderCompare(state.compare);
  } catch (err) {
    $("cmp-body").innerHTML = `<p class="error">${escapeHtml(err.message)}</p>`;
  }
}

export function initCompare(day = null) {
  // Decision 89(4): comparison pins from the address, in the order given (slots as when pinning by hand).
  for (const d of urlState.cmp || []) {
    const r = addSlotPin(state.pins, d, MAX_CMP_PINS);
    if (r.added) state.pins = r.pins;
  }
  provide("cmp", () => state.pins);
  track(renderCompareFor(day));
  $("cmp-pin").addEventListener("click", async () => {
    const r = addSlotPin(state.pins, state.compare.date, MAX_CMP_PINS);
    if (!r.added) return;
    state.pins = r.pins;
    syncUrl();
    await loadPinData();
    renderCmpPins();
    renderCompare(state.compare);
  });
  $("cmp-pins").addEventListener("click", (e) => {
    const b = e.target.closest("[data-cmp-unpin]");
    if (!b) return;
    state.pins = removePin(state.pins, b.dataset.cmpUnpin);   // the others keep their dashes
    syncUrl();
    renderCmpPins();
    renderCompare(state.compare);
  });
  track(renderDaily());
  track(renderMonthly());
  $("spr-range").addEventListener("click", (e) => {
    const b = e.target.closest("[data-range]");
    if (!b) return;
    state.range = b.dataset.range;
    renderDaily();
  });
  $("spr-30").addEventListener("change", (e) => { state.show30 = e.target.checked; renderDaily(); });
  $("spr-grid").addEventListener("click", (e) => {
    const b = e.target.closest("[data-ea-tenor]");
    if (!b) return;
    state.eaTenor = Number(b.dataset.eaTenor);
    renderDaily();
  });
  $("mon-range").addEventListener("click", (e) => {
    const b = e.target.closest("[data-mrange]");
    if (!b) return;
    state.monthlyRange = b.dataset.mrange;
    renderMonthly();
  });
}
