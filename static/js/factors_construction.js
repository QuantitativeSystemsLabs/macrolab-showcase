// Decision 207(1): the TSMOM factor's construction as settings, in the trend card. The server rebuilds the factor
// (nothing written); this module only holds the settings, sends them and shows what the server says changed.

const $ = (id) => document.getElementById(id);
const FIELDS = { k: "fx-tc-k", vol: "fx-tc-vol", com: "fx-tc-com", warmup: "fx-tc-warmup", weighting: "fx-tc-weighting" };
export const TC_DEFAULTS = { k: "252", vol: "40", com: "60", warmup: "63", weighting: "sector", families: "" };

let st = { ...TC_DEFAULTS };

/** The query part for /api/factors/tsmom: only the settings that differ from the published construction. */
export function constructionQuery(s = st) {
  const q = new URLSearchParams();
  for (const k of Object.keys(TC_DEFAULTS)) {
    const v = String(s[k] ?? "").trim();
    if (v !== "" && v !== TC_DEFAULTS[k]) q.set(k, v);
  }
  return q.toString();
}

/** The drawer's summary line from the server's answer. */
export function constructionSummary(c) {
  if (!c) return "Construction: published";
  return c.changed.length ? `Construction: changed (${c.changed.length})` : "Construction: published (the defaults)";
}

function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") n.className = v; else if (k === "text") n.textContent = v; else n.setAttribute(k, v);
  }
  for (const k of kids) if (k != null) n.append(k);
  return n;
}

let built = false;

/** Fills the drawer from the server's `construction` block (once for the families), and its lines every time. */
export function renderConstruction(c) {
  if (!c) return;
  if (!built) {
    const boxes = [];
    for (const [sec, fams] of Object.entries(c.sectors_all)) {
      boxes.push(el("span", { class: "fx-tc-sector" }, `${sec}: `,
        ...fams.map((f) => el("label", {}, el("input", { type: "checkbox", value: f, checked: "" }), ` ${f} `))));
    }
    $("fx-tc-families").replaceChildren(...boxes);
    $("fx-tc-weighting").replaceChildren(...Object.entries(c.weightings).map(([v, t]) => el("option", { value: v, text: t })));
    built = true;
  }
  const s = c.settings;
  for (const [k, id] of Object.entries(FIELDS)) $(id).value = k === "vol" ? String(Math.round(s.vol_pct * 100) / 100) : String(s[k]);
  for (const b of document.querySelectorAll("#fx-tc-families input")) b.checked = s.families.includes(b.value);
  $("fx-tc-summary").textContent = constructionSummary(c);
  $("fx-tc-changed").textContent = c.changed.length
    ? `Differs from the published construction: ${c.changed.join("; ")}.`
    : "Every setting is the published construction's (the stored factor).";
  $("fx-tc-empty").textContent = c.sectors_empty.length
    ? `No family chosen in ${c.sectors_empty.join(", ")}: left out of the sector weighting.` : "";
  const a = c.aqr;
  $("fx-tc-aqr").textContent = a
    ? `Monthly correlation with AQR's TSMOM over the window's full months (${a.first_month} to ${a.last_month}): ` +
      `${fmtCorr(a.headline)}; sleeves: ${Object.entries(a.sleeves).map(([k, v]) => `${k} ${fmtCorr(v)}`).join(", ")}. ` +
      `${a.source}; ${a.use}.`
    : "AQR's factor is not imported on this machine, so no correlation is shown (import your own workbook with " +
      "import-aqr-tsmom).";
  $("fx-tc-paper").textContent = c.paper_note;
}

function fmtCorr(v) {
  if (!v || v.corr == null) return "—";
  return `${v.corr < 0 ? "−" : "+"}${Math.abs(v.corr).toFixed(3)} (${v.months} months)`;
}

function read() {
  for (const [k, id] of Object.entries(FIELDS)) st[k] = $(id).value;
  const fams = [...document.querySelectorAll("#fx-tc-families input:checked")].map((x) => x.value);
  const all = document.querySelectorAll("#fx-tc-families input").length;
  st.families = fams.length === all ? "" : fams.join(",");
}

/** Binds Apply and Reset; `onChange` reloads the trend card. */
export function initConstruction(onChange) {
  $("fx-tc-apply").addEventListener("click", () => { read(); onChange(); });
  $("fx-tc-reset").addEventListener("click", () => { st = { ...TC_DEFAULTS }; built = false; onChange(); });
}
