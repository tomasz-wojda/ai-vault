# Chapter 5: Service Mesh — Envoy Sidecars, Ambient Mesh & mTLS


## Service Mesh Architectures (Sidecar vs Ambient), Cost Model & Diagrams

Source: *Kubernetes Networking & Troubleshooting in Production* (Sam Blackwood, 2026), Chapter 5 (*Service Meshes Without the Bloat: Envoy and Ambient Mesh*, Figures 5.1 and 5.2).

---

## 1. Core Identity Model & Control Plane (`mesh-01`)

- Running cluster (`mesh-01`): EKS `eu-west-2`, VPC `10.50.0.0/16`, Pods `10.51.0.0/16`, Services `10.52.0.0/16`, 3× `m5.xlarge`, Cilium `1.15`, Istio `1.22` in **ambient mode** (plus a sidecar-mode namespace for comparison).
- **SPIFFE identity**: Every meshed workload receives a cryptographic identity `spiffe://cluster.local/ns/<namespace>/sa/<serviceaccount>` bound to short-lived mTLS certificates (~24 h default TTL, auto-refreshed by `istiod`).
- **`istiod` (`istio-system`)** performs 3 duties: (1) Workload CA signing certs, (2) xDS server pushing dynamic Envoy/ztunnel config (listeners, clusters, routes, secrets), (3) converting Istio CRDs (`Gateway`, `VirtualService`, `DestinationRule`, `PeerAuthentication`, `AuthorizationPolicy`) into xDS.

---

## 2. Sidecar Model vs. Ambient Mesh Model

### Sidecar Model (Per-Pod Envoy)
- Namespace label `istio.io/rev: stable` injects `istio-init` (programs pod-netns iptables redirect) + `istio-proxy` (Envoy).
- **Concrete operational costs (order-of-magnitude, measure on fleet)**:
  - **Memory**: ~20–60 MB RSS per idle Envoy × 500 pods ≈ `10–30 GB` overhead.
  - **CPU**: Per-connection TLS + L7 parsing; xDS pushes on `istiod` restart spike fleet-wide.
  - **Latency & failure surface**: Sidecar can OOM or lose xDS (`503 upstream connect error`); mesh upgrades require re-injecting and rolling every workload Deployment.
- **Operational levers**:
  - Envoy stats live on `:15020` / `:15090` (`curl localhost:15020/stats` inside pod).
  - Always exclude application health-check ports from proxy interception so a mesh outage degrades mesh traffic, not pod readiness/liveness.

### Ambient Mesh Model (Istio 1.22+, Sidecar-less Two-Layer)
1. **`ztunnel` (per-node DaemonSet, L4 mTLS)**: Terminates L4 mTLS at node boundary using workload SPIFFE identity with eBPF-assisted redirection (on Cilium), zero per-pod Envoy RAM, node-scoped upgrade blast radius.
2. **`waypoint` proxies (opt-in L7 Envoy Deployments)**: Deployed per namespace/service *only* where L7 features are needed.
- **Data path**: `pod -> ztunnel (L4 mTLS) -> [optional waypoint for L7] -> peer ztunnel -> peer pod`.
- **Waypoint decision rule**: Justify a waypoint only when a namespace/service needs (a) L7 `AuthorizationPolicy` (HTTP method/path), (b) per-route telemetry/retries actually consumed, or (c) tenant-boundary L7 audit trail. Avoid deploying a waypoint per service "for completeness."
- **Trade-off**: Without a waypoint, L7 visibility and L7 `AuthorizationPolicy` do not execute (**L7 gap**).

---

## 3. Figure 5.1 — Sidecar vs. Ambient Data Paths & Failure Points

Reconstructed from `OEBPS/image/image-0-9.jpg` (Figure 5.1):

### Mermaid Representation

```mermaid
flowchart LR
    Istiod["istiod (CA + xDS)"]
    Desync["[AMBER] proxy desynced"]
    Istiod -.-> Desync

    subgraph Sidecar["Sidecar: per-pod Envoy"]
        LA["left pod: application"] --> LP["istio-proxy (Envoy)"]
        LP -->|"mTLS ([AMBER] cert expired)"| RP["istio-proxy (Envoy)"]
        RP --> RA["right pod: application"]
    end

    subgraph Ambient["Ambient: ztunnel (L4) + waypoint (L7)"]
        ALA["left pod: application"] --> Z1["ztunnel (per node)"]
        Z1 -->|"L4 mTLS"| Z2["ztunnel"]
        Z1 -.->|"opt-in L7"| WP["waypoint ([AMBER] L7 gap: no waypoint)"]
        Z2 --> ARA["right pod: application"]
    end

    Desync -.-> LP
    Istiod -.-> Z1
    Istiod -.-> Z2
```

### ASCII Representation

```text
                                 [istiod (CA + xDS)]
                              /   [!] proxy desynced  \
Sidecar: per-pod Envoy       v                         v
+-------------------------+        [!] cert expired       +-------------------------+
| [app] -> (istio-proxy)  | ----------------------------> | (istio-proxy) -> [app]  |
+-------------------------+                               +-------------------------+

Ambient: ztunnel (L4) + waypoint (L7)
+-------------------------+                               +-------------------------+
| [app] -> [ztunnel L4]   | ============================> | [ztunnel L4] -> [app]   |
+------------+------------+                               +-------------------------+
             \--> (waypoint: opt-in L7) [!] L7 gap (no waypoint)
```

---

## 4. Figure 5.2 — Mutual TLS Handshake & Three Failure Checkpoints

Reconstructed from `OEBPS/image/image-0-10.jpg` (Figure 5.2):

### Mermaid Representation

```mermaid
flowchart LR
    CP["client proxy"] <--> CH["ClientHello"] <--> SC["server cert"] <--> CR["cert request"] <--> CC["client cert"] <--> FIN["finished"] <--> SP["server proxy"]
    NTP["NTP"] --- A["[AMBER] A: expired / clock skew"] --- SC
    B["[AMBER] B: no identity — STRICT refuses"] --- CC
    CA["istiod CA / policy"] --- C["[AMBER] C: policy denies -> 503 RBAC"] --- FIN
```

### ASCII Representation

```text
  (NTP) -------- [A: expired / clock skew]      [B: no identity —   [C: policy denies   --- (istiod CA /
                            |                    STRICT refuses]     -> 503 RBAC]            policy)
                            v                          |                  |
  <client proxy> <-> ClientHello <-> [server cert] <-> cert req <-> [client cert] <-> finished <-> <server proxy>

  Note: The 503 body says "RBAC: access denied" for all three; only the checkpoint tells you which.
```

---

## 5. Mesh vs. NetworkPolicy, When NOT to Use a Mesh & Control Plane Ops

- **Mesh vs. NetworkPolicy**: Complementary layers. mTLS provides identity + encryption; `NetworkPolicy` provides kernel/CNI L3/L4 isolation (essential for external egress, node-local services, and unmeshed callers). **Clean symptom split**: Mesh refuses with HTTP `503` + reason string; `NetworkPolicy` drops silently at TCP (timeout/RST).
- **When NOT to use a mesh**: (1) One team / ~10–30 services with trusted perimeter (`NetworkPolicy` default-deny + ingress TLS suffices), (2) brutal east-west p99 latency budget, (3) cannot staff `istiod` upgrades & CA rotations, (4) only need L7 on a few routes, (5) cannot coordinate fleet proxy rollouts.
- **Control plane duties**: Run `istiod` with a PDB and stage upgrades first; alert on mesh CA `notAfter < 30 days` and rehearse CA rotation annually; inventory `istio.io/rev` labels across namespaces (`kubectl get ns -o json | jq ...`) to prevent multi-revision dialect drift.


---


## mTLS Failure Classes, STRICT Rollout Scenario, Mesh Ladder & Checklist

Source: *Kubernetes Networking & Troubleshooting in Production* (Sam Blackwood, 2026), Chapter 5, Chapter 9 (War Story 7), and Appendix (*Mesh (Chapter 5)*).

---

## 1. Four Shared mTLS Failure Classes

1. **Workload cert expiry / CA outage**: Workload certs live ~24 h. If `istiod` is down or unreachable, certs expire en masse -> `503 RBAC: access denied` or handshake failures while apps look healthy:
   ```bash
   istioctl proxy-status                                            # check NOT SYNCED / ztunnel status
   kubectl get pods -n istio-system -o wide                         # istiod / CA health
   istioctl proxy-config secret <pod> -o json | jq '[.[] | {name, expiration}] | .[0:3]'
   ```
2. **`STRICT` `PeerAuthentication` vs. unmeshed traffic (Checkpoint B)**: Plaintext/no-identity callers (batch jobs, utilities, external callers) arriving at a `STRICT` namespace are rejected with `503 RBAC: access denied` or TLS handshake failure. Read `RBAC: access denied` as "mTLS or identity rejected," not automatically a missing RBAC allowlist entry.
3. **Node clock skew (Checkpoint A)**: Node drifting minutes off NTP fails mTLS cert time validation intermittently by pod placement -> verify `chronyc tracking` on suspect node.
4. **Policy dialect mismatch (sidecar vs. ambient)**: L7 `AuthorizationPolicy` silently does nothing in ambient mode without a waypoint. Audit with `istioctl x verify` before and after cutover.

---

## 2. Worked Scenario: The `STRICT` Rollout That Broke Batch Jobs (War Story 7)

**Symptom**: 40 minutes after namespace-by-namespace `PeerAuthentication: STRICT` completes green in service namespaces, deliberately unmeshed `billing-batch` cron jobs fail all calls into `shop`.

```bash
# 1. Scope callers & reproduce handshake failure
kubectl get pods -A -o wide | grep billing-batch                   # no mesh label
kubectl exec -n billing-batch <job-pod> -- \
  curl -sv --max-time 5 https://api.svc.cluster.local:443/checkout
# * ... handshake failure (TLS rejected before any HTTP status exists)

# 2. Inspect effective PeerAuthentication & config syntax
kubectl get peerauthentication -A -o wide
# mesh-scope: PERMISSIVE ... namespace shop: STRICT  <-- rolled this morning
istioctl x verify                                                  # valid syntax; semantic mismatch

# 3. Confirm caller has zero SPIFFE identity
kubectl exec -n billing-batch <job-pod> -- ls /var/run/secrets/workload-spiffe-uds 2>/dev/null
# No such file -> unmeshed caller

# 4. Mitigate (confirm first): mesh namespace OR add explicit documented PERMISSIVE exception
#    Pre-STRICT gate for every future namespace (War Story 7):
#    diff(istioctl proxy-status meshed set, destination service access logs callers) = unmeshed callers STRICT will break.
```

---

## 3. Six-Rung Mesh Incident Ladder (Top-Down)

1. **`istioctl proxy-status`**: Confirm every sidecar and `ztunnel` is `SYNCED` (a single `NOT SYNCED` pod/node explains localized `503`s; all `SYNCED` suggests the mesh may not be the fault—verify with the keystone pod-IP probe).
2. **Control plane health**: `kubectl get pods -n istio-system`, `istiod` restart count, and CA reachability from a data-plane node.
3. **Certificate & auth mode state**: `istioctl proxy-config secret <pod>` expirations + `kubectl get peerauthentication -A`.
4. **Actual handshake & peer principal**: Read Envoy sidecar access logs (`downstream protocol error` / `RBAC: access denied` + peer principal) or `ztunnel` L4 logs (verdict + source/dest identities) and compare against expected caller identity.
5. **Policy semantics**: `istioctl x describe` / `istioctl x verify` + verify waypoint presence for L7 policies in ambient mode.
6. **Boring rungs**: Node NTP clock skew (`chronyc tracking`) and in-cluster CoreDNS (`references/03-coredns-nodelocal-dns.md`)—a mesh pod hitting broken CoreDNS masquerades as a mesh outage.

---

## 4. Appendix Mesh Cheat Sheet, Field Notes & Checklist

```bash
istioctl proxy-status
istioctl proxy-config secret <pod>
istioctl x verify
kubectl get peerauthentication -A
kubectl exec -n <ns> <pod> -c istio-proxy -- curl -s localhost:15020/stats
kubectl get ns -o json | jq -r '.items[] | "\(.metadata.name)\t\(.metadata.labels["istio.io/rev"] // "-")\t\(.metadata.labels["istio.io/dataplane-mode"] // "-")"'
```

### Field Notes
- `istioctl proxy-status` is the single highest-signal mesh command during an incident.
- In ambient mode, if you cannot locate both `ztunnel` L4 logs and waypoint L7 access logs for a flow, establish whether the flow is L4-only or waypoint-routed before debugging.
- Never commit cluster-wide `PeerAuthentication: STRICT` in one step—roll namespace-by-namespace through `PERMISSIVE` with caller-inventory diffs and 503 monitoring.

### Chapter 5 Verification Checklist
- [ ] Draw both sidecar (per-pod Envoy + iptables) and ambient (`ztunnel` per-node L4 + opt-in `waypoint` L7) paths.
- [ ] Defend the cost model (per-pod Envoy RAM, xDS push storms, fleet re-injection vs per-node blast radius).
- [ ] Run mTLS triage (`istioctl proxy-status` -> `istiod` -> `proxy-config secret` -> `PeerAuthentication` scope).
- [ ] Explain `STRICT` vs `PERMISSIVE` and the pre-`STRICT` caller-inventory diff gate.
- [ ] Name 3 cases where "no mesh" (`NetworkPolicy` + ingress TLS) is the right architectural choice.
- [ ] Account for ambient mode's L7 opt-in trade-off before migrating.
