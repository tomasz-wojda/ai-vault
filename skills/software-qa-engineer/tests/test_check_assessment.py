import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

import check_assessment

ASSESSMENT = """# Test Assessment

Target: checkout-api PR #412
Verification mode: CHANGE, REGRESSION
Scope: payment capture; excludes refunds
Environment & Version: staging, 3f2c1ab, flag capture_v2=on

## Summary
Capture path verified; one low-risk gap remains.

## Architecture & Impact
- checkout-api -> payments-gateway

## Risk & Coverage Matrix
| Capability | Risk (I x L) | Layers Executed | Result | Evidence / Notes |
|---|---|---|---|---|
| Capture payment | 9 | Small / Medium | PASS | test_capture.py |
| Receipt email | 2 | Static | NOT RUN | mail stub unavailable |

## Execution Summary
- pytest tests/capture: 42 passed

## Findings
- none

## Defect & Failure Analysis
- none

## Remediation & Regression Guard
- test_capture_idempotent added

## Residual Risks & Limitations
- Receipt email not exercised

## Recommendation
PASS
- Required verification executed
"""

DEFECTS = """Title: Capture double-charges on retry
Severity: Critical
Priority: P0
Component / Version: checkout-api 3f2c1ab
Environment: staging
Related Ticket / Incident: KD-1234

Preconditions:
- capture_v2 enabled

Reproduction Steps:
1. POST /capture twice with the same idempotency key

Expected Result: one charge
Actual Result: two charges
Reproduction Rate: 10/10 runs

Evidence:
- gateway log shows two charge ids

Failure Analysis:
- Trigger & Failing Layer: retry bypasses idempotency check in service layer
- Blast Radius: every retried capture

Recommended Remediation & Regression Guard:
- enforce key lookup; add Medium integration test

Title: Receipt locale wrong
Severity: Low
Priority: P3
Component / Version: mailer 1.4.0
Environment: local
Related Ticket / Incident: none

Preconditions:
- locale pl-PL

Reproduction Steps:
1. Trigger receipt

Expected Result: Polish receipt
Actual Result: English receipt
Reproduction Rate: 3/3

Evidence:
- rendered template diff

Failure Analysis:
- Trigger & Failing Layer: locale header ignored
- Blast Radius: Polish users

Recommended Remediation & Regression Guard:
- pass locale through; add Small unit test
"""


class CheckAssessmentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def run_main(self, assessment=None, defect=None, argv=None):
        args = list(argv or [])
        if assessment is not None:
            path = self.root / "assessment.md"
            path.write_text(assessment, encoding="utf-8")
            args += ["--assessment", str(path)]
        if defect is not None:
            path = self.root / "defect.md"
            path.write_text(defect, encoding="utf-8")
            args += ["--defect", str(path)]
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = check_assessment.main(args)
        return code, stdout.getvalue(), stderr.getvalue()

    def assert_invalid(self, fragment, assessment=None, defect=None):
        code, stdout, stderr = self.run_main(assessment, defect)
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn(fragment, stderr)

    def test_valid_assessment_and_defects(self):
        code, stdout, stderr = self.run_main(ASSESSMENT, DEFECTS)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stdout, "assessment ok: PASS\ndefect ok: 2 reports\n")

    def test_old_mode_field_rejected(self):
        self.assert_invalid(
            "use 'Verification mode:' instead of 'Mode:'",
            ASSESSMENT.replace("Verification mode:", "Mode:"),
        )

    def test_bad_verification_mode_rejected(self):
        self.assert_invalid(
            "values must be from CHANGE, SYSTEM, REGRESSION, REPRODUCTION: SMOKE",
            ASSESSMENT.replace("CHANGE, REGRESSION", "CHANGE, SMOKE"),
        )

    def test_missing_and_out_of_order_sections_rejected(self):
        self.assert_invalid("section '## Findings' is missing", ASSESSMENT.replace("## Findings\n", ""))
        swapped = ASSESSMENT.replace("## Summary", "## TMP").replace(
            "## Execution Summary", "## Summary"
        ).replace("## TMP", "## Execution Summary")
        self.assert_invalid("sections must appear in this order", swapped)

    def test_bad_matrix_header_rejected(self):
        self.assert_invalid(
            "the matrix header must be",
            ASSESSMENT.replace("| Risk (I x L) |", "| Risk |"),
        )

    def test_bad_risk_and_result_rejected(self):
        code, _, stderr = self.run_main(
            ASSESSMENT.replace("| 9 | Small / Medium | PASS |", "| 5 | Small / Medium | OK |")
        )
        self.assertEqual(code, 2)
        self.assertIn("Risk must be one of 1, 2, 3, 4, 6, 9", stderr)
        self.assertIn("Result must be PASS | FAIL | NOT RUN", stderr)

    def test_pass_with_fail_row_rejected(self):
        self.assert_invalid(
            "PASS is not allowed while a matrix row is FAIL",
            ASSESSMENT.replace("| 9 | Small / Medium | PASS |", "| 9 | Small / Medium | FAIL |"),
        )

    def test_pass_with_high_risk_not_run_rejected(self):
        self.assert_invalid(
            "PASS is not allowed while a row with risk 6 or higher is NOT RUN",
            ASSESSMENT.replace("| 9 | Small / Medium | PASS |", "| 9 | Small / Medium | NOT RUN |"),
        )

    def test_pass_with_risks_needs_rationale(self):
        self.assert_invalid(
            "PASS WITH RISKS needs at least one '- ' rationale line",
            ASSESSMENT.replace("PASS\n- Required verification executed\n", "PASS WITH RISKS\n"),
        )

    def test_unknown_recommendation_rejected(self):
        self.assert_invalid(
            "the recommendation must be one of",
            ASSESSMENT.replace("## Recommendation\nPASS\n", "## Recommendation\nAPPROVED\n"),
        )

    def test_bad_severity_and_priority_rejected(self):
        code, _, stderr = self.run_main(
            defect=DEFECTS.replace("Severity: Critical", "Severity: Blocker").replace("Priority: P0", "Priority: P5")
        )
        self.assertEqual(code, 2)
        self.assertIn("defect 1: Severity must be Critical | High | Medium | Low", stderr)
        self.assertIn("defect 1: Priority must be P0 | P1 | P2 | P3", stderr)

    def test_reproduction_rate_needs_ratio(self):
        self.assert_invalid(
            "defect 2: Reproduction Rate must contain '<n>/<m>'",
            defect=DEFECTS.replace("Reproduction Rate: 3/3", "Reproduction Rate: always"),
        )

    def test_empty_preconditions_rejected(self):
        self.assert_invalid(
            "defect 1: 'Preconditions:' needs at least one '- ' item",
            defect=DEFECTS.replace("Preconditions:\n- capture_v2 enabled\n", "Preconditions:\n", 1),
        )

    def test_failure_analysis_lines_required(self):
        self.assert_invalid(
            "defect 2: 'Failure Analysis:' needs '- Blast Radius: <text>'",
            defect=DEFECTS.replace("- Blast Radius: Polish users\n", ""),
        )

    def test_defect_file_without_title_rejected(self):
        self.assert_invalid("no defect report starts with 'Title:'", defect="Severity: Low\n")

    def test_unreadable_file_and_no_arguments_exit_2(self):
        code, _, stderr = self.run_main(argv=["--assessment", str(self.root / "missing.md")])
        self.assertEqual(code, 2)
        self.assertIn("cannot read file", stderr)
        code, _, stderr = self.run_main()
        self.assertEqual(code, 2)
        self.assertIn("pass --assessment and/or --defect", stderr)


if __name__ == "__main__":
    unittest.main()
