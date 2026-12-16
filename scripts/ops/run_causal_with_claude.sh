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
#   bash scripts/ops/run_causal_with_claude.sh --check      # one tiny test call; shows why Claude refuses
#   bash scripts/ops/run_causal_with_claude.sh --from-clipboard  # save the token you already copied
#     (macOS: reads the clipboard with pbpaste, joins wrapped lines, never prints it)
#
# Written for macOS's default bash 3.2.

set -u
REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$REPO_ROOT" || exit 1
if command -v python >/dev/null 2>&1; then PY=python; else PY=python3; fi

NEW_TOKEN=0
FROM_CLIPBOARD=0
CHECK=0
PASS_ARGS=()
for arg in "$@"; do
  case "$arg" in
    --new-token) NEW_TOKEN=1 ;;
    --from-clipboard) FROM_CLIPBOARD=1; NEW_TOKEN=1 ;;
    --check) CHECK=1 ;;
    -h|--help) sed -n '2,25p' "$0"; exit 0 ;;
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
  if [ "$FROM_CLIPBOARD" -eq 1 ]; then
    if ! command -v pbpaste >/dev/null 2>&1; then echo "STOP: pbpaste (macOS clipboard) is not available."; exit 3; fi
    echo "Reading the token you copied (clipboard). It is not shown."
    TOKEN_INPUT="$(pbpaste | tr -d '[:space:]')"
  else
  if [ "$NEW_TOKEN" -eq 1 ]; then echo "Making a new token (--new-token)."; else echo "No token yet."; fi
  echo "Claude Code will now open your browser so you can approve a"
  echo "long-lived token for your subscription. When it finishes, it prints a token"
  echo "that starts with sk-ant-oat. Copy that token."
  printf 'Press Enter to start...'
  read -r _
  claude setup-token
  echo
  # Terminals often wrap the long token onto two lines, so read every pasted line
  # until an empty line and join them.
  echo "Paste the whole token (both lines if it wrapped), then press Enter once more"
  printf 'on an empty line to finish. Typing is hidden: '
  TOKEN_INPUT=""
  while IFS= read -rs line; do
    line="$(printf '%s' "$line" | tr -d '[:space:]')"
    [ -z "$line" ] && [ -n "$TOKEN_INPUT" ] && break
    TOKEN_INPUT="$TOKEN_INPUT$line"
  done
  echo
  fi
  case "$TOKEN_INPUT" in
    sk-ant-oat*)
      if [ ${#TOKEN_INPUT} -lt 90 ]; then
        echo "STOP: that token looks cut short (only part of it was pasted). Nothing was saved."
        echo "Run again with --new-token and paste both lines."
        unset TOKEN_INPUT; exit 3
      fi ;;
    *) [ "$FROM_CLIPBOARD" -eq 1 ] && echo "(The clipboard must hold only the token: copy just its two lines, nothing else.)"
       echo "STOP: that didn't look like a Claude token (it should start with sk-ant-oat). Nothing was saved."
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
  echo "Press Cmd+K now to clear the token from this Terminal window. Never paste it into a chat."
fi

if [ "$CHECK" -eq 1 ]; then
  echo
  echo "== 3. One tiny test call to Claude (the token itself is never shown)"
  PYTHONPATH="$REPO_ROOT/src" "$PY" - <<'PYEOF'
import os
import subprocess
import tempfile

from sycophancy_search.runtime_config import load_local_env

load_local_env()
from sycophancy_search.claude_code_client import _LIMIT_RX, _base_env, redact  # noqa: E402
from sycophancy_search.secure_egress import configured_public_egress_proxy  # noqa: E402

token = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN", "").strip()
odd = any(c in token for c in " '\"")
prefix_ok = token.startswith("sk-ant-oat01-")
print(f"Token: length={len(token)} (a whole one is usually about 108), "
      f"starts like a Claude token={prefix_ok}, contains spaces or quotes={odd}")


def attempt(label, proxy):
    with tempfile.TemporaryDirectory() as tmp:
        env = {**_base_env(os.environ), "CLAUDE_CODE_OAUTH_TOKEN": token,
               "CLAUDE_CONFIG_DIR": os.path.join(tmp, "cfg"), "NO_PROXY": "", "no_proxy": ""}
        if proxy:
            env.update(HTTPS_PROXY=proxy, HTTP_PROXY=proxy, https_proxy=proxy, http_proxy=proxy)
        try:
            p = subprocess.run(["claude", "-p", "Reply with the single word ok", "--max-turns", "1"],
                               capture_output=True, text=True, timeout=120, env=env, cwd=tmp,
                               stdin=subprocess.DEVNULL, check=False)
            out = redact((p.stdout or "") + " " + (p.stderr or ""), 300)
        except subprocess.TimeoutExpired:
            out = "timed out after 120s"
    if p.returncode == 0 and "ok" in out.lower():
        verdict = "WORKS"
    elif _LIMIT_RX.search(out):
        verdict = "TOKEN OK, usage limit reached for now"
    elif "401" in out or "invalid" in out.lower():
        verdict = "TOKEN REFUSED"
    else:
        verdict = "OTHER ERROR"
    print(f"{label}: {verdict} | {out}")


attempt("Through Squid (how the evidence run calls Claude)", configured_public_egress_proxy())
attempt("Direct, without Squid (comparison only)", None)
PYEOF
  exit 0
fi

echo
echo "== 3. Running the causal evidence workflow"
if [ ${#PASS_ARGS[@]} -gt 0 ]; then
  "$PY" scripts/ops/causal_evidence_run.py "${PASS_ARGS[@]}"
else
  "$PY" scripts/ops/causal_evidence_run.py
fi
