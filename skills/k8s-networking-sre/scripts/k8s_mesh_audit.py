#!/usr/bin/env python3
"""
k8s_mesh_audit.py

Purpose:
    Read-only CLI for the `k8s-service-mesh-troubleshooting` skill. Checks
    `istioctl proxy-status` sync state, inventories `PeerAuthentication`
    (`STRICT`/`PERMISSIVE`) policies, detects namespace `istio.io/rev` drift
    and unmeshed namespaces, and checks `istiod` control-plane health.

Role in project:
    CLI entrypoint delegating all parsing and cluster queries to `mesh_audit_lib.py`.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# External calls: Path(__file__).resolve().parent — resolves script directory.
SCRIPT_DIR = str(Path(__file__).resolve().parent)
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

# External module import: mesh_audit_lib provides read-only Istio/ambient audit helpers.
import mesh_audit_lib as lib  # noqa: E402


def build_arg_parser() -> argparse.ArgumentParser:
    """
    Create CLI argument parser for service-mesh auditing subcommands.

    Inputs:
        None.

    Outputs:
        argparse.ArgumentParser: Configured parser with `proxy-status`,
        `peer-auth`, `rev-drift`, and `health`.
    """
    # External call: argparse.ArgumentParser(prog, description) — builds CLI parser.
    parser = argparse.ArgumentParser(
        prog="k8s_mesh_audit.py",
        description="Read-only Istio sidecar & ambient mesh audit CLI.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_ps = sub.add_parser("proxy-status", help="Parse istioctl proxy-status output for NOT SYNCED proxies.")
    p_ps.add_argument("--file", default=None, help="Optional saved proxy-status output file (runs istioctl if omitted).")

    sub.add_parser("peer-auth", help="Inventory PeerAuthentication STRICT/PERMISSIVE scopes across namespaces.")
    sub.add_parser("rev-drift", help="Detect istio.io/rev drift and list unmeshed namespaces.")

    p_hlth = sub.add_parser("health", help="Check istiod pod readiness and restart counts.")
    p_hlth.add_argument("--namespace", default="istio-system", help="Control-plane namespace (default: istio-system).")

    return parser


def handle_proxy_status(args: argparse.Namespace) -> int:
    """
    Evaluate `istioctl proxy-status` for any `NOT SYNCED` or `STALE` proxies.

    Inputs:
        args (argparse.Namespace): Parsed arguments with optional `--file`.

    Outputs:
        int: Exit code `1` if any proxy is not synced or command failed, else `0`.
    """
    if args.file:
        # External call: Path(args.file).read_text(encoding) — reads saved proxy-status output.
        raw = Path(args.file).read_text(encoding="utf-8")
    else:
        # External call: lib.run_cli(...) — runs live `istioctl proxy-status`.
        rc, raw, err = lib.run_cli(["istioctl", "proxy-status"])
        if rc != 0:
            print(json.dumps({"error": err.strip()}, indent=2))
            return 1

    # External call: lib.parse_proxy_status_table(raw) — parses sync status rows.
    parsed = lib.parse_proxy_status_table(raw)
    # External call: json.dumps(obj, indent) — outputs formatted JSON.
    print(json.dumps(parsed, indent=2))
    return 1 if parsed["not_synced_count"] > 0 else 0


def handle_peer_auth(_args: argparse.Namespace) -> int:
    """
    Print cluster-wide `PeerAuthentication` mTLS mode inventory.

    Inputs:
        _args (argparse.Namespace): Unused parsed arguments.

    Outputs:
        int: Exit code `0`.
    """
    # External call: lib.inventory_peer_authentications() — fetches PeerAuthentication objects.
    items = lib.inventory_peer_authentications()
    # External call: json.dumps(obj, indent) — outputs JSON inventory.
    print(json.dumps({"count": len(items), "peer_authentications": items}, indent=2))
    return 0


def handle_rev_drift(_args: argparse.Namespace) -> int:
    """
    Audit namespace mesh labels for revision drift and unmeshed caller namespaces.

    Inputs:
        _args (argparse.Namespace): Unused parsed arguments.

    Outputs:
        int: Exit code `1` if revision drift is detected, else `0`.
    """
    # External call: lib.audit_namespace_mesh_labels() — inspects namespace Istio labels.
    report = lib.audit_namespace_mesh_labels()
    # External call: json.dumps(obj, indent) — prints drift report.
    print(json.dumps(report, indent=2))
    return 1 if report["revision_drift"] else 0


def handle_health(args: argparse.Namespace) -> int:
    """
    Check `istiod` pod readiness and restarts.

    Inputs:
        args (argparse.Namespace): Parsed arguments with `namespace`.

    Outputs:
        int: Exit code `0` if healthy, else `1`.
    """
    # External call: lib.check_istiod_health(namespace) — queries istiod pods.
    report = lib.check_istiod_health(namespace=args.namespace)
    # External call: json.dumps(obj, indent) — prints health summary.
    print(json.dumps(report, indent=2))
    return 0 if report["healthy"] else 1


def main() -> int:
    """
    Parse CLI arguments and dispatch to the selected mesh audit handler.

    Inputs:
        None (reads `sys.argv`).

    Outputs:
        int: Process exit code.
    """
    parser = build_arg_parser()
    # External call: argparse.ArgumentParser.parse_args() — parses sys.argv.
    args = parser.parse_args()
    dispatch = {
        "proxy-status": handle_proxy_status,
        "peer-auth": handle_peer_auth,
        "rev-drift": handle_rev_drift,
        "health": handle_health,
    }
    return dispatch[args.command](args)


if __name__ == "__main__":
    # External call: sys.exit(code) — exits with handler return code.
    sys.exit(main())
