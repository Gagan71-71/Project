#!/usr/bin/env bash
# Start the Mac fallback proxy with the settings file it already has. Never edits the settings.
#   bash scripts/ops/mac_squid_start.sh
# Uses Homebrew's "brew services" when it manages this settings file, else squid -f.
# Exit 0 running, 1 failed to start, 2 refused (unsafe listen address), 3 not found.
set -u
cd "$(dirname "$0")/../.." || exit 3
. scripts/ops/mac_squid_lib.sh
mac_squid_find
if [ -z "$SQUID_BIN" ] || [ ! -f "$SQUID_CONF" ]; then echo "Squid or its settings file not found."; exit 3; fi
EP="$(mac_squid_endpoint)"
KIND="$(mac_squid_bind_kind "$EP")"
if [ "$KIND" = wildcard ] || [ "$KIND" = other ]; then
  echo "Not starting: Squid would listen on ${EP:-an unknown address} ($KIND). Bind http_port to the Mac's Tailscale address."
  exit 2
fi
if mac_squid_running; then echo "Squid is already running on $EP."; exit 0; fi
if ! "$SQUID_BIN" -k parse -f "$SQUID_CONF" >/dev/null 2>&1; then
  echo "Not starting: the settings file does not parse. Run: $SQUID_BIN -k parse -f $SQUID_CONF"; exit 1
fi
if mac_squid_brew_managed; then brew services start squid >/dev/null 2>&1; else "$SQUID_BIN" -f "$SQUID_CONF"; fi
i=0
while [ $i -lt 15 ]; do
  if mac_squid_running; then echo "Squid is running on $EP."; exit 0; fi
  sleep 1; i=$((i + 1))
done
echo "Squid did not start. See its cache log (cache_log in $SQUID_CONF)."
exit 1
