"""L2-5b follow-up C3: the stored-data tests must not depend on the latest stored date.

Copies data/ to a temporary folder, appends one synthetic business day to every daily curve (US, DE, UK, JP) and every
daily policy series (Fed, Bank Rate, BoJ call rate; the ECB file holds change dates and is left as it is), and runs
the Lab 2 stored-data test files against the copy (MACROLAB_DATA_DIR) in a separate pytest process. They must pass.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import subprocess
import sys

import pandas as pd

from macrolab import curves as cv
from macrolab import policy as pol
from macrolab import update as up
from macrolab.series import DATA_DIR, PROJECT_ROOT
import needs as nd                                  # decision 214(1): skip without what a test reads

STORED_DATA_TESTS = ["tests/test_curves.py", "tests/test_curves_basis.py", "tests/test_curves_charts.py",
                     "tests/test_policy.py", "tests/test_macro_us.py", "tests/test_macro_intl.py",
                     "tests/test_macro_uk.py", "tests/test_macro_ea.py", "tests/test_curves_real_stored.py", "tests/test_breakevens.py",
                     "tests/test_slopes.py", "tests/test_slopes_page.py"]


def _next_bd(ts: pd.Timestamp) -> pd.Timestamp:
    return pd.Timestamp(up.next_business_day(ts.date()))


def _append_day(data):
    curves, policy = data / "curves", data / "policy"
    for c in ("us", "de", "uk", "jp", "us_real", "uk_real", "uk_inflation"):
        df, meta = cv.load_curve(c, curves)
        df.loc[_next_bd(df.index[-1])] = df.iloc[-1]
        (curves / f"{c}.csv").write_bytes(cv.curve_bytes(df))
        meta.update(cv.curve_meta_fields(df))
        (curves / f"{c}.meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for b in pol.BANKS:
        rows, monthly, meta = pol.load(b, policy)
        s = pol.stored_series(b, rows, monthly)
        daily = {"fed": ("DFEDTARL", "DFEDTARU", "DFF"), "boe": ("IUDBEDR",), "ecb": (), "boj": ("STRDCLUCON",)}[b]
        for sid in daily:
            s[sid] = pd.concat([s[sid], pd.Series([s[sid].iloc[-1]], index=[_next_bd(s[sid].index[-1])])])
        today = max(x.index[-1] for x in s.values()).date()
        r2, m2, extra = pol.assemble(b, s, today)
        rb, mb = pol.frames_bytes(r2, m2)
        dp, mp, metap = pol.paths(b, policy)
        dp.write_bytes(rb)
        mp.write_bytes(mb)
        meta.update({**pol.meta_fields(b, r2, today), **extra})
        metap.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


@nd.needs("data/curves/", "data/macro/", "data/policy/")
def test_stored_data_tests_pass_with_one_more_business_day(tmp_path):
    data = tmp_path / "data"
    shutil.copytree(DATA_DIR, data, ignore=shutil.ignore_patterns(".update.lock", "*.tmp"))
    _append_day(data)
    us, _ = cv.load_curve("us", data / "curves")
    assert us.index[-1] > cv.load_curve("us")[0].index[-1]                  # the copy really has one more day
    env = {**os.environ, "MACROLAB_DATA_DIR": str(data)}
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *STORED_DATA_TESTS],
                       cwd=PROJECT_ROOT, env=env, capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]
