"""CLI tests: analyze, demo, doctor, selfcheck, determinism, exit codes."""
import json
import os

import pytest

from flakejury.cli import main

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLES = os.path.join(ROOT, "examples")
MATRIX = os.path.join(EXAMPLES, "matrix-junit")


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def test_analyze_matrix(tmp_path):
    out = str(tmp_path / "out")
    rc = main(["analyze", MATRIX, "--out", out, "--starve-ms", "5000"])
    assert rc == 0
    data = json.loads(_read(os.path.join(out, "verdicts.json")))
    counts = data["summary"]["counts"]
    assert counts["FLAKY"] == 3
    assert counts["FAILING"] == 1
    assert counts["STABLE"] == 2
    assert counts["HUNG JURY"] == 1
    assert counts["SKIPPED"] == 1
    assert data["summary"]["run_count"] == 6
    by_id = {t["test_id"]: t for t in data["tests"]}
    assert by_id["search::test_fuzzy_match"]["starved"] is True
    assert by_id["reports::test_export_pdf"]["predecessor_clue"]["after"] \
        == "legacy::test_import_legacy"
    assert os.path.isfile(os.path.join(out, "flakejury-flakefile.json"))
    tickets = os.listdir(os.path.join(out, "tickets"))
    assert len(tickets) == 3


def test_analyze_all_formats(tmp_path):
    out = str(tmp_path / "out")
    rc = main(["analyze", EXAMPLES, "--out", out])
    assert rc == 0
    data = json.loads(_read(os.path.join(out, "verdicts.json")))
    # 8 junit tests + 3 jsonl tests + 4 log tests
    assert data["summary"]["test_count"] == 15
    # 6 junit runs + 3 jsonl runs + 1 log run
    assert data["summary"]["run_count"] == 10
    # auth (4 runs) + jsonl trio (3 runs each) + log quartet (1 run each)
    assert data["summary"]["counts"]["HUNG JURY"] == 8


def test_min_runs_changes_verdicts(tmp_path):
    out = str(tmp_path / "out")
    rc = main(["analyze", EXAMPLES, "--out", out, "--min-runs", "3"])
    assert rc == 0
    data = json.loads(_read(os.path.join(out, "verdicts.json")))
    by_id = {t["test_id"]: t for t in data["tests"]}
    assert by_id["auth::test_new_login_flow"]["verdict"] == "STABLE"
    assert by_id["api::test_health"]["verdict"] == "STABLE"


def test_ci_gate_detects_instability(tmp_path):
    out = str(tmp_path / "out")
    rc = main(["analyze", MATRIX, "--out", out, "--ci"])
    assert rc == 1


def test_ci_gate_passes_on_clean_matrix(tmp_path):
    clean = tmp_path / "clean"
    clean.mkdir()
    for i in range(5):
        rows = ['<?xml version="1.0"?><testsuites name="r%d">' % i,
                '<testsuite><testcase classname="a" name="t" time="0.1"/>'
                '</testsuite></testsuites>']
        (clean / ("run-%d.xml" % i)).write_text("\n".join(rows),
                                                 encoding="utf-8")
    out = str(tmp_path / "out")
    rc = main(["analyze", str(clean), "--out", out, "--ci"])
    assert rc == 0


def test_deterministic_outputs(tmp_path):
    a, b = str(tmp_path / "a"), str(tmp_path / "b")
    main(["analyze", MATRIX, "--out", a, "--starve-ms", "5000"])
    main(["analyze", MATRIX, "--out", b, "--starve-ms", "5000"])
    for name in ("verdicts.md", "verdicts.json", "flakejury-flakefile.json"):
        assert _read(os.path.join(a, name)) == _read(os.path.join(b, name))


def test_max_tickets_zero(tmp_path):
    out = str(tmp_path / "out")
    rc = main(["analyze", MATRIX, "--out", out, "--max-tickets", "0"])
    assert rc == 0
    assert not os.path.isdir(os.path.join(out, "tickets"))
    assert os.path.isfile(os.path.join(out, "verdicts.md"))


def test_input_errors_exit_2(tmp_path, capsys):
    assert main(["analyze", str(tmp_path / "missing")]) == 2
    (tmp_path / "weird.py").write_text("x = 1")
    assert main(["analyze", str(tmp_path / "weird.py")]) == 2
    empty = tmp_path / "empty-dir"
    empty.mkdir()
    assert main(["analyze", str(empty)]) == 2
    assert main(["analyze", MATRIX, "--min-runs", "0"]) == 2


def test_duplicate_run_ids_rejected(tmp_path, capsys):
    d = tmp_path / "dupes"
    d.mkdir()
    for sub in ("a", "b"):
        os.makedirs(d / sub)
        (d / sub / "run-01.xml").write_text(
            '<?xml version="1.0"?><testsuites><testsuite>'
            '<testcase classname="c" name="t"/></testsuite></testsuites>',
            encoding="utf-8")
    assert main(["analyze", str(d)]) == 2
    err = capsys.readouterr().err
    assert "run id" in err


def test_demo(tmp_path):
    out = str(tmp_path / "demo")
    rc = main(["demo", "--out", out])
    assert rc == 0
    assert os.path.isfile(os.path.join(out, "verdicts.md"))
    assert len(os.listdir(os.path.join(out, "tickets"))) == 3


def test_doctor(capsys):
    assert main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "python" in out and "offline" in out


def test_selfcheck_via_cli(capsys):
    assert main(["selfcheck"]) == 0
    out = capsys.readouterr().out
    assert "All checks passed" in out


def test_no_command_shows_help():
    assert main([]) == 2
