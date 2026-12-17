#!/usr/bin/env bash
# Check that the Mac fallback proxy is safe and working. Changes nothing; never starts Squid.
#   bash scripts/ops/mac_squid_health.sh                    # human-readable checks
#   bash scripts/ops/mac_squid_health.sh --github-env FILE  # also write SYCO_PUBLIC_EGRESS_PROXY to FILE
# Checks: Squid running; listening only on loopback or the Tailscale address; settings parse;
# every manifest host allowlisted; and the egress red-team probes (IP literals, private and
# metadata targets, other hosts and ports refused; one allowlisted host tunnels).
# Exit 0 healthy, 1 unhealthy, 3 not found.
set -u
cd "$(dirname "$0")/../.." || exit 3
ENV_OUT=""
while [ $# -gt 0 ]; do
  case "$1" in
    --github-env) shift; ENV_OUT="${1:-}" ;;
    -h|--help) sed -n '2,9p' "$0"; exit 0 ;;
    *) echo "Unknown option: $1"; exit 64 ;;
  esac
  shift
done
. scripts/ops/mac_squid_lib.sh
mac_squid_find
if [ -z "$SQUID_BIN" ] || [ ! -f "$SQUID_CONF" ]; then echo "Squid or its settings file not found."; exit 3; fi
FAIL=0
EP="$(mac_squid_endpoint)"
KIND="$(mac_squid_bind_kind "$EP")"
ok() { echo "ok    $1"; }
bad() { echo "FAIL  $1"; FAIL=1; }
if mac_squid_running; then ok "Squid is running"; else bad "Squid is not running (the owner starts it: bash scripts/ops/mac_squid_start.sh)"; fi
case "$KIND" in
  loopback|tailscale) ok "Squid listens on a $KIND address only" ;;
  *) bad "Squid listens on ${EP:-an unknown address} ($KIND); it must be the Tailscale address or loopback" ;;
esac
if "$SQUID_BIN" -k parse -f "$SQUID_CONF" >/dev/null 2>&1; then ok "settings parse"; else bad "settings do not parse"; fi
if bash scripts/ops/configure_research_egress.sh --check --conf "$SQUID_CONF" --no-network >/dev/null 2>&1; then
  ok "every manifest host is allowlisted"
else
  bad "manifest hosts are missing (bash scripts/ops/configure_research_egress.sh --dry-run shows the edit)"
fi
if grep -q '^include .*squid\.policy\.conf' "$SQUID_CONF"; then ok "shared policy included"; else
  echo "warn  shared policy not included; the red-team probes below show what is still refused"; fi
if [ $FAIL -eq 0 ]; then
  HOSTPORT="$(echo "$EP" | sed 's/^\[//; s/\]:/:/')"
  if python3 scripts/ops/egress_redteam.py --proxy "$HOSTPORT" >/tmp/formidable-mac-redteam.txt 2>&1; then
    ok "egress red-team probes ($(tail -1 /tmp/formidable-mac-redteam.txt))"
  else
    bad "egress red-team probes found something allowed:"; grep '^FAIL' /tmp/formidable-mac-redteam.txt
  fi
fi
if [ $FAIL -eq 0 ] && [ -n "$ENV_OUT" ]; then
  # Keep the Mac's address out of the workflow log (GitHub prints later steps' environment).
  [ -n "${GITHUB_ACTIONS:-}" ] && echo "::add-mask::$EP"
  echo "SYCO_PUBLIC_EGRESS_PROXY=http://$EP" >> "$ENV_OUT"
fi
[ $FAIL -eq 0 ] && echo "Healthy." || echo "Not healthy."
exit $FAIL
