#!/bin/bash
set -e
PLIST="$HOME/Library/LaunchAgents/com.researchworkspace.monitor.plist"
launchctl unload "$PLIST" >/dev/null 2>&1 || true
rm -f "$PLIST"
echo "Removed Research Workspace daily monitor."
