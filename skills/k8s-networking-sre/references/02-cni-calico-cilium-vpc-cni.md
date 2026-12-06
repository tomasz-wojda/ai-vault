# Chapter 2: CNI Architectures, IPAM Exhaustion & Datapath Drops


## CNI Architectures, Decision Framework & Diagrams

Source: *Kubernetes Networking & Troubleshooting in Production* (Sam Blackwood, 2026), Chapter 2 (*CNI Shootout: Calico vs. Cilium vs. Cloud Provider CNIs*, Figures 2.1 and 2.2).

---

## 1. The Four CNI Jobs & Protocol Reality

Every CNI performs exactly four core jobs (NetworkPolicy, L7, and observability are optional bolt-ons; incidents overwhelmingly stem from jobs 1–3):
1. **IPAM**: Assign a routable IP to every pod and reclaim it when the pod terminates.
2. **Pod wire-up**: Create the `veth` pair and initial routes when the container runtime calls `ADD`.
3. **Reachability**: Program routes (and encapsulation if overlaid) so every pod reaches every other pod.
4. **Egress**: Determine whether outbound internet traffic is SNATed (masqueraded) or exits with pod IP directly.

**Protocol mechanics**: CNI plugins live as binaries in `/opt/cni/bin`, configured by `.conflist` files in `/etc/cni/net.d` (e.g., `10-calico.conflist`). `kubelet` calls `ADD` / `DEL` / `GET` at sandbox create/destroy. A missing/corrupt plugin causes `FailedCreatePodSandBox: cni plugin not initialized` for **new pods only** while existing pods keep running. Audit config drift with `ls /etc/cni/net.d` on every node.

---

## 2. Three CNI Families Compared

### Calico (One Control Plane, Three Datapaths)
Control plane (`Felix` programming host state + `BIRD` for BGP) separated from datapath:
- **BGP mode**: Zero encapsulation, zero MTU loss, real pod IPs visible on underlay captures. Requires route-table control (TGW or direct ENI routes on AWS; unsupported on GKE managed routing).
- **IPIP mode**: IP protocol 4 encapsulation (`20`-byte overhead: `9000 -> 8980` or `1500 -> 1480`). Legacy; rarely chosen in 2026.
- **VXLAN mode (`prod-01` default)**: UDP `4789` encapsulation (`50`-byte overhead: `9000 -> 8950`). Works identically across clouds with no cloud routing integration; egress SNATed to node IP.
- Datapath default: grep-able `iptables` rules (also ships optional eBPF datapath).

### Cilium (eBPF Datapath by Default)
Attaches eBPF programs to `tc` hooks on host and pod netns, replacing `iptables` and kernel `conntrack` for in-cluster traffic (overlay VXLAN/GENEVE or native BGP):
- **Gains**: Kernel-level L7 policy (HTTP/gRPC/K8s labels) without sidecars; zero-sampling drop verdicts via `cilium monitor` / Hubble; BPF conntrack bypassing kernel table-full incidents.
- **Costs**: Kernel `5.x+` floor, BPF verifier interactions during kernel/Cilium upgrades ("quiet node" silent failure), and on-call mastery of `cilium` CLI / Hubble.

### Cloud Provider CNIs (No Overlay, Real IPAM Consequences)
- **AWS VPC CNI (`legacy-01`)**: Pod IPs are secondary ENI IPs -> zero overlay, zero MTU loss, no CNI SNAT, **per-pod security groups**.
  - **IPAM formula**: `ENIs × (IPv4s_per_ENI - 1) + 2`. Example (`m5.xlarge`): `4 × (15 - 1) + 2 = 58` pod IPs per node (~348 pods across 6 nodes before system headroom).
  - Density relief: **prefix delegation** (`/28` prefixes per ENI) or larger instance shapes.
- **GKE (VPC-native)**: Pod IPs allocated from dedicated subnet secondary IP ranges (no overlay). Exhausting a secondary range cannot be expanded in place on existing subnets—forces subnet migration.
- **Azure**: `kubenet` (overlay + SNAT) vs **Azure CNI** (VNet IPs, per-pod NSGs, same IPAM pressure as AWS VPC CNI; node NIC NSG edits can break pod egress like AWS ACLs).

**Core trade-off**: Cloud CNIs trade encapsulation complexity for IPAM complexity; overlay CNIs trade the reverse.

---

## 3. Figure 2.1 — Pod-to-Pod Flow Across Three CNIs

Reconstructed from `OEBPS/image/image-0-3.jpg` (Figure 2.1):

### Mermaid Representation

```mermaid
flowchart LR
    subgraph L1["LANE 1: Calico VXLAN (UDP 4789, MTU -50)"]
        P1A["pod 10.41.1.5"] --> E1["encap"] --> B1["[AMBER] UDP 4789 blocked"] --> D1["decap"] --> P1B["pod 10.41.2.9"]
    end
    subgraph L2["LANE 2: Calico BGP (no encap; pod CIDRs in VPC routes)"]
        P2A["pod"] --> R2A["VPC route tables (BGP/TGW)"] -->|"underlay"| R2B["VPC route tables (BGP/TGW)"] --> P2B["pod"]
    end
    subgraph L3["LANE 3: AWS VPC CNI (pod IP = ENI secondary IP)"]
        P3A["pod 10.48.1.7"] --> ENI3A["ENI + secondary IPs (per-pod SG)"] -->|"underlay"| ENI3B["ENI + secondary IPs (pod range 12/14 used)"] --> P3B["pod 10.48.1.21"]
    end
```

### ASCII Representation

```text
LANE 1: Calico VXLAN (UDP 4789, MTU -50)
[pod 10.41.1.5] -> (encap) ==== [!] UDP 4789 blocked ==== (decap) -> [pod 10.41.2.9]

LANE 2: Calico BGP (no encap; pod CIDRs in VPC routes)
[pod] -> [VPC route tables (BGP/TGW)] ---- underlay ---- [VPC route tables (BGP/TGW)] -> [pod]

LANE 3: AWS VPC CNI (pod IP = ENI secondary IP)
[pod 10.48.1.7] -> [ENI + secondary IPs + per-pod SG] -- underlay -- [ENI (pod range 12/14 used)] -> [pod 10.48.1.21]
```

---

## 4. Figure 2.2 — IP Exhaustion on AWS VPC CNI (`legacy-01`)

Reconstructed from `OEBPS/image/image-0-4.jpg` (Figure 2.2):

### Mermaid Representation

```mermaid
flowchart LR
    Pool["pod range 10.48.1.0/28 — 14/14 allocated (9 system + 3 billing + 2 AMBER wedged Terminating)"]
    Node["ip-10-48-1-21 (m5.xlarge) — ENI: 40+ free slots"]
    Scale["[AMBER] billing pod — ContainerCreating (scale 3 -> 12 replicas, 9 pods waiting)"]

    Pool --- Node
    Node --> Scale
```

### ASCII Representation

```text
+---------------------------------------+      +-------------------------------------+
| pod range 10.48.1.0/28: 14/14 FULL    |      | ip-10-48-1-21 (m5.xlarge)           |
|  [9 system pods]                      |------+  ENI: 40+ free slots                |
|  [3 billing pods]                     |      |  3 running billing pods             |
|  [2 AMBER wedged Terminating pods]    |      |  [!] ContainerCreating (9 waiting)  |
+---------------------------------------+      |      scale event: 3 -> 12 replicas  |
                                               +-------------------------------------+
```

---

## 5. Per-CNI Watch Metrics & Choosing Framework

### Leading Metrics Per CNI
- **AWS VPC CNI**: Free pod IPs per node (`aws-node` IPAM metrics), free subnet IPs, ENI-full events. Alert at `< 15%` headroom.
- **Calico VXLAN**: Per-node Felix health, `vxlan.calico` encapsulated traffic counters (sudden per-pair drop = ACL signature), etcd/KDD latency.
- **Calico BGP**: Automated advertised-vs-VPC route-table drift diff + `calicoctl node status` BGP session state.
- **Cilium**: Per-node BPF program load status (`datapath: initialized`), BPF CT map utilization (`>= 80%`), `cilium monitor` drop rate.

### CNI Decision Framework (Top-Down)
1. Need **per-pod cloud security groups** or NAT-free pod-IP egress + modest density (`< ~100` pods/node or budgeted instance size) -> **Cloud CNI** (wire `< 15%` IP headroom alert).
2. Need **L7 policy, zero-sampling drop observability, or eBPF datapath** + team owns kernel upgrades -> **Cilium**.
3. Need **broad cloud compatibility + grep-able `iptables` state** -> **Calico** (`BGP` if you control cloud route tables, `VXLAN` otherwise).
4. **Undecided** -> **Calico VXLAN** (lowest-regret default).
5. **Already deployed and hurting** -> Diagnose first; never re-platform to escape an undiagnosed IPAM arithmetic or observability gap.


---


## CNI Failure Modes, Upgrades, Field Notes & Checklist

Source: *Kubernetes Networking & Troubleshooting in Production* (Sam Blackwood, 2026), Chapter 2, Chapter 9 (War Story 2), and Appendix (*CNI (Chapter 2)*, *Capacity*).

---

## 1. Failure Mode 1: IP Exhaustion (AWS VPC CNI — `legacy-01` / War Story 2)

**Symptom**: Overnight scale `billing` `3 -> 12` replicas leaves 9 pods stuck in `ContainerCreating`:
```text
Warning  FailedCreatePodSandBox  kubelet  ... cni plugin: failed to assign an IP address to endpoint: no IP addresses available in pod range
```

### Three Causes (Check in Order)
1. **Density ceiling (ENI arithmetic)**: Single node exhausts its ENI IP slots (`58` on `m5.xlarge`) while subnet still has free IPs -> adding nodes or enabling prefix delegation fixes it.
2. **Leakage**: Pods wedged in `Terminating` (e.g., stuck finalizers after a botched drain) keep holding their pod IPs.
3. **Subnet starvation (`legacy-01` incident)**: Pod subnet `/28` holds only 14 usable IPs (9 system + 3 billing + 2 wedged `Terminating` = 14/14) even though ENIs report 40+ free slots -> adding a node draws from the same empty range and **does not help**.

### Diagnostic Sequence (Read-Only)
```bash
kubectl get pods -n billing
kubectl describe pod -n billing <pod> | tail -6
kubectl logs -n kube-system -l k8s-app=aws-node --tail=50 | grep -iE 'no IP|failed to assign'
# I0915 07:31:02 ipam.go:412] No free IPs for node ip-10-48-1-21, pool 10.48.1.0/28: 14/14 allocated

aws ec2 describe-subnets --filters "Name=subnet-id,Values=<subnet-id>" \
  --query 'Subnets[0].AvailableIpAddressCount'
# 0

aws ec2 describe-network-interfaces \
  --filters "Name=vpc-id,Values=<vpc-id>" "Name=attachment.instance-id,Values=<instance-id>" \
  --query 'NetworkInterfaces[*].{ENI:NetworkInterfaceId,IPs:PrivateIpAddresses[*].PrivateIpAddress}'
```

### Ordered Mitigations (Mutating — Require Confirmation)
1. **Un-wedge terminating pods**: Inspect/clear stuck finalizers (`kubectl delete pod --grace-period=0 --force` only as documented last resort).
2. **Widen the pod range**: Add larger secondary CIDRs (`/26` or `/24`) to pod subnets tagged `kubernetes.io/role=Pod` for `aws-node`.
3. **Relieve ENI ceiling** (when ENIs are full, not subnet): Add worker nodes or enable VPC CNI prefix delegation (`/28`) and roll nodes.
4. **Standing control**: Alert when free pod IPs per node `< 15%`.

---

## 2. Failure Mode 2: Packet Drops by Datapath

### A. Calico VXLAN — "The Silent Pair" (UDP 4789 Blocked)
**Symptom**: Traffic hangs only between pods on two specific nodes (looks intermittent due to scheduling).
```bash
kubectl exec -n shop <src-pod> -- curl -sv --max-time 5 http://<dst-pod-ip>:8080/health
kubectl get pods -o wide -n shop | grep -E 'web-frontend|api'
calicoctl node status                                             # both nodes report Felix OK
# On source node:
sudo tcpdump -ni eth0 udp port 4789 and host <dst-node-ip> -c 5   # 5 sends, 0 replies
aws ec2 describe-network-acls --filters "Name=association.subnet-id,Values=<subnet>" \
  --query 'NetworkAcls[0].Entries[?RuleAction==`allow`].{proto:Protocol,port:Port}'
# Missing UDP 4789 entry -> restore ACL rule and re-verify curl + tcpdump
```

### B. Calico BGP — Route Drift
**Symptom**: Traffic to one node's pod CIDR times out while the node appears Ready and healthy.
```bash
calicoctl node status -o wide | head                              # advertised subnets per node
aws ec2 describe-route-tables --route-table-ids <rtb-id> \
  --query 'RouteTables[0].Routes[?DestinationCidrBlock==`10.41.3.0/24`].{via:GatewayId,inst:InstanceId}'
# Empty or pointing to decommissioned instance -> drift confirmed; repair BGP/TGW propagation
```

### C. Calico — Node Flapping (`calico-node` Crash Loop)
Per-pod `/32` and remote `/24` routes drop from the host's main table. Check:
```bash
kubectl logs -n kube-system -l k8s-app=calico-node --tail=100
ip route | grep <pod-cidr-prefix>
```

### D. Cilium — "The Quiet Node" (`datapath: uninitialized`)
**Symptom**: Node is `Ready`, pods are `Running`, yet traffic silently drops with zero policy or kernel logs (caused by kernel drift, BPF verifier rejection, or drifted sysctl like `net.core.bpf_jit_enable=0`).
```bash
kubectl get nodes -o wide
kubectl exec -n kube-system <cilium-pod> -- cilium status --brief
# datapath: uninitialized   <-- smoking gun
kubectl exec -n kube-system <cilium-pod> -- cilium bpf ct list global | wc -l
# 0                         <-- eBPF not in the traffic path
kubectl logs -n kube-system -l k8s-app=cilium --tail=200 | grep -iE 'bpf|verifier|sysctl'
# W... sysctl net.core.bpf_jit_enable=0 (expected 1)
# E... Failed to load BPF program: verifier error...

# Fix (confirm first): restore sysctl (`sysctl -w net.core.bpf_jit_enable=1`), restart node Cilium pod, verify:
kubectl exec -n kube-system <cilium-pod> -- cilium status --brief | grep -E 'datapath|program'
# datapath: initialized
# program: installed (32 programs)
```
> Rollback rule: If a Cilium upgrade breaks the BPF datapath, roll back the Helm release first—debugging a broken BPF version in production means your drop observability is itself broken.

### E. CNI Daemon / Plugin Missing (Any CNI)
New pods fail with `FailedCreatePodSandBox: cni plugin not initialized` while existing pods keep working. Audit `/opt/cni/bin`, `ls /etc/cni/net.d`, CNI daemon logs, and `kubectl get events -A --field-selector reason=FailedCreatePodSandBox`.

---

## 3. Upgrades, Migrations, Field Notes & Checklist

- **Stage on one node first**: Capture cross-node and egress `tcpdump` before/after upgrading a single staging node.
- **IPAM seam on CNI migration**: Switching overlay <-> cloud CNI changes every pod IP; update all pinned partner allowlists, DNS records, and LB registrations in the same change window.
- **Per-pod SGs audit cost**: VPC CNI per-pod SGs multiply firewall rule surface by pod count—budget audit automation before enabling.

### Appendix CNI Cheat Sheet
```bash
calicoctl node status
ip route show vrf cali+
cilium status --brief
kubectl logs -n kube-system -l k8s-app=aws-node --tail=50
aws ec2 describe-subnets --query 'Subnets[].AvailableIpAddressCount'
ls /etc/cni/net.d
kubectl get events -A --field-selector reason=FailedCreatePodSandBox
```

### Chapter 2 Verification Checklist
- [ ] State all 4 CNI jobs (IPAM, wire-up, reachability, egress) and identify which failed.
- [ ] Explain Calico's 3 modes (BGP, IPIP, VXLAN) and the routing-control gate for BGP.
- [ ] Detect a Cilium quiet node (`cilium status --brief` + `cilium bpf ct list global | wc -l`).
- [ ] Walk VPC CNI IP exhaustion (`describe pod` -> `aws-node` logs -> `describe-subnets` -> `describe-network-interfaces`).
- [ ] Recite the CNI decision framework (per-pod SGs -> cloud CNI; L7/observability + kernel ownership -> Cilium; compatibility + iptables -> Calico).
- [ ] Distinguish cloud CNI IPAM pressure from overlay encapsulation complexity.
