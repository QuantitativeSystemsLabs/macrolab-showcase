// The shared header's freshness logic (decision 69(3), B1), pure and tested in Node (tests/js/nav_core.test.mjs).
// Input: the `sources` of GET /api/curves/freshness.

export const GROUP_NAME = { curves: "Curves", policy: "Policy rates", macro: "Macro panels", calendar: "Calendar", auctions: "Auctions",
  lab1: "Manager Attribution data", credit: "Credit spreads", liquidity: "Liquidity" };                 // decision 179: the local credit store                                          // decision 143(4): the three local Lab 1 sources
const CURRENT = new Set(["up to date", "scheduled checks"]);
// Decision 109(6): the header dot uses the card-dot statuses (curves_refresh.freshDot, decisions 107(4), 108(6), 109(5)).
export const RED = new Set(["behind", "failed"]);
export const AMBER = new Set(["awaiting cloud refresh", "no newer date published"]);

/** red when any source is behind or its last check failed; amber when any is awaiting the next cloud refresh or not yet
 * published; green otherwise. Sources with no expected date (scheduled checks) and paused sources are grey on the cards
 * and never change the header dot. No sources: "unknown". */
export function dotState(sources) {
  if (!Array.isArray(sources) || !sources.length) return "unknown";
  if (sources.some((s) => RED.has(s.status))) return "red";
  if (sources.some((s) => AMBER.has(s.status))) return "amber";
  return "green";
}

/** One line per source group, in the order curves, policy, macro, calendar, for example
 * "Curves: 6 current, 1 behind (us_real)"; paused sources (decision 73) are listed, never red or amber. */
export function groupLines(sources) {
  const out = [];
  for (const g of Object.keys(GROUP_NAME)) {
    const xs = (sources || []).filter((s) => s.group === g);
    if (!xs.length) continue;
    const failed = xs.filter((s) => s.status === "failed").map((s) => s.source);
    const behind = xs.filter((s) => s.status === "behind").map((s) => s.source);
    const waiting = xs.filter((s) => AMBER.has(s.status)).map((s) => s.source);
    const paused = xs.filter((s) => s.status === "paused").map((s) => s.source);
    const current = xs.filter((s) => CURRENT.has(s.status)).length;
    const parts = [`${current} current`];
    if (waiting.length) parts.push(`${waiting.length} awaiting data (${waiting.join(", ")})`);
    if (behind.length) parts.push(`${behind.length} behind (${behind.join(", ")})`);
    if (paused.length) parts.push(`${paused.length} paused (${paused.join(", ")})`);
    if (failed.length) parts.push(`${failed.length} failed (${failed.join(", ")})`);
    out.push({ group: g, text: `${GROUP_NAME[g]}: ${parts.join(", ")}`,
      state: failed.length || behind.length ? "red" : waiting.length ? "amber" : "green" });
  }
  return out;
}

export const DOT_LABEL = { green: "all sources current", amber: "a source is awaiting data (not yet published or the next cloud refresh)",
                           red: "a source is behind or its last check failed", unknown: "freshness not available" };
