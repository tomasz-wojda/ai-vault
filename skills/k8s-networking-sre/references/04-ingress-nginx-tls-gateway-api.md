# Chapter 4: Ingress-NGINX, TLS Triad, 502/504 & Gateway API


## Ingress-NGINX Architecture, TLS Triad, Gateway API & Diagrams

Source: *Kubernetes Networking & Troubleshooting in Production* (Sam Blackwood, 2026), Chapter 4 (*Ingress Controllers: SSL Termination, Path Routing, and Ingress-NGINX*, Figures 4.1 and 4.2) and Chapter 9 (War Story 5).

---

## 1. North-to-South Ingress Architecture (`prod-01`)

1. **ALB** (AWS Load Balancer Controller): TCP passthrough on ports `80`/`443` targeting all worker nodes on NodePorts `30080`/`30443`.
2. **`ingress-nginx` controller** (2-replica Deployment in `ingress-nginx`, plus admission-webhook and default-backend sidecars): Watches Ingress, Service, EndpointSlice, Secret, and ConfigMap -> compiles `nginx.conf` -> validates via `nginx -t` -> reloads `nginx`.
3. **`nginx` runtime**: One `server` block per `(host, path)` pair; TLS terminates here using mounted Secret (`ssl_certificate`), selected by **SNI**. Upstreams point directly at **ready `EndpointSlice` pod IPs** (not Service ClusterIPs).
4. **Backend Service**: Only pods passing their readiness probe enter the upstream pool.

**Two critical invariants**:
- Ready-endpoint list != running pod list. If all pods fail readiness -> empty upstream -> `502 Bad Gateway` from nginx (while a direct pod-to-ClusterIP `curl` times out).
- Failed `nginx -t` compile rejects reload and keeps the **last-good `nginx.conf`** live ("I applied the Ingress and nothing changed").

---

## 2. Figure 4.1 — Ingress Datapath & Four Failure Points

Reconstructed from `OEBPS/image/image-0-7.jpg` (Figure 4.1):

### Mermaid Representation

```mermaid
flowchart TD
    Client["client (api.ourshop.example/checkout)"] --> ALB["ALB (TCP 80/443 -> NodePort)"]
    ALB --> Nodes["nodes — NodePort 30080/30443"]
    Nodes --> Ctrl["ingress-nginx (2 replicas): compile Ingress/Secret -> nginx.conf | TLS termination (SNI -> server block)"]
    K8s["Ingress/Service/EndpointSlice objects"] --> Gate["[AMBER STOP] nginx -t gate: bad compile -> last-good stays live"]
    Gate --> Ctrl
    TLS["[AMBER] cert expired / SNI mismatch"] -.-> Ctrl
    Ctrl -->|"504 (proxy-read-timeout)"| EP1["shop-api endpoints (ready)"]
    Ctrl --> EP2["unready — removed from pool"]
    Ctrl --> EP3["shop-api endpoints (ready)"]
    AllUnready["[AMBER] 502 only if ALL endpoints unready"] -.-> EP1
```

### ASCII Representation

```text
               [client (api.ourshop.example/checkout)]
                                 |
                  [ALB (TCP 80/443 -> NodePort)]
                                 |
                [nodes — NodePort 30080 / 30443]
                                 |
  [!] cert expired /   +---------+---------------------------+   <-- Ingress/Service/EndpointSlice
      SNI mismatch --->| ingress-nginx (2 replicas)          |   <-- [STOP] nginx -t gate:
                       |  compile -> nginx.conf              |       bad compile -> last-good live
                       |  TLS termination (SNI -> server)    |
                       +---------+---------------------------+
                                 |  [!] 504 (proxy-read-timeout)
              +------------------+------------------+
              v                  v                  v
  [!] 502 if ALL unready   [unready: removed   [shop-api endpoints
  [shop-api (ready)]        from pool]          (ready)]
```

---

## 3. Figure 4.2 — Identical Host+Path Ingress Conflict

Reconstructed from `OEBPS/image/image-0-8.jpg` (Figure 4.2):

### Mermaid Representation

```mermaid
flowchart LR
    I1["Ingress shop/web — api.ourshop.example, /api (Prefix)"] --> Conf["one nginx.conf: conflicting location /api (shop-api vs exporter)"]
    I2["Ingress billing/exporter — api.ourshop.example, /api (Prefix)"] --> Conf
    Conf --> Win["[AMBER] one wins — hash order, not intent"]
```

### ASCII Representation

```text
[Ingress shop/web: api.ourshop.example /api (Prefix)] ----+   +-------------------------------------+
                                                          +-->| one nginx.conf                      |
                                                          |   |  location /api — shop-api           |--> one wins
[Ingress billing/exporter: api.ourshop.example /api] -----+   |  [!] conflicting identical host+path|    (hash order,
                                                              |  location /api — exporter           |     not intent)
                                                              +-------------------------------------+
```

---

## 4. Failure Mode 1: TLS Termination & The TLS Triad (War Story 5)

Three TLS failure flavors:
1. **Expired / unrotated certificate**: `cert-manager` ACME DNS-01 (Route53) breaks silently—most often when an IAM role rotation drops Route53 TXT change permission for a newer zone (War Story 5).
2. **SNI mismatch / `default_server`**: Connecting by IP or unlisted `Host` falls through to `default_server` and serves the wrong cert/backend (`curl --resolve` may pass while browsers reject).
3. **Incomplete chain**: TLS Secret holds only the leaf cert without intermediates (modern `curl` AIA-fetches; older/mobile clients fail `certificate verify failed`). Fix: store `leaf + intermediates` in that order.

### The 3-Step TLS Diagnostic Triad (Read-Only)
```bash
# 1. Client-observed certificate (real SNI)
openssl s_client -connect api.ourshop.example:443 -servername api.ourshop.example </dev/null 2>/dev/null \
  | openssl x509 -noout -subject -issuer -dates

# 2. Running nginx config vs Secret contents (splits bad Secret from failed reload)
kubectl get secret -n shop tls-ourshop -o jsonpath='{.metadata.resourceVersion}{"\n"}'
kubectl exec -n ingress-nginx <ctrl-pod> -- sh -c 'nginx -T 2>/dev/null | grep -A2 "ssl_certificate"'
kubectl get secret -n shop tls-ourshop -o jsonpath='{.data.tls\.crt}' | base64 -d | openssl x509 -noout -dates

# 3. Rejected controller reload & cert-manager state
kubectl logs -n ingress-nginx deploy/ingress-nginx-controller --tail=100 | grep -iE 'error|invalid'
kubectl get certificate -A
```

---

## 5. Production Operational Details & Gateway API

- **Admission webhook**: Has its own TLS cert; if expired, **new** Ingress creates/edits fail (`admission webhook denied the request`) while existing traffic keeps flowing. Check webhook Deployment logs and Secret `notAfter`.
- **Default backend**: Single-pod 404 server; monitor its request rate as an "unknown route / typo" detector.
- **`externalTrafficPolicy: Local` vs `Cluster`**: `Local` preserves real client IPs and eliminates an extra cross-node hop (requires controller replicas on nodes serving ALB targets); `Cluster` SNATs client IPs.
- **Controller sizing**: Watch controller CPU against limit AND the p99 delta `(ALB p99 - backend p99)`—that delta is controller latency/throttling.
- **Gateway API (`gateway.networking.k8s.io`)**: Separates `GatewayClass`, `Gateway` (explicit listener/TLS/allowed namespaces), and `HTTPRoute`/`GRPCRoute`/`TCPRoute` (`parentRef`), structurally eliminating cross-team host+path conflicts and surfacing conflict verdicts in route `status`. Migrate object-by-object (shadow -> cutover), not big-bang.


---


## Path Conflicts, 4xx, 502/504 Playbooks, Reload Failures & Checklist

Source: *Kubernetes Networking & Troubleshooting in Production* (Sam Blackwood, 2026), Chapter 4, Chapter 9 (War Story 6), and Appendix (*Ingress (Chapter 4)*).

---

## 1. Failure Mode 2: Path Routing Conflicts & Over-Matches

| `pathType` | Actual `ingress-nginx` Behavior | Foot-Gun |
| :--- | :--- | :--- |
| `Prefix` (`/api`) | Compiles to nginx prefix match matching `/api`, `/api/`, `/api/x`, **and `/apifoo`**. | Use `/api/` if you intend the subtree only, or `Exact`. |
| `Exact` | Literal match (trailing slash normalized). | Strictest; misses subpaths. |
| `ImplementationSpecific` | Enables regex and `rewrite-target` annotations. | Missing capture group, path clobbering, last-regex fallback. |

### Detecting Cross-Namespace Host+Path Conflicts (Read-Only)
```bash
kubectl get ingress -A -o json | jq -r '.items[] | [.metadata.namespace, .metadata.name,
  (.spec.rules[].host // "-"),
  (.spec.rules[].http.paths[].path + " " + (.spec.rules[].http.paths[].pathType // "?"))] | @tsv'
kubectl logs -n ingress-nginx deploy/ingress-nginx-controller --tail=200 | grep -i conflict
```

---

## 2. The 4xx Neighbors (Read One Access Log Line First)

- **`404`**: No location matched (path typo or more-specific rule swallowed path).
- **`405 Method Not Allowed`**: Location matched, HTTP verb rejected (backend or allow/deny annotation).
- **`413 Request Entity Too Large`**: Exceeds `nginx.ingress.kubernetes.io/proxy-body-size` (default `1m`).
- **`429 Too Many Requests`**: `limit-req`/`limit-rps` rate-limit annotation firing.

---

## 3. Failure Mode 3: `502 Bad Gateway` (Three Real Causes)

### A. Empty Upstream (All Endpoints Unready — War Story 6)
**Symptom**: 502 storm post-deploy while dashboard shows pods Running (liveness passes, readiness fails e.g. `/healthz` vs `/health`) and old ReplicaSet was scaled to zero.
```bash
kubectl get endpoints -n shop shop-api                         # <none> = smoking gun
kubectl get pods -n shop -l app=api -o wide
kubectl describe pod -n shop <pod> | grep -A6 'Readiness probe'
kubectl exec -n shop <client-pod> -- curl -sv --max-time 5 http://<cluster-ip>:8080/health
# Timeout on direct ClusterIP confirms empty upstream (nginx returns 502, ClusterIP black-holes)
```
**Fix**: Align probe path, restore healthy ReplicaSet, enforce PDB `minAvailable` + zero-endpoint alert (`> 60 s`).

### B. Backend Refused or Mid-Request Reset (Partial-Traffic 502s)
Check nginx error log to pin the exact failing pod IP:
```bash
kubectl logs -n ingress-nginx deploy/ingress-nginx-controller --tail=200 | grep -iE 'upstream|502' | tail -10
# connect() failed (111: Connection refused)       -> crash loop / wrong containerPort
# upstream prematurely closed connection            -> OOM / panic mid-request
kubectl get pods -o wide -A | grep <upstream-pod-ip>
```

### C. `413` Body-Size Masquerading as "502-ish"
Default `proxy-body-size` is `1m`; a 2 MB payload gets `413`. Fix via per-Ingress annotation `nginx.ingress.kubernetes.io/proxy-body-size`—and **always verify `nginx -t` / reload logs** because an invalid value (e.g., `large`) breaks `nginx -t` for the entire controller.

---

## 4. Failure Mode 4: `504 Gateway Time-out` (Default `proxy-read-timeout: 60s`)

**Tell**: Dying at exactly `60.0s` is always nginx's `proxy-read-timeout`, never coincidence. Split **slow backend** (legitimate long query -> raise per-Ingress timeout + move to async queue) vs **hung backend** (deadlock/DNS stall -> fix backend, do not raise timeout):

```bash
# 1. Confirm timing right at 60s boundary
curl -s -o /dev/null -w '%{http_code} %{time_total}s\n' https://api.ourshop.example/reports/monthly
# 504 60.02s

# 2. Bypass ingress directly to Service ClusterIP with generous timeout
kubectl exec -n shop web-frontend-7d9f4b6c8-x2k4p -- \
  curl -s -o /dev/null -w '%{http_code} %{time_total}s\n' --max-time 150 http://10.42.12.34:8080/reports/monthly
# 200 94.3s  -> slow backend, not hung

# 3. Confirm error-log phase (reading response header vs connect() timed out = queue saturation)
kubectl logs -n ingress-nginx deploy/ingress-nginx-controller --tail=50 | grep reports
# upstream timed out (110: Connection timed out) while reading response header from upstream

# 4. Per-Ingress annotation fix (confirm first):
#    nginx.ingress.kubernetes.io/proxy-read-timeout: "120"
#    Then verify controller reload succeeded and re-test real domain -> 200 94.1s
```

---

## 5. The "Nothing Changed" Reload Failure

When `kubectl get ingress` reflects your edit but traffic behaves identically, `nginx -t` rejected the compile and retained the previous `nginx.conf`:
```bash
kubectl logs -n ingress-nginx deploy/ingress-nginx-controller --tail=100 | grep -iE 'error|invalid|reload'
kubectl exec -n ingress-nginx <ctrl-pod> -- nginx -t
```

---

## 6. Field Notes & Chapter 4 Verification Checklist

- **Three probes that locate any ingress failure (in order)**: (1) `curl` real domain (client truth), (2) `curl` Service ClusterIP from a pod (is backend even in scope?), (3) `kubectl exec <ctrl> -- nginx -T` (what nginx is actually running).
- When `Ready 2/2` and `502` disagree, trust the `502` and re-read the probe spec.
- Alert on `cert-manager` `notAfter < 14d` + quarterly `openssl s_client` sweep of all public hostnames.

### Checklist
- [ ] Trace `ALB -> NodePort 30080/30443 -> ingress-nginx (compile -> nginx -t -> reload) -> ready endpoints only`.
- [ ] Execute the TLS triad (`openssl s_client -servername`, `nginx -T` vs Secret, controller reload logs).
- [ ] Detect `/api` -> `/apifoo` `Prefix` over-matches and cross-namespace duplicate host+path conflicts.
- [ ] Split 502s into empty upstream, backend refused/reset (`111` vs premature close), and 413 `proxy-body-size`.
- [ ] Split 504s into slow backend vs hung backend via error-log phase and direct ClusterIP timing.
- [ ] Explain Ingress -> Gateway API (`GatewayClass`/`Gateway`/`HTTPRoute`) structural conflict prevention.
