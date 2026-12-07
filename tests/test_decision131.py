"""Decision 131(11): the name rule, confirmed on the real export of 27 November 2026."""

from macrolab import futures_import as fi
from macrolab import futures_calendar as fc

# The 25 file names of Anvith's export of 27 November 2026, exactly as saved.
REAL_NAMES = [f"{r}_{side}.csv" for r in ("ES", "NQ", "CL", "GC", "6E", "6B", "ZT", "ZF", "ZN", "TN", "ZB", "UB")
              for side in ("adj", "raw")] + ["DXY.csv"]


def test_the_25_real_names_classify_with_sides_from_the_names():
    assert len(REAL_NAMES) == 25
    got = {n: fi.classify_name(n) for n in REAL_NAMES}
    assert got["DXY.csv"] == ("DXY", None)
    for n, c in got.items():
        if n == "DXY.csv":
            continue
        root, side = n[:-4].split("_")
        assert c == (root, side) and root in fc.ROOTS


def test_name_rule_text():
    assert fi.NAME_RULE.startswith("confirmed 27 Nov 2026 (decision 131(11))")
    assert "ES_adj.csv" in fi.NAME_RULE and "untested on a real file" in fi.NAME_RULE
    assert fi.classify_name("CME_MINI_ES1!, 1D.csv") == ("ES", None)     # the fallback is still accepted
