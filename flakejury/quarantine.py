"""flakejury.quarantine - marker plans and ticket drafts.

Quarantine is a *human decision*. flakejury never edits test files, never
runs pytest, never touches git. It drafts:

- flakejury-flakefile.json - a machine-readable quarantine plan: the
  suggested pytest marker, per-test deselect commands and the evidence
  each entry rests on.
- one ticket draft per FLAKY test - evidence block, reproduction loop,
  quarantine options and an explicit un-quarantine criterion (the
  runs-to-trust number).

Test ids are untrusted input everywhere in this module: marker names and
ticket filenames are derived through strict sanitisation, and anything
that cannot be safely slugified falls back to a content hash.
"""
import hashlib
import re

from . import __version__
from .engine import TestVerdict, VERDICT_FLAKY, DEFAULT_MIN_RUNS

SHARED_MARKER = "flakejury_quarantine"

# Characters allowed inside a pytest marker slug. Everything else maps
# to "_" - no exceptions, no clever unicode handling.
_SLUG_SAFE = re.compile(r"[^A-Za-z0-9_]+")
_MAX_MARKER = 60
_MAX_TICKETS = 50

_FORBIDDEN_FILENAME = re.compile(r"[^A-Za-z0-9._-]+")


def slug_for_test_id(test_id):
    """Derive a safe marker slug from an untrusted test id."""
    base = test_id.split("::")[-1].split("/")[-1]
    slug = _SLUG_SAFE.sub("_", base).strip("_")
    if not slug:
        slug = hashlib.sha1(test_id.encode("utf-8")).hexdigest()[:10]
    if len(slug) > _MAX_MARKER:
        slug = slug[:_MAX_MARKER]
    return slug[:_MAX_MARKER] or "test"


def marker_for(tv, used):
    """Marker name for one flaky test, de-duplicated against `used`."""
    candidate = "%s_%s" % ("flaky", slug_for_test_id(tv.test_id).lower())
    if not candidate[5:].strip("_"):
        candidate = "flaky_%s" % hashlib.sha1(
            tv.test_id.encode("utf-8")).hexdigest()[:10]
    marker = candidate
    i = 2
    while marker in used:
        marker = "%s_%d" % (candidate, i)
        i += 1
    used.add(marker)
    return marker


def ticket_filename(tv, used=None):
    """Safe ticket filename for an untrusted test id.

    Pass a `used` set to guarantee uniqueness: same-slug tests get
    -2, -3 ... suffixes instead of silently overwriting each other.
    """
    base = _FORBIDDEN_FILENAME.sub("_", slug_for_test_id(tv.test_id)).lower()
    base = base.strip("._")[:60]
    if not base or base.startswith("."):
        base = "test_%s" % hashlib.sha1(tv.test_id.encode("utf-8")).hexdigest()[:10]
    name = "ticket-%s.md" % base
    if used is None:
        return name
    stem = "ticket-%s" % base
    i = 2
    while name in used:
        name = "%s-%d.md" % (stem, i)
        i += 1
    used.add(name)
    return name


def build_flakefile(verdicts, thresholds):
    """Assemble the machine-readable quarantine plan (JSON-ready dict)."""
    flaky = [tv for tv in verdicts.values() if tv.verdict == VERDICT_FLAKY]
    used = set()
    entries = []
    for tv in flaky:
        entries.append({
            "test_id": tv.test_id,
            "marker": marker_for(tv, used),
            "evidence": {
                "runs_observed": tv.n_total,
                "executions": tv.n_exec,
                "passed": tv.passed,
                "fails": tv.fails,
                "skipped": tv.skipped,
                "flake_rate": tv.rate,
                "ci95": [tv.ci_lo, tv.ci_hi] if tv.ci_lo is not None else None,
                "last_outcome": tv.last_outcome,
                "failure_signatures": [s for (s, _c, _e) in tv.signatures],
            },
            "unquarantine_runs_to_trust_95": tv.runs_to_trust_95,
        })
    deselects = ["pytest --deselect %s" % _shell_quote(tv.test_id)
                 for tv in flaky]
    return {
        "schema": "flakejury.flakefile/1",
        "generated_by": "flakejury %s" % __version__,
        "thresholds": dict(thresholds),
        "disclaimer": (
            "Draft plan only. A human must review and apply quarantine "
            "changes; flakejury never edits tests by itself."),
        "shared_marker": SHARED_MARKER,
        "deselect_all": 'pytest -m "not %s"' % SHARED_MARKER,
        "flaky_tests": entries,
        "deselect_each": deselects,
    }


def render_ticket(tv, thresholds):
    """Render one quarantine ticket draft as deterministic markdown."""
    from .report import fence_untrusted, md_cell
    lines = []
    lines.append("# Quarantine ticket draft: %s" % md_cell(tv.test_id))
    lines.append("")
    lines.append("*Drafted by flakejury %s. A human must decide; the "
                 "numbers below are the whole evidence case.*" % __version__)
    lines.append("")
    lines.append("## Verdict")
    lines.append("")
    lines.append("**%s** - %d/%d runs failed (flake rate %.3f, Wilson 95%% "
                 "CI [%.3f, %.3f])."
                 % (tv.verdict, tv.fails, tv.n_exec, tv.rate, tv.ci_lo, tv.ci_hi))
    if tv.runs_to_trust_95 is None:
        lines.append("")
        lines.append("*Runs-to-trust: not computable - the observed flake "
                     "rate is too high; rerunning cannot restore trust, "
                     "rewrite the test or quarantine long-term.*")
    else:
        lines.append("")
        lines.append("*Un-quarantine criterion: %d consecutive clean runs "
                     "(95%% confidence against the observed rate).*"
                     % tv.runs_to_trust_95)
    lines.append("")
    lines.append("## Evidence")
    lines.append("")
    lines.append("| runs observed | executed | passed | failed | skipped | "
                 "pass streak | fail streak | last |")
    lines.append("|---|---|---|---|---|---|---|---|")
    lines.append("| %d | %d | %d | %d | %d | %d | %d | %s |"
                 % (tv.n_total, tv.n_exec, tv.passed, tv.fails, tv.skipped,
                    tv.pass_streak, tv.fail_streak,
                    md_cell(str(tv.last_outcome))))
    if tv.starved is True:
        lines.append("")
        lines.append("*Starvation candidate: most failing runs ran at or "
                     "above the configured duration threshold. Consider a "
                     "time-budget fix before quarantining.*")
    if tv.position_clue:
        lines.append("")
        lines.append("*Position clue (UNVERIFIED): mean position when "
                     "failing %s vs passing %s.*"
                     % (tv.position_clue["mean_fail_position"],
                        tv.position_clue["mean_pass_position"]))
    if tv.predecessor_clue:
        lines.append("")
        lines.append("*Predecessor clue (UNVERIFIED): fails mostly when "
                     "running right after %s.*"
                     % md_cell(tv.predecessor_clue["after"]))
    if tv.signatures:
        lines.append("")
        lines.append("## Failure signatures")
        lines.append("")
        lines.append("| signature | count | first excerpt (untrusted text) |")
        lines.append("|---|---|---|")
        for sig, count, excerpt in tv.signatures:
            lines.append("| %s | %d | %s |" % (sig, count, md_cell(excerpt)))
    lines.append("")
    lines.append("## Reproduce (run before touching code)")
    lines.append("")
    lines.append("~~~~ bash")
    lines.append("for i in $(seq 1 %d); do"
                 % (tv.n_exec * 2 if tv.n_exec else 10))
    lines.append("    pytest %s -q || true" % _shell_quote(tv.test_id))
    lines.append("done")
    lines.append("~~~~")
    lines.append("")
    lines.append("## Quarantine options (pick one, human decides)")
    lines.append("")
    lines.append("1. Mark and deselect: add `@pytest.mark.%s` and run "
                 "`pytest -m \"not %s\"`."
                 % (SHARED_MARKER, SHARED_MARKER))
    lines.append("2. Deselect only this test: `pytest --deselect %s`."
                 % _shell_quote(tv.test_id))
    lines.append("3. Skip on the suite level only if the reproduction "
                 "loop above confirms nondeterminism.")
    lines.append("")
    lines.append("*Nothing above has been executed or applied by flakejury.*")
    return "\n".join(lines) + "\n"


def _shell_quote(value):
    """Quote an untrusted test id for display in a suggested command.

    The commands in tickets are printed suggestions - never executed.
    Quoting keeps the *rendered* text from looking like injection, and
    we only allow a conservative charset through unquoted.
    """
    import shlex
    return shlex.quote(value)
