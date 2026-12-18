"""The research-source acceptance harness: per-source statuses, OpenAlex baseline, no secrets."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from sycophancy_search import provider_acceptance_status as pas
from sycophancy_search import providers as transport
from sycophancy_search.facets import patents
from sycophancy_search.unified_research_item import UnifiedResearchItem

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("research_source_acceptance",
                                              ROOT / "scripts/providers/research_source_acceptance.py")
acc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(acc)


def item(n, provider="OpenAlex", doi=None, facet="articles", **extra):
    native = {"title": f"Record {n}", "provider": provider, "url": f"https://example.org/{provider}/{n}",
              "record_type": "article", "openalex_id": f"W{n}", "year": 2016,
              "provenance": {"provider": provider, "retrieved_at": "2026-12-17T00:00:00Z", "endpoint": "x"}}
    if doi:
        native["doi"] = doi
    native.update(extra)
    return UnifiedResearchItem.from_native(native, facet=facet, provider=provider)


def source(sid, category="scholarly", facet="articles", provider="OpenAlex", **kw):
    base = {"id": sid, "official_name": provider, "category": category, "access_class": "official_public_api",
            "adapter": {"facet": facet, "provider": provider}, "credential_env": [], "credential_required": False,
            "optional_credential_env": [], "live_acceptance_status": "NOT_TESTED"}
    base.update(kw)
    return base


def test_offline_run_marks_every_source_and_makes_no_requests(tmp_path, monkeypatch):
    monkeypatch.setattr(transport, "_request", lambda *a, **k: pytest.fail("network used offline"))
    assert acc.main(["--offline", "--out-dir", str(tmp_path)]) == 0
    report = json.loads((tmp_path / "research_source_acceptance.json").read_text())
    by_id = {r["id"]: r["status"] for r in report["sources"] if r["capability"] == "search_metadata"}
    assert report["schema"] == "research-source-acceptance/2"
    assert report["sources"][0]["id"] == "openalex"
    assert by_id["google_scholar"] == "POLICY_BLOCKED" and by_id["jstor"] == "POLICY_BLOCKED"
    assert by_id["fbi_vault"] == "POLICY_BLOCKED" and by_id["google_patents"] == "POLICY_BLOCKED"
    assert by_id["wikipedia"] == "POLICY_BLOCKED"
    assert by_id["openalex"] == "NOT_TESTED" and by_id["epo_ops"] == "NOT_TESTED"
    assert report["engineering_qa"]["status"] == "NOT_RUN" and report["coverage"] == "NOT_RUN"
    assert set(by_id.values()) <= set(pas.STATUSES)
    md = (tmp_path / "research_source_acceptance.md").read_text()
    assert "no overall percentage" in md and "%" not in md.split("## ")[0].replace("Abstracts %", "")


REQUIRED_RESULT_FIELDS = {"id", "name", "capability", "environment", "tested_at", "endpoint_category", "status",
                          "reasons", "retryable", "remediation", "owner_action_required", "next_test",
                          "mac_fallback", "credentials", "failure_kind"}


def test_every_result_carries_the_full_record(monkeypatch):
    monkeypatch.setenv("ACCEPTANCE_ENVIRONMENT", "cloud_trusted")
    result, _ = acc.evaluate_source(source("openalex"), {"articles": {"OpenAlex": lambda q, n: [item(1, doi="10.1/x")]}},
                                    live=True, size=5)
    assert REQUIRED_RESULT_FIELDS <= set(result)
    assert result["status"] == "PASS" and result["environment"] == "cloud_trusted"
    assert result["mac_fallback"]["recommendation"] == "not_appropriate"


def test_missing_required_credential_is_credential_required_without_a_request(monkeypatch):
    monkeypatch.delenv("CORE_API_KEY", raising=False)
    called = []
    adapters = {"articles": {"CORE": lambda q, n: called.append(q) or []}}
    src = source("core", provider="CORE", credential_env=["CORE_API_KEY"], credential_required=True)
    result, _ = acc.evaluate_source(src, adapters, live=True, size=5)
    assert result["status"] == "CREDENTIAL_REQUIRED" and called == []
    assert result["owner_action_required"] and not result["retryable"]
    assert result["failure_kind"] == "owner"  # a missing key is never an outage
    assert result["credentials"] == {"CORE_API_KEY": "not set"}
    lens = source("lens", category="patent_ip", facet="patents_ip", provider="Lens", credential_env=["LENS_API_TOKEN"],
                  credential_required=True, live_acceptance_status="ACCESS_APPROVAL_REQUIRED")
    monkeypatch.delenv("LENS_API_TOKEN", raising=False)
    assert acc.evaluate_source(lens, {"patents_ip": {"Lens": lambda q, n: []}}, live=True, size=5)[0]["status"] \
        == "ACCESS_APPROVAL_REQUIRED"


def test_credential_values_are_reported_as_presence_only(monkeypatch):
    monkeypatch.setenv("CORE_API_KEY", "super-secret-core-key")
    src = source("core", provider="CORE", credential_env=["CORE_API_KEY"], credential_required=True)
    result, _ = acc.evaluate_source(src, {"articles": {"CORE": lambda q, n: [item(1, "CORE", "10.1234/x")]}},
                                    live=True, size=5)
    assert result["credentials"] == {"CORE_API_KEY": "set"}
    assert "super-secret-core-key" not in json.dumps(result, default=str)


def _ev(error_class, status=None, **extra):
    event = {"error_class": error_class, "attempts": 1}
    if status is not None:
        event["http_status"] = status
    event.update(extra)
    return [event]


@pytest.mark.parametrize("exc, events, expected, fallback", [
    (transport.SecureEgressError("SYCO_PUBLIC_EGRESS_PROXY is not set"), [], "EGRESS_BLOCKED", "not_appropriate"),
    (transport.ProviderRequestError("tunnel refused"), [{"error": "ProxyTunnelRefused"}], "EGRESS_BLOCKED",
     "not_appropriate"),
    (transport.ProviderRequestError("proxy down"), _ev("proxy_unreachable"), "EGRESS_BLOCKED", "not_appropriate"),
    (patents.ProviderPaused("paused"), [], "TEMPORARILY_UNAVAILABLE", "not_appropriate"),
    (transport.ProviderRequestError("HTTP 503"), _ev("http_5xx", 503), "TEMPORARILY_UNAVAILABLE", "diagnostic_only"),
    (transport.ProviderRequestError("timed out"), _ev("timeout"), "TEMPORARILY_UNAVAILABLE", "may_help"),
    (transport.ProviderRequestError("HTTP 429"), _ev("http_429", 429), "RATE_LIMITED", "not_appropriate"),
    (transport.ProviderRequestError("HTTP 429"), _ev("quota_exhausted", 429, retry_after_s=86400.0),
     "QUOTA_EXHAUSTED", "not_appropriate"),
    (transport.SecureEgressError("resolves to a private address"), _ev("dns_validation_failed"), "DNS_FAILURE",
     "may_help"),
    (transport.ProviderRequestError("TLS"), _ev("tls_error"), "TLS_FAILURE", "may_help"),
    (transport.ProviderRequestError("bad body"), _ev("malformed_response", 200), "ADAPTER_ERROR", "not_appropriate"),
    (transport.ProviderRequestError("HTTP 404"), _ev("http_4xx", 404), "ADAPTER_ERROR", "not_appropriate"),
    # A free source with no key at all that refuses anonymous access: the provider's policy.
    (transport.ProviderRequestError("HTTP 401"), _ev("http_401", 401), "POLICY_BLOCKED", "not_appropriate"),
])
def test_failures_map_to_their_own_status(exc, events, expected, fallback):
    def adapter(q, n):
        transport._REQUEST_EVENTS.extend(events)
        raise exc
    result, items = acc.evaluate_source(source("openalex"), {"articles": {"OpenAlex": adapter}}, live=True, size=5)
    assert result["status"] == expected and items == []
    assert result["mac_fallback"]["recommendation"] == fallback
    assert result["status"] != "PASS"


def test_refusal_with_an_optional_key_unset_is_credential_required_and_with_it_set_is_auth_failed(monkeypatch):
    def refusing(error_class):
        def adapter(q, n):
            transport._REQUEST_EVENTS.extend(_ev(error_class, 401))
            raise transport.ProviderRequestError("HTTP 401")
        return adapter
    src = source("courtlistener", category="primary_source", facet="primary_sources", provider="CourtListener",
                 optional_credential_env=["COURTLISTENER_API_TOKEN"])
    monkeypatch.delenv("COURTLISTENER_API_TOKEN", raising=False)
    unset, _ = acc.evaluate_source(src, {"primary_sources": {"CourtListener": refusing("http_401")}}, live=True, size=3)
    assert unset["status"] == "CREDENTIAL_REQUIRED"
    monkeypatch.setenv("COURTLISTENER_API_TOKEN", "not-a-real-token")
    bad, _ = acc.evaluate_source(src, {"primary_sources": {"CourtListener": refusing("invalid_credential")}},
                                 live=True, size=3)
    assert bad["status"] == "AUTHENTICATION_FAILED" and "not-a-real-token" not in json.dumps(bad, default=str)


def test_empty_answer_for_a_known_query_is_an_adapter_error_not_a_success():
    result, _ = acc.evaluate_source(source("openalex"), {"articles": {"OpenAlex": lambda q, n: []}},
                                    live=True, size=5)
    assert result["status"] == "ADAPTER_ERROR" and result["failure_kind"] == "engineering"


def test_records_missing_provenance_or_https_are_adapter_errors():
    bad = item(2, doi="10.1234/y")
    bad.provenance.clear()
    result, _ = acc.evaluate_source(source("openalex"), {"articles": {"OpenAlex": lambda q, n: [item(1, doi="10.1234/x"), bad]}},
                                    live=True, size=5)
    assert result["status"] == "ADAPTER_ERROR"
    assert any("provenance" in r for r in result["reasons"])


def test_patent_search_passes_for_metadata_only_and_says_so():
    rec = item(1, provider="EPO OPS", facet="patents_ip", record_type="patent_publication",
               publication_number="EP1234567A1")
    src = source("epo_ops", category="patent_ip", facet="patents_ip", provider="EPO OPS")
    result, _ = acc.evaluate_source(src, {"patents_ip": {"EPO OPS": lambda q, n: [rec]}}, live=True, size=5)
    assert result["status"] == "PASS" and result["capability"] == "search_metadata"
    assert any("metadata only" in r for r in result["reasons"])
    assert result["patent_data_types"]["drawings"].startswith("NOT_TESTED")
    assert set(result["patent_data_types"]) == set(acc.PATENT_DATA_TYPES)


def test_policy_excluded_wikipedia_is_never_called():
    from sycophancy_search.source_registry import source as reg_source
    calls = []
    result, _ = acc.evaluate_source(reg_source("wikipedia"), {"articles": {"Wikipedia": lambda q, n: calls.append(q)}},
                                    live=True, size=5)
    assert result["status"] == "POLICY_BLOCKED" and result["policy_reason"] == "excluded_by_policy" and calls == []


def _report(rows, baseline="PASS", claims=None):
    return {"mode": "live", "sources": rows, "baseline": {"status": baseline},
            "claim_verification": claims or {}}


def _row(sid, status, access="official_public_api", capability="search_metadata"):
    return acc._finish({"id": sid, "name": sid, "capability": capability, "access_class": access,
                        "status": status, "reasons": []})


def test_engineering_gate_fails_on_adapter_or_egress_defects_but_not_on_outages_or_keys():
    ok = [_row("openalex", "PASS"), _row("europe_pmc", "TEMPORARILY_UNAVAILABLE"), _row("s2", "RATE_LIMITED"),
          _row("core", "CREDENTIAL_REQUIRED", "free_api_registration_key"), _row("jstor", "POLICY_BLOCKED",
                                                                                 "restricted_unavailable")]
    assert acc.engineering_verdict(_report(ok))["status"] == "PASS"
    for bad in ("ADAPTER_ERROR", "EGRESS_BLOCKED"):
        verdict = acc.engineering_verdict(_report(ok + [_row("doaj", bad)]))
        assert verdict["status"] == "FAIL" and "doaj" in verdict["defects"][0]
    assert acc.engineering_verdict(_report(ok, baseline="ADAPTER_ERROR"))["status"] == "FAIL"
    claims = {"scenarios": {"snippet_is_not_evidence": {"status": "FAIL"}}}
    assert acc.engineering_verdict(_report(ok, claims=claims))["status"] == "FAIL"


def test_coverage_is_never_complete_on_openalex_alone_and_counts_every_status():
    rows = [_row("openalex", "PASS"), _row("europe_pmc", "TEMPORARILY_UNAVAILABLE"), _row("s2", "RATE_LIMITED"),
            _row("s2q", "QUOTA_EXHAUSTED"), _row("core", "CREDENTIAL_REQUIRED", "free_api_registration_key"),
            _row("lens", "ACCESS_APPROVAL_REQUIRED", "free_limited_research_use"), _row("doaj", "ADAPTER_ERROR"),
            _row("jstor", "POLICY_BLOCKED", "restricted_unavailable"),
            _row("odp_drw", "NOT_TESTED", capability="patent_drawings")]
    summary = acc.summarize(rows)
    assert summary == {"registered": 8, "callable": 7, "tested": 7, "passed": 1, "temporarily_unavailable": 1,
                       "rate_limited": 1, "quota_exhausted": 1, "credentials_required": 1, "approval_required": 1,
                       "network_path_failures": 0, "engineering_defects": 1, "policy_blocked": 1, "not_tested": 0,
                       "capability_rows": 1}
    assert acc.coverage_verdict(summary) == "INCOMPLETE"
    assert acc.coverage_verdict(acc.summarize([_row("openalex", "PASS")])) == "COMPLETE"


def test_openalex_baseline_suite_and_comparison(monkeypatch):
    monkeypatch.setattr(transport, "PAGE_SIZE", 4)

    def openalex(q, n):
        if q == acc.EMPTY_QUERY:
            return []
        if q == acc.KNOWN_QUERY:
            return [item(0, doi=acc.KNOWN_DOI)] + [item(i, doi=f"10.1234/{i}") for i in range(1, n)]
        transport._REQUEST_EVENTS.extend([{"http_status": 200}, {"http_status": 200}])
        return [item(100 + i) for i in range(n)]

    suite = acc.openalex_baseline(openalex, 5)
    assert suite["passed"], suite["checks"]
    assert suite["checks"]["known_record"]["found"] and suite["checks"]["pagination"]["passed"]
    crossref = [item(0, "Crossref", acc.KNOWN_DOI), item(9, "Crossref", "10.9999/zz")]
    cmp = acc.compare_with_baseline(suite["items"], "Crossref", crossref)
    assert cmp["doi_overlap_with_openalex"] == 1 and cmp["dois_only_here"] == 1 and cmp["known_record_found"]


def test_baseline_fails_when_the_known_record_is_missing(monkeypatch):
    monkeypatch.setattr(transport, "PAGE_SIZE", 2)
    suite = acc.openalex_baseline(lambda q, n: [] if q == acc.EMPTY_QUERY else [item(i, doi=f"10.1234/{i}") for i in range(n)], 3)
    assert suite["ran"] and not suite["passed"]


def test_live_exit_code_is_3_when_openalex_cannot_be_reached(tmp_path, monkeypatch):
    from sycophancy_search.facets import search
    monkeypatch.setitem(search.FACET_PROVIDERS["articles"], "OpenAlex",
                        lambda q, n: (_ for _ in ()).throw(transport.SecureEgressError("SYCO_PUBLIC_EGRESS_PROXY")))
    assert acc.main(["--live", "--only", "wikidata", "--out-dir", str(tmp_path)]) == 3


def _fake_live(monkeypatch, wikidata):
    from sycophancy_search.facets import search
    monkeypatch.setattr(transport, "PAGE_SIZE", 4)

    def openalex(q, n):
        if q == acc.EMPTY_QUERY:
            return []
        if q == acc.KNOWN_QUERY:
            return [item(0, doi=acc.KNOWN_DOI)] + [item(i, doi=f"10.1234/{i}") for i in range(1, n)]
        transport._REQUEST_EVENTS.extend([{"http_status": 200}, {"http_status": 200}])
        return [item(100 + i) for i in range(n)]
    monkeypatch.setitem(search.FACET_PROVIDERS["articles"], "OpenAlex", openalex)
    monkeypatch.setitem(search.FACET_PROVIDERS["articles"], "Wikidata", wikidata)


def test_live_exit_codes_separate_engineering_from_coverage(tmp_path, monkeypatch):
    def outage(q, n):
        transport._REQUEST_EVENTS.extend(_ev("http_5xx", 503))
        raise transport.ProviderRequestError("HTTP 503")
    _fake_live(monkeypatch, outage)
    args = ["--live", "--no-claims", "--only", "wikidata", "--out-dir", str(tmp_path)]
    assert acc.main(args) == 0  # an outage is not an engineering defect
    report = json.loads((tmp_path / "research_source_acceptance.json").read_text())
    assert report["engineering_qa"]["status"] == "PASS" and report["coverage"] == "INCOMPLETE"
    assert acc.main(args + ["--strict-coverage"]) == 2
    md = (tmp_path / "research_source_acceptance.md").read_text()
    assert "Live provider coverage: INCOMPLETE" in md and "Engineering QA: PASS" in md

    _fake_live(monkeypatch, lambda q, n: [])  # nothing back for a query that must have results
    assert acc.main(args) == 1



FAIR_ABSTRACT = ("There is an urgent need to improve the infrastructure supporting the reuse of scholarly data. "
                 "This article describes four foundational principles, Findability, Accessibility, Interoperability, "
                 "and Reusability, that serve to guide data producers and publishers. The FAIR Principles put "
                 "specific emphasis on enhancing the ability of machines to automatically find and use the data, "
                 "in addition to supporting its reuse by individuals.")


def _live_openalex(retracted=True):
    def adapter(q, n):
        if q == acc.KNOWN_QUERY:
            return [item(1, doi=acc.KNOWN_DOI, abstract=FAIR_ABSTRACT, publication_type="article",
                         extension={"publication_type": "article", "is_retracted": False})]
        if q == acc.RETRACTED_QUERY:
            return [item(2, doi="10.1016/s0140-6736(97)11096-0", abstract="Ileal-lymphoid-nodular hyperplasia in children "
                         "with developmental disorder.", extension={"publication_type": "article",
                                                                   "is_retracted": retracted})]
        return []
    return adapter


class ScriptedVerifier:
    """Stands in for a model: returns a fixed judgment that quotes the real passage."""

    def __init__(self, relation, quote):
        self.relation, self.quote = relation, quote

    def __call__(self, claim, evidence):
        return {"relation": self.relation, "confidence": 0.95, "quote": self.quote, "rationale": "scripted"}


def test_claim_stage_abstains_and_traces_provenance_without_a_verifier():
    out = acc.claim_verification_stage(_live_openalex())
    sc = out["scenarios"]
    assert sc["abstains_without_verifier"]["status"] == "PASS"
    assert sc["snippet_is_not_evidence"]["status"] == "PASS"
    assert sc["numeric_or_denominator_mismatch"]["status"] == "PASS"
    assert sc["provenance_traceability"]["status"] == "PASS"
    assert sc["retraction_or_correction"]["status"] == "PASS"
    for name in ("supported", "contradicted", "mixed", "identity_mismatch", "version_mismatch"):
        assert sc[name]["status"] == "NOT_TESTED"
    assert out["status"] == "PARTIAL"  # model-judged scenarios were not run, so never PASS


def test_claim_stage_reports_retraction_not_tested_when_no_flagged_record():
    sc = acc.claim_verification_stage(_live_openalex(retracted=False))["scenarios"]
    assert sc["retraction_or_correction"]["status"] == "NOT_TESTED"


def test_claim_stage_with_a_verifier_checks_expected_outcomes():
    quote = "four foundational principles, Findability, Accessibility, Interoperability, and Reusability"
    sc = acc.claim_verification_stage(_live_openalex(), ScriptedVerifier("supports", quote),
                                      {"status": "configured"})["scenarios"]
    assert sc["supported"]["status"] == "PASS"
    assert sc["contradicted"]["status"] == "FAIL"  # a verifier that always supports is caught


def test_claim_stage_unavailable_verifier_must_abstain():
    from sycophancy_search.claim_verification import VerifierUnavailable

    def down(claim, evidence):
        raise VerifierUnavailable("no model")
    sc = acc.claim_verification_stage(_live_openalex(), down, {"status": "configured"})["scenarios"]
    assert sc["supported"]["status"] == "TEMPORARILY_UNAVAILABLE" and sc["supported"]["outcome"] == "unverified"


def test_paused_free_source_is_temporarily_unavailable_not_policy_blocked():
    from sycophancy_search.source_registry import load_registry
    rows = {s["id"]: s for s in load_registry()["sources"]}
    calls = []
    result, items = acc.evaluate_source(rows["patentsview"],
                                        {"patents_ip": {"USPTO PatentsView": lambda q, n: calls.append(q) or []}},
                                        live=True, size=5)
    assert result["status"] == "TEMPORARILY_UNAVAILABLE" and items == [] and calls == []
    assert result["transport_status"] == "provider_paused"
    assert result["mac_fallback"]["recommendation"] == "not_appropriate"
    assert "Paused" in result["reasons"][0]
    restricted, _ = acc.evaluate_source(rows["jstor"], {}, live=True, size=5)
    assert restricted["status"] == "POLICY_BLOCKED"


def test_uspto_drawings_are_a_separate_capability_row(monkeypatch):
    from sycophancy_search.facets import uspto_odp
    from sycophancy_search.source_registry import source as reg_source
    odp = reg_source("uspto_odp")
    monkeypatch.delenv("USPTO_ODP_API_KEY", raising=False)
    assert acc.drawing_acceptance(odp, live=True, items=[])["status"] == "CREDENTIAL_REQUIRED"
    monkeypatch.setenv("USPTO_ODP_API_KEY", "x")
    rec = item(1, provider="USPTO Open Data Portal", facet="patents_ip", application_number="16123456")
    rec.identifiers["application_number"] = "16123456"
    monkeypatch.setattr(uspto_odp, "list_drawing_documents",
                        lambda n: [{"document_identifier": "D", "download_hosts": ["api.uspto.gov"]}])
    row = acc.drawing_acceptance(odp, live=True, items=[rec])
    assert row["capability"] == "patent_drawings" and row["status"] == "PASS"
    monkeypatch.setattr(uspto_odp, "list_drawing_documents", lambda n: [])
    assert acc.drawing_acceptance(odp, live=True, items=[rec])["status"] == "ADAPTER_ERROR"
    assert acc.drawing_acceptance(reg_source("epo_ops"), live=True, items=[rec]) is None
