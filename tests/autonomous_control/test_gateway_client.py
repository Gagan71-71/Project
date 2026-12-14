from __future__ import annotations

import json
import hashlib
from urllib.error import HTTPError

import pytest

from autonomous_control import gateway_client as client


def valid_event():
    return {
        "schema_version": 1,
        "event_id": "Gagan71-71/Project:123456:1",
        "source_event": "workflow_run",
        "repository": "Gagan71-71/Project",
        "workflow_name": "Research Workspace CI",
        "workflow_path": ".github/workflows/research-workspace-ci.yml",
        "run_id": 123456,
        "run_attempt": 1,
        "status": "completed",
        "conclusion": "failure",
        "head_branch": "feature/example",
        "head_sha": "a" * 40,
        "html_url": "https://github.com/Gagan71-71/Project/actions/runs/123456",
        "completed_at": "2026-12-14T12:00:00Z",
    }


def test_redaction_removes_common_credentials():
    text = (
        "Authorization: Bearer abcdefghijklmnop "
        "ghp_abcdefghijklmnopqrstuvwxyz1234567890 "
        "sk-ant-abcdefghijklmnop123456 "
        "AWS AKIA1234567890ABCDEF "
        "api_key=supersecretvalue"
    )
    cleaned = client.redact(text)
    assert "abcdefghijklmnop" not in cleaned
    assert "ghp_" not in cleaned
    assert "sk-ant-" not in cleaned
    assert "AKIA" not in cleaned
    assert "supersecretvalue" not in cleaned


def test_extract_evidence_is_bounded_and_line_numbered():
    log = "\n".join(
        ["start", "step one", "pytest FAILED test_api.py::test_status", "E AssertionError: expected 200, got 500", "end"]
    )
    evidence = client.extract_evidence(log)
    assert evidence
    assert evidence[0]["evidence_id"] == "LOG-0001"
    assert all(item["source"] == "failed_job_log" for item in evidence)
    assert any("AssertionError" in item["text"] for item in evidence)
    assert all(len(item["text"]) <= client.MAX_EVIDENCE_TEXT for item in evidence)


def test_extract_evidence_redacts_secret_before_submission():
    log = "ERROR Authorization: Bearer abcdefghijklmnop"
    evidence = client.extract_evidence(log)
    assert evidence
    assert "abcdefghijklmnop" not in json.dumps(evidence)


@pytest.mark.parametrize("url", [
    "http://mac.tailnet.ts.net/v1/triage",
    "https://example.com/v1/triage",
    "https://mac.tailnet.ts.net:8443/v1/triage",
    "https://user:pass@mac.tailnet.ts.net/v1/triage",
    "https://mac.tailnet.ts.net/v1/triage?debug=1",
    "https://mac.tailnet.ts.net/other",
])
def test_gateway_url_rejects_non_tailnet_or_ambiguous_destinations(url):
    with pytest.raises(ValueError):
        client.validate_gateway_url(url)


def test_gateway_url_accepts_https_tailnet_destination():
    url = "https://mac.example-tailnet.ts.net/v1/triage"
    assert client.validate_gateway_url(url) == url


def test_call_gateway_rejects_short_token_before_network(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("network must not be called")
    monkeypatch.setattr(client, "build_opener", forbidden)
    with pytest.raises(ValueError, match="32 characters"):
        client.call_gateway(valid_event(), [], "https://mac.example.ts.net/v1/triage", "short")


def test_call_gateway_rejects_response_for_wrong_event(monkeypatch):
    class FakeResponse:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self, size=-1):
            return json.dumps({
                "schema_version": 1,
                "event_id": "other:1:1",
                "source_sha": "b" * 40,
                "status": "ok",
                "repair_authorized": False,
            }).encode()

    class FakeOpener:
        def open(self, request, timeout):
            return FakeResponse()

    monkeypatch.setattr(client, "build_opener", lambda *args: FakeOpener())
    with pytest.raises(ValueError, match="identity"):
        client.call_gateway(
            valid_event(),
            [{"evidence_id": "LOG-0001", "source": "failed_job_log", "line_number": 1, "text": "failure"}],
            "https://mac.example.ts.net/v1/triage",
            "x" * 40,
        )


def test_call_gateway_rejects_any_repair_authorization(monkeypatch):
    class FakeResponse:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self, size=-1):
            return json.dumps({
                "schema_version": 1,
                "event_id": valid_event()["event_id"],
                "source_sha": valid_event()["head_sha"],
                "status": "ok",
                "repair_authorized": True,
            }).encode()

    class FakeOpener:
        def open(self, request, timeout):
            return FakeResponse()

    monkeypatch.setattr(client, "build_opener", lambda *args: FakeOpener())
    with pytest.raises(ValueError, match="triage-only"):
        client.call_gateway(
            valid_event(),
            [{"evidence_id": "LOG-0001", "source": "failed_job_log", "line_number": 1, "text": "failure"}],
            "https://mac.example.ts.net/v1/triage",
            "x" * 40,
        )


def test_call_gateway_accepts_matching_triage_response(monkeypatch):
    class FakeResponse:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self, size=-1):
            return json.dumps({
                "schema_version": 1,
                "event_id": valid_event()["event_id"],
                "source_sha": valid_event()["head_sha"],
                "status": "partial",
                "repair_authorized": False,
                "evidence_sha256": hashlib.sha256(
                    json.dumps(
                        [{"evidence_id": "LOG-0001", "source": "failed_job_log",
                          "line_number": 1, "text": "failure"}],
                        sort_keys=True, separators=(",", ":"), ensure_ascii=False
                    ).encode("utf-8")
                ).hexdigest(),
                "models": {"triage": {"status": "ok"}, "rca": {"status": "unavailable"}},
            }).encode()

    class FakeOpener:
        def open(self, request, timeout):
            assert request.get_header("Authorization") == "Bearer " + "x" * 40
            assert timeout == 180
            return FakeResponse()

    monkeypatch.setattr(client, "build_opener", lambda *args: FakeOpener())
    result = client.call_gateway(
        valid_event(),
        [{"evidence_id": "LOG-0001", "source": "failed_job_log", "line_number": 1, "text": "failure"}],
        "https://mac.example.ts.net/v1/triage",
        "x" * 40,
    )
    assert result["status"] == "partial"
    assert result["worker_metadata"]["evidence_count"] == 1
    assert result["worker_metadata"]["evidence_ids"] == ["LOG-0001"]


def test_call_gateway_rejects_mismatched_evidence_digest(monkeypatch):
    class FakeResponse:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self, size=-1):
            return json.dumps({
                "schema_version": 1,
                "event_id": valid_event()["event_id"],
                "source_sha": valid_event()["head_sha"],
                "status": "partial",
                "repair_authorized": False,
                "evidence_sha256": "0" * 64,
            }).encode()

    class FakeOpener:
        def open(self, request, timeout):
            return FakeResponse()

    monkeypatch.setattr(client, "build_opener", lambda *args: FakeOpener())
    with pytest.raises(ValueError, match="evidence digest"):
        client.call_gateway(
            valid_event(),
            [{"evidence_id": "LOG-0001", "source": "failed_job_log", "line_number": 1, "text": "failure"}],
            "https://mac.example.ts.net/v1/triage",
            "x" * 40,
        )



def test_call_gateway_rejects_ok_status_without_both_verified_model_digests(monkeypatch):
    evidence = [{
        "evidence_id": "LOG-0001",
        "source": "failed_job_log",
        "line_number": 1,
        "text": "failure",
    }]
    payload = {
        "schema_version": 1,
        "event_id": valid_event()["event_id"],
        "source_sha": valid_event()["head_sha"],
        "status": "ok",
        "repair_authorized": False,
        "evidence_sha256": hashlib.sha256(
            json.dumps(evidence, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            .encode("utf-8")
        ).hexdigest(),
        "models": {
            "triage": {
                "status": "ok", "model": "engineering-triage:v4",
                "model_digest": "sha256-triage", "result": {"classification": "unknown"},
            },
            "rca": {
                "status": "ok", "model": "engineering-rca:v1",
                "model_digest": None, "result": {"primary_hypothesis": "hypothesis"},
            },
        },
    }

    class FakeResponse:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self, size=-1): return json.dumps(payload).encode()

    class FakeOpener:
        def open(self, request, timeout): return FakeResponse()

    monkeypatch.setattr(client, "build_opener", lambda *args: FakeOpener())
    with pytest.raises(ValueError, match="incomplete rca model evidence"):
        client.call_gateway(
            valid_event(), evidence, "https://mac.example.ts.net/v1/triage", "x" * 40
        )
