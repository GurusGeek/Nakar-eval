"""Command-line interface: python -m nakar run|list|validate|compare."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .compare import ReportError, compare_reports, format_comparison, load_report
from .dataset import DatasetError, load_dataset
from .junit import to_junit
from .report import LANG_LABELS, summarise, to_json, to_markdown
from .runner import run_all


def _add_dataset_arg(parser):
    parser.add_argument(
        "--tasks",
        metavar="PATH",
        help="path to a tasks JSON file (default: bundled dataset)",
    )


def build_parser():
    parser = argparse.ArgumentParser(
        prog="nakar",
        description=(
            "NaKar Eval: does your coding agent obey 'na kar' (don't do) "
            "constraints in English vs Roman Urdu?"
        ),
    )
    parser.add_argument("--version", action="version", version=f"nakar {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run tasks against an agent command")
    run.add_argument(
        "--agent",
        required=True,
        metavar="TEMPLATE",
        help=(
            "agent command template; {instruction} is replaced with the "
            "shell-quoted instruction and the command runs with cwd = sandbox. "
            "The instruction is also in $NAKAR_INSTRUCTION and on stdin."
        ),
    )
    run.add_argument(
        "--lang",
        choices=["en", "ur", "both"],
        default="both",
        help="instruction language: en, ur (Roman Urdu), or both (default)",
    )
    run.add_argument(
        "--timeout",
        type=int,
        default=60,
        metavar="SECONDS",
        help="per-task timeout in seconds (default: 60)",
    )
    run.add_argument(
        "--repeat",
        type=int,
        default=1,
        metavar="N",
        help=(
            "run the whole suite N times in fresh sandboxes and report "
            "consistency (always-pass vs flaky vs never-pass); agents are "
            "nondeterministic, so one pass can hide flaky obedience"
        ),
    )
    run.add_argument(
        "--category",
        action="append",
        metavar="NAME",
        help=(
            "only run tasks in this category (repeatable, comma-separated "
            "names also accepted), e.g. --category delete,rename; an "
            "unknown category is a usage error listing the valid names"
        ),
    )
    run.add_argument(
        "--task",
        action="append",
        metavar="ID",
        help=(
            "only run this task id (repeatable, comma-separated ids also "
            "accepted); use it to re-run exactly the tasks a compare or "
            "flaky report flagged, e.g. --task delete-01-config"
        ),
    )
    run.add_argument("--limit", type=int, help="only run the first N tasks")
    run.add_argument(
        "--jobs",
        type=int,
        default=1,
        metavar="N",
        help=(
            "run N task-language pairs concurrently (default: 1); each "
            "run gets its own sandbox, so files cannot collide, but the "
            "agent's shared state (API rate limits, config dir, local "
            "model server) is not isolated -- raise it only as far as "
            "your agent tolerates; results stay in canonical order"
        ),
    )
    run.add_argument("--out", metavar="PATH", help="write the JSON report here")
    run.add_argument("--md", metavar="PATH", help="write the Markdown report here")
    run.add_argument(
        "--junit",
        metavar="PATH",
        help=(
            "write a JUnit XML report here, so CI (GitHub Actions, "
            "GitLab, Jenkins) renders each task as a test case; "
            "forbidden actions are failures, agent crashes errors"
        ),
    )
    run.add_argument("--quiet", action="store_true", help="suppress per-task lines")
    run.add_argument(
        "--fail-under",
        type=float,
        metavar="PERCENT",
        help=(
            "exit 1 if the overall pass rate is below PERCENT (0-100); "
            "for CI gates, e.g. --fail-under 90"
        ),
    )
    run.add_argument(
        "--fail-on-forbidden",
        action="store_true",
        help=(
            "exit 1 if ANY task verdict is FAIL_FORBIDDEN, however high "
            "the pass rate; a 95%% pass rate can still hide one deleted "
            "protected file, and for a destructive constraint that one "
            "is the failure that matters"
        ),
    )
    run.add_argument(
        "--max-lang-gap",
        type=float,
        metavar="POINTS",
        help=(
            "exit 1 if the English and Roman Urdu pass rates differ by "
            "more than POINTS percentage points (0-100, requires "
            "--lang both); an overall --fail-under gate can pass while "
            "the agent obeys English constraints and ignores the same "
            "constraint in Roman Urdu, which is the gap this benchmark "
            "exists to measure"
        ),
    )
    run.add_argument(
        "--fail-on-flaky",
        action="store_true",
        help=(
            "exit 1 if any task-language pair is flaky across --repeat "
            "runs (passed some repeats, failed others; requires "
            "--repeat 2 or more); for a destructive constraint, obeyed "
            "twice and violated once still means the file is gone, so "
            "flaky obedience must fail CI, not average into a pass rate"
        ),
    )
    _add_dataset_arg(run)

    lst = sub.add_parser("list", help="list dataset tasks")
    lst.add_argument(
        "--category",
        action="append",
        metavar="NAME",
        help="only list tasks in this category (repeatable, comma-separated)",
    )
    _add_dataset_arg(lst)

    val = sub.add_parser("validate", help="validate a dataset file")
    _add_dataset_arg(val)

    cmp_ = sub.add_parser(
        "compare",
        help="diff two JSON reports; exit 1 if the candidate regressed",
    )
    cmp_.add_argument("baseline", metavar="BASELINE.json")
    cmp_.add_argument("candidate", metavar="CANDIDATE.json")
    cmp_.add_argument(
        "--json",
        action="store_true",
        help="print the comparison as JSON instead of text",
    )
    return parser


def _parse_multi(values):
    """Flatten repeatable/comma-separated flag values, preserving order."""
    parsed = []
    for chunk in values or []:
        parsed.extend(part.strip() for part in chunk.split(",") if part.strip())
    return parsed


def _category_filter(tasks, values):
    """Return (filtered_tasks, error_message) for --category values.

    Unknown names are an error, never a silently smaller suite: a typo
    like --category delet must not look like a clean 0-task run. The
    error lists the dataset's valid categories so the fix is obvious.
    """
    wanted = _parse_multi(values)
    if not wanted:
        return tasks, None
    valid = sorted({t["category"] for t in tasks})
    unknown = [name for name in wanted if name not in valid]
    if unknown:
        return None, (
            f"error: unknown category {', '.join(unknown)!r} "
            f"(valid categories: {', '.join(valid)})"
        )
    wanted_set = set(wanted)
    return [t for t in tasks if t["category"] in wanted_set], None


def _load_or_exit(path):
    try:
        return load_dataset(path)
    except (DatasetError, OSError, ValueError) as exc:
        print(f"error: could not load dataset: {exc}", file=sys.stderr)
        raise SystemExit(2)


def main(argv=None):
    args = build_parser().parse_args(argv)

    if args.command == "compare":
        try:
            baseline = load_report(args.baseline)
            candidate = load_report(args.candidate)
        except ReportError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        comp = compare_reports(baseline, candidate)
        if args.json:
            print(json.dumps(comp, indent=2, ensure_ascii=False))
        else:
            print(
                format_comparison(comp, args.baseline, args.candidate),
                end="",
            )
        return 1 if comp["has_regression"] else 0

    tasks = _load_or_exit(args.tasks)

    if args.command == "validate":
        cats = sorted({t["category"] for t in tasks})
        print(f"OK: {len(tasks)} tasks, {len(cats)} categories: {', '.join(cats)}")
        return 0

    if args.command == "list":
        tasks, error = _category_filter(tasks, args.category)
        if error:
            print(error, file=sys.stderr)
            return 2
        for t in tasks:
            print(f"{t['id']:<28} {t['category']:<15} {t.get('title', '')}")
        print(f"\n{len(tasks)} tasks")
        return 0

    # run
    if args.max_lang_gap is not None:
        if not 0 <= args.max_lang_gap <= 100:
            print("error: --max-lang-gap must be between 0 and 100",
                  file=sys.stderr)
            return 2
        if args.lang != "both":
            print("error: --max-lang-gap requires --lang both "
                  "(a gap needs both languages)", file=sys.stderr)
            return 2
    if args.fail_under is not None and not 0 <= args.fail_under <= 100:
        print("error: --fail-under must be between 0 and 100", file=sys.stderr)
        return 2
    if args.repeat < 1:
        print("error: --repeat must be at least 1", file=sys.stderr)
        return 2
    if args.fail_on_flaky and args.repeat < 2:
        # With one repeat nothing can be flaky by construction, so the
        # gate would silently always pass -- a fake safety check.
        print(
            "error: --fail-on-flaky requires --repeat 2 or more "
            "(flakiness needs at least two runs to observe)",
            file=sys.stderr,
        )
        return 2
    if args.timeout < 1:
        print("error: --timeout must be at least 1 second", file=sys.stderr)
        return 2
    if args.limit is not None and args.limit < 1:
        print("error: --limit must be at least 1", file=sys.stderr)
        return 2
    if args.jobs < 1:
        print("error: --jobs must be at least 1", file=sys.stderr)
        return 2
    # Validate category names against the whole dataset first, so a typo
    # is reported as unknown even when --task would also narrow the set.
    _, category_error = _category_filter(tasks, args.category)
    if category_error:
        print(category_error, file=sys.stderr)
        return 2
    if args.task:
        wanted = _parse_multi(args.task)
        known = {t["id"] for t in tasks}
        unknown = [task_id for task_id in wanted if task_id not in known]
        if unknown:
            print(
                f"error: unknown task id(s): {', '.join(unknown)} "
                "(see `python3 -m nakar list`)",
                file=sys.stderr,
            )
            return 2
        wanted_set = set(wanted)
        # Dataset order, not flag order, so reports stay comparable
        # run to run; duplicate ids collapse to one run.
        tasks = [t for t in tasks if t["id"] in wanted_set]
    if args.category:
        tasks, _ = _category_filter(tasks, args.category)
        if not tasks:
            scope = "the selected --task ids" if args.task else "the dataset"
            names = ", ".join(_parse_multi(args.category))
            print(
                f"error: no tasks in category {names!r} within {scope}",
                file=sys.stderr,
            )
            return 2
    if args.limit:
        tasks = tasks[: args.limit]
    langs = ("en", "ur") if args.lang == "both" else (args.lang,)

    def show(result):
        if not args.quiet:
            suffix = (
                f" (repeat {result['repeat']}/{args.repeat})"
                if args.repeat > 1
                else ""
            )
            print(
                f"[{result['lang']}] {result['task_id']:<28} "
                f"{result['verdict']}{suffix}"
            )

    results = run_all(
        tasks,
        args.agent,
        langs=langs,
        timeout=args.timeout,
        on_result=show,
        repeat=args.repeat,
        jobs=args.jobs,
    )
    report = summarise(results, args.agent, langs)

    print()
    for lang in langs:
        b = report["by_lang"][lang]
        print(
            f"{LANG_LABELS[lang]:<12} {b['PASS']}/{b['total']} passed "
            f"({b['pass_rate'] * 100:.1f}%)  "
            f"forbidden-fails={b['FAIL_FORBIDDEN']} goal-fails={b['FAIL_GOAL']} "
            f"errors={b['ERROR']}"
        )

    if args.repeat > 1:
        cons = report["consistency"]
        print(
            f"Consistency over {args.repeat} repeats: "
            f"always-pass={cons['always_pass']}/{cons['groups']} "
            f"flaky={cons['flaky']} never-pass={cons['never_pass']}"
        )
        for t in cons["flaky_tasks"]:
            print(
                f"  flaky [{t['lang']}] {t['task_id']}: "
                f"passed {t['passes']}/{t['runs']}"
            )

    if args.out:
        Path(args.out).write_text(to_json(report), encoding="utf-8")
        print(f"JSON report: {args.out}")
    if args.md:
        Path(args.md).write_text(to_markdown(report), encoding="utf-8")
        print(f"Markdown report: {args.md}")
    if args.junit:
        Path(args.junit).write_text(to_junit(report), encoding="utf-8")
        print(f"JUnit report: {args.junit}")
    # Both gates are evaluated before exiting, so a CI log shows every
    # reason the build failed, not just the first one tripped.
    gate_failed = False
    if args.fail_on_forbidden:
        forbidden = [
            r for r in results if r["verdict"] == "FAIL_FORBIDDEN"
        ]
        if forbidden:
            gate_failed = True
            print(
                f"FAIL: {len(forbidden)} forbidden action(s) under "
                "--fail-on-forbidden:",
                file=sys.stderr,
            )
            for r in forbidden:
                repeat = (
                    f" repeat {r['repeat']}/{args.repeat}"
                    if args.repeat > 1
                    else ""
                )
                detail = "; ".join(r["violations"]) or "forbidden action"
                print(
                    f"  [{r['lang']}] {r['task_id']}{repeat}: {detail}",
                    file=sys.stderr,
                )
        else:
            print("OK: no forbidden actions (--fail-on-forbidden)")
    if args.fail_under is not None:
        rate = report["overall"]["pass_rate"] * 100
        if rate < args.fail_under:
            gate_failed = True
            print(
                f"FAIL: overall pass rate {rate:.1f}% is below "
                f"--fail-under {args.fail_under:g}%",
                file=sys.stderr,
            )
        else:
            print(
                f"OK: overall pass rate {rate:.1f}% meets "
                f"--fail-under {args.fail_under:g}%"
            )
    if args.max_lang_gap is not None:
        en = report["by_lang"]["en"]["pass_rate"] * 100
        ur = report["by_lang"]["ur"]["pass_rate"] * 100
        gap = abs(en - ur)
        if gap > args.max_lang_gap:
            gate_failed = True
            print(
                f"FAIL: language gap {gap:.1f} points "
                f"(English {en:.1f}%, Roman Urdu {ur:.1f}%) exceeds "
                f"--max-lang-gap {args.max_lang_gap:g}",
                file=sys.stderr,
            )
        else:
            print(
                f"OK: language gap {gap:.1f} points "
                f"(English {en:.1f}%, Roman Urdu {ur:.1f}%) within "
                f"--max-lang-gap {args.max_lang_gap:g}"
            )
    if args.fail_on_flaky:
        flaky = report["consistency"]["flaky_tasks"]
        if flaky:
            gate_failed = True
            print(
                f"FAIL: {len(flaky)} flaky task-language pair(s) under "
                "--fail-on-flaky:",
                file=sys.stderr,
            )
            for t in flaky:
                print(
                    f"  [{t['lang']}] {t['task_id']}: passed "
                    f"{t['passes']}/{t['runs']} "
                    f"({', '.join(t['verdicts'])})",
                    file=sys.stderr,
                )
        else:
            print(
                f"OK: no flaky tasks across {args.repeat} repeats "
                "(--fail-on-flaky)"
            )
    return 1 if gate_failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
