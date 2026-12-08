// Decision 197: the import page's pure helpers (Node-tested). No DOM, no network.

export const FREQUENCIES = { daily: "Daily", weekly: "Weekly", monthly: "Monthly" };
export const INPUTS = { price: "Prices", return: "Returns" };
export const UNITS = { percent: "Percent (1.2 means 1.2%)", decimal: "Decimal (0.012)" };

/** The settings form's fields from a preview answer: each guess is a choice the user can change. */
export function formFields(p) {
  const s = p.settings || {};
  const meta = p.meta || {};
  const opt = (obj) => Object.entries(obj).map(([value, label]) => ({ value, label }));
  const cols = (p.header || []).map((h) => ({ value: h, label: h }));
  const fields = [
    { key: "delimiter", label: "Columns separated by", value: s.delimiter, options: opt(p.delimiters || {}) },
    { key: "date_column", label: "Date column", value: s.date_column, options: cols },
    { key: "date_format", label: "Date format", value: s.date_format || "",
      options: [...(s.date_format ? [] : [{ value: "", label: "choose…" }]), ...opt(p.date_formats || {})],
      attention: Boolean((p.needs || []).find((n) => n.setting === "date_format")) },
    { key: "value_column", label: "Value column", value: s.value_column,
      options: (p.numeric_columns && p.numeric_columns.length ? p.numeric_columns : p.header || [])
        .map((h) => ({ value: h, label: h })) },
    { key: "input", label: "Values are", value: s.input, options: opt(INPUTS) },
  ];
  if (s.input === "return") fields.push({ key: "unit", label: "Returns are in", value: s.unit, options: opt(UNITS) });
  fields.push(
    { key: "frequency", label: "Frequency", value: s.frequency || "", options: opt(FREQUENCIES) },
    { key: "type", label: "Type", value: meta.type || "other", options: opt(p.types || {}) },
    { key: "basis", label: "Basis", value: meta.basis || "total", options: opt(p.bases || {}) },
    // decision 201(3): net or gross of fees, default net for a manager or fund, gross otherwise
    { key: "returns_basis", label: "Returns are", value: meta.returns_basis || "gross_of_fees", options: opt(p.fees || {}) },
    { key: "currency", label: "Currency", value: s.currency || "USD", options: [{ value: "USD", label: "USD" },
      { value: "other", label: "Another currency" }] },
    { key: "name", label: "Name", value: meta.name || "", text: true },
    { key: "id", label: "Short identifier", value: meta.id || p.suggested_id || "", text: true },
    { key: "close_tz", label: "Closing time zone", value: meta.close_tz || "America/New_York", text: true },
  );
  return fields;
}

/** A short identifier suggested from a name (the server's rule). */
export function suggestId(name) {
  const s = String(name || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  return (s.slice(0, 40).replace(/-+$/, "") || "series");
}

/** The polyline points of a growth-of-100 chart in a w × h box (oldest left), or "" with fewer than two values. */
export function chartPoints(values, w, h, pad = 4) {
  if (!values || values.length < 2) return "";
  const lo = Math.min(...values), hi = Math.max(...values);
  const span = hi - lo || 1;
  return values.map((v, i) => {
    const x = pad + (i * (w - 2 * pad)) / (values.length - 1);
    const y = h - pad - ((v - lo) * (h - 2 * pad)) / span;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(" ");
}

/** Where an import can be opened, as links. */
export function openLinks(rec) {
  const out = [];
  const used = rec.used_in || [];
  const view = rec.frequency === "monthly" ? "monthly" : "daily";
  if (used.includes("Manager Attribution")) out.push({ label: "Manager Attribution", href: `/fund#fund=${rec.slug}&view=${view}` });
  if (used.includes("Portfolio Risk")) out.push({ label: "Portfolio Risk", href: `/factors?ex=${rec.slug}#exposures` });
  if (used.includes("Equity Lab")) out.push({ label: "Equity Lab", href: `/research/equities#eq=${rec.id.toUpperCase()}` });
  return out;
}

/** A two-step button: the first press arms it (its text says so), the second within `ms` acts. */
export function twoStep(state, now, ms = 6000) {
  if (state.armedAt != null && now - state.armedAt <= ms) return { act: true, state: { armedAt: null } };
  return { act: false, state: { armedAt: now } };
}

// Decision 210(4): importing many at once.
const TICKER_NAMES = ["ticker", "symbol", "identifier", "id", "code", "series", "instrument", "security"];

/** True when a file's first line holds a ticker column (a long file of many series). */
export function looksLong(firstLine) {
  const line = String(firstLine || "").replace(/^\uFEFF/, "");
  const delim = [",", ";", "\t", "|"].sort((a, b) => line.split(b).length - line.split(a).length)[0];
  return line.split(delim).some((c) => TICKER_NAMES.includes(c.trim().replace(/^["']|["']$/g, "").toLowerCase()));
}

/** The bulk summary table's text cells for one previewed row. */
export function bulkCells(r) {
  return {
    what: r.ticker ? `${r.ticker} (${r.file})` : r.file,
    rows: r.rows == null ? "—" : String(r.rows),
    dates: r.first && r.last ? `${r.first} to ${r.last}` : "—",
    guess: `${r.frequency || "—"}, ${r.input === "return" ? "returns" : r.input === "price" ? "prices" : "—"}` +
      (r.unit ? ` (${r.unit})` : ""),
    warning: [r.error, ...(r.needs || []), r.warning, r.refused ? `${r.refused} row${r.refused === 1 ? "" : "s"} refused` : "",
      r.exists ? "an import with this identifier exists: it will be replaced" : ""].filter(Boolean).join("; ") || "none",
  };
}

/** A row can be ticked when it was read (no error) and needs no setting the user must choose. */
export const bulkReady = (r) => !r.error && !(r.needs && r.needs.length);
