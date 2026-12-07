// Decision 129 C1 (and 127 A1): after forgetOpenState() every disclosure is drawn closed and nothing is read from or
// written to storage, whatever this browser opened before.
import { test } from "node:test";
import assert from "node:assert/strict";
import { disclosure, sourceDisclosure, forgetOpenState, STORE_KEY } from "../../static/js/disclosure.js";

test("forgetOpenState: closed drawers, no storage", () => {
  const mem = new Map([[STORE_KEY, JSON.stringify({ "cv-source": true })]]);
  globalThis.window = { localStorage: { getItem: (k) => mem.get(k) ?? null, setItem: (k, v) => mem.set(k, v) } };
  assert.match(disclosure("cv-source", "Source", "<p>x</p>"), /data-disc="cv-source" open>/);   // remembered before
  forgetOpenState();
  assert.match(disclosure("cv-source", "Source", "<p>x</p>"), /data-disc="cv-source">/);
  assert.doesNotMatch(sourceDisclosure("cv-source", "us", "<p>x</p>"), /\bopen\b/);
  delete globalThis.window;
});
