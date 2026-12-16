"""Unit checks for response scrubbing and role presentation."""
from __future__ import annotations

from sycophancy_search.access_control import find_secret_leaks, present_for_role, scrub_payload
from sycophancy_search.access_control.response_guard import configured_secret_values

ENV = {"RESEARCH_LLM_API_KEY": "sk-unit-test-secret-0123456789", "SYCO_PUBLIC_EGRESS_PROXY": "http://squid.lab:3128",
       "OLLAMA_GATEWAY_URL": "http://10.0.0.5:11434", "SHORT_TOKEN": "abc", "RESEARCH_LLM_MODEL": "local-70b-q4",
       "OPENALEX_MAILTO": "lab@example.org", "PATH": "/usr/bin:/bin"}


def test_configured_secret_values_by_name_and_length():
    names = set(configured_secret_values(ENV))
    assert names == {"RESEARCH_LLM_API_KEY", "SYCO_PUBLIC_EGRESS_PROXY", "OLLAMA_GATEWAY_URL"}


def test_scrub_replaces_values_everywhere_but_keeps_prose():
    payload = {"title": "Token-level attention in transformers", "note": "via http://squid.lab:3128 ok",
               "nested": [{"k": "sk-unit-test-secret-0123456789"}], "http://10.0.0.5:11434": 1}
    out = scrub_payload(payload, env=ENV)
    assert out["title"] == "Token-level attention in transformers"
    assert find_secret_leaks(str(out), env=ENV) == []


def test_tester_view_keeps_research_fields_and_drops_engineering():
    payload = {"papers": [{"title": "A", "provenance": {"provider": "openalex", "endpoint": "openalex"}}],
               "outcomes": [{"endpoint": "all-cause mortality"}], "model": "local-70b-q4",
               "capability_status": {"x": 1}, "summary": "ranked by local-70b-q4",
               "errors": ["openalex: HTTP 503 from api.openalex.org"]}
    tester = present_for_role(payload, "tester", env=ENV)
    assert tester["papers"][0]["provenance"]["endpoint"] == "openalex"
    assert tester["outcomes"][0]["endpoint"] == "all-cause mortality"
    assert "model" not in tester and "capability_status" not in tester
    assert "local-70b-q4" not in str(tester) and tester["errors"] == ["1 source(s) did not respond."]
    researcher = present_for_role(payload, "researcher", env=ENV)
    assert researcher["model"] == "local-70b-q4" and "capability_status" not in researcher
    operator = present_for_role(payload, "operator", env=ENV)
    assert operator["capability_status"] == {"x": 1} and operator["errors"] == payload["errors"]


def test_credential_responses_skip_patterns_but_not_exact_values():
    out = scrub_payload({"session_token": "abcdefghijklmnop", "echo": "sk-unit-test-secret-0123456789"},
                        env=ENV, patterns=False)
    assert out["session_token"] == "abcdefghijklmnop" and "sk-unit-test" not in str(out)
