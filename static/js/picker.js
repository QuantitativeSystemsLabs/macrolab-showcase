// Decision 210(1): the one shared picker for choosing instruments and series, used by every page in place of checkbox
// rows and long dropdowns. Type to search (ticker, name, type or sector; results as you type; arrow keys and Enter),
// chosen items as removable chips folded to "+N more", Clear, paste a list, one-click groups (a type, a sector, a saved
// book's holdings, a saved list), and saved lists. Single-choice places use the same search without chips.
//
// A page keeps its own selection and its own computations: the picker reads it through `get()` and changes it only
// through `set(keys)`, so a selection the page's old control could make gives exactly the same request.
import { searchItems, parsePaste, resolvePaste, groupOptions, chipsLayout, pasteSentence, TYPE_LABELS,
  MAX_SHOWN } from "./picker_core.js";

let catalogPromise = null;

/** The catalog (/api/catalog), fetched once per page. */
export function loadCatalog(force = false) {
  if (!catalogPromise || force) {
    catalogPromise = fetch("/api/catalog").then((r) => (r.ok ? r.json() : null)).catch(() => null)
      .then((j) => j || { items: [], groups: [], books: [], lists: [], sectors: [], limits: {} });
  }
  return catalogPromise;
}

function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") n.className = v; else if (k === "text") n.textContent = v; else n.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids) if (k != null) n.append(k);
  return n;
}

let seq = 0;

/**
 * Mount a picker in `host`.
 * opts: {mode: "multi" | "single", items: [{key, label?, name?, type?, sector?}], get: () => keys, set: (keys) => void,
 *        label: accessible name, placeholder, max: a limit (with `maxText(n)`), importHref, catalog (optional)}.
 * Returns {update(items), render()}.
 */
export function createPicker(host, opts) {
  const id = `pk${++seq}`;
  const multi = opts.mode !== "single";
  let items = [];
  let cat = opts.catalog || { groups: [], books: [], lists: [] };
  let active = -1;
  let shown = [];
  let expanded = false;

  const input = el("input", { type: "search", class: "pk-search", id: `${id}-q`, role: "combobox", autocomplete: "off",
    "aria-autocomplete": "list", "aria-expanded": "false", "aria-controls": `${id}-list`,
    "aria-label": opts.label || "Search", placeholder: opts.placeholder || "Type a ticker, name, type or sector" });
  const list = el("ul", { class: "pk-results", id: `${id}-list`, role: "listbox", hidden: true });
  const status = el("p", { class: "caption pk-status", role: "status" });
  const box = el("div", { class: "pk-box" }, input, list);
  const wrap = el("div", { class: `pk ${multi ? "pk-multi" : "pk-single"} no-gloss` }, box);
  let chips = null, groupSel = null, pastePanel = null, pasteArea = null;
  if (multi) {
    chips = el("div", { class: "pk-chips", "aria-label": "Chosen" });
    groupSel = el("select", { class: "pk-group", "aria-label": "Add a group" });
    const pasteBtn = el("button", { type: "button", class: "pin-btn pk-paste-btn", text: "Paste a list" });
    const saveBtn = el("button", { type: "button", class: "pin-btn pk-save-btn", text: "Save as list" });
    const clearBtn = el("button", { type: "button", class: "pin-btn pk-clear", text: "Clear" });
    pasteArea = el("textarea", { class: "pk-paste", rows: "3", "aria-label": "Tickers to add",
      placeholder: "Tickers separated by commas, spaces, tabs or new lines, e.g. MSFT, NVDA, ES" });
    const pasteAdd = el("button", { type: "button", class: "pin-btn pk-paste-add", text: "Add these" });
    pastePanel = el("div", { class: "pk-paste-panel", hidden: true }, pasteArea, pasteAdd);
    const saveName = el("input", { type: "text", class: "pk-save-name", "aria-label": "List name", placeholder: "List name", maxlength: "120" });
    const saveGo = el("button", { type: "button", class: "pin-btn pk-save-go", text: "Save" });
    const savePanel = el("div", { class: "pk-save-panel", hidden: true }, saveName, saveGo);
    wrap.append(el("div", { class: "pk-tools" }, groupSel, pasteBtn, saveBtn, clearBtn), pastePanel, savePanel, chips);
    pasteBtn.addEventListener("click", () => { pastePanel.hidden = !pastePanel.hidden; if (!pastePanel.hidden) pasteArea.focus(); });
    pasteAdd.addEventListener("click", () => {
      const r = resolvePaste(parsePaste(pasteArea.value), items);
      const before = opts.get();
      const next = [...before, ...r.keys.filter((k) => !before.includes(k))];
      const added = applySet(next);
      say(pasteSentence(added, r.unmatched), r.unmatched.length);
      if (!r.unmatched.length) { pasteArea.value = ""; pastePanel.hidden = true; }
    });
    groupSel.addEventListener("change", () => {
      const g = currentGroups().find((x) => x.id === groupSel.value);
      groupSel.value = "";
      if (!g) return;
      const before = opts.get();
      const added = applySet([...before, ...g.keys.filter((k) => !before.includes(k))]);
      say(`Added ${added} series from ${g.label.replace(/ \(\d+\)$/, "")}.`);
    });
    saveBtn.addEventListener("click", () => { savePanel.hidden = !savePanel.hidden; if (!savePanel.hidden) saveName.focus(); });
    saveGo.addEventListener("click", async () => {
      const keys = opts.get();
      try {
        const r = await fetch("/api/lists/save", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name: saveName.value, keys }) });
        const j = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(j.detail || `the server answered ${r.status}`);
        say(`Saved the list "${j.name}" (${j.keys.length} series); it is offered under "Add a group" on every page.`);
        savePanel.hidden = true; saveName.value = "";
        cat = await loadCatalog(true);
        renderGroups();
        if (opts.onSaved) opts.onSaved(j);
      } catch (e) { say(`Could not save the list: ${e.message}`, true); }
    });
    clearBtn.addEventListener("click", () => { applySet([]); say("Cleared."); });
  }
  wrap.append(status);
  host.replaceChildren(wrap);

  function say(text, warn = false) {
    status.textContent = "";
    if (!text) return;
    status.append(text);
    status.classList.toggle("pk-warn", !!warn);
    if (warn && opts.importHref !== false) {
      status.append(" ", el("a", { href: opts.importHref || "/import", text: "Import them" }));
    }
  }

  function applySet(keys) {
    const before = new Set(opts.get());
    if (multi && opts.max && keys.length > opts.max) {
      say(opts.maxText ? opts.maxText(keys.length) : `At most ${opts.max} can be chosen here; ${keys.length} were.`, false);
      keys = keys.slice(0, opts.max);
    }
    opts.set(keys);
    render();
    return keys.filter((k) => !before.has(k)).length;
  }

  function currentGroups() {
    return groupOptions(items, { groups: cat.groups || [], books: cat.books || [], lists: cat.lists || [] });
  }

  function renderGroups() {
    if (!groupSel) return;
    const gs = currentGroups();
    groupSel.replaceChildren(el("option", { value: "", text: gs.length ? "Add a group…" : "No groups here" }),
      ...gs.map((g) => el("option", { value: g.id, text: g.label })));
  }

  function byKey(k) { return items.find((i) => i.key === k); }

  function renderChips() {
    if (!chips) return;
    const sel = opts.get();
    const lay = chipsLayout(sel, undefined, expanded);
    const kids = lay.shown.map((k) => {
      const it = byKey(k) || { label: k, name: k };
      const x = el("button", { type: "button", class: "pk-chip", title: `Remove ${it.name}`, "aria-label": `Remove ${it.label}` },
        el("span", { class: "pk-chip-label", text: it.label }), el("span", { class: "pk-chip-x", "aria-hidden": "true", text: "×" }));
      x.addEventListener("click", () => applySet(opts.get().filter((y) => y !== k)));
      return x;
    });
    if (lay.more) {
      const m = el("button", { type: "button", class: "pin-btn pk-more", text: `+${lay.more} more` });
      m.addEventListener("click", () => { expanded = true; renderChips(); });
      kids.push(m);
    } else if (expanded && sel.length > 24) {
      const l = el("button", { type: "button", class: "pin-btn pk-more", text: "Show fewer" });
      l.addEventListener("click", () => { expanded = false; renderChips(); });
      kids.push(l);
    }
    if (!sel.length) kids.push(el("span", { class: "caption", text: "Nothing chosen yet." }));
    chips.replaceChildren(...kids);
  }

  function renderSingleValue() {
    if (multi || document.activeElement === input) return;
    const k = opts.get()[0];
    const it = k ? byKey(k) : null;
    input.value = it ? (it.name && it.name !== it.label ? `${it.label} · ${it.name}` : it.label) : (k || "");
  }

  function openList() {
    const q = multi || document.activeElement === input ? input.value : "";
    const r = searchItems(items, q, MAX_SHOWN, multi ? new Set(opts.get()) : null);
    shown = r.shown;
    active = shown.length ? 0 : -1;
    const kids = shown.map((it, i) => el("li", { role: "option", id: `${id}-o${i}`, class: "pk-opt", "data-key": it.key,
      "aria-selected": i === active ? "true" : "false" },
      el("b", { text: it.label }), " ", el("span", { text: it.name }),
      el("span", { class: "pk-type", text: ` ${TYPE_LABELS[it.type] || it.type || ""}${it.sector ? " · " + it.sector : ""}` })));
    if (r.total > shown.length) kids.push(el("li", { class: "pk-foot", text: `${r.total - shown.length} more: keep typing` }));
    if (!r.total) kids.push(el("li", { class: "pk-foot", text: "No series matches." }));
    list.replaceChildren(...kids);
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
    input.setAttribute("aria-activedescendant", active >= 0 ? `${id}-o${active}` : "");
  }

  function closeList() {
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
  }

  function move(d) {
    if (!shown.length) return;
    active = (active + d + shown.length) % shown.length;
    for (const [i, li] of [...list.querySelectorAll(".pk-opt")].entries()) li.setAttribute("aria-selected", i === active ? "true" : "false");
    input.setAttribute("aria-activedescendant", `${id}-o${active}`);
    const cur = list.querySelector(`#${id}-o${active}`);
    if (cur && cur.scrollIntoView) cur.scrollIntoView({ block: "nearest" });
  }

  function choose(key) {
    if (multi) {
      const sel = opts.get();
      if (!sel.includes(key)) applySet([...sel, key]);
      input.value = "";
      openList();
      input.focus();
    } else {
      applySet([key]);
      closeList();
      input.blur();
      renderSingleValue();
    }
  }

  input.addEventListener("input", openList);
  input.addEventListener("focus", () => { if (!multi) input.select(); openList(); });
  input.addEventListener("keydown", (ev) => {
    if (ev.key === "ArrowDown") { ev.preventDefault(); if (list.hidden) openList(); else move(1); }
    else if (ev.key === "ArrowUp") { ev.preventDefault(); move(-1); }
    else if (ev.key === "Enter") { ev.preventDefault(); if (active >= 0 && shown[active]) choose(shown[active].key); }
    else if (ev.key === "Escape") { closeList(); if (!multi) { input.blur(); renderSingleValue(); } }
  });
  input.addEventListener("blur", () => setTimeout(() => { if (!wrap.contains(document.activeElement)) { closeList(); renderSingleValue(); } }, 150));
  list.addEventListener("mousedown", (ev) => {
    const li = ev.target.closest(".pk-opt");
    if (li) { ev.preventDefault(); choose(li.dataset.key); }
  });

  function render() { renderChips(); renderSingleValue(); }

  function update(newItems) {
    const meta = new Map((cat.items || []).map((x) => [x.key, x]));
    items = (newItems || []).map((x) => {
      const m = meta.get(x.key) || {};
      return { key: x.key, label: x.label || m.label || String(x.key).toUpperCase(), name: x.name || m.name || x.key,
        type: x.type || m.type || "", sector: x.sector || m.sector || "" };
    });
    renderGroups();
    render();
  }

  if (!opts.catalog) loadCatalog().then((c) => { cat = c; update(opts.items); });
  update(opts.items);
  return { update, render, say, input };
}

const VALUE = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value");

/** 210(1): put the single-choice picker on top of an existing <select> (kept, hidden, as the page's value store):
 *  choosing sets select.value and sends the select's own "change" event, so the page's code is unchanged. Options the
 *  page writes later are picked up, and a value the page sets in code is shown. Returns the picker. */
export function enhanceSelect(select, opts = {}) {
  if (!select || select.dataset.picker) return null;
  select.dataset.picker = "1";
  const host = document.createElement("div");
  host.className = "pk-host";
  select.after(host);
  select.hidden = true;
  select.setAttribute("aria-hidden", "true");
  select.tabIndex = -1;
  const itemsOf = () => [...select.options].filter((o) => o.value !== "" || opts.keepEmpty)
    .map((o) => { const t = (o.textContent || o.value).trim();
      return { key: o.value, name: t !== o.value ? t : undefined, label: opts.labelOf ? opts.labelOf(o) : undefined }; });
  const pk = createPicker(host, { mode: "single", label: opts.label || select.getAttribute("aria-label") || "Search",
    placeholder: opts.placeholder, items: itemsOf(), importHref: opts.importHref,
    get: () => (VALUE.get.call(select) ? [VALUE.get.call(select)] : []),
    set: (keys) => { VALUE.set.call(select, keys[0] || ""); select.dispatchEvent(new Event("change", { bubbles: true })); } });
  Object.defineProperty(select, "value", { configurable: true, get() { return VALUE.get.call(this); },
    set(v) { VALUE.set.call(this, v); pk.render(); } });
  new MutationObserver(() => pk.update(itemsOf())).observe(select, { childList: true, subtree: true, characterData: true });
  return pk;
}

const CHECKED = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "checked");

/** 210(1): put the multi-choice picker on top of an existing list of checkboxes inside `box` (kept, hidden, as the
 *  page's value store): choosing ticks the boxes and sends one "change" event from the box, so the page's code is
 *  unchanged. Boxes the page writes later are picked up, and boxes it ticks in code are shown. */
export function enhanceChecks(box, opts = {}) {
  if (!box || box.dataset.picker) return null;
  box.dataset.picker = "1";
  const host = document.createElement("div");
  host.className = "pk-host";
  box.after(host);
  box.hidden = true;
  const inputs = () => [...box.querySelectorAll('input[type="checkbox"]')];
  const itemsOf = () => inputs().map((i) => ({ key: i.value, name: (i.closest("label") || i).textContent.trim() || i.value }));
  let pk = null;
  let pending = false;
  const later = () => { if (pending) return; pending = true; queueMicrotask(() => { pending = false; if (pk) pk.render(); }); };
  const watch = () => {
    for (const i of inputs()) {
      if (i.dataset.pkWatched) continue;
      i.dataset.pkWatched = "1";
      Object.defineProperty(i, "checked", { configurable: true, get() { return CHECKED.get.call(this); },
        set(v) { CHECKED.set.call(this, v); later(); } });
    }
  };
  watch();
  pk = createPicker(host, { mode: "multi", label: opts.label || box.getAttribute("aria-label") || "Search", items: itemsOf(),
    max: opts.max, maxText: opts.maxText, importHref: opts.importHref,
    get: () => inputs().filter((i) => CHECKED.get.call(i)).map((i) => i.value),
    set: (keys) => {
      const want = new Set(keys);
      for (const i of inputs()) CHECKED.set.call(i, want.has(i.value));
      box.dispatchEvent(new Event("change", { bubbles: true }));
    } });
  new MutationObserver(() => { watch(); pk.update(itemsOf()); }).observe(box, { childList: true, subtree: true });
  return pk;
}
