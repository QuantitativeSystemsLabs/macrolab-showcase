# Trimmed raw answers (decision 73 C2, 2026-11-22)

Used by `tests/test_macro_ea.py::test_store_into_an_empty_data_folder` through `MACROLAB_RAW_DIR`, so the
store-from-raw commands (`fetch-ea-macro --store-only`, `fetch-uk-macro --store-only`) are tested on every machine.
Built once from data already on disk; nothing was downloaded.

- `eurostat_raw/`: the trimmed Eurostat fixtures in `tests/fixtures/eurostat/` under the names the store expects
  (`prc_hicp_minr`, `namq_10_gdp`, `une_rt_m`, `ei_lm_m_vtg` from `*_trim.json`; `prc_hicp_fpd` from
  `fpd_2026_trim.json`; `ei_na_q_vtg` from `na_q_vtg_trim.json`); the per-country vintage files
  `ei_lm_m_vtgfix_<G>.json` and `ei_lm_m_vtg_<G>.json` are the EA trims relabelled to each geo (the tests' `with_geo`).
- `ons_raw/`: for each of the 7 ONS series (D7G7, DKO8, D7NN `mm23`; MGSX `lms`; IHYQ `pn2`, `qna`, `pgdp`), the
  current CSV and the two newest previous versions from the primary machine's ONS cache, each cut to its header rows plus the
  data rows of its last five years, and a previous-versions page holding only those two versions' rows (copied from
  the cached page). Older versions are absent and recorded as "not downloaded" by the store, as designed.

ONS content: Office for National Statistics, licensed under the Open Government Licence v.3.0. Eurostat content:
Eurostat (see each dataset's DOI in the stored metas).
