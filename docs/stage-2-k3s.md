# Stage 2: k3s cluster

## Result
A 3-node k3s cluster (1 control plane, 2 workers), version pinned to `v1.37.3+k3s1`. All nodes are Ready, pods on different nodes reach each other, in-cluster DNS works, and pods reach the internet. The control plane is tainted so application pods run only on the workers. The cluster survived a clean stop and start of all three VMs.

## Decisions
| Decision | Choice | Reason |
|---|---|---|
| Distribution | k3s (not kubeadm) | kubeadm needs about 2 GB RAM per node, and the host has 9.6 GB for everything |
| Version | Pinned with `INSTALL_K3S_VERSION` | Repeatable installs |
| Ingress controller | Traefik, bundled with k3s | ingress-nginx was retired in March 2026 and gets no security fixes |
| LoadBalancer | k3s ServiceLB disabled | MetalLB replaces it in Stage 3 |
| Secrets encryption | Not enabled yet | Can be enabled later as a hardening step |
| Control plane | Tainted `NoSchedule` | The control plane is the tightest node (60-70% memory with nothing deployed). Exhausting it would take down the API server. |

## Install
Control plane (`k3s-cp`, 192.168.150.10), installer downloaded first and inspected, then run:

    INSTALL_K3S_VERSION='v1.37.3+k3s1' sh k3s-install.sh server \
      --disable servicelb --tls-san 192.168.150.10 --node-ip 192.168.150.10

Workers (`k3s-w1` .11, `k3s-w2` .12), same version, joined with the server URL and the node token (never printed or stored in this repo):

    INSTALL_K3S_VERSION='v1.37.3+k3s1' K3S_URL='https://192.168.150.10:6443' \
      K3S_TOKEN='<redacted>' sh k3s-install.sh agent --node-ip <worker-ip>

kubectl on the host reads `~/.kube/k3s-lab.yaml`, copied from `/etc/rancher/k3s/k3s.yaml` with the server address changed to `https://192.168.150.10:6443`. It holds admin credentials and is kept outside this repository.

Control-plane taint:

    kubectl taint nodes k3s-cp node-role.kubernetes.io/control-plane:NoSchedule

## Verification
- `kubectl get nodes`: three nodes Ready, all `v1.37.3+k3s1`, containerd 2.3.7-k3s1, kernel 6.8.0-155-generic.
- System pods Running: coredns, local-path-provisioner, metrics-server, traefik. Installer jobs (helm-install-*) Completed. No `svclb-*` pods, so ServiceLB is off.
- Network test with two busybox pods pinned to different workers:
  - pod to pod across nodes: 0% loss, 1.7-3.0 ms
  - `nslookup kubernetes.default.svc.cluster.local` resolved to 10.43.0.1 via CoreDNS (10.43.0.10)
  - pod to internet (1.1.1.1): 0% loss
- Each node has its own pod range (for example 10.42.0.0/24 on the control plane, 10.42.2.0/24 on k3s-w2).
- Restart test: all VMs stopped with `infra/stop-cluster.sh` and started with `infra/start-cluster.sh`. All nodes returned to Ready and the taint persisted. System pods restarted once, and Traefik twice.

## Measurements (`kubectl top`, several readings)
| Node | Memory | CPU |
|---|---|---|
| k3s-cp | 1120-1430 Mi (56-72%) | 258-453 m (12-22%) |
| k3s-w1 | 278-292 Mi (19%) | 41-250 m (2-12%) |
| k3s-w2 | 289-294 Mi (19-20%) | 51-54 m (2%) |

`free -h` right after joining: workers used about 380-400 Mi of 1.4 GiB (about 1.0-1.1 GiB available). The control plane used 948 Mi of 1.9 GiB (about 1.0 GiB available).

With the control plane tainted, the application budget is roughly 1.0 GiB per worker.

## Troubleshooting log
| Observation | Cause / finding | Outcome |
|---|---|---|
| `systemctl is-active ufw` printed `active` on all nodes | The service was running but the firewall was not enforcing (`ENABLED=no`, `Status: inactive`) | No change needed. `is-active` alone is not proof that a firewall is filtering. |
| `k3s-w1` joined, then disappeared from `kubectl get nodes` about 2 minutes later | Journal shows a clean agent stop, then the node object was removed. The agent binary and service were gone afterwards. The pattern matches the rollback commands being run. Not confirmed. | Re-joined with the same pinned version |
| `CIDRAssignmentFailed` event on `k3s-w2` | Transient. The node has a pod range and cross-node pod traffic works. | None |
| `InvalidDiskCapacity` warning at agent start | The kubelet log says image-filesystem stats were not initialised yet. Disk-pressure checks passed afterwards. | None |

## Known limitations
- Single control-plane node: no high availability. The cluster stops being manageable if `k3s-cp` is down.
- The join token reaches the installer through an environment variable, so it is briefly visible to other users on that VM. Acceptable on an isolated lab network.
- Spinning disk: pod start-up and image pulls are slow, and the k3s docs recommend SSDs.
- User `ubuntu` has passwordless sudo on all nodes.
