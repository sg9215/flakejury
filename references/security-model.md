# Security model

flakejury parses CI artifacts that an attacker can influence (a
malicious PR can plant a test id, a failure message, even a crafted
XML file). The design rule: **everything that came out of a test run is
untrusted data, and the engine treats it as such in code, not by
convention.**

## Threat model

| Attacker input | Vector | Mitigation |
|---|---|---|
| Crafted JUnit XML (DOCTYPE, entities, anywhere in the file) | XXE, billion laughs | DOCTYPE/ENTITY rejected by a **full-buffer** scan before parsing (a DOCTYPE hidden behind megabytes of comments is still caught); recursion errors caught |
| Huge files / lines / record counts | resource exhaustion | 20 MB per file, 20k chars per line, 20k records per file, 250k records per analysis, 500 files, 50k tests, 5k runs; message caps at 8000 chars, excerpts at 160/600 |
| Lone-surrogate strings (JSON `\ud800` tricks) | UnicodeEncodeError crash mid-write, partial reports | rejected at the TestRecord constructor - every input path is covered at once; CLI also catches unencodable content as an input error (exit 2, nothing written) |
| Symlinked inputs | following links outside the evidence dir | symlinked files and directories rejected |
| Instruction-shaped failure messages | prompt injection into the agent reading the report | verdicts derive from outcomes only; messages are quoted as data in four-tilde fences; reports carry an untrusted-content notice |
| Tilde runs in failure text (`~~~~~`) | closing/ forging fenced blocks in the report | all runs of 3+ tildes collapse to two before fencing - the fence can never be closed or forged from inside |
| Markdown/hostile test ids | report injection, table breaking, code-fence escape, HTML/script injection | pipes escaped, backticks stripped, newlines flattened, `<`/`>` HTML-escaped, ANSI removed; JSON via strict serialisation |
| Path-shaped test ids | path traversal via ticket filenames or markers | slugs restricted to `[A-Za-z0-9_]`, filenames to `[A-Za-z0-9._-]`, hash fallback for anything else (regression-tested with hostile ids) |
| Same-slug flaky tests | silent ticket overwrite | ticket filenames de-duplicated (`-2`, `-3` suffixes) and `tickets_written` always reflects the files on disk |
| Same-basename runs across formats | silently merging distinct runs into one | run-id uniqueness enforced across ALL input kinds, with a clear error listing both files |
| Command injection via tickets or flakefile | an agent executing a "suggestion" | commands are printed with `shlex.quote` (tickets AND flakefile deselects), never executed; SKILL.md forbids running them; flakejury imports no subprocess/eval/exec at all (enforced by selfcheck source scan) |
| Duplicate or fabricated records | double-counting failures to fake a verdict | duplicate (run, test) pairs rejected at classification; run id collisions rejected at input |
| Empty matrices behind the CI gate | vacuously "stable" gate on a typo'd glob | `--ci` refuses to pass when no test evidence was found (exit 2) |
| Missing credentials | secret leakage through reports | zero network code; secret-shaped strings scanned for in source on every push; nothing is transmitted anywhere |

## Guarantees

1. **Offline**: no socket, http, urllib or requests imports anywhere in
   the package (CI-enforced source scan).
2. **No execution**: no subprocess, eval, exec, os.system or
   `shell=True` anywhere (CI-enforced). <!-- foundry:ignore -->
3. **Deterministic**: no clock, no randomness; identical inputs yield
   byte-identical reports (golden-tested).
4. **Fail loudly, never silently**: unparseable evidence is an error
   (exit 2), never a dropped line; a test that never ran is never
   counted as passed.
5. **Least privilege**: the CLI only reads the inputs it is given and
   writes only into `--out`. It does not modify inputs, does not
   touch the repository, does not run anything.

## Verification in CI

Every push runs: the 148-test suite (including the adversarial
families and the independent-review regression suite: surrogate
rejection, tilde-run fence escapes, full-buffer XXE, cross-format run-id
collisions, ticket dedupe, deselect quoting, empty-matrix gate refusal,
skip-heavy floors), the 11-invariant selfcheck (Wilson reference values,
verdict-table exhaustive sweep, XXE guard, size caps, sanitisation,
source hygiene, planted-matrix verdict proof), and the demo's
planted-verdict assertions - a detector whose own detection is not
regression-tested can silently stop detecting.

## Residual risks (documented, accepted)

- A sufficiently creative legitimate-looking failure message remains
  readable by the human reading the report; flakejury mitigates with
  quoting and notices, but reports exist to be read.
- Log parsing accepts any non-space token as a test id before
  sanitisation; hostile tokens are neutralised at every use site
  (cells, filenames, markers, JSON), not at ingestion - ingestion
  preserves evidence.
- The 20 MB per-file cap bounds work per file and the 250k record cap
  bounds the whole analysis; a pathological but valid input near the
  cap still costs CPU once. It is an availability-of-the-tool concern,
  not an integrity concern.

Report vulnerabilities via the SECURITY.md policy.
