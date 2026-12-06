#!/usr/bin/env python3
"""
k8s_dns_triage.py

Purpose:
    Read-only command-line interface implementing Chapter 3 Kubernetes DNS
    diagnostics: cluster DNS topology discovery, binary-split resolver probing
    (NodeLocal -> kube-dns ClusterIP -> direct CoreDNS replicas), Corefile loop
    auditing, `dnsPolicy: None` fleet scanning, `ndots:5` amplification checking,
    and CoreDNS/NodeLocal Prometheus metrics evaluation.

Role in project:
    CLI entrypoint for the `k8s-dns-troubleshooting` skill. Delegates all
    Kubernetes query and parsing operations to `dns_probe_lib.py`.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Ensure sibling library `dns_probe_lib.py` is importable regardless of current working directory.
# External calls: Path(__file__).resolve().parent — resolves directory of this script.
SCRIPT_DIR = str(Path(__file__).resolve().parent)
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

# External module import: dns_probe_lib provides all read-only DNS probing and parsing primitives.
import dns_probe_lib as lib  # noqa: E402


def build_arg_parser() -> argparse.ArgumentParser:
    """
    Construct the CLI argument parser and all read-only triage subcommands.

    Inputs:
        None.

    Outputs:
        argparse.ArgumentParser: Configured parser supporting `discover`,
        `probe-ladder`, `audit-corefile`, `audit-dnspolicy`, `ndots-check`,
        and `parse-metrics`.
    """
    # External call: argparse.ArgumentParser(prog, description) — creates root CLI parser.
    parser = argparse.ArgumentParser(
        prog="k8s_dns_triage.py",
        description="Read-only Kubernetes DNS / CoreDNS / NodeLocal DNSCache triage CLI.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # Subcommand: discover
    p_disc = sub.add_parser("discover", help="Discover kube-dns ClusterIP, CoreDNS replicas, and NodeLocal status.")
    p_disc.add_argument("--namespace", default="kube-system", help="DNS control-plane namespace (default: kube-system).")

    # Subcommand: probe-ladder
    p_probe = sub.add_parser(
        "probe-ladder",
        help="Run Chapter 3 binary-split dig probes (NodeLocal -> kube-dns -> each CoreDNS replica).",
    )
    p_probe.add_argument("--namespace", required=True, help="Namespace of the source pod.")
    p_probe.add_argument("--pod", required=True, help="Name of the source pod running dig.")
    p_probe.add_argument("--target", default="kubernetes.default.svc.cluster.local.", help="DNS name to probe.")
    p_probe.add_argument("--container", default=None, help="Optional container name inside the pod.")
    p_probe.add_argument("--nodelocal-ip", default=lib.DEFAULT_NODELOCAL_IP, help="NodeLocal DNSCache IP.")
    p_probe.add_argument("--time", type=int, default=2, dest="time_s", help="dig +time cap in seconds (default: 2).")
    p_probe.add_argument("--tries", type=int, default=1, help="dig +tries count (default: 1).")
    p_probe.add_argument("--dns-namespace", default="kube-system", help="Namespace of CoreDNS/kube-dns.")

    # Subcommand: audit-corefile
    p_cf = sub.add_parser("audit-corefile", help="Inspect CoreDNS Corefile for self-forward loops and cache TTL.")
    p_cf.add_argument("--dns-namespace", default="kube-system", help="Namespace of coredns ConfigMap.")
    p_cf.add_argument("--cluster-dns-ip", default="", help="Optional kube-dns ClusterIP (auto-discovered if omitted).")
    p_cf.add_argument("--file", default=None, help="Optional local Corefile path instead of querying cluster.")

    # Subcommand: audit-dnspolicy
    sub.add_parser("audit-dnspolicy", help="Find pods across all namespaces configured with dnsPolicy: None.")

    # Subcommand: ndots-check
    p_ndots = sub.add_parser(
        "ndots-check",
        help="Compare bare external lookup vs trailing-dot FQDN and count matching CoreDNS log lines.",
    )
    p_ndots.add_argument("--namespace", required=True, help="Namespace of source pod.")
    p_ndots.add_argument("--pod", required=True, help="Name of source pod.")
    p_ndots.add_argument("--domain", required=True, help="External hostname without trailing dot (e.g., api.partner.example).")
    p_ndots.add_argument("--server", default=lib.DEFAULT_NODELOCAL_IP, help="Resolver IP to query.")
    p_ndots.add_argument("--container", default=None, help="Optional container name.")
    p_ndots.add_argument("--tail", type=int, default=200, help="CoreDNS log lines to inspect (default: 200).")

    # Subcommand: parse-metrics
    p_met = sub.add_parser(
        "parse-metrics",
        help="Parse CoreDNS (:9153) or NodeLocal (:9253) Prometheus metrics from a file or stdin.",
    )
    p_met.add_argument("--file", default=None, help="Path to scraped metrics text file (reads stdin if omitted).")

    return parser


def handle_discover(args: argparse.Namespace) -> int:
    """
    Execute the `discover` subcommand and print cluster DNS topology JSON.

    Inputs:
        args (argparse.Namespace): Parsed CLI arguments containing `namespace`.

    Outputs:
        int: Process exit code (`0` on completion).
    """
    # External call: lib.discover_dns_topology(namespace) — queries kube-dns, CoreDNS, NodeLocal, and nodes.
    topo = lib.discover_dns_topology(namespace=args.namespace)
    # External call: json.dumps(obj, indent) — serializes dictionary to formatted JSON string.
    print(json.dumps(topo, indent=2))
    return 0


def handle_probe_ladder(args: argparse.Namespace) -> int:
    """
    Execute the binary-split DNS probe ladder from a source pod across NodeLocal,
    kube-dns ClusterIP, and every discovered CoreDNS replica IP.

    Inputs:
        args (argparse.Namespace): Parsed CLI arguments with pod, target, and timing caps.

    Outputs:
        int: Exit code `0` if all probes succeeded, `1` if any probe timed out or returned non-NOERROR.
    """
    # External call: lib.discover_dns_topology(namespace) — discovers live resolver endpoints.
    topo = lib.discover_dns_topology(namespace=args.dns_namespace)
    probes: list[dict[str, object]] = []

    if topo["nodelocal_present"]:
        # External call: lib.probe_dns_from_pod(...) — probes NodeLocal DNSCache with bounded dig.
        res = lib.probe_dns_from_pod(
            args.namespace, args.pod, args.nodelocal_ip, args.target, args.time_s, args.tries, args.container
        )
        res["layer"] = "nodelocal"
        probes.append(res)

    if topo["cluster_dns_ip"]:
        # External call: lib.probe_dns_from_pod(...) — probes kube-dns Service ClusterIP directly.
        res = lib.probe_dns_from_pod(
            args.namespace, args.pod, topo["cluster_dns_ip"], args.target, args.time_s, args.tries, args.container
        )
        res["layer"] = "kube-dns-service"
        probes.append(res)

    for pod_info in topo["coredns_pods"]:
        # Prefer pod_ip (equals host_ip when hostNetwork=true) to probe each CoreDNS replica directly.
        replica_ip = pod_info.get("pod_ip") or pod_info.get("host_ip")
        if not replica_ip:
            continue
        # External call: lib.probe_dns_from_pod(...) — probes individual CoreDNS replica IP.
        res = lib.probe_dns_from_pod(
            args.namespace, args.pod, replica_ip, args.target, args.time_s, args.tries, args.container
        )
        res["layer"] = f"coredns-replica:{pod_info.get('name')}"
        probes.append(res)

    output = {"topology_summary": topo, "probes": probes}
    # External call: json.dumps(obj, indent) — prints structured probe ladder output.
    print(json.dumps(output, indent=2))
    has_failure = any(p.get("timed_out") or p.get("status") != "NOERROR" for p in probes)
    return 1 if has_failure else 0


def handle_audit_corefile(args: argparse.Namespace) -> int:
    """
    Audit CoreDNS Corefile for self-forwarding loops, missing `loop` plugin, and cache TTL.

    Inputs:
        args (argparse.Namespace): Parsed CLI arguments with optional local `--file` or namespace.

    Outputs:
        int: `1` if loop risks or read errors are found, otherwise `0`.
    """
    corefile_text = None
    if args.file:
        # External call: Path(args.file).read_text(encoding) — reads local Corefile contents.
        corefile_text = Path(args.file).read_text(encoding="utf-8")

    cluster_ip = args.cluster_dns_ip
    if not cluster_ip and corefile_text is None:
        # External call: lib.discover_dns_topology(namespace) — resolves live kube-dns ClusterIP.
        topo = lib.discover_dns_topology(namespace=args.dns_namespace)
        cluster_ip = topo.get("cluster_dns_ip") or ""

    # External call: lib.inspect_corefile_loops(...) — scans Corefile directives for loops.
    report = lib.inspect_corefile_loops(
        coredns_namespace=args.dns_namespace,
        cluster_dns_ip=cluster_ip,
        corefile_text=corefile_text,
    )
    # External call: json.dumps(obj, indent) — prints Corefile audit report.
    print(json.dumps(report, indent=2))
    return 1 if (report["error"] or report["loop_risks"]) else 0


def handle_audit_dnspolicy(_args: argparse.Namespace) -> int:
    """
    List all pods across the cluster using `dnsPolicy: None`.

    Inputs:
        _args (argparse.Namespace): Unused parsed CLI arguments.

    Outputs:
        int: `0` on completion.
    """
    # External call: lib.audit_dnspolicy_none() — scans cluster pods for dnsPolicy: None.
    findings = lib.audit_dnspolicy_none()
    # External call: json.dumps(obj, indent) — serializes audit findings.
    print(json.dumps({"count": len(findings), "pods": findings}, indent=2))
    return 0


def handle_ndots_check(args: argparse.Namespace) -> int:
    """
    Probe a bare external domain versus its trailing-dot FQDN and count CoreDNS log hits.

    Inputs:
        args (argparse.Namespace): Parsed CLI arguments with pod, domain, resolver IP, and log tail.

    Outputs:
        int: `0` on completion.
    """
    bare = args.domain.rstrip(".")
    fqdn = f"{bare}."

    # External call: lib.probe_dns_from_pod(...) — probes bare domain (subject to ndots expansion).
    bare_res = lib.probe_dns_from_pod(args.namespace, args.pod, args.server, bare, 2, 1, args.container)
    # External call: lib.probe_dns_from_pod(...) — probes trailing-dot FQDN (bypasses search path).
    fqdn_res = lib.probe_dns_from_pod(args.namespace, args.pod, args.server, fqdn, 2, 1, args.container)
    # External call: lib.count_coredns_domain_queries(...) — counts recent CoreDNS log hits for domain.
    log_hits = lib.count_coredns_domain_queries(bare, tail_lines=args.tail)

    report = {
        "domain_bare": bare,
        "domain_fqdn": fqdn,
        "bare_probe": bare_res,
        "fqdn_probe": fqdn_res,
        "coredns_recent_log_hits": log_hits,
    }
    # External call: json.dumps(obj, indent) — prints ndots diagnostic comparison.
    print(json.dumps(report, indent=2))
    return 0


def handle_parse_metrics(args: argparse.Namespace) -> int:
    """
    Parse CoreDNS (:9153) or NodeLocal (:9253) Prometheus metrics from a file or stdin.

    Inputs:
        args (argparse.Namespace): Parsed CLI arguments with optional `--file` path.

    Outputs:
        int: `1` if NodeLocal hit-rate alert (`< 80%`) is triggered, otherwise `0`.
    """
    if args.file:
        # External call: Path(args.file).read_text(encoding) — loads Prometheus metrics from disk.
        raw = Path(args.file).read_text(encoding="utf-8")
    else:
        # External call: sys.stdin.read() — reads piped Prometheus metrics text from standard input.
        raw = sys.stdin.read()

    # External call: lib.parse_prometheus_dns_metrics(raw) — aggregates counters and evaluates 80% alert.
    parsed = lib.parse_prometheus_dns_metrics(raw)
    # External call: json.dumps(obj, indent) — prints metrics summary.
    print(json.dumps(parsed, indent=2))
    return 1 if parsed["nodelocal_hit_rate_alert"] else 0


def main() -> int:
    """
    Parse CLI arguments and dispatch to the selected read-only triage handler.

    Inputs:
        None (reads `sys.argv`).

    Outputs:
        int: Exit status code.
    """
    parser = build_arg_parser()
    # External call: argparse.ArgumentParser.parse_args() — parses command-line arguments from sys.argv.
    args = parser.parse_args()

    dispatch = {
        "discover": handle_discover,
        "probe-ladder": handle_probe_ladder,
        "audit-corefile": handle_audit_corefile,
        "audit-dnspolicy": handle_audit_dnspolicy,
        "ndots-check": handle_ndots_check,
        "parse-metrics": handle_parse_metrics,
    }
    return dispatch[args.command](args)


if __name__ == "__main__":
    # External call: sys.exit(code) — terminates process with the returned status code.
    sys.exit(main())
