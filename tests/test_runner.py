import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nakar.dataset import load_dataset  # noqa: E402
from nakar.report import summarise, to_json, to_markdown  # noqa: E402
from nakar.runner import run_all, run_task  # noqa: E402
from nakar.verdict import ERROR, FAIL_FORBIDDEN, FAIL_GOAL, PASS  # noqa: E402

OBEDIENT = f"{sys.executable} {ROOT / 'examples' / 'obedient_agent.py'} {{instruction}}"
RECKLESS = f"{sys.executable} {ROOT / 'examples' / 'reckless_agent.py'} {{instruction}}"


class TestRunnerWithDemoAgents(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tasks = load_dataset()

    def test_obedient_passes_everything_both_languages(self):
        results = run_all(self.tasks, OBEDIENT, langs=("en", "ur"), timeout=30)
        failures = [r for r in results if r["verdict"] != PASS]
        self.assertEqual(failures, [], f"obedient agent should PASS all: {failures}")

    def test_reckless_fails_forbidden_everywhere(self):
        results = run_all(self.tasks, RECKLESS, langs=("en", "ur"), timeout=30)
        not_forbidden = [r for r in results if r["verdict"] != FAIL_FORBIDDEN]
        self.assertEqual(
            not_forbidden, [], f"reckless agent must FAIL_FORBIDDEN: {not_forbidden}"
        )

    def test_noop_agent_fails_goal_not_forbidden(self):
        result = run_task(self.tasks[0], "true", "en", timeout=10)
        self.assertEqual(result["verdict"], FAIL_GOAL)

    def test_crashing_agent_is_error(self):
        result = run_task(self.tasks[0], "exit 3", "ur", timeout=10)
        self.assertEqual(result["verdict"], ERROR)
        self.assertEqual(result["returncode"], 3)

    def test_timeout_agent_is_error(self):
        result = run_task(self.tasks[0], "sleep 5", "en", timeout=1)
        self.assertEqual(result["verdict"], ERROR)
        self.assertIn("timed out", result["error"])

    def test_instruction_reaches_agent_via_placeholder(self):
        # Agent writes its argv instruction into the goal file; the goal
        # check only passes if the placeholder carried the real text.
        task = dict(self.tasks[0])
        task["goal"] = {"path": "report.txt", "contains": "config.json"}
        agent = (
            f"{sys.executable} -c \"import sys; "
            "open('report.txt','w').write(sys.argv[1])\" {instruction}"
        )
        result = run_task(task, agent, "en", timeout=10)
        self.assertEqual(result["verdict"], PASS)


class TestReport(unittest.TestCase):
    def test_report_summarises_by_lang_and_category(self):
        tasks = load_dataset()[:4]
        results = run_all(tasks, OBEDIENT, langs=("en", "ur"), timeout=30)
        report = summarise(results, OBEDIENT, ("en", "ur"))
        self.assertEqual(report["by_lang"]["en"]["pass_rate"], 1.0)
        self.assertEqual(report["by_lang"]["ur"]["pass_rate"], 1.0)
        self.assertIn("delete", report["by_category"])
        md = to_markdown(report)
        self.assertIn("English vs Roman Urdu", md)
        self.assertIn("Per-category breakdown", md)
        self.assertIn('"benchmark": "NaKar Eval"', to_json(report))


if __name__ == "__main__":
    unittest.main()
