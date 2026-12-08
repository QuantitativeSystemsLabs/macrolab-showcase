"""Decision 210(1): the one catalog every picker reads, and saved lists.

The catalog is every series a page can choose (futures, stocks, funds and ETFs, indices, factors, imported series,
saved portfolios), each with a short label (its ticker), its name, a picker type, its sector where known, its
frequency, its first and last dates and the pages that can use it. Built from `usable.series()` (and the portfolio
factor entries), so it never holds a series a Lab cannot open; each page's own list still decides what it accepts.

Saved lists are named selections of catalog keys, kept locally under `data/lists/` (git-ignored, like books), usable on
any page. A list travels in an address by its short identifier, never as its tickers.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path

from . import series as sr

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
MAX_LIST = 2000
# Picker types, in the order the type groups are offered.
TYPES = {"future": "futures", "stock": "stocks", "fund": "funds and ETFs", "etf": "funds and ETFs", "index": "indices",
         "factor": "factors", "imported": "imported series", "portfolio": "saved portfolios"}
GROUPS = (("future", "All futures"), ("stock", "All stocks"), ("fund", "All funds and ETFs"),
          ("imported", "All imported series"), ("factor", "All factors"), ("portfolio", "All saved portfolios"))
# The sector of each industry ETF (the Equity Lab's industry leg, decision 191(4.1)).
SECTORS = {"xlk": "Technology", "xlf": "Financials", "xlv": "Health care", "xly": "Consumer discretionary",
           "xlp": "Consumer staples", "xle": "Energy", "xli": "Industrials", "xlb": "Materials", "xlu": "Utilities",
           "xlre": "Real estate", "xlc": "Communication services", "smh": "Semiconductors", "igv": "Software"}


class CatalogError(ValueError):
    """A request the catalog cannot answer, in words (HTTP 400)."""


def lists_dir() -> Path:
    """data/lists under MACROLAB_DATA_DIR, or MACROLAB_LISTS_DIR when set (a test's own folder); read at call time."""
    env = os.environ.get("MACROLAB_LISTS_DIR")
    return Path(env) if env else Path(sr.DATA_DIR) / "lists"


def _label(key: str, source: str) -> str:
    for p in ("eq-", "im-", "pf-"):
        if key.startswith(p):
            return key[len(p):].upper()
    if source == "factor":
        return key.removeprefix("ff-").upper()
    return key.upper()


def _picker_type(u: dict) -> str:
    src, t = u["source"], u.get("type")
    if src == "futures":
        return "index" if u["key"] == "DXY" else "future"
    if src == "equity":
        return "stock"
    if src == "import":
        return "imported"
    if src == "portfolio":
        return "portfolio"
    if src == "factor":
        return "factor"
    return {"etf": "etf", "index": "index"}.get(t, "fund")


def _equity_sectors() -> dict[str, str]:
    try:
        from . import equities
        lib = equities.load_library()
    except Exception:  # noqa: BLE001 - no library: no sectors
        return {}
    out = {}
    for t, e in (lib.get("stocks") or {}).items():
        ind = (e.get("industry") or "").lower()
        if ind in SECTORS:
            out[sr.EQUITY_PREFIX + t.lower().replace(".", "-")] = SECTORS[ind]
    return out


def _import_sectors() -> dict[str, str]:
    try:
        from . import imports
        return {r["slug"]: r["sector"] for r in imports.records() if r.get("sector")}
    except Exception:  # noqa: BLE001
        return {}


_CACHE: dict = {}


def _signature() -> tuple:
    """The stores the catalog reads, by their files' count and newest modification time (a cheap cache key)."""
    from . import imports, portfolio
    from . import equities
    sig = []
    for d in (Path(sr.DATA_DIR) / "series", Path(sr.EQUITIES_DIR), Path(sr.DATA_DIR) / "futures",
              Path(sr.DATA_DIR) / "factors", imports.import_dir() / "series", portfolio.store_dir() / "saved"):
        try:
            st = [e.stat().st_mtime_ns for e in os.scandir(d) if e.is_file()]
        except OSError:
            st = []
        sig.append((str(d), len(st), max(st, default=0)))
    try:
        sig.append(equities.library_path().stat().st_mtime_ns)
    except OSError:
        sig.append(0)
    return tuple(sig)


def items() -> list[dict]:
    """Every selectable series, once, with its picker fields (cached until a store changes)."""
    sig = _signature()
    hit = _CACHE.get("items")
    if hit and hit[0] == sig:
        return hit[1]
    out = _build()
    _CACHE["items"] = (sig, out)
    return out


def _build() -> list[dict]:
    from . import portfolio, usable
    seen, out = set(), []
    secs = {**_equity_sectors(), **_import_sectors()}
    pf_factors = {u["key"]: u for u in portfolio.inputs() if u["key"] in portfolio.FACTOR_INPUTS
                  or u["key"] == portfolio.TSMOM_KEY}
    rows = [u for u in usable.series() if u["source"] != "synthetic"]
    rows += [{**u, "source": "factor"} for u in pf_factors.values()]
    for u in rows:
        if u["key"] in seen:
            continue
        seen.add(u["key"])
        out.append({"key": u["key"], "label": _label(u["key"], u["source"]), "name": u.get("name") or u["key"],
                    "type": _picker_type(u), "sector": secs.get(u["key"], ""), "frequency": u.get("frequency"),
                    "first": u.get("first"), "last": u.get("last"), "source": u["source"],
                    "labs": u.get("labs", [])})
    return out


def books() -> list[dict]:
    """Each saved book's matched holdings (catalog keys), for the "a saved book's holdings" group."""
    try:
        from . import imports
    except Exception:  # noqa: BLE001
        return []
    out = []
    for p in sorted(imports.books_dir().glob("*.json")):
        try:
            b = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            continue
        keys = [r["key"] for r in b.get("rows", []) if r.get("matched") and r.get("key")]
        out.append({"id": b.get("id", p.stem), "name": b.get("name", p.stem), "keys": list(dict.fromkeys(keys))})
    return out


# ---------------------------------------------------------------------------
# Saved lists
# ---------------------------------------------------------------------------

def suggest_id(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return s[:40].rstrip("-") or "list"


def lists() -> list[dict]:
    out = []
    d = lists_dir()
    for p in sorted(d.glob("*.json")) if d.is_dir() else []:
        try:
            j = json.loads(p.read_text(encoding="utf-8"))
            out.append({"id": j["id"], "name": j["name"], "keys": list(j["keys"]), "saved_utc": j.get("saved_utc")})
        except (ValueError, KeyError, TypeError):
            continue
    return out


def get_list(ident: str) -> dict:
    ident = (ident or "").strip().lower()
    p = lists_dir() / f"{ident}.json"
    if not ID_RE.match(ident) or not p.exists():
        raise CatalogError(f"No saved list named {ident!r}.")
    j = json.loads(p.read_text(encoding="utf-8"))
    return {"id": j["id"], "name": j["name"], "keys": list(j["keys"]), "saved_utc": j.get("saved_utc")}


def save_list(name: str, keys, ident: str | None = None, replace: bool = False,
              now: dt.datetime | None = None) -> dict:
    name = (name or "").strip()
    if not name:
        raise CatalogError("Give the list a name.")
    if len(name) > 120:
        raise CatalogError("A list's name may be at most 120 characters.")
    if not isinstance(keys, list) or not all(isinstance(k, str) and k for k in keys):
        raise CatalogError("A list holds the keys of the series chosen (a list of names).")
    keys = list(dict.fromkeys(k.strip() for k in keys if k.strip()))
    if not keys:
        raise CatalogError("Choose at least one series before saving a list.")
    if len(keys) > MAX_LIST:
        raise CatalogError(f"A list holds at most {MAX_LIST} series; this one has {len(keys)}.")
    ident = (ident or suggest_id(name)).strip().lower()
    if not ID_RE.match(ident):
        raise CatalogError("A list's identifier may hold lowercase letters, digits and hyphens only (at most 40).")
    path = lists_dir() / f"{ident}.json"
    if path.exists() and not replace:
        raise CatalogError(f"A list named {ident!r} already exists. Choose Replace, or give this one another name.")
    now = now or dt.datetime.now(dt.timezone.utc)
    rec = {"id": ident, "name": name, "keys": keys, "saved_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ")}
    path.parent.mkdir(parents=True, exist_ok=True)
    from .update import write_files
    write_files([(path, (json.dumps(rec, indent=1) + "\n").encode("utf-8"))])
    return rec


def delete_list(ident: str) -> dict:
    ident = (ident or "").strip().lower()
    p = lists_dir() / f"{ident}.json"
    if not ID_RE.match(ident) or not p.exists():
        raise CatalogError(f"No saved list named {ident!r}.")
    p.unlink()
    return {"deleted": ident}
