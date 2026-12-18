import json
from pathlib import Path
from unittest.mock import patch

import pytest

from sycophancy_search import providers
from sycophancy_search.facets import datasets, journals, patents, primary_sources

FIXTURES = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIXTURES / name).read_text())


class Recorder:
    def __init__(self, payload):
        self.payload, self.calls = payload, []

    def __call__(self, url, params=None, headers=None, timeout=25, credential=None, credential_required=False):
        self.calls.append({"url": url, "params": params, "credential": credential,
                           "credential_required": credential_required})
        return self.payload


def run(adapter, fixture, query="glucose"):
    rec = Recorder(load(fixture))
    with patch.object(providers, "_get", rec):
        return adapter(query, 10), rec


def test_datacite_mapping_preserves_provenance_licence_and_unknowns():
    items, rec = run(datasets.search_datacite, "datacite.json")
    assert rec.calls[0]["params"]["resource-type-id"] == "dataset"
    assert len(items) == 2  # the untitled record is dropped, not invented
    first, second = items
    assert first.record_type == "dataset_search_result" and first.extension["ingested"] is False
    assert first.identifiers["dataset_doi"] == "10.5061/dryad.test001"
    assert first.license_status == "public_domain_declared_by_source"
    assert first.license_evidence["evidence"]
    assert first.extension["related_identifiers"][0]["origin"] == "source_declared"
    assert first.extension["version"] == "2" and first.extension["formats"] == ["text/csv"]
    assert first.provenance["provider"] == "DataCite" and first.provenance["retrieved_at"]
    assert "<p>" not in first.summary
    assert second.access_status == "institution_or_login_restricted"
    assert second.license_status == "licence_declared_by_source"  # stated, but not a known SPDX licence
    assert second.organizations[0]["name"] == "Example Repository"


def test_zenodo_open_files_only_get_download_urls_when_open():
    items, _ = run(datasets.search_zenodo, "zenodo.json")
    open_item, embargoed = items
    assert open_item.access_status == "lawful_open_full_text"
    assert open_item.extension["files"][0]["download_url"].startswith("https://zenodo.org/")
    assert open_item.license_status == "licence_declared_by_source" and "CC-BY-4.0" in open_item.license_evidence["identifiers"]
    assert embargoed.access_status == "embargoed"
    assert embargoed.extension["files"][0]["download_url"] == ""
    assert embargoed.license_status == "licence_unknown"


def test_journal_sources_validate_issn_and_keep_unknowns():
    doaj, _ = run(journals.search_doaj_journals, "doaj.json", query="endocrinology journal")
    cross, _ = run(journals.search_crossref_journals, "crossref_journals.json")
    oa, rec = run(journals.search_openalex_sources, "openalex_sources.json")
    assert rec.calls[0]["params"]["filter"] == "type:journal"
    j = doaj[0]
    assert j.identifiers == {"issn_print": "0028-0836", "issn_electronic": "1476-4687"}
    assert j.extension["doaj_status"] == "listed_in_doaj" and j.record_type == "journal"
    bad = [x for x in cross if x.title == "Bad ISSN Quarterly"][0]
    assert bad.identifiers == {} and bad.verification["rejected_issn_values"] == ["1234-5678"]
    assert bad.extension["open_access"] == "unknown" and bad.extension["doaj_status"] == "unknown"
    merged = journals.merge_journal_records(doaj + cross + oa)
    group = [g for g in merged if "0028-0836" in g["issns"]][0]
    assert sorted(group["providers"]) == ["Crossref", "DOAJ", "OpenAlex"]
    assert group["conflicts"] == ["publisher"]  # "Example Press" vs "Example Press Ltd" kept side by side
    assert any(g["title"] == "Bad ISSN Quarterly" for g in merged)


def test_doaj_source_url_is_doajs_own_https_page_not_the_publisher_homepage():
    # Live run 49944405570: 2 of 10 DOAJ records had a plain http:// publisher homepage as the
    # source URL. The retrieved record is DOAJ's journal page; the homepage is kept as a field.
    data = load("doaj.json")
    data["results"][0]["bibjson"]["ref"] = {"journal": "http://journal.example.org"}
    data["results"].append({"id": "noissn", "bibjson": {"title": "No ISSN Journal",
                                                         "ref": {"journal": "http://plain.example.org"}}})
    rec = Recorder(data)
    with patch.object(providers, "_get", rec):
        items = journals.search_doaj_journals("endocrinology journal", 5)
    first, no_issn = items[0], items[-1]
    assert first.source_url == "https://doaj.org/toc/1476-4687"
    assert first.extension["journal_homepage"] == "http://journal.example.org"
    assert no_issn.source_url == ""  # never an http:// link presented as the record
    assert all(i.source_url == "" or i.source_url.startswith("https://") for i in items)


def test_doaj_query_goes_in_path_encoded():
    rec = Recorder(load("doaj.json"))
    with patch.object(providers, "_get", rec):
        journals.search_doaj_journals("a/b c", 5)
    assert rec.calls[0]["url"].endswith("/journals/a%2Fb%20c")


@pytest.fixture
def patentsview_live(monkeypatch):
    # The service is paused upstream; these tests check the mapping for when it returns.
    monkeypatch.setattr(patents, "PATENTSVIEW_PAUSED", False)


def test_patentsview_paused_upstream_raises_before_any_request():
    rec = Recorder(load("patentsview.json"))
    with patch.object(providers, "_get", rec), pytest.raises(patents.ProviderPaused) as err:
        patents.search_patentsview("glucose", 10)
    assert rec.calls == []
    assert "2026-03-20" in str(err.value) and "uspto.gov" in str(err.value)


def test_patentsview_paused_shows_as_provider_paused_in_facet_search():
    from sycophancy_search.facets.search import run_facet_search
    rec = Recorder(load("patentsview.json"))
    with patch.object(providers, "_get", rec):
        # The facet also searches the USPTO Open Data Portal first (tests/facets/test_uspto_odp.py).
        out = run_facet_search("sensor", ["patents_ip"], providers={"patents_ip": ["USPTO PatentsView"]})
    diag = out["provider_diagnostics"][0]
    assert diag["provider"] == "USPTO PatentsView" and diag["status"] == "provider_paused"
    assert diag["records_returned"] == 0 and diag["request_count"] == 0 and rec.calls == []
    assert out["facet_status"] == {"patents_ip": "unavailable"}


def test_patentsview_requires_credential_and_types_grants(patentsview_live):
    items, rec = run(patents.search_patentsview, "patentsview.json")
    call = rec.calls[0]
    assert call["credential"] == "patentsview" and call["credential_required"] is True
    q = json.loads(call["params"]["q"])
    assert "_or" in q
    assert len(items) == 2
    unique = patents.deduplicate_patents(items)
    assert len(unique) == 1
    p = unique[0]
    assert p.record_type == "granted_patent" and p.extension["document_status"] == "granted_patent"
    assert p.extension["legal_status"] == "unknown"
    assert p.identifiers["patent_number"] == "US11000001"
    assert p.identifiers["application_number"] == "16/000,001"
    assert p.people[0]["role"] == "inventor" and p.organizations[0]["role"] == "assignee"
    assert p.classifications == ["A61B5/145"]
    assert p.dates["filed"] == "2019-02-01" and p.dates["priority"] is None


def test_patent_query_validation_and_filters():
    q = patents.build_patentsview_query("sensor", date_from="2020-01-01", cpc_prefix="a61b")
    assert q["_and"][1] == {"_gte": {"patent_date": "2020-01-01"}}
    assert q["_and"][2] == {"_begins": {"cpc_current.cpc_group_id": "A61B"}}
    with pytest.raises(ValueError):
        patents.build_patentsview_query("x", date_from="01/01/2020")
    with pytest.raises(ValueError):
        patents.build_patentsview_query("x", cpc_prefix="not-a-cpc")
    with pytest.raises(ValueError):
        patents.build_patentsview_query("   ")


def test_patent_families_only_from_explicit_ids_and_doi_links_only_on_exact_match(patentsview_live):
    items, _ = run(patents.search_patentsview, "patentsview.json")
    groups = patents.group_patent_families(patents.deduplicate_patents(items))
    assert groups[0]["basis"] == "no_family_identifier_from_source"
    from sycophancy_search.unified_research_item import UnifiedResearchItem
    art = UnifiedResearchItem.from_native({"title": "Sensor paper", "doi": "10.1000/sensor.1"}, facet="articles")
    other = UnifiedResearchItem.from_native({"title": "Glucose sensor housing with corrugated grip"}, facet="articles")
    links = patents.link_patent_citations_to_articles(
        items[0], ["Smith et al., Sensor paper, doi:10.1000/SENSOR.1", "Glucose sensor housing with corrugated grip"],
        [art, other])
    assert [l.target_record_id for l in links] == [art.record_id]
    assert links[0].verification == "verified_identifier"


def test_primary_sources_classes_and_verification():
    fr, rec = run(primary_sources.search_federal_register, "federal_register.json")
    assert fr[0].record_type == "regulatory_record"
    assert fr[0].verification["status"] == "registry_record_retrieved"
    assert fr[0].extension["exact_locator"]["citation"] == "89 FR 1"
    assert fr[0].identifiers["document_id"] == "FR 2024-00001"
    ct, _ = run(primary_sources.search_clinicaltrials, "clinicaltrials.json")
    assert [x.identifiers["nct_id"] for x in ct] == ["NCT00000001"]  # malformed id dropped
    assert ct[0].record_type == "clinical_trial_registry_record"
    assert "does not verify" in ct[0].extension["registry_caveat"]
    cl, rec = run(primary_sources.search_courtlistener, "courtlistener.json")
    assert rec.calls[0]["credential"] == "courtlistener" and rec.calls[0]["credential_required"] is False
    assert cl[0].verification["status"] == "mirror_record_retrieved"
    assert cl[0].verification["is_original_source"] is False


@pytest.mark.parametrize("url,klass,verification", [
    ("https://www.federalregister.gov/documents/x", "regulatory_record", "host_recognized_unverified"),
    ("https://www.courtlistener.com/opinion/1/", "court_record", "host_recognized_unverified"),
    ("https://official-gov-records.example.com/doc", "unknown_source_class", "unverified"),
    ("http://www.federalregister.gov/x", "unknown_source_class", "unverified"),
    ("https://www.federalregister.gov.evil.example/x", "unknown_source_class", "unverified"),
])
def test_source_url_classification_ignores_self_description(url, klass, verification):
    out = primary_sources.classify_source_url(url, declared_kind="official government record")
    assert out["source_class"] == klass and out["verification"] == verification
    assert out["declared_kind_claim"] == "official government record"
