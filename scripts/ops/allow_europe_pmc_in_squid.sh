#!/usr/bin/env bash
# Allow Europe PMC (www.ebi.ac.uk) through the local Squid egress allowlist,
# then run the egress validation checks, in one command.
#
# Why: the application already allowlists www.ebi.ac.uk (ALLOWED_PROVIDER_HOSTS
# in src/sycophancy_search/secure_egress.py), but the operator's Squid policy did
# not, so every Europe PMC request got "CONNECT tunnel failed, response 403".
#
# What it changes: exactly one host, www.ebi.ac.uk, is added to the SAME Squid
# acl that already allows api.crossref.org. Nothing else in Squid changes. The
# settings file is backed up first, checked with `squid -k parse`, and restored
# automatically if the check fails.
#
# Safety: the proxy URL and other .env values are never printed. The script asks
# once before editing (skip with --yes). With --check-only it edits nothing and
# only runs the validation steps.
#
# Usage (from the repository root):
#   bash scripts/ops/allow_europe_pmc_in_squid.sh            # diagnose, ask, fix, validate
#   bash scripts/ops/allow_europe_pmc_in_squid.sh --check-only
#   bash scripts/ops/allow_europe_pmc_in_squid.sh --yes
#   bash scripts/ops/allow_europe_pmc_in_squid.sh --host api.anthropic.com
#
# --host picks which one host to add. Only two are accepted: www.ebi.ac.uk
# (Europe PMC, the default) and api.anthropic.com (Claude, for the Claude Code
# subscription backend of scripts/ops/causal_evidence_run.py). Any other value
# is refused, so this script can never be used to open Squid more widely.
#
# Written for macOS's default bash 3.2 (no associative arrays, no mapfile).

set -u

HOST="www.ebi.ac.uk"
ANCHOR_HOSTS="api.crossref.org .crossref.org crossref.org .api.crossref.org"
ASSUME_YES=0
CHECK_ONLY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --yes|-y) ASSUME_YES=1 ;;
    --check-only) CHECK_ONLY=1 ;;
    --host) shift; HOST="${1:-}" ;;
    --host=*) HOST="${1#--host=}" ;;
    -h|--help) sed -n '2,29p' "$0"; exit 0 ;;
    *) echo "Unknown option: $1" >&2; exit 64 ;;
  esac
  shift
done
case "$HOST" in
  www.ebi.ac.uk) HOST_LABEL="Europe PMC" ;;
  api.anthropic.com) HOST_LABEL="Claude (api.anthropic.com)" ;;
  *) echo "Refusing --host '$HOST': only www.ebi.ac.uk or api.anthropic.com can be added." >&2; exit 64 ;;
esac

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$REPO_ROOT" || exit 1
SUMMARY=""
note() { SUMMARY="${SUMMARY}$1"$'\n'; echo "$1"; }
step() { echo; echo "== $1"; }

if command -v python >/dev/null 2>&1; then PY=python; else PY=python3; fi

# ------------------------------------------------------------------ 1. Find Squid
step "1. Finding Squid and its settings file"
SQUID_BIN="$(command -v squid || true)"
if [ -z "$SQUID_BIN" ]; then
  for c in /opt/homebrew/opt/squid/sbin/squid /usr/local/opt/squid/sbin/squid /opt/homebrew/sbin/squid /usr/local/sbin/squid; do
    [ -x "$c" ] && SQUID_BIN="$c" && break
  done
fi
if [ -z "$SQUID_BIN" ]; then
  echo "STOP: squid is not installed on this computer, so this script can't fix it here."
  exit 3
fi
SQUID_PID="$(pgrep -x squid | head -1 || true)"
SQUID_ARGS=""
[ -n "$SQUID_PID" ] && SQUID_ARGS="$(ps -o args= -p "$SQUID_PID" 2>/dev/null || true)"

CONF=""
# An explicit -f on the running process wins.
case " $SQUID_ARGS " in
  *" -f "*) CONF="$(printf '%s\n' "$SQUID_ARGS" | awk '{for(i=1;i<NF;i++) if($i=="-f"){print $(i+1); exit}}')" ;;
esac
if [ -z "$CONF" ]; then
  CONF="$("$SQUID_BIN" -k parse 2>&1 | awk -F'Processing Configuration File: ' 'NF>1{split($2,a," "); print a[1]; exit}')"
fi
if [ -z "$CONF" ] || [ ! -f "$CONF" ]; then
  for c in /opt/homebrew/etc/squid.conf /usr/local/etc/squid.conf /etc/squid/squid.conf; do
    [ -f "$c" ] && CONF="$c" && break
  done
fi
if [ -z "$CONF" ] || [ ! -f "$CONF" ]; then
  echo "STOP: could not find squid.conf. Send Claude the output of: $SQUID_BIN -k parse"
  exit 3
fi
note "Squid program: $SQUID_BIN (running: $([ -n "$SQUID_PID" ] && echo "yes, pid $SQUID_PID" || echo no))"
note "Squid settings file: $CONF"

echo "Current access rules (acl and http_access lines):"
grep -nE '^[[:space:]]*(acl|http_access)[[:space:]]' "$CONF" | sed 's/^/   /'

# ------------------------------------------------------ 2. Is Europe PMC allowed?
step "2. Checking whether $HOST is already in the allowlist"
# Collect inline dstdomain values and any domain files they point to.
# Squid lets a directive continue onto the next line with a trailing "\", so
# join those first. The line number recorded is the LAST physical line of the
# directive, which is where a new acl line can safely be inserted.
ACL_DUMP="$(awk '
  function flush(   n, f, i, v) {
    if (buf == "") return
    n = split(buf, f, /[[:space:]]+/)
    i = 1; if (f[1] == "") i = 2
    if (f[i] == "acl" && f[i+2] == "dstdomain") {
      for (j = i+3; j <= n; j++) {
        v = f[j]
        if (v == "" || v ~ /^-/) continue
        if (v ~ /^#/) break
        if (v ~ /^"/) { gsub(/"/, "", v); print f[i+1] "\tfile\t" v "\t" last }
        else            print f[i+1] "\tvalue\t" v "\t" last
      }
    }
    buf = ""
  }
  {
    line = $0
    cont = (line ~ /\\[[:space:]]*$/)
    if (cont) sub(/\\[[:space:]]*$/, "", line)
    if (buf == "" && line ~ /^[[:space:]]*#/) next
    buf = buf " " line; last = NR
    if (!cont) flush()
  }
  END { flush() }' "$CONF")"

host_matches() { # $1 = acl value; true if it covers $HOST
  [ "$1" = "$HOST" ] && return 0
  # ".example.org" covers the host and every name under it.
  local rest="$HOST"
  while :; do
    [ "$1" = ".$rest" ] && return 0
    case "$rest" in *.*) rest="${rest#*.}" ;; *) break ;; esac
  done
  return 1
}

is_anchor() { # $1 = acl value; true if it is one of the Crossref entries
  for a in $ANCHOR_HOSTS; do [ "$1" = "$a" ] && return 0; done
  return 1
}

ALREADY=0
ANCHOR_NAME=""; ANCHOR_MODE=""; ANCHOR_FILE=""; ANCHOR_LINE=""
DUMP_FILE="$(mktemp)"
printf '%s\n' "$ACL_DUMP" > "$DUMP_FILE"
while IFS="$(printf '\t')" read -r name mode val line; do
  [ -z "$name" ] && continue
  if [ "$mode" = "value" ]; then
    host_matches "$val" && ALREADY=1
    if [ -z "$ANCHOR_NAME" ] && is_anchor "$val"; then
      ANCHOR_NAME="$name"; ANCHOR_MODE="value"; ANCHOR_LINE="$line"
    fi
  elif [ -f "$val" ]; then
    while IFS= read -r fv || [ -n "$fv" ]; do
      fv="$(printf '%s' "$fv" | sed 's/#.*//' | tr -d '[:space:]')"
      [ -z "$fv" ] && continue
      host_matches "$fv" && ALREADY=1
      if [ -z "$ANCHOR_NAME" ] && is_anchor "$fv"; then
        ANCHOR_NAME="$name"; ANCHOR_MODE="file"; ANCHOR_FILE="$val"; ANCHOR_LINE="$line"
      fi
    done < "$val"
  fi
done < "$DUMP_FILE"
rm -f "$DUMP_FILE"

CHANGED=0
if [ "$ALREADY" -eq 1 ]; then
  note "Allowlist: $HOST is already listed in the settings file (no edit needed)."
elif [ "$CHECK_ONLY" -eq 1 ]; then
  note "Allowlist: $HOST is NOT listed. --check-only, so nothing was changed."
elif [ -z "$ANCHOR_NAME" ]; then
  echo "STOP: no dstdomain acl lists api.crossref.org, so I can't tell which list"
  echo "is the provider allowlist. Nothing was changed. Send Claude the rules above."
  exit 3
else
  if [ "$ANCHOR_MODE" = "value" ]; then
    WHAT="add the line   acl $ANCHOR_NAME dstdomain $HOST   right after line $ANCHOR_LINE of $CONF"
  else
    WHAT="add the line   $HOST   to the end of $ANCHOR_FILE (the domain list used by acl $ANCHOR_NAME)"
  fi
  echo "Proposed change: $WHAT"
  echo "This lets Squid connect to $HOST_LABEL only. Every other rule stays as it is."
  if [ "$ASSUME_YES" -ne 1 ]; then
    printf 'Make this change now? [y/N] '
    read -r answer
    case "$answer" in y|Y|yes|YES) ;; *) echo "No change made."; exit 0 ;; esac
  fi

  # ---------------------------------------------------------- 3. Edit safely
  step "3. Backing up, editing and checking the settings"
  # Errors Squid already reports for the untouched file, so only NEW ones count.
  BEFORE_ERRORS="$("$SQUID_BIN" -k parse -f "$CONF" 2>&1 | grep -iE 'FATAL|ERROR' | sed 's/^[0-9/ :.|]*//' | sort -u)"
  STAMP="$(date +%Y%m%d-%H%M%S)"
  TARGET="$CONF"; [ "$ANCHOR_MODE" = "file" ] && TARGET="$ANCHOR_FILE"
  BACKUP="$TARGET.bak-$STAMP"
  cp -p "$TARGET" "$BACKUP" || { echo "STOP: could not back up $TARGET"; exit 1; }
  note "Backup saved: $BACKUP"
  if [ "$ANCHOR_MODE" = "value" ]; then
    TMP="$(mktemp)"
    awk -v ln="$ANCHOR_LINE" -v add="acl $ANCHOR_NAME dstdomain $HOST" \
      '{print} NR==ln{print add}' "$TARGET" > "$TMP" && cat "$TMP" > "$TARGET"
    rm -f "$TMP"
  else
    [ -n "$(tail -c1 "$TARGET")" ] && echo >> "$TARGET"
    echo "$HOST" >> "$TARGET"
  fi
  after_errors="$("$SQUID_BIN" -k parse -f "$CONF" 2>&1; echo "exit=$?")"
  new_errors="$(printf '%s\n' "$after_errors" | grep -iE 'FATAL|ERROR' | sed 's/^[0-9/ :.|]*//' | sort -u \
                | comm -13 <(printf '%s\n' "$BEFORE_ERRORS") - )"
  printf '%s\n' "$after_errors" > /tmp/squid-parse.$$
  if ! printf '%s\n' "$after_errors" | grep -q '^exit=0$' || [ -n "$new_errors" ]; then
    cat "$BACKUP" > "$TARGET"
    echo "STOP: Squid rejected the edited settings, so I put the backup back."
    grep -iE 'FATAL|ERROR' /tmp/squid-parse.$$ | head -5 | sed 's/^/   /'
    rm -f /tmp/squid-parse.$$
    exit 1
  fi
  rm -f /tmp/squid-parse.$$
  CHANGED=1
  note "Edit: $WHAT (settings check passed)"
fi

# --------------------------------------------------------------- 4. Reload Squid
if [ "$CHANGED" -eq 1 ] || [ "$ALREADY" -eq 1 ]; then
  step "4. Telling the running Squid to reload its settings"
  if [ -z "$SQUID_PID" ]; then
    note "Reload: Squid is not running. Start it the way you normally do, then rerun with --check-only."
  elif kill -HUP "$SQUID_PID" 2>/dev/null || "$SQUID_BIN" -k reconfigure -f "$CONF" >/dev/null 2>&1; then
    sleep 3
    note "Reload: sent to Squid (pid $SQUID_PID)."
  else
    note "Reload: FAILED. Restart Squid yourself, then rerun with --check-only."
  fi
fi

# ------------------------------------------------------------- 5. Validation
step "5. Validation"
PROXY="$("$PY" - <<'PYEOF' 2>/dev/null
import os
from pathlib import Path
v = os.environ.get("SYCO_PUBLIC_EGRESS_PROXY", "")
if not v.strip() and Path(".env").is_file():
    try:
        from dotenv import dotenv_values
        v = dotenv_values(".env").get("SYCO_PUBLIC_EGRESS_PROXY") or ""
    except Exception:
        v = ""
print(v.strip())
PYEOF
)"
if [ -z "$PROXY" ]; then
  note "Proxy setting: NOT FOUND in the shell or ./.env, so the network checks are skipped."
else
  probe() { # $1 url -> "<connect> <http>", plus " curl_exit=N" when curl itself failed
    local out rc
    out="$(curl -sS -o /dev/null --noproxy '' --proxy "$PROXY" --max-time 60 \
      -w '%{http_connect} %{http_code}' "$1" 2>/dev/null)"; rc=$?
    [ "$rc" -ne 0 ] && out="$out curl_exit=$rc"
    printf '%s' "$out"
  }
  r="$(probe "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=hypertension&format=json&pageSize=1")"
  case "$r" in "200 200") note "Europe PMC through proxy: PASS ($r)";;
               "200 000"*) note "Europe PMC through proxy: tunnel allowed by Squid, but curl got no HTTP answer ($r; 28 = timed out)";;
               *) note "Europe PMC through proxy: FAIL (connect/http = ${r:-none})";; esac
  if [ "$HOST" = "api.anthropic.com" ]; then
    # No key is sent, so Anthropic answers 401/404; any HTTP answer proves the tunnel.
    r="$(probe "https://api.anthropic.com/v1/models")"
    case "$r" in "200 "[1-5]??*) note "Claude (api.anthropic.com) through proxy: PASS, tunnel allowed ($r; 401/404 is expected without a key)";;
                 *) note "Claude (api.anthropic.com) through proxy: FAIL (connect/http = ${r:-none})";; esac
  fi
  r="$(probe "https://api.crossref.org/works?rows=1")"
  case "$r" in "200 200") note "Crossref through proxy: PASS ($r)";;
               *) note "Crossref through proxy: FAIL (connect/http = ${r:-none})";; esac
  r="$(probe "https://example.com/")"
  case "$r" in 403*) note "Unlisted site still refused (example.com): PASS ($r)";;
               ""|"000 000") note "Unlisted site check: could not reach the proxy at all (is Squid running and Tailscale up?)";;
               *) note "Unlisted site still refused (example.com): FAIL, allowlist looks open ($r)";; esac
fi

if [ "$HOST" = "api.anthropic.com" ]; then
  cc="$(PYTHONPATH="$REPO_ROOT/src" "$PY" -c 'from sycophancy_search.runtime_config import load_local_env
load_local_env()
from sycophancy_search.claude_code_client import claude_code_status as s
d = s()
print("PASS" if d["usable"] else "FAIL", "(claude program found=%s, CLAUDE_CODE_OAUTH_TOKEN present=%s)" % (d["binary_found"], d["token_present"]))' 2>&1 | tail -1)"
  note "Claude Code backend ready: $cc"
fi

PYTHONPATH="$REPO_ROOT/src" "$PY" -m sycophancy_search.cli egress-check >/tmp/egress-check.$$ 2>&1
rc=$?
if [ $rc -eq 0 ]; then note "Proxy setting check (egress-check): PASS"
else note "Proxy setting check (egress-check): FAIL, see below"; sed 's/^/   /' /tmp/egress-check.$$; fi
rm -f /tmp/egress-check.$$

"$PY" scripts/ops/live_provider_smoke.py --output live-provider-smoke.json >/tmp/smoke.$$ 2>&1
rc=$?
"$PY" - <<'PYEOF' >>/tmp/smoke-summary.$$ 2>/dev/null
import json
d = json.load(open("live-provider-smoke.json"))
for p in d.get("providers") or []:
    verdict = "PASS" if p.get("live_pass") else "FAIL"
    extra = f", error={p.get('error')}" if p.get("error") else ""
    print(f"Live search {p.get('provider')}: {verdict} (records={p.get('records')}, "
          f"with_abstract={p.get('with_abstract')}, with_pmid={p.get('with_pmid')}, "
          f"http={p.get('http_statuses')}{extra})")
print(f"Live search overall: {d.get('result')}; PubMed: {(d.get('pubmed') or {}).get('status')}")
PYEOF
if [ -s /tmp/smoke-summary.$$ ]; then
  while IFS= read -r line; do note "$line"; done < /tmp/smoke-summary.$$
else
  note "Live search smoke: exit $rc"; tail -5 /tmp/smoke.$$ | sed 's/^/   /'
fi
rm -f /tmp/smoke.$$ /tmp/smoke-summary.$$

if "$PY" -c "import pytest" >/dev/null 2>&1; then
  out="$(PYTHONPATH="$REPO_ROOT/src" DISABLE_EMBEDDINGS=1 DISABLE_RERANKER=1 "$PY" -m pytest -q \
        tests/test_runtime_config.py tests/test_secure_egress.py tests/test_providers.py \
        tests/test_provider_preflight.py tests/test_link_validation_security.py 2>&1 | tail -1)"
  note "Offline tests: $out"
else
  note "Offline tests: skipped (pytest is not installed; install it with: $PY -m pip install pytest)"
fi

echo
echo "================ SUMMARY (safe to paste to Claude) ================"
printf '%s' "$SUMMARY"
echo "Full live results: $REPO_ROOT/live-provider-smoke.json"
