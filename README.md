# Wisecow on Kubernetes

[![Wisecow delivery](https://github.com/sharmaankit9089/wisecow-devops/actions/workflows/delivery.yml/badge.svg?branch=main)](https://github.com/sharmaankit9089/wisecow-devops/actions/workflows/delivery.yml)

AccuKnox DevOps Trainee assessment · [Deployment workflow](.github/workflows/delivery.yml) · [Run history](https://github.com/sharmaankit9089/wisecow-devops/actions) · [Python tools](#python-tools)

Wisecow returns a random fortune in a speech bubble above an ASCII cow. The pipeline builds a container, publishes it to GitHub Container Registry (GHCR) and deploys that same build to a disposable Kubernetes cluster.

**[View a verified deployment](https://github.com/sharmaankit9089/wisecow-devops/actions/runs/51741785087)** for the rollout and certificate details. The HTTPS step shows the actual cow and HTTP status.

```mermaid
flowchart LR
  A[Git push] --> B[Tests and Docker build]
  B --> C[Publish SHA tag to GHCR]
  C --> D[Load built image into kind]
  D --> E[Service 443]
  E --> F[Pod A · HTTPS 4499]
  E --> G[Pod B · HTTPS 4499]
  H[TLS Secret] -.-> F
  H -.-> G
```

## Run locally

From the repository root with Docker running, use two terminals. This quick check uses plain HTTP bound to loopback. The Kubernetes example below enables TLS.

```bash
docker build -t wisecow:local .
docker run --rm --read-only --cap-drop ALL -p 127.0.0.1:4499:4499 wisecow:local
```

```bash
curl -fsS http://127.0.0.1:4499/
python3 scripts/health_check.py http://127.0.0.1:4499/
```

## Reproduce the Kubernetes deployment

Use Linux or WSL with Bash, Docker, kind, kubectl, OpenSSL, curl and Python 3.9+. Run from a fresh checkout. The script targets only the `kind-wisecow` context in its default namespace.

```bash
docker build -t wisecow:local .
kind create cluster --name wisecow
bash scripts/deploy.sh
```

The [deployment script](scripts/deploy.sh) creates a seven-day self-signed certificate, applies a TLS Secret and the [manifests](k8s), then waits for both replicas. It temporarily forwards the Service, verifies the certificate and IP address, and checks for the cow in the response. To inspect it again, keep the first command running and use a second terminal for curl.

```bash
kubectl --context kind-wisecow port-forward service/wisecow 8443:443
curl --cacert .tls/tls.crt https://127.0.0.1:8443/
```

When finished, run `kind delete cluster --name wisecow`. The ignored `.tls/` directory contains the local private key. Keep it out of Git.

### Design decisions

- **Application.** [Bash](wisecow.sh) pipes fortune into cowsay. A [threaded Python server](server.py) replaces the original shared FIFO and netcat loop so requests can run concurrently. It escapes the output before wrapping it in HTML.
- **Availability.** Readiness calls `/` to exercise the renderer. Liveness calls `/healthz` so a renderer failure can remove a pod from traffic without repeatedly restarting the HTTP server. Rolling updates allow one extra pod and zero unavailable replicas.
- **Isolation.** The container runs as UID 10001 with a read-only root filesystem, resource limits, no Linux capabilities and no mounted Kubernetes API token.
- **TLS.** The ClusterIP Service routes port 443 to 4499. Each pod terminates TLS using a mounted Secret. A certificate checksum triggers a rollout when the key pair changes. The test explicitly trusts the generated certificate. A public deployment would need external routing, a real hostname and managed certificate renewal.
- **Delivery scope.** Each push publishes `ghcr.io/sharmaankit9089/wisecow-devops:<commit-sha>`. The runner loads its built image directly into kind, so the cluster needs no registry credentials. Pull requests skip publication. The cluster is removed after the job. There is no permanent public endpoint.

## Python tools

Both utilities use the standard library. Run the tests with `python3 -m unittest discover -s tests -v`.

### Objective 3 · Log analyzer

```bash
python3 scripts/log_analyzer.py examples/access.log --top 2
```

Reads common and combined Apache/Nginx logs line by line, including gzip files ending in `.gz`. It groups query variants by path and reports skipped records separately. The sample has three requests, one 404 and two requests to `/`. The most active client is `192.0.2.1`.

### Objective 4 · Application health checker

```bash
python3 scripts/health_check.py https://127.0.0.1:8443/ --timeout 5 --ca .tls/tls.crt
```

Run while the port-forward is active. Omit `--ca` for sites using the system trust store. Each invocation measures a single GET and reports status and elapsed time. Redirects are reported directly so an unexpected login redirect can't mask an outage.

| Exit | Meaning |
| --- | --- |
| 0 | UP, HTTP 2xx |
| 1 | DOWN, other HTTP status, connection error, timeout or failed certificate verification |
| 2 | Invalid arguments or configuration |

## Attribution

Adapted from [nyrahul/wisecow at 32b220c](https://github.com/nyrahul/wisecow/tree/32b220c9deecb46d621f6c849599d838b39ad488). The original Git history, [project brief](UPSTREAM.md) and [Apache 2.0 license](LICENSE) are preserved.
