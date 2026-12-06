"""
test_k8s_networking_sre.py

Purpose:
    Offline unit and CLI smoke test suite for all 7 Python diagnostic libraries
    and 7 CLI entrypoints bundled in `skills/k8s-networking-sre/scripts/`.

Role in project:
    Executed via `python3 -m unittest discover -s skills/k8s-networking-sre/tests -p 'test_*.py'`
    to verify parsing, auditing, and routing logic without touching any live
    Kubernetes cluster.
"""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

# Resolve scripts directory relative to this test file so discovery works from any CWD.
# External calls: Path(__file__).resolve().parents[1] — locates skill root directory.
SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = SKILL_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

# External module imports: all 7 read-only diagnostic libraries under scripts/.
import cni_ipam_lib  # noqa: E402
import dns_probe_lib  # noqa: E402
import ingress_audit_lib  # noqa: E402
import mesh_audit_lib  # noqa: E402
import multicluster_lib  # noqa: E402
import netpol_eval_lib  # noqa: E402
import triage_lib  # noqa: E402


class TriageLibTest(unittest.TestCase):
    """Unit tests for symptom classification and reference routing in `triage_lib`."""

    def test_classify_dns_symptom(self) -> None:
        """Verify DNS symptoms route to CoreDNS reference (`03-coredns-nodelocal-dns.md`)."""
        # External call: triage_lib.classify_symptom(text) — matches symptom text against rules.
        res = triage_lib.classify_symptom("SERVFAIL for in-cluster names and NXDOMAIN burst in CoreDNS")
        self.assertEqual(res["top_spoke"], "k8s-dns-troubleshooting")
        self.assertEqual(res["top_reference"], "references/03-coredns-nodelocal-dns.md")

    def test_classify_mesh_and_multicluster_symptoms(self) -> None:
        """Verify mesh and multi-cluster TGW symptoms route to their exact chapter references."""
        # External call: triage_lib.classify_symptom(text) — classifies mTLS 503 symptom.
        mesh = triage_lib.classify_symptom("503 RBAC: access denied after STRICT rollout")
        self.assertEqual(mesh["top_reference"], "references/05-service-mesh-envoy-ambient.md")

        # External call: triage_lib.classify_symptom(text) — classifies TGW route symptom.
        mc = triage_lib.classify_symptom("cross-region TGW pod CIDR timeout and MTU 8500")
        self.assertEqual(mc["top_reference"], "references/08-multicluster-transit-gateway.md")

    def test_classify_unknown_symptom_falls_back(self) -> None:
        """Verify unrecognized symptom text falls back to triage runbook reference."""
        # External call: triage_lib.classify_symptom(text) — tests fallback path.
        res = triage_lib.classify_symptom("unexplained generic glitch")
        self.assertEqual(res["top_reference"], "references/00-triage-runbook-and-symptom-index.md")


class DnsProbeLibTest(unittest.TestCase):
    """Unit tests for `dig` parsing, Corefile loop auditing, and Prometheus DNS metrics."""

    def test_parse_dig_noerror_and_timeout(self) -> None:
        """Verify `parse_dig_output` parses NOERROR answers/latency and timeouts accurately."""
        dig_ok = (
            ";; ->>HEADER<<- opcode: QUERY, status: NOERROR, id: 4412\n"
            ";; ANSWER SECTION:\n"
            "api.partner.example. 30 IN A 203.0.113.10\n"
            ";; Query time: 3 ms\n"
        )
        # External call: dns_probe_lib.parse_dig_output(raw) — parses dig +stats output.
        ok = dns_probe_lib.parse_dig_output(dig_ok)
        self.assertEqual(ok["status"], "NOERROR")
        self.assertEqual(ok["query_time_ms"], 3)
        self.assertEqual(len(ok["answers"]), 1)
        self.assertFalse(ok["timed_out"])

        # External call: dns_probe_lib.parse_dig_output(raw) — parses timeout banner.
        to = dns_probe_lib.parse_dig_output(";; connection timed out; no servers could be reached")
        self.assertEqual(to["status"], "TIMEOUT")
        self.assertTrue(to["timed_out"])

    def test_inspect_corefile_loops(self) -> None:
        """Verify self-forward loops and missing `loop` directives are flagged."""
        bad_cf = ".:53 {\n  errors\n  forward . 10.42.0.10\n  cache 30\n}\n"
        # External call: dns_probe_lib.inspect_corefile_loops(...) — scans Corefile directives.
        bad = dns_probe_lib.inspect_corefile_loops(cluster_dns_ip="10.42.0.10", corefile_text=bad_cf)
        self.assertFalse(bad["loop_plugin_enabled"])
        self.assertEqual(len(bad["loop_risks"]), 2)
        self.assertEqual(bad["cache_ttls"], [30])

        good_cf = ".:53 {\n  errors\n  forward . /etc/resolv.conf\n  cache 30\n  loop\n}\n"
        # External call: dns_probe_lib.inspect_corefile_loops(...) — verifies clean Corefile.
        good = dns_probe_lib.inspect_corefile_loops(cluster_dns_ip="10.42.0.10", corefile_text=good_cf)
        self.assertTrue(good["loop_plugin_enabled"])
        self.assertEqual(good["loop_risks"], [])

    def test_parse_prometheus_dns_metrics(self) -> None:
        """Verify NodeLocal `< 80%` hit-rate alert triggers and CoreDNS hit rate computes."""
        sample = (
            'node_local_dns_cache_request_total{zone="cluster.local."} 1000\n'
            'node_local_dns_cache_hit{zone="cluster.local."} 720\n'
            'coredns_cache_hits_total{type="success"} 800\n'
            "coredns_cache_misses_total{} 200\n"
        )
        # External call: dns_probe_lib.parse_prometheus_dns_metrics(text) — parses exposition metrics.
        parsed = dns_probe_lib.parse_prometheus_dns_metrics(sample)
        self.assertEqual(parsed["nodelocal_hit_rate_pct"], 72.0)
        self.assertTrue(parsed["nodelocal_hit_rate_alert"])
        self.assertEqual(parsed["coredns_cache_hit_rate_pct"], 80.0)


class CniIpamLibTest(unittest.TestCase):
    """Unit tests for VPC CNI ENI capacity math and wedged Terminating pod detection."""

    def test_eni_capacity_and_wedged_pods(self) -> None:
        """Verify m5.xlarge capacity (58 pods) and detection of pods with deletionTimestamp."""
        # External call: cni_ipam_lib.calculate_eni_pod_capacity(...) — applies ENI IPAM formula.
        cap = cni_ipam_lib.calculate_eni_pod_capacity(4, 15, False)
        self.assertEqual(cap["max_pods_standard"], 58)
        # External call: cni_ipam_lib.calculate_eni_pod_capacity(...) — tests /28 prefix delegation.
        cap_pd = cni_ipam_lib.calculate_eni_pod_capacity(4, 15, True)
        self.assertEqual(cap_pd["max_pods_effective"], 4 * (14 * 16) + 2)

        pods = {
            "items": [
                {
                    "metadata": {
                        "namespace": "billing",
                        "name": "billing-wedged",
                        "deletionTimestamp": "2026-09-15T07:00:00Z",
                        "finalizers": ["cleanup.example/lock"],
                    },
                    "spec": {"nodeName": "ip-10-48-1-21"},
                    "status": {"podIP": "10.48.1.9"},
                },
                {
                    "metadata": {"namespace": "billing", "name": "billing-ok"},
                    "spec": {"nodeName": "ip-10-48-1-21"},
                    "status": {"podIP": "10.48.1.10"},
                },
            ]
        }
        # External call: cni_ipam_lib.find_wedged_terminating_pods(pods) — finds leaked IPs.
        wedged = cni_ipam_lib.find_wedged_terminating_pods(pods)
        self.assertEqual(len(wedged), 1)
        self.assertEqual(wedged[0]["pod"], "billing-wedged")


class IngressAuditLibTest(unittest.TestCase):
    """Unit tests for Ingress conflict detection, Prefix over-match, TLS inventory, and reload logs."""

    def test_conflicts_prefix_tls_and_logs(self) -> None:
        """Verify duplicate host+path detection, Prefix risks, TLS extraction, and log parsing."""
        ing_list = {
            "items": [
                {
                    "metadata": {"namespace": "shop", "name": "web"},
                    "spec": {
                        "tls": [{"secretName": "tls-ourshop", "hosts": ["api.ourshop.example"]}],
                        "rules": [
                            {
                                "host": "api.ourshop.example",
                                "http": {
                                    "paths": [
                                        {
                                            "path": "/api",
                                            "pathType": "Prefix",
                                            "backend": {"service": {"name": "shop-api"}},
                                        }
                                    ]
                                },
                            }
                        ],
                    },
                },
                {
                    "metadata": {"namespace": "billing", "name": "exporter"},
                    "spec": {
                        "rules": [
                            {
                                "host": "api.ourshop.example",
                                "http": {
                                    "paths": [
                                        {
                                            "path": "/api",
                                            "pathType": "Prefix",
                                            "backend": {"service": {"name": "exporter"}},
                                        }
                                    ]
                                },
                            }
                        ]
                    },
                },
            ]
        }
        # External calls: ingress_audit_lib.* — audits offline IngressList and log sample.
        conf = ingress_audit_lib.find_host_path_conflicts(ing_list)
        self.assertEqual(len(conf["conflicts"]), 1)
        self.assertEqual(len(ingress_audit_lib.audit_prefix_overmatch_risks(ing_list)), 2)
        self.assertEqual(ingress_audit_lib.inspect_ingress_tls_secrets(ing_list)[0]["secret_name"], "tls-ourshop")

        logs = (
            "W0915 Error on reload: execution of nginx -t failed\n"
            "W0915 conflict on location /api\n"
            "upstream timed out (110: Connection timed out)\n"
        )
        rel = ingress_audit_lib.check_controller_reload_errors(log_text=logs)
        self.assertEqual(len(rel["reload_errors"]), 1)
        self.assertEqual(len(rel["conflicts"]), 1)
        self.assertEqual(len(rel["upstream_errors"]), 1)


class MeshAuditLibTest(unittest.TestCase):
    """Unit tests for `istioctl proxy-status`, PeerAuthentication, and namespace revision drift."""

    def test_proxy_status_peer_auth_and_drift(self) -> None:
        """Verify NOT SYNCED detection, STRICT extraction, and multi-revision drift flag."""
        table = (
            "NAME CDS LDS EDS RDS\n"
            "pod-a.shop SYNCED SYNCED SYNCED SYNCED\n"
            "pod-b.shop NOT SYNCED SYNCED STALE SYNCED\n"
        )
        # External call: mesh_audit_lib.parse_proxy_status_table(table) — parses sync status rows.
        ps = mesh_audit_lib.parse_proxy_status_table(table)
        self.assertEqual(ps["total_proxies"], 2)
        self.assertEqual(ps["not_synced_count"], 1)

        pa_json = {
            "items": [
                {"metadata": {"namespace": "shop", "name": "default"}, "spec": {"mtls": {"mode": "STRICT"}}}
            ]
        }
        # External call: mesh_audit_lib.inventory_peer_authentications(pa_json) — inventories mTLS modes.
        self.assertEqual(mesh_audit_lib.inventory_peer_authentications(pa_json)[0]["mtls_mode"], "STRICT")

        ns_json = {
            "items": [
                {"metadata": {"name": "shop", "labels": {"istio.io/rev": "1-21"}}},
                {"metadata": {"name": "payments", "labels": {"istio.io/rev": "1-22"}}},
                {"metadata": {"name": "billing-batch", "labels": {}}},
            ]
        }
        # External call: mesh_audit_lib.audit_namespace_mesh_labels(ns_json) — detects rev drift.
        drift = mesh_audit_lib.audit_namespace_mesh_labels(ns_json)
        self.assertTrue(drift["revision_drift"])
        self.assertIn("billing-batch", drift["unmeshed_namespaces"])


class NetpolEvalLibTest(unittest.TestCase):
    """Unit tests for NetworkPolicy DNS-hole detection, ipBlock inventory, and Rule 5 coverage."""

    def test_dns_hole_ipblocks_and_coverage(self) -> None:
        """Verify egress default-deny without port 53 is flagged and 0.0.0.0/0 is marked broad."""
        np_json = {
            "items": [
                {
                    "metadata": {"namespace": "payments", "name": "default-deny"},
                    "spec": {
                        "podSelector": {},
                        "policyTypes": ["Ingress", "Egress"],
                        "ingress": [],
                        "egress": [],
                    },
                },
                {
                    "metadata": {"namespace": "shop", "name": "allow-ext"},
                    "spec": {
                        "podSelector": {"matchLabels": {"app": "web"}},
                        "policyTypes": ["Egress"],
                        "egress": [
                            {
                                "to": [{"ipBlock": {"cidr": "0.0.0.0/0"}}],
                                "ports": [{"protocol": "UDP", "port": 53}],
                            }
                        ],
                    },
                },
            ]
        }
        # External calls: netpol_eval_lib.* — audits DNS holes, ipBlocks, and pod coverage.
        holes = netpol_eval_lib.audit_dns_hole_risks(np_json)
        self.assertEqual(len(holes), 1)
        self.assertEqual(holes[0]["namespace"], "payments")

        ipbs = netpol_eval_lib.inventory_ipblocks(np_json)
        self.assertEqual(len(ipbs), 1)
        self.assertTrue(ipbs[0]["overly_broad"])

        cov = netpol_eval_lib.evaluate_policy_coverage("payments", {"app": "payment-service"}, np_json)
        self.assertTrue(cov["ingress_isolated"])
        self.assertTrue(cov["egress_isolated"])


class MulticlusterLibTest(unittest.TestCase):
    """Unit tests for CIDR overlap detection, BDP math, route-table diff, and 3-leg verdict."""

    def test_cidr_bdp_routes_and_three_leg(self) -> None:
        """Verify CIDR overlaps, 1 Gbps @ 75 ms BDP, missing static pod CIDR, and 3-leg verdict."""
        # External call: multicluster_lib.check_cidr_overlaps(map) — validates disjoint CIDRs.
        self.assertTrue(
            multicluster_lib.check_cidr_overlaps(
                {"p1-vpc": "10.40.0.0/16", "p1-pod": "10.41.0.0/16", "p2-pod": "10.45.0.0/16"}
            )["valid"]
        )
        self.assertFalse(
            multicluster_lib.check_cidr_overlaps(
                {"p1-pod": "10.41.0.0/16", "p2-pod": "10.41.128.0/17"}
            )["valid"]
        )

        # External call: multicluster_lib.calculate_bdp_bytes(...) — computes BDP and RPC latency.
        bdp = multicluster_lib.calculate_bdp_bytes(1000.0, 75.0, 20)
        self.assertAlmostEqual(bdp["bdp_mb"], 8.941, places=2)
        self.assertEqual(bdp["total_rpc_latency_ms"], 1500.0)

        # External call: multicluster_lib.diff_expected_routes(...) — detects missing pod CIDR route.
        diff = multicluster_lib.diff_expected_routes(
            ["10.44.0.0/16", "10.45.0.0/16"],
            [{"DestinationCidrBlock": "10.44.0.0/16", "State": "active"}],
        )
        self.assertFalse(diff["healthy"])
        self.assertEqual(diff["missing_cidrs"], ["10.45.0.0/16"])

        # External call: multicluster_lib.evaluate_three_leg_probe(...) — classifies War Story 10.
        leg = multicluster_lib.evaluate_three_leg_probe(True, True, False)
        self.assertEqual(leg["classification"], "missing-static-pod-cidr-route")


class CliSmokeTest(unittest.TestCase):
    """Subprocess smoke tests for all 7 read-only CLI entrypoints."""

    def test_all_clis_help_and_offline_subcommands(self) -> None:
        """Verify `--help` exits 0 on all 7 CLIs and offline commands emit valid JSON."""
        cli_names = [
            "k8s_net_triage.py",
            "k8s_dns_triage.py",
            "k8s_cni_audit.py",
            "k8s_ingress_audit.py",
            "k8s_mesh_audit.py",
            "k8s_netpol_audit.py",
            "k8s_mc_diag.py",
        ]
        for name in cli_names:
            # External call: subprocess.run(...) — runs CLI with --help to verify argparse wiring.
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / name), "--help"],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("usage:", proc.stdout.lower())

        # Offline subcommand smoke test: k8s_net_triage.py route
        # External call: subprocess.run(...) — runs route classification via CLI.
        p_route = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "k8s_net_triage.py"), "route", "nf_conntrack: table full"],
            capture_output=True,
            text=True,
            check=True,
        )
        # External call: json.loads(s) — validates JSON output from CLI.
        self.assertEqual(json.loads(p_route.stdout)["top_reference"], "references/01-packet-anatomy-mtu-conntrack.md")

        # Offline subcommand smoke test: k8s_cni_audit.py eni-math
        # External call: subprocess.run(...) — runs ENI capacity CLI calculation.
        p_eni = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "k8s_cni_audit.py"), "eni-math", "--enis", "4", "--ips-per-eni", "15"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(json.loads(p_eni.stdout)["max_pods_standard"], 58)

        # Offline subcommand smoke test: k8s_mc_diag.py three-leg
        # External call: subprocess.run(...) — runs 3-leg verdict CLI classification.
        p_leg = subprocess.run(
            [
                sys.executable,
                str(SCRIPTS_DIR / "k8s_mc_diag.py"),
                "three-leg",
                "--dns",
                "ok",
                "--node-ping",
                "ok",
                "--pod-probe",
                "fail",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(p_leg.returncode, 1)
        self.assertEqual(json.loads(p_leg.stdout)["classification"], "missing-static-pod-cidr-route")


if __name__ == "__main__":
    # External call: unittest.main() — executes test suite when invoked directly.
    unittest.main()
