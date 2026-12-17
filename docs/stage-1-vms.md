# Stage 1: VM host and cluster nodes

## Result
Three Ubuntu 24.04 VMs on a libvirt/KVM host, on a private NAT network, with fixed IPs. All nodes reach each other and the internet. Each node has a `clean-boot` snapshot.

## Host
| Item | Value |
|---|---|
| CPU | Intel i3-3227U (2 cores / 4 threads, VT-x enabled) |
| RAM | 9.6 GiB |
| Disk | Spinning HDD, 48 GB ext4 root (resized from 24 GB) |
| OS | Arch Linux (kernel 7.3.8) |
| Software | libvirt 12.10.0, QEMU 11.1.4, virt-install 5.1.0 |

`virt-host-validate qemu` passes (KVM, vhost-net, tun, cgroups). Only the IOMMU and secure-guest checks warn, and neither is needed here.

## Network (`infra/k3snet.xml`)
NAT network `k3snet`, subnet 192.168.150.0/24, bridge `virbr-k3s`.

| Node | IP | MAC |
|---|---|---|
| k3s-cp | 192.168.150.10 | 52:54:00:15:00:10 |
| k3s-w1 | 192.168.150.11 | 52:54:00:15:00:11 |
| k3s-w2 | 192.168.150.12 | 52:54:00:15:00:12 |

Dynamic DHCP range .50-.99. The block .200-.220 is kept free for MetalLB (Stage 3). The subnet avoids the k3s defaults for pods (10.42.0.0/16) and services (10.43.0.0/16).

## Storage (`infra/k3s-pool.xml`)
Directory pool `k3s` at `/var/lib/libvirt/k3s-pool`. A read-only base image (Ubuntu 24.04 cloud image, checksum verified) is shared by all VMs. Each VM disk is a thin qcow2 overlay backed by it. The base image must never be moved or modified.

## Nodes
| Node | vCPU | RAM | Disk |
|---|---|---|---|
| k3s-cp | 2 | 2 GB | 8 GB |
| k3s-w1 | 2 | 1.5 GB | 10 GB |
| k3s-w2 | 2 | 1.5 GB | 10 GB |

VMs are configured with cloud-init (`infra/cloud-init/*.template`): hostname, user `ubuntu`, SSH key only, password login disabled.

## Reproduce
1. Install qemu-base, libvirt, dnsmasq, virt-install. Enable `libvirtd.service`.
2. `virsh net-define infra/k3snet.xml`, then `net-start` and `net-autostart` for `k3snet`.
3. Define the pool from `infra/k3s-pool.xml`, then build and start it.
4. Download the Ubuntu 24.04 cloud image and verify its SHA256. Copy it into the pool as the read-only base.
5. Per node: render the templates (replace `__NODE__` and `__SSH_PUBLIC_KEY__`), create an overlay with `qemu-img create -b`, run `virt-install --import` with the node's MAC address.
6. Start and stop the cluster with `infra/start-cluster.sh` and `infra/stop-cluster.sh`.

## Baseline measurements (before k3s)
| Node | RAM used / total | Root disk |
|---|---|---|
| k3s-cp | 312 MiB / 1.9 GiB | 6.8 GB (5.1 GB free) |
| k3s-w1 | 312 MiB / 1.4 GiB | 8.7 GB (7.1 GB free) |
| k3s-w2 | 329 MiB / 1.4 GiB | 8.7 GB (7.1 GB free) |

Host with all three VMs running: about 5.9 GiB RAM available.

## Troubleshooting log
| Problem | Cause | Fix |
|---|---|---|
| `/dev/kvm` missing on the first laptop (i5 M540) | Kernel reported VMX not fully enabled (BIOS setting), and its RAM upgrade also failed | Moved the cluster to the i3-3227U laptop, where KVM works |
| Root partition only 24 GB | Not enough room for VM disks | Resized to 48 GB with GParted |
| libvirt `default` network inactive after install | Not started by default | `virsh net-start default` and `net-autostart default` |
| `libvirt` group had no effect | Group membership applies only after re-login | Used `sudo virsh` meanwhile |
| Image checksum FAILED | Download interrupted with Ctrl+C | Resumed with `curl -C -`, checksum then OK |
| `cp` could not find the image | The image was inside the repo subfolder, not `~/k3s-lab` | Located with `find`, used the real path |
| cloud-init files missing before `virt-install` | Commands were run in a different directory/shell | Recreated with `printf` in one terminal |
| First SSH attempt: "No route to host", no DHCP lease | VM was still booting (slow HDD) | Waited for boot; added a ping-wait loop |
| `qemu-img`: "Failed to get write lock" | The VM was already running on that disk | Verified with `virsh list` instead of recreating |
| `k3s-cp` found shut off unexpectedly | Cause not determined (host did not reboot) | Started it. Next time check `virsh domstate --reason` before starting |

## Known limitations
- The HDD is slow. First boots take minutes, and k3s recommends SSDs.
- VMs do not autostart. Use `infra/start-cluster.sh`.
- User `ubuntu` has passwordless sudo, which is acceptable for a lab and not for production.
- Base image integrity is checked with SHA256 only, not the GPG signature.
