import pytest

from sycophancy_search.facets.schema import (
    ACCESS_ABSTRACT_AVAILABLE, ACCESS_EMBARGOED, ACCESS_METADATA_ONLY, ACCESS_OPEN_FULL_TEXT,
    ACCESS_PAYWALLED, ACCESS_RESTRICTED_LOGIN, LICENCE_DECLARED, LICENCE_PUBLIC_DOMAIN_DECLARED,
    LICENCE_UNKNOWN, TypedRelationship, classify_access, classify_licence, normalize_doi,
    normalize_issn, normalize_nct, normalize_patent_number, patent_document_status, stable_record_id)


def test_doi_normalization_accepts_urls_and_rejects_non_dois():
    assert normalize_doi("https://doi.org/10.1000/ABC.1") == "10.1000/abc.1"
    assert normalize_doi("doi: 10.1000/xyz.") == "10.1000/xyz"
    assert normalize_doi("not a doi") == ""
    assert normalize_doi(None) == ""


@pytest.mark.parametrize("raw,expected", [("0028-0836", "0028-0836"), ("14764687", "1476-4687"),
                                          ("2049-3630", "2049-3630"), ("1234-5678", ""), ("abcd", "")])
def test_issn_requires_valid_check_digit(raw, expected):
    assert normalize_issn(raw) == expected


def test_nct_normalization():
    assert normalize_nct("nct00000001") == "NCT00000001"
    assert normalize_nct("NCT123") == ""


def test_patent_number_keeps_kind_codes_distinct():
    grant = normalize_patent_number("US 11,000,001 B2")
    app = normalize_patent_number("US20210000001A1")
    assert grant["normalized"] == "US11000001B2" and grant["kind_code"] == "B2"
    assert app["kind_code"] == "A1" and app["normalized"] != grant["normalized"]
    assert normalize_patent_number("11000001") == {}  # no jurisdiction, no guess
    assert normalize_patent_number("11000001", jurisdiction="US")["jurisdiction"] == "US"


def test_application_is_never_reported_as_granted():
    assert patent_document_status("A1", jurisdiction="US") == "patent_application"
    assert patent_document_status("B2", jurisdiction="US") == "granted_patent"
    assert patent_document_status("", jurisdiction="US") == "unknown_document_status"
    assert patent_document_status("A1", jurisdiction="EP") == "patent_application"
    assert patent_document_status("", jurisdiction="JP") == "unknown_document_status"


def test_licence_unknown_without_statement_and_never_inferred_from_access():
    assert classify_licence([], source="x")["status"] == LICENCE_UNKNOWN
    assert classify_licence([{"name": ""}], source="x")["status"] == LICENCE_UNKNOWN


def test_licence_declared_keeps_evidence_and_spdx():
    out = classify_licence([{"uri": "https://creativecommons.org/licenses/by/4.0/"}], source="DataCite")
    assert out["status"] == LICENCE_DECLARED and out["identifiers"] == ["CC-BY-4.0"]
    assert out["evidence"] and "not independently verified" in out["note"]
    pd = classify_licence([{"id": "cc0-1.0"}], source="Zenodo")
    assert pd["status"] == LICENCE_PUBLIC_DOMAIN_DECLARED
    custom = classify_licence(["Custom licence, see repository"], source="repo")
    assert custom["status"] == LICENCE_DECLARED and custom["identifiers"] == []


def test_access_classification_from_explicit_signals_only():
    # A landing page or URL without an open-access statement is not full text.
    assert classify_access(open_full_text_url="https://x.example/file.pdf")["status"] == ACCESS_METADATA_ONLY
    assert classify_access(open_full_text_url="https://x/f", open_full_text_evidence="access_right=open")["status"] == ACCESS_OPEN_FULL_TEXT
    assert classify_access(has_abstract=True)["status"] == ACCESS_ABSTRACT_AVAILABLE
    assert classify_access(paywalled=True, has_abstract=True)["status"] == ACCESS_PAYWALLED
    assert classify_access(restricted=True)["status"] == ACCESS_RESTRICTED_LOGIN
    assert classify_access(embargo_until="2030-01-01", open_full_text_url="u", open_full_text_evidence="e")["status"] == ACCESS_EMBARGOED


def test_relationships_require_explicit_origin_and_evidence():
    with pytest.raises(ValueError, match="similarity is not an origin"):
        TypedRelationship("article_uses_dataset", "a", "b", origin="title_similarity")
    with pytest.raises(ValueError, match="must carry evidence"):
        TypedRelationship("article_uses_dataset", "a", "b", origin="source_declared")
    with pytest.raises(ValueError, match="Only an exact identifier"):
        TypedRelationship("article_uses_dataset", "a", "b", origin="user_asserted", verification="verified_identifier")
    with pytest.raises(ValueError, match="itself"):
        TypedRelationship("same_record_as", "a", "a", origin="user_asserted")
    with pytest.raises(ValueError, match="Unsupported relationship"):
        TypedRelationship("is_similar_to", "a", "b", origin="user_asserted")
    ok = TypedRelationship("dataset_supplements_article", "d", "a", origin="source_declared",
                           verification="source_declared_unverified", evidence={"relationType": "IsSupplementTo"})
    assert ok.to_dict()["origin"] == "source_declared"


def test_stable_record_id_ignores_title_when_identifiers_exist():
    a = stable_record_id("datasets", "DataCite", {"dataset_doi": "10.1/x"}, "Title A")
    b = stable_record_id("datasets", "DataCite", {"dataset_doi": "10.1/x"}, "Title B")
    c = stable_record_id("datasets", "DataCite", {}, "Title A")
    assert a == b and a != c
