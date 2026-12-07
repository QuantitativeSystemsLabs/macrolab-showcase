// Decision 70(2): /curves#<section> lands on that section. The sections load their data separately and grow as they
// draw, which pushes the anchor down after the first scroll; so the page scrolls once more after every tracked load has
// settled. A single re-scroll, no loop. Pure (no DOM), tested in Node.

const pending = [];

/** Register a section's loading promise; returns it unchanged. */
export function track(p) {
  pending.push(Promise.resolve(p));
  return p;
}

/** A promise that settles when every load tracked so far has settled (failures included). */
export function settled() {
  return Promise.allSettled(pending.slice());
}

/** Resolves once `height()` has stayed the same for `quiet` consecutive checks `step` ms apart (charts finish drawing
 *  after their data arrives), or after `maxMs`. Only waits; it never scrolls. */
export async function untilStable(height, { step = 200, quiet = 2, maxMs = 6000,
  sleep = (ms) => new Promise((r) => setTimeout(r, ms)) } = {}) {
  let last = height();
  let same = 0;
  for (let t = 0; t < maxMs && same < quiet; t += step) {
    await sleep(step);
    const h = height();
    same = h === last ? same + 1 : 0;
    last = h;
  }
  return last;
}

/** Decision 80(4): has the reader moved the page since it loaded? A wheel, touch, key or pointer event counts. (The
 *  scroll position alone cannot tell: the browser's own anchor jump and the macro-panel scroll move it too.)
 *  `add(type, handler)` registers a listener, for example `(t, h) => addEventListener(t, h, { passive: true })`. */
export function watchReader(add) {
  let moved = false;
  for (const type of ["wheel", "touchstart", "keydown", "pointerdown"]) add(type, () => { moved = true; });
  return () => moved;
}

/** After `wait` settles, scroll once to the element named by `hash` ("#slopes"). Without a hash nothing waits, looks
 *  or scrolls; a malformed hash ("#%E0%A4%A") is ignored; if the reader has moved the page meanwhile
 *  (`readerMoved()`), nothing scrolls (decision 80(4)). Returns true when it scrolled. */
export async function rescrollOnce(hash, find, wait, readerMoved = () => false) {
  if (!hash || hash.length < 2) return false;
  let id;
  try { id = decodeURIComponent(hash.slice(1)); } catch { return false; }
  await Promise.allSettled([wait]);
  if (readerMoved()) return false;
  const el = find(id);
  if (!el) return false;
  el.scrollIntoView({ block: "start" });
  return true;
}

/** Decision 107(9): the index of the section link to highlight: the last section whose top has passed the bottom of
 *  the pinned link row (with 48 px for an anchor jump's scroll margin); the first section above them all. */
export function activeSection(tops, rowBottom) {
  let cur = 0;
  tops.forEach((t, i) => { if (t !== null && t <= rowBottom + 48) cur = i; });
  return cur;
}
