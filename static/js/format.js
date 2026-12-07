// Display formatting only. No statistics are computed in the browser in Milestone 3a.

const MINUS = "−";

/** Decision 85(3): a signed difference, e.g. fmtSigned(0.27, 2, "pp") -> "+0.27 pp". Rule: the magnitude is rounded
 *  half away from zero at `digits` decimals (after a 12-significant-digit clean-up of binary noise, so 0.005 -> 0.01);
 *  a value that rounds to zero is printed without a sign ("0.00 pp"), never "+0.00" or "−0.00". */
export function fmtSigned(x, digits = 2, unit = "") {
  if (x === null || x === undefined || Number.isNaN(x)) return "—";
  const f = 10 ** digits;
  const n = Math.round(Number((Math.abs(x) * f).toPrecision(12)));
  const text = (n / f).toFixed(digits);
  const sign = n === 0 ? "" : x < 0 ? MINUS : "+";
  return sign + text + (unit ? ` ${unit}` : "");
}

/** Decision 138(5): a plain number at `digits` decimals with the true minus sign (U+2212), never the ASCII hyphen;
 *  a value that rounds to zero prints without a sign. */
export function fmtNum(x, digits = 2) {
  if (x === null || x === undefined || Number.isNaN(x)) return "—";
  const t = Math.abs(x).toFixed(digits);
  return Number(t) === 0 ? (0).toFixed(digits) : (x < 0 ? MINUS : "") + t;
}

function signed(text, value) {
  if (value > 0) return "+" + text;
  if (value < 0) return MINUS + text.replace("-", "");
  return text;
}

/** Decimal return -> percent text, e.g. 0.0123 -> "+1.23%" (signed) or "1.23%". */
export function pct(value, digits = 1, { sign = false, suffix = "%" } = {}) {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const text = (Math.abs(value) * 100).toFixed(digits) + suffix;
  if (value < 0) return MINUS + text;
  return sign && value > 0 ? "+" + text : text;
}

/** Cell value in percent without the % sign: 0.097 -> "9.7", -0.043 -> "−4.3". */
export function cell(value, digits) {
  if (value === null || value === undefined) return "—";
  const text = (value * 100).toFixed(digits);
  if (text.replace(/[-0.]/g, "") === "") return (0).toFixed(digits); // avoid "-0.0"
  return signed(text, value).replace("+", "");
}

/** Ratio text: 0.9462 -> "0.95". */
export function ratio(value, digits = 2) {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const text = Math.abs(value).toFixed(digits);
  return value < 0 && Number(text) !== 0 ? MINUS + text : text;
}

/** Large cumulative callout: +850% style (no decimals at 100% and above). */
export function callout(value) {
  if (value === null || value === undefined) return "—";
  const digits = Math.abs(value) >= 1 ? 0 : 1;
  return pct(value, digits, { sign: true });
}

export function signClass(value) {
  if (value === null || value === undefined) return "empty";
  if (value > 0) return "pos";
  if (value < 0) return "neg";
  return "";
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2026-10-31" -> "October 31, 2026" style, without time zones (dates are calendar dates). */
export function longDate(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  const full = ["January", "February", "March", "April", "May", "June", "July", "August",
    "September", "October", "November", "December"];
  return `${full[m - 1]} ${d}, ${y}`;
}

export function shortMonth(m) {
  return MONTHS[m - 1];
}

export function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
