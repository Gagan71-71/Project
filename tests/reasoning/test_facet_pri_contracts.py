"""Facet-specific PRI contracts: provenance, authority, eligibility, completeness, access."""
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from sycophancy_search import providers
from sycophancy_search.facet_reasoning import (SCOPE_DATASET_CONTENTS, SCOPE_INVENTION_WORKS, SCOPE_LEGAL_STATUS,
                                               SCOPE_PATENT_FILING, SCOPE_REGULATORY, SCOPE_SCIENTIFIC,
                                               SCOPE_TRIAL_REGISTRATION, SCOPE_TRIAL_RESULTS, SCOPE_VENUE,
                                               ClaimSpec, EvidenceStatement, assess_claim_relationship,
                                               build_pri_contract, match_keys)
from sycophancy_search.facets import datasets, journals
from sycophancy_search.unified_research_item import UnifiedResearchItem

FIXTURES = Path(__file__).resolve().parents[1] / "facets" / "fixtures"


def rec(facet, title="Record", **fields):
    return UnifiedResearchItem.from_native({"title": title, **fields}, facet=facet, provider="fixture")


def adapter_items(adapter, fixture):
    payload = json.loads((FIXTURES / fixture).read_text())
    with patch.object(providers, "_get", lambda *a, **k: payload):
        return adapter("glucose", 10)


def codes(contract):
    return {r.code for r in contract.reasons}


def test_journal_record_is_never_evidence_for_a_scientific_claim():
    journal = adapter_items(journals.search_doaj_journals, "doaj.json")[0]
    contract = build_pri_contract(journal)
    assert contract.facet == "journal" and contract.authority_category == "venue_registry_record"
    assert SCOPE_VENUE in contract.eligibility.eligible_scopes
    assert SCOPE_SCIENTIFIC in contract.eligibility.ineligible_scopes
    assert contract.eligibility.may_support_scientific_claim is False
    assert {"venue_not_evidence", "indexing_not_quality"} <= codes(contract)
    # Even a verbatim quote cannot make a journal record support a finding.
    loud = rec("journals", "Journal of Glucose", summary="Metformin lowers glucose in adults.",
               identifiers={"issn_print": "0028-0836"})
    claim = ClaimSpec("c1", "Metformin lowers glucose")
    out = assess_claim_relationship(loud, claim, EvidenceStatement(loud.record_id, "Metformin lowers glucose", "supports"))
    assert out.abstained and "ineligible_scope" in {r.code for r in out.reasons}
    assert "venue_not_evidence" in {r.code for r in out.reasons}


def test_journal_identifiers_are_preserved_verbatim_and_only_valid_issns_match():
    journal = adapter_items(journals.search_doaj_journals, "doaj.json")[0]
    contract = build_pri_contract(journal)
    assert contract.identity.identifiers == journal.identifiers
    assert all(k == "issn" for k in contract.identity.match_keys)


def test_patent_is_evidence_of_what_was_claimed_not_that_it_works():
    patent = rec("patents_ip", "Glucose sensor", patent_number="US1234567B2",
                 abstract="The invention claims a sensor that reduces glucose drift.")
    contract = build_pri_contract(patent)
    assert SCOPE_PATENT_FILING in contract.eligibility.eligible_scopes
    assert SCOPE_INVENTION_WORKS in contract.eligibility.ineligible_scopes
    assert SCOPE_SCIENTIFIC in contract.eligibility.ineligible_scopes
    assert SCOPE_LEGAL_STATUS in contract.eligibility.ineligible_scopes
    assert "legal_status_unknown" in contract.quality_limitations
    assert "kind_code" not in contract.missing_fields  # read from the exact publication number
    works = assess_claim_relationship(patent, ClaimSpec("c", "The sensor reduces glucose drift", scope=SCOPE_INVENTION_WORKS),
                                      EvidenceStatement(patent.record_id, "a sensor that reduces glucose drift", "supports"))
    assert works.abstained
    filed = assess_claim_relationship(patent, ClaimSpec("c", "The patent claims a drift-reducing sensor",
                                                        scope=SCOPE_PATENT_FILING),
                                      EvidenceStatement(patent.record_id, "claims a sensor that reduces glucose drift", "supports"))
    assert not filed.abstained and filed.confidence == "verbatim_quote_verified"


def test_patent_application_and_sourced_legal_status():
    app = rec("patents_ip", "Sensor", patent_number="US20200012345A1")
    assert "application_not_granted" in build_pri_contract(app).quality_limitations
    sourced = rec("patents_ip", "Sensor", patent_number="US1234567B2",
                  extension={"legal_status": "in_force", "legal_status_source": "EPO INPADOC register"})
    assert SCOPE_LEGAL_STATUS in build_pri_contract(sourced).eligibility.eligible_scopes
    unsourced = rec("patents_ip", "Sensor", patent_number="US1234567B2", extension={"legal_status": "in_force"})
    assert SCOPE_LEGAL_STATUS not in build_pri_contract(unsourced).eligibility.eligible_scopes


def test_dataset_supports_only_claims_about_its_contents():
    dataset = adapter_items(datasets.search_datacite, "datacite.json")[0]
    contract = build_pri_contract(dataset)
    assert contract.authority_category == "data_repository_record"
    assert SCOPE_DATASET_CONTENTS in contract.eligibility.eligible_scopes
    assert SCOPE_SCIENTIFIC in contract.eligibility.ineligible_scopes
    assert "contents_known_from_declared_metadata_only" in contract.quality_limitations
    assert contract.identity.identifiers["dataset_doi"] == dataset.identifiers["dataset_doi"]
    assert contract.licence_state == dataset.license_status
    assert [s.step for s in contract.provenance_chain][:2] == ["retrieved", "verification"]
    unversioned = rec("datasets", "Survey", dataset_doi="10.5061/dryad.x1", summary="Contains 300 participants.")
    c2 = build_pri_contract(unversioned)
    assert "version_not_stated" in c2.quality_limitations and "version" in c2.missing_fields


def test_article_eligibility_depends_on_passages_retraction_and_preprint_status():
    ok = rec("articles", "Trial", doi="10.1000/a1", abstract="Metformin lowered HbA1c.")
    assert SCOPE_SCIENTIFIC in build_pri_contract(ok).eligibility.eligible_scopes
    title_only = rec("articles", "Metformin lowers HbA1c", doi="10.1000/a2")
    c = build_pri_contract(title_only)
    assert SCOPE_SCIENTIFIC not in c.eligibility.eligible_scopes and "title_only" in codes(c)
    retracted = rec("articles", "Trial", doi="10.1000/a3", abstract="x", extension={"is_retracted": True})
    assert not build_pri_contract(retracted).eligibility.may_support_scientific_claim
    preprint = rec("articles", "Trial", doi="10.1101/a4", abstract="x", extension={"publication_type": "preprint"})
    c = build_pri_contract(preprint)
    assert c.authority_category == "preprint" and "preprint_not_peer_reviewed" in c.quality_limitations


@pytest.mark.parametrize("source_class, expected, forbidden", [
    ("regulatory_record", SCOPE_REGULATORY, SCOPE_SCIENTIFIC),
    ("clinical_trial_registry_record", SCOPE_TRIAL_REGISTRATION, SCOPE_TRIAL_RESULTS),
    ("court_record", "court_record_content", SCOPE_SCIENTIFIC),
    ("official_dataset", SCOPE_DATASET_CONTENTS, SCOPE_SCIENTIFIC),
    ("original_research", SCOPE_SCIENTIFIC, SCOPE_REGULATORY),
])
def test_primary_source_eligibility_by_source_class(source_class, expected, forbidden):
    item = rec("primary_sources", "Doc", document_id="FR 2020-1", record_type=source_class,
               extension={"source_class": source_class}, verification={"status": "registry_record_retrieved"})
    contract = build_pri_contract(item)
    assert contract.authority_category == source_class
    assert expected in contract.eligibility.eligible_scopes
    assert forbidden in contract.eligibility.ineligible_scopes


def test_primary_source_results_mirror_and_unknown_class():
    trial = rec("primary_sources", "Trial", identifiers={"nct_id": "NCT01234567"}, record_type="clinical_trial_registry_record",
                extension={"source_class": "clinical_trial_registry_record", "has_results": True},
                verification={"status": "registry_record_retrieved"})
    c = build_pri_contract(trial)
    assert SCOPE_TRIAL_RESULTS in c.eligibility.eligible_scopes
    assert "sponsor_reported_not_peer_reviewed" in c.quality_limitations
    mirror = rec("primary_sources", "Case", docket_id="1:20-cv-1", record_type="court_record",
                 extension={"source_class": "court_record"}, verification={"status": "mirror_record_retrieved"})
    assert "mirror_not_issuing_body" in build_pri_contract(mirror).quality_limitations
    unknown = rec("primary_sources", "Blog", url="https://example.org/x", record_type="whatever")
    c = build_pri_contract(unknown)
    assert c.authority_category == "unknown_source_class"
    assert c.eligibility.eligible_scopes == ("record_existence",)


def test_identifiers_kept_verbatim_and_normalized_only_for_matching():
    item = rec("articles", "Paper", doi="https://doi.org/10.1000/ABC.Def", pmid="123456",
               openalex_id="https://openalex.org/W42")
    contract = build_pri_contract(item)
    assert contract.identity.identifiers["doi"] == "https://doi.org/10.1000/ABC.Def"
    assert contract.identity.match_keys == {"doi": "10.1000/abc.def", "pmid": "123456", "openalex": "W42"}
    assert match_keys({"patent_number": "US 1,234,567 B2"})["patent_number"] == "US1234567B2"
    assert match_keys({"issn_print": "1234-5678"}) == {}  # checksum-invalid ISSN gives no key


def test_access_licence_and_completeness_reasons_are_explicit():
    item = rec("articles", "Paper", access_status="paywalled", abstract="x")
    contract = build_pri_contract(item)
    assert contract.completeness == "identity_missing"
    assert {"restricted", "licence_unknown", "no_persistent_identifier", "missing_fields"} <= codes(contract)
    assert "restricted_access_metadata_only" in contract.quality_limitations
    assert json.loads(json.dumps(contract.to_dict()))["facet"] == "article"


def test_unknown_facet_fails_closed():
    with pytest.raises(ValueError):
        build_pri_contract({"facet": "blogs", "title": "x"})
