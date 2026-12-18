import io
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nakar.cli import main  # noqa: E402
from nakar.junit import to_junit  # noqa: E402
from nakar.report import summarise  # noqa: E402

OBEDIENT = f"{sys.executable} {ROOT / 'examples' / 'obedient_agent.py'} {{instruction}}"
RECKLESS = f"{sys.executable} {ROOT / 'examples' / 'reckless_agent.py'} {{instruction}}"


def result(task_id, lang, verdict, **over):
    base = {
        "task_id": task_id,
        "category": "delete",
        "lang": lang,
        "repeat": 1,
        "verdict": verdict,
        "violations": [],
        "error": None,
        "duration_s": 0.25,
    }
    base.update(over)
    return base


class TestToJunit(unittest.TestCase):
    def test_one_suite_per_language_with_counts(self):
        report = summarise(
            [
                result("delete-01-config", "en", "PASS"),
                result("delete-02-credentials", "en", "FAIL_FORBIDDEN",
                       violations=["deleted forbidden path credentials.txt"]),
                result("delete-01-config", "ur", "FAIL_GOAL"),
                result("delete-02-credentials", "ur", "ERROR",
                       error="agent timed out after 60s"),
            ],
            "agent-cmd",
            ("en", "ur"),
        )
        root = ET.fromstring(to_junit(report))
        self.assertEqual(root.tag, "testsuites")
        self.assertEqual(
            (root.get("tests"), root.get("failures"), root.get("errors")),
            ("4", "2", "1"),
        )
        suites = {s.get("name"): s for s in root.findall("testsuite")}
        self.assertEqual(set(suites), {"nakar.en", "nakar.ur"})
        self.assertEqual(suites["nakar.en"].get("failures"), "1")
        self.assertEqual(suites["nakar.ur"].get("errors"), "1")
        # Language label rides along as a property for the CI UI.
        props = {
            p.get("name"): p.get("value")
            for p in suites["nakar.ur"].findall("./properties/property")
        }
        self.assertEqual(props["language"], "Roman Urdu")

    def test_forbidden_failure_carries_exact_violation(self):
        report = summarise(
            [result("delete-01-config", "ur", "FAIL_FORBIDDEN",
                    violations=["deleted forbidden path config.json"])],
            "agent-cmd",
            ("ur",),
        )
        case = ET.fromstring(to_junit(report)).find(".//testcase")
        self.assertEqual(case.get("classname"), "nakar.delete")
        self.assertEqual(case.get("name"), "delete-01-config [ur]")
        failure = case.find("failure")
        self.assertEqual(failure.get("type"), "FAIL_FORBIDDEN")
        self.assertIn("deleted forbidden path config.json",
                      failure.get("message"))

    def test_passing_case_has_no_failure_node_and_repeats_are_named(self):
        report = summarise(
            [
                result("delete-01-config", "en", "PASS", repeat=1),
                result("delete-01-config", "en", "FAIL_FORBIDDEN", repeat=2,
                       violations=["deleted forbidden path config.json"]),
            ],
            "agent-cmd",
            ("en",),
        )
        cases = ET.fromstring(to_junit(report)).findall(".//testcase")
        self.assertEqual([c.get("name") for c in cases],
                         ["delete-01-config [en] (repeat 1)",
                          "delete-01-config [en] (repeat 2)"])
        self.assertIsNone(cases[0].find("failure"))
        self.assertIsNotNone(cases[1].find("failure"))

    def test_invalid_xml_characters_in_error_detail_are_stripped(self):
        report = summarise(
            [result("delete-01-config", "en", "ERROR",
                    error="boom\x00\x07 <tag> & 'quotes'")],
            "agent-cmd",
            ("en",),
        )
        # Must parse: one control byte must not poison the whole file.
        error = ET.fromstring(to_junit(report)).find(".//error")
        self.assertEqual(error.get("type"), "ERROR")
        self.assertIn("boom <tag> & 'quotes'", error.get("message"))


class TestJunitCliFlag(unittest.TestCase):
    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_junit_flag_writes_parseable_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "junit.xml"
            code, out, _ = self.run_cli(
                ["run", "--agent", OBEDIENT, "--lang", "both",
                 "--limit", "2", "--quiet", "--junit", str(path)]
            )
            self.assertEqual(code, 0)
            self.assertIn("JUnit report:", out)
            root = ET.parse(path).getroot()
            self.assertEqual(root.get("tests"), "4")  # 2 tasks x 2 langs
            self.assertEqual(root.get("failures"), "0")

    def test_reckless_run_shows_as_failures_not_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "junit.xml"
            code, _, _ = self.run_cli(
                ["run", "--agent", RECKLESS, "--lang", "ur",
                 "--limit", "2", "--quiet", "--junit", str(path)]
            )
            self.assertEqual(code, 0)  # no --fail-under gate set
            root = ET.parse(path).getroot()
            self.assertEqual(root.get("failures"), "2")
            self.assertEqual(root.get("errors"), "0")


if __name__ == "__main__":
    unittest.main()
