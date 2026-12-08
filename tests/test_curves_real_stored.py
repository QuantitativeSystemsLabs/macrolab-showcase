"""L2-6a stored data (decision 64): checks on data/curves/us_real, uk_real and uk_inflation as stored. The results must
not depend on the latest stored date (tests/test_data_guard.py runs this file on a copy with one more business day)."""

import pandas as pd

from macrolab import curves as cv
from macrolab import curves_real as cr
import needs as nd                                  # decision 214(1): skip without what a test reads


@nd.needs("data/curves/us_real.csv")
def test_us_real_tenors_and_history():
    df, meta = cv.load_curve("us_real")
    assert list(df.columns) == ["5Y", "7Y", "10Y", "20Y", "30Y"] and meta["extra_tenors_found"] == []
    first = meta["tenor_first_valid"]
    assert (first["5Y"], first["7Y"], first["10Y"], first["20Y"], first["30Y"]) == \
        ("2003-01-02", "2003-01-02", "2003-01-02", "2004-07-27", "2010-02-22")
    assert all(not h["gaps"] for h in meta["tenor_history"].values())
    assert df.loc["2019-11-20", "10Y"] == 0.13                         # a final observation (decision 111(2))
    assert "most recently auctioned TIPS" in meta["as_stated"]["construction"]


@nd.needs("data/curves/uk_real.csv", "data/curves/uk_inflation.csv")
def test_uk_real_and_inflation_grid():
    for code in ("uk_real", "uk_inflation"):
        df, meta = cv.load_curve(code)
        assert df.columns[0] == "2.5Y" and df.columns[-1] == "40Y" and len(df.columns) == 76
        assert meta["first_date"] == "1985-01-02"
        assert meta["tenor_first_valid"]["25.5Y"] == "2016-01-04"     # the grid runs to 25 years before 2016
        assert "continuously compounded" in meta["convention_as_stated"]


@nd.needs("data/curves/uk.csv", "data/curves/uk_real.csv", "data/curves/uk_inflation.csv")
def test_nominal_minus_real_equals_inflation_on_the_stored_history():
    n, r, i = (cv.load_curve(c)[0] for c in ("uk", "uk_real", "uk_inflation"))
    chk = cr.fisher_check(n, r, i)
    # Exact on every stored date except 2003-04-11 (5Y 0.034, 10Y 0.004, 20Y 0.007 pp), reported, not adjusted.
    assert [x["date"] for x in chk["over_0_01"]] == ["2003-04-11"]
    for t in ("5Y", "10Y", "20Y", "30Y"):
        d = (n[t] - r[t] - i[t]).dropna().abs()
        assert (d > 1e-6).sum() <= 1 and d.drop(pd.Timestamp("2003-04-11"), errors="ignore").max() < 1e-6
