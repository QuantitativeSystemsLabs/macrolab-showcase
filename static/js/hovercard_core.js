// Decision 193(2): the hover card's pure parts (Node-tested in tests/js/hovercard.test.mjs). The card is anchored to the
// term, not the pointer: below it with a gap of at least GAP px, above it when there is no room below, always wholly
// inside the window (shifted left or up as needed), never covering the term.

export const GAP = 8;          // px between the term and the card
export const MARGIN = 6;       // px kept clear of the window's edges
export const MAX_WIDTH = 360;  // px
export const OPEN_MS = 150;    // the card opens after this delay
export const CLOSE_MS = 120;   // grace for moving the pointer from the term onto the card

/** The card's width for a window `viewW` px wide. */
export function cardWidth(viewW) {
  return Math.max(120, Math.min(MAX_WIDTH, viewW - 2 * MARGIN));
}

/**
 * Where the card goes. term: the term's box {left, top, right, bottom} in window coordinates; card: {width, height};
 * view: {width, height}. Returns {left, top, side: "below" | "above", maxHeight} in window coordinates: below when the
 * card fits there, else above when it fits there, else on the roomier side with its height capped (the card scrolls),
 * so it never covers the term; left starts at the term's left edge and is shifted to stay inside the window.
 */
export function placeCard(term, card, view, gap = GAP, margin = MARGIN) {
  const below = view.height - margin - (term.bottom + gap);   // room for the card below the term
  const above = term.top - gap - margin;                       // room above it
  let side, top, maxHeight = null;
  if (card.height <= below) { side = "below"; top = term.bottom + gap; }
  else if (card.height <= above) { side = "above"; top = term.top - gap - card.height; }
  else if (below >= above) { side = "below"; top = term.bottom + gap; maxHeight = Math.max(0, below); }
  else { side = "above"; maxHeight = Math.max(0, above); top = term.top - gap - maxHeight; }
  const width = Math.min(card.width, view.width - 2 * margin);
  const left = Math.max(margin, Math.min(term.left, view.width - margin - width));
  return { left, top, side, maxHeight };
}

/** True when two boxes overlap (used by the tests: the card never covers the term). */
export function overlaps(a, b) {
  return a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
}

/** The card's lines from an element's data attributes, or from a catalog entry for data-card-factor / data-card-ticker. */
export function cardContent(data, cards) {
  if (data.cardFactor && cards && cards.factors && cards.factors[data.cardFactor]) return cards.factors[data.cardFactor];
  if (data.cardTicker && cards && cards.tickers && cards.tickers[data.cardTicker]) return cards.tickers[data.cardTicker];
  if (data.cardHead || data.cardBody) {
    return { head: data.cardHead || "", body: data.cardBody || "", built: data.cardBuilt || "", source: data.cardSource || "" };
  }
  return null;
}

const escRe = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/**
 * Decision 193(1): split a line of text (the factor-set line) into [{text}] and [{text, factor}] / [{text, ticker}]
 * parts: each label a whole token, the longest first, never overlapping. labels: [{text, factor}] or [{text, ticker}].
 */
export function wrapLabels(text, labels) {
  const list = (labels || []).filter((l) => l && l.text).sort((a, b) => b.text.length - a.text.length);
  if (!list.length || !text) return [{ text: text || "" }];
  const byText = new Map(list.map((l) => [l.text, l]));
  const re = new RegExp(`(?<![A-Za-z0-9])(?:${list.map((l) => escRe(l.text)).join("|")})(?![A-Za-z0-9])`, "g");
  const out = [];
  let last = 0;
  for (let m = re.exec(text); m; m = re.exec(text)) {
    if (m.index > last) out.push({ text: text.slice(last, m.index) });
    out.push({ ...byText.get(m[0]), text: m[0] });
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push({ text: text.slice(last) });
  return out;
}
