#!/bin/bash
set -euo pipefail

TOKEN="$(osascript <<'APPLESCRIPT'
on run
  set dialogResult to display dialog "Paste the Claude Code subscription OAuth token (not an Anthropic API key). This hidden field is used only to create the repository secret." default answer "" with hidden answer with title "Claude Subscription OAuth Setup"
  return text returned of dialogResult
end run
APPLESCRIPT
)"

if [[ -z "$TOKEN" || ${#TOKEN} -lt 32 ]]; then
  unset TOKEN
  osascript -e 'display dialog "The token was empty or too short. No secret was changed." with title "Invalid OAuth Token" buttons {"OK"}'
  exit 1
fi

configured="false"
if command -v gh >/dev/null 2>&1 && gh auth status --hostname github.com >/dev/null 2>&1; then
  if printf '%s' "$TOKEN" | gh secret set CLAUDE_CODE_OAUTH_TOKEN --repo Gagan71-71/Project; then
    configured="true"
  fi
fi

if [[ "$configured" == "true" ]]; then
  unset TOKEN
  if gh workflow run claude-oauth-smoke.yml --repo Gagan71-71/Project --ref main -f confirm_no_repair=true; then
    open "https://github.com/Gagan71-71/Project/actions/workflows/claude-oauth-smoke.yml"
    osascript -e 'display dialog "Claude subscription OAuth secret saved. The authentication-only, no-tools smoke workflow was dispatched on main. Repair remains disabled." with title "Claude OAuth Configured" buttons {"OK"}'
  else
    open "https://github.com/Gagan71-71/Project/actions/workflows/claude-oauth-smoke.yml"
    osascript -e 'display dialog "Claude OAuth secret saved, but automatic dispatch was unavailable. Run Claude subscription OAuth smoke on main. Repair remains disabled." with title "Claude OAuth Saved" buttons {"OK"}'
  fi
else
  printf '%s' "$TOKEN" | pbcopy
  unset TOKEN
  open "https://github.com/Gagan71-71/Project/settings/secrets/actions"
  osascript -e 'display dialog "The token was copied to the clipboard. Create or replace the repository Actions secret CLAUDE_CODE_OAUTH_TOKEN, then run Claude subscription OAuth smoke on main. Repair remains disabled." with title "Claude OAuth Setup" buttons {"OK"}'
fi
