"""Engine tests: statistics, verdicts, streaks, signatures, clues."""
import pytest

from flakejury import engine
from flakejury.engine import (
    wilson_ci, runs_to_trust, longest_streaks, verdict_table,
    normalize_signature, signature_id, classify, suite_summary,
    TestRecord, PASSED, FAILED, ERROR, TIMEOUT, SKIPPED,
    VERDICT_STABLE, VERDICT_FLAKY, VERDICT_FAILING, VERDICT_SKIPPED,
    VERDICT_HUNG_JURY,
)
from flakejury.errors import InputError


class TestWilson:
    def test_known_values(self):
        lo, hi = wilson_ci(0, 10)
        assert lo == 0.0
        assert hi == pytest.approx(0.2776, abs=1e-3)

    def test_all_fails(self):
        lo, hi = wilson_ci(10, 10)
        assert lo == pytest.approx(0.7224, abs=1e-3) and hi == 1.0

    def test_half(self):
        lo, hi = wilson_ci(3, 6)
        assert lo == pytest.approx(0.1876, abs=1e-3)
        assert hi == pytest.approx(0.8124, abs=1e-3)

    def test_bounds_contain_point_estimate(self):
        for n in range(1, 40):
            for k in range(0, n + 1):
                lo, hi = wilson_ci(k, n)
                p = k / n
                assert 0.0 <= lo <= p <= hi <= 1.0

    def test_monotone_upper_bound(self):
        prev = -1.0
        for k in range(0, 30):
            _lo, hi = wilson_ci(k, 30)
            assert hi >= prev
            prev = hi

    def test_rejects_bad_args(self):
        with pytest.raises(InputError):
            wilson_ci(1, 0)
        with pytest.raises(InputError):
            wilson_ci(2, 1)


class TestRunsToTrust:
    def test_half_rate(self):
        assert runs_to_trust(0.5, 10) == 5

    def test_high_rate(self):
        assert runs_to_trust(0.9, 10) == 2

    def test_smoothing_when_never_failed(self):
        # p_hat = 1/(n+1) = 1/11 -> k = ceil(log .05 / log(10/11)) = 32
        assert runs_to_trust(0.0, 10) == 32

    def test_gives_up_near_one(self):
        assert runs_to_trust(0.999, 10) is None

    def test_higher_target_needs_more_runs(self):
        assert runs_to_trust(0.1, 10, target=0.99) > runs_to_trust(0.1, 10)

    def test_capped(self):
        # p_hat tiny -> huge k -> capped at 500
        assert runs_to_trust(0.0004, 10000) == 500

    def test_bad_args(self):
        with pytest.raises(InputError):
            runs_to_trust(0.5, 0)
        with pytest.raises(InputError):
            runs_to_trust(0.5, 10, target=1.0)


class TestStreaks:
    def test_mixed(self):
        s = longest_streaks([PASSED, PASSED, FAILED, SKIPPED, PASSED,
                             FAILED, FAILED, FAILED])
        assert s == {"pass_streak": 2, "fail_streak": 3,
                     "last_outcome": FAILED}

    def test_all_skip_is_neutral(self):
        assert longest_streaks([SKIPPED, SKIPPED]) == {
            "pass_streak": 0, "fail_streak": 0, "last_outcome": None}

    def test_empty(self):
        assert longest_streaks([]) == {
            "pass_streak": 0, "fail_streak": 0, "last_outcome": None}


class TestVerdictTable:
    @pytest.mark.parametrize("total,passed,fails,expected", [
        (5, 5, 0, VERDICT_STABLE),
        (5, 0, 5, VERDICT_FAILING),
        (5, 3, 2, VERDICT_FLAKY),
        (5, 0, 0, VERDICT_SKIPPED),
        (4, 4, 0, VERDICT_HUNG_JURY),
        (4, 0, 4, VERDICT_HUNG_JURY),
        (9, 6, 3, VERDICT_FLAKY),
    ])
    def test_table(self, total, passed, fails, expected):
        assert verdict_table(total, passed + fails, passed, fails) == expected

    def test_custom_min_runs(self):
        assert verdict_table(3, 3, 3, 0, min_runs=3) == VERDICT_STABLE

    def test_rejects_inconsistent(self):
        with pytest.raises(InputError):
            verdict_table(2, 3, 1, 1)

    def test_rejects_bad_min_runs(self):
        with pytest.raises(InputError):
            verdict_table(5, 5, 5, 0, min_runs=0)


class TestSignatures:
    def test_numbers_collapse(self):
        a = "AssertionError: expected 200 got 503 for /v2/users?id=42"
        b = "AssertionError: expected 200 got 504 for /v2/users?id=99"
        assert signature_id(a) == signature_id(b)

    def test_timestamps_collapse(self):
        a = "TimeoutError at 2026-12-12T03:14:07Z after 9123ms"
        b = "TimeoutError at 2026-11-01T09:00:00Z after 1011ms"
        assert signature_id(a) == signature_id(b)

    def test_hex_and_paths_collapse(self):
        a = "crc mismatch 0xdeadbeef at /build/a/obj12.o"
        b = "crc mismatch 0xfeedface at /build/b/obj77.o"
        assert signature_id(a) == signature_id(b)

    def test_different_modes_differ(self):
        assert (signature_id("AssertionError: x != 3")
                != signature_id("TimeoutError: too slow"))

    def test_ansi_stripped(self):
        assert "\x1b" not in normalize_signature(
            "\x1b[31mred\x1b[0m error 42")

    def test_empty(self):
        assert normalize_signature("") == ""
        assert signature_id(None) == signature_id("")

    def test_deterministic(self):
        msg = "err %d" % 7
        assert signature_id(msg) == signature_id(msg)


def _rec(run, test, outcome, **kw):
    return TestRecord(run_id=run, test_id=test, outcome=outcome, **kw)


class TestClassify:
    def test_planted_matrix_verdicts(self):
        records = []
        for i in range(1, 7):
            run = "run-%02d" % i
            records.append(_rec(run, "stable::t1", PASSED))
            if i in (2, 5):
                records.append(_rec(run, "flaky::t2", FAILED, message="m 1"))
            else:
                records.append(_rec(run, "flaky::t2", PASSED))
            if i <= 3:
                records.append(_rec(run, "young::t3", PASSED))
        verdicts = classify(records, min_runs=5)
        assert verdicts["stable::t1"].verdict == VERDICT_STABLE
        assert verdicts["flaky::t2"].verdict == VERDICT_FLAKY
        assert verdicts["young::t3"].verdict == VERDICT_HUNG_JURY
        assert verdicts["flaky::t2"].rate == pytest.approx(2 / 6)
        assert verdicts["flaky::t2"].n_exec == 6
        assert verdicts["flaky::t2"].runs_to_trust_95 is not None

    def test_duplicate_record_rejected(self):
        records = [_rec("r1", "a::t", PASSED), _rec("r1", "a::t", FAILED)]
        with pytest.raises(InputError):
            classify(records)

    def test_failing_vs_flaky(self):
        records = []
        for i in range(6):
            records.append(_rec("r%d" % i, "bad::t", ERROR))
            records.append(_rec("r%d" % i, "mixed::t", PASSED if i % 2 else FAILED))
        verdicts = classify(records)
        assert verdicts["bad::t"].verdict == VERDICT_FAILING
        assert verdicts["mixed::t"].verdict == VERDICT_FLAKY
        assert verdicts["mixed::t"].rate == pytest.approx(0.5)

    def test_starved(self):
        records = []
        for i in range(6):
            dur = 9000 if i < 3 else 100
            outcome = FAILED if i < 3 else PASSED
            records.append(_rec("r%d" % i, "slow::t", outcome,
                                duration_ms=dur))
        verdicts = classify(records, starve_ms=5000)
        assert verdicts["slow::t"].verdict == VERDICT_FLAKY
        assert verdicts["slow::t"].starved is True

    def test_not_starved_without_durations(self):
        records = [_rec("r%d" % i, "t", PASSED if i % 2 else FAILED)
                   for i in range(6)]
        verdicts = classify(records, starve_ms=5000)
        assert verdicts["t"].starved is None

    def test_predecessor_clue(self):
        records = []
        layouts = {
            "r1": ["x", "a", "target"],
            "r2": ["a", "x", "target"],  # target fails when after x
        }
        for i, run in enumerate(["r%d" % k for k in range(1, 7)]):
            layout = layouts["r1"] if i % 2 == 0 else layouts["r2"]
            predecessor = "x" if i % 2 else "a"
            for pos, tid in enumerate(layout):
                if tid == "target":
                    out = FAILED if predecessor == "x" else PASSED
                    records.append(_rec(run, tid, out, position=pos))
                else:
                    records.append(_rec(run, tid, PASSED, position=pos))
        verdicts = classify(records)
        tv = verdicts["target"]
        assert tv.verdict == VERDICT_FLAKY
        assert tv.predecessor_clue is not None
        assert tv.predecessor_clue["after"] == "x"
        assert tv.predecessor_clue["failing_share"] >= 0.6

    def test_position_clue(self):
        records = []
        fail_layout = ["a", "b", "c", "d", "target", "e"]
        pass_layout = ["target", "a", "b", "c", "d", "e"]
        for i in range(8):
            layout = fail_layout if i < 4 else pass_layout
            for pos, tid in enumerate(layout):
                out = FAILED if (tid == "target" and i < 4) else PASSED
                records.append(_rec("r%d" % i, tid, out, position=pos))
        verdicts = classify(records)
        tv = verdicts["target"]
        assert tv.position_clue is not None
        assert abs(tv.position_clue["bias"]) >= 2.0

    def test_no_clues_when_order_constant(self):
        records = []
        layout = ["a", "b", "target"]
        for i in range(8):
            for pos, tid in enumerate(layout):
                out = FAILED if (tid == "target" and i % 2) else PASSED
                records.append(_rec("r%d" % i, tid, out, position=pos))
        tv = classify(records)["target"]
        assert tv.verdict == VERDICT_FLAKY
        assert tv.position_clue is None
        assert tv.predecessor_clue is None

    def test_signature_grouping_in_verdict(self):
        records = []
        for i in range(6):
            if i % 2:
                records.append(_rec("r%d" % i, "t", PASSED))
            else:
                records.append(_rec("r%d" % i, "t", FAILED,
                                    message="boom at line %d" % (10 + i)))
        tv = classify(records)["t"]
        assert len(tv.signatures) == 1
        assert tv.signatures[0][1] == 3  # count

    def test_as_dict_roundtrip_fields(self):
        records = [_rec("r%d" % i, "t", PASSED) for i in range(6)]
        d = classify(records)["t"].as_dict()
        assert d["verdict"] == VERDICT_STABLE
        assert d["ci95"][0] == 0.0
        assert 0.3 < d["ci95"][1] < 0.45  # wilson(0, 6) ~ 0.3903

    def test_first_last_run_ids(self):
        records = [_rec("r%d" % i, "t", PASSED) for i in [3, 1, 2]]
        tv = classify(records)["t"]
        assert tv.first_run == "r1" and tv.last_run == "r3"


class TestSuiteSummary:
    def test_counts_and_order(self):
        records = []
        for i in range(6):
            run = "r%d" % i
            records.append(_rec(run, "s::t", PASSED))
            records.append(_rec(run, "bad::t", FAILED))
            records.append(_rec(run, "mix_a::t", PASSED if i % 2 else FAILED))
            records.append(_rec(run, "mix_b::t", FAILED if i % 2 else PASSED))
        verdicts = classify(records)
        summary = suite_summary(verdicts, 6)
        assert summary["counts"][VERDICT_STABLE] == 1
        assert summary["counts"][VERDICT_FAILING] == 1
        assert summary["counts"][VERDICT_FLAKY] == 2
        assert summary["flake_density"] == pytest.approx(0.5)
        # both flaky tests have the same rate -> tie broken by test_id
        assert summary["flaky_order"] == ["mix_a::t", "mix_b::t"]

    def test_run_count_reported(self):
        records = [_rec("r%d" % i, "t", PASSED) for i in range(6)]
        assert suite_summary(classify(records), 6)["run_count"] == 6
