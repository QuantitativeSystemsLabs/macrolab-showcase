import json
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def _no_live_calendar_reads(monkeypatch):
    """Decision 110: no test may read the Forex Factory calendar page. The release watch and the load catch-up are off
    (tests that exercise them turn them on themselves with fakes), and the live GET raises if anything reaches it."""
    from macrolab import calendar_page

    def refuse(*a, **k):
        raise AssertionError("a test tried a live read of the calendar page")
    monkeypatch.setenv("MACROLAB_ACTUALS_WATCH", "off")
    monkeypatch.setattr(calendar_page, "live_get", refuse)


@pytest.fixture(autouse=True)
def _no_real_update_lock(tmp_path, monkeypatch):
    """Decision 118(1)(b): every test takes the update lock in its own temporary folder unless it sets one itself, so a
    live refresh on this machine (which holds data/.update.lock) can never fail the suite, and no test leaves a lock in
    the real data/ folder."""
    from macrolab import instrument_import, lock
    monkeypatch.setattr(lock, "LOCK_PATH", tmp_path / ".update.lock.test")
    # Decision 119: imported instruments too (data/instruments/, git-ignored) go to the test's own folder.
    monkeypatch.setattr(instrument_import, "OUT_DIR", tmp_path / "instruments.test")
    # Decision 197: the import page's store (data/imports/) too.
    from macrolab import imports
    monkeypatch.setattr(imports, "import_dir", lambda: tmp_path / "imports.test")
    # Decision 210: saved lists (data/lists/) and the futures staging folder too.
    monkeypatch.setenv("MACROLAB_LISTS_DIR", str(tmp_path / "lists.test"))
    from macrolab import app as _app
    monkeypatch.setattr(_app, "_fut_stage_dir", lambda: tmp_path / "futures_staging.test")


@pytest.fixture(scope="session")
def hand():
    with open(FIXTURES / "hand_examples.json", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="session")
def four(hand):
    return hand["four_months"]


# Decision 143(4): Lab 1's 16 files are git-ignored and built on each machine by the local refresh. Where any is
# missing (another machine right after the pull that untracks them, a fresh clone), the tests that read them are skipped
# with the reason, never failed; where they exist (the primary machine), they run as before.
LAB1_FILES = (["series/aqmix.json", "series/dbmf.json", "series/kmlm.json"]
              + [f"factors/{x}.csv" for x in ("spy spy_monthly qqq mtum uup gld uso dfii10 t10yie dgs2 dgs10 dtb3 "
                                              "vixcls").split()])
LAB1_SKIP_REASON = ("Lab 1 data not built on this machine ({n} git-ignored file(s) missing, decision 143(4)): run "
                    r".\.venv\Scripts\python.exe -m macrolab.cli update --source lab1_yahoo lab1_fred vix")


def lab1_missing() -> list[str]:
    from macrolab import series
    return [f for f in LAB1_FILES if not (series.DATA_DIR / f).exists()]


def pytest_collection_modifyitems(config, items):
    missing = lab1_missing()
    if not missing:
        return
    listed = {line.strip() for line in (Path(__file__).parent / "lab1_data_tests.txt").read_text(encoding="utf-8").splitlines()
              if line.strip() and not line.startswith("#")}
    mark = pytest.mark.skip(reason=LAB1_SKIP_REASON.format(n=len(missing)))
    for item in items:
        nodeid = item.nodeid.split("[")[0].replace("\\", "/")
        if nodeid in listed:
            item.add_marker(mark)


# Decision 214(1): the `needs` mark (tests/needs.py). A test marked with what it reads skips, naming it, when that is
# absent (stored data, the private BH Macro table, a file the public copy leaves out); where present it runs as before.
def pytest_configure(config):
    config.addinivalue_line("markers", "needs(*paths): skips with a reason when a path the test reads is absent "
                                       "(decision 214(1), tests/needs.py)")


def pytest_runtest_setup(item):
    from needs import skip_reason
    paths = [p for m in item.iter_markers("needs") for p in m.args]
    why = skip_reason(*paths) if paths else None
    if why:
        pytest.skip(why)
