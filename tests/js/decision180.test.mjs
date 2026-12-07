// Decision 180 (brief b2, Part 3): the Liquidity and credit section's pure parts.
import test from "node:test";
import assert from "node:assert/strict";
import { weeklyLines, dailyLines, srpSeries } from "../../static/js/liquidity_core.js";

const w = { total_assets: [6737.773], reserves_wed: [2911.233], reserves_avg: [2905.422], tga: [944.665],
            rrp_others: [0.876], proxy: [5792.232] };

test("weekly lines: the reserves toggle and the proxy", () => {
  const wed = weeklyLines(w, "wed"), avg = weeklyLines(w, "avg");
  assert.equal(wed[1].values[0], 2911.233);
  assert.equal(avg[1].values[0], 2905.422);
  assert.match(avg[1].label, /week average/);
  assert.equal(wed[4].values[0], 5792.232);
  assert.match(wed[4].label, /proxy/);
});

test("daily lines connect across the other calendar; the standing repo bars start at the facility", () => {
  const d = { dates: ["2021-07-28", "2021-07-29", "2021-07-30"], tga: [1, null, 3], on_rrp: [null, 2, 2],
              srp: [null, 0, 0.001], srp_first: "2021-07-29" };
  assert.ok(dailyLines(d).every((l) => l.connect && !l.bars));
  const s = srpSeries(d);
  assert.deepEqual(s.dates, ["2021-07-29", "2021-07-30"]);
  assert.deepEqual(s.lines[0].values, [0, 0.001]);
  assert.ok(s.lines[0].bars);
});
