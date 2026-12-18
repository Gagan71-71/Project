#!/usr/bin/env bash
# Stop the Mac fallback proxy. Cloud runs are unaffected: they never use the Mac.
#   bash scripts/ops/mac_squid_stop.sh
# Exit 0 stopped, 1 still running, 3 not found.
set -u
cd "$(dirname "$0")/../.." || exit 3
. scripts/ops/mac_squid_lib.sh
mac_squid_find
if [ -z "$SQUID_BIN" ] || [ ! -f "$SQUID_CONF" ]; then echo "Squid or its settings file not found."; exit 3; fi
if ! mac_squid_running; then echo "Squid is already stopped."; exit 0; fi
if mac_squid_brew_managed; then brew services stop squid >/dev/null 2>&1; else "$SQUID_BIN" -k shutdown -f "$SQUID_CONF"; fi
i=0
while [ $i -lt 30 ]; do
  if ! mac_squid_running; then echo "Squid stopped."; exit 0; fi
  sleep 1; i=$((i + 1))
done
echo "Squid is still running."
exit 1
