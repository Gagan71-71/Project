"""Regression tests for DEFECT-3..7 (docs/INDEPENDENT_REVIEW_2026-12-13.md).

Each defect class is covered in both directions: the null / untied / fabricated /
temporally empty variants must fail closed, and the legitimate near-misses (a
significant mediation, a significant interaction, a properly tied mediator, a
quote present in its source, a real longitudinal design) must still pass.
All text is synthetic.
"""
from __future__ import annotations

import pytest

from sycophancy_search import causal_structure as cs
from sycophancy_search.causal_graph import build_causal_graph

SYNTH = "SYNTHETIC"


def _graph(*edges, paper="synthetic-paper"):
    claims = []
    for i, (a, b, rel, design) in enumerate(edges):
        claims.append({"proposition_id": f"e{i}", "cause": a, "effect": b, "relationship_type": rel,
                       "evidence_id": f"ev-e{i}", "exact_quote": f"[{SYNTH}] {a} -> {b}",
                       "source_sha256": "c" * 64, "gatekeeper_status": "model_adjudicated_not_expert_validated",
                       "gatekeeper_assessment": {"hedging_detected": False, "negation_detected": False,
                                                 "reverse_direction_detected": False},
                       "study_design": design})
    return build_causal_graph(claims, paper_id=paper)


def CHAIN():
    return _graph(("exposure x", "mediator m", "direct_causal", "prospective cohort"),
                  ("mediator m", "outcome y", "direct_causal", "prospective cohort"),
                  ("exposure x", "outcome y", "direct_causal", "prospective cohort"))


def _med(quote, m="mediator m", **kw):
    rec = {"claim_kind": "mediation", "claim_id": "med-1", "exposure": "exposure x", "mediator": m,
           "outcome": "outcome y", "evidence_id": "ev-med", "exact_quote": quote, "source_sha256": "c" * 64,
           "gatekeeper_status": "model_adjudicated_not_expert_validated",
           "gatekeeper_assessment": {"hedging_detected": False, "negation_detected": False,
                                     "reverse_direction_detected": False}}
    rec.update(kw)
    return rec


def _mod(quote, **kw):
    rec = _med(quote, claim_kind="moderation", claim_id="mod-1", **kw)
    rec.pop("mediator")
    rec["moderator"] = "sex"
    return rec


SUPPORTED_MED = "mediation_supported_at_claim_level"
SUPPORTED_MOD = "moderation_supported_at_claim_level"


# =============================================================================
# DEFECT-3: null / non-significant mediation must not be supported
# =============================================================================

@pytest.mark.parametrize("quote", [
    "Mediator m did not significantly mediate the effect of exposure x on outcome y.",
    "Mediator m didn't significantly mediate the effect of exposure x on outcome y.",
    "Mediator m did not statistically significantly mediate the effect of exposure x on outcome y.",
    "The indirect effect of exposure x on outcome y via mediator m was not significant (p = 0.32).",
    "The indirect effect of exposure x on outcome y through mediator m was insignificant.",
    "The indirect effect of exposure x on outcome y via mediator m (p = 0.21) was small.",
    "Mediation of the effect of exposure x on outcome y by mediator m did not reach statistical significance.",
    "The 95% confidence interval for the indirect effect via mediator m included zero.",
    "We ruled out mediation of the effect of exposure x on outcome y by mediator m.",
    "The proportion mediated by mediator m was non-significant.",
    "The effect of exposure x on outcome y was mediated by mediator m; however, the indirect effect "
    "was not statistically significant.",
    "Mediator m mediated the effect of exposure x on outcome y, although this was non-significant.",
    "The indirect effect via mediator m was not statistically different from zero.",
])
def test_defect3_null_or_nonsignificant_mediation_rejected(quote):
    result = cs.validate_mediation_claim(_med(quote), CHAIN())
    assert result["status"] == "rejected"
    assert "mediation_language_negated_or_null" in result["reasons"]


@pytest.mark.parametrize("quote", [
    "The effect of exposure x on outcome y was mediated by mediator m (indirect effect p < 0.001).",
    "The direct effect became non-significant after adding mediator m, indicating full mediation "
    "by mediator m.",
    "Mediator m mediated 40% of the effect; the natural direct effect was non-significant (p = 0.30).",
    "Reverse causation was ruled out, and the effect of exposure x on outcome y was mediated by mediator m.",
    "The indirect effect via mediator m was significant (p = 0.003), whereas the direct effect was "
    "not significant.",
    "Mediator m significantly mediated the effect of exposure x on outcome y.",
    "The effect was partly mediated by mediator m (proportion mediated 35%, p = 0.01).",
    "Mediation by mediator m was statistically significant (95% CI 0.02 to 0.10).",
    "The total effect was non-significant, but the indirect effect through mediator m was significant.",
    "The effect of exposure x on outcome y was not fully mediated by mediator m; the indirect effect "
    "via mediator m was significant (p = 0.02).",
    "Mediator m acted as a significant mediator of the effect of exposure x on outcome y (p = 0.004).",
])
def test_defect3_significant_mediation_still_supported(quote):
    result = cs.validate_mediation_claim(_med(quote), CHAIN())
    assert result["status"] == SUPPORTED_MED, result["reasons"]


# =============================================================================
# DEFECT-4: non-significant interaction must not be supported moderation
# =============================================================================

@pytest.mark.parametrize("quote", [
    "The effect of exposure x on outcome y was modified by sex (p for interaction = 0.40, not significant).",
    "Sex moderated the effect of exposure x on outcome y, but the interaction was non-significant (p = 0.4).",
    "The effect of exposure x on outcome y was modified by sex (p for interaction = 0.27).",
    "The effect of exposure x on outcome y was modified by sex (P-value for interaction = 0.12).",
    "The interaction between exposure x and sex was not statistically significant.",
    "Sex did not significantly modify the effect of exposure x on outcome y.",
    "Sex didn't significantly moderate the effect of exposure x on outcome y.",
    "Effect modification of exposure x on outcome y by sex was ruled out.",
    "The effect of exposure x on outcome y differed by sex, but this was not significant.",
    "The effect of exposure x on outcome y varied by sex; the interaction did not reach statistical significance.",
    "The effect of exposure x on outcome y was modified by sex, though the p for heterogeneity = 0.35.",
])
def test_defect4_nonsignificant_interaction_rejected(quote):
    result = cs.validate_moderation_claim(_mod(quote), CHAIN())
    assert result["status"] == "rejected"
    assert "moderation_language_negated_or_null" in result["reasons"]


@pytest.mark.parametrize("quote", [
    "The effect of exposure x on outcome y was modified by sex (p for interaction = 0.01).",
    "The effect of exposure x on outcome y was modified by sex (p for interaction < 0.001).",
    "Sex modified the effect of exposure x on outcome y (p for interaction < 0.001), although the main "
    "effect of sex was non-significant.",
    "The effect of exposure x on outcome y was modified by sex, with an association only in women and "
    "non-significant among men.",
    "Sex significantly moderated the effect of exposure x on outcome y.",
    "The effect of exposure x on outcome y differed by sex (p for interaction = 0.003).",
    "Sex moderated the effect of exposure x on outcome y; the overall association was non-significant.",
    "Confounding was ruled out, and the effect of exposure x on outcome y was modified by sex.",
    "The effect of exposure x on outcome y was modified by sex (interaction p = 0.02).",
    "The effect of exposure x on outcome y was modified by sex; it was non-significant in men "
    "(p = 0.40) and strong in women.",
])
def test_defect4_significant_interaction_still_supported(quote):
    result = cs.validate_moderation_claim(_mod(quote), CHAIN())
    assert result["status"] == SUPPORTED_MOD, result["reasons"]


# =============================================================================
# DEFECT-5: mediation statement must be about the record's mediator
# =============================================================================

@pytest.mark.parametrize("quote", [
    "Exposure x increased mediator m. The effect of exposure x on outcome y was mediated by sleep quality.",
    "Mediator m was measured. The effect of exposure x on outcome y was mediated by income, not by mediator m.",
    "The effect of exposure x on outcome y was mediated by income rather than by mediator m.",
    "The effect of exposure x on outcome y was mediated by income instead of mediator m.",
    "Mediator m was recorded at baseline; the effect of exposure x on outcome y was mediated by diet.",
    "The indirect effect of exposure x on outcome y ran through diet. Mediator m was a covariate.",
    "Adjusting for mediator m, the effect of exposure x on outcome y was mediated by stress.",
    "The effect of exposure x on outcome y was mediated by inflammation independent of mediator m.",
    "Mediator m increased. Mediation analysis showed the effect was mediated through blood pressure.",
    "The effect of exposure x on outcome y was mediated by diet, not mediator m.",
    "Income mediated the effect of exposure x on outcome y, and mediator m was unrelated.",
])
def test_defect5_mediation_not_tied_to_mediator_rejected(quote):
    result = cs.validate_mediation_claim(_med(quote), CHAIN())
    assert result["status"] == "rejected"
    assert "mediation_statement_not_tied_to_mediator" in result["reasons"]


@pytest.mark.parametrize("quote", [
    "The effect of exposure x on outcome y was mediated by mediator m.",
    "The effect of exposure x on outcome y was partly mediated by mediator m.",
    "The effect of exposure x on outcome y was mediated through mediator m.",
    "The indirect effect of exposure x on outcome y via mediator m was significant.",
    "Mediator m mediated the effect of exposure x on outcome y.",
    "Mediator m acted as a partial mediator of the effect of exposure x on outcome y.",
    "Mediation analysis confirmed the mediating role of mediator m.",
    "Mediation by mediator m explained 30% of the effect of exposure x on outcome y.",
    "The proportion mediated by mediator m was 30%.",
    "Mediator m was a significant mediator of the effect of exposure x on outcome y.",
    "The effect of exposure x on outcome y was largely mediated by the change in mediator m.",
])
def test_defect5_tied_mediator_still_supported(quote):
    result = cs.validate_mediation_claim(_med(quote), CHAIN())
    assert result["status"] == SUPPORTED_MED, result["reasons"]


def test_defect5_short_mediator_label_must_be_the_mediation_object():
    g = _graph(("exposure x", "m", "direct_causal", "prospective cohort"),
               ("m", "outcome y", "direct_causal", "prospective cohort"))
    untied = cs.validate_mediation_claim(
        _med("Variable m was measured. The effect was mediated by diet.", m="m"), g)
    tied = cs.validate_mediation_claim(_med("The effect was mediated by m.", m="m"), g)
    assert untied["status"] == "rejected"
    assert "mediation_statement_not_tied_to_mediator" in untied["reasons"]
    assert tied["status"] == SUPPORTED_MED


def test_defect5_unnamed_mediator_keeps_existing_reason_code():
    result = cs.validate_mediation_claim(_med("The effect was mediated by diet."), CHAIN())
    assert "mediation_quote_does_not_name_mediator" in result["reasons"]
    assert "mediation_statement_not_tied_to_mediator" not in result["reasons"]


# =============================================================================
# DEFECT-6: structural quotes verified against supplied sources
# =============================================================================

MED_QUOTE = "The effect of exposure x on outcome y was mediated by mediator m."
MOD_QUOTE = "The effect of exposure x on outcome y was modified by sex."


def _report(rec, sources):
    return cs.analyze_causal_structure(CHAIN(), structural_claims=[rec], source_texts=sources)


@pytest.mark.parametrize("source", [
    "This synthetic source never discusses mediation.",
    "",
    MED_QUOTE.lower(),                                   # case differs: not an exact quote
    MED_QUOTE.replace("mediator m", "mediator n"),     # near-miss paraphrase
    MED_QUOTE[:-1],                                      # truncated source
    "The effect of exposure x on outcome y was mediated  by mediator m.",  # whitespace differs
])
def test_defect6_mediation_quote_absent_from_source_rejected(source):
    row = _report(_med(MED_QUOTE, evidence_id="ev-src"), {"ev-src": source})["mediation_claims"][0]
    assert row["status"] == "rejected"
    assert "structural_quote_not_found_in_source" in row["reasons"]


@pytest.mark.parametrize("source", ["Nothing about effect modification here.", MOD_QUOTE.upper()])
def test_defect6_moderation_quote_absent_from_source_rejected(source):
    row = _report(_mod(MOD_QUOTE, evidence_id="ev-src"), {"ev-src": source})["moderation_claims"][0]
    assert row["status"] == "rejected"
    assert "structural_quote_not_found_in_source" in row["reasons"]


def test_defect6_non_string_source_rejected():
    row = _report(_med(MED_QUOTE, evidence_id="ev-src"), {"ev-src": None})["mediation_claims"][0]
    assert "structural_quote_not_found_in_source" in row["reasons"]


def test_defect6_sources_supplied_without_record_id_is_unverified_not_supported():
    row = _report(_med(MED_QUOTE, evidence_id="ev-src"), {"other": MED_QUOTE})["mediation_claims"][0]
    assert row["status"] == "mediation_claim_incomplete"
    assert row["reasons"] == ["structural_quote_unverified"]


@pytest.mark.parametrize("source", [MED_QUOTE, f"[{SYNTH}] Methods. {MED_QUOTE} Discussion follows."])
def test_defect6_mediation_quote_present_in_source_supported(source):
    row = _report(_med(MED_QUOTE, evidence_id="ev-src"), {"ev-src": source})["mediation_claims"][0]
    assert row["status"] == SUPPORTED_MED, row["reasons"]


def test_defect6_moderation_quote_present_in_source_supported():
    row = _report(_mod(MOD_QUOTE, evidence_id="ev-src"),
                  {"ev-src": f"Results. {MOD_QUOTE}"})["moderation_claims"][0]
    assert row["status"] == SUPPORTED_MOD, row["reasons"]


def test_defect6_no_sources_keeps_caller_verified_contract():
    row = cs.analyze_causal_structure(CHAIN(), structural_claims=[_med(MED_QUOTE)])["mediation_claims"][0]
    assert row["status"] == SUPPORTED_MED


def test_defect6_direct_validator_honours_source_texts():
    rec = _med(MED_QUOTE, evidence_id="ev-src")
    bad = cs.validate_mediation_claim(rec, CHAIN(), source_texts={"ev-src": "unrelated text"})
    good = cs.validate_mediation_claim(rec, CHAIN(), source_texts={"ev-src": MED_QUOTE})
    assert bad["status"] == "rejected" and good["status"] == SUPPORTED_MED


# =============================================================================
# DEFECT-7: design labels without temporal information grant no direction
# =============================================================================

@pytest.mark.parametrize("design", [
    "single survey, no follow-up",
    "non-randomised survey",
    "observational (not randomized)",
    "survey without follow-up",
    "not a longitudinal study",
    "non-randomized observational study",
    "not randomized observational study",
    "single-wave questionnaire",
    "one-off survey, lacking follow-up",
    "nonrandomised study",
    "questionnaire study, no prospective follow up",
    "cross-sectional survey, no follow-up",
])
def test_defect7_design_without_temporal_information_has_no_temporal_support(design):
    assert cs.classify_temporal_design(design)["supports_temporal_order"] is False


@pytest.mark.parametrize("design,expected", [
    ("prospective cohort", "longitudinal_precedence"),
    ("cohort study with no loss to follow-up", "longitudinal_precedence"),
    ("cohort, without loss to follow-up", "longitudinal_precedence"),
    ("prospective cohort with 10-year follow-up", "longitudinal_precedence"),
    ("non-randomised controlled trial", "longitudinal_precedence"),
    ("nonrandomised intervention study", "longitudinal_precedence"),
    ("patients were not randomized to treatment", "longitudinal_precedence"),
    ("participants were not randomized", "longitudinal_precedence"),
    ("case-control study, no follow-up", "retrospective_precedence"),
    ("randomised controlled trial", "experimental_precedence"),
    ("longitudinal panel survey", "longitudinal_precedence"),
])
def test_defect7_real_temporal_designs_still_supported(design, expected):
    result = cs.classify_temporal_design(design)
    assert result["temporal_class"] == expected
    assert result["supports_temporal_order"] is True


@pytest.mark.parametrize("design", ["single survey, no follow-up", "observational (not randomized)"])
def test_defect7_direction_from_such_designs_is_unsupported(design):
    g = _graph(("a", "b", "direct_causal", design))
    assert cs.assess_directional_claim(g, "a", "b")["status"] == "direction_claimed_without_temporal_support"
