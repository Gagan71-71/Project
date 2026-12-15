#!/bin/bash
set -euo pipefail

osascript -e 'display dialog "This legacy one-shot setup is retired. It targets the stale hotfix/autonomous-orchestrator-2026-12-14 branch and must not be used for current activation. Use the three current activation tools from the Project Mac Autonomous Activation Tools ZIP and follow docs/MAC_OLLAMA_GATEWAY_ACTIVATION.md." with title "Legacy Setup Retired" buttons {"Open Runbook", "Cancel"} default button "Open Runbook"'
