// Decision 146(3): the Regression model section opens on NQ; an address naming an instrument wins; Reset restores NQ;
// an instrument saved in this browser before 146 (ES, the old default) is not carried over.
import { test } from "node:test";
import assert from "node:assert/strict";

import { l32Defaults, sanitizeL32, encodeL32, decodeL32, exposureQuery, DEFAULT_EX, EX_VERSION } from "../../static/js/factors_l32_core.js";

test("146(3): the default instrument is NQ, the address overrides it, Reset restores it", () => {
  assert.equal(DEFAULT_EX, "NQ");
  const d = l32Defaults();
  assert.equal(d.ex, "NQ");
  assert.equal(encodeL32(d).get("ex"), null);                           // the default: not in the address
  const q = new URLSearchParams(exposureQuery("window=252", d));
  assert.deepEqual([q.get("series"), q.get("fs")], ["NQ", "equity"]);   // the default page's exposure call
  assert.equal(decodeL32("?ex=6B").ex, "6B");                           // an address naming an instrument wins
  assert.equal(decodeL32("?fs=equity,dollar").ex, "NQ");                // an address without ex: NQ
  assert.equal(encodeL32({ ...d, ex: "ES" }).get("ex"), "ES");
  // Reset (l32Defaults) restores NQ after any choice
  assert.equal(l32Defaults().ex, "NQ");
  // saved in this browser: before 146 not carried over; since 146 kept
  assert.equal(sanitizeL32({ ex: "ES" }).ex, "NQ");
  assert.equal(sanitizeL32({ ex: "ZN", exv: EX_VERSION }).ex, "ZN");
});
