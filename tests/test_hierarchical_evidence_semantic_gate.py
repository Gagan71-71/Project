from hashlib import sha256

from sycophancy_search.hierarchical_evidence import synthesize_evidence_with_model


class StubClient:
    def __init__(self, payload):
        self.payload = payload

    def complete_json(self, _prompt, _data):
        return self.payload


def _mapped(review_status="reviewed"):
    page_text = "In adults, intervention A was associated with outcome B."
    digest = sha256(page_text.encode()).hexdigest()
    quote = page_text
    evidence = {
        "evidence_id": "ev-1",
        "document": "study.pdf",
        "document_sha256": "a" * 64,
        "page": 1,
        "quote": quote,
        "page_text_sha256": digest,
        "quote_start_char": 0,
        "quote_end_char": len(quote),
        "quote_offset_unit": "unicode_code_points",
        "quote_truncated": False,
        "review_status": review_status,
        "semantic_facts": {
            "population": "adults",
            "intervention": "A",
            "outcome": "B",
            "direction": "a_to_b",
            "polarity": "positive",
            "causal_status": "association",
        },
    }
    return {
        "query": "intervention A outcome B",
        "documents": [{
            "sha256": "a" * 64,
            "pages": [{"page": 1, "text": page_text, "text_sha256": digest}],
        }],
        "evidence_register": [evidence],
    }


def test_synthesis_integrates_semantic_gate_against_reviewed_annotations():
    payload = {"observations": [{
        "statement": "In adults, A was associated with B.",
        "interpretation_type": "supporting",
        "evidence": [{"evidence_id": "ev-1", "quote": "associated with outcome B"}],
        "semantic_facts": {"population": "adults", "direction": "a_to_b",
                           "polarity": "positive", "causal_status": "association"},
    }], "unresolved_questions": []}
    result = synthesize_evidence_with_model(StubClient(payload), _mapped())
    check = result["observations"][0]["semantic_integrity"]
    assert check["valid"]
    assert check["checked_fields"] == ["population", "direction", "polarity", "causal_status"]


def test_synthesis_abstains_when_source_semantics_are_not_reviewed():
    payload = {"observations": [{
        "statement": "A causes B.",
        "interpretation_type": "supporting",
        "evidence": [{"evidence_id": "ev-1", "quote": "associated with outcome B"}],
        "semantic_facts": {"causal_status": "causal"},
    }], "unresolved_questions": []}
    result = synthesize_evidence_with_model(StubClient(payload), _mapped("not_reviewed"))
    check = result["observations"][0]["semantic_integrity"]
    assert not check["valid"]
    assert check["reason"] == "source_semantics_not_reviewed"
