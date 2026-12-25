#!/usr/bin/env bash
# Exercise Service DNS, TLS trust, policies and replica recovery in GitHub Actions.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted ]]
k=(kubectl --context kind-wisecow --namespace default)
probe_pod="wisecow-probe"
image=$("${k[@]}" get deployment/wisecow -o jsonpath='{.spec.template.spec.containers[0].image}')

cleanup() {
    "${k[@]}" delete pod "$probe_pod" --ignore-not-found --wait=false >/dev/null 2>&1 || true
}
trap cleanup EXIT

# Use a separate client pod so zero-egress policy on app=wisecow stays accurate.
"${k[@]}" apply -f - <<EOF
apiVersion: v1
kind: Pod
metadata:
  name: ${probe_pod}
spec:
  automountServiceAccountToken: false
  restartPolicy: Never
  securityContext:
    runAsNonRoot: true
    runAsUser: 10001
    runAsGroup: 10001
    fsGroup: 10001
    seccompProfile:
      type: RuntimeDefault
  containers:
    - name: probe
      image: ${image}
      imagePullPolicy: IfNotPresent
      command: ["sleep", "120"]
      securityContext:
        allowPrivilegeEscalation: false
        readOnlyRootFilesystem: true
        capabilities:
          drop: ["ALL"]
      volumeMounts:
        - name: tls
          mountPath: /etc/wisecow/tls
          readOnly: true
  volumes:
    - name: tls
      secret:
        secretName: wisecow-tls
        defaultMode: 0440
EOF
"${k[@]}" wait --for=condition=Ready "pod/${probe_pod}" --timeout=90s

pods() {
    "${k[@]}" get pods -l app=wisecow -o name
}
probe() {
    "${k[@]}" exec "$probe_pod" -- python3 -c '
import ssl
from urllib.request import urlopen

context = ssl.create_default_context(cafile="/etc/wisecow/tls/tls.crt")
with urlopen("https://wisecow.default.svc/", context=context, timeout=8) as response:
    if response.status != 200 or b"^__^" not in response.read():
        raise SystemExit("Invalid Wisecow response")
    print("Service DNS and verified HTTPS: HTTP 200 with cow")
'
}
verify_untrusted_certificate_rejected() {
    "${k[@]}" exec "$probe_pod" -- python3 -c '
import ssl
from urllib.error import URLError
from urllib.request import urlopen

try:
    urlopen("https://wisecow.default.svc/", timeout=8)
except URLError as exc:
    if not isinstance(exc.reason, ssl.SSLCertVerificationError):
        raise
    print("Untrusted certificate correctly rejected")
else:
    raise SystemExit("Unexpected trust for the self-signed certificate")
'
}

mapfile -t before < <(pods)
[[ ${#before[@]} -eq 2 ]]
verify_untrusted_certificate_rejected
probe
"${k[@]}" delete "${before[0]}" --timeout=60s
"${k[@]}" rollout status deployment/wisecow --timeout=120s
"${k[@]}" wait --for=condition=Ready pod -l app=wisecow --timeout=90s
mapfile -t after < <(pods)
[[ ${#after[@]} -eq 2 ]]
for pod in "${after[@]}"; do
    [[ "$pod" != "${before[0]}" ]]
done
probe
{
    echo "Removed: ${before[0]}"
    echo "Ready after recovery: ${after[*]}"
    echo "Rejected the untrusted certificate before verifying with explicit trust"
    echo "Verified HTTPS via wisecow.default.svc from an isolated client pod before and after recovery"
} | tee .tls/recovery.txt
