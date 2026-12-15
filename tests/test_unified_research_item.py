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
    items = adapt_records([
        {"title": "AI sycophancy dataset", "description": "AI language model evaluation"},
        {"title": "AI sycophancy patent", "abstract": "AI language model evaluation", "patent_number": "US-1"},
    ], facet="datasets")
    rows = ranking_records(items)
    scored = score_research_items(items, "AI sycophancy")
    assert len(scored) == 2
    assert {x["facet"] for x in scored} == {"datasets"}
    assert rows[1]["patent_number"] == "US-1"
