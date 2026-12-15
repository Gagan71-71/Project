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

if command -v pbcopy >/dev/null 2>&1 && pbcopy < "$TOKEN_FILE"; then
  clipboard_status="The new token has been copied to your clipboard."
else
  clipboard_status="Clipboard copy was unavailable. TextEdit will open the owner-only token file."
  open -a TextEdit "$TOKEN_FILE"
fi

open "https://github.com/Gagan71-71/Project/settings/secrets/actions"

osascript - "$clipboard_status" "$TOKEN_FILE" <<'APPLESCRIPT'
on run argv
  set clipboardStatus to item 1 of argv
  set tokenPath to item 2 of argv
  set dialogText to "Gateway token prepared on this Mac." & linefeed & linefeed & clipboardStatus & linefeed & linefeed & "Create or replace the repository Actions secret named OLLAMA_GATEWAY_TOKEN. Paste the copied value into the secret field." & linefeed & linefeed & "The token file is stored with owner-only permissions at:" & linefeed & tokenPath & linefeed & linefeed & "Do not paste the token into ChatGPT, issues, commits, or logs."
  display dialog dialogText with title "Project Ollama Gateway Setup" buttons {"OK"} default button "OK"
end run
APPLESCRIPT

echo "Opened GitHub Actions secrets. Add the copied value as OLLAMA_GATEWAY_TOKEN."
