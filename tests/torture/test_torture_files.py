"""Decision 212(2), (4): hostile import files and degenerate numbers. Every file goes through the import page's routes on
the synthetic server: the preview, then (where the preview accepts it) the confirm. Pass: a preview that refuses in
words or accepts with finite numbers; never a 5xx, never NaN or Infinity, never a file written outside the store."""
from __future__ import annotations

import codecs
import json
import math
import urllib.parse

import pytest

from torture_helpers import live_leaks, strict_json

pytestmark = pytest.mark.torture

DAYS = [f"2024-{m:02d}-{d:02d}" for m in range(1, 13) for d in (3, 10, 17, 24)]


def prices(values):
    return "date,close\n" + "".join(f"{d},{v}\n" for d, v in zip(DAYS, values))


HOSTILE_FILES = {
    "empty": b"",
    "header only": b"date,close\n",
    "one row": b"date,close\n2024-01-03,100\n",
    "binary": bytes(range(256)) * 40,
    "zip header": b"PK\x03\x04" + b"\x00" * 200,
    "utf-16 with BOM": codecs.BOM_UTF16_LE + prices([100 + i for i in range(48)]).encode("utf-16-le"),
    "utf-8 BOM": codecs.BOM_UTF8 + prices([100 + i for i in range(48)]).encode(),
    "CR line ends": prices([100 + i for i in range(48)]).replace("\n", "\r").encode(),
    "semicolons and decimal commas": ("date;close\n" + "".join(f"{d};{100 + i},5\n" for i, d in enumerate(DAYS))).encode(),
    "quoted fields": ("\"date\",\"close\"\n" + "".join(f"\"{d}\",\"{100 + i}\"\n" for i, d in enumerate(DAYS))).encode(),
    "duplicate dates": prices([100] * 48).replace(DAYS[5], DAYS[4]).encode(),
    "dates out of order": ("date,close\n" + "".join(f"{d},{100 + i}\n" for i, d in enumerate(reversed(DAYS)))).encode(),
    "impossible dates": prices([100 + i for i in range(48)]).replace("2024-02-24", "2024-02-31").encode(),
    "far future dates": prices([100 + i for i in range(48)]).replace("2024-", "2999-").encode(),
    "zero price": prices([100] * 20 + [0] + [100] * 27).encode(),
    "negative price": prices([100] * 20 + [-5] + [100] * 27).encode(),
    "huge numbers": prices([1e300 * (1 + i) for i in range(48)]).encode(),
    "tiny numbers": prices([1e-300 * (1 + i) for i in range(48)]).encode(),
    "nan and inf": prices([100] * 10 + ["NaN", "inf", "-inf"] + [100] * 35).encode(),
    "text in values": prices([100] * 10 + ["abc", "1,000", "$5"] + [100] * 35).encode(),
    "constant price": prices([100] * 48).encode(),
    "one jump of 1000x": prices([100] * 24 + [100000] * 24).encode(),
    "returns of -100%": ("date,return\n" + "".join(f"{d},{-1 if i == 10 else 0.01}\n" for i, d in enumerate(DAYS))).encode(),
    "returns below -100%": ("date,return\n" + "".join(f"{d},{-3 if i == 10 else 0.01}\n" for i, d in enumerate(DAYS))).encode(),
    "1,000 columns": ("date," + ",".join(f"c{i}" for i in range(1000)) + "\n"
                      + "".join(d + "," + ",".join("1" for _ in range(1000)) + "\n" for d in DAYS)).encode(),
    "ragged rows": ("date,close,volume\n" + "".join(f"{d},{100 + i}" + (",5,6,7" if i % 3 else "") + "\n"
                                                    for i, d in enumerate(DAYS))).encode(),
    "formula injection": prices(["=cmd|' /C calc'!A0"] + [100 + i for i in range(47)]).encode(),
    "unicode names": ("日付,終値\n" + "".join(f"{d},{100 + i}\n" for i, d in enumerate(DAYS))).encode(),
    "very long line": b"date,close\n" + b"2024-01-03," + b"9" * 200_000 + b"\n",
    "long ticker file": ("date,ticker,close\n" + "".join(f"{d},T{t:03d},{100 + i + t}\n" for t in range(50)
                                                          for i, d in enumerate(DAYS))).encode(),
}
NAMES = ["file.csv", "../../escape.csv", "..\\..\\escape.csv", "名前.csv", "a" * 300 + ".csv", "CON.csv", "x.exe"]


def _post_raw(srv, path, data, name, settings=None):
    q = {"name": name}
    if settings is not None:
        q["settings"] = json.dumps(settings)
    return srv.request("POST", path + "?" + urllib.parse.urlencode(q), data, "text/csv")


def _finite(obj, where):
    if isinstance(obj, float):
        assert math.isfinite(obj), f"{where}: a number that is not finite"
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _finite(v, f"{where}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _finite(v, f"{where}[{i}]")


def _ok(status, raw, where):
    assert status < 500, f"{where}: {status} {raw[:300]!r}"
    body = strict_json(raw)
    assert body is not None, f"{where}: {status} not JSON (or NaN in it): {raw[:200]!r}"
    if status >= 400:
        assert isinstance(body.get("detail"), str) and body["detail"].strip(), f"{where}: {body}"
    else:
        _finite(body, where)
    return body


@pytest.mark.parametrize("label", list(HOSTILE_FILES))
def test_hostile_files_on_every_import_route(small_server, label):
    data = HOSTILE_FILES[label]
    for path in ("/api/import/preview", "/api/import/bulk/preview", "/api/import/holdings", "/api/equities/upload"):
        for name in NAMES[:1] if path != "/api/import/preview" else NAMES:
            s, raw, _ = _post_raw(small_server, path, data, name)
            body = _ok(s, raw, f"{path} {label} {name[:20]}")
            if path == "/api/import/preview" and s == 200 and body.get("ok") and body.get("sha256"):
                # accepted: confirm it under a torture id, then delete it again
                s2, b2, _ = small_server.json("POST", "/api/import/confirm",
                                              {"sha256": body["sha256"], "settings": {**(body.get("settings") or {}),
                                                                                     "id": "torture-file", "name": "Torture"}})
                assert s2 < 500, f"confirm {label}: {s2} {b2}"
                small_server.json("POST", "/api/import/delete", {"id": "torture-file"})


@pytest.mark.parametrize("settings", [{"unit": "percent"}, {"unit": "decimal"}, {"input": "return"}, {"input": "price"},
                                      {"date_format": "DD/MM/YYYY"}, {"frequency": "monthly"}, {"type": "futures"},
                                      {"currency": "EUR"}, {"date_col": 99, "value_col": -4}, {"id": "../../x"},
                                      {"name": "<script>"}, "not an object", [1, 2], {"unit": None}])
def test_hostile_import_settings(small_server, settings):
    data = HOSTILE_FILES["utf-8 BOM"]
    s, raw, _ = _post_raw(small_server, "/api/import/preview", data, "file.csv", settings)
    _ok(s, raw, f"preview settings {settings!r}")


def test_oversized_file_is_refused_in_words(small_server):
    """The server refuses a body above the limit before reading it (413) and may close the connection at once."""
    import urllib.error
    import urllib.request
    data = b"date,close\n" + b"2024-01-03,1\n" * 2_000_000          # 26 MB, above the 20 MB limit
    req = urllib.request.Request(small_server.base + "/api/import/preview?name=big.csv", data=data, method="POST",
                                 headers={"Content-Type": "text/csv"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status = e.code
        try:
            raw = e.read()
        except OSError:
            raw = b""
    except (ConnectionResetError, ConnectionAbortedError):
        status, raw = 413, b""                                         # refused before the body was read
    assert status == 413, status
    if raw:
        assert "MB" in strict_json(raw)["detail"]


# --- degenerate numbers through the computing routes (212(4)) --------------------------------------------------------

def _hyp(rows):
    return ",".join(rows)


@pytest.mark.parametrize("rows", [["ES:usd:long:0"], ["ES:usd:long:1e-12"], ["ES:usd:long:1e15"],
                                  ["ES:usd:long:100000", "ES:usd:short:100000"], ["DXY:usd:long:5000"],
                                  ["S0000:usd:long:1000"], ["S0001:sh:long:1.5"], ["S0001:sh:long:1"],
                                  ["ES:c:long:0.0001"], ["ES:c:long:1000000"]])
@pytest.mark.parametrize("route", ["book-exposure", "stress", "var", "book"])
def test_degenerate_books(small_server, rows, route):
    q = urllib.parse.urlencode({"hyp": _hyp(rows), "hacct": "100000", "window": "252"})
    s, raw, _ = small_server.request("GET", f"/api/factors/{route}?{q}")
    _ok(s, raw, f"{route} {rows}")


@pytest.mark.parametrize("window", ["2", "5", "10", "30", "100000", "0", "-3"])
def test_degenerate_windows(small_server, window):
    for route in ("exposure?series=ES&fs=equity", "regime?", "rolling-betas?series=NQ&fs=equity&"):
        s, raw, _ = small_server.request("GET", f"/api/factors/{route}&window={window}".replace("?&", "?"))
        _ok(s, raw, f"{route} window {window}")


@pytest.mark.parametrize("cfg", [
    {"inputs": ["spy"], "rule": "equal"},
    {"inputs": ["spy", "spy"], "rule": "equal"},
    {"inputs": ["spy", "agg"], "rule": "fixed", "weights": {"spy": 0, "agg": 0}},
    {"inputs": ["spy", "agg"], "rule": "fixed", "weights": {"spy": 1e9, "agg": -1e9}},
    {"inputs": ["spy", "agg"], "rule": "fixed", "weights": {"spy": "x", "agg": 1}},
    {"inputs": ["spy", "agg"], "rule": "invvol", "lookback_rows": 1},
    {"inputs": ["spy", "agg"], "rule": "invvol", "lookback_rows": 100000},
    {"inputs": ["spy", "agg"], "rule": "tsmom", "tsmom_k": 2, "tsmom_warmup": 1, "tsmom_com": 0.5},
    {"inputs": ["spy", "agg"], "rule": "tsmom", "tsmom_k": "abc"},
    {"inputs": ["spy", "agg"], "rule": "equal", "cost_bp": -5},
    {"inputs": ["spy", "agg"], "rule": "equal", "cost_bp": 1e6},
    {"inputs": ["spy", "agg"], "rule": "equal", "gross": 0},
    {"inputs": ["spy", "agg"], "rule": "equal", "gross": -3},
    {"inputs": ["spy", "ES", "DXY", "im-fund0"], "rule": "tsmom"},
    {"inputs": [], "rule": "equal"},
    {"inputs": ["nope"], "rule": "equal"},
    {"inputs": ["spy"], "rule": "nope"},
])
def test_degenerate_portfolios(small_server, cfg):
    s, b, _ = small_server.json("POST", "/api/portfolio/evaluate", {"config": cfg, "study_name": "torture study"})
    assert s < 500, f"{cfg}: {s}"
    assert b is not None, f"{cfg}: NaN or not JSON"
    if s < 400:
        _finite(b, f"portfolio {cfg}")
    else:
        assert isinstance(b.get("detail"), str) and b["detail"].strip()


@pytest.mark.parametrize("q", ["key=spy&paths=1&years=1", "key=spy&paths=10&years=0.01", "key=spy&leverage=10&paths=50",
                               "source=stated&mu=1000&sigma=1000&paths=50", "source=stated&mu=0&sigma=0&paths=50",
                               "source=stated&tails=t&nu=2.0001&paths=50", "source=stated&tails=t&nu=2&paths=50",
                               "source=stated&freq=monthly&paths=50", "key=spy&block=1&paths=20",
                               "key=spy&block=100000&paths=20", "key=spy&paths=100000&years=30", "key=im-fund0&paths=50",
                               "key=ES&paths=50", "key=nope", "key=spy&rf=-100", "key=spy&ruin=100"])
def test_degenerate_paths(small_server, q):
    s, raw, _ = small_server.request("GET", "/api/paths/simulate?" + q)
    _ok(s, raw, f"paths {q}")


def test_nothing_written_outside_the_store_after_the_files(small_server):
    assert live_leaks() == []
