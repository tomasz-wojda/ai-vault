"""
multicluster_lib.py

Purpose:
    Read-only diagnostic and planning library for the
    `k8s-multicluster-networking` skill. Validates multi-cluster CIDR maps for
    overlaps, computes cross-region Bandwidth-Delay Product (BDP) and chatty
    RPC latency budgets, diffs live VPC route tables against expected reviewed
    CIDRs (War Story 10 guardrail), and classifies 3-leg cross-region probe
    results (private DNS, node ping, pod probe).

Role in project:
    Imported by `k8s_mc_diag.py` (Python 3 standard library only).
"""

from __future__ import annotations

import ipaddress
from typing import Any


def check_cidr_overlaps(named_cidrs: dict[str, str]) -> dict[str, Any]:
    """
    Validate a dictionary of named cluster CIDRs (VPC, pod, Service across
    regions) for any overlapping IP ranges (Chapter 8 precondition).

    Inputs:
        named_cidrs (dict[str, str]): Mapping of label -> CIDR string
        (e.g., `{"prod-01-pods": "10.41.0.0/16", "prod-02-pods": "10.45.0.0/16"}`).

    Outputs:
        dict[str, Any]: Dictionary containing `valid` (bool), `overlaps`
        (list of conflicting pairs), and `invalid_cidrs` (list of syntax errors).
    """
    parsed: list[tuple[str, ipaddress.IPv4Network | ipaddress.IPv6Network]] = []
    invalid: list[dict[str, str]] = []

    for label, cidr_str in named_cidrs.items():
        try:
            # External call: ipaddress.ip_network(address, strict=False) — parses CIDR into network object.
            net = ipaddress.ip_network(cidr_str, strict=False)
            parsed.append((label, net))
        except ValueError as exc:
            invalid.append({"label": label, "cidr": cidr_str, "error": str(exc)})

    overlaps: list[dict[str, str]] = []
    for idx in range(len(parsed)):
        label_a, net_a = parsed[idx]
        for jdx in range(idx + 1, len(parsed)):
            label_b, net_b = parsed[jdx]
            # External call: ipaddress._BaseNetwork.overlaps(other) — tests address-space intersection.
            if net_a.version == net_b.version and net_a.overlaps(net_b):
                overlaps.append(
                    {
                        "a_label": label_a,
                        "a_cidr": str(net_a),
                        "b_label": label_b,
                        "b_cidr": str(net_b),
                    }
                )

    return {
        "valid": len(overlaps) == 0 and len(invalid) == 0,
        "overlaps": overlaps,
        "invalid_cidrs": invalid,
    }


def calculate_bdp_bytes(
    bandwidth_mbps: float,
    rtt_ms: float,
    round_trips: int = 1,
) -> dict[str, float | int]:
    """
    Calculate cross-region Bandwidth-Delay Product (BDP) in bytes/megabytes and
    cumulative sequential RPC latency (`round_trips * rtt_ms`) per Chapter 8.

    Inputs:
        bandwidth_mbps (float): Link bandwidth in megabits per second (e.g., 1000 for 1 Gbps).
        rtt_ms (float): Cross-region round-trip time in milliseconds (e.g., 75.0).
        round_trips (int): Number of sequential RPC round trips per operation (default 1).

    Outputs:
        dict[str, float | int]: Dictionary containing `bdp_bytes`, `bdp_mb`,
        `default_64k_window_ratio`, and `total_rpc_latency_ms`.
    """
    if bandwidth_mbps <= 0 or rtt_ms <= 0 or round_trips <= 0:
        raise ValueError("bandwidth_mbps, rtt_ms, and round_trips must be positive")

    # Convert Mbps to bytes/sec: (Mbps * 1_000_000) / 8, then multiply by RTT in seconds.
    bytes_per_sec = (bandwidth_mbps * 1_000_000.0) / 8.0
    bdp_bytes = bytes_per_sec * (rtt_ms / 1000.0)
    bdp_mb = bdp_bytes / (1024.0 * 1024.0)
    default_window = 65536.0

    return {
        "bandwidth_mbps": bandwidth_mbps,
        "rtt_ms": rtt_ms,
        "round_trips": round_trips,
        "bdp_bytes": round(bdp_bytes, 2),
        "bdp_mb": round(bdp_mb, 3),
        "default_64k_window_ratio": round(bdp_bytes / default_window, 2),
        "total_rpc_latency_ms": round(rtt_ms * round_trips, 2),
    }


def diff_expected_routes(
    expected_cidrs: list[str],
    actual_routes: list[dict[str, Any]],
) -> dict[str, Any]:
    """
    Compare expected reviewed remote CIDRs (e.g., remote VPC CIDR and static
    remote pod CIDR) against routes returned by `aws ec2 describe-route-tables`.

    Inputs:
        expected_cidrs (list[str]): Required destination CIDRs (e.g., `["10.44.0.0/16", "10.45.0.0/16"]`).
        actual_routes (list[dict[str, Any]]): Route dicts containing `DestinationCidrBlock`
        (or `dst`) and optional `State` (`active` vs `blackhole`).

    Outputs:
        dict[str, Any]: Diff report with `missing_cidrs`, `blackhole_cidrs`,
        `present_active_cidrs`, and `healthy` (bool).
    """
    route_by_cidr: dict[str, dict[str, Any]] = {}
    for rt in actual_routes:
        cidr = rt.get("DestinationCidrBlock") or rt.get("dst")
        if cidr:
            route_by_cidr[cidr] = rt

    missing: list[str] = []
    blackhole: list[str] = []
    present_active: list[str] = []

    for cidr in expected_cidrs:
        rt = route_by_cidr.get(cidr)
        if rt is None:
            missing.append(cidr)
        elif str(rt.get("State", "active")).lower() == "blackhole":
            blackhole.append(cidr)
        else:
            present_active.append(cidr)

    return {
        "healthy": len(missing) == 0 and len(blackhole) == 0,
        "present_active_cidrs": present_active,
        "missing_cidrs": missing,
        "blackhole_cidrs": blackhole,
    }


def evaluate_three_leg_probe(
    private_dns_ok: bool,
    node_ping_ok: bool,
    pod_probe_ok: bool,
) -> dict[str, str]:
    """
    Classify the Chapter 8 / Tier-3 cross-region canary 3-leg verdict into a
    precise failure diagnosis and next action.

    Inputs:
        private_dns_ok (bool): True if private hosted zone resolves peer hostname.
        node_ping_ok (bool): True if cross-region node-IP ping succeeds (underlay).
        pod_probe_ok (bool): True if cross-region pod-IP probe succeeds (overlay/pod CIDR).

    Outputs:
        dict[str, str]: Diagnosis containing `classification` and `next_action`.
    """
    if private_dns_ok and node_ping_ok and pod_probe_ok:
        return {
            "classification": "healthy",
            "next_action": "All three cross-region legs green; if app still fails, check MTU 8500 (ping -M do) or app-layer/Ingress.",
        }
    if node_ping_ok and not pod_probe_ok:
        return {
            "classification": "missing-static-pod-cidr-route",
            "next_action": "War Story 10 signature: VPC underlay works while pod-CIDR route via TGW is missing/blackholed (or ENI SG blocks remote pod CIDR). Check aws ec2 describe-route-tables and confirm whether app uses ingress+private DNS instead.",
        }
    if not node_ping_ok and not pod_probe_ok:
        return {
            "classification": "tgw-underlay-or-attachment-down",
            "next_action": "Check aws ec2 describe-transit-gateway-attachments, TGW peering state, VPC route associations, and ENI Security Groups.",
        }
    if not private_dns_ok and node_ping_ok:
        return {
            "classification": "private-dns-zone-failure",
            "next_action": "Check Route53 private hosted zone VPC associations, CoreDNS forwarders, and `k8s-dns-troubleshooting`.",
        }
    return {
        "classification": "asymmetric-partial-failure",
        "next_action": "Inspect ICMP SG rules (node ping blocked while TCP pod probe passes) and verify private DNS zone.",
    }
