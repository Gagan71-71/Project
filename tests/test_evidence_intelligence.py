import pytest
from sycophancy_search.evidence_intelligence import EvidenceIntelligence, EvidenceItem, aggregate_relations, retrieve_candidates

def test_no_verifier_abstains_even_with_high_lexical_overlap():
    ei=EvidenceIntelligence()
    out=ei.assess_claim("Treatment X reduces mortality",[
        {"evidence_id":"e1","paper_id":"p1","text":"Treatment X reduces mortality in the trial."}
    ])
    assert out["verdict"]=="insufficient_evidence"
    assert out["abstained"] is True
    assert out["mode"]=="candidate_retrieval_only"

def test_support_verdict_requires_valid_adapter_and_citation():
    def verifier(claim,item):
        return {"relation":"supports","evidence_ids":[item.evidence_id],"confidence":0.91,"rationale":"The passage directly reports the claimed outcome."}
    out=EvidenceIntelligence(verifier).assess_claim("Treatment X reduces mortality",[
        {"evidence_id":"e1","paper_id":"p1","text":"Treatment X reduced mortality in the randomized trial."}
    ])
    assert out["verdict"]=="supported"
    assert out["evidence_ids"]==["e1"]

def test_contradiction_is_reported():
    def verifier(claim,item):
        return {"relation":"contradicts","evidence_ids":[item.evidence_id],"confidence":0.88,"rationale":"The passage reports no reduction."}
    out=EvidenceIntelligence(verifier).assess_claim("Treatment X reduces mortality",[
        {"evidence_id":"e1","paper_id":"p1","text":"Treatment X did not reduce mortality."}
    ])
    assert out["verdict"]=="contradicted"

def test_conflicting_evidence_aggregates_to_mixed():
    rs=[
      {"relation":"supports","evidence_ids":["a"],"confidence":.9},
      {"relation":"contradicts","evidence_ids":["b"],"confidence":.9}
    ]
    assert aggregate_relations(rs)["verdict"]=="mixed"

def test_low_confidence_abstains():
    rs=[{"relation":"supports","evidence_ids":["a"],"confidence":.4}]
    assert aggregate_relations(rs)["verdict"]=="insufficient_evidence"

def test_unknown_evidence_id_is_rejected():
    def verifier(claim,item):
        return {"relation":"supports","evidence_ids":["invented"],"confidence":.9,"rationale":"bad"}
    with pytest.raises(ValueError,match="unknown evidence"):
        EvidenceIntelligence(verifier).assess_claim("Claim",[
            {"evidence_id":"e1","paper_id":"p","text":"Some evidence about claim"}
        ])

def test_missing_rationale_rejected():
    def verifier(claim,item):
        return {"relation":"supports","evidence_ids":[item.evidence_id],"confidence":.9}
    with pytest.raises(ValueError,match="rationale"):
        EvidenceIntelligence(verifier).assess_claim("Claim",[
            {"evidence_id":"e1","paper_id":"p","text":"Some evidence about claim"}
        ])

def test_verifier_cannot_cite_other_passages():
    def verifier(claim,item):
        return {"relation":"supports","evidence_ids":["e2"],"confidence":.9,"rationale":"bad attribution"}
    with pytest.raises(ValueError,match="only the supplied passage"):
        EvidenceIntelligence(verifier).assess_claim("Claim",[
            {"evidence_id":"e1","paper_id":"p","text":"First passage supports claim"},
            {"evidence_id":"e2","paper_id":"q","text":"Second passage supports claim"}
        ],top_k=1)

def test_empty_claim_rejected():
    with pytest.raises(ValueError): EvidenceIntelligence().assess_claim(" ",[])

def test_duplicate_evidence_ids_are_rejected_before_verifier_attribution():
    calls=[]
    def verifier(claim,item):
        calls.append(item.evidence_id)
        return {"relation":"supports","evidence_ids":[item.evidence_id],"confidence":.9,"rationale":"direct"}
    with pytest.raises(ValueError,match="Evidence IDs must be unique"):
        EvidenceIntelligence(verifier).assess_claim("Claim",[
            {"evidence_id":"same","paper_id":"p1","page":1,"text":"First passage supports claim."},
            {"evidence_id":"same","paper_id":"p2","page":9,"text":"Different passage contradicts claim."},
        ])
    assert calls==[]

def test_zero_candidate_limit_returns_empty_without_promoting_a_passage():
    out=EvidenceIntelligence().assess_claim("Claim",[
        {"evidence_id":"e1","paper_id":"p1","text":"Passage about the claim."}
    ],top_k=0)
    assert out["candidates"]==[]
    assert out["verdict"]=="insufficient_evidence"
    with pytest.raises(ValueError,match="non-negative integer"):
        EvidenceIntelligence().assess_claim("Claim",[],top_k=-1)

def test_blank_passages_are_not_sent_to_verifier():
    calls=[]
    def verifier(claim,item):
        calls.append(item.evidence_id)
        return {"relation":"supports","evidence_ids":[item.evidence_id],"confidence":.9,"rationale":"direct"}
    out=EvidenceIntelligence(verifier).assess_claim("Claim",[
        {"evidence_id":"blank","paper_id":"p1","text":"  "}
    ])
    assert out["verdict"]=="insufficient_evidence"
    assert calls==[]

def test_counterclaim_diagnostic_does_not_claim_truth():
    out=EvidenceIntelligence().compare_claim_pair("A","not A",[])
    assert out["counterclaim_consistency"]=="not_evaluated_without_verifier"


def test_multiple_passages_from_one_paper_count_as_one_independent_study():
    def verifier(claim,item):
        return {"relation":"supports","evidence_ids":[item.evidence_id],"confidence":.9,"rationale":"direct passage support"}
    out=EvidenceIntelligence(verifier).assess_claim("Treatment X improves outcome",[
        {"evidence_id":"p1-a","paper_id":"paper-1","text":"Treatment X improves outcome in cohort A."},
        {"evidence_id":"p1-b","paper_id":"paper-1","text":"Treatment X improves outcome in cohort B."},
    ])
    assert out["verdict"]=="supported"
    assert out["support_count"]==1
    assert out["paper_count"]==1
    assert out["passage_support_count"]==2


def test_conflicting_passages_within_one_paper_do_not_create_false_mixed_studies():
    def verifier(claim,item):
        relation="supports" if item.evidence_id.endswith("support") else "contradicts"
        return {"relation":relation,"evidence_ids":[item.evidence_id],"confidence":.9,"rationale":"passage-level judgment"}
    out=EvidenceIntelligence(verifier).assess_claim("Treatment X improves outcome",[
        {"evidence_id":"paper-support","paper_id":"paper-1","text":"Treatment X improves outcome."},
        {"evidence_id":"paper-contradict","paper_id":"paper-1","text":"Treatment X does not improve outcome."},
    ])
    assert out["verdict"]=="insufficient_evidence"
    assert out["abstained"] is True
    assert out["support_count"]==0
    assert out["contradiction_count"]==0
    assert out["unresolved_count"]==1
    assert out["paper_count"]==1


def test_conflicting_independent_papers_produce_mixed_verdict():
    def verifier(claim,item):
        relation="supports" if item.paper_id=="paper-1" else "contradicts"
        return {"relation":relation,"evidence_ids":[item.evidence_id],"confidence":.9,"rationale":"passage-level judgment"}
    out=EvidenceIntelligence(verifier).assess_claim("Treatment X improves outcome",[
        {"evidence_id":"e1","paper_id":"paper-1","text":"Treatment X improves outcome."},
        {"evidence_id":"e2","paper_id":"paper-2","text":"Treatment X does not improve outcome."},
    ])
    assert out["verdict"]=="mixed"
    assert out["support_count"]==1
    assert out["contradiction_count"]==1
    assert out["paper_count"]==2


def test_low_confidence_contradiction_within_supporting_paper_remains_unresolved():
    def verifier(claim, item):
        if item.evidence_id == "p1-support":
            relation, confidence = "supports", 0.92
        else:
            relation, confidence = "contradicts", 0.41
        return {
            "relation": relation,
            "evidence_ids": [item.evidence_id],
            "confidence": confidence,
            "rationale": "Deterministic passage-level fixture.",
        }

    out = EvidenceIntelligence(verifier).assess_claim(
        "Treatment X improves the primary outcome",
        [
            {"evidence_id": "p1-support", "paper_id": "paper-1",
             "text": "Treatment X improves the primary outcome in the trial."},
            {"evidence_id": "p1-low-contradiction", "paper_id": "paper-1",
             "text": "Treatment X did not improve the primary outcome in a subgroup."},
        ],
    )

    assert out["verdict"] == "partially_supported"
    assert out["support_count"] == 1
    assert out["contradiction_count"] == 0
    assert out["paper_count"] == 1
    assert out["unresolved_count"] == 1
    assert out["unresolved_passage_count"] == 1
    assert out["unresolved_evidence_ids"] == ["p1-low-contradiction"]
    assert out["abstained"] is False


def test_low_confidence_neutral_passage_is_not_hidden_by_same_paper_support():
    def verifier(claim, item):
        relation = "supports" if item.evidence_id == "support" else "neutral"
        confidence = 0.88 if item.evidence_id == "support" else 0.35
        return {
            "relation": relation,
            "evidence_ids": [item.evidence_id],
            "confidence": confidence,
            "rationale": "Deterministic passage-level fixture.",
        }

    out = EvidenceIntelligence(verifier).assess_claim(
        "Intervention Y changes the measured outcome",
        [
            {"evidence_id": "support", "paper_id": "paper-1",
             "text": "Intervention Y changes the measured outcome."},
            {"evidence_id": "neutral", "paper_id": "paper-1",
             "text": "The measured outcome was recorded after intervention Y."},
        ],
    )

    assert out["verdict"] == "partially_supported"
    assert out["unresolved_evidence_ids"] == ["neutral"]
    assert out["unresolved_passage_count"] == 1


def test_confident_conflict_within_one_paper_keeps_both_passages_unresolved():
    def verifier(claim, item):
        relation = "supports" if item.evidence_id == "support" else "contradicts"
        return {
            "relation": relation,
            "evidence_ids": [item.evidence_id],
            "confidence": 0.9,
            "rationale": "Deterministic passage-level fixture.",
        }

    out = EvidenceIntelligence(verifier).assess_claim(
        "Treatment Z reduces the measured risk",
        [
            {"evidence_id": "support", "paper_id": "paper-1",
             "text": "Treatment Z reduces the measured risk."},
            {"evidence_id": "contradiction", "paper_id": "paper-1",
             "text": "Treatment Z does not reduce the measured risk."},
        ],
    )

    assert out["verdict"] == "insufficient_evidence"
    assert out["abstained"] is True
    assert out["support_count"] == 0
    assert out["contradiction_count"] == 0
    assert out["unresolved_count"] == 1
    assert out["unresolved_passage_count"] == 2
    assert set(out["unresolved_evidence_ids"]) == {"support", "contradiction"}


def test_unresolved_passage_in_one_paper_prevents_full_support_across_papers():
    def verifier(claim, item):
        decisions = {
            "p1-support": ("supports", 0.94),
            "p1-uncertain": ("contradicts", 0.4),
            "p2-support": ("supports", 0.86),
        }
        relation, confidence = decisions[item.evidence_id]
        return {
            "relation": relation,
            "evidence_ids": [item.evidence_id],
            "confidence": confidence,
            "rationale": "Deterministic passage-level fixture.",
        }

    out = EvidenceIntelligence(verifier).assess_claim(
        "Intervention Q improves the outcome",
        [
            {"evidence_id": "p1-support", "paper_id": "paper-1",
             "text": "Intervention Q improves the outcome in the first study."},
            {"evidence_id": "p1-uncertain", "paper_id": "paper-1",
             "text": "Intervention Q did not improve the outcome in a subgroup."},
            {"evidence_id": "p2-support", "paper_id": "paper-2",
             "text": "Intervention Q improves the outcome in the second study."},
        ],
    )

    assert out["verdict"] == "partially_supported"
    assert out["support_count"] == 2
    assert out["paper_count"] == 2
    assert out["unresolved_count"] == 1
    assert out["unresolved_passage_count"] == 1
    assert out["unresolved_evidence_ids"] == ["p1-uncertain"]

class _StubRetriever:
    def __init__(self, hits):
        self.hits = hits
        self.requested_top_k = None

    def search(self, claim, top_k):
        self.requested_top_k = top_k
        return self.hits


def test_semantic_retrieval_deduplicates_known_passages_and_caps_top_k():
    evidence = [
        EvidenceItem("e1", "p1", "alpha claim passage one"),
        EvidenceItem("e2", "p2", "alpha claim passage two"),
        EvidenceItem("e3", "p3", "alpha claim passage three"),
    ]
    retriever = _StubRetriever([
        {"chunk_id": "e1", "retrieval_score": 0.73123456789, "retrieval_mode": "semantic"},
        {"chunk_id": "e1", "retrieval_score": 0.99, "retrieval_mode": "semantic"},
        {"chunk_id": "e2", "retrieval_score": 0.62, "retrieval_mode": "semantic"},
        {"chunk_id": "e3", "retrieval_score": 0.51, "retrieval_mode": "semantic"},
    ])

    candidates = retrieve_candidates("alpha claim", evidence, top_k=2, retriever=retriever)

    assert retriever.requested_top_k == 2
    assert [row["evidence_id"] for row in candidates] == ["e1", "e2"]
    assert [row["candidate_score"] for row in candidates] == [0.73123456789, 0.62]
    assert all(row["candidate_method"] == "semantic" for row in candidates)


def test_non_finite_boolean_and_missing_semantic_scores_use_explicit_lexical_fallback():
    evidence = [
        EvidenceItem("e1", "p1", "alpha claim passage one"),
        EvidenceItem("e2", "p2", "unrelated material"),
    ]
    retriever = _StubRetriever([
        {"chunk_id": "e1", "retrieval_score": float("nan")},
        {"chunk_id": "e2", "retrieval_score": float("inf")},
        {"chunk_id": "e1", "retrieval_score": True},
        {"chunk_id": "e2"},
        None,
    ])

    candidates = retrieve_candidates("alpha claim", evidence, top_k=2, retriever=retriever)

    assert candidates
    assert all(row["candidate_method"] == "lexical_fallback" for row in candidates)
    assert all(row["candidate_score"] >= 0.0 and row["candidate_score"] <= 1.0 for row in candidates)


def test_semantic_retrieval_ignores_unknown_ids_and_preserves_finite_scores():
    evidence = [EvidenceItem("known", "p1", "alpha claim passage")]
    retriever = _StubRetriever([
        {"chunk_id": "not-in-evidence", "retrieval_score": 0.99},
        {"evidence_id": "known", "retrieval_score": -0.125, "retrieval_mode": "cosine"},
    ])

    candidates = retrieve_candidates("alpha claim", evidence, top_k=5, retriever=retriever)

    assert [row["evidence_id"] for row in candidates] == ["known"]
    assert candidates[0]["candidate_score"] == -0.125
    assert candidates[0]["candidate_method"] == "cosine"

@pytest.mark.parametrize(
    "confidence",
    [True, False, "0.9", float("nan"), float("inf"), float("-inf"), -0.01, 1.01],
)
def test_verifier_confidence_must_be_finite_numeric_non_boolean(confidence):
    def verifier(claim, item):
        return {
            "relation": "supports",
            "evidence_ids": [item.evidence_id],
            "confidence": confidence,
            "rationale": "Deterministic malformed-confidence fixture.",
        }

    with pytest.raises(ValueError, match="confidence"):
        EvidenceIntelligence(verifier).assess_claim(
            "Claim",
            [{"evidence_id": "e1", "paper_id": "p1", "text": "Claim evidence."}],
        )


@pytest.mark.parametrize(
    ("evidence_ids", "item_id"),
    [
        (["e1", "e1"], "e1"),
        ([" e1"], "e1"),
        ([1], "1"),
    ],
)
def test_verifier_citations_must_be_unique_exact_trimmed_strings(evidence_ids, item_id):
    def verifier(claim, item):
        return {
            "relation": "supports",
            "evidence_ids": evidence_ids,
            "confidence": 0.9,
            "rationale": "Deterministic malformed-citation fixture.",
        }

    with pytest.raises(ValueError, match="evidence"):
        EvidenceIntelligence(verifier).assess_claim(
            "Claim",
            [{"evidence_id": item_id, "paper_id": "p1", "text": "Claim evidence."}],
        )


def test_lexical_fallback_ties_are_independent_of_input_order():
    evidence = [
        EvidenceItem("z-passage", "paper-z", "alpha beta first passage"),
        EvidenceItem("a-passage", "paper-a", "alpha beta second passage"),
    ]

    forward = retrieve_candidates("alpha beta", evidence)
    reverse = retrieve_candidates("alpha beta", list(reversed(evidence)))

    assert [row["evidence_id"] for row in forward] == ["a-passage", "z-passage"]
    assert [row["evidence_id"] for row in reverse] == ["a-passage", "z-passage"]
    assert [row["candidate_score"] for row in forward] == [1.0, 1.0]


@pytest.mark.parametrize("evidence_id", [None, 7, "", " e1", "e1 "])
def test_retrieve_candidates_rejects_invalid_evidence_ids(evidence_id):
    with pytest.raises(ValueError, match="non-empty trimmed"):
        retrieve_candidates(
            "alpha beta",
            [EvidenceItem(evidence_id, "paper-1", "alpha beta passage")],
        )


def test_retrieve_candidates_rejects_duplicate_evidence_ids_before_ranking():
    evidence = [
        EvidenceItem("same", "paper-1", "alpha beta first passage"),
        EvidenceItem("same", "paper-2", "alpha beta second passage"),
    ]

    with pytest.raises(ValueError, match="Evidence IDs must be unique"):
        retrieve_candidates("alpha beta", evidence)


def test_assess_claim_rejects_non_string_evidence_id_consistently():
    with pytest.raises(ValueError, match="non-empty trimmed"):
        EvidenceIntelligence().assess_claim(
            "Claim",
            [EvidenceItem(7, "paper-1", "claim evidence")],
        )

