// Decisions 90(9) and 92(5): fixed y-axis bounds, the drawing side shared by /curves (charts.js) and /fund (chart.js,
// modules.js, regression.js). Plotted marks are clipped to the plot rectangle; a value outside the bounds gets a small
// chevron in its colour at the edge it crosses (one per run of consecutive values outside), so nothing is silently
// hidden. Hover and tooltips keep the true values.

import { outsideRuns } from "./chart_core.js";

let clipSeq = 0;

/** <defs> and the clip-path attribute for a plot rectangle; empty when there are no fixed bounds. */
export function plotClip(pad, plotW, plotH, bounds) {
  if (!bounds) return { defs: "", attr: "" };
  const id = `ml-clip-${++clipSeq}`;
  return { defs: `<defs><clipPath id="${id}"><rect x="${pad.left}" y="${pad.top}" width="${plotW}" height="${plotH}"/></clipPath></defs>`,
    attr: ` clip-path="url(#${id})"` };
}

/** A chevron at the top ("above") or bottom ("below") edge, pointing outwards. */
export function chevron(x, side, top, bottom, color) {
  const a = side === "above" ? top : bottom, d = side === "above" ? 6 : -6;
  return `<path class="ybound" data-side="${side}" style="fill:${color}" d="M${(x - 4).toFixed(1)} ${(a + d).toFixed(1)}L${(x + 4).toFixed(1)} ${(a + d).toFixed(1)}L${x.toFixed(1)} ${a.toFixed(1)}Z"/>`;
}

/** Chevrons for a series: xs[i] is the pixel x of values[i]. */
export function chevronsFor(xs, values, bounds, top, bottom, color) {
  if (!bounds) return "";
  return outsideRuns(values, bounds).map(({ i, side }) => chevron(xs[i], side, top, bottom, color)).join("");
}
