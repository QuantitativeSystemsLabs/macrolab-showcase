// Decision 197: the import page. Every guess is a setting; nothing is written before Confirm.
import { formFields, chartPoints, openLinks, twoStep, suggestId, looksLong, bulkCells, bulkReady } from "./import_core.js";

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

let series = null;      // {file, data: Blob, preview}
let book = null;        // {file, data, preview}
let confirmState = { armedAt: null };
let bookState = { armedAt: null };
const deleteState = {};

async function postFile(url, file) {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "text/csv" }, body: file });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || `The server answered ${r.status}`);
  return j;
}

async function postJson(url, body) {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || `The server answered ${r.status}`);
  return j;
}

function show(id, text) { const el = $(id); el.innerHTML = fmt(text || ""); el.hidden = !text; }

// Date formats shown as code (they are patterns, not abbreviations to spell out).
const fmt = (text) => esc(text).replace(/\b(YYYY-MM-DD|MM\/DD\/YYYY|DD\/MM\/YYYY)\b/g, "<code>$1</code>");

// ---------------------------------------------------------------------------
// Templates
// ---------------------------------------------------------------------------

async function templates() {
  const j = await (await fetch("/api/import/templates")).json();
  $("im-template-cards").innerHTML = j.templates.map((t) => `<div class="im-card"><h3>${esc(t.title)}</h3>
    <p>${fmt(t.how)}</p><p><a href="/api/import/template/${esc(t.key)}" download="${esc(t.file)}">Download ${esc(t.file)}</a></p></div>`).join("");
}

// ---------------------------------------------------------------------------
// A series
// ---------------------------------------------------------------------------

function currentSettings() {
  const s = {};
  for (const el of $("im-form").querySelectorAll("[data-key]")) {
    if (el.value !== "") s[el.dataset.key] = el.value;
  }
  return s;
}

let previewSeq = 0;

async function previewSeries(settings) {
  show("im-series-error", "");
  const q = new URLSearchParams({ name: series.file.name });
  if (settings) q.set("settings", JSON.stringify(settings));
  const mine = ++previewSeq;                       // only the newest preview's answer is drawn
  const target = series;
  let p;
  try {
    p = await postFile(`/api/import/preview?${q}`, target.file);
  } catch (e) {
    if (mine !== previewSeq) return;
    show("im-series-error", e.message);
    if (!target.preview) $("im-series-preview").hidden = true;
    return;
  }
  if (mine !== previewSeq || series !== target) return;
  series.preview = p;
  renderSeries();
}

function renderSeries() {
  const p = series.preview;
  $("im-series-preview").hidden = false;
  show("im-series-done", "");
  $("im-file-line").textContent = `${p.file} · ${p.rows_read} rows read`;
  const need = (p.needs || [])[0];
  show("im-needs", need ? need.text : "");
  $("im-form").innerHTML = formFields(p).map((f) => {
    const input = f.text
      ? `<input type="text" data-key="${f.key}" value="${esc(f.value)}">`
      : `<select data-key="${f.key}">${f.options.map((o) => `<option value="${esc(o.value)}"${String(o.value) === String(f.value) ? " selected" : ""}>${esc(o.label)}</option>`).join("")}</select>`;
    return `<label class="control${f.attention ? " attention" : ""}"><span class="control-label">${esc(f.label)}</span>${input}</label>`;
  }).join("");
  for (const el of $("im-form").querySelectorAll("select[data-key]")) el.addEventListener("change", () => {
    if (el.dataset.key === "returns_basis") series.feeTouched = true;
    const s = currentSettings();
    if (el.dataset.key === "type" && !series.feeTouched) delete s.returns_basis;   // the fee default follows the type
    previewSeries(s);
  });
  for (const el of $("im-form").querySelectorAll("input[data-key]")) el.addEventListener("change", () => {
    const id = $("im-form").querySelector("input[data-key=id]");
    if (el.dataset.key === "id") series.idTouched = true;
    // the identifier follows the name until the user edits it
    if (el.dataset.key === "name" && !series.idTouched && id) id.value = suggestId(el.value);
    previewSeries(currentSettings());
  });
  if (!p.returns) {
    $("im-stats").innerHTML = "";
    $("im-chart").innerHTML = "";
    $("im-rows").innerHTML = rowsTables(p);
    $("im-refused").innerHTML = "";
    $("im-gaps").innerHTML = "";
    $("im-confirm").disabled = true;
    $("im-confirm-note").textContent = "Answer the question above first.";
    return;
  }
  $("im-stats").innerHTML = `<table class="im-table"><tbody>
    <tr><th>Returns</th><td>${p.count}</td></tr><tr><th>Start</th><td>${esc(p.start)}</td></tr>
    <tr><th>End</th><td>${esc(p.end)}</td></tr><tr><th>Frequency</th><td>${esc(p.settings.frequency)}</td></tr>
    <tr><th>Rows refused</th><td>${p.refused.length}</td></tr><tr><th>Gaps</th><td>${p.gaps.length}</td></tr>` +
    (p.implied_vol != null ? `<tr><th>Annualised volatility at this setting</th><td>${(p.implied_vol * 100).toFixed(1)}%</td></tr>` : "") +
    `</tbody></table>` + (p.vol_warning ? `<p class="note im-warn">${fmt(p.vol_warning)}</p>` : "");
  const pts = chartPoints(p.chart.values, 640, 180);
  $("im-chart").innerHTML = pts ? `<p class="caption">Growth of 100, ${esc(p.chart.dates[0])} to ${esc(p.chart.dates[p.chart.dates.length - 1])}</p>
    <svg class="im-chart" viewBox="0 0 640 180" width="640" height="180" role="img" aria-label="Growth of 100 from the imported returns">
    <polyline fill="none" stroke="var(--accent, #844C4C)" stroke-width="1.5" points="${pts}"></polyline></svg>` : "";
  $("im-rows").innerHTML = rowsTables(p);
  $("im-refused").innerHTML = p.refused.length ? `<h3 class="im-step">Rows refused</h3><table class="im-table"><thead><tr><th>Row</th><th>What is wrong</th></tr></thead><tbody>${p.refused.map((r) => `<tr><td>${r.row}</td><td>${fmt(r.reason)}</td></tr>`).join("")}</tbody></table>` : "";
  $("im-gaps").innerHTML = p.gaps.length ? `<h3 class="im-step">Gaps longer than the frequency</h3><p class="caption">Kept as gaps; nothing is filled.</p><table class="im-table"><thead><tr><th>From</th><th>To</th><th>Days</th></tr></thead><tbody>${p.gaps.slice(0, 20).map((g) => `<tr><td>${esc(g.from)}</td><td>${esc(g.to)}</td><td>${g.days}</td></tr>`).join("")}</tbody></table>` : "";
  confirmState = { armedAt: null };
  $("im-confirm").disabled = false;
  $("im-confirm").textContent = p.exists ? "Replace the existing import" : "Confirm and save";
  $("im-confirm-note").textContent = p.exists ? `An import named "${p.meta.id}" exists: replacing it needs a second click.` : "";
}

function rowsTables(p) {
  const tbl = (title, rows) => {
    if (!rows.length) return "";
    const cols = p.header;
    return `<div><h3 class="im-step">${title}</h3><table class="im-table"><thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
      <tbody>${rows.map((r) => `<tr>${cols.map((c) => `<td>${esc(r[c])}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  };
  return tbl("First five rows, as read", p.first_rows) + tbl("Last five rows, as read", p.last_rows);
}

async function confirmSeries() {
  const p = series.preview;
  if (p.exists) {
    const t = twoStep(confirmState, Date.now());
    confirmState = t.state;
    if (!t.act) { $("im-confirm").textContent = "Click again to replace"; return; }
  }
  try {
    const out = await postJson("/api/import/confirm", { sha256: p.sha256, settings: currentSettings(), replace: p.exists });
    $("im-series-preview").hidden = true;
    const links = openLinks(out.record).map((l) => `<a href="${l.href}">${esc(l.label)}</a>`).join(" · ");
    $("im-series-done").innerHTML = `Saved "${esc(out.record.name)}" (${out.record.rows} returns, ${esc(out.record.first)} to ${esc(out.record.last)}).` +
      (links ? ` Open it in ${links}.` : "");
    $("im-series-done").hidden = false;
    series = null;
    await list();
  } catch (e) {
    show("im-series-error", e.message);
  }
}

// ---------------------------------------------------------------------------
// A holdings file
// ---------------------------------------------------------------------------

async function previewBook() {
  show("im-book-error", "");
  try {
    book.preview = await postFile(`/api/import/holdings?${new URLSearchParams({ name: book.file.name })}`, book.file);
  } catch (e) {
    show("im-book-error", e.message);
    $("im-book-preview").hidden = true;
    return;
  }
  const p = book.preview;
  $("im-book-preview").hidden = false;
  show("im-book-done", "");
  $("im-book-name").value = p.suggested_name;
  $("im-book-id").value = p.suggested_id;
  $("im-book-rows").innerHTML = `<table class="im-table"><thead><tr><th>Identifier</th><th>Quantity</th><th>Unit</th><th>Side</th><th>Matched to</th></tr></thead><tbody>` +
    p.rows.map((r) => `<tr><td>${esc(r.identifier)}</td><td>${r.quantity}</td><td>${esc(r.unit)}</td><td>${esc(r.side)}</td><td>${r.matched
      ? `<span class="im-ok">${esc(r.label)}</span>`
      : `<span class="im-miss">no series:</span> <a href="#im-series">import it</a> or <a href="/research/equities">fetch it by ticker in the Equity Lab</a>`}</td></tr>`).join("") +
    `</tbody></table>` + (p.refused.length ? `<h3 class="im-step">Rows refused</h3><table class="im-table"><tbody>${p.refused.map((r) => `<tr><td>${r.row}</td><td>${esc(r.reason)}</td></tr>`).join("")}</tbody></table>` : "");
  bookState = { armedAt: null };
  $("im-book-confirm").textContent = p.exists ? "Replace the existing book" : "Save the book";
  const unknown = p.rows.filter((r) => !r.matched).length;                    // 210(4)
  $("im-book-fetch").hidden = !unknown;
  $("im-book-fetch").textContent = `Fetch the ${unknown} unmatched ticker${unknown === 1 ? "" : "s"} from Yahoo`;
}

async function confirmBook() {
  const p = book.preview;
  const exists = p.exists && $("im-book-id").value === p.suggested_id;
  if (exists) {
    const t = twoStep(bookState, Date.now());
    bookState = t.state;
    if (!t.act) { $("im-book-confirm").textContent = "Click again to replace"; return; }
  }
  try {
    const out = await postJson("/api/import/holdings/confirm", { sha256: p.sha256, name: $("im-book-name").value,
      id: $("im-book-id").value, replace: exists });
    $("im-book-preview").hidden = true;
    $("im-book-done").innerHTML = `Saved the book "${esc(out.name)}" (${out.rows} rows).` +
      (out.risk_link ? ` <a href="${esc(out.risk_link)}">Open it in Portfolio Risk</a>.` : "");
    $("im-book-done").hidden = false;
    book = null;
    await list();
  } catch (e) {
    show("im-book-error", e.message);
  }
}

// ---------------------------------------------------------------------------
// The list
// ---------------------------------------------------------------------------

async function list() {
  const j = await (await fetch("/api/import/list")).json();
  $("im-list-series").innerHTML = j.series.length
    ? `<h3 class="im-step">Series</h3><table class="im-table"><thead><tr><th>Name</th><th>Type</th><th>Frequency</th><th>From</th><th>To</th><th>Rows</th><th>Used in</th><th></th></tr></thead><tbody>` +
      j.series.map((s) => `<tr><td class="no-gloss">${esc(s.name)}<br><span class="caption">${esc(s.id)} · ${esc(s.file)}</span></td><td>${esc(s.type_label)}</td><td>${esc(s.frequency)}</td>
        <td>${esc(s.first)}</td><td>${esc(s.last)}</td><td>${s.rows}</td>
        <td>${openLinks(s).map((l) => `<a href="${l.href}">${esc(l.label)}</a>`).join("<br>") || "none yet (weekly series)"}</td>
        <td><button type="button" class="pin-btn" data-replace="${esc(s.id)}">Replace</button>
            <button type="button" class="pin-btn danger" data-delete="${esc(s.id)}">Delete</button></td></tr>`).join("") + "</tbody></table>"
    : `<p class="caption">No series imported yet.</p>`;
  $("im-list-books").innerHTML = j.books.length
    ? `<h3 class="im-step">Books</h3><table class="im-table"><thead><tr><th>Name</th><th>Rows</th><th>No series yet</th><th>Portfolio Risk</th><th></th></tr></thead><tbody>` +
      j.books.map((b) => `<tr><td class="no-gloss">${esc(b.name)}<br><span class="caption">${esc(b.id)}</span></td><td>${b.rows}</td><td>${esc(b.unmatched.join(", ") || "none")}</td>
        <td>${b.risk_link ? `<a href="${esc(b.risk_link)}">Open</a>` : ""}${b.waiting.length ? `<br><span class="caption">Waiting for the equity book: ${esc(b.waiting.join(", "))}</span>` : ""}</td>
        <td><button type="button" class="pin-btn danger" data-delete-book="${esc(b.id)}">Delete</button></td></tr>`).join("") + "</tbody></table>"
    : `<p class="caption">No books saved yet.</p>`;
  const labs = j.labs;
  $("im-usable").innerHTML = `<table class="im-table"><thead><tr><th>Series</th><th>Type</th><th>Frequency</th><th>From</th><th>To</th><th>Source</th><th>Used in</th></tr></thead><tbody>` +
    j.usable.map((u) => `<tr><td class="no-gloss">${esc(u.name)}</td><td>${esc(u.type)}</td><td>${esc(u.frequency)}</td><td>${esc(u.first || "")}</td><td>${esc(u.last || "")}</td><td>${esc(u.source)}</td><td>${esc(u.labs.map((l) => labs[l]).join(", "))}</td></tr>`).join("") + "</tbody></table>";
  for (const b of $("im-list-series").querySelectorAll("[data-delete]")) b.addEventListener("click", () => del(b, "/api/import/delete", b.dataset.delete));
  for (const b of $("im-list-books").querySelectorAll("[data-delete-book]")) b.addEventListener("click", () => del(b, "/api/import/holdings/delete", b.dataset.deleteBook));
  for (const b of $("im-list-series").querySelectorAll("[data-replace]")) b.addEventListener("click", () => {
    replaceId = b.dataset.replace;
    $("im-series-file").click();
  });
}

let replaceId = null;

async function del(button, url, id) {
  const key = `${url}:${id}`;
  const t = twoStep(deleteState[key] || { armedAt: null }, Date.now());
  deleteState[key] = t.state;
  if (!t.act) { button.textContent = "Click again to delete"; return; }
  try {
    await postJson(url, { id });
    await list();
  } catch (e) {
    show("im-series-error", e.message);
  }
}

// ---------------------------------------------------------------------------
// 210(4): many series at once (several files, or one long file with a ticker column)
// ---------------------------------------------------------------------------

let bulk = null;       // {rows: [...]}

async function previewBulk(files) {
  show("im-series-error", "");
  $("im-series-preview").hidden = true;
  $("im-bulk").hidden = false;
  $("im-bulk-note").textContent = "";
  $("im-bulk-line").textContent = "reading…";
  const rows = [];
  try {
    if (files.length === 1) {
      const j = await postFile(`/api/import/bulk/preview?${new URLSearchParams({ name: files[0].name })}`, files[0]);
      rows.push(...j.rows);
      $("im-bulk-line").textContent = `${j.file}: ${j.series} series in one long file`;
    } else {
      for (const [i, f] of files.entries()) {
        $("im-bulk-line").textContent = `reading ${i + 1} of ${files.length}…`;
        try {
          const p = await postFile(`/api/import/preview?${new URLSearchParams({ name: f.name })}`, f);
          rows.push(p.row);
        } catch (e) { rows.push({ file: f.name, error: e.message }); }
      }
      $("im-bulk-line").textContent = `${files.length} files`;
    }
  } catch (e) {
    $("im-bulk").hidden = true;
    show("im-series-error", e.message);
    return;
  }
  bulk = { rows: rows.map((r) => ({ ...r, tick: bulkReady(r), id: r.suggested_id || "", name: r.name || r.ticker || "" })) };
  renderBulk();
}

function renderBulk() {
  const rows = bulk.rows;
  $("im-bulk-table").innerHTML = `<thead><tr><th>Import</th><th>File or ticker</th><th>Rows</th><th>Dates</th>` +
    `<th>Frequency, prices or returns</th><th>Warnings</th><th>Name</th><th>Identifier</th></tr></thead><tbody>` +
    rows.map((r, i) => { const c = bulkCells(r); return `<tr data-i="${i}">` +
      `<td><input type="checkbox" class="im-bulk-tick" aria-label="Import ${esc(c.what)}"${r.tick ? " checked" : ""}${bulkReady(r) ? "" : " disabled"}></td>` +
      `<td>${esc(c.what)}</td><td class="num">${esc(c.rows)}</td><td>${esc(c.dates)}</td><td>${esc(c.guess)}</td>` +
      `<td class="${c.warning === "none" ? "" : "im-miss"}">${fmt(c.warning)}</td>` +
      `<td><input type="text" class="im-bulk-name" value="${esc(r.name)}" aria-label="Name"${r.error ? " disabled" : ""}></td>` +
      `<td><input type="text" class="im-bulk-id" value="${esc(r.id)}" aria-label="Identifier"${r.error ? " disabled" : ""}></td></tr>`; }).join("") +
    `</tbody>`;
  const n = rows.filter((r) => r.tick).length;
  $("im-bulk-confirm").textContent = `Import the ${n} ticked series`;
}

async function confirmBulk() {
  for (const tr of $("im-bulk-table").querySelectorAll("tbody tr")) {
    const r = bulk.rows[Number(tr.dataset.i)];
    r.tick = tr.querySelector(".im-bulk-tick").checked;
    r.name = tr.querySelector(".im-bulk-name").value;
    r.id = tr.querySelector(".im-bulk-id").value;
  }
  const items = bulk.rows.filter((r) => r.tick && r.sha256).map((r) => ({ sha256: r.sha256, replace: !!r.exists,
    settings: { ...r.settings, name: r.name, id: r.id } }));
  if (!items.length) { $("im-bulk-note").textContent = "Tick at least one row to import."; return; }
  $("im-bulk-note").textContent = `importing ${items.length}…`;
  try {
    const out = await postJson("/api/import/bulk/confirm", { items });
    $("im-bulk-note").innerHTML = `Imported ${out.imported} series.` + (out.failed.length ? ` Not imported: ` +
      out.failed.map((f) => `${esc(f.name || f.sha256 || "a row")} (${esc(f.reason)})`).join("; ") + "." : "");
    await list();
  } catch (e) { $("im-bulk-note").textContent = e.message; }
}

// ---------------------------------------------------------------------------
// 209(2), 210(4): the weekly futures export
// ---------------------------------------------------------------------------

async function stageFutures(files) {
  show("im-futures-error", "");
  $("im-futures-preview").hidden = true;
  try {
    await postJson("/api/import/futures/clear", {});
    for (const f of files) {
      await postFile(`/api/import/futures/stage?${new URLSearchParams({ name: f.name, modified: String(f.lastModified || "") })}`, f);
    }
    const j = await postJson("/api/import/futures/preview", {});
    $("im-futures-lines").textContent = j.lines.join("\n");
    $("im-futures-preview").hidden = false;
    $("im-futures-note").textContent = "Checked against the stored prices; nothing written yet.";
  } catch (e) { show("im-futures-error", e.message); }
}

async function confirmFutures() {
  $("im-futures-note").textContent = "importing…";
  try {
    const j = await postJson("/api/import/futures/confirm", {});
    $("im-futures-lines").textContent = j.lines.join("\n");
    $("im-futures-note").textContent = "Imported." + (j.tsmom ? ` The trend factor was rebuilt to ${j.tsmom.last_date}.` : "");
  } catch (e) { show("im-futures-error", e.message); }
}

// ---------------------------------------------------------------------------
// 210(4): a holdings file's unknown tickers fetched from Yahoo for the lot (the Equity Lab's source)
// ---------------------------------------------------------------------------

async function fetchUnknown() {
  const unknown = book.preview.rows.filter((r) => !r.matched).map((r) => r.identifier);
  const note = $("im-book-fetch-note");
  const added = [], refused = [];
  for (let i = 0; i < unknown.length; i += 50) {
    const part = unknown.slice(i, i + 50);
    note.textContent = `asking Yahoo for ${i + 1}–${i + part.length} of ${unknown.length}…`;
    try {
      const p = await postJson("/api/equities/tickers", { tickers: part.join(" ") });
      const ok = p.previews.filter((x) => x.ok).map((x) => x.ticker);
      refused.push(...p.previews.filter((x) => !x.ok).map((x) => `${x.ticker} (${x.reason})`));
      if (ok.length) {
        const c = await postJson("/api/equities/tickers/confirm", { tickers: ok });
        added.push(...c.added.map((x) => x.ticker || x));
        refused.push(...c.refused.map((x) => `${x.ticker} (${x.reason})`));
      }
    } catch (e) { refused.push(...part.map((t) => `${t} (${e.message})`)); }
  }
  note.textContent = `Fetched ${added.length} from Yahoo into the Equity Lab.` + (refused.length ? ` Not fetched: ${refused.join("; ")}.` : "");
  if (added.length) await previewBook();
}

// ---------------------------------------------------------------------------
// Wiring
// ---------------------------------------------------------------------------

function dropZone(zoneId, inputId, onFiles) {
  const zone = $(zoneId), input = $(inputId);
  zone.addEventListener("click", () => input.click());
  zone.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } });
  zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("over"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("over"));
  zone.addEventListener("drop", (e) => { e.preventDefault(); zone.classList.remove("over"); if (e.dataTransfer.files.length) onFiles([...e.dataTransfer.files]); });
  input.addEventListener("change", () => { if (input.files.length) onFiles([...input.files]); input.value = ""; });
}

dropZone("im-series-drop", "im-series-file", async (files) => {
  $("im-bulk").hidden = true;
  if (files.length === 1 && !replaceId) {
    const first = (await files[0].slice(0, 4096).text()).split(/\r?\n/)[0];
    if (looksLong(first)) { previewBulk(files); return; }
  }
  if (files.length > 1) { previewBulk(files); return; }
  const file = files[0];
  series = { file, preview: null, idTouched: Boolean(replaceId), feeTouched: false };
  const settings = replaceId ? { id: replaceId } : null;
  replaceId = null;
  previewSeries(settings);
});
dropZone("im-book-drop", "im-book-file", (files) => { book = { file: files[0], preview: null }; previewBook(); });
dropZone("im-futures-drop", "im-futures-file", (files) => stageFutures(files));
$("im-bulk-confirm").addEventListener("click", confirmBulk);
$("im-bulk-cancel").addEventListener("click", () => { bulk = null; $("im-bulk").hidden = true; });
$("im-bulk-table").addEventListener("change", () => {
  const n = [...$("im-bulk-table").querySelectorAll(".im-bulk-tick")].filter((x) => x.checked).length;
  $("im-bulk-confirm").textContent = `Import the ${n} ticked series`;
});
$("im-futures-confirm").addEventListener("click", confirmFutures);
$("im-futures-cancel").addEventListener("click", async () => { $("im-futures-preview").hidden = true; try { await postJson("/api/import/futures/clear", {}); } catch { /* nothing staged */ } });
$("im-book-fetch").addEventListener("click", fetchUnknown);
$("im-confirm").addEventListener("click", confirmSeries);
$("im-cancel").addEventListener("click", () => { series = null; $("im-series-preview").hidden = true; show("im-series-error", ""); });
$("im-book-confirm").addEventListener("click", confirmBook);
$("im-book-cancel").addEventListener("click", () => { book = null; $("im-book-preview").hidden = true; show("im-book-error", ""); });

templates();
list();
