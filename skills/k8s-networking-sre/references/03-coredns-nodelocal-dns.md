# Chapter 3: CoreDNS, ndots:5, UDP Drops, Loops & NodeLocal DNSCache


## CoreDNS & NodeLocal DNS Architecture, Diagrams, and `dig` Vocabulary

Source: *Kubernetes Networking & Troubleshooting in Production* (Sam Blackwood, 2026), Chapter 3 (*Debugging CoreDNS: Packet Drops, Resolution Loops, and NodeLocal DNS*), including Figures 3.1 and 3.2.

> Cluster note: Examples use the book's `prod-01` EKS cluster IPs (`169.254.20.10` NodeLocal, `10.42.0.10` `kube-dns` ClusterIP, `169.254.169.253` AWS VPC resolver, `shop` namespace, `eu-west-2.compute.internal` search domain). Always discover your live cluster's values before running probes.

---

## 1. The 5-Hop Resolution Datapath

From the application container outward, an external lookup such as `api.partner.example` from `web-frontend` traverses five hops—four of which are invisible in standard application dashboards:

1. **Pod `/etc/resolv.conf`** (written by `kubelet` from the pod spec's `dnsPolicy` / `dnsConfig`):
   ```text
   nameserver 169.254.20.10
   search shop.svc.cluster.local svc.cluster.local cluster.local eu-west-2.compute.internal
   options ndots:5
   ```
2. **NodeLocal DNSCache** (`169.254.20.10`, link-local, per-node DaemonSet):
   - Binds `169.254.20.10` on every worker node.
   - Serves cache hits locally in-process (zero upstream query, zero cross-node hop).
   - On cache miss, forwards to the `kube-dns` Service.
   - Purpose: without NodeLocal, every pod on a node shares the fate of whichever CoreDNS replica it is load-balanced to, and a busy node (e.g., 200 pods) floods cluster DNS with duplicated queries.
3. **`kube-dns` Service** (`10.42.0.10` in Service CIDR):
   - `kube-proxy` DNATs and load-balances UDP/TCP port 53 traffic across CoreDNS replicas (`2` replicas on `prod-01`, in `kube-system`, running on host networking).
4. **CoreDNS** (`Corefile`-driven nameserver in `kube-system`):
   - Answers in-cluster names from the Kubernetes API (in-memory watch cache) and forwards external names upstream.
5. **VPC / Upstream Resolver -> Internet** (e.g., AWS VPC resolver `169.254.169.253`):
   - Resolves non-cluster external hostnames recursively.

---

## 2. Corefile Anatomy

Relevant production `Corefile` block from `prod-01`:

```corefile
.:53 {
    errors
    health
    ready
    kubernetes cluster.local in-addr.arpa ip6.arpa {
        pods insecure
        fallthrough in-addr.arpa
    }
    forward . /etc/resolv.conf
    cache 30
    loop
}
```

| Directive | Operational Role |
| :--- | :--- |
| `errors` | Logs DNS resolution errors to CoreDNS stderr/stdout. |
| `health` / `ready` | Backs CoreDNS liveness and readiness HTTP probes. |
| `kubernetes cluster.local in-addr.arpa ip6.arpa` | Answers in-cluster Service, Pod (`pods insecure`), and reverse-DNS queries from an in-memory Kubernetes API sync. `fallthrough in-addr.arpa` passes unhandled reverse lookups onward. |
| `forward . /etc/resolv.conf` | Forwards all non-cluster names to the node's upstream resolver (AWS VPC resolver `169.254.169.253` on EKS). |
| `cache 30` | Caches answers in CoreDNS for up to 30 seconds. |
| `loop` | Detects recursive forwarding loops (e.g., CoreDNS forwarding to itself) and refuses with `SERVFAIL`. |

---

## 3. In-Memory API Sync & Caching Semantics

The `kubernetes` plugin does **not** read in-cluster records from a static zone file. Every CoreDNS replica maintains a continuous in-memory watch/sync of Pods, Services, and Endpoints from the Kubernetes API server. Three operational consequences directly shape incident triage:

1. **New-pod sync delay**: A newly created pod can reach `Running` a few seconds before its name becomes resolvable cluster-wide. "My service/pod name doesn't resolve yet" immediately after creation can be normal API sync lag rather than a broken DNS server.
2. **Stale cache on API disconnect/throttling**: If a CoreDNS replica loses connectivity to the API server (network partition or API throttling), it keeps answering from its stale in-memory cache. Dead pod/Service names continue resolving—a distinct failure flavor from names stopping resolution entirely.
3. **30-second cache TTL staleness**: Because of `cache 30`, even a completely healthy CoreDNS returns old IPs for up to 30 seconds after a rollout or IP change. Roughly one-third of "I just deployed, why is DNS still returning the old IP?" reports are normal cache expiry.

---

## 4. Figure 3.1 — DNS Lookup Path With vs. Without NodeLocal DNSCache

Reconstructed from `OEBPS/image/image-0-5.jpg` (Figure 3.1):

### Mermaid Representation

```mermaid
flowchart LR
    subgraph NodeA["Node A — with NodeLocal DNSCache"]
        PodA["pod / app (dial -> lookup)"] --> NL["NodeLocal DNSCache (169.254.20.10)"]
        NL -->|"hit -> no upstream query"| PodA
        NL -->|"miss"| DropA["[AMBER] UDP drop under load"]
        DropA --> KPA["kube-proxy -> kube-dns (10.42.0.10)"]
        KPA --> CDNS1A["CoreDNS-1 ([AMBER] self-forward loop -> SERVFAIL)"]
        KPA --> CDNS2A["CoreDNS-2"]
        CDNS1A --> VPCA["VPC resolver"]
        CDNS2A --> VPCA
    end

    subgraph NodeB["Node B — no cache"]
        PodB["pod / app (dial -> lookup)"] -->|"no node-local cache"| WarnB["[AMBER] every pod rides one CoreDNS replica"]
        WarnB --> KPB["kube-proxy -> kube-dns (10.42.0.10)"]
        KPB --> CDNS1B["CoreDNS-1"]
        KPB --> CDNS2B["CoreDNS-2"]
        CDNS1B --> VPCB["VPC resolver"]
        CDNS2B --> VPCB
    end
```

### ASCII Representation

```text
Node A — with NodeLocal DNSCache
+-------------------+      miss      [!] UDP drop        +------------------+   +--> [CoreDNS-1] (self-forward loop -> SERVFAIL) --+
| pod -> app        | ---> (NodeLocal 169.254.20.10) --->| kube-proxy ->    |---+                                                   +--> (VPC resolver)
| (dial -> lookup)  | <--- hit -> no upstream query      | kube-dns         |---+--> [CoreDNS-2] -----------------------------------+
+-------------------+                                    | (10.42.0.10)     |
                                                         +------------------+

Node B — no cache
+-------------------+                   [!] every pod rides   +------------------+   +--> [CoreDNS-1] --+
| pod -> app        | --- (no cache) --- one CoreDNS replica->| kube-proxy ->    |---+                  +--> (VPC resolver)
| (dial -> lookup)  |                                         | kube-dns         |---+--> [CoreDNS-2] --+
+-------------------+                                         | (10.42.0.10)     |
                                                              +------------------+
```

### Key Failure Points Highlighted in Figure 3.1

| Failure Marker | Location | Failure Mode |
| :--- | :--- | :--- |
| `UDP drop under load` | NodeLocal miss -> `kube-proxy` -> CoreDNS UDP path | Mode 2 (CoreDNS UDP socket / conntrack / kube-proxy drop) |
| `self-forward loop -> SERVFAIL` | CoreDNS replica Corefile | Mode 3 (`loop` plugin refusing recursive self-forward) |
| `every pod rides one CoreDNS replica` | Node without NodeLocal DNSCache | Mode 5 (correlated node-scoped DNS outage on stale endpoint or route break) |

---

## 5. Figure 3.2 — `ndots:5` Search-Path Expansion on EKS

Reconstructed from `OEBPS/image/image-0-6.jpg` (Figure 3.2):

### Mermaid Representation

```mermaid
flowchart LR
    Pod["web-frontend pod (ndots:5, 4 search domains, timeout 5 s, retries x2)"]
    Pod -->|"1: api.partner.example.shop.svc.cluster.local"| NX1["NXDOMAIN (wasted)"]
    Pod -->|"2: api.partner.example.svc.cluster.local"| NX2["NXDOMAIN (wasted)"]
    Pod -->|"3: api.partner.example.cluster.local"| NX3["NXDOMAIN (wasted)"]
    Pod -->|"4: api.partner.example.eu-west-2.compute.internal"| NX4["NXDOMAIN (wasted)"]
    Pod -->|"5: api.partner.example — the one that answers"| OK["Answers (real cost)"]
```

### ASCII Representation

```text
                           [timeout 5 s, retries x2]
                       +-> 1: ...example.shop.svc.cluster.local             [NXDOMAIN] (X)
                       +-> 2: ...example.svc.cluster.local                  [NXDOMAIN] (X)
[web-frontend pod] ----+-> 3: ...example.cluster.local                      [NXDOMAIN] (X)
 (ndots:5,             +-> 4: ...example.eu-west-2.compute.internal         [NXDOMAIN] (X)
  4 search domains)    +-> 5: api.partner.example — the one that answers    [NOERROR]  (OK)

Query budget breakdown:
|    1    |    2    |    3    |    4    |    |        5        |
|<-------------- wasted --------------->|    |<-- real cost -->|
```

### Search-Path Expansion Mechanics

- `ndots:5` directs the stub resolver to try appending every search domain before querying the bare name whenever the requested name contains fewer than 5 dots.
- `api.partner.example` has 2 dots (< 5). On EKS, `/etc/resolv.conf` carries **4** search domains (3 in-cluster + `<region>.compute.internal`).
- Result: 1 application `dial()` emits **5** full DNS round-trips (4 `NXDOMAIN` + 1 answer). Each failed leg can block up to `timeout 5 s, retries x2` when upstream is degraded, causing 20+ seconds latency per lookup per pod.

---

## 6. Reading `dig`: Status Codes & Diagnostic Flags

Every DNS diagnosis in this skill is a bounded `dig` command plus status interpretation:

| Output / Flag | Exact Meaning | Diagnostic Implication |
| :--- | :--- | :--- |
| `NOERROR` | Name exists and answer was returned. | If the application still fails after `NOERROR`, the fault is **not** DNS (verify IP/port/policy/TLS). |
| `NXDOMAIN` | The exact queried name (including appended search domains) does not exist. | Single `NXDOMAIN`: typo or nonexistent record. Burst of `*.svc.cluster.local` `NXDOMAIN`s: `ndots:5` signature (Mode 1). `NXDOMAIN` for a name that exists elsewhere: zone or replica API-sync fault. |
| `SERVFAIL` | Nameserver refused or failed to answer. | Server-side fault—trust the name is not the issue. In-cluster causes: `loop` plugin firing (Mode 3) or broken `kubernetes` plugin API sync. |
| `connection timed out` / no response | UDP packet dropped or resolver unreachable. | Packet path drop or CoreDNS/conntrack capacity saturation (Modes 2 & 4). Timeout for only one upstream while others answer isolates that specific leg. |
| `Query time:` with retries | High latency with eventual answer. | Degraded/slow path rather than hard outage; distinguishes a tuning/capacity ticket ("100 ms with 3 retries") from a hard outage. |
| `+time=2 +tries=1` | Caps each probe at 2 seconds, 1 attempt. | Mandatory on every live probe so a dead resolver costs 2 seconds of wall clock instead of 20+ seconds. |
| `+stats` | Prints `Query time`, server IP, and query metadata. | Required to measure latency delta across NodeLocal vs. ClusterIP vs. direct CoreDNS replica IPs. |
| `+short` | Prints compact answer IP(s) or error banner. | Fast split check (`dig @<cluster-dns-ip> <name> +short`) and `ndots` comparison (`<ext>` vs `<ext>.`). |
| `dig +trace` | Walks delegation iteratively from DNS root servers downward. | Identifies **which authoritative server** actually answers a name—critical when a Corefile `forward` hits an external resolver that also claims the zone. |


---


## Kubernetes DNS Failure Modes (Playbooks 1–5)

Source: *Kubernetes Networking & Troubleshooting in Production* (Sam Blackwood, 2026), Chapter 3 (Failure Modes 1–5) and Chapter 9 Story 3 (*The DNS query storm that was one missing dot*).

> Parameterization rule: Replace `prod-01` defaults (`shop`, `169.254.20.10`, `10.42.0.10`, `169.254.169.253`, `web-frontend-7d9f4b6c8-x2k4p`) with values discovered on the live cluster.

---

## Failure Mode 1: The `ndots:5` Search-Path Explosion

### Mechanism & Tell
- Default pod `/etc/resolv.conf` uses `options ndots:5`. Any hostname with fewer than 5 dots is expanded against every entry in `search` before the bare name is queried.
- On EKS, 4 search domains exist (`<ns>.svc.cluster.local`, `svc.cluster.local`, `cluster.local`, `<region>.compute.internal`). Looking up `api.partner.example` (2 dots) fires:
  1. `api.partner.example.shop.svc.cluster.local` -> `NXDOMAIN`
  2. `api.partner.example.svc.cluster.local` -> `NXDOMAIN`
  3. `api.partner.example.cluster.local` -> `NXDOMAIN`
  4. `api.partner.example.eu-west-2.compute.internal` -> `NXDOMAIN`
  5. `api.partner.example` -> actual answer
- **Symptoms**:
  - External (non-FQDN) lookups are slow (20+ s under slow upstream because each leg has default 5 s timeout × 2 retries), while in-cluster lookups stay fast.
  - CoreDNS logs show bursts of `NXDOMAIN` for `*.<ns>.svc.cluster.local` names no application intentionally requested.
  - Application logs show `server misbehaving` and 4×–5× DNS query volume spikes concentrated on one external domain.

### Diagnostic Commands (Read-Only)
```bash
# 1. Compare bare external lookup vs trailing-dot FQDN
kubectl exec -n <ns> <pod> -- dig +short api.partner.example
kubectl exec -n <ns> <pod> -- dig +short api.partner.example.

# 2. Confirm lookup stats from inside a pod
kubectl exec -n shop web-frontend-7d9f4b6c8-x2k4p -- dig +stats api.partner.example
# Illustrative output:
# ;; ->>HEADER<<- opcode: QUERY, status: NOERROR, id: 4412
# ;; Query time: 3 ms

# 3. Count how many queries CoreDNS actually received for that single dial()
kubectl logs -n kube-system -l k8s-app=kube-dns --tail=200 | grep -c 'partner.example'
# Illustrative output:
# 5   # five lookups for one dial()
```

### False-Lead Trap (Chapter 9, Story 3)
- **Trap**: Treating a 4×–5× query surge after onboarding a new external SaaS dependency (especially with a 30 s TTL) as a CoreDNS capacity issue and scaling CoreDNS `2 -> 4` replicas.
- **Why it fails**: Scaling distributes load and masks the incident for ~30 minutes before load rebuilds and the storm resumes.
- **Definitive ratio test**: Divide `kubectl logs -n kube-system -l k8s-app=kube-dns | grep -c '<domain>'` over a fixed window by the application's actual request count. A ratio of `4.0` or `5.0` proves `ndots:5` amplification.

### Ordered Mitigations (Lowest to Highest Blast Radius)
1. **Trailing dot on external FQDNs in app config** (`api.partner.example.`): Zero cluster configuration change; skips search-path expansion entirely.
2. **Lower `ndots` in pod `dnsConfig`** (`ndots:2` or `ndots:1`): Apply per workload/namespace for pods making heavy external calls (`prod-01` set `ndots:2` for `shop` and trailing dots everywhere else).
3. **Explicit upstream records in `Corefile`**: Add partner domain forwarding/records directly in CoreDNS.
4. **Preventive review gate (Story 3)**: Require checking the dot count of every new external SaaS domain against `ndots` before release.

---

## Failure Mode 2: UDP Packet Drops Under Load

### Physical Drop Points
DNS defaults to UDP, which has no transport-layer retransmission. Drops surface as silence -> retries (latency spikes) -> application 500s. Drops occur at three concrete points:
1. **CoreDNS UDP receive socket**: Traffic bursts (fleet refreshing short-TTL records, canary roll re-resolving names, batch job launching 300 pods simultaneously) overflow the socket buffer or saturate the CoreDNS process. CoreDNS logs **nothing per dropped packet** by default—evidence lives in metrics and packet captures, not logs.
2. **Conntrack**: Every NodeLocal -> CoreDNS flow occupies a conntrack entry; table saturation drops new flows cluster-wide (see Failure Mode 4).
3. **`kube-proxy` iptables DNAT**: DNAT depends on conntrack; a saturated table breaks Service reachability for DNS and all other Services.

### Live 3-Step Diagnostic Flow (Read-Only)
```bash
# 1. Separate NodeLocal latency from cluster DNS Service failure
kubectl exec -n shop web-frontend-7d9f4b6c8-x2k4p -- dig @169.254.20.10 kubernetes.default.svc.cluster.local +stats +time=2 +tries=1
# ;; Query time: 1 ms          # in-cluster name via NodeLocal: fine

kubectl exec -n shop web-frontend-7d9f4b6c8-x2k4p -- dig @169.254.20.10 api.partner.example. +stats +time=2 +tries=1
# ;; Query time: 2001 ms       # external name: slow path, NodeLocal miss -> cluster DNS

kubectl exec -n shop web-frontend-7d9f4b6c8-x2k4p -- dig @10.42.0.10 api.partner.example. +stats +time=2 +tries=1
# ;; connection timed out      # direct to cluster DNS Service: CoreDNS-side drop

# 2. Check CoreDNS load and Prometheus metrics (:9153 per replica)
kubectl port-forward -n kube-system svc/coredns 9153:9153 &
curl -s localhost:9153/metrics | grep -E '^coredns_dns_(request_total|request_duration_seconds_count)' | head
kubectl top pods -n kube-system -l k8s-app=kube-dns

# 3. Verify packets arriving at CoreDNS (run on the node hosting a CoreDNS pod)
sudo tcpdump -ni eth0 udp port 53 and host <coredns-node-ip> -c 20
# Interpretation: sends visible, replies visible for in-cluster names,
# replies missing for external burst -> CoreDNS is the drop point.
```

### Ordered Mitigations & Anti-Pattern
1. **Deploy NodeLocal DNSCache** (if absent): Deduplicates queries per node and absorbs fleet bursts locally.
2. **Scale CoreDNS replicas** (e.g., `2 -> 4`; `kube-proxy` distributes new flows) and verify `cache` TTL (`cache 30` default; `cache 300` for stable external names).
3. **Raise conntrack capacity** (Failure Mode 4) if conntrack utilization is high.
- **Anti-pattern (DO NOT DO)**: Never "fix" UDP drops by forcing the application resolver to use TCP. It hides the underlying capacity exhaustion and delays visibility until complete failure.

---

## Failure Mode 3: Resolution Loops

### Mechanism & Classic Causes
- When a `Corefile` forwards a zone back to itself, CoreDNS's `loop` plugin detects recursion and refuses queries with `SERVFAIL`.
- **Classic causes**:
  1. `forward . 10.42.0.10` (forwarding to the cluster's own `kube-dns` ClusterIP—frequently copy-pasted from a pod's `/etc/resolv.conf`).
  2. A `kubernetes` plugin zone overlapping a `forward` zone.
- **Partial-cluster hazard**: Hand-editing a Corefile on one replica (e.g., 1 of 2 replicas) creates a "mysterious" 50% DNS failure as `kube-proxy` round-robins pods across the healthy and broken replicas.

### Diagnostic Commands (Read-Only)
```bash
# 1. Confirm SERVFAIL
kubectl exec -n shop web-frontend-7d9f4b6c8-x2k4p -- dig @169.254.20.10 kubernetes.default.svc.cluster.local +short
# ; (server failure — SERVFAIL)

# 2. Inspect Corefile forward directives inside each CoreDNS pod (and ConfigMap)
kubectl exec -n kube-system <coredns-pod> -- grep -A3 'forward' /etc/coredns/Corefile
# forward . 10.42.0.10     # <-- forwarding to itself

kubectl get configmap -n kube-system coredns -o yaml

# 3. Check CoreDNS logs for loop plugin detection
kubectl logs -n kube-system -l k8s-app=kube-dns --tail=50 | grep -i loop
```

### Remediation & Prevention
1. Correct the single `forward` line to point to `/etc/resolv.conf`, the VPC resolver (`169.254.169.253`), or an external recursive resolver (`8.8.8.8`), never the cluster DNS IP.
2. Roll CoreDNS pods per replica and verify every replica returns `NOERROR` with `dig`.
3. **Prevention**: Treat `Corefile` as code—store in Git, require PR review, and diff in change records. Never hand-edit live replicas.

---

## Failure Mode 4: Conntrack Table Exhaustion Triggered by DNS

### Mechanism
Short partner TTLs (`<= 30 s`) × application re-resolving on every request × pod fleet -> thousands of UDP `:53` flows holding conntrack entries for the UDP timeout window -> kernel conntrack table fills -> kernel drops **new flows across all protocols** (DNS, HTTP/HTTPS, metrics, batch jobs).

### Node-Level Diagnostic Commands & Illustrative `prod-01` Evidence (Read-Only)
Run in a node shell (`kubectl debug node/<node> -it --image=registry.k8s.io/busybox:1.36` or `nicolaka/netshoot`, or SSH):

```bash
# 1. Check kernel drop log
dmesg -T | grep -i conntrack | tail -5
# [Mon Sep 15 01:08:44 2026] nf_conntrack: table full, dropping packet

# 2. Check table fill vs configured ceiling
sysctl net.netfilter.nf_conntrack_count net.netfilter.nf_conntrack_max
# net.netfilter.nf_conntrack_count = 181443
# net.netfilter.nf_conntrack_max = 262144   # per node

# 3. Attribute the share of entries consumed by UDP port 53
conntrack -L -p udp --dport 53 | wc -l
# 142311   # ~78% of 181,443 total entries are DNS
```

### Layered Remediation (Treat the Storm as the Disease, Table Size as Capacity)
1. **Eliminate query generation**: Apply trailing dots / `ndots:2` (Mode 1), enable application-level DNS caching, and negotiate sensible partner TTLs.
2. **Deploy NodeLocal DNSCache**: Deduplicates queries per node so the node emits ~1 upstream flow per name instead of 1 per pod.
3. **Raise conntrack headroom**: Increase `net.netfilter.nf_conntrack_max` **and** `nf_conntrack_buckets` proportionally, documented explicitly as capacity rather than a root-cause fix.
4. **Verification**: `nf_conntrack_count` under load stabilizes well below `nf_conntrack_max` (< 80% utilization) and `dmesg` stops logging `nf_conntrack: table full`.

---

## Failure Mode 5: Node-Scoped Correlated DNS Outage (Why NodeLocal Exists)

### Mechanism
- Without NodeLocal DNSCache, every pod's `/etc/resolv.conf` points directly to the `kube-dns` ClusterIP (`10.42.0.10`).
- If a CoreDNS replica dies while its `kube-proxy` entry is briefly stale, or a node loses its route to the Service CIDR, **every pod on that node** loses DNS simultaneously—a correlated, node-scoped outage.
- **Architectural principle**: NodeLocal DNSCache is not merely a performance optimization; it is **DNS availability architecture**.
  - Because the cache lives locally on each worker node, cached positive answers continue serving—and negative answers continue failing fast—even with zero working CoreDNS replicas.

### Operational Requirements
- Monitor NodeLocal as a tier-1 critical component:
  1. DaemonSet pod liveness on every node (`pod count == node count`).
  2. Cache hit rate on `:9253/metrics` (a collapse toward `0%` means NodeLocal is forwarding everything to a struggling CoreDNS; alert at `< 80%` for 10 minutes).
- See Section 3 (*Metrics, Alerting & NodeLocal Rollout*) below for deployment, verification, safe rollout, sizing, and edge cases.


---


## CoreDNS & NodeLocal Metrics, Alerting, and Rollout Verification

Source: *Kubernetes Networking & Troubleshooting in Production* (Sam Blackwood, 2026), Chapter 3 (*CoreDNS metrics worth reading*, *Deploying NodeLocal DNSCache*) and Chapter 10 (*Part 2: Automated health checks & Alert thresholds*).

---

## 1. CoreDNS Metrics (`:9153/metrics`, per replica)

Scrape via `kubectl port-forward -n kube-system svc/coredns 9153:9153` (or directly per CoreDNS pod IP on `:9153`):

```bash
kubectl port-forward -n kube-system svc/coredns 9153:9153 &
curl -s localhost:9153/metrics | grep -E '^coredns_(dns_request|cache_|forward_|kubernetes_)'
```

| Metric | Type | What It Measures | Diagnostic Interpretation |
| :--- | :--- | :--- | :--- |
| `coredns_dns_request_duration_seconds` | Histogram | Query latency p99 per zone. | **Rising p99 + flat volume** = capacity / CPU saturation (or slow upstream). **Rising p99 + volume spike** = query flood (`ndots:5` Mode 1 or canary storm). |
| `coredns_dns_request_total` | Counter | Query volume by zone, `rcode`, and `qtype`. | Burst of `NXDOMAIN` for `*.<ns>.svc.cluster.local` exposes `ndots:5` search-path explosion. `SERVFAIL` spike points to `loop` plugin or broken API sync. |
| `coredns_cache_entries` / `coredns_cache_hits_total` / `coredns_cache_misses_total` | Gauge / Counter | Cache occupancy and hit/miss ratio. | Hit-rate collapse after a `Corefile` change or short TTL means every query now traverses upstream to the VPC resolver. |
| `coredns_forward_request_duration_seconds` & forward error counters | Histogram / Counter | CoreDNS replica -> VPC upstream resolver latency and failures. | Slow forward latency with healthy app-facing latency means the cache is masking a sick upstream—until the cache goes cold. |
| `coredns_kubernetes_pod_running` & API sync gauges | Gauge | CoreDNS replica <-> Kubernetes API watch health. | Stuck/divergent sync gauge means the replica is serving stale in-cluster DNS records (dead pods still resolving or new pods returning `NXDOMAIN`). |

---

## 2. NodeLocal DNSCache Metrics (`:9253/metrics`, per node)

Scrape inside the node's `node-local-dns` pod:

```bash
kubectl exec -n kube-system <node-local-dns-pod> -- \
  curl -s localhost:9253/metrics | grep -E 'node_local_dns_cache_(request_total|hit)'
```

| Metric / Signal | Diagnostic Interpretation |
| :--- | :--- |
| `node_local_dns_cache_request_total` & `node_local_dns_cache_hit` | Primary KPI is the hit/miss ratio (`hits / requests`). Steady-state fleets maintain high hit rates (`>= 80%`). Collapse toward `0%` means NodeLocal is forwarding almost all traffic to CoreDNS. |
| NodeLocal upstream latency distribution | Distinguishes local node cache responsiveness from upstream `kube-dns` / CoreDNS degradation. |

---

## 3. Standing Alert Thresholds & Synthetic Budgets (Chapters 3 & 10)

| Check / Alert | Threshold | Window | Guards Against |
| :--- | :--- | :--- | :--- |
| NodeLocal DNSCache hit rate (per node) | `< 80%` | `10 m` | Fleet generating excess uncacheable/amplified queries before CoreDNS saturates. |
| CoreDNS p99 request duration | `> 150 ms` | `5 m` | CoreDNS CPU/socket saturation, single-replica imbalance, or upstream slowdown. |
| Node conntrack utilization (`nf_conntrack_count / nf_conntrack_max`) | `>= 80%` per node | `15 m` | DNS-storm or retry-storm conntrack exhaustion (Failure Mode 4). |
| Cilium BPF CT map fill (Cilium nodes) | `>= 80%` of configured size | `15 m` | BPF conntrack saturation on eBPF datapaths. |
| Tier-1 per-node canary: NodeLocal probe | `dig @169.254.20.10 kubernetes.default.svc.cluster.local +time=2 +tries=1` -> `< 50 ms` | Every `30 s` (page on 3 consecutive fails) | Per-node NodeLocal failure or local datapath issue. |
| Tier-1 per-node canary: Cluster DNS probe | `dig @10.42.0.10 kubernetes.default.svc.cluster.local +time=2 +tries=1` -> `< 150 ms` | Every `30 s` (page on 3 consecutive fails) | `kube-proxy` DNAT or CoreDNS Service path degradation. |
| Tier-2 DNS external multiplier synthetic | `dig +stats <critical-partner-domain>` resolves in 1 query under budget | Scheduled | Regression to `ndots:5` amplification on critical SaaS/partner domains (Story 3). |

---

## 4. Deploying & Verifying NodeLocal DNSCache End-to-End

Source manifests: upstream `node-local-dns-cache` chart/manifest (GKE and AKS also provide managed built-in NodeLocal DNSCache add-ons).

### 3-Step End-to-End Verification Flow (Read-Only)
```bash
# 1. Confirm the DaemonSet runs on every worker node (pod count == node count)
kubectl get ds -n kube-system node-local-dns -o wide
kubectl get pods -n kube-system -l k8s-app=node-local-dns --no-headers | wc -l
kubectl get nodes --no-headers | wc -l

# 2. Confirm application pods resolve through the link-local address
kubectl exec -n <ns> <pod> -- cat /etc/resolv.conf
# Expected:
# nameserver 169.254.20.10    # (was 10.42.0.10 before rollout)

# 3. Confirm the cache is actively serving hits on :9253
kubectl exec -n kube-system <node-local-dns-pod> -- \
  curl -s localhost:9253/metrics | grep -E 'node_local_dns_cache_(request_total|hit)'
```

### Safe Rollout Protocol (Mutating — Require Explicit Confirmation)
Never roll a modified `node-local-dns` DaemonSet across all nodes simultaneously: a malformed spec causes an immediate cluster-wide DNS outage the moment pod `/etc/resolv.conf` files re-point.

Roll **one node at a time**:
1. `kubectl cordon <node>`
2. Delete the `node-local-dns` pod on `<node>` so the updated DaemonSet spec schedules on that node alone.
3. Verify lookups (`dig @169.254.20.10 kubernetes.default.svc.cluster.local +stats +time=2 +tries=1` and external FQDN) from a pod on `<node>`, plus `:9253/metrics` hit rate.
4. `kubectl uncordon <node>` and proceed to the next node.

---

## 5. Sizing & Production Edge Cases

1. **Memory sizing**:
   - The cache is memory-bounded; the upstream manifest sizes its memory limit to roughly **1/16 of node RAM** (e.g., ~`1 GiB` on `16 GiB` worker nodes; verify against your deployed chart version).
   - On busy nodes, watch **hit rate** rather than raw memory consumption as the primary health indicator.
2. **Pods with custom `dnsConfig` search domains**:
   - Still send queries to `169.254.20.10` (unless `dnsPolicy: None` overrides `nameservers`), so all custom search-domain expansions traverse NodeLocal. Ensure cache capacity tolerates the extra negative/positive entries.
3. **IPv6-only clusters**:
   - Both the DaemonSet configuration and the CoreDNS/NodeLocal stub listen address (`:::`) must match the cluster's IPv6 pod CIDR family rather than IPv4 `169.254.20.10`.
4. **Pods with `dnsPolicy: None`**:
   - Bypass NodeLocal and cluster DNS completely if custom `nameservers` are specified (see field-note audit command in Section 4 (*Worked Scenario, Field Notes & Checklist*) below).


---


## Worked DNS Incident, Field Notes, Appendix Cheat Sheet, and Checklist

Source: *Kubernetes Networking & Troubleshooting in Production* (Sam Blackwood, 2026), Chapter 3 (*Worked scenario*, *Field notes*, *Chapter summary checklist*), Appendix (*Getting eyes on the network*, *DNS (Chapter 3)*, *Capacity*), and Symptom Index.

---

## 1. Worked Scenario: "DNS Is Slow on Some Pods, 2 p.m., No Deploy"

**Page / Symptom**: Checkout p99 latency doubled with zero recent deploys. Application logs on a subset of pods show `lookup api.partner.example ... i/o timeout`.

### Binary-Split 3-Stage Diagnostic Sequence (~10 Minutes)

```bash
# STAGE 1: Scope it — all pods or a subset? Identify the slow pod's node.
kubectl exec -n shop web-frontend-7d9f4b6c8-x2k4p -- \
  dig @169.254.20.10 api.partner.example. +stats +time=2 +tries=1
# ;; Query time: 2 ms                        # healthy pod

kubectl exec -n shop api-7c6d5b4f3-m9x2q -- \
  dig @169.254.20.10 api.partner.example. +stats +time=2 +tries=1
# ;; Query time: 2001 ms                     # slow pod: same resolver IP, 1000x slower

kubectl get pod -n shop api-7c6d5b4f3-m9x2q -o jsonpath='{.spec.nodeName}'
# ip-10-40-1-13                              # slow pod's worker node

# STAGE 2: Split NodeLocal from cluster DNS, then split CoreDNS replica vs replica.
kubectl exec -n shop api-7c6d5b4f3-m9x2q -- \
  dig @10.42.0.10 api.partner.example. +stats +time=3 +tries=1
# ;; Query time: 3002 ms                     # bypassing NodeLocal is no better -> NOT the cache

kubectl get pods -n kube-system -l k8s-app=kube-dns -o wide
# coredns-78d9b6c5f4-2xk9p   10.40.1.14      # host-networked CoreDNS-1
# coredns-78d9b6c5f4-9m2wc   10.40.1.11      # host-networked CoreDNS-2

# Probe CoreDNS replicas directly by their node/pod IPs (note: do not probe an app Service IP):
kubectl exec -n shop api-7c6d5b4f3-m9x2q -- \
  dig @10.40.1.14 -p 53 api.partner.example. +stats +time=3 +tries=1
# ;; Query time: 1 ms                        # CoreDNS-1 (node .14): instant

kubectl exec -n shop api-7c6d5b4f3-m9x2q -- \
  dig @10.40.1.11 -p 53 api.partner.example. +stats +time=3 +tries=1
# ;; Query time: 3002 ms                     # CoreDNS-2 (node .11): sick replica

# STAGE 3: Split upstream VPC resolver latency vs replica CPU/load saturation.
kubectl exec -n kube-system coredns-78d9b6c5f4-9m2wc -- \
  dig @169.254.169.253 api.partner.example. +stats +time=3 +tries=1
# ;; Query time: 1 ms                        # upstream VPC resolver is healthy

kubectl top pod -n kube-system coredns-78d9b6c5f4-9m2wc
# CPU near its limit while sibling replica sits at ~10% -> load imbalance
```

> Note on `dig` port syntax: Standard `dig` accepts `-p 53` (`dig @10.40.1.14 -p 53 ...`); book shorthand shows `@10.40.1.14:53`. Use `-p 53` (or omit port since 53 is default) with BIND `dig`.

### Root Cause, Incident Fix vs. Class Fix, and Verification
- **Root cause**: A canary job on node `.11` ran 120 pods re-resolving a 30 s-TTL partner record every 30 s; `kube-proxy` round-robin plus conntrack pinning concentrated that node's flows onto `CoreDNS-2`.
- **Incident fix**: Scale CoreDNS `2 -> 4` so load distributes across replicas (or restart the overloaded replica after confirming root cause).
- **Class fix**: Apply `ndots:2` / trailing dots and TTL discipline (Failure Mode 1) plus NodeLocal hit-rate `< 80%` alerting (Failure Mode 5).
- **Verification**: Re-run Stage 2 direct probes against all CoreDNS replicas; every replica returns `< 10 ms`, and p99 on the affected node normalizes.

### Methodological Takeaways
1. Halve the search space at every rung: NodeLocal vs. cluster DNS -> replica vs. replica -> upstream vs. replica load.
2. Host-networked CoreDNS pods can be probed directly by node IP—turning "DNS is slow" into "this replica on this node is CPU-saturated" in five commands.

---

## 2. Field Notes

1. **Single most useful one-liner**:
   ```bash
   kubectl exec -n <ns> <pod> -- dig @<kube-dns-cluster-ip> <name> +short
   ```
   Splits "my pod resolver config / NodeLocal is wrong" from "cluster DNS is broken" in one command.
2. **Intermittent DNS — capture before theorizing**:
   ```bash
   sudo tcpdump -ni any port 53 -w /tmp/dns.pcap
   ```
   Run for 5 minutes on the suspect node while intermittent failures occur. The pcap settles NodeLocal vs. `kube-proxy` vs. CoreDNS arguments in one artifact by showing whether queries left, whether replies returned, and to which IP.
3. **`dnsPolicy: None` fleet landmine audit**:
   Pods with `dnsPolicy: None` and hardcoded nameservers bypass both NodeLocal and cluster DNS (usually hitting cloud resolvers directly). Audit across the entire cluster:
   ```bash
   kubectl get pods -A -o json | jq -r '.items[] | select(.spec.dnsPolicy=="None") | "\(.metadata.namespace)/\(.metadata.name)"'
   ```

---

## 3. Appendix Consolidated Command Cheat Sheet (DNS, Network Eyes, Capacity)

### DNS (Appendix — Chapter 3)
```bash
# 1. Probe through NodeLocal DNSCache
dig @169.254.20.10 <name> +stats +time=2 +tries=1

# 2. Probe cluster DNS Service directly (bypasses NodeLocal)
dig @10.42.0.10 <name> +stats +time=2 +tries=1

# 3. Probe a specific CoreDNS replica directly (host networking)
dig @<coredns-node-ip> -p 53 <name> +stats +time=2 +tries=1

# 4. Expose ndots search-path multiplier (bare name vs trailing-dot FQDN)
dig +short <external>
dig +short <external>.

# 5. Scrape CoreDNS Prometheus metrics (:9153)
kubectl port-forward -n kube-system svc/coredns 9153:9153 && curl -s localhost:9153/metrics

# 6. Scrape NodeLocal DNSCache Prometheus metrics (:9253, inside NodeLocal pod)
curl -s localhost:9253/metrics
```

### Getting Eyes on the Network (Appendix — Distroless & Node Debug)
```bash
# Find which node hosts a pod
kubectl get pod -n <ns> <pod> -o jsonpath='{.spec.nodeName}'

# Start a node debug shell (busybox or netshoot)
kubectl debug node/<node> -it --image=registry.k8s.io/busybox:1.36
kubectl debug node/<node> -it --image=nicolaka/netshoot

# Enter a pod's network namespace from the node (for distroless pods lacking dig/tcpdump)
PID=$(crictl inspect <ctr-id> | jq -r .info.pid) && nsenter -t "$PID" -n sh

# Inspect pod routing & resolver config inside netns
ip route
cat /etc/resolv.conf

# Capture packets at pod eth0 inside netns
tcpdump -ni eth0 host <ip> -c 20

# Check kernel complaints (conntrack, netfilter, MTU)
dmesg -T | grep -iE 'conntrack|nf_|mtu' | tail -30
```

### Capacity (Appendix — Chapters 1, 3, 9, 10)
```bash
# Kernel conntrack table fill vs ceiling
sysctl net.netfilter.nf_conntrack_count net.netfilter.nf_conntrack_max

# DNS UDP/53 share of conntrack table
conntrack -L -p udp --dport 53 | wc -l

# CoreDNS CPU and memory load
kubectl top pods -n kube-system -l k8s-app=kube-dns
```

---

## 4. Symptom Index — DNS Entries

| Observed Symptom | Target Diagnosis |
| :--- | :--- |
| `nf_conntrack: table full, dropping packet` | Failure Mode 4 (DNS storm filling conntrack) + Chapter 1 conntrack exhaustion (`references/01-packet-anatomy-mtu-conntrack.md`) |
| `SERVFAIL` for in-cluster names | Failure Mode 3 (`loop` plugin) or broken `kubernetes` plugin API sync |
| CoreDNS logs show `NXDOMAIN` burst for names nobody asked for | Failure Mode 1 (`ndots:5` search-path explosion) |
| External lookups are slow, in-cluster lookups are fine | Failure Mode 1 (search-path cost: trailing dot or `ndots:2`) |

---

## 5. Chapter 3 Verification Checklist

- [ ] Recite the 5-hop lookup path: app -> NodeLocal (`169.254.20.10`) -> `kube-dns` Service (`10.42.0.10`) -> CoreDNS -> VPC resolver.
- [ ] Explain `ndots:5` and remediate 3 ways (trailing dot, `dnsConfig` `ndots`, Corefile upstream records) without fleet-wide disruption.
- [ ] Locate where UDP DNS drops physically occur (CoreDNS socket, conntrack, `kube-proxy`) and run the metrics + `tcpdump` flow to prove the drop point.
- [ ] Detect and fix a Corefile loop (`forward . <cluster-dns-ip>`) and recognize half-broken replica round-robin failures.
- [ ] Read `nf_conntrack: table full` in `dmesg`, attribute UDP/53 share via `conntrack -L`, and stop the DNS storm before resizing the table.
- [ ] Verify a NodeLocal DNSCache rollout end-to-end (DaemonSet pod count == node count, pod `/etc/resolv.conf`, `:9253/metrics` hit rate).
