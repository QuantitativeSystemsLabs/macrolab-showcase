// Decision 134(3): labels stay inside the plot box on the Factor betas chart and the ranked strip.
import { test } from "node:test";
import assert from "node:assert/strict";
import { placeLabels, stripRows, stripLeft, stripLabelBoxes, labelWidth } from "../../static/js/factors_geometry.js";

const inside = (b, box) => b.x >= box.x0 && b.y >= box.y0 && b.x + b.w <= box.x1 && b.y + b.h <= box.y1;

test("the GC strip: the row label fits inside the box (it was clipped at the left edge)", () => {
  const rows = stripRows([{ key: "GC", x: -0.044, se_x: 0.138, kind: "hollow", label: "GC (Gold left out)" }]);
  const left = stripLeft(rows);
  assert.ok(left > 70, `left margin widened: ${left}`);
  for (const b of stripLabelBoxes(rows, left)) assert.ok(b.x >= 0, `label box starts at ${b.x}`);
  // The old fixed 70 px margin clipped it.
  assert.ok(stripLabelBoxes(rows, 70)[0].x < 0);
});

test("chart labels: every shown or hover label box lies inside the plot box", () => {
  const box = { x0: 12, y0: 12, x1: 348, y1: 348 };
  const pts = [
    { key: "GC", px: 345, py: 20, w: labelWidth("GC (Gold left out)") },    // at the top-right corner
    { key: "ES", px: 14, py: 345, w: labelWidth("ES (Equity left out)") },  // at the bottom-left corner
    { key: "NQ", px: 180, py: 180, w: labelWidth("NQ") },
  ];
  const lab = placeLabels(pts, { bounds: box });
  lab.forEach((l, i) => {
    const p = pts[i];
    const b = { x: p.px + l.dx, y: p.py + l.dy - 12 + 2, w: p.w, h: 12 };
    assert.ok(inside(b, box), `${p.key}: ${JSON.stringify(b)}`);
  });
});

test("above the label limit every hover label is still clamped inside", () => {
  const box = { x0: 12, y0: 12, x1: 300, y1: 300 };
  const pts = Array.from({ length: 10 }, (_, i) => ({ key: `K${i}`, px: 298, py: 14 + i, w: 60 }));
  for (const [i, l] of placeLabels(pts, { bounds: box }).entries()) {
    assert.ok(l.hidden);
    const b = { x: pts[i].px + l.dx, y: pts[i].py + l.dy - 10, w: 60, h: 12 };
    assert.ok(inside(b, box), JSON.stringify(b));
  }
});

test("without bounds the earlier placement is unchanged", () => {
  const l = placeLabels([{ key: "A", px: 100, py: 100 }]);
  assert.deepEqual(l, [{ key: "A", dx: 6, dy: -6, hidden: false }]);
});
