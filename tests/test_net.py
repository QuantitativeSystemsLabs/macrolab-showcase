"""The shared curl helper (decision 71(5)): one place starts curl, never with a console window."""

import ast
import subprocess
from pathlib import Path

import pytest

from macrolab import net
from macrolab.series import PROJECT_ROOT

PACKAGE = PROJECT_ROOT / "macrolab"
SPAWNERS = {"run", "Popen", "call", "check_call", "check_output"}


def _modules():
    return sorted(p for p in PACKAGE.rglob("*.py") if "__pycache__" not in p.parts)


def test_no_curl_literal_and_no_subprocess_outside_net():
    offenders = []
    for path in _modules():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        rel = path.relative_to(PROJECT_ROOT).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and node.value == "curl.exe":
                offenders.append(f"{rel}:{node.lineno} literal 'curl.exe'")
            if path.name == "net.py":
                continue
            if isinstance(node, ast.Attribute) and node.attr in SPAWNERS \
                    and isinstance(node.value, ast.Name) and node.value.id == "subprocess":
                offenders.append(f"{rel}:{node.lineno} subprocess.{node.attr}")
            if isinstance(node, ast.ImportFrom) and node.module == "subprocess" \
                    and any(a.name in SPAWNERS for a in node.names):
                offenders.append(f"{rel}:{node.lineno} from subprocess import …")
    assert not offenders, offenders


def _capture(monkeypatch):
    seen = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"], seen["kwargs"] = cmd, kwargs
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(net.subprocess, "run", fake_run)
    return seen


def test_run_curl_hides_the_window_on_windows_only(monkeypatch):
    seen = _capture(monkeypatch)
    args = ["-4", "-sS", "--fail", "-A", "macrolab/0.1", "-o", "out.csv", "https://example.invalid/x?a=1&b=2"]
    net.run_curl(args, is_windows=True, curl="CURL", capture_output=True, text=True)
    assert seen["cmd"] == ["CURL", *args]                       # arguments unchanged, in order
    assert seen["kwargs"]["creationflags"] == 0x08000000         # CREATE_NO_WINDOW
    assert seen["kwargs"]["stdin"] is subprocess.DEVNULL
    assert seen["kwargs"]["capture_output"] is True and seen["kwargs"]["text"] is True
    net.run_curl(args, is_windows=False, curl="CURL")
    assert seen["kwargs"]["creationflags"] == 0


def test_run_curl_keeps_input_on_stdin(monkeypatch):
    seen = _capture(monkeypatch)
    net.run_curl(["-K", "-"], is_windows=True, curl="CURL", input='url = "x"\n')
    assert seen["kwargs"]["input"] == 'url = "x"\n' and "stdin" not in seen["kwargs"]


def test_curl_path_order(tmp_path):
    system32 = tmp_path / "curl.exe"
    system32.write_bytes(b"")
    assert net.curl_path(system32, which=lambda _: "/usr/bin/curl") == str(system32)
    missing = tmp_path / "none.exe"
    assert net.curl_path(missing, which=lambda _: "/usr/bin/curl") == "/usr/bin/curl"
    with pytest.raises(net.CurlNotFound, match="--from-dir"):
        net.curl_path(missing, which=lambda _: None)


def test_fred_key_goes_on_stdin_not_the_command_line(monkeypatch, tmp_path):
    from macrolab import macro_us
    from macrolab.curves import CurveError
    key = "TESTKEY-not-a-real-key"
    monkeypatch.setenv(macro_us.KEY_ENV, key)
    calls = []

    def fake_run_curl(args, **kwargs):
        calls.append((args, kwargs))
        return subprocess.CompletedProcess(args, 22, "", "stop here")
    monkeypatch.setattr(macro_us.net, "run_curl", fake_run_curl)
    with pytest.raises(CurveError):
        macro_us.fetch_vintages(["GDPC1"], base=tmp_path)
    args, kwargs = calls[0]
    assert not any(key in a for a in args)
    assert args[-2:] == ["-K", "-"]
    assert key in kwargs["input"] and kwargs["input"].startswith('url = "https://api.stlouisfed.org/')
