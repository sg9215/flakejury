# flakejury

**The statistical jury for flaky tests.** A rerun matrix goes in;
evidence-backed verdicts come out - fully offline, zero dependencies.

```
Runs analysed: 6 | tests: 8
FLAKY 3 | FAILING 1 | STABLE 2 | HUNG JURY 1 | SKIPPED 1

test                          flake rate  95% CI        n  tags
search::test_fuzzy_match      0.667      [0.300, 0.903] 6  starved?
reports::test_export_pdf      0.500      [0.188, 0.812] 6  after legacy::test_import_legacy
payments::test_retry_backoff  0.333      [0.097, 0.700] 6  -
```

## The problem

A flaky test passes and fails on identical code. Microsoft Research
found that about 13% of test failures in their CI systems were flaky
[[1]](#sources), and every flaky failure costs a developer a context
switch, an investigation and a rerun - or worse, teaches the team to
ignore red builds. The 2026 commercial answer (BuildPulse, Trunk,
Datadog Test Visibility, Mergify, Qualflare, Harness [[2]](#sources))
is hosted test-intelligence platforms: pipe your CI results to their
backend and they rank flakiness for you.

That leaves a gap. Teams that keep CI local (on-prem, regulated, or
simply private), and AI agents auditing a repository offline, have had
no way to turn raw rerun evidence into defensible verdicts and
quarantine drafts without shipping data anywhere. flakejury fills it:
a statistics engine, not a SaaS.

## What makes it different

- **Offline by construction.** No network, no accounts, no telemetry.
  Python 3.8+ standard library only (CI runs 3.10-3.12). Your CI data
  never leaves the machine.
- **Verdicts, not vibes.** Five verdicts with an explicit policy:
  FLAKY, FAILING (a real bug - quarantining it would hide a defect),
  STABLE, SKIPPED, and HUNG JURY for "not enough evidence yet".
- **Honest small-sample statistics.** Flake rates carry a Wilson 95%
  confidence interval - with n=6 runs, 0.333 means [0.097, 0.700], and
  the report says so instead of pretending certainty.
- **Un-quarantine criteria.** Given the observed rate, the ticket
  states how many consecutive clean runs restore 95% trust. No more
  "seems fine now, unskip it".
- **Clues before blame.** `starved?` (failures cluster above a
  duration threshold), predecessor and position clues for order
  dependence - all labelled UNVERIFIED, because correlation across a
  rerun matrix is a lead, not a proof.
- **Failure signatures.** Volatile noise (numbers, timestamps, paths,
  hex blobs) is normalised away so "expected 200 got 503" and
  "expected 200 got 504" cluster as one failure mode.
- **Human decides.** flakejury drafts markers, deselect commands and
  per-test tickets; it never edits a test, never runs pytest, never
  pushes. Quarantine is a pull request you review.
- **Hostile-input hardening.** Test ids and failure messages are
  untrusted data: XXE-guarded XML parsing, ANSI/markdown/quote
  escaping in every report, prompt-injection payloads end up quoted as
  evidence, never obeyed.

## Install

```
git clone https://github.com/sg9215/flakejury.git
cd flakejury
python3 scripts/flakejury.py doctor
python3 scripts/flakejury.py selfcheck
```

No pip install, no dependencies (pytest only for the test suite: <!-- foundry:ignore -->
`pip install -r requirements-dev.txt`). <!-- foundry:ignore -->

## Usage

Assemble a rerun matrix - the same suite run N times on the same code:

```
for i in $(seq -w 1 8); do
  pytest --junitxml=runs/run-$i.xml -q
done

python3 scripts/flakejury.py analyze runs/ --starve-ms 5000
```

Also accepts JSONL streams (`{"run": 1, "test": "pkg::test_a",
"outcome": "failed", "duration_ms": 310}`) and `pytest -v` logs (one
run per file; `--tb=no` keeps them lean). Formats can be mixed in one
directory. Outputs land in `output/`:

- `verdicts.md` - the human report (tables, clues, signatures)
- `verdicts.json` - machine-readable verdicts, full detail
- `flakejury-flakefile.json` - quarantine plan draft (markers,
  deselect commands, evidence)
- `tickets/ticket-*.md` - one human-decides ticket per flaky test

CI gate: `python3 scripts/flakejury.py analyze runs/ --ci` exits 1 if
any FLAKY or FAILING test is found.

Try the planted demo (`examples/` contains a designed 6-run matrix
where every verdict is known):

```
python3 scripts/flakejury.py demo --out demo-output
```

## Architecture

```
flakejury/
  engine.py       verdicts, Wilson CI, streaks, runs-to-trust,
                  signature clustering, order/starvation clues
  junit.py        XXE-guarded JUnit XML parsing (one file = one run)
  jsonl.py        JSONL streams + pytest -v log parsing
  quarantine.py   marker plans, deselect commands, ticket drafts
  report.py       deterministic markdown + JSON report writers
  selfcheck.py    11 engine invariants incl. planted-verdict proof
  cli.py          analyze / demo / doctor / selfcheck
```

Everything is closed-form and deterministic - no randomness, no clock,
no network - so identical inputs produce byte-identical reports
(golden-tested). Runs are ordered lexicographically by run id, so name
input files `run-01.xml`, `run-02.xml`, ... to match chronology.

Design documents live in `references/`: [verdict policy]
(references/verdict-policy.md), [input formats](references/input-formats.md),
[quarantine protocol](references/quarantine-protocol.md) and the
[security model](references/security-model.md).

## Security model

- Threat: CI artifacts are attacker-influenceable. Test ids, failure
  messages and even XML structure are untrusted data.
- XML: DOCTYPE/ENTITY declarations are rejected before parsing (XXE,
  billion-laughs); recursion errors are caught; 20 MB per file.
- Reports escape everything hostile: pipes, backticks, newlines,
  angle brackets and ANSI codes in markdown cells; failure excerpts
  fenced with four tildes (runs of 3+ tildes inside content are
  collapsed so the fence can never be closed from inside); JSON via
  strict serialisation.
- Verdicts derive from outcomes only - injection payloads are quoted
  as evidence and cannot alter statistics (regression-tested with
  five payload families).
- Quarantine artifacts sanitise ids into safe marker slugs and
  filenames; commands are quoted, printed for humans, never executed.
- No secrets, no network calls, no subprocesses - enforced by
  selfcheck source scans on every push.

See [SECURITY.md](SECURITY.md) for the disclosure policy.

## Testing

```
python -m pytest tests/ -q        # 148 tests (unit, CLI, adversarial,
                                  # independent-review regressions)
python3 scripts/flakejury.py selfcheck  # 11 engine invariants
python3 scripts/flakejury.py demo --out demo-output  # planted matrix
```

The adversarial suite covers prompt injection in failure messages,
instruction-shaped test ids, XXE and entity bombs (including DOCTYPEs
hidden behind megabytes of comments), lone-surrogate strings, tilde
fence-escape payloads, path traversal via test ids, symlinked inputs,
oversized files and lines, duplicate records, cross-format run-id
collisions, ticket-filename collisions, NaN durations, and determinism
of every emitted artifact. CI runs the suite on Python 3.10/3.11/3.12
and additionally proves the detector detects: the planted matrix must
reproduce its designed verdicts exactly.

## Known limitations

- A rerun matrix shows correlation, not causation: order-dependence
  clues are labelled UNVERIFIED by design.
- The jury is only as good as the matrix: a test flaking once in a
  thousand runs can look STABLE on six runs. The Wilson interval is
  the honest width of that ignorance - read it. Skipped runs are not
  executions and never count towards the evidence floor.
- Runs are ordered by lexicographic run id; chronological metadata in
  JUnit files is not used for ordering.
- pytest -v logs need one file per run; parallel (`pytest-xdist`) node
  prefixes are not specially handled (they become part of the id).
- Skipped runs are excluded from flake rates; a test skipped in all
  observed runs is SKIPPED, and absence of a test from a run is not
  evidence of anything.

## Sources

1. Atlassian Engineering, "Taming Test Flakiness" - cites Microsoft
   Research finding ~13% of test failures flaky:
   https://www.atlassian.com/blog/how-we-build/taming-test-flakiness-how-we-built-a-scalable-tool-to-detect-and-manage-flaky-tests
2. flaky-test tooling landscape and comparisons (BuildPulse, Trunk,
   Datadog, Mergify, Qualflare, Harness), 2026:
   https://buildpulse.io/compare/best-flaky-test-tools ,
   https://mergify.com/compare/flaky-test-tools ,
   https://www.harness.io/blog/flaky-test-tooling-landscape-2026

## License

MIT - see [LICENSE](LICENSE).
