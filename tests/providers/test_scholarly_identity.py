"""RS-05 / section 3.6: identifier normalisation and identity resolution that never merges distinct records."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from sycophancy_search import scholarly_identity as si

CASES = json.loads((Path(__file__).parent / "fixtures" / "identity_cases.json").read_text(encoding="utf-8"))


def test_fixture_is_marked_synthetic():
    assert CASES["synthetic"] is True and "SYNTHETIC" in CASES["notice"]


@pytest.mark.parametrize("raw,expected", CASES["doi_variants"])
def test_doi_variants(raw, expected):
    assert si.normalize_doi(raw) == expected


@pytest.mark.parametrize("raw,expected", CASES["pmid_variants"])
def test_pmid_variants(raw, expected):
    assert si.normalize_pmid(raw) == expected


@pytest.mark.parametrize("raw,base,version", CASES["pmcid_variants"])
def test_pmcid_variants(raw, base, version):
    got = si.normalize_pmcid(raw)
    assert (got.base, got.version) == (base, version) if base else got is None


@pytest.mark.parametrize("raw,base,version", CASES["arxiv_variants"])
def test_arxiv_variants(raw, base, version):
    got = si.normalize_arxiv_id(raw)
    assert (got.base, got.version) == (base, version) if base else got is None


def test_every_doi_variant_of_one_work_gives_one_identity_key():
    variants = [raw for raw, expected in CASES["doi_variants"] if expected == "10.5555/synthetic.abc-1"]
    keys = {tuple(si.identity_keys({"doi": raw})) for raw in variants}
    assert keys == {("doi:10.5555/synthetic.abc-1",)} and len(variants) >= 10


def test_arxiv_doi_on_a_record_yields_the_arxiv_identifier():
    ids = si.record_identifiers({"doi": "https://doi.org/10.48550/arXiv.9999.00003"})
    assert ids["arxiv"] == "9999.00003" and ids["doi"] == "10.48550/arxiv.9999.00003"


@pytest.mark.parametrize("record,kind", [
    ({"source": "arXiv", "title": "x"}, "preprint"),
    ({"source": "Europe PMC", "europepmc_source": "PPR", "title": "x"}, "preprint"),
    ({"source": "Crossref", "doi": "10.1101/9999.01.01.000001", "publication_type": "posted-content"}, "preprint"),
    ({"source": "OpenAlex", "doi": "10.1101/9999.01.01.000002", "publication_type": "article"}, "preprint"),
    ({"source": "OpenAlex", "publication_type": "preprint"}, "preprint"),
    ({"source": "PubMed", "publication_type": "Journal Article; Retracted Publication"}, "published"),
    ({"source": "PubMed", "publication_type": "Retraction of Publication"}, "retraction"),
    ({"source": "PubMed", "publication_type": "Published Erratum"}, "correction"),
    ({"source": "OpenAlex", "publication_type": "erratum"}, "correction"),
    ({"source": "OpenAlex", "publication_type": "retraction"}, "retraction"),
    ({"source": "Europe PMC", "publication_type": "Expression of Concern"}, "expression_of_concern"),
    ({"source": "Crossref", "title": "Correction to: A trial", "publication_type": "journal-article"}, "correction"),
    ({"source": "Crossref", "title": "Correction of vitamin D deficiency in adults"}, "published"),
    ({"source": "Crossref", "title": "Retraction notice to: A trial"}, "retraction"),
    ({"source": "Crossref", "title": "Retraction of the gingiva after surgery"}, "published"),
    ({"source": "Crossref", "title": "Ordinary article", "publication_type": "journal-article"}, "published"),
])
def test_record_kind(record, kind):
    assert si.record_kind(record) == kind


@pytest.mark.parametrize("name", sorted(CASES["record_sets"]))
def test_record_sets_resolve_without_merging_distinct_records(name):
    case = CASES["record_sets"][name]
    result = si.resolve_identities(case["records"])
    expected = case["expected"]
    assert len(result["clusters"]) == expected["clusters"]
    assert [c["kind"] for c in result["clusters"]] == expected["kinds"]
    if "relations" in expected:
        got = {(r["from"], r["to"], r["relation"]) for r in result["relations"]}
        assert got == {tuple(r) for r in expected["relations"]}
    # Every record is in exactly one cluster, and a cluster never mixes kinds or versions.
    assert all(result["record_cluster"])
    for cluster in result["clusters"]:
        members = [case["records"][m["record_index"]] for m in cluster["members"]]
        assert {si.record_kind(r) for r in members} == {cluster["kind"]}
        assert {si.record_version(si.record_identifiers(r)) or None for r in members} == {cluster["version"]}


def test_merged_cluster_keeps_per_provider_provenance():
    case = CASES["record_sets"]["same_work_from_three_providers"]
    cluster = si.resolve_identities(case["records"])["clusters"][0]
    assert cluster["providers"] == ["Crossref", "OpenAlex", "PubMed"]
    assert cluster["identifiers"] == {"doi": ["10.5555/syn.same"], "pmid": ["990000001"]}
    by_provider = {m["provider"]: m["identifiers"] for m in cluster["members"]}
    assert by_provider["PubMed"] == {"pmid": "990000001"}  # what each source actually supplied
    assert set(cluster["source_access"]) == {"OpenAlex", "Crossref", "PubMed"}


def test_retracted_article_is_flagged_but_remains_the_published_record():
    case = CASES["record_sets"]["correction_and_retraction_notices_stay_distinct"]
    clusters = si.resolve_identities(case["records"])["clusters"]
    assert clusters[0]["kind"] == "published" and clusters[0]["retracted"] is True
    assert clusters[2]["kind"] == "retraction" and clusters[2]["providers"] == ["Crossref", "PubMed"]


def test_primary_identity_falls_back_in_order():
    assert si.primary_identity({"doi": "DOI:10.5555/X", "pmid": "1"}) == "doi:10.5555/x"
    assert si.primary_identity({"pmid": "PMID: 7"}) == "pmid:7"
    assert si.primary_identity({"openalex_id": "W1"}) == "openalex_id:w1"
    assert si.primary_identity({"title": "A  Title!"}) == "title:a title"
