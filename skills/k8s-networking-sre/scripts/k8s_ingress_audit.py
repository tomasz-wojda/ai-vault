#!/usr/bin/env python3
"""
k8s_ingress_audit.py

Purpose:
    Read-only CLI for the `k8s-ingress-troubleshooting` skill. Detects
    cross-namespace `(host, path)` Ingress conflicts and `Prefix` over-match
    risks, inventories Ingress TLS Secret bindings, and scans `ingress-nginx`
    controller logs for failed `nginx -t` reloads and upstream 502/504 errors.

Role in project:
    CLI entrypoint delegating Kubernetes and parsing logic to `ingress_audit_lib.py`.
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

# External module import: ingress_audit_lib provides read-only Ingress audit functions.
import ingress_audit_lib as lib  # noqa: E402


def build_arg_parser() -> argparse.ArgumentParser:
    """
    Build the CLI argument parser for Ingress auditing subcommands.

    Inputs:
        None.

    Outputs:
        argparse.ArgumentParser: Configured parser with `conflicts`,
        `reload-errors`, and `tls-secrets`.
    """
    # External call: argparse.ArgumentParser(prog, description) — creates CLI parser.
    parser = argparse.ArgumentParser(
        prog="k8s_ingress_audit.py",
        description="Read-only Kubernetes Ingress & ingress-nginx conflict/reload/TLS audit CLI.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_conf = sub.add_parser("conflicts", help="Detect duplicate host+path conflicts and Prefix over-match risks.")
    p_conf.add_argument("--file", default=None, help="Optional local JSON file from `kubectl get ingress -A -o json`.")

    p_rel = sub.add_parser("reload-errors", help="Scan ingress-nginx controller logs for nginx -t / reload / upstream errors.")
    p_rel.add_argument("--namespace", default="ingress-nginx", help="Controller namespace (default: ingress-nginx).")
    p_rel.add_argument("--deployment", default="deploy/ingress-nginx-controller", help="Controller Deployment ref.")
    p_rel.add_argument("--tail", type=int, default=150, help="Log tail lines (default: 150).")

    p_tls = sub.add_parser("tls-secrets", help="Inventory all TLS Secret bindings declared on Ingress objects.")
    p_tls.add_argument("--file", default=None, help="Optional local JSON file from `kubectl get ingress -A -o json`.")

    return parser


def _load_optional_json(file_path: str | None) -> dict[str, object] | None:
    """
    Load an optional local JSON file for offline Ingress analysis.

    Inputs:
        file_path (str | None): Path to JSON file or None.

    Outputs:
        dict[str, object] | None: Parsed JSON dictionary or None.
    """
    if not file_path:
        return None
    # External calls: Path(file_path).read_text / json.loads — reads and parses JSON file.
    return json.loads(Path(file_path).read_text(encoding="utf-8"))


def handle_conflicts(args: argparse.Namespace) -> int:
    """
    Execute host+path conflict detection and Prefix over-match audit.

    Inputs:
        args (argparse.Namespace): Parsed arguments with optional `--file`.

    Outputs:
        int: Exit code `1` if duplicate host+path conflicts exist, else `0`.
    """
    data = _load_optional_json(args.file)
    # External calls: lib.find_host_path_conflicts / lib.audit_prefix_overmatch_risks
    conflicts = lib.find_host_path_conflicts(data)
    prefix_risks = lib.audit_prefix_overmatch_risks(data)
    report = {**conflicts, "prefix_overmatch_risks": prefix_risks}
    # External call: json.dumps(obj, indent) — outputs formatted JSON report.
    print(json.dumps(report, indent=2))
    return 1 if conflicts["conflicts"] else 0


def handle_reload_errors(args: argparse.Namespace) -> int:
    """
    Scan controller logs for failed reloads, conflicts, and upstream 502/504 signatures.

    Inputs:
        args (argparse.Namespace): Parsed arguments with controller namespace, deployment, and tail.

    Outputs:
        int: Exit code `1` if reload errors exist, else `0`.
    """
    # External call: lib.check_controller_reload_errors(...) — scans controller logs.
    report = lib.check_controller_reload_errors(args.namespace, args.deployment, args.tail)
    # External call: json.dumps(obj, indent) — prints scan summary.
    print(json.dumps(report, indent=2))
    return 1 if report["reload_errors"] else 0


def handle_tls_secrets(args: argparse.Namespace) -> int:
    """
    List all TLS Secret bindings declared on cluster Ingress objects.

    Inputs:
        args (argparse.Namespace): Parsed arguments with optional `--file`.

    Outputs:
        int: Exit code `0`.
    """
    data = _load_optional_json(args.file)
    # External call: lib.inspect_ingress_tls_secrets(data) — inventories Ingress TLS bindings.
    bindings = lib.inspect_ingress_tls_secrets(data)
    # External call: json.dumps(obj, indent) — prints TLS bindings JSON.
    print(json.dumps({"count": len(bindings), "tls_bindings": bindings}, indent=2))
    return 0


def main() -> int:
    """
    Parse CLI arguments and dispatch to the selected Ingress audit handler.

    Inputs:
        None (reads `sys.argv`).

    Outputs:
        int: Process exit code.
    """
    parser = build_arg_parser()
    # External call: argparse.ArgumentParser.parse_args() — parses sys.argv.
    args = parser.parse_args()
    dispatch = {
        "conflicts": handle_conflicts,
        "reload-errors": handle_reload_errors,
        "tls-secrets": handle_tls_secrets,
    }
    return dispatch[args.command](args)


if __name__ == "__main__":
    # External call: sys.exit(code) — exits interpreter with handler exit code.
    sys.exit(main())
