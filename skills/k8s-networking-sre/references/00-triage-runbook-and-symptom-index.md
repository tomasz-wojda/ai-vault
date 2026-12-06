# Symptom Index, Consolidated Triage Runbook, and Incident Procedure

Source: *Kubernetes Networking & Troubleshooting in Production* (Sam Blackwood, 2026), Symptom Index (`xhtml-0-17`) and Chapter 10 (*The SRE Network Runbook and Automated Health Checks* — Parts 1 & 3, Figure 10.1).

---

## 1. Complete 28-Row Symptom Index -> Spoke Skill Router

| # | Observed 3 a.m. Symptom | Book Chapter & Failure | Target Skill |
| :--- | :--- | :--- | :--- |
| 1 | Small requests succeed, large ones hang — handshake completes, body never arrives | Ch 1 — MTU black hole (run diagnostic ladder) | `references/01-packet-anatomy-mtu-conntrack.md` |
| 2 | `nf_conntrack: table full, dropping packet` | Ch 1 — conntrack exhaustion & Ch 3 — DNS storm filling it | `references/01-packet-anatomy-mtu-conntrack.md` + `references/03-coredns-nodelocal-dns.md` |
| 3 | Pod-to-pod works, pod-to-Service times out | Ch 1 — Service with zero ready endpoints (black hole, not error) | `references/01-packet-anatomy-mtu-conntrack.md` |
| 4 | Pod calling its own Service misbehaves intermittently by scheduling | Ch 1 — hairpin traffic | `references/01-packet-anatomy-mtu-conntrack.md` |
| 5 | Partner says "you're coming from a different IP than last time" | Ch 1 — egress masquerade (SNAT to node IP) | `references/01-packet-anatomy-mtu-conntrack.md` |
| 6 | Cross-node traffic died between exactly two nodes; everything else is fine | Ch 2 — silent pair: UDP 4789 dropped by underlay rule | `references/02-cni-calico-cilium-vpc-cni.md` |
| 7 | `ContainerCreating` with no IP addresses available in pod range | Ch 2 — Failure mode 1: IP exhaustion (VPC CNI) | `references/02-cni-calico-cilium-vpc-cni.md` |
| 8 | `SERVFAIL` for in-cluster names | Ch 3 — `loop` plugin or broken `kubernetes` plugin API sync | `references/03-coredns-nodelocal-dns.md` |
| 9 | CoreDNS logs show `NXDOMAIN` burst for names nobody asked for | Ch 3 — `ndots:5` search-path explosion | `references/03-coredns-nodelocal-dns.md` |
| 10 | External lookups are slow, in-cluster lookups are fine | Ch 3 — search-path cost: trailing dot or `ndots:2` | `references/03-coredns-nodelocal-dns.md` |
| 11 | `502 Bad Gateway` from ingress | Ch 4 — upstream unready or prefix over-match | `references/04-ingress-nginx-tls-gateway-api.md` |
| 12 | `504 Gateway Timeout` behind ingress | Ch 4 — slow backend exceeding `proxy-read-timeout` | `references/04-ingress-nginx-tls-gateway-api.md` |
| 13 | Route suddenly serves an expired or wrong certificate | Ch 4 — certificate lifecycle / rotation / overlap window | `references/04-ingress-nginx-tls-gateway-api.md` |
| 14 | Requests for `/apifoo` hit `/api` backend | Ch 4 — NGINX `Prefix` semantics | `references/04-ingress-nginx-tls-gateway-api.md` |
| 15 | Two Ingress objects claim the same host+path and one "won" | Ch 4 — conflicting identical host+path | `references/04-ingress-nginx-tls-gateway-api.md` |
| 16 | Plaintext requests rejected from a newly added workload | Ch 5 — `STRICT` `PeerAuthentication` refusing no-identity traffic | `references/05-service-mesh-envoy-ambient.md` |
| 17 | `503` with `RBAC: access denied` between meshed services | Ch 5 — mTLS identity refusal, not RBAC list | `references/05-service-mesh-envoy-ambient.md` |
| 18 | Proxy shows `NOT SYNCED` in `istioctl proxy-status` | Ch 5 — desynced data plane | `references/05-service-mesh-envoy-ambient.md` |
| 19 | Ambient mesh: L4 works, L7 missing for one workload | Ch 5 — missing waypoint proxy | `references/05-service-mesh-envoy-ambient.md` |
| 20 | Namespace refuses egress you never explicitly blocked | Ch 6 — default-deny policy sealing namespace | `references/06-network-policy-zero-trust.md` |
| 21 | Egress is allowed, drop looks like a timeout at source | Ch 6 — egress gate PASS, destination ingress gate DENIED | `references/06-network-policy-zero-trust.md` |
| 22 | `cilium monitor` shows "no policy allowed" on a live flow | Ch 6 — missing allow rule read directly from drop verdict | `references/06-network-policy-zero-trust.md` |
| 23 | Talking to a partner SaaS by IP and partner IPs changed | Ch 6 — stale `ipBlock` (or Cilium `toFQDNs`) | `references/06-network-policy-zero-trust.md` |
| 24 | Drops counted at the NIC driver before the kernel | Ch 7 — XDP (ingress path only, pre-skb) | `references/07-ebpf-packet-tracing.md` |
| 25 | Node-to-node ping works, cross-cluster pod-to-pod fails | Ch 8 — missing static pod-CIDR route | `references/08-multicluster-transit-gateway.md` |
| 26 | East-west cross-cluster traffic black-holes above a payload size | Ch 8 — Transit Gateway MTU 8500 ceiling | `references/08-multicluster-transit-gateway.md` |
| 27 | 2 a.m. page with no clue which layer is at fault | Ch 10 — 10-minute triage tree: capture before theorizing | `references/00-triage-runbook-and-symptom-index.md` |
| 28 | "Should this alert page, or only notify?" | Ch 10 — standing alert thresholds & 3 synthetic tiers | `references/00-triage-runbook-and-symptom-index.md` |

---

## 2. Figure 10.1 — The 0–10 Minute Triage Tree

Reconstructed from `OEBPS/image/image-0-18.jpg` (Figure 10.1):

### Mermaid Representation

```mermaid
flowchart TD
    Page["THE PAGE (symptom, verbatim)"]
    Page --> F1{"everything / random"}
    Page --> F2{"one service / namespace"}
    Page --> F3{"cross-node / cross-region"}
    Page --> F4{"external dependency only"}
    Page --> F5{"TLS / edge only"}

    F1 --> R1["shared resource (conntrack, DNS, CNI-node, global policy)"]
    F2 --> R2["endpoints -> policy -> app (pod-IP probe first)"]
    F3 --> R3["underlay (SG/ACL 4789, route tables)"]
    F4 --> R4["egress contract (DNS multiplier, ipBlock, path MTU)"]
    F5 --> R5["certificate -> SNI -> controller"]

    R1 --> Cap["[AMBER] CAPTURE before you theorize (artifact set, while live)"]
    R2 --> Cap
    R3 --> Cap
    R4 --> Cap
    R5 --> Cap
```

### ASCII Representation

```text
                                 THE PAGE (symptom, verbatim)
                                              |
      +------------------+--------------------+--------------------+------------------+
      v                  v                    v                    v                  v
[everything /     [one service /      [cross-node /       [external dep       [TLS / edge
 random]           namespace]          cross-region]       only]               only]
      |                  |                    |                    |                  |
      v                  v                    v                    v                  v
shared resource   endpoints ->        underlay            egress contract     certificate ->
(conntrack, DNS,  policy -> app       (SG/ACL 4789,       (DNS multiplier,    SNI ->
CNI-node,         (pod-IP probe       route tables)       ipBlock, path MTU)  controller
global policy)     first)
      |                  |                    |                    |                  |
      +------------------+--------------------+--------------------+------------------+
                                              |
                                              v
                       [!] CAPTURE before you theorize (artifact set, while live)   (0-10 min)
```

---

## 3. Consolidated Triage Runbook: Six Symptom Families (First Five Commands Each)

Layer stack ordering (bottom to top): kernel shared resources (`conntrack`, BPF maps) -> cloud SG/ACL -> `NetworkPolicy` -> service mesh -> ingress/edge.

### Family 1: "Everything is failing, or failing randomly"
Suspects in order: **conntrack (kernel or BPF) -> DNS -> CNI on a node -> global policy**.
Random, multi-protocol, multi-namespace = treat as conntrack or DNS until proven otherwise (War Story 4).

```bash
dmesg -T | grep -iE 'conntrack|nf_' | tail                                          # kernel table full?
sysctl net.netfilter.nf_conntrack_count net.netfilter.nf_conntrack_max              # fill vs ceiling
kubectl exec -n <ns> <pod> -- dig @169.254.20.10 kubernetes.default.svc.cluster.local +time=2 +tries=1
kubectl get nodes -o wide                                                            # one node bad or all?
kubectl get networkpolicy -A --no-headers | wc -l                                    # recent policy change?
kubectl get events -A --field-selector reason=FailedCreatePodSandBox | tail          # CNI-level failure?
```
Route to: `references/01-packet-anatomy-mtu-conntrack.md`, `references/03-coredns-nodelocal-dns.md`, `references/02-cni-calico-cilium-vpc-cni.md`, or `references/06-network-policy-zero-trust.md`.

### Family 2: "One service (or one namespace) is failing"
Local fault: **endpoints first -> policy -> app**.

```bash
kubectl get endpoints -n <ns> <svc>                                                  # zero -> empty upstream (Ch 4/6)
kubectl get pods -n <ns> -o wide                                                     # readiness & node placement
kubectl exec -n <src-ns> <src-pod> -- curl -sv --max-time 5 http://<dst-pod-ip>:<port>/   # KEYSTONE pod-IP probe
kubectl get networkpolicy -n <ns> -o yaml                                            # both-sides arithmetic (Ch 6)
kubectl describe pod -n <ns> <pod> | grep -A6 'Readiness probe'                      # probe path vs app (Story 6)
```
**Keystone pod-IP probe interpretation**: removes DNS, `kube-proxy`, and ingress/edge in one command:
- `200`/HTTP answer -> pod & policy work; fault is DNS, `kube-proxy`/Service endpoints, or ingress.
- `Connection refused` -> packet reached node/pod netns; container port not listening or app crashed.
- `Timeout` -> silent drop (`NetworkPolicy` egress/ingress gate, SG, or underlay route).

### Family 3: "Only cross-node (or cross-cluster) traffic fails"
Underlay/overlay fault (`references/01-packet-anatomy-mtu-conntrack.md`, `references/02-cni-calico-cilium-vpc-cni.md`, `references/08-multicluster-transit-gateway.md`):

```bash
kubectl get pod -n <ns> <pod> -o wide                                                # identify both nodes
# On source node:
sudo tcpdump -ni eth0 udp port 4789 and host <dst-node-ip> -c 5                      # VXLAN sends visible?
aws ec2 describe-network-acls --filters Name=association.subnet-id,Values=<subnet>   # UDP 4789 allowed?
aws ec2 describe-route-tables --route-table-ids <rtb> --query 'RouteTables[0].Routes'# pod-CIDR route present?
ip route show vrf cali+                                                              # node overlay routing truth
```

### Family 4: "Only calls to an external dependency fail"
Egress contract (`references/03-coredns-nodelocal-dns.md`, `references/06-network-policy-zero-trust.md`, `references/01-packet-anatomy-mtu-conntrack.md`):

```bash
kubectl exec -n <ns> <pod> -- dig +stats <partner-domain>                            # ndots multiplier (Ch 3)
kubectl get networkpolicy -n <ns> -o yaml | grep -A8 ipBlock                         # CIDRs vs partner announcement
kubectl exec -n <ns> <pod> -- ping -M do -s 1422 -c 2 <partner-ip>                   # path MTU 1450B frame (Ch 1)
# On node:
sudo tcpdump -ni eth0 host <partner-ip> -c 10                                        # retransmit loop?
```

### Family 5: "Only TLS / edge traffic fails"
Certificate -> SNI -> Ingress controller (`references/04-ingress-nginx-tls-gateway-api.md`):

```bash
openssl s_client -connect <host>:443 -servername <host> </dev/null 2>/dev/null | openssl x509 -noout -dates
kubectl exec -n ingress-nginx <ctrl-pod> -- nginx -T 2>/dev/null | grep -A2 ssl_certificate
kubectl logs -n ingress-nginx deploy/ingress-nginx-controller --tail=100 | grep -iE 'error|reload'
kubectl get certificate -A                                                           # cert-manager state (Story 5)
```

### Family 6: "The mesh is suspected"
`references/05-service-mesh-envoy-ambient.md` ladder top-to-bottom:
`istioctl proxy-status` -> `istiod` health -> workload cert expiration -> data-plane access log peer principal -> `PeerAuthentication` / `AuthorizationPolicy` scope -> node clock skew (NTP).
If all proxies are `SYNCED` and certs are valid, run the **keystone pod-IP probe** to rule the mesh out quickly.

---

## 4. Incident Procedure (Chapter 10, Part 3)

1. **Triage (`0–10 min`)**: Declare the symptom family, run its five commands, place the fault on a layer, and state the placement aloud in the incident channel. In a two-person response, Person 2 immediately runs the live capture list rather than pursuing a parallel theory.
2. **Capture before you theorize (`10–20 min`)** — collect while the fault is live:
   - `tcpdump` at pod netns and node interface (5 minutes, both ends)
   - `dmesg -T | tail -100`
   - `cilium monitor -l drop` (or iptables counters) if CNI/policy is in scope
   - `istioctl proxy-status` if service mesh is in scope
   - Cloud route tables & route diff if cross-region
   - `kubectl get events -A --sort-by=.lastTimestamp | tail -50`
3. **Mitigate before root-causing (`20–60 min`)** — ordered by blast radius (require explicit confirmation, log timestamp + rationale):
   - **Roll back** the last change (suspect until proven innocent — Stories 9 & 10)
   - **Scale** (controller, CoreDNS, nodes)
   - **Flip state** (`PERMISSIVE` before `STRICT`, last-good config, re-add static route, re-point canary)
   - **Isolate** (cordon node, remove namespace from blast radius)
   - **Manual-mitigation guardrail**: Every manual emergency action (manual cert paste, manual scale-to-zero) must get a tracking ticket in the same hour and go through the on-call lead (Stories 5 & 6).
4. **Resolve, verify, close**: Verify resolution using the exact probe that failed (canary leg, pod-IP probe, ingress synthetic). Never close an incident until its standing control (alert, job, or guardrail) exists.
5. **One-screen no-blame postmortem template**:
   - Symptom (the page, verbatim)
   - Timeline (from captured artifacts, never memory)
   - Five-questions pass: (a) which layer named the fault? (b) what was the false lead and its time cost? (c) one-sentence actionable root cause ("because" chain)? (d) which of Chapter 9's 5 failure shapes applies? (e) standing control with owner and due date.
6. **Preventing runbook decay**:
   - Mandatory "runbook gap" field on every postmortem -> PR in the same week.
   - Mandatory runbook-review item on every CNI/mesh/ingress upgrade ticket before rollout.
   - Quarterly live rehearsal against real canaries with a timer and notes template open.

---

## 5. Field Notes & Chapter 10 Verification Checklist

- **Run the already-failing probe first**: If a synthetic alert is red, it is the cheapest, most accurate reproduction available—do not re-derive it from scratch by hand.
- **Thresholds are contracts**: Every alert threshold must document the decision to take when it fires; an alert without a documented response dies.
- **Rehearse quarterly**: Measure real minutes against live canaries; fix gaps in a runbook PR the same week.

### Checklist
- [ ] Place any network symptom into one of the triage families and run its first five commands.
- [ ] State the keystone pod-IP probe's role (eliminates DNS, `kube-proxy`, and edge in one command).
- [ ] Describe the 3 synthetic tiers and the failure class each owns.
- [ ] Apply the 4 probe design rules (single path, mesh-excluded health ports, timing budgets, policy-obeying canaries).
- [ ] Map all 14 standing alert thresholds to the failure modes they guard.
- [ ] Execute `triage -> capture -> logged mitigation -> probe verification -> close with standing control`.
- [ ] Write the one-screen postmortem classified into Chapter 9's 5 failure shapes.
