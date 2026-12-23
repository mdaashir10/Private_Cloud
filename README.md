# Private_Cloud

A private cloud on a single laptop: three KVM virtual machines running a k3s Kubernetes cluster, with MetalLB load balancing, a hardened 3-tier URL shortener, autoscaling, network policies, monitoring, and on-demand public access through a Cloudflare quick tunnel.

This is a graded college project (Mini Project, Semester 5). It was built and verified one stage at a time, and every stage has its own write-up in `docs/`, including the problems that came up.

## Architecture

```mermaid
flowchart LR
  user["Browser on the LAN"] -->|HTTP| lb["MetalLB 192.168.150.200"]
  lb --> traefik["Traefik ingress"]
  net["Internet visitor"] -->|HTTPS| cf["Cloudflare edge, quick tunnel"]
  cfd["cloudflared pod, off by default"] -.->|outbound tunnel| cf
  cfd --> traefik
  traefik --> web["web: nginx x2"]
  web --> api["api: FastAPI x2 to x4, HPA"]
  api --> db[("PostgreSQL StatefulSet and volume")]
  graf["Grafana 192.168.150.201"] --> prom["Prometheus"]
  prom --> ksm["kube-state-metrics"]
  prom --> ne["node-exporter x3"]
  prom --> cad["kubelet cAdvisor x3"]
```

Network policies allow only: Traefik to web, web to api, api to db, and DNS. Everything else in the `shortener` namespace is denied.

## Hardware and software
| Item | Value |
|---|---|
| Host | Intel i3-3227U (2 cores, 4 threads), 9.6 GiB RAM, spinning HDD, Arch Linux |
| Virtualization | KVM with libvirt 12.10.0 and QEMU 11.1.4 |
| VMs | Ubuntu 24.04 LTS cloud images: `k3s-cp` (2 vCPU, 2 GB, control plane), `k3s-w1` and `k3s-w2` (2 vCPU, 1.5 GB each) |
| Kubernetes | k3s v1.37.3+k3s1 (Flannel, CoreDNS, metrics-server, Traefik, local-path storage) |
| Load balancer | MetalLB v0.16.1, layer 2, pool 192.168.150.200 to 192.168.150.220 |
| Application | FastAPI, PostgreSQL 17, nginx (unprivileged), all pinned by tag and digest |
| Monitoring | Prometheus v3.13.7 (LTS line), Grafana 13.3.3, kube-state-metrics v2.21.0, node-exporter v1.13.1 |
| External access | cloudflared 2026.12.2 (Cloudflare quick tunnel) |

## Network
| Address | Purpose |
|---|---|
| 192.168.150.0/24 | VM network `k3snet` (NAT, bridge `virbr-k3s`), gateway 192.168.150.1 |
| .10 / .11 / .12 | `k3s-cp` / `k3s-w1` / `k3s-w2` (fixed by MAC reservation) |
| .200 | Traefik (the application) |
| .201 | Grafana |
| 10.42.0.0/16, 10.43.0.0/16 | Pod and Service ranges (k3s defaults) |

## Repository layout
| Path | Content |
|---|---|
| `infra/` | libvirt network and pool definitions, cloud-init templates, `start-cluster.sh` and `stop-cluster.sh` |
| `app/` | `api` (FastAPI), `frontend` (nginx and a static page), `db` (schema) |
| `k8s/metallb/`, `k8s/shortener/`, `k8s/monitoring/`, `k8s/tunnel/` | Kubernetes manifests, numbered in apply order |
| `docker-compose.yml` | The same three tiers for local testing |
| `tools/loadtest.py` | A small standard-library load generator |
| `docs/` | One write-up per stage, and `docs/logs/` with raw evidence |

## Running it
Start and stop (the VMs do not autostart; stop cleanly before rebooting the laptop):

    ./infra/start-cluster.sh
    export KUBECONFIG=~/.kube/k3s-lab.yaml
    kubectl get nodes
    ./infra/stop-cluster.sh

After a cold start, nodes report Ready before ingress and the pods settle, so allow a few minutes.

| What | How |
|---|---|
| Application | http://192.168.150.200/ |
| Grafana | http://192.168.150.201/ , user `admin`, password: `kubectl -n monitoring get secret grafana-admin -o jsonpath='{.data.admin-password}' \| base64 -d` |
| Prometheus | `kubectl -n monitoring port-forward svc/prometheus 19090:9090`, then http://127.0.0.1:19090 |
| Public demo | `kubectl -n tunnel scale deployment/cloudflared --replicas=1`, read the URL from `kubectl -n tunnel logs deploy/cloudflared`; close it with `--replicas=0` |

Docker is needed only for building images and is started by hand (`sudo systemctl start docker`).

## Reproducing it
1. Host and VMs: `docs/stage-1-vms.md`. Install KVM, libvirt, dnsmasq and virt-install, define the network and pool from `infra/`, render the cloud-init templates with your SSH key, create the three VMs.
2. k3s: `docs/stage-2-k3s.md` (pinned version, ServiceLB disabled, control plane tainted).
3. MetalLB: `docs/stage-3-metallb.md`, then `k8s/metallb/pool.yaml`.
4. Application: `docs/stage-4-app.md`. Build and push the images, put your image references into `k8s/shortener/20-api.yaml` and `21-web.yaml`, and create the database Secret:

       PW=$(openssl rand -hex 16)
       printf 'POSTGRES_USER=shortener\nPOSTGRES_PASSWORD=%s\nPOSTGRES_DB=shortener\nDATABASE_URL=postgresql://shortener:%s@db:5432/shortener\n' "$PW" "$PW" > /dev/shm/k8s-db.env
       kubectl -n shortener create secret generic db-credentials --from-env-file=/dev/shm/k8s-db.env
       rm -f /dev/shm/k8s-db.env

   then apply `k8s/shortener/` in file order.
5. Monitoring: `docs/stage-5-monitoring.md` (create the `grafana-admin` Secret first).
6. Tunnel: `docs/stage-6-tunnel.md`.

No secrets are stored in the repository. The `.gitignore` excludes `.env`, kubeconfigs, keys and VM images. Image references in the manifests are checked before every commit: they must be pinned by tag and digest, with no unresolved placeholders.

## Results
| Test | Result |
|---|---|
| Redirect load (8 connections, 30 s) | 2010 requests, 66.8 per second, all HTTP 302, p50 92 ms, p95 286 ms, p99 480 ms. The link's click counter ended at exactly 2010. |
| Autoscaling (invalid-URL POSTs, CPU-bound) | The API scaled from 2 to 3 to 4 replicas 26 seconds apart (at the configured maximum) and back to 2 after the load ended |
| Address failover (stopping the node announcing the address) | The address moved to the other worker. About 6 seconds of failed requests (3 failed samples at 1 Hz sampling), measured once. |
| Database persistence | A row survived deleting the database pod, and survived a cold restart of all VMs |
| Network policies | Pods from another namespace, and a pod labelled as `web`, were refused when connecting to `db`. The API could not reach the internet. The legitimate path kept working, including after a cold restart. |
| Monitoring | Prometheus 8 of 8 targets up. Steady-state memory about 124 Mi for Prometheus and 18 Mi for kube-state-metrics. Grafana about 357 Mi against a 384 Mi limit. |

Details and the exact conditions are in the stage documents. The load generator ran on the same laptop as the VMs, so figures include CPU contention.

## Security measures
- Application pods run as non-root with all capabilities dropped and seccomp `RuntimeDefault`. API, web, Grafana and cloudflared also have a read-only root filesystem.
- Namespaces carry Pod Security labels. `shortener`, `monitoring` and `tunnel` warn on or enforce `restricted`/`baseline`. `monitoring-node` is deliberately `privileged` because node-exporter needs host access.
- Default-deny NetworkPolicies in `shortener`, with explicit allow rules for each hop.
- The API is a ClusterIP Service reachable only through nginx.
- The database credentials and the Grafana password are generated at install time and exist only as Kubernetes Secrets.
- kube-state-metrics' RBAC excludes Secrets and ConfigMaps.
- All images are pinned by digest. The k3s and MetalLB installers were downloaded and inspected before running.
- Input validation in the API (http and https only, no embedded credentials, length limits) and matching database `CHECK` constraints. SQL is parameterised.

## Known limitations
- One PostgreSQL instance on a node-local volume. If that worker is down, so is the database. No replication.
- One control plane, and one Traefik pod, on the node with the least memory. All external traffic enters through it.
- A spinning disk: cold starts are slow, and k3s itself recommends SSDs.
- Kubernetes Secrets are stored unencrypted in the k3s datastore (secrets encryption was not enabled).
- Traffic on the LAN is plain HTTP. There is no TLS, authentication or rate limiting, and a URL shortener is an open redirect by nature.
- NetworkPolicies cover only the `shortener` namespace. node-exporter listens unauthenticated on each node, and the tunnel namespace has no policy.
- Prometheus scrapes the kubelets without verifying their self-signed certificates. Retention is 24 hours, and the application exposes no `/metrics` endpoint.
- The quick tunnel URL is random, changes on every start, and has no uptime guarantee.
- kube-state-metrics is not formally supported on Kubernetes 1.37 (it worked in testing).

## Troubleshooting
| Symptom | Cause and fix |
|---|---|
| `kubectl` says `localhost:8080 connection refused` | `KUBECONFIG` is not set in this terminal: `export KUBECONFIG=~/.kube/k3s-lab.yaml` |
| Ingress answers 503 "no available server", or 000, after starting the cluster | The pods are still starting. Wait and check `kubectl -n shortener get pods`. |
| A pod shows `InvalidImageName` | The manifest holds an unresolved placeholder. `kubectl apply` does not validate image names. Check with `grep -rn -E '__[A-Z_]*__|\$\{' k8s/`. |
| Docker commands fail with "cannot connect" | `sudo systemctl start docker` |
| A VM is found shut off unexpectedly | Run `sudo virsh domstate <vm> --reason` before starting it |

## Documentation
- `docs/stage-1-vms.md`: host, network, storage, VMs
- `docs/stage-2-k3s.md`: the cluster
- `docs/stage-3-metallb.md`: load balancing and the failover test
- `docs/stage-4-app.md`: the application, autoscaling, load tests, network policies
- `docs/stage-5-monitoring.md`: Prometheus and Grafana
- `docs/stage-6-tunnel.md`: the public tunnel
- `docs/logs/`: raw evidence (cluster state, load runs, failover, tunnel log)

## Future work
- An SSD and replicated storage, or a PostgreSQL operator, for the database.
- Enable k3s secrets encryption, TLS on the LAN, and a rate-limit middleware in Traefik.
- A `/metrics` endpoint in the API and application dashboards.
- A named Cloudflare tunnel with a stable hostname (requires a domain), and a NetworkPolicy for the tunnel namespace.
- CI that builds and scans the images (for example GitHub Actions with Trivy), and a high-availability control plane.
