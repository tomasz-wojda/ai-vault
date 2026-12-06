#!/usr/bin/env bash
# ==============================================================================
# node_dns_capture.sh
#
# Purpose:
#   Read-only Linux worker-node diagnostic helper for Chapter 3 DNS incidents.
#   Inspects kernel conntrack drops (`dmesg`), conntrack fill ratio (`sysctl`),
#   UDP/53 conntrack share (`conntrack -L`), and optionally runs a bounded
#   packet capture on port 53 (`tcpdump`).
#
# Role in project:
#   Intended to be executed inside a worker node shell (via
#   `kubectl debug node/<node> -it --image=nicolaka/netshoot` or SSH) as part
#   of the `k8s-dns-troubleshooting` skill.
# ==============================================================================

set -euo pipefail

# ------------------------------------------------------------------------------
# check_conntrack_dmesg
#
# Functionality:
#   Checks kernel ring buffer for recent conntrack, netfilter, and MTU drops.
# Inputs:
#   None.
# Outputs:
#   Writes up to 30 matching timestamped kernel log lines to stdout.
# ------------------------------------------------------------------------------
check_conntrack_dmesg() {
  echo "=== [1/3] Kernel complaints (dmesg: conntrack / nf_ / mtu) ==="
  # External calls:
  #   dmesg -T — reads kernel ring buffer with human-readable timestamps.
  #   grep -iE — filters lines matching conntrack, netfilter, or MTU warnings.
  #   tail -n 30 — bounds output to the latest 30 matching lines.
  dmesg -T | grep -iE 'conntrack|nf_|mtu' | tail -n 30 || echo "(no matching kernel messages)"
}

# ------------------------------------------------------------------------------
# check_conntrack_table
#
# Functionality:
#   Reads kernel conntrack count vs ceiling, computes fill percentage against
#   the Chapter 10 80% alert threshold, and counts UDP/53 flows.
# Inputs:
#   None.
# Outputs:
#   Prints conntrack count, max, utilization %, alert status, and UDP/53 count.
# ------------------------------------------------------------------------------
check_conntrack_table() {
  echo "=== [2/3] Conntrack fill & UDP/53 share ==="
  # External call: sysctl -n — reads raw numeric kernel parameter values.
  local count max pct udp53
  count="$(sysctl -n net.netfilter.nf_conntrack_count 2>/dev/null || echo 0)"
  max="$(sysctl -n net.netfilter.nf_conntrack_max 2>/dev/null || echo 0)"
  echo "nf_conntrack_count = ${count}"
  echo "nf_conntrack_max   = ${max}"

  if [[ "${max}" -gt 0 ]]; then
    # External call: awk — calculates floating-point utilization percentage.
    pct="$(awk -v c="${count}" -v m="${max}" 'BEGIN { printf "%.2f", (c / m) * 100 }')"
    echo "conntrack_utilization_pct = ${pct}%"
    # Warn if utilization meets or exceeds the 80% standing alert threshold.
    if awk -v p="${pct}" 'BEGIN { exit !(p >= 80.0) }'; then
      echo "ALERT: Conntrack utilization >= 80% threshold"
    fi
  fi

  # External call: command -v — checks whether the conntrack CLI is installed.
  if command -v conntrack >/dev/null 2>&1; then
    # External calls:
    #   conntrack -L -p udp --dport 53 — lists active UDP port 53 conntrack flows.
    #   wc -l — counts total matching lines.
    udp53="$(conntrack -L -p udp --dport 53 2>/dev/null | wc -l)"
    echo "conntrack_udp_53_entries = ${udp53}"
  else
    echo "conntrack CLI not installed in this shell (use nicolaka/netshoot or host tools)."
  fi
}

# ------------------------------------------------------------------------------
# capture_dns_pcap
#
# Functionality:
#   Runs an opt-in, packet-count-bounded `tcpdump` capture on port 53.
# Inputs:
#   $1 (output_path): Destination pcap file path (e.g., /tmp/dns.pcap).
#   $2 (packet_count): Maximum packets to capture before exiting cleanly.
# Outputs:
#   Writes captured packets to `output_path` and prints capture summary.
# ------------------------------------------------------------------------------
capture_dns_pcap() {
  local output_path="$1"
  local packet_count="$2"

  echo "=== [3/3] Bounded DNS packet capture ==="
  # External call: command -v — verifies tcpdump binary exists in PATH.
  if ! command -v tcpdump >/dev/null 2>&1; then
    echo "ERROR: tcpdump not found in PATH." >&2
    return 1
  fi

  echo "Capturing up to ${packet_count} packets on port 53 to ${output_path}..."
  # External call: tcpdump -ni any port 53 -c <count> -w <file>
  # Inputs: numeric output (-n), all interfaces (-i any), BPF filter `port 53`,
  #         packet cap (-c), pcap output file (-w).
  # Output: Binary pcap artifact written to `output_path`.
  # Purpose: Captures live DNS requests and replies across NodeLocal/kube-proxy/CoreDNS.
  tcpdump -ni any port 53 -c "${packet_count}" -w "${output_path}"
  echo "Capture complete: ${output_path}"
}

# ------------------------------------------------------------------------------
# main
#
# Functionality:
#   Parses CLI flags and runs requested read-only node DNS diagnostics.
# Inputs:
#   $@: Optional flags:
#     --conntrack         Run dmesg and conntrack table/UDP-53 checks (default).
#     --capture           Also execute bounded tcpdump port 53 capture.
#     --output <path>     Pcap destination path (default: /tmp/dns.pcap).
#     --count <n>         Packet count cap for tcpdump (default: 200).
#     --help              Print usage and exit.
# Outputs:
#   Diagnostic summaries on stdout; exit code 0 on success, non-zero on error.
# ------------------------------------------------------------------------------
main() {
  local run_conntrack="true"
  local run_capture="false"
  local output_path="/tmp/dns.pcap"
  local packet_count="200"

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --conntrack)
        run_conntrack="true"
        shift
        ;;
      --capture)
        run_capture="true"
        shift
        ;;
      --output)
        output_path="${2:?--output requires a file path}"
        shift 2
        ;;
      --count)
        packet_count="${2:?--count requires a positive integer}"
        shift 2
        ;;
      --help|-h)
        echo "Usage: $0 [--conntrack] [--capture --output /tmp/dns.pcap --count 200]"
        return 0
        ;;
      *)
        echo "Unknown option: $1" >&2
        return 2
        ;;
    esac
  done

  if [[ "${run_conntrack}" == "true" ]]; then
    check_conntrack_dmesg
    check_conntrack_table
  fi

  if [[ "${run_capture}" == "true" ]]; then
    capture_dns_pcap "${output_path}" "${packet_count}"
  fi
}

main "$@"
