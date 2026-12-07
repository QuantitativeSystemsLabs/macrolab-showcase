// The derivation popup card (3b rule 6): opens over the page, closes on Esc, a click outside, or ×.

import { DEFINITIONS } from "./definitions.js";
import { escapeHtml } from "./format.js";

const backdrop = () => document.getElementById("popup");
let lastFocus = null;
let openId = null;

export function renderTex(el, tex) {
  if (window.katex) {
    window.katex.render(tex, el, { displayMode: true, throwOnError: false, output: "htmlAndMathml" });
  } else {
    el.textContent = tex; // KaTeX failed to load: show the TeX source rather than nothing
  }
}

/** ctx: { js, data, metric, valueText, P, q, dates, startDate, unit } */
export function openPopup(id, ctx) {
  const def = DEFINITIONS[id](ctx);
  const body = document.getElementById("popup-body");
  body.dataset.where = id;                 // decision 172(6): the metric's symbols (static/js/symbols.js)
  const extras = (def.extras || []).map((x, i) => `
      <div class="popup-extra">
        <h3>${escapeHtml(x.title)}</h3>
        ${x.tex ? `<div class="tex" data-extra="${i}"></div>` : ""}
        ${x.text ? `<p>${escapeHtml(x.text)}</p>` : ""}
      </div>`).join("");
  body.innerHTML = `
    <p class="popup-kicker">${ctx.edited ? '<span class="edited-badge">Edited</span> ' : ""}${escapeHtml(ctx.data.view === "daily" ? "Daily" : "Monthly")} · N = ${ctx.js.n}</p>
    <p class="popup-window">Window: ${escapeHtml(ctx.data.window.start)} to ${escapeHtml(ctx.data.window.end)}${ctx.data.window.custom ? " (chosen period)" : ""} · N = ${ctx.js.n}${ctx.subYearLabel ? ` · ${escapeHtml(ctx.subYearLabel)}` : ""}</p>
    <h2 id="popup-title">${escapeHtml(ctx.metric.label)} <span class="popup-value">${ctx.valueText}</span></h2>
    <h3>Formula</h3>
    <div class="tex" id="tex-formula"></div>
    <h3>With the numbers on this page</h3>
    <div class="tex" id="tex-substituted"></div>
    <p class="popup-text">${escapeHtml(def.explanation)}</p>
    ${extras}
    <h3>Conventions</h3>
    <ul class="popup-conventions">${def.conventions.map((c) => `<li>${escapeHtml(c)}</li>`).join("")}</ul>`;
  renderTex(body.querySelector("#tex-formula"), def.formula);
  renderTex(body.querySelector("#tex-substituted"), def.substituted);
  (def.extras || []).forEach((x, i) => {
    const el = body.querySelector(`[data-extra="${i}"]`);
    if (el) renderTex(el, x.tex);
  });

  const el = backdrop();
  if (el.hidden) lastFocus = document.activeElement;
  el.hidden = false;
  openId = id;
  document.getElementById("popup-close").focus();
}

export function closePopup() {
  const el = backdrop();
  if (el.hidden) return;
  el.hidden = true;
  openId = null;
  if (lastFocus && lastFocus.focus) lastFocus.focus();
}

export function currentPopup() {
  return openId;
}

export function initPopup() {
  document.getElementById("popup-close").addEventListener("click", closePopup);
  backdrop().addEventListener("click", (e) => { if (e.target === backdrop()) closePopup(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closePopup(); });
}
