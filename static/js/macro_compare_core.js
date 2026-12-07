// Decision 94(5): the Macro comparison's pure logic (Node-tested in tests/js/macro_compare.test.mjs).
// Two countries, A and B, on the page date: each row's value as known (default) or revised, both reference periods, the
// difference A − B in percentage points (pp; never called a spread) and a Note naming what limits the comparison:
//   (a) inflation measure families differ (decision 95(2): each row's `measure_family`, harmonised or national, from the
//       source's metadata, never the row's name): difference computed, note "national CPI vs HICP-type";
//   (b) core definitions differ (each side's own definition text from its panel row): "core definitions differ";
//   (c) reference periods differ: both shown, difference computed, "different months" / "different quarters";
//   (d) either side stale (decision 43, 6 months or more behind): no difference, "stale: <side> <period>";
//   (e) as-known missing on one side: that side falls back to revised, "<side> revised (as-known unavailable)";
//   (f) a policy target range counts as its midpoint, "Fed: midpoint of the target range".
// The values come from the macro-panel answers the page already loaded (/api/curves/macro/<c>?date=) and the
// policy-on answers (one per central bank); nothing here fetches.

export const MC_COUNTRIES = [
  ["us", "United States"], ["uk", "United Kingdom"], ["de", "Germany"], ["fr", "France"], ["it", "Italy"],
  ["jp", "Japan"], ["ea", "Euro area"],
];
export const MC_CODES = MC_COUNTRIES.map(([c]) => c);
export const MC_NAME = Object.fromEntries(MC_COUNTRIES);
export const MC_SHORT = { us: "US", uk: "UK", de: "DE", fr: "FR", it: "IT", jp: "JP", ea: "EA" };
export const MC_DEFAULT = ["us", "ea"];
/** Decision 95(4): each country's page colour (static/css/curves.css; --cv-fr, --cv-it, --cv-ea added for this). */
export const MC_COLOR = Object.fromEntries(["us", "uk", "de", "fr", "it", "jp", "ea"].map((c) => [c, `var(--cv-${c})`]));
export const MC_ROWS = [
  { key: "headline", panel: "cpi", label: "Headline inflation" },
  { key: "core", panel: "core_cpi", label: "Core inflation" },
  { key: "services", panel: "services_cpi", label: "Services inflation", bothOnly: true },
  { key: "gdp", panel: "gdp", label: "Real GDP growth (SAAR)" },
  { key: "unemployment", panel: "unemployment", label: "Unemployment rate" },
  { key: "policy", panel: null, label: "Policy rate in force" },
];
/** The policy-on address per country: Germany's serves the ECB for France, Italy and the euro area. */
export const MC_POLICY_PATH = { us: "us", uk: "uk", de: "de", fr: "de", it: "de", ea: "de", jp: "jp" };
const BANK_SHORT = { fed: "Fed", boe: "BoE", ecb: "ECB", boj: "BoJ" };

export const LABEL_RULES = {
  measure: "Inflation measure families differ: a national CPI against an HICP-type index (Eurostat's HICP, or the UK CPI, which follows the HICP methodology under the ONS name). The difference is computed but is not like-for-like.",
  unclear: "The measure family of one side's as-known value cannot be read from its source's metadata.",
  core: "Core definitions differ: one side excludes food and energy, the other energy, food, alcohol and tobacco (each side's definition is in this row's hover text).",
  period: "Reference periods differ: both periods are shown and the difference is still computed.",
  stale: "Decision 43: a value 6 months (2 quarters) or more behind the expected period is stale; no difference is computed.",
  fallback: "No as-known value on this date: that side shows its revised value instead.",
  midpoint: "A policy target range counts as its midpoint (the upper bound is the other common convention).",
};

/** Decision 95(2): the measure family of a side's inflation value, "harmonised", "national" or "unknown", from the
 *  server's `measure_family` field (the as-known value's own when the as-known value is shown), never the row's name. */
export function measureOf(row, asKnownUsed) {
  const ak = asKnownUsed ? (row.as_known || row.stale_as_known) : null;
  return (ak && ak.measure_family) || row.measure_family || "unknown";
}

/** Core definition class from the row's own definition text: "x-efat" (energy, food, alcohol and tobacco) or "x-fe". */
export function coreClass(definition) {
  return /tobacco/i.test(definition || "") ? "x-efat" : "x-fe";
}

/** One side of a macro row on the page date. mode: "as-known" | "revised". */
export function sideOf(row, mode) {
  if (!row) return null;
  const st = row.stale || {};
  const rv = row.revised || {};
  const revised = () => ({
    value: rv.value === undefined ? null : rv.value, period: row.reference_period,
    stale: Boolean(st.revised), measure: measureOf(row, false), basis: "revised",
  });
  if (mode === "revised") return revised();
  if (row.as_known) {
    return { value: row.as_known.value, period: row.as_known.reference_period,
      stale: Boolean(row.as_known.stale) || Boolean(st.as_known), measure: measureOf(row, true), basis: "as known" };
  }
  if (row.stale_as_known) {                // decision 57(1): the row moved; the as-known value itself is stale
    const s = row.stale_as_known;
    return { value: s.value, period: s.reference_period, stale: true, measure: measureOf(row, true), basis: "as known" };
  }
  return { ...revised(), fallback: true };
}

/** A policy-on answer as one side: a range counts as its midpoint (decision 94(5)(f)). */
export function policySide(ans) {
  if (!ans || ans.error) return null;
  if (ans.kind === "range") {
    return { value: (ans.lower + ans.upper) / 2, lower: ans.lower, upper: ans.upper, range: true,
      period: ans.changed_on || ans.as_of, bank: ans.bank, label: ans.label, basis: "in force" };
  }
  return { value: ans.value, period: ans.changed_on || ans.as_of, bank: ans.bank, label: ans.label, basis: "in force" };
}

/** A − B, or null when either is missing. */
export function difference(a, b) {
  const ok = (v) => v !== null && v !== undefined && Number.isFinite(v);
  return ok(a) && ok(b) ? a - b : null;
}

/** Element-wise A − B over two aligned value lists (the over-time chart; parity-tested against the API). */
export function diffSeries(as, bs) {
  return as.map((a, i) => difference(a, bs[i]));
}

const rowOf = (panel, key) => (panel && !panel.error && Array.isArray(panel.rows) ? panel.rows.find((r) => r.key === key) : null);

/**
 * The comparison table. panels: {code: macro-panel answer}; policies: {code: policy-on answer} (keyed by country);
 * mode: "as-known" | "revised". Returns [{key, label, a, b, diff, notes: [text], title}], A − B in pp.
 */
export function compareRows(panels, policies, a, b, mode = "as-known") {
  if (a === b) throw new Error("choose two different countries");
  const out = [];
  for (const spec of MC_ROWS) {
    if (spec.key === "policy") {
      const sa = policySide(policies[a]), sb = policySide(policies[b]);
      const notes = [];
      const titles = [];
      for (const s of [sa, sb]) {
        if (s && s.range) {
          const n = `${BANK_SHORT[s.bank] || s.bank}: midpoint of the target range`;
          if (!notes.includes(n)) notes.push(n);
          titles.push(LABEL_RULES.midpoint);
        }
      }
      out.push({ key: spec.key, label: spec.label, a: sa, b: sb, diff: difference(sa && sa.value, sb && sb.value),
        notes, title: [...new Set(titles)].join(" ") });
      continue;
    }
    const ra = rowOf(panels[a], spec.panel), rb = rowOf(panels[b], spec.panel);
    if (spec.bothOnly && !(ra && rb)) continue;
    const sa = sideOf(ra, mode), sb = sideOf(rb, mode);
    const notes = [], titles = [];
    const side = (code) => MC_SHORT[code];
    if (!sa || !sb) {
      for (const [code, s] of [[a, sa], [b, sb]]) if (!s) notes.push(`${side(code)}: not in MacroLab`);
      out.push({ key: spec.key, label: spec.label, a: sa, b: sb, diff: null, notes, title: "" });
      continue;
    }
    if (["headline", "core", "services"].includes(spec.key)) {
      if (sa.measure === "unknown" || sb.measure === "unknown") {
        notes.push("measure unclear");
        titles.push(LABEL_RULES.unclear);
      } else if (sa.measure !== sb.measure) {
        notes.push("national CPI vs HICP-type");
        titles.push(LABEL_RULES.measure);
      }
    }
    if (spec.key === "core" && coreClass(ra.definition) !== coreClass(rb.definition)) {
      notes.push("core definitions differ");
      titles.push(`${LABEL_RULES.core} ${side(a)}: ${ra.definition} ${side(b)}: ${rb.definition}`);
    }
    if (sa.period && sb.period && sa.period !== sb.period) {
      notes.push(/Q/.test(sa.period) ? "different quarters" : "different months");
      titles.push(LABEL_RULES.period);
    }
    for (const [code, s] of [[a, sa], [b, sb]]) {
      if (s.fallback) { notes.push(`${side(code)} revised (as-known unavailable)`); titles.push(LABEL_RULES.fallback); }
    }
    const stale = [[a, sa], [b, sb]].filter(([, s]) => s.stale);
    for (const [code, s] of stale) notes.push(`stale: ${side(code)} ${s.period}`);
    if (stale.length) titles.push(LABEL_RULES.stale);
    const diff = stale.length ? null : difference(sa.value, sb.value);
    out.push({ key: spec.key, label: spec.label, a: sa, b: sb, diff, notes,
      title: [...new Set(titles)].join(" ")
        + (titles.some((t) => t.startsWith(LABEL_RULES.core)) ? "" : ` ${side(a)}: ${ra.definition} ${side(b)}: ${rb.definition}`) });
  }
  return out;
}

/** The indicators both sides can chart over time (their rows exist on both sides of the table). */
export function chartIndicators(rows) {
  return rows.filter((r) => r.a && r.b).map((r) => ({ key: r.key, label: r.label }));
}

/** The other chooser skips the chosen country (A = B is refused). */
export function choices(other) {
  return MC_COUNTRIES.filter(([c]) => c !== other);
}

/** A comparison choice from the address: two different known countries, else the default. */
export function parseMc(v) {
  const parts = String(v || "").split(",").map((x) => x.trim());
  return parts.length === 2 && MC_CODES.includes(parts[0]) && MC_CODES.includes(parts[1]) && parts[0] !== parts[1]
    ? parts : null;
}

/** "2026-10" -> "2026-10-01", "2026-Q3" -> "2026-07-01" (the chart's time axis). */
export function periodDate(label) {
  const q = /^(\d{4})-Q([1-4])$/.exec(label);
  if (q) return `${q[1]}-${String(3 * Number(q[2]) - 2).padStart(2, "0")}-01`;
  return `${label}-01`;
}
