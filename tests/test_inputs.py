"""Input parser tests: JUnit XML (XXE-guarded), JSONL, pytest logs."""
import os

import pytest

from flakejury.junit import parse_junit_bytes, parse_junit_file
from flakejury.jsonl import parse_jsonl_bytes, parse_jsonl_file, parse_log_bytes
from flakejury.errors import InputError

EXAMPLES = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "examples")


def _junit(outcomes, name="t"):
    rows = []
    for i, (tid, out) in enumerate(outcomes):
        classname, _, tname = tid.partition("::")
        if out == "passed":
            rows.append('<testcase classname="%s" name="%s" time="0.10"/>'
                        % (classname, tname))
        elif out == "skipped":
            rows.append('<testcase classname="%s" name="%s">'
                        '<skipped message="why"/></testcase>' % (classname, tname))
        else:
            kind = ("failure" if out == "failed" else "error")
            rows.append('<testcase classname="%s" name="%s" time="0.50">'
                        '<%s message="boom %d"/></testcase>'
                        % (classname, tname, kind, i))
    body = "".join(rows)
    return ('<?xml version="1.0"?><testsuites><testsuite '
            'name="s">%s</testsuite></testsuites>' % body).encode()


class TestJunit:
    def test_planted_run_parses(self):
        path = os.path.join(EXAMPLES, "matrix-junit", "run-01.xml")
        records = parse_junit_file(path)
        assert len(records) == 8
        assert records[0].test_id == "checkout::test_full_flow"
        assert records[0].outcome == "passed"
        assert records[0].position == 0
        assert records[2].outcome == "timeout"  # Timeout-typed failure
        assert records[2].duration_ms == pytest.approx(8710.0)
        assert records[4].test_id == "auth::test_new_login_flow"
        assert records[6].outcome == "skipped"

    def test_unicode_test_id_preserved(self):
        records = parse_junit_file(
            os.path.join(EXAMPLES, "matrix-junit", "run-01.xml"))
        assert any("\u540d\u524d" in r.test_id for r in records)

    def test_no_classname(self):
        data = (b'<?xml version="1.0"?><testsuites><testsuite>'
                b'<testcase name="solo" time="1.5"/></testsuite></testsuites>')
        rec = parse_junit_bytes(data, "r")[0]
        assert rec.test_id == "solo"
        assert rec.duration_ms == pytest.approx(1500.0)

    def test_nested_testsuites(self):
        data = (b'<?xml version="1.0"?><testsuites><testsuite>'
                b'<testsuite><testcase classname="c" name="t">'
                b'<failure message="f"/></testcase></testsuite>'
                b'</testsuite></testsuites>')
        rec = parse_junit_bytes(data, "r")[0]
        assert rec.outcome == "failed"

    def test_error_vs_failure(self):
        data = _junit([("a::x", "failed"), ("a::y", "error")])
        recs = parse_junit_bytes(data, "r")
        assert recs[0].outcome == "failed"
        assert recs[1].outcome == "error"
        assert recs[0].position == 0 and recs[1].position == 1

    def test_missing_name_rejected(self):
        data = (b'<?xml version="1.0"?><testsuites><testsuite>'
                b'<testcase classname="c"/></testsuite></testsuites>')
        with pytest.raises(InputError):
            parse_junit_bytes(data, "r")

    def test_bad_time_rejected(self):
        data = (b'<?xml version="1.0"?><testsuites><testsuite>'
                b'<testcase classname="c" name="t" time="banana"/>'
                b'</testsuite></testsuites>')
        with pytest.raises(InputError):
            parse_junit_bytes(data, "r")

    def test_malformed_xml_rejected(self):
        with pytest.raises(InputError):
            parse_junit_bytes(b"<testsuites><testsuite>", "r")

    def test_doctype_rejected(self):
        payload = (b"<?xml version='1.0'?><!DOCTYPE testsuites ["
                   b"<!ENTITY e SYSTEM 'file:///etc/passwd'>]>"  # foundry:ignore
                   b"<testsuites><testsuite><testcase classname='c' name='t'>"
                   b"<failure message='&e;'/></testcase></testsuite></testsuites>")
        with pytest.raises(InputError):
            parse_junit_bytes(payload, "evil")

    def test_entity_bomb_rejected(self):
        payload = (b"<?xml version='1.0'?><!DOCTYPE boom [<!ENTITY a 'aaaa"
                   b"aaaaaaaaaaaaaaaaaaaaaaaa'>]><testsuites><testsuite>"
                   b"<testcase classname='c' name='t'/></testsuite></testsuites>")
        with pytest.raises(InputError):
            parse_junit_bytes(payload, "bomb")

    def test_size_cap(self):
        with pytest.raises(InputError):
            parse_junit_bytes(b"<testsuites/>" + b" " * (21 * 1024 * 1024), "big")

    def test_deep_nesting_does_not_crash(self):
        payload = (b"<testsuites>" * 5000) + (b"</testsuites>" * 5000)
        records = parse_junit_bytes(payload, "deep")
        assert records == []

    def test_symlink_rejected(self, tmp_path):
        target = tmp_path / "real.xml"
        target.write_bytes(_junit([("a::t", "passed")]))
        link = tmp_path / "link.xml"
        link.symlink_to(target)
        with pytest.raises(InputError):
            parse_junit_file(str(link))


class TestJsonl:
    def test_planned_parse(self):
        path = os.path.join(EXAMPLES, "demo-matrix.jsonl")
        records = parse_jsonl_file(path)
        assert len(records) == 9
        assert records[0].run_id == "demo-matrix:r1"
        assert records[0].test_id == "api::test_health"
        assert records[2].outcome == "failed"
        assert records[2].message == "AssertionError: pool.size 4 != 3"
        assert records[2].duration_ms == pytest.approx(310)

    def test_run_can_be_int(self):
        data = b'{"run": 7, "test": "t", "outcome": "passed"}'
        assert parse_jsonl_bytes(data, "")[0].run_id == "7"

    def test_extra_keys_ignored(self):
        data = b'{"run": "a", "test": "t", "outcome": "passed", "x": 1}'
        assert parse_jsonl_bytes(data, "")[0].test_id == "t"

    def test_bad_json(self):
        with pytest.raises(InputError, match="line 1"):
            parse_jsonl_bytes(b"{not json", "")

    def test_unknown_outcome(self):
        with pytest.raises(InputError, match="unknown outcome"):
            parse_jsonl_bytes(
                b'{"run": "a", "test": "t", "outcome": "exploded"}', "")

    def test_run_wrong_type(self):
        with pytest.raises(InputError, match="'run'"):
            parse_jsonl_bytes(
                b'{"run": {"a": 1}, "test": "t", "outcome": "passed"}', "")

    def test_missing_test(self):
        with pytest.raises(InputError, match="'test'"):
            parse_jsonl_bytes(b'{"run": "a", "outcome": "passed"}', "")

    def test_bad_duration(self):
        with pytest.raises(InputError, match="duration_ms"):
            parse_jsonl_bytes(
                b'{"run": "a", "test": "t", "outcome": "passed", '
                b'"duration_ms": "fast"}', "")

    def test_empty_rejected(self):
        with pytest.raises(InputError, match="no parseable records"):
            parse_jsonl_bytes(b"", "")


class TestLog:
    def test_planted_log(self):
        path = os.path.join(EXAMPLES, "demo-run.log")
        records = parse_log_bytes(open(path, "rb").read(), "demo-run")
        assert len(records) == 4
        by_id = {r.test_id: r for r in records}
        assert by_id["tests/test_api.py::test_health"].outcome == "passed"
        assert by_id["tests/test_db.py::test_pool"].outcome == "failed"
        assert by_id["tests/test_db.py::test_migrate"].outcome == "error"
        assert [r.position for r in records] == [0, 1, 2, 3]

    def test_plain_ids(self):
        data = b"test_alpha PASSED\ntest_beta FAILED [ 50%]\n"
        records = parse_log_bytes(data, "r")
        assert [r.outcome for r in records] == ["passed", "failed"]

    def test_xfail_ignored(self):
        data = b"test_a PASSED\ntest_b XFAIL\ntest_c XPASS\n"
        records = parse_log_bytes(data, "r")
        assert len(records) == 1
        assert records[0].test_id == "test_a"

    def test_banner_sections_skipped(self):
        data = (b"test_outside PASSED\n"
                b"================ FAILURES ================\n"
                b"E   assert 1 == 2\n"
                b"tests/x.py:1: AssertionError\n"
                b"=============== short summary =============\n"
                b"FAILED tests/x.py::t - assert\n"
                b"============ 1 failed in 0.1s ============\n")
        records = parse_log_bytes(data, "r")
        assert len(records) == 1
        assert records[0].test_id == "test_outside"

    def test_verdictless_line_rejected(self):
        with pytest.raises(InputError):
            parse_log_bytes(b"test_mysterious did a thing", "r")

    def test_empty_log_ok(self):
        assert parse_log_bytes(b"", "r") == []

    def test_text_but_no_results_rejected(self):
        with pytest.raises(InputError):
            parse_log_bytes(b"hello world\n", "r")

    def test_long_line_rejected(self):
        with pytest.raises(InputError):
            parse_log_bytes(b"t " + b"x" * 21000 + b" PASSED\n", "r")
