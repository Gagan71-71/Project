"""Repair controller (simulation only): full state machine, limits and every rollback path."""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from autonomous_control import event_ledger, rca_contract, review_judge  # noqa: E402
from autonomous_control import repair_controller as rcx  # noqa: E402

DAY = 1_797_069_600  # 2026-12-12T10:00:00Z


def payload(run_id=5001, sha="a" * 40, branch="main", attempt=1):
    return {"action": "completed", "repository": {"full_name": "Gagan71-71/Project"},
            "workflow": {"id": 77, "name": "Causal Engine Autonomous QA",
                         "path": ".github/workflows/causal-engine-autonomous-qa.yml"},
            "workflow_run": {"head_repository": {"full_name": "Gagan71-71/Project"}, "id": run_id,
                             "workflow_id": 77, "run_attempt": attempt,
                             "path": ".github/workflows/causal-engine-autonomous-qa.yml",
                             "status": "completed", "conclusion": "failure", "head_branch": branch,
                             "head_sha": sha,
                             "html_url": f"https://github.com/Gagan71-71/Project/actions/runs/{run_id}",
                             "updated_at": "2026-12-12T10:00:00Z"}}


def make_patch(diff="+    return weights.get('weight', 1.0)\n", files=("src/sycophancy_search/scoring.py",)):
    return {"diff": diff, "changed_files": list(files), "patch_sha256": hashlib.sha256(diff.encode()).hexdigest()}


class Hooks:
    """Fake stage implementations; each knob makes one stage fail."""

    def __init__(self, **fail):
        self.fail = fail
        self.calls: list[str] = []
        self.review_decisions = list(fail.get("reviews", ["approve"]))

    def collect_evidence(self, payload):
        return [{"evidence_id": "LOG-0001", "text": "FAILED tests/test_scoring.py::test_weight - KeyError"},
                {"evidence_id": "LOG-0002", "text": "src/sycophancy_search/scoring.py:42: KeyError 'weight'"}]

    def extra_evidence(self, record):
        return [{"evidence_id": "EVID-FILE1", "kind": "file_inspection", "sha256": "3" * 64,
                 "path": "src/sycophancy_search/scoring.py"}]

    def _ident(self, record):
        return {"event_id": record["event_id"], "source_sha": record["event"]["head_sha"],
                "event_record_sha256": record["event_sha256"]}

    def triage(self, record):
        return {"schema": rca_contract.TRIAGE_SCHEMA, **self._ident(record),
                "classification": self.fail.get("classification", "product_code_defect"),
                "severity": "medium", "evidence_ids": ["LOG-0001"], "summary": "scoring KeyError"}

    def rca(self, record, triage):
        return {"schema": rca_contract.RCA_SCHEMA, **self._ident(record),
                "triage_ref": {"classification": triage["classification"],
                               "triage_sha256": rca_contract.triage_sha256(triage)},
                "observed_facts": [{"fact": "KeyError 'weight' in scoring", "evidence_ids": ["LOG-0002"]}],
                "primary_hypothesis": {"statement": "renamed config key", "evidence_ids": ["LOG-0002"]},
                "mechanism": "score() reads a key that the config no longer provides.",
                "alternatives": [{"hypothesis": "stale fixture", "status": "rejected", "reason": "fixture is current",
                                  "evidence_ids": ["LOG-0001"]}],
                "evidence": {"supporting": ["LOG-0001", "LOG-0002"], "contradicting": [], "missing": []},
                "confidence": {"level": "moderate", "rationale": "traceback and inspected file agree"},
                "verification_plan": [{"order": 1, "step": "rerun the test", "expected_observation": "KeyError"}],
                "recommended_action": {"action": self.fail.get("action", "repair_candidate"), "rationale": "small"},
                "claims": [{"type": "inspected_file", "target": "src/sycophancy_search/scoring.py",
                            "evidence_id": "EVID-FILE1"}]}

    def failing_tests(self, record):
        return ["tests/test_scoring.py::test_weight"]

    def reproduce(self, record, failing):
        self.calls.append("reproduce")
        return {"ok": True, "reproduced": not self.fail.get("no_repro"), "source_sha": record["event"]["head_sha"],
                "evidence_id": "EVID-REPRO"}

    def patch(self, record, rca):
        self.calls.append("patch")
        return self.fail.get("patch") or make_patch()

    def _stage(self, name):
        self.calls.append(name)
        return {"ok": name not in self.fail.get("failing", ()), "detail": f"{name} result"}

    def static_checks(self, patch):
        return self._stage("static_checks")

    def focused_tests(self, patch):
        return self._stage("focused_tests")

    def full_regression(self, patch):
        return self._stage("full_regression")

    def security(self, patch):
        return self._stage("security")

    def correct(self, patch, decision):
        self.calls.append("correct")
        return make_patch(diff="+    return weights.get('weight', 1.0)  # corrected\n")

    def review_backends(self):
        decision = self.review_decisions.pop(0) if self.review_decisions else "approve"

        def claude(request):
            raise review_judge.BackendAuthFailed("subscription token refused")

        def ollama(request):
            if decision == "unavailable":
                raise review_judge.BackendUnavailable("gateway offline")
            verdict = {"approve": "ready_for_merge", "request_changes": "needs_changes",
                       "reject": "human_intervention_required"}[decision]
            return {"schema_version": 1, "task_id": request["task_id"], "base_sha": request["source_sha"],
                    "patch_sha256": request["patch_sha256"], "verdict": verdict, "confidence": "high",
                    "criteria": [{"criterion": c, "satisfied": verdict == "ready_for_merge",
                                  "evidence_refs": ["E-regression_tests", "LOG-0001"]}
                                 for c in request["acceptance_criteria"]],
                    "findings": [], "rejected_claims": [],
                    "reasons": "Reviewed the bounded patch against the reproduction and the test evidence.",
                    "reviewed_files": request["changed_files"],
                    "security_review": "Patch stays inside the repair allowlist; no secrets or network use.",
                    "unrelated_impact": False}
        return [("claude", claude), ("ollama", ollama)]

    def publish_draft_pr(self, branch, patch):
        self.calls.append("publish")
        if self.fail.get("publish") == "raise":
            raise RuntimeError("GitHub API 502")
        number = 41
        if self.fail.get("publish") == "raise_after_create":
            self.effects.record_pr(branch, number)
            raise RuntimeError("timeout after PR creation")
        self.effects.record_pr(branch, number)
        return {"number": number, "url": f"https://github.com/Gagan71-71/Project/pull/{number}",
                "draft": self.fail.get("publish") != "not_draft"}

    def post_publication_qa(self, pr):
        self.calls.append("post_publication_qa")
        return {"ok": not self.fail.get("post_qa_fails"), "detail": "QA on repair branch"}


@pytest.fixture
def env(tmp_path):
    def build(hooks=None, budget=None, close_pr_works=True):
        hooks = hooks or Hooks()
        effects = rcx.SimulatedEffects(close_pr_works=close_pr_works)
        hooks.effects = effects
        ledger = event_ledger.LocalEventLedger(tmp_path / "ledger",
                                               workflow_allowlist={".github/workflows/causal-engine-autonomous-qa.yml":
                                                                   "Causal Engine Autonomous QA"})
        outbox = {"schema": "project.notification-outbox/v1", "items": []}
        controller = rcx.RepairController(hooks=hooks, ledger=ledger, budget=budget or rcx.RepairBudget(),
                                          effects=effects, outbox=outbox, notify_targets=[9], env={})
        return controller, hooks, effects, outbox
    return build


def stages(result):
    return [(e["stage"], e["status"]) for e in result["timeline"]]


def test_happy_path_runs_every_stage_in_order_and_ends_as_a_draft_pr(env):
    controller, hooks, effects, outbox = env()
    result = controller.run(payload(), now=DAY)
    assert result["status"] == "draft_pr_ready"
    assert [s for s, _ in stages(result)] == list(rcx.STAGES)
    assert result["pr"]["draft"] is True and result["merge_authorized"] is False
    assert result["deploy_authorized"] is False and result["simulation"] is True
    assert not any("merge" in a[0] or "deploy" in a[0] for a in effects.actions)
    assert hooks.calls.index("reproduce") < hooks.calls.index("patch")
    (note,) = outbox["items"]
    assert note["kind"] == "pr_ready" and note["payload"]["merge_recommendation"] == "human_review_recommended"
    assert note["payload"]["source_sha"] == "a" * 40


def test_review_changes_lead_to_correct_then_re_qa(env):
    controller, hooks, _, _ = env(Hooks(reviews=["request_changes", "approve"]))
    result = controller.run(payload(), now=DAY)
    assert result["status"] == "draft_pr_ready"
    assert ("correct", "passed") in stages(result) and ("re_qa", "passed") in stages(result)
    assert hooks.calls.count("focused_tests") == 2


@pytest.mark.parametrize("hooks_kwargs, kind, expected_actions", [
    ({"patch": make_patch(files=(".github/workflows/x.yml",))}, "patch_failure", ["discard_patch", "delete_branch"]),
    ({"patch": make_patch(diff="+@pytest.mark.skip\n", files=("tests/test_a.py",))}, "patch_failure",
     ["discard_patch", "delete_branch"]),
    ({"patch": make_patch(diff="+    return weights.get('weight', 1.0)   \n")}, "patch_failure",
     ["discard_patch", "delete_branch"]),
    ({"patch": make_patch(diff="+<<<<<<< HEAD\n+    return 1.0\n")}, "patch_failure",
     ["discard_patch", "delete_branch"]),
    ({"failing": ("static_checks",)}, "regression_failure", ["discard_patch", "delete_branch"]),
    ({"failing": ("focused_tests",)}, "regression_failure", ["discard_patch", "delete_branch"]),
    ({"failing": ("full_regression",)}, "regression_failure", ["discard_patch", "delete_branch"]),
    ({"failing": ("security",)}, "security_failure", ["discard_patch", "delete_branch"]),
    ({"reviews": ["reject"]}, "review_rejection", ["discard_patch", "delete_branch"]),
    ({"reviews": ["unavailable"]}, "review_rejection", ["discard_patch", "delete_branch"]),
    ({"reviews": ["request_changes", "reject"]}, "review_rejection", ["discard_patch", "delete_branch"]),
    ({"publish": "raise"}, "pr_publication_failure", ["delete_orphan_branch"]),
    ({"publish": "raise_after_create"}, "pr_publication_failure", ["retain_branch_pr_exists"]),
    ({"publish": "not_draft"}, "post_publication_qa_failure", ["close_draft_pr", "delete_branch"]),
    ({"post_qa_fails": True}, "post_publication_qa_failure", ["close_draft_pr", "delete_branch"]),
])
def test_every_rollback_path_undoes_what_the_attempt_created(env, hooks_kwargs, kind, expected_actions):
    controller, hooks, effects, outbox = env(Hooks(**hooks_kwargs))
    result = controller.run(payload(), now=DAY)
    assert result["status"] == "rolled_back" and result["rollback"]["kind"] == kind
    assert result["rollback"]["actions"] == expected_actions
    branch = result["branch"]
    if "retain_branch_pr_exists" not in expected_actions:
        assert branch not in effects.branches
    assert [i["kind"] for i in outbox["items"]] == ["terminal_failure"]
    assert controller.budget.data["attempts"][0]["status"] == f"rolled_back:{kind}"


def test_post_publication_close_failure_keeps_the_branch_and_asks_for_a_human(env):
    controller, _, effects, outbox = env(Hooks(post_qa_fails=True), close_pr_works=False)
    result = controller.run(payload(), now=DAY)
    assert result["rollback"]["actions"] == ["retain_branch_close_unconfirmed"]
    assert result["branch"] in effects.branches
    assert outbox["items"][0]["kind"] == "human_intervention"


def test_reproduction_is_required_before_any_patch(env):
    controller, hooks, effects, outbox = env(Hooks(no_repro=True))
    result = controller.run(payload(), now=DAY)
    assert result["status"] == "not_reproducible" and "patch" not in hooks.calls
    assert effects.actions == [] and outbox["items"][0]["kind"] == "human_intervention"


def test_two_attempts_per_fingerprint_then_escalation(env):
    budget = rcx.RepairBudget()
    for run_id, sha in ((6001, "b" * 40), (6002, "c" * 40)):
        controller, *_ = env(Hooks(failing=("focused_tests",)), budget=budget)
        assert controller.run(payload(run_id, sha), now=DAY)["status"] == "rolled_back"
    controller, hooks, _, outbox = env(budget=budget)
    result = controller.run(payload(6003, "d" * 40), now=DAY + 86_400)
    assert result["status"] == "ineligible" and "fingerprint" in " ".join(result["reasons"])
    assert "reproduce" not in hooks.calls and outbox["items"][-1]["kind"] == "human_intervention"


def test_one_repair_per_source_commit_and_one_active_per_branch(env):
    budget = rcx.RepairBudget()
    controller, *_ = env(budget=budget)
    assert controller.run(payload(7001), now=DAY)["status"] == "draft_pr_ready"
    controller, *_ = env(budget=budget)
    again = controller.run(payload(7002), now=DAY)                   # same SHA, new run
    assert "already attempted for this source commit" in " ".join(again["reasons"])
    busy = rcx.RepairBudget()
    busy.start(fingerprint="x", branch="main", source_sha="e" * 40, day="2026-12-12", event_id="e")
    controller, *_ = env(budget=busy)
    blocked = controller.run(payload(7003, "f" * 40), now=DAY)
    assert "another repair is active for this branch" in blocked["reasons"]


def test_at_most_three_repairs_per_day(env):
    budget = rcx.RepairBudget()
    for i in range(3):
        budget.start(fingerprint=f"fp{i}", branch=f"b{i}", source_sha=str(i) * 40, day="2026-12-12", event_id=str(i))
        budget.finish(budget.data["attempts"][-1]["id"], "draft_pr_ready")
    controller, *_ = env(budget=budget)
    result = controller.run(payload(8001, "9" * 40), now=DAY)
    assert "maximum three repair attempts per day reached" in result["reasons"]


def test_no_repair_of_repair_and_only_repairable_classes(env):
    controller, *_ = env()
    result = controller.run(payload(9001, branch="repair/claude-aaaa-run-1"), now=DAY)
    assert "repair branches cannot trigger another repair" in result["reasons"]
    controller, *_ = env(Hooks(classification="infrastructure_transient", action="rerun"))
    result = controller.run(payload(9002, "1" * 40), now=DAY)
    assert result["status"] == "ineligible" and any("not repairable" in r for r in result["reasons"])


def test_replayed_event_is_ignored(env):
    controller, *_ = env()
    assert controller.run(payload(9100), now=DAY)["status"] == "draft_pr_ready"
    controller2, hooks2, *_ = env()
    replay = controller2.run(payload(9100), now=DAY + 5, run_key="sim-2")
    assert replay["status"] == "ignored" and "replay" in str(replay["timeline"][-1]["detail"])


def test_live_mode_is_refused_even_if_the_repair_flag_is_set(env, monkeypatch):
    monkeypatch.setenv("ENABLE_CLAUDE_REPAIR", "true")
    controller, *_ = env()
    with pytest.raises(rcx.LiveRepairDisabled):
        rcx.RepairController(hooks=Hooks(), ledger=controller.ledger, budget=rcx.RepairBudget(),
                             effects=rcx.SimulatedEffects(), outbox={"items": []}, notify_targets=[1], mode="live")
    assert rcx.repair_flag_state()["live_repair"] is False
    assert rcx.repair_flag_state({}) == {"ENABLE_CLAUDE_REPAIR": "false", "honoured_by_controller": False,
                                          "live_repair": False}


def test_repair_workflow_keeps_claude_repair_disabled_by_default():
    text = (ROOT / ".github/workflows/causal-engine-repair-agent.yml").read_text(encoding="utf-8")
    assert "ENABLE_CLAUDE_REPAIR" in text and 'CODE_GATE: "false"' in text


def test_budget_is_durable_across_restarts(tmp_path):
    path = tmp_path / "budget.json"
    first = rcx.RepairBudget(path)
    first.start(fingerprint="fp", branch="main", source_sha="a" * 40, day="2026-12-12", event_id="e")
    second = rcx.RepairBudget(path)
    assert second.check(fingerprint="fp", branch="main", source_sha="a" * 40, day="2026-12-12") == [
        "another repair is active for this branch", "a repair was already attempted for this source commit"]


def test_the_review_uses_the_judge_policy_contract_and_its_gates():
    """The repair reviewer answers in judge_policy's verdict contract; the manifest carries
    the gates the attempt passed, so judge_policy's REQUIRED_GATES are all evidenced."""
    from autonomous_control import judge_policy
    record = {"evidence": [{"evidence_id": "LOG-0001"}, {"evidence_id": "LOG-0002"}]}
    manifest = rcx._review_manifest(record)
    assert all(manifest[f"E-{g}"]["status"] == "passed" for g in judge_policy.REQUIRED_GATES)
    assert manifest["LOG-0001"] == {"status": "info"}
    assert rcx._diff_check("+ok\n+++ b/file\n-removed  \n") == []
    assert rcx._diff_check("+trailing \n") == ["diff line 1: trailing whitespace"]
    assert rcx._diff_check("+=======\n") == ["diff line 1: conflict marker"]
