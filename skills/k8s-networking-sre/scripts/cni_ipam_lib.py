"""
cni_ipam_lib.py

Purpose:
    Read-only diagnostic library for the `k8s-cni-troubleshooting` skill.
    Detects the active CNI family (Calico, Cilium, AWS VPC CNI), audits
    `FailedCreatePodSandBox` IPAM/plugin events, locates wedged `Terminating`
    pods leaking IPs, computes AWS VPC CNI per-node pod IP capacity, and checks
    Cilium nodes for the Chapter 2 "quiet node" (`datapath: uninitialized`) state.

Role in project:
    Imported by `k8s_cni_audit.py` to keep CLI orchestration separate from
    Kubernetes inspection and IPAM calculation logic (Python 3 stdlib only).
"""

from __future__ import annotations

import json
import subprocess
from typing import Any


def run_kubectl(args: list[str], timeout_seconds: int = 15) -> tuple[int, str, str]:
    """
    Run a read-only `kubectl` command with a hard timeout cap.

    Inputs:
        args (list[str]): Subcommand and flags to pass after `kubectl`.
        timeout_seconds (int): Maximum execution seconds.

    Outputs:
        tuple[int, str, str]: `(returncode, stdout, stderr)`.
    """
    cmd = ["kubectl", *args]
    try:
        # External call: subprocess.run(cmd, capture_output, text, timeout, check)
        # Inputs: argv list, capture/text options, timeout, check=False.
        # Output: CompletedProcess with returncode, stdout, stderr.
        # Purpose: Runs kubectl synchronously without hanging indefinitely.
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


def detect_cni_family(namespace: str = "kube-system") -> dict[str, Any]:
    """
    Detect installed CNI DaemonSets in `kube-system` (Calico, Cilium, AWS VPC CNI).

    Inputs:
        namespace (str): Namespace hosting CNI DaemonSets (default `kube-system`).

    Outputs:
        dict[str, Any]: Detected `cni_families` list, matching `daemonsets`, and `error`.
    """
    rc, out, err = run_kubectl(["get", "daemonset", "-n", namespace, "-o", "json"])
    if rc != 0 or not out.strip():
        return {"cni_families": [], "daemonsets": [], "error": f"daemonset query failed: {err.strip()}"}

    # External call: json.loads(s) — parses kubectl DaemonSet list JSON into dict.
    items = json.loads(out).get("items", [])
    detected: list[str] = []
    ds_names: list[str] = []

    for item in items:
        name = item.get("metadata", {}).get("name", "")
        lowered = name.lower()
        if any(token in lowered for token in ("calico", "cilium", "aws-node", "azure-cni", "flannel", "weave")):
            ds_names.append(name)
        if "calico" in lowered and "calico" not in detected:
            detected.append("calico")
        if "cilium" in lowered and "cilium" not in detected:
            detected.append("cilium")
        if "aws-node" in lowered and "aws-vpc-cni" not in detected:
            detected.append("aws-vpc-cni")

    return {"cni_families": detected, "daemonsets": ds_names, "error": None}


def audit_sandbox_failures(max_events: int = 25) -> list[dict[str, Any]]:
    """
    Query recent `FailedCreatePodSandBox` events cluster-wide and classify each
    as IP exhaustion, uninitialized CNI plugin, or other sandbox error.

    Inputs:
        max_events (int): Maximum number of recent events to return.

    Outputs:
        list[dict[str, Any]]: Classified sandbox failure event records.
    """
    rc, out, _ = run_kubectl(
        ["get", "events", "-A", "--field-selector", "reason=FailedCreatePodSandBox", "-o", "json"]
    )
    if rc != 0 or not out.strip():
        return []

    # External call: json.loads(s) — parses cluster events JSON into Python dict.
    items = json.loads(out).get("items", [])
    classified: list[dict[str, Any]] = []
    for ev in items[-max_events:]:
        msg = ev.get("message", "") or ""
        lowered = msg.lower()
        if "no ip addresses" in lowered or "failed to assign an ip" in lowered:
            category = "ip-exhaustion"
        elif "cni plugin not initialized" in lowered:
            category = "cni-not-initialized"
        else:
            category = "sandbox-other"
        classified.append(
            {
                "namespace": ev.get("metadata", {}).get("namespace"),
                "pod": ev.get("involvedObject", {}).get("name"),
                "category": category,
                "message": msg,
                "last_timestamp": ev.get("lastTimestamp"),
            }
        )
    return classified


def find_wedged_terminating_pods(pods_json: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """
    Find pods with `deletionTimestamp` set (stuck in `Terminating`), which leak
    IPAM addresses on cloud CNIs such as AWS VPC CNI (Chapter 2, Figure 2.2).

    Inputs:
        pods_json (dict[str, Any] | None): Optional pre-parsed `kubectl get pods -A -o json`
        dict for offline testing; queries live cluster when omitted.

    Outputs:
        list[dict[str, Any]]: Wedged pod records with `namespace`, `pod`, `node_name`,
        `pod_ip`, `deletion_timestamp`, and `finalizers`.
    """
    data = pods_json
    if data is None:
        rc, out, _ = run_kubectl(["get", "pods", "-A", "-o", "json"])
        if rc != 0 or not out.strip():
            return []
        # External call: json.loads(s) — parses cluster-wide pod list JSON.
        data = json.loads(out)

    wedged: list[dict[str, Any]] = []
    for item in data.get("items", []):
        meta = item.get("metadata", {})
        if meta.get("deletionTimestamp"):
            spec = item.get("spec", {})
            status = item.get("status", {})
            wedged.append(
                {
                    "namespace": meta.get("namespace"),
                    "pod": meta.get("name"),
                    "node_name": spec.get("nodeName"),
                    "pod_ip": status.get("podIP"),
                    "deletion_timestamp": meta.get("deletionTimestamp"),
                    "finalizers": meta.get("finalizers", []),
                }
            )
    return wedged


def calculate_eni_pod_capacity(
    max_enis: int,
    ipv4_per_eni: int,
    prefix_delegation: bool = False,
) -> dict[str, int | bool]:
    """
    Calculate maximum pod IP capacity per EC2 node under AWS VPC CNI using
    Chapter 2's formula: `ENIs * (IPs - 1) + 2` (or `/28` prefix delegation).

    Inputs:
        max_enis (int): Maximum ENIs supported by the EC2 instance type (e.g., 4 for m5.xlarge).
        ipv4_per_eni (int): Secondary IPv4 addresses (or prefix slots) per ENI (e.g., 15 for m5.xlarge).
        prefix_delegation (bool): If True, each secondary slot allocates a `/28` (16 IPs).

    Outputs:
        dict[str, int | bool]: Computed `max_pods_standard`, `max_pods_effective`,
        and input metadata.
    """
    if max_enis <= 0 or ipv4_per_eni <= 1:
        raise ValueError("max_enis must be > 0 and ipv4_per_eni must be > 1")

    standard_pods = max_enis * (ipv4_per_eni - 1) + 2
    if prefix_delegation:
        # Each non-primary slot carries a /28 prefix (16 IPs); +2 for host-networked pods.
        effective_pods = max_enis * ((ipv4_per_eni - 1) * 16) + 2
    else:
        effective_pods = standard_pods

    return {
        "max_enis": max_enis,
        "ipv4_per_eni": ipv4_per_eni,
        "prefix_delegation": prefix_delegation,
        "max_pods_standard": standard_pods,
        "max_pods_effective": effective_pods,
    }


def check_cilium_quiet_nodes(namespace: str = "kube-system") -> list[dict[str, Any]]:
    """
    Check every Cilium DaemonSet pod via `cilium status --brief` and flag any
    node whose datapath is not `initialized` (Chapter 2 "quiet node").

    Inputs:
        namespace (str): Namespace running Cilium pods (default `kube-system`).

    Outputs:
        list[dict[str, Any]]: Per-node status entries containing `pod`, `node_name`,
        `initialized` (bool), and raw status line.
    """
    rc, out, _ = run_kubectl(["get", "pods", "-n", namespace, "-l", "k8s-app=cilium", "-o", "json"])
    if rc != 0 or not out.strip():
        return []

    # External call: json.loads(s) — parses Cilium pod list JSON.
    pods = json.loads(out).get("items", [])
    results: list[dict[str, Any]] = []
    for pod in pods:
        name = pod.get("metadata", {}).get("name", "")
        node = pod.get("spec", {}).get("nodeName", "")
        st_rc, st_out, st_err = run_kubectl(["exec", "-n", namespace, name, "--", "cilium", "status", "--brief"])
        combined = f"{st_out}\n{st_err}".strip()
        lowered = combined.lower()
        initialized = st_rc == 0 and ("ok" in lowered or "initialized" in lowered) and "uninitialized" not in lowered
        results.append(
            {
                "pod": name,
                "node_name": node,
                "initialized": initialized,
                "status_output": combined[:300],
            }
        )
    return results
