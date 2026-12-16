"""Unit tests for the CI failure debugger's pure logic (classification, sanitizing, rendering).

Run with:  python -m pytest -q .github/ci
"""
import importlib.util
import pathlib
import sys

import pytest

_spec = importlib.util.spec_from_file_location(
    "failure_debugger", pathlib.Path(__file__).with_name("failure_debugger.py"))
fd = importlib.util.module_from_spec(_spec)
sys.modules["failure_debugger"] = fd
_spec.loader.exec_module(fd)


def job(name="Focused tests", steps=(("Run focused causal suite", "failure"),), runner="GitHub Actions 1", ann=()):
    return {"name": name, "runner_name": runner, "conclusion": "failure", "html_url": "https://x/job/1",
            "steps": [{"name": n, "conclusion": c} for n, c in steps], "annotations": list(ann)}


PRODUCT_LOG = """
2026-12-10T01:00:00.0Z ____________ test_mixed_direction_abstains ____________
2026-12-10T01:00:00.0Z
2026-12-10T01:00:00.0Z     def test_mixed_direction_abstains():
2026-12-10T01:00:00.0Z >       assert rank(props).abstained is True
2026-12-10T01:00:00.0Z tests/test_ranker.py:42: in test_mixed_direction_abstains
2026-12-10T01:00:00.0Z src/sycophancy_search/ranker.py:120: AssertionError
2026-12-10T01:00:00.0Z E       AssertionError: assert False is True
2026-12-10T01:00:00.0Z =========================== short test summary info ============================
2026-12-10T01:00:00.0Z FAILED tests/test_ranker.py::test_mixed_direction_abstains - AssertionError: assert False is True
2026-12-10T01:00:00.0Z 1 failed, 70 passed in 0.9s
"""

ASSERT_IN_TEST_LOG = """
____________ test_qa_selftest_synthetic_failure ____________
    def test_qa_selftest_synthetic_failure():
>       assert compute() == 3
E       AssertionError: deliberate synthetic failure for the CI self-test
tests/test_qa_selftest_synthetic.py:5: AssertionError
FAILED tests/test_qa_selftest_synthetic.py::test_qa_selftest_synthetic_failure - AssertionError: deliberate synthetic failure for the CI self-test
"""

TEST_DEFECT_LOG = """
==================================== ERRORS ====================================
_____________ ERROR at setup of test_rank_directional _____________
file /home/runner/work/Project/Project/tests/test_ranker.py, line 30
  def test_rank_directional(causal_corpus):
E       fixture 'causal_corpus' not found
tests/test_ranker.py:30
=========================== short test summary info ============================
ERROR tests/test_ranker.py::test_rank_directional
"""

SYNTAX_IN_TEST_LOG = """
_____________ ERROR collecting tests/test_engine.py _____________
tests/test_engine.py:12: in <module>
    expected = build_expectd()
E   NameError: name 'build_expectd' is not defined
ERROR tests/test_engine.py - NameError: name 'build_expectd' is not defined
"""


def test_product_code_defect_when_frame_in_src():
    r = fd.classify([job()], {"Focused tests": PRODUCT_LOG})
    assert r.category == "product_code_defect"
    assert "tests/test_ranker.py::test_mixed_direction_abstains" in r.failing_tests


def test_deliberate_synthetic_assertion_is_not_product_defect_or_retryable():
    r = fd.classify([job()], {"Regression": ASSERT_IN_TEST_LOG})
    assert r.category == "synthetic_test_failure"
    assert "no retry or repair" in r.rationale


def test_synthetic_failure_dominates_network_signature_in_same_job():
    log = ASSERT_IN_TEST_LOG + "\\nrequests.exceptions.ConnectionError: Connection reset by peer"
    r = fd.classify([job()], {"Regression": log})
    assert r.category == "synthetic_test_failure"


def test_synthetic_failure_dominates_transient_job_in_aggregate():
    jobs = [job(name="Regression"), job(name="Install", steps=(("Install dependencies", "failure"),))]
    logs = {"Regression": ASSERT_IN_TEST_LOG, "Install": "Connection reset by peer"}
    r = fd.classify_run(jobs, logs)
    assert r.category == "synthetic_test_failure"


def test_collection_error_is_test_defect():
    r = fd.classify([job()], {"Focused tests": TEST_DEFECT_LOG})
    assert r.category == "test_defect"


def test_name_error_in_test_module_is_test_defect():
    r = fd.classify([job()], {"Focused tests": SYNTAX_IN_TEST_LOG})
    assert r.category == "test_defect"


def test_missing_third_party_module_is_dependency():
    log = "ERROR tests/test_fulltext.py - ModuleNotFoundError: No module named 'fitz'"
    r = fd.classify([job()], {"Focused tests": log})
    assert r.category == "dependency_environment"


def test_transient_network_signature():
    log = "pip install ...\nERROR: Could not install packages due to an OSError: Connection reset by peer"
    r = fd.classify([job(steps=(("Install dependencies", "failure"),))], {"Focused tests": log})
    assert r.category == "infrastructure_transient"


def test_runner_setup_only_failure_is_transient():
    r = fd.classify([job(steps=(("Set up job", "failure"),))], {"Focused tests": ""})
    assert r.category == "infrastructure_transient"


def test_billing_block_is_configuration():
    j = job(steps=(), runner=None, ann=("The job was not started because recent account payments have failed "
                                         "or your spending limit needs to be increased.",))
    r = fd.classify([j], {})
    assert r.category == "configuration_permission"


def test_no_runner_no_steps_is_configuration():
    r = fd.classify([job(steps=(), runner=None)], {})
    assert r.category == "configuration_permission"


def test_permission_error():
    r = fd.classify([job(steps=(("Open PR", "failure"),))],
                    {"Focused tests": "HttpError: Resource not accessible by integration"})
    assert r.category == "configuration_permission"


def test_dependency_resolution():
    log = "ERROR: Could not find a version that satisfies the requirement foo==9.9\nERROR: No matching distribution found for foo==9.9"
    r = fd.classify([job(steps=(("Install project", "failure"),))], {"Focused tests": log})
    assert r.category == "dependency_environment"


def test_pip_audit_vulnerability_is_dependency():
    r = fd.classify([job(steps=(("Audit dependencies", "failure"),))],
                    {"Focused tests": "Found 2 known vulnerabilities in 1 package"})
    assert r.category == "dependency_environment"


def test_missing_playwright_browser_is_environment():
    log = "playwright._impl._errors.Error: Executable doesn't exist at /home/runner/.cache/ms-playwright/chromium-1/chrome"
    r = fd.classify([job(steps=(("Run browser tests", "failure"),))], {"Focused tests": log})
    assert r.category == "dependency_environment"


def test_requests_connection_error_in_test_is_transient():
    log = ("FAILED tests/test_providers.py::test_live - requests.exceptions.ConnectionError: "
           "HTTPSConnectionPool(host='api.x', port=443): Max retries exceeded with url: /")
    r = fd.classify([job()], {"Focused tests": log})
    assert r.category == "infrastructure_transient"


def test_unclassified_when_nothing_matches():
    r = fd.classify([job(steps=(("Do something odd", "failure"),))], {"Focused tests": "boom"})
    assert r.category == "unclassified"


def test_no_jobs():
    assert fd.classify([], {}).category == "unclassified"


def test_sanitize_neutralizes_fences_mentions_ansi_and_secrets():
    raw = "\x1b[31mred\x1b[0m ``` @owner token ghp_" + "a" * 30 + " sk-ant-api03-" + "b" * 20
    out = fd.sanitize(raw)
    assert "```" not in out and "\x1b" not in out
    assert "@owner" not in out
    assert "ghp_" not in out and "sk-ant-" not in out
    assert "[REDACTED]" in out


def test_sanitize_truncates():
    assert len(fd.sanitize("x" * 50000, limit=1000)) < 1100


def test_render_contains_marker_sha_link_and_repro():
    run = {"id": 123, "name": "Causal Engine Autonomous QA", "html_url": "https://g/r/actions/runs/123",
           "head_sha": "a" * 40, "head_branch": "feature/x", "event": "push", "conclusion": "failure",
           "path": ".github/workflows/causal-engine-autonomous-qa.yml"}
    r = fd.classify([job()], {"Focused tests": PRODUCT_LOG})
    body = fd.render_incident(run, 1, [job()], {"Focused tests": PRODUCT_LOG}, r, "recorded", "https://github.com", "o/r")
    assert fd.marker(123) in body
    assert "https://github.com/o/r/commit/" + "a" * 40 in body
    assert "pytest -q tests/test_ranker.py::test_mixed_direction_abstains" in body
    assert body.count("```text") == 1


def test_markers_are_unique_per_run():
    assert fd.marker(1) != fd.marker(11)
    assert fd.marker(1) not in fd.marker(11)


def test_transient_job_does_not_mask_product_defect_in_another_job():
    jobs = [job(name="Regression 3.12"), job(name="Browser", steps=(("Run browser tests", "failure"),))]
    logs = {"Regression 3.12": PRODUCT_LOG,
            "Browser": "requests.exceptions.ConnectionError: Connection reset by peer"}
    r = fd.classify_run(jobs, logs)
    assert r.category == "product_code_defect"
    assert "Browser: infrastructure_transient" in r.rationale


def test_all_jobs_transient_is_transient():
    jobs = [job(name="A", steps=(("Set up job", "failure"),)), job(name="B", steps=(("Checkout", "failure"),))]
    assert fd.classify_run(jobs, {"A": "", "B": ""}).category == "infrastructure_transient"


def test_configuration_dominates():
    jobs = [job(name="A"), job(name="B", steps=(), runner=None)]
    assert fd.classify_run(jobs, {"A": PRODUCT_LOG, "B": ""}).category == "configuration_permission"


def test_echoed_install_commands_do_not_look_like_dependency_failures():
    # Whole-job logs echo setup commands; only real error signatures may count.
    log = ("##[group]Run python -m playwright install --with-deps chromium\n"
           "python -m pip install -e '.[app,test]'\nSuccessfully installed streamlit-1.68.0\n" + PRODUCT_LOG)
    r = fd.classify([job(steps=(("Run browser end-to-end suite", "failure"),))], {"Focused tests": log})
    assert r.category == "product_code_defect"


# Restored from main (a4ff620): a genuine assertion failure in an ordinary test,
# with no synthetic self-test marker, must still be treated as a product defect.
REAL_ASSERT_IN_TEST_LOG = """
____________ test_qa_selftest_synthetic_failure ____________
    def test_qa_selftest_synthetic_failure():
>       assert compute() == 3
E       assert 2 == 3
tests/test_qa_selftest.py:5: AssertionError
FAILED tests/test_qa_selftest.py::test_qa_selftest_synthetic_failure - assert 2 == 3
"""



def test_assertion_failure_in_test_is_product_behaviour_not_test_defect():
    # An assertion about behaviour failing means the product diverged from the contract.
    r = fd.classify([job()], {"Focused tests": REAL_ASSERT_IN_TEST_LOG})
    assert r.category == "product_code_defect"


# Ported from #43 (19faf12): fault-injection fixtures raise network-shaped errors on
# purpose; they must never be mistaken for an outage and consume the retry.
import pytest as _pytest


@_pytest.mark.parametrize("kind", ["persistent", "transient"])
def test_synthetic_connection_reset_fixture_is_not_infrastructure(kind):
    log = f"""FAILED tests/test_qa_selftest_persistent.py::test_qa_selftest_persistent_network_reset
E       ConnectionResetError: [Errno 104] Connection reset by peer (synthetic {kind} failure for CI self-test)
"""
    r = fd.classify([job()], {"Full regression": log})
    assert r.category == "synthetic_test_failure"
    assert "no retry" in r.rationale


def test_real_connection_reset_is_still_transient():
    log = "E       ConnectionResetError: [Errno 104] Connection reset by peer\n"
    r = fd.classify([job()], {"Full regression": log})
    assert r.category == "infrastructure_transient"


def test_failure_fingerprint_is_stable_across_timestamps_and_line_numbers():
    result = fd.classify([job()], {"Focused tests": PRODUCT_LOG})
    first = fd.failure_fingerprint(result, {
        "Focused tests": "2026-12-14T10:00:00Z FAILED tests/test_x.py::test_x\nsrc/a.py:42: AssertionError"
    })
    second = fd.failure_fingerprint(result, {
        "Focused tests": "2026-12-15T11:30:00Z FAILED tests/test_x.py::test_x\nsrc/a.py:99: AssertionError"
    })
    assert first == second
    assert len(first) == 64


def test_failure_fingerprint_ignores_elapsed_time():
    # Seen live on Dec 15: seven runs of one failing test got seven fingerprints
    # because pytest's summary line carries the run's duration.
    result = fd.classify([job()], {"Focused tests": PRODUCT_LOG})
    line = "FAILED test_benchmark.py::test_empty - AssertionError: assert nan == 0.0\n"
    first = fd.failure_fingerprint(result, {
        "unit-regression": "2026-12-15T18:04:00.5657764Z " + line
        + "2026-12-15T18:04:00.5664925Z 1 failed, 14 passed, 2 warnings in 1.43s\n"
    })
    second = fd.failure_fingerprint(result, {
        "unit-regression": "2026-12-15T18:02:50.0032335Z " + line
        + "2026-12-15T18:02:50.0038623Z 1 failed, 14 passed, 2 warnings in 1.05s\n"
    })
    assert first == second
    slow_a = fd.failure_fingerprint(result, {"unit-regression": line + "1 failed in 65.20s (0:01:05)\n"})
    slow_b = fd.failure_fingerprint(result, {"unit-regression": line + "1 failed in 66.01s (0:01:06)\n"})
    assert slow_a == slow_b


def test_failure_fingerprint_still_counts_failures():
    result = fd.classify([job()], {"Focused tests": PRODUCT_LOG})
    one = fd.failure_fingerprint(result, {"t": "FAILED test_a.py::test_a\n1 failed, 14 passed in 1.43s"})
    two = fd.failure_fingerprint(result, {"t": "FAILED test_a.py::test_a\n2 failed, 13 passed in 1.43s"})
    assert one != two


def test_failure_fingerprint_changes_for_distinct_root_error():
    result = fd.classify([job()], {"Focused tests": PRODUCT_LOG})
    one = fd.failure_fingerprint(result, {"Focused tests": "FAILED tests/test_x.py::test_x\nAssertionError"})
    two = fd.failure_fingerprint(result, {"Focused tests": "FAILED tests/test_x.py::test_x\nModuleNotFoundError"})
    assert one != two


def _repair_run():
    return {
        "path": ".github/workflows/causal-engine-autonomous-qa.yml",
        "head_repository": {"full_name": "Gagan71-71/Project"},
        "head_branch": "feature/example",
        "event": "push",
        "conclusion": "failure",
        "head_sha": "a" * 40,
    }


def test_repair_attempt_budget_blocks_third_matching_fingerprint(monkeypatch):
    fingerprint = "f" * 64
    monkeypatch.setenv("ENABLE_CLAUDE_REPAIR", "true")
    monkeypatch.setenv("REPAIR_WORKFLOW", "causal-engine-repair-agent.yml")
    calls = 0

    def fake_gh(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return {"workflow_runs": [
                {"display_title": "Repair sha-one fingerprint-" + fingerprint},
                {"display_title": "Repair sha-two fingerprint-" + fingerprint},
            ]}
        return {"workflow_runs": []}

    monkeypatch.setattr(fd, "gh", fake_gh)
    reasons = fd.repair_block_reasons(
        "Gagan71-71/Project", _repair_run(), None, 3, fingerprint,
        ["tests/test_x.py::test_x"]
    )
    assert "maximum two repair attempts for this failure fingerprint reached" in reasons


def test_daily_repair_cap_is_independent_of_lifetime_fingerprint_budget(monkeypatch):
    fingerprint = "e" * 64
    monkeypatch.setenv("ENABLE_CLAUDE_REPAIR", "true")
    monkeypatch.setenv("REPAIR_WORKFLOW", "causal-engine-repair-agent.yml")
    calls = 0

    def fake_gh(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return {"workflow_runs": []}
        return {"workflow_runs": [{}, {}, {}]}

    monkeypatch.setattr(fd, "gh", fake_gh)
    reasons = fd.repair_block_reasons(
        "Gagan71-71/Project", _repair_run(), None, 3, fingerprint,
        ["tests/test_x.py::test_x"]
    )
    assert "daily repair cap of 3 reached" in reasons
    assert "maximum two repair attempts for this failure fingerprint reached" not in reasons


def test_timed_out_runs_are_not_eligible_for_source_repair(monkeypatch):
    monkeypatch.setenv("ENABLE_CLAUDE_REPAIR", "true")
    monkeypatch.setenv("REPAIR_WORKFLOW", "causal-engine-repair-agent.yml")
    monkeypatch.setattr(fd, "gh", lambda *args, **kwargs: {"workflow_runs": []})
    run = _repair_run()
    run["conclusion"] = "timed_out"
    reasons = fd.repair_block_reasons(
        "Gagan71-71/Project", run, None, 3, "d" * 64,
        ["tests/test_x.py::test_x"]
    )
    assert "only reproducible failed conclusions, not timeouts, are repair eligible" in reasons


def test_repair_history_lookup_failure_fails_closed(monkeypatch):
    monkeypatch.setenv("ENABLE_CLAUDE_REPAIR", "true")
    monkeypatch.setenv("REPAIR_WORKFLOW", "causal-engine-repair-agent.yml")
    monkeypatch.setattr(fd, "gh", lambda *args, **kwargs: None)
    reasons = fd.repair_block_reasons(
        "Gagan71-71/Project", _repair_run(), None, 3, "c" * 64,
        ["tests/test_x.py::test_x"]
    )
    assert "unable to verify lifetime repair history; refusing autonomous repair" in reasons


def test_daily_history_lookup_failure_fails_closed(monkeypatch):
    monkeypatch.setenv("ENABLE_CLAUDE_REPAIR", "true")
    monkeypatch.setenv("REPAIR_WORKFLOW", "causal-engine-repair-agent.yml")
    calls = 0

    def fake_gh(*args, **kwargs):
        nonlocal calls
        calls += 1
        return {"workflow_runs": []} if calls == 1 else None

    monkeypatch.setattr(fd, "gh", fake_gh)
    reasons = fd.repair_block_reasons(
        "Gagan71-71/Project", _repair_run(), None, 3, "b" * 64,
        ["tests/test_x.py::test_x"]
    )
    assert "unable to verify daily repair history; refusing autonomous repair" in reasons


def test_repair_blocked_when_failure_has_no_test_identifiers(monkeypatch):
    monkeypatch.setenv("ENABLE_CLAUDE_REPAIR", "true")
    monkeypatch.setenv("REPAIR_WORKFLOW", "causal-engine-repair-agent.yml")
    reasons = fd.repair_block_reasons(
        "Gagan71-71/Project", _repair_run(), None, 3, "a" * 64, []
    )
    assert "no deterministic failing test identifiers were recovered; refusing source repair" in reasons


def test_repair_pr_outcome_pass_keeps_draft_for_human_review(monkeypatch):
    calls = []
    def fake_gh(path, *args, **kwargs):
        calls.append((path, args, kwargs))
        if path.startswith("repos/Gagan71-71/Project/pulls?"):
            return [{"number": 91, "draft": True, "head": {"ref": "repair/claude-abcdef0-run-42"}}]
        return {"state": "open"}
    monkeypatch.setattr(fd, "gh", fake_gh)
    monkeypatch.setattr(fd, "ensure_labels", lambda *args, **kwargs: None)
    outcome = fd.reconcile_repair_pull_request(
        "Gagan71-71/Project",
        {"head_branch": "repair/claude-abcdef0-run-42", "head_sha": "a" * 40,
         "conclusion": "success", "run_attempt": 1},
        "QA passed",
    )
    assert "draft PR retained" in outcome
    assert any("/issues/91/labels" in call[0] for call in calls)
    assert any("/issues/91/comments" in call[0] for call in calls)
    assert not any("/pulls/91" in call[0] for call in calls)


def test_repair_pr_transient_failure_waits_for_one_retry(monkeypatch):
    calls = []
    def fake_gh(path, *args, **kwargs):
        calls.append((path, args, kwargs))
        if path.startswith("repos/Gagan71-71/Project/pulls?"):
            return [{"number": 92, "draft": True}]
        return {"state": "open"}
    monkeypatch.setattr(fd, "gh", fake_gh)
    monkeypatch.setattr(fd, "ensure_labels", lambda *args, **kwargs: None)
    outcome = fd.reconcile_repair_pull_request(
        "Gagan71-71/Project",
        {"head_branch": "repair/claude-abcdef1-run-43", "conclusion": "failure", "run_attempt": 1},
        "re-ran failed jobs once (transient retry 1 of 1)",
    )
    assert "retry pending" in outcome
    assert not any("/pulls/92" in call[0] for call in calls)
    assert not any("/git/refs/" in call[0] for call in calls)


def test_repair_pr_terminal_failure_closes_pr_then_deletes_branch(monkeypatch):
    calls = []
    def fake_gh(path, *args, **kwargs):
        calls.append((path, args, kwargs))
        if path.startswith("repos/Gagan71-71/Project/pulls?"):
            return [{"number": 93, "draft": True}]
        if path == "repos/Gagan71-71/Project/pulls/93":
            return {"state": "closed"}
        return {}
    monkeypatch.setattr(fd, "gh", fake_gh)
    monkeypatch.setattr(fd, "ensure_labels", lambda *args, **kwargs: None)
    outcome = fd.reconcile_repair_pull_request(
        "Gagan71-71/Project",
        {"head_branch": "repair/claude-abcdef2-run-44", "conclusion": "failure", "run_attempt": 2},
        "no retry: the single transient retry was already used",
    )
    assert "PR closed" in outcome
    close_index = next(i for i, call in enumerate(calls) if call[0].endswith("/pulls/93"))
    delete_index = next(i for i, call in enumerate(calls) if "/git/refs/heads/" in call[0])
    assert close_index < delete_index


def test_repair_pr_cleanup_fails_closed_if_close_not_confirmed(monkeypatch):
    def fake_gh(path, *args, **kwargs):
        if path.startswith("repos/Gagan71-71/Project/pulls?"):
            return [{"number": 94, "draft": True}]
        if path == "repos/Gagan71-71/Project/pulls/94":
            return {"state": "open"}
        return {}
    monkeypatch.setattr(fd, "gh", fake_gh)
    monkeypatch.setattr(fd, "ensure_labels", lambda *args, **kwargs: None)
    with pytest.raises(RuntimeError, match="branch retained"):
        fd.reconcile_repair_pull_request(
            "Gagan71-71/Project",
            {"head_branch": "repair/claude-abcdef3-run-45", "conclusion": "failure", "run_attempt": 2},
            "terminal failure",
        )
