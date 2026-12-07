// Decision 186(4): the Fund Lab's rolling chart takes a choice of window on daily views (21, 30, 60, 63, 126 or 252
// rows, or a custom length from 10 to 504); the title names the window and the factor set (186(3.6)). Pure helpers
// (Node-tested); every number comes from the Python endpoint.

export const CUSTOM = "custom";

/** The menu: one option per choice, then "custom…"; the window shown is selected (custom when not in the menu). */
export function rollOptions(ro) {
  const choices = (ro && ro.roll_choices) || [];
  const w = ro ? ro.window : null;
  const inMenu = choices.includes(w);
  const options = choices.map((c) => ({ value: String(c), label: `${c} rows${c === ro.default_window ? " (default)" : ""}`,
    selected: c === w }));
  const [lo, hi] = (ro && ro.roll_custom) || [10, 504];
  options.push({ value: CUSTOM, label: `custom (${lo} to ${hi} rows)…`, selected: !inMenu });
  return { options, custom: !inMenu };
}

/** The value a menu choice sends as `roll` (null for "custom", which waits for the typed length). */
export function rollValue(choice) {
  return choice === CUSTOM ? null : Number(choice);
}

/** A typed custom length: a whole number from 10 to 504, else null (nothing is sent). */
export function customRoll(text, bounds = [10, 504]) {
  const v = Number(String(text).trim());
  return Number.isInteger(v) && v >= bounds[0] && v <= bounds[1] ? v : null;
}

/** The chart's title: what is plotted, its window, and the factor set the fit used. */
export function rollTitle(res) {
  const ro = res.rolling;
  const unit = res.view === "daily" ? "day" : "month";
  return `Rolling ${ro.label}, ${ro.window}-${unit} windows` + (res.factor_set ? ` · ${res.factor_set}` : "");
}
