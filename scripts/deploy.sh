#!/usr/bin/env bash
# Run only against the named kind demo cluster.
set -euo pipefail
cd "$(dirname "$0")/.."
image=${1:-wisecow:local}
k=(kubectl --context kind-wisecow --namespace default)
kind load docker-image "$image" --name wisecow
umask 077
mkdir -p .tls
openssl req -x509 -newkey rsa:2048 -nodes -days 7 -subj '/CN=localhost' \
  -addext 'subjectAltName=DNS:localhost,IP:127.0.0.1,DNS:wisecow,DNS:wisecow.default.svc' \
  -keyout .tls/tls.key -out .tls/tls.crt
"${k[@]}" create secret tls wisecow-tls --key=.tls/tls.key --cert=.tls/tls.crt \
  --dry-run=client -o yaml | "${k[@]}" apply -f -
"${k[@]}" apply -f k8s/service.yaml
# A certificate change must restart pods even when reusing a local image tag.
kubectl set image --local -f k8s/deployment.yaml wisecow="$image" -o json |
  python3 -c 'import json,sys,hashlib
d=json.load(sys.stdin)
cert=open(".tls/tls.crt","rb").read()
metadata=d["spec"]["template"]["metadata"]
metadata.setdefault("annotations", {})["tls-checksum"]=hashlib.sha256(cert).hexdigest()
json.dump(d,sys.stdout)' | "${k[@]}" apply -f -
"${k[@]}" rollout status deployment/wisecow --timeout=150s
"${k[@]}" get pods,svc -l app=wisecow
"${k[@]}" port-forward service/wisecow 8443:443 --address 127.0.0.1 &
pid=$!
trap 'kill "$pid" 2>/dev/null || true' EXIT
curl --retry 6 --retry-connrefused --retry-delay 1 --max-time 10 -fsS \
  --cacert .tls/tls.crt https://127.0.0.1:8443/ | tee .tls/response.html
grep -Fq '<pre>' .tls/response.html
grep -Fq '^__^' .tls/response.html
python3 scripts/health_check.py https://127.0.0.1:8443/ --ca .tls/tls.crt --count 3 --json
