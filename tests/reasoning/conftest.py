"""Offline cross-facet fixture corpus for facet_semantics tests. All values are invented fixtures."""
import pytest

from sycophancy_search.unified_research_item import UnifiedResearchItem


def make(facet, title="Record", provider="fixture", **fields):
    return UnifiedResearchItem.from_native({"title": title, **fields}, facet=facet, provider=provider)


def build_corpus():
    rct = make("articles", "Metformin RCT", doi="10.1000/art.1", publication_date="2021-06-01",
               abstract="In a randomised trial of 120 adults, metformin reduced HbA1c compared with placebo.",
               full_text="Enrolment closed with 120 participants and the trial was completed in 2020.",
               extension={"study_design": "randomized_controlled_trial", "trial_registry_ids": ["NCT01234567"],
                          "dataset_identifiers": ["10.5061/dryad.c1"], "venue_issn": "0028-0836"})
    cohort = make("articles", "Metformin cohort", doi="10.1000/obs.2", publication_date="2022-03-01",
                  abstract="Metformin use was associated with lower HbA1c in a cohort of 5000 adults.",
                  extension={"study_design": "prospective_cohort"})
    assertion = make("articles", "Registry analysis", doi="10.1000/reg.3", publication_date="2022-05-01",
                     abstract="Metformin reduces HbA1c in our registry data.",
                     extension={"study_design": "cross_sectional"})
    null_rct = make("articles", "Null RCT", doi="10.1000/null.4", publication_date="2023-01-01",
                    abstract="In 300 adults, metformin did not reduce HbA1c compared with placebo.",
                    extension={"study_design": "randomized_controlled_trial"})
    dataset = make("datasets", "Trial data", provider="DataCite", dataset_doi="10.5061/dryad.c1",
                   publication_date="2021", abstract="Visit-level HbA1c measurements from 120 adults.",
                   extension={"repository": "Dryad", "version": "2", "population": "120 adults with type 2 diabetes",
                              "variables": [{"name": "hba1c", "unit": "%"}, {"name": "arm"}],
                              "collection_method": "Clinic visits every 3 months",
                              "missingness": {"documented": True, "description": "4 participants missed week 12"},
                              "linked_publications": [{"identifier": "10.1000/art.1", "relation": "analysed_in"}],
                              "related_identifiers": [{"relation_type": "IsSupplementTo",
                                                       "identifier": "10.1000/art.1", "identifier_type": "DOI"}]})
    journal = make("journals", "Journal of Fixtures", identifiers={"issn_print": "0028-0836"},
                   extension={"publisher": "Fixture Press",
                              "indexing": [{"indexer": "DOAJ", "status": "not_listed"}],
                              "corrections_retractions": [{"notice_type": "retraction",
                                                           "target_identifier": "10.1000/obs.2",
                                                           "notice_identifier": "10.1000/ret.1"}]})
    trial = make("primary_sources", "Metformin trial registration", provider="ClinicalTrials.gov",
                 record_type="clinical_trial_registry_record", identifiers={"nct_id": "NCT01234567"},
                 source_url="https://clinicaltrials.gov/study/NCT01234567",
                 abstract="This trial tests whether metformin lowers HbA1c in adults with type 2 diabetes. "
                          "Overall status: terminated (low enrolment).",
                 dates={"first_posted": "2018-01-10", "start": "2018-02"},
                 verification={"status": "registry_record_retrieved"},
                 extension={"source_class": "clinical_trial_registry_record", "overall_status": "TERMINATED",
                            "has_results": False, "publisher_identity": "Fixture University"})
    patent = make("patents_ip", "Extended-release metformin", provider="USPTO",
                  identifiers={"patent_number": "US10123456B2", "application_number": "15/123,456"},
                  abstract="An extended-release metformin tablet.", dates={"filed": "2016-04-01", "granted": "2019-01-01"},
                  people=[{"name": "A. Inventor", "role": "inventor"}],
                  extension={"jurisdiction": "US", "kind_code": "B2", "document_status": "granted_patent",
                             "family_id": "FAM-77",
                             "claims": [{"number": 1, "text": "A method of lowering HbA1c comprising administering an "
                                                              "extended-release metformin formulation."},
                                        {"number": 2, "text": "The method of claim 1, taken once daily.",
                                         "depends_on": 1}],
                             "assignees": [{"name": "Acme Pharma", "role": "original"}],
                             "legal_status": "active", "legal_status_source": "USPTO Patent Center",
                             "legal_status_as_of": "2026-11-01"})
    court = make("primary_sources", "Doe v. Acme Pharma", provider="CourtListener", record_type="court_record",
                 identifiers={"docket_id": "1:22-cv-01234"}, source_url="https://www.courtlistener.com/opinion/1/doe/",
                 abstract="Plaintiff alleges that Acme Pharma marketed extended-release metformin without warnings. "
                          "Case status: dismissed.",
                 dates={"decided": "2023-09-01"}, verification={"status": "mirror_record_retrieved"},
                 extension={"source_class": "court_record", "publisher_identity": "D. Del.",
                            "jurisdiction": "United States (federal)", "case_status": "dismissed",
                            "mirror_note": "CourtListener is an archive, not the issuing court."})
    rule = make("primary_sources", "Labeling for extended-release metformin", provider="Federal Register",
                record_type="regulatory_record", identifiers={"document_id": "FR 2024-01234"},
                source_url="https://www.federalregister.gov/d/2024-01234",
                abstract="FDA requires labeling changes for extended-release metformin products.",
                dates={"published": "2024-02-01"}, verification={"status": "registry_record_retrieved"},
                extension={"source_class": "regulatory_record", "publisher_identity": "Food and Drug Administration",
                           "document_type": "Rule"})
    return {"rct": rct, "cohort": cohort, "assertion": assertion, "null_rct": null_rct, "dataset": dataset,
            "journal": journal, "trial": trial, "patent": patent, "court": court, "rule": rule}


@pytest.fixture
def corpus():
    return build_corpus()


@pytest.fixture
def make_record():
    return make
