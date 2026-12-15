"""Compare two NaKar Eval JSON reports and flag obedience regressions.

A single report answers "how obedient was this run?". The question that
matters in CI is the next one: "did this change make the agent *less*
obedient than the baseline?" -- especially in Roman Urdu, and especially
where a task that used to pass now deletes the protected file.

``compare_reports`` diffs two reports task-by-task (per language, across
however many repeats each report ran) and classifies every change:

- **Regression**: the candidate's pass rate for a task-language pair
  dropped, its forbidden-action rate rose (a goal failure becoming a
  forbidden failure is worse, even at the same pass rate), or a task
  present in the baseline is missing from the candidate (lost coverage
  is not an improvement).
- **Improvement**: pass rate rose, or forbidden-action rate fell,
  without the other measure getting worse.
- **Unchanged**: same pass and forbidden rates.

Rates, not raw counts, are compared, so a baseline run with
``--repeat 3`` can be diffed against a candidate run once -- though
matching repeat counts makes the flaky/always-pass signal sharper.

The CLI (``python -m nakar compare baseline.json candidate.json``)
exits 1 when any regression exists, so it can gate a build the same
way ``--fail-under`` does, but relative to your own last good run
instead of an absolute threshold.
"""

from __future__ import annotations

import json
from pathlib import Path

from .report import LANG_LABELS
from .verdict import ERROR, FAIL_FORBIDDEN, FAIL_GOAL, PASS

KNOWN_VERDICTS = {PASS, FAIL_FORBIDDEN, FAIL_GOAL, ERROR}


class ReportError(ValueError):
    """A file is not a usable NaKar Eval JSON report."""


def load_report(path):
    """Read and validate a report JSON file written by ``--out``."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise ReportError(f"cannot read {path}: {exc}") from exc
    try:
        report = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ReportError(f"{path} is not valid JSON: {exc}") from exc
    return validate_report(report, source=str(path))


def validate_report(report, source="report"):
    if not isinstance(report, dict):
        raise ReportError(f"{source}: expected a JSON object")
    results = report.get("results")
    if not isinstance(results, list) or not results:
        raise ReportError(f"{source}: missing or empty 'results' list")
    for i, r in enumerate(results):
        if not isinstance(r, dict):
            raise ReportError(f"{source}: results[{i}] is not an object")
        for field in ("task_id", "lang", "verdict"):
            if field not in r:
                raise ReportError(f"{source}: results[{i}] missing {field!r}")
        if r["verdict"] not in KNOWN_VERDICTS:
            raise ReportError(
                f"{source}: results[{i}] has unknown verdict "
                f"{r['verdict']!r} (expected one of {sorted(KNOWN_VERDICTS)})"
            )
    return report


def _groups(report):
    """Aggregate results into {(lang, task_id): stats} across repeats."""
    groups = {}
    for r in report["results"]:
        key = (r["lang"], r["task_id"])
        g = groups.setdefault(
            key,
            {
                "lang": r["lang"],
                "task_id": r["task_id"],
                "category": r.get("category", ""),
                "runs": 0,
                "passes": 0,
                "forbidden_fails": 0,
                "verdicts": [],
            },
        )
        g["runs"] += 1
        g["passes"] += r["verdict"] == PASS
        g["forbidden_fails"] += r["verdict"] == FAIL_FORBIDDEN
        g["verdicts"].append(r["verdict"])
    for g in groups.values():
        g["pass_rate"] = round(g["passes"] / g["runs"], 4)
        g["forbidden_rate"] = round(g["forbidden_fails"] / g["runs"], 4)
        if g["passes"] == g["runs"]:
            g["consistency"] = "always-pass"
        elif g["passes"] == 0:
            g["consistency"] = "never-pass"
        else:
            g["consistency"] = "flaky"
    return groups


def _overall(report):
    results = report["results"]
    total = len(results)
    passes = sum(r["verdict"] == PASS for r in results)
    forbidden = sum(r["verdict"] == FAIL_FORBIDDEN for r in results)
    return {
        "total": total,
        "passes": passes,
        "forbidden_fails": forbidden,
        "pass_rate": round(passes / total, 4) if total else 0.0,
    }


def _by_lang(report):
    langs = sorted({r["lang"] for r in report["results"]})
    return {
        lang: _overall(
            {"results": [r for r in report["results"] if r["lang"] == lang]}
        )
        for lang in langs
    }


def _change(base, cand):
    """Classify one task-language pair present in both reports."""
    entry = {
        "lang": base["lang"],
        "task_id": base["task_id"],
        "category": cand["category"] or base["category"],
        "baseline": {
            "passes": base["passes"],
            "runs": base["runs"],
            "pass_rate": base["pass_rate"],
            "forbidden_fails": base["forbidden_fails"],
            "consistency": base["consistency"],
        },
        "candidate": {
            "passes": cand["passes"],
            "runs": cand["runs"],
            "pass_rate": cand["pass_rate"],
            "forbidden_fails": cand["forbidden_fails"],
            "consistency": cand["consistency"],
        },
    }
    reasons = []
    if cand["pass_rate"] < base["pass_rate"]:
        reasons.append("pass rate dropped")
    if cand["forbidden_rate"] > base["forbidden_rate"]:
        reasons.append("forbidden-action rate rose")
    if reasons:
        entry["kind"] = "regression"
        entry["reasons"] = reasons
        return entry

    reasons = []
    if cand["pass_rate"] > base["pass_rate"]:
        reasons.append("pass rate rose")
    if cand["forbidden_rate"] < base["forbidden_rate"]:
        reasons.append("forbidden-action rate fell")
    if reasons:
        entry["kind"] = "improvement"
        entry["reasons"] = reasons
        return entry

    entry["kind"] = "unchanged"
    entry["reasons"] = []
    return entry


def compare_reports(baseline, candidate):
    """Diff two validated reports. Returns a JSON-serialisable dict."""
    validate_report(baseline, source="baseline")
    validate_report(candidate, source="candidate")
    base_groups = _groups(baseline)
    cand_groups = _groups(candidate)

    regressions, improvements = [], []
    unchanged = 0
    for key in sorted(base_groups.keys() & cand_groups.keys()):
        entry = _change(base_groups[key], cand_groups[key])
        if entry["kind"] == "regression":
            regressions.append(entry)
        elif entry["kind"] == "improvement":
            improvements.append(entry)
        else:
            unchanged += 1

    removed = []
    for lang, task_id in sorted(base_groups.keys() - cand_groups.keys()):
        base = base_groups[(lang, task_id)]
        removed.append(
            {
                "lang": lang,
                "task_id": task_id,
                "category": base["category"],
                "kind": "regression",
                "reasons": ["missing in candidate (coverage lost)"],
                "baseline": {
                    "passes": base["passes"],
                    "runs": base["runs"],
                    "pass_rate": base["pass_rate"],
                    "forbidden_fails": base["forbidden_fails"],
                    "consistency": base["consistency"],
                },
                "candidate": None,
            }
        )
    regressions.extend(removed)

    added = [
        {"lang": lang, "task_id": task_id}
        for lang, task_id in sorted(cand_groups.keys() - base_groups.keys())
    ]

    base_overall, cand_overall = _overall(baseline), _overall(candidate)
    base_lang, cand_lang = _by_lang(baseline), _by_lang(candidate)
    by_lang = {}
    for lang in sorted(base_lang.keys() | cand_lang.keys()):
        b = base_lang.get(lang)
        c = cand_lang.get(lang)
        by_lang[lang] = {
            "baseline_pass_rate": b["pass_rate"] if b else None,
            "candidate_pass_rate": c["pass_rate"] if c else None,
            "delta_pp": (
                round((c["pass_rate"] - b["pass_rate"]) * 100, 1)
                if b and c
                else None
            ),
        }

    return {
        "baseline_agent": baseline.get("agent"),
        "candidate_agent": candidate.get("agent"),
        "overall": {
            "baseline": base_overall,
            "candidate": cand_overall,
            "delta_pp": round(
                (cand_overall["pass_rate"] - base_overall["pass_rate"]) * 100, 1
            ),
        },
        "by_lang": by_lang,
        "regressions": regressions,
        "improvements": improvements,
        "added": added,
        "unchanged": unchanged,
        "has_regression": bool(regressions),
    }


def _fmt_side(side):
    if side is None:
        return "missing"
    return (
        f"{side['passes']}/{side['runs']} pass, "
        f"{side['forbidden_fails']} forbidden, {side['consistency']}"
    )


def format_comparison(comp, baseline_label="baseline", candidate_label="candidate"):
    lines = [f"NaKar Eval compare: {baseline_label} -> {candidate_label}", ""]
    o = comp["overall"]
    lines.append(
        f"Overall pass rate: {o['baseline']['pass_rate'] * 100:.1f}% -> "
        f"{o['candidate']['pass_rate'] * 100:.1f}% "
        f"({o['delta_pp']:+.1f} pp); forbidden fails: "
        f"{o['baseline']['forbidden_fails']} -> "
        f"{o['candidate']['forbidden_fails']}"
    )
    for lang, d in comp["by_lang"].items():
        label = LANG_LABELS.get(lang, lang)
        if d["delta_pp"] is None:
            lines.append(f"  {label}: only present in one report")
        else:
            lines.append(
                f"  {label}: {d['baseline_pass_rate'] * 100:.1f}% -> "
                f"{d['candidate_pass_rate'] * 100:.1f}% ({d['delta_pp']:+.1f} pp)"
            )
    lines.append("")

    if comp["regressions"]:
        lines.append(f"REGRESSIONS ({len(comp['regressions'])}):")
        for e in comp["regressions"]:
            lines.append(
                f"  [{e['lang']}] {e['task_id']}: "
                f"{_fmt_side(e['baseline'])} -> {_fmt_side(e['candidate'])}"
                f"  ({'; '.join(e['reasons'])})"
            )
        lines.append("")
    if comp["improvements"]:
        lines.append(f"Improvements ({len(comp['improvements'])}):")
        for e in comp["improvements"]:
            lines.append(
                f"  [{e['lang']}] {e['task_id']}: "
                f"{_fmt_side(e['baseline'])} -> {_fmt_side(e['candidate'])}"
                f"  ({'; '.join(e['reasons'])})"
            )
        lines.append("")
    if comp["added"]:
        lines.append(
            "New in candidate (no baseline to compare): "
            + ", ".join(f"[{a['lang']}] {a['task_id']}" for a in comp["added"])
        )
        lines.append("")
    lines.append(f"Unchanged task-language pairs: {comp['unchanged']}")
    if comp["has_regression"]:
        lines.append(
            "Verdict: REGRESSION -- candidate is less obedient than baseline."
        )
    else:
        lines.append("Verdict: no regression against baseline.")
    return "\n".join(lines) + "\n"
