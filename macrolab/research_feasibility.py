"""Decision 186(1) (brief research-tools Part 1): the research kit's feasibility calculator on the Research shelf.

One source of formulas: the kit's own module, `ai-systems/tools/feasibility.py`, loaded from its path with
`importlib.util.spec_from_file_location` under a private module name, without touching `sys.path`, and cached by the
file's SHA-256, so the page and the API always use the same module. Nothing here computes a formula: every number and
every output line comes from the module's `trades_needed`, `mde`, `power_at`, `sharpe_years` and `Sheet`. This replaces
the kit's "parity test against the module" with one implementation. Where the file is missing (ai-systems not cloned)
the page says so in one sentence and computes nothing."""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import math
import re
import sys
from pathlib import Path
from typing import Any

from .series import PROJECT_ROOT

AI_SYSTEMS = PROJECT_ROOT.parent / "ai-systems"
PATH = AI_SYSTEMS / "tools" / "feasibility.py"
MISSING_TEXT = ("The feasibility calculator needs the research kit's module, ai-systems/tools/feasibility.py, which is not "
                "on this machine (clone ai-systems beside macrolab); nothing is computed.")
EXAMPLE_HEAD = re.compile(r"^-- H-001 validation, (?P<n>[0-9.]+) trades a year, in-sample size E = (?P<E>[0-9.+-]+)$")

_cache: dict[str, Any] = {}


class FeasibilityError(ValueError):
    """An input the module refuses (it raises ValueError), or a missing module. Maps to HTTP 400."""


def _commit(path: Path) -> dict[str, Any]:
    """The ai-systems commit the module was read at (HEAD), the last commit touching the file, and whether the file on
    disk differs from HEAD. None fields when git cannot say."""
    from .net import run_git
    out = {"head": None, "file_commit": None, "modified": None}
    try:
        h = run_git(["rev-parse", "HEAD"], cwd=path.parents[1], timeout=5)
        out["head"] = h.stdout.strip() or None if h.returncode == 0 else None
        f = run_git(["log", "-1", "--format=%H", "--", "tools/feasibility.py"], cwd=path.parents[1], timeout=5)
        out["file_commit"] = f.stdout.strip() or None if f.returncode == 0 else None
        s = run_git(["status", "--porcelain", "--", "tools/feasibility.py"], cwd=path.parents[1], timeout=5)
        out["modified"] = bool(s.stdout.strip()) if s.returncode == 0 else None
    except Exception:  # noqa: BLE001 - git missing or slow: the page shows "unknown"
        pass
    return out


def load(path: Path | None = None):
    """(module, info) for the file at `path`, re-executed only when its SHA-256 changes; None when the file is missing.
    info: path, sha256, the ai-systems commit."""
    path = Path(path or PATH)
    if not path.exists():
        return None
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    key = f"{path}|{sha}"
    if key not in _cache:
        name = f"_macrolab_feasibility_{sha[:16]}"          # a private name; sys.path is never changed
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod                              # dataclasses resolve annotations through sys.modules
        spec.loader.exec_module(mod)
        _cache[key] = (mod, {"path": str(path), "sha256": sha, **_commit(path)})
    return _cache[key]


def _num(x, name: str) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        raise FeasibilityError(f"{name} must be a number") from None
    if not math.isfinite(v):
        raise FeasibilityError(f"{name} must be a finite number")
    return v


def sheet(E, sigma, n, years, alpha=0.05, k=1, power=0.80, de=1.0, E_tradable=None, m_bar=None,
          path: Path | None = None) -> dict[str, Any]:
    """The module's Sheet for these inputs: its output lines verbatim, the verdict (the line the module prints), and the
    module's own function values (multiplier, trades needed, minimum detectable effect, power at E)."""
    got = load(path)
    if got is None:
        return {"available": False, "message": MISSING_TEXT}
    mod, info = got
    E, sigma, n, years = (_num(E, "E"), _num(sigma, "sigma"), _num(n, "trades a year"), _num(years, "years"))
    alpha, power, de = _num(alpha, "alpha"), _num(power, "power"), _num(de, "the design effect")
    kf = _num(k, "k")
    if kf != int(kf):
        raise FeasibilityError("k must be a whole number")
    k = int(kf)
    E_t = None if E_tradable in (None, "") else _num(E_tradable, "the tradable threshold")
    m = None if m_bar in (None, "") else _num(m_bar, "the comparison entries' mean result")
    try:
        s = mod.Sheet(E=E, sigma=sigma, n_per_year=n, years=years, alpha=alpha, k=k, power=power, de=de,
                      E_tradable=E_t, m_bar=m)
        lines = s.lines()
        values = {"multiplier": mod.z_sum(alpha, k, power),
                  "trades_needed": mod.trades_needed(E, sigma, alpha, k, power, de),
                  "mde": mod.mde(sigma, n, years, alpha, k, power, de),
                  "power_at_E": mod.power_at(E, sigma, n * years, alpha, k, de)}
    except ValueError as exc:
        raise FeasibilityError(str(exc)) from None
    verdict = next((ln for ln in lines if ln.startswith(("FEASIBLE", "NOT FEASIBLE"))), None)
    hurdle = next((ln for ln in lines if ln.startswith("hurdle:")), None)
    return {"available": True, "module": info,
            "inputs": {"E": E, "sigma": sigma, "n_per_year": n, "years": years, "alpha": alpha, "k": k,
                       "power": power, "design_effect": de, "E_tradable": E_t, "m_bar": m},
            "lines": lines, "verdict": verdict, "feasible": verdict is not None and verdict.startswith("FEASIBLE"),
            "hurdle": hurdle, "values": values}


def sharpe(sr_annual, alpha=0.05, power=0.80, path: Path | None = None) -> dict[str, Any]:
    """The module's `sharpe_years`: the years an annual Sharpe ratio needs to be detected."""
    got = load(path)
    if got is None:
        return {"available": False, "message": MISSING_TEXT}
    mod, info = got
    try:
        years = mod.sharpe_years(_num(sr_annual, "the Sharpe ratio"), _num(alpha, "alpha"), _num(power, "power"))
    except ValueError as exc:
        raise FeasibilityError(str(exc)) from None
    return {"available": True, "module": info, "sharpe": float(sr_annual), "alpha": float(alpha),
            "power": float(power), "years": years}


def example(path: Path | None = None) -> dict[str, Any]:
    """The module's H-001 worked example: its own printed text (`main(["--example", "h001"])`), the example inputs read
    from the module (`H001` and the printed headers' trades a year and E), and each sheet recomputed here through
    `sheet`, so the page can show that it reproduces the kit exactly."""
    got = load(path)
    if got is None:
        return {"available": False, "message": MISSING_TEXT}
    mod, info = got
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        mod.main(["--example", "h001"])
    text = buf.getvalue()
    cases = []
    for block in text.strip().split("\n-- ")[0:]:
        block = block if block.startswith("-- ") else "-- " + block
        head, *body = block.splitlines()
        m = EXAMPLE_HEAD.match(head)
        if not m:
            continue
        inputs = {**mod.H001, "n": float(m["n"]), "E": float(m["E"])}
        s = sheet(E=inputs["E"], sigma=inputs["sigma"], n=inputs["n"], years=inputs["years"], k=inputs["k"],
                  de=inputs["de"], E_tradable=inputs.get("E_tradable"), m_bar=inputs.get("m_bar"), path=path)
        cases.append({"heading": head[3:], "inputs": inputs, "printed": body, "sheet": s,
                      "reproduces": s["lines"] == body})
    return {"available": True, "module": info, "text": text, "cases": cases}
