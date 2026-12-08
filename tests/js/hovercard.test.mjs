// Decision 193(2): the hover card's placement and content (static/js/hovercard_core.js).
import test from "node:test";
import assert from "node:assert/strict";
import { placeCard, overlaps, cardWidth, cardContent, wrapLabels, GAP, MARGIN, MAX_WIDTH } from "../../static/js/hovercard_core.js";

const view = { width: 1400, height: 900 };
const card = { width: 360, height: 120 };
const box = (p, c) => ({ left: p.left, top: p.top, right: p.left + c.width, bottom: p.top + (p.maxHeight ?? c.height) });
const inside = (b, v) => b.left >= MARGIN && b.top >= MARGIN && b.right <= v.width - MARGIN && b.bottom <= v.height - MARGIN;

test("below the term, at least the gap away", () => {
  const term = { left: 200, top: 100, right: 260, bottom: 118 };
  const p = placeCard(term, card, view);
  assert.equal(p.side, "below");
  assert.ok(p.top - term.bottom >= GAP);
  assert.equal(p.left, 200);
  assert.ok(!overlaps(box(p, card), term) && inside(box(p, card), view));
});

test("flipped above when there is no room below", () => {
  const term = { left: 200, top: 840, right: 260, bottom: 858 };
  const p = placeCard(term, card, view);
  assert.equal(p.side, "above");
  assert.ok(term.top - (p.top + card.height) >= GAP);
  assert.ok(!overlaps(box(p, card), term) && inside(box(p, card), view));
});

test("shifted inside the window at each edge, never covering the term", () => {
  const cases = [
    { left: 1380, top: 100, right: 1396, bottom: 118 },   // right edge
    { left: 2, top: 100, right: 40, bottom: 118 },        // left edge
    { left: 1380, top: 880, right: 1396, bottom: 896 },   // bottom-right corner
    { left: 600, top: 4, right: 640, bottom: 20 },        // top edge
  ];
  for (const term of cases) {
    const p = placeCard(term, card, view);
    const b = box(p, card);
    assert.ok(inside(b, view), JSON.stringify({ term, p }));
    assert.ok(!overlaps(b, term), JSON.stringify({ term, p }));
  }
});

test("a card taller than either side's room is capped on the roomier side, still clear of the term", () => {
  const tall = { width: 360, height: 800 };
  const term = { left: 100, top: 400, right: 140, bottom: 418 };
  const p = placeCard(term, tall, view);
  assert.ok(p.maxHeight !== null && p.maxHeight < 800);
  const b = box(p, tall);
  assert.ok(inside(b, view) && !overlaps(b, term));
});

test("width at most 360 px, and narrower on a small window", () => {
  assert.equal(cardWidth(1400), MAX_WIDTH);
  assert.equal(cardWidth(300), 300 - 2 * MARGIN);
  const p = placeCard({ left: 260, top: 100, right: 290, bottom: 118 }, { width: cardWidth(300), height: 100 }, { width: 300, height: 700 });
  assert.ok(p.left >= MARGIN && p.left + cardWidth(300) <= 300 - MARGIN);
});

test("content from attributes or from the factor catalog", () => {
  const cards = { factors: { etf_lowvol: { head: "Low volatility (USMV − SPY)", body: "b", built: "B" } },
                  tickers: { USMV: { head: "USMV: x", body: "y", first: "2011-10-20" } } };
  assert.equal(cardContent({ cardFactor: "etf_lowvol" }, cards).built, "B");
  assert.equal(cardContent({ cardTicker: "USMV" }, cards).first, "2011-10-20");
  assert.deepEqual(cardContent({ cardHead: "VaR", cardBody: "value at risk" }, null),
                   { head: "VaR", body: "value at risk", built: "", source: "" });
  assert.equal(cardContent({}, cards), null);
});

test("factor-set labels wrapped as whole tokens, longest first, never overlapping", () => {
  const parts = wrapLabels("Factor set: ETF factor proxies: Market (SPY), Low volatility (Yahoo adjusted closes)",
    [{ text: "Market (SPY)", factor: "spy" }, { text: "SPY", ticker: "SPY" }, { text: "Low volatility", factor: "etf_lowvol" }]);
  const wrapped = parts.filter((p) => p.factor || p.ticker).map((p) => p.text);
  assert.deepEqual(wrapped, ["Market (SPY)", "Low volatility"]);
  assert.equal(parts.map((p) => p.text).join(""), "Factor set: ETF factor proxies: Market (SPY), Low volatility (Yahoo adjusted closes)");
  assert.deepEqual(wrapLabels("SPYX and XSPY", [{ text: "SPY", ticker: "SPY" }]), [{ text: "SPYX and XSPY" }]);
});
