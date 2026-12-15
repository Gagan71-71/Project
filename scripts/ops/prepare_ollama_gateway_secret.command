#!/bin/bash
set -euo pipefail
umask 077

APP_DIR="$HOME/Library/Application Support/ProjectAutonomy"
TOKEN_FILE="$APP_DIR/ollama-gateway-token.txt"
mkdir -p "$APP_DIR"
chmod 700 "$APP_DIR"

# Generate a high-entropy bearer token locally. Never print it to terminal output.
python3 - "$TOKEN_FILE" <<'PY'
import secrets, sys
from pathlib import Path
path = Path(sys.argv[1])
token = secrets.token_urlsafe(48)
path.write_text(token + "\n", encoding="utf-8")
path.chmod(0o600)
PY
chmod 600 "$TOKEN_FILE"

secret_status=""
dispatch_status=""
if command -v gh >/dev/null 2>&1 && gh auth status --hostname github.com >/dev/null 2>&1; then
  if gh secret set OLLAMA_GATEWAY_TOKEN --repo Gagan71-71/Project < "$TOKEN_FILE"; then
    secret_status="GitHub CLI created or replaced the repository secret OLLAMA_GATEWAY_TOKEN."
    if gh workflow run project-mac-runner-bootstrap.yml --repo Gagan71-71/Project --ref main; then
      dispatch_status="The Mac bootstrap and acceptance workflow was dispatched on main."
      open "https://github.com/Gagan71-71/Project/actions/workflows/project-mac-runner-bootstrap.yml"
    else
      dispatch_status="The secret is set, but automatic dispatch was unavailable. Open Actions and run Project Mac Runner Bootstrap and Acceptance on main."
      open "https://github.com/Gagan71-71/Project/actions/workflows/project-mac-runner-bootstrap.yml"
    fi
  fi
fi

if [[ -z "$secret_status" ]]; then
  if command -v pbcopy >/dev/null 2>&1 && pbcopy < "$TOKEN_FILE"; then
    clipboard_status="The new token has been copied to your clipboard."
  else
    clipboard_status="Clipboard copy was unavailable. TextEdit will open the owner-only token file."
    open -a TextEdit "$TOKEN_FILE"
  fi
  secret_status="$clipboard_status Add or replace the repository Actions secret OLLAMA_GATEWAY_TOKEN in the browser."
  dispatch_status="After saving the secret, run Project Mac Runner Bootstrap and Acceptance on main."
  open "https://github.com/Gagan71-71/Project/settings/secrets/actions"
fi

osascript - "$secret_status" "$dispatch_status" "$TOKEN_FILE" <<'APPLESCRIPT'
on run argv
  set secretStatus to item 1 of argv
  set dispatchStatus to item 2 of argv
  set tokenPath to item 3 of argv
  set dialogText to "Gateway token prepared on this Mac." & linefeed & linefeed & secretStatus & linefeed & linefeed & dispatchStatus & linefeed & linefeed & "The token file is stored with owner-only permissions at:" & linefeed & tokenPath & linefeed & linefeed & "Do not paste the token into ChatGPT, issues, commits, or logs."
  display dialog dialogText with title "Project Ollama Gateway Setup" buttons {"OK"} default button "OK"
end run
APPLESCRIPT

echo "Gateway token preparation finished. No token value was printed."
