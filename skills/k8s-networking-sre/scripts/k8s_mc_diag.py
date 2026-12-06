#!/usr/bin/env python3
"""
k8s_mc_diag.py

Purpose:
    Read-only CLI for the `k8s-multicluster-networking` skill. Checks cluster
    CIDR maps for overlaps, computes cross-region BDP and chatty RPC latency,
    diffs AWS VPC route-table JSON against expected reviewed CIDRs (War Story
    10 guardrail), and classifies 3-leg cross-region canary probe verdicts.

Role in project:
    CLI entrypoint delegating all calculations and diffs to `multicluster_lib.py`.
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

# External module import: multicluster_lib provides multi-cluster validation helpers.
import multicluster_lib as lib  # noqa: E402


def build_arg_parser() -> argparse.ArgumentParser:
    """
    Build CLI argument parser for multi-cluster networking diagnostics.

    Inputs:
        None.

    Outputs:
        argparse.ArgumentParser: Configured parser with `cidr-check`, `bdp`,
        `route-diff`, and `three-leg`.
    """
    # External call: argparse.ArgumentParser(prog, description) — creates CLI parser.
    parser = argparse.ArgumentParser(
        prog="k8s_mc_diag.py",
        description="Read-only Kubernetes multi-cluster CIDR, BDP, TGW route-diff, and 3-leg verdict CLI.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_cidr = sub.add_parser("cidr-check", help="Check a JSON map of label->CIDR strings for overlaps.")
    p_cidr.add_argument("--file", required=True, help="Path to JSON file mapping cluster/range names to CIDRs.")

    p_bdp = sub.add_parser("bdp", help="Compute cross-region BDP and sequential RPC latency budget.")
    p_bdp.add_argument("--bandwidth-mbps", type=float, required=True, help="Link bandwidth in Mbps (e.g., 1000).")
    p_bdp.add_argument("--rtt-ms", type=float, required=True, help="Cross-region RTT in ms (e.g., 75).")
    p_bdp.add_argument("--round-trips", type=int, default=1, help="Sequential round trips per request (default: 1).")

    p_rt = sub.add_parser("route-diff", help="Diff AWS describe-route-tables JSON against expected remote CIDRs.")
    p_rt.add_argument("--routes-file", required=True, help="Path to JSON routes array from aws ec2 describe-route-tables.")
    p_rt.add_argument("--expect", nargs="+", required=True, help="Expected remote CIDRs (e.g., 10.44.0.0/16 10.45.0.0/16).")

    p_leg = sub.add_parser("three-leg", help="Classify 3-leg cross-region canary probe outcome.")
    p_leg.add_argument("--dns", choices=["ok", "fail"], required=True, help="Private DNS leg status.")
    p_leg.add_argument("--node-ping", choices=["ok", "fail"], required=True, help="Cross-region node-IP ping status.")
    p_leg.add_argument("--pod-probe", choices=["ok", "fail"], required=True, help="Cross-region pod-IP probe status.")

    return parser


def handle_cidr_check(args: argparse.Namespace) -> int:
    """
    Load CIDR map JSON file and check for overlaps or invalid CIDRs.

    Inputs:
        args (argparse.Namespace): Parsed arguments with `file`.

    Outputs:
        int: Exit code `0` if valid and non-overlapping, else `1`.
    """
    # External calls: Path(args.file).read_text / json.loads — loads CIDR map JSON.
    cidr_map = json.loads(Path(args.file).read_text(encoding="utf-8"))
    # External call: lib.check_cidr_overlaps(cidr_map) — tests pairwise CIDR overlap.
    report = lib.check_cidr_overlaps(cidr_map)
    # External call: json.dumps(obj, indent) — prints report JSON.
    print(json.dumps(report, indent=2))
    return 0 if report["valid"] else 1


def handle_bdp(args: argparse.Namespace) -> int:
    """
    Calculate and print cross-region BDP and sequential RPC latency metrics.

    Inputs:
        args (argparse.Namespace): Parsed arguments with `bandwidth_mbps`, `rtt_ms`, `round_trips`.

    Outputs:
        int: Exit code `0`.
    """
    # External call: lib.calculate_bdp_bytes(...) — computes BDP and RPC latency.
    report = lib.calculate_bdp_bytes(args.bandwidth_mbps, args.rtt_ms, args.round_trips)
    # External call: json.dumps(obj, indent) — outputs calculation JSON.
    print(json.dumps(report, indent=2))
    return 0


def handle_route_diff(args: argparse.Namespace) -> int:
    """
    Diff a saved AWS route-table JSON file against expected reviewed remote CIDRs.

    Inputs:
        args (argparse.Namespace): Parsed arguments with `routes_file` and `expect`.

    Outputs:
        int: Exit code `0` if all expected CIDRs are active, else `1`.
    """
    # External calls: Path(args.routes_file).read_text / json.loads — reads AWS route list JSON.
    raw = json.loads(Path(args.routes_file).read_text(encoding="utf-8"))
    routes = raw if isinstance(raw, list) else raw.get("Routes", [])
    # External call: lib.diff_expected_routes(expected, routes) — finds missing/blackholed CIDRs.
    report = lib.diff_expected_routes(args.expect, routes)
    # External call: json.dumps(obj, indent) — outputs diff report JSON.
    print(json.dumps(report, indent=2))
    return 0 if report["healthy"] else 1


def handle_three_leg_verdict(args: argparse.Namespace) -> int:
    """
    Classify the 3-leg cross-region probe outcome into a root-cause action.

    Inputs:
        args (argparse.Namespace): Parsed arguments with `dns`, `node_ping`, `pod_probe`.

    Outputs:
        int: Exit code `0` if all legs healthy, else `1`.
    """
    # External call: lib.evaluate_three_leg_probe(...) — determines cross-region fault class.
    verdict = lib.evaluate_three_leg_probe(
        private_dns_ok=(args.dns == "ok"),
        node_ping_ok=(args.node_ping == "ok"),
        pod_probe_ok=(args.pod_probe == "ok"),
    )
    # External call: json.dumps(obj, indent) — outputs verdict JSON.
    print(json.dumps(verdict, indent=2))
    return 0 if verdict["classification"] == "healthy" else 1


def main() -> int:
    """
    Parse CLI arguments and dispatch to the selected multi-cluster diagnostic handler.

    Inputs:
        None (reads `sys.argv`).

    Outputs:
        int: Process exit code.
    """
    parser = build_arg_parser()
    # External call: argparse.ArgumentParser.parse_args() — parses sys.argv.
    args = parser.parse_args()
    dispatch = {
        "cidr-check": handle_cidr_check,
        "bdp": handle_bdp,
        "route-diff": handle_route_diff,
        "three-leg": handle_three_leg_verdict,
    }
    return dispatch[args.command](args)


if __name__ == "__main__":
    # External call: sys.exit(code) — exits with handler return code.
    sys.exit(main())
