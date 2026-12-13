#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "\${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_DIR="\${HOME}/.config/project"
ENV_FILE="$ENV_DIR/ollama-gateway.env"
LAUNCH_AGENTS="\${HOME}/Library/LaunchAgents"
PLIST="$LAUNCH_AGENTS/com.gagan71.project.ollama-gateway.plist"
LABEL="com.gagan71.project.ollama-gateway"

if [[ ! -f "$ENV_FILE" ]]; then
  mkdir -p "$ENV_DIR"
  cp "$REPO_ROOT/config/ollama-gateway.env.example" "$ENV_FILE"
  chmod 600 "$ENV_FILE"
  echo "Created $ENV_FILE. Set OLLAMA_MODEL and OLLAMA_GATEWAY_TOKEN, then rerun this installer." >&2
  exit 2
fi

chmod 600 "$ENV_FILE"
mkdir -p "$LAUNCH_AGENTS" "\${HOME}/Library/Logs"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/bash</string>
    <string>$REPO_ROOT/scripts/ops/run_ollama_gateway.sh</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>\${HOME}/Library/Logs/project-ollama-gateway.log</string>
  <key>StandardErrorPath</key><string>\${HOME}/Library/Logs/project-ollama-gateway-error.log</string>
  <key>ProcessType</key><string>Background</string>
</dict>
</plist>
EOF
chmod 600 "$PLIST"
plutil -lint "$PLIST"
launchctl bootout "gui/$(id -u)" "$PLIST" >/dev/null 2>&1 || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
launchctl kickstart -k "gui/$(id -u)/$LABEL"
echo "Installed and started $LABEL. Service binds only to 127.0.0.1."
