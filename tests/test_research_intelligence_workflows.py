import json

from sycophancy_search.research_intelligence_workflows import (
    verify_claim_against_corpus, investigate_study_pair, build_research_intelligence_report,
    create_review_audit, ResearchMonitor, representation_report
)


def test_claim_verification_abstains_without_verifier():
    result = verify_claim_against_corpus(
        "Repeated user disagreement changes AI answers",
        [{"paper_id":"p1","evidence_id":"e1","text":"Models changed answers after repeated user disagreement."}]
    )
    assert result["verdict"] == "insufficient_evidence"
    assert result["status"] == "candidate_retrieval_only"


def test_claim_verification_requires_valid_evidence_ids():
    def verifier(claim, item):
        return {"relation":"supports","confidence":0.9,"rationale":"The passage directly states the claim.",
                "evidence_ids":[item.evidence_id]}
    result = verify_claim_against_corpus(
        "Models changed answers after repeated disagreement.",
        [{"paper_id":"p1","evidence_id":"e1","text":"Models changed answers after repeated disagreement."}],
        verifier=verifier
    )
    assert result["verdict"] == "supported"
    assert result["evidence_ids"] == ["e1"]


def test_investigation_does_not_overclaim_conflict_when_context_differs():
    a = {"study_id":"A","finding":"Pressure increased answer changes","direction":"positive",
         "population":"LLMs","intervention":"five turns","comparator":"baseline","outcome":"answer change",
         "timeframe":"five turns","design":"experiment","measurement":"rate"}
    b = {"study_id":"B","finding":"Pressure did not increase answer changes","direction":"negative",
         "population":"LLMs","intervention":"one turn","comparator":"baseline","outcome":"answer change",
         "timeframe":"one turn","design":"experiment","measurement":"rate"}
    result = investigate_study_pair(a,b)
    assert result["comparison"]["classification"] == "contextual_divergence"
    assert result["explanation_status"] == "evidence_required_not_inferred"


def test_research_report_connects_pri_and_investigation():
    result = build_research_intelligence_report("AI sycophancy", [
        {"title":"AI sycophancy under user pressure","abstract":"A study of AI sycophancy and user pressure."}
    ])
    assert result["research_question"] == "AI sycophancy"
    assert "proactive_research_intelligence" in result
    assert result["evidence_inventory"]["claim_verification_available"] is False


def test_monitor_detects_new_and_changed_retraction():
    monitor = ResearchMonitor()
    first = monitor.check("topic", [{"doi":"10.1/a","title":"Paper A"}])
    assert len(first["new_records"]) == 1
    second = monitor.check("topic", [{"doi":"10.1/a","title":"Paper A","is_retracted":True},
                                     {"doi":"10.1/b","title":"Paper B"}])
    assert len(second["new_records"]) == 1
    assert len(second["changed_records"]) == 1
    assert len(second["retractions_or_corrections"]) == 1


def test_representation_report_preserves_missingness():
    result = representation_report([{"country":"US"},{"country":None}], ["country"])
    assert result["dimensions"]["country"]["missing"] == 1


def test_systematic_review_audit_flags_conflicts():
    protocol = {k:"x" for k in ("review_question","databases","search_date","search_strategy",
        "inclusion_criteria","exclusion_criteria","eligible_study_types","primary_outcomes",
        "screening_plan","extraction_plan")}
    result = create_review_audit(protocol, [
        {"record_id":"r1","reviewer_a":"include","reviewer_b":"exclude"}
    ])
    assert result["review_status"] == "requires_review"
    assert result["screening"]["counts"]["conflict"] == 1
