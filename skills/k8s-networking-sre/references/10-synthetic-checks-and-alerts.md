# Automated Synthetic Health Checks, Standing Alert Thresholds, and 90-Day Plan

Source: *Kubernetes Networking & Troubleshooting in Production* (Sam Blackwood, 2026), Chapter 10 (*Part 2: Automated health checks*, Figure 10.2).

---

## 1. Figure 10.2 — Three Synthetic Tiers and the Alerting Funnel

Reconstructed from `OEBPS/image/image-0-19.jpg` (Figure 10.2):

### Mermaid Representation

```mermaid
flowchart BT
    T1["Tier 1: per-node canary (every 30 s) — DaemonSet on every worker node"]
    T2["Tier 2: cluster-edge synthetics — zero-endpoint watch | ingress synthetic | cert sweep (notAfter > now+14d)"]
    T3["Tier 3: cross-region canary (every 60 s) — two-region mini topology probe hub"]
    Funnel["Alerting funnel (thresholds + consecutive-failure windows)"]
    Page["THE PAGE — before the user (names the exact failing leg)"]

    T1 --> T2
    T2 --> T3
    T1 --> Funnel
    T2 --> Funnel
    T3 --> Funnel
    Funnel --> Page
```

### ASCII Representation

```text
                       [BELL] the page — before the user
                                       ^
                                       |
                              \  alerting funnel  /
                               \_________________/
                                 ^      ^      ^
                                 |      |      |
        +------------------------+------+------+------------------------+
        | Tier 3: cross-region canary (every 60 s)                      |
        |   [Region A] <--- probe hub (two-region mini topology) ---> [Region B]
        +---------------------------------------------------------------+
                                       ^
        +---------------------------------------------------------------+
        | Tier 2: cluster-edge synthetics                               |
        |   zero-endpoint watch | ingress synthetic | cert sweep (>14d) |
        +---------------------------------------------------------------+
                                       ^
        +---------------------------------------------------------------+
        | Tier 1: per-node canary (every 30 s)                          |
        |   [Node 1] [Node 2] [Node 3] [Node 4] [Node 5] [Node 6]       |
        +---------------------------------------------------------------+
```

---

## 2. Three Synthetic Canary Tiers

### Tier 1: Per-Node Canary (DaemonSet, `nicolaka/netshoot`, every 30 s)
One small pod per node emitting metrics (or failing liveness). Catches stale node datapaths (Story 9), node CNI/IPAM issues (Story 2), per-node DNS failures (Ch 3), and egress MTU black holes (Story 1)—naming the exact node in the alert:

```bash
# 1. In-cluster DNS, both layers, with strict timing budgets
dig @169.254.20.10 kubernetes.default.svc.cluster.local +time=2 +tries=1     # budget: < 50 ms
dig @10.42.0.10 kubernetes.default.svc.cluster.local +time=2 +tries=1        # budget: < 150 ms

# 2. Cross-node Service path (forces overlay traversal to a peer node)
curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://<canary-svc-on-another-node>   # expect 200

# 3. Egress + path MTU to the internet
curl -s -o /dev/null -w '%{http_code}' --max-time 5 https://cloudflare.com   # expect 200
ping -M do -s 1422 -c 1 <check-host-ip>                                      # 1450-byte frame passes
```

### Tier 2: Cluster-Edge Synthetics
1. **Zero-endpoint watch**: Fails if any Service has an empty `EndpointSlice` set for `> 60 s` (Story 6 guardrail).
2. **Ingress synthetic**: `curl -s -o /dev/null -w '%{http_code} %{time_total}'` per public route every 30 s from outside the cluster, asserting `200/301/302` within timing budget. Only check observing ALB + NodePort + controller + backend end-to-end (catches Ch 4 failed reload).
3. **DNS external multiplier**: `dig +stats` for top critical external/SaaS dependencies asserting single-query resolution under budget (Story 3 alarm).
4. **Certificate sweep**: Daily `openssl s_client` per public hostname asserting `notAfter > now + 14d` and full certificate chain (Story 5 alarm—cheapest alert in the book).

### Tier 3: Cross-Region Canaries (every 60 s, Chapter 8)
From a canary pod in each region, test 3 distinct legs:
1. Node-IP ping to peer region's node (**underlay**).
2. Pod-IP probe to peer region's canary Service (**overlay / static pod-CIDR route**).
3. Private-DNS resolution of peer's internal ingress hostname (**private zone**).

Page on 2 consecutive failures naming the leg (`node ping UP + pod probe DOWN` = missing static pod-CIDR route, Story 10).

---

## 3. Four Probe Design Rules

1. **Single path per probe, never diverging**: Liveness checks "is the process alive," never "can I do my job." Readiness and app health paths must be reviewed in the same PR so `/healthz` vs `/health` drift (Story 6) cannot happen.
2. **Exclude health probes from mesh data path**: Use standard readiness/health port exclusions so a mesh outage degrades mesh traffic, not Kubernetes pod health reporting (Chapter 5).
3. **Budgets are the metric**: Every synthetic asserts a strict latency budget (`< 50 ms`, `< 150 ms`, `--max-time 5`), not merely "did it eventually answer."
4. **Canaries obey NetworkPolicies**: If a default-deny seal drops canary traffic, distinguish "canary failing on node X" from "canary failing cluster-wide."

---

## 4. Standing Alert Thresholds (All 14 Rules)

Every threshold requires a documented response action; a threshold without a response is decoration.

| # | Metric / Signal | Alert Threshold | Window | Guards Against (Chapter / Story) | Target Spoke Skill |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `nf_conntrack_count / nf_conntrack_max` | `>= 80%` per node | `15 m` | Kernel conntrack exhaustion (Ch 1, Ch 3, Story 4) | `references/01-packet-anatomy-mtu-conntrack.md` / `references/03-coredns-nodelocal-dns.md` |
| 2 | Cilium BPF CT map fill | `>= 80%` of configured size | `15 m` | BPF conntrack saturation (Ch 7, Story 9) | `references/07-ebpf-packet-tracing.md` |
| 3 | NodeLocal DNSCache hit rate | `< 80%` per node | `10 m` | Amplified/uncached DNS flood (Ch 3) | `references/03-coredns-nodelocal-dns.md` |
| 4 | CoreDNS p99 request duration | `> 150 ms` | `5 m` | CoreDNS CPU/socket saturation or slow upstream (Ch 3) | `references/03-coredns-nodelocal-dns.md` |
| 5 | Service ready endpoints | `0` endpoints | `> 60 s` | Empty upstream 502s / broken readiness (Ch 4, Story 6) | `references/04-ingress-nginx-tls-gateway-api.md` |
| 6 | Ingress 5xx rate | `> 1%` overall (`5 m`) or `100%` on 1 route (`2 m`) | `5 m / 2 m` | Edge 502/504 degradation (Ch 4) | `references/04-ingress-nginx-tls-gateway-api.md` |
| 7 | `ingress-nginx` controller compile/reload | Any `nginx -t` failure or reload error | `last 5 m` | "Nothing changed" stale `nginx.conf` (Ch 4) | `references/04-ingress-nginx-tls-gateway-api.md` |
| 8 | TLS certificate expiry / renewal | `notAfter < 14 days` or cert-manager order failure | Continuous / daily | Silent ACME expiry (Ch 4, Story 5) | `references/04-ingress-nginx-tls-gateway-api.md` |
| 9 | Free pod IPs per node (VPC CNI) | `< 15%` headroom | Continuous | Pod range / ENI IP exhaustion (Ch 2, Story 2) | `references/02-cni-calico-cilium-vpc-cni.md` |
| 10 | Cross-region synthetic canary | `2` consecutive failures on any leg | `2 m` | Underlay/overlay/private-DNS break (Ch 8, Story 10) | `references/08-multicluster-transit-gateway.md` |
| 11 | VPC route-presence diff | Any missing reviewed remote CIDR | Every `5 m` | Dropped static pod-CIDR route after TGW change (Ch 8, Story 10) | `references/08-multicluster-transit-gateway.md` |
| 12 | Cilium datapath state | `!= initialized` on any node or BPF load error | `last 5 m` | Quiet/drifted node post-upgrade (Ch 2, Ch 7, Story 9) | `references/02-cni-calico-cilium-vpc-cni.md` / `references/07-ebpf-packet-tracing.md` |
| 13 | `istioctl proxy-status` | Any proxy or `ztunnel` `NOT SYNCED` | `5 m` | Desynced xDS data plane (Ch 5) | `references/05-service-mesh-envoy-ambient.md` |
| 14 | Tier-1 per-node canary | Any leg failing `3` consecutive cycles | `90 s` | Per-node datapath, DNS, or egress MTU fault (Tier 1) | `references/00-triage-runbook-and-symptom-index.md` |

---

## 5. First-90-Days Adoption Plan & Anti-Sequence

- **Days 1–14 (Highest value)**: Deploy Tier-1 per-node `netshoot` canary DaemonSet + zero-endpoint watch. Catches node-datapath flakiness and empty-upstream 502 storms immediately.
- **Days 15–45 (Edge & external contracts)**: Deploy ingress synthetic per public route, daily certificate sweep, external DNS multiplier check for top 5 external dependencies, and (if multi-cluster) VPC route-presence diff.
- **Days 46–90 (Full thresholds & drills)**: Wire remaining standing thresholds with documented responses and run the first quarterly live rehearsal; fix discovered gaps via runbook PR the same week.
- **Anti-sequence (DO NOT DO)**: Do not build Tier-3 cross-region checks for a single-region estate; do not build dashboards before pagers exist; do not author an exhaustive runbook before the Days 1–14 checks have fired at least once.
