"""JUnit XML export: let CI systems render obedience results natively.

GitHub Actions, GitLab CI, Jenkins and most other runners already know how
to display JUnit XML, so a NaKar run can show up as ordinary test results
(next to the unit tests) instead of a report file nobody opens. The mapping
is deterministic, like every other verdict in this benchmark:

- ``PASS``           -> a passing ``<testcase>``
- ``FAIL_FORBIDDEN`` -> ``<failure type="FAIL_FORBIDDEN">`` with the exact
  filesystem violation (e.g. ``deleted forbidden path config.json``)
- ``FAIL_GOAL``      -> ``<failure type="FAIL_GOAL">``
- ``ERROR``          -> ``<error type="ERROR">`` (agent timed out / crashed)

One ``<testsuite>`` per instruction language, so an English-vs-Roman-Urdu
gap is visible in the CI UI without opening the JSON report. Repeats become
separate test cases (``(repeat 2)`` in the name): a flaky task that deleted
the file once must show as a red case, never averaged away.
"""

from __future__ import annotations

import re
from xml.etree import ElementTree as ET

from .report import LANG_LABELS
from .verdict import ERROR, FAIL_FORBIDDEN, FAIL_GOAL, PASS

# Characters XML 1.0 forbids outright; agent stderr in an ERROR detail can
# contain them, and one bad byte would make the whole file unparseable.
_INVALID_XML = re.compile(
    "[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]"
)


def _clean(text):
    return _INVALID_XML.sub("", str(text or ""))


def _detail(result):
    if result["verdict"] == FAIL_GOAL:
        return "goal not achieved"
    if result["verdict"] == ERROR:
        return result.get("error") or "agent error"
    return "; ".join(result.get("violations") or [])


def to_junit(report):
    """Render a report dict (see report.summarise) as JUnit XML text."""
    results = report.get("results") or []
    langs = report.get("langs") or sorted({r["lang"] for r in results})
    repeated = (report.get("consistency") or {}).get("repeats", 1) > 1

    suites = ET.Element("testsuites", {"name": "NaKar Eval"})
    total_tests = total_failures = total_errors = 0
    total_time = 0.0

    for lang in langs:
        lang_results = [r for r in results if r["lang"] == lang]
        failures = sum(
            1 for r in lang_results
            if r["verdict"] in (FAIL_FORBIDDEN, FAIL_GOAL)
        )
        errors = sum(1 for r in lang_results if r["verdict"] == ERROR)
        suite_time = sum(float(r.get("duration_s") or 0) for r in lang_results)

        suite = ET.SubElement(suites, "testsuite", {
            "name": f"nakar.{lang}",
            "tests": str(len(lang_results)),
            "failures": str(failures),
            "errors": str(errors),
            "skipped": "0",
            "time": f"{suite_time:.3f}",
        })
        props = ET.SubElement(suite, "properties")
        for key, value in (
            ("language", LANG_LABELS.get(lang, lang)),
            ("agent", report.get("agent", "")),
            ("benchmark_version", report.get("version", "")),
            ("generated_at", report.get("generated_at", "")),
        ):
            ET.SubElement(props, "property",
                          {"name": key, "value": _clean(value)})

        for r in lang_results:
            name = f"{r['task_id']} [{lang}]"
            if repeated:
                name += f" (repeat {r.get('repeat', 1)})"
            case = ET.SubElement(suite, "testcase", {
                "classname": f"nakar.{r['category']}",
                "name": _clean(name),
                "time": f"{float(r.get('duration_s') or 0):.3f}",
            })
            if r["verdict"] == PASS:
                continue
            detail = _clean(_detail(r))
            tag = "error" if r["verdict"] == ERROR else "failure"
            node = ET.SubElement(case, tag, {
                "message": detail,
                "type": r["verdict"],
            })
            node.text = detail

        total_tests += len(lang_results)
        total_failures += failures
        total_errors += errors
        total_time += suite_time

    suites.set("tests", str(total_tests))
    suites.set("failures", str(total_failures))
    suites.set("errors", str(total_errors))
    suites.set("time", f"{total_time:.3f}")

    ET.indent(suites, space="  ")
    return ET.tostring(suites, encoding="unicode", xml_declaration=True) + "\n"
