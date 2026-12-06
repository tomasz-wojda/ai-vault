# Chapter 6: NetworkPolicy & Zero-Trust Microsegmentation


## NetworkPolicy Semantics, CNI Enforcement & Diagrams

Source: *Kubernetes Networking & Troubleshooting in Production* (Sam Blackwood, 2026), Chapter 6 (*Network Policies and Zero-Trust Microsegmentation*, Figures 6.1 and 6.2).

---

## 1. Seven Exact `NetworkPolicy` Semantics

1. **Unselected pod = fully open**: Default-allow is the Kubernetes baseline; a policy selecting other pods has zero effect on unselected pods.
2. **Additive union of allows**: Once *any* policy selects a pod for a direction, **only** the union of matching policies' allow rules passes. Standard `NetworkPolicy` has no deny rules—you deny by omitting.
3. **Namespace default-deny seal**: Empty `podSelector: {}` + `policyTypes: [Ingress, Egress]` + empty `ingress: []` and `egress: []` seals every pod in the namespace.
4. **Direction isolation via `policyTypes`**: An `Ingress`-only policy leaves `Egress` completely open (and vice versa).
5. **Rule 5 — Both-sides evaluation (half of all drop tickets)**: For flow `A -> B`, **both** source `A`'s egress policies **and** destination `B`'s ingress policies must permit the flow and port. Fixing only one side still drops traffic silently.
6. **`ipBlock` (with `except`)**: Allows/excludes non-pod CIDRs (partner SaaS, external ranges) in `egress.to` / `ingress.from`.
7. **The DNS hole**: Any egress default-deny that omits UDP/TCP `53` to `kube-dns` **and** `169.254.20.10/32` (NodeLocal DNSCache) breaks name resolution for the entire namespace.

---

## 2. Two-Policy Zero-Trust Namespace Template (`prod-01`)

Always ship the seal and DNS life-support together in a single two-document manifest so one cannot be applied without the other:

```yaml
# 1. Seal: nothing in, nothing out (except explicit allows below)
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: default-deny
  namespace: shop
spec:
  podSelector: {}
  policyTypes: [Ingress, Egress]
  ingress: []
  egress: []
---
# 2. Life-support: DNS egress to kube-dns AND NodeLocal DNSCache (169.254.20.10/32)
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-dns
  namespace: shop
spec:
  podSelector: {}
  policyTypes: [Egress]
  egress:
    - to:
        - namespaceSelector:
            matchLabels:
              kubernetes.io/metadata.name: kube-system
          podSelector:
            matchLabels:
              k8s-app: kube-dns
        - ipBlock:
            cidr: 169.254.20.10/32
      ports:
        - protocol: UDP
          port: 53
        - protocol: TCP
          port: 53
```

**Gradual rollout sequence** (standard API has **no dry-run**): (1) Freeze a baseline of live flows first (`cilium monitor` for 1 h or node `tcpdump` sampling), (2) seal one non-critical namespace with DNS life-support, (3) add one allow per verified dependency on *both* sides (Rule 5), (4) widen namespace-by-namespace.

---

## 3. Figure 6.1 — The Sealed Namespace (`payments`)

Reconstructed from `OEBPS/image/image-0-11.jpg` (Figure 6.1):

### Mermaid Representation

```mermaid
flowchart LR
    Ing["ingress-nginx"] -->|"allowed"| PaySvc["payment-service"]
    subgraph NS_PAY["namespace payments (default-deny)"]
        PaySvc
        Bill["billing-worker"]
        Met["metrics-agent"]
    end
    subgraph NS_SHOP["namespace shop"]
        ShopPod["pod"]
    end
    DNS["kube-dns (UDP 53)"]
    Partner["partner API"]

    PaySvc -->|"allowed"| DNS
    ShopPod -->|"allowed (shop -> payments)"| PaySvc
    Bill -.->|"[AMBER X] denied — no ipBlock"| Partner
    Met -.->|"[AMBER X] denied — never added"| NS_SHOP
```

### ASCII Representation

```text
                                              (partner API)
                                                   ^
                                                   X  [!] denied — no ipBlock
                 +---------------------------------+----------+       +----------------+
                 | namespace payments (default-deny)          |       | namespace shop |
[ingress-nginx] -+-> [payment-service]  [billing-worker]      |       |     [pod]      |
    (allowed)    |         |  ^         [metrics-agent] --X [!] denied|       |        |
                 |         |  +-------- allowed (shop -> payments) ---+-------+        |
                 +---------+----------------------------------+       +----------------+
                           v (allowed)
                   (kube-dns UDP 53)
```

---

## 4. Figure 6.2 — Rule 5: Both-Sides Gate Arithmetic

Reconstructed from `OEBPS/image/image-0-12.jpg` (Figure 6.2):

### Mermaid Representation

```mermaid
flowchart LR
    Store[("policy store")]
    Src["source: shop"] --> EG["egress gate: PASS"]
    EG -->|"the flow"| IG["[AMBER] ingress gate: DENIED"]
    IG -.->|"[AMBER] drop (timeout)"| Dst["dest: payments"]
    Store -.-> EG
    Store -.-> IG
```

### ASCII Representation

```text
                         (policy store)
                        /              \
                       v                v
[source: shop] -> [egress gate: PASS] -> [ingress gate: DENIED] - - X - -> [dest: payments]
                     (check OK)            [!] drop (timeout)
```

---

## 5. CNI Enforcement Matrix & 4-Layer Control Stack

| CNI | Enforcement Reality | Drop Visibility & Extensions |
| :--- | :--- | :--- |
| **Calico (iptables, `prod-01`)** | Enforced per-node via `cali-*` iptables chains (`iptables -t filter -S \| grep -c 'cali-'`). | Silent drops (no per-packet event by default); `CalicoNetworkPolicy` adds rule ordering & named sets (L7 in eBPF mode). |
| **Cilium (eBPF, `mesh-01`)** | Enforced in kernel eBPF policy maps. | `cilium monitor --type drop -l drop` streams verdict + policy hex ID; `CiliumNetworkPolicy` adds L7 and **`toFQDNs`** (allow egress by DNS name). |
| **AWS VPC CNI (`legacy-01`)** | **ZERO enforcement by default**—`NetworkPolicy` objects are purely decorative! | Security relies on ENI security groups unless a policy engine/CNI enforces `NetworkPolicy`. |

**4-Layer Control Stack Boundary Rule (outer -> inner)**:
1. **Cloud SG / NACL** (node ENI, never sees overlay pod IP) -> node unreachable / L3–L4 failure.
2. **`NetworkPolicy`** (pod netns, CNI) -> **silent TCP timeout** from affected source while other sources work.
3. **Service mesh** (identity/route) -> **HTTP `503 RBAC: access denied`** or mTLS handshake error.
4. **Ingress / edge** (host/path) -> **HTTP `404`/`405`/`413`/`502`/`504`** or edge TLS error.

**Shortcut**: **Timeout = lower layer (SG / NetworkPolicy); HTTP status code = upper layer (Mesh / Ingress).**


---


## Silent-Drop Workflow, Worked Payments Seal, Auditing & Checklist

Source: *Kubernetes Networking & Troubleshooting in Production* (Sam Blackwood, 2026), Chapter 6, Chapter 9 (War Story 8), and Appendix (*Policy (Chapter 6)*).

---

## 1. Five-Step Silent-Drop Debugging Workflow

1. **Step 1 — Direct pod-IP probe (eliminates DNS, `kube-proxy`, ingress)**:
   ```bash
   kubectl exec -n shop web-frontend-7d9f4b6c8-x2k4p -- \
     curl -sv --max-time 5 http://<dst-pod-ip>:8080/health
   # Timeout = silent drop (policy/SG/route). Connection refused = arrived (NOT policy).
   ```
2. **Step 2 — List every policy touching BOTH endpoints & write Rule 5 arithmetic**:
   ```bash
   kubectl get networkpolicy -A -o wide | grep -E 'shop|payments'
   kubectl get networkpolicy -n payments -o yaml
   kubectl get networkpolicy -n shop -o yaml
   ```
   Check *both*: (a) destination pod selected -> ingress union permits source + port? (b) source pod selected -> egress union permits destination + port?
3. **Step 3 — Confirm drop at the CNI**:
   - **Cilium**: `kubectl exec -n kube-system <cilium-pod-on-dest-node> -- cilium monitor --type drop -l drop 2>&1 | head` (prints `no policy allowed (policy <hex>)`).
   - **Calico**: `tcpdump -ni any host <src-pod-ip>` on destination node + `calicoctl get networkpolicy -n <ns> -o yaml`.
4. **Step 4 — Check inverse failure ("policy applied, traffic still flows")**:
   Exactly 3 causes: (a) CNI does not enforce (AWS VPC CNI gap), (b) enforcement disabled/broken (`iptables -t filter -S | grep -c 'cali-'` tiny on Calico, or `cilium status` uninitialized), (c) **host-networked DaemonSet exemption** (pods with `hostNetwork: true` never enter a pod netns and are exempt from `NetworkPolicy` by design).
5. **Step 5 — Fix BOTH sides, verify both directions & run regression diff**:
   Never drop a broad `namespaceSelector: {}` allow that punches a cluster-wide hole through a sealed namespace.

---

## 2. Worked Scenario: The `payments` Seal in Two Acts

### Act 1 — The DNS Hole (09:12–09:31)
- Default-deny lands on `payments`; apps log `lookup api.svc.cluster.local: i/o timeout`.
- CoreDNS pods are healthy -> test directly from `payments` pod:
  ```bash
  kubectl exec -n payments <payment-pod> -- dig @169.254.20.10 kubernetes.default.svc.cluster.local +time=2 +tries=1
  # No response -> DNS dropped before leaving pod
  kubectl get networkpolicy -n payments -o yaml   # egress: [] without DNS allow
  ```
- **Fix**: Apply `allow-dns` (UDP/TCP `53` to `kube-dns` + `169.254.20.10/32`), verify `dig` answers in `1 ms`.

### Act 2 — The Edge Gap (09:58)
- Internal `shop -> payments` pod-IP probe passes, yet external `ALB -> ingress-nginx -> payments` times out:
  ```bash
  kubectl exec -n shop <web-pod> -- curl -sv --max-time 5 http://<payments-pod-ip>:8080/health          # OK
  kubectl exec -n ingress-nginx <ctrl-pod> -- curl -sv --max-time 5 http://<payments-pod-ip>:8080/health # timeout
  ```
- Same destination failing from one source proves source-matching gap -> add narrow ingress allow in `payments` matching the `ingress-nginx` namespace/pod labels, verify both directions, and diff inventory.

---

## 3. War Story 8: Stale Partner `ipBlock` CIDRs

- **Symptom**: ~2% intermittent checkout 500s to payment partner with no time/pod pattern.
- **Root cause**: Partner added two new `/24` ranges 6 weeks earlier; `payments` egress `ipBlock` kept the old CIDRs (`tcpdump` showed unanswered SYNs to new partner IPs).
- **Standing fixes**: Treat partner range announcements as contract events, date-stamp `ipBlock` comments (`# verified against partner announcement YYYY-MM-DD`), run scheduled partner-range diff jobs, or use Cilium `toFQDNs`.

---

## 4. Auditable Policy Conventions, Field Notes & Checklist

- **One policy per dependency, named for it** (`allow-shop-to-payments`, not `netpol-7`).
- **Narrow selectors always**: Match `kubernetes.io/metadata.name: <ns>` + pod labels; avoid `namespaceSelector: {}` and `matchLabels: {}` on egress/ingress allows.
- **Hierarchy of egress specificity**: `toFQDNs` (Cilium) > explicit partner `ipBlock` > never `0.0.0.0/0` in a sealed namespace.
- **Document exemptions** (host-networked DaemonSets, monitoring) alongside the policies; version cross-namespace label contracts with both teams.

### Field Notes
- Two universal mistakes: (1) egress default-deny without DNS allow, (2) fixing destination ingress while forgetting source egress.
- Host-networked DaemonSets (log shippers, NodeLocal DNSCache) bypass `NetworkPolicy` by specification.
- Freeze a baseline of live flows before applying your first default-deny seal.

### Chapter 6 Verification Checklist
- [ ] State exact join semantics (unselected = open; selected = additive union; both source egress and destination ingress must pass).
- [ ] Author default-deny + DNS life-support (`kube-dns` + `169.254.20.10/32`) as one paired manifest.
- [ ] Contrast enforcement across Calico iptables, Cilium eBPF (`toFQDNs`, `cilium monitor`), and AWS VPC CNI (none).
- [ ] Run the 5-step silent-drop workflow including host-network exemption check and post-fix regression diff.
- [ ] Distinguish lower-layer timeout (SG / `NetworkPolicy`) from upper-layer HTTP status (Mesh / Ingress).
