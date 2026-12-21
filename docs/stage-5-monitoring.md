# Stage 5: monitoring

## Result
Prometheus, kube-state-metrics, node-exporter and Grafana run on the cluster. Prometheus scrapes 8 targets (all up). Grafana is reached on the LAN at the MetalLB address 192.168.150.201 and has one provisioned dashboard, "Private cloud overview".

## Components (all images pinned by tag and digest)
| Component | Version | Namespace | Placement | Registry |
|---|---|---|---|---|
| Prometheus | v3.13.7 (3.13 LTS line) | monitoring | k3s-w2 (StatefulSet, 1 Gi local-path volume) | quay.io |
| kube-state-metrics | v2.21.0 | monitoring | k3s-w1 | registry.k8s.io |
| node-exporter | v1.13.1 | monitoring-node | DaemonSet, all three nodes including the control plane | quay.io |
| Grafana | 13.3.3 (13.4.0 was newer; a fresh minor release was avoided) | monitoring | k3s-w1 | Docker Hub |

Manifests are in `k8s/monitoring/`. The Grafana admin password is generated into a Secret from the command line and is not in the repository.

## Design decisions
- Plain YAML instead of the kube-prometheus-stack chart, which carries an operator, Alertmanager and many CRDs and is too heavy for workers with about 900 MiB available.
- Prometheus: scrape every 30 s, retention 24 h or 500 MB. The cAdvisor job keeps only five metric families (CPU, working-set memory, network receive and transmit, filesystem usage) to hold the series count down. The API server's own metrics and full kubelet metrics are not scraped.
- kube-state-metrics watches 10 resource types, and its RBAC lists exactly those. Secrets and ConfigMaps are excluded on purpose, because listing secrets would expose their values.
- node-exporter needs host networking, host PID and host mounts, which Pod Security `baseline` forbids. It therefore runs alone in `monitoring-node`, labelled `privileged`. The rest of monitoring stays at `baseline` with `restricted` warnings.
- The data source and dashboard are provisioned from ConfigMaps, so Grafana has no persistent volume and loses nothing important on restart.
- Prometheus has no external access (ClusterIP, reached with `kubectl port-forward`).

## Verification
- Prometheus reports 8 of 8 targets up.
- All dashboard queries return data when run directly against Prometheus: node memory and CPU (3 series each), shortener pod memory (5), API pod CPU (2), API replicas available and HPA desired (1 each), container restarts (5).
- Grafana: `/api/health` reports the database ok (version 13.3.3), the Prometheus data source health check returns OK, and the provisioned dashboard is found through the search API.
- kube-state-metrics started cleanly on the Kubernetes 1.37.3 cluster (its log shows a successful connection and all 10 resources active), although its documentation ties support to a client library for Kubernetes 1.34.

## Measurements (`kubectl top`; "available" from `free -m`)
| Component | Reading | Notes |
|---|---|---|
| Prometheus | 32 Mi in the first minute; **123-124 Mi after about 6 hours**; 17-19 m CPU | 0 restarts. The 450 Mi limit was a guess and is generous. |
| kube-state-metrics | 17-18 Mi; 1-3 m CPU | |
| Grafana, first attempt | 252 Mi and 855 m CPU, while restarting | See the troubleshooting log |
| Grafana, after the fix | **357 Mi**; 64 m CPU | The limit is 384 Mi, so it sits close to the limit. My initial estimate was 100-150 Mi. |
| node-exporter | not measured | |
| k3s-w1 available memory | about 928 MiB before monitoring; about 607-624 MiB with Grafana and kube-state-metrics running | |
| k3s-cp after monitoring | not measured | |

`kubectl top` reports the working set, which includes some file cache. Treat the Grafana figure as an upper bound and watch its restart count.

## Troubleshooting log
| Observation | Cause / finding | Outcome |
|---|---|---|
| kube-state-metrics pod `InvalidImageName` for about 3.5 h | The manifest still contained the `__KSM_IMAGE__` placeholder. This was the same class of failure as the web tier in Stage 4. `kubectl apply` does not validate image names. | Image references written directly into the manifests. Every image in `k8s/` is checked to be pinned by tag and digest before committing. |
| A manifest was committed with an unresolved placeholder | The commit step of my block ran even though the placeholder scan had found something. Nothing was deployed from it, because the apply was guarded separately. | Commit steps rewritten as `if/else` so they cannot run after a failed check |
| Grafana restarted once and answered health checks slowly | The first start exceeded the 3-minute startup probe window (36 checks, 5 s apart). The kubelet killed it (exit code 143, not OOM). Grafana's own log was not captured, so the cause is not confirmed. I suspected the Go memory limit (`GOMEMLIMIT=200MiB`) caused heavy garbage collection (CPU was 855 m). | Removed the `GOMEMLIMIT` setting, raised the memory limit from 256 to 384 Mi and the request to 128 Mi, and lengthened the probes. Grafana then ran with 0 restarts. Which of the changes mattered was not isolated. |
| `kubectl port-forward` tests failing silently | The pod behind the service was not running | Checked pod state before testing connectivity |

## Known limitations
- Prometheus scrapes the kubelets with `insecure_skip_verify` (the kubelet certificates are self-signed and their CA was not configured).
- Grafana is served over plain HTTP on the LAN, with no persistence and no TLS.
- node-exporter listens unauthenticated on each node's address (port 9100) on the VM network. The NetworkPolicies cover only the `shortener` namespace, not monitoring.
- `monitoring-node` is a privileged namespace, a deliberate exception.
- Retention is 24 hours only, and Prometheus runs as one pod on one worker with a node-local volume.
- No Alertmanager and no alert rules.
- The application exposes no `/metrics` endpoint, so the dashboard shows infrastructure metrics only (CPU, memory, restarts, replica counts), not request rates or latencies.
- kube-state-metrics is not formally supported on Kubernetes 1.37.
- Grafana runs close to its memory limit on a worker that also hosts the database.
