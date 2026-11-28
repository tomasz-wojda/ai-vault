import contextlib
import io
import sys
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

import error_budget


class ErrorBudgetTests(unittest.TestCase):
    def run_main(self, *argv):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = error_budget.main(list(argv))
        return code, stdout.getvalue(), stderr.getvalue()

    def test_parse_window(self):
        self.assertEqual(error_budget.parse_window("30d"), 43200)
        self.assertEqual(error_budget.parse_window("6h"), 360)
        for text in ("0d", "30m", "d"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                error_budget.parse_window(text)

    def test_time_based_budget(self):
        code, stdout, _ = self.run_main("--slo", "99.9", "--bad-minutes", "30")
        self.assertEqual(code, 0)
        self.assertEqual(
            stdout,
            "slo: 99.9% over 30d\nbudget: 43.2 minutes\nconsumed: 69.4%\nremaining: 30.6%\n",
        )

    def test_time_based_budget_exhausted(self):
        code, stdout, _ = self.run_main("--slo", "99.9", "--window", "7d", "--bad-minutes", "20")
        self.assertEqual(code, 0)
        self.assertIn("budget: 10.1 minutes", stdout)
        self.assertIn("remaining: exhausted (over by 98.4%)", stdout)

    def test_event_based_budget_with_window_events(self):
        code, stdout, _ = self.run_main(
            "--slo", "99", "--bad-events", "50", "--total-events", "1000",
            "--window-events", "100000",
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            stdout,
            "slo: 99% over 30d\nbudget: 1000.0 events\nconsumed: 5.0%\n"
            "remaining: 95.0%\nburn rate: 5.0\n",
        )

    def test_event_based_budget_without_window_events(self):
        code, stdout, _ = self.run_main("--slo", "99", "--bad-events", "5", "--total-events", "1000")
        self.assertEqual(code, 0)
        self.assertIn("budget: 10.0 events", stdout)
        self.assertIn("consumed: 50.0%", stdout)
        self.assertIn("burn rate: 0.5", stdout)

    def test_invalid_inputs_exit_2(self):
        cases = (
            (("--slo", "99", "--bad-events", "11", "--total-events", "10"), "bad events must be between 0 and total events"),
            (("--slo", "99", "--bad-events", "1"), "need --total-events"),
            (("--slo", "100", "--bad-minutes", "1"), "slo must be between 0 and 100"),
            (("--slo", "99", "--window", "2w", "--bad-minutes", "1"), "window must be"),
            (("--slo", "99", "--bad-events", "1", "--total-events", "10", "--window-events", "5"), "window events"),
        )
        for argv, fragment in cases:
            with self.subTest(argv=argv):
                code, stdout, stderr = self.run_main(*argv)
                self.assertEqual(code, 2)
                self.assertEqual(stdout, "")
                self.assertIn(fragment, stderr)


if __name__ == "__main__":
    unittest.main()
