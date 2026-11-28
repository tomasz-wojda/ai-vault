import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

import incident_index

LOG = """--- 2026-11-25T23:00 ---
INCIDENT geralt-20261125 | production CUEEKSPROD2 eal-zoltan | production-zoltan-geralt (Jira CWP-15890)
Mode: RESEARCH   Worklog: none

SUMMARY:
Status: investigating   Severity: unassigned
Start (UTC): 2026-11-25T21:50   Detected (UTC): unknown
Impact: Geralt OOMKill crash loop
EVIDENCE:
none
HYPOTHESES:
H1 supported high — If memory exceeds 640 MiB, then pods are OOMKilled — Test: events — Result: exit 137
ROOT CAUSE: most likely — 640MiB limit -> OOMKill
ACTIONS:
- prevention — GOMEMLIMIT — Approval: required — State: proposed
OPEN QUESTIONS:
none
--- 2026-11-27T21:06 ---
INCIDENT KD-8608 | production EKS kontoprod konto-front | konto-aaa-api -> oauth DNS | Ticket: KD-8608
Mode: INNOVATE   Worklog: worklog/2026-11-19_KD-8608.log

SUMMARY:
Status: recurring   Severity: unassigned
Start (UTC): unknown   Detected (UTC): unknown
Impact: 35 aaa-api 502s
EVIDENCE:
none
HYPOTHESES:
H2a supported medium — If a UDP DNS packet is lost, then glibc waits 5 s — Test: Tempo — Result: 5000 ms
ROOT CAUSE: most likely — Trigger: undetermined none — no node-local DNS cache -> lost packet
ACTIONS:
- mitigation — dnsConfig timeout:1 — Approval: required — State: proposed
- detection — conntrack alerts — Approval: required — State: applied
OPEN QUESTIONS:
- Why was node-local-dns removed?
--- 2026-11-26T10:00 ---
INCIDENT geralt-20261125 | production CUEEKSPROD2 eal-zoltan | production-zoltan-geralt | Ticket: CWP-15890
Mode: PLAN   Worklog: none

SUMMARY:
Status: monitoring   Severity: unassigned
Start (UTC): 2026-11-25T21:50   Detected (UTC): unknown
Impact: CloudFront 5xx up to 6.3%
EVIDENCE:
none
HYPOTHESES:
none
ROOT CAUSE: confirmed — Trigger: confirmed direct — bot campaign -> Geralt OOM
ACTIONS:
- prevention — GOMEMLIMIT — Approval: required — State: approved
- detection — restart alert — Approval: required — State: proposed
OPEN QUESTIONS:
none
"""


class IncidentIndexTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.log = self.root / "SRE.log"
        self.log.write_text(LOG, encoding="utf-8")
        self.incidents = self.root / "incidents"
        report = self.incidents / "KD-8608" / "report.md"
        report.parent.mkdir(parents=True)
        report.write_text(
            "## 6. Root-cause assessment\n- Root cause (most likely): CoreDNS packet loss on conntrack\n",
            encoding="utf-8",
        )

    def tearDown(self):
        self.temp.cleanup()

    def index(self):
        return {item["key"]: item for item in incident_index.build_index(LOG, self.incidents)}

    def run_main(self, *argv):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = incident_index.main(
                ["--log", str(self.log), "--incidents", str(self.incidents), *argv]
            )
        return code, stdout.getvalue()

    def test_old_entry_without_ticket_parsed(self):
        entry = incident_index.parse_entry("2026-11-25T23:00", LOG.splitlines()[1:16])
        self.assertEqual(entry["key"], "geralt-20261125")
        self.assertEqual(entry["service"], "production-zoltan-geralt (Jira CWP-15890)")
        self.assertIsNone(entry["ticket"])
        self.assertEqual(entry["open_actions"], 1)

    def test_entries_merge_per_key_with_latest_values(self):
        geralt = self.index()["geralt-20261125"]
        self.assertEqual(geralt["entries"], 2)
        self.assertEqual(geralt["first"], "2026-11-25T23:00")
        self.assertEqual(geralt["last"], "2026-11-26T10:00")
        self.assertEqual(geralt["ticket"], "CWP-15890")
        self.assertEqual(geralt["status"], "monitoring")
        self.assertEqual(geralt["mode"], "PLAN")
        self.assertEqual(geralt["statuses"], ["investigating", "monitoring"])
        self.assertEqual(geralt["open_actions"], 2)

    def test_open_actions_skip_applied(self):
        self.assertEqual(self.index()["KD-8608"]["open_actions"], 1)

    def test_report_root_cause_preferred_and_searchable(self):
        code, stdout = self.run_main("--grep", "conntrack")
        self.assertEqual(code, 0)
        self.assertTrue(stdout.startswith("KD-8608 | production EKS kontoprod konto-front |"))
        self.assertIn("root cause: most likely — CoreDNS packet loss on conntrack", stdout)
        self.assertNotIn("geralt", stdout)

    def test_default_output_newest_first(self):
        _, stdout = self.run_main()
        keys = [line.split(" | ")[0] for line in stdout.splitlines()]
        self.assertEqual(keys, ["KD-8608", "geralt-20261125"])

    def test_grep_matches_hypotheses_case_insensitive(self):
        _, stdout = self.run_main("--grep", "oomkilled")
        self.assertEqual([line.split(" | ")[0] for line in stdout.splitlines()], ["geralt-20261125"])

    def test_service_and_exclude_filters(self):
        _, stdout = self.run_main("--service", "KONTO")
        self.assertEqual(stdout.splitlines()[0].split(" | ")[0], "KD-8608")
        _, stdout = self.run_main("--service", "konto", "--exclude", "KD-8608")
        self.assertEqual(stdout, "no incidents matched\n")

    def test_stats(self):
        code, stdout = self.run_main("--stats")
        self.assertEqual(code, 0)
        self.assertEqual(
            stdout,
            "incidents: 2\n"
            "status: monitoring=1 recurring=1\n"
            "environment: production CUEEKSPROD2 eal-zoltan=1 production EKS kontoprod konto-front=1\n"
            "root cause: confirmed=1 most likely=1\n"
            "recurring: KD-8608\n"
            "open actions: 3\n",
        )

    def test_missing_log_and_bad_pattern_exit_2(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertEqual(incident_index.main(["--log", str(self.root / "missing.log")]), 2)
            self.assertEqual(incident_index.main(["--log", str(self.log), "--grep", "("]), 2)
        self.assertIn("cannot read log", stderr.getvalue())
        self.assertIn("invalid grep pattern", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
