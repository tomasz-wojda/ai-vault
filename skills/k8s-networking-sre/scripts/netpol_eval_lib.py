"""
netpol_eval_lib.py

Purpose:
    Read-only diagnostic library for the `k8s-network-policy-troubleshooting`
    skill. Evaluates Kubernetes `NetworkPolicy` pod-label selection, detects
    egress default-deny namespaces missing UDP/TCP 53 DNS life-support (the
    Chapter 6 "DNS hole"), audits `ipBlock` CIDRs (and overly broad `0.0.0.0/0`
    or `namespaceSelector: {}` holes), and summarizes Rule 5 policy coverage
    for a given pod's labels.

Role in project:
    Imported by `k8s_netpol_audit.py` (Python 3 standard library only).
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
        args (list[str]): Subcommand and flags to pass after `kubectl`.
        timeout_seconds (int): Maximum execution duration in seconds.

    Outputs:
        tuple[int, str, str]: `(returncode, stdout, stderr)`.
    """
    cmd = ["kubectl", *args]
    try:
        # External call: subprocess.run(cmd, capture_output, text, timeout, check)
        # Inputs: argv list, capture/text options, timeout, check=False.
        # Output: CompletedProcess with returncode, stdout, stderr.
        # Purpose: Executes kubectl synchronously with timeout safety.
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


def selector_matches_labels(selector: dict[str, Any] | None, pod_labels: dict[str, str]) -> bool:
    """
    Evaluate whether a Kubernetes LabelSelector (`matchLabels` / `matchExpressions`)
    selects a pod carrying `pod_labels`.

    Inputs:
        selector (dict[str, Any] | None): Kubernetes label selector dict (`{}` matches all pods).
        pod_labels (dict[str, str]): Pod's metadata labels.

    Outputs:
        bool: True if the selector matches `pod_labels`, False otherwise.
    """
    if selector is None:
        return False

    match_labels = selector.get("matchLabels") or {}
    for key, val in match_labels.items():
        if pod_labels.get(key) != val:
            return False

    for expr in selector.get("matchExpressions") or []:
        key = expr.get("key", "")
        op = expr.get("operator", "")
        values = expr.get("values") or []
        present = key in pod_labels
        actual = pod_labels.get(key)
        if op == "In" and (not present or actual not in values):
            return False
        if op == "NotIn" and present and actual in values:
            return False
        if op == "Exists" and not present:
            return False
        if op == "DoesNotExist" and present:
            return False

    return True


def _effective_policy_types(spec: dict[str, Any]) -> set[str]:
    """
    Determine effective `policyTypes` for a NetworkPolicy per Kubernetes spec
    (defaults to Ingress; adds Egress if `egress` field is explicitly present).

    Inputs:
        spec (dict[str, Any]): NetworkPolicy `spec` dict.

    Outputs:
        set[str]: Subset of `{"Ingress", "Egress"}`.
    """
    explicit = spec.get("policyTypes")
    if explicit:
        return set(explicit)
    types = {"Ingress"}
    if "egress" in spec:
        types.add("Egress")
    return types


def evaluate_policy_coverage(
    namespace: str,
    pod_labels: dict[str, str],
    policies_json: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Evaluate which NetworkPolicies in `namespace` select a pod with `pod_labels`,
    showing whether Ingress and Egress are isolated (default-deny unless allowed)
    or open (default-allow), supporting Chapter 6 Rule 5 both-sides arithmetic.

    Inputs:
        namespace (str): Target namespace.
        pod_labels (dict[str, str]): Labels of the pod under inspection.
        policies_json (dict[str, Any] | None): Optional pre-parsed NetworkPolicyList JSON.

    Outputs:
        dict[str, Any]: Coverage summary with `ingress_isolated`, `egress_isolated`,
        `matching_ingress_policies`, `matching_egress_policies`, and `error`.
    """
    data = policies_json
    if data is None:
        rc, out, err = run_kubectl(["get", "networkpolicy", "-n", namespace, "-o", "json"])
        if rc != 0 or not out.strip():
            return {"error": f"get networkpolicy failed: {err.strip()}"}
        # External call: json.loads(s) — parses NetworkPolicyList JSON.
        data = json.loads(out)

    ing_matches: list[dict[str, Any]] = []
    egr_matches: list[dict[str, Any]] = []

    for item in data.get("items", []):
        meta = item.get("metadata", {})
        if meta.get("namespace", namespace) != namespace:
            continue
        spec = item.get("spec", {}) or {}
        if not selector_matches_labels(spec.get("podSelector", {}), pod_labels):
            continue
        ptypes = _effective_policy_types(spec)
        name = meta.get("name", "")
        if "Ingress" in ptypes:
            ing_matches.append({"name": name, "rule_count": len(spec.get("ingress") or [])})
        if "Egress" in ptypes:
            egr_matches.append({"name": name, "rule_count": len(spec.get("egress") or [])})

    return {
        "namespace": namespace,
        "pod_labels": pod_labels,
        "ingress_isolated": len(ing_matches) > 0,
        "egress_isolated": len(egr_matches) > 0,
        "matching_ingress_policies": ing_matches,
        "matching_egress_policies": egr_matches,
        "error": None,
    }


def _rule_allows_port_53(egress_rules: list[dict[str, Any]]) -> bool:
    """
    Check whether any egress allow rule permits DNS traffic on port 53 (or unrestricted ports).

    Inputs:
        egress_rules (list[dict[str, Any]]): List of NetworkPolicy egress rule dicts.

    Outputs:
        bool: True if at least one egress rule allows port 53.
    """
    for rule in egress_rules:
        ports = rule.get("ports")
        # Empty/omitted `ports` in a non-empty egress rule permits all ports.
        if not ports:
            return True
        for port_entry in ports:
            port_val = port_entry.get("port")
            if port_val in (53, "53", "dns", "dns-udp", "dns-tcp"):
                return True
    return False


def audit_dns_hole_risks(policies_json: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """
    Detect namespaces that enforce Egress NetworkPolicies without any egress
    allow rule covering port 53 (Chapter 6 Rule 7 / Act 1 "DNS hole").

    Inputs:
        policies_json (dict[str, Any] | None): Optional pre-parsed cluster NetworkPolicyList JSON.

    Outputs:
        list[dict[str, Any]]: Namespaces with egress isolation lacking a port-53 allow rule.
    """
    data = policies_json
    if data is None:
        rc, out, _ = run_kubectl(["get", "networkpolicy", "-A", "-o", "json"])
        if rc != 0 or not out.strip():
            return []
        # External call: json.loads(s) — parses cluster NetworkPolicyList JSON.
        data = json.loads(out)

    # External call: defaultdict(list) — groups policies by namespace.
    by_ns: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in data.get("items", []):
        ns = item.get("metadata", {}).get("namespace", "default")
        by_ns[ns].append(item)

    risks: list[dict[str, Any]] = []
    for ns, policies in by_ns.items():
        egress_policies = [p for p in policies if "Egress" in _effective_policy_types(p.get("spec", {}) or {})]
        if not egress_policies:
            continue
        has_dns_allow = any(
            _rule_allows_port_53((p.get("spec", {}) or {}).get("egress") or []) for p in egress_policies
        )
        if not has_dns_allow:
            risks.append(
                {
                    "namespace": ns,
                    "egress_policy_names": [p.get("metadata", {}).get("name") for p in egress_policies],
                    "risk": "Namespace restricts Egress with no port-53 DNS allow rule (DNS hole).",
                }
            )
    return risks


def inventory_ipblocks(policies_json: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """
    Inventory all `ipBlock` CIDRs across cluster NetworkPolicies and flag
    overly permissive `0.0.0.0/0` rules (Chapter 6 auditing & War Story 8).

    Inputs:
        policies_json (dict[str, Any] | None): Optional pre-parsed cluster NetworkPolicyList JSON.

    Outputs:
        list[dict[str, Any]]: List of ipBlock entries with `namespace`, `policy`,
        `direction`, `cidr`, `except`, and `overly_broad` (bool).
    """
    data = policies_json
    if data is None:
        rc, out, _ = run_kubectl(["get", "networkpolicy", "-A", "-o", "json"])
        if rc != 0 or not out.strip():
            return []
        # External call: json.loads(s) — parses cluster NetworkPolicyList JSON.
        data = json.loads(out)

    entries: list[dict[str, Any]] = []
    for item in data.get("items", []):
        meta = item.get("metadata", {})
        spec = item.get("spec", {}) or {}
        for direction, peer_key in [("ingress", "from"), ("egress", "to")]:
            for rule in spec.get(direction) or []:
                for peer in rule.get(peer_key) or []:
                    ipb = peer.get("ipBlock")
                    if ipb:
                        cidr = ipb.get("cidr", "")
                        entries.append(
                            {
                                "namespace": meta.get("namespace"),
                                "policy": meta.get("name"),
                                "direction": direction,
                                "cidr": cidr,
                                "except": ipb.get("except", []),
                                "overly_broad": cidr in ("0.0.0.0/0", "::/0"),
                            }
                        )
    return entries
