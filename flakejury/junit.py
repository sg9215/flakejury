"""flakejury.junit - XXE-guarded JUnit XML parsing.

One file == one run. Run id == file basename (without extension).

Security model (enforced in code, not by convention):
- DOCTYPE / ENTITY declarations are rejected before any XML parsing
  happens: the classic billion-laughs and external-entity vectors are
  dead on arrival.
- File size is capped before reading; symlinks are rejected.
- Recursion errors from pathologically deep nesting are caught and
  turned into InputError instead of a crash.
- Everything extracted from the file is treated as untrusted data:
  test ids and failure messages are length-capped and escaped by the
  report layer, never executed.
"""
import os
import xml.etree.ElementTree as ET

from .engine import PASSED, FAILED, ERROR, TIMEOUT, SKIPPED
from .errors import InputError

MAX_JUNIT_BYTES = 20 * 1024 * 1024  # 20 MB per file
MAX_MESSAGE_CHARS = 4000
MAX_CASES_PER_FILE = 20000

_TIMEOUT_HINTS = ("timeout", "timed out")


def _reject_unsafe(path, data):
    """Guard against XXE-style payloads before parsing.

    Scans the ENTIRE buffer (capped at 20 MB upstream): a DOCTYPE hiding
    behind tens of kilobytes of comments is still rejected.
    """
    lowered = data.lower()
    if b"<!doctype" in lowered or b"<!entity" in lowered:
        raise InputError(
            "%s: rejected - XML contains a DOCTYPE or ENTITY declaration "
            "(XXE guard)" % os.path.basename(path))


def parse_junit_bytes(data, run_id):
    """Parse JUnit XML bytes into a list of TestRecord."""
    if len(data) > MAX_JUNIT_BYTES:
        raise InputError("%s: file exceeds the %d byte cap" % (run_id, MAX_JUNIT_BYTES))
    _reject_unsafe(run_id, data)
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise InputError("%s: not well-formed XML (%s)" % (run_id, exc))
    except RecursionError:
        raise InputError("%s: XML nesting too deep" % run_id)

    records = []
    # testcase elements may sit under <testsuite>, <testsuites> or deeper
    # (nested suites); document order defines the run position.
    cases = root.iter("testcase")
    ordered = list(cases)
    if len(ordered) > MAX_CASES_PER_FILE:
        raise InputError("%s: more than %d testcases in one run file"
                         % (run_id, MAX_CASES_PER_FILE))
    for position, case in enumerate(ordered):
        name = case.get("name")
        if not name:
            raise InputError("%s: testcase without a name attribute" % run_id)
        classname = case.get("classname")
        test_id = "%s::%s" % (classname, name) if classname else name

        outcome = PASSED
        message = None
        children = list(case)
        for child in children:
            tag = child.tag.lower() if isinstance(child.tag, str) else ""
            if tag == "failure":
                outcome = FAILED
                message = child.get("message")
                if message is None:
                    message = child.text or ""
                ftype = (child.get("type") or "")
                if any(h in ftype.lower() for h in _TIMEOUT_HINTS):
                    outcome = TIMEOUT
                break
            if tag == "error":
                outcome = ERROR
                message = child.get("message")
                if message is None:
                    message = child.text or ""
                etype = (child.get("type") or "")
                if any(h in etype.lower() for h in _TIMEOUT_HINTS):
                    outcome = TIMEOUT
                break
            if tag == "skipped":
                outcome = SKIPPED
                message = child.get("message")
                break
            if tag == "rerun":  # pytest-rerunfailures style retry hints
                continue
        if outcome in (FAILED, ERROR, TIMEOUT, SKIPPED) and message:
            message = message.strip()[:MAX_MESSAGE_CHARS]

        duration_ms = None
        raw_time = case.get("time")
        if raw_time is not None:
            try:
                duration_ms = round(float(raw_time) * 1000.0, 3)
            except ValueError:
                raise InputError(
                    "%s: testcase time=%r is not a number" % (run_id, raw_time))

        records.append(_mk(run_id, test_id, outcome, duration_ms, message,
                           position))
    return records


def _mk(run_id, test_id, outcome, duration_ms, message, position):
    from .engine import TestRecord
    return TestRecord(run_id, test_id, outcome, duration_ms=duration_ms,
                      message=message, position=position)


def parse_junit_file(path):
    """Read one JUnit XML file (one run) safely and parse it."""
    if os.path.islink(path):
        raise InputError("%s: rejected - symbolic links are not accepted "
                         "as evidence" % path)
    if not os.path.isfile(path):
        raise InputError("%s: not a regular file" % path)
    if os.path.getsize(path) > MAX_JUNIT_BYTES:
        raise InputError("%s: file exceeds the %d byte cap"
                         % (path, MAX_JUNIT_BYTES))
    run_id = os.path.splitext(os.path.basename(path))[0]
    with open(path, "rb") as fh:
        data = fh.read(MAX_JUNIT_BYTES + 1)
    return parse_junit_bytes(data, run_id)
