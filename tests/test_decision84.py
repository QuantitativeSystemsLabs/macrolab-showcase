"""Decision 84: BH Macro yearly totals at source precision with the printed YTD (84(7)) and L2-8 step 2, shared pins on
the country charts (84(2), (3)). No network."""

import json
import re
import shutil

from macrolab import series as sr, tearsheet as ts
from macrolab.importers import bh_macro as bh, ensure
from macrolab.series import PROJECT_ROOT
import needs as nd                                  # decision 214(1): skip without what a test reads

STATIC = PROJECT_ROOT / "static"


def test_printed_ytd_reaches_the_tear_sheet(tmp_path, monkeypatch):
    d = tmp_path / "series"
    shutil.copytree(sr.SERIES_DIR, d, ignore=shutil.ignore_patterns("bh-macro-usd.json"))
    monkeypatch.setattr(sr, "SERIES_DIR", d)
    bh.write(d)
    t = ts.tearsheet("bh-macro-usd", view="monthly", series_dir=d)
    assert t["printed_ytd"]["2007"] == "20.27" and t["printed_ytd"]["2026"] == "0.02" and len(t["printed_ytd"]) == 20
    assert ts.tearsheet("aqmix", series_dir=d)["printed_ytd"] is None                  # other series unchanged


@nd.needs("sources/private/bh-macro-usd.csv", "sources/private/bh-macro-usd-ytd.csv")
def test_a_changed_ytd_table_triggers_a_rebuild(tmp_path):
    class Imp:
        SLUG = "bh-macro-usd"
        SOURCE_CSV = bh.SOURCE_CSV
        SOURCE_FILES = [bh.SOURCE_CSV, tmp_path / "ytd.csv"]

        @staticmethod
        def write(series_dir):
            return bh.write(series_dir, bh.SOURCE_CSV, tmp_path / "ytd.csv")
    shutil.copy(bh.YTD_CSV, tmp_path / "ytd.csv")
    d = tmp_path / "series"
    assert ensure(d, {"bh-macro-usd": Imp})[0]["action"] == "rebuilt"
    assert ensure(d, {"bh-macro-usd": Imp})[0]["action"] == "current"
    (tmp_path / "ytd.csv").write_text((tmp_path / "ytd.csv").read_text().replace("2026,0.02", "2026,0.03"))
    assert ensure(d, {"bh-macro-usd": Imp})[0]["reason"] == "source table changed"


def test_matrix_uses_the_precision_and_printed_ytd():
    js = (STATIC / "js" / "matrix.js").read_text(encoding="utf-8")
    assert "export function totalTitle(total, printed, digits, monthsCounted)" in js
    assert "cell(total, totalDigits)" in js
    main = (STATIC / "js" / "main.js").read_text(encoding="utf-8")
    assert 'current.view === "monthly" ? current.printed_ytd : null' in main


def test_pin_page_text_comes_from_the_constant():
    js = (STATIC / "js" / "curves.js").read_text(encoding="utf-8")
    assert "const MAX_PINS" not in js and "PIN_STYLE" not in js                         # one constant, in chart_core
    assert "MAX_PINS, pinStyle, addSlotPin, removePin, pinKey, missingPins, mapLimit" in js
    assert "`Up to ${MAX_PINS} pins" in js and "Up to 3 pins" not in js
    assert "mapLimit(missingPins(avail, pins, pinCache), PIN_FETCH_LIMIT" in js
    assert "pins = removePin(pins, b.dataset.unpin)" in js
    core = (STATIC / "js" / "chart_core.js").read_text(encoding="utf-8")
    assert "export const MAX_PINS = 5;" in core
    html = (STATIC / "curves.html").read_text(encoding="utf-8")
    assert 'id="cv-pin-note"' in html and 'id="cv-show"' in html


def test_palette_variables_are_defined_and_distinct_from_country_colours():
    css = (STATIC / "css" / "curves.css").read_text(encoding="utf-8")
    pins = dict(re.findall(r"--pin-(\d): (#[0-9A-Fa-f]{6})", css))
    assert sorted(pins) == ["1", "2", "3", "4", "5"] and len(set(pins.values())) == 5
    countries = set(re.findall(r"--cv-(?:us|de|uk|jp): (#[0-9A-Fa-f]{6})", css))
    assert countries and not (set(v.upper() for v in pins.values()) & set(v.upper() for v in countries))
    assert "#844C4C" not in [v.upper() for v in pins.values()]                         # not the accent
