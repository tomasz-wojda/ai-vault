#!/usr/bin/env python3

from __future__ import annotations

import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = SKILL_ROOT / "scripts"


def load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


check_contract = load_script("check_contract")
scan_context = load_script("scan_context")


VALID_CONTRACT = """# LEARNING CONTRACT [KD-7100]

- Target: CoreDNS conntrack exhaustion diagnosis on EKS worker nodes.
- Source: KD-7100
- Depth: Independence
- Mastery Proof: Isolate the dropping node datapath from raw metrics without AI hints.
- AI May Perform: Format fixture tables and extract raw Prometheus time slices.
- AI May Support: Explain nf_conntrack hash sizing and review my causal hypothesis.
- Learner Must Perform: Formulate competing hypotheses and pick the discriminating query personally.
- Collaboration Role: Sparring
- Information Verification: Verify counters against node kernel metrics via read-only diagnostics.
- Competence Verification: Solve one unseen historical DNS drop replay without hints.
- Review After: 2027-01-15

Remaining 20% (not STE100): CoreDNS, conntrack, nf_conntrack, EKS, Prometheus, KD-7100, R-03
"""


class CheckContractTests(unittest.TestCase):
    def test_valid_contract_passes_ste100_and_schema(self):
        result = check_contract.validate_document(VALID_CONTRACT)
        self.assertTrue(result["valid"], result["violations"])
        self.assertGreaterEqual(result["ste_ratio"], 0.80)

    def test_missing_required_fields_fails(self):
        broken = VALID_CONTRACT.replace("- Review After: 2027-01-15\n", "")
        result = check_contract.validate_document(broken)
        self.assertFalse(result["valid"])
        self.assertTrue(
            any("Review After" in v for v in result["violations"]),
            result["violations"],
        )

    def test_legacy_execution_role_is_rejected(self):
        legacy = VALID_CONTRACT.replace(
            "- Collaboration Role: Sparring",
            "- Collaboration Role: Execution",
        )
        result = check_contract.validate_document(legacy)
        self.assertFalse(result["valid"])
        self.assertTrue(
            any("Collaboration Role" in v for v in result["violations"]),
            result["violations"],
        )

    def test_missing_remaining_20_percent_footer_fails(self):
        no_footer = "\n".join(
            line
            for line in VALID_CONTRACT.splitlines()
            if not line.startswith("Remaining 20%")
        )
        result = check_contract.validate_document(no_footer)
        self.assertFalse(result["valid"])
        self.assertTrue(
            any("Remaining 20%" in v for v in result["violations"]),
            result["violations"],
        )

    def test_passive_and_overlong_sentences_fail_ste_ratio(self):
        non_ste = """# LEARNING CONTRACT [INC-42]

- Target: Packets were dropped by the proxy when upstream connection pool idle timeout thresholds were exceeded during peak regional traffic bursts across multiple availability zones today.
- Source: INC-42
- Depth: Application
- Mastery Proof: What diagnostic query should be executed by the operator when unexpected latency spikes are observed across ingress pods during regional failover drills?
- AI May Perform: Raw logs are collected and normalized by the helper script whenever historical evidence bundles are inspected during replay sessions.
- AI May Support: Hints are given by the tutor when prerequisites are missed by the learner during complex distributed systems debugging exercises.
- Learner Must Perform: Hypotheses are ranked by the engineer after telemetry snapshots are reviewed.
- Collaboration Role: Consultation
- Information Verification: Metrics are validated against Prometheus snapshots.
- Competence Verification: Replay is completed without hints.
- Review After: 2027-01-20

Remaining 20% (not STE100): Prometheus, INC-42
"""
        result = check_contract.validate_document(non_ste)
        self.assertFalse(result["valid"])
        self.assertLess(result["ste_ratio"], 0.80)

    def test_fenced_code_blocks_do_not_penalize_prose_ratio(self):
        with_code = (
            VALID_CONTRACT
            + "\n```bash\nkubectl -n kube-system get pods -l k8s-app=kube-dns -o wide --context prod-cluster-east-01\n```\n"
        )
        result = check_contract.validate_document(with_code)
        self.assertTrue(result["valid"], result["violations"])

    def test_summary_only_validation(self):
        summary = """## Summary (STE)

The engineer traced UDP packet drops on node eth0 during peak DNS bursts.
The engineer predicted the conntrack table saturation threshold before running the check.
The Cold Solo replay passed without AI hints.

Remaining 20% (not STE100): UDP, eth0, DNS, conntrack
"""
        result = check_contract.validate_document(summary, summary_only=True)
        self.assertTrue(result["valid"], result["violations"])

    def test_excess_noun_cluster_is_detected(self):
        self.assertTrue(
            check_contract.has_excess_noun_cluster(
                "Check the database connection pool timeout threshold now."
            )
        )
        self.assertFalse(
            check_contract.has_excess_noun_cluster(
                "Check the timeout threshold of the database connection pool."
            )
        )


SAMPLE_WORKLOG = """================================================================================
  TICKET: KD-7100
  Summary:    Harden Traefik idle timeout on kontoprod2
  Status:     In Progress
================================================================================

================================================================================
  REFERENCED REPOSITORIES
================================================================================
repos/TVN-eks_konto-eks_konto

================================================================================
  FINDINGS
================================================================================
1.1 Upstream keep-alive closes at 60s while Traefik holds sockets for 90s.

================================================================================
  PROPOSED ACTIONS
================================================================================
  [ ] 1.1 Align serversTransport forwardingTimeouts

================================================================================
  STATUS
================================================================================
RESEARCH
"""


def build_incident_report(status: str, report_state: str) -> str:
    return f"""# Incident investigation — INC-900

## 1. Executive summary
- Report state: {report_state}
- Go/No-go: READY — verified
- Status: {status}
- Severity: SEV-2
- Outage start (UTC): 2026-12-10T10:00Z
- Detected (UTC): 2026-12-10T10:04Z
- Mitigated (UTC): 2026-12-10T10:25Z
- Outage end (UTC): 2026-12-10T10:26Z
- Incident end (UTC): 2026-12-10T11:00Z
- Exit criteria: 5xx < 0.1% for 30m
- Affected service/environment: oauth-api / prod
- User/business impact: 14% token refresh failures
- Root-cause status and confidence: confirmed (high)

## 2. Architecture and failure path
Client -> Traefik -> oauth-api -> Redis

## 3. Timeline (UTC)
| Time | Event / observation | Source | Fact or inference |
|---|---|---|---|
| 10:00Z | 502 rate rose to 14% | New Relic | Fact |
| 10:20Z | Redis maxclients limit reached | Prometheus | Fact |

## 5. Hypotheses and tests
H1: SECRET_HYPOTHESIS_REDIS_MAXCLIENTS

## 6. Root-cause assessment
- Root cause (confirmed / most likely / undetermined): SECRET_ROOT_CAUSE_POOL_LEAK

## 7. Remediation
SECRET_REMEDIATION_PATCH_POOL
"""


class ScanContextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, rel_path: str, content: str) -> Path:
        full = self.ws / rel_path
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(content, encoding="utf-8")
        return full

    def test_active_worklog_sets_r29_true(self):
        self.write("worklog/2026-12-18_KD-7100.log", SAMPLE_WORKLOG)
        out = io.StringIO()
        with redirect_stdout(out):
            code = scan_context.main(
                ["--workspace-root", str(self.ws), "--worklog", "KD-7100", "--json"]
            )
        self.assertEqual(code, 0)
        data = json.loads(out.getvalue())
        self.assertTrue(data["active_r29"])
        self.assertEqual(data["ticket_key"], "KD-7100")
        self.assertIn("repos/TVN-eks_konto-eks_konto", data["referenced_repositories"])
        self.assertEqual(len(data["proposed_actions"]), 1)

    def test_archived_done_worklog_sets_r29_false(self):
        self.write("worklog/done/2026-11-01_KD-7100.log", SAMPLE_WORKLOG)
        out = io.StringIO()
        with redirect_stdout(out):
            code = scan_context.main(
                ["--workspace-root", str(self.ws), "--worklog", "KD-7100", "--json"]
            )
        self.assertEqual(code, 0)
        data = json.loads(out.getvalue())
        self.assertFalse(data["active_r29"])

    def test_active_incidents_trigger_circuit_breaker(self):
        for active_status in ("investigating", "mitigating", "recurring"):
            self.write(
                f"incidents/INC-{active_status}/report.md",
                build_incident_report(active_status, "RESEARCH"),
            )
            out = io.StringIO()
            err = io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = scan_context.main(
                    [
                        "--workspace-root",
                        str(self.ws),
                        "--incident",
                        f"INC-{active_status}",
                        "--json",
                    ]
                )
            self.assertEqual(code, 3)
            data = json.loads(out.getvalue())
            self.assertFalse(data["allowed"])
            self.assertEqual(data["defer_to"], "sre-incident-investigation")

    def test_verified_incident_scan_and_replay_masking(self):
        self.write("incidents/INC-900/report.md", build_incident_report("resolved", "VERIFIED"))
        self.write("incidents/INC-900/postmortem.md", "SECRET_POSTMORTEM_LESSON")
        self.write("incidents/INC-900/evidence/prom_redis.txt", "redis_connected_clients 10000")

        scan_out = io.StringIO()
        with redirect_stdout(scan_out):
            code = scan_context.main(
                ["--workspace-root", str(self.ws), "--incident", "INC-900", "--mode", "scan", "--json"]
            )
        self.assertEqual(code, 0)
        scan_data = json.loads(scan_out.getvalue())
        self.assertTrue(scan_data["allowed"])
        self.assertIn("SECRET_ROOT_CAUSE_POOL_LEAK", scan_data["root_cause_assessment"])
        self.assertIn("SECRET_POSTMORTEM_LESSON", scan_data["postmortem"])

        replay_out = io.StringIO()
        with redirect_stdout(replay_out):
            replay_code = scan_context.main(
                ["--workspace-root", str(self.ws), "--incident", "INC-900", "--mode", "replay", "--json"]
            )
        self.assertEqual(replay_code, 0)
        raw_replay = replay_out.getvalue()
        replay_data = json.loads(raw_replay)
        self.assertTrue(replay_data["allowed"])
        self.assertEqual(replay_data["evidence_files"], ["evidence/prom_redis.txt"])
        self.assertNotIn("SECRET_HYPOTHESIS_REDIS_MAXCLIENTS", raw_replay)
        self.assertNotIn("SECRET_ROOT_CAUSE_POOL_LEAK", raw_replay)
        self.assertNotIn("SECRET_REMEDIATION_PATCH_POOL", raw_replay)
        self.assertNotIn("SECRET_POSTMORTEM_LESSON", raw_replay)


if __name__ == "__main__":
    unittest.main()
