"""Decision 212: parsed stored files kept while the file is unchanged.

A book of 500 holdings read each holding's series and bars several times per answer (Portfolio Risk's book, VaR,
exposure and stress routes each read them again). `parsed(path, build)` keeps what `build(path)` returned for a file,
keyed on its resolved path, size and modification time, so the same bytes are never parsed twice and a changed file is
read again. Callers receive copies (pandas objects) so the kept value is never changed. Nothing here changes a number:
the value is exactly what the build function returns for those bytes.
"""
from __future__ import annotations

import os
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable

MAX_ENTRIES = 6000
_CACHE: "OrderedDict[tuple, Any]" = OrderedDict()
_LOCK = threading.Lock()


def _stamp(path: Path) -> tuple | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (os.path.normcase(os.path.abspath(path)), st.st_size, st.st_mtime_ns)


def _copy(value):
    copy = getattr(value, "copy", None)
    return copy() if callable(copy) else value


def parsed(path: Path | str, build: Callable[[Path], Any]) -> Any:
    """`build(path)`'s value for the file as it is now (a copy for pandas objects); the file read once per change."""
    path = Path(path)
    key = _stamp(path)
    if key is None:
        return build(path)
    with _LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return _copy(_CACHE[key])
    value = build(path)
    with _LOCK:
        _CACHE[key] = value
        while len(_CACHE) > MAX_ENTRIES:
            _CACHE.popitem(last=False)
    return _copy(value)


def clear() -> None:
    with _LOCK:
        _CACHE.clear()
