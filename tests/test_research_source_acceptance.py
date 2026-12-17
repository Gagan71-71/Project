"""The research-source acceptance harness: per-source statuses, OpenAlex baseline, no secrets."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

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
    by_id = {r["id"]: r["status"] for r in report["sources"]}
    assert report["sources"][0]["id"] == "openalex"
    assert by_id["google_scholar"] == "RESTRICTED" and by_id["jstor"] == "RESTRICTED"
    assert by_id["fbi_vault"] == "MANUAL_ONLY" and by_id["google_patents"] == "MANUAL_ONLY"
    assert by_id["openalex"] == "NOT_TESTED" and by_id["epo_ops"] == "NOT_TESTED"
    md = (tmp_path / "research_source_acceptance.md").read_text()
    assert "no overall percentage" in md and "%" not in md.split("## ")[0].replace("Abstracts %", "")


def test_missing_required_credential_is_blocked_without_a_request(monkeypatch):
    monkeypatch.delenv("CORE_API_KEY", raising=False)
    called = []
    adapters = {"articles": {"CORE": lambda q, n: called.append(q) or []}}
    src = source("core", provider="CORE", credential_env=["CORE_API_KEY"], credential_required=True)
    result, _ = acc.evaluate_source(src, adapters, live=True, size=5)
    assert result["status"] == "BLOCKED_CREDENTIAL" and called == []
    assert result["credentials"] == {"CORE_API_KEY": "not set"}
    lens = source("lens", category="patent_ip", facet="patents_ip", provider="Lens", credential_env=["LENS_API_TOKEN"],
                  credential_required=True, live_acceptance_status="BLOCKED_ACCESS_APPROVAL")
    monkeypatch.delenv("LENS_API_TOKEN", raising=False)
    assert acc.evaluate_source(lens, {"patents_ip": {"Lens": lambda q, n: []}}, live=True, size=5)[0]["status"] \
        == "BLOCKED_ACCESS_APPROVAL"


def test_credential_values_are_reported_as_presence_only(monkeypatch):
    monkeypatch.setenv("CORE_API_KEY", "super-secret-core-key")
    src = source("core", provider="CORE", credential_env=["CORE_API_KEY"], credential_required=True)
    result, _ = acc.evaluate_source(src, {"articles": {"CORE": lambda q, n: [item(1, "CORE", "10.1234/x")]}},
                                    live=True, size=5)
    assert result["credentials"] == {"CORE_API_KEY": "set"}
    assert "super-secret-core-key" not in json.dumps(result, default=str)


@pytest.mark.parametrize("exc, events, expected", [
    (transport.SecureEgressError("SYCO_PUBLIC_EGRESS_PROXY is not set"), [], "BLOCKED_NETWORK"),
    (transport.ProviderRequestError("tunnel refused"), [{"error": "ProxyTunnelRefused"}], "BLOCKED_NETWORK"),
    (patents.ProviderPaused("paused"), [], "BLOCKED_ACCESS_APPROVAL"),
    (transport.ProviderRequestError("HTTP 503"), [{"http_status": 503}], "FAIL"),
    (transport.ProviderRequestError("HTTP 429"), [{"http_status": 429}], "FAIL"),
    # Asked for authentication and no token configured: a missing credential, not a broken source.
    (transport.ProviderRequestError("HTTP 401"), [{"http_status": 401}], "BLOCKED_CREDENTIAL"),
])
def test_failures_map_to_their_own_status(exc, events, expected):
    def adapter(q, n):
        transport._REQUEST_EVENTS.extend(events)
        raise exc
    result, items = acc.evaluate_source(source("openalex"), {"articles": {"OpenAlex": adapter}}, live=True, size=5)
    assert result["status"] == expected and items == []


def test_empty_answer_for_a_known_query_is_a_fail_not_a_success():
    result, _ = acc.evaluate_source(source("openalex"), {"articles": {"OpenAlex": lambda q, n: []}},
                                    live=True, size=5)
    assert result["status"] == "FAIL"


def test_records_missing_provenance_or_https_are_partial():
    bad = item(2, doi="10.1234/y")
    bad.provenance.clear()
    result, _ = acc.evaluate_source(source("openalex"), {"articles": {"OpenAlex": lambda q, n: [item(1, doi="10.1234/x"), bad]}},
                                    live=True, size=5)
    assert result["status"] == "PARTIAL"
    assert any("provenance" in r for r in result["reasons"])


def test_patent_sources_are_never_accepted_on_metadata_alone():
    rec = item(1, provider="EPO OPS", facet="patents_ip", record_type="patent_publication",
               publication_number="EP1234567A1")
    src = source("epo_ops", category="patent_ip", facet="patents_ip", provider="EPO OPS")
    result, _ = acc.evaluate_source(src, {"patents_ip": {"EPO OPS": lambda q, n: [rec]}}, live=True, size=5)
    assert result["status"] == "PARTIAL"
    assert result["patent_data_types"]["drawings"].startswith("NOT_TESTED")
    assert set(result["patent_data_types"]) == set(acc.PATENT_DATA_TYPES)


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


def test_live_exit_code_follows_the_openalex_baseline_only(tmp_path, monkeypatch):
    from sycophancy_search.facets import search
    monkeypatch.setitem(search.FACET_PROVIDERS["articles"], "OpenAlex",
                        lambda q, n: (_ for _ in ()).throw(transport.SecureEgressError("SYCO_PUBLIC_EGRESS_PROXY")))
    assert acc.main(["--live", "--only", "wikidata", "--out-dir", str(tmp_path)]) == 3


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
    assert sc["supported"]["status"] == "BLOCKED_NETWORK" and sc["supported"]["outcome"] == "unverified"


def test_paused_free_source_is_blocked_on_the_provider_not_restricted():
    from sycophancy_search.source_registry import load_registry
    rows = {s["id"]: s for s in load_registry()["sources"]}
    calls = []
    result, items = acc.evaluate_source(rows["patentsview"],
                                        {"patents_ip": {"USPTO PatentsView": lambda q, n: calls.append(q) or []}},
                                        live=True, size=5)
    assert result["status"] == "BLOCKED_ACCESS_APPROVAL" and items == [] and calls == []
    assert "Paused" in result["reasons"][0]
    restricted, _ = acc.evaluate_source(rows["jstor"], {}, live=True, size=5)
    assert restricted["status"] == "RESTRICTED"
