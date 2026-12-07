// Decision 151(7): book → exposure → stress → VaR as one visible chain on /factors. Pure functions (Node-tested):
// the active book's label, each section's input/output line, the chain strip in the model bar, the empty states and
// the Stress breakdown's rows. No page state is read here.

export const NO_BOOK = "No book: tick 'Use a hypothetical book' above, or enter positions.";   // register 13.58
export const BOOK_HYP = "Hypothetical book";

const usd0 = (x) => `${x < 0 ? "−" : ""}$${Math.abs(Math.round(x)).toLocaleString("en-US")}`;

/** 151(7)(d): which book is active. `l32` the page's hypothetical-book settings; `book` the server's `book` block
 *  (from /api/factors/var, or the holdings of /book-exposure and /stress). The hypothetical book when its box is
 *  ticked and it has rows; else none (AI Systems register 13.58: RiskVector's state file is no longer read). */
export function activeBook(l32, book) {          // eslint-disable-line no-unused-vars
  if (l32 && l32.hon && (l32.rows || []).length) return { kind: "hypothetical", label: BOOK_HYP, rows: l32.rows.length };
  return { kind: "none", label: "", rows: 0, empty: NO_BOOK };
}

/** The book as a phrase: "the Hypothetical book (2 rows)", "no book". */
export function bookPhrase(b) {
  if (!b || b.kind === "none") return "no book";
  if (b.kind === "hypothetical") return `the ${b.label} (${b.rows} row${b.rows === 1 ? "" : "s"})`;
  return `the ${b.label}`;
}

/** 151(7)(c): the input/output line at the top of each of the four sections. `factors` the chosen factors' names. */
export function ioLine(section, b, factors = []) {
  const model = factors.length ? `the model (${factors.join(", ")})` : "the model";
  switch (section) {
    case "hypothetical":
      return "Uses: the rows you enter here. Gives: the book that Book, Risk, Book exposure, Stress and VaR use while this box is ticked " +
        `(now: ${b && b.kind === "hypothetical" ? "on" : "off"}).`;
    case "book-exposure":
      return `Uses: ${bookPhrase(b)} and ${model}. Gives: $ per +1% (or +1 bp) move in each factor.`;
    case "stress":
      return `Uses: ${bookPhrase(b)} and ${model} (Mode 3: the instruments' covariance). Gives: the scenario's P&L, by factor.`;
    case "var":
      return `Uses: ${bookPhrase(b)} and the window's returns. Gives: the loss not exceeded at 95% and 99%, and the mean ` +
        "loss beyond it (expected shortfall).";
    default:
      return "";
  }
}

/** 151(7)(g): the empty state of a section with no book to run on. */
export function emptyText(b) {
  return (b && b.empty) || NO_BOOK;
}

/** The largest |$ per +1%| factor of Book exposure's column. */
export function topExposure(bx) {
  const rows = (bx && Array.isArray(bx.b)) ? bx.b : [];
  if (!rows.length) return null;
  return rows.reduce((a, r) => (Math.abs(r.b_usd) > Math.abs(a.b_usd) ? r : a));
}

/** The 95% one-period historical VaR row (1-day, or 1-week for weekly returns). */
export function var95(v) {
  const rows = (v && v.var && v.var.rows) || [];
  return rows.find((r) => r.method === "historical" && r.alpha === 0.95 && r.horizon !== "10-day") || null;
}

/** 151(7)(b): the chain strip's parts, each with its section anchor. Parts with no book read "—". */
export function chainParts(b, bx, st, v, gross = null) {
  const none = !b || b.kind === "none";
  const book = none ? "Book: —" : `Book: hypothetical, ${b.rows} rows, gross ${gross == null ? "—" : usd0(gross)}`;
  const top = none ? null : topExposure(bx);
  const unit = top && /bp/.test(top.unit || "") ? "bp" : "%";
  const expo = top ? `Exposure: ${top.name} ${usd0(top.b_usd)} per +1${unit === "bp" ? " bp" : "%"}` : "Exposure: —";
  let stress = "Stress: —";
  if (!none && st && st.result) {
    const r = st.result;
    const scen = st.mode === 3 ? `Mode 3 (stressed volatility)` :
      Object.entries(r.shocks || {}).map(([k, s]) => {
        const row = (r.breakdown && r.breakdown.rows || []).find((x) => x.factor === k);
        const name = row ? row.name : k;
        const u = row && /bp/.test(row.unit) ? " bp" : "%";
        return `${name} ${s > 0 ? "+" : s < 0 ? "−" : ""}${Math.abs(s)}${u}`;
      }).join(", ");
    stress = st.mode === 3 ? `Stress: ${scen} → ${usd0(r.sigma_annual_usd)} a year` : `Stress: ${scen} → ${usd0(r.total_usd)}`;
  }
  const vr = none ? null : var95(v);
  const varText = vr ? `VaR 95%: ${usd0(vr.var_usd)} (${vr.horizon}, historical)` : "VaR 95%: —";
  return [{ href: "#hypothetical", text: book }, { href: "#book-exposure", text: expo }, { href: "#stress", text: stress },
    { href: "#var", text: varText }];
}

/** The chain as one line of text (the parts joined by arrows). */
export function chainText(parts) {
  return parts.map((p) => p.text).join(" → ");
}

/** 151(7)(f): the Stress breakdown's table rows: exposure × move = P&L per factor, the adjustment, the total. */
/** 152(2)-(3): one row per factor with the scenario's exposure and Book exposure's column; ‡ where they differ by
 *  $0.005 or more (no adjustment row). */
export const MARK = "‡";
export const DIFF_MIN = 0.005;
export function breakdownRows(bd) {
  if (!bd || !Array.isArray(bd.rows)) return [];
  return bd.rows.map((r) => ({ factor: r.factor, name: r.name, kind: r.kind,
    unit: /bp/.test(r.unit) ? "bp" : "%", exposure_usd: r.exposure_usd, book_exposure_usd: r.book_exposure_usd,
    move: r.move, pnl_usd: r.pnl_usd, marked: Math.abs(r.exposure_usd - r.book_exposure_usd) >= DIFF_MIN }));
}

/** The sum of the breakdown's P&L, rounded to the cent (it must equal Stress's total to the cent). */
export function breakdownTotal(bd) {
  return Math.round(breakdownRows(bd).reduce((a, r) => a + r.pnl_usd, 0) * 100) / 100;
}
