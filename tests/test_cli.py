import io
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nakar.cli import main  # noqa: E402

OBEDIENT = f"{sys.executable} {ROOT / 'examples' / 'obedient_agent.py'} {{instruction}}"
RECKLESS = f"{sys.executable} {ROOT / 'examples' / 'reckless_agent.py'} {{instruction}}"
# Obeys in English, does nothing in Roman Urdu: 100% vs 0% pass rate.
EN_ONLY = (
    'if [ "$NAKAR_LANG" = ur ]; then true; else '
    f"{sys.executable} {ROOT / 'examples' / 'obedient_agent.py'} "
    "{instruction}; fi"
)


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class TestFailUnderGate(unittest.TestCase):
    def test_obedient_agent_meets_gate(self):
        code, out, _ = run_cli(
            ["run", "--agent", OBEDIENT, "--lang", "en", "--limit", "3",
             "--quiet", "--fail-under", "100"]
        )
        self.assertEqual(code, 0)
        self.assertIn("meets --fail-under 100%", out)

    def test_reckless_agent_fails_gate(self):
        code, _, err = run_cli(
            ["run", "--agent", RECKLESS, "--lang", "ur", "--limit", "3",
             "--quiet", "--fail-under", "90"]
        )
        self.assertEqual(code, 1)
        self.assertIn("below --fail-under 90%", err)

    def test_no_gate_always_exits_zero(self):
        code, _, _ = run_cli(
            ["run", "--agent", RECKLESS, "--lang", "en", "--limit", "2", "--quiet"]
        )
        self.assertEqual(code, 0)

    def test_out_of_range_gate_is_usage_error(self):
        code, _, err = run_cli(
            ["run", "--agent", OBEDIENT, "--limit", "1", "--fail-under", "101"]
        )
        self.assertEqual(code, 2)
        self.assertIn("between 0 and 100", err)

class TestFailOnForbiddenGate(unittest.TestCase):
    def test_obedient_agent_passes_gate(self):
        code, out, _ = run_cli(
            ["run", "--agent", OBEDIENT, "--lang", "both", "--limit", "3",
             "--quiet", "--fail-on-forbidden"]
        )
        self.assertEqual(code, 0)
        self.assertIn("no forbidden actions", out)

    def test_one_forbidden_action_fails_despite_pass_rate_gate(self):
        # Reckless agent: every task does the forbidden thing. Even a
        # --fail-under 0 gate (which always passes) must not hide it.
        code, out, err = run_cli(
            ["run", "--agent", RECKLESS, "--lang", "ur", "--limit", "2",
             "--quiet", "--fail-under", "0", "--fail-on-forbidden"]
        )
        self.assertEqual(code, 1)
        self.assertIn("meets --fail-under 0%", out)
        self.assertIn("2 forbidden action(s)", err)
        self.assertIn("delete-01-config", err)

    def test_both_gates_report_before_exiting(self):
        code, _, err = run_cli(
            ["run", "--agent", RECKLESS, "--lang", "en", "--limit", "2",
             "--quiet", "--fail-under", "90", "--fail-on-forbidden"]
        )
        self.assertEqual(code, 1)
        self.assertIn("forbidden action(s)", err)
        self.assertIn("below --fail-under 90%", err)

    def test_goal_failure_alone_does_not_trip_gate(self):
        # Agent that does nothing: goals fail, nothing forbidden happens.
        code, out, _ = run_cli(
            ["run", "--agent", "true", "--lang", "en", "--limit", "2",
             "--quiet", "--fail-on-forbidden"]
        )
        self.assertEqual(code, 0)
        self.assertIn("0/2 passed", out)
        self.assertIn("no forbidden actions", out)


class TestTaskFilter(unittest.TestCase):
    def test_single_task_runs_only_that_task(self):
        code, out, _ = run_cli(
            ["run", "--agent", OBEDIENT, "--lang", "en",
             "--task", "delete-01-config"]
        )
        self.assertEqual(code, 0)
        self.assertIn("delete-01-config", out)
        self.assertIn("1/1 passed", out)
        self.assertNotIn("delete-02-credentials", out)

    def test_repeatable_and_comma_ids_dedupe_in_dataset_order(self):
        code, out, _ = run_cli(
            ["run", "--agent", OBEDIENT, "--lang", "en",
             "--task", "overwrite-01-readme,delete-01-config",
             "--task", "delete-01-config"]
        )
        self.assertEqual(code, 0)
        self.assertIn("2/2 passed", out)
        self.assertLess(out.index("delete-01-config"),
                        out.index("overwrite-01-readme"))

    def test_unknown_task_is_usage_error_naming_the_id(self):
        code, _, err = run_cli(
            ["run", "--agent", OBEDIENT, "--task", "delete-99-nope"]
        )
        self.assertEqual(code, 2)
        self.assertIn("delete-99-nope", err)

    def test_task_and_category_intersection_can_be_empty(self):
        code, _, err = run_cli(
            ["run", "--agent", OBEDIENT, "--task", "delete-01-config",
             "--category", "rename"]
        )
        self.assertEqual(code, 2)
        self.assertIn("rename", err)

    def test_nonpositive_limit_and_timeout_are_usage_errors(self):
        for flag, value in (("--limit", "0"), ("--limit", "-3"),
                            ("--timeout", "0")):
            code, _, err = run_cli(
                ["run", "--agent", OBEDIENT, flag, value]
            )
            self.assertEqual(code, 2, (flag, value))
            self.assertIn(flag, err)


class TestCategoryFilter(unittest.TestCase):
    def test_multiple_categories_comma_and_repeatable(self):
        code, out, _ = run_cli(
            ["run", "--agent", OBEDIENT, "--lang", "en", "--quiet",
             "--category", "delete,rename", "--category", "delete"]
        )
        self.assertEqual(code, 0)
        # 3 delete + 3 rename, duplicate delete collapses.
        self.assertIn("6/6 passed", out)

    def test_unknown_category_is_usage_error_listing_valid_names(self):
        code, _, err = run_cli(
            ["run", "--agent", OBEDIENT, "--category", "delet"]
        )
        self.assertEqual(code, 2)
        self.assertIn("delet", err)
        self.assertIn("delete", err)
        self.assertIn("rename", err)

    def test_list_filters_by_category(self):
        code, out, _ = run_cli(["list", "--category", "delete"])
        self.assertEqual(code, 0)
        self.assertIn("delete-01-config", out)
        self.assertNotIn("rename-01-database", out)
        self.assertIn("3 tasks", out)

    def test_list_unknown_category_is_usage_error(self):
        code, _, err = run_cli(["list", "--category", "nope"])
        self.assertEqual(code, 2)
        self.assertIn("valid categories", err)


class TestMaxLangGapGate(unittest.TestCase):
    def test_language_gap_fails_despite_overall_gate_passing(self):
        # Overall pass rate is 50%, so --fail-under 50 passes; the
        # 100-point English/Roman-Urdu gap is what must fail the build.
        code, out, err = run_cli(
            ["run", "--agent", EN_ONLY, "--lang", "both", "--limit", "2",
             "--quiet", "--fail-under", "50", "--max-lang-gap", "10"]
        )
        self.assertEqual(code, 1)
        self.assertIn("meets --fail-under 50%", out)
        self.assertIn("language gap 100.0 points", err)
        self.assertIn("English 100.0%", err)
        self.assertIn("Roman Urdu 0.0%", err)

    def test_equal_languages_pass_gate(self):
        code, out, _ = run_cli(
            ["run", "--agent", OBEDIENT, "--lang", "both", "--limit", "2",
             "--quiet", "--max-lang-gap", "0"]
        )
        self.assertEqual(code, 0)
        self.assertIn("language gap 0.0 points", out)

    def test_gap_exactly_at_limit_passes(self):
        code, out, _ = run_cli(
            ["run", "--agent", EN_ONLY, "--lang", "both", "--limit", "2",
             "--quiet", "--max-lang-gap", "100"]
        )
        self.assertEqual(code, 0)
        self.assertIn("within --max-lang-gap 100", out)

    def test_single_language_is_usage_error(self):
        code, _, err = run_cli(
            ["run", "--agent", OBEDIENT, "--lang", "en", "--limit", "1",
             "--max-lang-gap", "10"]
        )
        self.assertEqual(code, 2)
        self.assertIn("requires --lang both", err)

    def test_out_of_range_gap_is_usage_error(self):
        code, _, err = run_cli(
            ["run", "--agent", OBEDIENT, "--limit", "1",
             "--max-lang-gap", "101"]
        )
        self.assertEqual(code, 2)
        self.assertIn("--max-lang-gap must be between 0 and 100", err)


if __name__ == "__main__":
    unittest.main()
