# Stage 6: external access with a Cloudflare quick tunnel

## Result
The application can be reached from the internet through a temporary `*.trycloudflare.com` URL. The tunnel client runs in the cluster, is off by default (0 replicas) and is started only for a demo. The author reports that the generated URL served the application when opened.

## Design
| Choice | Reason |
|---|---|
| Quick tunnel (no account, no domain) | No domain is owned. A named tunnel with a stable hostname needs a domain on a Cloudflare account. |
| `cloudflared` runs inside the cluster (namespace `tunnel`) | Keeps the demo self-contained |
| Target: the Traefik Service (`traefik.kube-system.svc.cluster.local:80`) | The public path is the same as the LAN path (tunnel, Traefik, web, api, db), and the NetworkPolicies that allow only Traefik to reach `web` still apply |
| Replicas 0 in the committed manifest | The app has no authentication or rate limiting, and a URL shortener is an open redirect, so it is exposed only during a demo |
| Official image `cloudflare/cloudflared:2026.12.2`, pinned by digest | Third-party rebuilds exist on Docker Hub, and a tunnel client sees all traffic |
| Non-root (65532), read-only root filesystem, no capabilities, seccomp `RuntimeDefault`, namespace enforcing Pod Security `restricted` | Same hardening as the application |
| `--no-autoupdate` passed explicitly | The image entrypoint is `cloudflared` only, and the root filesystem is read-only |
| Pinned to `k3s-w2`, memory limit 96 Mi | The control plane must not receive workloads. Grafana is on `k3s-w1`. |
| Only the application is reachable | Grafana and Prometheus are not behind the Traefik route |

Manifests: `k8s/tunnel/00-namespace.yaml`, `k8s/tunnel/10-cloudflared.yaml`.

## Use
Open (the URL is random and changes every time):

    kubectl -n tunnel scale deployment/cloudflared --replicas=1
    kubectl -n tunnel rollout status deployment/cloudflared
    kubectl -n tunnel logs deploy/cloudflared | grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' | head -n1

Close (the URL stops working immediately):

    kubectl -n tunnel scale deployment/cloudflared --replicas=0

Before a demo, consider clearing the test data (`DELETE FROM links;`), because the statistics page lists recent links to every visitor.

## What Cloudflare documents about quick tunnels
Source: https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/trycloudflare/
- No account or domain is needed. The hostname changes each time a quick tunnel is created and stops working when the process stops.
- Intended for testing and development, with no uptime guarantee.
- Up to 200 in-flight requests per tunnel; more get HTTP 429. Server-Sent Events are not supported (the app uses none).
- `--allowed-mail` can restrict access by email one-time PIN (browser only). It was not used here.

## Verification
- Image: `cloudflared version 2026.12.2`, pinned digest `sha256:1984c699f48667554b8249e4f4953bf3d217ec20a9f6974a3770fb79712087e4`, image user `65532:65532`.
- The deployed image was compared to the pinned reference before the tunnel was started.
- The pod started, printed a `trycloudflare.com` URL, and the application loaded through it (reported by the author).
- Raw log: `docs/logs/stage-6-cloudflared.txt`.
- Test from a phone on mobile data: not recorded.
- Memory and CPU of the tunnel pod: not recorded.

## Troubleshooting log
| Observation | Cause / finding | Outcome |
|---|---|---|
| Image digest came out empty (`CF_IMAGE=...@`) | The Docker daemon was not running, because it is started by hand, so the pull and `docker inspect` failed. The block still wrote the broken value. | Started Docker, re-pulled, and wrote the env file only after the digest validated |
| `namespaces "tunnel" not found` when applying the Deployment | The namespace and the Deployment were in one file. The server-side dry run of the Deployment ran before the namespace existed, and the apply was chained after it. | Namespace and Deployment in separate files, with the namespace applied first |
| Pod stuck at `InvalidImageName` (the third time in the project) | The manifest contained the literal text `${CF_IMAGE}`, so the variable had not been substituted when the file was written. The cause of the missing substitution was not determined. My earlier placeholder scan only matched `__NAME__`. | The image reference is written as literal text, the deployed image is compared to the pinned reference before scaling up, and the scan now also matches `${` |
| Assumed the image entrypoint included `--no-autoupdate` | `docker inspect` showed the entrypoint is `["cloudflared"]` only | The flag is passed in the container args |

## Known limitations
- Anyone with the URL can create links and read the recent-links list while the tunnel runs. The application has no authentication or rate limiting, and a URL shortener is an open redirect by nature.
- The hostname changes on every start, so it cannot be bookmarked or put on a slide in advance.
- The `tunnel` namespace has no NetworkPolicy yet. The cloudflared pod can reach anything in the cluster, not only Traefik. A policy would need egress to DNS, to the Traefik pod on port 8000, and out to Cloudflare, and it was not written or tested.
- A network that blocks outbound port 7844 (some institutional networks do) would stop the tunnel connecting.
- All public traffic enters through the single Traefik pod on the control plane.
- The tunnel runs in a single pod and has no uptime guarantee.
