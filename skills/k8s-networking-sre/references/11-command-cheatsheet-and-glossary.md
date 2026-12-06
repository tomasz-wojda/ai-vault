# Consolidated Command Cheat Sheet (Appendix) & Networking Glossary

Source: *Kubernetes Networking & Troubleshooting in Production* (Sam Blackwood, 2026), Appendix (*The Consolidated Command Cheat Sheet*, `xhtml-0-15`) and Glossary (`xhtml-0-16`).

---

## Part 1: Consolidated Command Cheat Sheet (All 10 Sections)

Commands assume a configured `kubectl` context and, where noted, a node shell (`kubectl debug node/<node> -it --image=registry.k8s.io/busybox:1.36` or `nicolaka/netshoot`) or `crictl`/`nsenter` into a pod network namespace.

### 1. Getting Eyes on the Network (All Spokes)
| Question | Command |
| :--- | :--- |
| Which node is a pod on? | `kubectl get pod -n <ns> <pod> -o jsonpath='{.spec.nodeName}'` |
| Enter a pod's netns (on node) | `PID=$(crictl inspect <ctr-id> \| jq -r .info.pid) && nsenter -t "$PID" -n sh` |
| Pod's routing & DNS view (in netns) | `ip route && cat /etc/resolv.conf` |
| Capture at pod `eth0` (in netns) | `tcpdump -ni eth0 host <ip> -c 20` |
| Capture VXLAN at node interface | `tcpdump -ni eth0 udp port 4789 and host <peer-node> -c 5` |
| Path-MTU probe | `ping -M do -s 1422 -c 2 <ip>` (1450-byte frame) · `-s 1472` (1500-byte frame) |
| Kernel complaints | `dmesg -T \| grep -iE 'conntrack\|nf_\|mtu' \| tail -30` |

### 2. DNS (`references/03-coredns-nodelocal-dns.md` — Chapter 3)
```bash
dig @169.254.20.10 <name> +stats +time=2 +tries=1                          # through NodeLocal
dig @10.42.0.10 <name> +stats +time=2 +tries=1                             # cluster DNS Service (bypasses NodeLocal)
dig @<coredns-node-ip> -p 53 <name> +stats +time=2 +tries=1                # specific CoreDNS replica (host network)
dig +short <external> && dig +short <external>.                            # expose ndots multiplier
kubectl port-forward -n kube-system svc/coredns 9153:9153 && curl -s localhost:9153/metrics
curl -s localhost:9253/metrics                                             # inside NodeLocal pod
```

### 3. Services and `kube-proxy` (`references/01-packet-anatomy-mtu-conntrack.md` / `references/04-ingress-nginx-tls-gateway-api.md` — Chapters 1, 4)
```bash
kubectl get endpoints -n <ns> <svc>                                        # ready-endpoint truth (0 = empty upstream)
iptables -t nat -S | grep KUBE-                                            # DNAT chain per Service
iptables -t nat -L KUBE-SEP-<hash> -n                                      # per-endpoint NAT rules
curl -sv --max-time 5 http://<clusterip>:<port>                            # timeout (black hole) vs refused
```

### 4. Ingress (`references/04-ingress-nginx-tls-gateway-api.md` — Chapter 4)
```bash
openssl s_client -connect <host>:443 -servername <host> </dev/null 2>/dev/null | openssl x509 -noout -dates
kubectl exec -n ingress-nginx <ctrl> -- nginx -T 2>/dev/null | grep -A2 ssl_certificate
kubectl exec -n ingress-nginx <ctrl> -- nginx -t                           # compile gate
kubectl logs -n ingress-nginx deploy/ingress-nginx-controller --tail=100 | grep -iE 'error|reload|upstream'
kubectl get ingress -A -o json | jq -r '.items[] | .spec.rules[]? | .host as $h | .http.paths[]? | "\($h)\(.path)"' | sort | uniq -d
```

### 5. Service Mesh (`references/05-service-mesh-envoy-ambient.md` — Chapter 5)
```bash
istioctl proxy-status                                                      # sync state (sidecars and ztunnels)
istioctl proxy-config secret <pod>                                         # workload cert expirations
istioctl x verify                                                          # config validity against current mode
kubectl get peerauthentication -A                                          # STRICT/PERMISSIVE scope inventory
curl localhost:15020/stats                                                 # inside sidecar pod: Envoy stats
```

### 6. NetworkPolicy (`references/06-network-policy-zero-trust.md` — Chapter 6)
```bash
kubectl get networkpolicy -A -o yaml                                       # full corpus for both-sides arithmetic
kubectl exec -n kube-system <cilium-pod> -- cilium monitor --type drop -l drop
cilium bpf events list                                                     # historical drops
curl -sv --max-time 5 http://<dst-pod-ip>:<port>                           # keystone pod-IP probe from source pod
```

### 7. eBPF (`references/07-ebpf-packet-tracing.md` — Chapter 7)
```bash
tc -s filter show dev <if> ingress                                         # per-program counters including drops
bpftool prog show && bpftool map show && bpftool map dump id <id>          # program and map state
cilium bpf ct list global | wc -l                                          # BPF conntrack fill
bpftrace -e 'kprobe:nf_conntrack_confirm { @f = count(); }'                # kernel flow-creation rate
bpftrace -e 'tracepoint:sk_skb:sk_skb_drop { printf("if=%d reason=%d\n", args->ifindex, args->reason); }'
```

### 8. CNI (`references/02-cni-calico-cilium-vpc-cni.md` — Chapter 2)
```bash
calicoctl node status                                                      # Calico Felix/BGP state
ip route show vrf cali+                                                    # overlay routing truth
cilium status --brief                                                      # Cilium datapath initialized?
kubectl logs -n kube-system -l k8s-app=aws-node --tail=50                  # VPC CNI IPAM events
aws ec2 describe-subnets --query 'Subnets[].AvailableIpAddressCount'       # subnet IP headroom
ls /etc/cni/net.d                                                          # per-node CNI config audit
```

### 9. Multi-Cluster (`references/08-multicluster-transit-gateway.md` — Chapter 8)
```bash
aws ec2 describe-transit-gateway-attachments --filters Name=state,Values=available
aws ec2 describe-route-tables --route-table-ids <rtb> --query 'RouteTables[0].Routes'
ping -c 3 <remote-node-ip>                                                 # underlay test
curl -sv --max-time 5 http://<remote-pod-ip>:<port>                        # overlay / pod-CIDR test
dig +short <peer-ingress-internal-name>                                    # private-zone DNS resolve
```

### 10. Capacity (`references/01-packet-anatomy-mtu-conntrack.md` / `references/03-coredns-nodelocal-dns.md` / `references/00-triage-runbook-and-symptom-index.md` — Chapters 1, 3, 9, 10)
```bash
sysctl net.netfilter.nf_conntrack_count net.netfilter.nf_conntrack_max     # kernel conntrack fill
conntrack -L -p udp --dport 53 | wc -l                                     # DNS share of conntrack table
kubectl top pods -n kube-system -l k8s-app=kube-dns                        # CoreDNS load
kubectl get events -A --field-selector reason=FailedCreatePodSandBox       # CNI-level failures
```

---

## Part 2: Kubernetes Networking Glossary (43 Terms)

- **ACME**: Automated Certificate Management Environment; protocol `cert-manager` uses with Let's Encrypt to obtain and renew certificates (`HTTP-01`, `DNS-01`).
- **ALB**: Application Load Balancer; L7 load balancer in front of `ingress-nginx` on `prod-01` (Ch 4).
- **BGP**: Border Gateway Protocol; routing protocol Calico BGP mode uses to advertise pod subnets into cloud route tables (Ch 2).
- **BDP**: Bandwidth-Delay Product; TCP buffer size needed to fill a high-RTT pipe for cross-region bulk transfers (Ch 8).
- **CIDR**: Classless Inter-Domain Routing (`10.41.0.0/16`); non-overlapping CIDRs across clusters are a multi-cluster precondition (Ch 8).
- **CNI**: Container Network Interface; plugin interface kubelet uses to wire a pod's network namespace (Ch 2).
- **conntrack**: Connection tracking; Linux kernel per-flow table backing NAT/DNAT. `table full` drops random new flows across all protocols (Ch 1, 3, 9).
- **CoreDNS**: Cluster DNS server; answers in-cluster names from an in-memory API sync and forwards external names upstream (Ch 3).
- **DNAT / SNAT**: Destination / Source Network Address Translation; `kube-proxy` DNATs Service traffic to endpoints; CNI SNATs pod egress to node IP (Ch 1, 4).
- **eBPF**: Extended Berkeley Packet Filter; sandboxed kernel programs with maps attached to network and trace hooks (Ch 7).
- **EKS**: Amazon Elastic Kubernetes Service; managed control plane hosting `prod-01`, `prod-02`, `mesh-01`, and `legacy-01`.
- **ENI**: Elastic Network Interface; cloud node NIC whose MTU, security groups, and (on VPC CNI) secondary IPs govern pod capacity and egress (Ch 1, 2).
- **FQDN**: Fully Qualified Domain Name; name with trailing dot skipping stub-resolver search-path expansion (Ch 3).
- **GA**: AWS Global Accelerator; anycast frontend steering users to the nearest region's ingress (Ch 8).
- **hairpin**: Pod traffic to its own Service ClusterIP that DNATs back to the same pod; classic silent-failure path (Ch 1).
- **Hubble**: Cilium's flow-observability layer (relay, CLI, UI) over eBPF datapath events (Ch 7).
- **IPIP**: IP-in-IP encapsulation; legacy Calico overlay (IP proto 4, 20-byte overhead), superseded by VXLAN (Ch 2).
- **IPAM**: IP Address Management; CNI responsibility for allocating and reclaiming pod IPs (Ch 2).
- **IPVS**: IP Virtual Server; kernel load-balancer alternative to `kube-proxy` iptables mode (Ch 1).
- **istiod**: Istio control plane providing workload CA and xDS configuration server for sidecars and `ztunnel`s (Ch 5).
- **KDD**: Kubernetes Datastore Driver (etcd) for Calico policy and node state (Ch 2).
- **LB**: Load Balancer (ALB at L7, NLB at L4 on AWS) (Ch 1, 4).
- **mTLS**: Mutual TLS; both endpoints present certificates keyed on SPIFFE identity (Ch 5).
- **MTU**: Maximum Transmission Unit (`prod-01`: ENI 9000, Calico overlay 8950, TGW 8500); mismatches cause silent black holes (Ch 1, 8, 9).
- **NodeLocal DNSCache**: Per-node DNS DaemonSet on `169.254.20.10` deduplicating queries and breaking node-scoped DNS correlation (Ch 3).
- **NetworkPolicy**: Kubernetes pod-level firewall declaration enforced by the CNI (Ch 6).
- **NXDOMAIN**: DNS status meaning the exact queried name does not exist; bursts for search-domain variants signal `ndots:5` (Ch 3).
- **PDB**: PodDisruptionBudget; guardrail preventing manual/voluntary scale-to-zero while workloads are under-replicated (Ch 9, 10).
- **PMTUD**: Path MTU Discovery; ICMP Type 3 mechanism discovering largest supported frame size; blocked PMTUD causes silent black holes (Ch 1, 8).
- **RTT**: Round-trip time (illustrative: `prod-01 <-> prod-02` ~75 ms; office <-> `eu-west-2` ~90 ms) (Ch 1, 8).
- **SG**: Security Group; stateful ENI firewall seeing node IPs (never pod IPs on overlay CNIs) (Ch 1, 6, 8).
- **sidecar**: Per-pod mesh proxy (`istio-proxy`/Envoy) terminating mTLS and enforcing L7 policy at pod boundary (Ch 5).
- **SNI**: Server Name Indication; TLS ClientHello hostname selecting the ingress server block (Ch 4).
- **SPIFFE**: Workload identity standard used by service meshes (`spiffe://cluster.local/ns/<ns>/sa/<sa>`) (Ch 5).
- **TGW**: AWS Transit Gateway connecting multi-region cluster VPCs (Ch 8).
- **TLS**: Transport Layer Security terminated at ingress (edge) or mesh proxy (east-west) (Ch 4, 5).
- **VRF**: Virtual Routing and Forwarding; separate Linux routing tables per domain (note: Calico programs the main routing table directly rather than using VRFs) (Ch 1).
- **VPC**: Virtual Private Cloud hosting a cluster's node CIDR (`10.40.0.0/16` on `prod-01`) (Ch 1, 2).
- **VXLAN**: Virtual Extensible LAN; Calico overlay encapsulation on `prod-01` (UDP 4789, 50-byte overhead) (Ch 1, 2).
- **waypoint**: Opt-in L7 Envoy proxy in Istio ambient mode (Ch 5).
- **xDS**: Envoy dynamic configuration protocol (listeners, clusters, routes, secrets) served by `istiod` (Ch 5).
- **XDP**: eXpress Data Path; earliest eBPF hook at the NIC driver before `sk_buff` allocation (ingress only) (Ch 7).
- **ztunnel**: Per-node L4 mTLS daemon in Istio ambient mode (Ch 5).
