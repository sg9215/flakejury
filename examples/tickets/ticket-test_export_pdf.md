# Quarantine ticket draft: reports::test_export_pdf

*Drafted by flakejury 1.0.0. A human must decide; the numbers below are the whole evidence case.*

## Verdict

**FLAKY** - 3/6 runs failed (flake rate 0.500, Wilson 95% CI [0.188, 0.812]).

*Un-quarantine criterion: 5 consecutive clean runs (95% confidence against the observed rate).*

## Evidence

| runs observed | executed | passed | failed | skipped | pass streak | fail streak | last |
|---|---|---|---|---|---|---|---|
| 6 | 6 | 3 | 3 | 0 | 1 | 1 | failed |

*Predecessor clue (UNVERIFIED): fails mostly when running right after legacy::test_import_legacy.*

## Failure signatures

| signature | count | first excerpt (untrusted text) |
|---|---|---|
| sig-ee219da4f4 | 3 | PDFExportError: gs process returned 139 for report-4f2a.pdf |

## Reproduce (run before touching code)

~~~~ bash
for i in $(seq 1 12); do
    pytest reports::test_export_pdf -q || true
done
~~~~

## Quarantine options (pick one, human decides)

1. Mark and deselect: add `@pytest.mark.flakejury_quarantine` and run `pytest -m "not flakejury_quarantine"`.
2. Deselect only this test: `pytest --deselect reports::test_export_pdf`.
3. Skip on the suite level only if the reproduction loop above confirms nondeterminism.

*Nothing above has been executed or applied by flakejury.*
