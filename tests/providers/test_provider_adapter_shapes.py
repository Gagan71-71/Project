"""Adapter identifier preservation, normalised fields, response-shape checks and pagination."""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from sycophancy_search import providers
from sycophancy_search.providers import ProviderResponseError

from provider_fakes import ScriptedResponse as R

FIXTURES = Path(__file__).resolve().parents[2] / "benchmark/fixtures/provider_scenarios"
FILES = {"OpenAlex": "openalex.json", "Crossref": "crossref.json", "Semantic Scholar": "semantic_scholar.json",
         "arXiv": "arxiv.json", "Europe PMC": "europe_pmc.json"}
CORE = set(providers._CORE_FIELDS)


def _body(provider, scenario="P01"):
    document = json.loads((FIXTURES / FILES[provider]).read_text(encoding="utf-8"))
    return [r for r in document["scenarios"][scenario]["responses"] if r["status"] == 200][0]["body"]


def _params(call):
    return {k: v[0] for k, v in parse_qs(urlsplit(call["url"]).query).items()}


@pytest.mark.parametrize("provider", list(FILES))
def test_every_adapter_returns_the_normalised_core_fields(transport, provider):
    transport.script.append(R(_body(provider)))
    rows = providers.PROVIDERS[provider]("q", 20)
    assert rows
    for row in rows:
        assert CORE <= set(row)
        assert row["source"] == provider
        assert isinstance(row["keywords"], list)
        assert not row["doi"].lower().startswith(("http", "doi:"))


def test_openalex_preserves_pmid_and_pmcid(transport):
    transport.script.append(R({"meta": {"count": 1}, "results": [{
        "id": "https://openalex.org/W1", "doi": "https://doi.org/10.1/ABC", "title": "T",
        "ids": {"pmid": "https://pubmed.ncbi.nlm.nih.gov/12345", "pmcid": "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC678"}}]}))
    row = providers.search_openalex("q", 5)[0]
    assert (row["doi"], row["pmid"], row["pmcid"], row["openalex_id"]) == ("10.1/ABC", "12345", "PMC678",
                                                                           "https://openalex.org/W1")


def test_semantic_scholar_preserves_pubmed_pmc_and_arxiv_ids(transport):
    transport.script.append(R({"total": 1, "data": [{"paperId": "p1", "title": "T",
        "externalIds": {"DOI": "10.2/x", "PubMed": "777", "PubMedCentral": "888", "ArXiv": "2101.00001"}}]}))
    row = providers.search_semantic_scholar("q", 5)[0]
    assert (row["pmid"], row["pmcid"], row["arxiv_id"], row["semantic_scholar_id"]) == ("777", "PMC888",
                                                                                         "2101.00001", "p1")


def test_semantic_scholar_empty_search_without_data_key_is_zero_results(transport):
    transport.script.append(R({"total": 0, "offset": 0}))
    assert providers.search_semantic_scholar("q", 5) == []


def test_semantic_scholar_missing_data_with_hits_is_malformed(transport):
    transport.script.append(R({"total": 4, "offset": 0}))
    with pytest.raises(ProviderResponseError):
        providers.search_semantic_scholar("q", 5)


def test_crossref_missing_message_is_malformed(transport):
    transport.script.append(R({"status": "failed"}))
    with pytest.raises(ProviderResponseError):
        providers.search_crossref("q", 5)


def test_arxiv_keeps_old_style_identifiers_whole(transport):
    transport.script.append(R('<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/hep-th/9901001v2</id>'
                              '<title>T</title><published>1999-01-01T00:00:00Z</published></entry></feed>'))
    row = providers.search_arxiv("q", 5)[0]
    assert row["arxiv_id"] == "hep-th/9901001v2" and row["year"] == 1999


def test_arxiv_links_use_https(transport):
    transport.script.append(R('<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/2401.00001v1</id>'
                              '<title>T</title><published>2024-01-01T00:00:00Z</published></entry></feed>'))
    row = providers.search_arxiv("q", 5)[0]
    assert row["url"] == "https://arxiv.org/abs/2401.00001v1" and row["arxiv_id"] == "2401.00001v1"


def test_arxiv_error_entry_is_not_a_result(transport):
    transport.script.append(R('<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/api/errors#x</id>'
                              '<title>Error</title><summary>incorrect id format</summary></entry></feed>'))
    with pytest.raises(ProviderResponseError):
        providers.search_arxiv("q", 5)
    assert transport.cache_puts == []


def test_arxiv_non_xml_is_malformed(transport):
    transport.script.append(R("<html>maintenance</html"))
    with pytest.raises(ProviderResponseError):
        providers.search_arxiv("q", 5)


def test_arxiv_empty_feed_is_zero_results(transport):
    transport.script.append(R('<feed xmlns="http://www.w3.org/2005/Atom" xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/">'
                              "<opensearch:totalResults>0</opensearch:totalResults></feed>"))
    assert providers.search_arxiv("q", 5) == []


def test_europe_pmc_core_fields_and_identifiers(transport):
    transport.script.append(R({"hitCount": 1, "resultList": {"result": [{
        "id": "123", "source": "MED", "pmid": "123", "pmcid": "PMC9", "doi": "https://doi.org/10.3/Y", "title": "T",
        "pubYear": "2019", "journalInfo": {"journal": {"title": "J Synth"}},
        "pubTypeList": {"pubType": ["review", "research-article"]}, "keywordList": {"keyword": ["a", "b"]}}]}}))
    row = providers.search_europe_pmc("q", 5)[0]
    assert (row["pmid"], row["pmcid"], row["doi"], row["year"]) == ("123", "PMC9", "10.3/Y", 2019)
    assert row["venue"] == "J Synth" and row["publication_type"] == "review; research-article"
    assert row["keywords"] == ["a", "b"] and (row["europepmc_id"], row["europepmc_source"]) == ("123", "MED")


def test_europe_pmc_zero_hits_without_result_list_is_empty(transport):
    transport.script.append(R({"hitCount": 0}))
    assert providers.search_europe_pmc("q", 5) == []


def test_europe_pmc_missing_result_list_with_hits_is_malformed(transport):
    transport.script.append(R({"hitCount": 12}))
    with pytest.raises(ProviderResponseError):
        providers.search_europe_pmc("q", 5)


# --- Pagination -----------------------------------------------------------------

def _openalex_page(n, total):
    return R({"meta": {"count": total}, "results": [{"id": f"W{i}", "title": f"T{i}"} for i in range(n)]})


def test_small_requests_stay_a_single_unpaginated_call(transport):
    transport.script.append(_openalex_page(50, 5000))
    providers.search_openalex("q", 50)
    assert len(transport.calls) == 1
    assert "page" not in _params(transport.calls[0]) and _params(transport.calls[0])["per-page"] == "50"


def test_openalex_pages_with_constant_page_size(transport):
    transport.script += [_openalex_page(100, 5000), _openalex_page(100, 5000), _openalex_page(100, 5000)]
    rows = providers.search_openalex("q", 250)
    assert len(rows) == 250
    pages = [_params(c) for c in transport.calls]
    assert [p.get("page") for p in pages] == [None, "2", "3"]
    assert {p["per-page"] for p in pages} == {"100"}


def test_pagination_stops_on_a_short_page(transport):
    transport.script += [_openalex_page(100, 130), _openalex_page(30, 130)]
    assert len(providers.search_openalex("q", 400)) == 130
    assert len(transport.calls) == 2


def test_pagination_is_capped(transport, monkeypatch):
    monkeypatch.setattr(providers, "MAX_PAGES", 2)
    transport.script += [_openalex_page(100, 9000), _openalex_page(100, 9000)]
    assert len(providers.search_openalex("q", 1000)) == 200
    assert len(transport.calls) == 2


def test_crossref_uses_offsets(transport):
    page = lambda n: R({"message": {"total-results": 500, "items": [{"DOI": f"10.1/{i}", "title": ["t"]} for i in range(n)]}})
    transport.script += [page(100), page(50)]
    providers.search_crossref("q", 150)
    assert [_params(c).get("offset") for c in transport.calls] == [None, "100"]


def test_semantic_scholar_follows_next_and_offset(transport):
    transport.script += [R({"total": 300, "next": 100, "data": [{"paperId": str(i)} for i in range(100)]}),
                         R({"total": 300, "data": [{"paperId": str(i)} for i in range(20)]})]
    assert len(providers.search_semantic_scholar("q", 200)) == 120
    assert [_params(c).get("offset") for c in transport.calls] == [None, "100"]


def test_arxiv_pages_with_start_and_three_second_pause(transport):
    def feed(n, start):
        entries = "".join(f"<entry><id>http://arxiv.org/abs/2401.{start + i:05d}v1</id><title>t</title></entry>" for i in range(n))
        return R('<feed xmlns="http://www.w3.org/2005/Atom" xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/">'
                 f"<opensearch:totalResults>150</opensearch:totalResults>{entries}</feed>")
    transport.script += [feed(100, 0), feed(50, 100)]
    assert len(providers.search_arxiv("q", 150)) == 150
    assert [_params(c)["start"] for c in transport.calls] == ["0", "100"]
    assert transport.sleeps == [3.0]


def test_europe_pmc_uses_cursor_mark_when_paginating(transport):
    page = lambda n, cursor: R({"hitCount": 900, "nextCursorMark": cursor,
                                "resultList": {"result": [{"id": f"{cursor}{i}", "title": "t"} for i in range(n)]}})
    transport.script += [page(100, "AoE1"), page(100, "AoE2")]
    assert len(providers.search_europe_pmc("q", 200)) == 200
    assert [_params(c)["cursorMark"] for c in transport.calls] == ["*", "AoE1"]
