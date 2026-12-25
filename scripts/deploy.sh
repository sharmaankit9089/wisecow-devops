#!/usr/bin/env bash
# Run only against the named kind demo cluster.
set -euo pipefail
cd "$(dirname "$0")/.."
image=${1:-wisecow:local}
k=(kubectl --context kind-wisecow --namespace default)
cm_version="v1.22.0"
cm_sha256="31988d40b809e2a07393c3fbcb954601bc262fb50e2c6bfb394f8acf57a348fd"
cm_url="https://github.com/cert-manager/cert-manager/releases/download/${cm_version}/cert-manager.yaml"

umask 077
mkdir -p .tls
tmp=$(mktemp -d)
pid=""
cleanup() {
    if [[ -n $pid ]]; then
        kill "$pid" 2>/dev/null || true
        wait "$pid" 2>/dev/null || true
    fi
    rm -f "$tmp/cert-manager.yaml"
    rmdir "$tmp"
}
trap cleanup EXIT

# Install pinned cert-manager once so Certificates renew automatically in-cluster.
if ! kubectl --context kind-wisecow -n cert-manager get deployment cert-manager-webhook >/dev/null 2>&1; then
    curl -fsSL "$cm_url" -o "$tmp/cert-manager.yaml"
    echo "${cm_sha256}  $tmp/cert-manager.yaml" | sha256sum -c -
    kubectl --context kind-wisecow apply -f "$tmp/cert-manager.yaml"
fi
kubectl --context kind-wisecow wait --for=condition=Available \
    deployment --all -n cert-manager --timeout=180s

"${k[@]}" apply -f k8s/tls.yaml
"${k[@]}" wait --for=condition=Ready certificate/wisecow-tls --timeout=120s
"${k[@]}" apply -f k8s/service.yaml -f k8s/policies.yaml

if [[ ${PULL_FROM_REGISTRY:-0} == 1 ]]; then
    kubectl set image --local -f k8s/deployment.yaml wisecow="$image" -o yaml |
        "${k[@]}" apply -f -
else
    image_id=$(docker image inspect --format '{{.Id}}' "$image")
    kind load docker-image "$image" --name wisecow
    # A rebuilt local image may reuse the same tag; track content in the template.
    kubectl set image --local -f k8s/deployment.yaml wisecow="$image" -o json |
        python3 -c '
import json, sys
deployment = json.load(sys.stdin)
annotations = deployment["spec"]["template"]["metadata"].setdefault("annotations", {})
annotations["image-id"] = sys.argv[1]
json.dump(deployment, sys.stdout)
' "$image_id" | "${k[@]}" apply -f -
fi

"${k[@]}" rollout status deployment/wisecow --timeout=150s
"${k[@]}" get pods,svc,certificate,pdb,netpol -l app=wisecow

# Export only the public certificate; the private key stays inside Kubernetes.
"${k[@]}" get secret wisecow-tls -o jsonpath='{.data.tls\.crt}' | base64 -d > .tls/tls.crt
"${k[@]}" port-forward service/wisecow 8443:443 --address 127.0.0.1 &
pid=$!
curl --retry 6 --retry-connrefused --retry-delay 1 --max-time 10 -fsS \
    --cacert .tls/tls.crt https://127.0.0.1:8443/ | tee .tls/response.html
grep -Fq '<pre>' .tls/response.html
grep -Fq '^__^' .tls/response.html
python3 scripts/health_check.py https://127.0.0.1:8443/ \
    --ca .tls/tls.crt --expect '^__^' --count 3 --json | tee .tls/probes.json
