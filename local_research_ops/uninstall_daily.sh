#!/bin/bash
set -euo pipefail
PLIST="$HOME/Library/LaunchAgents/com.independentresearch.workspace.qa.plist"; launchctl bootout "gui/$(id -u)" "$PLIST" >/dev/null 2>&1 || true; rm -f "$PLIST"; echo 'Daily QA schedule removed.'
