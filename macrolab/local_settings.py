"""Decision 196: machine-specific settings, local to each machine, so the code holds no machine name and no personal path.

Read from environment variables first, then from `macrolab_local.json` beside pyproject.toml (git-ignored, never
committed), for example:

    {"primary_machine": "MYPC", "tradingview_inbox": "D:\\\\Drive\\\\TradingView_Exports"}

- primary_machine (MACROLAB_PRIMARY_MACHINE): the computer name (COMPUTERNAME) of the machine that dispatches the refresh
  fallback (decision 80(1)) and regenerates the cross-machine synthetic reference fixture (81(3)); unset, neither runs.
- tradingview_inbox (MACROLAB_TRADINGVIEW_INBOX): the folder the `tradingview` refresh source reads (186(5)) and the
  Equity Lab copies confirmed files into (191(2)); unset, there is no inbox on this machine.

Standard library only.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SETTINGS_NAME = "macrolab_local.json"
NO_INBOX = Path("<no TradingView inbox set: tradingview_inbox in macrolab_local.json>")


def load(root: Path | None = None) -> dict:
    """The local settings file's contents ({} when absent or unreadable)."""
    try:
        data = json.loads((Path(root or PROJECT_ROOT) / SETTINGS_NAME).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def primary_machine(environ=None, root: Path | None = None) -> str:
    """The primary machine's computer name, upper case ("" when not set on this machine)."""
    env = os.environ if environ is None else environ
    value = env.get("MACROLAB_PRIMARY_MACHINE") or load(root).get("primary_machine") or ""
    return str(value).strip().upper()


def is_primary(environ=None, root: Path | None = None) -> bool:
    """True on the primary machine (its COMPUTERNAME equal to the setting); False when the setting is missing."""
    env = os.environ if environ is None else environ
    primary = primary_machine(env, root)
    return bool(primary) and (env.get("COMPUTERNAME") or "").strip().upper() == primary


def tradingview_inbox(environ=None, root: Path | None = None) -> Path:
    """The TradingView inbox folder, or NO_INBOX (a path that is never a folder) when not set on this machine."""
    env = os.environ if environ is None else environ
    value = env.get("MACROLAB_TRADINGVIEW_INBOX") or load(root).get("tradingview_inbox")
    return Path(value) if value else NO_INBOX


def personal_pages(environ=None, root: Path | None = None) -> bool:
    """Decision 211(1): the personal research pages (the null tests and the feasibility calculator) are shown only when
    the local settings hold "personal_pages": true (or MACROLAB_PERSONAL_PAGES=1). Off by default."""
    env = os.environ if environ is None else environ
    v = env.get("MACROLAB_PERSONAL_PAGES")
    if v is not None and v != "":
        return v.strip().lower() in ("1", "true", "yes", "on")
    return load(root).get("personal_pages") is True
