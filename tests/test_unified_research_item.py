import pytest

from sycophancy_search.unified_research_item import UnifiedResearchItem, adapt_records, ranking_records
from sycophancy_search.ranker import score_research_items


@pytest.mark.parametrize("facet,record", [
    ("datasets", {"title": "Dataset of trial outcomes", "dataset_doi": "10.5555/data", "description": "Trial measurements"}),
    ("articles", {"title": "Article on trial outcomes", "doi": "10.5555/article", "abstract": "Trial results"}),
    ("journals", {"title": "Journal record", "pmid": "12345", "abstract": "Clinical research"}),
    ("patents_ip", {"title": "Mechanical dosing apparatus", "patent_number": "US1234567", "cpc_codes": ["A61M"]}),
    ("primary_sources", {"title": "FOIA correspondence", "foia_id": "FOIA-2020-1", "text": "Agency correspondence"}),
])
def test_facet_adapters_produce_common_interface(facet, record):
    item = UnifiedResearchItem.from_native(record, facet=facet, provider="fixture")
    assert item.facet == facet
    assert item.record_id
    assert item.title == record["title"]
    view = item.to_model_record()
    assert view["record_id"] == item.record_id
    assert view["facet"] == facet
    assert view["source"] == "fixture"


def test_identifiers_and_licence_unknowns_are_not_invented():
    item = UnifiedResearchItem.from_native({"title": "Old archive scan"}, facet="primary_sources")
    assert item.identifiers == {}
    assert item.license_status == "unknown"
    assert item.verification == {}


def test_malformed_native_record_fails_closed():
    with pytest.raises(ValueError):
        UnifiedResearchItem.from_native({"abstract": "missing title"}, facet="articles")
    with pytest.raises(ValueError):
        UnifiedResearchItem.from_native({"title": "x"}, facet="unknown")


def test_cross_facet_ranking_adapter_preserves_facet_and_identifiers():
    items = [
        UnifiedResearchItem.from_native(
            {"title": "AI sycophancy dataset", "description": "AI language model evaluation"},
            facet="datasets", provider="fixture"),
        UnifiedResearchItem.from_native(
            {"title": "AI sycophancy patent", "abstract": "AI language model evaluation",
             "patent_number": "US-1"},
            facet="patents_ip", provider="fixture"),
    ]
    rows = ranking_records(items)
    scored = score_research_items(items, "AI sycophancy")
    assert len(scored) == 2
    assert {x["facet"] for x in scored} == {"datasets", "patents_ip"}
    assert rows[1]["patent_number"] == "US-1"
    assert scored[1]["identifiers"]["patent_number"] == "US-1"


def test_ranker_adapter_preserves_all_five_facet_types_in_one_mixed_corpus():
    facets = ["datasets", "articles", "journals", "patents_ip", "primary_sources"]
    items = [
        UnifiedResearchItem.from_native(
            {"title": f"AI sycophancy evidence record {facet}",
             "abstract": "Research on AI language model agreement and user pressure."},
            facet=facet, provider="fixture")
        for facet in facets
    ]
    scored = score_research_items(items, "AI sycophancy")
    assert len(scored) == len(facets)
    assert {row["facet"] for row in scored} == set(facets)
    assert all(row["record_type"] == row["facet"] for row in scored)


class FakeClient:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def complete_json(self, system, payload):
        self.calls.append((system, payload))
        return self.response


def test_pri_adapter_passes_facet_and_native_identifier_to_existing_guardrails():
    from sycophancy_search.model_orchestration import model_assisted_pri_items
    item = UnifiedResearchItem.from_native(
        {"title": "Patent on AI model feedback", "patent_number": "US1234567",
         "abstract": "The invention describes feedback from an AI language model."},
        facet="patents_ip", provider="fixture")
    client = FakeClient({"directions": []})
    result = model_assisted_pri_items(client, "AI model feedback", [item])
    sent = client.calls[0][1]["papers"][0]
    assert sent["paper_id"] == item.record_id
    assert sent["title"] == item.title
    assert result["record_scope"] == "multi_facet"
    assert result["record_count"] == 1


def test_iasr_adapter_passes_primary_source_through_existing_evidence_checks():
    from sycophancy_search.model_orchestration import model_assisted_iasr_items
    item = UnifiedResearchItem.from_native(
        {"title": "FOIA report on AI procurement", "foia_id": "FOIA-2020-1",
         "abstract": "The agency evaluated automated decision systems."},
        facet="primary_sources", provider="fixture")
    client = FakeClient({"evaluations": []})
    result = model_assisted_iasr_items(client, "AI procurement", ["oversight"], [item])
    sent = client.calls[0][1]["papers"][0]
    assert sent["paper_id"] == item.record_id
    assert sent["title"] == item.title
    assert result["record_scope"] == "multi_facet"
    assert result["record_count"] == 1
