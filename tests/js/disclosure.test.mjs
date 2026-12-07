// Decision 83, L2-8 step 1: source and methodology disclosures, closed by default, remembered per section
// (static/js/disclosure.js). Run by pytest through tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { STORE_KEY, readOpen, saveOpen, disclosure } from "../../static/js/disclosure.js";

function memStore() {
  const m = new Map();
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), m };
}

test("closed by default; open once this browser opened the section", () => {
  const s = memStore();
  const closed = disclosure("cv-source", "Source", "<p>x</p>", s);
  assert.match(closed, /^<details class="how disc" data-disc="cv-source"><summary>Source<\/summary><p>x<\/p><\/details>$/);
  saveOpen(s, "cv-source", true);
  assert.match(disclosure("cv-source", "Source", "<p>x</p>", s), /data-disc="cv-source" open>/);
  assert.doesNotMatch(disclosure("pol-source", "Source", "", s), / open>/);     // per section
  saveOpen(s, "cv-source", false);
  assert.deepEqual(readOpen(s), {});
});

test("works without storage and survives broken storage", () => {
  assert.doesNotMatch(disclosure("a", "Methodology", "", null), / open>/);
  const broken = { getItem() { throw new Error("denied"); }, setItem() { throw new Error("denied"); } };
  assert.deepEqual(readOpen(broken), {});
  saveOpen(broken, "a", true);                                                  // no throw
  const junk = memStore();
  junk.setItem(STORE_KEY, "not json");
  assert.deepEqual(readOpen(junk), {});
  junk.setItem(STORE_KEY, "[1,2]");
  assert.deepEqual(readOpen(junk), {});
});
