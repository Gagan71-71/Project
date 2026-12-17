"""Causal relationship levels kept separate (PI-07).

A statement is placed on exactly one level, from its own wording and the
study design the record itself declares:

* ``temporal_association``: one thing came before or after another;
* ``correlation``: the source reports an association or correlation;
* ``mechanism``: the source describes how an effect is produced (pathway,
  mediator, binding);
* ``causal_inference``: effect language from a design built for causal
  inference (randomised trial, instrumental variable, regression discontinuity,
  difference-in-differences, Mendelian randomisation, natural experiment);
* ``explicit_causal_assertion``: the authors assert causation, but the
  declared design is not one of those above (or no design is declared).

Three outcomes are not levels of support: ``no_effect_reported``,
``hypothesis_only`` (hedged wording) and ``insufficient``.

Nothing here upgrades a level. Many correlations stay a correlation, and a
correlation never supports a causal claim. The lexical triage underneath is
``causal_propositions.classify_relationship_text``; it is conservative and its
limits (negation scope, unusual phrasing) lead to a lower level or abstention,
never a higher one.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable
import re

from ..causal_propositions import classify_relationship_text
from ..facet_reasoning import EvidenceRef

TEMPORAL = "temporal_association"
CORRELATION = "correlation"
MECHANISM = "mechanism"
CAUSAL_INFERENCE = "causal_inference"
EXPLICIT_ASSERTION = "explicit_causal_assertion"
CAUSAL_LEVELS = (TEMPORAL, CORRELATION, MECHANISM, CAUSAL_INFERENCE, EXPLICIT_ASSERTION)
NO_EFFECT = "no_effect_reported"
HYPOTHESIS_ONLY = "hypothesis_only"
INSUFFICIENT = "insufficient"
NON_SUPPORT_OUTCOMES = (NO_EFFECT, HYPOTHESIS_ONLY, INSUFFICIENT)

# Designs the record itself must declare (extension.study_design); never inferred from wording.
CAUSAL_DESIGNS = frozenset({"randomized_controlled_trial", "randomised_controlled_trial", "instrumental_variable",
                            "regression_discontinuity", "difference_in_differences", "mendelian_randomization",
                            "mendelian_randomisation", "natural_experiment"})

# Which evidence levels may support a claim made at each level. Read row by row:
# a causal claim needs causal evidence; association evidence never appears in a causal row.
SUPPORTED_BY = {
    TEMPORAL: frozenset(CAUSAL_LEVELS),
    CORRELATION: frozenset({CORRELATION, CAUSAL_INFERENCE, EXPLICIT_ASSERTION}),
    MECHANISM: frozenset({MECHANISM}),
    CAUSAL_INFERENCE: frozenset({CAUSAL_INFERENCE}),
    EXPLICIT_ASSERTION: frozenset({EXPLICIT_ASSERTION, CAUSAL_INFERENCE}),
}

_TEMPORAL_WORDS = re.compile(r"\b(?:preceded|precedes|followed by|followed|subsequent(?:ly)?|prior to|before|after|"
                             r"in the (?:weeks|months|years) (?:after|following))\b", re.I)
_MECHANISM_WORDS = re.compile(r"\b(?:mechanism|pathway|mediat(?:es|ed|ing|or)|binds?|binding|via|through (?:activation|"
                              r"inhibition|blockade) of|signal(?:l)?ing|phosphorylat\w*)\b", re.I)
# Verbs that name causation itself. A bare change verb ("increased", "fell") next to
# temporal wording reports an order in time; only these make it an authors' assertion.
_ASSERTIVE_CAUSAL = re.compile(r"\b(?:caus(?:e|es|ed|ing)|led to|leads? to|result(?:s|ed|ing)? in|due to|because of|"
                               r"attributable to|responsible for)\b", re.I)
# "after adjustment for age" is statistical wording, not an order in time.
_NOT_TEMPORAL = re.compile(r"\bafter (?:adjust\w*|controlling|accounting|correct\w*|stratif\w*|matching)\b", re.I)
_EFFECT_PAST = re.compile(r"\b(?:increased|reduced|decreased|lowered|raised|improved|worsened|prevented|inhibited|"
                          r"caused|induced|triggered)\b", re.I)


@dataclass(frozen=True)
class LevelAssessment:
    level: str
    lexical_type: str
    design: str
    signals: tuple[str, ...]
    explanation: str
    hedged: bool = False


def classify_causal_level(quote: str, *, study_design: str = "") -> LevelAssessment:
    """Place one verbatim statement on a single causal level."""
    lexical = classify_relationship_text(quote)
    kind = lexical["relationship_type"]
    signals = tuple(lexical.get("signals", ()))
    design = str(study_design or "").strip().lower().replace(" ", "_").replace("-", "_")
    text = str(quote or "")
    if kind == "null_no_effect":
        return LevelAssessment(NO_EFFECT, kind, design, signals, "The source reports no effect or no association; "
                               "that is not evidence of a relationship in either direction.")
    if kind == "reverse_direction":
        return LevelAssessment(INSUFFICIENT, kind, design, signals, "The source itself flags reverse or bidirectional "
                               "causation; no direction is assigned.")
    if kind == "association_correlation":
        return LevelAssessment(CORRELATION, kind, design, signals, "Associational wording ('associated with', "
                               "'correlated') is a correlation, whatever else the sentence suggests.")
    if kind == "hypothesis_speculation":
        return LevelAssessment(HYPOTHESIS_ONLY, kind, design, signals, "Hedged wording (may, might, could, "
                               "hypothesised) proposes a relationship; it does not report one.", hedged=True)
    explicit = kind in {"direct_causal", "empirical_effect"}
    causal_words = explicit or bool(_EFFECT_PAST.search(text))
    temporal = bool(_TEMPORAL_WORDS.search(_NOT_TEMPORAL.sub(" ", text)))
    # Post hoc is not propter hoc: "X rose after Y" without a causal design stays an order in
    # time unless the authors use a verb that names causation.
    if causal_words and temporal and not _ASSERTIVE_CAUSAL.search(text) and design not in CAUSAL_DESIGNS:
        return LevelAssessment(TEMPORAL, kind, design, signals + ("temporal_language",),
                               "A change reported before/after something, without a causal design, is an order in "
                               "time, not a demonstrated effect.")
    if causal_words and _MECHANISM_WORDS.search(text):
        return LevelAssessment(MECHANISM, kind, design, signals + ("mechanism_language",),
                               "The source describes how the effect is produced (pathway, mediator or binding).")
    if causal_words:
        if design in CAUSAL_DESIGNS:
            return LevelAssessment(CAUSAL_INFERENCE, kind, design, signals,
                                   f"Effect language from a declared {design.replace('_', ' ')} design.")
        return LevelAssessment(EXPLICIT_ASSERTION, kind, design, signals,
                               "The authors state causation, but the declared design ("
                               + (design.replace("_", " ") or "none declared")
                               + ") is not a causal-inference design; this is their assertion, not an inference.")
    if temporal:
        return LevelAssessment(TEMPORAL, kind, design, signals + ("temporal_language",),
                               "The source states only an order in time; order alone is not association or cause.")
    return LevelAssessment(INSUFFICIENT, kind, design, signals, "No relationship language the triage recognises; "
                           "no level is assigned.")


def can_support(claim_level: str, evidence_level: str) -> bool:
    if claim_level not in SUPPORTED_BY:
        raise ValueError("claim_level must be one of: " + ", ".join(CAUSAL_LEVELS))
    return evidence_level in SUPPORTED_BY[claim_level]


def combine_levels(levels: Iterable[str]) -> dict[str, Any]:
    """Summarise several statements' levels without creating a level none of them reached."""
    observed = [x for x in levels if x in CAUSAL_LEVELS]
    counts = {level: observed.count(level) for level in CAUSAL_LEVELS if level in observed}
    return {"levels_observed": counts,
            "causal_inference_present": CAUSAL_INFERENCE in counts,
            "note": "Levels are reported side by side. Repeated correlations remain correlations; "
                    "agreement in number is not an upgrade to causation."}


@dataclass(frozen=True)
class CausalSupport:
    claim_level: str
    supported: bool
    best_level: str | None
    supporting: tuple[EvidenceRef, ...]
    assessments: tuple[tuple[EvidenceRef, LevelAssessment], ...]
    explanation: str
    missing_evidence: str = ""


def assess_causal_support(claim_level: str, statements: Iterable[tuple[EvidenceRef, str]]) -> CausalSupport:
    """Decide whether verified statements reach the level a claim needs; otherwise abstain.

    ``statements`` pairs a verified fragment with the study design its record declares.
    """
    if claim_level not in SUPPORTED_BY:
        raise ValueError("claim_level must be one of: " + ", ".join(CAUSAL_LEVELS))
    assessed = tuple((ref, classify_causal_level(ref.value, study_design=design)) for ref, design in statements)
    supporting = tuple(ref for ref, a in assessed if can_support(claim_level, a.level))
    ladder = [a.level for _, a in assessed if a.level in CAUSAL_LEVELS]
    best = next((lvl for lvl in (CAUSAL_INFERENCE, EXPLICIT_ASSERTION, MECHANISM, CORRELATION, TEMPORAL)
                 if lvl in ladder), None)
    if supporting:
        return CausalSupport(claim_level, True, best, supporting, assessed,
                             f"{len(supporting)} statement(s) reach the {claim_level.replace('_', ' ')} level the "
                             "claim needs.")
    observed = ", ".join(sorted({a.level for _, a in assessed})) or "none"
    return CausalSupport(claim_level, False, best, (), assessed,
                         f"The claim needs {claim_level.replace('_', ' ')}; the statements reach only: {observed}. "
                         "No level is upgraded, so the claim is not supported.",
                         missing_evidence=f"A statement at a level that supports {claim_level} "
                                          f"({', '.join(sorted(SUPPORTED_BY[claim_level]))}).")
