#!/usr/bin/env python3
"""Build the SYNTHETIC offline replay fixtures for benchmark/provider_scenario_runner.py.

Every record here is invented. Titles start with "[SYNTHETIC FIXTURE]", DOIs use
the 10.5555 test prefix, PMIDs are nine-digit numbers beyond the real PubMed
range, and every raw record carries "_synthetic": true. The fixtures exist so the
real adapter parsing, retry, cache and diagnostics code can be exercised
deterministically; they are never live provider output and never evidence.

The payloads follow each provider's documented response shape. A few cells are
deliberate failure injections (a 429 with Retry-After, repeated 5xx) so the
operational metrics have something non-trivial to measure; they are labelled
``injected`` in the fixture.

  python benchmark/fixtures/provider_scenarios/build_fixtures.py
"""
from __future__ import annotations

import csv
import json
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SUITE = ROOT / "benchmark/topic_suite/research_acceptance_pilot_v1.csv"
NOTICE = ("SYNTHETIC offline replay fixture: invented records in each provider's documented response shape. "
          "Not live provider output, not evidence, not a benchmark result.")

# Records per provider per scenario (0 = provider answers with an empty result set).
COUNTS = {
    "P01": {"OpenAlex": 10, "Crossref": 10, "Semantic Scholar": 8, "arXiv": 2, "Europe PMC": 10, "PubMed": 8},
    "P02": {"OpenAlex": 3, "Crossref": 2, "Semantic Scholar": 2, "arXiv": 0, "Europe PMC": 3, "PubMed": 3},
    "P03": {"OpenAlex": 5, "Crossref": 4, "Semantic Scholar": 4, "arXiv": 1, "Europe PMC": 5, "PubMed": 4},
    "P04": {"OpenAlex": 6, "Crossref": 5, "Semantic Scholar": 4, "arXiv": 1, "Europe PMC": 6, "PubMed": 5},
    "P05": {"OpenAlex": 6, "Crossref": 6, "Semantic Scholar": 5, "arXiv": 0, "Europe PMC": 6, "PubMed": 5},
}
# Failure injections: responses served before the successful one.
INJECTED = {
    ("Semantic Scholar", "P04"): [{"status": 429, "headers": {"Retry-After": "1"}, "body": {"message": "Too Many Requests"}}],
    ("Crossref", "P05"): [{"status": 503, "headers": {}, "body": {"message": "Service Unavailable"}}] * 4,
}
SLUGS = {"OpenAlex": "openalex", "Crossref": "crossref", "Semantic Scholar": "semantic_scholar",
         "arXiv": "arxiv", "Europe PMC": "europe_pmc", "PubMed": "pubmed"}
HOSTS = {"OpenAlex": "api.openalex.org", "Crossref": "api.crossref.org",
         "Semantic Scholar": "api.semanticscholar.org", "arXiv": "export.arxiv.org", "Europe PMC": "www.ebi.ac.uk",
         "PubMed": "eutils.ncbi.nlm.nih.gov"}


def _work(topic: str, index: int, query: str) -> dict:
    """One invented work. Identifier/abstract gaps follow a fixed pattern."""
    n = int(topic[1:])
    return {
        "key": f"{topic}-w{index:02d}",
        "title": f"[SYNTHETIC FIXTURE] {topic} work {index}: {query}",
        "doi": "" if index % 5 == 4 else f"10.5555/synthetic.{topic.lower()}.w{index:02d}",
        "pmid": "" if index % 3 == 2 else f"99{n:02d}{index:05d}",
        "pmcid": f"PMC99{n:02d}{index:05d}" if index % 4 == 0 else "",
        "abstract": "" if index % 4 == 3 else f"Synthetic placeholder abstract {index} for offline replay; not a real study.",
        "year": 2020 + (index % 6),
        "authors": [f"Synthetic Author {index}A", f"Synthetic Author {index}B"],
        "venue": "Synthetic Journal of Offline Fixtures",
    }


def _works(topic: str, provider: str, query: str) -> list[dict]:
    count = COUNTS[topic][provider]
    # Providers draw overlapping slices so the merged pool has cross-provider duplicates.
    offset = {"OpenAlex": 0, "Crossref": 1, "Semantic Scholar": 2, "arXiv": 6, "Europe PMC": 0, "PubMed": 3}[provider]
    works = [_work(topic, offset + i, query) for i in range(count)]
    if topic == "P01" and provider == "OpenAlex":
        works[-1] = dict(works[0])  # one within-provider duplicate (same DOI twice)
    return works


def _openalex(works: list[dict]) -> dict:
    def inverted(text: str) -> dict:
        index: dict[str, list[int]] = {}
        for pos, word in enumerate(text.split()):
            index.setdefault(word, []).append(pos)
        return index or None
    return {"meta": {"count": len(works)}, "results": [{
        "_synthetic": True, "id": f"https://openalex.org/W99{w['key'].replace('-', '').upper()}",
        "doi": f"https://doi.org/{w['doi']}" if w["doi"] else None, "title": w["title"],
        "publication_year": w["year"], "publication_date": f"{w['year']}-01-01", "type": "article",
        "authorships": [{"author": {"display_name": a}} for a in w["authors"]],
        "abstract_inverted_index": inverted(w["abstract"]),
        "ids": {k: v for k, v in {"pmid": f"https://pubmed.ncbi.nlm.nih.gov/{w['pmid']}" if w["pmid"] else "",
                                  "pmcid": f"https://www.ncbi.nlm.nih.gov/pmc/articles/{w['pmcid']}" if w["pmcid"] else ""}.items() if v},
        "primary_location": {"landing_page_url": f"https://example.invalid/synthetic/{w['key']}",
                             "source": {"display_name": w["venue"]}},
        "keywords": [], "cited_by_count": 0, "referenced_works": [], "is_retracted": False} for w in works]}


def _crossref(works: list[dict]) -> dict:
    return {"status": "ok", "message": {"total-results": len(works), "items": [{
        "_synthetic": True, "DOI": w["doi"], "title": [w["title"]],
        "author": [{"given": a.rsplit(" ", 1)[0], "family": a.rsplit(" ", 1)[1]} for a in w["authors"]],
        # Crossref commonly lacks abstracts; keep only every other one.
        **({"abstract": f"<jats:p>{w['abstract']}</jats:p>"} if w["abstract"] and int(w["key"][-2:]) % 2 == 0 else {}),
        "published": {"date-parts": [[w["year"]]]}, "URL": f"https://doi.org/{w['doi']}" if w["doi"] else "",
        "container-title": [w["venue"]], "type": "journal-article"} for w in works if w["doi"]]}}


def _semantic_scholar(works: list[dict]) -> dict:
    if not works:
        return {"total": 0, "offset": 0}
    return {"total": len(works), "offset": 0, "data": [{
        "_synthetic": True, "paperId": f"synthetic{w['key'].replace('-', '')}", "title": w["title"],
        "abstract": w["abstract"] or None, "year": w["year"], "authors": [{"name": a} for a in w["authors"]],
        "externalIds": {k: v for k, v in {"DOI": w["doi"], "PubMed": w["pmid"]}.items() if v},
        "url": f"https://example.invalid/synthetic/{w['key']}", "venue": w["venue"], "citationCount": 0,
        "fieldsOfStudy": ["Medicine"]} for w in works]}


def _arxiv(works: list[dict]) -> str:
    entries = "".join(
        f"<entry><id>http://arxiv.org/abs/9999.{int(w['key'][1:3]):02d}{int(w['key'][-2:]):03d}v1</id>"
        f"<title>{escape(w['title'])}</title><summary>{escape(w['abstract'])}</summary>"
        f"<published>{w['year']}-01-01T00:00:00Z</published>"
        + "".join(f"<author><name>{escape(a)}</name></author>" for a in w["authors"])
        + (f"<arxiv:doi>{w['doi']}</arxiv:doi>" if w["doi"] else "")
        + '<category term="q-bio.QM"/></entry>' for w in works)
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            '<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom" '
            'xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/">'
            '<!-- SYNTHETIC offline replay fixture; not arXiv output -->'
            f"<opensearch:totalResults>{len(works)}</opensearch:totalResults>{entries}</feed>")


def _europe_pmc(works: list[dict]) -> dict:
    return {"hitCount": len(works), "resultList": {"result": [{
        "_synthetic": True, "id": w["pmid"] or f"PPR{w['key'].replace('-', '')}", "source": "MED" if w["pmid"] else "PPR",
        "title": w["title"], "doi": w["doi"], "pmid": w["pmid"], "pmcid": w["pmcid"],
        "abstractText": w["abstract"], "firstPublicationDate": f"{w['year']}-01-01",
        "authorString": ", ".join(w["authors"]), "journalInfo": {"journal": {"title": w["venue"]}},
        "pubTypeList": {"pubType": ["research-article"]}, "keywordList": {"keyword": ["synthetic"]}}
        for w in works]}}


def _pubmed(works: list[dict]) -> list[dict]:
    """PubMed is two calls per page: esearch (JSON PMIDs), then efetch (PubMed XML)."""
    works = [w for w in works if w["pmid"]]
    esearch = {"header": {"type": "esearch", "version": "0.3"}, "_synthetic": True,
               "esearchresult": {"count": str(len(works)), "retmax": str(len(works)), "retstart": "0",
                                 "idlist": [w["pmid"] for w in works]}}
    articles = "".join(
        "<PubmedArticle><MedlineCitation Status=\"MEDLINE\" Owner=\"NLM\">"
        f"<PMID Version=\"1\">{w['pmid']}</PMID><Article PubModel=\"Print\">"
        f"<Journal><JournalIssue><PubDate><Year>{w['year']}</Year></PubDate></JournalIssue>"
        f"<Title>{escape(w['venue'])}</Title></Journal><ArticleTitle>{escape(w['title'])}</ArticleTitle>"
        + (f"<Abstract><AbstractText>{escape(w['abstract'])}</AbstractText></Abstract>" if w["abstract"] else "")
        + "<AuthorList>" + "".join(
            f"<Author><LastName>{escape(a.rsplit(' ', 1)[0])}</LastName><Initials>{escape(a.rsplit(' ', 1)[1])}</Initials></Author>"
            for a in w["authors"]) + "</AuthorList>"
        + "<PublicationTypeList><PublicationType>Journal Article</PublicationType></PublicationTypeList>"
        "</Article></MedlineCitation><PubmedData><ArticleIdList>"
        f"<ArticleId IdType=\"pubmed\">{w['pmid']}</ArticleId>"
        + (f"<ArticleId IdType=\"doi\">{w['doi']}</ArticleId>" if w["doi"] else "")
        + (f"<ArticleId IdType=\"pmc\">{w['pmcid']}</ArticleId>" if w["pmcid"] else "")
        + "</ArticleIdList></PubmedData></PubmedArticle>" for w in works)
    efetch = ('<?xml version="1.0" encoding="UTF-8"?>'
              "<!-- SYNTHETIC offline replay fixture; not PubMed output -->"
              f"<PubmedArticleSet>{articles}</PubmedArticleSet>")
    if not works:
        return [{"status": 200, "headers": {"Content-Type": "application/json"}, "body": esearch}]
    return [{"status": 200, "headers": {"Content-Type": "application/json"}, "body": esearch},
            {"status": 200, "headers": {"Content-Type": "text/xml"}, "body": efetch}]


BUILDERS = {"OpenAlex": _openalex, "Crossref": _crossref, "Semantic Scholar": _semantic_scholar,
            "arXiv": _arxiv, "Europe PMC": _europe_pmc, "PubMed": _pubmed}


def build() -> dict[str, dict]:
    with SUITE.open(encoding="utf-8-sig", newline="") as handle:
        topics = list(csv.DictReader(handle))
    out = {}
    for provider, builder in BUILDERS.items():
        scenarios = {}
        for topic in topics:
            tid, query = topic["topic_id"], topic["query"]
            injected = INJECTED.get((provider, tid), [])
            responses = [dict(r, injected=True) for r in injected]
            if provider == "PubMed":
                responses.extend(builder(_works(tid, provider, query)))
            elif not (provider == "Crossref" and tid == "P05"):  # four 503s exhaust the retries
                responses.append({"status": 200, "headers": {"Content-Type": "application/atom+xml"
                                                             if provider == "arXiv" else "application/json"},
                                  "body": builder(_works(tid, provider, query))})
            scenarios[tid] = {"query": query, "role": topic["role"], "responses": responses}
        out[SLUGS[provider]] = {"schema": "provider-scenario-replay/1", "synthetic": True, "notice": NOTICE,
                                "provider": provider, "host": HOSTS[provider],
                                "generated_by": "benchmark/fixtures/provider_scenarios/build_fixtures.py",
                                "scenarios": scenarios}
    return out


def main() -> int:
    for slug, document in build().items():
        (HERE / f"{slug}.json").write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"wrote {slug}.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
