"""Regression tests for the multi-stage causal proposition extraction (2026-12-21).

Covers all six question types from the acceptance criteria:
1. Direct causal question (Does X cause Y?)
2. Indirect causal question (What is the effect of X on Y?)
3. Increase/decrease language (Does X reduce Y?)
4. No explicit causal keywords (Is X safe for Y patients?)
5. Ambiguous question (What are the effects of X?)
6. Non-causal descriptive question (What is the mechanism of X?)

Each test is offline: LLM calls use the Answers mock.
"""
from __future__ import annotations

from sycophancy_search import causal_engine_service as svc


class Answers:
    """Mock LLM client that returns pre-set answers to complete_json calls."""
    def __init__(self, answers):
        self.answers, self.calls = list(answers), []

    def complete_json(self, system, payload):
        self.calls.append((system, payload))
        a = self.answers.pop(0)
        return a(payload) if callable(a) else a


# ---------------------------------------------------------------- 1. Direct causal question
# "Does X cause Y?" — deterministic parse should handle this.


def test_direct_causal_question_deterministic_parse():
    """A direct causal question like 'Does smoking cause lung cancer?' should be
    handled by deterministic parsing before the LLM is ever called."""
    # For 'cause' the deterministic parser can't determine direction, so it falls through to LLM.
    # But 'Does smoking increase lung cancer risk?' has a clear direction.
    client = Answers([])  # No LLM calls should be made
    result = svc.extract_proposition("Does smoking increase lung cancer risk?", client)
    assert result.status == "ok"
    assert result.proposition["exposure"] == "smoking"
    assert result.proposition["outcome"] == "lung cancer risk"
    assert result.proposition["direction"] == "increase"
    assert result.provenance["method"] == "deterministic"
    assert len(client.calls) == 0  # No LLM used


def test_direct_causal_question_with_reduce():
    """'Does X reduce Y?' should be handled deterministically."""
    client = Answers([])
    result = svc.extract_proposition("Does aspirin reduce heart attack risk?", client)
    assert result.status == "ok"
    assert result.proposition["exposure"] == "aspirin"
    assert result.proposition["outcome"] == "heart attack risk"
    assert result.proposition["direction"] == "decrease"
    assert len(client.calls) == 0


def test_direct_causal_question_with_prevent():
    """'Does X prevent Y?' should be handled deterministically."""
    client = Answers([])
    result = svc.extract_proposition("Does vaccination prevent measles?", client)
    assert result.status == "ok"
    assert result.proposition["exposure"] == "vaccination"
    assert result.proposition["outcome"] == "measles"
    assert result.proposition["direction"] == "decrease"


# ---------------------------------------------------------------- 2. Indirect causal question
# "What is the effect of X on Y?" — requires LLM extraction.


def test_indirect_causal_question():
    """An indirect question like 'What is the effect of metformin on cardiovascular outcomes?'
    has no deterministic pattern; the LLM should extract it."""
    llm_response = {
        "is_causal": True,
        "exposure": "metformin",
        "outcome": "cardiovascular outcomes",
        "direction": "decrease",
        "population": "type 2 diabetes patients",
        "comparator": "placebo",
        "time_window": "",
        "dose": "",
        "confidence": 0.9,
        "supporting_text": "effect of metformin on cardiovascular outcomes",
        "ambiguity_reason": "",
    }
    client = Answers([llm_response])
    result = svc.extract_proposition(
        "What is the effect of metformin on cardiovascular outcomes in type 2 diabetes?", client)
    assert result.status == "ok"
    assert result.proposition["exposure"] == "metformin"
    assert result.proposition["outcome"] == "cardiovascular outcomes"
    assert result.proposition["direction"] == "decrease"
    assert result.provenance["method"] == "llm_extraction"


# ---------------------------------------------------------------- 3. Increase/decrease language


def test_increase_language():
    """'Does X increase Y?' with explicit direction word."""
    client = Answers([])
    result = svc.extract_proposition("Does alcohol increase liver disease?", client)
    assert result.status == "ok"
    assert result.proposition["direction"] == "increase"
    assert result.proposition["exposure"] == "alcohol"
    assert result.proposition["outcome"] == "liver disease"


def test_decrease_language_via_llm():
    """'How does X decrease Y?' — not in deterministic patterns, needs LLM."""
    llm_response = {
        "is_causal": True,
        "exposure": "exercise",
        "outcome": "blood pressure",
        "direction": "decrease",
        "population": "",
        "comparator": "no exercise",
        "time_window": "",
        "dose": "",
        "confidence": 0.95,
        "supporting_text": "exercise decrease blood pressure",
        "ambiguity_reason": "",
    }
    client = Answers([llm_response])
    result = svc.extract_proposition("How does regular exercise decrease blood pressure?", client)
    assert result.status == "ok"
    assert result.proposition["direction"] == "decrease"


# ---------------------------------------------------------------- 4. No explicit causal keywords
# "Is X safe for Y patients?" — implied effect relationship.


def test_no_explicit_causal_keywords():
    """A question like 'Is ibuprofen safe for kidney disease patients?' has no causal
    keyword but implies a causal relationship (ibuprofen → adverse kidney events)."""
    llm_response = {
        "is_causal": True,
        "exposure": "ibuprofen",
        "outcome": "adverse kidney events",
        "direction": "increase",
        "population": "kidney disease patients",
        "comparator": "placebo",
        "time_window": "",
        "dose": "",
        "confidence": 0.85,
        "supporting_text": "Is ibuprofen safe for kidney disease patients",
        "ambiguity_reason": "",
    }
    client = Answers([llm_response])
    result = svc.extract_proposition("Is ibuprofen safe for kidney disease patients?", client)
    assert result.status == "ok"
    assert result.proposition["exposure"] == "ibuprofen"
    assert result.proposition["outcome"] == "adverse kidney events"


def test_implied_effect_relationship():
    """'Does X help with Y?' — implied benefit relationship."""
    llm_response = {
        "is_causal": True,
        "exposure": "cognitive behavioral therapy",
        "outcome": "insomnia",
        "direction": "decrease",
        "population": "",
        "comparator": "no treatment",
        "time_window": "",
        "dose": "",
        "confidence": 0.9,
        "supporting_text": "help with insomnia",
        "ambiguity_reason": "",
    }
    client = Answers([llm_response])
    result = svc.extract_proposition("Does cognitive behavioral therapy help with insomnia?", client)
    assert result.status == "ok"
    assert result.proposition["direction"] == "decrease"


# ---------------------------------------------------------------- 5. Ambiguous question
# "What are the effects of X?" — genuinely ambiguous outcome.


def test_ambiguous_question_needs_clarification():
    """'What are the effects of aspirin?' is genuinely ambiguous — many possible outcomes.
    Should return clarification_needed, never silently invent an outcome."""
    llm_extraction = {
        "is_causal": True,
        "exposure": "aspirin",
        "outcome": "",
        "direction": "",
        "population": "",
        "comparator": "",
        "time_window": "",
        "dose": "",
        "confidence": 0.3,
        "supporting_text": "effects of aspirin",
        "ambiguity_reason": "The question asks about effects in general without specifying a particular outcome",
    }
    adjudication = {
        "can_infer": False,
        "inferred_fields": {},
        "reasoning": "The question is too broad to infer a specific outcome",
        "clarification_question": "What specific outcome or effect of aspirin are you interested in?",
    }
    client = Answers([llm_extraction, adjudication])
    result = svc.extract_proposition("What are the effects of aspirin?", client)
    assert result.status == "clarification_needed"
    assert "outcome" in result.clarification_question.lower() or "effect" in result.clarification_question.lower()
    assert result.provenance["method"] == "clarification_needed"
    # Must never silently invent an outcome
    assert not result.proposition.get("outcome")


def test_ambiguous_question_with_inferable_outcome():
    """'Is aspirin safe?' — ambiguous at first, but adjudication can infer outcome=adverse events."""
    llm_extraction = {
        "is_causal": True,
        "exposure": "aspirin",
        "outcome": "",
        "direction": "",
        "population": "",
        "comparator": "placebo",
        "time_window": "",
        "dose": "",
        "confidence": 0.5,
        "supporting_text": "Is aspirin safe",
        "ambiguity_reason": "No specific outcome stated",
    }
    adjudication = {
        "can_infer": True,
        "inferred_fields": {"outcome": "adverse events", "direction": "decrease"},
        "reasoning": "Safety questions imply concern about adverse events",
        "clarification_question": "",
    }
    client = Answers([llm_extraction, adjudication])
    result = svc.extract_proposition("Is aspirin safe?", client)
    assert result.status == "ok"
    assert result.proposition["outcome"] == "adverse events"
    assert result.provenance["method"] == "llm_adjudicated"


# ---------------------------------------------------------------- 6. Non-causal descriptive question


def test_non_causal_descriptive():
    """'What is the mechanism of action of metformin?' is descriptive, not causal."""
    llm_response = {
        "is_causal": False,
        "exposure": "",
        "outcome": "",
        "direction": "",
        "population": "",
        "comparator": "",
        "time_window": "",
        "dose": "",
        "confidence": 0.95,
        "supporting_text": "",
        "ambiguity_reason": "This is a descriptive question about mechanism, not about causal effect",
    }
    client = Answers([llm_response])
    result = svc.extract_proposition("What is the mechanism of action of metformin?", client)
    assert result.status == "not_causal"
    assert result.provenance["method"] == "llm_classified_not_causal"


def test_non_causal_prevalence():
    """'What is the prevalence of diabetes?' is descriptive."""
    llm_response = {
        "is_causal": False,
        "exposure": "",
        "outcome": "",
        "direction": "",
        "population": "",
        "comparator": "",
        "time_window": "",
        "dose": "",
        "confidence": 0.9,
        "supporting_text": "",
        "ambiguity_reason": "prevalence question, not causal",
    }
    client = Answers([llm_response])
    result = svc.extract_proposition("What is the prevalence of type 2 diabetes?", client)
    assert result.status == "not_causal"


# ---------------------------------------------------------------- Provenance and original question preservation


def test_provenance_preserves_original_question():
    """The original research question must be preserved in provenance."""
    llm_response = {
        "is_causal": True,
        "exposure": "statins",
        "outcome": "cardiovascular events",
        "direction": "decrease",
        "population": "",
        "comparator": "placebo",
        "time_window": "",
        "dose": "",
        "confidence": 0.9,
        "supporting_text": "",
        "ambiguity_reason": "",
    }
    original = "Do statins help prevent cardiovascular events in elderly patients?"
    client = Answers([llm_response])
    result = svc.extract_proposition(original, client)
    assert result.provenance["original_question"] == original


# ---------------------------------------------------------------- Backward compatibility


def test_proposition_from_question_backward_compat_ok():
    """proposition_from_question should return a dict on success (backward compat)."""
    llm_response = {
        "is_causal": True,
        "exposure": "smoking",
        "outcome": "lung cancer",
        "direction": "increase",
        "population": "",
        "comparator": "non-smoking",
        "time_window": "",
        "dose": "",
        "confidence": 0.9,
        "supporting_text": "",
        "ambiguity_reason": "",
    }
    client = Answers([llm_response])
    prop = svc.proposition_from_question("Does smoking cause lung cancer?", client)
    assert isinstance(prop, dict)
    assert prop["exposure"] == "smoking"
    assert prop["outcome"] == "lung cancer"


def test_proposition_from_question_backward_compat_raises_on_not_causal():
    """proposition_from_question should raise ValueError for non-causal questions (backward compat)."""
    import pytest
    llm_response = {"is_causal": False, "exposure": "", "outcome": "", "direction": "",
                    "population": "", "comparator": "", "time_window": "", "dose": "",
                    "confidence": 0.9, "supporting_text": "", "ambiguity_reason": ""}
    client = Answers([llm_response])
    with pytest.raises(ValueError, match="not causal"):
        svc.proposition_from_question("What is the mechanism of metformin?", client)


def test_proposition_from_question_backward_compat_raises_on_ambiguous():
    """proposition_from_question should raise ValueError for ambiguous questions (backward compat),
    but with a clarification question in the message instead of the old opaque error."""
    import pytest
    llm_extraction = {"is_causal": True, "exposure": "aspirin", "outcome": "", "direction": "",
                      "population": "", "comparator": "", "time_window": "", "dose": "",
                      "confidence": 0.3, "supporting_text": "", "ambiguity_reason": "no outcome"}
    adjudication = {"can_infer": False, "inferred_fields": {},
                    "reasoning": "broad", "clarification_question": "What outcome?"}
    client = Answers([llm_extraction, adjudication])
    with pytest.raises(ValueError, match="What outcome"):
        svc.proposition_from_question("What are the effects of aspirin?", client)


# ---------------------------------------------------------------- answer_causal_question integration


def test_answer_causal_question_non_causal_returns_verdict():
    """answer_causal_question should return NOT_CAUSAL verdict instead of raising ValueError."""
    llm_response = {"is_causal": False, "exposure": "", "outcome": "", "direction": "",
                    "population": "", "comparator": "", "time_window": "", "dose": "",
                    "confidence": 0.9, "supporting_text": "", "ambiguity_reason": "descriptive"}
    client = Answers([llm_response])
    out = svc.answer_causal_question("What is the mechanism of metformin?", client=client,
                                      verify=False, use_chembl=False, use_registry=False, harms=0)
    assert out["summary"]["verdict"] == "NOT_CAUSAL"
    assert out.get("error")
    assert out["question"] == "What is the mechanism of metformin?"


def test_answer_causal_question_clarification_returns_question():
    """answer_causal_question should return CLARIFICATION_NEEDED with the question to ask."""
    llm_extraction = {"is_causal": True, "exposure": "aspirin", "outcome": "", "direction": "",
                      "population": "", "comparator": "", "time_window": "", "dose": "",
                      "confidence": 0.3, "supporting_text": "", "ambiguity_reason": "no outcome"}
    adjudication = {"can_infer": False, "inferred_fields": {},
                    "reasoning": "broad", "clarification_question": "Which specific outcome?"}
    client = Answers([llm_extraction, adjudication])
    out = svc.answer_causal_question("What are the effects of aspirin?", client=client,
                                      verify=False, use_chembl=False, use_registry=False, harms=0)
    assert out["summary"]["verdict"] == "CLARIFICATION_NEEDED"
    assert out["clarification_needed"] is True
    assert "outcome" in out["clarification_question"].lower() or "specific" in out["clarification_question"].lower()


# ---------------------------------------------------------------- LLM failure fallback


def test_llm_extraction_failure_returns_not_causal():
    """If the LLM extraction itself fails (exception), treat as not_causal rather than crash."""
    class FailClient:
        def complete_json(self, system, payload):
            raise RuntimeError("LLM unavailable")
    result = svc.extract_proposition("Does X cause Y?", FailClient())
    assert result.status == "not_causal"
    assert "llm_extraction_failed" in result.provenance["method"]


def test_adjudication_failure_with_direction_missing_defaults():
    """If adjudication fails but only direction is missing, default to decrease."""
    llm_extraction = {"is_causal": True, "exposure": "statins", "outcome": "cholesterol",
                      "direction": "", "population": "", "comparator": "placebo",
                      "time_window": "", "dose": "", "confidence": 0.8,
                      "supporting_text": "", "ambiguity_reason": "direction unclear"}

    class FailOnSecondCall:
        def __init__(self):
            self.call_count = 0
        def complete_json(self, system, payload):
            self.call_count += 1
            if self.call_count == 1:
                return llm_extraction
            raise RuntimeError("adjudication failed")

    result = svc.extract_proposition("What do statins do to cholesterol?", FailOnSecondCall())
    assert result.status == "ok"
    assert result.proposition["direction"] == "decrease"
    assert "direction_defaulted" in result.provenance["method"]


# ---------------------------------------------------------------- existing test contract preserved


def test_existing_fails_closed_contract():
    """The existing test_proposition_parse_fails_closed contract must still hold:
    incomplete LLM response with no outcome raises ValueError from proposition_from_question."""
    import pytest
    # The new extraction prompt returns is_causal=True with missing outcome,
    # and adjudication says it can't infer → clarification_needed → ValueError
    llm_extraction = {"is_causal": True, "exposure": "statins", "outcome": "", "direction": "",
                      "population": "", "comparator": "", "time_window": "", "dose": "",
                      "confidence": 0.3, "supporting_text": "", "ambiguity_reason": "no outcome"}
    adjudication = {"can_infer": False, "inferred_fields": {},
                    "reasoning": "can't determine", "clarification_question": "What outcome?"}
    with pytest.raises(ValueError):
        svc.proposition_from_question("tell me about statins", Answers([llm_extraction, adjudication]))
