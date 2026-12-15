#!/bin/sh
set -eu

repo_root="$(git rev-parse --show-toplevel 2>/dev/null)" || {
  echo "ERROR: run this script from inside the Project Git repository." >&2
  exit 1
}
cd "$repo_root"

[ -f ".githooks/pre-commit" ] && [ -f ".githooks/pre-push" ] || {
  echo "ERROR: tracked party-lock hooks are missing." >&2
  exit 1
}

chmod +x .githooks/pre-commit .githooks/pre-push
git config --local core.hooksPath .githooks

printf '%s\n' "Installed local party-branch safeguards."
printf '%s\n' "Hooks path: $(git config --local --get core.hooksPath)"
printf '%s\n' "The pre-commit hook blocks commits while party is checked out."
printf '%s\n' "The pre-push hook blocks pushes to or from refs/heads/party."
printf '%s\n' "For server-side enforcement, also add a GitHub ruleset targeting branch name party."
