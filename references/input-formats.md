# Input formats

flakejury eats three formats; mix them freely in one directory. Every
parser is strict: unparseable evidence is rejected with a clear error,
never silently dropped (a dropped failure would flip verdicts).

## 1. JUnit XML (one file = one run)

`pytest --junitxml=runs/run-01.xml` and every CI that exports JUnit.

- **Run id** = file basename without extension (`run-01.xml` ->
  `run-01`). Run ids must be unique across the whole analysis **and
  across all formats**: a `run-01.xml` plus a `run-01.log` is two
  physically distinct runs mapping to one logical id - a hard error
  listing both files.
- **Test id** = `classname::name` when `classname` exists, else
  `name`. Unicode is preserved.
- **Outcomes**: `<failure>` -> failed; `<error>` -> error; `<skipped>`
  -> skipped; `type` containing "timeout" -> timeout. No result child
  -> passed. `<rerun>` children (pytest-rerunfailures) are ignored.
- **Duration**: the `time` attribute (seconds) -> `duration_ms`.
  Optional everywhere; starvation clues need it.
- **Position**: document order of `<testcase>` elements (also under
  nested `<testsuites>`), powering the order-dependence clues.
- **Guards**: DOCTYPE/ENTITY rejected before parsing (XXE guard);
  20 MB per file; symlinks rejected; recursion errors caught;
  non-numeric `time` rejected.

## 2. JSONL (one line = one record, any run)

For tooling that streams results.

```json
{"run": 1, "test": "pkg::test_a", "outcome": "passed", "duration_ms": 42}
{"run": 1, "test": "pkg::test_b", "outcome": "failed", "duration_ms": 310, "message": "AssertionError: pool.size 4 != 3"}
```

- **Run id** = `<file-basename>:<run value>`; `run` may be a string or
  number (normalised to string). The file prefix keeps ids unique
  across files - which also means two JSONL files with the same
  basename collide and are rejected.
- `outcome` must be one of `passed`, `failed`, `error`, `timeout`,
  `skipped` - anything else is a hard error.
- `duration_ms` (number) and `message` (string) optional; extra keys
  ignored.
- No position data -> order-dependence clues stay silent for JSONL
  evidence (documented limitation).
- Malformed JSON, wrong types, over-long lines: hard errors with the
  line number.

## 3. pytest -v log (one file = one run)

```
pytest -v --tb=no -q 2>&1 | tee runs/run-01.log
```

Recognised result lines (progress like `[ 25%]` is stripped):

```
tests/test_api.py::test_health PASSED
tests/test_db.py::test_pool FAILED
tests/test_db.py::test_migrate ERROR
tests/test_smoke.py::test_windows SKIPPED
test_plain_id FAILED
```

- `XFAIL`/`XPASS` lines are skipped: expected-failure churn is not
  flake evidence.
- Headers, banners and separators are skipped; **banner sections**
  (FAILURES, ERRORS, warnings, slowest durations) are skipped
  wholesale - tracebacks are not evidence.
- The short-summary recap (`FAILED tests/... - AssertionError`) is
  skipped as a duplicate of the verbose lines above it.
- A line that looks like a test result but carries no verdict token is
  a hard error: guessing would fabricate evidence. Use `--tb=no` to
  keep logs parseable.
- A test may appear at most once per run (duplicated records across
  any format are rejected at classification time).

## Directories, caps and run ids

- `analyze <dir>` walks recursively (never following directory
  symlinks), picking `.xml` (JUnit), `.jsonl`, `.log`/`.txt` (logs).
  Nothing else is read.
- Caps: 500 input files (`--max-files`), 20 MB per file, 20 000 chars
  per line, 20 000 records per file, 250 000 records per analysis,
  50 000 distinct tests, 5 000 distinct runs.
- **Runs are ordered lexicographically by run id** for streak and
  last-outcome analysis. Name files `run-01.xml`, `run-02.xml`, ...
  so the sort matches chronology. The report's Evidence inputs table
  lists every file with a 12-hex sha256 prefix so the matrix behind a
  report is always reconstructible.
- Reports are byte-deterministic: no timestamps anywhere - the same
  matrix always produces the same report.
