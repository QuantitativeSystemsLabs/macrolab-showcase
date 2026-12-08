// Decision 156: the 12-futures TSMOM factor in Lab 1's regression lab. Pure helpers (Node-tested): the model buttons
// with the Trend preset, the TSMOM tick box's availability, whether a model holds TSMOM (for the data line), and the
// "correlation with TSMOM (same rows)" table. Every number comes from the Python endpoint.

import { escapeHtml } from "./format.js";

export const TREND_ID = "tsmom";
export const AQR_ID = "aqr_tsmom";                      // decision 158(2)
export const AQR_LABEL = "Trend (AQR TSMOM, monthly)";
export const AQR_DAILY = "AQR TSMOM is monthly: switch to the Monthly view";
export const TREND_LABEL = "Trend (12-futures TSMOM proxy)";
export const CORR_LABEL = "correlation with TSMOM (same rows)";
export const FF_MODELS = [["ff3", "Fama–French 3 (FF3)"], ["carhart", "Carhart 4 (FF3 + Mom)"],
  ["ff5", "Fama–French 5 (FF5)"], ["ff5mom", "FF5 + Mom"]];                           // decision 164
export const FF_IDS = FF_MODELS.map(([id]) => id);
export const ETF_MODEL = "etf";                                                    // decision 186(3)
export const ETF_LABEL = "ETF factor proxies (daily, current)";
export const ETF_DAILY = "The ETF factor proxies are daily only: switch to the Daily view";
export const MODELS = [["one", "One-factor (market)"], ["macro", "Macro multi-factor"],
  ["hm", "Henriksson-Merton"], ["tm", "Treynor-Mazuy"], ["trend", TREND_LABEL], ["trend_aqr", AQR_LABEL], ...FF_MODELS,
  [ETF_MODEL, ETF_LABEL]];

/** 186(3): does this model use the ETF proxies? */
export function usesEtf(ui) {
  return !!ui && ui.model === ETF_MODEL;
}

/** 186(3): why the ETF preset is unavailable here ("" when it is available): not downloaded, or not a daily view. */
export function etfUnavailable(catalog, view) {
  const e = (catalog || []).find((f) => f.id === "etf_presets");
  if (!e) return "";
  if (e.available === false) return e.unavailable || "";
  return view === "daily" ? "" : (e.daily_text || ETF_DAILY);
}

/** 186(3): the factor list the ETF preset sends (only its optional tick, semiconductors). */
export function etfFactors(ui) {
  return ui && ui.etfSemis ? ["etf_semis"] : [];
}

/** 164: does this model use the Fama–French factors (one of the four presets)? */
export function usesFf(ui) {
  return !!ui && FF_IDS.includes(ui.model);
}

/** 164: why the Fama–French presets are unavailable here ("" when they are available). */
export function ffUnavailable(catalog) {
  const e = (catalog || []).find((f) => f.id === "ff_presets");
  return e && e.available === false ? (e.unavailable || "") : "";
}

const MINUS = "−";

/** The TSMOM row of the factor catalog (null on an older server). */
export function trendEntry(catalog) {
  return (catalog || []).find((f) => f.id === TREND_ID) || null;
}

/** 156(6): the sentence shown when tsmom.json is not built on this machine, else "". */
export function trendUnavailable(catalog) {
  const t = trendEntry(catalog);
  return t && t.available === false ? (t.unavailable || "") : "";
}

/** Does this model use TSMOM (the Trend preset, or TSMOM ticked in the macro set)? */
export function usesTrend(ui) {
  return !!ui && (ui.model === "trend" || (ui.model === "macro" && (ui.factors || []).includes(TREND_ID)));
}

/** 158(2): does this model use AQR's TSMOM (its preset, or ticked in the macro set)? */
export function usesAqr(ui) {
  return !!ui && (ui.model === "trend_aqr" || (ui.model === "macro" && (ui.factors || []).includes(AQR_ID)));
}

/** 158(2): why AQR's TSMOM is unavailable here ("" when it is available): not imported, or a daily view. */
export function aqrUnavailable(catalog, view) {
  const a = (catalog || []).find((f) => f.id === AQR_ID);
  if (!a) return "";
  if (a.available === false) return a.unavailable || "";
  return view === "daily" ? (a.daily_text || AQR_DAILY) : "";
}

/** 192(8): the AQR line under the model buttons: its monthly-only sentence only under the AQR model; its not-imported
 *  sentence wherever the factor is listed ("" otherwise). */
export function aqrNote(catalog, ui, view) {
  const a = (catalog || []).find((f) => f.id === AQR_ID);
  if (!a) return "";
  if (a.available === false) return a.unavailable || "";
  return ui && ui.model === "trend_aqr" ? aqrUnavailable(catalog, view) : "";
}

/** 193(0): the ETF line under the model buttons, as 192(8) for AQR: its daily-only sentence only under the ETF model;
 *  its not-downloaded sentence wherever the preset is listed ("" otherwise). */
export function etfNote(catalog, ui, view) {
  const e = (catalog || []).find((f) => f.id === "etf_presets");
  if (!e) return "";
  if (e.available === false) return e.unavailable || "";
  return usesEtf(ui) ? etfUnavailable(catalog, view) : "";
}

/** The model buttons; the Trend preset is disabled, with the sentence as its title, when the factor is missing. */
export function modelButtons(catalog, ui, view) {
  const off = trendUnavailable(catalog);
  const aqrOff = aqrUnavailable(catalog, view);
  const ffOff = ffUnavailable(catalog);
  const etfOff = etfUnavailable(catalog, view);
  return MODELS.map(([id, label]) => {
    const why = id === "trend" ? off : id === "trend_aqr" ? aqrOff : FF_IDS.includes(id) ? ffOff : id === ETF_MODEL ? etfOff : "";
    return `<button type="button" data-model="${id}" aria-pressed="${ui.model === id}"` +
      (why ? ` disabled title="${escapeHtml(why)}"` : "") + `>${escapeHtml(label)}</button>`;
  }).join("");
}

function corrText(x) {
  if (x === null || x === undefined || !Number.isFinite(x)) return "—";
  const t = Math.abs(x).toFixed(3);
  return (x < 0 && Number(t) !== 0 ? MINUS : "") + t;
}

/** 156(5): the small table under the estimates (158(2): the AQR regressor's too, `key` "aqr_correlations"). */
export function trendCorrHtml(res, key = "trend_correlations") {
  const c = res && res[key];
  if (!c || !c.rows || !c.rows.length) return "";
  const title = key === "aqr_correlations" ? "AQR TSMOM's overlap with the other regressors" : "TSMOM's overlap with the other regressors";
  const rows = c.rows.map((r) => `<tr><td>${escapeHtml(r.name)}</td><td class="num">${corrText(r.corr)}</td></tr>`).join("");
  return `<h3 class="rg-h3">${title}</h3>
    <div class="matrix-scroll"><table class="rg-table small rg-corr-table" id="${key === "aqr_correlations" ? "rg-aqr-corr-table" : "rg-trend-corr-table"}"><thead><tr><th>Regressor</th>
    <th>${escapeHtml(c.label || CORR_LABEL)}</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}
