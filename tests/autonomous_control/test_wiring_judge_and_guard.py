"""E-WIRING: task-spec scope in the guard, and the review chain + authoritative gates in judge-gate.

Both are calls of the existing ``engineering_pipeline`` CLI from the existing
workflow steps. Each can only make the outcome stricter; no flag that enables
repair, merge or deploy is touched.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_project_pipeline as pp  # noqa: E402

from autonomous_control import engineering_pipeline as ep  # noqa: E402

ENG_WF = ROOT / ".github/workflows/project-engineering-task.yml"


def _judged(tmp_path, *, outcome=None, judge=True, tamper=None):
    state, task_id = pp.prepare(tmp_path)
    repo, base, work, task_file, meta = pp.implement(tmp_path, state, task_id)
    task = json.loads(task_file.read_text())
    manifest = json.loads((work / "evidence-manifest.json").read_text())
    if judge:
        (work / "judge.json").write_text(json.dumps(pp.fixture_judge(task, meta, manifest)))
    if tamper:
        (work / tamper).write_text("rewritten after the manifest was recorded\n")
    args = ["judge-gate", "--task-json", task_file, "--out-dir", work, "--github-output", tmp_path / "o.txt"]
    if outcome is not None:
        args += ["--claude-outcome", outcome]
    assert pp.cli(*args) == 0
    return json.loads((work / "judge-result.json").read_text()), (tmp_path / "o.txt").read_text()


def test_approved_path_is_unchanged_and_records_the_review_chain(tmp_path):
    result, out = _judged(tmp_path, outcome="ok")
    assert result["approved"] is True and "approved=true" in out
    chain = result["review_chain"]
    assert chain["status"] == "reviewed" and chain["reviewer"] == "claude" and chain["decision"] == "approved"
    assert set(chain["gates"].values()) == {"passed"}
    assert chain["merge_authorized"] is False and chain["deploy_authorized"] is False


def test_missing_claude_verdict_falls_through_to_review_unavailable_never_a_pass(tmp_path):
    result, out = _judged(tmp_path, outcome="credential_missing", judge=False)
    assert result["approved"] is False and result["accepted_verdict"] == "insufficient_evidence"
    chain = result["review_chain"]
    assert chain["decision"] == "review_unavailable"
    assert [(a["backend"], a["status"]) for a in chain["attempts"]] == [("claude", "unavailable"),
                                                                       ("ollama", "unavailable")]
    assert "approved=false" in out


def test_refused_credential_is_auth_failed_not_a_review(tmp_path):
    result, _ = _judged(tmp_path, outcome="credential_invalid")
    assert result["review_chain"]["attempts"][0]["status"] == "auth_failed"
    assert result["approved"] is False


def test_tampered_retained_log_blocks_even_an_approving_judge(tmp_path):
    result, out = _judged(tmp_path, outcome="ok", tamper="regression.log")
    chain = result["review_chain"]
    assert chain["decision"] == "blocked" and "evidence_integrity: failed" in chain["authoritative_failures"]
    assert result["approved"] is False and result["accepted_verdict"] == "insufficient_evidence"
    assert any("authoritative deterministic gates failed" in o for o in result["policy_overrides"])
    assert "approved=false" in out


def test_guard_enforces_the_task_scope_and_budget(tmp_path):
    repo = pp.sandbox(tmp_path)
    (repo / "benchmark").mkdir()
    (repo / "benchmark" / "x.py").write_text("x = 1\n")
    (repo / "docs" / "new.md").write_text("new\n")
    task = {"id": "ENG-000000000001", "allowed_paths": ["docs/"],
            "resource_budget": {"max_attempts": 2, "max_runtime_seconds": 3600, "max_changed_files": 1,
                                "max_patch_bytes": 400_000}}
    (tmp_path / "task.json").write_text(json.dumps(task))
    out = tmp_path / "o.txt"
    assert pp.cli("guard", "--repo-dir", repo, "--out-dir", tmp_path / "w", "--task-json", tmp_path / "task.json",
                  "--github-output", out) == 0
    meta = json.loads((tmp_path / "w" / "patch-metadata.json").read_text())
    assert meta["ok"] is False and "ok=false" in out.read_text()
    assert "path outside the task's allowed paths: benchmark/x.py" in meta["problems"]
    assert any("task budget 1" in p for p in meta["problems"])
    # Without --task-json the global policy alone applies (old behaviour).
    repo2 = pp.sandbox(tmp_path, "r2")
    (repo2 / "docs" / "new.md").write_text("new\n")
    assert pp.cli("guard", "--repo-dir", repo2, "--out-dir", tmp_path / "w2") == 0
    assert json.loads((tmp_path / "w2" / "patch-metadata.json").read_text())["ok"] is True


def test_protected_paths_are_reported_once_as_protected(tmp_path):
    repo = pp.sandbox(tmp_path)
    (repo / ".github").mkdir()
    (repo / ".github" / "x.yml").write_text("a: 1\n")
    (tmp_path / "task.json").write_text(json.dumps({"id": "ENG-000000000002", "allowed_paths": ["docs/"]}))
    pp.cli("guard", "--repo-dir", repo, "--out-dir", tmp_path / "w", "--task-json", tmp_path / "task.json")
    problems = json.loads((tmp_path / "w" / "patch-metadata.json").read_text())["problems"]
    assert any("protected path" in p for p in problems)
    assert not any(p.startswith("path outside") and ".github/" in p for p in problems)


def test_brief_tells_the_agent_its_enforced_scope(tmp_path):
    task = {"id": "ENG-000000000003", "title": "t", "prompt": "p", "acceptance_criteria": ["a"],
            "submission": {"mode": "engineering"}, "allowed_paths": ["docs/", "tests/"],
            "resource_budget": {"max_changed_files": 7}}
    (tmp_path / "task.json").write_text(json.dumps(task))
    assert ep.main(["bundle", "--task-json", str(tmp_path / "task.json"), "--out-dir", str(tmp_path / "b")]) == 0
    brief = (tmp_path / "b" / "task.md").read_text()
    assert "Change only files under: `docs/`, `tests/`." in brief and "At most 7 changed files." in brief


def test_engineering_workflow_wires_scope_and_review_chain_without_new_secrets():
    text = ENG_WF.read_text(encoding="utf-8")
    assert '--task-json "$RUNNER_TEMP/task/task.json" --github-output "$GITHUB_OUTPUT"' in text
    assert "JUDGE_AGENT: ${{ steps.judge_outcome.outputs.agent }}" in text
    assert '--claude-outcome "$JUDGE_AGENT"' in text
    secrets = set(re.findall(r"secrets\.([A-Z_]+)", text))
    assert secrets == {"CLAUDE_CODE_OAUTH_TOKEN"}
    assert "ENABLE_CLAUDE_REPAIR" not in text and "auto-merge" not in text.lower()
