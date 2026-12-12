from hashlib import sha256

from sycophancy_search.evidence_chain import (
    validate_attribution_path,
    validate_synthesis_assertion,
    verify_evidence_span,
)


def _source(**overrides):
    text = "In adults, intervention A was associated with outcome B."
    row = {
        "exact_quote": text,
        "source_text": text,
        "page_text_sha256": sha256(text.encode()).hexdigest(),
        "quote_start_char": 0,
        "quote_end_char": len(text),
        "page": 2,
        "review_status": "reviewed",
        "reviewed_relationship": "supports",
        "attributed_claim_ids": ["claim-b"],
        "semantic_facts": {
            "population": "adults",
            "intervention": "A",
            "outcome": "B",
            "direction": "a_to_b",
            "polarity": "positive",
            "causal_status": "association",
            "effect_value": 0.12,
            "effect_unit": "risk ratio",
            "confidence_interval": [0.04, 0.20],
        },
    }
    row.update(overrides)
    return row


def test_exact_span_and_hash_pass():
    assert verify_evidence_span(_source())["valid"]


def test_tampered_quote_rejected():
    result = verify_evidence_span(_source(exact_quote="A causes B"))
    assert result == {"valid": False, "reason": "quote_not_exact"}


def test_hash_mismatch_rejected():
    result = verify_evidence_span(_source(page_text_sha256="0" * 64))
    assert result["reason"] == "source_text_hash_mismatch"


def test_boolean_offsets_rejected_as_integer():
    assert verify_evidence_span(_source(quote_start_char=True))["reason"] == "offsets_invalid"


def test_path_requires_connected_hops_and_reviewed_spans():
    evidence = {"e1": _source(), "e2": _source(attributed_claim_ids=["claim-c"], reviewed_relationship="contextualizes")}
    claims = {"claim-a": {}, "claim-b": {}, "claim-c": {}}
    path = {"start_claim_id": "claim-a", "end_claim_id": "claim-c", "steps": [
        {"from_claim_id": "claim-a", "to_claim_id": "claim-b", "evidence_id": "e1", "relationship": "supports"},
        {"from_claim_id": "claim-b", "to_claim_id": "claim-c", "evidence_id": "e2", "relationship": "contextualizes"},
    ]}
    result = validate_attribution_path(path, claims, evidence)
    assert result["valid"] and result["hop_count"] == 2


def test_path_disconnection_rejected():
    evidence = {"e1": _source()}
    path = {"start_claim_id": "claim-a", "end_claim_id": "claim-c", "steps": [
        {"from_claim_id": "claim-x", "to_claim_id": "claim-b", "evidence_id": "e1", "relationship": "supports"},
    ]}
    result = validate_attribution_path(path, {"claim-a": {}, "claim-b": {}, "claim-c": {}}, evidence)
    assert result["reason"] == "disconnected_path"


def test_unreviewed_relationship_label_rejected():
    evidence = {"e1": _source(reviewed_relationship="contradicts")}
    path = {"start_claim_id": "claim-a", "end_claim_id": "claim-b", "steps": [
        {"from_claim_id": "claim-a", "to_claim_id": "claim-b", "evidence_id": "e1", "relationship": "supports"},
    ]}
    assert validate_attribution_path(path, {"claim-a": {}, "claim-b": {}}, evidence)["reason"] == "relationship_not_reviewed_or_mismatched"


def test_unreviewed_path_evidence_rejected():
    evidence = {"e1": _source(review_status="not_reviewed")}
    path = {"start_claim_id": "claim-a", "end_claim_id": "claim-b", "steps": [
        {"from_claim_id": "claim-a", "to_claim_id": "claim-b", "evidence_id": "e1", "relationship": "supports"},
    ]}
    assert validate_attribution_path(path, {"claim-a": {}, "claim-b": {}}, evidence)["reason"] == "evidence_not_reviewed"


def test_synthesis_accepts_matching_semantics():
    result = validate_synthesis_assertion({
        "evidence_ids": ["e1"],
        "semantic_facts": {"population": "adults", "direction": "a_to_b", "polarity": "positive",
                           "causal_status": "association", "effect_value": 0.12,
                           "confidence_interval": [0.04, 0.20]},
    }, {"e1": _source()})
    assert result["valid"]


def test_synthesis_rejects_population_swap():
    result = validate_synthesis_assertion({
        "evidence_ids": ["e1"], "semantic_facts": {"population": "children"}
    }, {"e1": _source()})
    assert result["reason"] == "semantic_field_mismatch_or_source_disagreement"


def test_synthesis_rejects_causal_upgrade_from_association():
    result = validate_synthesis_assertion({
        "evidence_ids": ["e1"], "semantic_facts": {"causal_status": "causal"}
    }, {"e1": _source()})
    assert result["reason"] == "causal_strength_upgrade"


def test_synthesis_rejects_reversed_direction():
    result = validate_synthesis_assertion({
        "evidence_ids": ["e1"], "semantic_facts": {"direction": "b_to_a"}
    }, {"e1": _source()})
    assert result["reason"] == "semantic_field_mismatch_or_source_disagreement"


def test_synthesis_rejects_polarity_flip():
    result = validate_synthesis_assertion({
        "evidence_ids": ["e1"], "semantic_facts": {"polarity": "negative"}
    }, {"e1": _source()})
    assert result["reason"] == "semantic_field_mismatch_or_source_disagreement"


def test_synthesis_rejects_numeric_drift():
    result = validate_synthesis_assertion({
        "evidence_ids": ["e1"], "semantic_facts": {"effect_value": 1.2}
    }, {"e1": _source()})
    assert result["reason"] == "semantic_field_mismatch_or_source_disagreement"


def test_synthesis_rejects_missing_reviewed_annotation():
    source = _source()
    source["semantic_facts"] = {}
    result = validate_synthesis_assertion({
        "evidence_ids": ["e1"], "semantic_facts": {"population": "adults"}
    }, {"e1": source})
    assert result["reason"] == "source_field_unannotated_or_incomplete"


def test_synthesis_rejects_unknown_evidence():
    result = validate_synthesis_assertion({
        "evidence_ids": ["missing"], "semantic_facts": {"population": "adults"}
    }, {})
    assert result["reason"] == "unknown_evidence_id"


def test_single_source_semantic_mismatch_is_not_source_disagreement():
    result = validate_synthesis_assertion({
        "evidence_ids": ["e1"], "semantic_facts": {"population": "children"}
    }, {"e1": _source()})
    assert result["reason"] == "semantic_field_mismatch"


def test_synthesis_does_not_hide_conflicting_populations_across_sources():
    adult = _source()
    child = _source(semantic_facts={**_source()["semantic_facts"], "population": "children"})
    result = validate_synthesis_assertion({
        "evidence_ids": ["e1", "e2"], "semantic_facts": {"population": "adults"}
    }, {"e1": adult, "e2": child})
    assert result["reason"] == "semantic_field_mismatch_or_source_disagreement"


def test_synthesis_cannot_select_stronger_causal_source_and_ignore_association():
    association = _source()
    causal = _source(semantic_facts={**_source()["semantic_facts"], "causal_status": "causal"})
    result = validate_synthesis_assertion({
        "evidence_ids": ["e1", "e2"], "semantic_facts": {"causal_status": "causal"}
    }, {"e1": association, "e2": causal})
    assert result["reason"] == "causal_strength_upgrade"


def test_synthesis_rejects_field_missing_from_one_cited_source():
    first = _source()
    second = _source()
    second["semantic_facts"] = {k: v for k, v in second["semantic_facts"].items() if k != "population"}
    result = validate_synthesis_assertion({
        "evidence_ids": ["e1", "e2"], "semantic_facts": {"population": "adults"}
    }, {"e1": first, "e2": second})
    assert result["reason"] == "source_field_unannotated_or_incomplete"


def test_synthesis_rejects_unrecognized_semantic_field():
    result = validate_synthesis_assertion({
        "evidence_ids": ["e1"], "semantic_facts": {"certainty": "definitive"}
    }, {"e1": _source()})
    assert result["reason"] == "unknown_semantic_fields"


def test_synthesis_rejects_confidence_interval_drift():
    result = validate_synthesis_assertion({
        "evidence_ids": ["e1"], "semantic_facts": {"confidence_interval": [0.10, 0.30]}
    }, {"e1": _source()})
    assert result["reason"] == "semantic_field_mismatch"


def test_synthesis_rejects_effect_unit_swap():
    result = validate_synthesis_assertion({
        "evidence_ids": ["e1"], "semantic_facts": {"effect_unit": "odds ratio"}
    }, {"e1": _source()})
    assert result["reason"] == "semantic_field_mismatch"
