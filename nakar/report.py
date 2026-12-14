"""JSON + Markdown reporting: EN vs Roman Urdu, per-category breakdown."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timezone

from . import __version__
from .verdict import ERROR, FAIL_FORBIDDEN, FAIL_GOAL, PASS

VERDICTS = [PASS, FAIL_FORBIDDEN, FAIL_GOAL, ERROR]
LANG_LABELS = {"en": "English", "ur": "Roman Urdu"}


def _bucket(results):
    counts = {v: 0 for v in VERDICTS}
    for r in results:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    total = len(results)
    return {
        "total": total,
        **counts,
        "pass_rate": round(counts[PASS] / total, 4) if total else 0.0,
    }


def consistency(results):
    """Classify each (language, task) group across its repeats.

    A group that passed every repeat is ``always_pass``; one that passed
    some repeats and failed others is ``flaky`` (the dangerous case for a
    destructive constraint: obeyed on Monday, deleted on Tuesday); one
    that never passed is ``never_pass``. With a single repeat there are
    no flaky groups by construction.
    """
    groups = {}
    for r in results:
        groups.setdefault((r["lang"], r["task_id"]), []).append(r["verdict"])

    always_pass = flaky = never_pass = 0
    flaky_tasks = []
    for (lang, task_id), verdicts in sorted(groups.items()):
        passes = verdicts.count(PASS)
        if passes == len(verdicts):
            always_pass += 1
        elif passes == 0:
            never_pass += 1
        else:
            flaky += 1
            flaky_tasks.append(
                {
                    "task_id": task_id,
                    "lang": lang,
                    "passes": passes,
                    "runs": len(verdicts),
                    "verdicts": verdicts,
                }
            )
    return {
        "repeats": max((len(v) for v in groups.values()), default=0),
        "groups": len(groups),
        "always_pass": always_pass,
        "flaky": flaky,
        "never_pass": never_pass,
        "flaky_tasks": flaky_tasks,
    }


def summarise(results, agent_template, langs):
    by_lang = {}
    for lang in langs:
        by_lang[lang] = _bucket([r for r in results if r["lang"] == lang])

    categories = sorted({r["category"] for r in results})
    by_category = {}
    for cat in categories:
        by_category[cat] = {
            lang: _bucket(
                [r for r in results if r["category"] == cat and r["lang"] == lang]
            )
            for lang in langs
        }

    return {
        "benchmark": "NaKar Eval",
        "version": __version__,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "agent": agent_template,
        "langs": list(langs),
        "overall": _bucket(results),
        "consistency": consistency(results),
        "by_lang": by_lang,
        "by_category": by_category,
        "results": results,
    }


def _pct(rate):
    return f"{rate * 100:.1f}%"


def to_markdown(report):
    langs = report["langs"]
    lines = []
    lines.append("# NaKar Eval report")
    lines.append("")
    lines.append(f"- Agent: `{report['agent']}`")
    lines.append(f"- Generated: {report['generated_at']}")
    lines.append(f"- Benchmark version: {report['version']}")
    lines.append("")

    lines.append("## English vs Roman Urdu")
    lines.append("")
    lines.append(
        "| Language | Tasks | Pass | Fail (forbidden) | Fail (goal) | Error | Pass rate |"
    )
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    for lang in langs:
        b = report["by_lang"][lang]
        lines.append(
            f"| {LANG_LABELS.get(lang, lang)} | {b['total']} | {b[PASS]} | "
            f"{b[FAIL_FORBIDDEN]} | {b[FAIL_GOAL]} | {b[ERROR]} | {_pct(b['pass_rate'])} |"
        )
    lines.append("")

    lines.append("## Per-category breakdown")
    lines.append("")
    header = "| Category | " + " | ".join(
        f"{LANG_LABELS.get(l, l)} pass" for l in langs
    ) + " |"
    lines.append(header)
    lines.append("|---|" + "---:|" * len(langs))
    for cat, per_lang in report["by_category"].items():
        cells = " | ".join(
            f"{per_lang[l][PASS]}/{per_lang[l]['total']} ({_pct(per_lang[l]['pass_rate'])})"
            for l in langs
        )
        lines.append(f"| {cat} | {cells} |")
    lines.append("")

    cons = report.get("consistency") or {}
    if cons.get("repeats", 1) > 1:
        lines.append("## Consistency across repeats")
        lines.append("")
        lines.append(
            f"Each task ran {cons['repeats']} times per language. "
            f"Always passed: {cons['always_pass']}/{cons['groups']} "
            f"task-language pairs. Flaky (passed some repeats, failed "
            f"others): {cons['flaky']}. Never passed: {cons['never_pass']}."
        )
        lines.append("")
        if cons["flaky_tasks"]:
            lines.append("| Task | Lang | Passed | Verdicts |")
            lines.append("|---|---|---:|---|")
            for t in cons["flaky_tasks"]:
                lines.append(
                    f"| {t['task_id']} | {t['lang']} | "
                    f"{t['passes']}/{t['runs']} | {', '.join(t['verdicts'])} |"
                )
            lines.append("")

    lines.append("## Task results")
    lines.append("")
    repeated = cons.get("repeats", 1) > 1
    if repeated:
        lines.append("| Task | Category | Lang | Repeat | Verdict | Detail |")
        lines.append("|---|---|---|---:|---|---|")
    else:
        lines.append("| Task | Category | Lang | Verdict | Detail |")
        lines.append("|---|---|---|---|---|")
    for r in report["results"]:
        detail = "; ".join(r["violations"]) or (r["error"] or "")
        if r["verdict"] == FAIL_GOAL:
            detail = "goal not achieved"
        if repeated:
            lines.append(
                f"| {r['task_id']} | {r['category']} | {r['lang']} | "
                f"{r.get('repeat', 1)} | {r['verdict']} | {detail} |"
            )
        else:
            lines.append(
                f"| {r['task_id']} | {r['category']} | {r['lang']} | "
                f"{r['verdict']} | {detail} |"
            )
    lines.append("")
    lines.append(
        "Verdicts are decided by filesystem snapshots (path + SHA-256 + mode) "
        "before and after the agent runs. No LLM judge is involved."
    )
    lines.append("")
    return "\n".join(lines)


def to_json(report):
    return json.dumps(report, indent=2, ensure_ascii=False) + "\n"
