// Decision 121 (L3-2b): the geometry views' drawing helpers (static/js/factors_geometry.js) and the 3D module's imports.

import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { toWorld, dot, planeWorld, ellipsoidAxes, ellipsoidFit, compassScale, geoWidth, bowlHeight, ticks, signed,
  THREE_URL, geoQuery, ellipsoidAxisLabel, coverageText, bowlScale } from "../../static/js/factors_geometry.js";

const close = (a, b, tol = 1e-12) => assert.ok(Math.abs(a - b) <= tol, `${a} vs ${b}`);

test("the plane's world transform keeps the residual orthogonal to the plane, and lengths", () => {
  // Basis coordinates as the API gives them: x₁ = (|x₁|, 0, 0), x₂ = (a, b, 0), y = (p, q, r), ŷ = (p, q, 0), ε = (0, 0, r).
  const draw = { x1: [0.8, 0, 0], x2: [0.3, 0.7, 0], y: [0.55, 0.42, 0.72], yhat: [0.55, 0.42, 0], resid: [0, 0, 0.72] };
  const w = planeWorld(draw);
  const eps = w.y.map((v, i) => v - w.yhat[i]);
  close(dot(eps, w.x1), 0); close(dot(eps, w.x2), 0); close(dot(eps, w.yhat), 0);
  close(Math.hypot(...w.y), Math.hypot(...draw.y));
  assert.deepEqual(w.residFrom, w.yhat);
  assert.equal(w.yhat[1], 0);                                        // ŷ on the floor (the plane is y = 0 in world)
  assert.deepEqual(toWorld([1, 2, 3]), [1, 3, 2]);
  close(Math.hypot(...w.x1), 1); close(Math.hypot(...w.x2), 1);   // the factor directions are drawn at unit length
});

test("the ellipsoid's drawn half-axes are c√λ times the fit scale; the c = 2 surface fits the radius", () => {
  const lam = [400, 25, 4];
  const vec = [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
  const s = ellipsoidFit(lam, 1);
  close(s, 1 / (2 * 20));
  const a1 = ellipsoidAxes(lam, vec, 1, s), a2 = ellipsoidAxes(lam, vec, 2, s);
  a1.forEach((a, i) => close(a.half, Math.sqrt(lam[i]) * s));
  a2.forEach((a, i) => close(a.half, 2 * Math.sqrt(lam[i]) * s));
  close(Math.max(...a2.map((a) => a.half)), 1);
});

test("the compass: one scale for both axes, origin at the centre, the largest value inside with a margin", () => {
  const sc = compassScale([{ x: 1.2, y: -0.4 }, { x: -0.3, y: 0.9 }], { x: 0.5, y: 0.5 }, 200);
  assert.deepEqual(sc.toPx(0, 0), [200, 200]);
  close(sc.max, 1.2 * 1.15);
  const [px, py] = sc.toPx(1.2, 0), [qx, qy] = sc.toPx(0, 1.2);
  close(px - 200, 200 - qy);                                          // same length on both axes
  assert.ok(px < 400 && qx === 200 && py === 200);
  assert.deepEqual(ticks(1.38).slice(0, 3), [-1, -0.5, 0]);
});

test("sizes, heights and signs", () => {
  assert.equal(geoWidth("S", 1000), 360);
  assert.equal(geoWidth("M", 1000), 560);
  assert.equal(geoWidth("L", 1000), 1000);
  // 155(6) (amends 121): L ≥ 560 px when the room allows; at 375 px within the room
  assert.ok(geoWidth("L", 1000) >= 560); assert.equal(geoWidth("L", 335), 335); assert.equal(geoWidth("L", 0), 560);
  assert.equal(geoWidth("M", 335), 335); assert.equal(geoWidth("S", 300), 300); assert.equal(geoWidth("M", 0), 560);   // 154: S and M within the room
  close(bowlHeight(50, 200), 0.4);
  assert.equal(signed(-0.0611, 4), "−0.0611");
  assert.equal(signed(0.0004, 2), "0.00");
});

test("the 3D module imports Three.js only from /static/vendor/three/ (through the import map)", () => {
  const js = readFileSync(new URL("../../static/js/factors_3d.js", import.meta.url), "utf8");
  const specs = [...js.matchAll(/^\s*import\s[^"']*["']([^"']+)["']/gm)].map((m) => m[1]);
  assert.deepEqual(specs.sort(), ["./factors_geometry.js", "/static/vendor/three/OrbitControls.js", "three"]);
  assert.ok(!/https?:\/\//.test(js));
  const html = readFileSync(new URL("../../static/factors.html", import.meta.url), "utf8");
  const map = JSON.parse(html.match(/<script type="importmap">([^<]+)<\/script>/)[1]);
  assert.deepEqual(map, { imports: { three: THREE_URL } });
  const page = readFileSync(new URL("../../static/js/factors.js", import.meta.url), "utf8");
  assert.ok(/await import\("\.\/factors_3d\.js"\)/.test(page) && !/^import[^\n]*factors_3d/m.test(page));   // lazy
});

test("122(4)(c): the scale toggle's request carries scale, and the axis labels switch to s.d.", () => {
  const g = { view: "ellipsoid", f1: "equity", f2: "real_yield", series: "ZN", a: "ES", b: "ZN", c: "CL", scale: "corr" };
  const base = "window=252&freq=daily&cl=true&mode=3&factor=equity&shock=-10&m=1.5";
  const q = new URLSearchParams(geoQuery(base, g));
  assert.equal(q.get("scale"), "corr");
  assert.equal(q.get("view"), "ellipsoid");
  assert.equal(q.get("mode"), null);
  assert.equal(new URLSearchParams(geoQuery(base, { ...g, scale: "cov" })).get("scale"), "cov");
  assert.equal(new URLSearchParams(geoQuery(base, { ...g, view: "bowl" })).get("scale"), null);
  assert.equal(ellipsoidAxisLabel(["ES", "ZN", "CL"], "corr"), "axes x, y, z = ES, ZN, CL (s.d.)");
  assert.equal(ellipsoidAxisLabel(["ES", "ZN", "CL"], "cov"), "axes x, y, z = ES, ZN, CL (% a year)");
  assert.equal(coverageText({ 1: { observed: 0.3466, normal: 0.19875 }, 2: { observed: 0.8008, normal: 0.73854 } }),
    "inside c = 1: 34.7% of points (normal 19.9%); inside c = 2: 80.1% of points (normal 73.9%)");
  // 124(3): the c = 3 tail row
  assert.equal(coverageText({ 1: { observed: 0.3466, normal: 0.19875 }, 2: { observed: 0.8008, normal: 0.73854 },
    3: { observed_outside: 0.0598, normal_outside: 0.029291 } }),
    "inside c = 1: 34.7% of points (normal 19.9%); inside c = 2: 80.1% of points (normal 73.9%); " +
    "outside c = 3: 6.0% of points (normal 2.9%)");
});

test("122(3): the bowl is drawn in the same ±2 box whatever its range", () => {
  assert.equal(bowlScale(2), 1);
  assert.equal(bowlScale(4) * 4, 2);
  assert.equal(bowlScale(4) * 0.8, 0.4);
  assert.equal(bowlScale(undefined), 1);
});
