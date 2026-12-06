#!/usr/bin/env python3
"""
k8s_net_triage.py

Purpose:
    Read-only CLI entrypoint for the `k8s-network-triage` hub skill.
    Provides subcommands for symptom-to-spoke routing, cluster-wide health
    checks, empty-upstream endpoint checks, the keystone pod-IP `curl` probe,
    and live read-only cluster artifact capture.

Role in project:
    Orchestrates Chapter 10 triage commands by delegating Kubernetes execution
    and classification logic to `triage_lib.py`.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Ensure sibling library `triage_lib.py` is importable from any working directory.
# External calls: Path(__file__).resolve().parent — resolves script directory path.
SCRIPT_DIR = str(Path(__file__).resolve().parent)
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

# External module import: triage_lib implements all read-only triage primitives.
import triage_lib as lib  # noqa: E402


def build_arg_parser() -> argparse.ArgumentParser:
    """
    Build the CLI argument parser with all read-only hub triage subcommands.

    Inputs:
        None.

    Outputs:
        argparse.ArgumentParser: Configured parser supporting `route`,
        `cluster-check`, `endpoints`, `keystone-probe`, and `capture`.
    """
    # External call: argparse.ArgumentParser(prog, description) — creates root CLI parser.
    parser = argparse.ArgumentParser(
        prog="k8s_net_triage.py",
        description="Read-only Kubernetes networking triage hub CLI (Symptom Index + Chapter 10 runbook).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # Subcommand: route
    p_route = sub.add_parser("route", help="Classify a verbatim symptom and route to the target spoke skill(s).")
    p_route.add_argument("symptom", help="Verbatim error, alert, or incident symptom text.")

    # Subcommand: cluster-check
    sub.add_parser("cluster-check", help="Run Family 1 read-only cluster checks (nodes, sandbox failures, NetworkPolicies).")

    # Subcommand: endpoints
    p_ep = sub.add_parser("endpoints", help="Check ready vs not-ready endpoints for a Service (empty-upstream check).")
    p_ep.add_argument("--namespace", required=True, help="Service namespace.")
    p_ep.add_argument("--service", required=True, help="Service name.")

    # Subcommand: keystone-probe
    p_kp = sub.add_parser("keystone-probe", help="Run Chapter 10 keystone pod-IP curl probe directly between pods.")
    p_kp.add_argument("--src-namespace", required=True, help="Source pod namespace.")
    p_kp.add_argument("--src-pod", required=True, help="Source pod name.")
    p_kp.add_argument("--dst-pod-ip", required=True, help="Destination pod IP.")
    p_kp.add_argument("--dst-port", type=int, required=True, help="Destination TCP port.")
    p_kp.add_argument("--path", default="/", help="HTTP request path (default: /).")
    p_kp.add_argument("--max-time", type=int, default=5, help="curl --max-time seconds (default: 5).")
    p_kp.add_argument("--container", default=None, help="Optional container name in source pod.")

    # Subcommand: capture
    p_cap = sub.add_parser("capture", help="Capture Chapter 10 Part 3 read-only live cluster artifacts.")
    p_cap.add_argument("--namespace", default=None, help="Optional affected namespace for pod/endpoint/policy capture.")

    return parser


def handle_route(args: argparse.Namespace) -> int:
    """
    Classify the provided symptom string and print ranked spoke skill recommendations.

    Inputs:
        args (argparse.Namespace): Parsed CLI arguments containing `symptom`.

    Outputs:
        int: Exit code `0`.
    """
    # External call: lib.classify_symptom(text) — matches symptom against Symptom Index rules.
    routing = lib.classify_symptom(args.symptom)
    # External call: json.dumps(obj, indent) — serializes routing recommendation to JSON.
    print(json.dumps(routing, indent=2))
    return 0


def handle_cluster_check(_args: argparse.Namespace) -> int:
    """
    Collect and print Family 1 cluster-wide read-only health signals.

    Inputs:
        _args (argparse.Namespace): Unused parsed CLI arguments.

    Outputs:
        int: Exit code `1` if NotReady nodes or sandbox failure events exist, otherwise `0`.
    """
    # External call: lib.check_cluster_wide_signals() — inspects nodes, sandbox events, and NetworkPolicies.
    signals = lib.check_cluster_wide_signals()
    # External call: json.dumps(obj, indent) — prints cluster signal summary.
    print(json.dumps(signals, indent=2))
    has_issue = bool(signals["not_ready_nodes"] or signals["sandbox_failure_events"])
    return 1 if has_issue else 0


def handle_endpoints(args: argparse.Namespace) -> int:
    """
    Inspect Service endpoints and flag an empty-upstream condition.

    Inputs:
        args (argparse.Namespace): Parsed CLI arguments with `namespace` and `service`.

    Outputs:
        int: Exit code `1` if empty upstream or lookup error, otherwise `0`.
    """
    # External call: lib.check_service_endpoints(namespace, service) — fetches ready/not-ready addresses.
    report = lib.check_service_endpoints(args.namespace, args.service)
    # External call: json.dumps(obj, indent) — prints endpoint report.
    print(json.dumps(report, indent=2))
    return 1 if report["empty_upstream"] else 0


def handle_keystone_probe(args: argparse.Namespace) -> int:
    """
    Run the keystone pod-IP `curl` probe and print its routing verdict.

    Inputs:
        args (argparse.Namespace): Parsed CLI arguments for source pod and destination IP/port.

    Outputs:
        int: Exit code `0` if verdict is `reachable`, otherwise `1`.
    """
    # External call: lib.run_keystone_pod_probe(...) — executes direct pod-IP curl probe.
    result = lib.run_keystone_pod_probe(
        src_namespace=args.src_namespace,
        src_pod=args.src_pod,
        dst_pod_ip=args.dst_pod_ip,
        dst_port=args.dst_port,
        path=args.path,
        max_time=args.max_time,
        container=args.container,
    )
    # External call: json.dumps(obj, indent) — prints probe verdict and spoke handoff hint.
    print(json.dumps(result, indent=2))
    return 0 if result["verdict"] == "reachable" else 1


def handle_capture(args: argparse.Namespace) -> int:
    """
    Capture live read-only cluster artifacts for incident evidence and postmortem timelines.

    Inputs:
        args (argparse.Namespace): Parsed CLI arguments with optional `namespace`.

    Outputs:
        int: Exit code `0`.
    """
    # External call: lib.collect_cluster_capture_bundle(namespace) — collects live read-only snapshot.
    bundle = lib.collect_cluster_capture_bundle(namespace=args.namespace)
    # External call: json.dumps(obj, indent) — serializes artifact bundle to JSON.
    print(json.dumps(bundle, indent=2))
    return 0


def main() -> int:
    """
    Parse command-line arguments and invoke the selected triage subcommand handler.

    Inputs:
        None (reads `sys.argv`).

    Outputs:
        int: Process exit status code.
    """
    parser = build_arg_parser()
    # External call: argparse.ArgumentParser.parse_args() — parses sys.argv into Namespace.
    args = parser.parse_args()

    handlers = {
        "route": handle_route,
        "cluster-check": handle_cluster_check,
        "endpoints": handle_endpoints,
        "keystone-probe": handle_keystone_probe,
        "capture": handle_capture,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    # External call: sys.exit(code) — exits interpreter with handler status code.
    sys.exit(main())
