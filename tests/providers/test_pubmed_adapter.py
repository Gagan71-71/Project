"""PubMed (NCBI E-utilities) adapter: esearch + efetch through the secure transport, offline."""
from __future__ import annotations

import json
from urllib.parse import parse_qs, urlsplit

import pytest

from sycophancy_search import providers
from sycophancy_search.providers import ProviderResponseError

from provider_fakes import ScriptedResponse as R

KEY = "ncbi-test-key-0123456789abcdef"


def _esearch(ids, count=None):
    return {"header": {"type": "esearch"}, "esearchresult": {
        "count": str(len(ids) if count is None else count), "retmax": str(len(ids)), "retstart": "0",
        "idlist": list(ids)}}


def _article(pmid, *, title="Synthetic title", doi="", pmc="", year="2021", pub_types=("Journal Article",),
             abstract=(("BACKGROUND", "Synthetic background."), (None, "Synthetic finding.")), relations=(),
             medline_date=None):
    ids = f'<ArticleId IdType="pubmed">{pmid}</ArticleId>'
    ids += f'<ArticleId IdType="doi">{doi}</ArticleId>' if doi else ""
    ids += f'<ArticleId IdType="pmc">{pmc}</ArticleId>' if pmc else ""
    date = f"<MedlineDate>{medline_date}</MedlineDate>" if medline_date else f"<Year>{year}</Year>"
    abstract_xml = "".join(f'<AbstractText Label="{label}">{text}</AbstractText>' if label else
                           f"<AbstractText>{text}</AbstractText>" for label, text in abstract)
    rel_xml = "".join(f'<CommentsCorrections RefType="{t}"><RefSource>Synthetic J</RefSource><PMID>{p}</PMID>'
                      f"</CommentsCorrections>" for t, p in relations)
    return (f'<PubmedArticle><MedlineCitation Status="MEDLINE"><PMID Version="1">{pmid}</PMID>'
            f'<Article><Journal><JournalIssue><PubDate>{date}</PubDate></JournalIssue>'
            f"<Title>Synthetic Journal</Title></Journal><ArticleTitle>{title}</ArticleTitle>"
            f"<Abstract>{abstract_xml}</Abstract>"
            "<AuthorList><Author><LastName>Doe</LastName><Initials>J</Initials></Author>"
            "<Author><CollectiveName>Synthetic Consortium</CollectiveName></Author></AuthorList>"
            "<PublicationTypeList>" + "".join(f"<PublicationType>{t}</PublicationType>" for t in pub_types)
            + "</PublicationTypeList></Article>"
            "<MeshHeadingList><MeshHeading><DescriptorName>Humans</DescriptorName></MeshHeading></MeshHeadingList>"
            "<KeywordList><Keyword>synthetic</Keyword></KeywordList>"
            f"<CommentsCorrectionsList>{rel_xml}</CommentsCorrectionsList></MedlineCitation>"
            f"<PubmedData><ArticleIdList>{ids}</ArticleIdList>"
            "<ReferenceList><Reference><ArticleIdList><ArticleId IdType=\"doi\">10.5555/cited</ArticleId>"
            "</ArticleIdList></Reference></ReferenceList></PubmedData></PubmedArticle>")


def _efetch(*articles):
    return ('<?xml version="1.0"?><!DOCTYPE PubmedArticleSet PUBLIC "-//NLM//DTD PubMedArticle//EN" '
            '"https://dtd.nlm.nih.gov/ncbi/pubmed/out/pubmed_250101.dtd"><PubmedArticleSet>'
            + "".join(articles) + "</PubmedArticleSet>")


def _params(call):
    return {k: v[0] for k, v in parse_qs(urlsplit(call["url"]).query).items()}


@pytest.fixture
def ncbi_env(monkeypatch):
    monkeypatch.delenv("NCBI_API_KEY", raising=False)
    monkeypatch.delenv("NCBI_EMAIL", raising=False)
    monkeypatch.setattr(providers, "_NCBI_LAST_REQUEST_AT", None)


def test_pubmed_is_registered_everywhere_providers_are_listed():
    from sycophancy_search.facets.search import FACET_PROVIDERS
    assert providers.PROVIDERS["PubMed"] is providers.search_pubmed
    assert providers.PROVIDER_HOSTS["PubMed"] == "eutils.ncbi.nlm.nih.gov"
    assert "eutils.ncbi.nlm.nih.gov" in providers.ALLOWED_PROVIDER_HOSTS
    assert "PubMed" in FACET_PROVIDERS["articles"]


def test_esearch_then_efetch_in_relevance_order(transport, ncbi_env):
    transport.script += [R(_esearch(["300", "100", "200"], count=3)),
                         R(_efetch(_article("100", doi="10.5555/A.B", pmc="PMC77"), _article("200"),
                                   _article("300", title="Third <i>italic</i> title")))]
    rows = providers.search_pubmed("vitamin D", 20)
    assert [r["pmid"] for r in rows] == ["300", "100", "200"]  # esearch ranking kept
    search, fetch = transport.calls
    assert urlsplit(search["url"]).path.endswith("/esearch.fcgi")
    assert _params(search) == {"db": "pubmed", "term": "vitamin D", "retmode": "json", "retmax": "20",
                               "retstart": "0", "sort": "relevance", "tool": providers.NCBI_TOOL}
    assert urlsplit(fetch["url"]).path.endswith("/efetch.fcgi")
    assert _params(fetch)["id"] == "300,100,200" and _params(fetch)["retmode"] == "xml"
    assert search["timeout"] == 25 and fetch["timeout"] == 35
    assert search["proxies"] == {"https": "http://proxy.example:3128"} and search["allow_redirects"] is False
    row = rows[1]
    assert (row["doi"], row["pmcid"], row["source"], row["year"]) == ("10.5555/A.B", "PMC77", "PubMed", 2021)
    assert row["url"] == "https://pubmed.ncbi.nlm.nih.gov/100/"
    assert row["abstract"] == "BACKGROUND: Synthetic background. Synthetic finding."
    assert row["authors"] == "Doe J; Synthetic Consortium" and row["venue"] == "Synthetic Journal"
    assert row["keywords"] == ["synthetic"] and row["mesh_terms"] == ["Humans"]
    assert row["access_evidence"] == [{"provider": "PubMed", "field": "ArticleIdList.pmc", "value": "PMC77"}]
    assert rows[0]["title"] == "Third italic title"
    assert set(providers._CORE_FIELDS) <= set(row)


def test_doi_falls_back_to_elocation_and_medline_date_gives_year(transport, ncbi_env):
    xml = _efetch(_article("5", medline_date="1998 Dec-1999 Jan").replace(
        "<ArticleTitle>", '<ELocationID EIdType="doi">10.5555/eloc</ELocationID><ArticleTitle>'))
    transport.script += [R(_esearch(["5"])), R(xml)]
    row = providers.search_pubmed("q", 5)[0]
    assert row["doi"] == "10.5555/eloc" and row["year"] == 1998


def test_retraction_and_correction_links_are_kept(transport, ncbi_env):
    transport.script += [R(_esearch(["10", "11"])), R(_efetch(
        _article("10", pub_types=("Journal Article", "Retracted Publication"), relations=[("RetractionIn", "11")]),
        _article("11", title="Retraction notice", pub_types=("Retraction of Publication",),
                 relations=[("RetractionOf", "10")])))]
    retracted, notice = providers.search_pubmed("q", 5)
    assert retracted["is_retracted"] is True
    assert retracted["pubmed_relations"] == [{"relation": "RetractionIn", "pmid": "11", "ref_source": "Synthetic J"}]
    assert notice["publication_type"] == "Retraction of Publication"
    assert notice["pubmed_relations"][0]["relation"] == "RetractionOf"


def test_zero_hits_is_zero_results_without_an_efetch_call(transport, ncbi_env):
    transport.script += [R({"esearchresult": {"count": "0", "retmax": "0", "retstart": "0", "idlist": [],
                                              "errorlist": {"phrasesnotfound": ["zzzz"]}}})]
    rows, errors, diags = providers.search_all("zzzz", 5, providers=["PubMed"], return_diagnostics=True)
    assert rows == [] and errors == [] and diags[0]["status"] == "zero_results"
    assert len(transport.calls) == 1


def test_pubmed_paginates_with_retstart(transport, ncbi_env):
    ids1, ids2 = [str(1000 + i) for i in range(100)], [str(2000 + i) for i in range(20)]
    transport.script += [R(_esearch(ids1, count=120)), R(_efetch(*(_article(i) for i in ids1))),
                         R(_esearch(ids2, count=120)), R(_efetch(*(_article(i) for i in ids2)))]
    rows = providers.search_pubmed("q", 150)
    assert len(rows) == 120
    assert [_params(c).get("retstart") for c in transport.calls[::2]] == ["0", "100"]
    assert {_params(c)["retmax"] for c in transport.calls[::2]} == {"100"}


@pytest.mark.parametrize("body", [{"esearchresult": {"ERROR": "Invalid query syntax"}}, {"result": {}},
                                  {"esearchresult": {"count": "x", "idlist": []}},
                                  {"esearchresult": {"count": "2", "idlist": ["1", "two"]}}])
def test_esearch_errors_and_bad_shapes_are_malformed(transport, ncbi_env, body):
    transport.script += [R(body)]
    _, _, diags = providers.search_all("q", 5, providers=["PubMed"], return_diagnostics=True)
    assert diags[0]["status"] == "provider_malformed_response" and transport.cache_puts == []


@pytest.mark.parametrize("xml", ["<html>maintenance</html", "<eSummaryResult/>"])
def test_efetch_that_is_not_a_pubmed_article_set_is_malformed(transport, ncbi_env, xml):
    transport.script += [R(_esearch(["1"])), R(xml)]
    with pytest.raises(ProviderResponseError):
        providers.search_pubmed("q", 5)


def test_api_key_and_email_come_from_env_and_never_reach_diagnostics(transport, ncbi_env, monkeypatch):
    monkeypatch.setenv("NCBI_API_KEY", KEY)
    monkeypatch.setenv("NCBI_EMAIL", "researcher@example.org")
    transport.script += [R(_esearch(["1"])), R(_efetch(_article("1")))]
    rows, errors, diags = providers.search_all("q", 5, providers=["PubMed"], return_diagnostics=True)
    assert rows and _params(transport.calls[0])["api_key"] == KEY  # sent to NCBI only
    assert _params(transport.calls[0])["email"] == "researcher@example.org"
    blob = json.dumps(diags) + " ".join(errors)
    assert KEY not in blob and "researcher@example.org" not in blob and "REDACTED" in blob
    assert all(event["credential_sent"] for event in diags[0]["requests"])


def test_rejected_api_key_is_invalid_credential_not_zero_results(transport, ncbi_env, monkeypatch):
    monkeypatch.setenv("NCBI_API_KEY", KEY)
    transport.script += [R({"error": "API key invalid", "api-key": KEY, "type": "invalid", "status": "unknown"},
                           status=400)]
    rows, errors, diags = providers.search_all("q", 5, providers=["PubMed"], return_diagnostics=True)
    assert rows == [] and diags[0]["status"] == "blocked_invalid_credential"
    assert diags[0]["status_group"] == "credentials_invalid" and len(transport.calls) == 1
    assert KEY not in json.dumps(diags) + " ".join(errors)


def test_other_400_without_key_stays_an_error(transport, ncbi_env):
    transport.script += [R({"error": "bad request"}, status=400)]
    _, _, diags = providers.search_all("q", 5, providers=["PubMed"], return_diagnostics=True)
    assert diags[0]["status"] == "error" and diags[0]["error_class"] == "http_4xx"


@pytest.mark.parametrize("key,interval", [(None, 0.34), (KEY, 0.11)])
def test_requests_are_paced_to_ncbi_limits(transport, ncbi_env, monkeypatch, key, interval):
    if key:
        monkeypatch.setenv("NCBI_API_KEY", key)
    clock = iter([100.0, 100.0, 100.01, 100.01 + interval])
    monkeypatch.setattr(providers.time, "monotonic", lambda: next(clock))
    transport.script += [R(_esearch(["1"])), R(_efetch(_article("1")))]
    providers.search_pubmed("q", 5)
    assert transport.sleeps == [pytest.approx(interval - 0.01)]
