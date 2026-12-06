# Ten Production War Stories, Five Failure Shapes, and Standing Controls

Source: *Kubernetes Networking & Troubleshooting in Production* (Sam Blackwood, 2026), Chapter 9 (*10 War Stories: Resolving Real-World Production Outages*, Figure 9.1).

---

## 1. Figure 9.1 — Ten War Stories Plotted Against Five Failure Shapes

Reconstructed from `OEBPS/image/image-0-17.jpg` (Figure 9.1):

| # | War Story | 1. Contract Moved | 2. Pool Filling | 3. State Out of Sync | 4. Manual Action | 5. Missing Signal | Primary Spoke Skill |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| 1 | Jumbo-frame handshake | ● | | | | | `references/01-packet-anatomy-mtu-conntrack.md` |
| 2 | Scale ran out of IPs | | ● | | | | `references/02-cni-calico-cilium-vpc-cni.md` |
| 3 | DNS storm, one missing dot | | | | | ● | `references/03-coredns-nodelocal-dns.md` |
| 4 | Conntrack table full | | ● | | | | `references/01-packet-anatomy-mtu-conntrack.md` + `references/03-coredns-nodelocal-dns.md` |
| 5 | Cert lost its permission | ● | | | ● | | `references/04-ingress-nginx-tls-gateway-api.md` |
| 6 | Rollout deleted endpoints | | | ● | ● | | `references/04-ingress-nginx-tls-gateway-api.md` |
| 7 | STRICT forgot batch fleet | | | | | ● | `references/05-service-mesh-envoy-ambient.md` |
| 8 | Partner's new IP range | ● | | | | | `references/06-network-policy-zero-trust.md` |
| 9 | Upgrade left one node behind | | ● | ● | | | `references/07-ebpf-packet-tracing.md` |
| 10 | The route that was not there | ● | | ● | | ● | `references/08-multicluster-transit-gateway.md` |

### Mermaid Representation

```mermaid
flowchart LR
    S1["Shape 1: Contract moved"] --- W1["1: Jumbo-frame MTU"]
    S1 --- W5["5: Cert IAM role"]
    S1 --- W8["8: Partner IP range"]
    S1 --- W10["10: Missing TGW route"]

    S2["Shape 2: Pool filling"] --- W2["2: VPC CNI IP pool"]
    S2 --- W4["4: Conntrack table full"]
    S2 --- W9["9: BPF map/node drift"]

    S3["Shape 3: State out of sync"] --- W6["6: Probe vs app path"]
    S3 --- W9
    S3 --- W10

    S4["Shape 4: Manual action"] --- W5
    S4 --- W6

    S5["Shape 5: Missing signal"] --- W3["3: ndots:5 DNS storm"]
    S5 --- W7["7: Unmeshed batch fleet"]
    S5 --- W10
```

### ASCII Matrix

```text
Story                               | 1:Contract | 2:Pool | 3:Sync | 4:Manual | 5:Signal
------------------------------------+------------+--------+--------+----------+---------
1  Jumbo-frame handshake            |     *      |        |        |          |
2  Scale ran out of IPs             |            |   *    |        |          |
3  DNS storm, one missing dot       |            |        |        |          |    *
4  Conntrack table full             |            |   *    |        |          |
5  Cert lost its permission         |     *      |        |        |    *     |
6  Rollout deleted endpoints        |            |        |   *    |    *     |
7  STRICT forgot the batch fleet    |            |        |        |          |    *
8  Partner's new IP range           |     *      |        |        |          |
9  Upgrade left one node behind     |            |   *    |   *    |          |
10 The route that was not there     |     *      |        |   *    |          |    *
```

---

## 2. Compressed Postmortem Catalog (Stories 1–10)

### Story 1: The Jumbo-Frame Handshake That Never Finished (`references/01-packet-anatomy-mtu-conntrack.md`)
- **Symptom**: 2 a.m. checkout 500s to payment partner; pods/CPU healthy, in-cluster ping clean; `curl -v` finishes TLS handshake then hangs until timeout.
- **False lead**: Blamed partner because office test client (90 ms path, no jumbo frames) worked.
- **Root cause**: Node ENIs raised to MTU 9000 (Calico 8950); partner edge runs MTU 1500 and sends ICMP Type 3 Fragmentation Needed, dropped by node SG (outbound ICMP allowed, inbound Type 3 blocked) -> blind PMTUD black hole.
- **Fix & Lesson**: Allow inbound ICMP Type 3 on node SGs/subnet ACLs, cap egress MTU or roll back jumbo frames. "Works from my laptop" never tests the pod datapath.

### Story 2: The Scale Event That Ran Out of Addresses (`references/02-cni-calico-cilium-vpc-cni.md`)
- **Symptom**: `legacy-01` (VPC CNI) scales `billing` `3 -> 12` replicas; 9 pods stuck `ContainerCreating` with `no IP addresses available in pod range`.
- **False lead**: Adding a node (ENIs had 40+ free slots, but the subnet `/28` pod range was exhausted across nodes).
- **Root cause**: Pod range `/28` (14 usable IPs) was 14/14 full: 9 system pods + 3 billing pods + 2 wedged `Terminating` pods holding addresses.
- **Fix & Lesson**: Un-wedge terminating pods (finalizers -> forced delete as last resort), add capacity, alert on free pod-IP headroom `< 15%`.

### Story 3: The DNS Query Storm That Was One Missing Dot (`references/03-coredns-nodelocal-dns.md`)
- **Symptom**: New SaaS dependency launches in `shop`; CoreDNS p99 and partner API p99 climb, random pods log `server misbehaving`, cluster DNS QPS rises 4× for one domain.
- **False lead**: Scaling CoreDNS `2 -> 4` replicas masked the storm for 30 minutes before load rebuilt.
- **Root cause**: `api.saas.example` (2 dots) under `ndots:5` + 30 s partner TTL triggered 4× lookups (`grep -c 'saas.example'` / app requests = `4.0`, 3 of 4 being `NXDOMAIN`s).
- **Fix & Lesson**: Add trailing dot in app config + `ndots:2` in `shop` `dnsConfig`; scale CoreDNS back to 2; add pre-release SaaS dot-count review gate.

### Story 4: The Table Full That Dropped Everything (`references/01-packet-anatomy-mtu-conntrack.md` + `references/03-coredns-nodelocal-dns.md`)
- **Symptom**: Random multi-protocol flakiness (intermittent DNS, 502s, job timeouts, metrics gaps).
- **False lead**: Cordoning/draining one node—flakiness followed workloads to destination nodes.
- **Root cause**: `dmesg` on busiest ingress node showed `nf_conntrack: table full, dropping packet` (262k ceiling filled by 429-looping canary retries without jitter + DNS churn).
- **Fix & Lesson**: Stop retry storm first, raise `nf_conntrack_max` with headroom, alert at 80% per node, migrate busy nodes to eBPF conntrack (`references/07-ebpf-packet-tracing.md`).

### Story 5: The Certificate That Rotated Into a Permission It No Longer Had (`references/04-ingress-nginx-tls-gateway-api.md`)
- **Symptom**: Browser TLS warnings on `api.ourshop.example`; `openssl s_client` shows cert expired 41 days past `notAfter`.
- **False lead**: Manually pasting a reissued cert into the TLS Secret (masked broken automation and created future expiry debt).
- **Root cause**: Routine IAM role rotation dropped Route53 change-record permission for a newer API zone; ACME DNS-01 TXT renewals failed silently for two weeks.
- **Fix & Lesson**: Restore scoped zone permission, wire `notAfter < 14d` and cert-manager order-failure alerts, run daily/quarterly `openssl s_client` sweeps, require tickets for manual Secret certs.

### Story 6: The Rollout That Deleted Its Own Endpoints (`references/04-ingress-nginx-tls-gateway-api.md`)
- **Symptom**: 502 storm on `api.ourshop.example/checkout` immediately after deploy; pods show healthy liveness, ALB healthy.
- **False lead**: Rollback failed because an on-call engineer manually scaled the old ReplicaSet to zero to "free capacity."
- **Root cause**: App renamed `/healthz` to `/health`; readiness failed while liveness passed -> zero ready endpoints -> empty upstream 502.
- **Fix & Lesson**: Align probe path, restore old RS, verify `kubectl get endpoints` non-empty, enforce PDB `minAvailable` + zero-endpoint alert (`> 60 s`).

### Story 7: The STRICT Rollout That Forgot the Batch Fleet (`references/05-service-mesh-envoy-ambient.md`)
- **Symptom**: 40 minutes after `PeerAuthentication: STRICT` rollout completes green in service namespaces, deliberately unmeshed `billing-batch` cron jobs fail all calls.
- **False lead**: Checked `AuthorizationPolicy` edits and cert rotation first.
- **Root cause**: Unmeshed batch pods presented no SPIFFE identity to `STRICT` namespaces (Chapter 5 Class B refusal).
- **Fix & Lesson**: Scoped documented exception for batch namespace, mandatory `PERMISSIVE` soak, mandatory caller-inventory diff (`istioctl proxy-status` vs. service access logs) before `STRICT`.

### Story 8: The Partner's New IP That Our Policy Remembered as Old (`references/06-network-policy-zero-trust.md`)
- **Symptom**: ~2% intermittent checkout 500s to payment partner with no time/pod/region pattern.
- **False lead**: Chased partner status page, our ingress, and partner LB for a full day before capturing packets.
- **Root cause**: Partner added two new `/24` ranges 6 weeks earlier; `payments` egress `NetworkPolicy` `ipBlock` lacked the new CIDRs (`tcpdump` showed unanswered SYNs).
- **Fix & Lesson**: Update `ipBlock` from written partner announcement, verify via pinned test Service, date-stamp `ipBlock` comments, run contract-assertion jobs.

### Story 9: The Upgrade That Left One Node Behind (`references/07-ebpf-packet-tracing.md`)
- **Symptom**: Post-Cilium-upgrade, `shop` p99 spikes under load to one pod on `ip-10-50-1-21`; node Ready, Cilium Running.
- **False lead**: Restarted pod and drained node—issue moved/persisted until node datapath state was checked.
- **Root cause**: Minor kernel-version drift on node 21 caused a BPF policy-map update failure (`-22`), leaving one allow rule missing in compiled map state.
- **Fix & Lesson**: Align node-pool kernel version, restart Cilium to rebuild map from etcd, mandate post-upgrade per-node `cilium status` + policy-map diff against etcd.

### Story 10: The Route That Was Not There (`references/08-multicluster-transit-gateway.md`)
- **Symptom**: `prod-01 -> prod-02` inventory calls time out; DNS resolves and cross-region node ping works, but pod-to-pod fails.
- **False lead**: Investigated VXLAN/MTU overlay first.
- **Root cause**: Routine TGW VPC attachment recreation reset static pod-CIDR route (`10.45.0.0/16` via TGW) while propagated VPC CIDR route auto-restored.
- **Fix & Lesson**: Re-add static pod-CIDR routes in both VPCs, deploy 5-minute route-presence diff job + cross-region 3-leg synthetic canary; treat TGW attachment recreation as a route-table event.

---

## 3. Five Recurring Failure Shapes & Mechanical Standing Controls

1. **Shape 1 — Contract moved without us** (Stories 1, 5, 8, 10):
   - Controls: Scheduled partner IP-range vs `ipBlock` check; `notAfter < 14d` + `openssl s_client` sweep; 5-minute VPC route-presence diff against reviewed CIDR map; scheduled egress path-MTU `ping -M do -s` canary.
2. **Shape 2 — Shared resource pool filling** (Stories 2, 4, 9):
   - Controls: Free pod-IP headroom `< 15%` (VPC CNI); `nf_conntrack_count / nf_conntrack_max >= 80%` per node; Cilium BPF CT map fill `>= 80%`.
3. **Shape 3 — Compiled artifact out of sync with intent** (Stories 6, 9, 10):
   - Controls: Post-upgrade `cilium status` + policy-map diff vs etcd; post-ingress `nginx -t` + reload-log gate; post-TGW dual-region synthetic probe verification.
4. **Shape 4 — "Helpful" manual incident action** (Stories 5, 6):
   - Controls: PDBs (`minAvailable`) on customer-facing workloads; mandatory ticket + expiry date for any manual TLS Secret cert; lead approval for manual scaling during incidents.
5. **Shape 5 — Missing observation signal** (Stories 3, 7, 10):
   - Controls: CoreDNS per-domain top-N query-multiplier panel; pre-`STRICT` mesh caller-inventory diff; cross-region 3-leg canary; per-node datapath-alive canary making `Ready` mean "datapath alive."
