# Quarantine ticket draft: payments::test_retry_backoff

*Drafted by flakejury 1.0.0. A human must decide; the numbers below are the whole evidence case.*

## Verdict

**FLAKY** - 2/6 runs failed (flake rate 0.333, Wilson 95% CI [0.097, 0.700]).

*Un-quarantine criterion: 8 consecutive clean runs (95% confidence against the observed rate).*

## Evidence

| runs observed | executed | passed | failed | skipped | pass streak | fail streak | last |
|---|---|---|---|---|---|---|---|
| 6 | 6 | 4 | 2 | 0 | 2 | 1 | passed |

## Failure signatures

| signature | count | first excerpt (untrusted text) |
|---|---|---|
| sig-f778f011ee | 2 | GatewayError: upstream returned 503 for /v2/payments (attempt 2 of 3) |

## Reproduce (run before touching code)

~~~~ bash
for i in $(seq 1 12); do
    pytest payments::test_retry_backoff -q || true
done
~~~~

## Quarantine options (pick one, human decides)

1. Mark and deselect: add `@pytest.mark.flakejury_quarantine` and run `pytest -m "not flakejury_quarantine"`.
2. Deselect only this test: `pytest --deselect payments::test_retry_backoff`.
3. Skip on the suite level only if the reproduction loop above confirms nondeterminism.

*Nothing above has been executed or applied by flakejury.*
