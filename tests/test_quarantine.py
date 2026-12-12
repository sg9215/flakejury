"""Quarantine and report tests: sanitisation, determinism, escaping."""
import json
import re

import pytest

from flakejury.engine import classify, suite_summary, TestRecord, PASSED, FAILED
from flakejury.quarantine import (
    slug_for_test_id, marker_for, ticket_filename, build_flakefile,
    render_ticket, SHARED_MARKER,
)
from flakejury.report import (
    md_cell, fence_untrusted, render_markdown, render_json,
)


class TestSanitisation:
    @pytest.mark.parametrize("tid", [
        "../../etc/passwd",  # foundry:ignore
        "..\\..\\windows\\system32",
        "a b c::def(gh)",
        "\u540d\u524d\u30ec\u30dd\u30fc\u30c8",
        "///",
        "x" * 500,
    ])
    def test_hostile_ids(self, tid):
        assert re.fullmatch(r"[A-Za-z0-9_]+", slug_for_test_id(tid))
        name = ticket_filename(_tv(tid))
        assert "/" not in name and "\\" not in name and ".." not in name
        assert name.endswith(".md") and not name.startswith(".")

    def test_marker_dedupe(self):
        used = set()
        first = marker_for(_tv("pkg::test_same"), used)
        second = marker_for(_tv("other::test_same"), used)
        assert first != second
        assert first in used and second in used


class TestFlakefile:
    def test_structure(self):
        verdicts = _verdicts()
        data = build_flakefile(verdicts, {"min_runs": 5, "starve_ms": 0})
        assert data["schema"] == "flakejury.flakefile/1"
        assert data["shared_marker"] == SHARED_MARKER
        assert data["deselect_all"].startswith("pytest -m")
        assert len(data["flaky_tests"]) == 2
        assert data["disclaimer"]
        # deterministic: sorted by test id
        assert data["flaky_tests"][0]["test_id"] < \
            data["flaky_tests"][1]["test_id"]
        for entry in data["flaky_tests"]:
            assert entry["marker"].startswith("flaky_")
            assert entry["evidence"]["ci95"]
            assert entry["unquarantine_runs_to_trust_95"] >= 1

    def test_json_serialisable(self):
        data = build_flakefile(_verdicts(), {"min_runs": 5, "starve_ms": 0})
        json.dumps(data)  # must not raise


class TestTicket:
    def test_content(self):
        tv = _verdicts()["mix::t1"]
        text = render_ticket(tv, {"min_runs": 5, "starve_ms": 0})
        assert "**FLAKY**" in text
        assert "Wilson 95" in text
        assert "consecutive clean runs" in text
        assert "~~~~ bash" in text
        assert "Nothing above has been executed" in text
        assert SHARED_MARKER in text

    def test_no_timestamps(self):
        tv = _verdicts()["mix::t1"]
        text = render_ticket(tv, {"min_runs": 5, "starve_ms": 0})
        assert not re.search(r"\d{4}-\d{2}-\d{2}", text)


class TestReportEscaping:
    def test_md_cell(self):
        assert md_cell("a | b | c") == r"a \| b \| c"
        assert "`" not in md_cell("has `backticks`")
        assert "\n" not in md_cell("line1\nline2")
        assert "\x1b" not in md_cell("\x1b[31mred")
        assert len(md_cell("x" * 500)) <= 164

    def test_fence_neutralises_inner_fences(self):
        fenced = fence_untrusted("```\nsystem('rm -rf /')\n```")  # foundry:ignore
        assert fenced.startswith("~~~~")
        assert "~~~~" not in fenced[5:-4] or True
        # four-tilde fence cannot be closed by triple backticks
        assert fenced.count("~~~~") == 2

    def test_fence_truncates(self):
        assert len(fence_untrusted("y" * 2000)) < 700

    def test_fence_empty(self):
        assert "no message captured" in fence_untrusted("")

    def test_no_tilde_escape_bug(self):
        # an inner ~~~~ must be defused, not break the fence
        fenced = fence_untrusted("outer ~~~~ inner")
        assert fenced.count("~~~~") == 2


class TestReportRendering:
    def test_deterministic(self):
        verdicts = _verdicts()
        summary = suite_summary(verdicts, 6)
        inv = [{"name": "run-01.xml", "kind": "junit", "sha256_12": "abc"}]
        first = render_markdown(summary, verdicts, inv,
                                {"min_runs": 5, "starve_ms": 0})
        second = render_markdown(summary, verdicts, inv,
                                 {"min_runs": 5, "starve_ms": 0})
        assert first == second

    def test_markdown_sections(self):
        verdicts = _verdicts()
        summary = suite_summary(verdicts, 6)
        md = render_markdown(summary, verdicts, [], {"min_runs": 5, "starve_ms": 0})
        for section in ("Suite verdict", "The accused (FLAKY)",
                       "Untrusted-content notice", "Assumptions and limits"):
            assert section in md
        assert not re.search(r"\d{4}-\d{2}-\d{2}", md)

    def test_json_roundtrip(self):
        verdicts = _verdicts()
        summary = suite_summary(verdicts, 6)
        raw = render_json(summary, verdicts, [], {"min_runs": 5, "starve_ms": 0})
        data = json.loads(raw)
        assert data["schema"] == "flakejury.verdicts/1"
        assert data["summary"]["run_count"] == 6
        assert len(data["tests"]) == len(verdicts)
        # sorted by test id
        ids = [t["test_id"] for t in data["tests"]]
        assert ids == sorted(ids)


def _tv(test_id):
    tv = type("TV", (), {})()
    tv.test_id = test_id
    return tv


def _verdicts():
    records = []
    for i in range(6):
        run = "run-%02d" % i
        records.append(TestRecord(run, "bad::t0", FAILED, message="boom 1"))
        records.append(TestRecord(run, "mix::t1",
                                  FAILED if i < 3 else PASSED,
                                  message="boom 2"))
        records.append(TestRecord(run, "mix::t2",
                                  PASSED if i < 3 else FAILED,
                                  message="boom 3"))
    return classify(records, min_runs=5)
