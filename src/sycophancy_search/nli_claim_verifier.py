"""Calibrated passage verifier for open natural-language-inference (NLI) models.

An NLI cross-encoder reads (passage, claim) and gives three probabilities:
entailment, neutral and contradiction. Taking the most likely label as the
verdict leans towards "contradicts" on scientific abstracts: a sentence about a
neighbouring fact often scores as a contradiction, while a sentence that does
back the claim usually says so in different words and gets a modest entailment
probability. On SciFact that made Formidable call only about 3 in 10 supported
claims "supported".

This adapter keeps the model and replaces the argmax with per-model thresholds
tuned on the SciFact *train* claims only, and checked on the held-out SciFact
dev claims (docs/EXPERT_LABELLED_VALIDATION.md):

* supports when entailment >= ``supports_min`` and entailment >= ``support_ratio``
  times contradiction;
* contradicts when contradiction >= ``contradicts_min`` and beats entailment;
* otherwise neutral.

The reported ``confidence`` is a decision confidence, not a probability: a
passage that clears its threshold is mapped onto [``decision_floor``, 1] so
that Formidable's aggregator (``min_confidence``, default 0.65) counts exactly
the passages the calibrated rule accepts. The raw probabilities are returned
alongside, so nothing is hidden. Aggregation rules are unchanged; in
particular, confident support and contradiction inside one paper still stay
unresolved.

No model is downloaded here: callers pass an already loaded model, and this
module never opens a network connection. Load half-precision checkpoints in
float32 when scoring on a CPU (``CrossEncoder(...).model.float()``); half
precision there is many times slower.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Sequence

__all__ = ["NLIThresholds", "CALIBRATED_THRESHOLDS", "RECOMMENDED_NLI_MODEL", "calibrated_relation",
           "nli_passage_verifier"]


@dataclass(frozen=True)
class NLIThresholds:
    supports_min: float
    contradicts_min: float
    support_ratio: float
    source: str


# Tuned on SciFact train claim-abstract pairs (370 support, 194 refute, 355 cited
# without a rationale); a setting was only eligible if it made a call on at most
# 35% of the train pairs whose abstract does not address the claim.
CALIBRATED_THRESHOLDS: dict[str, NLIThresholds] = {
    "MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli": NLIThresholds(
        supports_min=0.20, contradicts_min=0.90, support_ratio=1.5,
        source="SciFact train, 2026-12-17"),
    "cross-encoder/nli-deberta-v3-small": NLIThresholds(
        supports_min=0.20, contradicts_min=0.98, support_ratio=0.75,
        source="SciFact train, 2026-12-17"),
}

# The base model tuned on MNLI, FEVER and ANLI reads scientific sentences far
# better than the small cross-encoder on the same held-out claims.
RECOMMENDED_NLI_MODEL = "MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli"

_RELATIONS = {"entailment": "supports", "contradiction": "contradicts", "neutral": "neutral"}


def calibrated_relation(entailment: float, neutral: float, contradiction: float, thresholds: NLIThresholds,
                        *, decision_floor: float = 0.65) -> tuple[str, float]:
    """Return (relation, decision confidence) for one passage's NLI probabilities."""
    if not 0.0 <= decision_floor < 1.0:
        raise ValueError("decision_floor must be within [0, 1)")
    e, c = float(entailment), float(contradiction)
    if e >= thresholds.supports_min and e >= thresholds.support_ratio * c:
        return "supports", _lift(e, thresholds.supports_min, decision_floor)
    if c >= thresholds.contradicts_min and c > e:
        return "contradicts", _lift(c, thresholds.contradicts_min, decision_floor)
    return "neutral", float(neutral)


def _lift(probability: float, threshold: float, floor: float) -> float:
    span = 1.0 - threshold
    share = 1.0 if span <= 0 else min(1.0, max(0.0, (probability - threshold) / span))
    return round(floor + (1.0 - floor) * share, 4)


def _label_order(model: Any) -> list[str]:
    config = getattr(getattr(model, "model", None), "config", None) or getattr(model, "config", None)
    id2label = {int(k): str(v).lower() for k, v in (getattr(config, "id2label", {}) or {}).items()}
    if sorted(id2label.values()) != ["contradiction", "entailment", "neutral"]:
        raise RuntimeError(f"unexpected NLI labels {id2label}")
    return [id2label[i] for i in sorted(id2label)]


def _softmax(values: Sequence[float]) -> list[float]:
    import math
    top = max(values)
    exps = [math.exp(v - top) for v in values]
    total = sum(exps)
    return [x / total for x in exps]


def nli_passage_verifier(model: Any, model_name: str, *, thresholds: NLIThresholds | None = None,
                         decision_floor: float = 0.65) -> Callable[[str, Any], dict[str, Any]]:
    """Adapt a loaded NLI cross-encoder (``predict`` on (premise, hypothesis) pairs) to the verifier contract.

    ``model_name`` picks the calibrated thresholds; an uncalibrated model needs
    explicit ``thresholds`` so that no setting is silently borrowed.
    """
    chosen = thresholds or CALIBRATED_THRESHOLDS.get(model_name)
    if chosen is None:
        raise ValueError(f"no calibrated thresholds for {model_name!r}; pass thresholds explicitly")
    labels = _label_order(model)

    def verify(claim: str, item: Any) -> dict[str, Any]:
        raw = model.predict([(item.text, claim)], show_progress_bar=False)
        row = [float(x) for x in (raw[0] if hasattr(raw[0], "__len__") else raw)]
        if any(x < 0 or x > 1 for x in row) or abs(sum(row) - 1.0) > 1e-3:
            row = _softmax(row)
        probs = dict(zip(labels, row))
        relation, confidence = calibrated_relation(probs["entailment"], probs["neutral"], probs["contradiction"],
                                                   chosen, decision_floor=decision_floor)
        return {"relation": relation, "evidence_ids": [item.evidence_id], "confidence": confidence,
                "probabilities": {k: round(v, 4) for k, v in probs.items()},
                "rationale": (f"{model_name}: entailment {probs['entailment']:.2f}, "
                              f"contradiction {probs['contradiction']:.2f}; calibrated rule → {relation}")}
    return verify
