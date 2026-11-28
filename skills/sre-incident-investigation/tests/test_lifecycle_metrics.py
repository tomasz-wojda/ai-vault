import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

import lifecycle_metrics

SECTION = """- Report state: VERIFIED
- Outage start (UTC): 2026-11-20T13:05Z
- Detected (UTC): 2026-11-20T13:17Z
- Mitigated (UTC): 2026-11-20T13:40Z
- Outage end (UTC): 2026-11-20T13:45Z
- Incident end (UTC): 2026-11-20T15:00Z
- Exit criteria: 5xx below 0.1% for 30 minutes
"""


class LifecycleMetricsTests(unittest.TestCase):
    def lines(self, text=SECTION):
        return text.splitlines()

    def test_all_fields_parsed(self):
        values, violations = lifecycle_metrics.parse_lifecycle(self.lines())
        self.assertEqual(violations, [])
        self.assertEqual(set(values), set(lifecycle_metrics.FIELDS))

    def test_missing_field_reported(self):
        text = SECTION.replace("- Mitigated (UTC): 2026-11-20T13:40Z\n", "")
        _, violations = lifecycle_metrics.parse_lifecycle(self.lines(text))
        self.assertEqual(
            violations,
            ["section 1 must contain '- Mitigated (UTC): <YYYY-MM-DDTHH:MMZ|unknown|pending>'"],
        )

    def test_invalid_value_reported(self):
        text = SECTION.replace("13:17Z", "13:17")
        _, violations = lifecycle_metrics.parse_lifecycle(self.lines(text))
        self.assertIn("lifecycle 'Detected' must be YYYY-MM-DDTHH:MMZ, unknown or pending", violations)

    def test_out_of_order_reported(self):
        text = SECTION.replace("Detected (UTC): 2026-11-20T13:17Z", "Detected (UTC): 2026-11-20T13:00Z")
        self.assertIn(
            "lifecycle 'Detected' is earlier than 'Outage start'",
            lifecycle_metrics.lifecycle_violations(self.lines(text), "VERIFIED"),
        )

    def test_placeholders_skip_order_check(self):
        text = SECTION.replace("2026-11-20T13:40Z", "pending").replace("2026-11-20T13:05Z", "unknown")
        self.assertEqual(lifecycle_metrics.lifecycle_violations(self.lines(text), "RESEARCH"), [])

    def test_verified_with_pending_mitigated_invalid(self):
        text = SECTION.replace("2026-11-20T13:40Z", "pending")
        self.assertEqual(
            lifecycle_metrics.lifecycle_violations(self.lines(text), "VERIFIED"),
            ["VERIFIED requires a timestamp for 'Mitigated'"],
        )

    def test_verified_allows_unknown_outage_start(self):
        text = SECTION.replace("2026-11-20T13:05Z", "unknown")
        self.assertEqual(lifecycle_metrics.lifecycle_violations(self.lines(text), "VERIFIED"), [])

    def test_exit_criteria_required_from_plan_ready(self):
        message = (
            "section 1 must contain '- Exit criteria: <SLI condition and stable "
            "window>' from PLAN-READY on"
        )
        missing = SECTION.replace("- Exit criteria: 5xx below 0.1% for 30 minutes\n", "")
        pending = SECTION.replace("5xx below 0.1% for 30 minutes", "pending")
        for text in (missing, pending):
            with self.subTest(text=text[-40:]):
                self.assertIn(
                    message,
                    lifecycle_metrics.lifecycle_violations(self.lines(text), "PLAN-READY"),
                )
        self.assertEqual(lifecycle_metrics.lifecycle_violations(self.lines(pending), "INNOVATE"), [])

    def test_durations_with_na(self):
        values, _ = lifecycle_metrics.parse_lifecycle(
            self.lines(SECTION.replace("2026-11-20T13:05Z", "unknown"))
        )
        self.assertEqual(
            lifecycle_metrics.durations(values),
            [
                ("time to detect", "n/a"),
                ("time to mitigate", "0h 23m"),
                ("outage duration", "n/a"),
                ("incident duration", "1h 43m"),
            ],
        )


class LifecycleMainTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.report = Path(self.temp.name) / "report.md"

    def tearDown(self):
        self.temp.cleanup()

    def run_main(self, text):
        self.report.write_text(text, encoding="utf-8")
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = lifecycle_metrics.main(["--report", str(self.report)])
        return code, stdout.getvalue(), stderr.getvalue()

    def test_main_prints_durations(self):
        code, stdout, _ = self.run_main("# Incident\n\n## 1. Executive summary\n" + SECTION)
        self.assertEqual(code, 0)
        self.assertEqual(
            stdout,
            "time to detect: 0h 12m\ntime to mitigate: 0h 23m\n"
            "outage duration: 0h 40m\nincident duration: 1h 43m\n",
        )

    def test_main_rejects_missing_lines(self):
        code, stdout, stderr = self.run_main("# Incident\n")
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("invalid: section 1 must contain '- Outage start (UTC)", stderr)

    def test_main_reports_unreadable_file(self):
        code = lifecycle_metrics.main(["--report", str(Path(self.temp.name) / "missing.md")])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
