"""RS-08: licence/access classification stored per source, with evidence; unknown stays unknown."""
from __future__ import annotations

import pytest

from sycophancy_search import providers
from sycophancy_search.licensing.source_access import (
    attach_source_access, classify_source_access, normalise_licence, source_access_by_provider,
)

from provider_fakes import ScriptedResponse as R


def test_openalex_licence_and_oa_flag_are_captured_with_evidence(transport):
    transport.script.append(R({"meta": {"count": 1}, "results": [{
        "id": "W1", "title": "T", "primary_location": {"license": "cc-by", "is_oa": True, "version": "publishedVersion",
                                                       "source": {"display_name": "J"}}}]}))
    row = providers.search_openalex("q", 5)[0]
    result = classify_source_access(row["access_evidence"])
    assert result["provider"] == "OpenAlex"
    assert result["licence"]["status"] == "declared"
    assert result["licence"]["terms"] == [{"kind": "versionless", "term": "CC-BY-?", "raw": "cc-by"}]
    assert result["licence"]["evidence"] == [{"provider": "OpenAlex", "field": "primary_location.license",
                                              "value": "cc-by"}]
    assert result["access"]["status"] == "open_access"


def test_crossref_licence_urls_are_normalised(transport):
    transport.script.append(R({"message": {"total-results": 1, "items": [{
        "DOI": "10.5555/x", "title": ["T"], "license": [
            {"URL": "https://creativecommons.org/licenses/by-nc/4.0/", "content-version": "vor", "start": {"x": 1}},
            {"URL": "https://publisher.example/tdm-licence", "content-version": "tdm"}]}]}}))
    row = providers.search_crossref("q", 5)[0]
    result = classify_source_access(row["access_evidence"], "Crossref")
    assert [t["term"] for t in result["licence"]["terms"]] == ["CC-BY-NC-4.0", "https://publisher.example/tdm-licence"]
    assert [t["kind"] for t in result["licence"]["terms"]] == ["spdx", "unrecognised"]
    assert result["access"]["status"] == "unknown"  # Crossref states no OA flag here


def test_europe_pmc_and_semantic_scholar_flags(transport):
    transport.script.append(R({"hitCount": 1, "resultList": {"result": [{
        "id": "1", "source": "MED", "title": "T", "isOpenAccess": "N", "inPMC": "N"}]}}))
    row = providers.search_europe_pmc("q", 5)[0]
    result = classify_source_access(row["access_evidence"], "Europe PMC")
    assert result["access"]["status"] == "not_open_access" and result["licence"]["status"] == "unknown"
    transport.script.append(R({"total": 1, "data": [{"paperId": "p", "title": "T", "isOpenAccess": True,
                                                     "openAccessPdf": {"url": "https://x.invalid/a.pdf",
                                                                       "status": "GREEN", "license": "CCBY"}}]}))
    row = providers.search_semantic_scholar("q", 5)[0]
    result = classify_source_access(row["access_evidence"], "Semantic Scholar")
    assert result["access"]["status"] == "open_access" and result["licence"]["status"] == "declared"
    assert all("url" not in str(e["field"]).lower() for e in row["access_evidence"])  # PDF URL is not evidence


def test_no_evidence_stays_unknown_and_oa_never_implies_a_licence():
    assert classify_source_access([], "arXiv")["licence"]["status"] == "unknown"
    assert classify_source_access([], "arXiv")["access"]["status"] == "unknown"
    oa_only = [{"provider": "OpenAlex", "field": "primary_location.is_oa", "value": True}]
    result = classify_source_access(oa_only)
    assert result["access"]["status"] == "open_access" and result["licence"]["status"] == "unknown"
    pmc_only = [{"provider": "PubMed", "field": "ArticleIdList.pmc", "value": "PMC1"}]
    result = classify_source_access(pmc_only)
    assert (result["licence"]["status"], result["access"]["status"]) == ("unknown", "unknown")
    assert result["access"]["evidence"] == pmc_only  # kept as evidence, not turned into a conclusion


def test_contradicting_flags_are_reported_not_resolved():
    evidence = [{"provider": "X", "field": "isOpenAccess", "value": "Y"},
                {"provider": "X", "field": "isOpenAccess", "value": "N"}]
    assert classify_source_access(evidence)["access"]["status"] == "conflicting"


def test_classification_is_kept_per_provider_never_pooled_across_providers():
    records = [
        {"source": "OpenAlex", "access_evidence": [{"provider": "OpenAlex", "field": "primary_location.license",
                                                    "value": "cc-by"}]},
        {"source": "Crossref"},
        {"source": "Europe PMC", "access_evidence": [{"provider": "Europe PMC", "field": "isOpenAccess", "value": "N"}]},
    ]
    by_provider = source_access_by_provider(records)
    assert by_provider["OpenAlex"]["licence"]["status"] == "declared"
    assert by_provider["Crossref"]["licence"]["status"] == "unknown"  # not borrowed from OpenAlex
    assert by_provider["Europe PMC"]["access"]["status"] == "not_open_access"
    assert by_provider["OpenAlex"]["access"]["status"] == "unknown"


def test_attach_stores_the_classification_on_the_record():
    record = attach_source_access({"source": "PubMed"})
    assert record["source_access"]["PubMed"]["licence"]["status"] == "unknown"


@pytest.mark.parametrize("text,term", [("http://creativecommons.org/publicdomain/zero/1.0/", "CC0-1.0"),
                                        ("https://creativecommons.org/licenses/by/4.0/legalcode", "CC-BY-4.0"),
                                        ("CC BY-NC-ND 4.0", "CC-BY-NC-ND-4.0")])
def test_licence_normalisation(text, term):
    assert normalise_licence(text)["term"] == term
