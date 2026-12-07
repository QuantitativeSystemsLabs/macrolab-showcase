// Decision 180 (brief b2, Part 3): the "Liquidity and credit" section on /curves, display only (monitoring of
// published series; outside the sealed holdout, AI Systems register 13.63, 13.65).
// - Weekly, H.4.1: total assets, reserve balances (Wednesday level, or the week average with the toggle), the Treasury
//   General Account, reverse repos (Others) and the net-liquidity proxy L = A − G − R, in billions of dollars.
// - Daily: the Treasury General Account (Daily Treasury Statement), ON RRP (New York Fed) and the standing repo
//   operations as one daily bar (morning plus afternoon), with a marker at 11 December 2025 (full allotment).
// - Credit: the high-yield option-adjusted spread and Baa over the 10-year Treasury, in percent.
// Each chart states its frequency and as-of date, with the shared zoom and navigator; time charts carry no pins
// (decision 66(4)).

import { escapeHtml } from "./format.js";
import { sourceDisclosure } from "./disclosure.js";
import { track } from "./scroll_core.js";
import { multiTimeChart, fmtNum } from "./charts.js";
import { createZoomNav } from "./zoomnav.js";
import { controlsHtml, sizeAttrs, yBounds, registerChart } from "./chart_controls.js";
import { texDisplay } from "./math.js";
import { COLORS, weeklyLines, dailyLines, srpSeries } from "./liquidity_core.js";

const $ = (id) => document.getElementById(id);
export const CARDS = [
  { key: "liq-weekly", title: "Fed balance sheet (H.4.1)", sub: "weekly, Wednesday levels, billions of dollars",
    fresh: "h41", zoom: "10Y" },
  { key: "liq-daily", title: "Treasury cash and ON RRP", sub: "daily (business days), billions of dollars",
    fresh: "dts_tga", zoom: "5Y" },
  { key: "liq-srp", title: "Standing repo operations (formerly the Standing Repo Facility)",
    sub: "daily, morning plus afternoon, billions of dollars", fresh: "nyfed_repo", zoom: "All" },
  { key: "liq-hy", title: "High-yield option-adjusted spread (ICE BofA US High Yield Index)", sub: "daily, percent",
    fresh: "credit", zoom: "All" },
  { key: "liq-baa", title: "Baa over the 10-year Treasury", sub: "daily, percent", fresh: "credit", zoom: "10Y" },
];
const state = { data: null, credit: null, reserves: "wed", cards: {} };

async function getJson(path) {
  const r = await fetch(path);
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail || detail; } catch { /* keep statusText */ }
    throw new Error(`${r.status}: ${detail}`);
  }
  return r.json();
}

function cardHtml(c) {
  return `<article class="hist-card" ${sizeAttrs(c.key, "grid")} data-liq-card="${c.key}">
      <header class="cv-head"><h2>${escapeHtml(c.title)} <span class="cv-inst">${escapeHtml(c.sub)}</span></h2>
        <div class="cv-range" role="group" aria-label="Options" data-role="opts"></div>
      </header>
      <div class="ch-ctl-row">${controlsHtml(c.key, "grid", { y: true, unit: c.key.startsWith("liq-h") || c.key === "liq-baa" ? "%" : "bn" })}</div>
      <div class="hist-zoom" data-role="zoom" role="group" aria-label="Zoom"></div>
      <p class="hist-latest" data-role="latest"></p>
      <div class="chart-wrap" data-role="chart"></div>
      <div class="hist-nav" data-role="nav"></div>
      <p class="caption" data-role="note"></p>
      ${sourceDisclosure(`${c.key}-source`, c.fresh, '<p class="caption" data-role="source"></p>')}
    </article>`;
}

function latestHtml(lines, dates, unit) {
  return lines.map((l) => {
    let i = l.values.length - 1;
    while (i >= 0 && (l.values[i] === null || l.values[i] === undefined)) i -= 1;
    return i < 0 ? `<span class="muted">${escapeHtml(l.label)}: no value</span>`
      : `<span><span class="hv-sw" style="background:${l.color}"></span> <b>${escapeHtml(l.label)} ${fmtNum(l.values[i], unit === "%" ? 2 : 1)}${unit === "%" ? "%" : " bn"}</b> <span class="muted">on ${escapeHtml(dates[i])}</span></span>`;
  }).join(" · ");
}

function series(c) {
  if (c.key === "liq-weekly") return { dates: state.data.weekly.dates, lines: weeklyLines(state.data.weekly, state.reserves), unit: "bn" };
  if (c.key === "liq-daily") return { dates: state.data.daily.dates, lines: dailyLines(state.data.daily), unit: "bn" };
  if (c.key === "liq-srp") return { ...srpSeries(state.data.daily), unit: "bn" };
  const s = state.credit.series[c.key === "liq-hy" ? "BAMLH0A0HYM2" : "BAA10Y"];
  const label = c.key === "liq-hy" ? "High-yield OAS" : "Baa over the 10-year Treasury";
  return { dates: s.dates, lines: [{ label, color: c.key === "liq-hy" ? COLORS.hy : COLORS.baa, values: s.values }], unit: "%" };
}

function draw(c, i0, i1) {
  const el = document.querySelector(`[data-liq-card="${c.key}"]`);
  const s = series(c);
  const dates = s.dates.slice(i0, i1 + 1);
  const lines = s.lines.map((l) => ({ ...l, values: l.values.slice(i0, i1 + 1) }));
  multiTimeChart(el.querySelector('[data-role="chart"]'), dates, lines, {
    width: 560, height: 260, digits: s.unit === "%" ? 2 : 1, unit: s.unit === "%" ? "%" : " bn", ariaLabel: c.title,
    yBounds: yBounds(c.key), zeroLine: c.key === "liq-srp", gapDays: c.key === "liq-weekly" ? 15 : 10,
    markers: c.key === "liq-srp" ? state.data.daily.markers : [],
  });
  el.querySelector('[data-role="latest"]').innerHTML = latestHtml(s.lines, s.dates, s.unit);
}

function fill(c) {
  const el = document.querySelector(`[data-liq-card="${c.key}"]`);
  const k = state.cards[c.key];
  const s = series(c);
  const src = el.querySelector('[data-role="source"]');
  const note = el.querySelector('[data-role="note"]');
  if (c.key === "liq-weekly") {
    const m = state.data.metas.h41;
    note.innerHTML = `As of ${escapeHtml(state.data.weekly.as_of || "—")}. Weekly; never mixed with the daily lines below.`;
    src.textContent = `Source: ${m.source || "Federal Reserve Board, H.4.1"} (${m.source_url || ""}). Stored ${m.store_first} to ${m.store_last}, ${m.units}. Shown in billions of dollars. Total assets RESPPA_N.WW; reserve balances RESH4R_N.WW (Wednesday level) and RESH4R_XAW_N.WW (week average); Treasury General Account RESPPLLDT_N.WW; reverse repos, Others RESPPLLRD_N.WW.`;
    el.querySelector('[data-role="opts"]').innerHTML = ["wed", "avg"].map((v) =>
      `<button type="button" data-liq-res="${v}" aria-pressed="${state.reserves === v}">${v === "wed" ? "Reserves: Wednesday level" : "Reserves: week average"}</button>`).join("");
  } else if (c.key === "liq-daily") {
    const d = state.data.daily;
    note.innerHTML = `As of ${escapeHtml(d.as_of.dts_tga || "—")} (Treasury General Account, Daily Treasury Statement) and ${escapeHtml(d.as_of.nyfed_repo || "—")} (ON RRP, New York Fed).`;
    const ny = state.data.metas.nyfed_repo, ts = state.data.metas.dts_tga;
    src.textContent = `Sources: ${ts.source} (stored ${ts.store_first} to ${ts.store_last}, ${ts.units}); ${ny.source} (stored ${ny.store_first} to ${ny.store_last}, ${ny.units}). Shown in billions of dollars. Each line is drawn across days only the other source publishes, never filled. ON RRP sums every fixed-rate overnight reverse repo, small value exercises included; it differs from FRED's RRPONTSYD on one day, 2024-10-16, by $44 million.`;
  } else if (c.key === "liq-srp") {
    const d = state.data.daily;
    note.innerHTML = `As of ${escapeHtml(d.as_of.nyfed_repo || "—")}. Each bar is one day's ${escapeHtml(state.data.srp_name)}: the morning plus the afternoon operation, from ${escapeHtml(d.srp_first)} (the facility's start); full allotment from 11 December 2025.`;
    const ny = state.data.metas.nyfed_repo;
    src.textContent = `Source: ${ny.source} (stored ${ny.store_first} to ${ny.store_last}, ${ny.units}). Shown in billions of dollars. Morning operation: close 08:30 New York; afternoon: close 13:00 or later (13:45; one delayed operation closed at 14:45 on 17 July 2023). Small value exercises are stored apart and not drawn.`;
  } else {
    const sid = c.key === "liq-hy" ? "BAMLH0A0HYM2" : "BAA10Y";
    const x = state.credit.series[sid];
    note.innerHTML = c.key === "liq-hy"
      ? `As of ${escapeHtml(x.store_last || "—")}. ${escapeHtml(state.credit.hy_note.charAt(0).toUpperCase() + state.credit.hy_note.slice(1))}.`
      : `As of ${escapeHtml(x.store_last || "—")}. ${escapeHtml(x.label)}.`;
    src.textContent = `Source: FRED, ${sid}; publisher ${x.publisher}. ${x.name}; percent. Stored from ${x.store_first} to ${x.store_last}. Licence: ${state.credit.licence}.`;
  }
  k.nav.setData(s.dates, s.lines[s.lines.length - 1].bars ? s.lines[0].values : s.lines[s.lines.length - 1].values);
}

async function load() {
  try {
    [state.data, state.credit] = await Promise.all([getJson("/api/curves/liquidity"), getJson("/api/curves/credit")]);
  } catch (err) {
    $("liq-grid").innerHTML = `<p class="error">${escapeHtml(err.message)}</p>`;
    return;
  }
  for (const c of CARDS) fill(c);
}

export function initLiquidity() {
  const grid = $("liq-grid");
  if (!grid) return;
  const f = $("liq-formula");
  if (f) f.innerHTML = texDisplay(String.raw`L_t = A_t - G_t - R_t`);
  grid.innerHTML = CARDS.map(cardHtml).join("");
  for (const c of CARDS) {
    const el = grid.querySelector(`[data-liq-card="${c.key}"]`);
    state.cards[c.key] = {};
    state.cards[c.key].nav = createZoomNav(el.querySelector('[data-role="zoom"]'), el.querySelector('[data-role="nav"]'),
      (i0, i1) => { state.cards[c.key].win = [i0, i1]; if (state.data) draw(c, i0, i1); }, { defaultZoom: c.zoom });
    registerChart(c.key, () => { const w = state.cards[c.key].win; if (w && state.data) draw(c, ...w); });
  }
  grid.addEventListener("click", (e) => {
    const b = e.target.closest("[data-liq-res]");
    if (!b) return;
    state.reserves = b.dataset.liqRes;
    for (const x of grid.querySelectorAll("[data-liq-res]")) x.setAttribute("aria-pressed", String(x === b));
    const w = state.cards["liq-weekly"].win;
    if (w) draw(CARDS[0], ...w);
  });
  track(load());
}
