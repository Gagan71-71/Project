#!/bin/bash
set -euo pipefail
OPS_DIR="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$OPS_DIR/.." && pwd)"
if [[ -x "$ROOT/.venv/bin/python" ]]; then PY="$ROOT/.venv/bin/python"; elif [[ -x "$ROOT/.venv311/bin/python" ]]; then PY="$ROOT/.venv311/bin/python"; elif command -v python3 >/dev/null 2>&1; then PY="$(command -v python3)"; else echo 'Python 3 not found'; exit 1; fi
PLIST="$HOME/Library/LaunchAgents/com.independentresearch.workspace.qa.plist"; mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>com.independentresearch.workspace.qa</string>
<key>ProgramArguments</key><array><string>$PY</string><string>$OPS_DIR/daily_orchestrator.py</string></array>
<key>WorkingDirectory</key><string>$ROOT</string>
<key>StartCalendarInterval</key><dict><key>Hour</key><integer>2</integer><key>Minute</key><integer>0</integer></dict>
<key>StandardOutPath</key><string>$OPS_DIR/launchd.stdout.log</string>
<key>StandardErrorPath</key><string>$OPS_DIR/launchd.stderr.log</string>
</dict></plist>
EOF
plutil -lint "$PLIST"; launchctl bootout "gui/$(id -u)" "$PLIST" >/dev/null 2>&1 || true; launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Installed daily QA at 2:00 AM. Run immediately: $OPS_DIR/run_now.sh"
