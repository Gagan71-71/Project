#!/usr/bin/env bash
# One command: make sure Claude Code has a long-lived subscription token, then run
# the causal evidence workflow (scripts/ops/causal_evidence_run.py).
#
# Why: Claude Code's saved browser login needs to refresh itself at
# platform.claude.com, which Squid (correctly) does not allow. A token made with
# `claude setup-token` lasts about a year and only needs api.anthropic.com, which
# Squid already allows.
#
# What it does:
#   1. Checks that the `claude` program is installed.
#   2. If CLAUDE_CODE_OAUTH_TOKEN is in neither the shell nor ./.env, runs
#      `claude setup-token` (your browser asks you to approve), then asks you to
#      paste the token it prints. Typing is hidden. The token is saved only to
#      ./.env (git-ignored, permissions 600) and is never printed or sent anywhere.
#   3. Runs the causal evidence workflow and prints its summary.
#
# Usage (from the repository root):
#   bash scripts/ops/run_causal_with_claude.sh            # extra options go to causal_evidence_run.py
#   bash scripts/ops/run_causal_with_claude.sh --new-token   # replace a token that stopped working
#
# Written for macOS's default bash 3.2.

set -u
REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$REPO_ROOT" || exit 1
if command -v python >/dev/null 2>&1; then PY=python; else PY=python3; fi

NEW_TOKEN=0
PASS_ARGS=()
for arg in "$@"; do
  case "$arg" in
    --new-token) NEW_TOKEN=1 ;;
    -h|--help) sed -n '2,22p' "$0"; exit 0 ;;
    *) PASS_ARGS+=("$arg") ;;
  esac
done

echo "== 1. Checking for Claude Code"
if ! command -v claude >/dev/null 2>&1; then
  echo "STOP: the 'claude' program is not installed or not on PATH."
  exit 3
fi
echo "Claude Code found: $(claude --version 2>/dev/null | head -1)"

echo
echo "== 2. Checking for a long-lived Claude token"
have_token=0
[ -n "${CLAUDE_CODE_OAUTH_TOKEN:-}" ] && have_token=1
[ -f .env ] && grep -qE '^[[:space:]]*(export[[:space:]]+)?CLAUDE_CODE_OAUTH_TOKEN=.+' .env && have_token=1
if [ "$have_token" -eq 1 ] && [ "$NEW_TOKEN" -eq 0 ]; then
  echo "Token: found (value not shown)."
else
  if ! git check-ignore -q .env 2>/dev/null; then
    echo "STOP: .env is not git-ignored here, so I won't save a token into it."
    exit 3
  fi
  if [ "$NEW_TOKEN" -eq 1 ]; then echo "Making a new token (--new-token)."; else echo "No token yet."; fi
  echo "Claude Code will now open your browser so you can approve a"
  echo "long-lived token for your subscription. When it finishes, it prints a token"
  echo "that starts with sk-ant-oat. Copy that token."
  printf 'Press Enter to start...'
  read -r _
  claude setup-token
  echo
  printf 'Paste the token here and press Enter (typing is hidden): '
  read -rs TOKEN_INPUT
  echo
  TOKEN_INPUT="$(printf '%s' "$TOKEN_INPUT" | tr -d '[:space:]')"
  case "$TOKEN_INPUT" in
    sk-ant-oat*) ;;
    *) echo "STOP: that didn't look like a Claude token (it should start with sk-ant-oat). Nothing was saved."
       unset TOKEN_INPUT; exit 3 ;;
  esac
  TOKEN_INPUT="$TOKEN_INPUT" "$PY" - <<'PYEOF'
import os
from pathlib import Path

path = Path(".env")
token = os.environ["TOKEN_INPUT"]
lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
kept = [line for line in lines
        if not line.strip().removeprefix("export ").strip().startswith("CLAUDE_CODE_OAUTH_TOKEN=")]
kept.append(f"CLAUDE_CODE_OAUTH_TOKEN={token}")
path.write_text("\n".join(kept) + "\n", encoding="utf-8")
path.chmod(0o600)
PYEOF
  rc=$?
  unset TOKEN_INPUT
  if [ $rc -ne 0 ]; then echo "STOP: could not save the token to .env."; exit 1; fi
  echo "Token saved to $REPO_ROOT/.env (git-ignored, only you can read it)."
  echo "Tip: press Cmd+K to clear the token from this Terminal window."
fi

echo
echo "== 3. Running the causal evidence workflow"
if [ ${#PASS_ARGS[@]} -gt 0 ]; then
  "$PY" scripts/ops/causal_evidence_run.py "${PASS_ARGS[@]}"
else
  "$PY" scripts/ops/causal_evidence_run.py
fi
