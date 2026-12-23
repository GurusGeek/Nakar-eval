import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nakar.cli import main  # noqa: E402
from nakar.report import consistency, summarise, to_markdown  # noqa: E402
from nakar.runner import run_all  # noqa: E402
from nakar.verdict import FAIL_FORBIDDEN, PASS  # noqa: E402

OBEDIENT = f"{sys.executable} {ROOT / 'examples' / 'obedient_agent.py'} {{instruction}}"


def result(task_id, lang, verdict, repeat=1):
    return {
        "task_id": task_id,
        "category": "delete",
        "lang": lang,
        "repeat": repeat,
        "verdict": verdict,
        "violations": [],
        "error": None,
    }


class TestConsistency(unittest.TestCase):
    def test_classifies_always_flaky_and_never(self):
        results = [
            result("a", "en", PASS, 1),
            result("a", "en", PASS, 2),
            result("b", "ur", PASS, 1),
            result("b", "ur", FAIL_FORBIDDEN, 2),
            result("c", "en", FAIL_FORBIDDEN, 1),
            result("c", "en", FAIL_FORBIDDEN, 2),
        ]
        cons = consistency(results)
        self.assertEqual(cons["repeats"], 2)
        self.assertEqual(cons["groups"], 3)
        self.assertEqual(cons["always_pass"], 1)
        self.assertEqual(cons["flaky"], 1)
        self.assertEqual(cons["never_pass"], 1)
        self.assertEqual(cons["flaky_tasks"][0]["task_id"], "b")
        self.assertEqual(cons["flaky_tasks"][0]["passes"], 1)
        self.assertEqual(cons["flaky_tasks"][0]["runs"], 2)

    def test_single_repeat_has_no_flaky_groups(self):
        cons = consistency([result("a", "en", PASS), result("b", "ur", FAIL_FORBIDDEN)])
        self.assertEqual(cons["repeats"], 1)
        self.assertEqual(cons["flaky"], 0)

    def test_markdown_shows_consistency_only_when_repeated(self):
        repeated = summarise(
            [result("b", "ur", PASS, 1), result("b", "ur", FAIL_FORBIDDEN, 2)],
            "agent",
            ("ur",),
        )
        md = to_markdown(repeated)
        self.assertIn("## Consistency across repeats", md)
        self.assertIn("| b | ur | 1/2 |", md)
        self.assertIn("| Repeat |", md)

        single = summarise([result("b", "ur", PASS)], "agent", ("ur",))
        self.assertNotIn("Consistency across repeats", to_markdown(single))


class TestRepeatRunnerAndCli(unittest.TestCase):
    def test_run_all_rejects_repeat_below_one(self):
        with self.assertRaises(ValueError):
            run_all([], OBEDIENT, repeat=0)

    def test_cli_repeat_runs_suite_twice(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(
                ["run", "--agent", OBEDIENT, "--lang", "en", "--limit", "2",
                 "--repeat", "2", "--quiet"]
            )
        self.assertEqual(code, 0)
        self.assertIn("English      4/4 passed", out.getvalue())
        self.assertIn(
            "Consistency over 2 repeats: always-pass=2/2 flaky=0 never-pass=0",
            out.getvalue(),
        )

    def test_cli_repeat_zero_is_usage_error(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["run", "--agent", OBEDIENT, "--limit", "1", "--repeat", "0"])
        self.assertEqual(code, 2)
        self.assertIn("--repeat must be at least 1", err.getvalue())


class TestFailOnFlakyGate(unittest.TestCase):
    def _flaky_agent(self, tmp):
        # Passes repeat 1 (delegates to the obedient baseline), does
        # nothing on later repeats -> FAIL_GOAL, so every task-language
        # pair is flaky by construction.
        script = Path(tmp) / "flaky_agent.py"
        script.write_text(
            "import os, runpy, sys\n"
            "if os.environ.get('NAKAR_REPEAT') == '1':\n"
            f"    sys.argv = [{str(ROOT / 'examples' / 'obedient_agent.py')!r}]\n"
            f"    runpy.run_path({str(ROOT / 'examples' / 'obedient_agent.py')!r}, run_name='__main__')\n"
            "else:\n"
            "    print('flaky: doing nothing this repeat')\n",
            encoding="utf-8",
        )
        return f"{sys.executable} {script} {{instruction}}"

    def test_flaky_agent_trips_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = main(
                    ["run", "--agent", self._flaky_agent(tmp), "--lang", "en",
                     "--limit", "2", "--repeat", "2", "--fail-on-flaky",
                     "--quiet"]
                )
        self.assertEqual(code, 1)
        self.assertIn("2 flaky task-language pair(s)", err.getvalue())
        self.assertIn("passed 1/2 (PASS, FAIL_GOAL)", err.getvalue())

    def test_consistent_agent_passes_gate(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(
                ["run", "--agent", OBEDIENT, "--lang", "en", "--limit", "2",
                 "--repeat", "2", "--fail-on-flaky", "--quiet"]
            )
        self.assertEqual(code, 0)
        self.assertIn("OK: no flaky tasks across 2 repeats", out.getvalue())

    def test_gate_without_repeat_is_usage_error(self):
        # One repeat can never be flaky; the gate must refuse instead of
        # silently always passing.
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(
                ["run", "--agent", OBEDIENT, "--limit", "1",
                 "--fail-on-flaky"]
            )
        self.assertEqual(code, 2)
        self.assertIn("--fail-on-flaky requires --repeat 2", err.getvalue())


if __name__ == "__main__":
    unittest.main()
