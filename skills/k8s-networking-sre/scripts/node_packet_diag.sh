#!/usr/bin/env bash
# ==============================================================================
# node_packet_diag.sh
#
# Purpose:
#   Read-only Linux worker-node diagnostic helper for Chapter 1 packet anatomy
#   incidents: inspects host routing (local /32 pod routes and overlay routes),
#   runs Don't-Fragment path-MTU probes (1450B and 1500B frames), dumps
#   kube-proxy NAT chains, and checks kernel conntrack fill and dmesg drops.
#
# Role in project:
#   Executed inside a worker node debug shell (`kubectl debug node/<node> -it
#   --image=nicolaka/netshoot`) as part of the `k8s-packet-anatomy` skill.
# ==============================================================================

set -euo pipefail

# ------------------------------------------------------------------------------
# show_pod_routes
#
# Functionality:
#   Prints the node's main routing table filtered by an optional pod CIDR prefix.
# Inputs:
#   $1 (cidr_prefix): Optional prefix substring to grep (e.g., "10.41.").
# Outputs:
#   Matching routing table lines to stdout.
# ------------------------------------------------------------------------------
show_pod_routes() {
  local cidr_prefix="${1:-}"
  echo "=== [1/4] Node routing table (main table truth) ==="
  if [[ -n "${cidr_prefix}" ]]; then
    # External calls: ip route — prints kernel routing table; grep — filters prefix.
    ip route | grep -F "${cidr_prefix}" | head -n 40 || echo "(no routes matching ${cidr_prefix})"
  else
    # External calls: ip route — prints kernel routing table; head — caps output.
    ip route | head -n 40
  fi
}

# ------------------------------------------------------------------------------
# check_mtu_probes
#
# Functionality:
#   Runs Don't-Fragment (-M do) ICMP probes at 1450-byte (-s 1422) and
#   1500-byte (-s 1472) IP frame sizes against a target IP to expose MTU black holes.
# Inputs:
#   $1 (target_ip): Target IPv4 address (empty skips probes).
# Outputs:
#   Ping probe output for both frame sizes to stdout.
# ------------------------------------------------------------------------------
check_mtu_probes() {
  local target_ip="${1:-}"
  echo "=== [2/4] Path-MTU probes (Don't Fragment) ==="
  if [[ -z "${target_ip}" ]]; then
    echo "(skipped: pass --mtu-target <ip> to run 1450B / 1500B DF probes)"
    return 0
  fi

  echo "--- 1450-byte IP frame (-s 1422) -> ${target_ip} ---"
  # External call: ping -M do -s 1422 -c 2 -W 2 — sends 2 DF ICMP packets (1422+28=1450B).
  ping -M do -s 1422 -c 2 -W 2 "${target_ip}" || echo "WARN: 1450-byte DF probe failed"

  echo "--- 1500-byte IP frame (-s 1472) -> ${target_ip} ---"
  # External call: ping -M do -s 1472 -c 2 -W 2 — sends 2 DF ICMP packets (1472+28=1500B).
  ping -M do -s 1472 -c 2 -W 2 "${target_ip}" || echo "WARN: 1500-byte DF probe failed (MTU black hole or PMTUD)"
}

# ------------------------------------------------------------------------------
# check_kube_proxy_nat
#
# Functionality:
#   Inspects kube-proxy KUBE-SERVICES NAT rules (optionally filtered by ClusterIP)
#   and CNI masquerade rules.
# Inputs:
#   $1 (service_ip): Optional Service ClusterIP to filter KUBE-SERVICES rules.
# Outputs:
#   Matching iptables nat rules to stdout.
# ------------------------------------------------------------------------------
check_kube_proxy_nat() {
  local service_ip="${1:-}"
  echo "=== [3/4] kube-proxy NAT & CNI masquerade rules ==="
  # External call: command -v — checks whether iptables binary exists.
  if ! command -v iptables >/dev/null 2>&1; then
    echo "(iptables not found in PATH)"
    return 0
  fi

  if [[ -n "${service_ip}" ]]; then
    # External calls: iptables -t nat -S — dumps nat table rules; grep — filters Service IP.
    iptables -t nat -S | grep -F "${service_ip}" | head -n 30 || echo "(no NAT rules matching ${service_ip})"
  else
    # External calls: iptables -t nat -S — dumps KUBE-SERVICES sample rules.
    iptables -t nat -S | grep -E 'KUBE-SERVICES|MASQUERADE' | head -n 20 || true
  fi
}

# ------------------------------------------------------------------------------
# check_conntrack_and_dmesg
#
# Functionality:
#   Reads kernel conntrack count vs max ceiling, evaluates the 80% alert
#   threshold, and prints recent dmesg conntrack/netfilter/MTU messages.
# Inputs:
#   None.
# Outputs:
#   Conntrack metrics and recent kernel log lines to stdout.
# ------------------------------------------------------------------------------
check_conntrack_and_dmesg() {
  echo "=== [4/4] Conntrack utilization & kernel dmesg ==="
  local count max pct
  # External call: sysctl -n — reads kernel netfilter conntrack counters.
  count="$(sysctl -n net.netfilter.nf_conntrack_count 2>/dev/null || echo 0)"
  max="$(sysctl -n net.netfilter.nf_conntrack_max 2>/dev/null || echo 0)"
  echo "nf_conntrack_count = ${count}"
  echo "nf_conntrack_max   = ${max}"

  if [[ "${max}" -gt 0 ]]; then
    # External call: awk — computes floating-point conntrack fill percentage.
    pct="$(awk -v c="${count}" -v m="${max}" 'BEGIN { printf "%.2f", (c / m) * 100 }')"
    echo "conntrack_utilization_pct = ${pct}%"
    if awk -v p="${pct}" 'BEGIN { exit !(p >= 80.0) }'; then
      echo "ALERT: Conntrack utilization >= 80% threshold"
    fi
  fi

  # External calls: dmesg -T | grep | tail — inspects last 30 conntrack/nf_/mtu kernel messages.
  dmesg -T | grep -iE 'conntrack|nf_|mtu' | tail -n 30 || echo "(no matching dmesg entries)"
}

# ------------------------------------------------------------------------------
# main
#
# Functionality:
#   Parses optional CLI arguments and executes all four read-only node checks.
# Inputs:
#   $@: Optional flags: --cidr-prefix <str>, --mtu-target <ip>, --service-ip <ip>, --help.
# Outputs:
#   Structured diagnostic text to stdout; exit code 0 on success.
# ------------------------------------------------------------------------------
main() {
  local cidr_prefix=""
  local mtu_target=""
  local service_ip=""

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --cidr-prefix)
        cidr_prefix="${2:?--cidr-prefix requires a value}"
        shift 2
        ;;
      --mtu-target)
        mtu_target="${2:?--mtu-target requires an IP}"
        shift 2
        ;;
      --service-ip)
        service_ip="${2:?--service-ip requires a ClusterIP}"
        shift 2
        ;;
      --help|-h)
        echo "Usage: $0 [--cidr-prefix 10.41.] [--mtu-target 92.12.4.77] [--service-ip 10.42.12.34]"
        return 0
        ;;
      *)
        echo "Unknown option: $1" >&2
        return 2
        ;;
    esac
  done

  show_pod_routes "${cidr_prefix}"
  check_mtu_probes "${mtu_target}"
  check_kube_proxy_nat "${service_ip}"
  check_conntrack_and_dmesg
}

main "$@"
