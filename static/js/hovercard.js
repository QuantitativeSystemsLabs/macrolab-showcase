// Decision 193(2): one shared hover card for every in-scope term on every page, in place of the browser's own tooltip
// (which clips at the window's edge and cannot be styled). A term is any element carrying
//   data-card-head / data-card-body / data-card-built / data-card-source   (the card's text, e.g. a glossary term), or
//   data-card-factor="<factor id>" / data-card-ticker="<TICKER>"           (the card from the factor catalog, decision
//                                                                           193(3), served at /api/returns/factor-cards).
// Anchored to the term (hovercard_core.placeCard), opened after 150 ms on hover and at once on keyboard focus, kept open
// while the pointer moves onto the card, closed on leaving both, on Escape, or on scrolling; one card at a time,
// announced through aria-describedby. Loaded on every page by the shared header.

import { placeCard, cardWidth, cardContent, wrapLabels, OPEN_MS, CLOSE_MS } from "./hovercard_core.js";

const SEL = "[data-card-head], [data-card-body], [data-card-factor], [data-card-ticker]";
const ID = "ml-hovercard";
let card = null, current = null, openTimer = 0, closeTimer = 0, cards = null, cardsPromise = null;

function loadCards() {
  if (!cardsPromise) {
    cardsPromise = fetch("/api/returns/factor-cards").then((r) => (r.ok ? r.json() : null)).catch(() => null)
      .then((j) => { cards = j; return j; });
  }
  return cardsPromise;
}

function ensureCard() {
  if (card) return card;
  card = document.createElement("div");
  card.id = ID;
  card.className = "ml-hovercard no-gloss";          // the glossary never rewrites the card's own text
  card.setAttribute("role", "tooltip");
  card.hidden = true;
  card.addEventListener("pointerenter", () => clearTimeout(closeTimer));
  card.addEventListener("pointerleave", (e) => { if (!(current && current.contains(e.relatedTarget))) scheduleClose(); });
  document.body.append(card);
  return card;
}

function render(c) {
  const el = ensureCard();
  el.replaceChildren();
  const head = document.createElement("strong");
  head.className = "hc-head";
  head.textContent = c.head || "";
  el.append(head);
  if (c.body) {
    const p = document.createElement("p");
    p.className = "hc-body";
    p.textContent = c.body;
    el.append(p);
  }
  for (const [key, label] of [["built", "Built as"], ["source", "Source"], ["first", "First close"]]) {
    if (!c[key]) continue;
    const p = document.createElement("p");
    p.className = "hc-line";
    const b = document.createElement("span");
    b.className = "hc-label";
    b.textContent = `${label}: `;
    p.append(b, document.createTextNode(c[key]));
    el.append(p);
  }
}

function position(target) {
  const el = ensureCard();
  const view = { width: document.documentElement.clientWidth, height: document.documentElement.clientHeight };
  el.style.maxHeight = "";
  el.style.width = `${cardWidth(view.width)}px`;
  el.style.left = "0px";
  el.style.top = "0px";
  el.hidden = false;
  el.style.visibility = "hidden";
  const r = target.getBoundingClientRect();
  const box = el.getBoundingClientRect();
  const p = placeCard({ left: r.left, top: r.top, right: r.right, bottom: r.bottom },
                      { width: box.width, height: box.height }, view);
  el.style.left = `${p.left}px`;
  el.style.top = `${p.top}px`;
  if (p.maxHeight !== null) el.style.maxHeight = `${p.maxHeight}px`;
  el.dataset.side = p.side;
  el.style.visibility = "";
}

async function open(target) {
  clearTimeout(closeTimer);
  const d = target.dataset;
  if ((d.cardFactor || d.cardTicker) && !cards) await loadCards();
  const c = cardContent(d, cards);
  if (!c || !target.isConnected) return;
  if (current && current !== target) close();
  current = target;
  render(c);
  position(target);
  target.setAttribute("aria-describedby", ID);
}

export function close() {
  clearTimeout(openTimer);
  clearTimeout(closeTimer);
  if (card) card.hidden = true;
  if (current) current.removeAttribute("aria-describedby");
  current = null;
}

function scheduleClose() {
  clearTimeout(closeTimer);
  closeTimer = setTimeout(close, CLOSE_MS);
}

function start() {
  document.addEventListener("pointerover", (e) => {
    const t = e.target.closest && e.target.closest(SEL);
    if (card && card.contains(e.target)) return;
    if (!t) return;
    clearTimeout(closeTimer);
    if (t === current) return;
    clearTimeout(openTimer);
    openTimer = setTimeout(() => open(t), OPEN_MS);
  });
  document.addEventListener("pointerout", (e) => {
    const t = e.target.closest && e.target.closest(SEL);
    if (!t) return;
    const to = e.relatedTarget;
    if (to && (t.contains(to) || (card && card.contains(to)))) return;
    clearTimeout(openTimer);
    if (t === current) scheduleClose();
  });
  document.addEventListener("focusin", (e) => {
    const t = e.target.closest && e.target.closest(SEL);
    if (t) open(t);
  });
  document.addEventListener("focusout", (e) => {
    const t = e.target.closest && e.target.closest(SEL);
    if (t && t === current) scheduleClose();
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && current) close(); });
  window.addEventListener("scroll", (e) => {                 // the page moved: the anchor moved; the card's own scroll is fine
    if (current && !(card && (e.target === card || card.contains(e.target)))) close();
  }, { passive: true, capture: true });
  window.addEventListener("resize", () => { if (current) close(); });
}

if (typeof document !== "undefined" && typeof window !== "undefined" && !window.__hovercard) {
  window.__hovercard = true;
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
}

/** Decision 193(1): the factor-set line's factor names (the result's factors) and ETF tickers as card terms. */
export async function decorateFactorSet(el, ids) {
  if (!el) return;
  const text = el.textContent;
  const c = await loadCards();
  if (!c || !el.isConnected || el.textContent !== text) return;
  const labels = (ids || []).filter((id) => c.factors[id]).map((id) => ({ text: c.factors[id].short, factor: id }))
    .concat(Object.keys(c.tickers).map((t) => ({ text: t, ticker: t })));
  const frag = document.createDocumentFragment();
  for (const p of wrapLabels(text, labels)) {
    if (!p.factor && !p.ticker) { frag.append(document.createTextNode(p.text)); continue; }
    const s = document.createElement("span");
    s.className = "hc-term";
    if (p.factor) s.dataset.cardFactor = p.factor; else s.dataset.cardTicker = p.ticker;
    s.tabIndex = 0;
    s.textContent = p.text;
    frag.append(s);
  }
  el.replaceChildren(frag);
}

/** Decision 193(3): every ETF ticker in the text under `root` (the toggles, the coefficient names) as a ticker card,
 *  inside the factor's own card; form fields and existing card terms' own tickers are left as they are. */
export async function decorateTickers(root) {
  if (!root) return;
  const c = await loadCards();
  if (!c || !root.isConnected) return;
  const labels = Object.keys(c.tickers).map((t) => ({ text: t, ticker: t }));
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode: (t) => (/[A-Z]{2}/.test(t.data) && !t.parentNode.closest("[data-card-ticker], input, select, option, abbr")
      ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT),
  });
  const nodes = [];
  for (let t = walker.nextNode(); t; t = walker.nextNode()) nodes.push(t);
  for (const t of nodes) {
    const parts = wrapLabels(t.data, labels);
    if (parts.length === 1 && !parts[0].ticker) continue;
    const frag = document.createDocumentFragment();
    for (const p of parts) {
      if (!p.ticker) { frag.append(document.createTextNode(p.text)); continue; }
      const s = document.createElement("span");
      s.className = "hc-term";
      s.dataset.cardTicker = p.ticker;
      s.tabIndex = 0;
      s.textContent = p.text;
      frag.append(s);
    }
    t.replaceWith(frag);
  }
}
