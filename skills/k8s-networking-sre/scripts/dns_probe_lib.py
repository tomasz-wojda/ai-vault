"""
dns_probe_lib.py

Purpose:
    Core read-only diagnostic library for the `k8s-dns-troubleshooting` skill.
    Implements cluster DNS topology discovery, bounded `dig` probe execution and
    parsing, CoreDNS Corefile loop inspection, `dnsPolicy: None` fleet auditing,
    Prometheus DNS metrics parsing (:9153 CoreDNS / :9253 NodeLocal DNSCache),
    and CoreDNS log amplification counting.

Role in project:
    Imported by `k8s_dns_triage.py` to keep CLI orchestration decoupled from
    Kubernetes query and parsing logic (Python 3 standard library only).
"""

from __future__ import annotations

import json
import re
import subprocess
from typing import Any


# Default well-known link-local address used by NodeLocal DNSCache on IPv4 clusters.
DEFAULT_NODELOCAL_IP = "169.254.20.10"

# Standing alert threshold from Chapter 3 & Chapter 10: NodeLocal hit rate < 80%.
NODELOCAL_HIT_RATE_ALERT_THRESHOLD_PCT = 80.0


def run_kubectl(args: list[str], timeout_seconds: int = 15) -> tuple[int, str, str]:
    """
    Execute a read-only `kubectl` command and return its exit code and outputs.

    Inputs:
        args (list[str]): Subcommand and flags to pass after `kubectl`.
        timeout_seconds (int): Maximum wall-clock seconds before terminating the process.

    Outputs:
        tuple[int, str, str]: `(returncode, stdout, stderr)`. Returns `(-1, "", error)`
        if `kubectl` is missing or times out.
    """
    cmd = ["kubectl", *args]
    try:
        # External call: subprocess.run(cmd, capture_output, text, timeout, check)
        # Inputs: argv list, capture/text flags, timeout seconds, check=False.
        # Output: CompletedProcess with returncode, stdout, stderr.
        # Purpose: Runs kubectl synchronously with a hard timeout cap.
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


def discover_dns_topology(namespace: str = "kube-system") -> dict[str, Any]:
    """
    Discover live cluster DNS topology: kube-dns ClusterIP, CoreDNS replicas,
    NodeLocal DNSCache DaemonSet status, and cluster node count.

    Inputs:
        namespace (str): Namespace hosting DNS components (default `kube-system`).

    Outputs:
        dict[str, Any]: Structured topology snapshot containing `cluster_dns_ip`,
        `coredns_pods`, `nodelocal_present`, `nodelocal_pod_count`, `node_count`,
        and `errors`.
    """
    result: dict[str, Any] = {
        "namespace": namespace,
        "cluster_dns_ip": None,
        "coredns_pods": [],
        "nodelocal_present": False,
        "nodelocal_pod_count": 0,
        "node_count": 0,
        "errors": [],
    }

    # Fetch kube-dns Service ClusterIP dynamically instead of assuming 10.42.0.10.
    rc, out, err = run_kubectl(["get", "svc", "-n", namespace, "kube-dns", "-o", "json"])
    if rc == 0 and out.strip():
        # External call: json.loads(s) — parses JSON string into Python dict.
        svc_obj = json.loads(out)
        result["cluster_dns_ip"] = svc_obj.get("spec", {}).get("clusterIP")
    else:
        result["errors"].append(f"kube-dns service lookup failed: {err.strip()}")

    # Fetch CoreDNS pods with pod IP, host IP, and node name for direct per-replica probing.
    rc, out, err = run_kubectl(["get", "pods", "-n", namespace, "-l", "k8s-app=kube-dns", "-o", "json"])
    if rc == 0 and out.strip():
        # External call: json.loads(s) — parses kubectl pod list JSON into dict.
        pod_list = json.loads(out)
        for item in pod_list.get("items", []):
            meta = item.get("metadata", {})
            spec = item.get("spec", {})
            status = item.get("status", {})
            result["coredns_pods"].append(
                {
                    "name": meta.get("name"),
                    "node_name": spec.get("nodeName"),
                    "host_network": bool(spec.get("hostNetwork", False)),
                    "pod_ip": status.get("podIP"),
                    "host_ip": status.get("hostIP"),
                    "phase": status.get("phase"),
                }
            )
    else:
        result["errors"].append(f"coredns pod lookup failed: {err.strip()}")

    # Check NodeLocal DNSCache pods and compare against total cluster node count.
    rc_nl, out_nl, _ = run_kubectl(["get", "pods", "-n", namespace, "-l", "k8s-app=node-local-dns", "-o", "json"])
    if rc_nl == 0 and out_nl.strip():
        # External call: json.loads(s) — parses NodeLocal pod list JSON into dict.
        nl_items = json.loads(out_nl).get("items", [])
        result["nodelocal_pod_count"] = len(nl_items)
        result["nodelocal_present"] = len(nl_items) > 0

    rc_nodes, out_nodes, err_nodes = run_kubectl(["get", "nodes", "-o", "json"])
    if rc_nodes == 0 and out_nodes.strip():
        # External call: json.loads(s) — parses node list JSON into dict.
        result["node_count"] = len(json.loads(out_nodes).get("items", []))
    else:
        result["errors"].append(f"node count lookup failed: {err_nodes.strip()}")

    return result


def parse_dig_output(raw_output: str) -> dict[str, Any]:
    """
    Parse raw `dig +stats` output into structured status, latency, and answer fields.

    Inputs:
        raw_output (str): Combined stdout/stderr text captured from a `dig` invocation.

    Outputs:
        dict[str, Any]: Dictionary containing `status` (e.g., NOERROR, NXDOMAIN,
        SERVFAIL, TIMEOUT, UNKNOWN), `query_time_ms` (int or None), `answers`
        (list[str]), and `timed_out` (bool).
    """
    lowered = raw_output.lower()
    timed_out = (
        "connection timed out" in lowered
        or "no servers could be reached" in lowered
        or "communications error" in lowered
    )

    # External call: re.search(pattern, string) — extracts DNS header status token.
    status_match = re.search(r"status:\s*([A-Z]+)", raw_output)
    status = status_match.group(1) if status_match else ("TIMEOUT" if timed_out else "UNKNOWN")

    # External call: re.search(pattern, string) — extracts query latency in milliseconds.
    time_match = re.search(r";;\s*Query time:\s*(\d+)\s*msec", raw_output)
    if not time_match:
        # Handle abbreviated `ms` format as shown in Chapter 3 transcripts.
        time_match = re.search(r";;\s*Query time:\s*(\d+)\s*ms\b", raw_output)
    query_time_ms = int(time_match.group(1)) if time_match else None

    answers: list[str] = []
    in_answer_section = False
    for line in raw_output.splitlines():
        stripped = line.strip()
        if stripped.startswith(";; ANSWER SECTION:"):
            in_answer_section = True
            continue
        if in_answer_section:
            if not stripped or stripped.startswith(";;"):
                in_answer_section = False
                continue
            answers.append(stripped)

    return {
        "status": status,
        "query_time_ms": query_time_ms,
        "answers": answers,
        "timed_out": timed_out,
    }


def probe_dns_from_pod(
    namespace: str,
    pod: str,
    server: str,
    target_name: str,
    time_s: int = 2,
    tries: int = 1,
    container: str | None = None,
) -> dict[str, Any]:
    """
    Execute a bounded `dig` query inside a running pod via `kubectl exec`.

    Inputs:
        namespace (str): Pod namespace.
        pod (str): Pod name.
        server (str): Target resolver IP (e.g., NodeLocal IP, kube-dns ClusterIP, or CoreDNS IP).
        target_name (str): DNS name to resolve (append trailing `.` to skip ndots expansion).
        time_s (int): Per-try timeout cap in seconds (default 2 per Chapter 3).
        tries (int): Number of UDP attempts (default 1 per Chapter 3).
        container (str | None): Optional container name within multi-container pods.

    Outputs:
        dict[str, Any]: Parsed `dig` result merged with `server`, `target_name`,
        `returncode`, and `stderr`.
    """
    exec_args = ["exec", "-n", namespace, pod]
    if container:
        exec_args.extend(["-c", container])
    exec_args.extend(
        [
            "--",
            "dig",
            f"@{server}",
            target_name,
            "+stats",
            f"+time={time_s}",
            f"+tries={tries}",
        ]
    )

    rc, out, err = run_kubectl(exec_args, timeout_seconds=max(10, time_s * tries + 8))
    parsed = parse_dig_output(f"{out}\n{err}")
    parsed["server"] = server
    parsed["target_name"] = target_name
    parsed["returncode"] = rc
    parsed["stderr"] = err.strip()
    return parsed


def inspect_corefile_loops(
    coredns_namespace: str = "kube-system",
    cluster_dns_ip: str = "",
    corefile_text: str | None = None,
) -> dict[str, Any]:
    """
    Inspect a CoreDNS `Corefile` for self-forwarding loops, `loop` plugin presence,
    and `cache` TTL directives.

    Inputs:
        coredns_namespace (str): Namespace containing the `coredns` ConfigMap.
        cluster_dns_ip (str): Cluster `kube-dns` IP to flag as a self-loop target.
        corefile_text (str | None): Optional Corefile content (bypasses kubectl when provided).

    Outputs:
        dict[str, Any]: Inspection report with `forward_lines`, `loop_plugin_enabled`,
        `cache_ttls`, `loop_risks`, and `error`.
    """
    text = corefile_text
    if text is None:
        rc, out, err = run_kubectl(["get", "configmap", "-n", coredns_namespace, "coredns", "-o", "json"])
        if rc != 0 or not out.strip():
            return {
                "forward_lines": [],
                "loop_plugin_enabled": False,
                "cache_ttls": [],
                "loop_risks": [],
                "error": f"Failed to read coredns ConfigMap: {err.strip()}",
            }
        # External call: json.loads(s) — parses ConfigMap JSON to extract data.Corefile.
        cm_obj = json.loads(out)
        text = cm_obj.get("data", {}).get("Corefile", "")

    forward_lines: list[str] = []
    cache_ttls: list[int] = []
    loop_risks: list[str] = []
    loop_plugin_enabled = False

    # Build the set of forbidden self-forwarding targets (loopback, NodeLocal, ClusterIP).
    forbidden_targets = {"127.0.0.1", "::1", DEFAULT_NODELOCAL_IP}
    if cluster_dns_ip:
        forbidden_targets.add(cluster_dns_ip)

    for raw_line in text.splitlines():
        # Strip inline Corefile comments starting with '#'.
        clean = raw_line.split("#", 1)[0].strip()
        if not clean:
            continue
        if clean == "loop" or clean.startswith("loop "):
            loop_plugin_enabled = True
        if clean.startswith("forward "):
            forward_lines.append(clean)
            tokens = clean.split()
            for target in forbidden_targets:
                if target in tokens or any(tok.startswith(f"{target}:") for tok in tokens):
                    loop_risks.append(f"Self-forward risk detected in `{clean}` targeting `{target}`")
        # External call: re.match(pattern, string) — extracts numeric cache TTL seconds.
        cache_match = re.match(r"^cache\s+(\d+)", clean)
        if cache_match:
            cache_ttls.append(int(cache_match.group(1)))

    if not loop_plugin_enabled:
        loop_risks.append("CoreDNS `loop` plugin directive is absent from Corefile")

    return {
        "forward_lines": forward_lines,
        "loop_plugin_enabled": loop_plugin_enabled,
        "cache_ttls": cache_ttls,
        "loop_risks": loop_risks,
        "error": None,
    }


def audit_dnspolicy_none() -> list[dict[str, Any]]:
    """
    Audit all pods across all namespaces for `dnsPolicy: None`, which bypasses
    NodeLocal DNSCache and cluster CoreDNS.

    Inputs:
        None.

    Outputs:
        list[dict[str, Any]]: List of offending pod records with `namespace`,
        `pod`, `node_name`, and `nameservers`.
    """
    rc, out, _ = run_kubectl(["get", "pods", "-A", "-o", "json"])
    if rc != 0 or not out.strip():
        return []

    # External call: json.loads(s) — parses cluster-wide pod list JSON into dict.
    pod_list = json.loads(out)
    findings: list[dict[str, Any]] = []
    for item in pod_list.get("items", []):
        spec = item.get("spec", {})
        if spec.get("dnsPolicy") == "None":
            meta = item.get("metadata", {})
            dns_cfg = spec.get("dnsConfig", {}) or {}
            findings.append(
                {
                    "namespace": meta.get("namespace"),
                    "pod": meta.get("name"),
                    "node_name": spec.get("nodeName"),
                    "nameservers": dns_cfg.get("nameservers", []),
                }
            )
    return findings


def parse_prometheus_dns_metrics(metrics_text: str) -> dict[str, Any]:
    """
    Parse CoreDNS (:9153) and NodeLocal DNSCache (:9253) Prometheus text exposition
    samples and evaluate the Chapter 3/10 `< 80%` NodeLocal cache hit-rate alert.

    Inputs:
        metrics_text (str): Raw Prometheus text exposition payload.

    Outputs:
        dict[str, Any]: Aggregated counters for `coredns_requests_total`,
        `coredns_cache_hits`, `coredns_cache_misses`, `coredns_cache_hit_rate_pct`,
        `nodelocal_requests_total`, `nodelocal_cache_hits`,
        `nodelocal_hit_rate_pct`, and `nodelocal_hit_rate_alert` (bool).
    """
    totals = {
        "coredns_requests_total": 0.0,
        "coredns_cache_hits": 0.0,
        "coredns_cache_misses": 0.0,
        "nodelocal_requests_total": 0.0,
        "nodelocal_cache_hits": 0.0,
    }

    # Regex matches Prometheus sample line: metric_name{optional_labels} numeric_value
    sample_re = re.compile(r"^([a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{[^}]*\})?\s+([0-9eE.+\-]+)")

    for line in metrics_text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        # External call: re.Pattern.match(string) — parses metric name and float value.
        match = sample_re.match(stripped)
        if not match:
            continue
        metric_name = match.group(1)
        try:
            value = float(match.group(2))
        except ValueError:
            continue

        if metric_name == "coredns_dns_request_total" or metric_name == "coredns_dns_requests_total":
            totals["coredns_requests_total"] += value
        elif metric_name == "coredns_cache_hits_total":
            totals["coredns_cache_hits"] += value
        elif metric_name == "coredns_cache_misses_total":
            totals["coredns_cache_misses"] += value
        elif metric_name == "node_local_dns_cache_request_total":
            totals["nodelocal_requests_total"] += value
        elif metric_name in ("node_local_dns_cache_hit", "node_local_dns_cache_hits_total"):
            totals["nodelocal_cache_hits"] += value

    cdns_cache_total = totals["coredns_cache_hits"] + totals["coredns_cache_misses"]
    cdns_hit_pct = round((totals["coredns_cache_hits"] / cdns_cache_total) * 100.0, 2) if cdns_cache_total > 0 else None

    nl_req = totals["nodelocal_requests_total"]
    nl_hit_pct = round((totals["nodelocal_cache_hits"] / nl_req) * 100.0, 2) if nl_req > 0 else None
    nl_alert = bool(nl_hit_pct is not None and nl_hit_pct < NODELOCAL_HIT_RATE_ALERT_THRESHOLD_PCT)

    return {
        **totals,
        "coredns_cache_hit_rate_pct": cdns_hit_pct,
        "nodelocal_hit_rate_pct": nl_hit_pct,
        "nodelocal_hit_rate_alert": nl_alert,
    }


def count_coredns_domain_queries(
    domain_substring: str,
    tail_lines: int = 200,
    coredns_namespace: str = "kube-system",
) -> int:
    """
    Count occurrences of a domain substring in recent CoreDNS logs to quantify
    `ndots:5` search-path amplification (e.g., 4x–5x queries per single dial()).

    Inputs:
        domain_substring (str): Substring to count (e.g., `partner.example`).
        tail_lines (int): Number of recent log lines per CoreDNS pod (default 200).
        coredns_namespace (str): Namespace running CoreDNS (default `kube-system`).

    Outputs:
        int: Matching log line count (`-1` if `kubectl logs` failed).
    """
    rc, out, _ = run_kubectl(
        [
            "logs",
            "-n",
            coredns_namespace,
            "-l",
            "k8s-app=kube-dns",
            f"--tail={tail_lines}",
        ]
    )
    if rc != 0:
        return -1

    needle = domain_substring.lower()
    return sum(1 for line in out.splitlines() if needle in line.lower())
