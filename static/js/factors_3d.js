// Lab 3, L3-2b (decision 121(4)): the 3D geometry views (regression plane, variance bowl, covariance ellipsoid), drawn
// with the vendored Three.js (121(3)). This module is imported only when a 3D tab is opened (lazy), and it imports
// Three.js only through the page's import map ("three" -> /static/vendor/three/three.module.js) and OrbitControls from
// /static/vendor/three/: no network request beyond MacroLab's own server.

import * as THREE from "three";
import { OrbitControls } from "/static/vendor/three/OrbitControls.js";
import { planeWorld, ellipsoidAxes, ellipsoidFit, bowlHeight, bowlScale, presetCamera, planeAxisName } from "./factors_geometry.js";

const INK = 0x1a1816, MUTED = 0x9c958e, ACCENT = 0x844c4c, BLUE = 0x0b3d91, ORANGE = 0xc2410c, GREEN = 0x456b52;
const CAMERA = { plane: [1.6, 1.1, 1.9], bowl: [3.2, 2.6, 3.6], ellipsoid: [1.9, 1.4, 2.2] };

function arrow(scene, from, to, color) {
  const a = new THREE.Vector3(...from), b = new THREE.Vector3(...to);
  const d = b.clone().sub(a);
  const len = d.length();
  if (len < 1e-9) return null;
  const h = new THREE.ArrowHelper(d.normalize(), a, len, color, Math.min(0.08, len * 0.2), Math.min(0.05, len * 0.12));
  scene.add(h);
  return h;
}

function line(scene, pts, color, dashed = false) {
  const g = new THREE.BufferGeometry().setFromPoints(pts.map((p) => new THREE.Vector3(...p)));
  const m = dashed ? new THREE.LineDashedMaterial({ color, dashSize: 0.04, gapSize: 0.03 }) : new THREE.LineBasicMaterial({ color });
  const l = new THREE.Line(g, m);
  if (dashed) l.computeLineDistances();
  scene.add(l);
  return l;
}

function planeScene(scene, data, named) {
  const w = planeWorld(data.draw);
  // The plane span(x₁, x₂) is the floor (y = 0 in world coordinates): a translucent square with a grid.
  const span = 1.3;                                                   // |y| = 1 and the factor directions are unit
  const quad = new THREE.Mesh(new THREE.PlaneGeometry(2 * span, 2 * span),
    new THREE.MeshBasicMaterial({ color: 0x0b3d91, transparent: true, opacity: 0.08, side: THREE.DoubleSide }));
  quad.rotation.x = -Math.PI / 2;
  scene.add(quad);
  const grid = new THREE.GridHelper(2 * span, 10, MUTED, 0xdad4cd);
  scene.add(grid);
  // 128 B4: each vector is named, so the legend can show or hide it and a hover names it with its drawn length.
  const len = (v, f = [0, 0, 0]) => Math.hypot(v[0] - f[0], v[1] - f[1], v[2] - f[2]);
  named.x1 = { obj: arrow(scene, [0, 0, 0], w.x1, BLUE), name: `x₁ ${planeAxisName(data, 0)} (direction)`, length: len(w.x1) };
  named.x2 = { obj: arrow(scene, [0, 0, 0], w.x2, GREEN), name: `x₂ ${planeAxisName(data, 1)} (direction)`, length: len(w.x2) };
  named.y = { obj: arrow(scene, [0, 0, 0], w.y, INK), name: `y ${data.series}`, length: len(w.y) };
  named.yhat = { obj: arrow(scene, [0, 0, 0], w.yhat, ACCENT), name: "ŷ (fitted, in the plane)", length: len(w.yhat) };
  named.resid = { obj: line(scene, [w.residFrom, w.y], ORANGE, true), name: "ε = y − ŷ (residual)", length: len(w.y, w.residFrom) };                     // ε, from ŷ to y, perpendicular to the floor
  // The right-angle mark at ŷ: a small square in the vertical plane through ŷ and y.
  const s = 0.05, d = Math.hypot(w.yhat[0], w.yhat[2]) || 1;
  const u = [-w.yhat[0] / d * s, 0, -w.yhat[2] / d * s];
  line(scene, [[w.yhat[0] + u[0], 0, w.yhat[2] + u[2]], [w.yhat[0] + u[0], s, w.yhat[2] + u[2]], [w.yhat[0], s, w.yhat[2]]], ORANGE);
}

function bowlScene(scene, data) {
  const n = data.grid_w.length, wmaxData = data.grid_w[n - 1];
  const k = bowlScale(wmaxData), wmax = wmaxData * k;              // drawn in a ±2 box whatever the range (122(3))
  const geo = new THREE.BufferGeometry();
  const pos = [], idx = [];
  for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) {
    pos.push(data.grid_w[i] * k, bowlHeight(data.z_pct2[i][j], data.zmax_pct2), data.grid_w[j] * k);
  }
  for (let i = 0; i < n - 1; i++) for (let j = 0; j < n - 1; j++) {
    const a = i * n + j, b = a + 1, c = a + n, d = c + 1;
    idx.push(a, c, b, b, c, d);
  }
  geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  geo.setIndex(idx);
  geo.computeVertexNormals();
  scene.add(new THREE.Mesh(geo, new THREE.MeshLambertMaterial({ color: 0xc9b8a8, side: THREE.DoubleSide, transparent: true, opacity: 0.85 })));
  scene.add(new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color: 0x8a7f74, wireframe: true, transparent: true, opacity: 0.25 })));
  for (const c of data.contours) {                                   // contour ellipses on the floor, clipped to the grid
    const pts = c.points.filter((p) => Math.abs(p[0]) <= wmaxData && Math.abs(p[1]) <= wmaxData).map((p) => [p[0] * k, 0, p[1] * k]);
    if (pts.length > 2) line(scene, pts, BLUE);
  }
  scene.add(new THREE.GridHelper(2 * wmax, 8, MUTED, 0xe4dfd9));
  arrow(scene, [0, 0, 0], [wmax * 1.05, 0, 0], INK);                 // w₁
  arrow(scene, [0, 0, 0], [0, 0, wmax * 1.05], INK);                 // w₂
  if (data.book) {
    const h = bowlHeight(data.book.z_pct2, data.zmax_pct2);
    const m = new THREE.Mesh(new THREE.SphereGeometry(0.06, 16, 12), new THREE.MeshBasicMaterial({ color: ORANGE }));
    m.position.set(data.book.w1 * k, h, data.book.w2 * k);
    scene.add(m);
    line(scene, [[data.book.w1 * k, 0, data.book.w2 * k], [data.book.w1 * k, h, data.book.w2 * k]], ORANGE, true);
  }
}

function ellipsoidScene(scene, data) {
  const scale = ellipsoidFit(data.eigenvalues, 1);
  for (const [c, color, op] of [[1, BLUE, 0.22], [2, ACCENT, 0.12]]) {
    const axes = ellipsoidAxes(data.eigenvalues, data.eigenvectors, c, scale);
    const m = new THREE.Mesh(new THREE.SphereGeometry(1, 40, 24),
      new THREE.MeshLambertMaterial({ color, transparent: true, opacity: op, side: THREE.DoubleSide, depthWrite: false }));
    const basis = new THREE.Matrix4().makeBasis(...axes.map((a) => new THREE.Vector3(...a.dir)));
    m.applyMatrix4(new THREE.Matrix4().makeScale(axes[0].half, axes[1].half, axes[2].half));
    m.applyMatrix4(basis);
    scene.add(m);
    if (c === 1) for (const a of axes) {                              // principal half-axes (c = 1)
      const v = a.dir.map((x) => x * a.half);
      line(scene, [[-v[0], -v[1], -v[2]], v], INK);
    }
  }
  const pts = data.points.map((p) => p.map((x) => x * scale)).flat();
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(pts, 3));
  scene.add(new THREE.Points(g, new THREE.PointsMaterial({ color: INK, size: 0.018 })));
  scene.add(new THREE.AxesHelper(1.15));                               // x, y, z = the three instruments, in order
}

/** Draw a 3D view into `host` (a div) at `width` px; returns { reset, dispose }. */
export function render(host, kind, data, width) {
  const height = Math.round(width * 0.66);
  const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(window.devicePixelRatio || 1);
  renderer.setSize(width, height);
  renderer.setClearColor(0xf5f3f0);
  host.replaceChildren(renderer.domElement);
  renderer.domElement.setAttribute("aria-label", `3D ${kind} view`);
  const scene = new THREE.Scene();
  scene.add(new THREE.AmbientLight(0xffffff, 0.75));
  const sun = new THREE.DirectionalLight(0xffffff, 0.7);
  sun.position.set(2, 4, 3);
  scene.add(sun);
  const named = {};
  if (kind === "plane") planeScene(scene, data, named);
  else if (kind === "bowl") bowlScene(scene, data);
  else ellipsoidScene(scene, data);
  const camera = new THREE.PerspectiveCamera(40, width / height, 0.01, 100);
  const home = CAMERA[kind] || [2, 1.5, 2];
  const controls = new OrbitControls(camera, renderer.domElement);
  const target = [0, kind === "bowl" ? 0.5 : 0, 0];
  const dist = Math.hypot(home[0], home[1] - target[1], home[2]);
  const unlock = () => { controls.minPolarAngle = 0; controls.maxPolarAngle = Math.PI; };
  let locked = false;
  const relock = () => { if (locked) { const a = controls.getPolarAngle(); controls.minPolarAngle = a; controls.maxPolarAngle = a; } };
  const reset = () => {
    unlock();
    camera.position.set(...home);
    controls.target.set(...target);
    controls.update();
    relock();
  };
  // 128 B5: Top, Front, Side, Isometric, at the home distance; the lock keeps the polar angle where it is.
  const view = (name) => {
    const pos = presetCamera(name, dist, target);
    if (!pos) return;
    unlock();
    camera.position.set(...pos);
    controls.target.set(...target);
    controls.update();
    relock();
  };
  const lockPolar = (on) => { locked = !!on; if (locked) relock(); else unlock(); };
  reset();
  // 128 B4: hover on a vector names it with its length on screen (world units; |y| = 1).
  const tip = document.createElement("div");
  tip.className = "fx-3d-tip";
  tip.hidden = true;
  host.style.position = "relative";
  host.append(tip);
  const ray = new THREE.Raycaster();
  ray.params.Line.threshold = 0.03;
  const onMove = (ev) => {
    const keys = Object.keys(named).filter((k) => named[k].obj && named[k].obj.visible);
    if (!keys.length) return;
    const r = renderer.domElement.getBoundingClientRect();
    ray.setFromCamera(new THREE.Vector2(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1), camera);
    for (const k of keys) {
      if (ray.intersectObject(named[k].obj, true).length) {
        tip.textContent = `${named[k].name}: length ${named[k].length.toFixed(2)} on screen`;
        tip.style.left = `${ev.clientX - r.left + 12}px`;
        tip.style.top = `${ev.clientY - r.top + 12}px`;
        tip.hidden = false;
        return;
      }
    }
    tip.hidden = true;
  };
  renderer.domElement.addEventListener("pointermove", onMove);
  const toggle = (key, on) => { if (named[key] && named[key].obj) named[key].obj.visible = on; };
  let live = true;
  const tick = () => { if (!live) return; controls.update(); renderer.render(scene, camera); requestAnimationFrame(tick); };
  tick();
  return { reset, view, lockPolar, toggle, keys: Object.keys(named),
    dispose: () => { live = false; renderer.domElement.removeEventListener("pointermove", onMove); controls.dispose(); renderer.dispose(); } };
}
