"""flakejury.engine - verdicts and statistics over rerun matrices.

Everything here is closed-form and deterministic: no randomness, no clock,
no network. Given the same records you always get the same verdicts, byte
for byte, which is what the golden tests rely on.

Core vocabulary
---------------
- A *run* is one execution of a test suite (one JUnit XML file, one JSONL
  stream, one pytest -v log).
- A *record* is one test's outcome inside one run.
- Outcomes: passed, failed, error, timeout, skipped. The fail *class* is
  {failed, error, timeout}; skipped means "not executed" and never counts
  towards flake rate.
- Verdicts (per test, across all runs where it was observed):
  STABLE, FLAKY, FAILING, SKIPPED, HUNG JURY - see verdict_table().

Runs are ordered lexicographically by run id. Name your inputs so that
this sort matches chronology (run-01.xml, run-02.xml, ...).
"""
import hashlib
import math
import re

from .errors import InputError
from . import (
    VERDICT_STABLE,
    VERDICT_FLAKY,
    VERDICT_FAILING,
    VERDICT_SKIPPED,
    VERDICT_HUNG_JURY,
)

# z for a two-sided 95% normal interval.
Z_95 = 1.959963984540054

PASSED = "passed"
FAILED = "failed"
ERROR = "error"
TIMEOUT = "timeout"
SKIPPED = "skipped"

FAIL_CLASS = frozenset({FAILED, ERROR, TIMEOUT})
EXECUTED = frozenset({PASSED, FAILED, ERROR, TIMEOUT})
ALL_OUTCOMES = frozenset({PASSED, FAILED, ERROR, TIMEOUT, SKIPPED})

# Hard sanity bounds so a hostile matrix cannot make the engine loop
# forever or blow up memory (thousands of distinct tests are plenty).
MAX_TESTS = 50000
MAX_RUNS = 5000
MAX_MIN_RUNS = 10000
MAX_RUNS_TO_TRUST = 500
MAX_SIGNATURES_PER_TEST = 50
MAX_TEST_ID_LEN = 512

DEFAULT_MIN_RUNS = 5

# Failure-signature normalisation patterns (order matters).
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_ISO_RE = re.compile(r"\d{4}-\d{2}-\d{2}[T ][0-9:.+Zz-]+")
_HEX_RE = re.compile(r"0[xX][0-9a-fA-F]{2,}")
_FLOAT_RE = re.compile(r"\d+\.\d+")
_QUOTED_RE = re.compile(r"'[^']*'|\"[^\"]*\"")
_PATHISH_RE = re.compile(r"(?:[A-Za-z]:)?(?:/|\\)(?:[\w.\-]+(?:/|\\))+")
_NUM_RE = re.compile(r"\d+")
_WS_RE = re.compile(r"\s+")


class TestRecord(object):
    """One test's outcome in one run. A dumb, validated value object."""

    # not a pytest test class, despite the name
    __test__ = False

    __slots__ = ("run_id", "test_id", "outcome", "duration_ms", "message",
                 "position")

    @staticmethod
    def _no_surrogates(value, what, test_id):
        # Lone surrogates parse fine out of JSON but cannot be encoded
        # back to UTF-8; rejecting them here protects every input path
        # (JSONL, JUnit XML, logs) at once.
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            raise InputError(
                "%s for test %s contains unpaired surrogates (not "
                "encodable as UTF-8)" % (what, test_id))

    def __init__(self, run_id, test_id, outcome, duration_ms=None,
                 message=None, position=None):
        if not run_id or not isinstance(run_id, str):
            raise InputError("record with missing or non-string run id")
        if not test_id or not isinstance(test_id, str):
            raise InputError("record with missing or non-string test id")
        if len(test_id) > MAX_TEST_ID_LEN:
            raise InputError("test id longer than %d characters" % MAX_TEST_ID_LEN)
        if outcome not in ALL_OUTCOMES:
            raise InputError(
                "unknown outcome %r for test %s (allowed: %s)"
                % (outcome, test_id, ", ".join(sorted(ALL_OUTCOMES))))
        if duration_ms is not None:
            if isinstance(duration_ms, bool) or not isinstance(duration_ms, (int, float)):
                raise InputError("duration_ms must be a number for test %s" % test_id)
            duration_ms = float(duration_ms)
            if duration_ms < 0 or math.isnan(duration_ms) or math.isinf(duration_ms):
                raise InputError("duration_ms must be finite and >= 0 for test %s" % test_id)
        if message is not None:
            if not isinstance(message, str):
                raise InputError("message must be a string or null for test %s" % test_id)
            if len(message) > 8000:
                message = message[:8000]
        if position is not None:
            if isinstance(position, bool) or not isinstance(position, int) or position < 0:
                raise InputError("position must be a non-negative integer")
        self._no_surrogates(run_id, "run id", test_id)
        self._no_surrogates(test_id, "test id", test_id)
        if message is not None:
            self._no_surrogates(message, "failure message", test_id)
        self.run_id = run_id
        self.test_id = test_id
        self.outcome = outcome
        self.duration_ms = duration_ms
        self.message = message
        self.position = position


def wilson_ci(failures, n, z=Z_95):
    """Wilson score interval for a binomial proportion.

    Returns (lo, hi) rounded to 6 decimals. Used instead of the naive
    p +/- z*sqrt(p(1-p)/n) because flake samples are small: with n=5 and
    1 failure the naive interval is [-0.09, 0.49] while Wilson gives a
    bounded [0.0179, 0.4901] - never negative, honest about uncertainty.
    """
    if n <= 0:
        raise InputError("wilson_ci needs n >= 1")
    if failures < 0 or failures > n:
        raise InputError("failures must be within [0, n]")
    p = failures / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = (p + z2 / (2 * n)) / denom
    spread = z * math.sqrt(p * (1.0 - p) / n + z2 / (4 * n * n)) / denom
    lo = max(0.0, center - spread)
    hi = min(1.0, center + spread)
    return round(lo, 6), round(hi, 6)


def runs_to_trust(fail_rate, n_exec, target=0.95):
    """Consecutive clean runs needed before believing a test is stable.

    Model: assume the test still flakes with historical rate p_hat (never
    zero, thanks to smoothing). P(k consecutive passes) = (1 - p_hat)^k;
    solve for P <= 1 - target. Returns None ("rerunning cannot restore
    trust - rewrite the test or quarantine long-term") when p_hat >= 0.99.
    Capped at MAX_RUNS_TO_TRUST, floored at 1 when defined.
    """
    if not 0.0 < target < 1.0:
        raise InputError("target confidence must be in (0, 1)")
    if n_exec <= 0:
        raise InputError("runs_to_trust needs n_exec >= 1")
    # Laplace-style smoothing: a test that has never failed yet is not
    # assumed perfect, only as good as one failure in n_exec + 1 runs.
    p_hat = max(fail_rate, 1.0 / (n_exec + 1))
    if p_hat >= 0.99:
        return None
    k = math.ceil(math.log(1.0 - target) / math.log(1.0 - p_hat))
    return max(1, min(k, MAX_RUNS_TO_TRUST))


def longest_streaks(outcomes):
    """Longest pass and fail-class streaks plus the last outcome.

    outcomes: outcome strings in run order. Skipped entries are ignored:
    absence of evidence is not evidence of a streak either way.
    """
    best_pass = 0
    best_fail = 0
    cur_pass = 0
    cur_fail = 0
    last = None
    for out in outcomes:
        if out == PASSED:
            cur_pass += 1
            cur_fail = 0
            if cur_pass > best_pass:
                best_pass = cur_pass
            last = PASSED
        elif out in FAIL_CLASS:
            cur_fail += 1
            cur_pass = 0
            if cur_fail > best_fail:
                best_fail = cur_fail
            last = out
    return {"pass_streak": best_pass, "fail_streak": best_fail, "last_outcome": last}


def verdict_table(n_total, n_exec, passed, fails, min_runs=DEFAULT_MIN_RUNS):
    """The verdict function, pure and total over its inputs.

    n_total: runs where the test was observed at all (incl. skipped)
    n_exec:  runs where it actually executed (passed + fail class)

    Decision order (documented in references/verdict-policy.md):
    1. n_exec == 0 and n_total <  min_runs -> HUNG JURY
    2. n_exec == 0                        -> SKIPPED
    3. n_exec   <  min_runs                -> HUNG JURY (skips are not
       executions: 4 skips + 1 pass is one execution of evidence, not
       five - absence is not evidence)
    4. passed  == 0                        -> FAILING
    5. fails   == 0                        -> STABLE
    6. otherwise                           -> FLAKY
    """
    if not isinstance(min_runs, int) or not 1 <= min_runs <= MAX_MIN_RUNS:
        raise InputError("min_runs must be an integer in [1, %d]" % MAX_MIN_RUNS)
    if n_total < 1:
        raise InputError("verdict_table needs n_total >= 1")
    if n_exec < 0 or passed < 0 or fails < 0 or passed + fails != n_exec:
        raise InputError("inconsistent counts for verdict_table")
    if n_exec == 0:
        return VERDICT_HUNG_JURY if n_total < min_runs else VERDICT_SKIPPED
    if n_exec < min_runs:
        return VERDICT_HUNG_JURY
    if passed == 0:
        return VERDICT_FAILING
    if fails == 0:
        return VERDICT_STABLE
    return VERDICT_FLAKY


def normalize_signature(message):
    """Collapse volatile details so repeated failure modes share a key.

    Deterministic and locale-free: ANSI colour codes, ISO timestamps,
    hex blobs, floats, numbers, quoted strings and long paths are each
    normalised to a stable placeholder, then whitespace is squeezed.
    The output is used only to build a signature id - it is never shown
    to users as-is.
    """
    if not message:
        return ""
    text = _ANSI_RE.sub(" ", message)
    for ch in ("\r", "\n", "\t"):
        text = text.replace(ch, " ")
    text = _ISO_RE.sub("#", text)
    text = _HEX_RE.sub("0x#", text)
    text = _FLOAT_RE.sub("#.#", text)
    text = _QUOTED_RE.sub("'S'", text)
    text = _PATHISH_RE.sub("PATH", text)
    text = _NUM_RE.sub("#", text)
    text = _WS_RE.sub(" ", text)
    return text.strip()[:400]


def signature_id(message):
    """Stable signature id for a failure message ('sig-<10 hex>')."""
    return "sig-" + hashlib.sha1(normalize_signature(message).encode("utf-8")).hexdigest()[:10]


class TestVerdict(object):
    """Everything the jury concluded about one test."""

    __slots__ = ("test_id", "verdict", "n_total", "n_exec", "passed", "fails",
                 "skipped", "rate", "ci_lo", "ci_hi", "pass_streak",
                 "fail_streak", "last_outcome", "runs_to_trust_95", "starved",
                 "position_clue", "predecessor_clue", "signatures",
                 "first_run", "last_run")

    def as_dict(self):
        return {
            "test_id": self.test_id,
            "verdict": self.verdict,
            "n_total": self.n_total,
            "n_exec": self.n_exec,
            "passed": self.passed,
            "fails": self.fails,
            "skipped": self.skipped,
            "rate": self.rate,
            "ci95": [self.ci_lo, self.ci_hi] if self.ci_lo is not None else None,
            "pass_streak": self.pass_streak,
            "fail_streak": self.fail_streak,
            "last_outcome": self.last_outcome,
            "runs_to_trust_95": self.runs_to_trust_95,
            "starved": self.starved,
            "position_clue": self.position_clue,
            "predecessor_clue": self.predecessor_clue,
            "signatures": [
                {"sig": s, "count": c, "excerpt": e} for (s, c, e) in self.signatures
            ],
            "first_run": self.first_run,
            "last_run": self.last_run,
        }


def _mean(values):
    return sum(values) / len(values)


def _order_clues(records, layouts, verdict):
    """Order-dependence clues for one FLAKY test.

    Both clues are labelled UNVERIFIED everywhere they are rendered: a
    matrix that never shuffles its test order cannot separate position
    effects from anything else, and in that case we stay silent.
    """
    position_clue = None
    predecessor_clue = None
    if verdict != VERDICT_FLAKY:
        return None, None
    # Did the run orderings actually differ across runs?
    distinct_orders = set()
    for run_id in sorted(layouts):
        layout = layouts.get(run_id) or []
        if layout:
            distinct_orders.add(tuple(layout))
    if len(distinct_orders) < 2:
        return None, None

    fail_pos = [r.position for r in records
                if r.outcome in FAIL_CLASS and r.position is not None]
    pass_pos = [r.position for r in records
                if r.outcome == PASSED and r.position is not None]
    if len(fail_pos) >= 3 and len(pass_pos) >= 3:
        bias = _mean(fail_pos) - _mean(pass_pos)
        if abs(bias) >= 2.0:
            position_clue = {
                "mean_fail_position": round(_mean(fail_pos), 2),
                "mean_pass_position": round(_mean(pass_pos), 2),
                "bias": round(bias, 2),
                "note": "UNVERIFIED: position alone cannot prove order dependence",
            }

    fail_preds = []
    pass_preds = []
    for r in records:
        if r.position is None or r.position == 0:
            continue
        layout = layouts.get(r.run_id) or []
        if r.position - 1 >= len(layout):
            continue
        pred = layout[r.position - 1]
        if pred is None or pred == r.test_id:
            continue
        (fail_preds if r.outcome in FAIL_CLASS else pass_preds).append(pred)
    if len(fail_preds) >= 3 and len(pass_preds) >= 3:
        fail_counts = {}
        for p in fail_preds:
            fail_counts[p] = fail_counts.get(p, 0) + 1
        best = max(fail_counts, key=lambda p: fail_counts[p])
        share_fail = fail_counts[best] / len(fail_preds)
        share_pass = pass_preds.count(best) / len(pass_preds)
        if share_fail >= 0.6 and share_pass <= 0.2:
            predecessor_clue = {
                "after": best,
                "failing_share": round(share_fail, 3),
                "passing_share": round(share_pass, 3),
                "note": "UNVERIFIED: correlation across runs is a lead, not a proof",
            }
    return position_clue, predecessor_clue


def classify(records, min_runs=DEFAULT_MIN_RUNS, starve_ms=0):
    """Group records by test and return {test_id: TestVerdict}.

    records: flat list of TestRecord from any parser.
    min_runs: executions of evidence needed for a real verdict (below
      it: HUNG JURY; skipped runs are not executions).
    starve_ms: if > 0 and durations are known, tag tests whose failures
      are dominated by runs at or above this duration ("starved").
    Run layouts (test id order per run) are derived internally from
    record positions for the order-dependence clues.
    """
    if not isinstance(starve_ms, int) or starve_ms < 0:
        raise InputError("starve_ms must be a non-negative integer")
    by_test = {}
    seen = set()
    for r in records:
        if not isinstance(r, TestRecord):
            raise InputError("classify expects TestRecord objects")
        key = (r.run_id, r.test_id)
        if key in seen:
            raise InputError(
                "duplicate record for test %s in run %s; a test may appear "
                "at most once per run" % (r.test_id, r.run_id))
        seen.add(key)
        by_test.setdefault(r.test_id, []).append(r)
    if len(by_test) > MAX_TESTS:
        raise InputError("more than %d distinct tests in matrix" % MAX_TESTS)
    run_ids = set(r.run_id for r in records)
    if len(run_ids) > MAX_RUNS:
        raise InputError("more than %d distinct runs in matrix" % MAX_RUNS)

    # Run layouts for order-dependence clues (only runs with position data).
    layouts = {}
    for r in records:
        if r.position is not None:
            layouts.setdefault(r.run_id, {}).setdefault(r.position, r.test_id)
    layouts = {run: [slots[pos] for pos in sorted(slots)]
               for run, slots in layouts.items()}

    verdicts = {}
    for test_id in sorted(by_test):
        recs = sorted(by_test[test_id], key=lambda r: r.run_id)
        passed = sum(1 for r in recs if r.outcome == PASSED)
        skipped = sum(1 for r in recs if r.outcome == SKIPPED)
        fails = sum(1 for r in recs if r.outcome in FAIL_CLASS)
        n_exec = passed + fails
        n_total = len(recs)
        verdict = verdict_table(n_total, n_exec, passed, fails, min_runs=min_runs)

        rate = round(fails / n_exec, 6) if n_exec else 0.0
        ci_lo = ci_hi = None
        if n_exec:
            ci_lo, ci_hi = wilson_ci(fails, n_exec)

        streaks = longest_streaks([r.outcome for r in recs])

        rtt95 = None
        if verdict == VERDICT_FLAKY:
            rtt95 = runs_to_trust(rate, n_exec)

        starved = None
        if starve_ms > 0 and fails:
            fail_durs = [r.duration_ms for r in recs
                         if r.outcome in FAIL_CLASS and r.duration_ms is not None]
            if fail_durs:
                over = sum(1 for d in fail_durs if d >= starve_ms)
                starved = (over / len(fail_durs)) >= 0.5

        sig_counts = {}
        sig_excerpt = {}
        for r in recs:
            if r.outcome in FAIL_CLASS and r.message:
                sig = signature_id(r.message)
                sig_counts[sig] = sig_counts.get(sig, 0) + 1
                sig_excerpt.setdefault(sig, r.message.strip()[:160])
        signatures = sorted(
            ((s, c, sig_excerpt[s]) for s, c in sig_counts.items()),
            key=lambda item: (-item[1], item[0]))[:MAX_SIGNATURES_PER_TEST]

        position_clue, predecessor_clue = _order_clues(recs, layouts, verdict)

        tv = TestVerdict()
        tv.test_id = test_id
        tv.verdict = verdict
        tv.n_total = n_total
        tv.n_exec = n_exec
        tv.passed = passed
        tv.fails = fails
        tv.skipped = skipped
        tv.rate = rate
        tv.ci_lo = ci_lo
        tv.ci_hi = ci_hi
        tv.pass_streak = streaks["pass_streak"]
        tv.fail_streak = streaks["fail_streak"]
        tv.last_outcome = streaks["last_outcome"]
        tv.runs_to_trust_95 = rtt95
        tv.starved = starved
        tv.position_clue = position_clue
        tv.predecessor_clue = predecessor_clue
        tv.signatures = signatures
        tv.first_run = recs[0].run_id
        tv.last_run = recs[-1].run_id
        verdicts[test_id] = tv
    return verdicts


def suite_summary(verdicts, run_count):
    """Suite-level metrics. Deterministic ordering everywhere."""
    counts = {
        VERDICT_STABLE: 0,
        VERDICT_FLAKY: 0,
        VERDICT_FAILING: 0,
        VERDICT_SKIPPED: 0,
        VERDICT_HUNG_JURY: 0,
    }
    for tv in verdicts.values():
        counts[tv.verdict] += 1
    flaky = sorted(
        (tv for tv in verdicts.values() if tv.verdict == VERDICT_FLAKY),
        key=lambda tv: (-(tv.ci_lo if tv.ci_lo is not None else 0.0), -tv.n_exec, tv.test_id))
    total = len(verdicts)
    return {
        "run_count": run_count,
        "test_count": total,
        "counts": counts,
        "flake_density": round(counts[VERDICT_FLAKY] / total, 6) if total else 0.0,
        "starved_flaky": sum(1 for tv in flaky if tv.starved),
        "clue_count": sum(
            1 for tv in flaky
            if tv.position_clue or tv.predecessor_clue),
        "flaky_order": [tv.test_id for tv in flaky],
    }
