import math
from types import SimpleNamespace

import pytest

from sycophancy_search.claim_verification import verify_claim
from sycophancy_search.nli_claim_verifier import (CALIBRATED_THRESHOLDS, RECOMMENDED_NLI_MODEL, NLIThresholds,
                                                  calibrated_relation, nli_passage_verifier)

STRONG = CALIBRATED_THRESHOLDS[RECOMMENDED_NLI_MODEL]


class FakeNLI:
    """Returns fixed logits per premise; label order mirrors the real model config."""

    def __init__(self, table, id2label=None):
        self.table = table
        self.model = SimpleNamespace(config=SimpleNamespace(
            id2label=id2label or {0: "entailment", 1: "neutral", 2: "contradiction"}))

    def predict(self, pairs, show_progress_bar=False):
        return [[math.log(max(p, 1e-9)) for p in self.table[premise]] for premise, _ in pairs]


def test_modest_entailment_counts_as_support_but_argmax_would_not():
    relation, confidence = calibrated_relation(0.35, 0.45, 0.20, STRONG)
    assert relation == "supports" and confidence >= 0.65


def test_contradiction_needs_a_high_probability():
    assert calibrated_relation(0.05, 0.15, 0.80, STRONG)[0] == "neutral"
    relation, confidence = calibrated_relation(0.02, 0.03, 0.95, STRONG)
    assert relation == "contradicts" and confidence >= 0.65


def test_unrelated_sentence_stays_neutral():
    assert calibrated_relation(0.05, 0.93, 0.02, STRONG)[0] == "neutral"


def test_uncalibrated_model_needs_explicit_thresholds():
    with pytest.raises(ValueError):
        nli_passage_verifier(FakeNLI({}), "some/other-model")
    nli_passage_verifier(FakeNLI({}), "some/other-model",
                         thresholds=NLIThresholds(0.5, 0.9, 1.0, "test"))


def test_unexpected_labels_are_refused():
    with pytest.raises(RuntimeError):
        nli_passage_verifier(FakeNLI({}, id2label={0: "yes", 1: "no"}), RECOMMENDED_NLI_MODEL)


def test_end_to_end_support_through_verify_claim():
    text = "Daily aspirin lowered the rate of heart attacks in the trial."
    model = FakeNLI({text: [0.40, 0.45, 0.15]})
    verifier = nli_passage_verifier(model, RECOMMENDED_NLI_MODEL)
    evidence = [{"evidence_id": "p1:0", "paper_id": "p1", "text": text, "title": "Aspirin trial",
                 "source": "test", "source_class": "peer_reviewed_article"}]
    result = verify_claim("Aspirin reduces heart attacks.", evidence, verifier=verifier)
    assert result["outcome"] in {"Supported", "Partially supported"}


def test_end_to_end_mixed_paper_stays_unresolved():
    sup, con = "Aspirin lowered heart attacks.", "Aspirin did not change heart attack rates."
    model = FakeNLI({sup: [0.9, 0.05, 0.05], con: [0.01, 0.02, 0.97]})
    verifier = nli_passage_verifier(model, RECOMMENDED_NLI_MODEL)
    evidence = [{"evidence_id": f"p1:{i}", "paper_id": "p1", "text": t, "title": "Aspirin",
                 "source": "test", "source_class": "peer_reviewed_article"} for i, t in enumerate((sup, con))]
    result = verify_claim("Aspirin reduces heart attacks.", evidence, verifier=verifier)
    assert result["outcome"] not in {"Supported", "Contradicted"}
