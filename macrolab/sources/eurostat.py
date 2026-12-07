"""Eurostat JSON-stat 2.0 answers from the Statistics API, L2-5c (build spec decisions 46 and 54(8)).

    https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/<dataset>?format=JSON&lang=EN&<dim>=<code>&...

Documented (API getting started; detailed guidelines, Statistics API): "provides data in JSON-stat 2.0 format"; the
"format" parameter's only possible value is "JSON"; time filters sinceTimePeriod, untilTimePeriod, lastTimePeriod.
Seen in the L2-5c-1 samples (21 Nov 2026): repeated filters work (geo=DE&geo=FR gives a geo dimension of size 2);
`value` is an object keyed by the flat position (string), absent positions are missing values (also listed in
extension["positions-with-no-data"]); the flat position is row-major over `id` in order (the last dimension, time,
varies fastest); every answer came back at once (no asynchronous answer).

Credit (decision 54(9)): "Source: Eurostat, <dataset> (https://doi.org/10.2908/<DATASET>), accessed <date>", plus a
note of any change MacroLab makes.
"""

from __future__ import annotations

import itertools
import json
from typing import Any

import pandas as pd

API = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/"


class EurostatError(ValueError):
    """A Eurostat answer did not have the expected JSON-stat layout."""


def credit(dataset: str, accessed: str, change: str | None = None) -> str:
    text = f"Source: Eurostat, {dataset} (https://doi.org/10.2908/{dataset.upper()}), accessed {accessed}"
    return text + (f"; {change}" if change else "")


def _by_position(obj: Any, n: int) -> dict[int, Any]:
    """JSON-stat `value` or `status`: an array (dense), an object keyed by position (sparse), or for status a single
    string applying to every position."""
    if obj is None:
        return {}
    if isinstance(obj, str):
        return {i: obj for i in range(n)}
    if isinstance(obj, list):
        return {i: v for i, v in enumerate(obj) if v is not None}
    if isinstance(obj, dict):
        return {int(k): v for k, v in obj.items() if v is not None}
    raise EurostatError(f"unexpected JSON-stat field of type {type(obj).__name__}")


def parse_jsonstat(doc: str | dict) -> pd.DataFrame:
    """A JSON-stat 2.0 dataset -> one row per position with a value: one column per dimension (codes), `value`
    (float) and `status` (the flag, or None). Positions without a value are left out."""
    j = json.loads(doc) if isinstance(doc, str) else doc
    if j.get("class") != "dataset" or "id" not in j or "size" not in j:
        raise EurostatError(f"not a JSON-stat dataset (keys {sorted(j)[:8]})")
    ids, size = list(j["id"]), list(j["size"])
    if len(ids) != len(size):
        raise EurostatError("id and size differ in length")
    codes = []
    for d, n in zip(ids, size):
        index = j["dimension"][d]["category"]["index"]
        order = sorted(index, key=index.get) if isinstance(index, dict) else list(index)
        if len(order) != n:
            raise EurostatError(f"dimension {d}: {len(order)} categories, size {n}")
        codes.append(order)
    total = 1
    for n in size:
        total *= n
    values = _by_position(j.get("value"), total)
    status = _by_position(j.get("status"), total)
    rows = []
    for pos, combo in enumerate(itertools.product(*codes)):
        if pos in values:
            rows.append((*combo, float(values[pos]), status.get(pos)))
    df = pd.DataFrame([r[:-1] for r in rows], columns=[*ids, "value"])
    df["status"] = pd.Series([r[-1] for r in rows], dtype=object, index=df.index)   # None when no flag
    return df


def labels(doc: str | dict, dim: str) -> dict[str, str]:
    """The category labels of one dimension (for example geo -> 'Euro area (EA11-1999, ...)')."""
    j = json.loads(doc) if isinstance(doc, str) else doc
    return dict(j["dimension"][dim]["category"].get("label", {}))
