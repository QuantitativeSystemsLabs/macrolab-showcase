// L2-8 step 2 (decision 84): shared pins on the country charts, colour by slot, the pin cache and bounded fetching
// (static/js/chart_core.js), and the yearly-total tooltip (84(7), static/js/matrix.js). Run by pytest via test_parity.

import { test } from "node:test";
import assert from "node:assert/strict";

import { MAX_PINS, pinStyle, addSlotPin, removePin, pinKey, missingPins, mapLimit, addPin }
  from "../../static/js/chart_core.js";
import { totalTitle } from "../../static/js/matrix.js";

test("five pins, each slot its own colour; pins are solid (decision 93(1))", () => {
  assert.equal(MAX_PINS, 5);
  const styles = Array.from({ length: MAX_PINS }, (_, i) => pinStyle(i));
  assert.equal(new Set(styles.map((s) => s.color)).size, MAX_PINS);
  assert.ok(styles.every((s) => s.dash === null));
  assert.throws(() => pinStyle(MAX_PINS), RangeError);
  assert.throws(() => pinStyle(-1), RangeError);
});

test("a pin keeps its slot (and colour) when another is removed; freed slots are reused", () => {
  let pins = [];
  for (const d of ["2025-11-20", "2026-05-20", "2026-08-20"]) pins = addSlotPin(pins, d).pins;
  assert.deepEqual(pins.map((p) => p.slot), [0, 1, 2]);
  pins = removePin(pins, "2026-05-20");
  assert.deepEqual(pins, [{ date: "2025-11-20", slot: 0 }, { date: "2026-08-20", slot: 2 }]);
  assert.equal(pinStyle(pins[1].slot).color, "var(--pin-3)");                  // unchanged
  pins = addSlotPin(pins, "2026-01-02").pins;
  assert.equal(pins.at(-1).slot, 1);                                            // the freed slot
});

test("cap 5 and duplicate refusal", () => {
  let pins = [];
  for (let i = 1; i <= 5; i += 1) pins = addSlotPin(pins, `2026-0${i}-01`).pins;
  assert.equal(pins.length, 5);
  assert.deepEqual(addSlotPin(pins, "2026-07-01"), { pins, added: false, reason: "at most 5 pins" });
  assert.equal(addSlotPin(pins, "2026-01-01").reason, "already pinned");
  assert.equal(addPin(["a"], "b", MAX_PINS).added, true);                       // the comparison's helper unchanged
});

test("cache key and no refetch: only missing (country, date) pairs are fetched", async () => {
  assert.equal(pinKey("us", "2026-05-20"), "us|2026-05-20");
  const pins = [{ date: "2025-11-20", slot: 0 }, { date: "2026-05-20", slot: 1 }, { date: "2026-08-20", slot: 2 }];
  const cache = new Map();
  const countries = ["us", "de", "uk", "jp"];
  let sent = 0;
  let running = 0;
  let peak = 0;
  const fetchOne = async ({ country, date }) => {
    sent += 1; running += 1; peak = Math.max(peak, running);
    await new Promise((r) => setTimeout(r, 2));
    running -= 1;
    cache.set(pinKey(country, date), { date });
  };
  await mapLimit(missingPins(countries, pins, cache), 4, fetchOne);
  assert.equal(sent, 12);
  assert.ok(peak <= 4 && peak > 1);                                             // parallel, bounded
  await mapLimit(missingPins(countries, pins, cache), 4, fetchOne);
  assert.equal(sent, 12);                                                       // a re-render fetches nothing
  const more = [...pins, { date: "2026-01-02", slot: 3 }];
  await mapLimit(missingPins(countries, more, cache), 4, fetchOne);
  assert.equal(sent, 16);                                                       // only the new pin, 4 countries
});

test("84(7): the yearly total's tooltip", () => {
  assert.equal(totalTitle(0.20257, "20.27", 2, 10),
    "10 months compounded (partial year) · Compounded 20.26 % · printed YTD 20.27 % · difference −0.01 pp");
  assert.equal(totalTitle(0.120453, "12.04", 2, 12), "Compounded 12.05 % · printed YTD 12.04 % · difference +0.01 pp");
  assert.equal(totalTitle(0.1, undefined, 1, 12), "");                           // no printed YTD: as before
  assert.equal(totalTitle(0.1, undefined, 1, 7), "7 months compounded (partial year)");
});
