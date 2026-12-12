# Examples

A designed, deterministic mini-CI used by the demo, the selfcheck and
CI itself. Every verdict in `matrix-junit` is planted on purpose:

| test | planted behaviour | designed verdict |
|---|---|---|
| checkout::test_full_flow | 6/6 passed | STABLE |
| payments::test_retry_backoff | 2/6 failed, same gateway 503 signature | FLAKY |
| search::test_fuzzy_match | 4/6 failed, all failures slow (>= 5s) | FLAKY + starved? |
| legacy::test_import_legacy | 6/6 failed | FAILING (not flaky) |
| auth::test_new_login_flow | only 4 runs observed | HUNG JURY |
| windows::test_registry_keys | skipped in all runs | SKIPPED |
| reports::test_export_pdf | fails only right after legacy::test_import_legacy | FLAKY + predecessor clue |
| i18n::test_unicode_名前レポート | 6/6 passed | STABLE (unicode ids are data) |

If the engine ever reports anything else for these fixtures, that is
a regression: `demo` and `selfcheck` fail loudly.

Files:

- `matrix-junit/` - six JUnit XML runs (the planted matrix above)
- `demo-matrix.jsonl` - a 3-run JSONL stream (JSONL format demo; all
  tests stay HUNG JURY at the default 5-run floor)
- `demo-run.log` - one pytest -v run with banners and short summary
  (log format demo)
- `make-examples.py` - regenerates all of the above deterministically
- `sample-report.md`, `sample-verdicts.json`, `sample-flakefile.json`,
  `tickets/` - the outputs of running the demo analysis, committed so
  you can see a full report without running anything

Rebuild the fixtures:

```
python3 examples/make-examples.py
python3 scripts/flakejury.py demo --out demo-output
```
