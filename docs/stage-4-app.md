# Stage 4: the application on the cluster

## Result
A 3-tier URL shortener runs in the namespace `shortener`. It is reached from the host at the MetalLB address 192.168.150.200 through Traefik.

| Tier | Workload | Replicas | Notes |
|---|---|---|---|
| Presentation | nginx (nginx-unprivileged), static page, reverse proxy to `api` | 2 | uid 101, read-only root filesystem |
| Application | FastAPI behind uvicorn | 2 to 4 (HPA) | uid 10001, read-only root filesystem, connection pool of 5 |
| Data | PostgreSQL 17 StatefulSet with a 1 Gi `local-path` volume | 1 | uid 70 |

Traffic path: host, MetalLB (192.168.150.200), Traefik Ingress, `web` Service, nginx, `api` Service, API pod, `db` Service, PostgreSQL.

## Manifests (`k8s/shortener/`)
| File | Content |
|---|---|
| `00-namespace.yaml` | Namespace with Pod Security labels: enforce `baseline`, warn and audit `restricted` |
| `10-db-init.yaml`, `11-db.yaml` | Schema as a ConfigMap, PostgreSQL StatefulSet and Service |
| `20-api.yaml`, `21-web.yaml` | Deployments and Services. Images are pinned by tag and digest. |
| `30-ingress.yaml` | One Ingress rule: `/` to `web` |
| `40-hpa.yaml` | HPA for `api`: 2 to 4 replicas, 60% CPU of the request |
| `50-networkpolicy.yaml` | Default-deny plus explicit allow rules |

The database credentials are in a Kubernetes Secret (`db-credentials`) created from the command line with a password generated for the cluster. The Secret is not in the repository.

## Design decisions
- Images come from public Docker Hub repositories, tag `0.1.0` plus digest, never `latest`.
- nginx proxies `/api/` and `/r/` to the API. The API Service is ClusterIP only and is not reachable from outside the cluster.
- `/healthz` (process alive, no database) is used for liveness and startup. `/readyz` (database reachable) is used for readiness, so a database outage removes pods from the Service without restarting them.
- All pods run as non-root with all capabilities dropped and seccomp `RuntimeDefault`. API and web also have a read-only root filesystem.
- The API pool validates connections on checkout. Without that, the first request after a database restart could hit a dead connection and return 503 (found in a local test).
- The control plane is tainted, so these pods run on the two workers only.

## Verification
- Persistence: a row inserted into PostgreSQL survived deleting `db-0`. The pod was recreated on the same node (the volume is node-local) and returned the row.
- End to end through the Ingress: page 200, create returns 201, follow returns 302 with the right `Location`, and stats show the click.
- Cold restart of all three VMs with the policies in place: every pod came back 1/1 Running. Each pod gained one restart (exit code 255, timestamps match the node boot times). Probe failures logged during start-up were all connection refused, as expected while containers start.

## Measurements
Redirect load (`tools/loadtest.py`, 8 connections, 30 s, GET `/r/<code>` through Traefik):
- 2010 requests, 66.8 requests/s, every response 302, no errors.
- Latency p50 92 ms, p95 286 ms, p99 480 ms.
- The link's click counter ended at exactly 2010, so no concurrent update was lost.
- This run also triggered one HPA scale-up and scale-down cycle. Its CPU values were not recorded.

CPU-bound load (invalid-URL POSTs, 16 connections, 150 s planned; rejected with 422 before reaching the database):
- HPA 2 to 3 replicas at 02:05:22 (CPU 482% of request), 3 to 4 at 02:05:48 (455%). That is the configured maximum.
- API pods peaked at 476-498 m each, which is the 500 m CPU limit. The HPA would have wanted far more than 4 replicas (about 17 by the HPA formula), so it was capped.
- `web` pods peaked at 179 m and 185 m against a 200 m limit. `db-0` peaked at 101 m.
- Peak node usage (`kubectl top`): k3s-w1 60% CPU, 56% memory; k3s-w2 56% CPU, 57% memory; k3s-cp 35% CPU, 65% memory.
- Scale-down: back to 2 replicas about two minutes after the load ended (events at 83 s and 23 s before the 02:11 check).
- The load generator's own summary (rate, status codes, latency) for this run was not recorded.
- Idle API CPU is about 9% of its request (about 9 m per pod).

Interpretation: autoscaling works end to end. The redirect path is limited by database commits on a spinning disk. The API pods mostly wait, so their CPU stays low, and the 422 path is a synthetic way to exercise the CPU metric. The load generator ran on the same laptop as the VMs (6 vCPUs on 4 threads), so absolute numbers include CPU contention, and "four replicas" does not mean four times the throughput. With a 100 m request and a 60% target, the HPA reacts at about 60 m per pod, which makes it sensitive. A larger request would scale more gradually.

## Network policies
Before the policies, a pod in the `default` namespace reached `api:8000` and `db:5432`. After applying them:
- `default` namespace to `api`, `db` and `web`: refused immediately.
- A pod labelled `app=web` (a stand-in for a compromised web pod) to `db:5432`: refused.
- `api` to the internet: blocked after 0.2 s with "Network is unreachable".
- The legitimate path (Traefik to web to api to db, with DNS) works, including after a cold restart of the cluster.

## Troubleshooting log
| Observation | Cause / finding | Outcome |
|---|---|---|
| `db-0` stuck in `CreateContainerConfigError` after the first apply | A configuration error before the container started. The exact cause was not recorded. | Cleared after the diagnostic step |
| `web` pods `InvalidImageName` for about 36 hours, Ingress answered 503 "no available server" | The image reference in the manifest was invalid. `kubectl apply` does not validate image strings, and my check only validated the digest part. The exact bad string was not recorded. | Rewrote the reference from the working `api` image and validated the whole string |
| A test pod run with `kubectl run -i --rm` showed only its last output lines | The container printed before `kubectl` attached | Switched to a long-running pod and `kubectl exec` |
| A Dockerfile build failed with `unknown instruction: EOF` | A stray heredoc terminator line ended up in the file. Cause not determined. | Rewrote the file with `printf`, and the build passed |
| Every pod gained one restart after the policies were applied | The VMs were restarted (restart timestamps match the node boot times, exit code 255). The policies were not blocking probes. | None |
| Docker running on the same host as the libvirt VMs | No conflict observed: the forward policy stayed ACCEPT and the cluster booted with Docker active. This is one machine and one boot order, not a guarantee. | None |

## Known limitations
- A single PostgreSQL instance on a node-local volume. If that worker is down, the database is down. There is no replication.
- Traefik is a single pod on the control plane. If it dies, nothing answers on the LoadBalancer address.
- nginx resolves `api` once at startup and refuses to start if it cannot. During a cold start, nginx can restart a few times.
- Kubernetes Secrets are stored unencrypted in the k3s datastore, because secrets encryption is not enabled.
- Traffic on the LAN is plain HTTP. There is no authentication or rate limiting, and a URL shortener is an open redirect by nature.
- NetworkPolicies match on labels and restrict network paths only. They do not authenticate peers or encrypt traffic between tiers.
- `kubectl top` counts file cache, so node memory looked higher than `free` showed.
