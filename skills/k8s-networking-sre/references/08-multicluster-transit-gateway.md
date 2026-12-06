# Chapter 8: Multi-Cluster Networking & AWS Transit Gateways


## Multi-Cluster Topology, Service Discovery, Latency Math & Diagrams

Source: *Kubernetes Networking & Troubleshooting in Production* (Sam Blackwood, 2026), Chapter 8 (*Multi-Cluster Networking and Transit Gateways*, Figures 8.1 and 8.2).

---

## 1. Two-Region Production Topology (`prod-01` <-> `prod-02`)

| Cluster | Region | VPC CIDR | Pod CIDR | Service CIDR | CNI / Nodes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `prod-01` | `eu-west-2` | `10.40.0.0/16` | `10.41.0.0/16` | `10.42.0.0/16` | Calico VXLAN (MTU `8950`, UDP `4789`), 6× `m5.xlarge` (`10.40.1.10–15`) |
| `prod-02` | `us-east-1` | `10.44.0.0/16` | `10.45.0.0/16` | `10.46.0.0/16` | Calico VXLAN (MTU `8950`, UDP `4789`), 6× `m5.xlarge` (`10.44.1.10–15`) |

- **Inter-VPC hub**: AWS Transit Gateway (TGW), RTT ≈ `75 ms` (illustrative), jumbo MTU ceiling `8500` (smaller than `9000` node ENI MTU -> PMTUD required or large frames black-hole).
- **Three route classes per VPC route table**: (1) local VPC routes, (2) remote VPC CIDR via TGW (propagated), (3) remote pod CIDR via TGW (**static**, reviewed—the one forgotten after TGW attachment maintenance).
- **Non-overlapping CIDR rule**: Reserve all VPC, pod, Service, and future CIDRs in one reviewed document *before* building the second cluster. Overlapping pod CIDRs create un-debuggable black holes (nodes treat remote pod IPs as local).

---

## 2. Three East-West Patterns

1. **Transit Gateway (hub-and-spoke, recommended default)**: Scales past `O(n²)` peering mesh; per-VPC isolation; failure modes are route-table association/propagation/static-route gaps.
2. **VPC Peering**: Non-transitive (`A <-> B` and `B <-> C` does not connect `A <-> C`); suitable only for isolated two-VPC pairs.
3. **Global Accelerator + Per-Region Ingress (user traffic rule)**: Run identical ingress in both regions behind anycast GA. **Rule: users go to the nearest edge; data crosses regions only on purpose.**

---

## 3. Four Service-Discovery Options (Ranked by Coupling)

| Option | Mechanism | Data Path & Coupling Trade-Off |
| :--- | :--- | :--- |
| **A. Per-region ingress + Private DNS (Recommended — 95% of flows)** | Private Ingress hostname (`inventory.prod02.internal`) in Route53 private hosted zone -> `prod-02` ALB private IP over TGW. | Zero cross-cluster control-plane dependency; fails fast (`503`/GA failover); familiar Ch 4 ingress diagnostics. |
| **B. Split-horizon cluster DNS** | Distinct `clusterDomain` (`p01.cluster.local`/`p02.cluster.local`); CoreDNS forwards remote domain over TGW. | Adds `75 ms+` cold-lookup tax and couples `prod-01` resolution to `prod-02` CoreDNS health. |
| **C. Direct pod CIDR over TGW** | Static `10.45.0.0/16` via TGW; pods dial remote pod IPs directly. | Fewest hops, but pod IPs are unstable (reschedule) and a dead cluster black-holes silently instead of failing fast. |
| **D. Service-mesh multi-primary** | Istio across clusters with cross-cluster mTLS and ServiceEntries. | Imports Chapter 5's full control-plane operating surface; justified only when mesh is already staffed. |

---

## 4. Figure 8.1 — Two-Region Topology & Failure Seams

Reconstructed from `OEBPS/image/image-0-15.jpg` (Figure 8.1):

### Mermaid Representation

```mermaid
flowchart LR
    Users["users -> nearest edge"] -.-> LB1["Load-Balancer (prod-01)"]
    Users -.-> LB2["Load-Balancer (prod-02)"]

    subgraph R1["eu-west-2 — prod-01 (VPC 10.40.0.0/16)"]
        LB1
        N1["nodes (10.40.1.10-15)"]
    end

    TGW["Transit Gateway (RTT ~ 75 ms)"]

    subgraph R2["us-east-1 — prod-02 (VPC 10.44.0.0/16)"]
        LB2
        N2["nodes (10.44.1.10-15)"]
    end

    N1 -->|"underlay: VPC route (works)"| TGW --> N2
    N1 -.->|"pod CIDR route -> [AMBER] missing"| TGW
    N2 -.->|"[AMBER] MTU 8500 ceiling"| MTU["black hole if PMTUD blocked"]
```

### ASCII Representation

```text
                      users -> nearest edge (Global Accelerator)
                       /                                      \
  +--------------------+---------+                  +----------+--------------------+
  | eu-west-2 — prod-01          |   RTT ~ 75 ms    | us-east-1 — prod-02           |
  | VPC 10.40.0.0/16             |  +------------+  | VPC 10.44.0.0/16              |
  | [nodes] --- underlay route --+->|  Transit   |--+-> [nodes]                     |
  | [pods]  --- pod CIDR route --+->| [!]missing |--+-> [pods] --- [X] MTU 8500     |
  +------------------------------+  +------------+  +-------------------------------+
```

---

## 5. Figure 8.2 — Four Service-Discovery Options Ranked by Coupling

Reconstructed from `OEBPS/image/image-0-16.jpg` (Figure 8.2):

### Mermaid Representation

```mermaid
flowchart LR
    subgraph OptA["A: ingress + private DNS (recommended)"]
        PA1["pod in prod-01"] --> PZ["private zone"] --> ALB["prod-02 ALB"] --> SA2["service in prod-02"]
    end
    subgraph OptB["B: split-horizon DNS"]
        PB1["pod in prod-01"] --> CD1["CoreDNS"] -->|"75 ms per lookup"| RK["remote kube-dns"] --> SB2["service in prod-02"]
    end
    subgraph OptC["C: direct pod CIDR"]
        PC1["pod in prod-01"] -->|"pod-CIDR route"| SC2["service in prod-02 (unstable IPs)"]
    end
    subgraph OptD["D: mesh multi-primary"]
        PD1["pod in prod-01"] --> MC["mesh control plane"] --> SD2["service in prod-02"]
    end
```

### ASCII Representation

```text
A: ingress + private DNS (recommended)
[pod in prod-01] -> (private zone) -> [prod-02 ALB] -> [service in prod-02]

B: split-horizon DNS
[pod in prod-01] -> (CoreDNS) -- [75 ms per lookup] --> (remote kube-dns) -> [service in prod-02]

C: direct pod CIDR
[pod in prod-01] ------------ [pod-CIDR route] ---------> [service in prod-02] (unstable IPs)

D: mesh multi-primary
[pod in prod-01] =========== [mesh control plane] ======> [service in prod-02]
```

---

## 6. Cross-Region Latency & BDP Math

- **Chatty round trips**: `N` sequential RPCs = `N × 75 ms` cross-region vs `~1 ms` local (20 DB round trips = `1.5 s` vs `20 ms`).
- **Bandwidth-Delay Product (BDP)**: `BDP = Bandwidth × RTT`. For `1 Gbps` (`125 MB/s`) at `75 ms`: `125 MB/s × 0.075 s ≈ 9.375 MB` (`~9.4 MB`). Default `64 KB` TCP initial window cannot fill the pipe without multiple RTTs of slow-start.
- **DNS hot-path tax**: Cold misses in split-horizon DNS pay an ocean crossing per node (NodeLocal is per-node).
- **Architectural rules**: (1) Batch/coarsen calls (1 call of 100 items, not 100 calls), (2) cache/replicate locally, (3) keep user-facing latency paths in user's region, (4) require architecture review for any synchronous cross-region call.


---


## Failure Isolation, TGW Security/Ops, 3-Leg Diagnostic & Checklist

Source: *Kubernetes Networking & Troubleshooting in Production* (Sam Blackwood, 2026), Chapter 8, Chapter 9 (War Story 10), and Appendix (*Multi-cluster (Chapter 8)*).

---

## 1. Failure Isolation Properties

1. **Regional DNS independence**: Under private-zone ingress (Option A), a remote region outage only fails cross-region external names; local in-cluster DNS and NodeLocal cache remain 100% intact.
2. **Per-VPC TGW attachment isolation**: A detached/broken attachment black-holes only that VPC; peer VPCs stay connected.
3. **Fail fast, not silent timeout**: Regional ingress fails fast (`503` / Global Accelerator health failover); raw pod-CIDR routing silently black-holes a dead cluster.
4. **Global route-table blast radius**: Treat every TGW route-table edit as a change-controlled deployment (ticket + VPC association map + previous table exported to S3 for rollback + post-change synthetic probe).

---

## 2. East-West Security Controls

1. **Private attachments only**: Cross-region traffic rides cloud backbone—never route east-west through a public internet gateway.
2. **ENI Security Groups still enforce**: Explicitly allow only the peer region's required VPC CIDR / pod CIDR on specific ENIs (never a blanket TGW allow-all).
3. **Encryption is an explicit decision**: Inter-region backbone is not automatically IPsec-encrypted; decide and document encrypted TGW peering / IPsec overlay / site-to-site VPN (and throughput limits).
4. **Route table as security boundary**: Removing a remote pod-CIDR route blocks reachability independent of SGs—giving 3 independent gates (route table + ENI SG + ingress-only default).

---

## 3. Operating the Transit Gateway (Propagated vs. Static Routes)

- **Propagated routes**: VPC CIDRs auto-propagate so new subnets appear automatically.
- **Static routes**: Pod CIDRs (`10.45.0.0/16`) are maintained as **reviewed static routes**.
- **War Story 10 trap**: Routine TGW VPC attachment recreation auto-restores propagated VPC routes (`10.44.0.0/16`) while **silently wiping static pod-CIDR routes (`10.45.0.0/16`)**, even though `describe-transit-gateway-attachments` stays `available`.
- **Standing alerts (Chapter 10)**:
  - Per-VPC route-presence diff job every `5 m` asserting all reviewed remote CIDRs exist.
  - Tier-3 cross-region canary every `60 s` (node ping + pod probe + private DNS; page on `2` consecutive fails naming the exact leg).
  - TGW attachment state monitor.

---

## 4. Worked Diagnostic: "Node-to-Node Works, Pod-to-Pod Does Not" (Monday 08:30 / War Story 10)

```bash
# LEG 1: Private DNS resolves to prod-02 ALB private IP
kubectl exec -n shop <p1-pod> -- dig +short inventory.prod02.internal
# 10.44.2.17                                         # DNS OK

# LEG 2: Cross-region node-to-node ping succeeds (underlay VPC route works)
kubectl exec -n shop <p1-pod> -- ping -c 2 10.44.1.10
# 64 bytes from 10.44.1.10: icmp_seq=1 time=76.2 ms  # Underlay OK

# LEG 3: Cross-region pod-to-pod TCP times out (pod-CIDR route missing!)
kubectl exec -n shop <p1-pod> -- curl -sv --max-time 5 http://10.45.1.7:8080/health
# ... silence, timeout

# Confirm missing static pod-CIDR route in prod-01 VPC route table
aws ec2 describe-route-tables --route-table-ids <prod-01-vpc-rtb> \
  --query 'RouteTables[0].Routes[?DestinationCidrBlock==`10.44.0.0/16` || DestinationCidrBlock==`10.45.0.0/16`].{dst:DestinationCidrBlock,via:TransitGatewayId}'
# [ { "dst": "10.44.0.0/16", "via": "tgw-0a1b2c3d4e5f67890" } ]
# 10.45.0.0/16 is missing!
```

**Dual lesson**:
1. `Node ping UP + pod probe DOWN` localizes the missing static pod-CIDR route immediately.
2. Always confirm whether production app traffic uses the **ingress + private DNS** path (`10.44.2.17`) rather than raw pod IPs—sometimes the real fix is restoring the route **and** aligning the canary probe with the actual application data path.

---

## 5. Appendix Multi-Cluster Commands, Field Notes & Checklist

```bash
aws ec2 describe-transit-gateway-attachments --filters Name=state,Values=available
aws ec2 describe-route-tables --route-table-ids <rtb> --query 'RouteTables[0].Routes'
ping -c 3 <remote-node-ip>                                # underlay leg
curl -sv --max-time 5 http://<remote-pod-ip>:<port>/      # overlay / pod-CIDR leg
dig +short <peer-ingress-internal-name>                   # private-zone DNS leg
```

### Field Notes
- Reserve non-overlapping pod and Service CIDRs in one shared map before creating cluster #2.
- TGW MTU is `8500` vs node ENI `9000` (+ VXLAN overhead): "small requests succeed, large hang" cross-region -> run Chapter 1's MTU ladder on the cross-region path.
- Never hide a synchronous `75 ms` cross-region call inside user-facing checkout without latency math in the architecture ticket.

### Chapter 8 Verification Checklist
- [ ] Draw `prod-01 <-> prod-02` over TGW and name the 3 route classes (local, remote VPC CIDR, remote pod CIDR).
- [ ] Compare TGW, VPC peering, and Global Accelerator + per-region ingress.
- [ ] Rank all 4 service-discovery options (ingress+private DNS -> split-horizon DNS -> direct pod CIDR -> mesh multi-primary).
- [ ] Compute `N × RTT` and BDP (`bandwidth × RTT`) for cross-region traffic.
- [ ] State all 4 failure-isolation properties and change-control steps for TGW edits.
- [ ] Execute the 3-leg split (private DNS / node ping / pod probe) and route-table diff.
