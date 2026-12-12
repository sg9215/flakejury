# Verdict policy

How flakejury turns a rerun matrix into a verdict, and why the
thresholds are what they are.

## Definitions

- **Run**: one execution of a test suite (one input file for JUnit XML
  and logs; one `run` value per line for JSONL).
- **Record**: one test's outcome in one run.
- **Outcomes**: `passed`, `failed`, `error`, `timeout`, `skipped`.
  The **fail class** is {failed, error, timeout}: for flakiness they
  are equivalent - the test did not pass.
- **n_total**: runs where the test was observed at all (including
  skipped). **n_exec**: runs where it executed (passed + fail class).
  Absence from a run is not evidence and counts as neither.

## The verdict table

Decision order matters; the first matching row wins:

| # | condition | verdict |
|---|---|---|
| 1 | n_exec == 0 and n_total < min_runs | HUNG JURY |
| 2 | n_exec == 0 | SKIPPED |
| 3 | n_exec < min_runs | HUNG JURY |
| 4 | passed == 0 | FAILING |
| 5 | fails == 0 | STABLE |
| 6 | otherwise | FLAKY |

Rationale, row by row:

1. **HUNG JURY (evidence floor, default `--min-runs 5`).** The floor
   counts **executions**, not observations: skipped runs are absence of
   evidence, so a test that passed 1 run and was skipped in 5 others is
   still an undecided test (below the floor), not a stable one. Below
   the floor no verdict is issued because small-n evidence flips
   verdicts: a test that passed 4 of 4 runs has a Wilson upper bound
   near 0.5 - "it never failed" and "it failed almost half the time"
   are both consistent with the data. The jury refuses to guess; the
   report says "rerun the suite".
2. **SKIPPED.** Never executed means no evidence about flakiness.
   Skips are excluded from every rate.
3. **HUNG JURY (executions floor).** Seen enough times but executed
   too few times - same refusal as row 1, for the same reason.
4. **FAILING.** Failed every time it ran: that is a real defect or a
   broken environment, not nondeterminism. Quarantining it would hide
   a bug - the report explicitly warns against it.
5. **STABLE.** Passed every time it executed (at least min_runs
   times). Still an inference, not a proof: the Wilson interval in
   `verdicts.json` shows how wide the remaining ignorance is.
6. **FLAKY.** Both passed and failed on the same code - the definition
   of flakiness. Nothing between rows 1-5 matched.

## Flake rate and the Wilson interval

`rate = fails / n_exec`, reported with a Wilson score 95% interval:

- The naive `p +/- z*sqrt(p(1-p)/n)` goes negative for small n and is
  misleadingly narrow for p near 0 or 1. Wilson stays in [0, 1] and is
  honest about small samples: with n=6 and 2 failures the report shows
  0.333 [0.097, 0.700] - "anywhere between 1-in-10 and 7-in-10".
- The flaky list is ordered by the interval's **lower bound**
  (descending): a test whose worst-case flake rate is high sorts
  first. Ties break by executions, then test id (deterministic).

## Streaks

Longest consecutive pass and fail streaks across runs (ordered by
run id), plus the last outcome. A test with a long pass streak whose
last run failed is a different debugging conversation from one that
alternates run-to-run.

## Runs to trust (the un-quarantine criterion)

After a fix, how many consecutive clean runs restore confidence?
Model the test as still flaking with its observed historical rate
`p_hat` (never 0: a test that has never failed yet is smoothed to one
failure in `n_exec + 1` runs). Then P(k clean runs) = (1 - p_hat)^k,
and the criterion solves (1 - p_hat)^k <= 0.05:

| observed rate | clean runs needed (95%) |
|---|---|
| 0.667 | 3 |
| 0.500 | 5 |
| 0.333 | 8 |
| 1/(n+1) smoothing, n=10 | 32 |
| >= 0.99 | none - rewrite the test |

Capped at 500 ("rerunning cannot restore trust").

## Starvation, position and predecessor clues

Clues never change a verdict; they annotate FLAKY tests.

- **starved?** (`--starve-ms`): at least half the failing runs with
  known durations ran at or above the threshold. Suggests a
  time-budget or runner problem before blaming the test.
- **Position clue**: mean in-run position when failing vs passing
  differs by >= 2 positions, both sides n >= 3, and run orderings
  actually varied across runs. Requires >= 2 distinct orderings; a
  suite that always runs in the same order cannot separate position
  from anything else, and the engine stays silent.
- **Predecessor clue**: one test precedes the flaky one in >= 60% of
  failing runs and <= 20% of passing runs (both sides n >= 3, order
  variation required). The classic shared-state contamination lead.

Both order clues are labelled UNVERIFIED everywhere they render:
correlation across a rerun matrix is a lead for a controlled
experiment, not a proof of causation.

## Failure signatures

Failure messages are normalised (ANSI codes, ISO timestamps, hex
blobs, floats, numbers, quoted strings and path-like tokens collapsed
to placeholders, whitespace squeezed) and hashed to `sig-<10 hex>`.
Tests grouped per test id, ordered by count, capped at 50 per test.
Signatures power the "same failure mode or several?" question and are
how the report quotes evidence without trusting it.

## Suite metrics

`flake density = FLAKY / all tests` (HUNG JURY included in the
denominator: a test the jury could not judge is still a liability).
Counts per verdict, starved-flaky count, clue count, run count.
