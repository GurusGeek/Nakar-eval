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


if __name__ == "__main__":
    unittest.main()
