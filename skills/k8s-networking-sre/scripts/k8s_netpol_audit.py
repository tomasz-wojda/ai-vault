#!/usr/bin/env python3
"""
k8s_netpol_audit.py

Purpose:
    Read-only CLI for the `k8s-network-policy-troubleshooting` skill. Detects
    egress-isolated namespaces missing port-53 DNS allows ("DNS hole"),
    inventories `ipBlock` CIDRs (flagging `0.0.0.0/0`), and evaluates Rule 5
    ingress/egress policy selection for a pod's labels.

Role in project:
    CLI entrypoint delegating Kubernetes queries and label-selector evaluation
    to `netpol_eval_lib.py`.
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

# External module import: netpol_eval_lib provides read-only NetworkPolicy evaluation primitives.
import netpol_eval_lib as lib  # noqa: E402


def build_arg_parser() -> argparse.ArgumentParser:
    """
    Construct CLI argument parser for NetworkPolicy auditing subcommands.

    Inputs:
        None.

    Outputs:
        argparse.ArgumentParser: Configured parser with `dns-hole`, `ipblocks`,
        and `coverage`.
    """
    # External call: argparse.ArgumentParser(prog, description) — creates CLI parser.
    parser = argparse.ArgumentParser(
        prog="k8s_netpol_audit.py",
        description="Read-only Kubernetes NetworkPolicy DNS-hole, ipBlock, and Rule-5 coverage audit CLI.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_dns = sub.add_parser("dns-hole", help="Find egress-isolated namespaces lacking a port-53 DNS allow rule.")
    p_dns.add_argument("--file", default=None, help="Optional JSON file from `kubectl get networkpolicy -A -o json`.")

    p_ipb = sub.add_parser("ipblocks", help="Inventory all ipBlock CIDRs and flag 0.0.0.0/0 rules.")
    p_ipb.add_argument("--file", default=None, help="Optional JSON file from `kubectl get networkpolicy -A -o json`.")

    p_cov = sub.add_parser("coverage", help="Evaluate Rule-5 Ingress/Egress policy coverage for a pod's labels.")
    p_cov.add_argument("--namespace", required=True, help="Target namespace.")
    p_cov.add_argument("--labels", default="", help="Comma-separated key=val pod labels (e.g., app=api,tier=backend).")
    p_cov.add_argument("--file", default=None, help="Optional JSON file from `kubectl get networkpolicy -n <ns> -o json`.")

    return parser


def _load_optional_json(file_path: str | None) -> dict[str, object] | None:
    """
    Load optional local JSON NetworkPolicy dump for offline evaluation.

    Inputs:
        file_path (str | None): Path to JSON file or None.

    Outputs:
        dict[str, object] | None: Parsed dict or None.
    """
    if not file_path:
        return None
    # External calls: Path(file_path).read_text / json.loads — loads and parses JSON file.
    return json.loads(Path(file_path).read_text(encoding="utf-8"))


def handle_dns_hole(args: argparse.Namespace) -> int:
    """
    Scan cluster NetworkPolicies for egress-sealed namespaces missing DNS port 53 allows.

    Inputs:
        args (argparse.Namespace): Parsed arguments with optional `--file`.

    Outputs:
        int: Exit code `1` if any DNS-hole risk is detected, else `0`.
    """
    data = _load_optional_json(args.file)
    # External call: lib.audit_dns_hole_risks(data) — checks namespaces for DNS hole.
    risks = lib.audit_dns_hole_risks(data)
    # External call: json.dumps(obj, indent) — outputs JSON findings.
    print(json.dumps({"dns_hole_count": len(risks), "risks": risks}, indent=2))
    return 1 if risks else 0


def handle_ipblocks(args: argparse.Namespace) -> int:
    """
    Inventory all `ipBlock` CIDRs across cluster NetworkPolicies.

    Inputs:
        args (argparse.Namespace): Parsed arguments with optional `--file`.

    Outputs:
        int: Exit code `1` if any overly broad `0.0.0.0/0` ipBlock is found, else `0`.
    """
    data = _load_optional_json(args.file)
    # External call: lib.inventory_ipblocks(data) — extracts ipBlock entries.
    entries = lib.inventory_ipblocks(data)
    # External call: json.dumps(obj, indent) — prints ipBlock inventory.
    print(json.dumps({"count": len(entries), "ipblocks": entries}, indent=2))
    return 1 if any(e["overly_broad"] for e in entries) else 0


def handle_coverage(args: argparse.Namespace) -> int:
    """
    Evaluate Ingress and Egress policy coverage for a pod carrying given labels.

    Inputs:
        args (argparse.Namespace): Parsed arguments with `namespace`, `labels`, optional `file`.

    Outputs:
        int: Exit code `0` on success, `1` on error.
    """
    pod_labels: dict[str, str] = {}
    for pair in args.labels.split(","):
        if "=" in pair:
            k, v = pair.split("=", 1)
            pod_labels[k.strip()] = v.strip()

    data = _load_optional_json(args.file)
    # External call: lib.evaluate_policy_coverage(...) — evaluates matching policies.
    report = lib.evaluate_policy_coverage(args.namespace, pod_labels, data)
    # External call: json.dumps(obj, indent) — outputs coverage JSON.
    print(json.dumps(report, indent=2))
    return 1 if report.get("error") else 0


def main() -> int:
    """
    Parse CLI arguments and dispatch to the requested NetworkPolicy audit handler.

    Inputs:
        None (reads `sys.argv`).

    Outputs:
        int: Process exit code.
    """
    parser = build_arg_parser()
    # External call: argparse.ArgumentParser.parse_args() — parses sys.argv.
    args = parser.parse_args()
    dispatch = {
        "dns-hole": handle_dns_hole,
        "ipblocks": handle_ipblocks,
        "coverage": handle_coverage,
    }
    return dispatch[args.command](args)


if __name__ == "__main__":
    # External call: sys.exit(code) — exits with handler return code.
    sys.exit(main())
