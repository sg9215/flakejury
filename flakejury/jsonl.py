"""flakejury.jsonl - JSONL and pytest -v log parsing.

Two more ways to feed the jury a rerun matrix:

1. JSONL: one JSON object per line:
     {"run": 1, "test": "pkg::test_a", "outcome": "passed", "duration_ms": 12}
   "run" may be a string or int (normalised to string); "outcome" must be
   one of passed/failed/error/timeout/skipped; "duration_ms" and
   "message" are optional. Extra keys are ignored. A malformed line is a
   hard error - evidence that cannot be parsed must not be silently
   dropped, because a dropped failure silently flips verdicts.

2. pytest -v log: one file == one run, lines like
     tests/test_x.py::test_y PASSED [ 12%]
   or plain "test_y FAILED". pytest headers, separators, progress and
   the short-summary recap (FAILED ... - Error) are skipped; a line that
   looks like a test result but carries no verdict token is a hard
   error, again because guessing would fabricate evidence.
"""
import json
import os
import re

from .engine import ALL_OUTCOMES, TestRecord
from .errors import InputError

MAX_JSONL_BYTES = 20 * 1024 * 1024
MAX_LOG_BYTES = 20 * 1024 * 1024
MAX_LINE_CHARS = 20000
MAX_RECORDS_PER_FILE = 20000

_VERDICTS = ("PASSED", "FAILED", "ERROR", "SKIPPED", "XFAIL", "XPASS")

_LOG_VERDICT_RE = re.compile(
    r"^\s*(?P<test>\S+)\s+(?P<verdict>%s)(?:\s|$)" % "|".join(_VERDICTS))
# pytest recap lines: "FAILED tests/test_x.py::test_y - AssertionError: ..."
_SUMMARY_RE = re.compile(r"^\s*(?:%s)\s+\S+" % "|".join(_VERDICTS))
# pytest section banners: "==== FAILURES ====" etc.
_BANNER_RE = re.compile(r"^\s*=+.*=+\s*$")
_BANNER_TITLE_RE = re.compile(r"^\s*=+\s*(.*?)\s*=+\s*$")
# Sections whose body is tracebacks, never parseable results.
_TRACE_SECTIONS = ("failures", "errors", "warnings summary", "warnings",
                   "slowest", "short test summary")
# pytest header / separator / progress lines.
_NOISE_RE = re.compile(
    r"^(\s*$"
    r"|\.{2,}\s+\S.*$"
    r"|={2,}.*$"
    r"|-{2,}.*$"
    r"|_{2,}.*$"
    r"|\*{4,}.*$"
    r"|\[\s*\d+%\]\s*$"
    r"|(platform|cachedir|rootdir|plugins|collected|configfile|metadata|"
    r"last failed|no tests ran|short test summary info)\b.*$"
    r")")
_PCT_RE = re.compile(r"\s*\[\s*\d+%\]\s*$")


def parse_jsonl_bytes(data, run_id_prefix):
    """Parse a JSONL stream. Each line carries its own run id."""
    if len(data) > MAX_JSONL_BYTES:
        raise InputError("input exceeds the %d byte cap" % MAX_JSONL_BYTES)
    records = []
    for lineno, raw in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
        if not raw.strip():
            continue
        if len(raw) > MAX_LINE_CHARS:
            raise InputError("line %d: longer than %d characters"
                             % (lineno, MAX_LINE_CHARS))
        try:
            obj = json.loads(raw)
        except ValueError as exc:
            raise InputError("line %d: not valid JSON (%s)" % (lineno, exc))
        if not isinstance(obj, dict):
            raise InputError("line %d: expected a JSON object" % lineno)
        run = obj.get("run")
        test = obj.get("test")
        outcome = obj.get("outcome")
        if run is None or isinstance(run, bool) or isinstance(run, (dict, list)):
            raise InputError(
                "line %d: 'run' must be a string or number" % lineno)
        if not isinstance(test, str) or not test:
            raise InputError("line %d: 'test' must be a non-empty string" % lineno)
        if outcome not in ALL_OUTCOMES:
            raise InputError(
                "line %d: unknown outcome %r (allowed: %s)"
                % (lineno, outcome, ", ".join(sorted(ALL_OUTCOMES))))
        duration = obj.get("duration_ms")
        if duration is not None and (isinstance(duration, bool)
                                     or not isinstance(duration, (int, float))):
            raise InputError("line %d: 'duration_ms' must be a number" % lineno)
        message = obj.get("message")
        if message is not None and not isinstance(message, str):
            raise InputError("line %d: 'message' must be a string" % lineno)
        records.append(TestRecord(
            run_id="%s:%s" % (run_id_prefix, run) if run_id_prefix else str(run),
            test_id=test,
            outcome=outcome,
            duration_ms=duration,
            message=message,
        ))
        if len(records) > MAX_RECORDS_PER_FILE:
            raise InputError("more than %d records in one file"
                             % MAX_RECORDS_PER_FILE)
    if not records:
        raise InputError("no parseable records found")
    return records


def parse_jsonl_file(path):
    """Read one JSONL file (may contain many runs) and parse it."""
    if os.path.islink(path):
        raise InputError("%s: rejected - symbolic links are not accepted "
                         "as evidence" % path)
    if os.path.getsize(path) > MAX_JSONL_BYTES:
        raise InputError("%s: file exceeds the %d byte cap"
                         % (path, MAX_JSONL_BYTES))
    run_id_prefix = os.path.splitext(os.path.basename(path))[0]
    with open(path, "rb") as fh:
        data = fh.read(MAX_JSONL_BYTES + 1)
    return parse_jsonl_bytes(data, run_id_prefix)


def parse_log_bytes(data, run_id):
    """Parse a pytest -v style log. One file == one run.

    Banner sections (FAILURES, ERRORS, warnings) hold tracebacks, not
    results; their bodies are skipped wholesale until the next banner.
    """
    if len(data) > MAX_LOG_BYTES:
        raise InputError("%s: log exceeds the %d byte cap" % (run_id, MAX_LOG_BYTES))
    text = data.decode("utf-8", "replace")
    records = []
    position = 0
    skipping_section = False
    for lineno, raw in enumerate(text.splitlines(), 1):
        if len(raw) > MAX_LINE_CHARS:
            raise InputError("%s line %d: line longer than %d characters"
                             % (run_id, lineno, MAX_LINE_CHARS))
        if _BANNER_RE.match(raw):
            title_match = _BANNER_TITLE_RE.match(raw)
            title = (title_match.group(1).lower() if title_match else "")
            skipping_section = any(t in title for t in _TRACE_SECTIONS)
            continue
        if skipping_section:
            continue
        line = _PCT_RE.sub("", raw).rstrip()
        if not line or _SUMMARY_RE.match(line) or _NOISE_RE.match(line):
            continue
        match = _LOG_VERDICT_RE.match(line)
        if match:
            verdict = match.group("verdict")
            if verdict in ("XFAIL", "XPASS"):
                # expected-failure churn is not flake evidence
                continue
            records.append(TestRecord(
                run_id=run_id, test_id=match.group("test"),
                outcome=verdict.lower(), position=position))
            position += 1
            if len(records) > MAX_RECORDS_PER_FILE:
                raise InputError("%s: more than %d results in one log file"
                                 % (run_id, MAX_RECORDS_PER_FILE))
            continue
        raise InputError(
            "%s line %d: not a recognised test-result or noise line: %r"
            % (run_id, lineno, line[:120]))
    if not records and text.strip():
        raise InputError(
            "%s: log contains text but no parseable test results" % run_id)
    return records


def parse_log_file(path):
    """Read one pytest -v style log (one run) and parse it."""
    if os.path.islink(path):
        raise InputError("%s: rejected - symbolic links are not accepted "
                         "as evidence" % path)
    if os.path.getsize(path) > MAX_LOG_BYTES:
        raise InputError("%s: file exceeds the %d byte cap"
                         % (path, MAX_LOG_BYTES))
    run_id = os.path.splitext(os.path.basename(path))[0]
    with open(path, "rb") as fh:
        data = fh.read(MAX_LOG_BYTES + 1)
    return parse_log_bytes(data, run_id)
