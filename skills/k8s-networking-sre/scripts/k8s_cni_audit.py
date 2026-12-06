#!/usr/bin/env python3
"""
k8s_cni_audit.py

Purpose:
    Read-only CLI for the `k8s-cni-troubleshooting` skill. Detects the active
    CNI family, audits `FailedCreatePodSandBox` events and wedged `Terminating`
    pods leaking IPAM addresses, computes AWS VPC CNI ENI pod density, and
    checks Cilium nodes for `datapath: uninitialized` ("quiet node") drift.

Role in project:
    CLI entrypoint delegating Kubernetes and IPAM logic to `cni_ipam_lib.py`.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# External calls: Path(__file__).resolve().parent — locates sibling module directory.
SCRIPT_DIR = str(Path(__file__).resolve().parent)
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

# External module import: cni_ipam_lib provides read-only CNI audit primitives.
import cni_ipam_lib as lib  # noqa: E402


def build_arg_parser() -> argparse.ArgumentParser:
    """
    Create the CLI argument parser for CNI audit subcommands.

    Inputs:
        None.

    Outputs:
        argparse.ArgumentParser: Configured parser with `detect`, `ipam-audit`,
        `cilium-check`, and `eni-math`.
    """
    # External call: argparse.ArgumentParser(prog, description) — builds CLI parser.
    parser = argparse.ArgumentParser(
        prog="k8s_cni_audit.py",
        description="Read-only Kubernetes CNI, IPAM exhaustion, and Cilium datapath audit CLI.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_det = sub.add_parser("detect", help="Detect active CNI DaemonSet family in kube-system.")
    p_det.add_argument("--namespace", default="kube-system", help="CNI namespace (default: kube-system).")

    sub.add_parser("ipam-audit", help="Audit FailedCreatePodSandBox events and wedged Terminating pods.")

    p_cil = sub.add_parser("cilium-check", help="Check every Cilium node for datapath initialization.")
    p_cil.add_argument("--namespace", default="kube-system", help="Cilium namespace (default: kube-system).")

    p_eni = sub.add_parser("eni-math", help="Compute AWS VPC CNI max pods per node from ENI limits.")
    p_eni.add_argument("--enis", type=int, required=True, help="Max ENIs for instance type (e.g., 4 for m5.xlarge).")
    p_eni.add_argument("--ips-per-eni", type=int, required=True, help="Max IPv4s per ENI (e.g., 15 for m5.xlarge).")
    p_eni.add_argument("--prefix-delegation", action="store_true", help="Enable /28 prefix delegation math.")

    return parser


def handle_detect(args: argparse.Namespace) -> int:
    """
    Detect active CNI DaemonSets and print JSON summary.

    Inputs:
        args (argparse.Namespace): Parsed arguments with `namespace`.

    Outputs:
        int: Exit code `0`.
    """
    # External call: lib.detect_cni_family(namespace) — inspects kube-system DaemonSets.
    res = lib.detect_cni_family(namespace=args.namespace)
    # External call: json.dumps(obj, indent) — prints formatted JSON output.
    print(json.dumps(res, indent=2))
    return 0


def handle_ipam_audit(_args: argparse.Namespace) -> int:
    """
    Audit sandbox creation failures and wedged terminating pods leaking IPs.

    Inputs:
        _args (argparse.Namespace): Unused parsed arguments.

    Outputs:
        int: Exit code `1` if any IP exhaustion event or wedged pod is found, else `0`.
    """
    # External call: lib.audit_sandbox_failures() — fetches and classifies FailedCreatePodSandBox events.
    events = lib.audit_sandbox_failures()
    # External call: lib.find_wedged_terminating_pods() — lists pods stuck in Terminating.
    wedged = lib.find_wedged_terminating_pods()
    report = {"sandbox_failures": events, "wedged_terminating_pods": wedged}
    # External call: json.dumps(obj, indent) — serializes audit report.
    print(json.dumps(report, indent=2))
    return 1 if (events or wedged) else 0


def handle_cilium_check(args: argparse.Namespace) -> int:
    """
    Inspect all Cilium pods for uninitialized ("quiet node") datapaths.

    Inputs:
        args (argparse.Namespace): Parsed arguments with `namespace`.

    Outputs:
        int: Exit code `1` if any node is uninitialized, else `0`.
    """
    # External call: lib.check_cilium_quiet_nodes(namespace) — runs cilium status --brief per node.
    nodes = lib.check_cilium_quiet_nodes(namespace=args.namespace)
    # External call: json.dumps(obj, indent) — prints per-node Cilium status.
    print(json.dumps({"nodes": nodes}, indent=2))
    has_quiet = any(not n["initialized"] for n in nodes)
    return 1 if has_quiet else 0


def handle_eni_math(args: argparse.Namespace) -> int:
    """
    Calculate and print AWS VPC CNI pod capacity from ENI and IPv4 limits.

    Inputs:
        args (argparse.Namespace): Parsed arguments with `enis`, `ips_per_eni`, `prefix_delegation`.

    Outputs:
        int: Exit code `0`.
    """
    # External call: lib.calculate_eni_pod_capacity(...) — applies VPC CNI ENI formula.
    cap = lib.calculate_eni_pod_capacity(args.enis, args.ips_per_eni, args.prefix_delegation)
    # External call: json.dumps(obj, indent) — outputs capacity JSON.
    print(json.dumps(cap, indent=2))
    return 0


def main() -> int:
    """
    Parse CLI arguments and dispatch to the requested CNI audit handler.

    Inputs:
        None (reads `sys.argv`).

    Outputs:
        int: Process exit code.
    """
    parser = build_arg_parser()
    # External call: argparse.ArgumentParser.parse_args() — parses sys.argv.
    args = parser.parse_args()
    dispatch = {
        "detect": handle_detect,
        "ipam-audit": handle_ipam_audit,
        "cilium-check": handle_cilium_check,
        "eni-math": handle_eni_math,
    }
    return dispatch[args.command](args)


if __name__ == "__main__":
    # External call: sys.exit(code) — terminates interpreter with handler exit code.
    sys.exit(main())
