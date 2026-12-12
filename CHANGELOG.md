# Changelog

All notable changes to this project are documented here. The format is
based on Keep a Changelog and the project adheres to semantic
versioning.

## [1.0.0] - 2026-12-12

### Added

- Verdict engine: STABLE / FLAKY / FAILING / SKIPPED / HUNG JURY with
  an explicit, exhaustively-tested decision table; the evidence floor
  counts executions (skipped runs are not evidence).
- Statistics: Wilson 95% confidence intervals on flake rates, longest
  pass/fail streaks, last outcome, runs-to-trust un-quarantine
  criteria (geometric bound with Laplace smoothing, capped).
- Clues: starvation detection (`--starve-ms`), position and
  predecessor order-dependence clues (both labelled UNVERIFIED, only
  when run orderings actually varied).
- Failure-signature clustering: volatile noise (numbers, timestamps,
  hex, paths, quoted strings, ANSI) normalised away; sha1-based
  signature ids with capped excerpts.
- Inputs: XXE-guarded JUnit XML (one file per run, full-buffer
  DOCTYPE/ENTITY scan), strict JSONL streams (surrogate-free),
  pytest -v log parsing with banner-section skipping; mixed formats
  in one directory with cross-format run-id uniqueness; per-file
  sha256 evidence inventory; per-file and cumulative record caps.
- Quarantine drafts: `flakejury-flakefile.json` (shared marker +
  shell-quoted deselect commands + evidence) and one human-decides
  ticket per flaky test with sanitised, collision-proof ids throughout.
- Reports: deterministic markdown + JSON verdict reports (no
  timestamps, golden-tested), full escaping of untrusted content.
- CLI: `analyze` (with `--min-runs`, `--starve-ms`, `--max-files`,
  `--max-tickets`, `--no-flakefile`, `--ci` gate), `demo` (planted
  6-run matrix with designed ground truth), `doctor`, `selfcheck`
  (11 invariants incl. source hygiene and planted-verdict proof).
- Security: prompt-injection regression suite (5 payload families),
  lone-surrogate rejection, tilde-run fence-escape regression, HTML
  escaping in markdown cells, traversal/XXE/entity-bomb/symlink/
  oversize/duplicate adversarial tests, cross-format run-id collision
  and ticket-collision regressions, empty-matrix gate refusal,
  no-network/no-exec source scans in selfcheck and CI.
- CI: Python 3.10/3.11/3.12 matrix, full test suite, selfcheck,
  planted-matrix detection proof, `--ci` gate demo.

### Security

- No runtime dependencies; standard library only.
