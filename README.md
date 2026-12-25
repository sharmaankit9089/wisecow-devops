# Wisecow on Kubernetes

[![Wisecow delivery](https://github.com/sharmaankit9089/wisecow-devops/actions/workflows/delivery.yml/badge.svg?branch=main)](https://github.com/sharmaankit9089/wisecow-devops/actions/workflows/delivery.yml)

AccuKnox DevOps Trainee assessment · [Deployment workflow](.github/workflows/delivery.yml) · [Run history](https://github.com/sharmaankit9089/wisecow-devops/actions) · [Python tools](#python-tools)

Wisecow returns a random fortune in a speech bubble above an ASCII cow. The pipeline validates, scans, publishes to GitHub Container Registry (GHCR), and deploys that exact image to a disposable Kubernetes cluster with `cert-manager`-managed TLS.

**[Review the latest main run](https://github.com/sharmaankit9089/wisecow-devops/actions/workflows/delivery.yml?query=branch%3Amain)** for the Trivy scan, rollout, `Certificate`, policies, and recovery report.

| Assessment area | Implementation | How to verify |
| --- | --- | --- |
| Wisecow and container | [Dockerfile](Dockerfile), [Bash renderer](wisecow.sh), [HTTP server](server.py) | Digest-pinned image running as UID 10001 with read-only rootfs |
| Deployment and policies | [Deployment](k8s/deployment.yaml), [Service](k8s/service.yaml), [PDB & NetworkPolicy](k8s/policies.yaml) | 2 replicas, zero-unavailable rollouts, ClusterIP 443 -> 4499 |
| Automated TLS | [Issuer & Certificate](k8s/tls.yaml), [deploy script](scripts/deploy.sh) | `cert-manager` rotation with live reload in `server.py` |
| CI/CD | [Actions workflow](.github/workflows/delivery.yml) | Least-privilege `verify` -> `publish` -> `deploy` pulling from GHCR |
| Recovery | [Integration test](tests/recovery.sh) | Untrusted cert rejected, trusted HTTPS verified, pod replacement checked |
| Objective 3 | [Python log analyzer](scripts/log_analyzer.py) | Run on [examples/access.log](examples/access.log) (`--format text` or JSON) |
| Objective 4 | [Python health checker](scripts/health_check.py) | HTTP status, optional body check, latency, availability, `--log` |

```mermaid
flowchart LR
  A[Git push] --> B[verify: tests, build, Trivy]
  B --> C[publish: GHCR SHA & latest]
  C --> D[deploy: pull into kind]
  D --> E[Service 443]
  E --> F[Pod A · HTTPS 4499]
  E --> G[Pod B · HTTPS 4499]
  H[cert-manager Certificate] -.-> F
  H -.-> G
```

## What the pipeline tests

1. **`verify` (read-only token):** Compile Python, parse Bash scripts, run ShellCheck, execute standard-library tests (including live TLS reload and graceful `SIGTERM` drain), build the digest-pinned image, smoke-test `--read-only --cap-drop ALL`, and fail on fixable `HIGH`/`CRITICAL` vulnerabilities with SHA-256-verified Trivy `v0.77.0`. Exports the verified image tarball on non-PR runs.
2. **`publish` (`packages: write`):** Loads the exact verified artifact from `verify` and pushes `ghcr.io/sharmaankit9089/wisecow-devops:<commit-sha>` (plus `:latest` on `main`).
3. **`deploy` (read-only token):** Creates a disposable `kind` cluster, installs SHA-256-verified `cert-manager` `v1.22.0`, applies `k8s/`, pulls the pushed GHCR SHA image directly into Kubernetes, verifies HTTPS through port-forward, confirms a repeat deploy preserves the certificate and pod UIDs, and runs [tests/recovery.sh](tests/recovery.sh) from an isolated probe pod to verify untrusted-cert rejection, Service DNS, explicit CA trust, and replica recovery.

## Quick checks without Docker

From the repository root, run with Python 3.9+ (use `python` on Windows):

```bash
python3 -m unittest discover -v
python3 scripts/log_analyzer.py examples/access.log --top 2 --format text
```

## Run locally

```bash
docker build -t wisecow:local .
docker run --rm --read-only --cap-drop ALL -p 127.0.0.1:4499:4499 wisecow:local
```

In a second terminal (plain HTTP on loopback; Kubernetes enables TLS below):

```bash
curl -fsS http://127.0.0.1:4499/
python3 scripts/health_check.py http://127.0.0.1:4499/ --expect '^__^'
```

## Reproduce the Kubernetes deployment

Use Linux or WSL with Bash, Docker, `kind`, `kubectl`, `sha256sum`, `curl`, and Python 3.9+. The script targets only the `kind-wisecow` context in its default namespace:

```bash
docker build -t wisecow:local .
kind create cluster --name wisecow
bash scripts/deploy.sh
```

[scripts/deploy.sh](scripts/deploy.sh) installs pinned `cert-manager` `v1.22.0`, applies [k8s/tls.yaml](k8s/tls.yaml), [k8s/service.yaml](k8s/service.yaml), [k8s/policies.yaml](k8s/policies.yaml), and [k8s/deployment.yaml](k8s/deployment.yaml), exports only the public certificate to `.tls/tls.crt` (the private key never leaves Kubernetes), and verifies HTTPS via `port-forward`. To inspect manually:

```bash
kubectl --context kind-wisecow port-forward service/wisecow 8443:443
curl --cacert .tls/tls.crt https://127.0.0.1:8443/
```

To apply directly against an existing cluster that already has `cert-manager`:

```bash
kubectl apply -f k8s/
```

For updates with a local image, rebuild and rerun `bash scripts/deploy.sh`. When finished, run `kind delete cluster --name wisecow`.

### Design decisions

- **Application.** [wisecow.sh](wisecow.sh) pipes `fortune -s` into `cowsay`. [server.py](server.py) wraps it in a threaded HTTP/HTTPS server with HTML escaping, a 4-slot render semaphore, live TLS certificate reload on Secret rotation, and graceful `SIGTERM` draining (`daemon_threads = False` with a 5s socket timeout).
- **Availability & policies.** Readiness hits `/` while liveness hits `/healthz`. Rolling updates use `maxUnavailable: 0, maxSurge: 1`, `podAntiAffinity` prefers spreading replicas across nodes, and `PodDisruptionBudget` keeps `minAvailable: 1`. The `NetworkPolicy` allows only ingress TCP `4499` and denies all egress (note: `kind`'s default `kindnet` accepts the resource without enforcing it; enforcement applies on CNIs like Cilium or Calico).
- **Isolation.** Runs as UID/GID `10001`, `RuntimeDefault` seccomp, `readOnlyRootFilesystem: true`, no Linux capabilities, no mounted service account token, and strict resource limits.
- **TLS.** `cert-manager` issues a 7-day self-signed `Certificate` (`renewBefore: 48h`, `rotationPolicy: Always`) covering `localhost`, `127.0.0.1`, `wisecow`, `wisecow.default.svc`, and `wisecow.default.svc.cluster.local`. `server.py` enforces TLS 1.2+ and reloads updated cert/key files automatically without restarting pods. A public deployment would swap the self-signed `Issuer` for an ACME/CA issuer plus an external Gateway/Ingress.
- **Delivery scope.** Non-PR pushes publish the verified image to GHCR and deploy it to a disposable `kind` cluster pulled directly from GHCR. The cluster is torn down after the job.

## Python tools

### Objective 3 · Log analyzer

```bash
python3 scripts/log_analyzer.py examples/access.log --top 2
python3 scripts/log_analyzer.py examples/access.log --top 2 --format text
```

Streams one or more Apache/Nginx common or combined log files (plain text, `.gz` case-insensitive, or `-` for `stdin`). Groups query variants by path, counts 404s and 5xx percentage, ranks missing pages/top pages/top clients, handles `"-"` early-timeout lines, and reports skipped lines. Outputs JSON by default or a concise summary with `--format text`.

### Objective 4 · Application health checker

```bash
python3 scripts/health_check.py https://127.0.0.1:8443/ --timeout 5 --ca .tls/tls.crt --expect '^__^' --count 3 --interval 1 --log health.log --json
```

Omits silent redirect following so unexpected redirects fail cleanly. Supports custom CA certificates (`--ca`), UTF-8 body checks within the first 64 KiB (`--expect`), multi-probe availability reporting (`--count`, `--interval`), timestamped log-file appends (`--log`), and `--json` output.

| Exit | Meaning |
| --- | --- |
| 0 | All probes returned HTTP 2xx and passed any requested body check |
| 1 | A probe failed its status, content, connection, timeout, or certificate check |
| 2 | Invalid arguments or configuration |

## Attribution

Adapted from [nyrahul/wisecow at 32b220c](https://github.com/nyrahul/wisecow/tree/32b220c9deecb46d621f6c849599d838b39ad488). Original Git history, [upstream brief](UPSTREAM.md), and [Apache 2.0 license](LICENSE) are preserved. This repository is public per the assessment's Access Control section.
