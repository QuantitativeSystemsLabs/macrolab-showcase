// Roadmap item 17, A-2 (decision 96): the auction calendar's pure formatting (Node-tested in
// tests/js/auction_core.test.mjs). Rows come from GET /api/auctions (decision 95, A-1): US Treasury auctions from
// Fiscal Data, with the curve comparison computed in Python. Nothing here fetches.

import { fmtSigned } from "./format.js";

/** The auction calendar's countries: US has data; DE and JP are coming; UK, FR and IT are not available. */
export const AUCTION_COUNTRIES = [
  { code: "US", name: "United States", state: "data" },
  { code: "DE", name: "Germany", state: "data", reason: "Deutsche Bundesbank (Bund Bidding System)" },
  { code: "JP", name: "Japan", state: "data", reason: "Ministry of Finance, Japan (Public Data License 1.0)" },
  { code: "UK", name: "United Kingdom", state: "na",
    reason: "not available: the DMO site answers every page with a bot-management challenge (decision 96(4))" },
  { code: "FR", name: "France", state: "na",
    reason: "not available: the AFT site answers with a Cloudflare challenge (decision 95(6))" },
  { code: "IT", name: "Italy", state: "na", reason: "not available: the MEF publishes auction results as PDFs only (decision 95(6))" },
];
export const AUCTION_SELECTABLE = AUCTION_COUNTRIES.filter((c) => c.state === "data").map((c) => c.code);
export const SOURCE_LINE = "Source: U.S. Treasury, Fiscal Data (Treasury Securities Auctions Data, updated)";
export const JP_SOURCE_LINE = "Source: Ministry of Finance, Japan (Public Data License 1.0)";
export const JP_TIME_NOTE = "time not published";
export const SOMA_NOTE = "excludes SOMA (System Open Market Account) amounts";
export const SHARE_DENOMINATOR = "share of the competitive total = indirect + direct + primary-dealer competitive awards";

const num = (v) => (v === null || v === undefined || v === "" ? null : Number(v));

/** US dollars -> "$42.0 bn" (1 decimal); null for an empty value. */
export function fmtBn(dollars) {
  const v = num(dollars);
  return v === null || !Number.isFinite(v) ? null : `$${(v / 1e9).toFixed(1)} bn`;
}

/** Exact dollars for the hover title: "$42,000,000,000". */
export function fmtDollars(dollars) {
  const v = num(dollars);
  return v === null ? "" : `$${Math.round(v).toLocaleString("en-US")}`;
}

/** Basis points to 1 decimal, signed (decision 85(3)): 0.0058 percentage points -> "+0.6 bp". */
export function fmtBp(pctPoints) {
  return pctPoints === null || pctPoints === undefined ? "—" : fmtSigned(pctPoints * 100, 1, "bp");
}

export function statusWords(row) {
  if (isDe(row)) return deStatusWords(row);
  if (isJp(row)) return jpStatusWords(row);
  if (row.status === "result") return "result";
  if (row.status === "announced") return `announced: ${fmtBn(row.offering_amount)}`;
  return "planned (size not yet announced)";
}

/** The security without "US" and "auction" (decision 97(4); bills: decision 107(11)): a reopening by its original term, with the remaining
 *  (published) term after it when the two differ: "10-Year Note (reopening, 9-Year 10-Month remaining)"; a reopening
 *  whose terms are equal: "13-Week Bill (reopening)"; a new issue as published: "10-Year TIPS". Upcoming-only rows carry
 *  no original term, so they read by their published term. */
export function shortTitle(row) {
  if (isDe(row)) return deShortTitle(row);
  if (isJp(row)) return jpShortTitle(row);
  const term = row.security_term || "";
  const desc = row.security_desc || term;
  const type = term && desc.startsWith(term) ? desc.slice(term.length).trim() : (row.security_type || "");
  if (row.reopening !== "Yes") return desc;
  const orig = row.original_security_term || "";
  // Decision 107(11), C2 (replaces 97(4) for bills only): a reopened bill is named by its current term, the original
  // after it: "4-Week Bill (reopening of a 17-week bill)". Notes and bonds keep the original term first, as the market
  // names them: "10-Year Note (reopening, 9-Year 10-Month remaining)".
  if (orig && orig !== term && /bill/i.test(type || row.security_type || "")) {
    return `${desc} (reopening of a ${orig.toLowerCase()} ${(type || "bill").toLowerCase()})`.replace(/\s+/g, " ");
  }
  if (orig && orig !== term) return `${orig} ${type} (reopening, ${term} remaining)`.replace(/\s+/g, " ");
  return `${desc} (reopening)`;
}

/** "US 10-Year Note auction (reopening, 9-Year 10-Month remaining)". */
export function auctionTitle(row) {
  if (isDe(row)) return deTitle(row);
  if (isJp(row)) return jpTitle(row);
  const s = shortTitle(row);
  const i = s.indexOf(" (reopening");
  return i < 0 ? `US ${s} auction` : `US ${s.slice(0, i)} auction${s.slice(i)}`;
}

/** Decision 97(1): SOMA is awarded outside the offering; tendered and accepted include it, the bid-to-cover excludes it.
 *  Returns { soma, line, b2cTitle } (line null when there is no SOMA award). */
export function somaParts(row) {
  const soma = num(row.soma_awarded) || 0;
  const t = num(row.tendered), a = num(row.accepted);
  const line = soma > 0 ? `${fmtBn(soma)} (outside the offering)` : null;
  let b2cTitle = "";
  if (t !== null && a !== null && a - soma > 0) {
    const r = (t - soma) / (a - soma);
    b2cTitle = `(tendered − SOMA) / (accepted − SOMA) = (${(t / 1e9).toFixed(1)} − ${(soma / 1e9).toFixed(1)}) / `
      + `(${(a / 1e9).toFixed(1)} − ${(soma / 1e9).toFixed(1)}) = ${r.toFixed(2)}`;
  }
  return { soma, line, b2cTitle, ratio: t !== null && a !== null && a - soma > 0 ? (t - soma) / (a - soma) : null };
}

/** "Allotted at high", by kind: notes, bonds and TIPS by yield, bills by rate, FRNs by discount margin (97(5)). */
export function allottedAtHigh(row) {
  const v = row.kind === "frn" ? row.allotted_at_high_dm_pct
    : (row.kind === "bill" || row.kind === "cmb") ? (row.allotted_at_high_rate_pct || row.allotted_at_high_pct)
      : (row.allotted_at_high_pct || row.allotted_at_high_rate_pct);
  return v ? `${Number(v).toFixed(2)}%` : null;
}

/** "-05:00" -> "EST", "-04:00" -> "EDT" (America/New_York). */
function nyZone(iso) {
  return /-04:00$/.test(iso) ? "EDT" : /-05:00$/.test(iso) ? "EST" : "";
}

/** One stored auction as a calendar entry (the page's New York time convention). */
export function toCalendarEvent(row) {
  if (isDe(row)) return deCalendarEvent(row);
  if (isJp(row)) return jpCalendarEvent(row);
  const iso = row.close_time_ny || "";
  const time = iso ? iso.slice(11, 16) : "";
  return {
    kind: "auction", country: "US", type: "auction", uid: `auction-${row.security_id}-${row.auction_date}`,
    date_ny: row.auction_date, time_ny: time || "—", tz_ny: time ? nyZone(iso) : "",
    // untimed entries (upcoming rows publish no close time) sort after the timed ones of their day
    time_utc: iso ? new Date(iso).toISOString() : untimedUtc(row.auction_date),
    time_raw: row.close_time_local ? `${row.close_time_local} New York (Fiscal Data labels it "EST")` : "close time not published",
    title: auctionTitle(row), security_id: row.security_id, status_words: statusWords(row), row,
  };
}

/** The main rate line of a result: high yield (TIPS real), a bill's investment rate beside its discount rate, an FRN's
 *  high discount margin. */
export function rateLine(row) {
  const pct = (v) => `${Number(v).toFixed(3)}%`;
  if (row.kind === "bill" || row.kind === "cmb") {
    const parts = [];
    if (row.investment_rate) parts.push(`investment rate (bond-equivalent) ${pct(row.investment_rate)}`);
    if (row.high_rate) parts.push(`discount rate ${pct(row.high_rate)}`);
    return parts.join(" · ") || "no rate published";
  }
  if (row.kind === "frn") return row.high_discount_margin ? `high discount margin ${pct(row.high_discount_margin)}` : "no margin published";
  if (!row.high_yield) return "no yield published";
  return `high yield ${pct(row.high_yield)}${row.kind === "tips" ? " (real)" : ""}`;
}

/** Indirect, direct and primary-dealer awards with their shares of the competitive total (the three summed). */
export function awardShares(row) {
  const parts = [["indirect", row.indirect_awarded], ["direct", row.direct_awarded], ["primary dealers", row.primary_dealer_awarded]]
    .map(([label, v]) => ({ label, value: num(v) }));
  const total = parts.reduce((s, p) => s + (p.value || 0), 0);
  if (!parts.some((p) => p.value !== null) || total <= 0) return { total: null, parts: [], denominator: SHARE_DENOMINATOR };
  return {
    total, denominator: SHARE_DENOMINATOR,
    parts: parts.map((p) => ({ ...p, share: p.value === null ? null : p.value / total, text: p.value === null ? `${p.label} —`
      : `${p.label} ${fmtBn(p.value)} (${(100 * p.value / total).toFixed(1)}%)` })),
  };
}

/** The curve comparison in words: [main sentence, difference, label line] or a "no comparison" sentence. Never a tail. */
/** Decision 98(3): under every US comparison, the curve's inputs as Treasury states them. */
export const CURVE_INPUTS_LINE = "Curve: Treasury par curve from bid-side indicative quotes at about 3:30 PM ET (Treasury "
  + "methodology); a gap of a basis point or two is expected from bid-side quoting and timing.";

/** Decision 98(2): a bill's published investment rate and the value compared, in words. */
export function conversionLine(c) {
  if (!c || c.published_investment_rate === undefined) return null;
  const pub = Number(c.published_investment_rate).toFixed(3);
  if (c.conversion && c.conversion.startsWith("no conversion")) {
    return `Investment rate ${pub}% compared as published (${c.conversion}; ${c.days} days)`;
  }
  const val = c.converted_value !== undefined ? c.converted_value : c.auction_value;
  return `Investment rate ${pub}% → ${Number(val).toFixed(3)}% (${c.conversion}; ${c.days} days, ${c.year_basis}-day year)`;
}

/** [main, difference, label, ...notes]: notes are the bill conversion (bills) and the curve-inputs line (decision 98). */
export function comparisonLines(row) {
  const c = row.curve_comparison;
  if (!c) return row.status === "result" ? ["No curve comparison."] : [];
  if (c.value === null || c.value === undefined) {
    const conv = conversionLine(c);
    return [`No curve comparison: ${c.reason}.`, ...(conv ? ["", "", conv] : [])];
  }
  const yrs = Number(c.years).toFixed(2);
  const main = `MacroLab curve on the day: ${Number(c.value).toFixed(3)}% (${c.curve}, ${yrs} years, PCHIP)`;
  const diff = `auction − curve: ${fmtBp(c.auction_value - c.value)}`;
  const label = c.label + (c.curve_date && c.curve_date !== row.auction_date ? ` (curve of ${c.curve_date})` : "")
    + (c.held_at_end ? `; ${c.held_at_end}` : "");
  const conv = conversionLine(c);
  return [main, diff, label, ...(conv ? [conv] : []), CURVE_INPUTS_LINE];
}

/** The next `n` US auctions (planned or announced) by close time from `nowMs`, ties broken by CUSIP. */
export function nextAuctions(rows, nowMs, n = 3) {
  return rows.filter((r) => r.status !== "result")
    .map((r) => ({ r, t: Date.parse(toCalendarEvent(r).time_utc) }))
    .filter(({ t }) => t >= nowMs)
    .sort((a, b) => a.t - b.t || (a.r.security_id < b.r.security_id ? -1 : a.r.security_id > b.r.security_id ? 1 : 0))
    .slice(0, n).map(({ r }) => r);
}

/** The side panel's line for one upcoming auction: "Tue 25 Nov 13:00 · 7-Year Note · $44.0 bn". */
export function panelLine(row) {
  if (isDe(row)) {
    const t = row.close_time_local ? ` ${row.close_time_local}` : "";
    return `${panelDay(row.auction_date)}${t} · DE ${deShortTitle(row, true)} · ${deSize(row)}${t ? "" : ` · bid deadline ${deDeadlineNote(row)}`}`;
  }
  if (isJp(row)) return `${panelDay(row.auction_date)} · JP ${jpShortTitle(row, true)} · ${jpSize(row)} · ${JP_TIME_NOTE}`;
  const ev = toCalendarEvent(row);
  const [y, m, d] = row.auction_date.split("-").map(Number);
  const day = new Date(Date.UTC(y, m - 1, d)).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" })
    .replace(",", "");
  const size = row.status === "announced" ? fmtBn(row.offering_amount) : "size not yet announced";
  return `${day}${ev.time_ny !== "—" ? ` ${ev.time_ny} ET` : ""} · ${shortTitle(row)} · ${size}`;   // 101(7)
}

/** The /calendar link for an auction: its week and its entry's anchor. */
export function calendarHref(row, weekStart) {
  return `/calendar?week=${weekStart}&date=${row.auction_date}#${toCalendarEvent(row).uid}`;
}

function panelDay(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" })
    .replace(",", "");
}

// ---- Japan (decision 99, Part C) ---------------------------------------------------------------------------------
// Rows from GET /api/auctions?country=jp (decision 98, A-3): MoF pages and history files; amounts in billion yen,
// yields simple (Japanese convention), no time of day published, the comparison computed in Python.

export function isJp(row) {
  return String(row.country || "").toLowerCase() === "jp";
}

/** An untimed entry's sort time: the end of its New York day (05:00 UTC the next day), so it follows every timed entry
 *  of that date (a New York day ends at 04:59 UTC in winter, 03:59 in summer). */
export function untimedUtc(dateNy) {
  const d = new Date(`${dateNy}T12:00:00Z`);
  return new Date(d.getTime() + 86400000).toISOString().slice(0, 10) + "T05:00:00Z";
}

/** Billion yen -> "¥2,600.0 bn" (1 decimal); null for an empty value. */
export function fmtYen(bn) {
  const v = num(bn);
  return v === null || !Number.isFinite(v) ? null
    : `¥${v.toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} bn`;
}

/** The exact stored value for the hover title: "2600" -> "2,600 billion yen", "1.226" -> "1.226 billion yen". */
export function yenExact(bn) {
  const v = num(bn);
  if (v === null) return "";
  const [i, f] = String(bn).split(".");
  return `${Number(i).toLocaleString("en-US")}${f ? `.${f}` : ""} billion yen`;
}

/** A signed published figure with a true minus sign: "-0.017" -> "−0.017". */
export function signed(text) {
  const t = String(text ?? "");
  return t.startsWith("-") ? `−${t.slice(1)}` : t;
}

const capTerm = (t) => String(t || "").replace(/(\d+)-(year|month|week)/i, (_, n, u) => `${n}-${u[0].toUpperCase()}${u.slice(1).toLowerCase()}`);

/** A yield auction (decision 99(2)): the 40-year JGB and the Climate Transition Bonds publish the highest accepted
 *  yield and its price. */
export function jpYieldAuction(row) {
  return row.kind === "climate" || (row.kind === "jgb" && /^40-year$/i.test(row.term || ""));
}

/** "10-Year JGB No. 384", "3-Month Treasury Discount Bill No. 1421", "Liquidity Enhancement Auction (remaining 1–5
 *  years)", "10-Year Inflation-Indexed JGB No. 31", "5-Year Climate Transition Bond No. 6"; `withReopening` adds
 *  " (reopening)" (the side panel). */
export function jpShortTitle(row, withReopening = false) {
  if (row.kind === "liquidity") {
    const m = /remaining maturities of ([\d.]+)\s*-\s*([\d.]+) years/i.exec(row.security_desc || row.security_id || "");
    return m ? `Liquidity Enhancement Auction (remaining ${m[1]}–${m[2]} years)` : "Liquidity Enhancement Auction";
  }
  const term = capTerm(row.term);
  const name = { tbill: "Treasury Discount Bill", climate: "Climate Transition Bond", jgbi: "Inflation-Indexed JGB",
    floating: "Floating-rate JGB" }[row.kind] || "JGB";
  const no = row.issue_number ? ` No. ${row.issue_number}` : "";
  return `${term ? `${term} ` : ""}${name}${no}${withReopening && row.reopening === "Yes" ? " (reopening)" : ""}`;
}

/** "JP 10-Year JGB No. 384 auction", "JP 40-Year JGB auction (reopening)", "JP Liquidity Enhancement Auction
 *  (remaining 1–5 years)". A reopening is a row the API marks (the announcement says so, or an earlier auction of the
 *  same issue is stored). */
export function jpTitle(row) {
  if (row.kind === "liquidity") return `JP ${jpShortTitle(row)}`;
  return `JP ${jpShortTitle(row)} auction${row.reopening === "Yes" ? " (reopening)" : ""}`;
}

function jpSize(row) {
  if (row.offering_amount) return `about ${fmtYen(row.offering_amount)}`;
  return row.status === "announced" ? "offering not read" : "size not yet announced";
}

export function jpStatusWords(row) {
  if (row.status === "result") return "result";
  if (row.status === "announced") return row.offering_amount ? `announced: about ${fmtYen(row.offering_amount)}` : "announced";
  return "planned (size not yet announced)";
}

const slug = (s) => String(s).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");

/** A Japanese auction as an untimed calendar entry on its auction date (Tokyo), after the timed entries of that date. */
export function jpCalendarEvent(row) {
  return {
    kind: "auction", country: "JP", type: "auction", uid: `auction-jp-${slug(row.security_id)}-${row.auction_date}`,
    date_ny: row.auction_date, time_ny: "—", tz_ny: "", untimed: true, time_utc: untimedUtc(row.auction_date),
    time_raw: `${JP_TIME_NOTE} (auction date ${row.auction_date}, Tokyo)`,
    title: jpTitle(row), security_id: row.security_id, status_words: jpStatusWords(row), row,
  };
}

/** The short result figure beside the title: "lowest price 102.32 · yield 2.800%" or the highest spread. */
export function jpBrief(row) {
  if (row.status === "announced") return row.offering_amount ? `about ${fmtYen(row.offering_amount)}` : "";
  if (row.status !== "result") return "";
  if (row.kind === "liquidity") return row.highest_spread ? `highest spread ${signed(row.highest_spread)}%` : "no spread published";
  if (!row.lowest_price && !row.stop_yield) return "no price published";
  return jpYieldAuction(row)
    ? `highest yield ${row.stop_yield}% · price ${row.lowest_price}`
    : `lowest price ${row.lowest_price} · yield ${row.stop_yield}%`;
}

/** Decision 100(1)-(2): the yield auctions (40-year JGB, Climate Transition Bonds) publish a semi-annual compound
 *  yield, compared with the curve as published. */
export const JP_YIELD_AUCTION_NOTE = "semi-annual compound, as published";

/** The comparison as {text, title, note} lines: the compound yield (with its assumptions in the title), the curve and
 *  the difference; then the label (and the climate note); or "No curve comparison: <reason>." */
export function jpComparisonLines(row) {
  const c = row.curve_comparison;
  if (row.status !== "result") return [];
  if (!c) return [{ text: "No curve comparison." }];
  if (c.value === null || c.value === undefined) return [{ text: `No curve comparison: ${c.reason}.` }];
  const curve = `MacroLab curve on the day: ${Number(c.value).toFixed(3)}% (${c.curve}, ${Number(c.years).toFixed(2)} years, PCHIP)`
    + (c.curve_date && c.curve_date !== row.auction_date ? ` (curve of ${c.curve_date})` : "");
  const diff = `auction − curve: ${fmtBp(c.auction_value - c.value)}`;
  let first;
  if (row.kind === "tbill") {
    first = `Simple yield ${Number(c.simple_from_price).toFixed(4)}% from the price → ${Number(c.auction_value).toFixed(3)}% `
      + `(semi-annual compounding, 365-day basis, ${c.days} days)`;
  } else if (c.yield_basis === "published") {
    first = `Compound yield (as published, yield auction) ${Number(c.auction_value).toFixed(3)}%`;
  } else {
    first = `Compound yield (semi-annual) ${Number(c.auction_value).toFixed(3)}% (from the lowest accepted price)`;
  }
  const title = c.yield_basis === "published"
    ? "The MoF publishes a yield auction's yield as a semi-annual compound yield: it reproduces from the published price "
      + "within the price's rounding (decision 100(1)-(2)); compared with the curve without conversion."
    : (c.assumptions || []).join("; ");
  const out = [{ text: `${first}; ${curve}; ${diff}`, title }];
  out.push({ text: c.label + (c.held_at_end ? `; ${c.held_at_end}` : ""), note: true });
  if (c.note) out.push({ text: c.note, note: true });
  return out;
}

/** The details as [label, value, hover title] (decision 99, C3). */
export function jpDetailLines(row) {
  const out = [];
  const y = (v) => (v ? `${v}%` : "—");
  // history-file rows carry the sheet name in their description: the title's name is used instead
  const desc = row.kind === "liquidity" || row.source === "history file" ? jpShortTitle(row) : (row.security_desc || jpShortTitle(row));
  const dates = [row.issue_date && `issue ${row.issue_date}`, row.maturity_date && `maturity ${row.maturity_date}`,
    row.coupon_rate && `coupon ${row.coupon_rate}%`].filter(Boolean).join(", ");
  out.push(["Issue", `${desc}${row.reopening === "Yes" ? " (reopening)" : ""}${dates ? `, ${dates}` : ""}`, ""]);
  out.push(["Auction", `${row.auction_date} (Tokyo); ${JP_TIME_NOTE}`, ""]);
  if (!row.announcement_date && row.offering_amount) {          // from the history file: as stated there, no "about"
    out.push(["Offering", `${fmtYen(row.offering_amount)} (history file)`, yenExact(row.offering_amount)]);
  } else if (row.announcement_date) {
    out.push(["Announced", `${row.announcement_date || "—"}; offering ${row.offering_amount ? `about ${fmtYen(row.offering_amount)}` : "not stated"}`,
      yenExact(row.offering_amount)]);
  }
  if (row.status !== "result") return out;
  out.push(["Bids and accepted", `${fmtYen(row.competitive_bids) || "—"} competitive bids · ${fmtYen(row.accepted) || "—"} accepted`,
    `competitive bids ${yenExact(row.competitive_bids)}; accepted ${yenExact(row.accepted)}`]);
  if (row.kind === "liquidity") {
    out.push(["Highest accepted spread", `${signed(row.highest_spread) || "—"}% (spread from the reference rate)`, ""]);
    out.push(["Average accepted spread", `${signed(row.average_spread) || "—"}% (spread from the reference rate)`, ""]);
    if (row.allotment_at_highest_spread_pct) out.push(["Allotment at the highest spread", `${row.allotment_at_highest_spread_pct}%`, ""]);
  } else {
    const conv = "(simple yield, Japanese convention)";
    if (jpYieldAuction(row)) {
      out.push(["Highest accepted yield", `${y(row.stop_yield)} (${JP_YIELD_AUCTION_NOTE}); price ${row.lowest_price || "—"} (per ¥100 face)`, ""]);
    } else {
      out.push(["Lowest accepted price", `${row.lowest_price || "—"} (per ¥100 face); yield ${y(row.stop_yield)} ${conv}`, ""]);
    }
    if (row.average_price || row.average_yield) {
      out.push(["Weighted average price", `${row.average_price || "—"}; yield ${y(row.average_yield)}`, ""]);
    }
    if (row.allotment_at_lowest_pct) {
      out.push([jpYieldAuction(row) ? "Allotment at the highest yield" : "Allotment at the lowest price", `${row.allotment_at_lowest_pct}%`, ""]);
    }
    if (row.noncompetitive) out.push(["Non-competitive", fmtYen(row.noncompetitive), yenExact(row.noncompetitive)]);
    if (row.nonprice_1 || row.nonprice_2) {
      out.push(["Non-price-competitive", `I ${fmtYen(row.nonprice_1) || "—"} · II ${fmtYen(row.nonprice_2) || "—"}`,
        `I ${yenExact(row.nonprice_1) || "—"}; II ${yenExact(row.nonprice_2) || "—"}`]);
    }
  }
  if (row.bid_to_cover) {
    out.push(["Bid-to-cover", `${Number(row.bid_to_cover).toFixed(2)} (computed by MacroLab: competitive bids / accepted)`, ""]);
  }
  return out;
}


// ---- Germany (decision 100, Part D) ------------------------------------------------------------------------------
// Rows from GET /api/auctions?country=de (decision 100, A-4): the Bundesbank's Bund Bidding System JSON, one row per
// ISIN; amounts in million euros; times as published in Frankfurt (CET/CEST); the comparison computed in Python.

export const DE_SOURCE_LINE = "Source: Deutsche Bundesbank";
export const DE_TIME_NOTE = "time not published";
/** Decision 106(1): the deadline text the server derives from the join result (bid_deadline_note), without its
 *  "bid deadline " prefix: "not stored (tender announcement not read)" or "not published". */
export function deDeadlineNote(row) {
  const n = row.bid_deadline_note || "";
  return n.startsWith("bid deadline not ") ? n.slice("bid deadline ".length) : "not published";
}
export const DE_RETENTION_LABEL = "Retention Quote (Own Account of the Federal Government)";

export function isDe(row) {
  return String(row.country || "").toLowerCase() === "de";
}

/** Million euros -> "€3.0 bn" (1 decimal); null for an empty value. */
export function fmtEurBn(mn) {
  const v = num(mn);
  return v === null || !Number.isFinite(v) ? null
    : `€${(v / 1000).toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} bn`;
}

/** The exact stored value for the hover title: "2621" -> "2,621 mn EUR". */
export function eurExact(mn) {
  const v = num(mn);
  return v === null ? "" : `${v.toLocaleString("en-US", { maximumFractionDigits: 6 })} mn EUR`;
}

/** The original term from the designation: "(12 months)" -> "12-Month"; "issue of 2026 (2036)" -> "10-Year". */
export function deTerm(row) {
  const d = row.security_desc || "";
  const m = /\((\d+) months?\)/i.exec(d);
  if (m) return `${m[1]}-Month`;
  const y = /(\d{4})\D{0,12}\((\d{4})\)/.exec(d);
  if (y && Number(y[2]) > Number(y[1])) return `${Number(y[2]) - Number(y[1])}-Year`;
  return "";
}

function deName(row) {
  const cls = (row.product_class || "").toLowerCase();
  const base = cls.includes("treasury note") ? "Schatz" : cls.includes("federal note") ? "Bobl" : "Bund";
  return { bund: "Bund", bobl: "Bobl", schatz: "Schatz", bubill: "Bubill", green: `Green ${base}`,
    linker: `Inflation-Linked ${base}` }[row.kind] || row.product_class || "security";
}

/** Decision 101(8), as 97(4): a reopening's remaining term when it differs from the original. Bubills: the published
 *  "residual 3 months" -> "3 months"; coupon securities: whole months from the value date (or auction date) to maturity,
 *  "9 years 8 months", shown only when it differs from the original term. */
export function deRemaining(row) {
  if (row.reopening !== "Yes") return "";
  const r = /residual (\d+) months?/i.exec(row.security_desc || "");
  if (r) return `${r[1]} month${r[1] === "1" ? "" : "s"}`;
  const from = row.value_date || row.auction_date;
  if (!from || !row.maturity_date) return "";
  const [y0, m0, d0] = from.split("-").map(Number);
  const [y1, m1, d1] = row.maturity_date.split("-").map(Number);
  const months = (y1 - y0) * 12 + (m1 - m0) - (d1 < d0 ? 1 : 0);
  const t = /^(\d+)-Year$/.exec(deTerm(row));
  if (t && months === Number(t[1]) * 12) return "";
  const yy = Math.floor(months / 12), mm = months % 12;
  return [yy ? `${yy} year${yy === 1 ? "" : "s"}` : "", mm ? `${mm} month${mm === 1 ? "" : "s"}` : ""].filter(Boolean).join(" ");
}

function deReopenText(row) {
  if (row.reopening !== "Yes") return "";
  const rem = deRemaining(row);
  return rem ? ` (reopening, ${rem} remaining)` : " (reopening)";
}

/** "10-Year Bund", "12-Month Bubill", "5-Year Green Bobl"; `withReopening` adds the reopening text (the side panel). */
export function deShortTitle(row, withReopening = false) {
  const t = deTerm(row);
  return `${t ? `${t} ` : ""}${deName(row)}${withReopening ? deReopenText(row) : ""}`;
}

/** "DE 10-Year Bund auction (reopening, 9 years 8 months remaining)", "DE 12-Month Bubill auction (reopening, 3 months
 *  remaining)" (the ISIN follows in its own span, as the US CUSIP). */
export function deTitle(row) {
  return `DE ${deShortTitle(row)} auction${deReopenText(row)}`;
}

function deSize(row) {
  return row.envisaged_increase ? fmtEurBn(row.envisaged_increase) : "size not yet announced";
}

export function deStatusWords(row) {
  if (row.status === "result") return "result";
  if (row.status === "announced") return row.envisaged_increase ? `announced: ${fmtEurBn(row.envisaged_increase)}` : "announced";
  return "planned (size not yet announced)";
}

/** A German auction as a calendar entry at its bid deadline (New York time on the page, Frankfurt time on hover);
 *  without a published deadline, untimed after the timed entries of its date. */
export function deCalendarEvent(row) {
  const base = { kind: "auction", country: "DE", type: "auction", uid: `auction-de-${row.security_id}-${row.auction_date}`,
    title: deTitle(row), security_id: row.security_id, status_words: deStatusWords(row), row };
  if (!row.close_time_utc) {
    return { ...base, date_ny: row.auction_date, time_ny: "—", tz_ny: "", untimed: true, time_utc: untimedUtc(row.auction_date),
      time_raw: `bid deadline ${deDeadlineNote(row)} (auction ${row.auction_date}, Frankfurt)` };
  }
  const t = new Date(row.close_time_utc);
  const parts = Object.fromEntries(new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", year: "numeric",
    month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZoneName: "short" })
    .formatToParts(t).map((x) => [x.type, x.value]));
  return { ...base, date_ny: `${parts.year}-${parts.month}-${parts.day}`, time_ny: `${parts.hour}:${parts.minute}`,
    tz_ny: parts.timeZoneName, time_utc: t.toISOString(),
    time_raw: `bid deadline ${row.close_time_local} (Frankfurt)` };            // the row shows "As published: …"
}

/** The short figure beside the title. */
export function deBrief(row) {
  if (row.status === "announced") return deSize(row) === "size not yet announced" ? "" : deSize(row);
  if (row.status !== "result") return "";
  const avg = row.average_yield ? ` · average yield ${row.average_yield}%` : "";
  if (row.stop_yield) return `highest accepted yield ${row.stop_yield}%${avg}`;
  if (row.stop_price) return `lowest accepted price ${row.stop_price}${avg}`;
  return avg.slice(3);
}

/** The comparison as {text, title, note} lines, or the reason. */
export function deComparisonLines(row) {
  const c = row.curve_comparison;
  if (row.status !== "result") return [];
  if (!c) return [{ text: "No curve comparison." }];
  const chk = c.check && c.check.ok ? `Convention check: ${c.check.convention} reproduces the published average yield `
    + `(${Number(c.check.computed).toFixed(4)}% vs ${c.check.published}%)${c.check.resolution ? `; ${c.check.resolution}` : ""}.` : null;
  // 101(5): the stop yield computed from the lowest accepted price (price-quoted auctions whose check passed)
  const stop = c.stop_yield_computed !== undefined && c.stop_yield_computed !== null
    ? { text: `Stop yield (computed) ${Number(c.stop_yield_computed).toFixed(3)}%; average${c.average_basis === "recomputed" ? " (recomputed)" : ""} − stop: `
      + `${fmtBp(c.average_minus_stop_bp / 100)}`, note: true } : null;
  if (c.value === null || c.value === undefined) {
    return [{ text: `No curve comparison: ${c.reason}.` }, ...(chk ? [{ text: chk, note: true }] : []), ...(stop ? [stop] : [])];
  }
  const curveDay = c.curve_date && c.curve_date !== row.auction_date ? ` (curve of ${c.curve_date})` : "";
  if (c.curve === "ECB AAA curve (euro area)") {          // item 16b (brief C4): a Bubill off the ECB AAA curve
    const bill = `Bill priced off the ECB AAA curve: ${Number(c.model_price).toFixed(4)} (AAA spot ${Number(c.zero_rate).toFixed(3)}%, `
      + `continuous, ${c.year_fraction})${curveDay}; money-market yield (ACT/360) ${Number(c.value).toFixed(3)}%; `
      + `auction average yield ${Number(c.auction_value).toFixed(3)}%; auction − curve: ${fmtBp(c.auction_value - c.value)}`;
    const o = [{ text: bill, title: c.method || "" }, { text: c.label + (c.held_at_end ? `; ${c.held_at_end}` : ""), note: true }];
    if (chk) o.push({ text: chk, note: true });
    return o;
  }
  const text = `Bond priced off the curve: ${Number(c.model_price).toFixed(3)}, yield ${Number(c.value).toFixed(3)}% `
    + `(${Number(c.years).toFixed(2)} years)${curveDay}; auction weighted average yield${c.average_basis === "recomputed" ? " (recomputed)" : ""} ${Number(c.auction_value).toFixed(3)}%; `
    + `auction − curve: ${fmtBp(c.auction_value - c.value)}`;
  const out = [{ text, title: c.method || "" }, { text: c.label + (c.held_at_end ? `; ${c.held_at_end}` : ""), note: true }];
  if (chk) out.push({ text: chk, note: true });
  if (stop) out.push(stop);
  return out;
}

/** The details as [label, value, hover title] (decision 100, D2). */
export function deDetailLines(row) {
  const out = [];
  const sec = [row.security_desc, `ISIN ${row.security_id}`, row.product_class,
    row.coupon_rate ? `coupon ${row.coupon_rate}% (annual)` : "", row.value_date ? `value date ${row.value_date}` : "",
    row.maturity_date ? `maturity ${row.maturity_date}` : ""].filter(Boolean).join(", ");
  out.push(["Security", sec, ""]);
  // 101(8): an allotment shows the bid deadline its tender's announcement or invitation published, else the note
  out.push(["Bidding", !row.close_time_local ? `${row.auction_date}; bid deadline ${deDeadlineNote(row)}`
    : row.status === "result" ? `${row.auction_date}, bid deadline ${row.close_time_local} (Frankfurt; from the tender's announcement)`
      : `${row.auction_date}${row.bid_from_local ? ` ${row.bid_from_local.replace(/ CES?T$/, "")}–` : " until "}${row.close_time_local} (Frankfurt)`, ""]);
  if (row.envisaged_increase || row.intended_volume) {
    const parts = [row.envisaged_increase ? `envisaged increase ${fmtEurBn(row.envisaged_increase)} (including the retention quote)` : "",
      row.intended_volume ? `tender total ${fmtEurBn(row.intended_volume)}` : ""].filter(Boolean).join("; ");
    out.push(["Announced", parts, [eurExact(row.envisaged_increase), eurExact(row.intended_volume)].filter(Boolean).join("; ")]);
  }
  if (row.status !== "result") return out;
  out.push(["Bids", `${fmtEurBn(row.total_bid_amount) || "—"} total · ${fmtEurBn(row.competitive_bids) || "—"} competitive · `
    + `${fmtEurBn(row.noncompetitive_bids) || "—"} non-competitive`,
  `total ${eurExact(row.total_bid_amount)}; competitive ${eurExact(row.competitive_bids)}; non-competitive ${eurExact(row.noncompetitive_bids)}`]);
  out.push(["Allotment", fmtEurBn(row.allotment) || "—", eurExact(row.allotment)]);
  if (row.stop_yield) out.push(["Highest accepted yield", `${row.stop_yield}%`, ""]);
  if (row.stop_price) out.push(["Lowest accepted price", `${row.stop_price} (per 100 face)`, ""]);
  if (row.average_price || row.average_yield) {
    out.push(["Weighted average price", `${row.average_price || "—"}; yield ${row.average_yield ? `${row.average_yield}%` : "—"}`, ""]);
  }
  if (row.allotment_rate_marginal_pct || row.allotment_rate_noncomp_pct) {
    const at = row.stop_yield ? "at the highest accepted yield" : "at the lowest accepted price";
    out.push(["Allotment rates", `${row.allotment_rate_marginal_pct || "—"}% ${at} · ${row.allotment_rate_noncomp_pct || "—"}% non-competitive`, ""]);
  }
  if (row.bid_to_cover) out.push(["Bid-to-cover", `${row.bid_to_cover} (published cover ratio)`, ""]);
  if (row.retention) out.push([DE_RETENTION_LABEL, eurExact(row.retention), ""]);
  if (row.increase || row.total_issue_volume) {
    out.push(["Issue volume", `increase ${fmtEurBn(row.increase) || "—"}; ${fmtEurBn(row.previous_issue_volume) || "—"} → `
      + `${fmtEurBn(row.total_issue_volume) || "—"}`, `increase ${eurExact(row.increase)}; previous ${eurExact(row.previous_issue_volume)}; `
      + `total ${eurExact(row.total_issue_volume)}`]);
  }
  if (row.result_published_local) out.push(["Result published", row.result_published_local, ""]);
  return out;
}
