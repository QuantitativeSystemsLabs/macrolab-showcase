"""Decision 81: run titles and the fallback rule (81(1)), SPY trading dates and the market path for synthetic series
(81(4), 81(5)), the cross-machine reference fixture (81(3)), and Milestone 7 step M7-2, the multi-factor panel with
known truth (80(8), 81(6)). Fixed seeds; tolerances are standard errors (from theory where stated, otherwise from 200
seeded replications, as each test says). No network; no real `gh`."""

import datetime as dt
import json
import subprocess

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from scipy import stats as sps

from macrolab import fallback as fb, net, regression as rg, series as sr, synthetic as syn, tearsheet as ts
from macrolab.series import PROJECT_ROOT
import needs as nd                                  # decision 214(1): skip without what a test reads

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 11, 23, 15, 0, tzinfo=UTC)
SLOT = "2026-11-23T12:41Z"


# ---------------------------------------------------------------------------
# 81(1): run titles and the fallback rule
# ---------------------------------------------------------------------------

@nd.needs(".github/workflows/refresh.yml")
def test_workflow_names_its_runs():
    wf = (PROJECT_ROOT / ".github" / "workflows" / "refresh.yml").read_text(encoding="utf-8")
    assert "run-name: ${{ (inputs.full_history && inputs.full_history != 'none') && " \
           "format('Data refresh (full_history={0})', inputs.full_history) || 'Data refresh (normal)' }}" in wf


class Gh:
    def __init__(self, runs):
        self.runs, self.calls = runs, []

    def __call__(self, args):
        self.calls.append(args)
        out = json.dumps(self.runs) if args[:2] == ["run", "list"] else ""
        return subprocess.CompletedProcess(args, 0, out, "")


def decide(tmp_path, runs):
    gh = Gh(runs)
    ev = fb.check(NOW, environ={"COMPUTERNAME": "PRIMARY-PC", "MACROLAB_PRIMARY_MACHINE": "PRIMARY-PC"}, gh=gh, log_dir=tmp_path, log=lambda e: None)
    return ev, gh


@nd.needs(".github/workflows/refresh.yml")
@pytest.mark.parametrize("run, covered", [
    ({"createdAt": "2026-11-23T13:27:04Z", "event": "workflow_dispatch",
      "displayTitle": "Data refresh (full_history=us_macro)"}, False),            # a full-history run never covers
    ({"createdAt": "2026-11-23T13:30:00Z", "event": "workflow_dispatch", "displayTitle": "Data refresh (normal)"}, True),
    ({"createdAt": "2026-11-23T14:02:00Z", "event": "schedule", "displayTitle": "Data refresh (normal)"}, True),
    ({"createdAt": "2026-11-23T14:02:00Z", "event": "schedule", "displayTitle": "Data refresh"}, True),
    ({"createdAt": "2026-11-23T13:45:49Z", "event": "workflow_dispatch", "displayTitle": "Data refresh"}, False),
    ({"createdAt": "2026-11-23T12:00:00Z", "event": "schedule", "displayTitle": "Data refresh (normal)"}, False),
])
def test_which_runs_cover_a_slot(tmp_path, run, covered):
    ev, gh = decide(tmp_path, [run])
    assert ev["slot"] == SLOT and ev["dispatched"] is (not covered)
    assert any("displayTitle" in a for c in gh.calls for a in c)
    assert (["workflow", "run", "refresh.yml"] in gh.calls) is (not covered)


@nd.needs(".github/workflows/refresh.yml")
def test_ignored_runs_are_named_in_the_reason(tmp_path):
    ev, _ = decide(tmp_path, [{"createdAt": "2026-11-23T13:27:04Z", "event": "workflow_dispatch",
                               "displayTitle": "Data refresh (full_history=us_macro)"}])
    assert ev["dispatched"] and "1 full-history or untitled run(s) ignored" in ev["reason"]


def test_latest_zip_used_keeps_only_the_file_name(tmp_path):
    from macrolab import update as up
    meta = {"latest_zip_used": r"C:\Users\someone\AppData\Local\Temp\x\latest-yield-curve-data.zip"}
    out = up.meta_bytes(tmp_path / "m.json", meta).decode("utf-8")
    assert "AppData" not in out and '"latest_zip_used": "latest-yield-curve-data.zip"' in out
    assert net.clean_fetched_from({"latest_zip_used": "latest-yield-curve-data.zip"})["latest_zip_used"] == \
        "latest-yield-curve-data.zip"


# ---------------------------------------------------------------------------
# 81(3)-(5): synthetic series on SPY's dates, the reference fixture, the market path
# ---------------------------------------------------------------------------

@pytest.fixture
def synth_dir(tmp_path, monkeypatch):
    d = tmp_path / "synthetic"
    monkeypatch.setattr(sr, "SYNTHETIC_DIR", d)
    return d


def test_both_drivers_use_spy_trading_dates_and_store_the_market():
    spy = pd.read_csv(sr.FACTORS_DIR / "spy.csv", dtype={"date": str}).dropna(subset=["return"])
    want = list(spy["date"].iloc[-syn.DEFAULT_LENGTH:])
    for driver in ("simulated", "spy"):
        s = syn.build("high-beta", 1, driver=driver)
        assert [r["date"] for r in s["returns"]] == want
        assert s["synthetic"]["generator_version"] == 2 and len(s["synthetic"]["market"]) == syn.DEFAULT_LENGTH
    spy_s = syn.build("high-beta", 1, driver="spy")
    assert np.allclose(spy_s["synthetic"]["market"], spy["return"].iloc[-syn.DEFAULT_LENGTH:], rtol=0, atol=6e-11)


def test_reference_fixture_matches_on_this_machine():
    """81(3): values, not bytes, across machines: rtol = 1e-12, atol = 0 (as the parity fixtures)."""
    ref = json.loads(syn.REFERENCE_PATH.read_text(encoding="utf-8"))
    assert ref["generator_version"] == syn.GENERATOR_VERSION and ref["seed"] == 1 and ref["n"] == 50
    fresh = syn.reference_values()
    for a in syn.ARCHETYPES:
        np.testing.assert_allclose(fresh["values"][a], ref["values"][a], rtol=1e-12, atol=0)


def test_same_machine_byte_identity_still_holds(synth_dir):
    p, _ = syn.write("short-volatility", 4, out_dir=synth_dir)
    first = p.read_bytes()
    assert syn.write("short-volatility", 4, out_dir=synth_dir) == (p, False) and p.read_bytes() == first


def test_the_s_and_p_correlation_uses_every_row(synth_dir):
    slug = syn.write("high-beta", 1, out_dir=synth_dir)[0].stem
    data = ts.tearsheet(slug, view="daily")
    assert not any("SPY data missing" in w for w in data.get("warnings", []) + data.get("notes", []))


def test_synthetic_market_factor_recovers_the_known_beta(synth_dir):
    slug = syn.write("high-beta", 1, out_dir=synth_dir)[0].stem
    out = rg.run(slug, view="daily", window="latest", model="macro", factors=["synmkt"], dimson=False)
    b = next(c for c in out["coefficients"] if c["term"] == "synmkt")
    assert abs(b["estimate"] - 1.5) <= 4 * b["se_ols"], (b["estimate"], b["se_ols"])
    meth = next(f for f in out["methodology"]["factors"] if f["id"] == "synmkt")
    assert "stored in this synthetic series" in meth["source"]
    t = ts.tearsheet(slug)
    assert t["synthetic_factor"]["id"] == "synmkt"


def test_synthetic_market_is_never_offered_for_real_series():
    assert "synmkt" not in [f["id"] for f in rg.factor_catalog()]
    real = sr.list_slugs()[0]
    assert ts.tearsheet(real)["synthetic_factor"] is None
    with pytest.raises(rg.RegressionError, match="only for synthetic series"):
        rg.run(real, model="macro", factors=["synmkt"])


def test_page_adds_the_factor_for_synthetic_series_only():
    js = (PROJECT_ROOT / "static" / "js" / "main.js").read_text(encoding="utf-8")
    assert "current.synthetic_factor ? [...factorCatalog, current.synthetic_factor] : factorCatalog" in js


# ---------------------------------------------------------------------------
# M7-2: the panel (80(8))
# ---------------------------------------------------------------------------

def default_covs():
    return [syn.factor_cov(g["corr"], g["vols"]) for g in syn.PANELS["default"]["regimes"]]


def one_regime(T, seed, N=None):
    cfg = syn.PANELS["default"]
    return syn.panel(cfg["B"], default_covs()[:1], cfg["D"], T, seed, factor_means=cfg["factor_means"])


def test_truth_block_is_exact_and_psd():
    cfg = syn.PANELS["default"]
    p = syn.panel(cfg["B"], default_covs(), cfg["D"], 1260, 1, factor_means=cfg["factor_means"],
                  regime_starts=[0, 840])
    for seg in p["segments"]:
        t = seg["truth"]
        B, SF, D = np.array(t["B"]), np.array(t["Sigma_F"]), np.array(t["D"])
        np.testing.assert_allclose(np.array(t["Sigma"]), B @ SF @ B.T + np.diag(D), rtol=1e-12, atol=0)
        assert np.linalg.eigvalsh(np.array(t["Sigma"])).min() > 0
    assert [(s["start"], s["stop"]) for s in p["segments"]] == [(0, 840), (840, 1260)]


def cov_convergence(T=20_000, seed=11):
    p = one_regime(T, seed)
    S = np.cov(p["returns"], rowvar=False)
    Sig = np.array(p["segments"][0]["truth"]["Sigma"])
    se = np.sqrt((np.outer(np.diag(Sig), np.diag(Sig)) + Sig ** 2) / T)          # normal theory
    return S, Sig, se


def test_sample_covariance_converges_elementwise():
    S, Sig, se = cov_convergence()
    z = (S - Sig) / se
    assert np.abs(z).max() <= 4, np.abs(z).max()


def euler(Sig, w):
    sp = float(np.sqrt(w @ Sig @ w))
    return w * (Sig @ w) / sp, sp


def euler_replications(R=200, T=1260):
    """Risk contributions from the sample covariance, R seeded replications (standard error from the replications)."""
    cfg = syn.PANELS["default"]
    N = len(cfg["B"])
    w = np.full(N, 1.0 / N)
    Sig = np.array(one_regime(10, 0)["segments"][0]["truth"]["Sigma"])
    true_rc, true_sp = euler(Sig, w)
    est = np.array([euler(np.cov(one_regime(T, 1000 + i)["returns"], rowvar=False), w)[0] for i in range(R)])
    return est.mean(axis=0), true_rc, est.std(axis=0, ddof=1) / np.sqrt(R), true_sp


def test_euler_contributions_converge_to_the_truth():
    mean, true_rc, se, true_sp = euler_replications()
    assert (np.abs(mean - true_rc) <= 4 * se).all(), (mean, true_rc, se)
    rc, sp = euler(np.array(one_regime(10, 0)["segments"][0]["truth"]["Sigma"]), np.full(8, 1 / 8))
    assert abs(rc.sum() - sp) <= 1e-15 * 10 and abs(sp - true_sp) == 0                # sanity only (80(8))


def ledoit_wolf(X):
    """Ledoit and Wolf (2004), scaled-identity target, with their normalised Frobenius norm ||A||^2 = tr(AA')/N."""
    X = np.asarray(X, dtype=float)
    T, N = X.shape
    Xc = X - X.mean(axis=0)
    S = Xc.T @ Xc / T
    m = np.trace(S) / N
    I = np.eye(N)
    d2 = np.sum((S - m * I) ** 2) / N
    b2bar = sum(np.sum((np.outer(x, x) - S) ** 2) / N for x in Xc) / T ** 2
    b2 = min(b2bar, d2)
    a2 = d2 - b2
    return (b2 / d2) * m * I + (a2 / d2) * S if d2 > 0 else S


def test_ledoit_wolf_hand_worked_example():
    # rows (2,0), (-2,0), (0,1), (0,-1): S = diag(2, 0.5), m = 5/4, d^2 = 9/16, b^2 = 17/32 -> weights 17/18 and 1/18
    shrunk = ledoit_wolf([[2, 0], [-2, 0], [0, 1], [0, -1]])
    np.testing.assert_allclose(shrunk, np.diag([93 / 72, 87 / 72]), rtol=1e-14, atol=1e-15)


def shrinkage_replications(R=200, T=60, N=20, seed=7):
    """Frobenius error against the true Sigma, sample (ddof 1) and Ledoit-Wolf, over R replications."""
    rng = np.random.default_rng(seed)
    B = rng.normal(0, 0.8, (N, 3))
    SF = default_covs()[0]
    D = rng.uniform(0.003, 0.008, N) ** 2
    Sig = B @ SF @ B.T + np.diag(D)
    es, el = [], []
    for i in range(R):
        X = syn.panel(B, [SF], D, T, 5000 + i)["returns"]
        es.append(np.linalg.norm(np.cov(X, rowvar=False) - Sig))
        el.append(np.linalg.norm(ledoit_wolf(X) - Sig))
    es, el = np.array(es), np.array(el)
    diff = es - el
    return es.mean(), el.mean(), diff.mean(), diff.std(ddof=1) / np.sqrt(R)


def test_ledoit_wolf_lowers_the_error_on_short_samples():
    sample, lw, diff, se = shrinkage_replications()
    # 80(8): lower for the shrunk estimate. The scaled-identity target is far from a 3-factor covariance, so the gain is
    # modest; the paired difference is still required to exceed 2 replication standard errors.
    assert lw < sample and diff > 2 * se, (sample, lw, diff, se)


def var_check(T=100_000, seed=21, alpha=0.05):
    cfg = syn.PANELS["default"]
    p = one_regime(T, seed)
    t = p["segments"][0]["truth"]
    w = np.full(len(cfg["B"]), 1.0 / len(cfg["B"]))
    rp = p["returns"] @ w
    mu = float(np.array(t["means"]) @ w)
    sd = float(np.sqrt(w @ np.array(t["Sigma"]) @ w))
    q_true = mu + sd * sps.norm.ppf(alpha)                       # VaR as a (negative) return, Section 5's sign
    q_emp = float(np.quantile(rp, alpha))                         # linear interpolation, as Section 5
    se = np.sqrt(alpha * (1 - alpha) / T) / sps.norm.pdf(q_true, mu, sd)
    return q_emp, q_true, se


def test_parametric_var_matches_the_closed_form():
    q_emp, q_true, se = var_check()
    assert q_true < 0 and abs(q_emp - q_true) <= 4 * se, (q_emp, q_true, se)


def regime_correlations(seed=31):
    cfg = syn.PANELS["default"]
    p = syn.panel(cfg["B"], default_covs(), cfg["D"], 1260, seed, factor_means=cfg["factor_means"],
                  regime_starts=[0, 840])
    out = []
    for seg in p["segments"]:
        X = p["returns"][seg["start"]:seg["stop"]]
        n = len(X)
        Sig = np.array(seg["truth"]["Sigma"])
        sd = np.sqrt(np.diag(Sig))
        rho = Sig / np.outer(sd, sd)
        r = np.corrcoef(X, rowvar=False)
        iu = np.triu_indices(len(sd), 1)
        z = (np.arctanh(r[iu]) - np.arctanh(rho[iu])) * np.sqrt(n - 3)   # Fisher z, standard error 1/sqrt(n-3)
        out.append((seg["start"], n, float(np.mean(rho[iu])), float(np.mean(r[iu])), float(np.abs(z).max())))
    return out


def test_regime_correlations_match_each_segment():
    for start, n, rho_mean, r_mean, zmax in regime_correlations():
        assert zmax <= 4, (start, zmax)
    (_, _, calm, _, _), (_, _, stress, _, _) = regime_correlations()
    assert stress > calm                                           # the stress regime pulls correlations together


def test_export_fields_and_reproducibility(tmp_path):
    p1, ch1 = syn.write_panel("default", 3, out_dir=tmp_path)
    p2, ch2 = syn.write_panel("default", 3, out_dir=tmp_path)
    assert ch1 and not ch2 and p1 == p2 and p1.name == "default-3.json"
    j = json.loads(p1.read_text(encoding="utf-8"))
    for k in ("name", "seed", "generator_version", "panel_version", "provenance", "note", "assets", "factors",
              "parameters", "dates", "regimes", "truth", "returns", "factor_paths"):
        assert k in j, k
    assert j["provenance"] == "synthetic" and len(j["dates"]) == len(j["returns"]) == len(j["factor_paths"]) == 1260
    assert len(j["returns"][0]) == 8 and len(j["factor_paths"][0]) == 3 and len(j["truth"]) == 2
    assert j["regimes"][1]["start"] == 840 and j["regimes"][1]["first_date"] == j["dates"][840]
    assert syn.panel_bytes(syn.build_panel("default", 4)) != p1.read_bytes()


@pytest.mark.parametrize("kw, msg", [
    ({"D": [-1e-6] + [1e-5] * 7}, "non-negative"),
    ({"covs": [np.array([[1.0, 2.0, 0], [2.0, 1.0, 0], [0, 0, 1.0]])]}, "positive semi-definite"),
    ({"covs": [np.eye(2)]}, "K x K"),
    ({"starts": [5]}, "regime starts"),
])
def test_invalid_inputs_are_refused(kw, msg):
    cfg = syn.PANELS["default"]
    with pytest.raises(syn.SyntheticError, match=msg):
        syn.panel(cfg["B"], kw.get("covs", default_covs()[:1]), kw.get("D", cfg["D"]), 100, 1,
                  regime_starts=kw.get("starts"))
    with pytest.raises(syn.SyntheticError, match="unit diagonal"):
        syn.factor_cov([[1.0, 0.2], [0.2, 0.9]], [0.01, 0.02])
