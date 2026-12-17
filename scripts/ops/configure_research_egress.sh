#!/usr/bin/env bash
# Keep Squid's research-provider allowlist in step with the version-controlled
# manifest config/egress/research_providers_domains.txt.
#
# Usage (from the repository root):
#   bash scripts/ops/configure_research_egress.sh --check     # report what is missing; change nothing
#   bash scripts/ops/configure_research_egress.sh --dry-run   # show the exact edit; change nothing
#   bash scripts/ops/configure_research_egress.sh --apply     # back up, edit, validate, reload, verify
# Options:
#   --conf PATH        use this squid.conf instead of the one Squid is running with
#   --acl-name NAME    the dstdomain ACL to add hosts to (default: research_domains, or the
#                      dstdomain ACL that already lists api.openalex.org or api.crossref.org)
#   --manifest PATH    a different manifest (default: config/egress/research_providers_domains.txt)
#   --no-network       skip the connection checks through the proxy
#   --no-reload        edit and validate, but do not reload a running Squid
#   --start            with --apply: if Squid is not running, start it (Homebrew's
#                      "brew services" when it manages this settings file, else squid -f)
#
# What --apply changes: only a block between
#   # BEGIN formidable-research-providers ... and # END formidable-research-providers
# inside the research ACL (in squid.conf, or in the ACL's domain-list file). Every
# other line, ACL and http_access rule is left exactly as it was. Hosts the ACL
# already covers are not added again, so running it twice changes nothing.
# The file is backed up first and checked with `squid -k parse`; if the check
# shows a new error the backup is put back and Squid is NOT reloaded.
#
# It never prints the proxy address, API keys or any squid.conf line other than
# acl/http_access rules. It never uses sudo by itself: if the settings file is not
# writable by you, it stops and says why.
#
# Exit codes: 0 ok; 1 hosts missing (--check), a failed validation or a failed
# check; 3 Squid, its settings or the research ACL could not be identified
# (nothing changed); 64 usage.
# Written for macOS's default bash 3.2.

set -u
MODE=""; CONF=""; ACL_NAME=""; MANIFEST=""; NETWORK=1; RELOAD=1; START=0
while [ $# -gt 0 ]; do
  case "$1" in
    --check) MODE=check ;;
    --dry-run) MODE=dry-run ;;
    --apply) MODE=apply ;;
    --conf) shift; CONF="${1:-}" ;;
    --conf=*) CONF="${1#--conf=}" ;;
    --acl-name) shift; ACL_NAME="${1:-}" ;;
    --acl-name=*) ACL_NAME="${1#--acl-name=}" ;;
    --manifest) shift; MANIFEST="${1:-}" ;;
    --manifest=*) MANIFEST="${1#--manifest=}" ;;
    --no-network) NETWORK=0 ;;
    --no-reload) RELOAD=0 ;;
    --start) START=1 ;;
    -h|--help) sed -n '2,35p' "$0"; exit 0 ;;
    *) echo "Unknown option: $1 (try --help)" >&2; exit 64 ;;
  esac
  shift
done
[ -n "$MODE" ] || { echo "Choose one of --check, --dry-run or --apply (try --help)." >&2; exit 64; }
case "$ACL_NAME" in ""|[A-Za-z_]*) ;; *) echo "Bad --acl-name." >&2; exit 64 ;; esac
case "$ACL_NAME" in *[!A-Za-z0-9_-]*) echo "Bad --acl-name." >&2; exit 64 ;; esac

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$REPO_ROOT" || exit 1
[ -n "$MANIFEST" ] || MANIFEST="$REPO_ROOT/config/egress/research_providers_domains.txt"
HELPER="$REPO_ROOT/scripts/ops/research_egress_acl.py"
if command -v python3 >/dev/null 2>&1; then PY=python3; else PY=python; fi
FAILED=0
say() { printf '%s\n' "$1"; }
step() { printf '\n== %s\n' "$1"; }

[ -f "$MANIFEST" ] || { say "STOP: manifest not found: $MANIFEST"; exit 3; }

# --------------------------------------------------------------- 1. Find Squid
step "1. Finding Squid and the settings file it uses"
SQUID_BIN="${SQUID_BIN:-$(command -v squid || true)}"
if [ -z "$SQUID_BIN" ]; then
  for c in /opt/homebrew/opt/squid/sbin/squid /usr/local/opt/squid/sbin/squid /opt/homebrew/sbin/squid \
           /usr/local/sbin/squid /usr/sbin/squid; do
    [ -x "$c" ] && SQUID_BIN="$c" && break
  done
fi
[ -n "$SQUID_BIN" ] && [ -x "$SQUID_BIN" ] || { say "STOP: Squid is not installed on this computer."; exit 3; }

SQUID_PID="$(pgrep -x squid 2>/dev/null | head -1 || true)"
RUNNING_CONF=""
if [ -n "$SQUID_PID" ]; then
  args="$(ps -o args= -p "$SQUID_PID" 2>/dev/null || true)"
  RUNNING_CONF="$(printf '%s\n' "$args" | awk '{for(i=1;i<NF;i++) if($i=="-f"){print $(i+1); exit}}')"
fi
if [ -z "$CONF" ]; then CONF="${SQUID_CONF:-$RUNNING_CONF}"; fi
if [ -z "$CONF" ]; then
  CONF="$("$SQUID_BIN" -k parse 2>&1 | awk -F'Processing Configuration File: ' 'NF>1{split($2,a," "); print a[1]; exit}')"
fi
if [ -z "$CONF" ] || [ ! -f "$CONF" ]; then
  for c in /opt/homebrew/etc/squid.conf /usr/local/etc/squid.conf /etc/squid/squid.conf; do
    [ -f "$c" ] && CONF="$c" && break
  done
fi
[ -n "$CONF" ] && [ -f "$CONF" ] || { say "STOP: could not identify the active squid.conf. Pass --conf PATH."; exit 3; }
if [ -n "$RUNNING_CONF" ] && [ "$RUNNING_CONF" != "$CONF" ]; then
  say "Note: the running Squid was started with a different settings file than --conf; it will not be reloaded."
  RELOAD=0
fi
say "Squid: $SQUID_BIN (running: $([ -n "$SQUID_PID" ] && echo yes || echo no))"
say "Settings file: $CONF"

# ---------------------------------------------------------------- 2. Plan
step "2. Comparing the research ACL with the manifest"
PLAN_ARGS=(--conf "$CONF" --manifest "$MANIFEST")
[ -n "$ACL_NAME" ] && PLAN_ARGS=("${PLAN_ARGS[@]}" --acl-name "$ACL_NAME")
PLAN="$("$PY" "$HELPER" plan "${PLAN_ARGS[@]}")"; rc=$?
field() { printf '%s' "$PLAN" | "$PY" -c "import json,sys
try: d=json.load(sys.stdin)
except ValueError: d={'error': 'the planning helper gave no readable answer'}
v=d.get('$1'); print(' '.join(v) if isinstance(v,list) else ('' if v is None else v))" 2>/dev/null; }
if [ "$rc" -ne 0 ]; then
  say "STOP: $(field error)"
  say "Current access rules:"; grep -nE '^[[:space:]]*(acl|http_access)[[:space:]]' "$CONF" | sed 's/^/   /'
  exit 3
fi
ACL="$(field acl_name)"; TARGET="$(field target)"; MISSING="$(field not_yet_allowed)"
say "Research ACL: $ACL (hosts kept in $( [ "$(field mode)" = file ] && echo "its domain list file $TARGET" || echo "squid.conf"))"
TOTAL="$(field manifest_hosts | wc -w | tr -d ' ')"; NOTYET="$(field not_yet_allowed | wc -w | tr -d ' ')"
say "Manifest hosts: $TOTAL; already allowed: $((TOTAL - NOTYET))"
if [ -n "$MISSING" ]; then say "Missing: $MISSING"; else say "Missing: none"; fi

if [ "$MODE" = check ] && [ -n "$MISSING" ]; then FAILED=1; fi

# --------------------------------------------------- 3. Dry run / apply the edit
NEW="$(mktemp "${TMPDIR:-/tmp}/research-egress.XXXXXX")"
trap 'rm -f "$NEW"' EXIT
"$PY" "$HELPER" render "${PLAN_ARGS[@]}" --output "$NEW" >/dev/null || { say "STOP: could not render the change."; exit 3; }
if cmp -s "$TARGET" "$NEW"; then
  CHANGE=0; say "No edit needed: the settings already match the manifest."
else
  CHANGE=1
fi

if [ "$MODE" = dry-run ] && [ "$CHANGE" -eq 1 ]; then
  step "3. The edit --apply would make (nothing has been changed)"
  diff -u "$TARGET" "$NEW" | sed -e '1,2d'
fi

parse_errors() { "$SQUID_BIN" -k parse -f "$CONF" 2>&1 | grep -E 'FATAL|ERROR|Bungled' | sed 's/^[0-9/ :.|]*//' | sort -u; }

if [ "$MODE" = apply ]; then
  step "3. Backing up, editing and validating"
  if [ "$CHANGE" -eq 1 ]; then
    if [ ! -w "$TARGET" ]; then
      say "STOP: $TARGET is not writable by your user, so nothing was changed."
      say "If this Squid is managed as root, rerun the same command with sudo in front after reading this script."
      exit 3
    fi
    BEFORE="$(parse_errors)"
    BACKUP="$TARGET.bak-research-$(date +%Y%m%d-%H%M%S)"
    cp -p "$TARGET" "$BACKUP" || { say "STOP: could not back up $TARGET"; exit 1; }
    say "Backup: $BACKUP"
    cat "$NEW" > "$TARGET"
    "$SQUID_BIN" -k parse -f "$CONF" >/dev/null 2>&1; prc=$?
    AFTER="$(parse_errors)"
    NEWERR="$(comm -13 <(printf '%s\n' "$BEFORE") <(printf '%s\n' "$AFTER") | sed '/^$/d')"
    if [ "$prc" -ne 0 ] || [ -n "$NEWERR" ]; then
      cat "$BACKUP" > "$TARGET"
      say "STOP: squid -k parse rejected the edit, so the backup was put back and Squid was not reloaded."
      printf '%s\n' "$NEWERR" | head -5 | sed 's/^/   /'
      exit 1
    fi
    say "Validated with squid -k parse: no new errors."
    say "Managed block now lists: $(field missing_hosts)"
  else
    "$SQUID_BIN" -k parse -f "$CONF" >/dev/null 2>&1 && say "squid -k parse: OK" || { say "squid -k parse reports a problem in the existing settings (unchanged)."; FAILED=1; }
  fi

  step "4. Reloading Squid"
  if [ "$CHANGE" -eq 0 ]; then
    say "Not needed: nothing changed."
  elif [ "$RELOAD" -eq 0 ]; then
    say "Skipped (--no-reload or a different settings file is running)."
  elif [ -z "$SQUID_PID" ]; then
    say "Squid is not running; the new list takes effect when it starts."
  elif "$SQUID_BIN" -k reconfigure -f "$CONF" >/dev/null 2>&1; then
    sleep 2; say "Reloaded with squid -k reconfigure."
  else
    say "FAIL: squid -k reconfigure did not succeed. The edited file is valid; restart Squid your usual way."
    FAILED=1
  fi
fi

if [ "$START" -eq 1 ] && [ "$MODE" = apply ] && ! pgrep -x squid >/dev/null 2>&1; then
  step "4b. Starting Squid"
  BREW_CONF=""
  command -v brew >/dev/null 2>&1 && BREW_CONF="$(brew --prefix 2>/dev/null)/etc/squid.conf"
  if [ -n "$BREW_CONF" ] && [ "$CONF" = "$BREW_CONF" ] && brew services list 2>/dev/null | awk '$1=="squid"{f=1} END{exit !f}'; then
    brew services start squid >/dev/null 2>&1; how="brew services start squid"
  else
    "$SQUID_BIN" -f "$CONF" >/dev/null 2>&1; how="squid -f <settings file>"
  fi
  i=0; while [ $i -lt 10 ] && ! pgrep -x squid >/dev/null 2>&1; do sleep 1; i=$((i + 1)); done
  if pgrep -x squid >/dev/null 2>&1; then say "Started with $how."
  else say "FAIL: Squid did not start ($how). Its own log says why."; FAILED=1; fi
fi

# --------------------------------------------------------------- 5. Verify
if [ "$NETWORK" -eq 1 ] && [ "$MODE" != dry-run ]; then
  step "5. Checking connections through the proxy (no credentials are sent)"
  PROXY="${SYCO_PUBLIC_EGRESS_PROXY:-}"
  if [ -z "$PROXY" ] && [ -f .env ]; then
    PROXY="$("$PY" - <<'PYEOF' 2>/dev/null
try:
    from dotenv import dotenv_values
    print((dotenv_values(".env").get("SYCO_PUBLIC_EGRESS_PROXY") or "").strip())
except Exception:
    pass
PYEOF
)"
  fi
  if [ -n "$PROXY" ]; then
    # Does the app's proxy setting point at this Squid? Compared without printing either address.
    if ! PROXY_VALUE="$PROXY" "$PY" - "$CONF" <<'PYEOF' 2>/dev/null
import os, sys
from urllib.parse import urlsplit
u = urlsplit(os.environ["PROXY_VALUE"])
ports = []
for line in open(sys.argv[1], encoding="utf-8", errors="replace"):
    parts = line.split()
    if len(parts) >= 2 and parts[0] == "http_port":
        ports.append(parts[1])
def matches(p):
    host, _, port = p.rpartition(":")
    if not port.isdigit() or int(port) != (u.port or 0):
        return False
    return host in ("", "0.0.0.0", u.hostname) or (host in ("127.0.0.1", "localhost") and u.hostname in ("127.0.0.1", "localhost"))
sys.exit(0 if any(matches(p) for p in ports) else 1)
PYEOF
    then
      say "  Note: the app's proxy setting points at a different address or port than this Squid's http_port"
      say "  (addresses not shown). The checks below test the app's setting."
    fi
  fi
  if [ -z "$PROXY" ]; then
    port="$(awk '$1=="http_port"{print $2; exit}' "$CONF")"
    case "$port" in *:*) PROXY="http://$port" ;; [0-9]*) PROXY="http://127.0.0.1:$port" ;; esac
  fi
  if [ -z "$PROXY" ]; then
    say "Skipped: no proxy address in SYCO_PUBLIC_EGRESS_PROXY, ./.env or squid.conf."
  elif ! pgrep -x squid >/dev/null 2>&1; then
    say "Skipped: Squid is not running."
  else
    tunnel() { curl -sS -o /dev/null --noproxy '' --proxy "$PROXY" --max-time 20 -I -w '%{http_connect}' "https://$1/" 2>/dev/null; }
    blocked=""; unreachable=""
    for host in $(field manifest_hosts); do
      code="$(tunnel "$host")"
      case "$code" in
        200) say "  allowed      $host" ;;
        403|407) say "  REFUSED      $host (Squid's allowlist refused it: $code)"; blocked="$blocked $host" ;;
        ""|000) say "  NO ANSWER    $host (the proxy itself did not answer)"; blocked="$blocked $host" ;;
        *) say "  unreachable  $host (Squid allowed it but could not connect: ${code:-no answer})"; unreachable="$unreachable $host" ;;
      esac
    done
    [ -n "$unreachable" ] && say "  Unreachable hosts are a network or provider outage, not an allowlist problem (warning only)."
    code="$(tunnel example.com)"
    if [ "$code" = 403 ]; then say "  refused  example.com (expected: unlisted sites stay blocked)"
    elif [ -z "$code" ] || [ "$code" = 000 ]; then say "  FAIL: could not test example.com because the proxy did not answer"; FAILED=1
    else say "  FAIL: example.com was not refused (proxy answered ${code:-nothing}); the allowlist may be open"; FAILED=1; fi
    [ -n "$blocked" ] && FAILED=1
  fi
fi

echo
if [ "$FAILED" -eq 0 ]; then say "RESULT: OK ($MODE)"; else say "RESULT: NEEDS ATTENTION ($MODE)"; fi
exit $FAILED
