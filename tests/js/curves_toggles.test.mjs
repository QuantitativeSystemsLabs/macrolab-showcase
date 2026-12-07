// /curves overlay toggles (static/js/curves_toggles.js, decision 66(3)): saved and restored, off by default.
// Run by pytest through tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { loadToggles, saveToggle, TOGGLE_KEYS, CPI_MODE_KEY } from "../../static/js/curves_toggles.js";

function fakeStorage() {
  const m = new Map();
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), m };
}

test("defaults: all off and CPI as known when nothing is saved", () => {
  assert.deepEqual(loadToggles(fakeStorage()), { policy: false, cpi: false, real: false, cpiMode: "as-known" });
});

test("all three toggles and the CPI mode are restored after a reload", () => {
  const s = fakeStorage();
  for (const k of ["policy", "cpi", "real"]) assert.equal(saveToggle(s, k, true), true);
  saveToggle(s, "cpiMode", "revised");
  assert.deepEqual(loadToggles(s), { policy: true, cpi: true, real: true, cpiMode: "revised" });   // a new page load
  saveToggle(s, "cpi", false);
  assert.equal(loadToggles(s).cpi, false);
  assert.equal(s.m.get(TOGGLE_KEYS.real), "1");
  assert.equal(s.m.get(CPI_MODE_KEY), "revised");
});

test("storage that throws or holds junk means off", () => {
  const broken = { getItem() { throw new Error("blocked"); }, setItem() { throw new Error("blocked"); } };
  assert.deepEqual(loadToggles(broken), { policy: false, cpi: false, real: false, cpiMode: "as-known" });
  assert.equal(saveToggle(broken, "policy", true), false);
  const s = fakeStorage();
  s.setItem(TOGGLE_KEYS.policy, "yes");
  s.setItem(CPI_MODE_KEY, "nowcast");
  assert.deepEqual(loadToggles(s), { policy: false, cpi: false, real: false, cpiMode: "as-known" });
});

import { loadSlopePrefs, saveSlopePrefs, defaultSlopePrefs, SLOPE_KEY } from "../../static/js/curves_toggles.js";

test("slopes: defaults native, W 20, all five countries (France: decision 101(9))", () => {
  assert.deepEqual(loadSlopePrefs(fakeStorage()), { basis: "native", w: 20, countries: ["us", "uk", "de", "jp", "fr"] });
  assert.deepEqual(defaultSlopePrefs(), { basis: "native", w: 20, countries: ["us", "uk", "de", "jp", "fr"] });
  const old = fakeStorage();                                 // saved before France existed: France starts shown
  old.setItem(SLOPE_KEY, JSON.stringify({ basis: "native", w: 20, countries: ["us", "jp"] }));
  assert.deepEqual(loadSlopePrefs(old).countries, ["us", "jp", "fr"]);
});

test("slopes: basis, W and countries are restored; junk falls back per field", () => {
  const s = fakeStorage();
  assert.equal(saveSlopePrefs(s, { basis: "comparison", w: 120, countries: ["jp", "us"] }), true);
  assert.deepEqual(loadSlopePrefs(s), { basis: "comparison", w: 120, countries: ["us", "jp"] });   // kept in fixed order
  s.setItem(SLOPE_KEY, JSON.stringify({ basis: "forward", w: 7, countries: ["it"] }));
  assert.deepEqual(loadSlopePrefs(s), { basis: "native", w: 20, countries: ["us", "uk", "de", "jp", "fr"] });
  s.setItem(SLOPE_KEY, "{not json");
  assert.deepEqual(loadSlopePrefs(s), defaultSlopePrefs());
  const broken = { getItem() { throw new Error("blocked"); }, setItem() { throw new Error("blocked"); } };
  assert.deepEqual(loadSlopePrefs(broken), defaultSlopePrefs());
  assert.equal(saveSlopePrefs(broken, defaultSlopePrefs()), false);
});
