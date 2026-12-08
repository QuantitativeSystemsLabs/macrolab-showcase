"""Decision 212: the torture suite's fixtures (a synthetic store and a server on it); the helpers are in
torture_helpers.py, so that `from conftest import ...` elsewhere in the tests finds the root conftest."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.append(str(HERE))

import synth_store  # noqa: E402
from torture_helpers import Server  # noqa: E402


@pytest.fixture(scope="session")
def small_store(tmp_path_factory):
    folder = tmp_path_factory.mktemp("torture_small")
    info = synth_store.build(folder, n_stocks=20, n_funds=3, years=3)
    return folder, info


@pytest.fixture(scope="session")
def small_server(small_store):
    s = Server(small_store[0])
    yield s
    s.stop()
