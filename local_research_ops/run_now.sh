#!/bin/bash
set -euo pipefail
OPS_DIR="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$OPS_DIR/.." && pwd)"
if [[ -x "$ROOT/.venv/bin/python" ]]; then PY="$ROOT/.venv/bin/python"; elif [[ -x "$ROOT/.venv311/bin/python" ]]; then PY="$ROOT/.venv311/bin/python"; elif command -v python3 >/dev/null 2>&1; then PY="$(command -v python3)"; else echo 'Python 3 not found'; exit 1; fi
cd "$ROOT"; PYTHONPATH="$ROOT/src" DISABLE_EMBEDDINGS=1 "$PY" "$OPS_DIR/daily_orchestrator.py"
