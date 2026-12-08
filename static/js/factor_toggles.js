// Decision 192: the factors within a multi-factor model are toggles, on /fund and /research/equities. Pure helpers
// (Node-tested): the toggle list of the chosen model (the industry leg added for a stock with an industry ETF), the
// toggle boxes, the next unticked list (never every factor), and the address items model, off and fac.
// The model's own factor sets come from the server (/api/returns/model-factors); nothing here computes a result.

import { escapeHtml } from "./format.js";

export const TOGGLE_MODELS = ["trend", "trend_aqr", "ff3", "carhart", "ff5", "ff5mom", "etf"];
export const INDUSTRY_MODELS = ["ff3", "carhart", "ff5", "ff5mom", "etf"];      // 191(4.1): the stated exception

/** The industry leg's factor id for an ETF ticker ("XLK" -> "ind_xlk"), or null. */
export function industryId(etf) {
  return etf ? `ind_${String(etf).trim().toLowerCase()}` : null;
}

/** 192(1): the chosen model's toggles in the model's order ([] for a model without toggles). */
export function toggleList(models, model, industry = null) {
  const base = (models && models[model]) || [];
  if (!TOGGLE_MODELS.includes(model) || !base.length) return [];
  const out = base.map((f) => ({ id: f.id, name: f.name, market: !!f.market, title: f.full_name || f.name }));
  const ind = industryId(industry);
  if (ind && INDUSTRY_MODELS.includes(model)) {
    out.push({ id: ind, name: `${String(industry).toUpperCase()} − SPY`, market: false,
      title: `Industry (${String(industry).toUpperCase()} − SPY), the stock's industry leg (decision 191(4.1))` });
  }
  return out;
}

/** The toggle boxes: every factor ticked unless it is in ui.off; the market marked. */
export function togglesHtml(models, ui, industry = null) {
  const list = toggleList(models, ui.model, industry);
  if (!list.length) return "";
  const off = new Set(ui.off || []);
  return `<span class="rg-toggles-label">Factors in this model:</span> ` + list.map((f) =>
    `<label class="check" data-card-factor="${escapeHtml(f.id)}"><input type="checkbox" data-toggle="${escapeHtml(f.id)}"` +
    `${off.has(f.id) ? "" : " checked"}> ${escapeHtml(f.name)}${f.market ? ' <span class="rg-unit">market</span>' : ""}</label>`
  ).join("");
}

/** The unticked list after one box changes; null when the change would untick every factor (refused: at least one). */
export function nextOff(off, id, checked, ids) {
  const set = new Set((off || []).filter((x) => ids.includes(x)));
  if (checked) set.delete(id); else set.add(id);
  if (ids.every((x) => set.has(x))) return null;
  return ids.filter((x) => set.has(x));               // the model's order
}

/** The unticked list kept only where it belongs to the model now shown (a model change starts with every factor ticked). */
export function keepOff(off, models, model, industry = null) {
  const ids = toggleList(models, model, industry).map((f) => f.id);
  const out = (off || []).filter((x) => ids.includes(x));
  return out.length === ids.length ? [] : out;
}

const ID_RE = /^[a-z0-9_]{1,40}$/;

/** Address items for the model and its subset: model (not "one"), off (the unticked factors), fac (the macro set). */
export function encodeModel(p, ui, macroDefault = []) {
  if (ui.model && ui.model !== "one") p.set("model", ui.model);
  if (ui.off && ui.off.length) p.set("off", ui.off.join(","));
  if (ui.model === "macro" && ui.factors && ui.factors.length && ui.factors.join(",") !== macroDefault.join(",")) {
    p.set("fac", ui.factors.join(","));
  }
  return p;
}

/** The address items read back (unknown or malformed items ignored). */
export function decodeModel(p, modelIds = []) {
  const out = {};
  const m = p.get("model");
  if (m && (!modelIds.length || modelIds.includes(m))) out.model = m;
  const list = (k) => (p.get(k) || "").split(",").filter((x) => ID_RE.test(x));
  const off = list("off"), fac = list("fac");
  if (off.length) out.off = off;
  if (fac.length) out.factors = fac;
  return out;
}
