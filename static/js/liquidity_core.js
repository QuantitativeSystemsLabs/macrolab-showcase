// Decision 180 (brief b2, Part 3): the Liquidity and credit section's pure parts, tested in Node
// (tests/js/decision180.test.mjs).

export const COLORS = { assets: "var(--cv-us)", reserves: "var(--cv-de)", tga: "var(--cv-jp)", rrp: "var(--cv-uk)",
                 proxy: "var(--ink)", srp: "var(--cv-fr)", hy: "var(--cv-us)", baa: "var(--cv-ea)" };

/** The weekly lines for the chosen reserves measure (pure; tested in Node). */
export function weeklyLines(w, reserves = "wed") {
  return [
    { label: "Total assets", color: COLORS.assets, values: w.total_assets },
    { label: reserves === "avg" ? "Reserve balances (week average)" : "Reserve balances (Wednesday level)",
      color: COLORS.reserves, values: reserves === "avg" ? w.reserves_avg : w.reserves_wed },
    { label: "Treasury General Account", color: COLORS.tga, values: w.tga },
    { label: "Reverse repos (Others)", color: COLORS.rrp, values: w.rrp_others },
    { label: "Net-liquidity proxy L", color: COLORS.proxy, values: w.proxy, dash: "6 3" },
  ];
}

/** The daily lines, connected across days only the other source publishes (never filled). */
export function dailyLines(d) {
  return [
    { label: "Treasury General Account (DTS)", color: COLORS.tga, values: d.tga, connect: true },
    { label: "ON RRP", color: COLORS.rrp, values: d.on_rrp, connect: true },
  ];
}

/** The standing repo operations' daily use as one bar (morning plus afternoon), from the facility's start. */
export function srpSeries(d) {
  const i0 = d.dates.findIndex((x) => x >= d.srp_first);
  const from = i0 < 0 ? d.dates.length : i0;
  return { dates: d.dates.slice(from),
           lines: [{ label: "Standing repo operations (morning + afternoon)", color: COLORS.srp, values: d.srp.slice(from), bars: true }] };
}

