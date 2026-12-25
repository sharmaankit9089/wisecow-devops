#!/usr/bin/env bash
# Exercise real Service routing only in the disposable Actions environment.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted ]]
k=(kubectl --context kind-wisecow --namespace default)
pods() {
    "${k[@]}" get pods -l app=wisecow -o name
}
probe() {
    "${k[@]}" exec "$1" -- python3 -c '
import ssl
from urllib.request import urlopen

context = ssl.create_default_context(cafile="/etc/wisecow/tls/tls.crt")
with urlopen("https://wisecow.default.svc/", context=context, timeout=8) as response:
    if response.status != 200 or b"^__^" not in response.read():
        raise SystemExit("Invalid Wisecow response")
    print("Service DNS and verified HTTPS: HTTP 200 with cow")
'
}
mapfile -t before < <(pods)
[[ ${#before[@]} -eq 2 ]]
probe "${before[1]}"
"${k[@]}" delete "${before[0]}" --timeout=60s
"${k[@]}" rollout status deployment/wisecow --timeout=120s
"${k[@]}" wait --for=condition=Ready pod -l app=wisecow --timeout=90s
mapfile -t after < <(pods)
[[ ${#after[@]} -eq 2 ]]
for pod in "${after[@]}"; do
    [[ "$pod" != "${before[0]}" ]]
    probe "$pod"
done
{
    echo "Removed: ${before[0]}"
    echo "Ready after recovery: ${after[*]}"
    echo "Verified HTTPS via wisecow.default.svc before and after recovery"
} | tee .tls/recovery.txt
