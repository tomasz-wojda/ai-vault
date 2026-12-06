"""
ingress_audit_lib.py

Purpose:
    Read-only diagnostic library for the `k8s-ingress-troubleshooting` skill.
    Detects duplicate `(host, path)` Ingress conflicts across namespaces,
    flags `Prefix` over-match risks (e.g., `/api` without trailing slash),
    inventories Ingress TLS Secrets, and scans `ingress-nginx` controller logs
    for `nginx -t` / reload / conflict / 502 errors.

Role in project:
    Imported by `k8s_ingress_audit.py` (Python 3 standard library only).
"""

from __future__ import annotations

import json
import subprocess
from collections import defaultdict
from typing import Any


def run_kubectl(args: list[str], timeout_seconds: int = 15) -> tuple[int, str, str]:
    """
    Execute a read-only `kubectl` command with a hard timeout cap.

    Inputs:
        args (list[str]): Arguments to pass after `kubectl`.
        timeout_seconds (int): Maximum execution seconds.

    Outputs:
        tuple[int, str, str]: `(returncode, stdout, stderr)`.
    """
    cmd = ["kubectl", *args]
    try:
        # External call: subprocess.run(cmd, capture_output, text, timeout, check)
        # Inputs: argv list, capture/text options, timeout, check=False.
        # Output: CompletedProcess with returncode, stdout, stderr.
        # Purpose: Runs kubectl synchronously with timeout protection.
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
        return proc.returncode, proc.stdout, proc.stderr
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        return -1, "", str(exc)


def find_host_path_conflicts(ingress_list_json: dict[str, Any] | None = None) -> dict[str, Any]:
    """
    Detect duplicate `(host, path)` entries across all Ingress objects in all
    namespaces (Chapter 4, Figure 4.2 conflict failure mode).

    Inputs:
        ingress_list_json (dict[str, Any] | None): Optional pre-parsed IngressList
        dict for offline testing; queries `kubectl get ingress -A -o json` when omitted.

    Outputs:
        dict[str, Any]: Report containing `total_routes`, `conflicts` (list of
        duplicate host+path groups), and `error`.
    """
    data = ingress_list_json
    if data is None:
        rc, out, err = run_kubectl(["get", "ingress", "-A", "-o", "json"])
        if rc != 0 or not out.strip():
            return {"total_routes": 0, "conflicts": [], "error": f"get ingress failed: {err.strip()}"}
        # External call: json.loads(s) — parses IngressList JSON into Python dict.
        data = json.loads(out)

    # External call: defaultdict(list) — groups Ingress owners by (host, path) key.
    route_owners: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    total_routes = 0

    for item in data.get("items", []):
        meta = item.get("metadata", {})
        ns = meta.get("namespace", "")
        name = meta.get("name", "")
        for rule in item.get("spec", {}).get("rules", []) or []:
            host = rule.get("host") or "*"
            http_block = rule.get("http") or {}
            for p in http_block.get("paths", []) or []:
                path = p.get("path") or "/"
                path_type = p.get("pathType") or "Unknown"
                backend = p.get("backend", {}).get("service", {}).get("name") or "unknown"
                route_owners[(host, path)].append(
                    {
                        "namespace": ns,
                        "ingress": name,
                        "path_type": path_type,
                        "service": backend,
                    }
                )
                total_routes += 1

    conflicts = [
        {"host": host, "path": path, "owners": owners}
        for (host, path), owners in route_owners.items()
        if len(owners) > 1
    ]

    return {"total_routes": total_routes, "conflicts": conflicts, "error": None}


def audit_prefix_overmatch_risks(ingress_list_json: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """
    Identify `Prefix` Ingress paths without a trailing slash (excluding `/`),
    which over-match sibling paths like `/api` -> `/apifoo` in `ingress-nginx`.

    Inputs:
        ingress_list_json (dict[str, Any] | None): Optional pre-parsed IngressList dict.

    Outputs:
        list[dict[str, Any]]: Candidate over-match routes with `namespace`,
        `ingress`, `host`, and `path`.
    """
    data = ingress_list_json
    if data is None:
        rc, out, _ = run_kubectl(["get", "ingress", "-A", "-o", "json"])
        if rc != 0 or not out.strip():
            return []
        # External call: json.loads(s) — parses IngressList JSON.
        data = json.loads(out)

    risks: list[dict[str, Any]] = []
    for item in data.get("items", []):
        meta = item.get("metadata", {})
        for rule in item.get("spec", {}).get("rules", []) or []:
            host = rule.get("host") or "*"
            for p in (rule.get("http") or {}).get("paths", []) or []:
                path = p.get("path") or "/"
                path_type = p.get("pathType") or ""
                if path_type == "Prefix" and path != "/" and not path.endswith("/"):
                    risks.append(
                        {
                            "namespace": meta.get("namespace"),
                            "ingress": meta.get("name"),
                            "host": host,
                            "path": path,
                        }
                    )
    return risks


def inspect_ingress_tls_secrets(ingress_list_json: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """
    Inventory all TLS Secret references declared across cluster Ingress objects.

    Inputs:
        ingress_list_json (dict[str, Any] | None): Optional pre-parsed IngressList dict.

    Outputs:
        list[dict[str, Any]]: TLS binding entries with `namespace`, `ingress`,
        `secret_name`, and `hosts`.
    """
    data = ingress_list_json
    if data is None:
        rc, out, _ = run_kubectl(["get", "ingress", "-A", "-o", "json"])
        if rc != 0 or not out.strip():
            return []
        # External call: json.loads(s) — parses IngressList JSON.
        data = json.loads(out)

    bindings: list[dict[str, Any]] = []
    for item in data.get("items", []):
        meta = item.get("metadata", {})
        for tls in item.get("spec", {}).get("tls", []) or []:
            bindings.append(
                {
                    "namespace": meta.get("namespace"),
                    "ingress": meta.get("name"),
                    "secret_name": tls.get("secretName") or "(default-cert)",
                    "hosts": tls.get("hosts", []),
                }
            )
    return bindings


def check_controller_reload_errors(
    namespace: str = "ingress-nginx",
    deployment: str = "deploy/ingress-nginx-controller",
    tail_lines: int = 150,
    log_text: str | None = None,
) -> dict[str, Any]:
    """
    Scan `ingress-nginx` controller logs for failed `nginx -t` reloads, invalid
    annotations, host+path conflicts, and upstream 502/504 errors.

    Inputs:
        namespace (str): Controller namespace (default `ingress-nginx`).
        deployment (str): Controller Deployment reference.
        tail_lines (int): Number of log lines to inspect.
        log_text (str | None): Optional raw log text for offline testing.

    Outputs:
        dict[str, Any]: Dictionary containing `reload_errors`, `conflicts`,
        `upstream_errors`, and `error`.
    """
    raw = log_text
    if raw is None:
        rc, out, err = run_kubectl(["logs", "-n", namespace, deployment, f"--tail={tail_lines}"])
        if rc != 0:
            return {"reload_errors": [], "conflicts": [], "upstream_errors": [], "error": err.strip()}
        raw = out

    reload_errors: list[str] = []
    conflicts: list[str] = []
    upstream_errors: list[str] = []

    for line in raw.splitlines():
        lowered = line.lower()
        if "nginx -t failed" in lowered or "error on reload" in lowered or "invalid" in lowered:
            reload_errors.append(line.strip())
        if "conflict" in lowered:
            conflicts.append(line.strip())
        if "upstream timed out" in lowered or "111: connection refused" in lowered or "prematurely closed" in lowered:
            upstream_errors.append(line.strip())

    return {
        "reload_errors": reload_errors,
        "conflicts": conflicts,
        "upstream_errors": upstream_errors,
        "error": None,
    }
