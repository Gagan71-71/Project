#!/usr/bin/env bash
set -euo pipefail

section() { printf '\n== %s ==\n' "$1"; }

section "macOS"
sw_vers -productVersion
printf 'architecture: '; uname -m
printf 'memory_bytes: '; sysctl -n hw.memsize
printf 'home_disk:\n'; df -h "$HOME" | tail -n 1

section "Ollama"
if command -v ollama >/dev/null 2>&1; then
  ollama --version
  printf '\ninstalled_models (names only):\n'
  ollama list | awk 'NR == 1 || NR > 1 {print $1}'
else
  echo "ollama_not_installed"
fi
if command -v lsof >/dev/null 2>&1; then
  printf '\nOllama listening sockets:\n'
  lsof -nP -iTCP:11434 -sTCP:LISTEN 2>/dev/null || echo "no_listener_on_11434"
fi
if command -v curl >/dev/null 2>&1; then
  printf '\nOllama local API:\n'
  if curl --fail --silent --show-error --max-time 3 http://127.0.0.1:11434/api/tags \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); print("\n".join(m.get("name","unknown") for m in d.get("models",[])) or "no_models")'
  then :; else echo "local_api_unavailable"; fi
fi

section "Tailscale"
if command -v tailscale >/dev/null 2>&1; then
  tailscale version
  tailscale status --json 2>/dev/null | python3 -c '
import json,sys
try:
 d=json.load(sys.stdin); s=d.get("Self",{})
 print("backend_state:", d.get("BackendState","unknown"))
 print("online:", s.get("Online","unknown"))
 print("tailnet_ips:", ",".join(s.get("TailscaleIPs",[])))
except Exception:
 print("status_unavailable")
' || echo "tailscale_status_unavailable"
else
  echo "tailscale_not_installed"
fi

section "Squid"
if command -v squid >/dev/null 2>&1; then
  squid -v 2>&1 | head -n 2
else
  echo "squid_binary_not_on_path (proxy may be remote or containerized)"
fi

section "Safety"
echo "No environment variables, credentials, API keys, proxy passwords, or config-file contents were read."
echo "Review the output before sharing it; hostnames and tailnet IPs are infrastructure metadata."
