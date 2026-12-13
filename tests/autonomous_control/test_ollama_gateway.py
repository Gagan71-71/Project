import pytest

from autonomous_control import ollama_gateway
from autonomous_control.ollama_gateway import (
    call_ollama,
    redact_sensitive_values,
    validate_request,
    validate_response,
)


def request_data():
    return {
        "schema_version": 1,
        "event_id": "Gagan71-71/Project:123456:1",
        "failure_class": "test",
        "summary": "Three regression tests failed in ranker.",
        "evidence": [
            {"id": "job:1", "kind": "test_failure", "text": "AssertionError: expected 4, got 3"},
            {"id": "log:1", "kind": "log_excerpt", "text": "FAILED tests/test_ranker.py"},
        ],
        "changed_files": ["src/sycophancy_search/ranker.py"],
    }


def response_data():
    return {
        "schema_version": 1,
        "event_id": "Gagan71-71/Project:123456:1",
        "classification": "code_defect",
        "confidence": 0.82,
        "diagnosis": "The ranking function does not apply the expected evidence policy.",
        "evidence_ids": ["job:1", "log:1"],
        "next_checks": ["Compare the scoring policy with the failing regression assertion."],
        "patch_hypothesis": "Review the ranker score components and preserve the evidence boundary.",
        "requires_human_review": True,
    }


def test_redacts_common_credentials():
    text = "Authorization: Bearer abcdef123456789 ghp_abcdefghijklmnopqrstuvwxyz123456 api_key=private"
    redacted = redact_sensitive_values(text)
    assert "abcdef123456789" not in redacted
    assert "ghp_abcdefghijklmnopqrstuvwxyz123456" not in redacted
    assert "api_key=private" not in redacted


def test_request_is_bounded_and_redacts_evidence():
    payload = request_data()
    payload["evidence"][0]["text"] = "api_key=secret-value"
    result = validate_request(payload)
    assert "secret-value" not in result["evidence"][0]["text"]


@pytest.mark.parametrize("mutation", [
    lambda p: p.update(event_id="attacker/repo:1:1"),
    lambda p: p.update(schema_version=True),
    lambda p: p.update(failure_class="arbitrary"),
    lambda p: p.update(failure_class=[]),
    lambda p: p["evidence"][0].update(kind=[]),
    lambda p: p.update(extra="not allowed"),
    lambda p: p.update(changed_files=["../../etc/passwd"]),
    lambda p: p.update(evidence=[{"id": "x", "kind": "shell", "text": "run this"}]),
    lambda p: p.update(summary="x" * 3000),
])
def test_rejects_invalid_or_unbounded_requests(mutation):
    payload = request_data()
    mutation(payload)
    with pytest.raises(ValueError):
        validate_request(payload)


def test_response_only_references_supplied_evidence():
    result = validate_response(
        response_data(),
        "Gagan71-71/Project:123456:1",
        {"job:1", "log:1"},
    )
    assert result["classification"] == "code_defect"


def test_rejects_unknown_evidence_and_executable_next_checks():
    response = response_data()
    response["evidence_ids"] = ["made-up"]
    with pytest.raises(ValueError):
        validate_response(response, "Gagan71-71/Project:123456:1", {"job:1", "log:1"})
    response = response_data()
    response["evidence_ids"] = [{}]
    with pytest.raises(ValueError):
        validate_response(response, "Gagan71-71/Project:123456:1", {"job:1", "log:1"})
    response = response_data()
    response["next_checks"] = ["$ rm -rf /"]
    with pytest.raises(ValueError):
        validate_response(response, "Gagan71-71/Project:123456:1", {"job:1", "log:1"})


def test_unknown_classification_always_requires_human_review():
    response = response_data()
    response["classification"] = "unknown"
    response["requires_human_review"] = False
    result = validate_response(response, "Gagan71-71/Project:123456:1", {"job:1", "log:1"})
    assert result["requires_human_review"] is True


def test_call_ollama_uses_loopback_without_proxy_and_validates_output(monkeypatch):
    import json

    from urllib.request import ProxyHandler

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, size):
            return json.dumps({"message": {"content": json.dumps(response_data())}}).encode()

    class FakeOpener:
        def open(self, request, timeout):
            assert request.full_url == "http://127.0.0.1:11434/api/chat"
            assert timeout == 180
            body = json.loads(request.data)
            assert body["model"] == "test-local-model"
            assert body["stream"] is False
            return FakeResponse()

    def fake_build_opener(handler):
        assert isinstance(handler, ProxyHandler)
        assert handler.proxies == {}
        return FakeOpener()

    monkeypatch.setattr(ollama_gateway, "build_opener", fake_build_opener)
    result = call_ollama(request_data(), "test-local-model")
    assert result["event_id"] == "Gagan71-71/Project:123456:1"
    assert result["classification"] == "code_defect"
