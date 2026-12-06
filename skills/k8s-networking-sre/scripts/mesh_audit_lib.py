"""
mesh_audit_lib.py

Purpose:
    Read-only diagnostic library for the `k8s-service-mesh-troubleshooting`
    skill. Parses `istioctl proxy-status` tables for `NOT SYNCED` proxies or
    ztunnels, inventories `PeerAuthentication` (`STRICT`/`PERMISSIVE`) scopes,
    audits namespace `istio.io/rev` and `istio.io/dataplane-mode` labels for
    version/mode drift, and checks `istiod` control-plane pod health.

Role in project:
    Imported by `k8s_mesh_audit.py` (Python 3 standard library only).
"""

from __future__ import annotations

import json
import subprocess
from typing import Any


def run_cli(cmd: list[str], timeout_seconds: int = 15) -> tuple[int, str, str]:
    """
    Execute a read-only CLI command (`kubectl` or `istioctl`) with a timeout cap.

    Inputs:
        cmd (list[str]): Full command argv list.
        timeout_seconds (int): Maximum execution duration in seconds.

    Outputs:
        tuple[int, str, str]: `(returncode, stdout, stderr)`.
    """
    try:
        # External call: subprocess.run(cmd, capture_output, text, timeout, check)
        # Inputs: argv list, capture/text options, timeout, check=False.
        # Output: CompletedProcess with returncode, stdout, stderr.
        # Purpose: Runs kubectl/istioctl synchronously with timeout protection.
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


def parse_proxy_status_table(raw_table: str) -> dict[str, Any]:
    """
    Parse `istioctl proxy-status` tabular output into total, synced, and
    not-synced proxy/ztunnel records (Chapter 5 Rung 1 & Chapter 10 alert).

    Inputs:
        raw_table (str): Raw stdout from `istioctl proxy-status`.

    Outputs:
        dict[str, Any]: Summary containing `total_proxies`, `not_synced_count`,
        and `not_synced` list of offending rows.
    """
    rows: list[dict[str, str]] = []
    not_synced: list[dict[str, str]] = []

    for line in raw_table.splitlines():
        stripped = line.strip()
        if not stripped or stripped.upper().startswith("NAME "):
            continue
        cols = stripped.split()
        if len(cols) < 3:
            continue
        row_info = {"name": cols[0], "raw": stripped}
        rows.append(row_info)
        # Any proxy reporting NOT SENT / STALE / NOT SYNCED is flagged for immediate inspection.
        upper = stripped.upper()
        if "NOT SYNCED" in upper or "STALE" in upper or "NOT SENT" in upper:
            not_synced.append(row_info)

    return {
        "total_proxies": len(rows),
        "not_synced_count": len(not_synced),
        "not_synced": not_synced,
    }


def inventory_peer_authentications(pa_json: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """
    Inventory all `PeerAuthentication` resources across namespaces to expose
    `STRICT` vs `PERMISSIVE` mTLS scopes (Chapter 5 War Story 7).

    Inputs:
        pa_json (dict[str, Any] | None): Optional pre-parsed JSON dict for offline testing.

    Outputs:
        list[dict[str, Any]]: PeerAuthentication entries with `namespace`, `name`,
        `mtls_mode`, `selector`, and `port_level_mtls`.
    """
    data = pa_json
    if data is None:
        rc, out, _ = run_cli(["kubectl", "get", "peerauthentication", "-A", "-o", "json"])
        if rc != 0 or not out.strip():
            return []
        # External call: json.loads(s) — parses PeerAuthenticationList JSON.
        data = json.loads(out)

    inventory: list[dict[str, Any]] = []
    for item in data.get("items", []):
        meta = item.get("metadata", {})
        spec = item.get("spec", {}) or {}
        inventory.append(
            {
                "namespace": meta.get("namespace"),
                "name": meta.get("name"),
                "mtls_mode": (spec.get("mtls") or {}).get("mode", "UNSET"),
                "selector": (spec.get("selector") or {}).get("matchLabels", {}),
                "port_level_mtls": spec.get("portLevelMtls", {}),
            }
        )
    return inventory


def audit_namespace_mesh_labels(ns_json: dict[str, Any] | None = None) -> dict[str, Any]:
    """
    Inventory namespace mesh labels (`istio.io/rev`, `istio-injection`,
    `istio.io/dataplane-mode`) to detect revision drift and unmeshed namespaces.

    Inputs:
        ns_json (dict[str, Any] | None): Optional pre-parsed NamespaceList JSON dict.

    Outputs:
        dict[str, Any]: Dictionary containing `namespaces`, `distinct_revisions`,
        `revision_drift` (bool), and `unmeshed_namespaces`.
    """
    data = ns_json
    if data is None:
        rc, out, _ = run_cli(["kubectl", "get", "ns", "-o", "json"])
        if rc != 0 or not out.strip():
            return {"namespaces": [], "distinct_revisions": [], "revision_drift": False, "unmeshed_namespaces": []}
        # External call: json.loads(s) — parses NamespaceList JSON.
        data = json.loads(out)

    entries: list[dict[str, Any]] = []
    revisions: set[str] = set()
    unmeshed: list[str] = []

    for item in data.get("items", []):
        name = item.get("metadata", {}).get("name", "")
        labels = item.get("metadata", {}).get("labels", {}) or {}
        rev = labels.get("istio.io/rev")
        inj = labels.get("istio-injection")
        dp_mode = labels.get("istio.io/dataplane-mode")
        if rev:
            revisions.add(rev)
        if not rev and inj != "enabled" and dp_mode != "ambient":
            unmeshed.append(name)
        entries.append(
            {
                "namespace": name,
                "rev": rev,
                "istio_injection": inj,
                "dataplane_mode": dp_mode,
            }
        )

    # External call: sorted(iterable) — produces deterministic revision list.
    distinct_revs = sorted(revisions)
    return {
        "namespaces": entries,
        "distinct_revisions": distinct_revs,
        "revision_drift": len(distinct_revs) > 1,
        "unmeshed_namespaces": unmeshed,
    }


def check_istiod_health(namespace: str = "istio-system") -> dict[str, Any]:
    """
    Inspect `istiod` pods in `istio-system` for readiness and restart counts.

    Inputs:
        namespace (str): Istio control-plane namespace (default `istio-system`).

    Outputs:
        dict[str, Any]: Control-plane pod health summary and error string if failed.
    """
    rc, out, err = run_cli(["kubectl", "get", "pods", "-n", namespace, "-l", "app=istiod", "-o", "json"])
    if rc != 0 or not out.strip():
        return {"pods": [], "healthy": False, "error": f"istiod lookup failed: {err.strip()}"}

    # External call: json.loads(s) — parses istiod PodList JSON.
    items = json.loads(out).get("items", [])
    pods: list[dict[str, Any]] = []
    all_ready = bool(items)

    for item in items:
        meta = item.get("metadata", {})
        statuses = item.get("status", {}).get("containerStatuses", []) or []
        ready = bool(statuses) and all(bool(s.get("ready")) for s in statuses)
        restarts = sum(int(s.get("restartCount", 0)) for s in statuses)
        if not ready:
            all_ready = False
        pods.append(
            {
                "name": meta.get("name"),
                "ready": ready,
                "restarts": restarts,
                "phase": item.get("status", {}).get("phase"),
            }
        )

    return {"pods": pods, "healthy": all_ready, "error": None}
