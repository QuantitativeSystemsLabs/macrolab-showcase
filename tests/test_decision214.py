"""Decision 214: tests that need what a public copy cannot hold skip, naming it (214(1)); the README holds no
placeholder (214(2))."""

import re

import pytest

import needs as nd
from macrolab import series

README = nd.ROOT / "README.md"


def test_readme_has_no_placeholder():
    text = README.read_text(encoding="utf-8")
    assert re.findall(r"<[A-Z_]+>", text) == []
    assert "Demo video" not in text


def test_a_present_path_gives_no_skip(tmp_path, monkeypatch):
    monkeypatch.setattr(series, "DATA_DIR", tmp_path)
    (tmp_path / "curves").mkdir()
    (tmp_path / "curves" / "us.csv").write_text("date\n", encoding="utf-8")
    assert nd.skip_reason("data/curves/us.csv", "data/curves/", "pyproject.toml") is None
    nd.require("data/curves/us.csv")                                     # no skip: returns


def test_an_absent_path_is_named(tmp_path, monkeypatch):
    monkeypatch.setattr(series, "DATA_DIR", tmp_path)                    # data/... follows the store's folder
    (tmp_path / "macro").mkdir()                                          # an empty folder does not count
    assert nd.missing("data/curves/us.csv", "data/macro/", "pyproject.toml") == ["data/curves/us.csv", "data/macro/"]
    assert nd.reason_for("data/curves/us.csv") == "needs stored data: data/curves/us.csv"
    assert nd.reason_for("sources/private/bh-macro-usd.csv") == ("needs the private BH Macro table: "
                                                                  "sources/private/bh-macro-usd.csv")
    assert nd.reason_for(".github/workflows/refresh.yml") == ("needs a file the public copy leaves out: "
                                                              ".github/workflows/refresh.yml")
    assert nd.reason_for(".git") == "needs a git checkout: .git"
    with pytest.raises(pytest.skip.Exception, match="needs stored data: data/curves/us.csv"):
        nd.require("data/curves/us.csv")


def test_the_mark_skips_through_the_conftest_hook():
    import conftest

    class Item:                                                          # the hook reads only the item's marks
        def __init__(self, *paths):
            self.marks = [nd.needs(*paths).mark]

        def iter_markers(self, name):
            return (m for m in self.marks if m.name == name)
    conftest.pytest_runtest_setup(Item("pyproject.toml"))                 # present: runs
    with pytest.raises(pytest.skip.Exception, match="needs a file the public copy leaves out: no/such/file.txt"):
        conftest.pytest_runtest_setup(Item("pyproject.toml", "no/such/file.txt"))
