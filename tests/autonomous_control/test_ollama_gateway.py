from __future__ import annotations

import json
from urllib.error import URLError

import pytest

from autonomous_control import ollama_gateway as gateway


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


def valid_evidence():
    return [{
        "evidence_id": "LOG-0001",
        "source": "failed_job_log",
        "line_number": 18,
        "text": "E   AssertionError: expected 200, got 500",
    }]


def valid_triage():
    return {
        "classification": "application_error",
        "severity": "high",
        "observed_facts": ["pytest observed HTTP 500"],
        "root_cause_status": "unverified",
        "root_cause_hypotheses": [{"hypothesis": "handler raised an exception", "evidence_ids": ["LOG-0001"]}],
        "supporting_evidence": [{"evidence_id": "LOG-0001", "quote": "expected 200, got 500"}],
        "missing_evidence": ["server traceback"],
        "recommended_actions": ["inspect the corresponding server log"],
        "repair_authorized": False,
    }


def valid_rca():
    return {
        "primary_hypothesis": "The endpoint handler raised an unhandled exception.",
        "causal_mechanism": "The handler failed before returning the expected response.",
        "alternative_hypotheses": ["The test fixture supplied invalid input."],
        "supporting_evidence": [{"evidence_id": "LOG-0001", "quote": "expected 200, got 500"}],
        "contradictory_evidence": [],
        "verification_plan": ["Obtain the server traceback.", "Reproduce with the exact request."],
        "confidence": "moderate",
        "root_cause_status": "unverified",
    }


def test_evidence_accepts_minimal_valid_record():
    assert gateway.validate_evidence(valid_evidence()) == valid_evidence()


@pytest.mark.parametrize("mutate", [
    lambda x: x.update(source="arbitrary_file"),
    lambda x: x.update(evidence_id="invented"),
    lambda x: x.update(line_number=True),
    lambda x: x.update(text=""),
    lambda x: x.update(unexpected="field"),
])
def test_evidence_rejects_out_of_contract_records(mutate):
    item = valid_evidence()[0]
    mutate(item)
    with pytest.raises(gateway.GatewayError):
        gateway.validate_evidence([item])


def test_evidence_rejects_duplicate_ids_and_total_overflow():
    duplicate = valid_evidence() * 2
    with pytest.raises(gateway.GatewayError, match="duplicate"):
        gateway.validate_evidence(duplicate)
    oversized = [
        {"evidence_id": f"LOG-{i:04d}", "source": "failed_job_log",
         "line_number": i + 1, "text": "x" * 1_000}
        for i in range(40)
    ]
    with pytest.raises(gateway.GatewayError, match="total"):
        gateway.validate_evidence(oversized)


def test_json_extractor_accepts_plain_fenced_and_prose_wrapped_json():
    expected = {"classification": "unknown"}
    assert gateway.extract_json_object(json.dumps(expected)) == expected
    assert gateway.extract_json_object("```json\n" + json.dumps(expected) + "\n```") == expected
    assert gateway.extract_json_object("prefix " + json.dumps(expected) + " suffix") == expected


@pytest.mark.parametrize("value", ["", "not json", "[1,2]", "{bad}"])
def test_json_extractor_rejects_invalid_or_non_object_json(value):
    assert gateway.extract_json_object(value) is None


def test_triage_contract_accepts_evidence_linked_output():
    result = gateway.validate_triage_result(valid_triage(), {"LOG-0001"})
    assert result["repair_authorized"] is False


def test_triage_contract_rejects_fabricated_evidence_and_repair_authorization():
    fabricated = valid_triage()
    fabricated["supporting_evidence"] = [{"evidence_id": "LOG-9999"}]
    with pytest.raises(gateway.GatewayError, match="not present"):
        gateway.validate_triage_result(fabricated, {"LOG-0001"})
    unsafe = valid_triage()
    unsafe["repair_authorized"] = True
    with pytest.raises(gateway.GatewayError, match="authorize repair"):
        gateway.validate_triage_result(unsafe, {"LOG-0001"})


def test_rca_contract_accepts_evidence_linked_hypothesis():
    assert gateway.validate_rca_result(valid_rca(), {"LOG-0001"})["confidence"] == "moderate"


def test_rca_contract_rejects_fabricated_evidence_id():
    result = valid_rca()
    result["contradictory_evidence"] = [{"evidence_id": "EVID-FAKE"}]
    with pytest.raises(gateway.GatewayError, match="not present"):
        gateway.validate_rca_result(result, {"LOG-0001"})


def test_run_triage_records_model_digests_and_keeps_repair_disabled(monkeypatch):
    monkeypatch.setattr(gateway, "ollama_tags", lambda: {
        gateway.TRIAGE_MODEL: "sha256-triage",
        gateway.RCA_MODEL: "sha256-rca",
    })

    def fake_chat(model, prompt, evidence):
        if model == gateway.TRIAGE_MODEL:
            return valid_triage(), {"elapsed_ms": 10, "content_chars": 200}
        return valid_rca(), {"elapsed_ms": 12, "content_chars": 250}

    monkeypatch.setattr(gateway, "ollama_chat", fake_chat)
    result = gateway.run_triage(valid_event(), valid_evidence())
    assert result["status"] == "ok"
    assert result["models"]["triage"]["model_digest"] == "sha256-triage"
    assert result["models"]["rca"]["model_digest"] == "sha256-rca"
    assert result["repair_authorized"] is False
    assert result["source_sha"] == "a" * 40


def test_run_triage_reports_ollama_unavailable_without_claiming_success(monkeypatch):
    def offline():
        raise URLError("offline")
    monkeypatch.setattr(gateway, "ollama_tags", offline)
    result = gateway.run_triage(valid_event(), valid_evidence())
    assert result["status"] == "unavailable"
    assert result["repair_authorized"] is False
    assert result["models"]["triage"]["status"] == "unavailable"


def test_health_endpoint_does_not_disclose_models_or_secrets():
    import threading
    from urllib.request import urlopen

    server = gateway.GatewayServer(("127.0.0.1", 0), gateway.Handler, "x" * 40)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urlopen(f"http://127.0.0.1:{server.server_port}/health", timeout=3) as response:
            body = json.loads(response.read())
        assert body == {
            "status": "ok",
            "service": "ollama-gateway",
            "version": gateway.GATEWAY_VERSION,
        }
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_post_requires_bearer_authentication():
    import threading
    from urllib.error import HTTPError
    from urllib.request import Request, urlopen

    server = gateway.GatewayServer(("127.0.0.1", 0), gateway.Handler, "x" * 40)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        req = Request(
            f"http://127.0.0.1:{server.server_port}/v1/triage",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(HTTPError) as exc:
            urlopen(req, timeout=3)
        assert exc.value.code == 401
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
