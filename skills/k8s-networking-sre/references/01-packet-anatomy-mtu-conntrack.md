# Chapter 1: Packet Anatomy, Four Paths, MTU/PMTUD & Conntrack


## Four Kubernetes Packet Paths & Architecture Diagrams

Source: *Kubernetes Networking & Troubleshooting in Production* (Sam Blackwood, 2026), Chapter 1 (*The Anatomy of a Kubernetes Packet: From Pod to Outer Internet*, Figures 1.1 and 1.2).

---

## 1. Running Reference Cluster Baseline (`prod-01`)

| Parameter | `prod-01` Reference Value | Discovery Command on Live Cluster |
| :--- | :--- | :--- |
| Cluster / Region | EKS v1.30.x, AWS `eu-west-2` | `kubectl version && kubectl get nodes -o wide` |
| VPC CIDR / Nodes | `10.40.0.0/16`; 6× `m5.xlarge` (`10.40.1.10`–`10.40.1.15`) | `kubectl get nodes -o wide` |
| Pod CIDR | `10.41.0.0/16` (one `/24` per node, 256 pod IPs/node) | `kubectl get nodes -o jsonpath='{range .items[*]}{.metadata.name}: {.spec.podCIDR}{"\n"}{end}'` |
| Service CIDR | `10.42.0.0/16` | `kubectl get svc -n default kubernetes -o jsonpath='{.spec.clusterIP}'` |
| CNI / MTU | Calico v3.28 VXLAN; ENI MTU `9000`, Calico MTU `8950`, UDP `4789`, pod gw `169.254.1.1` | `ip link show` / `ip route` on worker node |
| `kube-proxy` | `iptables` mode (~400 Services) | `iptables -t nat -S \| grep KUBE-SERVICES \| head` |
| Example Workload | `shop/web-frontend` (`10.41.1.5` on `.10`), `shop/api` (`10.41.2.9` on `.11`), Service `shop-api` (`10.42.12.34:8080`) | `kubectl get pods,svc -n <ns> -o wide` |

---

## 2. The Four Packet Paths

### Path 1: Pod to Pod, Same Node
- Each pod lives in an isolated network namespace with `eth0`, connected to the host namespace via a `veth` pair.
- Calico sets the pod default gateway to `169.254.1.1`:
  ```bash
  kubectl exec -n shop web-frontend-7d9f4b6c8-x2k4p -- ip route
  # default via 169.254.1.1 dev eth0
  # 10.41.1.0/24 dev eth0 proto kernel scope link src 10.41.1.5
  ```
- Calico programs the host's **main** routing table directly (no VRF): one `/32` per local pod `cali*` interface, and one `/24` per remote node via `vxlan.calico`:
  ```bash
  ip route | grep 10.41.
  # 10.41.1.5 dev cali4d5f6a7b8c proto kernel scope link src 10.41.1.5
  # 10.41.1.7 dev calia2b3c4d5e6 proto kernel scope link src 10.41.1.7
  # 10.41.2.0/24 via 10.40.1.11 dev vxlan.calico onlink
  ```
- **Debugging invariant**: Same-node traffic never leaves the node, is never encapsulated, and is never NATed. Failure here is strictly inside one node's kernel or CNI state.

### Path 2: Pod to Pod, Across Nodes (VXLAN Overlay)
- Remote pod `/24` routes point to `vxlan.calico`, which wraps the original Ethernet frame inside **UDP port 4789** (50 bytes overhead) from source node IP to destination node IP.
- Two operational invariants:
  1. **MTU budget**: ENI `9000` - `50` VXLAN = `8950` inner MTU. Any intermediate hop at `1500` or `8500` (TGW/LB) creates a silent MTU black hole if PMTUD ICMP Type 3 is blocked.
  2. **Underlay dependency**: Cloud SG, subnet ACL, or route table dropping UDP `4789` breaks cross-node traffic while same-node traffic stays healthy.
- Contrast: Calico IPIP uses IP protocol 4 (`20` bytes overhead); Calico BGP advertises pod CIDRs natively with zero encapsulation.

### Path 3: Pod to a Service (`kube-proxy`)
- ClusterIPs are virtual; `kube-proxy` programs `nat` table chains on every node:
  `KUBE-SERVICES` -> `KUBE-SVC-<hash>` (probabilistic round-robin via `-m statistic --mode nth`) -> `KUBE-SEP-<hash>` (`DNAT --to-destination <pod-ip>:<port>`). Linux `conntrack` tracks the mapping so return packets un-DNAT.
  ```bash
  iptables -t nat -S | grep KUBE-SERVICES | head -2
  # -A KUBE-SERVICES -d 10.42.12.34/32 -p tcp -m comment --comment "shop/shop-api:https" -m tcp --dport 8080 -j KUBE-SVC-3R8XQ2K7L9M4T6Y1
  # -A KUBE-SERVICES ! -s 10.41.0.0/16 -m comment --comment "!kubernetes service traffic" -j KUBE-MARK-MASQ

  iptables -t nat -S | grep -E 'KUBE-SVC-3R8XQ2K7L9M4T6Y1|KUBE-SEP-4WQZ7T2N8B3K1P5D'
  # -A KUBE-SVC-3R8XQ2K7L9M4T6Y1 -m statistic --mode nth --probability 0.33333299999999998 -j KUBE-SEP-4WQZ7T2N8B3K1P5D
  # -A KUBE-SVC-3R8XQ2K7L9M4T6Y1 -m statistic --mode nth --probability 0.50000000000000000 -j KUBE-SEP-9Q2M7X4T1K8P5R3N
  # -A KUBE-SVC-3R8XQ2K7L9M4T6Y1 -j KUBE-SEP-7T5Y3U9I1O6P2A8S
  # -A KUBE-SEP-4WQZ7T2N8B3K1P5D -p tcp -m tcp -j DNAT --to-destination 10.41.1.7:8080
  ```
- **IPVS vs iptables**: IPVS scales better beyond thousands of Services and adds non-round-robin schedulers; iptables scales linearly but stays directly grep-able at ~400 Services.
- **Zero-endpoint invariant**: A Service with zero ready endpoints becomes a **black hole** (client sees timeout, not HTTP 503).

### Path 4: Pod to Outer Internet (Masquerade / SNAT)
- Pod CIDRs are non-routable externally. Calico SNATs outbound traffic leaving `eth0` for destinations outside `10.41.0.0/16` to the node's ENI IP (then AWS NAT Gateway SNATs to an Elastic IP):
  ```bash
  iptables -t nat -S | grep -iE 'cali|masquerade' | head -6
  # -A cali-OUTPUT -j cali-MASQ
  # -A cali-MASQ -m mark --mark 0x2/0x2 -j RETURN
  # -A cali-MASQ -o eth0 ! -d 10.41.0.0/16 -j MASQUERADE
  ```
- **Consequences**: Egress source IP equals node IP and changes on pod reschedule; backend client-IP audit logs record node IPs. Cloud CNIs (AWS VPC CNI) assign real ENI secondary IPs, eliminating CNI SNAT at the cost of IPAM pressure.

---

## 3. Figure 1.1 — The Four Packet Paths on `prod-01`

Reconstructed from `OEBPS/image/image-0-1.jpg` (Figure 1.1):

### Mermaid Representation

```mermaid
flowchart LR
    Internet["Internet / partner API"]
    BlackHole["[AMBER] MTU black hole (PMTUD blocked)"]
    Svc{"Service shop-api (10.42.12.34:8080)"}

    subgraph Node1["Node 1 (10.40.1.10)"]
        ENI1["ENI (MTU 9000)"]
        VX1["vxlan.calico"]
        FE["web-frontend (10.41.1.5)"]
        API1["shop-api (10.41.1.7)"]
        FE <-->|"(1) Path 1: same-node veth (no encap, no NAT)"| API1
        API1 -->|"(4) Path 4: egress SNAT to node IP"| ENI1
    end

    subgraph Node2["Node 2 (10.40.1.11)"]
        ENI2["ENI (MTU 9000)"]
        VX2["vxlan.calico"]
        API2["shop-api (10.41.2.9)"]
        VX2 --- API2
    end

    ENI1 --- BlackHole --- Internet
    FE -->|"(2) Path 2: cross-node (VXLAN encap)"| VX1
    VX1 -->|"UDP 4789"| VX2
    FE -->|"(3) Path 3: via Service (kube-proxy DNAT)"| Svc
    Svc --> VX2
```

### ASCII Representation

```text
                                 [ Service shop-api ]
                                 [ 10.42.12.34:8080 ]
                                    ^            \
                                   / (3) DNAT     v
                 +----------------+-----+    +------------------------+
                 | Node 1 (10.40.1.10)  |    | Node 2 (10.40.1.11)    |
(Internet /      |  [ENI 9000]          |    |  [ENI 9000]            |
 partner API)<--[!]--vxlan.calico       |    |  vxlan.calico          |
   MTU black hole|   |  web-frontend    |====|===> shop-api 10.41.2.9 |
   (PMTUD blocked)   |  10.41.1.5       | (2) VXLAN                   |
                 |   |     | (1) veth   |    |     shop-api pod       |
                 |   |  shop-api        |    |                        |
                 |   |  10.41.1.7       |    |                        |
                 |   +--(4) SNAT egress-+    +------------------------+
                 +----------------------+
```

---

## 4. Figure 1.2 — The 6-Rung Diagnostic Ladder

Reconstructed from `OEBPS/image/image-0-2.jpg` (Figure 1.2):

### Mermaid Representation

```mermaid
flowchart TD
    R1["1. Reproduce with timing"] --> R2["2. Which path? (1-4)"]
    R2 --> R3["3. Enter the pod netns (crictl + nsenter)"]
    R3 --> R4["4. MTU probes (ping -M do -s 1422 / 1472)"]
    R4 --> R5["5. tcpdump at pod + node"]
    R5 --> R6["6. conntrack + routes (dmesg, iptables, ip route)"]
    R6 --> Done["Named fault -> fix -> verify"]
```

### ASCII Representation

```text
1. Reproduce with timing           --+
         |                           |
2. Which path?                       |
         |                           |
3. Enter the pod netns               |-- stop when a rung names the fault
         |                           |
4. MTU probes                        |
         |                           |
5. tcpdump at pod + node             |
         |                           |
6. conntrack + routes              --+
         |
         v
[FLAG] Named fault -> fix -> verify
```


---


## Five Packet Kill Modes, Worked MTU Ladder, Field Notes & Checklist

Source: *Kubernetes Networking & Troubleshooting in Production* (Sam Blackwood, 2026), Chapter 1, Chapter 9 (War Stories 1 & 4), and Appendix (*Getting eyes on the network*, *Services and kube-proxy*, *Capacity*).

---

## 1. Where Packets Die: Five Failure Modes

| # | Failure Mode | Exact Mechanism | Diagnostic Signature / Tell |
| :--- | :--- | :--- | :--- |
| 1 | **MTU black hole** | Jumbo frames on node ENI (`9000` / overlay `8950`) hit a `1500` or `8500` intermediate hop while inbound ICMP Type 3 (Fragmentation Needed) is blocked by SG/ACL. | TCP/TLS handshake succeeds, small requests pass, large response bodies hang until timeout (`curl -sv` completes `ServerHello`, then silence; `tcpdump` shows repeated TCP retransmits). |
| 2 | **Conntrack exhaustion** | High churn of short-lived NATed/DNATed flows (or DNS UDP/53 storm, Ch 3) fills `nf_conntrack_max`. | Kernel logs `nf_conntrack: table full, dropping packet`; random multi-protocol failures (DNS, HTTP 502s, metrics, control-plane). |
| 3 | **Route & CIDR mismatch** | Missing VPC subnet route, overlapping pod/VPC CIDR (treated as local and vanishes), or stale CNI pod-subnet route. | Perfect silent black hole with zero errors in logs. |
| 4 | **Hairpin traffic** | Pod calls its own Service ClusterIP, which DNATs back to the same pod; reverse-path checks or conntrack marks break silently. | Fails **intermittently by scheduling**—only when caller and chosen endpoint land on the same node/pod. |
| 5 | **Security group / ENI boundary** | On overlay CNIs, ENI SGs see **node IPs** (encapsulated or SNATed), never pod IPs. | SG rule allowing pod CIDR is a no-op; SG blocking inbound ICMP breaks PMTUD for every pod on that node. |

---

## 2. Worked Diagnostic Ladder: 2:47 a.m. Checkout MTU Black Hole

**Symptom**: Checkout returns 500s to payment partner; internal pod-to-pod ping works; `curl` hangs after TLS handshake.

```bash
# RUNG 1 — Reproduce with timing, not just status
kubectl exec -n shop web-frontend-7d9f4b6c8-x2k4p -- \
  curl -sv --max-time 10 https://api.partner.example/checkout
# * Trying 92.12.4.77:443...
# * Connected to api.partner.example (92.12.4.77) port 443
# * TLSv1.3 (OUT), TLS handshake: ClientHello
# * TLSv1.3 (IN), TLS handshake: ServerHello
# * ... handshake completes, then silence until --max-time fires

# RUNG 2 — Enter the pod's network namespace from the host node
NODE=$(kubectl get pod -n shop web-frontend-7d9f4b6c8-x2k4p -o jsonpath='{.spec.nodeName}')
kubectl debug node/"$NODE" -it --image=registry.k8s.io/busybox:1.36
# Inside node debug shell:
crictl ps | grep web-frontend
# 4f2a9c1d...   6h   web-frontend   Running
PID=$(crictl inspect 4f2a9c1d | jq -r .info.pid)
nsenter -t "$PID" -n sh

# RUNG 3 — Size the problem with Don't-Fragment (-M do) path-MTU probes inside pod netns
ping -M do -s 1422 -c 2 10.40.1.10        # 1450-byte frame (1422 + 28 IP/ICMP): passes
# 64 bytes from 10.40.1.10: icmp_seq=1 ttl=64 time=0.041 ms

ping -M do -s 1472 -c 2 92.12.4.77        # 1500-byte frame: internal hop returns PMTUD
# From 10.40.1.10 icmp_seq=1 Frag needed and MF set (MTU = 8950)

ping -M do -s 1472 -c 2 8.8.8.8           # 1500-byte frame to internet: silent black hole
# ... no reply, no error. 100% packet loss.

# RUNG 4 — Watch the wire on node eth0 to confirm TCP retransmission loop
tcpdump -ni eth0 host 92.12.4.77 and port 443 -c 12
# 14:02:11.412 IP 10.40.1.10.51234 > 92.12.4.77.443: Flags [P.], seq 1:1448, ack 1, win 257
# 14:02:12.413 IP 10.40.1.10.51234 > 92.12.4.77.443: Flags [P.], seq 1448:2896, ack 1   (retransmit)
# 14:02:14.414 IP 10.40.1.10.51234 > 92.12.4.77.443: Flags [P.], seq 1448:2896, ack 1   (retransmit)

# RUNG 5 — Fix missing inbound ICMP Type 3 (SG + subnet ACL) and verify (MUTATING — confirm first)
aws ec2 authorize-security-group-ingress --group-id sg-0a1b2c3d4e5f60718 \
  --protocol icmp --port 3 --cidr 0.0.0.0/0
# (Plus matching inbound ICMP Type 3 rule on the subnet NACL; or cap egress route MTU / rollback MTU 9000)

kubectl exec -n shop web-frontend-7d9f4b6c8-x2k4p -- \
  curl -s --max-time 10 -o /dev/null -w '%{http_code} %{time_total}s\n' https://api.partner.example/checkout
# 200 0.312s
```

---

## 3. War Story Takeaways (Chapter 9 Stories 1 & 4)

- **Story 1 (Jumbo-frame handshake)**: "It works from my laptop" (90 ms office path, MTU 1500) is a false lead that hides pod-path MTU bugs. Treat ENI/CNI MTU changes with CIDR-level change control including inbound ICMP Type 3 verification.
- **Story 4 (Conntrack table full)**: Cordoning one node only moves retry-storm churn to other nodes. Always check `dmesg | grep -i conntrack` on the busiest node first, stop retry/DNS churn before resizing `nf_conntrack_max`, and alert at `>= 80%` utilization per node.

---

## 4. Appendix Cheat Sheet (Network Eyes, Services, Capacity)

```bash
kubectl get pod -n <ns> <pod> -o jsonpath='{.spec.nodeName}'
kubectl debug node/<node> -it --image=nicolaka/netshoot
PID=$(crictl inspect <ctr-id> | jq -r .info.pid) && nsenter -t "$PID" -n sh
ip route && cat /etc/resolv.conf
tcpdump -ni eth0 host <ip> -c 20
tcpdump -ni eth0 udp port 4789 and host <peer-node> -c 5
ping -M do -s 1422 -c 2 <ip>   # 1450B frame  |  -s 1472 = 1500B frame
dmesg -T | grep -iE 'conntrack|nf_|mtu' | tail -30
kubectl get endpoints -n <ns> <svc>
iptables -t nat -S | grep KUBE-
iptables -t nat -L KUBE-SEP-<hash> -n
curl -sv --max-time 5 http://<clusterip>:<port>
sysctl net.netfilter.nf_conntrack_count net.netfilter.nf_conntrack_max
```

---

## 5. Field Notes & Chapter 1 Verification Checklist

- `kubectl debug node/<node>` runs with host networking and full node privilege: gate behind break-glass RBAC and prefer `crictl`/`nsenter` over installing tools into production images.
- `ip route` on the node and `dmesg -T | tail -50` are the two fastest, most under-used node artifacts.
- Never build partner firewall allowlists or billing logic on app-logged client IPs behind SNAT masquerade—egress IPs shift on every reschedule.

### Checklist
- [ ] Name all four packet paths (same-node `veth`, cross-node VXLAN UDP 4789, Service `kube-proxy` DNAT, egress SNAT masquerade).
- [ ] Run the 6-rung diagnostic ladder: timing repro -> path ID -> netns entry -> MTU probes -> `tcpdump` at pod & node -> conntrack/routes.
- [ ] Recognize all five kill modes: MTU black hole, conntrack full, route/CIDR mismatch, hairpin, SG/ICMP gaps.
- [ ] Explain why egress IP = node IP under masquerade and why SG rules allowing pod CIDR are no-ops for overlay CNIs.
- [ ] Read `iptables -t nat -S | grep KUBE-` and node `ip route` outputs fluently.
