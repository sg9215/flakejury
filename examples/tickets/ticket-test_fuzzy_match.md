# Quarantine ticket draft: search::test_fuzzy_match

*Drafted by flakejury 1.0.0. A human must decide; the numbers below are the whole evidence case.*

## Verdict

**FLAKY** - 4/6 runs failed (flake rate 0.667, Wilson 95% CI [0.300, 0.903]).

*Un-quarantine criterion: 3 consecutive clean runs (95% confidence against the observed rate).*

## Evidence

| runs observed | executed | passed | failed | skipped | pass streak | fail streak | last |
|---|---|---|---|---|---|---|---|
| 6 | 6 | 2 | 4 | 0 | 2 | 3 | timeout |

*Starvation candidate: most failing runs ran at or above the configured duration threshold. Consider a time-budget fix before quarantining.*

## Failure signatures

| signature | count | first excerpt (untrusted text) |
|---|---|---|
| sig-52b2c9746b | 4 | TimeoutError: fuzzy search exceeded 8500ms budget |

## Reproduce (run before touching code)

~~~~ bash
for i in $(seq 1 12); do
    pytest search::test_fuzzy_match -q || true
done
~~~~

## Quarantine options (pick one, human decides)

1. Mark and deselect: add `@pytest.mark.flakejury_quarantine` and run `pytest -m "not flakejury_quarantine"`.
2. Deselect only this test: `pytest --deselect search::test_fuzzy_match`.
3. Skip on the suite level only if the reproduction loop above confirms nondeterminism.

*Nothing above has been executed or applied by flakejury.*
