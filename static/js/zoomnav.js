// Lab 2 — zoom buttons and range navigator shared by the long-history and policy-rate charts.
// The navigator shows the full history in miniature with a window: drag the window to pan, drag either edge
// (handle) to resize it (never shorter than one month), click outside it to recentre it. Zoom buttons set the window.
// The maths is in chart_core.js (tested in Node); this file only wires the pointer events.

import { ZOOMS, zoomStart, rangeIndices, navigatorWindow, navigatorIndices, resizeWindow, linePath, niceTicks } from "./chart_core.js";

const NAV_W = 560, NAV_H = 46, HANDLE_W = 7;

/**
 * zoomEl: a container for the zoom buttons; navEl: a container for the navigator.
 * onChange(i0, i1): called (at most once per animation frame) whenever the window changes.
 */
export function createZoomNav(zoomEl, navEl, onChange, { defaultZoom = "10Y", labels = null } = {}) {
  const st = { dates: [], values: [], i0: 0, i1: 0, zoom: defaultZoom };
  let pending = false;
  const emit = () => {
    if (pending) return;
    pending = true;
    requestAnimationFrame(() => { pending = false; onChange(st.i0, st.i1); updateNav(); });
  };

  // 145(1): optional button labels in words (the long-history charts), the key unchanged
  zoomEl.innerHTML = ZOOMS.map((z) => `<button type="button" data-zoom="${z}">${(labels && labels[z]) || z}</button>`).join("");
  zoomEl.classList.add("cv-range");
  zoomEl.addEventListener("click", (e) => {
    const b = e.target.closest("[data-zoom]");
    if (!b || !st.dates.length) return;
    st.zoom = b.dataset.zoom;
    applyZoom();
    onChange(st.i0, st.i1);
    drawNav();
  });

  function pressZoomButtons() {
    zoomEl.querySelectorAll("[data-zoom]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.zoom === st.zoom)));
  }

  function applyZoom() {
    const n = st.dates.length;
    [st.i0, st.i1] = rangeIndices(st.dates, zoomStart(st.dates[n - 1], st.zoom), null);
    if (st.i1 < st.i0) [st.i0, st.i1] = [0, n - 1];
    pressZoomButtons();
  }

  function drawNav() {
    const { dates, values } = st;
    const n = dates.length;
    if (n < 2) { navEl.innerHTML = ""; return; }
    const step = Math.max(1, Math.floor(n / (NAV_W * 2)));
    const finite = values.filter((v) => v !== null && Number.isFinite(v));
    const t = niceTicks(Math.min(...finite), Math.max(...finite), 2);
    const pts = [];
    for (let i = 0; i < n; i += step) if (values[i] !== null && Number.isFinite(values[i])) pts.push({ x: (i / (n - 1)) * NAV_W, y: 4 + (1 - (values[i] - t.lo) / (t.hi - t.lo)) * (NAV_H - 8) });
    navEl.innerHTML = `<svg class="nav-svg" viewBox="0 0 ${NAV_W} ${NAV_H}" preserveAspectRatio="none" role="img" aria-label="Range navigator: drag the window, or its edges to resize">
        <rect class="nav-bg" x="0" y="0" width="${NAV_W}" height="${NAV_H}"/>
        <path class="nav-line" d="${linePath(pts)}"/>
        <rect class="nav-shade" data-shade="left" x="0" y="0" height="${NAV_H}"/>
        <rect class="nav-shade" data-shade="right" y="0" height="${NAV_H}"/>
        <rect class="nav-window" x="0" y="0.5" height="${NAV_H - 1}"/>
        <rect class="nav-handle" data-edge="left" y="6" width="${HANDLE_W}" height="${NAV_H - 12}" rx="2"/>
        <rect class="nav-handle" data-edge="right" y="6" width="${HANDLE_W}" height="${NAV_H - 12}" rx="2"/>
      </svg>`;
    updateNav();
    attachDrag(navEl.querySelector(".nav-svg"));
    pressZoomButtons();
  }

  function updateNav() {
    const svg = navEl.querySelector(".nav-svg");
    if (!svg) return;
    const w = navigatorWindow(st.dates.length, st.i0, st.i1, NAV_W);
    const set = (sel, attrs) => { const el = svg.querySelector(sel); for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v); };
    set('[data-shade="left"]', { width: w.x0.toFixed(1) });
    set('[data-shade="right"]', { x: w.x1.toFixed(1), width: (NAV_W - w.x1).toFixed(1) });
    set(".nav-window", { x: w.x0.toFixed(1), width: Math.max(2, w.x1 - w.x0).toFixed(1) });
    set('[data-edge="left"]', { x: (w.x0 - HANDLE_W / 2).toFixed(1) });
    set('[data-edge="right"]', { x: (w.x1 - HANDLE_W / 2).toFixed(1) });
    pressZoomButtons();
  }

  function attachDrag(svg) {
    const n = st.dates.length;
    let drag = null;
    const toX = (clientX) => {
      const box = svg.getBoundingClientRect();
      return ((clientX - box.left) / box.width) * NAV_W;
    };
    svg.addEventListener("pointerdown", (e) => {
      const x = toX(e.clientX);
      const edge = e.target.closest("[data-edge]")?.dataset.edge;
      const w = navigatorWindow(n, st.i0, st.i1, NAV_W);
      if (!edge && (x < w.x0 || x > w.x1)) {
        const half = (w.x1 - w.x0) / 2;
        const c = Math.max(half, Math.min(NAV_W - half, x));
        [st.i0, st.i1] = navigatorIndices(n, c - half, c + half, NAV_W);
        st.zoom = null;
        emit();
        return;
      }
      drag = { x, i0: st.i0, i1: st.i1, edge };
      try { svg.setPointerCapture(e.pointerId); } catch { /* synthetic events have no capture target */ }
    });
    svg.addEventListener("pointermove", (e) => {
      if (!drag) return;
      const x = toX(e.clientX);
      if (drag.edge) {
        const target = Math.round((x / NAV_W) * (n - 1));
        [st.i0, st.i1] = resizeWindow(st.dates, drag.i0, drag.i1, drag.edge, target, 30);
      } else {
        const span = drag.i1 - drag.i0;
        const di = Math.round(((x - drag.x) / NAV_W) * (n - 1));
        const i0 = Math.max(0, Math.min(n - 1 - span, drag.i0 + di));
        st.i0 = i0;
        st.i1 = i0 + span;
      }
      st.zoom = null;
      emit();
    });
    const end = () => { drag = null; };
    svg.addEventListener("pointerup", end);
    svg.addEventListener("pointercancel", end);
  }

  return {
    /** New data (dates sorted ISO, values for the miniature); keeps the current zoom choice. */
    setData(dates, values) {
      st.dates = dates;
      st.values = values;
      if (!st.zoom) st.zoom = defaultZoom;
      applyZoom();
      drawNav();
      onChange(st.i0, st.i1);
    },
    get window() { return [st.i0, st.i1]; },
  };
}
