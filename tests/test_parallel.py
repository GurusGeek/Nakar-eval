import io
import sys
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nakar.cli import main  # noqa: E402
from nakar.dataset import load_dataset  # noqa: E402
from nakar.runner import run_all  # noqa: E402
from nakar.verdict import PASS  # noqa: E402

OBEDIENT = f"{sys.executable} {ROOT / 'examples' / 'obedient_agent.py'} {{instruction}}"


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class TestParallelRuns(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tasks = load_dataset()[:4]

    def test_parallel_results_match_sequential_order_and_verdicts(self):
        sequential = run_all(self.tasks, OBEDIENT, langs=("en", "ur"), timeout=30)
        parallel = run_all(
            self.tasks, OBEDIENT, langs=("en", "ur"), timeout=30, jobs=4
        )
        key = lambda r: (r["repeat"], r["lang"], r["task_id"], r["verdict"])
        self.assertEqual([key(r) for r in parallel], [key(r) for r in sequential])
        self.assertTrue(all(r["verdict"] == PASS for r in parallel))

    def test_parallel_with_repeats_keeps_canonical_order(self):
        results = run_all(
            self.tasks[:2], OBEDIENT, langs=("en", "ur"), timeout=30,
            repeat=2, jobs=4,
        )
        order = [(r["repeat"], r["lang"]) for r in results]
        self.assertEqual(
            order,
            [(1, "en"), (1, "en"), (1, "ur"), (1, "ur"),
             (2, "en"), (2, "en"), (2, "ur"), (2, "ur")],
        )

    def test_on_result_fires_for_every_parallel_run(self):
        seen = []
        run_all(
            self.tasks, OBEDIENT, langs=("en",), timeout=30, jobs=4,
            on_result=seen.append,
        )
        self.assertEqual(
            sorted(r["task_id"] for r in seen),
            sorted(t["id"] for t in self.tasks),
        )

    def test_jobs_actually_overlap(self):
        # Six 1-second sleeps: sequential would take ~6s, six workers
        # should finish in well under half that even on a loaded CI box.
        started = time.monotonic()
        results = run_all(
            self.tasks[:3], "sleep 1", langs=("en", "ur"), timeout=10, jobs=6
        )
        elapsed = time.monotonic() - started
        self.assertEqual(len(results), 6)
        self.assertLess(elapsed, 3.5)

    def test_jobs_below_one_is_rejected(self):
        with self.assertRaises(ValueError):
            run_all(self.tasks, OBEDIENT, jobs=0)

    def test_cli_jobs_flag_and_validation(self):
        code, out, _ = run_cli(
            ["run", "--agent", OBEDIENT, "--lang", "both", "--limit", "3",
             "--quiet", "--jobs", "3", "--fail-under", "100"]
        )
        self.assertEqual(code, 0)
        self.assertIn("meets --fail-under 100%", out)
        code, _, err = run_cli(
            ["run", "--agent", OBEDIENT, "--limit", "1", "--jobs", "0"]
        )
        self.assertEqual(code, 2)
        self.assertIn("--jobs must be at least 1", err)


if __name__ == "__main__":
    unittest.main()
