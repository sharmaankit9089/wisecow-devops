# Wisecow on Kubernetes

[![Wisecow delivery](https://github.com/sharmaankit9089/wisecow-devops/actions/workflows/delivery.yml/badge.svg?branch=main)](https://github.com/sharmaankit9089/wisecow-devops/actions/workflows/delivery.yml)

AccuKnox DevOps Trainee assessment · [Deployment workflow](.github/workflows/delivery.yml) · [Run history](https://github.com/sharmaankit9089/wisecow-devops/actions) · [Python tools](#python-tools)

Wisecow returns a random fortune in a speech bubble above an ASCII cow. The pipeline builds a container, publishes it to GitHub Container Registry (GHCR) and deploys that same build to a disposable Kubernetes cluster.

**[Review the latest main run](https://github.com/sharmaankit9089/wisecow-devops/actions/workflows/delivery.yml?query=branch%3Amain)** for the rollout, certificate details and recovery report. The HTTPS step shows the actual cow and HTTP status.

| Assessment area | Implementation | How to verify |
| --- | --- | --- |
| Wisecow and container | [Dockerfile](Dockerfile), [Bash renderer](wisecow.sh) and [HTTP server](server.py) | Run with a read-only filesystem below |
| Deployment and TLS | [Deployment](k8s/deployment.yaml), [Service](k8s/service.yaml), [deploy script](scripts/deploy.sh) | Compare the certificate SANs with the Service DNS name |
| CI/CD | [Actions workflow](.github/workflows/delivery.yml) | Check the GHCR push and the two ready replicas |
| Recovery | [Integration test](tests/recovery.sh) | Compare removed and replacement pod names in the job summary |
| Objective 3 | [Python log analyzer](scripts/log_analyzer.py) | Check the [sample log](examples/access.log) for one 404 and two requests to `/` |
| Objective 4 | [Python health checker](scripts/health_check.py) | Check HTTP status, elapsed time and the cow in the response |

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

## What the pipeline tests

1. Compile Python, parse the Bash scripts, run ShellCheck and execute the standard-library tests.
2. Build and run the actual renderer with a read-only filesystem and all Linux capabilities dropped.
3. Publish the commit image on pushes, deploy it to kind, then check the cow in three HTTPS responses through a port-forward.
4. Deploy the same image again. Fail if the certificate or pod IDs change.
5. From inside the cluster, verify that a client rejects the untrusted self-signed certificate, then request `https://wisecow.default.svc/` using the mounted certificate. Remove one replica, wait for two ready pods and repeat the request from both pods. This checks DNS, Service routing and recovery. It does not measure uninterrupted availability during replacement.

## Quick checks without Docker

From the repository root, run the following with Python 3.9+ (use `python` on Windows). The tests use local HTTP servers and require no third-party Python packages or cluster credentials.

```bash
python3 -m unittest discover -v
python3 scripts/log_analyzer.py examples/access.log --top 2
```

## Run locally

From the repository root with Docker running, use two terminals. This quick check uses plain HTTP bound to loopback. The Kubernetes example below enables TLS.

```bash
docker build -t wisecow:local .
docker run --rm --read-only --cap-drop ALL -p 127.0.0.1:4499:4499 wisecow:local
```

```bash
curl -fsS http://127.0.0.1:4499/
python3 scripts/health_check.py http://127.0.0.1:4499/ --expect '^__^'
```

## Reproduce the Kubernetes deployment

Use Linux or WSL with Bash, Docker, kind, kubectl, OpenSSL, curl and Python 3.9+. Start with port 8443 available. The script targets only the `kind-wisecow` context in its default namespace.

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

For an update, rebuild the image and rerun `bash scripts/deploy.sh`. The script reuses the cluster certificate when its names match and more than a day remains. It deletes the temporary private key after creating the Kubernetes Secret. The ignored `.tls/` directory holds the public certificate and test results. After certificate renewal, use the refreshed `.tls/tls.crt` on clients. When finished, run `kind delete cluster --name wisecow`.

### Design decisions

- **Application.** [Bash](wisecow.sh) pipes fortune into cowsay. A [threaded Python server](server.py) escapes the output before wrapping it in HTML. Each pod allows four concurrent renderers. Excess render requests return 503 while the lightweight liveness endpoint stays independent.
- **Availability.** Readiness calls `/` to exercise the renderer. Liveness calls `/healthz` so a renderer failure can remove a pod from traffic without repeatedly restarting the HTTP server. Rolling updates allow one extra pod and zero unavailable replicas.
- **Isolation.** The container runs as UID 10001 with a read-only root filesystem, resource limits, no Linux capabilities and no mounted Kubernetes API token.
- **TLS.** The ClusterIP Service routes port 443 to 4499. Each pod terminates TLS using a mounted Secret. The pod template tracks the certificate checksum and Docker image ID, so a rebuilt image can roll out even if its local tag stays the same. A public deployment would need external routing, a real hostname and managed certificate renewal.
- **Delivery scope.** Each push publishes `ghcr.io/sharmaankit9089/wisecow-devops:<commit-sha>`. The runner loads its built image directly into kind, so the cluster needs no registry credentials. Pull requests skip publication. The cluster is removed after the job. There is no permanent public endpoint.

## Python tools

The [integration test](tests/test_server.py) probes the HTTP handler and analyzes the resulting access logs. The server omits query strings from normal request logs.

### Objective 3 · Log analyzer

```bash
python3 scripts/log_analyzer.py examples/access.log --top 2
```

Reads common and combined Apache/Nginx logs line by line, including gzip files ending in `.gz`. It groups query variants by path, ranks missing pages and computes the 5xx percentage over parsed requests. A record with a missing request line (`"-"`) contributes to status and client counts only. Skipped records are reported separately. The sample has three requests, one 404 for `/missing` and two requests to `/`. The most active client is `192.0.2.1`.

### Objective 4 · Application health checker

```bash
python3 scripts/health_check.py https://127.0.0.1:8443/ --timeout 5 --ca .tls/tls.crt --expect '^__^' --count 3 --interval 1 --json
```

Run while the port-forward is active. Omit `--ca` for sites using the system trust store. The default is one GET with a status check. The optional `--expect` also requires a UTF-8 string within the first 64 KiB of the body. This example reports three samples with elapsed milliseconds and the percentage that passed both checks. The timeout applies to socket operations. Redirects are reported directly so an unexpected login redirect can't mask an outage.

| Exit | Meaning |
| --- | --- |
| 0 | All probes returned HTTP 2xx and passed any requested body check |
| 1 | A probe failed its status, content, connection, timeout or certificate check |
| 2 | Invalid arguments or configuration |

## Attribution

Adapted from [nyrahul/wisecow at 32b220c](https://github.com/nyrahul/wisecow/tree/32b220c9deecb46d621f6c849599d838b39ad488). The original Git history, [upstream brief](UPSTREAM.md) and [Apache 2.0 license](LICENSE) are preserved. This submission is public per the assessment's Access Control instruction.
