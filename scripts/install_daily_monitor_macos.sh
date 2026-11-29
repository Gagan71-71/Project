#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
if [ ! -x "$PY" ]; then echo "Create the app environment first by running RUN_RESEARCH_WORKSPACE.command"; exit 1; fi
PLIST="$HOME/Library/LaunchAgents/com.researchworkspace.monitor.plist"
mkdir -p "$(dirname "$PLIST")"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>com.researchworkspace.monitor</string>
<key>ProgramArguments</key><array><string>$PY</string><string>$ROOT/scripts/run_project_monitor.py</string></array>
<key>WorkingDirectory</key><string>$ROOT</string>
<key>StartCalendarInterval</key><dict><key>Hour</key><integer>7</integer><key>Minute</key><integer>0</integer></dict>
<key>RunAtLoad</key><false/>
<key>StandardOutPath</key><string>$ROOT/data/monitor_logs/launchd.out.log</string>
<key>StandardErrorPath</key><string>$ROOT/data/monitor_logs/launchd.err.log</string>
</dict></plist>
EOF
mkdir -p "$ROOT/data/monitor_logs"
launchctl unload "$PLIST" >/dev/null 2>&1 || true
launchctl load "$PLIST"
echo "Installed daily 7:00 AM literature monitor: $PLIST"
