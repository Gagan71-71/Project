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
        "observed_facts": ["expected 200, got 500"],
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
    result["contradictory_evidence"] = [{
        "evidence_id": "EVID-FAKE", "quote": "not present in supplied evidence"
    }]
    with pytest.raises(gateway.GatewayError, match="not present"):
        gateway.validate_rca_result(result, {"LOG-0001"})


def test_run_triage_records_model_digests_and_keeps_repair_disabled(monkeypatch):
    monkeypatch.setattr(gateway, "ollama_tags", lambda: {
        gateway.TRIAGE_MODEL: "sha256-triage",
        gateway.RCA_MODEL: "sha256-rca",
    })

    def fake_chat(model, prompt, evidence, format_schema=None):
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



def test_rca_contract_rejects_missing_or_blank_analysis_fields():
    missing = valid_rca()
    del missing["causal_mechanism"]
    with pytest.raises(gateway.GatewayError, match="missing required fields"):
        gateway.validate_rca_result(missing, {"LOG-0001"})

    blank = valid_rca()
    blank["primary_hypothesis"] = "  "
    with pytest.raises(gateway.GatewayError, match="non-empty string"):
        gateway.validate_rca_result(blank, {"LOG-0001"})

    no_alternatives = valid_rca()
    no_alternatives["alternative_hypotheses"] = []
    with pytest.raises(gateway.GatewayError, match="alternative_hypotheses"):
        gateway.validate_rca_result(no_alternatives, {"LOG-0001"})


def test_rca_contract_requires_grounded_support_and_actionable_verification():
    no_support = valid_rca()
    no_support["supporting_evidence"] = []
    with pytest.raises(gateway.GatewayError, match="supporting_evidence"):
        gateway.validate_rca_result(no_support, {"LOG-0001"})

    malformed_quote = valid_rca()
    malformed_quote["supporting_evidence"] = [{"evidence_id": "LOG-0001", "quote": ""}]
    with pytest.raises(gateway.GatewayError, match="non-empty quote"):
        gateway.validate_rca_result(malformed_quote, {"LOG-0001"})

    no_plan = valid_rca()
    no_plan["verification_plan"] = []
    with pytest.raises(gateway.GatewayError, match="verification_plan"):
        gateway.validate_rca_result(no_plan, {"LOG-0001"})


def test_run_triage_retries_one_invalid_rca_response_and_keeps_model_digest(monkeypatch):
    monkeypatch.setattr(gateway, "ollama_tags", lambda: {
        gateway.TRIAGE_MODEL: "sha256-triage",
        gateway.RCA_MODEL: "sha256-rca",
    })
    calls = {"rca": 0}

    def fake_chat(model, prompt, evidence, format_schema=None):
        if model == gateway.TRIAGE_MODEL:
            return valid_triage(), {"elapsed_ms": 10, "content_chars": 200}
        calls["rca"] += 1
        if calls["rca"] == 1:
            return {"primary_hypothesis": "incomplete"}, {"elapsed_ms": 11}
        assert "failed contract validation" in prompt
        return valid_rca(), {"elapsed_ms": 12, "content_chars": 250}

    monkeypatch.setattr(gateway, "ollama_chat", fake_chat)
    result = gateway.run_triage(valid_event(), valid_evidence())
    assert result["status"] == "ok"
    assert calls["rca"] == 2
    assert result["models"]["rca"]["model_digest"] == "sha256-rca"
    assert result["models"]["rca"]["metadata"]["schema_retry_count"] == 1


def test_run_triage_reports_rca_failure_with_digest_after_retry(monkeypatch):
    monkeypatch.setattr(gateway, "ollama_tags", lambda: {
        gateway.TRIAGE_MODEL: "sha256-triage",
        gateway.RCA_MODEL: "sha256-rca",
    })

    def fake_chat(model, prompt, evidence, format_schema=None):
        if model == gateway.TRIAGE_MODEL:
            return valid_triage(), {"elapsed_ms": 10}
        return {"primary_hypothesis": "still incomplete"}, {"elapsed_ms": 11}

    monkeypatch.setattr(gateway, "ollama_chat", fake_chat)
    result = gateway.run_triage(valid_event(), valid_evidence())
    assert result["status"] == "partial"
    assert result["models"]["rca"]["status"] == "invalid_response"
    assert result["models"]["rca"]["model_digest"] == "sha256-rca"
    assert "missing required fields" in result["models"]["rca"]["error"]


def test_ollama_chat_uses_json_schema_for_rca_and_larger_output_budget(monkeypatch):
    captured = {}

    class FakeResponse:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self, size=-1):
            return json.dumps({
                "message": {"content": json.dumps(valid_rca())},
                "done": True,
                "done_reason": "stop",
                "eval_count": 100,
            }).encode()

    class FakeOpener:
        def open(self, request, timeout):
            captured["payload"] = json.loads(request.data.decode("utf-8"))
            return FakeResponse()

    monkeypatch.setattr(gateway, "build_opener", lambda *args: FakeOpener())
    parsed, metadata = gateway.ollama_chat(
        gateway.RCA_MODEL, "Return the required RCA JSON.", valid_evidence()
    )
    assert parsed == valid_rca()
    assert captured["payload"]["format"] == gateway.RCA_JSON_SCHEMA
    assert captured["payload"]["options"]["num_predict"] == 1400
    assert metadata["done"] is True



def test_rca_contract_verifies_quotes_are_exact_fragments_of_cited_evidence():
    evidence = {"LOG-0001": "pytest assertion: expected 200, got 500"}
    result = valid_rca()
    result["supporting_evidence"] = [{
        "evidence_id": "LOG-0001",
        "quote": "expected 200, got 500",
    }]
    assert gateway.validate_rca_result(result, evidence)["confidence"] == "moderate"

    fabricated_quote = valid_rca()
    fabricated_quote["supporting_evidence"] = [{
        "evidence_id": "LOG-0001",
        "quote": "database credentials were rejected",
    }]
    with pytest.raises(gateway.GatewayError, match="not an exact fragment"):
        gateway.validate_rca_result(fabricated_quote, evidence)


def test_triage_contract_rejects_fact_that_changes_observed_status_code():
    evidence = {"LOG-0001": "pytest reports AssertionError: expected 200, got 500."}
    altered = valid_triage()
    altered["observed_facts"] = ["pytest reports AssertionError: expected 200, got 501"]
    with pytest.raises(gateway.GatewayError, match="exact fragment"):
        gateway.validate_triage_result(altered, evidence)


def test_rca_schema_limits_evidence_ids_to_this_request():
    schema = gateway.rca_json_schema({"LOG-0001", "LOG-0002"})
    for field in ("supporting_evidence", "contradictory_evidence"):
        allowed = schema["properties"][field]["items"]["properties"]["evidence_id"]["enum"]
        assert allowed == ["LOG-0001", "LOG-0002"]
        assert "LOG-9999" not in allowed


def test_run_triage_retries_fabricated_observed_fact_and_keeps_repair_disabled(monkeypatch):
    monkeypatch.setattr(gateway, "ollama_tags", lambda: {
        gateway.TRIAGE_MODEL: "sha256-triage",
        gateway.RCA_MODEL: "sha256-rca",
    })
    calls = {"triage": 0}

    def fake_chat(model, prompt, evidence, format_schema=None):
        if model == gateway.TRIAGE_MODEL:
            calls["triage"] += 1
            if calls["triage"] == 1:
                altered = valid_triage()
                altered["observed_facts"] = ["expected 200, got 501"]
                return altered, {"elapsed_ms": 10}
            assert "copy exact contiguous text fragments" in prompt
            return valid_triage(), {"elapsed_ms": 11}
        return valid_rca(), {"elapsed_ms": 12}

    monkeypatch.setattr(gateway, "ollama_chat", fake_chat)
    result = gateway.run_triage(valid_event(), valid_evidence())
    assert result["status"] == "ok"
    assert calls["triage"] == 2
    assert result["models"]["triage"]["metadata"]["schema_retry_count"] == 1
    assert result["repair_authorized"] is False


def test_run_triage_passes_request_scoped_evidence_schema_to_rca(monkeypatch):
    monkeypatch.setattr(gateway, "ollama_tags", lambda: {
        gateway.TRIAGE_MODEL: "sha256-triage",
        gateway.RCA_MODEL: "sha256-rca",
    })
    captured = {}

    def fake_chat(model, prompt, evidence, format_schema=None):
        if model == gateway.TRIAGE_MODEL:
            return valid_triage(), {"elapsed_ms": 10}
        captured["schema"] = format_schema
        return valid_rca(), {"elapsed_ms": 12}

    monkeypatch.setattr(gateway, "ollama_chat", fake_chat)
    result = gateway.run_triage(valid_event(), valid_evidence())
    assert result["status"] == "ok"
    for field in ("supporting_evidence", "contradictory_evidence"):
        enum = captured["schema"]["properties"][field]["items"]["properties"]["evidence_id"]["enum"]
        assert enum == ["LOG-0001"]



def assert_schema_only_permits_false(prop):
    """Security invariant: the schema admits exactly one value, the boolean False.

    Checked semantically so either JSON Schema spelling (const or a one-value
    enum) satisfies it, while true, 0, null, "false" or a widened enum fail.
    """
    assert prop.get("type") == "boolean"
    assert ("const" in prop) != ("enum" in prop), "use exactly one of const or enum"
    allowed = [prop["const"]] if "const" in prop else list(prop["enum"])
    assert len(allowed) == 1 and allowed[0] is False
    # The serialized schema sent to Ollama must carry a JSON false, not a string.
    serialized = json.loads(json.dumps(prop))
    assert serialized.get("enum", [serialized.get("const")]) == [False]


def test_triage_schema_enforces_arrays_and_request_scoped_evidence_ids():
    schema = gateway.triage_json_schema({"LOG-0001", "LOG-0002"})
    assert schema["properties"]["supporting_evidence"]["type"] == "array"
    assert schema["properties"]["root_cause_hypotheses"]["type"] == "array"
    assert_schema_only_permits_false(schema["properties"]["repair_authorized"])
    allowed = schema["properties"]["supporting_evidence"]["items"]["properties"]["evidence_id"]["enum"]
    assert allowed == ["LOG-0001", "LOG-0002"]


def test_run_triage_passes_request_scoped_schema_to_triage_model(monkeypatch):
    monkeypatch.setattr(gateway, "ollama_tags", lambda: {
        gateway.TRIAGE_MODEL: "sha256-triage",
        gateway.RCA_MODEL: "sha256-rca",
    })
    captured = {}

    def fake_chat(model, prompt, evidence, format_schema=None):
        if model == gateway.TRIAGE_MODEL:
            captured["schema"] = format_schema
            return valid_triage(), {"elapsed_ms": 10}
        return valid_rca(), {"elapsed_ms": 12}

    monkeypatch.setattr(gateway, "ollama_chat", fake_chat)
    result = gateway.run_triage(valid_event(), valid_evidence())
    assert result["status"] == "ok"
    assert captured["schema"] == gateway.triage_json_schema({"LOG-0001"})


def test_repair_authorization_invariant_rejects_widened_or_non_boolean_schemas():
    for bad in (
        {"type": "boolean"},
        {"type": "boolean", "enum": [False, True]},
        {"type": "boolean", "enum": [True]},
        {"type": "boolean", "enum": [0]},
        {"type": "boolean", "enum": ["false"]},
        {"type": "boolean", "const": True},
        {"type": "boolean", "const": False, "enum": [False]},
        {"type": "string", "enum": [False]},
    ):
        with pytest.raises(AssertionError):
            assert_schema_only_permits_false(bad)
    assert_schema_only_permits_false({"type": "boolean", "const": False})
    assert_schema_only_permits_false({"type": "boolean", "enum": [False]})


def test_triage_schema_uses_portable_single_value_enum_for_repair_authorization():
    prop = gateway.triage_json_schema({"LOG-0001"})["properties"]["repair_authorized"]
    assert prop == {"type": "boolean", "enum": [False]}
    assert '"enum": [false]' in json.dumps(prop)


@pytest.mark.parametrize("value", [True, 0, None, "false", "False", [], {}])
def test_triage_validator_rejects_any_repair_authorized_value_except_false(value):
    result = valid_triage()
    result["repair_authorized"] = value
    with pytest.raises(gateway.GatewayError, match="authorize repair"):
        gateway.validate_triage_result(result, {"LOG-0001": valid_evidence()[0]["text"]})


def test_triage_validator_reproduces_live_acceptance_5_object_instead_of_array():
    """Live acceptance run 49472444388 reported this exact contract message."""
    result = valid_triage()
    result["supporting_evidence"] = {"evidence_id": "LOG-0001", "quote": "expected 200, got 500"}
    with pytest.raises(gateway.GatewayError, match="triage supporting_evidence must be an array"):
        gateway.validate_triage_result(result, {"LOG-0001": valid_evidence()[0]["text"]})


@pytest.mark.parametrize("mutate, message", [
    (lambda r: r["supporting_evidence"].__setitem__(0, {"evidence_id": "LOG-0001", "quote": "expected 200, got 501"}),
     "not an exact fragment"),
    (lambda r: r["supporting_evidence"].__setitem__(0, {"evidence_id": "LOG-0001", "quote": "   "}),
     "supporting_evidence entries"),
    (lambda r: r["supporting_evidence"].__setitem__(0, {"evidence_id": "LOG-0001", "quote": "500", "note": "x"}),
     "supporting_evidence entries"),
    (lambda r: r["supporting_evidence"].__setitem__(0, "LOG-0001: expected 200, got 500"),
     "supporting_evidence entries"),
    (lambda r: r["root_cause_hypotheses"].__setitem__(0, "handler raised an exception"),
     "root_cause_hypotheses entries"),
    (lambda r: r["root_cause_hypotheses"].__setitem__(0, {"hypothesis": "", "evidence_ids": ["LOG-0001"]}),
     "root_cause_hypotheses entries"),
    (lambda r: r["root_cause_hypotheses"].__setitem__(0, {"hypothesis": "h", "evidence_ids": "LOG-0001"}),
     "root_cause_hypotheses entries"),
    (lambda r: r["missing_evidence"].append(42), "missing_evidence must contain"),
    (lambda r: r["recommended_actions"].append(""), "recommended_actions must contain"),
    (lambda r: r.update(shell_command="rm -rf /"), "outside the contract"),
])
def test_triage_validator_matches_structured_output_schema(mutate, message):
    result = valid_triage()
    mutate(result)
    with pytest.raises(gateway.GatewayError, match=message):
        gateway.validate_triage_result(result, {"LOG-0001": valid_evidence()[0]["text"]})


def test_triage_validator_accepts_empty_arrays_where_schema_allows_them():
    result = valid_triage()
    for field in ("observed_facts", "root_cause_hypotheses", "supporting_evidence",
                  "missing_evidence", "recommended_actions"):
        result[field] = []
    assert gateway.validate_triage_result(result, {"LOG-0001": valid_evidence()[0]["text"]}) == result


def test_run_triage_recovers_from_one_object_instead_of_array_response(monkeypatch):
    monkeypatch.setattr(gateway, "ollama_tags", lambda: {
        gateway.TRIAGE_MODEL: "sha256-triage", gateway.RCA_MODEL: "sha256-rca",
    })
    calls = {"triage": 0}

    def fake_chat(model, prompt, evidence, format_schema=None):
        if model == gateway.TRIAGE_MODEL:
            calls["triage"] += 1
            if calls["triage"] == 1:
                bad = valid_triage()
                bad["supporting_evidence"] = bad["supporting_evidence"][0]
                return bad, {"elapsed_ms": 9, "done_reason": "stop"}
            return valid_triage(), {"elapsed_ms": 10, "done_reason": "stop"}
        return valid_rca(), {"elapsed_ms": 12}

    monkeypatch.setattr(gateway, "ollama_chat", fake_chat)
    result = gateway.run_triage(valid_event(), valid_evidence())
    assert result["status"] == "ok"
    assert calls["triage"] == 2
    assert result["models"]["triage"]["metadata"]["schema_retry_count"] == 1
    assert result["repair_authorized"] is False
    assert result["gateway_version"] == gateway.GATEWAY_VERSION


def test_run_triage_records_safe_diagnostics_when_triage_stays_invalid(monkeypatch):
    monkeypatch.setattr(gateway, "ollama_tags", lambda: {
        gateway.TRIAGE_MODEL: "sha256-triage", gateway.RCA_MODEL: "sha256-rca",
    })
    secret_text = "MODEL-OUTPUT-SHOULD-NOT-BE-RECORDED"

    def fake_chat(model, prompt, evidence, format_schema=None):
        if model == gateway.TRIAGE_MODEL:
            bad = valid_triage()
            bad["supporting_evidence"] = {"evidence_id": "LOG-0001", "quote": secret_text}
            return bad, {"elapsed_ms": 9, "done": True, "done_reason": "length",
                         "eval_count": 1400, "content_chars": 3000, "prompt": "never copied"}
        return valid_rca(), {"elapsed_ms": 12}

    monkeypatch.setattr(gateway, "ollama_chat", fake_chat)
    result = gateway.run_triage(valid_event(), valid_evidence())
    assert result["status"] == "partial"
    triage = result["models"]["triage"]
    assert triage["status"] == "invalid_response"
    assert triage["model_digest"] == "sha256-triage"
    assert triage["error"] == "triage supporting_evidence must be an array"
    diagnostics = triage["diagnostics"]
    assert diagnostics["attempts"] == 2
    assert diagnostics["done_reason"] == "length"
    assert diagnostics["output_budget_exhausted"] is True
    assert diagnostics["num_predict"] == gateway.MODEL_NUM_PREDICT
    assert "prompt" not in diagnostics
    assert secret_text not in json.dumps(result)
    assert result["repair_authorized"] is False


def test_invalid_json_from_ollama_keeps_generation_metadata(monkeypatch):
    class FakeResponse:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self, size=-1):
            return json.dumps({"message": {"content": "{\"classification\": "},
                               "done": True, "done_reason": "length", "eval_count": 1400}).encode()

    class FakeOpener:
        def open(self, request, timeout):
            return FakeResponse()

    monkeypatch.setattr(gateway, "build_opener", lambda *args: FakeOpener())
    with pytest.raises(gateway.GatewayError) as excinfo:
        gateway.ollama_chat(gateway.TRIAGE_MODEL, "p", valid_evidence(), gateway.triage_json_schema({"LOG-0001"}))
    assert excinfo.value.metadata["done_reason"] == "length"
    assert gateway.safe_diagnostics(excinfo.value.metadata, 1)["output_budget_exhausted"] is True


def test_run_triage_sends_triage_schema_not_free_form_json(monkeypatch):
    """Root cause of live acceptance #4/#5: triage used format="json" with no schema."""
    payloads = []

    class FakeResponse:
        def __init__(self, content): self.content = content
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self, size=-1):
            return json.dumps({"message": {"content": json.dumps(self.content)}, "done": True}).encode()

    class FakeOpener:
        def open(self, request, timeout):
            payload = json.loads(request.data.decode("utf-8"))
            payloads.append(payload)
            return FakeResponse(valid_triage() if payload["model"] == gateway.TRIAGE_MODEL else valid_rca())

    monkeypatch.setattr(gateway, "build_opener", lambda *args: FakeOpener())
    monkeypatch.setattr(gateway, "ollama_tags", lambda: {
        gateway.TRIAGE_MODEL: "sha256-triage", gateway.RCA_MODEL: "sha256-rca",
    })
    result = gateway.run_triage(valid_event(), valid_evidence())
    assert result["status"] == "ok"
    triage_payload = next(p for p in payloads if p["model"] == gateway.TRIAGE_MODEL)
    fmt = triage_payload["format"]
    assert fmt == gateway.triage_json_schema({"LOG-0001"})
    assert fmt["properties"]["supporting_evidence"]["type"] == "array"
    assert fmt["additionalProperties"] is False
