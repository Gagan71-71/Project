#!/usr/bin/env python3
"""Keep every branch and pull request reconciled with the default branch.

Two read-only modes, used by .github/workflows/branch-reconciliation.yml:

audit     For every remote branch, report how far it is ahead of / behind the
          default branch and, for each file the branch changed, whether that
          change is already on the default branch (ON_MAIN), still missing there
          while the default branch never touched the file (MISSING), or changed on
          both sides since they split (BOTH_CHANGED, needs a person's judgement).
          Data branches (ledger, supervisor state, QA probes) are listed but skipped.

pr-guard  For one pull request: warn when it does not target the default branch,
          and fail when it deletes application, test, workflow or control-plane
          files, unless the pull request carries the label
          ``feature-removal-approved``. Renames are not deletions.

Neither mode writes to the repository; both only run git and print Markdown.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

DATA_BRANCHES = ("autonomous-ledger", "autonomous-state")
DATA_PREFIXES = ("qa-probe/",)
PROTECTED_PREFIXES = ("src/", "tests/", ".github/workflows/", ".github/ci/",
                      "autonomous_control/", "scripts/")
PROTECTED_FILES = ("app.py", "api_server.py", "mcp_server.py", "pyproject.toml",
                   "requirements.txt")
REMOVAL_LABEL = "feature-removal-approved"


def git(*args: str, check: bool = True) -> str:
    result = subprocess.run(["git", *args], capture_output=True, text=True)
    if check and result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def blob(ref: str, path: str) -> str | None:
    out = git("rev-parse", "-q", "--verify", f"{ref}:{path}", check=False)
    return out or None


def is_data_branch(name: str) -> bool:
    return name in DATA_BRANCHES or name.startswith(DATA_PREFIXES)


def classify_branch(main: str, ref: str) -> dict:
    """Classify each file the branch changed since it split from main."""
    base = git("merge-base", main, ref, check=False)
    if not base:
        return {"error": "no common history with the default branch"}
    behind, ahead = (int(x) for x in git("rev-list", "--left-right", "--count",
                                         f"{main}...{ref}").split())
    files = {"ON_MAIN": [], "MISSING": [], "BOTH_CHANGED": []}
    if ahead:
        for line in git("diff", "--name-only", "--no-renames", base, ref).splitlines():
            on_main, on_branch, at_base = blob(main, line), blob(ref, line), blob(base, line)
            if on_main == on_branch:
                files["ON_MAIN"].append(line)
            elif on_main == at_base:
                files["MISSING"].append(line)
            else:
                files["BOTH_CHANGED"].append(line)
    if not ahead:
        state = "merged"
    elif not files["MISSING"] and not files["BOTH_CHANGED"]:
        state = "content-on-main"
    elif not files["MISSING"]:
        state = "superseded-or-conflicting"
    else:
        state = "has-unmerged-work"
    return {"ahead": ahead, "behind": behind, "state": state,
            "last_commit": git("log", "-1", "--format=%cs", ref),
            "missing": files["MISSING"], "both_changed": files["BOTH_CHANGED"],
            "on_main": len(files["ON_MAIN"])}


def audit(default_branch: str, remote: str = "origin") -> dict:
    main = f"{remote}/{default_branch}"
    refs = git("for-each-ref", "--format=%(refname:short)", f"refs/remotes/{remote}").splitlines()
    report = {"default_branch": default_branch, "default_sha": git("rev-parse", main),
              "branches": {}, "skipped_data_branches": []}
    for ref in sorted(refs):
        name = ref[len(remote) + 1:]
        if name in (default_branch, "HEAD") or not name:
            continue
        if is_data_branch(name):
            report["skipped_data_branches"].append(name)
            continue
        report["branches"][name] = classify_branch(main, ref)
    return report


def render_audit(report: dict) -> str:
    rows = report["branches"]
    counts: dict[str, int] = {}
    for info in rows.values():
        counts[info.get("state", "error")] = counts.get(info.get("state", "error"), 0) + 1
    lines = [f"## Branch reconciliation against `{report['default_branch']}`",
             f"Default branch commit `{report['default_sha'][:7]}`; {len(rows)} branches checked.", ""]
    for state, label in (("merged", "fully merged (safe to delete)"),
                         ("content-on-main", "commits differ but every change is on main"),
                         ("superseded-or-conflicting", "changed on both sides; main has a newer version"),
                         ("has-unmerged-work", "has changes main does not have")):
        lines.append(f"- **{counts.get(state, 0)}** {label}")
    pending = {n: i for n, i in rows.items() if i.get("state") == "has-unmerged-work"}
    if pending:
        lines += ["", "### Branches with changes missing from main", "",
                  "| Branch | Ahead | Behind | Last commit | Missing files |",
                  "|---|---|---|---|---|"]
        for name, info in sorted(pending.items(), key=lambda kv: kv[1]["last_commit"], reverse=True):
            shown = ", ".join(f"`{p}`" for p in info["missing"][:4])
            more = len(info["missing"]) - 4
            lines.append(f"| `{name}` | {info['ahead']} | {info['behind']} | {info['last_commit']} | "
                         f"{shown}{f' and {more} more' if more > 0 else ''} |")
    if report["skipped_data_branches"]:
        lines += ["", "Data branches not compared: " +
                  ", ".join(f"`{b}`" for b in report["skipped_data_branches"])]
    return "\n".join(lines) + "\n"


def pr_guard(default_branch: str, base_ref: str, base_sha: str, head_sha: str,
             labels: list[str]) -> tuple[int, str]:
    lines = ["## Pull request reconciliation guard", ""]
    status = 0
    if base_ref != default_branch:
        lines.append(f"- Warning: this pull request targets `{base_ref}`, not `{default_branch}`. "
                     f"Its work reaches `{default_branch}` only when `{base_ref}` is merged too.")
        print(f"::warning::pull request targets {base_ref}, not {default_branch}")
    merge_base = git("merge-base", base_sha, head_sha)
    deleted = [p for p in git("diff", "--name-only", "--diff-filter=D", "-M",
                              merge_base, head_sha).splitlines()
               if p.startswith(PROTECTED_PREFIXES) or p in PROTECTED_FILES]
    if not deleted:
        lines.append("- No application, test, workflow or control-plane file is deleted.")
    elif REMOVAL_LABEL in labels:
        lines.append(f"- {len(deleted)} protected file(s) deleted; allowed by the "
                     f"`{REMOVAL_LABEL}` label:")
        lines += [f"  - `{p}`" for p in deleted]
    else:
        status = 1
        lines.append(f"- {len(deleted)} protected file(s) deleted. A feature may be lost. "
                     f"If the removal is intended, add the label `{REMOVAL_LABEL}`:")
        lines += [f"  - `{p}`" for p in deleted]
        for p in deleted:
            print(f"::error file={p}::deleted by this pull request without {REMOVAL_LABEL}")
    return status, "\n".join(lines) + "\n"


def write_summary(text: str) -> None:
    print(text)
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if target:
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="mode", required=True)
    a = sub.add_parser("audit")
    a.add_argument("--default-branch", default="main")
    a.add_argument("--remote", default="origin")
    a.add_argument("--json-out", type=Path)
    g = sub.add_parser("pr-guard")
    g.add_argument("--default-branch", default="main")
    g.add_argument("--base-ref", required=True)
    g.add_argument("--base-sha", required=True)
    g.add_argument("--head-sha", required=True)
    g.add_argument("--labels-json", default="[]")
    args = parser.parse_args(argv)

    if args.mode == "audit":
        report = audit(args.default_branch, args.remote)
        if args.json_out:
            args.json_out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        write_summary(render_audit(report))
        return 0
    labels = json.loads(args.labels_json)
    if not isinstance(labels, list) or not all(isinstance(x, str) for x in labels):
        parser.error("--labels-json must be a JSON list of strings")
    status, text = pr_guard(args.default_branch, args.base_ref, args.base_sha,
                            args.head_sha, labels)
    write_summary(text)
    return status


if __name__ == "__main__":
    sys.exit(main())
