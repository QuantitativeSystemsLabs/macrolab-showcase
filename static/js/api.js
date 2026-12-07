// Calls to the local MacroLab server (same origin; the page makes no other network requests).

async function getJson(path) {
  const response = await fetch(path);
  if (!response.ok) {
    let detail = response.statusText;
    try { detail = (await response.json()).detail || detail; } catch { /* keep statusText */ }
    throw new Error(`${response.status}: ${detail}`);
  }
  return response.json();
}

export function listSeries() {
  return getJson("/api/returns/series");
}

/** Decision 80(7): the synthetic series (module D), listed apart from the real ones. */
export function listSynthetic() {
  return getJson("/api/returns/synthetic");
}

export function listFactors() {
  return getJson("/api/returns/factors");
}

/** Regression lab. With edits, POSTs the edited returns (nothing is written on the server). */
export function listModelFactors() {                 // decision 192: each multi-factor model's toggles
  return getJson("/api/returns/model-factors");
}

export async function getRegression(slug, view, window, { model, factors, dimson, dimsonAuto, av, roll, etfSemis, off }, edits, period = {}) {
  // decision 186(3): the ETF preset sends only its optional tick (semiconductors)
  const list = model === "etf" ? (etfSemis ? ["etf_semis"] : []) : factors;
  const params = new URLSearchParams({ view, window, model, factors: list.join(",") });
  // decision 186(2.8): for a stock the server picks the Dimson default by model until the reader sets it
  if (!dimsonAuto) params.set("dimson", String(dimson));
  if (roll) params.set("roll", String(roll));                // decision 186(4): the rolling chart's window
  if (period.from) params.set("from", period.from);           // decision 92(4): factors aligned to the chosen period
  if (period.to) params.set("to", period.to);
  if (av) params.set("av", av);
  if (off && off.length) params.set("off", off.join(","));   // decision 192: the unticked factors
  const path = `/api/returns/series/${encodeURIComponent(slug)}/regression?${params}`;
  if (!edits || !edits.size) return getJson(path);
  const response = await fetch(path, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ edits: Object.fromEntries(edits) }),
  });
  if (!response.ok) {
    let detail = response.statusText;
    try { detail = (await response.json()).detail || detail; } catch { /* keep statusText */ }
    throw new Error(`${response.status}: ${detail}`);
  }
  return response.json();
}

export function getTearsheet(slug, view, window, period = {}) {
  const params = new URLSearchParams({ view, window: window || "full" });
  if (period.from) params.set("from", period.from);            // decision 92(4): a chosen period replaces the preset
  if (period.to) params.set("to", period.to);
  params.set("bench", "spy");                                  // decision 181: SPY's rolling 12-month line (toggle)
  return getJson(`/api/returns/series/${encodeURIComponent(slug)}/tearsheet?${params}`);
}
