#!/bin/bash
set -euo pipefail

URL="$(osascript <<'APPLESCRIPT'
on run
  set dialogResult to display dialog "Paste the exact gateway endpoint from the Mac bootstrap artifact (it must end in /v1/triage):" default answer "" with title "Project Ollama Gateway URL"
  return text returned of dialogResult
end run
APPLESCRIPT
)"

if [[ ! "$URL" =~ ^https://[A-Za-z0-9.-]+\.ts\.net/v1/triage$ ]]; then
  osascript -e 'display dialog "That URL is not a valid Tailscale HTTPS gateway endpoint ending in /v1/triage." with title "Invalid Gateway URL" buttons {"OK"}'
  exit 1
fi

configured="false"
if command -v gh >/dev/null 2>&1 && gh auth status --hostname github.com >/dev/null 2>&1; then
  if gh variable set OLLAMA_GATEWAY_URL --repo Gagan71-71/Project --body "$URL"; then
    configured="true"
  fi
fi

if [[ "$configured" == "true" ]]; then
  if gh workflow run ollama-gateway-live-acceptance.yml --repo Gagan71-71/Project --ref main; then
    open "https://github.com/Gagan71-71/Project/actions/workflows/ollama-gateway-live-acceptance.yml"
    osascript -e 'display dialog "OLLAMA_GATEWAY_URL was saved and the live gateway acceptance workflow was dispatched on main." with title "Gateway URL Configured" buttons {"OK"}'
  else
    open "https://github.com/Gagan71-71/Project/actions/workflows/ollama-gateway-live-acceptance.yml"
    osascript -e 'display dialog "OLLAMA_GATEWAY_URL was saved, but automatic dispatch was unavailable. Run Ollama Gateway Live Acceptance on main from the Actions page." with title "Gateway URL Saved" buttons {"OK"}'
  fi
else
  printf '%s' "$URL" | pbcopy
  open "https://github.com/Gagan71-71/Project/settings/variables/actions"
  osascript -e 'display dialog "The endpoint was copied to the clipboard. Create or replace the repository Actions variable named OLLAMA_GATEWAY_URL, then run Ollama Gateway Live Acceptance on main." with title "Gateway URL Setup" buttons {"OK"}'
fi
