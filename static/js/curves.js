// Lab 2 — Yield Curves & Spreads: the six native curve charts (L2-1), with the shared chart behaviour (charts.js):
// smooth monotone curves, markers at published tenors, a snapping hover card. Date navigation: the date box,
// previous / next business day, an earlier-curve overlay (1W, 1M, 3M, 1Y) and up to MAX_PINS pinned curves (L2-8 step
// 2, decision 84: one shared list, a colour per pin slot, cached per country and date).
// The comparison and spreads (L2-2) are in curves_compare.js; the long-history charts in curves_history.js.

import { track, settled, rescrollOnce, untilStable, watchReader, activeSection } from "./scroll_core.js";
import { sourceDisclosure, initDisclosures, forgetOpenState } from "./disclosure.js";
import { startTypesetting } from "./math.js";
import { escapeHtml } from "./format.js";
import { curveChart } from "./charts.js";
import { stepBusinessDay, MAX_PINS, pinStyle, addSlotPin, removePin, pinKey, missingPins, mapLimit, shortHoverLabel, pinOverlayLayers, policyLegend, staleCpiNote, pinLabel, initialSettings,
  dateTagger, endLabelText, curveLegend, CURVE_STYLE, strokeCss } from "./chart_core.js";
import { initPanel, renderPanel, resetPanelCalendar } from "./curves_panel.js";
import { initMacroCompare, renderMacroCompare } from "./curves_macro_compare.js";
import { loadHidden, saveHidden } from "./curves_toggles.js";
import { controlsHtml, sizeAttrs, chartSize, yBounds, registerChart, initChartControls, xScaleOf } from "./chart_controls.js";
import { renderSpreadTables, onPairClick } from "./curves_spread.js";
import { urlState, provide, syncUrl, startUrlSync, initCopyLink } from "./url_state.js";
import { initCompare, renderCompareFor } from "./curves_compare.js";
import { initHistory } from "./curves_history.js";
import { initPolicy } from "./curves_policy.js";
import { loadMacro, countryMacroHtml, cpiLine } from "./curves_macro.js";
import { loadFreshness, applyFreshness } from "./curves_refresh.js";
import { initStrip } from "./curves_strip.js";
import { initBreakevens, renderBeTables, realOverlay } from "./curves_breakeven.js";
import { initLiquidity } from "./curves_liquidity.js";      // decision 180
import { loadToggles, saveToggle } from "./curves_toggles.js";
import { initSlopes, renderSlopeTables, currentSlopeBasis } from "./curves_slopes.js";

const $ = (id) => document.getElementById(id);
const OVERLAY_SHIFT = { "1W": { days: 7 }, "1M": { months: 1 }, "3M": { months: 3 }, "1Y": { months: 12 } };
let countries = [];
let latest = "";
let pins = [];     // [{date, slot}], at most MAX_PINS, shared by every country chart (decision 84(2))
const pinCache = new Map();   // pinKey(country, date) -> the stored curve (or null), for the page's lifetime
let pinRequests = 0;          // pin requests sent (read by the browser check)
const PIN_FETCH_LIMIT = 4;    // at most 4 pin requests at once
let hidden = new Set();       // country charts the reader hid
const state = { policy: false, cpi: false, cpiMode: "as-known", real: false }; // overlays off by default; CPI defaults to as-known (the default since 2026-11-20)
// Decision 90(5): the dates the overlays are drawn for ("page" and pinned dates); default the page date only.
let ovDates = new Set(["page"]);
// Decision 90(1): the page date goes into the address only once the reader chose one (a bare page follows the latest).
let dateChosen = false;
// Decision 88(5): overlay answers (policy-on, macro panel, real curve) cached by address, i.e. per country and date, for
// the page's lifetime (cleared after a refresh); fetched in parallel, at most PIN_FETCH_LIMIT at a time.
const ovCache = new Map();
let ovRequests = 0;
if (typeof window !== "undefined") window.__macrolabOverlayRequests = () => ovRequests;
function cachedJson(path) {
  if (!ovCache.has(path)) {
    ovRequests += 1;
    ovCache.set(path, getJson(path).catch(() => null));
  }
  return ovCache.get(path);
}

async function getJson(path) {
  const r = await fetch(path);
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail || detail; } catch { /* keep statusText */ }
    throw new Error(`${r.status}: ${detail}`);
  }
  return r.json();
}

function shiftDate(iso, shift) {
  const [y, m, d] = iso.split("-").map(Number);
  const t = new Date(Date.UTC(y, m - 1, d));
  if (shift.days) t.setUTCDate(t.getUTCDate() - shift.days);
  if (shift.months) t.setUTCMonth(t.getUTCMonth() - shift.months);
  return t.toISOString().slice(0, 10);
}

function unavailableCard(c) {
  return `<article class="cv-card unavailable" ${sizeAttrs(c.country, "cv")} data-country="${c.country}">
      <header class="cv-head"><h2>${escapeHtml(c.name)} <span class="cv-inst">${escapeHtml(c.instrument)}</span></h2></header>
      <p class="cv-type">${escapeHtml(c.curve_type)}</p>
      <p class="cv-missing">Source not yet available.</p>
      <p class="caption">${escapeHtml(c.note)}</p>
    ${countryMacroHtml(c.country)}
    </article>`;
}

const toSeriesPoints = (curve) => curve.points.map((p) => ({ years: p.years, value: p.value }));

const byDate = () => [...pins].sort((a, b) => (a.date < b.date ? -1 : 1));

/** The curve date a pinned date resolves to, when every available country resolves it the same way (decision 90(4)). */
function pinCurveDate(date) {
  const ds = [...new Set(countries.filter((c) => c.available).map((c) => (pinCache.get(pinKey(c.country, date)) || {}).date).filter(Boolean))];
  return ds.length === 1 ? ds[0] : null;
}

function renderPins() {
  const day = $("cv-date").value;
  $("cv-pins").innerHTML = byDate().map((p) => {
    const st = pinStyle(p.slot);
    const same = p.date === day;                    // decision 90(4): not drawn again; the main curve is that date
    return `<span class="pin-chip${same ? " pin-same" : ""}" style="border-color:${st.color}"${same ? ' data-card-head="Pinned date" data-card-body="This pin is the page date: its curve is the main curve, so it is not drawn twice." tabindex="0"' : ""}><span class="pin-key" style="border-top:3px solid ${st.color}"></span>Pinned ${escapeHtml(pinLabel(p.date, pinCurveDate(p.date)))}${same ? ' <span class="muted">= page date</span>' : ""}<button type="button" data-unpin="${escapeHtml(p.date)}" aria-label="Remove pin ${escapeHtml(p.date)}">×</button></span>`;
  }).join("");
  const pagePinned = pins.some((p) => p.date === day);
  $("cv-pin").disabled = pins.length >= MAX_PINS || pagePinned;
  $("cv-pin").title = pagePinned ? "This date is already pinned (it is the page date)"
    : pins.length >= MAX_PINS ? `Up to ${MAX_PINS} pins; remove one first`
    : `Keep this date's curves on every country chart (up to ${MAX_PINS} pins, each in its own colour)`;
  renderOvDates();
  const note = $("cv-pin-note");
  if (note) note.textContent = `Up to ${MAX_PINS} pins; each pinned date has the same colour on every chart.`;
}

/** Decision 90(5): "Overlays for:" one chip for the page date and one per pin; overlays are drawn for the ticked dates. */
function renderOvDates() {
  const node = $("cv-ovd");
  if (!node) return;
  const chip = (key, text, color) => `<button type="button" data-ovd="${escapeHtml(key)}" aria-pressed="${ovDates.has(key)}"${color ? ` style="border-color:${color}"` : ""}>${escapeHtml(text)}</button>`;
  node.innerHTML = `<span class="caption">Overlays for:</span> ${chip("page", "Page date")}${byDate().filter((p) => p.date !== $("cv-date").value).map((p) => chip(p.date, p.date, pinStyle(p.slot).color)).join("")}`;
}

/** Decision 93(3): the legend of a curve chart: the style key (once), then one entry per date in its colour. */
export function legendHtml(model) {
  const sw = (k) => {
    if (k === "policyBand") return `<svg class="lg-key" width="18" height="10" aria-hidden="true"><rect x="0" y="2" width="18" height="6" style="fill:var(--ink);fill-opacity:${CURVE_STYLE.policyBand.fillOpacity * 2}"/></svg>`;
    if (k === "policyLine") return `<svg class="lg-key" width="18" height="10" aria-hidden="true"><line x1="0" y1="5" x2="17" y2="5" style="${strokeCss(CURVE_STYLE.policyLine, "var(--ink)")}"/><line x1="17" y1="1" x2="17" y2="9" style="stroke:var(--ink);stroke-width:${CURVE_STYLE.policyLine.width}"/></svg>`;
    return `<svg class="lg-key" width="18" height="10" aria-hidden="true"><line x1="0" y1="5" x2="18" y2="5" style="${strokeCss(CURVE_STYLE[k], "var(--ink)")}"/></svg>`;
  };
  const key = `<span class="lg-style">${model.key.map((k) => `<span class="lg-item">${sw(k.kind)}${escapeHtml(k.text)}</span>`).join(" · ")}</span>`;
  const dates = model.entries.map((e) => `<span class="cv-key lg-date"${e.title ? ` data-card-head="${escapeHtml(e.label)}" data-card-body="${escapeHtml(e.title)}" tabindex="0"` : ""}><span class="key" style="border-top:3px solid ${e.color}"></span>${escapeHtml(e.label)}</span>`).join("");
  return `${key}<span class="lg-dates">${dates}</span>`;
}

// Item 16b: the euro-area panel stays in the Macro comparison (decision 95(3)), so the card points to it (one panel).
const EA_MACRO_HTML = '<p class="caption ea-macro">Euro-area macro (HICP, GDP, unemployment): the <a href="#macro">Euro-area panel in the Macro comparison</a>.</p>';

/** Item 16b (brief C1): the euro-area Source disclosure's own lines (series keys, model, notes); "" for other cards. */
export function eaSourceHtml(curve) {
  if (!curve || !curve.series || !curve.model) return "";
  const keys = Object.values(curve.series);
  const pattern = keys.length ? keys[0].replace(/SR_[^.]+$/, "SR_<maturity>") : "";
  const tenors = Object.keys(curve.series).join(", ");
  return `<p class="caption">Series: ${escapeHtml(pattern)} (${escapeHtml(tenors)}); AAA overlay: ${escapeHtml(pattern.replace("G_N_C", "G_N_A"))}. Model: ${escapeHtml(curve.model)}; compounding: ${escapeHtml(curve.compounding)}. Composition: ${escapeHtml(curve.composition_note)}. Timing: ${escapeHtml(curve.timing_note)}. ${escapeHtml(curve.credit || "")}.</p>`;
}

/** "2s10s 29 bp (positive since 2024-09-06) · 20-day: no material change" (decision 67, L2-7a). */
export function slopeLine(lab, code, curveDate) {
  const r = lab && lab.countries && lab.countries[code];
  if (!r || r.level_bp === null || r.level_bp === undefined) return "";
  const lvl = `${r.level_bp < 0 ? "−" : ""}${Math.abs(r.level_bp).toFixed(0)} bp`;
  const since = r.state ? ` (${r.state} since ${r.since}${r.since_series_start ? ", the series start" : ""})` : "";
  const on = r.date !== curveDate ? ` on ${r.date}` : "";
  const label = r.label ? ` · ${lab.w}-day: ${r.label}` : ` · ${lab.w}-day: no label (${r.reason || "too little history"})`;
  return `<p class="cv-slope" data-slope="${code}"${r.rule ? ` data-card-head="2s10s label" data-card-body="${escapeHtml(r.rule)}" tabindex="0"` : ""}>2s10s ${lvl}${on}${since}${label}</p>`;
}

/** L2-8 step 2 (decision 84(2)): one show/hide button per country chart. */
function renderShow() {
  const node = $("cv-show");
  if (!node) return;
  node.innerHTML = `<span class="caption">Charts:</span> ` + countries.filter((c) => c.available).map((c) =>
    `<button type="button" data-show="${c.country}" aria-pressed="${!hidden.has(c.country)}" data-card-head="${escapeHtml(c.name)}" data-card-body="${hidden.has(c.country) ? "Show" : "Hide"} the ${escapeHtml(c.name)} chart">${escapeHtml(c.country.toUpperCase())}</button>`).join("");
}

/** For the browser check and tests: pin requests sent so far. */
export function pinRequestCount() { return pinRequests; }
if (typeof window !== "undefined") window.__macrolabPinRequests = () => pinRequests;

/** L2-8 step 5: the pinned-dates spread tables (decision 87(2)); cached rows, so unrelated re-renders cost nothing. */
function refreshSpreads() {
  syncUrl();
  // Decision 90(8): the table's columns follow its card's size
  renderSpreadTables($("cv-date").value, pins.map((p) => p.date), currentSlopeBasis(), (c) => chartSize(c, "cv"));
}

/** Redraw one country chart from its last drawn data (size or y-axis bounds changed, decision 90(7), (9)). */
const lastDrawn = new Map();
function drawCountry(d) {
  curveChart(document.querySelector(`[data-chart="${d.country}"]`), d.series,
    { ariaLabel: `${d.curve.name} yield curve on ${d.curve.date}`, xLabel: "maturity", policy: d.policy, labelDate: d.curve.date,
      hlines: d.hlines, notes: d.notes, pinDates: d.pinDates, extraRows: d.beRow, yBounds: yBounds(d.country),
      xScale: xScaleOf(d.country) });                                   // decision 137
}

async function render() {
  const day = $("cv-date").value;
  await loadMacro(day);
  const overlayKey = $("cv-overlay").value;
  $("cv-next").disabled = day >= latest;
  renderPins();
  renderShow();
  // L2-8 step 2: fetch only the pinned curves not yet cached, at most PIN_FETCH_LIMIT at a time.
  const avail = countries.filter((c) => c.available).map((c) => c.country);
  await mapLimit(missingPins(avail, pins, pinCache), PIN_FETCH_LIMIT, async ({ country, date }) => {
    pinRequests += 1;
    pinCache.set(pinKey(country, date), await getJson(`/api/curves/${country}?date=${date}`).catch(() => null));
  });
  // L2-8 step 6 (decision 88(5)): each pinned date's overlay inputs, only for the overlays switched on, cached.
  const ovPaths = [];
  for (const country of avail) {
    for (const pin of pins) {
      const pc = pinCache.get(pinKey(country, pin.date));
      if (!pc) continue;
      if (!ovDates.has(pin.date) || pin.date === day) continue;      // decision 90(5): only the ticked pinned dates
      if (state.policy) ovPaths.push(`/api/curves/policy-on/${country}?date=${pc.date}`);
      if (state.cpi) ovPaths.push(`/api/curves/macro/${country}?date=${pin.date}`);
      if (state.real && (country === "us" || country === "uk")) ovPaths.push(`/api/curves/real/${country}?date=${pc.date}`);
    }
  }
  await mapLimit([...new Set(ovPaths)].filter((x) => !ovCache.has(x)), PIN_FETCH_LIMIT, cachedJson);
  // L2-7a: the 2s10s line on each curve card (native basis, W = 20; decision 67).
  const slopeLab = await getJson(`/api/curves/slopes/labels?spread=2s10s&basis=native&w=20&date=${day}`).catch(() => null);
  const drawn = await Promise.all(countries.map(async (c) => {
    if (!c.available) return { html: unavailableCard(c) };
    try {
      const curve = await getJson(`/api/curves/${c.country}?date=${day}`);
      const series = [{ label: curve.date, hoverLabel: shortHoverLabel({ kind: "main", date: curve.date, expected: day }),
        color: "var(--accent)", kind: "main", digits: 2, points: toSeriesPoints(curve) }];
      // Item 16b (brief C1): the euro-area card's AAA curve, always drawn, in the page date's colour, dash-dot (93(1))
      if (c.country === "ea" && curve.aaa && curve.aaa.points.length) {
        const ap = curve.aaa.points;
        series.push({ label: `AAA curve ${curve.aaa.date}`, hoverLabel: shortHoverLabel({ kind: "aaa", date: curve.aaa.date, expected: curve.date }),
          color: "var(--accent)", kind: "aaa", digits: 2, points: toSeriesPoints(curve.aaa),
          end: { text: endLabelText("aaa", { value: ap[ap.length - 1].value }), short: "AAA", priority: 2 } });
      }
      if (overlayKey !== "off") {
        const o = await getJson(`/api/curves/${c.country}?date=${shiftDate(curve.date, OVERLAY_SHIFT[overlayKey])}`).catch(() => null);
        if (o) series.push({ label: `${o.date} (${overlayKey} earlier)`,
          hoverLabel: shortHoverLabel({ kind: "overlay", shift: overlayKey, date: o.date, expected: shiftDate(curve.date, OVERLAY_SHIFT[overlayKey]) }),
          color: "var(--muted-line)", kind: "overlay", digits: 2, points: toSeriesPoints(o), earlierDate: o.date });
      }
      // Decision 90(4): a pin is drawn only when it shows another curve than the main one (a pin on the page date, or
      // one resolving to the same stored curve, is not drawn again); its label reads the same everywhere.
      const drawnPins = byDate().filter((pin) => {
        const p = pinCache.get(pinKey(c.country, pin.date));
        return p && pin.date !== day && p.date !== curve.date;
      });
      // Decision 93(2): dates on the chart as MM-DD, or in full when they span more than one year.
      const earlier = series.find((x) => x.kind === "overlay");
      const tagOf = dateTagger([curve.date, ...drawnPins.map((x) => x.date), earlier ? earlier.earlierDate : null]);
      if (earlier) earlier.end = { text: tagOf(earlier.earlierDate), short: tagOf(earlier.earlierDate), priority: 2 };
      for (const pin of drawnPins) {
        const p = pinCache.get(pinKey(c.country, pin.date));
        const st = pinStyle(pin.slot);
        series.push({ label: pinLabel(pin.date, p.date), hoverLabel: pinLabel(pin.date, p.date),
          pinDate: pin.date, color: st.color, kind: "pin", digits: 2, points: toSeriesPoints(p),
          end: { text: tagOf(pin.date), short: tagOf(pin.date), priority: 3 } });
      }
      const pageOv = ovDates.has("page");        // decision 90(5): the page date's overlays only when ticked
      let policy = null;
      if (state.policy && pageOv) policy = await cachedJson(`/api/curves/policy-on/${c.country}?date=${curve.date}`);
      let real = null;
      if (state.real && pageOv && (c.country === "us" || c.country === "uk")) {
        real = await realOverlay(c.country, curve, cachedJson);
        // Decision 93(1): the page date's real curve in the page date's colour, dotted (style by kind), with an end label
        if (real) {
          const rp = real.series.points;
          series.push({ ...real.series, color: "var(--accent)", hoverLabel: shortHoverLabel({ kind: "real", country: c.country, date: real.date, expected: curve.date }),
            end: { text: endLabelText("real", { value: rp[rp.length - 1].value }), short: "Real", priority: 1 } });
        }
      }
      // Decision 88(5): the pinned dates' overlays (thin policy lines, dashed CPI lines, dotted real curves).
      const perDate = {};
      for (const pin of drawnPins) {
        const pc = pinCache.get(pinKey(c.country, pin.date));
        if (!ovDates.has(pin.date)) continue;
        const macro = await (ovCache.get(`/api/curves/macro/${c.country}?date=${pin.date}`) || null);
        perDate[pin.date] = {
          curve: pc,
          policy: (await ovCache.get(`/api/curves/policy-on/${c.country}?date=${pc.date}`)) || null,
          cpi: macro ? cpiLine(c.country, state.cpiMode, macro) : null,
          real: (await ovCache.get(`/api/curves/real/${c.country}?date=${pc.date}`)) || null,
        };
      }
      const layers = pinOverlayLayers(drawnPins, perDate, { policy: state.policy, cpi: state.cpi, real: state.real }, c.country, ovDates, tagOf);
      series.push(...layers.real);
      const moved = curve.date !== day;
      // The page date's overlays in the page date's colour (decision 93(1)), each with an end label (no date: it is the page's)
      if (policy) policy.end = { text: endLabelText("policy", { value: policy.value, lower: policy.kind === "range" ? policy.lower : null,
        upper: policy.kind === "range" ? policy.upper : null, bank: policy.bank, name: policy.overlay_label }),
        short: endLabelText("policy", { bank: policy.bank, name: policy.overlay_label, value: 0 }).replace(/ [−\d].*$/, ""), priority: 2 };
      const policies = [policy, ...layers.policies].filter(Boolean);
      const cpiPage = state.cpi && pageOv ? cpiLine(c.country, state.cpiMode) : null;
      const hlines = [...(cpiPage && !cpiPage.stale ? [{ ...cpiPage, color: "var(--accent)", noText: true,
        end: { text: endLabelText("cpi", { value: cpiPage.value }), short: "CPI", priority: 2 } }] : []), ...layers.hlines];
      // Decision 93(3): the style key once, then one entry per date in its colour.
      const legendModel = curveLegend([
        { label: `${curve.date}${moved ? " (nearest earlier)" : ""}`, color: "var(--accent)", title: policy ? policyLegend(policy) : "" },
        ...(earlier ? [{ label: earlier.label, color: earlier.color }] : []),
        ...drawnPins.map((pin) => ({ label: pinLabel(pin.date, pinCache.get(pinKey(c.country, pin.date)).date), color: pinStyle(pin.slot).color })),
      ], { real: series.some((x) => x.kind === "real"), aaa: series.some((x) => x.kind === "aaa"), cpi: hlines.length > 0,
        policyBand: policies.some((q) => q.kind === "range"), policyLine: policies.some((q) => q.kind !== "range") });
      const legend = legendHtml(legendModel) + (real && real.note ? ` <span class="cv-moved">${escapeHtml(real.note)}</span>` : "");
      const notes = [...(cpiPage && cpiPage.stale ? [{ pinDate: null, label: staleCpiNote(cpiPage), title: cpiPage.label }] : []), ...layers.notes];
      const pinDates = drawnPins.map((x) => x.date);
      const beRow = (yrs, date) => {
        if (!date) return real ? real.extraRows(yrs) : "";
        const b = layers.be(yrs, date);
        if (!b) return "";
        const st = pinStyle(pins.find((x) => x.date === date).slot);
        const v = b.bp ? `${b.value.toFixed(2)}% (${(b.value * 100).toFixed(0)} bp)` : `${b.value.toFixed(2)}%`;
        return `<div class="hv-row hv-ref" data-be="1"><svg class="hv-key" width="16" height="8" aria-hidden="true"><line x1="0" y1="4" x2="16" y2="4" style="${strokeCss(CURVE_STYLE.real, st.color)}"/></svg><span class="hv-lab" title="${escapeHtml(b.title)}">${escapeHtml(b.label)}</span><b>${v}</b></div>`;
      };
      return {
        country: c.country, series, curve, policy: policies, hlines, notes, pinDates, beRow,
        html: `<article class="cv-card" ${sizeAttrs(c.country, "cv")} data-country="${c.country}"${hidden.has(c.country) ? " hidden" : ""}>
          <header class="cv-head"><h2>${escapeHtml(c.name)} <span class="cv-inst">${escapeHtml(c.instrument)}</span></h2>${controlsHtml(c.country, "cv", { y: true, x: true })}</header>
          <p class="cv-type">${escapeHtml(c.curve_type)} · ${escapeHtml(curve.date)}${curve.date_note ? ` (${escapeHtml(curve.date_note)})` : ""}${moved ? ' <span class="cv-moved">(nearest earlier date)</span>' : ""}${curve.fixing ? ` · ${escapeHtml(curve.fixing)}` : ""}</p>
          ${slopeLine(slopeLab, c.country, curve.date) || '<p class="cv-slope cv-row-empty"></p>'}
          <div class="chart-wrap" data-chart="${c.country}"></div>
          <p class="cv-legend">${legend} <span class="lg-tail">${curve.points.length} tenors · % as published${policy ? ` · ${escapeHtml(policyLegend(policy))}` : ""}</span></p>
          ${sourceDisclosure("cv-source", c.country, `<p class="caption">Source: ${escapeHtml(c.source)}. Convention: ${escapeHtml(curve.convention_as_stated)}. Retrieved ${escapeHtml((curve.retrieved_utc || "").slice(0, 10))}.${curve.terms ? ` ${escapeHtml(curve.terms)}.` : ""}</p>${eaSourceHtml(curve)}`)}
          <div class="cv-spread-slot"><div class="cv-spread" data-spread="${c.country}" hidden></div></div>
          ${c.country === "ea" ? EA_MACRO_HTML : countryMacroHtml(c.country) || '<div class="cv-row-empty"></div>'}
        </article>`,
      };
    } catch (err) {
      return { html: `<article class="cv-card" ${sizeAttrs(c.country, "cv")}><h2>${escapeHtml(c.name)}</h2><p class="error">${escapeHtml(err.message)}</p></article>` };
    }
  }));
  $("cv-grid").innerHTML = drawn.map((d) => d.html).join("");
  applyFreshness($("cv-grid"));
  for (const d of drawn) {
    if (!d.series) continue;
    lastDrawn.set(d.country, d);
    registerChart(d.country, () => drawCountry(lastDrawn.get(d.country)));
    drawCountry(d);
  }
  renderBeTables(day);
  renderSlopeTables(day);
  refreshSpreads();
  renderMacroCompare(day, cachedJson);   // decision 94(5): the Macro comparison follows the page date
  renderPanel(day, cachedJson);       // decision 91(6): readings follow the page date, events follow today
}

/** Decision 107(9): the pinned section links highlight the section in view (IntersectionObserver; scroll_core.activeSection). */
function initTocHighlight() {
  const toc = $("cv-toc");
  if (!toc || typeof IntersectionObserver === "undefined") return;
  const links = [...toc.querySelectorAll('a[href^="#"]')];
  const targets = links.map((a) => {
    const id = a.getAttribute("href").slice(1);
    return id === "curves" ? $("cv-grid") : document.getElementById(id);
  });
  let queued = false;
  const update = () => {
    queued = false;
    const i = activeSection(targets.map((t) => (t ? t.getBoundingClientRect().top : null)), toc.getBoundingClientRect().bottom);
    links.forEach((a, j) => { a.classList.toggle("active", j === i); if (j === i) a.setAttribute("aria-current", "location"); else a.removeAttribute("aria-current"); });
  };
  const schedule = () => { if (!queued) { queued = true; setTimeout(update, 60); } };   // timers also run in a background tab
  const io = new IntersectionObserver(schedule, { threshold: [0, 0.25, 0.5, 0.75, 1], rootMargin: "-40px 0px 0px 0px" });
  targets.forEach((t) => t && io.observe(t));
  window.addEventListener("scroll", schedule, { passive: true });
  update();
}

function setDate(iso) {
  dateChosen = true;                               // decision 90(1): now the date belongs in the address
  $("cv-date").value = iso;
  render();
  renderCompareFor(iso);
}

async function init() {
  startTypesetting();      // 130(2), R5: symbols typeset with KaTeX
  forgetOpenState();       // 129 C1: every drawer closed on load, nothing remembered between visits
  initDisclosures(document, null);
  try {
    countries = await getJson("/api/curves/countries");
  } catch (err) {
    $("error").textContent = `Could not reach the curve API: ${err.message} (restart the server).`;
    $("error").hidden = false;
    return;
  }
  initChartControls();     // decision 90(7), (9): S / M / L and y-axis bounds on every chart
  initMacroCompare();      // decision 94(5): the Macro comparison (choosers, table, chart)
  initPanel();             // decision 107(2): the readings panel, closed by default, opened from the header
  initTocHighlight();      // decision 107(9): the pinned section links highlight the section in view
  latest = countries.filter((c) => c.available).map((c) => c.last_date).sort().pop();
  // A link from the release calendar (or a copied link, decision 89(4)) may open the page on a date (?date=YYYY-MM-DD,
  // never later than the latest).
  const asked = urlState.date;
  $("cv-date").value = asked && asked <= latest ? asked : latest;
  dateChosen = Boolean(asked && asked <= latest);   // decision 90(1): a link's date stays in the address
  for (const d of urlState.pins || []) {          // pins in the order given; slots as when pinning by hand
    const r = addSlotPin(pins, d, MAX_PINS);
    if (r.added) pins = r.pins;
  }
  $("cv-date").max = latest;
  $("cv-date").addEventListener("change", () => setDate($("cv-date").value));
  $("cv-prev").addEventListener("click", () => setDate(stepBusinessDay($("cv-date").value, -1)));
  $("cv-next").addEventListener("click", () => {
    const next = stepBusinessDay($("cv-date").value, 1);
    if (next <= latest) setDate(next);
  });
  $("cv-overlay").addEventListener("change", render);
  // Decision 66(3): the overlay toggles reopen as they were left (all off when nothing is saved).
  let store = null;
  try { store = window.localStorage; } catch { store = null; }
  const saved = store ? loadToggles(store) : { policy: false, cpi: false, real: false, cpiMode: "as-known" };
  // Decision 91(1): a link names its settings and everything else takes the default; a bare page uses the saved ones.
  const start = initialSettings(location.search, { ...saved, hide: store ? loadHidden(store) : [] });
  Object.assign(state, { policy: start.policy, cpi: start.cpi, real: start.real, cpiMode: start.cpiMode });
  $("cv-policy").checked = state.policy;
  $("cv-cpi").checked = state.cpi;
  $("cv-real").checked = state.real;
  $("cv-cpi-mode").value = state.cpiMode;
  $("cv-cpi-mode").disabled = !state.cpi;
  const keep = (name, value) => { if (store) saveToggle(store, name, value); };
  $("cv-cpi").addEventListener("change", (e) => { state.cpi = e.target.checked; keep("cpi", state.cpi); $("cv-cpi-mode").disabled = !state.cpi; render(); });
  $("cv-cpi-mode").addEventListener("change", (e) => { state.cpiMode = e.target.value; keep("cpiMode", state.cpiMode); render(); });
  $("cv-policy").addEventListener("change", (e) => { state.policy = e.target.checked; keep("policy", state.policy); render(); });
  $("cv-real").addEventListener("change", (e) => { state.real = e.target.checked; keep("real", state.real); render(); });
  // Decision 90(5): "Overlays for:" the page date and each pinned date (default: the page date only); an old link's
  // pinov is read as the page date and every pin, and written back as ovd.
  if (urlState.ovd) ovDates = new Set(urlState.ovd);
  $("cv-ovd").addEventListener("click", (e) => {
    const b = e.target.closest("[data-ovd]");
    if (!b) return;
    const k = b.dataset.ovd;
    if (ovDates.has(k)) ovDates.delete(k); else ovDates.add(k);
    render();
  });
  hidden = new Set(start.hide);
  provide("date", () => (dateChosen ? $("cv-date").value : undefined));
  provide("pins", () => pins);
  provide("ov", () => ({ policy: state.policy, cpi: state.cpi, real: state.real }));
  provide("cpi", () => state.cpiMode);
  provide("ovd", () => ovDates);
  provide("hide", () => [...hidden]);
  initCopyLink($("cv-copy"), $("cv-copy-status"), $("cv-copy-field"));
  $("cv-show").addEventListener("click", (e) => {
    const b = e.target.closest("[data-show]");
    if (!b) return;
    const code = b.dataset.show;
    if (hidden.has(code)) hidden.delete(code); else hidden.add(code);
    if (store) saveHidden(store, [...hidden]);
    syncUrl();
    const card = document.querySelector(`.cv-card[data-country="${code}"]`);
    if (card) card.hidden = hidden.has(code);
    renderShow();
  });
  $("cv-grid").addEventListener("click", (e) => { onPairClick(e, refreshSpreads); });
  window.addEventListener("macrolab:slopes-basis", refreshSpreads);
  $("cv-pin").addEventListener("click", () => {
    const r = addSlotPin(pins, $("cv-date").value, MAX_PINS);
    if (r.added) { pins = r.pins; render(); }
  });
  $("cv-pins").addEventListener("click", (e) => {
    const b = e.target.closest("[data-unpin]");
    if (!b) return;
    pins = removePin(pins, b.dataset.unpin);   // removed from every chart; the others keep their slots
    ovDates.delete(b.dataset.unpin);
    render();
  });
  // Decision 90(8): a country card's size sets its spread table's columns
  window.addEventListener("macrolab:chart-size", (e) => { if (countries.some((c) => c.country === e.detail.key)) refreshSpreads(); });
  track(initStrip());
  track(render().then(() => {
    // ...and on a macro panel (#macro-panel-<country>), once the panels are drawn; a panel inside a closed disclosure
    // (Italy's and the euro area's, in the Macro comparison, decision 101(9)) has its disclosures opened first.
    const target = location.hash && document.getElementById(location.hash.slice(1));
    if (target) {
      // 129 C1: the address may open one drawer: the target itself if it is one, and the drawers around it.
      for (let n = target; n; n = n.parentElement) if (n.tagName === "DETAILS") n.open = true;
      target.scrollIntoView({ block: "start" });
    }
  }));
  // The comparison opens on the latest date every compared country publishes (decision A3), or on the address date.
  initCompare(urlState.date ? $("cv-date").value : null);
  initHistory();
  track(initPolicy());
  initBreakevens();
  initLiquidity();                                          // decision 180
  initSlopes();
  startUrlSync();          // decision 89(4): from here on the address follows every change (replaceState)
  // Decision 70(2): once every section has drawn, one more scroll to the anchor (sections above it grew meanwhile).
  if (location.hash.length > 1) {
    const readerMoved = watchReader((type, h) => window.addEventListener(type, h, { passive: true }));
    rescrollOnce(location.hash, (id) => document.getElementById(id),
      settled().then(() => untilStable(() => document.documentElement.scrollHeight)), readerMoved);
  }
  loadFreshness();
  // The shared header's "Refresh now" (decision 69(3)) announces a finished run; the charts whose sources changed reload.
  window.addEventListener("macrolab:refreshed", (e) => { loadFreshness(); afterRefresh(e.detail.changed || []); });
}

/** After a refresh (L2-5b): reload the stored dates and redraw the charts whose sources changed. */
async function afterRefresh(changed) {
  if (!changed.length) return;
  const onLatest = $("cv-date").value === latest;
  try { countries = await getJson("/api/curves/countries"); } catch { return; }
  latest = countries.filter((c) => c.available).map((c) => c.last_date).sort().pop();
  $("cv-date").max = latest;
  if (onLatest) $("cv-date").value = latest;
  if (changed.some((s) => ["us", "de", "uk", "jp", "ecb_yc", "us_macro", "fed", "boe", "ecb", "boj"].includes(s))) {
    ovCache.clear();    // decision 88(5): cached overlay answers may be stale after a refresh
    resetPanelCalendar();
    await render();
    renderCompareFor($("cv-date").value);
  }
  if (changed.some((s) => ["us", "de", "uk", "jp"].includes(s))) initHistory();
  if (changed.some((s) => ["fed", "boe", "ecb", "boj"].includes(s))) await initPolicy();
}

init();
