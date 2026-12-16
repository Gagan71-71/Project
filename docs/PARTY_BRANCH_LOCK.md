# Frozen `party` branch safeguards

The remote `party` branch is the frozen comparison snapshot. Do not commit to it, push to it, force-update it or delete it without explicit owner authorization.

## Install local hooks

From the Project repository on each local clone, run:

```bash
sh scripts/ops/install-party-branch-lock.sh
```

The installer sets the repository-local `core.hooksPath` to `.githooks`.

- `.githooks/pre-commit` rejects commits while `party` is checked out.
- `.githooks/pre-push` rejects pushes when the current branch is `party`, when the local source ref is `party`, or when the remote destination ref is `party`.

Verify installation:

```bash
git config --local --get core.hooksPath
git status --short --branch
```

Expected hooks path: `.githooks`. Continue work on `main`.

## Server-side protection

Local hooks can be bypassed by a user who removes or disables them. For authoritative protection, configure a GitHub repository ruleset targeting the exact branch name `party`, with branch deletion and force pushes blocked and updates restricted to repository administrators or a dedicated snapshot-maintainer role. Confirm the ruleset is active in GitHub settings; the current connected GitHub operations did not expose a branch-ruleset management endpoint.

## Operational rule

All approved feature work and commits target `main`. Do not merge or deploy an application release as a side effect of this branch-lock setup.
