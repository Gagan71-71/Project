"""Facet-specific PRI/IASR output through model_orchestration, with paper behaviour unchanged."""
import json

from sycophancy_search.intent_alignment import extract_evidence_units
from sycophancy_search.model_orchestration import model_assisted_iasr_items, model_assisted_pri_items
from sycophancy_search.unified_research_item import UnifiedResearchItem


class FakeClient:
    def __init__(self, response):
        self.response, self.calls = response, []

    def complete_json(self, system, payload):
        self.calls.append((system, payload))
        return self.response


def rec(facet, title, **fields):
    return UnifiedResearchItem.from_native({"title": title, **fields}, facet=facet, provider="fixture")


PATENT = rec("patents_ip", "Glucose sensor", patent_number="US1234567B2",
             abstract="The invention claims a sensor that reduces glucose drift.")
ARTICLE = rec("articles", "Sensor trial", doi="10.1000/trial.1", publication_date="2022-02-01",
              abstract="The sensor reduces glucose drift in 40 adults.",
              extension={"patent_citations": ["US1234567B2"]})


def unit(item):
    return extract_evidence_units(item.to_model_record())[0]


def paper_id(item):
    row = item.to_model_record()
    return str(row.get("doi") or row.get("openalex_id") or row.get("id"))


def iasr_row(item, status):
    u = unit(item)
    return {"paper_id": paper_id(item), "alignment_score_0_100": 80, "rationale": "r", "matched_concepts": [],
            "evidence_status": status, "evidence": [{"evidence_unit_id": u["evidence_unit_id"], "quote": u["text"]}]}


def test_iasr_items_get_facet_grounding_and_scope_limited_records_lose_scientific_stance():
    client = FakeClient({"evaluations": [{"interpretation": "drift reduction",
                                          "papers": [iasr_row(PATENT, "supported"), iasr_row(ARTICLE, "supported")]}]})
    result = model_assisted_iasr_items(client, "Does the sensor reduce drift?", ["drift reduction"], [PATENT, ARTICLE])
    rows = {r["paper_id"]: r for r in result["evaluations"][0]["papers"]}
    patent_row, article_row = rows[paper_id(PATENT)], rows[paper_id(ARTICLE)]
    assert patent_row["evidence_status"] == "insufficient_evidence"
    assert patent_row["scope_limited_model_status"] == "supported"
    assert "what_was_claimed_or_filed" in patent_row["facet_downgrade_reason"]
    assert patent_row["facet_grounding"]["facet"] == "patent"
    assert article_row["evidence_status"] == "supported"
    assert article_row["facet_grounding"]["may_support_scientific_claim"] is True
    assert result["facet_scope_downgrades"] == 1 and result["output_shape"] == "facet_specific"
    report = result["facet_reasoning"]
    assert {c["facet"] for c in report["contracts"]} == {"patent", "article"}
    (cites,) = [r for r in report["relationships"] if r["relation"] == "cites"]
    assert (cites["source_record_id"], cites["target_record_id"]) == (ARTICLE.record_id, PATENT.record_id)
    assert cites["evidence"][0]["value"] == "US1234567B2"
    json.dumps(result)


def test_pri_items_flag_directions_resting_only_on_scope_limited_records():
    u = unit(PATENT)
    client = FakeClient({"directions": [{
        "title": "Sensor drift landscape", "description": "d", "rationale": "r",
        "supporting_paper_ids": [paper_id(PATENT)],
        "supporting_evidence": [{"paper_id": paper_id(PATENT), "evidence_unit_id": u["evidence_unit_id"], "quote": u["text"]}],
        "proposed_question": "q", "corpus_observation": "o"}]})
    result = model_assisted_pri_items(client, "sensor drift", [PATENT, ARTICLE])
    (direction,) = result["directions"]
    assert direction["supporting_records"][0]["facet"] == "patent"
    assert "landscape observation" in direction["grounding_note"]
    assert result["output_shape"] == "facet_specific"
    assert len(result["facet_reasoning"]["contracts"]) == 2


def test_plain_paper_dicts_keep_the_existing_paper_shaped_output():
    paper = {"id": "p1", "title": "Paper", "abstract": "The sensor reduces glucose drift."}
    client = FakeClient({"evaluations": []})
    result = model_assisted_iasr_items(client, "q", ["i"], [paper])
    assert "facet_reasoning" not in result and "output_shape" not in result
    client = FakeClient({"directions": []})
    result = model_assisted_pri_items(client, "q", [paper])
    assert "facet_reasoning" not in result and "output_shape" not in result


def test_model_payload_is_unchanged_by_the_facet_layer():
    client = FakeClient({"evaluations": []})
    model_assisted_iasr_items(client, "q", ["i"], [PATENT])
    sent = client.calls[0][1]["papers"][0]
    assert set(sent) == {"paper_id", "title", "evidence_units"}
