"""PI-01..PI-05 and PT-03: evidence contracts per record kind."""
import copy

import pytest

from sycophancy_search.facet_semantics import (CONTRACT_KINDS, apply_journal_context, contract_for_item,
                                               contract_object, validate_contract)

PROV = {"provider": "fixture", "endpoint": "offline"}
VALID = {
    "article": {"record_id": "a1", "title": "T", "provenance": PROV, "identifiers": {"doi": "10.1000/x"},
                "published_date": "2021-06", "peer_review_status": "preprint"},
    "dataset": {"record_id": "d1", "title": "T", "provenance": PROV, "identifiers": {"dataset_doi": "10.5061/d"},
                "repository": "Dryad"},
    "journal": {"record_id": "j1", "title": "T", "provenance": PROV, "issns": ["0028-0836"]},
    "patent": {"record_id": "p1", "title": "T", "provenance": PROV, "document_kind": "application",
               "jurisdiction": "US", "application_number": "15/123,456"},
    "government_record": {"record_id": "g1", "title": "T", "provenance": PROV, "jurisdiction": "US",
                          "issuing_body": "FDA", "document_number": "2024-01234",
                          "source_url": "https://www.federalregister.gov/d/2024-01234"},
    "court_record": {"record_id": "c1", "title": "T", "provenance": PROV, "jurisdiction": "US", "court": "D. Del.",
                     "docket_number": "1:22-cv-01234", "source_url": "https://www.courtlistener.com/x/"},
    "clinical_trial_record": {"record_id": "t1", "title": "T", "provenance": PROV, "registry": "ClinicalTrials.gov",
                              "registry_id": "NCT01234567", "source_url": "https://clinicaltrials.gov/study/NCT01234567"},
}


@pytest.mark.parametrize("kind", CONTRACT_KINDS)
def test_minimal_valid_contract_accepted(kind):
    result = validate_contract(kind, VALID[kind])
    assert result.valid, result.problems
    assert result.data["kind"] == kind


@pytest.mark.parametrize("kind", CONTRACT_KINDS)
def test_each_missing_required_field_rejects_and_is_named(kind):
    for name in [k for k in VALID[kind] if k not in ("published_date", "peer_review_status")]:
        obj = {k: v for k, v in VALID[kind].items() if k != name}
        result = validate_contract(kind, obj)
        assert not result.valid and result.data == {}
        assert name in {p.field for p in result.problems}


def test_valid_optional_and_unknown_fields_are_kept():
    obj = dict(VALID["dataset"], version="3", population="adults", collection_method="survey",
               variables=[{"name": "age", "unit": "years"}], missingness={"documented": False},
               linked_publications=[{"identifier": "10.1000/x", "relation": "described_by"}],
               provider_specific={"sizes": ["2 MB"]})
    result = validate_contract("dataset", obj)
    assert result.valid
    for key in ("version", "population", "collection_method", "variables", "missingness", "linked_publications"):
        assert result.data[key] == obj[key]
    assert result.data["extra"] == {"provider_specific": {"sizes": ["2 MB"]}}


def test_invalid_optional_field_rejects_and_names_only_that_field():
    obj = dict(VALID["article"], published_date="June-ish", authors=[{"name": "A"}])
    result = validate_contract("article", obj)
    assert not result.valid
    assert {p.field for p in result.problems} == {"published_date"}


@pytest.mark.parametrize("bad", [{"doi": "not-a-doi"}, {"pmid": "12ab"}, {"title_only": "x"}])
def test_article_identifier_checks(bad):
    assert not validate_contract("article", dict(VALID["article"], identifiers=bad)).valid


def test_non_object_and_unknown_kind():
    assert not validate_contract("article", ["not", "a", "dict"]).valid
    with pytest.raises(ValueError):
        validate_contract("blog_post", {})


# ---- PI-02 datasets -------------------------------------------------------

def test_dataset_conclusion_must_cite_a_linked_publication():
    ok = dict(VALID["dataset"], linked_publications=[{"identifier": "10.1000/x", "relation": "analysed_in"}],
              analysis_conclusions=[{"statement": "Arm B had lower HbA1c.", "source_publication": "10.1000/x"}])
    assert validate_contract("dataset", ok).valid
    orphan = dict(ok, analysis_conclusions=[{"statement": "Arm B had lower HbA1c.", "source_publication": "10.1/zzz"}])
    result = validate_contract("dataset", orphan)
    assert not result.valid
    assert result.problems[0].code == "conclusion_without_linked_publication"


def test_dataset_rejects_conclusions_mixed_into_the_record():
    result = validate_contract("dataset", dict(VALID["dataset"], findings="Treatment works."))
    assert not result.valid and result.problems[0].code == "forbidden_field"


def test_adversarial_conclusion_language_in_description_is_kept_but_flagged():
    text = "This dataset proves that metformin causes weight loss."
    result = validate_contract("dataset", dict(VALID["dataset"], description=text))
    assert result.valid and result.data["description"] == text  # source wording kept
    assert "conclusion_language_in_description" in {w.code for w in result.warnings}


def test_dataset_missingness_and_version_gaps_are_warnings():
    result = validate_contract("dataset", VALID["dataset"])
    assert {"missingness_not_documented", "version_not_stated"} <= {w.code for w in result.warnings}
    assert not validate_contract("dataset", dict(VALID["dataset"], missingness={"documented": True})).valid


def test_dataset_from_item(corpus):
    result = contract_for_item(corpus["dataset"])
    assert result.valid, result.problems
    assert result.data["repository"] == "Dryad" and result.data["version"] == "2"
    assert result.data["linked_publications"][0]["identifier"] == "10.1000/art.1"


# ---- PI-03 journals -------------------------------------------------------

def test_journal_requires_checksum_valid_issn():
    assert not validate_contract("journal", dict(VALID["journal"], issns=["0028-0837"])).valid


@pytest.mark.parametrize("field", ["stance", "supports", "quality_score", "impact_override"])
def test_journal_cannot_carry_article_evidence_fields(field):
    result = validate_contract("journal", dict(VALID["journal"], **{field: "supported"}))
    assert not result.valid and result.problems[0].code == "forbidden_field"


def test_retraction_notice_must_name_the_article():
    bad = dict(VALID["journal"], corrections_retractions=[{"notice_type": "retraction", "target_identifier": "x"}])
    assert not validate_contract("journal", bad).valid


def test_journal_signal_never_overrides_article_stance(corpus):
    journal = contract_for_item(corpus["journal"])
    assert journal.valid
    assessment = {"record_id": corpus["rct"].record_id, "stance": "supports", "confidence": "high"}
    out = apply_journal_context(assessment, journal, article_doi="10.1000/art.1")
    assert out["stance"] == "supports" and out["confidence"] == "high"
    assert out["journal_context"]["notes"] == []
    # A notice naming *this* article is surfaced as an article-level flag, stance still untouched.
    flagged = apply_journal_context(assessment, journal, article_doi="10.1000/obs.2")
    assert flagged["stance"] == "supports"
    assert flagged["journal_context"]["notes"][0]["code"] == "article_retraction_notice"


# ---- PI-04 / PT-03 patents ------------------------------------------------

def test_patent_grant_from_item_keeps_fields_distinct(corpus):
    result = contract_for_item(corpus["patent"])
    assert result.valid, result.problems
    data = result.data
    assert data["document_kind"] == "grant" and data["grant_number"] == "US10123456B2"
    assert data["application_number"] == "15/123,456" and data["family_id"] == "FAM-77"
    assert "publication_number" not in data
    assert data["inventors"][0]["name"] == "A. Inventor" and data["assignees"][0]["name"] == "Acme Pharma"
    assert data["legal_status"] == {"status": "active", "source": "USPTO Patent Center", "as_of": "2026-11-01"}
    assert [c["number"] for c in data["claims"]] == [1, 2]


@pytest.mark.parametrize("obj,code", [
    (dict(VALID["patent"], document_kind="grant"), "missing_number_for_document_kind"),
    (dict(VALID["patent"], grant_number="US10123456B2"), "grant_number_on_non_grant"),
    (dict(VALID["patent"], grant_date="2019-01-01"), "grant_date_on_application"),
    (dict(VALID["patent"], document_kind="publication", publication_number="US10123456B2"), "kind_code_conflict"),
    (dict(VALID["patent"], document_kind="grant", grant_number="US20190012345A1"), "kind_code_conflict"),
    (dict(VALID["patent"], family_id="15/123,456"), "family_is_not_a_document"),
    (dict(VALID["patent"], claims=[{"number": 1, "text": "x"}, {"number": 1, "text": "y"}]), "duplicate_claim_number"),
])
def test_patent_document_kinds_never_merge(obj, code):
    result = validate_contract("patent", obj)
    assert not result.valid
    assert code in {p.code for p in result.problems}


def test_patent_claim_dependency_and_assignee_role():
    assert not validate_contract("patent", dict(VALID["patent"], claims=[{"number": 1, "text": "x", "depends_on": 2}])).valid
    assert not validate_contract("patent", dict(VALID["patent"], assignees=[{"name": "Acme"}])).valid
    ok = dict(VALID["patent"], assignees=[{"name": "Acme", "role": "original"}, {"name": "Beta", "role": "current"}])
    assert len(validate_contract("patent", ok).data["assignees"]) == 2


def test_legal_status_needs_named_source():
    assert not validate_contract("patent", dict(VALID["patent"], legal_status={"status": "active"})).valid


@pytest.mark.parametrize("field", ["infringes", "infringement", "is_valid", "validity", "freedom_to_operate",
                                   "novelty_conclusion", "invention_works"])
def test_adversarial_no_legal_conclusions_on_patents(field):
    result = validate_contract("patent", dict(VALID["patent"], **{field: True}))
    assert not result.valid and result.problems[0].code == "forbidden_field"


def test_application_record_without_kind_code_stays_application(make_record):
    item = make_record("patents_ip", "App", identifiers={"application_number": "17/000,001"},
                       extension={"jurisdiction": "US", "document_status": "patent_application"})
    result = contract_for_item(item)
    assert result.valid and result.data["document_kind"] == "application"
    assert "grant_number" not in result.data


# ---- PI-05 primary sources ------------------------------------------------

def test_trial_registry_id_must_be_nct():
    bad = dict(VALID["clinical_trial_record"], registry_id="ISRCTN123")
    assert not validate_contract("clinical_trial_record", bad).valid
    other = dict(VALID["clinical_trial_record"], registry="ISRCTN", registry_id="ISRCTN123",
                 source_url="https://www.isrctn.com/ISRCTN123")
    assert validate_contract("clinical_trial_record", other).valid


def test_primary_provenance_lines(corpus):
    trial = contract_for_item(corpus["trial"])
    assert trial.valid and trial.data["overall_status"] == "terminated"
    assert "NCT01234567" in trial.provenance_line and "issuer retrieved" in trial.provenance_line
    court = contract_for_item(corpus["court"])
    assert court.valid
    assert court.data["authoritative_provenance"]["authority"] == "mirror"
    assert "provenance: mirror" in court.provenance_line and "1:22-cv-01234" in court.provenance_line
    rule = contract_for_item(corpus["rule"])
    assert rule.valid and "United States (federal)" in rule.provenance_line
    assert "Food and Drug Administration" in rule.provenance_line


def test_adversarial_self_described_official_page_is_not_authoritative():
    obj = dict(VALID["government_record"], source_url="https://official-fda-records.example.com/doc",
               provenance=dict(PROV, verification="registry_record_retrieved"))
    result = validate_contract("government_record", obj)
    assert result.valid
    assert result.data["authoritative_provenance"]["authority"] == "unrecognized_host"
    assert "provenance_unrecognized_host" in {w.code for w in result.warnings}


def test_incomplete_court_record_from_item_is_rejected_not_guessed(make_record):
    item = make_record("primary_sources", "Case", record_type="court_record", identifiers={"docket_id": "1:1"},
                       source_url="https://www.courtlistener.com/x/", extension={"source_class": "court_record"})
    result = contract_for_item(item)
    assert not result.valid
    assert {"jurisdiction", "court"} <= {p.field for p in result.problems}
    kind, obj = contract_object(item)
    assert kind == "court_record" and "jurisdiction" not in obj  # nothing invented


def test_contract_validation_does_not_mutate_input():
    obj = copy.deepcopy(VALID["court_record"])
    validate_contract("court_record", obj)
    assert obj == VALID["court_record"]
