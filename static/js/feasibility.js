// Decision 186(1) (brief research-tools Part 1): the research kit's feasibility calculator on the Research shelf.
// Rendering only: every number and every output line comes from /api/research/feasibility, which runs the kit's own
// module (ai-systems/tools/feasibility.py). The formulas below are the module's docstrings typeset, for reading; the
// page computes nothing.

import { escapeHtml } from "./format.js";
import { formulaBlock, startTypesetting } from "./math.js";

// The design effect is written out in prose inside the formulas (never as a two-letter token).
const DEFF = "\\,\\text{design effect}\\,";
const Z1 = "z_{1-\\alpha/k}";
const ZP = "z_{\\pi}";

const W = {
  N: { tex: "N", meaning: "trades needed: the observations the test must hold to detect the effect", unit: "a count" },
  E: { tex: "E", meaning: "the effect to detect: the mean result per observation the test is designed to find", unit: "per observation (R multiple or return)" },
  sigma: { tex: "\\sigma", meaning: "the standard deviation of one observation's result", unit: "the same unit as E" },
  z1: { tex: Z1, meaning: "the standard normal quantile at 1 − α/k, Holm's first step", unit: "dimensionless" },
  zp: { tex: ZP, meaning: "the standard normal quantile at the power π", unit: "dimensionless" },
  alpha: { tex: "\\alpha", meaning: "the one-sided significance level", unit: "a probability" },
  k: { tex: "k", meaning: "the candidates tested together (the Holm family)", unit: "a count" },
  pi: { tex: "\\pi", meaning: "the power: the chance of detecting a true effect E", unit: "a probability" },
  n: { tex: "n", meaning: "observations (trades) a year", unit: "a count per year" },
  T: { tex: "T", meaning: "the length of the test segment", unit: "years" },
  Phi: { tex: "\\Phi", meaning: "the standard normal cumulative distribution function", unit: "a probability" },
};

export const FORMULAS = [
  { id: "n", title: "Trades needed",
    tex: `N \\ge \\left(\\frac{(${Z1} + ${ZP})${DEFF}\\sigma}{E}\\right)^{2}`,
    where: [W.N, W.z1, W.zp, W.alpha, W.k, W.pi, W.sigma, W.E] },
  { id: "mde", title: "Minimum detectable effect of the segment",
    tex: `\\text{minimum detectable effect} = \\frac{(${Z1} + ${ZP})${DEFF}\\sigma}{\\sqrt{n\\,T}}`,
    where: [W.z1, W.zp, W.alpha, W.k, W.pi, W.sigma, W.n, W.T] },
  { id: "power", title: "Power at E in the segment",
    tex: `\\text{power at } E = \\Phi\\!\\left(\\frac{E\\sqrt{n\\,T}}{${DEFF}\\sigma} - ${Z1}\\right)`,
    where: [W.Phi, W.E, W.n, W.T, W.sigma, W.z1, W.alpha, W.k] },
  { id: "hurdle", title: "The hurdle (timing tests)",
    tex: "D_{\\mathrm{needed}} = E_{\\mathrm{tradable}} - \\bar{m}",
    where: [{ tex: "D_{\\mathrm{needed}}", meaning: "D*, the hurdle: the edge over the comparison entries a test needs for E to reach the tradable threshold", unit: "per observation" },
      { tex: "E_{\\mathrm{tradable}}", meaning: "E*, the tradable threshold: the net result per observation worth trading", unit: "per observation" },
      { tex: "\\bar{m}", meaning: "the comparison entries' mean result after costs", unit: "per observation" }] },
];

export const SHARPE_FORMULA = {
  tex: `\\text{years} = \\left(\\frac{z_{1-\\alpha} + ${ZP}}{S}\\right)^{2}`,
  where: [{ tex: "z_{1-\\alpha}", meaning: "the standard normal quantile at 1 − α", unit: "dimensionless" }, W.zp, W.alpha, W.pi,
    { tex: "S", meaning: "the annual Sharpe ratio to detect", unit: "per year (dimensionless)" }],
};

/** The inputs (id, label, unit, default); E* and m̄ are optional. */
export const INPUTS = [
  ["E", "Effect per observation, E", "R multiple or return per observation", "0.10"],
  ["sigma", "Standard deviation of one observation's result", "same unit as E", "1.56"],
  ["n", "Observations a year", "count per year", "150"],
  ["years", "Years in the test segment", "years", "5"],
  ["k", "Candidates tested together (the Holm family)", "count", "1"],
  ["de", "Design effect (clustered standard error over plain standard error)", "ratio, 1 = none", "1.0"],
  ["alpha", "Significance level, one-sided", "probability", "0.05"],
  ["power", "Power", "probability", "0.80"],
  ["Et", "Tradable threshold, E* (optional)", "per observation", ""],
  ["mbar", "Timing tests: the comparison entries' mean result after costs (optional)", "per observation", ""],
];

/** The query string for /api/research/feasibility from the form's values (empty optional fields left out). */
export function query(values) {
  const p = new URLSearchParams();
  for (const [id] of INPUTS) {
    const v = String(values[id] ?? "").trim();
    if (v !== "") p.set(id, v);
  }
  return p.toString();
}

/** The output table: the module's own lines, verbatim, the verdict line marked. */
export function linesHtml(res) {
  if (!res || res.available === false) return `<p class="lab4-warning" role="alert">${escapeHtml(res ? res.message : "")}</p>`;
  const rows = res.lines.map((ln) => {
    const cls = ln === res.verdict ? (res.feasible ? "fz-ok" : "fz-no") : "";
    return `<li class="${cls}">${escapeHtml(ln)}</li>`;
  }).join("");
  return `<ol class="fz-lines">${rows}</ol>`;
}

export function moduleLine(info) {
  if (!info) return "";
  const head = info.head ? info.head.slice(0, 12) : "unknown";
  return `Computed by the research kit's module <code>${escapeHtml(info.path)}</code>, SHA-256 <code>${escapeHtml(info.sha256)}</code>, ` +
    `read at ai-systems commit <code>${escapeHtml(head)}</code>${info.modified ? " (the file differs from that commit)" : ""}.`;
}

// ---- the page (browser only) -----------------------------------------------------------------------------------

async function getJson(path) {
  const r = await fetch(path);
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.detail || r.statusText);
  return body;
}

function form() {
  return Object.fromEntries(INPUTS.map(([id]) => [id, document.getElementById(`fz-${id}`).value]));
}

async function compute() {
  const out = document.getElementById("fz-out");
  try {
    const res = await getJson(`/api/research/feasibility?${query(form())}`);
    out.innerHTML = linesHtml(res);
    document.getElementById("fz-module").innerHTML = moduleLine(res.module);
  } catch (e) {
    out.innerHTML = `<p class="lab4-warning" role="alert">${escapeHtml(e.message)}</p>`;
  }
}

async function sharpe() {
  const out = document.getElementById("fz-sharpe-out");
  const sr = document.getElementById("fz-sr").value;
  const v = form();
  try {
    const res = await getJson(`/api/research/feasibility/sharpe?sr=${encodeURIComponent(sr)}&alpha=${encodeURIComponent(v.alpha)}&power=${encodeURIComponent(v.power)}`);
    out.textContent = res.available === false ? res.message : `An annual Sharpe ratio of ${res.sharpe} needs ${res.years.toFixed(2)} years to be detected.`;
  } catch (e) {
    out.textContent = e.message;
  }
}

async function preset(i) {
  const ex = await getJson("/api/research/feasibility/example");
  const c = ex.cases && ex.cases[i];
  if (!c) return;
  const set = { E: c.inputs.E, sigma: c.inputs.sigma, n: c.inputs.n, years: c.inputs.years, k: c.inputs.k, de: c.inputs.de,
    alpha: 0.05, power: 0.8, Et: c.inputs.E_tradable ?? "", mbar: c.inputs.m_bar ?? "" };
  for (const [id] of INPUTS) document.getElementById(`fz-${id}`).value = set[id];
  await compute();
  document.getElementById("fz-example-note").textContent =
    `${c.heading}: ${c.reproduces ? "reproduces the kit's printed example exactly" : "differs from the kit's printed example"}.`;
}

export async function init() {
  const status = await getJson("/api/research/feasibility/example").catch((e) => ({ available: false, message: e.message }));
  const body = document.getElementById("fz-body");
  if (status.available === false) {
    body.innerHTML = `<p class="lab4-warning" role="alert">${escapeHtml(status.message)}</p>`;
    return;
  }
  document.getElementById("fz-inputs").innerHTML = INPUTS.map(([id, label, unit, def]) =>
    `<label class="fz-field"><span>${escapeHtml(label)} <span class="rg-unit">(${escapeHtml(unit)})</span></span>` +
    `<input id="fz-${id}" type="number" step="any" value="${escapeHtml(def)}"></label>`).join("");
  document.getElementById("fz-presets").innerHTML = status.cases.map((c, i) =>
    `<button type="button" class="pin-btn" data-preset="${i}">H-001 example: ${escapeHtml(String(c.inputs.n))} trades a year, E ${escapeHtml(String(c.inputs.E))}</button>`).join(" ");
  document.getElementById("fz-formulas").innerHTML = FORMULAS.map((f) =>
    `<h3 class="rg-h3">${escapeHtml(f.title)}</h3>${formulaBlock({ tex: f.tex, where: f.where })}`).join("");
  document.getElementById("fz-sharpe-formula").innerHTML = formulaBlock(SHARPE_FORMULA);
  document.getElementById("fz-inputs").addEventListener("change", compute);
  document.getElementById("fz-go").addEventListener("click", compute);
  document.getElementById("fz-sr-go").addEventListener("click", sharpe);
  document.getElementById("fz-presets").addEventListener("click", (e) => {
    const b = e.target.closest("[data-preset]");
    if (b) preset(Number(b.dataset.preset));
  });
  startTypesetting(document.body);
  await compute();
  await sharpe();
}

if (typeof document !== "undefined") init();
