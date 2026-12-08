"""Decision 211(3): served text names no internal reference. The same rule as static/js/public_text.js (the same cases
tested in both, tests/test_decision211.py and tests/js/decision211.test.mjs): a parenthetical's items that cite a
decision, a register entry, the build spec, a brief, a Lab number or a bare reference such as 120(1) are dropped (the
parenthetical too when nothing else is left), and a leading "Decision 43: " is dropped. Text that is not a reference is
left exactly as it is. Applied to every error message the API sends (app.py's exception handlers); the pages apply the
JavaScript twin to what they show. Code comments and documents keep their references.
"""
from __future__ import annotations

import re

REF_WORD = re.compile(r"^(?:see |as in |per |under |by |from )?(?:the )?(?:build spec |AI Systems |MacroLab )?"
                      r"(?:(?:decisions?|register|registers|briefs?|amendments?|roadmap items?) [0-9][\w.()–\-, ]*|"
                      r"section 10[\w.()]*|lab \d+(?:'s)?|h-001)$", re.I)
BARE = re.compile(r"^\d{2,3}(?:\([\w.]+\))+[a-z]?$", re.I)
NUM = re.compile(r"^(?:(?:and |to )?\d{1,3}(?:\.\d+)?(?:\([\w.]+\))*(?: ?(?:and|to|–|-) ?\d{1,3}(?:\.\d+)?(?:\([\w.]+\))*)*"
                 r"|\(\w+\))$")
ANY = re.compile(r"(decision|register|brief|amendment|roadmap item|lab \d|h-001|build spec|section 10|\d{2,3}\(\w)", re.I)
SOURCE = re.compile(r"^\s*source:\s*", re.I)
TRAIL = re.compile(r"[;,] *(?:see |as in )?(?:AI Systems )?(?:build spec )?(?:decisions?|registers?) \d(?:[\w()–-]|\.(?=\w))*"
                   r"(?:, \d(?:[\w()–-]|\.(?=\w))*)*(?=[;.,)]|$)", re.I | re.A)
LEAD = re.compile(r"(?:^|(?<=[.!?] )|(?<=[.!?]  ))(?:(?:build spec )?decisions? [0-9][\w.()–\-, ]*|register [0-9][\w.()]*): +([a-z])",
                  re.I)


def _is_ref(item: str, prev_ref: bool) -> bool:
    t = SOURCE.sub("", item.strip()).strip()
    if not t:
        return False
    if REF_WORD.match(t) or BARE.match(t):
        return True
    return prev_ref and bool(NUM.match(t))


def _split_top(s: str, sep: str) -> list[str]:
    parts, depth, cur = [], 0, ""
    for ch in s:
        if ch == "(":
            depth += 1
        if ch == ")":
            depth -= 1
        if ch == sep and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return parts


def _clean_inner(inner: str) -> str | None:
    m = SOURCE.match(inner)
    body = inner[m.end():] if m else inner
    out, found = [], False
    for semi in _split_top(body, ";"):
        keep, prev_ref = [], False
        for comma in _split_top(semi, ","):
            if _is_ref(comma, prev_ref):
                found, prev_ref = True, True
                continue
            prev_ref = False
            keep.append(comma.strip())
        if keep:
            out.append(", ".join(keep))
    if not found:
        return inner
    if not out:
        return None
    return (m.group(0) if m else "") + "; ".join(out)


def public_text(text) -> str:
    """The text with its internal references removed."""
    s = "" if text is None else str(text)
    if not ANY.search(s):
        return s
    out, i = "", 0
    while i < len(s):
        ch = s[i]
        if ch != "(":
            out += ch
            i += 1
            continue
        depth, j = 0, i
        while j < len(s):
            if s[j] == "(":
                depth += 1
            elif s[j] == ")":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        if j >= len(s):
            out += s[i:]
            break
        inner, whole = s[i + 1:j], s[i:j + 1]
        if out[-1:].isdigit() and re.fullmatch(r"[\w.]+", inner):     # the "(2)" of 64(2): part of a reference
            out += whole
            i = j + 1
            continue
        c = _clean_inner(public_text(inner))
        if c is None:
            out = out.rstrip("  ")
        else:
            out += f"({c})"
        i = j + 1
    s = TRAIL.sub("", out)                           # a reference item after a comma or semicolon
    s = LEAD.sub(lambda m: m.group(1).upper(), s)
    s = re.sub(r" +([.,;:])", r"\1", s)
    s = re.sub(r"\(\s*\)", "", s)
    return s


def public_list(text) -> str:
    """A list of sources (items separated by ; or ,) without its reference items; "" when nothing else is left."""
    c = _clean_inner(public_text("" if text is None else str(text)))
    return "" if c is None else c
