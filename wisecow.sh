#!/usr/bin/env bash
# Modified from nyrahul/wisecow. Keep fortune and cowsay in Bash and
# delegate request framing, concurrency and optional TLS to server.py.
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$PATH:/usr/games"
if [[ ${1:-} == --render ]]; then
    fortune -s | cowsay
else
    exec python3 -B server.py
fi
