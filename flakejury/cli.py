"""flakejury.cli - command line interface.

Subcommands:
  analyze    turn a rerun matrix (JUnit XML / JSONL / pytest -v logs)
             into verdicts, reports and quarantine drafts
  demo       run the engine on the planted examples and verify the
             designed verdicts (used by CI to prove detection works)
  doctor     environment report
  selfcheck  engine invariants, guards and source hygiene

Exit codes: 0 = done (and, with --ci, suite is stable);
             1 = --ci found FLAKY or FAILING tests, or demo/selfcheck
                 detected an engine regression;
             2 = input/usage error (nothing written).
"""
import argparse
import hashlib
import os
import sys

from . import __version__
from .engine import (
    classify, suite_summary, DEFAULT_MIN_RUNS, MAX_MIN_RUNS,
    VERDICT_FLAKY, VERDICT_FAILING, VERDICT_STABLE, VERDICT_HUNG_JURY,
    VERDICT_SKIPPED,
)
from .errors import InputError
from .junit import parse_junit_file
from .jsonl import parse_jsonl_file, parse_log_file
from .quarantine import build_flakefile, render_ticket, ticket_filename
from .report import render_markdown, render_json

DEFAULT_MAX_FILES = 500
DEFAULT_MAX_TICKETS = 50
MAX_TOTAL_RECORDS = 250000

_EXTENSIONS = {
    ".xml": "junit",
    ".jsonl": "jsonl",
    ".log": "log",
    ".txt": "log",
}


def _fail_usage(message):
    sys.stderr.write("error: %s\n" % message)
    return 2


def _collect_inputs(args_list, max_files):
    """Expand files/directories into a sorted list of (path, kind)."""
    if not args_list:
        raise InputError("no inputs given - pass JUnit XML, JSONL or "
                         "pytest -v log files (or directories)")
    picked = {}
    for arg in args_list:
        if os.path.islink(arg):
            raise InputError("%s: symbolic links are not accepted" % arg)
        if os.path.isfile(arg):
            kind = _EXTENSIONS.get(os.path.splitext(arg)[1].lower())
            if not kind:
                raise InputError(
                    "%s: unsupported extension (accepted: %s)"
                    % (arg, ", ".join(sorted(_EXTENSIONS))))
            picked[os.path.abspath(arg)] = kind
        elif os.path.isdir(arg):
            for dirpath, dirnames, filenames in os.walk(arg):
                # never follow directory symlinks
                dirnames[:] = sorted(
                    d for d in dirnames
                    if not os.path.islink(os.path.join(dirpath, d)))
                for fname in sorted(filenames):
                    full = os.path.join(dirpath, fname)
                    if os.path.islink(full):
                        continue
                    kind = _EXTENSIONS.get(os.path.splitext(fname)[1].lower())
                    if kind:
                        picked[full] = kind
        else:
            raise InputError("%s: no such file or directory" % arg)
        if len(picked) > max_files:
            raise InputError("more than %d input files (raise --max-files "
                             "if this is really intended)" % max_files)
    if not picked:
        raise InputError("no usable input files found (accepted "
                         "extensions: %s)" % ", ".join(sorted(_EXTENSIONS)))
    return sorted(picked.items())


def _sha256_12(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:12]


def cmd_analyze(args):
    inputs = _collect_inputs(args.inputs, args.max_files)
    records = []
    inventory = []
    run_id_owner = {}  # run id -> first input that contributed it
    for path, kind in inputs:
        if kind == "junit":
            new = parse_junit_file(path)
            file_run_ids = {os.path.splitext(os.path.basename(path))[0]}
        elif kind == "jsonl":
            new = parse_jsonl_file(path)
            file_run_ids = set(r.run_id for r in new)
        else:
            new = parse_log_file(path)
            file_run_ids = {os.path.splitext(os.path.basename(path))[0]}
        for rid in sorted(file_run_ids):
            clash = run_id_owner.get(rid)
            if clash:
                raise InputError(
                    "two inputs map to run id %r (%s and %s) - rename one; "
                    "run ids must be unique evidence" % (rid, clash, path))
            run_id_owner[rid] = path
        records.extend(new)
        if len(records) > MAX_TOTAL_RECORDS:
            raise InputError("more than %d records across all inputs"
                             % MAX_TOTAL_RECORDS)
        inventory.append({
            "name": os.path.basename(path),
            "kind": kind,
            "sha256_12": _sha256_12(path),
        })
    inventory.sort(key=lambda item: item["name"])

    verdicts = classify(records, min_runs=args.min_runs,
                         starve_ms=args.starve_ms)
    run_ids = set(r.run_id for r in records)
    summary = suite_summary(verdicts, len(run_ids))
    thresholds = {"min_runs": args.min_runs, "starve_ms": args.starve_ms}

    out_dir = args.out
    os.makedirs(out_dir, exist_ok=True)
    tickets_dir = os.path.join(out_dir, "tickets")
    flaky = [verdicts[t] for t in summary["flaky_order"]]

    md = render_markdown(summary, verdicts, inventory, thresholds)
    with open(os.path.join(out_dir, "verdicts.md"), "w",
              encoding="utf-8") as fh:
        fh.write(md)
    js = render_json(summary, verdicts, inventory, thresholds)
    with open(os.path.join(out_dir, "verdicts.json"), "w",
              encoding="utf-8") as fh:
        fh.write(js)

    ticket_count = 0
    if args.max_tickets > 0 and flaky:
        os.makedirs(tickets_dir, exist_ok=True)
        used_names = set()
        for tv in flaky[:args.max_tickets]:
            path = os.path.join(tickets_dir, ticket_filename(tv, used_names))
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(render_ticket(tv, thresholds))
            ticket_count += 1

    flakefile = build_flakefile(verdicts, thresholds)
    flakefile["tickets_written"] = ticket_count
    flakefile["tickets_truncated"] = len(flaky) > ticket_count
    if not args.no_flakefile:
        with open(os.path.join(out_dir, "flakejury-flakefile.json"), "w",
                  encoding="utf-8") as fh:
            import json
            fh.write(json.dumps(flakefile, indent=2, sort_keys=True,
                                ensure_ascii=False) + "\n")

    counts = summary["counts"]
    if args.ci and (summary["run_count"] == 0 or summary["test_count"] == 0):
        return _fail_usage(
            "ci gate: no test evidence found - refusing to declare "
            "stability on an empty matrix")
    print("Runs analysed: %d | tests: %d" % (summary["run_count"],
                                             summary["test_count"]))
    print("FLAKY %d | FAILING %d | STABLE %d | HUNG JURY %d | SKIPPED %d"
          % (counts[VERDICT_FLAKY], counts[VERDICT_FAILING],
             counts[VERDICT_STABLE], counts[VERDICT_HUNG_JURY],
             counts[VERDICT_SKIPPED]))
    print("Reports written to %s (verdicts.md, verdicts.json%s%s)"
          % (out_dir,
             ", flakejury-flakefile.json" if not args.no_flakefile else "",
             ", tickets/" if ticket_count else ""))
    if flaky:
        print("Un-quarantine criteria (consecutive clean runs):")
        for tv in flaky:
            if tv.runs_to_trust_95 is None:
                print("  - %s: N/A (rate too high - rewrite or quarantine "
                      "long-term)" % tv.test_id)
            else:
                print("  - %s: %d" % (tv.test_id, tv.runs_to_trust_95))
    if args.ci:
        if counts[VERDICT_FLAKY] or counts[VERDICT_FAILING]:
            print("ci: suite is NOT stable (flaky or failing tests found)")
            return 1
        print("ci: suite is stable")
    return 0


PLANTED_EXPECTATIONS = {
    "checkout::test_full_flow": VERDICT_STABLE,
    "payments::test_retry_backoff": VERDICT_FLAKY,
    "search::test_fuzzy_match": VERDICT_FLAKY,
    "legacy::test_import_legacy": VERDICT_FAILING,
    "auth::test_new_login_flow": VERDICT_HUNG_JURY,
    "windows::test_registry_keys": VERDICT_SKIPPED,
    "reports::test_export_pdf": VERDICT_FLAKY,
    "i18n::test_unicode_\u540d\u524d\u30ec\u30dd\u30fc\u30c8": VERDICT_STABLE,
}


def _repo_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def cmd_demo(args):
    matrix = os.path.join(_repo_root(), "examples", "matrix-junit")
    jsonl = os.path.join(_repo_root(), "examples", "demo-matrix.jsonl")
    log = os.path.join(_repo_root(), "examples", "demo-run.log")
    if not os.path.isdir(matrix):
        raise InputError("examples/matrix-junit not found - run from the "
                         "repository root")
    verdicts = {}
    summary = None
    thresholds = {"min_runs": 5, "starve_ms": 5000}
    inventory = []
    records = []
    for fname in sorted(os.listdir(matrix)):
        if not fname.endswith(".xml"):
            continue
        path = os.path.join(matrix, fname)
        records.extend(parse_junit_file(path))
        inventory.append({"name": fname, "kind": "junit",
                          "sha256_12": _sha256_12(path)})
    verdicts = classify(records, min_runs=5, starve_ms=5000)
    summary = suite_summary(verdicts, len(set(r.run_id for r in records)))

    problems = []
    for test_id, want in PLANTED_EXPECTATIONS.items():
        got = verdicts[test_id].verdict if test_id in verdicts else "MISSING"
        if got != want:
            problems.append("%s: got %s, expected %s" % (test_id, got, want))
    search = verdicts.get("search::test_fuzzy_match")
    if not search or search.starved is not True:
        problems.append("search::test_fuzzy_match: starved tag missing")
    reports = verdicts.get("reports::test_export_pdf")
    if not reports or not reports.predecessor_clue:
        problems.append("reports::test_export_pdf: predecessor clue missing")
    else:
        after = reports.predecessor_clue.get("after")
        if after != "legacy::test_import_legacy":
            problems.append("reports clue points at %r" % after)

    out_dir = args.out
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(os.path.join(out_dir, "tickets"), exist_ok=True)
    with open(os.path.join(out_dir, "verdicts.md"), "w",
              encoding="utf-8") as fh:
        fh.write(render_markdown(summary, verdicts, inventory, thresholds))
    with open(os.path.join(out_dir, "verdicts.json"), "w",
              encoding="utf-8") as fh:
        fh.write(render_json(summary, verdicts, inventory, thresholds))
    flakefile = build_flakefile(verdicts, thresholds)
    written = 0
    used_names = set()
    for test_id in summary["flaky_order"]:
        tv = verdicts[test_id]
        with open(os.path.join(out_dir, "tickets", ticket_filename(tv, used_names)),
                  "w", encoding="utf-8") as fh:
            fh.write(render_ticket(tv, thresholds))
        written += 1
    flakefile["tickets_written"] = written
    flakefile["tickets_truncated"] = False
    import json as _json
    with open(os.path.join(out_dir, "flakejury-flakefile.json"), "w",
              encoding="utf-8") as fh:
        fh.write(_json.dumps(flakefile, indent=2, sort_keys=True,
                             ensure_ascii=False) + "\n")

    # demo also parses the two other input formats, proving end-to-end
    # support, but the verdict assertions live on the JUnit matrix.
    if os.path.isfile(jsonl):
        parse_jsonl_file(jsonl)
    if os.path.isfile(log):
        parse_log_file(log)

    if problems:
        for p in problems:
            sys.stderr.write("demo mismatch: %s\n" % p)
        return 1
    print("Demo verdicts match the planted expectations "
          "(%d flaky, %d failing, %d stable)." %
          (summary["counts"][VERDICT_FLAKY],
           summary["counts"][VERDICT_FAILING],
           summary["counts"][VERDICT_STABLE]))
    print("Demo reports + %d tickets written to %s" % (written, out_dir))
    return 0


def cmd_doctor(args):
    print("flakejury %s doctor" % __version__)
    print("python: %s" % sys.version.split()[0])
    print("platform: %s" % sys.platform)
    print("stdlib-only engine: yes (no runtime dependencies)")
    print("caps: max input files %d, 20 MB per file, %d tests, %d runs"
          % (DEFAULT_MAX_FILES, 50000, 5000))
    examples = os.path.join(_repo_root(), "examples")
    print("examples present: %s" % os.path.isdir(examples))
    print("network use: none - flakejury works fully offline")
    return 0


def cmd_selfcheck(args):
    from .selfcheck import run_selfcheck
    return run_selfcheck()


def build_parser():
    parser = argparse.ArgumentParser(
        prog="flakejury",
        description="The statistical jury for flaky tests: rerun matrices "
                    "in, evidence-backed verdicts out.")
    parser.add_argument("--version", action="version",
                        version="flakejury %s" % __version__)
    sub = parser.add_subparsers(dest="command")

    p_an = sub.add_parser("analyze", help="analyse a rerun matrix")
    p_an.add_argument("inputs", nargs="+",
                      help="JUnit XML / JSONL / pytest -v log files or "
                           "directories")
    p_an.add_argument("--out", default="output",
                      help="output directory (default: output)")
    p_an.add_argument("--min-runs", type=int, default=DEFAULT_MIN_RUNS,
                      help="runs of evidence needed for a real verdict "
                           "(default: %d)" % DEFAULT_MIN_RUNS)
    p_an.add_argument("--starve-ms", type=int, default=0,
                      help="flag tests whose failing runs mostly exceed "
                           "this duration in ms (default: off)")
    p_an.add_argument("--max-files", type=int, default=DEFAULT_MAX_FILES)
    p_an.add_argument("--max-tickets", type=int, default=DEFAULT_MAX_TICKETS,
                      help="ticket drafts to write (0 disables, "
                           "default: %d)" % DEFAULT_MAX_TICKETS)
    p_an.add_argument("--no-flakefile", action="store_true",
                      help="skip writing flakejury-flakefile.json")
    p_an.add_argument("--ci", action="store_true",
                      help="exit 1 if any FLAKY or FAILING test is found")
    p_an.set_defaults(func=cmd_analyze)

    p_demo = sub.add_parser("demo", help="run the planted demo matrix")
    p_demo.add_argument("--out", default="output",
                        help="output directory (default: output)")
    p_demo.set_defaults(func=cmd_demo)

    p_doc = sub.add_parser("doctor", help="environment report")
    p_doc.set_defaults(func=cmd_doctor)

    p_sc = sub.add_parser("selfcheck", help="engine invariants")
    p_sc.set_defaults(func=cmd_selfcheck)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        parser.print_help()
        return 2
    if getattr(args, "command", None) == "analyze":
        if not 1 <= args.min_runs <= MAX_MIN_RUNS:
            return _fail_usage("--min-runs must be in [1, %d]" % MAX_MIN_RUNS)
        if args.max_files < 1 or args.max_tickets < 0:
            return _fail_usage("--max-files/--max-tickets out of range")
        if args.starve_ms < 0:
            return _fail_usage("--starve-ms must be >= 0")
    try:
        return args.func(args)
    except InputError as exc:
        return _fail_usage(str(exc))
    except UnicodeEncodeError as exc:
        return _fail_usage("unencodable content in input: %s" % exc)
    except OSError as exc:
        return _fail_usage("filesystem error: %s" % exc)
