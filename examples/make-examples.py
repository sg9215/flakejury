#!/usr/bin/env python3
"""Regenerate the planted example matrix for flakejury (deterministic).

The fixtures encode a designed ground truth (see PLANTED below): eight
tests across six JUnit runs, plus a JSONL matrix and one pytest -v log.
`demo`, `selfcheck` and CI assert that the engine reproduces the
designed verdicts exactly - if you change this file, change those
expectations too.

Usage: python3 examples/make-examples.py   (run from the repo root)
"""
import json
import os
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))

# (test_id, outcome, time_s, message) per run, in execution order.
PAY_FAIL = ("GatewayError: upstream returned 503 for /v2/payments "
            "(attempt 2 of 3)")
PAY_FAIL2 = ("GatewayError: upstream returned 503 for /v2/payments "
             "(attempt 3 of 3)")
LEGACY_FAIL = ("ImportError: cannot import name 'LegacyParser' "
               "from 'legacy.compat'")
REPORT_FAIL = "PDFExportError: gs process returned 139 for report-4f2a.pdf"
SKIP_MSG = "skip: Windows-only registry fixtures"

CHECKOUT = "checkout::test_full_flow"
PAYMENTS = "payments::test_retry_backoff"
SEARCH = "search::test_fuzzy_match"
LEGACY = "legacy::test_import_legacy"
AUTH = "auth::test_new_login_flow"
REPORTS = "reports::test_export_pdf"
WINDOWS = "windows::test_registry_keys"
I18N = "i18n::test_unicode_\u540d\u524d\u30ec\u30dd\u30fc\u30c8"


def _search_fail(i):
    return "TimeoutError: fuzzy search exceeded %dms budget" % (8500 + i * 130)


RUNS = {
    "run-01": [
        (CHECKOUT, "passed", 1.12, None),
        (PAYMENTS, "passed", 0.31, None),
        (SEARCH, "failed", 8.71, _search_fail(0)),
        (LEGACY, "failed", 0.04, LEGACY_FAIL),
        (AUTH, "passed", 0.19, None),
        (REPORTS, "passed", 1.47, None),
        (WINDOWS, "skipped", 0.0, SKIP_MSG),
        (I18N, "passed", 0.66, None),
    ],
    "run-02": [
        (CHECKOUT, "passed", 1.08, None),
        (PAYMENTS, "failed", 0.88, PAY_FAIL),
        (SEARCH, "passed", 2.10, None),
        (LEGACY, "failed", 0.05, LEGACY_FAIL),
        # legacy directly before reports -> reports fails (order effect)
        (REPORTS, "failed", 1.62, REPORT_FAIL),
        (WINDOWS, "skipped", 0.0, SKIP_MSG),
        (AUTH, "passed", 0.21, None),
        (I18N, "passed", 0.71, None),
    ],
    "run-03": [
        (CHECKOUT, "passed", 1.15, None),
        (PAYMENTS, "passed", 0.29, None),
        (SEARCH, "passed", 1.95, None),
        (LEGACY, "failed", 0.04, LEGACY_FAIL),
        (AUTH, "passed", 0.18, None),
        (REPORTS, "passed", 1.44, None),
        (WINDOWS, "skipped", 0.0, SKIP_MSG),
        (I18N, "passed", 0.63, None),
    ],
    "run-04": [
        (CHECKOUT, "passed", 1.10, None),
        (PAYMENTS, "passed", 0.33, None),
        (SEARCH, "failed", 9.23, _search_fail(1)),
        (LEGACY, "failed", 0.06, LEGACY_FAIL),
        (REPORTS, "failed", 1.55, REPORT_FAIL),
        (WINDOWS, "skipped", 0.0, SKIP_MSG),
        (I18N, "passed", 0.74, None),
    ],
    "run-05": [
        (CHECKOUT, "passed", 1.09, None),
        (PAYMENTS, "failed", 0.92, PAY_FAIL2),
        (SEARCH, "failed", 8.94, _search_fail(2)),
        (LEGACY, "failed", 0.04, LEGACY_FAIL),
        (AUTH, "passed", 0.20, None),
        (REPORTS, "passed", 1.51, None),
        (WINDOWS, "skipped", 0.0, SKIP_MSG),
        (I18N, "passed", 0.68, None),
    ],
    "run-06": [
        (CHECKOUT, "passed", 1.13, None),
        (PAYMENTS, "passed", 0.27, None),
        (SEARCH, "failed", 8.62, _search_fail(3)),
        (LEGACY, "failed", 0.05, LEGACY_FAIL),
        (REPORTS, "failed", 1.58, REPORT_FAIL),
        (WINDOWS, "skipped", 0.0, SKIP_MSG),
        (I18N, "passed", 0.61, None),
    ],
}


def _case_xml(test_id, outcome, time_s, message):
    classname, _, name = test_id.partition("::")
    attrs = ' classname="%s" name="%s" time="%.2f"' % (
        escape(classname), escape(name), time_s)
    if outcome == "passed":
        return "  <testcase%s/>" % attrs
    if outcome == "skipped":
        return ('  <testcase%s><skipped message="%s"/></testcase>'
                % (attrs, escape(message or "")))
    kind = "failure" if outcome == "failed" else "error"
    if "timeout" in (message or "").lower():
        kind = 'failure type="Timeout"'
    return ('  <testcase%s><%s message="%s"/></testcase>'
            % (attrs, kind, escape(message or "")))


def write_junit():
    out_dir = os.path.join(HERE, "matrix-junit")
    os.makedirs(out_dir, exist_ok=True)
    for run_id, cases in sorted(RUNS.items()):
        lines = ['<?xml version="1.0" encoding="UTF-8"?>']
        lines.append('<testsuites name="%s" tests="%d">' % (run_id, len(cases)))
        for test_id, outcome, time_s, message in cases:
            lines.append(_case_xml(test_id, outcome, time_s, message))
        lines.append("</testsuites>")
        path = os.path.join(out_dir, run_id + ".xml")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        print("wrote", path)


def write_jsonl():
    rows = [
        {"run": "r1", "test": "api::test_health", "outcome": "passed", "duration_ms": 42},
        {"run": "r1", "test": "api::test_auth", "outcome": "passed", "duration_ms": 88},
        {"run": "r1", "test": "db::test_pool", "outcome": "failed", "duration_ms": 310,
         "message": "AssertionError: pool.size 4 != 3"},
        {"run": "r2", "test": "api::test_health", "outcome": "passed", "duration_ms": 39},
        {"run": "r2", "test": "api::test_auth", "outcome": "failed", "duration_ms": 96,
         "message": "AuthError: token expired at 2026-12-12T03:14:07Z"},
        {"run": "r2", "test": "db::test_pool", "outcome": "passed", "duration_ms": 295},
        {"run": "r3", "test": "api::test_health", "outcome": "passed", "duration_ms": 41},
        {"run": "r3", "test": "api::test_auth", "outcome": "passed", "duration_ms": 90},
        {"run": "r3", "test": "db::test_pool", "outcome": "failed", "duration_ms": 330,
         "message": "AssertionError: pool.size 5 != 3"},
    ]
    path = os.path.join(HERE, "demo-matrix.jsonl")
    with open(path, "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    print("wrote", path)


def write_log():
    text = """\
============================= test session starts ==============================
platform linux -- Python 3.12.16, pytest-8.0.0, pluggy-1.4.0
cachedir: .pytest_cache
rootdir: /srv/app
configfile: pytest.ini
plugins: rerunfailures-13.0, cov-5.0.0
collected 4 items

tests/test_api.py::test_health PASSED [ 25%]
tests/test_api.py::test_auth PASSED [ 50%]
tests/test_db.py::test_pool FAILED [ 75%]
tests/test_db.py::test_migrate ERROR [100%]

=================================== FAILURES ===================================
________________________________ test_pool _____________________________________
    def test_pool():
        pool = registry.connect()
>       assert pool.size == 3
E       assert 4 == 3
tests/test_db.py:14: AssertionError
==================================== ERRORS ====================================
_______________________________ test_migrate ___________________________________
    def test_migrate():
>       engine = Engine.from_env()
E       ConnectionError: db-migrate.internal:5432 refused
tests/test_db.py:31: ConnectionError
=========================== short test summary info ============================
FAILED tests/test_db.py::test_pool - assert 4 == 3
ERROR tests/test_db.py::test_migrate - ConnectionError
========================= 2 failed, 1 error, 2 passed in 3.41s =========================
"""
    path = os.path.join(HERE, "demo-run.log")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    print("wrote", path)


if __name__ == "__main__":
    write_junit()
    write_jsonl()
    write_log()
    print("done")
