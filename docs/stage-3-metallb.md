# Stage 3: MetalLB (LoadBalancer addresses)

## Result
MetalLB v0.16.1 in layer-2 mode hands out addresses from 192.168.150.200-192.168.150.220. Traefik received 192.168.150.200 and answers HTTP 404 from the host (no routes yet). The address survives the loss of the node announcing it.

## Decisions
| Decision | Choice | Reason |
|---|---|---|
| Load balancer | MetalLB instead of the k3s built-in ServiceLB | Dedicated virtual IPs, automatic failover, two Services can share a port, closest to a cloud load balancer. ServiceLB would use less memory and is a valid fallback. |
| Install method | Downloaded manifest, inspected, applied from the local file | Same habit as for the k3s installer |
| Version | v0.16.1 (latest release at the time; 0.15 had lost security support) | |
| Mode | Layer 2 | Host and nodes share one virtual bridge, so no router changes are needed |
| Announcing nodes | Workers only (`nodeSelectors` on the L2Advertisement) | Initially `k3s-cp` was announcing `.200`. That sent all external traffic through the tightest node, and made a failover demo impossible. |

Manifest: `metallb-native.yaml` v0.16.1, SHA256 `bf25feebb7582ca7df845efd52ffbc2960d6cbf4cfc972f47fded9f788b67f0b`. Images: `quay.io/metallb/controller:v0.16.1` and `quay.io/metallb/speaker:v0.16.1` (only these two).

Configuration: `k8s/metallb/pool.yaml` (IPAddressPool `lab-pool` and L2Advertisement `lab-l2`). The installation manifest contains no configuration, so MetalLB stays idle until this is applied.

## Verification
- Traefik Service `EXTERNAL-IP` changed from `<pending>` to `192.168.150.200`.
- `curl http://192.168.150.200/` returns HTTP 404 (Traefik answering, no routes yet).
- The host's ARP table maps `.200` to the MAC of the announcing node (52:54:00:15:00:10 for k3s-cp before the fix, :12 for k3s-w2 after).

## Failover test
A monitor requested `http://192.168.150.200/` about every two seconds while `k3s-w2` (the announcing node) was powered off with `virsh destroy` (an instant power-off).
- The announcement moved to `k3s-w1`, and the host's ARP entry changed to w1's MAC (52:54:00:15:00:11).
- The monitor recorded 3 failed samples, from 01:44:12 to 01:44:18: an outage of about 6 seconds (sampling interval about 2 s, so the real value is roughly 4-8 s).
- `k3s-w2` was started again and returned to Ready. The MetalLB controller and w2's speaker restarted once. The announcement moved back to w2.
- Raw log: `docs/logs/stage-3-failover.txt`.

## Measurements
Memory, `free -m` ("available" is the meaningful column):
| Node | Used | Available |
|---|---|---|
| k3s-cp | 1091 MiB | 875 MiB |
| k3s-w1 | 448 MiB | 1014 MiB |
| k3s-w2 | 488 MiB | 975 MiB |

MetalLB pods (`kubectl top pods`): each speaker 20 MiB, controller 19 MiB, about 79 MiB cluster-wide.

`kubectl top nodes` showed about 250 MiB more per worker right after the install. That figure counts file cache from the image pulls, and I first misread it as MetalLB's cost. Per-pod numbers and `free` show the real footprint is far smaller.

Workload budget: about 1 GiB available per worker (2 GiB total). The control plane (875 MiB available, no swap) must not receive workloads.

## Troubleshooting log
| Observation | Cause / finding | Outcome |
|---|---|---|
| `k3s-cp` announced `.200` | The speaker tolerates the control-plane taint, so the control plane was eligible | Added `nodeSelectors` excluding the control plane. Announcement moved to a worker. |
| Event `AdditionalAssignFailed ... PreferDualStack` | The Service accepts IPv4 and IPv6, the pool has IPv4 only | Harmless. The IPv4 address was assigned. |
| Workers appeared to use 250 MiB more after the install | `kubectl top` working set includes cache. `free` and per-pod numbers showed about 80 MiB for MetalLB in total. | None. Use `free` in measurements. |
| `kubectl` errors `localhost:8080: connection refused` | `KUBECONFIG` was not exported in a new terminal | `export KUBECONFIG=~/.kube/k3s-lab.yaml` |

## Known limitations
- Layer 2 means one node announces each address, so all traffic for `.200` enters through one node. Failover is automatic, but there is no load distribution across nodes.
- Failover took about 6 seconds in one test (one run, 1 Hz sampling).
- Traefik runs as a single pod on the control plane. If that pod or node dies, `.200` keeps being announced but nothing answers. A second replica would add memory the workers do not have.
- The control plane has no spare memory for workloads (875 MiB available, no swap).
