// Decision 70(2): one re-scroll to the address anchor after every section has drawn (static/js/scroll_core.js).
// Run by pytest through tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { track, settled, rescrollOnce, untilStable, watchReader } from "../../static/js/scroll_core.js";

function fakeEl() {
  const el = { scrolls: 0, scrollIntoView() { el.scrolls += 1; } };
  return el;
}

test("with a hash: waits for the tracked loads, then scrolls exactly once", async () => {
  let release;
  const slow = new Promise((r) => { release = r; });
  track(slow);
  track(Promise.reject(new Error("a section failed")));     // a failed section does not block the scroll
  const el = fakeEl();
  const asked = [];
  const done = rescrollOnce("#slopes", (id) => { asked.push(id); return el; }, settled());
  await new Promise((r) => setTimeout(r, 5));
  assert.equal(el.scrolls, 0);                              // not before the slow section settles
  release();
  assert.equal(await done, true);
  assert.equal(el.scrolls, 1);
  assert.deepEqual(asked, ["slopes"]);
});

test("without a hash: nothing waits, looks or scrolls", async () => {
  let looked = false;
  const never = new Promise(() => {});                      // would hang if it were awaited
  assert.equal(await rescrollOnce("", () => { looked = true; return fakeEl(); }, never), false);
  assert.equal(await rescrollOnce("#", () => { looked = true; return fakeEl(); }, never), false);
  assert.equal(looked, false);
});

test("an unknown anchor scrolls nowhere", async () => {
  assert.equal(await rescrollOnce("#nowhere", () => null, Promise.resolve()), false);
});

test("untilStable waits for the height to stop changing, and gives up after maxMs", async () => {
  const heights = [100, 200, 300, 300, 300, 300];
  let i = 0;
  const sleep = async () => {};
  assert.equal(await untilStable(() => heights[Math.min(i++, heights.length - 1)], { sleep }), 300);
  let n = 0;
  const growing = () => (n += 1);                           // never settles
  assert.equal(await untilStable(growing, { sleep, step: 200, maxMs: 1000 }) > 0, true);
  assert.ok(n <= 7);                                        // 1 + 1000/200 checks at most
});

test("decision 80(4): no re-scroll once the reader has moved the page", async () => {
  const handlers = {};
  const readerMoved = watchReader((type, h) => { handlers[type] = h; });
  assert.deepEqual(Object.keys(handlers).sort(), ["keydown", "pointerdown", "touchstart", "wheel"]);
  const el = fakeEl();
  let release;
  const wait = new Promise((r) => { release = r; });
  const done = rescrollOnce("#slopes", () => el, wait, readerMoved);
  handlers.wheel();                                         // the reader scrolls while the sections draw
  release();
  assert.equal(await done, false);
  assert.equal(el.scrolls, 0);
  const el2 = fakeEl();                                     // an untouched page still scrolls
  assert.equal(await rescrollOnce("#slopes", () => el2, Promise.resolve(), watchReader(() => {})), true);
  assert.equal(el2.scrolls, 1);
});

test("decision 80(4): a malformed anchor is ignored without throwing", async () => {
  let looked = false;
  assert.equal(await rescrollOnce("#%E0%A4%A", () => { looked = true; return fakeEl(); }, Promise.resolve()), false);
  assert.equal(looked, false);
});
