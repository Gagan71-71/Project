# shellcheck shell=bash
# Shared helpers for the Mac Squid fallback scripts (mac_squid_status/start/stop/health.sh).
# Sourced, not run. Written for macOS's default bash 3.2; no GNU-only flags.
#
# The proxy address is never typed into these scripts or the repository: it is read from the
# http_port line of the Squid settings file Squid itself uses.
#
# Overrides: SQUID_CONF (settings file), SQUID_BIN (squid binary).

mac_squid_find() {
  SQUID_BIN="${SQUID_BIN:-}"
  if [ -z "$SQUID_BIN" ]; then
    for c in /opt/homebrew/opt/squid/sbin/squid /opt/homebrew/sbin/squid /usr/local/opt/squid/sbin/squid \
             /usr/local/sbin/squid /usr/sbin/squid; do
      if [ -x "$c" ]; then SQUID_BIN="$c"; break; fi
    done
  fi
  [ -n "$SQUID_BIN" ] || SQUID_BIN="$(command -v squid 2>/dev/null || true)"
  SQUID_CONF="${SQUID_CONF:-}"
  if [ -z "$SQUID_CONF" ]; then
    for c in /opt/homebrew/etc/squid.conf /usr/local/etc/squid.conf /etc/squid/squid.conf; do
      if [ -f "$c" ]; then SQUID_CONF="$c"; break; fi
    done
  fi
}

# Prints the first http_port address:port (e.g. 100.x.y.z:3128). Empty if none is found.
mac_squid_endpoint() {
  [ -f "$SQUID_CONF" ] || return 0
  awk '$1 == "http_port" { print $2; exit }' "$SQUID_CONF"
}

# Classifies the address Squid listens on: loopback, tailscale, wildcard or other.
mac_squid_bind_kind() {
  ep="$1"
  case "$ep" in
    127.0.0.1:*|localhost:*|\[::1\]:*) echo loopback ;;
    100.*:*)
      second="$(echo "$ep" | cut -d. -f2)"
      if [ "$second" -ge 64 ] 2>/dev/null && [ "$second" -le 127 ] 2>/dev/null; then echo tailscale; else echo other; fi ;;
    0.0.0.0:*|\[::\]:*) echo wildcard ;;
    *:*) echo other ;;
    [0-9]*) echo wildcard ;;   # a bare port: Squid listens on every interface
    *) echo other ;;
  esac
}

mac_squid_running() {
  [ -n "$SQUID_BIN" ] && [ -f "$SQUID_CONF" ] || return 1
  "$SQUID_BIN" -k check -f "$SQUID_CONF" >/dev/null 2>&1
}

mac_squid_brew_managed() {
  command -v brew >/dev/null 2>&1 || return 1
  case "$SQUID_CONF" in "$(brew --prefix 2>/dev/null)"/etc/squid.conf) ;; *) return 1 ;; esac
  brew services list 2>/dev/null | awk '$1 == "squid" { found = 1 } END { exit found ? 0 : 1 }'
}

mac_tailscale_state() {
  ts=""
  for c in tailscale /Applications/Tailscale.app/Contents/MacOS/Tailscale; do
    if command -v "$c" >/dev/null 2>&1 || [ -x "$c" ]; then ts="$c"; break; fi
  done
  if [ -z "$ts" ]; then echo "unknown (Tailscale command line not found)"; return 0; fi
  if "$ts" status >/dev/null 2>&1; then echo "connected"; else echo "not connected"; fi
}
