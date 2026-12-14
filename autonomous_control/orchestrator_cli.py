"""CLI entry point for the trusted workflow-run event ledger."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from .event_normalizer import normalize_workflow_run
from .github_ledger import GitHubContentsLedger


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--event-file", required=True)
    parser.add_argument("--repository", default=os.environ.get("GITHUB_REPOSITORY", "Gagan71-71/Project"))
    parser.add_argument("--ledger-branch", default=os.environ.get("AUTONOMY_LEDGER_BRANCH", "autonomous-ledger"))
    parser.add_argument("--persist", action="store_true", help="persist to the dedicated GitHub ledger branch")
    args = parser.parse_args()

    payload = json.loads(Path(args.event_file).read_text(encoding="utf-8"))
    event = normalize_workflow_run(payload, expected_repository=args.repository)
    if not args.persist:
        print(json.dumps({"dry_run": True, "event_id": event["event_id"], "workflow": event["workflow_name"]}))
        return 0

    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        parser.error("GITHUB_TOKEN is required with --persist")
    result = GitHubContentsLedger(
        args.repository, token, branch=args.ledger_branch
    ).record(event)
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
