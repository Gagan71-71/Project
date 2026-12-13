#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "\${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="\${HOME}/.config/project/ollama-gateway.env"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "Missing $ENV_FILE. Copy config/ollama-gateway.env.example there and set model/token after inventory." >&2
  exit 2
fi

chmod 600 "$ENV_FILE"
set -a
source "$ENV_FILE"
set +a

export PYTHONPATH="$REPO_ROOT\${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m autonomous_control.ollama_gateway
