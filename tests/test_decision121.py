"""Decision 121: L3-2b. Part A, the vendored Three.js (version, integrity, licence, no CDN); Part B, the geometry maths
(compass, regression plane, variance bowl, covariance ellipsoid), the API and the Dimson test; Part C, the page."""

import re

from macrolab.series import PROJECT_ROOT

STATIC = PROJECT_ROOT / "static"
THREE = STATIC / "vendor" / "three"
INTEGRITY = "sha512-Qiu7R+Cmh8CstZsY1uJOSWnVlfo7ZtNLV7mF8Jltk3LB3AtDu9cRZlcnRKkAk8Y4z6KKw35z7Y7Urd7jWY8etA=="


# ---------------------------------------------------------------------------
# Part A: the vendored Three.js (121(3))
# ---------------------------------------------------------------------------

def test_the_vendored_files_and_version():
    for name in ("three.module.js", "three.core.js", "OrbitControls.js", "LICENSE", "VERSION"):
        assert (THREE / name).is_file(), name
    v = (THREE / "VERSION").read_text(encoding="utf-8")
    assert v.startswith("three 0.187.0\n") and f"integrity {INTEGRITY}" in v and "date 2026-11-25" in v
    core = (THREE / "three.core.js").read_text(encoding="utf-8")
    assert re.search(r"REVISION\s*=\s*'187'", core)                         # the file is the version recorded
    lic = (THREE / "LICENSE").read_text(encoding="utf-8")
    assert lic.startswith("The MIT License") and "three.js authors" in lic


def test_no_cdn_or_web_address_for_three():
    """Three.js is loaded only from /static/vendor/three/ (Section 3: the page makes no network request)."""
    own = [p for p in STATIC.rglob("*") if p.is_file() and p.suffix in (".html", ".js", ".css")
           and "vendor" not in p.relative_to(STATIC).parts]
    for p in own:
        text = p.read_text(encoding="utf-8")
        for m in re.finditer(r"https?://[^\s\"'`)]*", text):
            assert "three" not in m.group(0).lower() and "unpkg" not in m.group(0) and "jsdelivr" not in m.group(0), (p, m.group(0))
        for m in re.finditer(r"""(?:import\(|from\s+|"three":\s*)["'`]([^"'`]+)["'`]""", text):
            spec = m.group(1)
            if "three" in spec.lower() and not spec.startswith(("./", "../")):
                assert spec == "three" or spec.startswith("/static/vendor/three/"), (p, spec)


# ---------------------------------------------------------------------------
# Part B: the geometry maths (121(4)), the Dimson test (121(5)), 121(1)-(2)
# ---------------------------------------------------------------------------

import json                                                                      # noqa: E402
import math                                                                      # noqa: E402

import numpy as np                                                               # noqa: E402
import pandas as pd                                                              # noqa: E402
import pytest                                                                    # noqa: E402
import statsmodels.api as sm                                                     # noqa: E402

from macrolab import exposure as ex                                              # noqa: E402
from macrolab import factor_set as fs                                            # noqa: E402
from macrolab import futures_calendar as fc                                      # noqa: E402
from macrolab import geometry as geo                                             # noqa: E402
from macrolab import instrument_import as ii                                     # noqa: E402
from macrolab import risk                                                        # noqa: E402
from macrolab import stress as st                                                # noqa: E402

from test_decision119 import world                                               # noqa: E402,F401


def test_the_plane_is_orthogonal_and_cos2_theta_is_r2(world):
    # 138(1): with the two factors alone (k = 2) the plane is decision 121's (demeaned vectors); with more factors
    # chosen it shows the full model, the others partialled out (tests/test_decision138.py)
    use = ("real_yield", "breakeven")
    r = geo.regression_plane("ZN", "real_yield", "breakeven", 120, use=use)
    p = fs.panel(120, extra={"__y": risk.load_series("ZN")}, use=use)
    X = p.data[["real_yield", "breakeven"]]
    y = p.data["__y"].to_numpy()
    ols = sm.OLS(y, sm.add_constant(X)).fit()
    assert r["cos2_theta"] == pytest.approx(r["r2"], abs=1e-9) and r["r2"] == pytest.approx(ols.rsquared, abs=1e-12)
    assert math.cos(math.radians(r["theta_deg"])) ** 2 == pytest.approx(r["r2"], abs=1e-9)
    # In R^N: e = y - yhat is orthogonal to e1 and e2 (the plane); yhat lies in the plane.
    x1 = X["real_yield"].to_numpy() - X["real_yield"].mean()
    x2 = X["breakeven"].to_numpy() - X["breakeven"].mean()
    yc = y - y.mean()
    g = geo.gram_schmidt(x1, x2, yc)
    e1, e2, _ = g["e"]
    yhat = g["yhat"][0] * e1 + g["yhat"][1] * e2
    eps = yc - yhat
    assert abs(eps @ e1) < 1e-9 and abs(eps @ e2) < 1e-9 and r["coords"]["yhat"][2] == 0.0
    b1, b2 = (c["beta"] for c in r["betas"])
    assert np.allclose(b1 * np.array(r["coords"]["x1"]) + b2 * np.array(r["coords"]["x2"]), r["coords"]["yhat"], atol=1e-9)
    assert np.allclose(yhat, b1 * x1 + b2 * x2, atol=1e-9)
    assert r["coords"]["resid"][:2] == [0.0, 0.0] and r["coords"]["resid"][2] == pytest.approx(np.linalg.norm(eps))


def test_the_bowl(world):
    r = geo.variance_bowl("ES", "ZN", 120)
    ret, _ = risk.window_panel(["ES", "ZN"], 120)
    S = risk.covariance(ret.returns[["ES", "ZN"]]) * 252
    w = r["grid_w"]
    for i, j in ((0, 0), (5, 33), (20, 20), (40, 12)):
        v = np.array([w[i], w[j]])
        assert r["z_pct2"][i][j] == pytest.approx(v @ S @ v * 1e4, rel=1e-12, abs=1e-12)
    assert w[20] == 0.0 and r["z_pct2"][20][20] == 0.0 and min(min(row) for row in r["z_pct2"]) == 0.0
    for c in r["contours"]:                                       # each contour point lies on w'Sw = level
        pts = np.array(c["points"])
        assert np.allclose(np.einsum("ij,jk,ik->i", pts, S * 1e4, pts), c["level_pct2"], rtol=1e-9)
    out = geo.response("bowl", a="ES", b="ZN", hyp=["ES:usd:long:50000,ZN:usd:short:150000"], hyp_account=100000.0,
                       window=120)
    bw = np.array([0.5, -1.5])
    assert out["book"]["w1"] == 0.5 and out["book"]["w2"] == -1.5
    assert out["book"]["z_pct2"] == pytest.approx(bw @ S @ bw * 1e4, rel=1e-12)
    assert out["holdings"]["denominator_label"] == "% of hypothetical account value"


def test_the_ellipsoid(world):
    r = geo.ellipsoid("ES", "ZN", "CL", 120)
    S = np.array(r["cov_annual_pct2"])
    for lam, v in zip(r["eigenvalues"], r["eigenvectors"]):
        assert np.allclose(S @ np.array(v), lam * np.array(v), atol=1e-9 * max(1.0, abs(lam)))
    assert r["half_lengths"]["2"] == pytest.approx([2 * math.sqrt(x) for x in r["eigenvalues"]])
    assert sum(r["eigenvalues"]) == pytest.approx(np.trace(S), rel=1e-12)
    assert r["trace"] == pytest.approx(np.trace(S), rel=1e-12)
    assert sum(r["shares"]) == pytest.approx(1.0) and r["eigenvalues"] == sorted(r["eigenvalues"], reverse=True)
    assert len(r["points"]) <= 1000 and r["n"] == 120


def test_the_compass(world):
    r = geo.compass("equity", "real_yield", 120)
    sd = fs.panel(120).data[list(fs.KEYS)].std(ddof=1)
    by = {p["key"]: p for p in r["points"] if "x" in p}
    assert by["ES"]["x"] == pytest.approx(float(sd["equity"])) and by["ES"]["y"] == 0.0 and by["ES"]["exact"]
    # 132(2): CL is the oil factor; off its own axis it is drawn hollow at its Exposures-table betas (oil left out).
    cl = {c["factor"]: c["std_beta"] for c in ex.regress("CL", 120)["coefficients"] if c["lag"] == 0}
    assert by["CL"]["kind"] == "hollow" and by["CL"]["x"] == pytest.approx(cl["equity"], rel=1e-12)
    nq = ex.betas_of(ex.regress("NQ", 120))
    assert by["NQ"]["x"] == pytest.approx(nq["equity"] * float(sd["equity"]), rel=1e-12)
    oil = geo.compass("oil", "gold", 120)
    assert {p["key"]: p for p in oil["points"]}["CL"]["x"] == pytest.approx(float(sd["oil"]))
    assert "1 × s(factor)" in r["note"] and r["axes"][0]["label"].endswith("% per one standard deviation")   # words, 127 R2
    with pytest.raises(geo.GeometryError):
        geo.compass("equity", "equity", 120)


def test_dimson_on_a_tokyo_close_instrument(world):
    """121(5): y = 0.5 Equity_t + 0.3 Equity_(t-1) + noise, closing in Tokyo: the summed beta is about 0.8 within 3
    standard errors; the plain same-day beta (about 0.5) below it."""
    es = risk.load_series("ES")
    rng = np.random.default_rng(21)
    y = 0.5 * es + 0.3 * es.shift(1) + pd.Series(rng.normal(0, 0.002, len(es)), index=es.index)
    y = y.dropna()
    inst = {"slug": "tokyo-syn", "name": "synthetic Tokyo", "instrument_type": "futures", "series": "return",
            "basis": "total", "frequency": "daily", "currency": "JPY", "close_tz": "Asia/Tokyo", "return_unit": "decimal",
            "dates": [d.date().isoformat() for d in y.index], "returns": y.tolist(), "excess_return": True}
    ii.OUT_DIR.mkdir(parents=True, exist_ok=True)
    (ii.OUT_DIR / "tokyo-syn.json").write_text(json.dumps(inst), encoding="utf-8")
    r = ex.regress("tokyo-syn", 250)
    assert r["dimson"] is True
    s = next(x for x in r["dimson_sums"] if x["factor"] == "equity")
    plain = next(c for c in r["coefficients"] if c["factor"] == "equity" and c["lag"] == 0)
    assert abs(s["beta"] - 0.8) < 3 * s["se_nw"] and plain["beta"] < s["beta"]
    assert plain["beta"] == pytest.approx(0.5, abs=3 * plain["se_nw"])
    print("DIMSON", round(s["beta"], 4), round(s["se_nw"], 4), round(plain["beta"], 4), round(plain["se_nw"], 4))


def test_121_1_and_2():
    assert st.MODE_LABEL[1].endswith("an instrument that is a factor moves exactly with its own factor when that factor "
                                     "is shocked, otherwise through its regression on the other factors (decision 133)")
    assert all(r["status"] == "verified" for r in fc.CODE_RULES.values()) and fc.rule_note("M6B") == ""
    assert "Chapter 290" in fc.CODE_RULES["M6B"]["source"]


def test_dxy_in_the_hypothetical_book(world):
    h = ex.hypothetical(ex.parse_rows(["DXY:usd:long:100000"]))
    assert h["rows"][0]["series"] == "DXY" and h["rows"][0]["note"] == "index, not a tradable contract"


def test_the_geometry_api(world, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from macrolab import app as web
    c = TestClient(web.app)
    for q in ("view=compass&f1=equity&f2=dollar", "view=plane&series=ZN&f1=real_yield&f2=breakeven",
              "view=bowl&a=ES&b=ZN", "view=ellipsoid&a=ES&b=ZN&c=CL"):
        j = c.get(f"/api/factors/geometry?{q}&window=120")
        assert j.status_code == 200, (q, j.text)
        assert j.json()["n"] > 0 and "settings" in j.json()
    assert c.get("/api/factors/geometry?view=sphere").status_code == 400
    assert c.get("/api/factors/geometry?view=bowl&a=ES&b=ES").status_code == 400
    assert c.get("/api/factors/geometry?view=plane&f1=equity&f2=equity").status_code == 400
    far = TestClient(web.app, client=("203.0.113.5", 1234))
    assert far.get("/api/factors/geometry").status_code == 403
