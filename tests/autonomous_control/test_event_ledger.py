"""Immutable event records: exact SHA, allowlist, idempotency, replay, size, redaction,
integrity, restart recovery, failure classes and diagnosis binding."""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from autonomous_control import event_ledger as el  # noqa: E402
from autonomous_control.github_ledger import GitHubContentsLedger  # noqa: E402

SHA = "a" * 40
MAIN_HEAD = "f" * 40


def event(run_id=123456, attempt=1, conclusion="failure", **over):
    e = {"schema_version": 1, "event_id": f"Gagan71-71/Project:{run_id}:{attempt}",
         "source_event": "workflow_run", "repository": "Gagan71-71/Project",
         "workflow_name": "Research Workspace CI", "workflow_path": ".github/workflows/research-workspace-ci.yml",
         "run_id": run_id, "run_attempt": attempt, "status": "completed", "conclusion": conclusion,
         "head_branch": "feature/example", "head_sha": SHA,
         "html_url": f"https://github.com/Gagan71-71/Project/actions/runs/{run_id}",
         "completed_at": "2026-12-13T12:00:00Z"}
    e.update(over)
    return e


EVIDENCE = [{"evidence_id": "LOG-0001", "source": "failed_job_log", "line_number": 10,
             "text": "FAILED tests/test_x.py::test_y - AssertionError"},
            {"evidence_id": "LOG-0002", "source": "failed_job_log", "line_number": 11,
             "text": "src/sycophancy_search/x.py:42: AssertionError"}]


@pytest.fixture
def ledger(tmp_path):
    return el.LocalEventLedger(tmp_path / "ledger")


def test_record_keeps_the_exact_source_sha_and_hashes_the_stored_bytes(ledger):
    result = ledger.record(event(), evidence=EVIDENCE, now=1)
    record = result["record"]
    assert result["created"] and record["event"]["head_sha"] == SHA
    assert record["event_sha256"] == el.event_record_sha256(event())
    assert record["failure_class"] == "product_code_defect"
    assert el.assert_exact_source(record, SHA) == SHA
    for bad in ("main", "HEAD", MAIN_HEAD, SHA[:12]):
        with pytest.raises(el.EventLedgerError):
            el.assert_exact_source(record, bad)


def test_event_hash_matches_what_the_github_ledger_stores_and_reports():
    stored = {}

    class Response:
        def __init__(self, status, body):
            self.status, self._body = status, body

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return self._body

    def opener(request, timeout):
        if request.get_method() == "GET":
            if "content" not in stored:
                from urllib.error import HTTPError
                raise HTTPError(request.full_url, 404, "nf", {}, None)
            return Response(200, json.dumps({"content": stored["content"], "sha": "x"}).encode())
        stored["content"] = json.loads(request.data)["content"]
        return Response(201, json.dumps({"commit": {"sha": "c" * 40}}).encode())

    gh = GitHubContentsLedger("Gagan71-71/Project", "token", opener=opener)
    created = gh.record(event())
    assert created["content_sha256"] == el.event_record_sha256(event())
    assert base64.b64decode(stored["content"]) == el.canonical_event_bytes(event())
    assert gh.record(event())["content_sha256"] == created["content_sha256"]


@pytest.mark.parametrize("over, message", [
    ({"workflow_path": ".github/workflows/unknown.yml"}, "allowlisted"),
    ({"workflow_name": "Renamed CI"}, "allowlisted"),
    ({"repository": "attacker/fork"}, "invalid event"),
    ({"head_sha": "main"}, "invalid event"),
    ({"head_branch": "ghp_" + "A" * 36}, "credential"),
])
def test_repository_workflow_sha_and_credential_checks(ledger, over, message):
    with pytest.raises(el.EventLedgerError, match=message):
        ledger.record(event(**over))


def test_run_id_and_attempt_are_the_idempotency_identity(ledger):
    first = ledger.record(event(), evidence=EVIDENCE, now=1)
    again = ledger.record(event(), evidence=EVIDENCE, now=999)   # redelivery, later clock
    assert again["duplicate"] and again["record"]["record_sha256"] == first["record"]["record_sha256"]
    second_attempt = ledger.record(event(attempt=2), now=2)
    assert second_attempt["created"]
    with pytest.raises(el.LedgerConflict):
        ledger.record(event(conclusion="success"), now=3)
    with pytest.raises(el.LedgerConflict):
        ledger.record(event(), evidence=EVIDENCE[:1], now=4)


def test_payload_and_evidence_limits(ledger):
    with pytest.raises(el.EventLedgerError, match="at most"):
        ledger.record(event(), evidence=[{"evidence_id": f"LOG-{i:04d}", "text": "x"} for i in range(81)])
    with pytest.raises(el.EventLedgerError, match="unique"):
        ledger.record(event(), evidence=[EVIDENCE[0], EVIDENCE[0]])
    huge = [{"evidence_id": f"LOG-{i:04d}", "text": "y" * 5000} for i in range(60)]
    with pytest.raises(el.EventLedgerError, match="64 KiB"):
        ledger.record(event(), evidence=huge)


def test_secrets_in_evidence_are_redacted_before_storage(ledger, tmp_path):
    token = "ghp_" + "B" * 36
    record = ledger.record(event(), evidence=[{"evidence_id": "LOG-0001",
                                               "text": f"auth failed Bearer {token} sk-ant-{'k' * 20}"}])["record"]
    stored = (tmp_path / "ledger/records/123456-1.json").read_text()
    assert token not in stored and "sk-ant-kkkk" not in stored
    assert "REDACTED" in record["evidence"][0]["text"]


def test_tampering_is_detected_on_read(ledger, tmp_path):
    ledger.record(event(), evidence=EVIDENCE, now=1)
    path = tmp_path / "ledger/records/123456-1.json"
    data = json.loads(path.read_text())
    data["event"]["head_sha"] = MAIN_HEAD
    path.write_text(json.dumps(data))
    with pytest.raises(el.LedgerIntegrityError):
        ledger.get("Gagan71-71/Project:123456:1")


def test_replay_protection_and_resume_by_the_same_run(ledger):
    eid = ledger.record(event(), evidence=EVIDENCE, now=1)["record"]["event_id"]
    assert ledger.begin(eid, "triage", "run-1", now=100) == "new"
    with pytest.raises(el.ReplayRejected, match="another run"):
        ledger.begin(eid, "triage", "run-2", now=200)
    assert ledger.begin(eid, "triage", "run-1", now=300) == "resume"
    ledger.complete(eid, "triage", "run-1", result_sha256="d" * 64, now=400)
    with pytest.raises(el.ReplayRejected, match="already processed"):
        ledger.begin(eid, "triage", "run-1", now=500)
    assert ledger.begin(eid, "rca", "run-1", now=500) == "new"   # consumers are independent


def test_a_dead_worker_marker_can_be_taken_over_after_its_lease(ledger):
    eid = ledger.record(event(), now=1)["record"]["event_id"]
    ledger.begin(eid, "rca", "run-1", now=100, lease_seconds=60)
    assert ledger.begin(eid, "rca", "run-2", now=161) == "resume"
    with pytest.raises(el.ReplayRejected, match="holds"):
        ledger.complete(eid, "rca", "run-1", result_sha256="e" * 64)


def test_recovery_after_restart_verifies_records_and_lists_unfinished_work(tmp_path):
    first = el.LocalEventLedger(tmp_path / "ledger")
    eid = first.record(event(), evidence=EVIDENCE, now=1)["record"]["event_id"]
    first.record(event(run_id=777), now=2)
    first.begin(eid, "triage", "run-1", now=10)
    (tmp_path / "ledger/records/777-1.json").write_text("{not json")
    restarted = el.LocalEventLedger(tmp_path / "ledger")      # new process, same directory
    report = restarted.recover()
    assert report["records"] == [eid]
    assert report["corrupt"][0]["event_id"].endswith(":777:1")
    assert report["in_progress"] == [{"event_id": eid, "consumer": "triage", "run_key": "run-1",
                                      "expires_at": 10 + el.PROCESSING_LEASE_SECONDS}]
    assert restarted.begin(eid, "triage", "run-1", now=20) == "resume"


@pytest.mark.parametrize("conclusion, text, expected", [
    ("success", "", "none"),
    ("cancelled", "", "cancelled"),
    ("cancelled", "The job has exceeded the maximum execution time of 30m", "timeout"),
    ("timed_out", "", "timeout"),
    ("failure", "Error: Resource not accessible by integration", "configuration_permission"),
    ("failure", "curl: Could not resolve host: pypi.org", "infrastructure_transient"),
    ("failure", "ERROR: No matching distribution found for foo==9", "dependency_environment"),
    ("failure", "FAILED tests/test_a.py::test_b - assert 1 == 2", "test_defect"),
    ("failure", "FAILED tests/test_a.py::test_b\nsrc/pkg/mod.py:3: KeyError", "product_code_defect"),
    ("failure", "something odd", "unclassified"),
])
def test_failure_classification_is_deterministic(conclusion, text, expected):
    assert el.classify_failure(event(conclusion=conclusion), [text]) == expected


def test_a_diagnosis_must_reference_the_immutable_event_record(ledger):
    record = ledger.record(event(), evidence=EVIDENCE, now=1)["record"]
    good = {"event_id": record["event_id"], "source_sha": SHA,
            "event_record_sha256": record["event_sha256"], "cites": ["LOG-0001"]}
    bound = el.bind_diagnosis(record, good)
    assert bound["record_sha256"] == record["record_sha256"] and bound["cited_evidence"] == ["LOG-0001"]
    stored = ledger.get(record["event_id"])                    # re-read from disk, re-verified
    assert el.bind_diagnosis(stored, good)["event_record_sha256"] == record["event_sha256"]
    for change, message in [({"source_sha": MAIN_HEAD}, "differs"), ({"source_sha": "main"}, "not a ref"),
                            ({"event_record_sha256": "0" * 64}, "record hash"),
                            ({"event_id": "Gagan71-71/Project:1:1"}, "different event"),
                            ({"cites": ["LOG-9999"]}, "not in the record")]:
        with pytest.raises(el.EventLedgerError, match=message):
            el.bind_diagnosis(record, {**good, **change})
