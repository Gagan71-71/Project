#!/bin/bash
set -euo pipefail

choice="$(osascript -e 'button returned of (display dialog "This legacy one-shot setup is retired. It targets the stale hotfix/autonomous-orchestrator-2026-12-14 branch and must not be used for current activation. Use the current activation tools and runbook instead." with title "Legacy Setup Retired" buttons {"Cancel", "Open Runbook"} default button "Open Runbook")')"
if [[ "$choice" == "Open Runbook" ]]; then
  open "https://github.com/Gagan71-71/Project/blob/main/docs/MAC_OLLAMA_GATEWAY_ACTIVATION.md"
fi
