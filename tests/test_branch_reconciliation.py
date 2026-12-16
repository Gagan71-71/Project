"""Tests for scripts/ci/branch_reconciliation.py using throwaway git repositories."""
from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "ci" / "branch_reconciliation.py"
WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "branch-reconciliation.yml"


def load_module():
    spec = importlib.util.spec_from_file_location("branch_reconciliation", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


def commit(cwd: Path, files: dict[str, str | None], message: str) -> str:
    for name, content in files.items():
        path = cwd / name
        if content is None:
            run(cwd, "rm", "-q", name)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        run(cwd, "add", name)
    run(cwd, "commit", "-q", "-m", message)
    return run(cwd, "rev-parse", "HEAD")


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    origin = tmp_path / "origin.git"
    work = tmp_path / "work"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(work)], check=True,
                   capture_output=True)
    for key, value in (("user.name", "t"), ("user.email", "t@example.invalid"),
                       ("commit.gpgsign", "false")):
        run(work, "config", key, value)
    run(work, "checkout", "-q", "-b", "main")
    commit(work, {"src/app.py": "v1\n", "tests/test_app.py": "t1\n", "docs/a.md": "a\n"}, "base")
    run(work, "push", "-q", "origin", "main")
    monkeypatch.chdir(work)
    return work


def branch(work: Path, name: str, files: dict[str, str | None]) -> str:
    run(work, "checkout", "-q", "-b", name, "main")
    sha = commit(work, files, name)
    run(work, "push", "-q", "origin", name)
    run(work, "checkout", "-q", "main")
    return sha


def test_audit_classifies_merged_missing_and_superseded_work(repo):
    mod = load_module()
    branch(repo, "feature/merged", {"docs/a.md": "a2\n"})
    run(repo, "merge", "-q", "--ff-only", "feature/merged")
    branch(repo, "feature/new-work", {"src/new.py": "new\n"})
    branch(repo, "feature/old-tweak", {"src/app.py": "branch version\n"})
    commit(repo, {"src/app.py": "newer main version\n"}, "main moves on")
    branch(repo, "autonomous-ledger", {"ledger.json": "{}\n"})
    run(repo, "push", "-q", "origin", "main")
    run(repo, "fetch", "-q", "origin")

    report = mod.audit("main")
    rows = report["branches"]
    assert rows["feature/merged"]["state"] == "merged"
    assert rows["feature/new-work"]["state"] == "has-unmerged-work"
    assert rows["feature/new-work"]["missing"] == ["src/new.py"]
    assert rows["feature/old-tweak"]["state"] == "superseded-or-conflicting"
    assert rows["feature/old-tweak"]["both_changed"] == ["src/app.py"]
    assert "autonomous-ledger" not in rows
    assert report["skipped_data_branches"] == ["autonomous-ledger"]
    text = mod.render_audit(report)
    assert "`feature/new-work`" in text and "`src/new.py`" in text


def test_audit_counts_a_squash_merged_branch_as_content_on_main(repo):
    mod = load_module()
    branch(repo, "feature/squashed", {"src/extra.py": "x\n"})
    commit(repo, {"src/extra.py": "x\n"}, "squash merge of feature/squashed")
    run(repo, "push", "-q", "origin", "main")
    run(repo, "fetch", "-q", "origin")
    info = mod.audit("main")["branches"]["feature/squashed"]
    assert info["ahead"] == 1 and info["state"] == "content-on-main"


def test_pr_guard_fails_when_a_test_file_is_deleted(repo):
    mod = load_module()
    base = run(repo, "rev-parse", "main")
    head = branch(repo, "fix/drop-test", {"tests/test_app.py": None})
    status, text = mod.pr_guard("main", "main", base, head, [])
    assert status == 1
    assert "tests/test_app.py" in text


def test_pr_guard_allows_deletion_with_the_owner_label(repo):
    mod = load_module()
    base = run(repo, "rev-parse", "main")
    head = branch(repo, "fix/drop-test", {"tests/test_app.py": None})
    status, _ = mod.pr_guard("main", "main", base, head, [mod.REMOVAL_LABEL])
    assert status == 0


def test_pr_guard_ignores_renames_and_unprotected_deletions(repo):
    mod = load_module()
    base = run(repo, "rev-parse", "main")
    run(repo, "checkout", "-q", "-b", "chore/move", "main")
    run(repo, "mv", "src/app.py", "src/application.py")
    run(repo, "rm", "-q", "docs/a.md")
    run(repo, "commit", "-q", "-m", "move")
    head = run(repo, "rev-parse", "HEAD")
    status, text = mod.pr_guard("main", "main", base, head, [])
    assert status == 0
    assert "No application, test, workflow" in text


def test_pr_guard_warns_but_passes_when_base_is_not_main(repo, capsys):
    mod = load_module()
    base = run(repo, "rev-parse", "main")
    head = branch(repo, "feature/stacked", {"src/more.py": "m\n"})
    status, text = mod.pr_guard("main", "feature/parent", base, head, [])
    assert status == 0
    assert "targets `feature/parent`" in text
    assert "::warning::" in capsys.readouterr().out


def test_cli_rejects_labels_that_are_not_a_string_list(repo):
    mod = load_module()
    base = run(repo, "rev-parse", "main")
    with pytest.raises(SystemExit):
        mod.main(["pr-guard", "--base-ref", "main", "--base-sha", base,
                  "--head-sha", base, "--labels-json", json.dumps({"x": 1})])


def test_workflow_is_read_only_pinned_and_passes_values_through_env():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "permissions:\n  contents: read\n" in text
    assert "pull_request_target" not in text
    assert "persist-credentials: false" in text
    for line in text.splitlines():
        if "uses:" in line:
            ref = line.split("@", 1)[1].split()[0]
            assert len(ref) == 40, line
    run_blocks = [b for b in text.split("run: |")[1:]]
    for block in run_blocks:
        body = block.split("\n      - ", 1)[0]
        assert "${{" not in body
