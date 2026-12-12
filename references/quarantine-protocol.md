# Quarantine protocol

Quarantine is a **human decision**. flakejury drafts, a human
disposes. This document is the contract.

## What flakejury produces

- `flakejury-flakefile.json` - the machine-readable plan: one shared
  marker (`flakejury_quarantine`), per-test deselect commands, and the
  evidence each entry rests on (counts, rate, CI, last outcome,
  failure signatures, un-quarantine criterion).
- `tickets/ticket-<slug>.md` - one human-decides ticket per FLAKY
  test: evidence table, streaks, signatures, a reproduction loop,
  three quarantine options and an explicit un-quarantine criterion.

## What flakejury never does

- Never edits a test file, `conftest.py`, `pytest.ini` or any CI
  config.
- Never runs pytest, git or any shell command. Every command in a
  ticket is a *printed suggestion*, correctly quoted for display.
- Never pushes, comments or opens issues.
- Never applies a marker silently: the shared marker only works after
  a human adds it to the tests.

## The decision tree for a human

1. **Read the verdict and its CI, not just the rate.** 0.333 with n=6
   means [0.097, 0.700] - the honest range. Decide under uncertainty.
2. **Check the clues.** `starved?` -> look at time budgets and runner
   load first. `after <test>` / position clue (UNVERIFIED) -> run the
   controlled experiment (two tests alone, both orders, N runs)
   before claiming shared-state contamination.
3. **Run the reproduction loop** in the ticket before touching code.
   Nondeterminism you cannot reproduce is usually environment noise.
4. **Prefer fixing.** Quarantine is the fallback, not the default -
   every quarantined test is a test that stopped guarding behaviour.
5. **If quarantining**, pick one option:
   - shared marker: `@pytest.mark.flakejury_quarantine` + run the
     suite with `pytest -m "not flakejury_quarantine"` (register the
     marker in `pytest.ini` to avoid warnings);
   - single deselect: `pytest --deselect <test id>`;
   - explicit `pytest.mark.skip` with a reason linking the ticket -
     the most honest option, it shows in every run.
6. **Track the ticket.** Quarantine without a ticket is deletion with
   extra steps.
7. **Un-quarantine by criterion, not vibe**: the ticket's
   runs-to-trust number is the count of *consecutive* clean runs
   (at 95% confidence against the observed rate) required before
   removing the marker. Count them in CI; do not estimate them.
8. **FAILING tests are never quarantined** - they failed every
   observed run; that is a bug or a broken environment. Hiding it
   would be the worst outcome of all.

## Id sanitisation (why the plan is safe to paste)

Test ids are untrusted input. Marker slugs keep only `[A-Za-z0-9_]`
(everything else collapses to `_`, unicode and path-shaped ids fall
back to a sha1-derived slug); ticket filenames additionally restrict
to `[A-Za-z0-9._-]` and cannot start with a dot or contain traversal
sequences. Two flaky tests that slug to the same name get distinct
ticket filenames (`-2`, `-3` suffixes) - evidence is never silently
overwritten. Commands are quoted with `shlex.quote` for display,
in tickets and in the flakefile alike. These guarantees are
regression-tested with hostile ids
(`../../etc/passwd`, unicode, ANSI, 500-char ids). <!-- foundry:ignore -->
