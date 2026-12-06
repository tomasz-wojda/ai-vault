# Chapter 7: eBPF Deep Dive & Real-Time Drop Tracing


## eBPF Hooks, BPF Maps, Toolchain & Architecture Diagrams

Source: *Kubernetes Networking & Troubleshooting in Production* (Sam Blackwood, 2026), Chapter 7 (*eBPF Deep Dive: Tracing Dropped Packets in Real Time*, Figures 7.1 and 7.2).

---

## 1. Why eBPF Changes Incident Response

- eBPF runs verifier-checked sandboxed programs (no unbounded loops, no wild pointers, bounded memory) attached to kernel packet hooks, syscalls, and tracepoints, sharing state via **BPF maps**.
- On Cilium (`mesh-01`, Cilium 1.15), the **same BPF program that enforces policy, Service LB, and conntrack at line rate** writes every drop verdict to a drop-notification map streamed by `cilium monitor` / Hubble. There is zero divergence between "what the datapath enforced" and "what the trace reports."

---

## 2. BPF Maps: Live Ground Truth

Maps are fixed-schema, kernel-resident data structures (`hash`, `LRU hash`, `array`, `ring buffer`) readable live from user space without stopping traffic:
1. **Bounded at load time**: A `"map full"` verdict is a hard capacity event against a configured number—measure fill directly (`cilium bpf ct list global | wc -l` vs configured size).
2. **Eviction vs overflow semantics**:
   - **LRU hash maps** (e.g., BPF conntrack) evict oldest entries under pressure.
   - **Ring buffers** (e.g., drop-notification streams) drop notifications on overflow—meaning you lose diagnostic evidence under a drop storm (increase buffer or capture to disk).
3. **"Dump, don't infer"**: `bpftool map dump id <id>` or `cilium bpf <table> list` shows exact datapath ground truth in seconds.

---

## 3. Four eBPF Hook Families

| Hook Family | Direction & Kernel Position | Drop Class Owned | Primary Evidence / Tool |
| :--- | :--- | :--- | :--- |
| **1. XDP** (`eXpress Data Path`) | **Ingress only**, at NIC driver *before* `sk_buff` allocation (no netns) | Early drops: MTU violations, DDoS, rate limiting | `ip -d -s link show <if>` (`rx-dropped`, `rx-aborted`), `tc -s`, Ch 1 MTU probes |
| **2. `tc`** (`traffic control` qdisc) | **Both ingress & egress** on pod `eth0`, `veth`, and host uplinks (full netns awareness) | Cilium policy enforcement, Service LB, BPF conntrack | `cilium monitor --type drop -l drop`, `hubble observe --drop`, `tc -s filter show dev <if> ingress` |
| **3. Socket ops / `sk_msg`** | Socket send/recv layer | Fast-path Service LB and proxy redirection | `bpftool prog show` (rarely debugged first) |
| **4. `kprobe` / `tracepoint`** | Any kernel function or tracepoint (`nf_conntrack_confirm`, `sk_skb:sk_skb_drop`) | Custom flow-creation rate or kernel `skb` drop reasons | `bpftrace` (ad-hoc scalpel after `cilium monitor`) |

---

## 4. Figure 7.1 — Bidirectional Packet Path & eBPF Hook Placement

Reconstructed from `OEBPS/image/image-0-13.jpg` (Figure 7.1):

### Mermaid Representation

```mermaid
flowchart TB
    subgraph INGRESS["INGRESS — receive path (UP)"]
        I_NIC["NIC (eth0 / ENI)"] --> I_DRV["driver [XDP — ingress only, before skb allocated]"]
        I_DRV --> I_TC["tc / qdisc [BPF maps: policy, CT, service]"]
        I_TC --> I_NF["netfilter / conntrack [kprobe / tracepoint]"]
        I_NF --> I_APP["socket / app"]
    end

    subgraph EGRESS["EGRESS — transmit path (DOWN)"]
        E_APP["socket / app"] --> E_NF["netfilter / conntrack [kprobe / tracepoint]"]
        E_NF --> E_TC["tc egress — policy + LB + CT [BPF maps]"]
        E_TC --> E_DRV["driver"]
        E_DRV --> E_NIC["NIC"]
        E_TC -.->|"drop events"| Mon["cilium monitor / Hubble"]
    end
```

### ASCII Representation

```text
  INGRESS — receive path (UP)              EGRESS — transmit path (DOWN)
+------------------------------+         +------------------------------+
|         socket / app         |         |         socket / app         |
+--------------+---------------+         +--------------+---------------+
               ^                                        |
+--------------+---------------+         +--------------+---------------+
| netfilter / conntrack        |         | netfilter / conntrack        |
| (X) kprobe / tracepoint      |         |      kprobe / tracepoint (X) |
+--------------+---------------+         +--------------+---------------+
               ^                                        |---> [drop events -> cilium monitor / Hubble]
+--------------+---------------+         +--------------+---------------+
| tc / qdisc                   |         | tc egress — policy + LB + CT |
| (X) BPF maps (policy,CT,svc) |         |    BPF maps (policy,CT,svc)(X)
+--------------+---------------+         +--------------+---------------+
               ^                                        |
+--------------+---------------+         +--------------+---------------+
| driver                       |         | driver                       |
| (X) XDP — ingress only,      |         |                              |
|     before skb allocated     |         |                              |
+--------------+---------------+         +--------------+---------------+
               ^                                        |
+--------------+---------------+         +--------------+---------------+
|      NIC (eth0 / ENI)        |         |             NIC              |
+------------------------------+         +------------------------------+
```

---

## 5. Figure 7.2 — The Drop-Tracing Pipeline

Reconstructed from `OEBPS/image/image-0-14.jpg` (Figure 7.2):

### Mermaid Representation

```mermaid
flowchart LR
    Inc["[AMBER] the incident: a flow that drops"] --> Trace["live trace: cilium monitor -l drop"]
    Trace --> Verd["the verdict (flow tuple + reason)"]
    Verd --> Route{"read the verdict, follow the row"}
    Route --> B1["(a) policy -> both-sides arithmetic (Ch 6)"]
    Route --> B2["(b) conntrack -> map fill vs size (Ch 1/3)"]
    Route --> B3["(c) iptables -> per-rule DROP counters"]
    Route --> B4["(d) driver / XDP (ingress only) -> frame-size + XDP drop stats (Ch 1)"]
    B1 --> Fix["fix + verify: re-run probe, watch the trace go quiet"]
    B2 --> Fix
    B3 --> Fix
    B4 --> Fix
```

### ASCII Representation

```text
                                            +-> (a) policy -> both-sides arithmetic (Ch. 6) ----+
[incident] -> [cilium monitor -l drop] ->   +-> (b) conntrack -> map fill vs size (Ch. 1/3) ----+-> [fix + verify:
              -> [verdict: tuple + reason] -+-> (c) iptables -> per-rule DROP counters ---------+    re-run probe,
                                            +-> (d) driver / XDP (ingress) -> frame + XDP stats +    trace goes quiet]
```

---

## 6. Where the eBPF Toolchain Lives

- **`cilium` CLI**: Inside the Cilium DaemonSet pod (`kubectl exec -n kube-system <cilium-pod> -- cilium ...`) running against that node's datapath.
- **`bpftool`**: Host binary (`linux-tools`/`bpftool`), also bundled in Cilium pod images.
- **`bpftrace`**: Often absent on stock AMIs; run zero-install via a node debug pod (`kubectl debug node/<node> -it --image=...bpftrace...`) with host networking and host mounts.
- **`hubble`**: Relay runs in-cluster (`hubble-system/hubble-relay:4245`); single-binary CLI runs locally via `kubectl port-forward` or inside a debug pod.


---


## Real-Time Drop Tracing, Verdict Correlation, Worked Scenario & Etiquette

Source: *Kubernetes Networking & Troubleshooting in Production* (Sam Blackwood, 2026), Chapter 7, Chapter 9 (War Story 9), and Appendix (*eBPF (Chapter 7)*).

---

## 1. Live Drop Tracing Commands (Cilium & Kernel eBPF)

Always run `cilium monitor` on the **destination node** (drops are recorded where enforcement runs) *before* firing the failing reproduction probe:

```bash
# 1. Live Cilium drop verdicts (run on destination node's Cilium pod)
kubectl exec -n kube-system <cilium-pod-on-dest-node> -- cilium monitor --type drop -l drop 2>&1 | head -8
# 2026-09-15T14:02:11.412Z ... drop TCP 10.51.1.5:51234 -> 10.51.2.21:8080  No policy allowed (policy 3d8f2c)
# 2026-09-15T14:02:12.902Z ... drop UDP 10.51.1.7:33411 -> 10.52.0.10:53   CT: timeout (map full)

# 2. Historical drop/timeout events
kubectl exec -n kube-system <cilium-pod> -- cilium bpf events list

# 3. Cluster-wide filtered drop stream via Hubble Relay
hubble observe --drop -n <ns> 2>&1 | head
# Or port-forward relay API:
kubectl -n hubble-system port-forward svc/hubble-relay 4245 &

# 4. Per-program tc drop counters & BPF program/map inventory (on node)
tc -s filter show dev <if> ingress     # e.g., cali+ or lxc*; look for climbing `drop` counter
bpftool prog show | grep -E 'cilium|id' | head
bpftool map show | grep -iE 'ct|policy' | head

# 5. Custom kernel instrumentation via bpftrace (after cilium monitor gives initial direction)
# Kernel conntrack flow-creation rate (aggregates in map, prints on Ctrl+C):
bpftrace -e 'kprobe:nf_conntrack_confirm { @flows = count(); }' \
  -e 'BEGIN { printf("counting new kernel conntrack flows, ^C to stop\n"); }'

# Kernel skb drops with interface index and drop reason (5.x+ kernel-dependent fields):
bpftrace -e 'tracepoint:sk_skb:sk_skb_drop { printf("skb drop if=%d reason=%d\n", args->ifindex, args->reason); }'
```

---

## 2. Tracing Without Cilium (Plain `iptables` / `nftables` Cluster)

1. **`iptables` / `nftables` rule counters**: `iptables -t filter -L -v -n` (and `-t nat`; on modern Calico nftables: `nft list ruleset`) prints per-rule packet/byte counters. Watch `cali-*` chains while reproducing—the `DROP` rule whose counter climbs is the drop point.
2. **Kernel conntrack**: `conntrack -L`, `sysctl net.netfilter.nf_conntrack_count net.netfilter.nf_conntrack_max`, and `dmesg -T | grep -i conntrack`.
3. **Dual-point `tcpdump`**: Pod netns `eth0` + node `eth0` (Chapter 1 ladder).
4. **Kernel `bpftrace`**: Works identically on Calico/iptables nodes (`nf_conntrack_confirm` and `sk_skb:sk_skb_drop` are kernel probes, independent of CNI).

---

## 3. Verdict-to-Cause Correlation Map

| Drop Verdict / Counter | Subsystem & Evidence Verification | Spoke Skill |
| :--- | :--- | :--- |
| `"No policy allowed (policy <hex>)"` (Cilium) or silent pod-IP timeout (Calico) | Resolve policy (`kubectl get ciliumnetworkpolicy -A -o yaml \| grep -B5 <hex>`), verify compiled node map (`cilium bpf policy list`), run Rule 5 both-sides arithmetic. On Calico check `iptables -t filter -S \| grep -c 'cali-'`. | `references/06-network-policy-zero-trust.md` |
| `"CT: timeout (map full)"` (BPF conntrack — **zero kernel logs!**) vs `nf_conntrack: table full` (kernel conntrack) | **First ask which conntrack carries this flow** (Cilium pod traffic -> BPF; node's own traffic -> kernel). BPF: `cilium bpf ct list global \| wc -l` vs configured map size (`CILIUM_BPF_MAP_*`). Kernel: `dmesg` + `sysctl`. Fix flow churn, then size map/table. | `references/01-packet-anatomy-mtu-conntrack.md` / `references/03-coredns-nodelocal-dns.md` |
| Climbing `DROP` counter in `iptables -t filter -L -v -n` or `nft list ruleset` | Match rule chain (`cali-*`, `KUBE-*`, custom firewall) directly to its source policy or NAT rule. | `references/06-network-policy-zero-trust.md` / `references/01-packet-anatomy-mtu-conntrack.md` |
| XDP / early driver drops (`ip -d -s link show <if>`: `rx-dropped`, `rx-aborted`, `tc -s`) | Cross-check against Chapter 1 `ping -M do -s` frame-size probes; climbing XDP drops on large frames = pre-stack MTU violation. | `references/01-packet-anatomy-mtu-conntrack.md` |

---

## 4. Production Tracing Safety & Etiquette

1. **`cilium monitor` overhead** is bounded by the drop rate (near zero when healthy; rises only during active drops).
2. **`bpftrace` hot-path overhead**: `kprobe:nf_conntrack_confirm` executes on *every* new flow. Keep custom `bpftrace` runs short-lived (minutes, never hours), **aggregate in BPF maps** instead of `printf` per packet on hot paths, and never leave a `bpftrace` session running "just in case."
3. **Never dump huge maps raw**: Pipe `cilium bpf ct list global | wc -l` or targeted `grep` rather than printing a 10M-entry CT table to a terminal.
4. **Standing observability**: Use Hubble Relay for continuous drop telemetry—not a `cilium monitor` running inside a `tmux` session.

---

## 5. Worked Scenario: "The Node That Only Dropped Under Load" (`mesh-01` / War Story 9)

**Symptom**: `shop` p99 spikes under load to one API pod on `ip-10-50-1-21`; node `Ready`, Cilium `Running`, no obvious app logs.

```bash
# 1. Confirm reproducible drop to the single pod on node .21
kubectl exec -n shop <client> -- curl -sv --max-time 3 http://10.51.2.21:8080/health  # timeout
kubectl exec -n shop <client> -- curl -sv --max-time 3 http://10.51.2.22:8080/health  # 200 (other node)

# 2. Live trace on destination node .21 while firing probe
kubectl exec -n kube-system <cilium-pod-on-21> -- cilium monitor --type drop -l drop 2>&1 | head -4
# drop TCP 10.51.1.5:51234 -> 10.51.2.21:8080  No policy allowed (policy 3d8f2c)

# 3. Policy 3d8f2c is valid in etcd -> inspect node's compiled BPF policy map
kubectl exec -n kube-system <cilium-pod-on-21> -- cilium bpf policy list 2>&1 | grep 3d8f2c
# Missing allow rule that exists in etcd -> stale compiled node map

# 4. Confirm failed map update in Cilium logs (caused by minor kernel drift on node .21)
kubectl exec -n kube-system <cilium-pod-on-21> -- cilium status --brief
kubectl logs -n kube-system <cilium-pod-on-21> --tail=100 | grep -iE 'map|verifier|reload'
# W0915 13:58:02 ... failed to update policy map: -22 (Invalid argument)

# 5. Fix (confirm first): align node kernel version + restart node Cilium pod to rebuild maps from etcd
kubectl delete pod -n kube-system <cilium-pod-on-21>

# 6. Verify: probe returns 200, cilium monitor goes quiet, bpf policy list matches etcd
```

**Core lesson**: The eBPF datapath is a compiled artifact. A stale BPF map produces a **true verdict about a false policy**.

---

## 6. Field Notes & Chapter 7 Verification Checklist

- Confirm compiled node state (`cilium bpf policy list`, `bpftool prog show`, sysctls) matches etcd before trusting a verdict blindly.
- Start `cilium monitor` *before* running the reproduction probe.
- `tc -s` counters are cumulative and reset on program re-attach—record before/after deltas when restarting Cilium to prove behavioral change.

### Checklist
- [ ] Name all 4 hook families (XDP, `tc`, socket, `kprobe`/`tracepoint`) and the drop class each owns.
- [ ] Run `cilium monitor -l drop` on destination node and read flow tuple + verdict reason.
- [ ] Distinguish kernel conntrack (`dmesg` + `sysctl`) from BPF conntrack (`cilium bpf ct list global | wc -l`, zero kernel logs).
- [ ] Locate silent drop points via `tc -s` and `bpftool prog/map` counters.
- [ ] Use `bpftrace` safely (short-lived, map-aggregated, post-verdict).
- [ ] Execute the 6-step pipeline: reproduce -> capture live -> read verdict -> confirm subsystem evidence -> fix -> watch trace go quiet.
