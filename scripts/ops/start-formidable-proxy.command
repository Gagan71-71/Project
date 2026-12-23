#!/bin/bash
# =====================================================================
#  Formidable proxy starter  (macOS)
#  Double-click this file (or run:  bash ~/Project/scripts/ops/start-formidable-proxy.command)
#
#  What it does, in order:
#    1. Finds Homebrew, Tailscale and Squid on this Mac.
#    2-5. Starts Tailscale and Squid, tests the proxy, and saves
#       PUBLIC_EGRESS_PROXY in the project's .env file.
#    6. Keeps the Mac awake and installs the Python packages if missing.
#    7. Opens the research app in your browser (log: outputs/app.log).
#    8. Runs formidable.sh --run: updates the code, adds any missing research
#       hosts to Squid's allowlist (with a backup), checks the proxy, and runs
#       the review. The first time, it asks you to approve a Claude token, which
#       is saved only in .env. The review uses your Claude usage limit.
#    9. Re-checks Tailscale + Squid every 60 seconds.
#  Close this window (or press Ctrl+C) to stop the app and let the Mac sleep.
#
#  To start only the proxy:  add --proxy-only
#  No token or key is ever written in this file.
# =====================================================================

PORT=3128
EXPECTED_IP="100.115.174.34"     # this Mac's Tailscale address in CI settings
CHECK_EVERY=60                   # seconds between health checks

green() { printf '\033[32m%s\033[0m\n' "$*"; }
red()   { printf '\033[31m%s\033[0m\n' "$*"; }
amber() { printf '\033[33m%s\033[0m\n' "$*"; }
step()  { printf '\n\033[1m== %s ==\033[0m\n' "$*"; }
stamp() { date '+%H:%M:%S'; }

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# A copy kept outside the project folder uses ~/Project.
[ -f "$REPO_ROOT/formidable.sh" ] || REPO_ROOT="$HOME/Project"
PROXY_ONLY=0
[ "${1:-}" = "--proxy-only" ] && PROXY_ONLY=1

# ---------- 1. Find the tools --------------------------------------------
step "1. Finding Homebrew, Tailscale and Squid"

BREW=""
for b in /opt/homebrew/bin/brew /usr/local/bin/brew "$(command -v brew 2>/dev/null)"; do
  [ -n "$b" ] && [ -x "$b" ] && { BREW="$b"; break; }
done
if [ -z "$BREW" ]; then
  red "Homebrew not found. Squid is installed through Homebrew, so I can't start it."
  read -r -p "Press Enter to close." _; exit 1
fi
BREW_PREFIX="$("$BREW" --prefix)"
export PATH="$BREW_PREFIX/bin:$BREW_PREFIX/sbin:$PATH"
green "Homebrew: $BREW"

TS=""
for t in /Applications/Tailscale.app/Contents/MacOS/Tailscale \
         "$BREW_PREFIX/bin/tailscale" /usr/local/bin/tailscale "$(command -v tailscale 2>/dev/null)"; do
  [ -n "$t" ] && [ -x "$t" ] && { TS="$t"; break; }
done
if [ -z "$TS" ]; then
  red "Tailscale not found. Install the Tailscale app from tailscale.com/download/mac."
  read -r -p "Press Enter to close." _; exit 1
fi
green "Tailscale: $TS"

SQUID_BIN="$BREW_PREFIX/sbin/squid"
SQUID_CONF="$BREW_PREFIX/etc/squid.conf"
SQUID_LOG="$BREW_PREFIX/var/logs/cache.log"
if [ ! -x "$SQUID_BIN" ]; then
  red "Squid not found. Install it with:  brew install squid"
  read -r -p "Press Enter to close." _; exit 1
fi
green "Squid: $SQUID_BIN"

if ! pmset -g ps 2>/dev/null | grep -q "AC Power"; then
  amber "This Mac is on battery. Plug it in: long benchmark runs need it awake for hours."
fi

# ---------- helpers ------------------------------------------------------
ts_ip() { "$TS" ip -4 2>/dev/null | head -1; }

squid_listen_addr() {
  # Prints the address Squid is listening on for $PORT, or nothing.
  lsof -nP -iTCP:"$PORT" -sTCP:LISTEN 2>/dev/null | awk 'NR>1 {print $9; exit}'
}

start_tailscale() {
  if [ -d /Applications/Tailscale.app ]; then
    open -g -a Tailscale        # opens the app quietly; it reconnects by itself
  fi
  for _ in $(seq 1 30); do       # wait up to 60 seconds
    [ -n "$(ts_ip)" ] && return 0
    sleep 2
  done
  # Still nothing: try a plain "up" (no flags, so it can't change your settings).
  "$TS" up >/dev/null 2>&1
  for _ in $(seq 1 15); do
    [ -n "$(ts_ip)" ] && return 0
    sleep 2
  done
  return 1
}

start_squid() {
  pgrep -x squid >/dev/null || rm -f "$BREW_PREFIX/var/run/squid.pid"
  "$BREW" services restart squid >/dev/null 2>&1 || "$BREW" services start squid >/dev/null 2>&1
  for _ in $(seq 1 15); do       # wait up to 30 seconds
    [ -n "$(squid_listen_addr)" ] && return 0
    sleep 2
  done
  "$SQUID_BIN" -f "$SQUID_CONF" >/dev/null 2>&1
  for _ in $(seq 1 10); do [ -n "$(squid_listen_addr)" ] && return 0; sleep 2; done
  return 1
}

# ---------- 2. Tailscale -------------------------------------------------
step "2. Starting Tailscale"
if [ -n "$(ts_ip)" ]; then
  green "Already connected."
elif start_tailscale; then
  green "Connected."
else
  red "Tailscale did not connect."
  echo "Click the Tailscale icon in the menu bar (top-right of the screen) and choose 'Connect'."
  echo "If it asks you to log in, log in with the same account as before. Then run this file again."
  read -r -p "Press Enter to close." _; exit 1
fi
TSIP="$(ts_ip)"
echo "This Mac's Tailscale address: $TSIP"
if [ "$TSIP" != "$EXPECTED_IP" ]; then
  amber "Expected $EXPECTED_IP. The address changed, so GitHub's proxy setting (PUBLIC_EGRESS_PROXY)"
  amber "and Squid's http_port line must be updated to $TSIP. Tell Claude this new address."
fi

# ---------- 3. Squid settings check --------------------------------------
step "3. Checking Squid's settings file"
if "$SQUID_BIN" -k parse -f "$SQUID_CONF" >/tmp/squid-parse.txt 2>&1; then
  green "Settings file is valid."
else
  red "Squid's settings file has an error:"
  grep -iE "error|fatal" /tmp/squid-parse.txt | tail -5
  read -r -p "Press Enter to close." _; exit 1
fi
CONF_PORT_LINE="$(grep -E '^[[:space:]]*http_port' "$SQUID_CONF" | head -1)"
echo "Squid is set to listen on: ${CONF_PORT_LINE:-<no http_port line found>}"
case "$CONF_PORT_LINE" in
  *"$TSIP"*) green "That matches the Tailscale address." ;;
  *"0.0.0.0"*|*" $PORT"|*" $PORT "*)
     amber "Squid listens on ALL addresses, not only Tailscale. Safer: 'http_port $TSIP:$PORT'." ;;
  *) amber "Squid's address does not match the Tailscale address $TSIP. Squid may fail to start." ;;
esac

# ---------- 4. Squid -----------------------------------------------------
step "4. Starting Squid"
if [ -n "$(squid_listen_addr)" ]; then
  green "Squid is already listening on $(squid_listen_addr)"
elif start_squid; then
  green "Squid is listening on $(squid_listen_addr)"
else
  red "Squid did not start. Last lines of its log:"
  tail -8 "$SQUID_LOG" 2>/dev/null || echo "(no log at $SQUID_LOG)"
  read -r -p "Press Enter to close." _; exit 1
fi

# ---------- 5. Test through the proxy ------------------------------------
step "5. Testing a request through Squid"
ALLOW_CODE=$(curl -s -o /dev/null -m 20 -w '%{http_code}' -x "http://$TSIP:$PORT" \
             "https://api.openalex.org/works?per-page=1")
DENY_CODE=$(curl -s -o /dev/null -m 20 -w '%{http_code}' -x "http://$TSIP:$PORT" \
             "https://example.com/")
echo "Allowed site (OpenAlex): HTTP $ALLOW_CODE   (200 = good)"
echo "Blocked site (example.com): HTTP $DENY_CODE   (403 or 000 = correctly blocked)"
echo "USPTO Open Data Portal (api.uspto.gov): proxy answer $(curl -s -o /dev/null -m 20 -w "%{http_connect}" -x "http://$TSIP:$PORT" https://api.uspto.gov/)   (200 = allowed)"
if [ "$ALLOW_CODE" = "200" ]; then
  green "The proxy works."
elif [ "$ALLOW_CODE" = "403" ]; then
  amber "Squid refused this Mac's own test. That's fine if your Squid rules only allow"
  amber "the GitHub runners in. GitHub's own check is the real test."
else
  amber "Unexpected result. Check this Mac's internet connection."
fi

# ---------- Save the proxy setting for local runs ------------------------
step "Saving PUBLIC_EGRESS_PROXY for local runs"
ENV_FILE="$REPO_ROOT/.env"
if [ -f "$REPO_ROOT/.env.example" ]; then
  [ -f "$ENV_FILE" ] || (umask 077; : > "$ENV_FILE")
  TMP="$(mktemp)"
  grep -vE '^[[:space:]]*(export[[:space:]]+)?(SYCO_)?PUBLIC_EGRESS_PROXY=' "$ENV_FILE" > "$TMP"
  if [ $? -le 1 ]; then
    echo "PUBLIC_EGRESS_PROXY=http://$TSIP:$PORT" >> "$TMP"
    cat "$TMP" > "$ENV_FILE" && green "Saved in $ENV_FILE"
  else
    red "Could not read $ENV_FILE, so it was left unchanged."
  fi
  rm -f "$TMP"
else
  amber "Project folder not found at $REPO_ROOT, so nothing was saved."
fi

# ---------- 6. Stay awake, set up Python ---------------------------------
step "6. Keeping the Mac awake and checking Python packages"
caffeinate -dimsu -w $$ &        # stays awake exactly as long as this window runs
APP_PID=""; WATCH_PID=""
cleanup() {
  [ -n "$WATCH_PID" ] && kill "$WATCH_PID" 2>/dev/null
  if [ -n "$APP_PID" ]; then pkill -P "$APP_PID" 2>/dev/null; kill "$APP_PID" 2>/dev/null; fi
}
trap cleanup EXIT
trap 'echo; green "Stopped. The Mac can sleep again."; exit 0' INT TERM HUP

watch_services() {               # $1 = "quiet" to report only problems
  while true; do
    sleep "$CHECK_EVERY"
    NOWIP="$(ts_ip)"
    if [ -z "$NOWIP" ]; then
      red "[$(stamp)] Tailscale disconnected; reconnecting..."
      start_tailscale && green "[$(stamp)] Tailscale back: $(ts_ip)" || red "[$(stamp)] Still disconnected: click Connect in the menu bar."
      continue
    fi
    if [ -z "$(squid_listen_addr)" ]; then
      red "[$(stamp)] Squid stopped; restarting..."
      start_squid && green "[$(stamp)] Squid back on $(squid_listen_addr)" || red "[$(stamp)] Squid failed: see $SQUID_LOG"
      continue
    fi
    [ "${1:-}" = "quiet" ] || echo "[$(stamp)] OK  Tailscale $NOWIP  |  Squid $(squid_listen_addr)"
  done
}

if [ "$PROXY_ONLY" -eq 0 ] && [ -f "$REPO_ROOT/formidable.sh" ]; then
  cd "$REPO_ROOT" || exit 1
  [ -d .venv ] || python3 -m venv .venv
  . .venv/bin/activate
  if ! python -c "import streamlit, requests, pandas, dotenv, sycophancy_search" >/dev/null 2>&1; then
    echo "Installing Python packages (the first time takes a few minutes)..."
    python -m pip install -q -e ".[app]" -r requirements.txt ||
      amber "Package install failed; the app or review may not start. See the messages above."
  fi
  mkdir -p outputs
  watch_services quiet </dev/null &
  WATCH_PID=$!

  step "7. Opening the research app"
  bash ./RUN_RESEARCH_WORKSPACE.command </dev/null >outputs/app.log 2>&1 &
  APP_PID=$!
  echo "Starting in the background. If no browser tab opens, see outputs/app.log."

  step "8. Running the review"
  bash ./formidable.sh --run || amber "The review stopped early; the messages above say why."

  kill "$WATCH_PID" 2>/dev/null; WATCH_PID=""
fi

step "9. Watching the proxy"
echo "Leave this window open while you work. Close it or press Ctrl+C to stop."
watch_services
