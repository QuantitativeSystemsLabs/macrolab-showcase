"""Decision 159: AQR's lag named once on the data line; the FX sleeve's sentence in both Methodology texts. Text only."""

import datetime as dt
import json

from macrolab import cta_trend as ct, lab1_refresh as l1, regression as rg
from macrolab.series import PROJECT_ROOT

NOW = dt.datetime(2026, 11, 30, 23, tzinfo=dt.timezone.utc)
FX = ("FX holds two currency futures (6E, 6B) against AQR's twelve pairs; its correlation with AQR's currency sleeve is +0.59 "
      "over 2001-10 to 2026-05 (commodities +0.60) and +0.45 over the last 60 months (2021-06 to 2026-05), the weakest of the "
      "four sleeves there")


def env(tmp_path, last="2026-10-31"):
    sd, fd = tmp_path / "series", tmp_path / "factors"
    sd.mkdir(), fd.mkdir()
    (sd / "bh-macro-usd.json").write_text(json.dumps({"returns": [{"date": last, "r": 0.0}]}), encoding="utf-8")
    return sd, fd


def test_aqr_behind_reads_once_with_k(tmp_path):
    sd, fd = env(tmp_path)
    s = l1.data_status("bh-macro-usd", NOW, sd, fd, aqr=True, aqr_last="2026-05")
    assert "; AQR TSMOM 2026-05 (published with a lag; 5 months behind the fund)" in s["text"]
    assert s["text"].count("AQR TSMOM") == 1 and "behind: AQR" not in s["text"]
    assert s["state"] == "behind" and s["aqr_lag_months"] == 5
    one = l1.data_status("bh-macro-usd", NOW, sd, fd, aqr=True, aqr_last="2026-09")
    assert "(published with a lag; 1 month behind the fund)" in one["text"]


def test_other_lagging_inputs_keep_the_behind_list(tmp_path):
    sd, fd = env(tmp_path)                                # no factor files: every factor input is missing, so behind
    s = l1.data_status("bh-macro-usd", NOW, sd, fd, aqr=True, aqr_last="2026-05")
    assert "; behind: " in s["text"] and any(b["name"] == "SPY" for b in s["behind"])
    assert not any("AQR" in b["name"] for b in s["behind"])


def test_aqr_current_has_no_lag_text(tmp_path):
    sd, fd = env(tmp_path)
    s = l1.data_status("bh-macro-usd", NOW, sd, fd, aqr=True, aqr_last="2026-10")
    assert "; AQR TSMOM 2026-10" in s["text"] and "published with a lag" not in s["text"]
    assert s["aqr_lag_months"] is None


def test_the_fx_sentence_in_both_methodology_texts():
    assert ct.FX_NOTE == FX
    src = (PROJECT_ROOT / "macrolab" / "cta_trend.py").read_text(encoding="utf-8")
    assert '"notes": [STYLISED, HEADLINE_NOTE, NOT_AQR, FX_NOTE, SAMPLE_NOTE, ANN_NOTE]' in src   # the CTA trend card
    assert rg._cta_fx_note() == FX                                                              # Lab 1's Trend entry
    reg = (PROJECT_ROOT / "macrolab" / "regression.py").read_text(encoding="utf-8")
    assert "+ _cta_fx_note() + " in reg
