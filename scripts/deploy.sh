#!/usr/bin/env bash
# Run only against the named kind demo cluster.
set -euo pipefail
cd "$(dirname "$0")/.."
image=${1:-wisecow:local}
k=(kubectl --context kind-wisecow --namespace default)
image_id=$(docker image inspect --format '{{.Id}}' "$image")
kind load docker-image "$image" --name wisecow

umask 077
mkdir -p .tls
tmp=$(mktemp -d)
cleanup() {
    if [[ -n ${pid:-} ]]; then
        kill "$pid" 2>/dev/null || true
        wait "$pid" 2>/dev/null || true
    fi
    rm -f "$tmp/tls.key" "$tmp/tls.crt"
    rmdir "$tmp"
}
pid=""
trap cleanup EXIT

# Preserve client trust across rollouts. Export only the public certificate.
"${k[@]}" get secret wisecow-tls --ignore-not-found \
  -o jsonpath='{.data.tls\.crt}' | base64 -d > "$tmp/tls.crt"
if [[ -s "$tmp/tls.crt" ]] &&
   openssl x509 -in "$tmp/tls.crt" -noout -checkend 86400 &&
   openssl verify -CAfile "$tmp/tls.crt" -verify_ip 127.0.0.1 "$tmp/tls.crt" &&
   openssl verify -CAfile "$tmp/tls.crt" -verify_hostname wisecow.default.svc "$tmp/tls.crt"; then
    echo "Reusing current TLS certificate"
else
    openssl req -x509 -newkey rsa:2048 -nodes -days 7 -subj '/CN=localhost' \
      -addext 'subjectAltName=DNS:localhost,IP:127.0.0.1,DNS:wisecow,DNS:wisecow.default.svc,DNS:wisecow.default.svc.cluster.local' \
      -keyout "$tmp/tls.key" -out "$tmp/tls.crt"
    "${k[@]}" create secret tls wisecow-tls --key="$tmp/tls.key" --cert="$tmp/tls.crt" \
      --dry-run=client -o yaml | "${k[@]}" apply -f -
    rm -f "$tmp/tls.key"
fi
cp "$tmp/tls.crt" .tls/tls.crt
"${k[@]}" apply -f k8s/service.yaml
# A changed local image may reuse the same tag. Track content in the pod template.
kubectl set image --local -f k8s/deployment.yaml wisecow="$image" -o json |
  python3 -c '
import hashlib, json, sys
from pathlib import Path

deployment = json.load(sys.stdin)
metadata = deployment["spec"]["template"]["metadata"]
annotations = metadata.setdefault("annotations", {})
annotations["tls-checksum"] = hashlib.sha256(Path(".tls/tls.crt").read_bytes()).hexdigest()
annotations["image-id"] = sys.argv[1]
json.dump(deployment, sys.stdout)
' "$image_id" | "${k[@]}" apply -f -
"${k[@]}" rollout status deployment/wisecow --timeout=150s
"${k[@]}" get pods,svc -l app=wisecow
"${k[@]}" port-forward service/wisecow 8443:443 --address 127.0.0.1 &
pid=$!
curl --retry 6 --retry-connrefused --retry-delay 1 --max-time 10 -fsS \
  --cacert .tls/tls.crt https://127.0.0.1:8443/ | tee .tls/response.html
grep -Fq '<pre>' .tls/response.html
grep -Fq '^__^' .tls/response.html
python3 scripts/health_check.py https://127.0.0.1:8443/ \
  --ca .tls/tls.crt --expect '^__^' --count 3 --json | tee .tls/probes.json
