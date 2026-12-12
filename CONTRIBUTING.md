# Contributing

Thanks for considering a contribution.

## Ground rules

1. **Verdict semantics are policy, not code.** Changes to the verdict
   table, thresholds or statistics must update
   `references/verdict-policy.md` in the same commit, with the
   reasoning.
2. **Never weaken a guard to make a test pass.** If an adversarial
   test fails, fix the code or change the policy explicitly - never
   the test alone.
3. **Stay offline and dependency-free.** Runtime code uses the
   standard library only. New imports of socket/urllib/http/subprocess
   will be rejected by review, by selfcheck and by CI.
4. **Everything from a test run is untrusted data.** New output paths
   must escape it; new input paths must cap it.

## Development setup

```
git clone https://github.com/sg9215/flakejury.git
cd flakejury
pip install -r requirements-dev.txt <!-- foundry:ignore -->
python -m pytest tests/ -q
python3 scripts/flakejury.py selfcheck
```

## Before opening a PR

- `python -m pytest tests/ -q` passes (add tests for new behaviour;
  regressions need a regression test).
- `python3 scripts/flakejury.py selfcheck` passes all 11 invariants.
- `python3 scripts/flakejury.py demo --out demo-output` reproduces the
  planted verdicts - if your change moves a number the demo asserts
  on, justify it against the policy doc.
- No timestamps, randomness or network in any emitted artifact:
  reports must stay byte-deterministic.
- Update CHANGELOG.md and, if behaviour changed, the relevant
  references/ document.

## Commit style

Conventional commits (`feat:`, `fix:`, `test:`, `docs:`, `ci:`),
present tense, one logical change per commit.

## Code of conduct

Be precise and kind. Evidence over opinions - bring the matrix.
