---
name: k8s-networking-sre
version: "1.0.0"
description: >-
  Kubernetes production networking SRE reference and read-only diagnostic guide
  covering packet paths (veth, VXLAN, kube-proxy DNAT, SNAT masquerade),
  MTU/PMTUD black holes, kernel and BPF conntrack exhaustion, CNI datapaths and
  IPAM (Calico, Cilium, AWS VPC CNI, GKE, Azure CNI), CoreDNS and NodeLocal
  DNSCache (ndots:5, UDP drops, SERVFAIL loops), Ingress-NGINX/TLS/Gateway API
  (502/504, nginx -t reload failures, path conflicts), Istio sidecar and
  ambient mesh (mTLS, STRICT/PERMISSIVE, ztunnel/waypoint), NetworkPolicy
  zero-trust microsegmentation, eBPF live drop tracing (cilium monitor, Hubble,
  bpftool, bpftrace), and multi-cluster AWS Transit Gateway networking. Do not
  use to manage live incident lifecycle artifacts or SRE.log (use
  sre-incident-investigation) or codebase vulnerability/pen-test audits (use
  security-audit).
---

# Kubernetes Networking SRE (`k8s-networking-sre`)

## 1. Mission & Operating Modes

Provide deep, packet-level Kubernetes networking diagnostics, architecture reviews, runbooks, synthetic health-check designs, and standing alert thresholds grounded in *Kubernetes Networking & Troubleshooting in Production* (Sam Blackwood, 2026) — Chapters 1–10, all 19 technical diagrams, Appendix Command Cheat Sheet, 28-row Symptom Index, and 43-term Glossary.

- **Default mode (Read-Only Guidance & Diagnostics)**: Inspect cluster state, parse logs/metrics/Corefiles/policies/routes, run bounded probes (`+time=2 +tries=1`, `--max-time 5`, packet-capped `tcpdump -c`), and identify the failing layer. Creates no workspace artifacts.
- **Remediation mode (Mutating Changes)**: Any cluster, cloud, or config mutation (Corefile edits, CoreDNS scaling, NodeLocal node-by-node rollout, `NetworkPolicy` or `PeerAuthentication` applies, Ingress annotations, SG/ACL/TGW route edits, `sysctl` tuning, pod deletion/restarts) requires L1 `PLAN -> EXECUTE` and the L2 Write Gate.

---

## 2. ai-vault Governance & Handoff Boundaries

This is a **not-required, not-connected expert skill** (`skills/manifest.json` `"required": false`). No other skill depends on it, and it owns no workspace artifacts.

- **Mode Protocol (L1 / R-01)**: Obeys `RESEARCH -> INNOVATE -> PLAN -> EXECUTE` unchanged; never bypasses mode restrictions.
- **Write Gate (L2 / R-05, R-06)**: Every file edit or live cluster/cloud write routes through the Write Gate. User approval does not replace `MODE: EXECUTE`.
- **Git & Credential Hygiene (R-08, R-28)**: Git inspection is read-only; never read credential/secret files for their values; reference paths only.

| Concern | Owner Skill | Boundary |
| :--- | :--- | :--- |
| Live production outage lifecycle, `SRE.log`, `incidents/<key>/`, `PIPELINE:` | [sre-incident-investigation](../sre-incident-investigation/SKILL.md) (L6) | L6 owns incident tracking and `SRE.log` (R-30..R-32). `k8s-networking-sre` supplies read-only Kubernetes networking expertise only and never writes `SRE.log` or `incidents/`. |
| Source-first vulnerability audits, CVE triage, container/IaC hardening, pen tests | [security-audit](../security-audit/SKILL.md) | `k8s-networking-sre` covers network isolation (`NetworkPolicy`, mTLS, TGW boundaries); hand off deep security audits to `security-audit`. |

---

## 3. Ten-Minute Triage Dispatcher (Six Symptom Families)

Layer stack bottom-to-top: **kernel shared pools (`conntrack`/BPF maps) -> cloud SG/ACL -> `NetworkPolicy` -> service mesh -> ingress/edge**. Capture live artifacts before theorizing.

| Symptom Family | First Read-Only Checks | Load Reference |
| :--- | :--- | :--- |
| **1. Everything failing / random across protocols** | `dmesg -T \| grep -iE 'conntrack\|nf_'`; `sysctl net.netfilter.nf_conntrack_{count,max}`; `dig @169.254.20.10 kubernetes.default.svc.cluster.local +time=2 +tries=1`; `kubectl get nodes -o wide`; `kubectl get events -A --field-selector reason=FailedCreatePodSandBox` | [00-triage-runbook-and-symptom-index.md](./references/00-triage-runbook-and-symptom-index.md), [01-packet-anatomy-mtu-conntrack.md](./references/01-packet-anatomy-mtu-conntrack.md), [03-coredns-nodelocal-dns.md](./references/03-coredns-nodelocal-dns.md) |
| **2. One service / namespace failing** | `kubectl get endpoints -n <ns> <svc>`; `kubectl get pods -n <ns> -o wide`; **Keystone pod-IP probe**: `kubectl exec -n <src-ns> <src-pod> -- curl -sv --max-time 5 http://<dst-pod-ip>:<port>/`; `kubectl get networkpolicy -n <ns> -o yaml` | Keystone `200` -> [03](./references/03-coredns-nodelocal-dns.md) / [01](./references/01-packet-anatomy-mtu-conntrack.md) / [04](./references/04-ingress-nginx-tls-gateway-api.md); `timeout` -> [06](./references/06-network-policy-zero-trust.md); `refused` -> app/readiness |
| **3. Cross-node or cross-region only** | `kubectl get pod -o wide`; node `tcpdump -ni eth0 udp port 4789 and host <dst-node> -c 5`; cloud ACL/route-table query; `ip route` | [02-cni-calico-cilium-vpc-cni.md](./references/02-cni-calico-cilium-vpc-cni.md), [08-multicluster-transit-gateway.md](./references/08-multicluster-transit-gateway.md) |
| **4. External dependency only** | `dig +stats <partner-domain>`; `kubectl get networkpolicy -n <ns> -o yaml \| grep -A8 ipBlock`; `ping -M do -s 1422 -c 2 <partner-ip>` | [03-coredns-nodelocal-dns.md](./references/03-coredns-nodelocal-dns.md), [06-network-policy-zero-trust.md](./references/06-network-policy-zero-trust.md), [01-packet-anatomy-mtu-conntrack.md](./references/01-packet-anatomy-mtu-conntrack.md) |
| **5. TLS / edge traffic only** | `openssl s_client -connect <host>:443 -servername <host> </dev/null 2>/dev/null \| openssl x509 -noout -dates`; `nginx -T \| grep -A2 ssl_certificate`; controller error/reload logs; `kubectl get certificate -A` | [04-ingress-nginx-tls-gateway-api.md](./references/04-ingress-nginx-tls-gateway-api.md) |
| **6. Service mesh suspected** | `istioctl proxy-status` -> `istiod` health -> `istioctl proxy-config secret <pod>` -> access-log peer principal -> `PeerAuthentication` -> `chronyc tracking` | [05-service-mesh-envoy-ambient.md](./references/05-service-mesh-envoy-ambient.md) |

---

## 4. Fast Symptom Index Router (Full 28-Row Table in Reference 00)

- Small requests pass, large payloads hang after TLS handshake -> [01-packet-anatomy-mtu-conntrack.md](./references/01-packet-anatomy-mtu-conntrack.md) (MTU/PMTUD black hole)
- `nf_conntrack: table full, dropping packet` -> [01-packet-anatomy-mtu-conntrack.md](./references/01-packet-anatomy-mtu-conntrack.md) + [03-coredns-nodelocal-dns.md](./references/03-coredns-nodelocal-dns.md)
- `ContainerCreating` with no pod-range IPs, UDP 4789 silent pair, or Cilium `datapath: uninitialized` -> [02-cni-calico-cilium-vpc-cni.md](./references/02-cni-calico-cilium-vpc-cni.md)
- `SERVFAIL` (loop/API sync), `NXDOMAIN` burst (`ndots:5`), slow external DNS, NodeLocal rollout -> [03-coredns-nodelocal-dns.md](./references/03-coredns-nodelocal-dns.md)
- `502`/`504`/`413`, expired cert, `/apifoo` prefix over-match, host+path conflict, "nothing changed" `nginx -t` -> [04-ingress-nginx-tls-gateway-api.md](./references/04-ingress-nginx-tls-gateway-api.md)
- `503 RBAC: access denied`, `NOT SYNCED`, plaintext refused under `STRICT`, ambient L7 waypoint gap -> [05-service-mesh-envoy-ambient.md](./references/05-service-mesh-envoy-ambient.md)
- Silent egress/ingress timeout (Rule 5), DNS hole on default-deny, stale partner `ipBlock`, VPC CNI gap -> [06-network-policy-zero-trust.md](./references/06-network-policy-zero-trust.md)
- Real-time drop verdicts (`cilium monitor`, Hubble), XDP/`tc`/`bpftool`/`bpftrace`, stale BPF policy map -> [07-ebpf-packet-tracing.md](./references/07-ebpf-packet-tracing.md)
- Cross-region node ping works while pod-to-pod times out, TGW MTU `8500`, BDP/RTT math -> [08-multicluster-transit-gateway.md](./references/08-multicluster-transit-gateway.md)

---

## 5. Standing Alert Thresholds Summary (14 Rules)

Conntrack `>= 80%` (`15 m`) · BPF CT map `>= 80%` (`15 m`) · NodeLocal hit rate `< 80%` (`10 m`) · CoreDNS p99 `> 150 ms` (`5 m`) · Zero endpoints `> 60 s` · Ingress 5xx `> 1%` (`5 m`) or `100%` (`2 m`) · `nginx -t`/reload error (`5 m`) · Cert `notAfter < 14 d` · VPC CNI free pod IPs `< 15%` · Cross-region canary `2` fails · Missing VPC route (`5 m` diff) · Cilium `datapath != initialized` · Proxy `NOT SYNCED` (`5 m`) · Tier-1 per-node canary `3` fails. Full specs in [10-synthetic-checks-and-alerts.md](./references/10-synthetic-checks-and-alerts.md).

---

## 6. Reference Catalog (Load Progressively by Active Layer)

- [references/00-triage-runbook-and-symptom-index.md](./references/00-triage-runbook-and-symptom-index.md) — 28-row Symptom Index, 6-family triage runbook, Fig 10.1, incident procedure & checklist
- [references/01-packet-anatomy-mtu-conntrack.md](./references/01-packet-anatomy-mtu-conntrack.md) — 4 packet paths, 5 kill modes, worked MTU ladder, Figs 1.1–1.2
- [references/02-cni-calico-cilium-vpc-cni.md](./references/02-cni-calico-cilium-vpc-cni.md) — Calico/Cilium/Cloud CNIs, IP exhaustion, datapath drops, Figs 2.1–2.2
- [references/03-coredns-nodelocal-dns.md](./references/03-coredns-nodelocal-dns.md) — 5-hop DNS path, Corefile, `dig`, Modes 1–5, `:9153`/`:9253` metrics, NodeLocal rollout, 2 p.m. scenario, Figs 3.1–3.2
- [references/04-ingress-nginx-tls-gateway-api.md](./references/04-ingress-nginx-tls-gateway-api.md) — Ingress-NGINX, TLS triad, path conflicts, 4xx/502/504, `nginx -t` reload gate, Gateway API, Figs 4.1–4.2
- [references/05-service-mesh-envoy-ambient.md](./references/05-service-mesh-envoy-ambient.md) — Sidecar vs ambient, mTLS checkpoints, `STRICT` batch-job scenario, 6-rung ladder, Figs 5.1–5.2
- [references/06-network-policy-zero-trust.md](./references/06-network-policy-zero-trust.md) — 7 semantics, default-deny + DNS template, CNI enforcement, 5-step workflow, two-act `payments` seal, Figs 6.1–6.2
- [references/07-ebpf-packet-tracing.md](./references/07-ebpf-packet-tracing.md) — BPF maps, 4 hook families, live drop tracing, iptables fallback, correlation map, stale-map scenario, Figs 7.1–7.2
- [references/08-multicluster-transit-gateway.md](./references/08-multicluster-transit-gateway.md) — Two-region TGW topology, 4 discovery options, BDP/RTT math, 3-leg diagnostic, Figs 8.1–8.2
- [references/09-war-stories-and-failure-shapes.md](./references/09-war-stories-and-failure-shapes.md) — All 10 production war stories, Fig 9.1 matrix, 5 failure shapes & standing controls
- [references/10-synthetic-checks-and-alerts.md](./references/10-synthetic-checks-and-alerts.md) — 3 synthetic canary tiers, Fig 10.2, 4 probe rules, 14 alert thresholds, 90-day plan
- [references/11-command-cheatsheet-and-glossary.md](./references/11-command-cheatsheet-and-glossary.md) — Complete 10-section Appendix Command Cheat Sheet & 43-term Glossary

---

## 7. Read-Only Helper Scripts (`scripts/`, Python 3 Stdlib & POSIX Bash)

- **Triage Hub CLI**: [scripts/k8s_net_triage.py](./scripts/k8s_net_triage.py) ([triage_lib.py](./scripts/triage_lib.py)) — `route`, `cluster-check`, `endpoints`, `keystone-probe`, `capture`
- **DNS Triage CLI & Node Script**: [scripts/k8s_dns_triage.py](./scripts/k8s_dns_triage.py) ([dns_probe_lib.py](./scripts/dns_probe_lib.py)), [scripts/node_dns_capture.sh](./scripts/node_dns_capture.sh)
- **Packet Anatomy Node Script**: [scripts/node_packet_diag.sh](./scripts/node_packet_diag.sh)
- **CNI & IPAM Audit CLI**: [scripts/k8s_cni_audit.py](./scripts/k8s_cni_audit.py) ([cni_ipam_lib.py](./scripts/cni_ipam_lib.py)) — `detect`, `ipam-audit`, `cilium-check`, `eni-math`
- **eBPF & Drop-Counter Node Script**: [scripts/node_ebpf_trace.sh](./scripts/node_ebpf_trace.sh)
- **Ingress Audit CLI**: [scripts/k8s_ingress_audit.py](./scripts/k8s_ingress_audit.py) ([ingress_audit_lib.py](./scripts/ingress_audit_lib.py)) — `conflicts`, `reload-errors`, `tls-secrets`
- **Service Mesh Audit CLI**: [scripts/k8s_mesh_audit.py](./scripts/k8s_mesh_audit.py) ([mesh_audit_lib.py](./scripts/mesh_audit_lib.py)) — `proxy-status`, `peer-auth`, `rev-drift`, `health`
- **NetworkPolicy Audit CLI**: [scripts/k8s_netpol_audit.py](./scripts/k8s_netpol_audit.py) ([netpol_eval_lib.py](./scripts/netpol_eval_lib.py)) — `dns-hole`, `ipblocks`, `coverage`
- **Multi-Cluster Diagnostic CLI**: [scripts/k8s_mc_diag.py](./scripts/k8s_mc_diag.py) ([multicluster_lib.py](./scripts/multicluster_lib.py)) — `cidr-check`, `bdp`, `route-diff`, `three-leg`
