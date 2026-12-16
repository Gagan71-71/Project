"""Concurrent writers to the autonomous-state branch never lose each other's changes."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from autonomous_control import cloud_supervisor as q  # noqa: E402
from autonomous_control import state_sync  # noqa: E402


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout


def make_clone(tmp_path, name, remote):
    clone = tmp_path / name
    subprocess.run(["git", "clone", "-q", str(remote), str(clone)], check=True)
    git(clone, "config", "user.email", "t@example.invalid"); git(clone, "config", "user.name", "t")
    return clone


def setup_remote(tmp_path):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    seed_repo = tmp_path / "seed"
    subprocess.run(["git", "init", "-q", "-b", "main", str(seed_repo)], check=True)
    git(seed_repo, "config", "user.email", "t@example.invalid"); git(seed_repo, "config", "user.name", "t")
    (seed_repo / "README").write_text("x\n")
    git(seed_repo, "add", "."); git(seed_repo, "commit", "-q", "-m", "init")
    git(seed_repo, "remote", "add", "origin", str(remote)); git(seed_repo, "push", "-q", "origin", "main")
    seed = tmp_path / "seed.json"
    seed.write_text(json.dumps({"schema_version": 1, "queue_id": "t", "tasks": [
        {"id": "CLOUD-001", "kind": "contract_ci", "status": "queued", "max_attempts": 2}]}))
    return remote, seed


def test_prepare_creates_branch_and_concurrent_mutations_both_land(tmp_path, monkeypatch):
    remote, seed = setup_remote(tmp_path)
    a, b = make_clone(tmp_path, "a", remote), make_clone(tmp_path, "b", remote)
    monkeypatch.chdir(a)
    state_a = state_sync.prepare_worktree(tmp_path / "wa", seed)
    monkeypatch.chdir(b)
    state_b = state_sync.prepare_worktree(tmp_path / "wb", seed)
    assert q.load(state_a)["tasks"][0]["id"] == "CLOUD-001"

    def set_title(title):
        def op(state):
            state["tasks"][0]["title"] = state["tasks"][0]["title"] + title
            state["revision"] += 1
            return title
        return op

    # Writer B is now behind after A pushes; B's push must fetch, re-apply and succeed.
    state_sync.mutate_state(state_a, set_title("+A"), message="a", sleep=lambda s: None)
    state_sync.mutate_state(state_b, set_title("+B"), message="b", sleep=lambda s: None)
    final = tmp_path / "check"
    subprocess.run(["git", "clone", "-q", "-b", state_sync.STATE_BRANCH, str(remote), str(final)], check=True)
    title = json.loads((final / "autonomous_control/runtime/queue.json").read_text())["tasks"][0]["title"]
    assert title.endswith("+A+B")


def test_no_op_mutation_does_not_commit(tmp_path, monkeypatch):
    remote, seed = setup_remote(tmp_path)
    a = make_clone(tmp_path, "a", remote)
    monkeypatch.chdir(a)
    state = state_sync.prepare_worktree(tmp_path / "wa", seed)
    before = git(remote, "rev-parse", state_sync.STATE_BRANCH)
    assert state_sync.mutate_state(state, lambda s: "nothing", message="noop") == "nothing"
    assert git(remote, "rev-parse", state_sync.STATE_BRANCH) == before
