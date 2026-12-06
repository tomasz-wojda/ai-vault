"""
triage_lib.py

Purpose:
    Core read-only triage library for the `k8s-network-triage` hub skill.
    Implements symptom-to-spoke routing against the book's 28-row Symptom Index
    and 6 symptom families, Service endpoint readiness checks, cluster-wide
    health signal collection, the keystone pod-IP `curl` probe, and live
    read-only cluster artifact capture.

Role in project:
    Imported by `k8s_net_triage.py` to decouple CLI parsing from Kubernetes
    inspection and symptom classification logic (Python 3 standard library only).
"""

from __future__ import annotations

import json
import subprocess
from typing import Any


# Keyword-weighted routing table derived from the 28-row Symptom Index and Chapter 10 families.
SYMPTOM_RULES: list[dict[str, Any]] = [
    {
        "family": "everything / random",
        "spoke": "k8s-packet-anatomy",
        "reference": "references/01-packet-anatomy-mtu-conntrack.md",
        "secondary_spokes": ["k8s-dns-troubleshooting"],
        "chapter": "Chapters 1 & 3 (War Story 4)",
        "keywords": ["conntrack", "table full", "nf_conntrack", "random", "flaky", "all protocols", "dropping packet"],
        "first_checks": [
            "dmesg -T | grep -iE 'conntrack|nf_' | tail -30",
            "sysctl net.netfilter.nf_conntrack_count net.netfilter.nf_conntrack_max",
            "conntrack -L -p udp --dport 53 | wc -l",
        ],
    },
    {
        "family": "external dependency only",
        "spoke": "k8s-dns-troubleshooting",
        "reference": "references/03-coredns-nodelocal-dns.md",
        "secondary_spokes": [],
        "chapter": "Chapter 3 (War Story 3)",
        "keywords": ["dns", "coredns", "nodelocal", "ndots", "nxdomain", "servfail", "server misbehaving", "169.254.20.10", "kube-dns", "lookup"],
        "first_checks": [
            "dig @169.254.20.10 kubernetes.default.svc.cluster.local +stats +time=2 +tries=1",
            "dig @<kube-dns-cluster-ip> <name> +stats +time=2 +tries=1",
            "kubectl logs -n kube-system -l k8s-app=kube-dns --tail=200 | grep -c '<domain>'",
        ],
    },
    {
        "family": "external dependency only",
        "spoke": "k8s-packet-anatomy",
        "reference": "references/01-packet-anatomy-mtu-conntrack.md",
        "secondary_spokes": ["k8s-multicluster-networking"],
        "chapter": "Chapter 1 (War Story 1)",
        "keywords": ["mtu", "jumbo", "pmtud", "large", "hang", "body never arrives", "hairpin", "masquerade", "different ip", "snat"],
        "first_checks": [
            "ping -M do -s 1422 -c 2 <target-ip>",
            "ping -M do -s 1472 -c 2 <target-ip>",
            "tcpdump -ni eth0 host <target-ip> -c 20",
        ],
    },
    {
        "family": "everything / random",
        "spoke": "k8s-cni-troubleshooting",
        "reference": "references/02-cni-calico-cilium-vpc-cni.md",
        "secondary_spokes": ["k8s-packet-anatomy"],
        "chapter": "Chapter 2 (War Story 2)",
        "keywords": ["containercreating", "no ip", "pod range", "ip exhaustion", "vpc cni", "aws-node", "4789", "vxlan", "calico", "eni", "failedcreatepodsandbox"],
        "first_checks": [
            "kubectl get events -A --field-selector reason=FailedCreatePodSandBox | tail -20",
            "kubectl logs -n kube-system -l k8s-app=aws-node --tail=50",
            "sudo tcpdump -ni eth0 udp port 4789 and host <peer-node> -c 5",
        ],
    },
    {
        "family": "TLS / edge only",
        "spoke": "k8s-ingress-troubleshooting",
        "reference": "references/04-ingress-nginx-tls-gateway-api.md",
        "secondary_spokes": [],
        "chapter": "Chapter 4 (War Stories 5 & 6)",
        "keywords": ["502", "504", "ingress", "nginx", "tls", "ssl", "cert", "certificate", "notafter", "sni", "prefix", "/apifoo", "reload", "empty upstream"],
        "first_checks": [
            "openssl s_client -connect <host>:443 -servername <host> </dev/null 2>/dev/null | openssl x509 -noout -dates",
            "kubectl get endpoints -n <ns> <svc>",
            "kubectl logs -n ingress-nginx deploy/ingress-nginx-controller --tail=100 | grep -iE 'error|reload|upstream'",
        ],
    },
    {
        "family": "mesh suspected",
        "spoke": "k8s-service-mesh-troubleshooting",
        "reference": "references/05-service-mesh-envoy-ambient.md",
        "secondary_spokes": [],
        "chapter": "Chapter 5 (War Story 7)",
        "keywords": ["istio", "istiod", "envoy", "mtls", "strict", "permissive", "rbac", "503", "not synced", "ztunnel", "waypoint", "ambient", "sidecar", "spiffe", "plaintext"],
        "first_checks": [
            "istioctl proxy-status",
            "istioctl proxy-config secret <pod>",
            "kubectl get peerauthentication -A",
        ],
    },
    {
        "family": "one service / namespace",
        "spoke": "k8s-network-policy-troubleshooting",
        "reference": "references/06-network-policy-zero-trust.md",
        "secondary_spokes": ["k8s-ebpf-packet-tracing"],
        "chapter": "Chapter 6 (War Story 8)",
        "keywords": ["networkpolicy", "default-deny", "egress", "ingress gate", "ipblock", "no policy allowed", "tofqdns", "policy", "silent drop"],
        "first_checks": [
            "kubectl exec -n <src-ns> <src-pod> -- curl -sv --max-time 5 http://<dst-pod-ip>:<port>/",
            "kubectl get networkpolicy -A -o yaml",
            "kubectl exec -n kube-system <cilium-pod> -- cilium monitor --type drop -l drop",
        ],
    },
    {
        "family": "one service / namespace",
        "spoke": "k8s-ebpf-packet-tracing",
        "reference": "references/07-ebpf-packet-tracing.md",
        "secondary_spokes": ["k8s-cni-troubleshooting"],
        "chapter": "Chapter 7 (War Story 9)",
        "keywords": ["ebpf", "bpf", "xdp", "tc ", "bpftool", "bpftrace", "cilium monitor", "hubble", "skb", "driver drop", "policy map"],
        "first_checks": [
            "cilium status --brief",
            "kubectl exec -n kube-system <cilium-pod> -- cilium monitor --type drop -l drop",
            "tc -s filter show dev <if> ingress",
        ],
    },
    {
        "family": "cross-node / cross-region",
        "spoke": "k8s-multicluster-networking",
        "reference": "references/08-multicluster-transit-gateway.md",
        "secondary_spokes": ["k8s-packet-anatomy"],
        "chapter": "Chapter 8 (War Story 10)",
        "keywords": ["cross-region", "cross-cluster", "multi-cluster", "tgw", "transit gateway", "pod cidr", "8500", "east-west", "prod-02", "route table"],
        "first_checks": [
            "ping -c 3 <remote-node-ip>",
            "curl -sv --max-time 5 http://<remote-pod-ip>:<port>/",
            "aws ec2 describe-route-tables --route-table-ids <rtb> --query 'RouteTables[0].Routes'",
        ],
    },
]


def run_kubectl(args: list[str], timeout_seconds: int = 15) -> tuple[int, str, str]:
    """
    Execute a read-only `kubectl` command with a hard timeout cap.

    Inputs:
        args (list[str]): Arguments passed to `kubectl`.
        timeout_seconds (int): Maximum execution duration in seconds.

    Outputs:
        tuple[int, str, str]: `(returncode, stdout, stderr)`. Returns `(-1, "", error)`
        on missing binary or timeout.
    """
    cmd = ["kubectl", *args]
    try:
        # External call: subprocess.run(cmd, capture_output, text, timeout, check)
        # Inputs: command list, output capture settings, timeout, check=False.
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


def classify_symptom(symptom_text: str) -> dict[str, Any]:
    """
    Match free-text incident symptoms against the 28-row Symptom Index and
    Chapter 10 symptom families to rank the best spoke skill(s) and first commands.

    Inputs:
        symptom_text (str): Verbatim alert or user symptom description.

    Outputs:
        dict[str, Any]: Ranked routing recommendation containing `input_symptom`,
        `top_spoke`, `symptom_family`, `matches` (sorted descending by score),
        and fallback guidance when no specific keyword matches.
    """
    normalized = symptom_text.lower()
    scored_matches: list[dict[str, Any]] = []

    for rule in SYMPTOM_RULES:
        matched_keywords = [kw for kw in rule["keywords"] if kw in normalized]
        if matched_keywords:
            scored_matches.append(
                {
                    "spoke": rule["spoke"],
                    "reference": rule["reference"],
                    "secondary_spokes": rule["secondary_spokes"],
                    "family": rule["family"],
                    "chapter": rule["chapter"],
                    "score": len(matched_keywords),
                    "matched_keywords": matched_keywords,
                    "first_checks": rule["first_checks"],
                }
            )

    # External call: list.sort(key, reverse) — orders matches highest keyword score first.
    scored_matches.sort(key=lambda item: item["score"], reverse=True)

    if not scored_matches:
        return {
            "input_symptom": symptom_text,
            "top_spoke": "k8s-network-triage",
            "top_reference": "references/00-triage-runbook-and-symptom-index.md",
            "symptom_family": "undifferentiated (run keystone pod-IP probe & 5-family triage)",
            "matches": [],
            "first_checks": [
                "kubectl get endpoints -n <ns> <svc>",
                "kubectl exec -n <src-ns> <src-pod> -- curl -sv --max-time 5 http://<dst-pod-ip>:<port>/",
                "dmesg -T | grep -iE 'conntrack|nf_' | tail -20",
            ],
        }

    top = scored_matches[0]
    return {
        "input_symptom": symptom_text,
        "top_spoke": top["spoke"],
        "top_reference": top["reference"],
        "symptom_family": top["family"],
        "matches": scored_matches,
        "first_checks": top["first_checks"],
    }


def check_service_endpoints(namespace: str, service: str) -> dict[str, Any]:
    """
    Inspect a Kubernetes Service's ready and not-ready endpoints to detect the
    empty-upstream condition (War Story 6 / Chapter 4 502 signature).

    Inputs:
        namespace (str): Service namespace.
        service (str): Service name.

    Outputs:
        dict[str, Any]: Dictionary with `namespace`, `service`, `ready_addresses`,
        `not_ready_addresses`, `empty_upstream` (bool), and `error`.
    """
    rc, out, err = run_kubectl(["get", "endpoints", "-n", namespace, service, "-o", "json"])
    if rc != 0 or not out.strip():
        return {
            "namespace": namespace,
            "service": service,
            "ready_addresses": [],
            "not_ready_addresses": [],
            "empty_upstream": True,
            "error": f"endpoints lookup failed: {err.strip()}",
        }

    # External call: json.loads(s) — parses Endpoints JSON object into Python dict.
    ep_obj = json.loads(out)
    ready: list[str] = []
    not_ready: list[str] = []

    for subset in ep_obj.get("subsets", []) or []:
        for addr in subset.get("addresses", []) or []:
            ip = addr.get("ip")
            if ip:
                ready.append(ip)
        for addr in subset.get("notReadyAddresses", []) or []:
            ip = addr.get("ip")
            if ip:
                not_ready.append(ip)

    return {
        "namespace": namespace,
        "service": service,
        "ready_addresses": ready,
        "not_ready_addresses": not_ready,
        "empty_upstream": len(ready) == 0,
        "error": None,
    }


def check_cluster_wide_signals() -> dict[str, Any]:
    """
    Collect Chapter 10 Family 1 ("everything is failing / random") read-only
    cluster signals: node readiness, FailedCreatePodSandBox events, and total
    NetworkPolicy count across all namespaces.

    Inputs:
        None.

    Outputs:
        dict[str, Any]: Summary containing `nodes_total`, `not_ready_nodes`,
        `sandbox_failure_events`, `networkpolicy_count`, and `errors`.
    """
    summary: dict[str, Any] = {
        "nodes_total": 0,
        "not_ready_nodes": [],
        "sandbox_failure_events": [],
        "networkpolicy_count": 0,
        "errors": [],
    }

    rc_n, out_n, err_n = run_kubectl(["get", "nodes", "-o", "json"])
    if rc_n == 0 and out_n.strip():
        # External call: json.loads(s) — parses node list JSON.
        nodes = json.loads(out_n).get("items", [])
        summary["nodes_total"] = len(nodes)
        for node in nodes:
            name = node.get("metadata", {}).get("name")
            conditions = node.get("status", {}).get("conditions", [])
            ready_cond = next((c for c in conditions if c.get("type") == "Ready"), None)
            if not ready_cond or ready_cond.get("status") != "True":
                summary["not_ready_nodes"].append(name)
    else:
        summary["errors"].append(f"get nodes failed: {err_n.strip()}")

    rc_e, out_e, err_e = run_kubectl(
        ["get", "events", "-A", "--field-selector", "reason=FailedCreatePodSandBox", "-o", "json"]
    )
    if rc_e == 0 and out_e.strip():
        # External call: json.loads(s) — parses sandbox failure events JSON.
        events = json.loads(out_e).get("items", [])
        summary["sandbox_failure_events"] = [
            {
                "namespace": ev.get("metadata", {}).get("namespace"),
                "object": ev.get("involvedObject", {}).get("name"),
                "message": ev.get("message"),
                "last_timestamp": ev.get("lastTimestamp"),
            }
            for ev in events[-15:]
        ]
    else:
        summary["errors"].append(f"get events failed: {err_e.strip()}")

    rc_p, out_p, err_p = run_kubectl(["get", "networkpolicy", "-A", "-o", "json"])
    if rc_p == 0 and out_p.strip():
        # External call: json.loads(s) — parses cluster NetworkPolicy list JSON.
        summary["networkpolicy_count"] = len(json.loads(out_p).get("items", []))
    else:
        summary["errors"].append(f"get networkpolicy failed: {err_p.strip()}")

    return summary


def run_keystone_pod_probe(
    src_namespace: str,
    src_pod: str,
    dst_pod_ip: str,
    dst_port: int,
    path: str = "/",
    max_time: int = 5,
    container: str | None = None,
) -> dict[str, Any]:
    """
    Execute the Chapter 10 keystone pod-IP `curl` probe from a source pod directly
    to a destination pod IP, eliminating DNS, kube-proxy, and edge layers.

    Inputs:
        src_namespace (str): Source pod namespace.
        src_pod (str): Source pod name.
        dst_pod_ip (str): Destination pod IP address.
        dst_port (int): Destination TCP port.
        path (str): HTTP request path (default `/`).
        max_time (int): `curl --max-time` timeout in seconds (default 5).
        container (str | None): Optional container name in multi-container pods.

    Outputs:
        dict[str, Any]: Verdict record with `verdict` (`reachable`, `refused`,
        `timeout`, `error`), `returncode`, `url`, `next_spoke_hint`, and `snippet`.
    """
    normalized_path = path if path.startswith("/") else f"/{path}"
    url = f"http://{dst_pod_ip}:{dst_port}{normalized_path}"
    exec_args = ["exec", "-n", src_namespace, src_pod]
    if container:
        exec_args.extend(["-c", container])
    exec_args.extend(["--", "curl", "-sv", "--max-time", str(max_time), url])

    rc, out, err = run_kubectl(exec_args, timeout_seconds=max_time + 10)
    combined = f"{out}\n{err}"
    lowered = combined.lower()

    if rc == 0:
        verdict = "reachable"
        hint = "Pod-to-pod datapath and policy work; inspect DNS (k8s-dns-troubleshooting), Service endpoints/kube-proxy (k8s-packet-anatomy), or Ingress (k8s-ingress-troubleshooting)."
    elif "connection refused" in lowered or rc == 7:
        verdict = "refused"
        hint = "Packet reached destination netns; check target container listening port, readiness probe, and application process."
    elif "timed out" in lowered or "operation timed out" in lowered or rc == 28:
        verdict = "timeout"
        hint = "Silent drop on path; check both-sides NetworkPolicy (k8s-network-policy-troubleshooting), cloud SG/ACL, or cross-node/cross-cluster routes (k8s-packet-anatomy / k8s-multicluster-networking)."
    else:
        verdict = "error"
        hint = "Probe errored before verdict (check if curl exists in container; use kubectl debug --image=nicolaka/netshoot)."

    return {
        "url": url,
        "verdict": verdict,
        "returncode": rc,
        "next_spoke_hint": hint,
        "snippet": combined.strip()[:600],
    }


def collect_cluster_capture_bundle(namespace: str | None = None) -> dict[str, Any]:
    """
    Collect Chapter 10 Part 3 read-only cluster-level live artifacts while an
    incident is active: sorted recent events, cluster-wide signals, and optional
    namespace pods, endpoints, and NetworkPolicies.

    Inputs:
        namespace (str | None): Optional affected namespace to inspect in detail.

    Outputs:
        dict[str, Any]: Structured read-only artifact bundle suitable for postmortem timelines.
    """
    bundle: dict[str, Any] = {
        "cluster_signals": check_cluster_wide_signals(),
        "recent_events": "",
        "namespace_artifacts": None,
    }

    rc_ev, out_ev, err_ev = run_kubectl(["get", "events", "-A", "--sort-by=.lastTimestamp"])
    if rc_ev == 0:
        # Retain the latest 50 event lines per Chapter 10 Part 3 live capture list.
        lines = out_ev.splitlines()
        bundle["recent_events"] = "\n".join(lines[-50:])
    else:
        bundle["recent_events"] = f"event capture failed: {err_ev.strip()}"

    if namespace:
        ns_data: dict[str, Any] = {"namespace": namespace}
        for key, kargs in [
            ("pods_wide", ["get", "pods", "-n", namespace, "-o", "wide"]),
            ("endpoints", ["get", "endpoints", "-n", namespace]),
            ("networkpolicies", ["get", "networkpolicy", "-n", namespace, "-o", "yaml"]),
        ]:
            rc, out, err = run_kubectl(kargs)
            ns_data[key] = out.strip() if rc == 0 else f"failed: {err.strip()}"
        bundle["namespace_artifacts"] = ns_data

    return bundle
