// Brief guard-robust: the abbreviation sweep's tokens (decision 172(5)), used by the guard tools/math_guard.py, which
// loads this module inside the page as it loads where.js. Pure: tested in Node (tests/js/guard_tokens.test.mjs).
//
// A whitespace-delimited run that is a file path or an address is not swept: a run holding a backslash, a run holding
// a scheme separator ("://"), or a run starting with "/" followed by a letter (a site path such as /research/h001).
// A slash between words with no leading slash (EUR/USD, bps/yr) stays swept.

const PATH_RUN = (run) => run.includes("\\") || run.includes("://") || /^\/[A-Za-z]/.test(run);

/** The text with every file-path or address run removed (runs separated by whitespace, kept as spaces). */
export function stripPaths(text) {
  return text.split(/(\s+)/).map((run) => (/^\s*$/.test(run) || !PATH_RUN(run) ? run : " ")).join("");
}

/** Abbreviation-like tokens (two or more capitals) in the text, in order, file paths and addresses left out. */
export function abbrevTokens(text) {
  const out = [];
  for (const m of stripPaths(text).matchAll(/[A-Za-z][A-Za-z0-9\-&]*\.?/g)) {
    const tok = m[0].replace(/[-.]+$/, "");
    if ((tok.match(/[A-Z]/g) || []).length >= 2) out.push(tok);
  }
  return out;
}
