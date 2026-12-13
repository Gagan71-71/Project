"""Synthetic validation for claim-level causal structure extensions.

ALL FIXTURES IN THIS MODULE ARE SYNTHETIC ENGINEERING DATA. Entity names, quotes,
designs and hashes are invented to exercise software behaviour; they are not real
scientific evidence and must not be cited or counted as validation of any claim.
"""
from __future__ import annotations

import itertools
import json
import random

import pytest

from sycophancy_search.causal_graph import build_causal_graph, merge_causal_graphs
from sycophancy_search.causal_structure import (
    CyclicCausalGraphError, analyze_causal_structure, assess_directional_claim,
    assess_edge_temporal_support, causal_topological_order, classify_mediation_text,
    classify_moderation_text, classify_temporal_design, condense_causal_graph,
    detect_direction_conflicts, detect_feedback_structures, validate_mediation_claim,
    validate_moderation_claim,
)

SYNTHETIC = "synthetic-engineering-fixture"
HASH = "c" * 64
REVIEWED = {"hedging_detected": False, "negation_detected": False, "reverse_direction_detected": False}


def claim(pid, cause, effect, rel="direct_causal", design="prospective cohort", **kw):
    base = {
        "proposition_id": pid, "cause": cause, "effect": effect, "relationship_type": rel,
        "evidence_tier": "tier_2_strong_empirical", "evidence_id": f"ev-{pid}",
        "exact_quote": f"[{SYNTHETIC}] {cause} -> {effect} ({pid})", "source_sha256": HASH,
        "gatekeeper_status": "model_adjudicated_not_expert_validated",
        "gatekeeper_assessment": dict(REVIEWED), "study_design": design,
    }
    base.update(kw)
    return base


def graph(*claims, paper_id="synthetic-paper"):
    return build_causal_graph(list(claims), paper_id=paper_id)


def mediation(cid="med-1", x="exposure x", m="mediator m", y="outcome y",
              quote="The effect of exposure x on outcome y was mediated by mediator m.", **kw):
    base = {"claim_kind": "mediation", "claim_id": cid, "exposure": x, "mediator": m, "outcome": y,
            "evidence_id": f"ev-{cid}", "exact_quote": quote, "source_sha256": HASH,
            "gatekeeper_status": "model_adjudicated_not_expert_validated",
            "gatekeeper_assessment": dict(REVIEWED)}
    base.update(kw)
    return base


def moderation(cid="mod-1", x="exposure x", z="sex", y="outcome y",
               quote="The effect of exposure x on outcome y was modified by sex.", **kw):
    base = {"claim_kind": "moderation", "claim_id": cid, "exposure": x, "moderator": z, "outcome": y,
            "evidence_id": f"ev-{cid}", "exact_quote": quote, "source_sha256": HASH,
            "gatekeeper_status": "model_adjudicated_not_expert_validated",
            "gatekeeper_assessment": dict(REVIEWED)}
    base.update(kw)
    return base


def chain_graph(design_xm="prospective cohort", design_my="prospective cohort",
                rel_xm="direct_causal", rel_my="direct_causal"):
    return graph(claim("xm", "exposure x", "mediator m", rel_xm, design_xm),
                 claim("my", "mediator m", "outcome y", rel_my, design_my))


def cycle_graph(n, design="prospective cohort"):
    names = [f"node {i}" for i in range(n)]
    return graph(*[claim(f"c{i}", names[i], names[(i + 1) % n], design=design) for i in range(n)])


# ---------------------------------------------------------------------------
# 1. Unit: design -> temporal class
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("design,expected", [
    ("Randomized controlled trial", "experimental_precedence"),
    ("RCT", "experimental_precedence"),
    ("cluster-randomised trial", "experimental_precedence"),
    ("crossover trial", "experimental_precedence"),
    ("Prospective cohort", "longitudinal_precedence"),
    ("retrospective cohort", "longitudinal_precedence"),
    ("longitudinal panel study", "longitudinal_precedence"),
    ("interrupted time series", "longitudinal_precedence"),
    ("non-randomized controlled trial", "longitudinal_precedence"),
    ("case-control", "retrospective_precedence"),
    ("nested case-control within a cohort", "retrospective_precedence"),
    ("Mendelian randomization", "genetic_instrument_precedence"),
    ("cross-sectional", "simultaneous_measurement"),
    ("Cross sectional survey", "simultaneous_measurement"),
    ("prevalence study", "simultaneous_measurement"),
    ("ecological", "simultaneous_measurement"),
    ("cross-sectional analysis of baseline cohort data", "conflicting_design_metadata"),
    ("systematic review of randomized trials", "not_primary_design"),
    ("case series", "not_primary_design"),
    ("", "unknown"), (None, "unknown"), ("unknown", "unknown"), ("Not reported", "unknown"),
    ("national survey", "unknown"),
])
def test_unit_design_temporal_class(design, expected):
    result = classify_temporal_design(design)
    assert result["temporal_class"] == expected
    assert result["supports_temporal_order"] is (expected in {
        "experimental_precedence", "longitudinal_precedence",
        "retrospective_precedence", "genetic_instrument_precedence"})


# ---------------------------------------------------------------------------
# 2. Unit: edge temporal support
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("rel,design,status,supported", [
    ("direct_causal", "RCT", "temporal_order_supported_by_design", True),
    ("empirical_effect", "prospective cohort", "temporal_order_supported_by_design", True),
    ("direct_causal", "cross-sectional", "cross_sectional_cannot_establish_temporal_order", False),
    ("empirical_effect", "ecological", "cross_sectional_cannot_establish_temporal_order", False),
    ("direct_causal", "unknown", "temporal_order_unverified_missing_design", False),
    ("direct_causal", "meta-analysis", "temporal_order_unverified_non_primary_design", False),
    ("direct_causal", "cross-sectional analysis of a cohort",
     "temporal_order_unverified_conflicting_design", False),
    ("association_correlation", "cross-sectional", "non_directional_claim", False),
    ("association_correlation", "RCT", "non_directional_claim", False),
    ("reverse_direction", "prospective cohort", "non_directional_claim", False),
])
def test_unit_edge_temporal_support(rel, design, status, supported):
    edge = graph(claim("a", "x", "y", rel, design))["edges"][0]
    result = assess_edge_temporal_support(edge)
    assert result["status"] == status
    assert result["directional_support"] is supported


def test_unit_missing_design_field_is_recorded_unknown_not_inferred():
    c = claim("a", "x", "y")
    del c["study_design"]
    edge = graph(c)["edges"][0]
    assert edge["study_design"] == "unknown"
    assert assess_edge_temporal_support(edge)["directional_support"] is False


def test_unit_paper_level_design_is_used_when_claim_has_none():
    c = claim("a", "x", "y")
    del c["study_design"]
    g = build_causal_graph([c], paper_id="p", study_design="Randomized controlled trial")
    assert assess_edge_temporal_support(g["edges"][0])["directional_support"] is True


@pytest.mark.parametrize("quote,in_source,supported", [
    ("Exposure x was recorded at birth, years before outcome y.", True, True),
    ("Exposure x is a germline variant fixed before outcome y.", True, True),
    ("Exposure x may have preceded outcome y.", True, False),          # hedged
    ("Exposure x was measured alongside outcome y.", True, False),      # no precedence
    ("Exposure x was recorded at birth, years before outcome y.", False, False),  # unverified quote
])
def test_unit_cross_sectional_with_explicit_precedence_evidence(quote, in_source, supported):
    c = claim("a", "exposure x", "outcome y", design="cross-sectional",
              temporal_evidence={"exact_quote": quote, "evidence_id": "src-1"})
    edge = graph(c)["edges"][0]
    sources = {"src-1": f"[{SYNTHETIC}] Methods. {quote} Results." if in_source else "unrelated"}
    result = assess_edge_temporal_support(edge, source_texts=sources)
    assert result["directional_support"] is supported


# ---------------------------------------------------------------------------
# 3. Unit: linguistic guardrails for mediation / moderation
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    ("Mediator m mediated 40% of the effect of exposure x on outcome y.", "explicit_mediation"),
    ("The indirect effect through mediator m was 0.12 (95% CI 0.05-0.20).", "explicit_mediation"),
    ("The proportion mediated by m was 0.31.", "explicit_mediation"),
    ("Mediator m may mediate the effect of x on y.", "hedged_mediation"),
    ("We hypothesize that m mediates the effect.", "hedged_mediation"),
    ("m is a putative mediator of the effect.", "hedged_mediation"),
    ("Results suggest that m mediates the effect.", "hedged_mediation"),
    ("m did not mediate the effect of x on y.", "negated_or_null_mediation"),
    ("There was no evidence of mediation by m.", "negated_or_null_mediation"),
    ("The effect was not mediated by m.", "negated_or_null_mediation"),
    ("No significant indirect effect through m was found.", "negated_or_null_mediation"),
    ("m was associated with both x and y.", "no_mediation_language"),
    ("x increased m, and m increased y.", "no_mediation_language"),
    ("Participants were immediately randomized.", "no_mediation_language"),
    ("", "no_mediation_language"),
])
def test_unit_mediation_language(text, expected):
    assert classify_mediation_text(text)["classification"] == expected


@pytest.mark.parametrize("text,moderator,expected", [
    ("The effect of x on y was modified by sex.", "sex", "explicit_moderation"),
    ("There was a significant interaction between x and sex.", "sex", "explicit_moderation"),
    ("Sex moderated the effect of x on y.", "sex", "explicit_moderation"),
    ("Effects differed by age group.", "age group", "explicit_moderation"),
    ("Sex may moderate the effect of x on y.", "sex", "hedged_moderation"),
    ("There was no evidence of effect modification by sex.", "sex", "negated_or_null_moderation"),
    ("The effect did not differ by sex.", "sex", "negated_or_null_moderation"),
    ("Effects were consistent across sex.", "sex", "negated_or_null_moderation"),
    ("Models were adjusted for age and sex.", "sex", "confounding_adjustment_not_moderation"),
    ("Sex was included as a confounder.", "sex", "confounding_adjustment_not_moderation"),
    ("After controlling for income, x increased y.", "income", "confounding_adjustment_not_moderation"),
    ("After adjusting for age, the association was modified by sex.", "age",
     "confounding_adjustment_not_moderation"),
    ("After adjusting for age, the association was modified by sex.", "sex", "explicit_moderation"),
    ("The effect was modified by sex.", "age", "moderation_language_not_tied_to_moderator"),
    ("Participants did moderate exercise.", "exercise", "no_moderation_language"),
])
def test_unit_moderation_language(text, moderator, expected):
    assert classify_moderation_text(text, moderator)["classification"] == expected


# ---------------------------------------------------------------------------
# 4. Edge / boundary: cycles and graph shapes
# ---------------------------------------------------------------------------

def test_edge_self_loop_reported_as_feedback_structure():
    g = graph(claim("s", "insulin resistance", "insulin resistance"))
    report = detect_feedback_structures(g)
    assert not report["acyclic"]
    [structure] = report["feedback_structures"]
    assert structure["kind"] == "self_loop" and structure["cycles"][0]["length"] == 1
    assert structure["status"] == "reported_feedback_structure_not_resolved"


def test_edge_two_cycle_reported_and_both_edges_kept():
    g = graph(claim("ab", "a", "b"), claim("ba", "b", "a"))
    report = detect_feedback_structures(g)
    [structure] = report["feedback_structures"]
    assert structure["kind"] == "two_cycle_reciprocal_claims"
    assert len(structure["edge_ids"]) == 2
    assert len(detect_direction_conflicts(g)) == 1


@pytest.mark.parametrize("n", [3, 4, 5, 6, 8, 10, 12, 20])
def test_edge_long_cycles_detected(n):
    g = cycle_graph(n)
    report = detect_feedback_structures(g, max_cycle_length=64)
    [structure] = report["feedback_structures"]
    assert structure["kind"] == "feedback_loop"
    assert len(structure["node_ids"]) == n and len(structure["edge_ids"]) == n
    assert [c["length"] for c in structure["cycles"]] == [n]


def test_edge_cycle_longer_than_enumeration_bound_still_reported_as_component():
    g = cycle_graph(15)
    report = detect_feedback_structures(g, max_cycle_length=5)
    [structure] = report["feedback_structures"]
    assert len(structure["node_ids"]) == 15
    assert structure["cycles"] == [] and structure["cycle_enumeration_truncated"]
    assert report["cycle_enumeration_truncated"]


def test_edge_disconnected_graph_with_one_cyclic_component():
    g = graph(claim("ab", "a", "b"), claim("ba", "b", "a"), claim("cd", "c", "d"),
              claim("ef", "e", "f"))
    report = detect_feedback_structures(g)
    assert len(report["feedback_structures"]) == 1
    condensed = condense_causal_graph(g)
    assert condensed["accounted_edge_count"] == 4
    assert len(condensed["components"]) == 5


def test_edge_two_disjoint_cycles_reported_separately():
    g = graph(claim("ab", "a", "b"), claim("ba", "b", "a"),
              claim("cd", "c", "d"), claim("de", "d", "e"), claim("ec", "e", "c"))
    report = detect_feedback_structures(g)
    assert sorted(s["kind"] for s in report["feedback_structures"]) == [
        "feedback_loop", "two_cycle_reciprocal_claims"]


def test_edge_figure_eight_enumerates_both_elementary_cycles():
    g = graph(claim("ab", "a", "b"), claim("ba", "b", "a"), claim("bc", "b", "c"), claim("cb", "c", "b"))
    [structure] = detect_feedback_structures(g)["feedback_structures"]
    assert len(structure["cycles"]) == 2


def test_edge_parallel_edges_from_two_papers_both_listed_on_cycle_hop():
    g = merge_causal_graphs([
        graph(claim("ab", "a", "b"), claim("ba", "b", "a"), paper_id="paper-1"),
        graph(claim("ab2", "a", "b"), paper_id="paper-2"),
    ])
    [structure] = detect_feedback_structures(g)["feedback_structures"]
    assert sorted(len(h) for h in structure["cycles"][0]["edge_ids_per_hop"]) == [1, 2]
    assert structure["paper_ids"] == ["paper-1", "paper-2"]


def test_edge_empty_graph():
    g = graph()
    report = analyze_causal_structure(g)
    assert report["feedback"]["acyclic"] and report["temporal_assessments"] == []
    assert causal_topological_order(g)["node_order"] == []


def test_edge_association_cycle_not_reported_as_causal_feedback_but_visible_on_request():
    g = graph(claim("ab", "a", "b", "association_correlation"),
              claim("ba", "b", "a", "association_correlation"))
    assert detect_feedback_structures(g)["acyclic"]
    assert detect_feedback_structures(g)["excluded_edge_ids_by_relationship_type"]
    assert not detect_feedback_structures(
        g, relationship_types={"association_correlation"})["acyclic"]


@pytest.mark.parametrize("kwargs", [
    {"max_cycles": 0}, {"max_cycles": True}, {"max_cycle_length": 0},
    {"max_cycle_length": 65}, {"relationship_types": set()},
    {"relationship_types": {"made_up_relation"}},
])
def test_edge_invalid_bounds_fail_closed(kwargs):
    with pytest.raises(ValueError):
        detect_feedback_structures(graph(claim("ab", "a", "b")), **kwargs)


def test_edge_cycle_count_bound_truncates_and_reports():
    names = list("abcde")
    complete = graph(*[claim(f"{s}{t}", s, t) for s in names for t in names if s != t])
    report = detect_feedback_structures(complete, max_cycles=5)
    assert report["cycle_enumeration_truncated"]
    assert len(report["feedback_structures"][0]["cycles"]) == 5
    assert len(report["feedback_structures"][0]["node_ids"]) == 5


# ---------------------------------------------------------------------------
# 5. DAG consumers refuse or use explicit condensation
# ---------------------------------------------------------------------------

def test_dag_consumer_refuses_cyclic_graph_with_report():
    g = cycle_graph(3)
    with pytest.raises(CyclicCausalGraphError) as info:
        causal_topological_order(g)
    assert info.value.report["feedback_structures"]


def test_dag_consumer_condenses_explicitly_without_dropping_edges():
    g = graph(claim("ab", "a", "b"), claim("ba", "b", "a"), claim("bc", "b", "c"))
    result = causal_topological_order(g, on_cycle="condense")
    assert result["status"] == "condensed_topological_order"
    assert result["condensation"]["accounted_edge_count"] == 3
    assert len(result["component_order"]) == 2


def test_dag_consumer_acyclic_order_respects_edges():
    g = graph(claim("ab", "a", "b"), claim("bc", "b", "c"), claim("ac", "a", "c"))
    order = causal_topological_order(g)["node_order"]
    keys = {n["id"]: n["normalized_key"] for n in g["nodes"]}
    assert [keys[n] for n in order] == ["a", "b", "c"]


def test_dag_consumer_rejects_unknown_cycle_policy():
    with pytest.raises(ValueError):
        causal_topological_order(cycle_graph(3), on_cycle="drop_edges")


# ---------------------------------------------------------------------------
# 6. Adversarial: direction, cross-sectional, fabricated mediation, confounders
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("design", ["cross-sectional", "ecological", "prevalence survey",
                                    "cross sectional survey", "unknown", ""])
def test_adversarial_cross_sectional_or_unknown_cannot_support_direction(design):
    g = graph(claim("a", "screen time", "depressive symptoms", design=design))
    result = assess_directional_claim(g, "screen time", "depressive symptoms")
    assert result["status"] == "direction_claimed_without_temporal_support"


@pytest.mark.parametrize("design", ["RCT", "prospective cohort", "Mendelian randomization"])
def test_adversarial_temporally_ordered_designs_support_direction(design):
    g = graph(claim("a", "screen time", "depressive symptoms", design=design))
    assert assess_directional_claim(g, "screen time", "depressive symptoms")["status"] == \
        "direction_supported_by_temporally_ordered_claims"


def test_adversarial_reverse_query_is_not_matched_as_forward():
    g = graph(claim("a", "depressive symptoms", "screen time", design="prospective cohort"))
    result = assess_directional_claim(g, "screen time", "depressive symptoms")
    assert result["status"] == "reverse_direction_supported_by_temporally_ordered_claims"
    assert result["forward_claims"] == []


def test_adversarial_forward_and_reverse_claims_both_kept_unresolved():
    g = graph(claim("f", "sleep loss", "anxiety", design="RCT"),
              claim("r", "anxiety", "sleep loss", design="cross-sectional"))
    result = assess_directional_claim(g, "sleep loss", "anxiety")
    assert result["status"] == "conflicting_direction_claims"
    assert len(result["forward_claims"]) == 1 and len(result["reverse_claims"]) == 1
    assert len(g["edges"]) == 2


def test_adversarial_explicit_reverse_direction_edge_is_distinct_from_causal():
    g = graph(claim("r", "anxiety", "sleep loss", "reverse_direction"))
    result = assess_directional_claim(g, "sleep loss", "anxiety")
    assert result["status"] == "no_directional_claims"
    assert result["explicit_reverse_or_bidirectional_language"]


def test_adversarial_gatekeeper_reverse_flag_still_excluded_from_graph():
    c = claim("r", "a", "b", gatekeeper_assessment={**REVIEWED, "reverse_direction_detected": True})
    assert graph(c)["edges"] == []


def test_adversarial_two_edges_never_composed_into_mediation():
    g = chain_graph()
    report = analyze_causal_structure(g)
    assert report["mediation_claims"] == []


@pytest.mark.parametrize("quote,reason", [
    ("Exposure x increased mediator m, and mediator m increased outcome y.",
     "explicit_mediation_analysis_claim_missing"),
    ("Mediator m was associated with both exposure x and outcome y.",
     "explicit_mediation_analysis_claim_missing"),
    ("Mediator m may mediate the effect of exposure x on outcome y.", "mediation_language_hedged"),
    ("Mediator m could plausibly mediate the effect.", "mediation_language_hedged"),
    ("Mediator m did not mediate the effect of exposure x on outcome y.",
     "mediation_language_negated_or_null"),
    ("There was no evidence of mediation by mediator m.", "mediation_language_negated_or_null"),
])
def test_adversarial_mediation_fabricated_hedged_or_negated_rejected_even_with_both_legs(quote, reason):
    result = validate_mediation_claim(mediation(quote=quote), chain_graph())
    assert result["status"] == "rejected"
    assert reason in result["reasons"]


def test_adversarial_mediation_gatekeeper_hedge_flag_rejected():
    rec = mediation(gatekeeper_assessment={**REVIEWED, "hedging_detected": True})
    assert "not_eligible_gatekeeper_review" in validate_mediation_claim(rec, chain_graph())["reasons"]


@pytest.mark.parametrize("graph_factory,reason", [
    (lambda: graph(claim("xm", "exposure x", "mediator m")), "mediator_to_outcome_leg_missing"),
    (lambda: graph(claim("my", "mediator m", "outcome y")), "exposure_to_mediator_leg_missing"),
    (lambda: chain_graph(rel_xm="association_correlation"), "exposure_to_mediator_leg_not_causal"),
    (lambda: graph(claim("mx", "mediator m", "exposure x"), claim("my", "mediator m", "outcome y")),
     "exposure_to_mediator_leg_reversed"),
    (lambda: chain_graph(design_my="cross-sectional"), "mediator_to_outcome_leg_temporal_order_unverified"),
    (lambda: chain_graph(design_xm="unknown"), "exposure_to_mediator_leg_temporal_order_unverified"),
    (lambda: graph(claim("xy", "exposure x", "outcome y")), "exposure_to_mediator_leg_missing"),
])
def test_adversarial_mediation_requires_both_causal_temporally_ordered_legs(graph_factory, reason):
    result = validate_mediation_claim(mediation(), graph_factory())
    assert result["status"] == "mediation_claim_incomplete"
    assert reason in result["reasons"]


def test_mediation_supported_when_all_requirements_met():
    result = validate_mediation_claim(mediation(), chain_graph())
    assert result["status"] == "mediation_supported_at_claim_level", result["reasons"]
    assert result["reasons"] == []


def test_mediation_declared_leg_claim_mismatch_reported():
    rec = mediation(leg_claim_ids={"exposure_to_mediator": "not-a-claim"})
    assert "declared_exposure_to_mediator_leg_claim_not_found" in \
        validate_mediation_claim(rec, chain_graph())["reasons"]


@pytest.mark.parametrize("entities", [("a", "a", "b"), ("a", "b", "a"), ("A ", "a", "b"), ("", "m", "y")])
def test_adversarial_mediation_entities_must_be_distinct(entities):
    x, m, y = entities
    result = validate_mediation_claim(mediation(x=x, m=m, y=y), chain_graph())
    assert result["status"] == "rejected"


def moderation_graph(rel="direct_causal"):
    return graph(claim("xy", "exposure x", "outcome y", rel))


@pytest.mark.parametrize("quote,moderator,reason", [
    ("Models were adjusted for age and sex.", "sex", "moderator_text_describes_confounding_adjustment"),
    ("Sex was treated as a potential confounder.", "sex", "moderator_text_describes_confounding_adjustment"),
    ("After controlling for sex, exposure x increased outcome y.", "sex",
     "moderator_text_describes_confounding_adjustment"),
    ("Sex may moderate the effect of exposure x on outcome y.", "sex", "moderation_language_hedged"),
    ("The effect did not differ by sex.", "sex", "moderation_language_negated_or_null"),
    ("Exposure x increased outcome y in all participants.", "sex", "explicit_moderation_claim_missing"),
    ("The effect was modified by sex.", "age", "moderation_language_not_tied_to_moderator"),
])
def test_adversarial_moderation_confounder_hedged_negated_rejected(quote, moderator, reason):
    result = validate_moderation_claim(moderation(quote=quote, z=moderator), moderation_graph())
    assert result["status"] == "rejected"
    assert reason in result["reasons"]


def test_moderation_supported_and_class_follows_base_edge():
    result = validate_moderation_claim(moderation(), moderation_graph())
    assert result["status"] == "moderation_supported_at_claim_level"
    assert result["moderated_relationship_class"] == "causal"


def test_adversarial_moderated_association_not_upgraded_to_causal():
    result = validate_moderation_claim(moderation(), moderation_graph("association_correlation"))
    assert result["status"] == "moderation_supported_at_claim_level"
    assert result["moderated_relationship_class"] == "non_causal"


def test_moderation_without_base_edge_is_incomplete():
    result = validate_moderation_claim(moderation(), graph(claim("q", "p", "q")))
    assert result["status"] == "moderation_claim_incomplete"
    assert "exposure_outcome_base_relation_missing" in result["reasons"]


def test_moderation_overall_null_with_subgroup_claim_is_caveated():
    result = validate_moderation_claim(moderation(), moderation_graph("null_no_effect"))
    assert "overall_null_relation_with_subgroup_difference_claim" in result["caveats"]
    assert result["moderated_relationship_class"] == "non_causal"


def test_moderator_on_causal_path_caveated_as_possible_mediator():
    g = graph(claim("xy", "exposure x", "outcome y"), claim("xz", "exposure x", "sex"),
              claim("zy", "sex", "outcome y"))
    result = validate_moderation_claim(moderation(), g)
    assert "moderator_also_lies_on_claimed_causal_path_possible_mediator" in result["caveats"]


# ---------------------------------------------------------------------------
# 7. Property / invariant (seeded random synthetic graphs)
# ---------------------------------------------------------------------------

RELS = ["direct_causal", "empirical_effect", "association_correlation", "null_no_effect"]
DESIGNS = ["RCT", "prospective cohort", "cross-sectional", "unknown", "case-control", ""]


def random_claims(seed, n_nodes=6, n_edges=10):
    rng = random.Random(seed)
    names = [f"entity {i}" for i in range(n_nodes)]
    return [claim(f"r{seed}-{i}", rng.choice(names), rng.choice(names), rng.choice(RELS),
                  rng.choice(DESIGNS)) for i in range(n_edges)]


def reaches(adj, a, b):
    seen, stack = set(), [a]
    while stack:
        n = stack.pop()
        for m in adj.get(n, ()):
            if m == b:
                return True
            if m not in seen:
                seen.add(m)
                stack.append(m)
    return False


def brute_force_cycles(nodes, edges):
    found = set()
    for k in range(1, len(nodes) + 1):
        for perm in itertools.permutations(nodes, k):
            if perm[0] != min(perm):
                continue
            if all((perm[i], perm[(i + 1) % k]) in edges for i in range(k)):
                found.add(perm)
    return found


@pytest.mark.parametrize("seed", range(15))
def test_property_no_edge_dropped_and_cycle_detection_complete(seed):
    g = graph(*random_claims(seed))
    report = analyze_causal_structure(g)
    acc = report["edge_accounting"]
    assert acc["graph_edge_count"] == acc["temporally_assessed_edge_count"] == \
        acc["condensation_accounted_edge_count"]
    assert acc["edges_dropped"] == 0
    causal = [e for e in g["edges"] if e["relationship_type"] in {"direct_causal", "empirical_effect"}]
    adj = {}
    for e in causal:
        adj.setdefault(e["source"], set()).add(e["target"])
    on_cycle = {e["id"] for e in causal if e["source"] == e["target"] or reaches(adj, e["target"], e["source"])}
    reported = {i for s in report["feedback"]["feedback_structures"] for i in s["edge_ids"]}
    assert reported == on_cycle
    # elementary cycles equal brute force (small graphs, no truncation)
    pairs = {(e["source"], e["target"]) for e in causal}
    nodes = sorted({n for p in pairs for n in p})
    expected = brute_force_cycles(nodes, pairs)
    got = {tuple(c["node_ids"]) for s in report["feedback"]["feedback_structures"] for c in s["cycles"]}
    assert got == expected


@pytest.mark.parametrize("seed", range(10))
def test_property_order_invariance(seed):
    claims = random_claims(100 + seed)
    structural = [mediation(cid=f"m{seed}", x="entity 0", m="entity 1", y="entity 2"),
                  moderation(cid=f"z{seed}", x="entity 0", z="entity 3", y="entity 1",
                             quote="The effect was modified by entity 3.")]
    rng = random.Random(seed)
    shuffled, shuffled_struct = claims[:], structural[:]
    rng.shuffle(shuffled)
    rng.shuffle(shuffled_struct)
    a = analyze_causal_structure(graph(*claims), structural_claims=structural)
    b = analyze_causal_structure(graph(*shuffled), structural_claims=shuffled_struct)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


@pytest.mark.parametrize("seed", range(5))
def test_property_acyclic_iff_topological_order_exists_and_order_valid(seed):
    g = graph(*random_claims(200 + seed, n_nodes=7, n_edges=8))
    report = detect_feedback_structures(g)
    if report["acyclic"]:
        order = causal_topological_order(g)["node_order"]
        pos = {n: i for i, n in enumerate(order)}
        for e in g["edges"]:
            if e["relationship_type"] in {"direct_causal", "empirical_effect"}:
                assert pos[e["source"]] < pos[e["target"]]
    else:
        with pytest.raises(CyclicCausalGraphError):
            causal_topological_order(g)
        assert causal_topological_order(g, on_cycle="condense")["condensation"][
            "accounted_edge_count"] == report["considered_edge_count"]


# ---------------------------------------------------------------------------
# 8. Determinism
# ---------------------------------------------------------------------------

def test_determinism_repeated_runs_identical_and_json_serializable():
    g = graph(*random_claims(7), claim("ab", "a", "b"), claim("ba", "b", "a"))
    runs = [json.dumps(analyze_causal_structure(g, structural_claims=[mediation()]), sort_keys=True)
            for _ in range(3)]
    assert len(set(runs)) == 1


def test_determinism_duplicate_identical_structural_claims_are_idempotent():
    g = chain_graph()
    once = analyze_causal_structure(g, structural_claims=[mediation()])
    twice = analyze_causal_structure(g, structural_claims=[mediation(), mediation()])
    assert once == twice


# ---------------------------------------------------------------------------
# 9. Failure modes (fail closed)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("bad", [None, {}, {"schema_version": "other"},
                                 {"schema_version": "causal-evidence-graph-v1", "nodes": {}, "edges": []}])
def test_failure_invalid_graph_raises(bad):
    with pytest.raises(ValueError):
        analyze_causal_structure(bad)


@pytest.mark.parametrize("record,reason", [
    ("not a dict", "structural_claim_not_object"),
    ({"claim_kind": "confounding", "claim_id": "q"}, "unknown_structural_claim_kind"),
])
def test_failure_malformed_structural_claims_rejected(record, reason):
    report = analyze_causal_structure(chain_graph(), structural_claims=[record])
    assert reason in report["rejected_structural_claims"][0]["reasons"]


def test_failure_conflicting_duplicate_structural_ids_both_rejected():
    report = analyze_causal_structure(chain_graph(), structural_claims=[
        mediation(cid="dup"), mediation(cid="dup", m="other")])
    assert report["mediation_claims"] == []
    assert len(report["rejected_structural_claims"]) == 2


@pytest.mark.parametrize("override,reason", [
    ({"source_sha256": "bad"}, "missing_entity_or_source_provenance"),
    ({"exact_quote": ""}, "missing_entity_or_source_provenance"),
    ({"gatekeeper_status": "pending_or_failed"}, "not_eligible_gatekeeper_review"),
    ({"gatekeeper_assessment": None}, "not_eligible_gatekeeper_review"),
    ({"claim_id": ""}, "structural_claim_id_missing"),
])
def test_failure_structural_claim_provenance_and_review_required(override, reason):
    assert reason in validate_mediation_claim(mediation(**override), chain_graph())["reasons"]
    assert reason in validate_moderation_claim(moderation(**override), moderation_graph())["reasons"]


# ---------------------------------------------------------------------------
# 10. Integration with the existing causal pipeline
# ---------------------------------------------------------------------------

def test_integration_merge_preserves_design_and_detects_cross_paper_cycle():
    g = merge_causal_graphs([
        graph(claim("p1", "inflammation", "insulin resistance", design="RCT"), paper_id="paper-1"),
        graph(claim("p2", "insulin resistance", "inflammation", design="cross-sectional"), paper_id="paper-2"),
    ])
    report = analyze_causal_structure(g)
    assert report["feedback"]["feedback_structures"][0]["paper_ids"] == ["paper-1", "paper-2"]
    assert report["temporal_status_counts"] == {
        "cross_sectional_cannot_establish_temporal_order": 1,
        "temporal_order_supported_by_design": 1}


def test_integration_adjudication_attaches_structure_report_with_anchor_design():
    from sycophancy_search.causal_ingestion import (
        adjudicate_causal_propositions, extract_causal_propositions,
    )
    text = (f"[{SYNTHETIC}] We conducted a cross-sectional survey. "
            "Synthetic exposure directly disrupted synthetic outcome.")
    quote = "Synthetic exposure directly disrupted synthetic outcome."

    class Client:
        def __init__(self):
            self.n = 0

        def complete_json(self, system, payload):
            self.n += 1
            if self.n == 1:
                return {"global_anchor": {"study_design": {"value": "cross-sectional", "evidence": [
                    {"evidence_id": "page-1", "quote": "We conducted a cross-sectional survey."}]}},
                    "causal_propositions": [{
                        "cause": "synthetic exposure", "relationship": "disrupts",
                        "effect": "synthetic outcome", "proposition": quote,
                        "relationship_type": "direct_causal", "evidence_tier": "tier_2_strong_empirical",
                        "evidence_id": "page-1", "exact_quote": quote, "caveats": []}]}
            return {"relationship_type": "direct_causal", "evidence_tier": "tier_2_strong_empirical",
                    "hedging_detected": False, "negation_detected": False,
                    "reverse_direction_detected": False, "statistical_anchors": [],
                    "caveats": [], "reasoning": "synthetic"}

    client = Client()
    pages = [{"evidence_id": "page-1", "page": 1, "section": "abstract", "text": text}]
    extraction = extract_causal_propositions(client, pages, "synthetic-paper")
    reviewed = adjudicate_causal_propositions(client, extraction, pages, paper_id="synthetic-paper")
    assert reviewed["causal_graph"]["edges"][0]["study_design"] == "cross-sectional"
    structure = reviewed["causal_structure"]
    assert structure["temporal_assessments"][0]["status"] == \
        "cross_sectional_cannot_establish_temporal_order"
    assert structure["mediation_claims"] == []


def test_integration_existing_path_search_unchanged_on_cyclic_graph():
    from sycophancy_search.causal_graph import find_causal_paths
    g = cycle_graph(4)
    paths = find_causal_paths(g, "node 0", "node 3", max_hops=4)
    assert len(paths) == 1 and paths[0]["hop_count"] == 3


# ---------------------------------------------------------------------------
# 11. Regression tests for gaps found during synthetic validation
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("x,m,y,quote", [
    ("cytokine release", "inflammatory mediators", "fatigue",
     "Cytokine release increased inflammatory mediators, which were linked to fatigue."),
    ("drug interaction score", "liver enzymes", "toxicity",
     "Drug interaction score and liver enzymes were both associated with toxicity."),
])
def test_regression_entity_label_vocabulary_does_not_satisfy_guardrail(x, m, y, quote):
    g = graph(claim("xm", x, m), claim("my", m, y))
    result = validate_mediation_claim(mediation(x=x, m=m, y=y, quote=quote), g)
    assert result["status"] == "rejected"
    assert "explicit_mediation_analysis_claim_missing" in result["reasons"]


def test_regression_entity_masking_respects_word_boundaries():
    g = graph(claim("xy", "act", "outcome y"))
    rec = moderation(x="act", quote="There was a significant interaction between act and sex.")
    assert validate_moderation_claim(rec, g)["status"] == "moderation_supported_at_claim_level"


@pytest.mark.parametrize("text,expected", [
    ("Sex may moderate the effect.", "hedged_moderation"),
    ("Sex did not moderate the effect.", "negated_or_null_moderation"),
    ("Participants did moderate exercise; sex was adjusted for.", "confounding_adjustment_not_moderation"),
])
def test_regression_bare_moderate_verb_vs_adjective(text, expected):
    assert classify_moderation_text(text, "sex")["classification"] == expected


@pytest.mark.parametrize("design", ["cohort study (cross–sectional analysis)",
                                    "cohort (cross‑sectional wave)", "cohort, cross−sectional"])
def test_regression_unicode_dashes_do_not_hide_cross_sectional(design):
    assert classify_temporal_design(design)["temporal_class"] == "conflicting_design_metadata"


@pytest.mark.parametrize("design,expected", [
    ("nonrandomized trial", "longitudinal_precedence"),
    ("quasi-randomized trial", "longitudinal_precedence"),
    ("participants were not randomized", "longitudinal_precedence"),
    ("controlled trial", "longitudinal_precedence"),
    ("randomised controlled trial", "experimental_precedence"),
])
def test_regression_non_randomized_spellings(design, expected):
    assert classify_temporal_design(design)["temporal_class"] == expected


@pytest.mark.parametrize("quote", [
    "Exposure x was not measured before outcome y.",
    "Exposure x could not be recorded prior to outcome y.",
])
def test_regression_negated_precedence_evidence_rejected(quote):
    c = claim("a", "exposure x", "outcome y", design="cross-sectional",
              temporal_evidence={"exact_quote": quote, "evidence_id": "src-1"})
    edge = graph(c)["edges"][0]
    result = assess_edge_temporal_support(edge, source_texts={"src-1": quote})
    assert result["directional_support"] is False


@pytest.mark.parametrize("quote,expected", [
    ("The effect was partially mediated by m, although residual confounding may exist.",
     "explicit_mediation"),
    ("The effect may be partially mediated by m, although confounding was minimal.",
     "hedged_mediation"),
    ("Mediation by m was observed; however, generalizability could be limited.", "explicit_mediation"),
])
def test_regression_caveat_clause_is_not_a_hedge_on_mediation(quote, expected):
    assert classify_mediation_text(quote)["classification"] == expected


def test_regression_mediation_quote_must_name_the_mediator():
    rec = mediation(quote="The effect of exposure x on outcome y was mediated by inflammation.")
    result = validate_mediation_claim(rec, chain_graph())
    assert result["status"] == "rejected"
    assert "mediation_quote_does_not_name_mediator" in result["reasons"]


@pytest.mark.parametrize("text", ["Sex was adjusted for in all models.",
                                  "Age and sex were controlled for.",
                                  "Sex was accounted for in the regression."])
def test_regression_passive_voice_adjustment_is_confounding_not_moderation(text):
    assert classify_moderation_text(text, "sex")["classification"] == \
        "confounding_adjustment_not_moderation"
