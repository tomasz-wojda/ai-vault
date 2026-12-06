#!/usr/bin/env bash
# ==============================================================================
# node_ebpf_trace.sh
#
# Purpose:
#   Read-only Linux worker-node eBPF and kernel drop-counter diagnostic helper
#   for Chapter 7 incidents: inspects `tc` and XDP drop counters, lists loaded
#   BPF programs and maps (`bpftool`), checks `iptables` DROP counters (for
#   non-Cilium clusters), and optionally runs a time-bounded `bpftrace`
#   conntrack flow-rate count.
#
# Role in project:
#   Executed inside a Linux node debug shell (`kubectl debug node/<node>`) as
#   part of the `k8s-ebpf-packet-tracing` skill.
# ==============================================================================

set -euo pipefail

# ------------------------------------------------------------------------------
# show_tc_and_xdp_counters
#
# Functionality:
#   Displays `tc -s` BPF filter drop counters and NIC XDP/link drop statistics
#   for a specified network interface.
# Inputs:
#   $1 (iface): Linux interface name (default `eth0`).
# Outputs:
#   Prints `tc -s` ingress/egress counters and `ip -d -s link` stats to stdout.
# ------------------------------------------------------------------------------
show_tc_and_xdp_counters() {
  local iface="$1"
  echo "=== [1/4] tc & XDP counters on ${iface} ==="
  # External call: command -v — checks whether tc binary is installed.
  if command -v tc >/dev/null 2>&1; then
    # External calls: tc -s filter show — prints per-program packet/drop stats.
    tc -s filter show dev "${iface}" ingress 2>/dev/null | head -n 30 || echo "(no tc ingress filters)"
    tc -s filter show dev "${iface}" egress 2>/dev/null | head -n 30 || echo "(no tc egress filters)"
  else
    echo "(tc not installed in this shell)"
  fi

  # External call: ip -d -s link show — shows NIC RX/TX drop and XDP status counters.
  ip -d -s link show "${iface}" 2>/dev/null || echo "(interface ${iface} not found)"
}

# ------------------------------------------------------------------------------
# show_bpf_progs_and_maps
#
# Functionality:
#   Lists loaded eBPF programs and conntrack/policy BPF maps via `bpftool`.
# Inputs:
#   None.
# Outputs:
#   Prints filtered `bpftool prog show` and `bpftool map show` summaries.
# ------------------------------------------------------------------------------
show_bpf_progs_and_maps() {
  echo "=== [2/4] Loaded BPF programs & CT/policy maps ==="
  # External call: command -v — checks whether bpftool binary exists.
  if ! command -v bpftool >/dev/null 2>&1; then
    echo "(bpftool not installed in this shell)"
    return 0
  fi

  # External calls: bpftool prog show / map show — dumps kernel BPF inventory.
  bpftool prog show 2>/dev/null | grep -iE 'cilium|xdp|tc|id' | head -n 25 || true
  echo "--- BPF maps (ct / policy) ---"
  bpftool map show 2>/dev/null | grep -iE 'ct|policy|drop' | head -n 25 || true
}

# ------------------------------------------------------------------------------
# show_iptables_drop_counters
#
# Functionality:
#   Prints non-zero iptables filter DROP/REJECT rule counters for plain
#   iptables/Calico clusters lacking Cilium verdicts.
# Inputs:
#   None.
# Outputs:
#   Matching iptables filter lines with packet/byte counters to stdout.
# ------------------------------------------------------------------------------
show_iptables_drop_counters() {
  echo "=== [3/4] iptables filter DROP counters (non-Cilium fallback) ==="
  # External call: command -v — checks whether iptables exists.
  if ! command -v iptables >/dev/null 2>&1; then
    echo "(iptables not installed in this shell)"
    return 0
  fi

  # External calls: iptables -t filter -L -v -n | grep — lists DROP/REJECT counters.
  iptables -t filter -L -v -n 2>/dev/null | grep -E 'Chain|DROP|REJECT' | head -n 40 || true
}

# ------------------------------------------------------------------------------
# run_bounded_bpftrace_conntrack
#
# Functionality:
#   Runs an opt-in, time-bounded `bpftrace` aggregation counting new kernel
#   conntrack flows (`kprobe:nf_conntrack_confirm`) without hot-path `printf`.
# Inputs:
#   $1 (duration_sec): Hard timeout in seconds (e.g., 10) enforced via `timeout`.
# Outputs:
#   Aggregated flow count summary printed when the timer expires.
# ------------------------------------------------------------------------------
run_bounded_bpftrace_conntrack() {
  local duration_sec="$1"
  echo "=== [4/4] Bounded bpftrace conntrack flow-rate (${duration_sec}s) ==="
  # External call: command -v — verifies bpftrace and timeout exist.
  if ! command -v bpftrace >/dev/null 2>&1; then
    echo "ERROR: bpftrace not found in PATH." >&2
    return 1
  fi

  # External calls:
  #   timeout -s INT <sec> — sends SIGINT cleanly after duration_sec so bpftrace prints maps.
  #   bpftrace -e — attaches map-aggregated counter to kprobe:nf_conntrack_confirm.
  timeout -s INT "${duration_sec}" \
    bpftrace -e 'kprobe:nf_conntrack_confirm { @flows = count(); }' || true
}

# ------------------------------------------------------------------------------
# main
#
# Functionality:
#   Parses CLI flags and executes requested read-only eBPF/kernel trace checks.
# Inputs:
#   $@: Optional flags: --iface <dev>, --bpftrace, --duration <sec>, --help.
# Outputs:
#   Structured diagnostic output to stdout; exit code 0 on success.
# ------------------------------------------------------------------------------
main() {
  local iface="eth0"
  local run_bpftrace="false"
  local duration_sec="10"

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --iface)
        iface="${2:?--iface requires a device name}"
        shift 2
        ;;
      --bpftrace)
        run_bpftrace="true"
        shift
        ;;
      --duration)
        duration_sec="${2:?--duration requires seconds}"
        shift 2
        ;;
      --help|-h)
        echo "Usage: $0 [--iface eth0] [--bpftrace --duration 10]"
        return 0
        ;;
      *)
        echo "Unknown option: $1" >&2
        return 2
        ;;
    esac
  done

  show_tc_and_xdp_counters "${iface}"
  show_bpf_progs_and_maps
  show_iptables_drop_counters

  if [[ "${run_bpftrace}" == "true" ]]; then
    run_bounded_bpftrace_conntrack "${duration_sec}"
  fi
}

main "$@"
