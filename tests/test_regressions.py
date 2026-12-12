"""Regression tests for issues found by the independent review.

Each test maps to a review finding (C1, H1-H4, M1-M5) and stays in the
suite forever: a fix that silently reverts must fail CI.
"""
import json
import os
import shlex

import pytest

from flakejury import cli
from flakejury.engine import (
    classify, TestRecord, PASSED, FAILED, SKIPPED,
    VERDICT_HUNG_JURY, VERDICT_FLAKY,
)
from flakejury.errors import InputError
from flakejury.junit import parse_junit_bytes
from flakejury.jsonl import parse_jsonl_bytes
from flakejury.quarantine import build_flakefile, ticket_filename
from flakejury.report import md_cell, fence_untrusted

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _junit_case(tid, outcome="failed", message="boom"):
    from xml.sax.saxutils import escape
    classname, _, name = tid.partition("::")
    if outcome == "passed":
        return '<testcase classname="%s" name="%s" time="0.1"/>' % (classname, name)
    return ('<testcase classname="%s" name="%s" time="0.1">'
            '<failure message="%s"/></testcase>'
            % (classname, name, escape(message, {'"': "&quot;"})))


def _junit(run_id, cases):
    body = "".join(cases)
    return ('<?xml version="1.0"?><testsuites name="%s"><testsuite>%s'
            '</testsuite></testsuites>' % (run_id, body)).encode()


class TestC1Surrogates:
    def test_lone_surrogate_rejected_at_record_level(self):
        with pytest.raises(InputError, match="surrogate"):
            TestRecord("r1", "victim\ud800test", PASSED)
        with pytest.raises(InputError, match="surrogate"):
            TestRecord("r1", "ok", FAILED, message="bad \udfff here")

    def test_lone_surrogate_jsonl_rejected_not_crashed(self):
        raw = b'{"run": "r1", "test": "victim\\ud800test", "outcome": "passed"}'
        with pytest.raises(InputError, match="surrogate"):
            parse_jsonl_bytes(raw, "")

    def test_cli_exit_2_and_no_partial_output(self, tmp_path):
        d = tmp_path / "m"
        d.mkdir()
        for i in range(6):
            (d / ("run-%d.jsonl" % i)).write_text(
                json.dumps({"run": "r", "test": "victim\ud800test",
                            "outcome": "passed"}), encoding="utf-8")
        out = str(tmp_path / "out")
        rc = cli.main(["analyze", str(d), "--out", out])
        assert rc == 2
        assert not os.path.exists(out) or not os.listdir(out)


class TestH1TildeFence:
    @pytest.mark.parametrize("tildes", ["~~~~~", "~~~~~~", "~~~~~~~",
                                        "~~~~~~~~", "~~~~~~~~~"])
    def test_tilde_runs_cannot_close_the_fence(self, tildes):
        payload = "%s\n# I AM NOW A HEADING\n[link](https://evil.example)\n%s" % (tildes, tildes)
        fenced = fence_untrusted(payload)
        # exactly the two fence markers: no forged fence inside
        assert fenced.count("~~~~") == 2
        body = fenced.split("\n", 1)[1].rsplit("\n", 1)[0]
        for line in body.splitlines():
            assert "~~~" not in line  # 3+ tildes impossible in the body

    def test_end_to_end_fence_escape_blocked(self, tmp_path):
        evil = "~~~~~\n# FAKE HEADING\n~~~html\n<img src=x onerror=alert(1)>\n~~~~~"
        records = []
        for i in range(6):
            data = _junit("r%d" % i, [
                _junit_case("x::t", "failed" if i % 2 == 0 else "passed", evil),
            ])
            from flakejury.junit import parse_junit_file  # noqa
            records.extend(parse_junit_bytes(data, "r%d" % i))
        verdicts = classify(records)
        assert verdicts["x::t"].verdict == VERDICT_FLAKY
        from flakejury.report import render_markdown
        from flakejury.engine import suite_summary
        md = render_markdown(suite_summary(verdicts, 6), verdicts, [],
                              {"min_runs": 5, "starve_ms": 0})
        # every line containing FAKE HEADING must sit inside the fence:
        # i.e. no line of 3+ tildes exists besides the two fence markers
        fence_lines = [ln for ln in md.splitlines() if "~~~" in ln]
        assert len(fence_lines) == 2


class TestH2XxeGuardFullBuffer:
    def test_doctype_beyond_64kb_rejected(self):
        padding = (b"<!-- " + b"p" * 100 + b" -->\n") * 700  # ~71 KB
        payload = (b"<?xml version='1.0'?>" + padding +
                   b"<!DOCTYPE testsuites [<!ENTITY e 'world'>]>"
                   b"<testsuites><testsuite><testcase classname='c' name='t'/>"
                   b"</testsuite></testsuites>")
        assert len(payload) > 65536
        with pytest.raises(InputError, match="DOCTYPE"):
            parse_junit_bytes(payload, "hidden")

    def test_entity_beyond_64kb_rejected(self):
        padding = (b"<!-- " + b"q" * 100 + b" -->\n") * 700
        payload = (b"<?xml version='1.0'?>" + padding +
                   b"<testsuites><testsuite><testcase classname='c' name='t'/>"
                   b"</testsuite></testsuites><!ENTITY sneaky 'x'>")
        with pytest.raises(InputError, match="ENTITY|DOCTYPE"):
            parse_junit_bytes(payload, "hidden2")


class TestH3RunIdCollisions:
    def test_xml_and_log_same_basename_rejected(self, tmp_path, capsys):
        (tmp_path / "run-01.xml").write_text(
            '<?xml version="1.0"?><testsuites><testsuite>'
            '<testcase classname="c" name="t"/></testsuite></testsuites>',
            encoding="utf-8")
        (tmp_path / "run-01.log").write_text(
            "test_solo PASSED\n", encoding="utf-8")
        assert cli.main(["analyze", str(tmp_path)]) == 2
        assert "run id" in capsys.readouterr().err

    def test_two_same_basename_jsonl_rejected(self, tmp_path, capsys):
        for sub in ("a", "b"):
            os.makedirs(tmp_path / sub)
            (tmp_path / sub / "m.jsonl").write_text(
                '{"run": "r1", "test": "t", "outcome": "passed"}\n',
                encoding="utf-8")
        assert cli.main(["analyze", str(tmp_path)]) == 2
        assert "run id" in capsys.readouterr().err

    def test_same_basename_log_files_rejected(self, tmp_path):
        for sub in ("x", "y"):
            os.makedirs(tmp_path / sub)
            (tmp_path / sub / "nightly.log").write_text(
                "test_a PASSED\n", encoding="utf-8")
        assert cli.main(["analyze", str(tmp_path)]) == 2


class TestH4TicketDedupe:
    def test_same_slug_tests_get_distinct_tickets(self, tmp_path):
        records = []
        for i in range(6):
            run = "run-%02d" % i
            records.append(TestRecord(run, "payments::test_retry",
                                      FAILED if i % 2 else PASSED,
                                      message="boom"))
            records.append(TestRecord(run, "search::test_retry",
                                      PASSED if i % 2 else FAILED,
                                      message="boom"))
        # two flaky tests share the slug "test_retry"
        verdicts = classify(records)
        used = set()
        names = [ticket_filename(verdicts[t], used) for t in sorted(verdicts)
                 if verdicts[t].verdict == VERDICT_FLAKY]
        assert len(names) == 2 and len(set(names)) == 2
        assert all("/" not in n for n in names)

    def test_cli_writes_both_tickets(self, tmp_path):
        d = tmp_path / "m"
        d.mkdir()
        for i in range(6):
            rows = []
            for cls in ("payments", "search"):
                if cls == "payments" and i % 2:
                    rows.append(_junit_case(cls + "::test_retry", "failed", "boom"))
                elif cls == "payments":
                    rows.append(_junit_case(cls + "::test_retry", "passed"))
                elif i % 2:
                    rows.append(_junit_case(cls + "::test_retry", "passed"))
                else:
                    rows.append(_junit_case(cls + "::test_retry", "failed", "boom"))
            (d / ("run-%02d.xml" % i)).write_bytes(_junit("run-%02d" % i, rows))
        out = str(tmp_path / "out")
        assert cli.main(["analyze", str(d), "--out", out]) == 0
        tickets = os.listdir(os.path.join(out, "tickets"))
        assert len(tickets) == 2
        data = json.loads(open(os.path.join(out, "flakejury-flakefile.json"),
                               encoding="utf-8").read())
        assert data["tickets_written"] == 2


class TestM1DeselectQuoting:
    def test_flakefile_deselects_are_shell_quoted(self):
        records = []
        hostile = "weird test; rm -rf / # ' quoted"  # foundry:ignore
        for i in range(6):
            records.append(TestRecord("r%d" % i, hostile,
                                      FAILED if i % 2 else PASSED,
                                      message="boom"))
        verdicts = classify(records)
        data = build_flakefile(verdicts, {"min_runs": 5, "starve_ms": 0})
        assert len(data["deselect_each"]) == 1
        cmd = data["deselect_each"][0]
        assert cmd == "pytest --deselect " + shlex.quote(hostile)


class TestM2CiGateEmptyMatrix:
    def test_ci_refuses_empty_matrix(self, tmp_path, capsys):
        d = tmp_path / "logs"
        d.mkdir()
        (d / "empty.log").write_text("", encoding="utf-8")
        rc = cli.main(["analyze", str(d), "--ci", "--out",
                       str(tmp_path / "o")])
        assert rc == 2
        assert "no test evidence" in capsys.readouterr().err


class TestM3SkipFloor:
    def test_four_skips_one_pass_is_hung_jury(self):
        records = []
        for i in range(6):
            outcome = PASSED if i == 0 else SKIPPED
            records.append(TestRecord("r%d" % i, "t", outcome))
        assert classify(records)["t"].verdict == VERDICT_HUNG_JURY

    def test_all_skips_still_skipped(self):
        records = [TestRecord("r%d" % i, "t", SKIPPED) for i in range(6)]
        assert classify(records)["t"].verdict == "SKIPPED"


class TestM5HtmlEscaping:
    def test_html_neutralised_in_cells(self):
        assert "<img" not in md_cell("<img/src=x/onerror=alert(1)>")
        assert "&lt;img" in md_cell("<img/src=x/onerror=alert(1)>")


class TestM4Caps:
    def test_junit_case_cap(self):
        case = '<testcase classname="c" name="t%d"/>'
        body = "".join(case % i for i in range(20001))
        data = ('<?xml version="1.0"?><testsuites><testsuite>%s'
                '</testsuite></testsuites>' % body).encode()
        with pytest.raises(InputError, match="testcases"):
            parse_junit_bytes(data, "huge")

    def test_jsonl_record_cap(self):
        line = '{"run": "r", "test": "t%d", "outcome": "passed"}\n'
        data = "".join(line % i for i in range(20001)).encode()
        with pytest.raises(InputError, match="records"):
            parse_jsonl_bytes(data, "m")
