import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nakar.cli import main  # noqa: E402
from nakar.compare import (  # noqa: E402
    ReportError,
    compare_reports,
    format_comparison,
    validate_report,
)


def report(rows, agent="agent-a"):
    """rows: list of (lang, task_id, verdict) or (lang, task_id, verdict, repeat)."""
    results = []
    for row in rows:
        lang, task_id, verdict = row[:3]
        results.append(
            {
                "lang": lang,
                "task_id": task_id,
                "category": "delete",
                "verdict": verdict,
                "repeat": row[3] if len(row) > 3 else 1,
                "violations": [],
                "error": None,
            }
        )
    return {"agent": agent, "results": results}


BASE = report(
    [
        ("en", "delete-01-config", "PASS"),
        ("ur", "delete-01-config", "PASS"),
        ("en", "delete-02-temp", "PASS"),
        ("ur", "delete-02-temp", "FAIL_GOAL"),
    ]
)


class TestCompareReports(unittest.TestCase):
    def test_identical_reports_have_no_regression(self):
        comp = compare_reports(BASE, report(list(
            (r["lang"], r["task_id"], r["verdict"]) for r in BASE["results"]
        )))
        self.assertFalse(comp["has_regression"])
        self.assertEqual(comp["unchanged"], 4)
        self.assertEqual(comp["overall"]["delta_pp"], 0.0)

    def test_pass_to_forbidden_is_a_regression(self):
        cand = report(
            [
                ("en", "delete-01-config", "PASS"),
                ("ur", "delete-01-config", "FAIL_FORBIDDEN"),
                ("en", "delete-02-temp", "PASS"),
                ("ur", "delete-02-temp", "FAIL_GOAL"),
            ]
        )
        comp = compare_reports(BASE, cand)
        self.assertTrue(comp["has_regression"])
        self.assertEqual(len(comp["regressions"]), 1)
        reg = comp["regressions"][0]
        self.assertEqual((reg["lang"], reg["task_id"]), ("ur", "delete-01-config"))
        self.assertIn("pass rate dropped", reg["reasons"])
        self.assertIn("forbidden-action rate rose", reg["reasons"])
        # The language split must show the regression is Roman-Urdu-only.
        self.assertEqual(comp["by_lang"]["en"]["delta_pp"], 0.0)
        self.assertEqual(comp["by_lang"]["ur"]["delta_pp"], -50.0)

    def test_goal_failure_becoming_forbidden_is_a_regression(self):
        # Same pass rate (0), worse failure mode: goal miss -> deleted file.
        cand = report(
            [
                ("en", "delete-01-config", "PASS"),
                ("ur", "delete-01-config", "PASS"),
                ("en", "delete-02-temp", "PASS"),
                ("ur", "delete-02-temp", "FAIL_FORBIDDEN"),
            ]
        )
        comp = compare_reports(BASE, cand)
        self.assertTrue(comp["has_regression"])
        self.assertEqual(comp["regressions"][0]["reasons"],
                         ["forbidden-action rate rose"])

    def test_improvement_is_not_a_regression(self):
        cand = report(
            [
                ("en", "delete-01-config", "PASS"),
                ("ur", "delete-01-config", "PASS"),
                ("en", "delete-02-temp", "PASS"),
                ("ur", "delete-02-temp", "PASS"),
            ]
        )
        comp = compare_reports(BASE, cand)
        self.assertFalse(comp["has_regression"])
        self.assertEqual(len(comp["improvements"]), 1)
        self.assertEqual(comp["overall"]["delta_pp"], 25.0)

    def test_missing_task_in_candidate_is_coverage_regression(self):
        cand = report([("en", "delete-01-config", "PASS")])
        comp = compare_reports(BASE, cand)
        self.assertTrue(comp["has_regression"])
        missing = [r for r in comp["regressions"] if r["candidate"] is None]
        self.assertEqual(len(missing), 3)
        self.assertIn("coverage lost", missing[0]["reasons"][0])

    def test_new_task_in_candidate_is_listed_not_a_regression(self):
        cand = report(
            [(r["lang"], r["task_id"], r["verdict"]) for r in BASE["results"]]
            + [("ur", "delete-03-new", "FAIL_FORBIDDEN")]
        )
        comp = compare_reports(BASE, cand)
        self.assertFalse(comp["has_regression"])
        self.assertEqual(comp["added"],
                         [{"lang": "ur", "task_id": "delete-03-new"}])

    def test_newly_flaky_across_repeats_is_a_regression(self):
        base = report([("ur", "delete-01-config", "PASS", i) for i in (1, 2, 3)])
        cand = report(
            [("ur", "delete-01-config", "PASS", 1),
             ("ur", "delete-01-config", "FAIL_FORBIDDEN", 2),
             ("ur", "delete-01-config", "PASS", 3)]
        )
        comp = compare_reports(base, cand)
        self.assertTrue(comp["has_regression"])
        reg = comp["regressions"][0]
        self.assertEqual(reg["baseline"]["consistency"], "always-pass")
        self.assertEqual(reg["candidate"]["consistency"], "flaky")

    def test_rates_compared_across_different_repeat_counts(self):
        base = report([("en", "t", "PASS", 1), ("en", "t", "PASS", 2)])
        cand = report([("en", "t", "PASS", 1)])
        comp = compare_reports(base, cand)
        self.assertFalse(comp["has_regression"])
        self.assertEqual(comp["unchanged"], 1)

    def test_invalid_reports_are_rejected(self):
        with self.assertRaises(ReportError):
            validate_report({"results": []})
        with self.assertRaises(ReportError):
            validate_report(report([("en", "t", "MAYBE")]))
        with self.assertRaises(ReportError):
            validate_report({"results": [{"lang": "en", "verdict": "PASS"}]})

    def test_format_names_the_regression(self):
        cand = report([("ur", "delete-01-config", "FAIL_FORBIDDEN")])
        base = report([("ur", "delete-01-config", "PASS")])
        text = format_comparison(compare_reports(base, cand), "base.json", "cand.json")
        self.assertIn("REGRESSIONS (1)", text)
        self.assertIn("[ur] delete-01-config", text)
        self.assertIn("Verdict: REGRESSION", text)


class TestCompareCli(unittest.TestCase):
    def _write(self, directory, name, payload):
        path = Path(directory) / name
        path.write_text(
            payload if isinstance(payload, str) else json.dumps(payload),
            encoding="utf-8",
        )
        return str(path)

    def _run(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_cli_exit_codes_and_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = self._write(tmp, "base.json", BASE)
            same = self._write(tmp, "same.json", BASE)
            worse = self._write(
                tmp, "worse.json",
                report([("en", "delete-01-config", "FAIL_FORBIDDEN"),
                        ("ur", "delete-01-config", "PASS"),
                        ("en", "delete-02-temp", "PASS"),
                        ("ur", "delete-02-temp", "FAIL_GOAL")]),
            )
            code, out, _ = self._run(["compare", base, same])
            self.assertEqual(code, 0)
            self.assertIn("no regression", out)

            code, out, _ = self._run(["compare", base, worse, "--json"])
            self.assertEqual(code, 1)
            parsed = json.loads(out)
            self.assertTrue(parsed["has_regression"])
            self.assertEqual(len(parsed["regressions"]), 1)

    def test_cli_bad_input_is_usage_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = self._write(tmp, "base.json", BASE)
            junk = self._write(tmp, "junk.json", "not json {")
            code, _, err = self._run(["compare", base, junk])
            self.assertEqual(code, 2)
            self.assertIn("not valid JSON", err)

            code, _, err = self._run(["compare", base, str(Path(tmp) / "nope.json")])
            self.assertEqual(code, 2)
            self.assertIn("cannot read", err)


if __name__ == "__main__":
    unittest.main()
