#!/usr/bin/env bash
# Report the Mac fallback proxy's state. Changes nothing.
#   bash scripts/ops/mac_squid_status.sh
# Exit 0 running, 1 stopped, 3 Squid or its settings file not found.
set -u
cd "$(dirname "$0")/../.." || exit 3
. scripts/ops/mac_squid_lib.sh
mac_squid_find
[ -n "$SQUID_BIN" ] || { echo "Squid: not installed (brew install squid)"; exit 3; }
[ -f "$SQUID_CONF" ] || { echo "Squid settings file: not found (set SQUID_CONF=/path/to/squid.conf)"; exit 3; }
EP="$(mac_squid_endpoint)"
KIND="$(mac_squid_bind_kind "$EP")"
echo "Squid binary:      $SQUID_BIN"
echo "Settings file:     $SQUID_CONF"
echo "Listens on:        ${EP:-unknown} ($KIND)"
case "$KIND" in
  wildcard) echo "WARNING: Squid listens on every interface. Bind it to the Tailscale address only; never expose 3128." ;;
  other)    echo "WARNING: Squid listens on an address that is neither loopback nor Tailscale." ;;
esac
echo "Tailscale:         $(mac_tailscale_state)"
if grep -q '^include .*squid\.policy\.conf' "$SQUID_CONF"; then
  echo "Shared policy:     included"
else
  echo "Shared policy:     NOT included (see docs/RESEARCH_EGRESS_RUNBOOK.md, 'Mac hardening')"
fi
if mac_squid_running; then echo "Squid:             running"; RC=0; else echo "Squid:             stopped"; RC=1; fi
if command -v python3 >/dev/null 2>&1; then
  missing="$(bash scripts/ops/configure_research_egress.sh --check --conf "$SQUID_CONF" --no-network 2>/dev/null \
            | sed -n 's/^Missing: //p' | head -1)"
  echo "Allowlist missing: ${missing:-unknown}"
fi
exit $RC
