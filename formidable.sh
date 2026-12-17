#!/usr/bin/env bash
# One file for the stroke causal evidence review on your Mac.
#
# Run it with:   bash ~/Project/formidable.sh
# or double-click "Formidable.command" in Finder.
#
# With no options it shows a short menu. Options skip the menu:
#   --run            update, check, then run the review (picks up where it paused)
#   --check          update and check everything, but don't run the review
#   --new-token      make a new Claude token, then stop
#   --from-clipboard save a Claude token you already copied, then stop
#   --no-update      skip "git pull" (use the code you already have)
#   --no-squid-sync  skip step 2 (leave Squid's research allowlist as it is)
#
# What each step does and why:
#   1. Update: "git pull --ff-only" gets the latest fixes without touching your
#      own changes. If it can't, it says so and carries on with what you have.
#   2. Squid allowlist (macOS only): scripts/ops/configure_research_egress.sh
#      --apply --start adds any research host from config/egress/research_providers_domains.txt
#      that your Squid does not allow yet, inside its own marked block, after a backup
#      and a "squid -k parse" check; it puts the backup back if the check fails, then
#      reloads (or starts) Squid and tests each host through the proxy. Nothing else
#      in squid.conf changes. If this step cannot finish, the launcher says why and
#      carries on with Squid as it was.
#   3. Proxy check: the app only talks to the internet through your Squid proxy.
#      If the proxy setting is missing or wrong, everything stops here (on purpose).
#   4. Search check: one live search on Crossref and Europe PMC, through Squid.
#   5. Claude check / review: runs scripts/ops/run_causal_with_claude.sh.
#
# Nothing here ever prints your Claude token or the proxy address.
# Written for macOS's default bash 3.2.

set -u
REPO_ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$REPO_ROOT" || exit 1
if command -v python >/dev/null 2>&1; then PY=python; else PY=python3; fi
mkdir -p outputs

MODE=""
UPDATE=1
SQUID_SYNC=1
for arg in "$@"; do
  case "$arg" in
    --run) MODE=run ;;
    --check) MODE=check ;;
    --new-token) MODE=new-token ;;
    --from-clipboard) MODE=from-clipboard ;;
    --no-update) UPDATE=0 ;;
    --no-squid-sync) SQUID_SYNC=0 ;;
    -h|--help) sed -n '2,31p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg (try --help)"; exit 64 ;;
  esac
done

if [ -z "$MODE" ]; then
  echo "What would you like to do?"
  echo "  1) Run the review (picks up where it paused)  [default]"
  echo "  2) Check everything, but don't run the review"
  echo "  3) Make a new Claude token"
  echo "  4) Save a Claude token I already copied"
  echo "  5) Quit"
  printf 'Type a number and press Enter: '
  read -r choice
  case "${choice:-1}" in
    1) MODE=run ;;
    2) MODE=check ;;
    3) MODE=new-token ;;
    4) MODE=from-clipboard ;;
    *) echo "Nothing done."; exit 0 ;;
  esac
fi

case "$MODE" in
  new-token) exec bash scripts/ops/run_causal_with_claude.sh --new-token --check ;;
  from-clipboard) exec bash scripts/ops/run_causal_with_claude.sh --from-clipboard --check ;;
esac

echo
echo "== Step 1 of 5: Getting the latest code"
if [ "$UPDATE" -eq 1 ]; then
  if git pull --ff-only --quiet; then
    echo "Up to date on branch $(git rev-parse --abbrev-ref HEAD) ($(git rev-parse --short HEAD))."
  else
    echo "Couldn't update automatically (you may have local changes). Carrying on with the code you have."
  fi
else
  echo "Skipped (--no-update)."
fi

echo
echo "== Step 2 of 5: Bringing Squid's research allowlist up to date"
if [ "$SQUID_SYNC" -eq 0 ]; then
  echo "Skipped (--no-squid-sync)."
elif [ "$(uname -s)" != "Darwin" ]; then
  echo "Skipped: this step only runs on the Mac that hosts Squid."
else
  bash scripts/ops/configure_research_egress.sh --apply --start >outputs/research-egress.log 2>&1
  sync_rc=$?
  grep -E '^(Research ACL|Manifest hosts|Missing|Backup|Validated|Reloaded|Started|STOP|FAIL|  REFUSED|  NO ANSWER|  unreachable|  Note|RESULT)' \
    outputs/research-egress.log | sed 's/^/  /'
  case "$sync_rc" in
    0) echo "PASS: Squid allows every research host in the manifest." ;;
    3) echo "Note: the allowlist was not changed (see the STOP line above). Carrying on with Squid as it was." ;;
    *) echo "Note: the allowlist step needs attention (details in outputs/research-egress.log). Carrying on." ;;
  esac
fi

echo
echo "== Step 3 of 5: Checking the Squid proxy setting"
if PYTHONPATH="$REPO_ROOT/src" "$PY" -m sycophancy_search.cli egress-check >outputs/egress-check.json 2>&1; then
  echo "PASS: the proxy setting is present and valid (address not shown)."
else
  echo "STOP: the proxy setting is missing or not valid, so nothing will go online."
  "$PY" - <<'PYEOF'
import json
try:
    status = json.load(open("outputs/egress-check.json", encoding="utf-8"))
    for hint in status.get("hints", []):
        print("  Hint:", hint)
except Exception:
    print("  Details are in outputs/egress-check.json")
PYEOF
  exit 2
fi

echo
echo "== Step 4 of 5: One live search through Squid"
PYTHONPATH="$REPO_ROOT/src" "$PY" scripts/ops/live_provider_smoke.py \
  --output outputs/live-provider-smoke.json >outputs/live-provider-smoke.log 2>&1
smoke_rc=$?
"$PY" - <<'PYEOF'
import json
try:
    report = json.load(open("outputs/live-provider-smoke.json", encoding="utf-8"))
except Exception:
    print("Couldn't read the search result; details are in outputs/live-provider-smoke.log")
    raise SystemExit
for p in report.get("providers", []):
    ok = "PASS" if p.get("live_pass") else "FAIL"
    print(f"  {p.get('provider')}: {ok}, {p.get('records', 0)} papers, HTTP {p.get('http_statuses')}")
print("  PubMed:", report.get("pubmed", {}).get("status"))
PYEOF
if [ "$smoke_rc" -eq 2 ]; then
  echo "STOP: the search was blocked because the proxy isn't usable."
  exit 2
elif [ "$smoke_rc" -ne 0 ]; then
  echo "Note: not every search source answered. Europe PMC sometimes has short outages;"
  echo "the review still runs with what it gets."
fi

echo
if [ "$MODE" = "check" ]; then
  echo "== Step 5 of 5: Checking Claude (one tiny call)"
  bash scripts/ops/run_causal_with_claude.sh --check
  rc=$?
  echo
  echo "Done. 'TOKEN OK, usage limit reached' means the setup is fine and the"
  echo "review will run once your limit resets."
  exit $rc
fi

echo "== Step 5 of 5: Running the review"
bash scripts/ops/run_causal_with_claude.sh
rc=$?
echo
echo "Done. Paste the CAUSAL EVIDENCE SUMMARY above into the chat. It never contains your token."
echo "If it says PAUSED, run this file again after your limit resets; it picks up where it stopped."
exit $rc
