#!/usr/bin/env python3
"""Keep the engineering status documents in step with one inventory.

``docs/engineering_inventory.json`` is the single authoritative list of
backlog items, pull requests and human actions. The status documents carry
generated blocks between ``<!-- inventory:NAME:start -->`` and
``<!-- inventory:NAME:end -->`` markers; this script renders those blocks
from the inventory.

    python scripts/ci/check_engineering_docs.py --write   # regenerate blocks
    python scripts/ci/check_engineering_docs.py           # check only

The check fails when:
- the inventory is malformed (unknown status, duplicate id, dangling reference);
- a generated block differs from what the inventory renders;
- a status document cites a different baseline commit from the inventory;
- git history shows that a pull request the inventory lists as open or draft
  was merged after the baseline (the inventory is stale);
- the baseline commit is not an ancestor of the checked-out commit.

When git history is not available (a shallow checkout), the history checks
are reported as skipped, not passed. ``--no-history`` skips them on purpose;
the unit tests use it so that merging a listed PR turns only the dedicated
docs workflow red, not the whole test suite. The script is offline: it never
calls the network.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INVENTORY = Path("docs/engineering_inventory.json")
EXECUTION_STATE = Path("autonomous_control/EXECUTION_STATE.json")

STATUSES = (
    "COMPLETE",
    "IMPLEMENTED_UNVERIFIED",
    "PARTIAL",
    "NOT_IMPLEMENTED",
    "FAILING",
    "BLOCKED_EXTERNAL",
    "DEFERRED",
)
PR_STATES = ("open", "draft", "merged", "closed")
WHERE = ("main", "pr", "none")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
BASELINE_RE = re.compile(r"\*\*Baseline:\*\*\s*`main` at `([0-9a-f]{7,40})`")
MERGE_RE = re.compile(r"^Merge pull request #(\d+)\b")

# Every status document must cite the baseline; the listed blocks are generated.
DOCUMENTS = {
    Path("docs/MASTER_ENGINEERING_BACKLOG.md"): ("items", "pull_requests"),
    Path("docs/IMPLEMENTATION_STATUS.md"): ("counts",),
    Path("docs/KNOWN_LIMITATIONS.md"): ("open_items",),
    Path("docs/RELEASE_READINESS.md"): ("human_actions",),
    Path("docs/END_TO_END_ACCEPTANCE_PLAN.md"): (),
    Path("autonomous_control/ACCEPTANCE_CRITERIA.md"): (),
}


class InventoryError(ValueError):
    """The inventory or a document breaks a rule."""


def load_inventory(root: Path) -> dict:
    return json.loads((root / INVENTORY).read_text(encoding="utf-8"))


def validate_inventory(inv: dict) -> list[str]:
    errors: list[str] = []
    base = inv.get("baseline") or {}
    commit = str(base.get("commit", ""))
    if not SHA_RE.match(commit):
        errors.append("baseline.commit must be a full 40-character SHA")
    elif base.get("short") and not commit.startswith(str(base["short"])):
        errors.append("baseline.short does not match baseline.commit")
    if set(inv.get("status_labels", {})) != set(STATUSES):
        errors.append("status_labels must define exactly: " + ", ".join(STATUSES))

    ids: Counter[str] = Counter()
    for item in inv.get("items", []):
        ids[item.get("id", "")] += 1
        if item.get("status") not in STATUSES:
            errors.append(f"{item.get('id')}: unknown status {item.get('status')!r}")
        if item.get("where") not in WHERE:
            errors.append(f"{item.get('id')}: where must be one of {WHERE}")
        for key in ("id", "area", "title", "evidence"):
            if not str(item.get(key, "")).strip():
                errors.append(f"{item.get('id')}: missing {key}")
        if item.get("status") == "BLOCKED_EXTERNAL" and not str(item.get("blocker", "")).strip():
            errors.append(f"{item.get('id')}: BLOCKED_EXTERNAL needs a blocker")
        if item.get("status") == "COMPLETE" and item.get("where") != "main":
            errors.append(f"{item.get('id')}: COMPLETE items must be on main, not in an open PR")
    errors += [f"duplicate item id {i}" for i, n in ids.items() if n > 1 or not i]

    numbers: Counter[int] = Counter()
    for pr in inv.get("pull_requests", []):
        numbers[pr.get("number")] += 1
        if pr.get("state") not in PR_STATES:
            errors.append(f"PR #{pr.get('number')}: unknown state {pr.get('state')!r}")
    errors += [f"duplicate pull request #{n}" for n, c in numbers.items() if c > 1]

    open_numbers = {p["number"] for p in inv.get("pull_requests", []) if p.get("state") in ("open", "draft")}
    for item in inv.get("items", []):
        if item.get("where") == "pr" and item.get("status") != "DEFERRED":
            if item.get("prs") and not any(n in open_numbers for n in item["prs"]):
                errors.append(f"{item['id']}: where=pr but none of its PRs is open")
    for action in inv.get("human_actions", []):
        for ref in action.get("unblocks", []):
            if ref not in ids:
                errors.append(f"human action {action.get('id')}: unknown item {ref}")
    return errors


def _cell(text: object) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ").strip()


def _prs(numbers: list[int]) -> str:
    return ", ".join(f"#{n}" for n in numbers) if numbers else ""


def render_items(inv: dict) -> str:
    out: list[str] = []
    areas: list[str] = []
    for item in inv["items"]:
        if item["area"] not in areas:
            areas.append(item["area"])
    for area in areas:
        out += [f"### {area}", "", "| ID | Item | Status | Where | PRs | Evidence | Blocker |", "|---|---|---|---|---|---|---|"]
        for item in inv["items"]:
            if item["area"] == area:
                out.append(
                    f"| {item['id']} | {_cell(item['title'])} | {item['status']} | {item['where']} | "
                    f"{_prs(item.get('prs', []))} | {_cell(item['evidence'])} | {_cell(item.get('blocker', ''))} |"
                )
        out.append("")
    return "\n".join(out).rstrip()


def render_pull_requests(inv: dict) -> str:
    out = ["| PR | Branch | State | Owner | Purpose |", "|---|---|---|---|---|"]
    for pr in inv["pull_requests"]:
        out.append(
            f"| #{pr['number']} | `{_cell(pr.get('branch', ''))}` | {pr['state']} | "
            f"{_cell(pr.get('owner', ''))} | {_cell(pr.get('purpose', ''))} |"
        )
    return "\n".join(out)


def render_counts(inv: dict) -> str:
    counts = Counter(item["status"] for item in inv["items"])
    out = ["| Status | Count | Items |", "|---|---|---|"]
    for status in STATUSES:
        members = [i["id"] for i in inv["items"] if i["status"] == status]
        out.append(f"| {status} | {counts.get(status, 0)} | {', '.join(members)} |")
    out.append(f"| Total | {len(inv['items'])} | |")
    return "\n".join(out)


def render_open_items(inv: dict) -> str:
    out = ["| ID | Item | Status | What removes it |", "|---|---|---|---|"]
    for item in inv["items"]:
        if item["status"] in ("BLOCKED_EXTERNAL", "NOT_IMPLEMENTED", "FAILING", "DEFERRED", "PARTIAL"):
            out.append(
                f"| {item['id']} | {_cell(item['title'])} | {item['status']} | "
                f"{_cell(item.get('blocker') or item['evidence'])} |"
            )
    return "\n".join(out)


def render_human_actions(inv: dict) -> str:
    out = []
    for n, action in enumerate(inv.get("human_actions", []), 1):
        unblocks = ", ".join(action.get("unblocks", []))
        suffix = f" Unblocks: {unblocks}." if unblocks else ""
        out.append(f"{n}. {action['action']}.{suffix}")
    return "\n".join(out)


RENDERERS = {
    "items": render_items,
    "pull_requests": render_pull_requests,
    "counts": render_counts,
    "open_items": render_open_items,
    "human_actions": render_human_actions,
}


def _block_re(name: str) -> re.Pattern[str]:
    return re.compile(
        rf"(<!-- inventory:{name}:start -->)(.*?)(<!-- inventory:{name}:end -->)", re.DOTALL
    )


def apply_blocks(text: str, blocks: tuple[str, ...], inv: dict) -> tuple[str, list[str]]:
    """Return the text with generated blocks rendered, and any missing markers."""
    missing: list[str] = []
    for name in blocks:
        pattern = _block_re(name)
        if not pattern.search(text):
            missing.append(name)
            continue
        rendered = "\n" + RENDERERS[name](inv) + "\n"
        text = pattern.sub(lambda m: m.group(1) + rendered + m.group(3), text, count=1)
    return text, missing


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=False)


def history_findings(root: Path, inv: dict) -> tuple[list[str], list[str]]:
    """Errors and notes from git history. Never touches the network."""
    commit = inv["baseline"]["commit"]
    if _git(root, "rev-parse", "--git-dir").returncode != 0:
        return [], ["git history not available: history checks skipped"]
    if _git(root, "cat-file", "-e", f"{commit}^{{commit}}").returncode != 0:
        return [], [f"baseline {commit[:7]} not in local history (shallow checkout?): history checks skipped"]
    errors: list[str] = []
    if _git(root, "merge-base", "--is-ancestor", commit, "HEAD").returncode != 0:
        errors.append(f"baseline {commit[:7]} is not an ancestor of HEAD")
        return errors, []
    log = _git(root, "log", "--first-parent", "--format=%s", f"{commit}..HEAD")
    pending = {p["number"] for p in inv.get("pull_requests", []) if p.get("state") in ("open", "draft")}
    merged_after = []
    for subject in log.stdout.splitlines():
        match = MERGE_RE.match(subject)
        if match:
            merged_after.append(int(match.group(1)))
    for number in merged_after:
        if number in pending:
            errors.append(
                f"inventory lists PR #{number} as open, but it was merged after the baseline: "
                "update docs/engineering_inventory.json"
            )
    notes = []
    others = [n for n in merged_after if n not in pending]
    if others:
        notes.append("merged after the baseline (not in the inventory as open): " + ", ".join(f"#{n}" for n in others))
    return errors, notes


def check(root: Path, write: bool = False, history: bool = True) -> tuple[list[str], list[str]]:
    inv = load_inventory(root)
    errors = validate_inventory(inv)
    if errors:
        return errors, []
    commit = inv["baseline"]["commit"]
    notes: list[str] = []
    for rel, blocks in DOCUMENTS.items():
        path = root / rel
        if not path.exists():
            errors.append(f"{rel}: missing")
            continue
        text = path.read_text(encoding="utf-8")
        cited = BASELINE_RE.findall(text)
        if not cited:
            errors.append(f"{rel}: no **Baseline:** `main` at `<sha>` line")
        for sha in cited:
            if not commit.startswith(sha):
                errors.append(f"{rel}: cites baseline {sha}, inventory says {commit[:7]}")
        rendered, missing = apply_blocks(text, blocks, inv)
        errors += [f"{rel}: missing generated block {name!r}" for name in missing]
        if rendered != text:
            if write:
                path.write_text(rendered, encoding="utf-8")
                notes.append(f"{rel}: regenerated")
            else:
                errors.append(f"{rel}: generated block out of date (run with --write)")
    state_path = root / EXECUTION_STATE
    if state_path.exists():
        state = json.loads(state_path.read_text(encoding="utf-8"))
        ref = state.get("engineering_inventory") or {}
        if ref.get("path") != INVENTORY.as_posix() or ref.get("baseline_commit") != commit:
            errors.append(f"{EXECUTION_STATE}: engineering_inventory must point at {INVENTORY} and baseline {commit[:7]}")
    if not history:
        return errors, notes + ["history checks not requested"]
    hist_errors, hist_notes = history_findings(root, inv)
    return errors + hist_errors, notes + hist_notes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="regenerate the generated blocks")
    parser.add_argument("--no-history", action="store_true", help="skip the git history checks")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    errors, notes = check(args.root, write=args.write, history=not args.no_history)
    for note in notes:
        print(f"note: {note}")
    for error in errors:
        print(f"error: {error}", file=sys.stderr)
    if errors:
        return 1
    print("engineering docs: in step with docs/engineering_inventory.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
