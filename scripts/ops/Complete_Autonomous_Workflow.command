#!/bin/bash
# Project — one-shot Mac setup, validation, smoke tests, then commit + draft PR.
# No merge, deployment, firewall/DNS/route/proxy changes, or automatic repair enablement.
set -Eeuo pipefail
umask 077

REPO="Gagan71-71/Project"
BRANCH="hotfix/autonomous-orchestrator-2026-12-14"
GATEWAY_HOST="gagans-macbook-air.tailf92c24.ts.net"
GATEWAY_BASE="https://${GATEWAY_HOST}"
TRUSTED_SUBJECT="repo:Gagan71-71@353003840/Project@1475972552:ref:refs/heads/main"
# Reuse the exact gateway identity installed by Install_Mac_Ollama_Gateway.command.
LABEL="com.project.autonomy.ollama-gateway"
SUPPORT_DIR="$HOME/Library/Application Support/ProjectAutonomy"
LAUNCH_AGENT="$HOME/Library/LaunchAgents/${LABEL}.plist"
WORKDIR="$HOME/Project-autonomous-setup"
SCRIPT_SOURCE="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/project-autonomy.XXXXXX")"
CLAUDE_TOKEN=""

cleanup() {
  unset CLAUDE_TOKEN 2>/dev/null || true
  rm -rf "$TMP_DIR"
}
trap cleanup EXIT
fail() { echo; echo "STOPPED SAFELY: $*"; echo "No commit, merge or deployment was performed unless the final commit step had already completed."; exit 1; }
pass() { printf 'PASS  %s\n' "$*"; }
need() { command -v "$1" >/dev/null 2>&1 || fail "Required command is missing: $1"; }

printf '\nPROJECT — COMPLETE AUTONOMOUS WORKFLOW SETUP\n'
printf 'This runner validates first. It commits to the hotfix branch and opens a draft PR only after every local smoke gate passes.\n\n'

[[ "$(uname -s)" == "Darwin" ]] || fail "Run this file on the Mac that hosts Ollama and Tailscale."
PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
export PATH
for cmd in git python3 curl openssl tailscale launchctl plutil ruby; do need "$cmd"; done
need lsof

# Bootstrap GitHub CLI without Homebrew or sudo when it is absent. The release
# asset must have a SHA-256 digest published by GitHub and is verified before use.
if ! command -v gh >/dev/null 2>&1; then
  printf 'GitHub CLI (gh) is missing. Downloading the official release asset with macOS TLS trust...\n'
  mkdir -p "$HOME/.local/bin"
  # Use Apple's system curl/TLS trust rather than Python's possibly-unconfigured
  # OpenSSL CA bundle. TLS verification remains fully enabled; no -k/--insecure.
  curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --tlsv1.2 \
    -H 'Accept: application/vnd.github+json' \
    -H 'User-Agent: Project-autonomy-setup' \
    'https://api.github.com/repos/cli/cli/releases/latest' \
    --output "$TMP_DIR/gh-release.json" || fail "Could not securely retrieve GitHub CLI release metadata. Check the Mac's trusted certificates/network; TLS verification was not bypassed."
  python3 - "$TMP_DIR/gh-release.json" "$TMP_DIR/gh-asset-url.txt" "$TMP_DIR/gh-asset-digest.txt" "$TMP_DIR/gh-asset-name.txt" "$(uname -m)" <<'PYMETA'
import json, re, sys
meta_path, url_path, digest_path, name_path, machine = sys.argv[1:]
arch = {"arm64":"arm64", "aarch64":"arm64", "x86_64":"amd64"}.get(machine)
if not arch:
    raise SystemExit("Unsupported Mac CPU architecture: " + machine)
release = json.load(open(meta_path, encoding="utf-8"))
version = str(release.get("tag_name", "")).removeprefix("v")
if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
    raise SystemExit("GitHub CLI release tag was not in the expected form")
name = f"gh_{version}_macOS_{arch}.zip"
asset = next((a for a in release.get("assets", []) if a.get("name") == name), None)
if not asset:
    raise SystemExit("Official GitHub CLI asset not found: " + name)
url = asset.get("browser_download_url", "")
digest = asset.get("digest", "")
if not url.startswith("https://github.com/cli/cli/releases/download/"):
    raise SystemExit("Release asset URL is outside the official GitHub CLI release path")
if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
    raise SystemExit("GitHub did not publish a SHA-256 asset digest; refusing an unverified download")
open(url_path, "w", encoding="utf-8").write(url)
open(digest_path, "w", encoding="ascii").write(digest)
open(name_path, "w", encoding="ascii").write(name)
PYMETA
  GH_ASSET_URL="$(cat "$TMP_DIR/gh-asset-url.txt")"
  GH_ASSET_DIGEST="$(cat "$TMP_DIR/gh-asset-digest.txt")"
  GH_ASSET_NAME="$(cat "$TMP_DIR/gh-asset-name.txt")"
  curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --tlsv1.2 \
    -H 'User-Agent: Project-autonomy-setup' \
    "$GH_ASSET_URL" --output "$TMP_DIR/$GH_ASSET_NAME" || fail "Could not securely download the official GitHub CLI release asset. TLS verification was not bypassed."
  python3 - "$TMP_DIR/$GH_ASSET_NAME" "$GH_ASSET_DIGEST" "$HOME/.local/bin/gh" <<'PYVERIFY'
import hashlib, os, re, sys, tempfile, zipfile
archive_path, expected, out = sys.argv[1:]
if not re.fullmatch(r"sha256:[0-9a-f]{64}", expected):
    raise SystemExit("Invalid published SHA-256 digest")
h = hashlib.sha256()
with open(archive_path, "rb") as f:
    for chunk in iter(lambda: f.read(1024 * 1024), b""):
        h.update(chunk)
if "sha256:" + h.hexdigest() != expected:
    raise SystemExit("GitHub CLI release asset SHA-256 verification failed")
with zipfile.ZipFile(archive_path) as z:
    members = [n for n in z.namelist() if n.endswith("/bin/gh") or n == "bin/gh"]
    if len(members) != 1:
        raise SystemExit("Expected exactly one gh executable in the verified release archive")
    data = z.read(members[0])
if not (data.startswith(b"\xcf\xfa\xed\xfe") or data.startswith(b"\xfe\xed\xfa\xcf") or data.startswith(b"\xca\xfe\xba\xbe") or data.startswith(b"\xbe\xba\xfe\xca")):
    raise SystemExit("Downloaded gh executable is not a recognized macOS Mach-O binary")
os.makedirs(os.path.dirname(out), exist_ok=True)
fd, tmp = tempfile.mkstemp(prefix=".gh.", dir=os.path.dirname(out))
try:
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.chmod(tmp, 0o700)
    os.replace(tmp, out)
except Exception:
    try: os.unlink(tmp)
    except OSError: pass
    raise
print("Verified GitHub CLI release asset by published SHA-256 digest")
PYVERIFY
  export PATH="$HOME/.local/bin:$PATH"
  command -v gh >/dev/null 2>&1 || fail "GitHub CLI bootstrap did not produce an executable."
fi
pass "GitHub CLI available"

# Start GitHub's browser/device authorization flow rather than asking for a token in chat.
if ! gh auth status >/dev/null 2>&1; then
  echo "GitHub CLI needs authorization. Complete the browser/device login that opens next."
  gh auth login --hostname github.com --git-protocol https --web || fail "GitHub CLI browser authentication did not complete."
fi
gh auth status >/dev/null 2>&1 || fail "GitHub CLI authentication is still unavailable."
pass "GitHub CLI authentication"

# Clone or refresh the exact working branch in a dedicated, predictable folder.
if [[ ! -d "$WORKDIR/.git" ]]; then
  [[ ! -e "$WORKDIR" ]] || fail "$WORKDIR exists but is not a Git repository. Move it aside and rerun."
  gh repo clone "$REPO" "$WORKDIR" >/dev/null || fail "Could not clone $REPO."
fi
git -C "$WORKDIR" fetch origin "$BRANCH" || fail "Could not fetch the approved hotfix branch."
git -C "$WORKDIR" checkout -B "$BRANCH" "origin/$BRANCH" >/dev/null
git -C "$WORKDIR" reset --hard "origin/$BRANCH" >/dev/null
[[ -z "$(git -C "$WORKDIR" status --porcelain)" ]] || fail "Dedicated checkout is not clean."
pass "checked out $BRANCH at $(git -C "$WORKDIR" rev-parse --short HEAD)"

# Validate the exact immutable main subject without ever changing the trust subject.
[[ "$TRUSTED_SUBJECT" == *":ref:refs/heads/main" ]] || fail "Internal main-subject constant is malformed."
pass "Tailscale trust subject pinned to main"

# Confirm the Mac's Ollama service and required local models.
curl --silent --show-error --fail http://127.0.0.1:11434/api/tags -o "$TMP_DIR/ollama-tags.json" || fail "Ollama API is not responding on loopback 127.0.0.1:11434."
python3 - "$TMP_DIR/ollama-tags.json" <<'PY'
import json,sys
items=json.load(open(sys.argv[1],encoding="utf-8")).get("models",[])
names={x.get("name") for x in items if isinstance(x,dict)}
required={"engineering-triage:v4","engineering-rca:v1"}
missing=required-names
if missing: raise SystemExit("Required Ollama models are missing: "+", ".join(sorted(missing)))
print("PASS  both allowlisted Ollama models are installed")
PY

# Reuse the gateway token created by the earlier installer. Its file is a
# mode-600 shell assignment (single-quoted in the original installer), so load
# it as shell syntax instead of treating quote characters as token data.
mkdir -p "$SUPPORT_DIR" "$HOME/Library/LaunchAgents" "$WORKDIR/scripts/ops"
chmod 700 "$SUPPORT_DIR"
ENV_FILE="$SUPPORT_DIR/gateway.env"
GATEWAY_TOKEN=""
if [[ -f "$ENV_FILE" ]]; then
  GATEWAY_TOKEN="$(/bin/bash -c 'set -a; . "$1"; printf %s "${OLLAMA_GATEWAY_TOKEN:-}"' _ "$ENV_FILE")"
fi
if [[ ${#GATEWAY_TOKEN} -lt 32 ]]; then
  GATEWAY_TOKEN="$(openssl rand -hex 32)"
  printf 'OLLAMA_GATEWAY_TOKEN=%s\n' "$GATEWAY_TOKEN" > "$ENV_FILE"
  chmod 600 "$ENV_FILE"
fi
[[ ${#GATEWAY_TOKEN} -ge 32 ]] || fail "Could not create/read a valid gateway token."

# Deploy into the same package directory and LaunchAgent identity as the
# original installer; do not create a second service competing for port 8766.
rm -rf "$SUPPORT_DIR/autonomous_control"
cp -R "$WORKDIR/autonomous_control" "$SUPPORT_DIR/autonomous_control"
PYTHON_BIN="$(command -v python3)"
cat > "$SUPPORT_DIR/start_gateway.sh" <<'WRAPPER'
#!/bin/bash
set -euo pipefail
SUPPORT_DIR="$HOME/Library/Application Support/ProjectAutonomy"
set -a
. "$SUPPORT_DIR/gateway.env"
set +a
export PYTHONPATH="$SUPPORT_DIR"
export OLLAMA_GATEWAY_HOST=127.0.0.1
export OLLAMA_GATEWAY_PORT=8766
exec "PYTHON_BIN_PLACEHOLDER" -m autonomous_control.ollama_gateway
WRAPPER
python3 - "$SUPPORT_DIR/start_gateway.sh" "$PYTHON_BIN" <<'PY'
from pathlib import Path
import sys
p=Path(sys.argv[1]); s=p.read_text(); s=s.replace('"PYTHON_BIN_PLACEHOLDER"', '"'+sys.argv[2].replace('\\','\\\\').replace('"','\\"')+'"'); p.write_text(s)
PY
chmod 700 "$SUPPORT_DIR/start_gateway.sh"

# Only replace this runner's explicitly named LaunchAgent. Never kill an unknown listener.
if launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then
  launchctl bootout "gui/$(id -u)/$LABEL" >/dev/null 2>&1 || true
fi
cat > "$LAUNCH_AGENT" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>${LABEL}</string>
<key>ProgramArguments</key><array><string>/bin/bash</string><string>${SUPPORT_DIR}/start_gateway.sh</string></array>
<key>RunAtLoad</key><true/><key>KeepAlive</key><true/>
<key>WorkingDirectory</key><string>${SUPPORT_DIR}</string>
<key>StandardOutPath</key><string>${SUPPORT_DIR}/gateway.log</string>
<key>StandardErrorPath</key><string>${SUPPORT_DIR}/gateway-error.log</string>
</dict></plist>
PLIST
chmod 600 "$LAUNCH_AGENT"
plutil -lint "$LAUNCH_AGENT" >/dev/null || fail "LaunchAgent plist did not validate."
# Refuse to terminate any process not owned by our exact LaunchAgent label.
if lsof -nP -iTCP:8766 -sTCP:LISTEN >/dev/null 2>&1 && ! launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then
  fail "Port 8766 is occupied by an unknown process. It was not killed. Inspect it before rerunning."
fi
launchctl bootstrap "gui/$(id -u)" "$LAUNCH_AGENT" 2>/dev/null || launchctl kickstart -k "gui/$(id -u)/$LABEL"
launchctl kickstart -k "gui/$(id -u)/$LABEL"

# Confirm loopback service health before touching GitHub secrets.
for _ in $(seq 1 30); do
  if curl --silent --fail http://127.0.0.1:8766/health -o "$TMP_DIR/local-health.json"; then break; fi
  sleep 2
done
[[ -s "$TMP_DIR/local-health.json" ]] || fail "Local gateway did not become healthy. See $SUPPORT_DIR/gateway-error.log."
pass "local gateway health"

# Existing Tailscale Serve must already be configured; this runner does not change it.
tailscale status --json > "$TMP_DIR/tailscale-status.json" || fail "Tailscale is not connected."
python3 - "$TMP_DIR/tailscale-status.json" <<'PY'
import json,sys
x=json.load(open(sys.argv[1],encoding="utf-8"))
if x.get("BackendState") != "Running": raise SystemExit("Tailscale backend is not Running")
PY
tailscale serve status > "$TMP_DIR/serve-status.txt" 2>&1 || fail "Tailscale Serve is not configured. This runner will not change Serve configuration."
curl --silent --show-error --fail --max-time 10 "$GATEWAY_BASE/health" -o "$TMP_DIR/tailnet-health.json" || fail "Tailnet HTTPS health check failed at $GATEWAY_BASE/health."
pass "Tailscale Serve HTTPS health"

# Check authentication boundary: unauthenticated inference must be rejected.
HTTP_CODE="$(curl --silent --output /dev/null --write-out '%{http_code}' --max-time 10 \
  -X POST -H 'Content-Type: application/json' --data '{}' "$GATEWAY_BASE/v1/triage" || true)"
[[ "$HTTP_CODE" == "401" ]] || fail "Unauthenticated gateway POST returned HTTP $HTTP_CODE, expected 401."
pass "gateway rejects unauthenticated inference (401)"

# Run focused contract tests before any commit.
if ! python3 -m pytest --version >/dev/null 2>&1; then
  python3 -m venv "$WORKDIR/.setup-venv"
  "$WORKDIR/.setup-venv/bin/python" -m pip install --quiet pytest
  TEST_PY="$WORKDIR/.setup-venv/bin/python"
else
  TEST_PY="$(command -v python3)"
fi
cd "$WORKDIR"
"$TEST_PY" -m pytest -q \
  tests/autonomous_control/test_ollama_gateway.py \
  tests/autonomous_control/test_gateway_client.py \
  tests/autonomous_control/test_repair_policy.py \
  tests/autonomous_control/test_workflow_safety.py \
  tests/test_tailscale_oidc_preflight.py || fail "Focused gateway, policy and OIDC contract tests failed."
pass "focused gateway, repair-policy and OIDC contract tests"

# The script prepends /usr/local/bin to PATH, which can select the python.org
# Framework Python even when the user's interactive shell uses Anaconda. Select
# an interpreter by proving that its own urllib/OpenSSL trust store validates the
# live Tailscale HTTPS certificate. Never disable certificate verification.
TLS_PYTHON_BIN=""
for candidate in "${CONDA_PREFIX:-}/bin/python3" /opt/anaconda3/bin/python3 \
                 /opt/homebrew/bin/python3 /usr/bin/python3 /usr/local/bin/python3 \
                 "$(command -v python3)"; do
  [[ -n "$candidate" && -x "$candidate" ]] || continue
  if "$candidate" - "$GATEWAY_BASE/health" >/dev/null 2>&1 <<'PYTLS'
import sys
from urllib.request import urlopen
with urlopen(sys.argv[1], timeout=10) as response:
    if response.status != 200:
        raise SystemExit(1)
PYTLS
  then
    TLS_PYTHON_BIN="$candidate"
    break
  fi
done
[[ -n "$TLS_PYTHON_BIN" ]] || fail "No installed Python interpreter can validate the Tailscale HTTPS certificate. TLS verification was not bypassed."
printf 'PASS  Python HTTPS trust verified with %s\n' "$TLS_PYTHON_BIN"

# Create a realistic synthetic event and require both models to pass through the actual HTTPS worker.
SOURCE_SHA="$(git rev-parse HEAD)"
python3 - "$TMP_DIR/event.json" "$SOURCE_SHA" <<'PY'
import json,sys,datetime
out,sha=sys.argv[1:]
run_id=98765432101
now=datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace('+00:00','Z')
event={"schema_version":1,"event_id":f"Gagan71-71/Project:{run_id}:1","source_event":"workflow_run","repository":"Gagan71-71/Project","workflow_name":"Causal Engine Autonomous QA (synthetic acceptance)","workflow_path":".github/workflows/causal-engine-autonomous-qa.yml","run_id":run_id,"run_attempt":1,"status":"completed","conclusion":"failure","head_branch":"hotfix/autonomous-orchestrator-2026-12-14","head_sha":sha,"html_url":f"https://github.com/Gagan71-71/Project/actions/runs/{run_id}","completed_at":now}
json.dump(event,open(out,'w',encoding='utf-8'),sort_keys=True)
PY
cat > "$TMP_DIR/synthetic-failure.log" <<'LOG'
FAILED tests/test_synthetic_gateway_acceptance.py::test_expected_response
E AssertionError: expected HTTP status 200, got 500
The synthetic acceptance request reached the local evidence gateway.
LOG
if ! OLLAMA_GATEWAY_URL="$GATEWAY_BASE/v1/triage" OLLAMA_GATEWAY_TOKEN="$GATEWAY_TOKEN" \
  PYTHONPATH="$WORKDIR" "$TLS_PYTHON_BIN" -m autonomous_control.gateway_client \
  --event-file "$TMP_DIR/event.json" --log-file "$TMP_DIR/synthetic-failure.log" \
  --output-file "$TMP_DIR/gateway-smoke.json"; then
  if [[ -s "$TMP_DIR/gateway-smoke.json" ]]; then
    python3 - "$TMP_DIR/gateway-smoke.json" <<'PYDIAG'
import json,sys
x=json.load(open(sys.argv[1],encoding="utf-8"))
print("Gateway smoke diagnostic (secrets/evidence omitted): status="+str(x.get("status")))
for role in ("triage","rca"):
 m=x.get("models",{}).get(role,{})
 print(f"  {role}: status={m.get('status')} model={m.get('model')} http_status={m.get('http_status')} error_type={m.get('error_type')} error={m.get('error')}")
PYDIAG
  else
    echo "Gateway client failed before writing its diagnostic result. Check the gateway LaunchAgent error log."
  fi
  fail "Authenticated two-model gateway smoke test failed. Automatic repair remains disabled."
fi
python3 - "$TMP_DIR/gateway-smoke.json" <<'PY'
import json,sys
x=json.load(open(sys.argv[1],encoding="utf-8"))
if x.get("status")!="ok" or x.get("repair_authorized") is not False: raise SystemExit("Gateway did not return complete advisory-only status=ok")
for role,name in (("triage","engineering-triage:v4"),("rca","engineering-rca:v1")):
 m=x.get("models",{}).get(role,{})
 if m.get("status")!="ok" or m.get("model")!=name or not m.get("model_digest"): raise SystemExit(f"Incomplete {role} model result/digest")
if not x.get("evidence_sha256"): raise SystemExit("Evidence digest missing")
print("PASS  authenticated HTTPS triage + RCA, model digests, evidence binding, repair_authorized=false")
PY

# Accept any non-empty token supplied by the user. Do not enforce a prefix,
# length, or freshness marker here; Claude Code itself determines whether the
# credential is valid. Input and subprocess diagnostics are kept out of logs.
printf '\nEnter the Claude Code OAuth token to test and, on success, store in GitHub Secrets.\n'
# Disable xtrace even when the user launches this script with `bash -x`.
set +x
read -r -s -p "Paste Claude Code OAuth token (input hidden): " CLAUDE_TOKEN
printf '\n'
[[ -n "$CLAUDE_TOKEN" ]] || fail "No token was entered. Nothing was changed."
need npm
if ! command -v claude >/dev/null 2>&1; then
  npm install --global @anthropic-ai/claude-code >/dev/null || fail "Could not install the official Claude Code CLI."
fi
# A one-turn, no-tools session lets Claude validate the supplied credential.
# Keep the prompt before tool-list flags: Claude CLI otherwise may parse it as the
# value for --allowedTools when an empty argument is supplied. --tools "" disables tools.
# Preserve only a redacted diagnostic if authentication fails; never retain raw stderr.
CLAUDE_DIAG="$HOME/Desktop/Project_Claude_OAuth_Smoke_Diagnostic.txt"
if ! CLAUDE_CODE_OAUTH_TOKEN="$CLAUDE_TOKEN" claude -p \
  "Reply with exactly CLAUDE_OAUTH_SMOKE_OK. Do not use tools." \
  --output-format text --max-turns 1 --tools "" \
  > "$TMP_DIR/claude-oauth-smoke.txt" 2> "$TMP_DIR/claude-oauth-smoke.err"; then
  {
    printf 'Claude Code OAuth smoke failed. Exit status: nonzero.\n'
    printf 'Token value and raw CLI diagnostics are intentionally excluded.\n'
    if [[ -s "$TMP_DIR/claude-oauth-smoke.err" ]]; then
      printf '\nSanitized CLI diagnostic:\n'
      while IFS= read -r line || [[ -n "$line" ]]; do
        safe_line="${line//"$CLAUDE_TOKEN"/[REDACTED_TOKEN]}"
        safe_line="$(printf '%s\n' "$safe_line" | sed -E \
          -e 's/sk-ant-[A-Za-z0-9_-]+/[REDACTED_CLAUDE_CREDENTIAL]/g' \
          -e 's/(Bearer[[:space:]]+)[^[:space:]]+/\1[REDACTED]/Ig' \
          -e 's/((token|authorization|api[_-]?key)[[:space:]"=:]+)[^[:space:]",]+/\1[REDACTED]/Ig')"
        printf '%s\n' "$safe_line"
      done < "$TMP_DIR/claude-oauth-smoke.err"
    fi
  } > "$CLAUDE_DIAG"
  chmod 600 "$CLAUDE_DIAG"
  unset CLAUDE_TOKEN
  fail "Claude Code rejected or could not use the supplied token. A sanitized diagnostic is at $CLAUDE_DIAG. No GitHub secret was changed and no commit was made."
fi
if ! grep -Fq "CLAUDE_OAUTH_SMOKE_OK" "$TMP_DIR/claude-oauth-smoke.txt"; then
  printf 'Claude Code ran but did not return the expected smoke marker.\nNo token or raw CLI output was retained.\n' > "$CLAUDE_DIAG"
  chmod 600 "$CLAUDE_DIAG"
  unset CLAUDE_TOKEN
  fail "Claude CLI did not return the expected smoke-test marker. Diagnostic: $CLAUDE_DIAG"
fi
pass "Claude Code OAuth smoke test (no tools, one turn)"

# Store credentials only in GitHub's encrypted secret store; token never appears in argv or output.
printf '%s' "$GATEWAY_TOKEN" | gh secret set OLLAMA_GATEWAY_TOKEN --repo "$REPO" || fail "Could not set OLLAMA_GATEWAY_TOKEN in GitHub."
printf '%s' "$CLAUDE_TOKEN" | gh secret set CLAUDE_CODE_OAUTH_TOKEN --repo "$REPO" || fail "Could not set CLAUDE_CODE_OAUTH_TOKEN in GitHub."
unset CLAUDE_TOKEN
CLAUDE_TOKEN=""
gh variable set OLLAMA_GATEWAY_URL --repo "$REPO" --body "$GATEWAY_BASE/v1/triage" || fail "Could not set OLLAMA_GATEWAY_URL."
# Keep autonomous repair disabled until the new OAuth smoke workflow has passed on main.
gh variable set ENABLE_CLAUDE_REPAIR --repo "$REPO" --body false || fail "Could not keep ENABLE_CLAUDE_REPAIR=false."
pass "GitHub gateway/Claude secrets and URL variable configured; repair remains disabled"

# Re-run the live main-only OIDC/Tailscale smoke before committing the new workflow file.
gh workflow run tailscale-infrastructure-smoke.yml --repo "$REPO" --ref main || fail "Could not dispatch main-only Tailscale infrastructure smoke."
sleep 4
OIDC_RUN="$(gh run list --repo "$REPO" --workflow tailscale-infrastructure-smoke.yml --branch main --limit 1 --json databaseId --jq '.[0].databaseId' 2>/dev/null || true)"
[[ "$OIDC_RUN" =~ ^[0-9]+$ ]] || fail "Could not identify the newly dispatched OIDC smoke run."
gh run watch "$OIDC_RUN" --repo "$REPO" --exit-status --interval 10 || fail "Main-only OIDC/Tailscale smoke failed."
pass "live GitHub OIDC main-subject and tagged tailnet smoke"

# Add a no-tools Claude OAuth workflow for repeatable GitHub-hosted acceptance.
cat > "$WORKDIR/.github/workflows/claude-oauth-smoke.yml" <<'YAML'
name: Claude subscription OAuth smoke
on:
  workflow_dispatch:
    inputs:
      confirm_no_repair:
        description: "Confirm this is an authentication-only smoke test"
        required: true
        type: boolean
        default: true
permissions:
  contents: read
jobs:
  oauth-smoke:
    if: github.ref == 'refs/heads/main' && inputs.confirm_no_repair == true
    runs-on: ubuntu-24.04
    timeout-minutes: 10
    steps:
      - name: Authenticate a one-turn Claude Code session (no tools)
        id: claude
        uses: anthropics/claude-code-action@d305b0f28abc435c6c13fb5a49abec683fbfc74f # v1.0.296
        with:
          claude_code_oauth_token: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}
          github_token: ${{ github.token }}
          claude_args: --max-turns 1 --allowedTools ""
          display_report: false
          show_full_output: false
          prompt: "Reply with exactly CLAUDE_GITHUB_OAUTH_SMOKE_OK. Do not inspect, modify, or execute files. Do not use tools."
      - name: Require successful subscription authentication
        env:
          CLAUDE_CONCLUSION: ${{ steps.claude.outputs.conclusion }}
        run: |
          set -euo pipefail
          [[ "$CLAUDE_CONCLUSION" == "success" ]] || { echo "::error::Claude subscription OAuth smoke did not succeed."; exit 1; }
          echo "Claude subscription OAuth smoke passed; no repository files were accessed or changed."
YAML

# Validate workflow syntax and the new no-tools workflow before commit.
ruby -e 'require "yaml"; ARGV.each { |f| YAML.load_file(f); puts "PASS  YAML #{f}" }' \
  "$WORKDIR/.github/workflows/claude-oauth-smoke.yml" \
  "$WORKDIR/.github/workflows/tailscale-infrastructure-smoke.yml" \
  "$WORKDIR/.github/workflows/autonomous-ollama-gateway-triage.yml" \
  "$WORKDIR/.github/workflows/causal-engine-repair-agent.yml" || fail "Workflow YAML validation failed."

# Copy this exact, already-running file into the repo. Only the tested script and OAuth smoke workflow are staged.
cp "$SCRIPT_SOURCE" "$WORKDIR/scripts/ops/Complete_Autonomous_Workflow.command"
chmod 700 "$WORKDIR/scripts/ops/Complete_Autonomous_Workflow.command"
bash -n "$WORKDIR/scripts/ops/Complete_Autonomous_Workflow.command" || fail "Packaged runner failed bash syntax validation."
git -C "$WORKDIR" add scripts/ops/Complete_Autonomous_Workflow.command .github/workflows/claude-oauth-smoke.yml
if git -C "$WORKDIR" diff --cached --quiet; then fail "No new files were staged; refusing an empty commit."; fi

git -C "$WORKDIR" commit -m "feat(autonomy): add validated one-command setup and Claude OAuth smoke" || fail "Git commit failed."
git -C "$WORKDIR" push origin "$BRANCH" || fail "Commit was created locally but push failed; no PR was opened."
pass "validated setup committed and pushed to $BRANCH"

# Open or reuse a draft PR; never merge it.
PR_URL="$(gh pr list --repo "$REPO" --head "$BRANCH" --base main --state open --json url --jq '.[0].url' 2>/dev/null || true)"
if [[ -z "$PR_URL" ]]; then
  PR_URL="$(gh pr create --repo "$REPO" --base main --head "$BRANCH" --draft \
    --title "Validated one-command autonomy setup and Claude OAuth smoke" \
    --body "## What this adds\n- One-command Mac setup/acceptance runner.\n- Loopback-only Ollama gateway with tailnet HTTPS health/auth checks.\n- Live two-model triage/RCA smoke with digest and evidence binding.\n- Silent Claude OAuth setup and no-tools OAuth smoke workflow.\n- GitHub secrets/URL configuration; automatic repair remains disabled.\n\n## Validation performed before commit\n- Focused gateway/client/repair-policy/OIDC tests.\n- Local and tailnet health; unauthenticated POST returns 401.\n- Authenticated triage and RCA return status=ok with model digests.\n- Claude subscription OAuth one-turn smoke.\n- Main-only GitHub OIDC/Tailscale infrastructure smoke.\n- Workflow YAML and shell syntax validation.\n\nNo merge, deployment, or automatic repair enablement is performed." )" || fail "Could not open the draft PR."
fi

printf '\nALL PRE-COMMIT ACCEPTANCE GATES PASSED.\n'
printf 'Draft PR: %s\n' "$PR_URL"
printf 'Gateway URL: %s/v1/triage\n' "$GATEWAY_BASE"
printf 'GitHub variable ENABLE_CLAUDE_REPAIR remains false.\n'
printf 'The Claude GitHub-hosted OAuth smoke workflow is on the draft PR branch; it becomes dispatchable after human-approved reconciliation into main.\n'
printf 'No merge or deployment was performed.\n'
