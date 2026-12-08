"""Decision 196: no personal reference in any file the public showcase copy holds (decision 194(4)'s allow-list, as its
export script plans it from the files tracked here): the owner's name or account, personal paths, the machine names,
the cloud account and profile, personal e-mail addresses; and (decision 199(5)) the removed design fixture's
manager.

The strings are assembled from parts so this file does not match itself (it is in its own scope); for the same reason
it names neither the export script nor the excluded Lab's code by their literal names. No file is exempt (decision
200(2) removed the one exemption, the excluded Lab's page script's "bars held on" line, now "the primary machine")."""

from __future__ import annotations

import importlib.util
import re
import subprocess
from pathlib import Path
import needs as nd                                  # decision 214(1): skip without what a test reads

ROOT = Path(__file__).resolve().parent.parent
LAB = "lab" + "4"
PLANNER = "tools/" + "export" + "_showcase.py"          # decision 214(1): assembled, as the docstring says

PATTERNS = [
    ("owner or account name", re.compile("an" + "vit", re.I)),
    ("personal drive path", re.compile("my" + r"\s+" + "drive", re.I)),
    ("machine name", re.compile(r"\b" + "labor" + "atory" + r"\b", re.I)),
    ("machine name", re.compile(r"\b" + "EXPERI" + "MENTAL" + r"\b")),
    ("machine name", re.compile("bee" + "link", re.I)),
    ("machine name", re.compile(r"\bthe " + "Sur" + r"face\b|\b" + "Sur" + r"face Pro\b|\b" + "Sur" + r"face's")),
    ("cloud account", re.compile("9396" + "07417988")),
    ("cloud profile", re.compile("macrolab-" + LAB)),
    ("removed design fixture", re.compile("mili" + "tia", re.I)),   # decision 199(5): the removed manager's name
    ("personal e-mail", re.compile(r"[A-Za-z0-9._%+-]+@(?:" + "gm" + "ail|out" + "look|hot" + "mail|ya" + "hoo|icl" + r"oud)\.", re.I)),
]


def _planner():
    path = ROOT / PLANNER
    spec = importlib.util.spec_from_file_location("showcase_plan", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def scope() -> list[str]:
    tracked = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
                             capture_output=True, text=True, check=True).stdout.split("\n")   # new files too
    files = {p: (ROOT / p).read_bytes() for p in tracked if p and (ROOT / p).is_file()}
    return _planner().plan(files)["written"]


def hits() -> list[tuple[str, int, str]]:
    out = []
    for rel in scope():
        try:
            text = (ROOT / rel).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            for kind, rx in PATTERNS:
                if rx.search(line):
                    out.append((rel, i, kind))
    return out


@nd.needs(".git", PLANNER)
def test_the_scope_is_the_showcase_allow_list():
    s = set(scope())
    assert "macrolab/app.py" in s and "README.md" in s and "docs/MacroLab_OPERATIONS.md" in s
    assert "tests/test_no_personal_refs.py" in s                    # in its own scope
    assert not any(p.startswith(f"macrolab/{LAB}/") or p.startswith("logs/") or p == "CLAUDE.md" for p in s)


@nd.needs(".git", PLANNER)
def test_no_personal_reference():
    found = hits()
    assert found == [], found[:20]                                    # no exemption (decision 200(2))


def test_the_patterns_find_what_they_should():
    samples = ["An" + "vith decided", "C:\\Users\\" + "an" + "vit", "G:\\" + "My" + " Drive\\x", "the " + "Bee" + "link",
               "LABOR" + "ATORY", "the " + "Sur" + "face", "Mili" + "tia Capital", "mili" + "tiacapital.com", "9396" + "07417988", "someone@" + "gm" + "ail.com"]
    for s in samples:
        assert any(rx.search(s) for _, rx in PATTERNS), s
    for ordinary in ("the surface's radius", "an experimental option", "noreply@github.com"):
        assert not any(rx.search(ordinary) for _, rx in PATTERNS), ordinary
