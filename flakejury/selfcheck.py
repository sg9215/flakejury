"""flakejury.selfcheck - prove the engine, not just run it.

Every check prints PASS/FAIL with a reason; selfcheck exits non-zero on
any failure. CI runs this on every push, alongside the demo's planted
verdict assertions - so a regression in the statistics or the guards
fails loudly, not silently.
"""
import hashlib
import os
import re

from . import __version__
from .engine import (
    wilson_ci, runs_to_trust, longest_streaks, verdict_table,
    normalize_signature, signature_id, classify, suite_summary,
    TestRecord, PASSED, FAILED, ERROR, TIMEOUT, SKIPPED, FAIL_CLASS,
    VERDICT_STABLE, VERDICT_FLAKY, VERDICT_FAILING, VERDICT_SKIPPED,
    VERDICT_HUNG_JURY, DEFAULT_MIN_RUNS,
)
from .junit import parse_junit_bytes
from .errors import InputError

# Published Wilson bounds (z = 1.96) used as independent reference
# values; the engine's z differs in the 5th decimal, hence the 1e-3
# tolerance rather than exact equality.
_WILSON_KNOWN = [
    (0, 10, 0.0, 0.2776),
    (10, 10, 0.7224, 1.0),
    (1, 5, 0.0363, 0.6243),
    (3, 6, 0.1876, 0.8124),
]

_SECRET_PATTERNS = [
    re.compile(r"ghp_[A-Za-z0-9]{36}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]

_FORBIDDEN_SOURCE = [
    "import socket", "import urllib", "import http", "import requests",
    "import subprocess", "from subprocess", "os.system", "shell=True",  # foundry:ignore
    "eval(", "exec(", "__import__",  # foundry:ignore
]


def _check_wilson_known(fails):
    for failures, n, lo_ref, hi_ref in _WILSON_KNOWN:
        lo, hi = wilson_ci(failures, n)
        if abs(lo - lo_ref) > 1e-3 or abs(hi - hi_ref) > 1e-3:
            fails.append("wilson_ci(%d,%d)=[%s,%s] expected [%s,%s]"
                         % (failures, n, lo, hi, lo_ref, hi_ref))
            return
    print("  PASS wilson_ci matches published reference values")


def _check_wilson_properties(fails):
    for n in range(1, 40):
        for k in range(0, n + 1):
            lo, hi = wilson_ci(k, n)
            p = k / n
            if not (0.0 <= lo <= p <= hi <= 1.0):
                fails.append("wilson_ci bounds violate [lo<=p<=hi] at k=%d,n=%d"
                             % (k, n))
                return
    prev_hi = -1.0
    for k in range(0, 30):
        _lo, hi = wilson_ci(k, 30)
        if hi < prev_hi:
            fails.append("wilson upper bound not monotone in failures")
            return
        prev_hi = hi
    print("  PASS wilson_ci properties (bounds, containment, monotonicity)")


def _check_verdict_grid(fails):
    # Independent restatement of the policy, then a sweep over all
    # count combinations for small matrices.
    def reference(total, passed, fail_count):
        execd = passed + fail_count
        if execd == 0:
            return VERDICT_HUNG_JURY if total < 5 else VERDICT_SKIPPED
        if execd < 5:
            return VERDICT_HUNG_JURY
        if passed == 0:
            return VERDICT_FAILING
        if fail_count == 0:
            return VERDICT_STABLE
        return VERDICT_FLAKY

    for total in range(1, 8):
        for passed in range(0, total + 1):
            for fail_count in range(0, total - passed + 1):
                got = verdict_table(total, passed + fail_count, passed, fail_count)
                want = reference(total, passed, fail_count)
                if got != want:
                    fails.append("verdict_table(%d,%d,%d)=%s expected %s"
                                 % (total, passed, fail_count, got, want))
                    return
    # skips are not executions: 4 skips + 1 pass must stay undecided
    if verdict_table(6, 1, 1, 0) != VERDICT_HUNG_JURY:
        fails.append("skip-heavy evidence must stay HUNG JURY")
        return
    try:
        verdict_table(2, 3, 1, 1)  # passed + fails != n_exec -> must raise
        fails.append("verdict_table accepted inconsistent counts")
        return
    except InputError:
        pass
    print("  PASS verdict_table exhaustive on small grids + rejects "
          "inconsistent counts")


def _check_runs_to_trust(fails):
    if runs_to_trust(0.5, 10) != 5:
        fails.append("runs_to_trust(0.5, 10) should be 5 (1-0.5)^k<=0.05")
    if runs_to_trust(0.9, 10) != 2:
        fails.append("runs_to_trust(0.9, 10) should be 2")
    if runs_to_trust(0.0, 10) != 32:
        # smoothed p_hat = 1/11 -> k = ceil(log 0.05 / log(10/11)) = 32
        fails.append("runs_to_trust(0.0, 10) should be 32 after smoothing")
    if runs_to_trust(0.999, 10) is not None:
        fails.append("runs_to_trust should give up near p_hat >= 0.99")
    if runs_to_trust(0.1, 10, target=0.99) <= runs_to_trust(0.1, 10):
        fails.append("higher target confidence must not need fewer runs")
    print("  PASS runs_to_trust math and smoothing")


def _check_streaks(fails):
    s = longest_streaks([PASSED, PASSED, FAILED, SKIPPED, PASSED,
                         FAILED, FAILED, FAILED])
    if s != {"pass_streak": 2, "fail_streak": 3, "last_outcome": FAILED}:
        fails.append("longest_streaks wrong on mixed sample: %s" % s)
        return
    s = longest_streaks([SKIPPED, SKIPPED])
    if s != {"pass_streak": 0, "fail_streak": 0, "last_outcome": None}:
        fails.append("longest_streaks wrong on all-skip sample: %s" % s)
        return
    print("  PASS longest_streaks incl. skipped handling")


def _check_signatures(fails):
    a = "AssertionError: expected 200 got 503 for /v2/users?id=42"
    b = "AssertionError: expected 200 got 504 for /v2/users?id=99"
    if signature_id(a) != signature_id(b):
        fails.append("volatile numbers should normalise to one signature")
        return
    t1 = "TimeoutError at 2026-12-12T03:14:07Z after 9123ms"
    t2 = "TimeoutError at 2026-11-01T09:00:00Z after 1011ms"
    if signature_id(t1) != signature_id(t2):
        fails.append("timestamps and durations should normalise away")
        return
    if normalize_signature("") != "":
        fails.append("empty message should normalise to empty string")
        return
    if "\x1b[31m" in normalize_signature("\x1b[31mred\x1b[0m error 42"):
        fails.append("ANSI escapes must be stripped before signature")
        return
    print("  PASS signature normalisation collapses volatile noise")


def _check_xxe_guard(fails):
    payload = (b"<?xml version='1.0'?>"
               b"<!DOCTYPE testsuites [<!ENTITY xxe SYSTEM 'file:///etc/passwd'>]>"  # foundry:ignore
               b"<testsuites><testsuite><testcase name='t' classname='c'>"
               b"<failure message='&xxe;'/></failure></testcase></testsuite></testsuites>")
    try:
        parse_junit_bytes(payload, "evil")
        fails.append("DOCTYPE payload was accepted (XXE guard broken)")
        return
    except InputError:
        pass
    print("  PASS XXE guard rejects DOCTYPE/ENTITY payloads")


def _check_size_caps(fails):
    big = b"<testsuites>" + b"<testsuite/>" * 100 + b"</testsuites>"
    big = big + b" " * (20 * 1024 * 1024)
    try:
        parse_junit_bytes(big, "big")
        fails.append("oversized payload was accepted")
        return
    except InputError:
        pass
    print("  PASS size caps reject oversized inputs")


def _check_quarantine_sanitize(fails):
    from .quarantine import ticket_filename, slug_for_test_id
    hostile = [
        "../../etc/passwd",  # foundry:ignore
        "..\\..\\windows\\system32",
        "a b c::def(gh)",
        "\u540d\u524d\u30ec\u30dd\u30fc\u30c8",
        "///",
        "x" * 500,
    ]
    for tid in hostile:
        name = ticket_filename(_stub(tid))
        if ("/" in name or "\\" in name or ".." in name
                or not name.endswith(".md") or name.startswith(".")):
            fails.append("ticket filename unsafe for %r: %s" % (tid, name))
            return
        slug = slug_for_test_id(tid)
        if not re.fullmatch(r"[A-Za-z0-9_]+", slug):
            fails.append("marker slug unsafe for %r: %s" % (tid, slug))
            return
    print("  PASS quarantine sanitisation blocks path-shaped test ids")


def _stub(test_id):
    tv = type("T", (), {})()
    tv.test_id = test_id
    return tv


def _check_source_hygiene(fails):
    # scan the package and the entry-point script (not the test suite,
    # which quotes the forbidden tokens as adversarial data)
    here = os.path.dirname(os.path.abspath(__file__))
    targets = [here]
    scripts = os.path.join(os.path.dirname(here), "scripts")
    if os.path.isdir(scripts):
        targets.append(scripts)
    for folder in targets:
        for fname in sorted(os.listdir(folder)):
            path = os.path.join(folder, fname)
            if not fname.endswith(".py") or not os.path.isfile(path):
                continue
            with open(path, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            # selfcheck.py necessarily contains the forbidden tokens as data
            if fname != "selfcheck.py":
                for token in _FORBIDDEN_SOURCE:
                    if token in text:
                        fails.append("%s contains forbidden token %r"
                                     % (fname, token))
                        return
            for pat in _SECRET_PATTERNS:
                if pat.search(text):
                    fails.append("%s contains a secret-shaped string" % fname)
                    return
    print("  PASS source hygiene: no network/eval/subprocess, no secrets")


def _check_planted_matrix(fails):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    matrix = os.path.join(root, "examples", "matrix-junit")
    if not os.path.isdir(matrix):
        print("  SKIP planted matrix (examples/ not present)")
        return
    records = []
    for fname in sorted(os.listdir(matrix)):
        if fname.endswith(".xml"):
            with open(os.path.join(matrix, fname), "rb") as fh:
                records.extend(parse_junit_bytes(
                    fh.read(), fname[:-4]))
    verdicts = classify(records, min_runs=5, starve_ms=5000)
    expected = {
        "checkout::test_full_flow": VERDICT_STABLE,
        "payments::test_retry_backoff": VERDICT_FLAKY,
        "search::test_fuzzy_match": VERDICT_FLAKY,
        "legacy::test_import_legacy": VERDICT_FAILING,
        "auth::test_new_login_flow": VERDICT_HUNG_JURY,
        "windows::test_registry_keys": VERDICT_SKIPPED,
        "reports::test_export_pdf": VERDICT_FLAKY,
        "i18n::test_unicode_\u540d\u524d\u30ec\u30dd\u30fc\u30c8": VERDICT_STABLE,
    }
    for test_id, want in expected.items():
        got = verdicts[test_id].verdict if test_id in verdicts else "MISSING"
        if got != want:
            fails.append("planted matrix: %s -> %s expected %s"
                        % (test_id, got, want))
    search = verdicts.get("search::test_fuzzy_match")
    if search is None or search.starved is not True:
        fails.append("planted matrix: starved tag missing on search test")
    reports = verdicts.get("reports::test_export_pdf")
    if (reports is None or reports.predecessor_clue is None
            or reports.predecessor_clue.get("after") != "legacy::test_import_legacy"):
        fails.append("planted matrix: predecessor clue missing on reports test")
    summary = suite_summary(verdicts, 6)
    if summary["counts"][VERDICT_FLAKY] != 3 or summary["counts"][VERDICT_STABLE] != 2:
        fails.append("planted matrix: suite counts wrong: %s" % summary["counts"])
    print("  PASS planted matrix reproduces every designed verdict")


def run_selfcheck():
    print("flakejury %s self-check" % __version__)
    fails = []
    _check_wilson_known(fails)
    _check_wilson_properties(fails)
    _check_verdict_grid(fails)
    _check_runs_to_trust(fails)
    _check_streaks(fails)
    _check_signatures(fails)
    _check_xxe_guard(fails)
    _check_size_caps(fails)
    _check_quarantine_sanitize(fails)
    _check_source_hygiene(fails)
    _check_planted_matrix(fails)
    if fails:
        print("SELF-CHECK FAILED:")
        for f in fails:
            print("  FAIL %s" % f)
        return 1
    print("All checks passed.")
    return 0
