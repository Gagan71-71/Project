"""Tests for scripts/ci/check_engineering_docs.py (offline, no network)."""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/ci/check_engineering_docs.py"


def _load():
    spec = importlib.util.spec_from_file_location("check_engineering_docs", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


ced = _load()


def _copy_repo_docs(dest: Path) -> Path:
    for rel in [ced.INVENTORY, ced.EXECUTION_STATE, *ced.DOCUMENTS]:
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, target)
    return dest


def _inventory(root: Path) -> dict:
    return json.loads((root / ced.INVENTORY).read_text(encoding="utf-8"))


def _save(root: Path, inv: dict) -> None:
    (root / ced.INVENTORY).write_text(json.dumps(inv, indent=2) + "\n", encoding="utf-8")


def test_repository_docs_are_in_step_with_the_inventory():
    errors, _ = ced.check(ROOT, history=False)
    assert errors == []


def test_inventory_is_valid_and_has_unique_ids():
    inv = _inventory(ROOT)
    assert ced.validate_inventory(inv) == []
    assert len({i["id"] for i in inv["items"]}) == len(inv["items"])


def test_open_pr_work_is_never_marked_complete():
    inv = _inventory(ROOT)
    for item in inv["items"]:
        if item["where"] == "pr":
            assert item["status"] != "COMPLETE", item["id"]


def test_human_evaluation_is_deferred_not_fabricated():
    inv = _inventory(ROOT)
    statuses = {i["id"]: i["status"] for i in inv["items"]}
    assert statuses["B-HUMAN"] == "DEFERRED"
    assert statuses["E-REPAIR-LIVE"] == "DEFERRED"


def test_edited_generated_block_is_detected_and_rewritten(tmp_path):
    root = _copy_repo_docs(tmp_path)
    path = root / "docs/IMPLEMENTATION_STATUS.md"
    path.write_text(path.read_text().replace("| COMPLETE |", "| COMPLETE (edited) |", 1))
    errors, _ = ced.check(root, history=False)
    assert any("out of date" in e for e in errors)
    errors, notes = ced.check(root, write=True, history=False)
    assert errors == []
    assert any("regenerated" in n for n in notes)
    assert ced.check(root, history=False)[0] == []


def test_status_change_in_inventory_requires_regeneration(tmp_path):
    root = _copy_repo_docs(tmp_path)
    inv = _inventory(root)
    inv["items"][0]["status"] = "PARTIAL"
    _save(root, inv)
    errors, _ = ced.check(root, history=False)
    assert any("MASTER_ENGINEERING_BACKLOG" in e and "out of date" in e for e in errors)


def test_document_with_a_different_baseline_fails(tmp_path):
    root = _copy_repo_docs(tmp_path)
    path = root / "docs/RELEASE_READINESS.md"
    text = path.read_text()
    sha = _inventory(root)["baseline"]["commit"]
    path.write_text(text.replace(sha, "0" * 40, 1))
    errors, _ = ced.check(root, history=False)
    assert any("RELEASE_READINESS" in e and "cites baseline" in e for e in errors)


def test_document_without_a_baseline_line_fails(tmp_path):
    root = _copy_repo_docs(tmp_path)
    path = root / "docs/KNOWN_LIMITATIONS.md"
    path.write_text(path.read_text().replace("**Baseline:**", "Baseline:", 1))
    errors, _ = ced.check(root, history=False)
    assert any("KNOWN_LIMITATIONS" in e and "Baseline" in e for e in errors)


def test_missing_marker_fails(tmp_path):
    root = _copy_repo_docs(tmp_path)
    path = root / "docs/RELEASE_READINESS.md"
    path.write_text(path.read_text().replace("<!-- inventory:human_actions:end -->", ""))
    errors, _ = ced.check(root, history=False)
    assert any("missing generated block 'human_actions'" in e for e in errors)


def test_execution_state_must_point_at_the_inventory(tmp_path):
    root = _copy_repo_docs(tmp_path)
    path = root / ced.EXECUTION_STATE
    state = json.loads(path.read_text())
    state["engineering_inventory"]["baseline_commit"] = "1" * 40
    path.write_text(json.dumps(state))
    errors, _ = ced.check(root, history=False)
    assert any("EXECUTION_STATE" in e for e in errors)


@pytest.mark.parametrize(
    "mutate, expected",
    [
        (lambda inv: inv["items"][0].__setitem__("status", "DONE"), "unknown status"),
        (lambda inv: inv["items"].append(dict(inv["items"][0])), "duplicate item id"),
        (lambda inv: inv["baseline"].__setitem__("commit", "abc"), "full 40-character SHA"),
        (lambda inv: inv["human_actions"][0]["unblocks"].append("NOPE"), "unknown item NOPE"),
        (lambda inv: inv["pull_requests"].append(dict(inv["pull_requests"][0])), "duplicate pull request"),
    ],
)
def test_malformed_inventory_is_rejected(mutate, expected):
    inv = _inventory(ROOT)
    mutate(inv)
    assert any(expected in e for e in ced.validate_inventory(inv))


def test_complete_item_in_an_open_pr_is_rejected():
    inv = _inventory(ROOT)
    # Build the case here: the live inventory may have no item waiting in a PR.
    item = inv["items"][0]
    item["where"] = "pr"
    item["status"] = "COMPLETE"
    assert any("COMPLETE items must be on main" in e for e in ced.validate_inventory(inv))


def test_blocked_item_needs_a_blocker():
    inv = _inventory(ROOT)
    item = next(i for i in inv["items"] if i["status"] == "BLOCKED_EXTERNAL")
    item["blocker"] = ""
    assert any("needs a blocker" in e for e in ced.validate_inventory(inv))


def _git(root: Path, *args: str) -> str:
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "HOME": str(root), "PATH": "/usr/bin:/bin"}
    out = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, env=env, check=True)
    return out.stdout.strip()


@pytest.fixture
def git_repo(tmp_path):
    if shutil.which("git") is None:
        pytest.skip("git not installed")
    root = _copy_repo_docs(tmp_path)
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "baseline")
    sha = _git(root, "rev-parse", "HEAD")
    inv = _inventory(root)
    old = inv["baseline"]["commit"]
    inv["baseline"]["commit"], inv["baseline"]["short"] = sha, sha[:7]
    _save(root, inv)
    for rel in [*ced.DOCUMENTS, ced.EXECUTION_STATE]:
        p = root / rel
        p.write_text(p.read_text().replace(old, sha))
    _git(root, "commit", "-qam", "point docs at the test baseline")
    return root, sha


def test_history_passes_when_nothing_listed_open_was_merged(git_repo):
    root, _ = git_repo
    _git(root, "commit", "-q", "--allow-empty", "-m", "Merge pull request #9999 from someone/else")
    errors, notes = ced.check(root)
    assert errors == []
    assert any("#9999" in n for n in notes)


def test_history_flags_an_open_pr_that_was_merged_after_the_baseline(git_repo):
    root, _ = git_repo
    # Build the case here: the live inventory may list no open PR.
    inv = _inventory(root)
    inv["pull_requests"].append({"number": 99998, "branch": "x/y", "state": "open",
                                 "owner": "test", "purpose": "test"})
    _save(root, inv)
    _git(root, "commit", "-qam", "list a PR as open")
    number = 99998
    _git(root, "commit", "-q", "--allow-empty", "-m", f"Merge pull request #{number} from x/y")
    errors, _ = ced.check(root)
    assert any(f"PR #{number}" in e and "merged after the baseline" in e for e in errors)


def test_history_flags_a_baseline_that_is_not_an_ancestor(git_repo):
    root, sha = git_repo
    _git(root, "checkout", "-q", "--orphan", "other")
    _git(root, "commit", "-q", "-m", "unrelated")
    errors, _ = ced.check(root)
    assert any("not an ancestor" in e for e in errors)


def test_history_is_skipped_not_passed_without_git(tmp_path):
    root = _copy_repo_docs(tmp_path)
    errors, notes = ced.check(root)
    assert any("skipped" in n for n in notes)


def test_cli_exit_codes(tmp_path, capsys):
    root = _copy_repo_docs(tmp_path)
    assert ced.main(["--root", str(root), "--no-history"]) == 0
    path = root / "docs/IMPLEMENTATION_STATUS.md"
    path.write_text(path.read_text().replace("| Total |", "| Sum |"))
    assert ced.main(["--root", str(root), "--no-history"]) == 1
    assert "out of date" in capsys.readouterr().err
