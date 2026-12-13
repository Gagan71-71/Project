"""Claim-level causal structure: temporal direction, mediation, moderation, cycles.

This module extends the evidence-grounded causal graph (:mod:`causal_graph`) with
deterministic checks over *claims made in literature*. It does not estimate causal
effects, identify causal estimands or perform causal discovery. Every function
operates on already quote-validated, Gatekeeper-reviewed graph edges and on
explicit structural claim records; nothing is inferred from graph topology alone.

Design rules (see docs/CAUSAL_EXTENSIONS_2026-12-13.md):

* Temporal direction - a directional (causal/effect) claim carries the temporal
  ordering class of its study design. Simultaneous-measurement designs
  (cross-sectional, prevalence survey, ecological) cannot support direction on
  their own; missing or conflicting design metadata fails closed as unverified.
  Reverse-direction claims are reported side by side, never merged or resolved.
* Mediation (X -> M -> Y) needs an explicit, unhedged, non-negated mediation
  analysis claim *and* reviewed causal evidence for both legs. Two independent
  edges are never composed into a mediation claim.
* Moderation (effect of X on Y depends on Z) needs explicit effect-modification
  language for Z and a reviewed X-Y base edge. Confounder/adjustment mentions are
  not moderation. A moderated association is not upgraded to a causal effect.
* Cycles - strongly connected components (complete) and bounded elementary
  cycles are reported as feedback structures. DAG-only consumers must refuse or
  use the explicit, edge-conserving condensation. No edge is silently dropped.
"""
from __future__ import annotations

import heapq
import json
import re
from typing import Any, Iterable

from .causal_graph import (
    CAUSAL_RELATIONSHIPS, NON_CAUSAL_RELATIONSHIPS, _entity_key, _reviewed_claim,
    _stable_id, _text, validate_graph,
)
from .causal_propositions import SourceSpan, classify_relationship_text, validate_source_span

SCHEMA_VERSION = "causal-structure-report-v1"
STRUCTURAL_CLAIM_KINDS = frozenset({"mediation", "moderation"})

# ---------------------------------------------------------------------------
# Temporal ordering by study design
# ---------------------------------------------------------------------------

TEMPORAL_CLASSES = {
    "experimental_precedence": True,       # assignment precedes outcome measurement
    "longitudinal_precedence": True,       # exposure measured before outcome
    "retrospective_precedence": True,      # exposure ascertained after outcome (caveat)
    "genetic_instrument_precedence": True,  # germline instrument fixed at conception (caveat)
    "simultaneous_measurement": False,     # cross-sectional / prevalence / ecological snapshot
    "not_primary_design": False,           # reviews, case reports, qualitative, modelling
    "conflicting_design_metadata": False,
    "unknown": False,
}

_DESIGN_PATTERNS: tuple[tuple[str, str], ...] = (
    # Order matters only within a class; classes are collected, then reconciled.
    ("simultaneous_measurement", r"\bcross sectional\b|\bprevalence (?:study|survey)\b|"
                                 r"\becological\b|\bsingle time point\b|"
                                 r"\b(?:single|one time|one off) (?:survey|questionnaire|wave|visit|"
                                 r"assessment|measurement|interview)s?\b"),
    ("experimental_precedence", r"(?<!non )(?<!not )(?<!quasi )\brandomi[sz]ed\b|\brct\b|"
                                r"\bcrossover trial\b"),
    ("genetic_instrument_precedence", r"\bmendelian randomi[sz]ation\b"),
    ("retrospective_precedence", r"\bcase control\b|\bcase referent\b"),
    ("longitudinal_precedence", r"\bcohort\b|\blongitudinal\b|\bprospective\b|\bpanel study\b|"
                                r"\binterrupted time series\b|\bcontrolled before after\b|"
                                # "non-randomised"/"not randomized" says only that assignment was
                                # not random; it carries temporal order only for an allocated
                                # intervention (trial/intervention/assignment), never bare (DEFECT-7).
                                r"\bnon ?randomi[sz]ed (?:[\w']+ ){0,3}?(?:trials?|interventions?|intervention study|"
                                r"controlled|allocation|assignment|experiments?)\b|"
                                r"\b(?:participants|patients|subjects|groups?|arms?|allocation|allocated|assigned|"
                                r"assignment|trials?|interventions?|treatments?)\b[^,;()]{0,40}\bnot randomi[sz]ed\b|"
                                r"\bnot randomi[sz]ed\b[^,;()]{0,40}\b(?:trials?|interventions?|allocat\w*|assign\w*)\b|"
                                r"\bquasi randomi[sz]ed\b|"
                                r"\bquasi experiment|(?<!randomi[sz]ed )\bcontrolled trial\b|\bfollow(?:ed)? up\b"),
    ("not_primary_design", r"\bsystematic review\b|\bmeta analys[ie]s\b|\bnarrative review\b|"
                           r"\bcase report\b|\bcase series\b|\bqualitative\b|\bsimulation\b|"
                           r"\bmodell?ing study\b|\bexpert opinion\b|\bin vitro\b"),
)

# A negated temporal term ("no follow-up", "without longitudinal follow up", "not a
# cohort") is removed before matching so it cannot grant precedence (DEFECT-7).
# "no loss to follow-up" / "without attrition at follow-up" are positive statements
# about a follow-up that happened and are therefore not treated as negation.
_NEGATED_TEMPORAL_TERM = re.compile(
    r"\b(?:no|not|non|without|lack of|lacking|absence of|absent|never)\s+"
    r"(?:(?!(?:loss|losses|lost|attrition|dropouts?|drop outs?|missing|missed|complete)\b)[\w']+\s+){0,2}"
    r"(?:follow(?:ed)? up|longitudinal|prospective(?:ly)?|cohort|panel|repeated measures?)\b")

_CAVEATS = {
    "retrospective_precedence": "exposure_ascertained_after_outcome_recall_or_selection_bias_possible",
    "genetic_instrument_precedence": "instrument_validity_assumptions_not_assessed",
    "longitudinal_precedence": "temporal_precedence_is_necessary_not_sufficient_confounding_not_assessed",
    "experimental_precedence": "temporal_precedence_from_assignment_risk_of_bias_not_assessed",
}


_DASHES = re.compile("[\u2010-\u2015\u2212\u00ad\ufe58\ufe63\uff0d]")


def _norm_design(value: Any) -> str:
    # Unicode dashes (en dash, non-breaking hyphen, minus sign...) must normalize like
    # ASCII hyphens, otherwise "cross\u2013sectional" silently loses its blocking class.
    text = _DASHES.sub("-", _text(value)).casefold().replace("-", " ").replace("_", " ").replace("/", " ")
    return " ".join(text.split())


def classify_temporal_design(design: Any) -> dict[str, Any]:
    """Map explicit study-design metadata to a temporal-ordering class.

    Unknown, empty or contradictory metadata (e.g. "cross-sectional analysis of a
    cohort") fails closed: no directional support is granted.
    """
    normalized = _norm_design(design)
    if not normalized or normalized in {"unknown", "not reported", "unclear", "none", "n a", "na"}:
        return {"temporal_class": "unknown", "supports_temporal_order": False,
                "matched": [], "design": normalized or "unknown"}
    searchable = _NEGATED_TEMPORAL_TERM.sub(" ", normalized)
    matched = [label for label, pattern in _DESIGN_PATTERNS if re.search(pattern, searchable)]
    # "Mendelian randomization" contains "randomization", not "randomized"; a
    # Mendelian randomization label must not also count as a trial.
    classes = list(dict.fromkeys(matched))
    precedence = [c for c in classes if TEMPORAL_CLASSES[c]]
    blocking = [c for c in classes if not TEMPORAL_CLASSES[c]]
    if not classes:
        temporal_class = "unknown"
    elif "not_primary_design" in classes and "simultaneous_measurement" not in classes:
        # Reviews/meta-analyses of trials etc. are derivative: temporal order must be
        # assessed on the primary studies, not inherited from the review label.
        temporal_class = "not_primary_design"
    elif precedence and blocking:
        temporal_class = "conflicting_design_metadata"
    elif blocking:
        temporal_class = blocking[0] if len(set(blocking)) == 1 else "conflicting_design_metadata"
    elif len(precedence) == 1:
        temporal_class = precedence[0]
    else:
        # e.g. "randomized trial with prospective follow-up" - both precedence classes;
        # keep the most conservative (non-experimental) label rather than guessing.
        order = ["retrospective_precedence", "genetic_instrument_precedence",
                 "longitudinal_precedence", "experimental_precedence"]
        temporal_class = next(c for c in order if c in precedence)
    return {"temporal_class": temporal_class,
            "supports_temporal_order": TEMPORAL_CLASSES[temporal_class],
            "matched": classes, "design": normalized}


_PRECEDENCE_LANGUAGE = re.compile(
    r"\b(?:before|prior to|preceded|precedes|preceding|at baseline|baseline|at birth|"
    r"germline|inherited|years earlier|childhood|historical (?:records?|measurements?)|"
    r"measured \w+ (?:years?|months?) before|subsequently|follow(?:ed)? up|later developed|"
    r"incident)\b", re.IGNORECASE)


_NEGATED_PRECEDENCE = re.compile(
    r"\b(?:not|never|no|unable to|cannot|could not|without)\b[^.;]{0,40}"
    r"\b(?:before|prior|preced\w*|baseline|earlier)\b", re.IGNORECASE)


def _hedged_or_negated(text: str) -> tuple[bool, bool]:
    triage = classify_relationship_text(text)
    signals = set(triage["signals"])
    hedged = "hedging_or_hypothesis_language" in signals or bool(re.search(
        r"\b(?:putative|proposed|plausibl[ey]|suggests?|suggested|presumabl[ey]|"
        r"we (?:speculate|hypothesi[sz]e|propose)|unclear whether|remains unclear|"
        r"is unknown whether)\b", text, re.IGNORECASE))
    negated = "null_or_negative_finding" in signals
    return hedged, negated


def _verified_quote(quote: str, evidence_id: str, edge: dict[str, Any],
                    source_texts: dict[str, str] | None) -> bool:
    if not quote:
        return False
    if quote in _text(edge.get("exact_quote")):
        return True
    if source_texts and evidence_id in source_texts:
        source = source_texts[evidence_id]
        return isinstance(source, str) and quote in source
    return False


def assess_edge_temporal_support(edge: dict[str, Any], *,
                                 source_texts: dict[str, str] | None = None) -> dict[str, Any]:
    """Temporal-ordering status for one graph edge; never raises on missing metadata."""
    relationship = _text(edge.get("relationship_type")).casefold()
    design = classify_temporal_design(edge.get("study_design"))
    base = {"edge_id": edge.get("id"), "claim_id": edge.get("claim_id"),
            "relationship_type": relationship, "temporal_class": design["temporal_class"],
            "study_design": edge.get("study_design") or "unknown", "caveats": []}
    if relationship not in CAUSAL_RELATIONSHIPS:
        return {**base, "status": "non_directional_claim", "directional_support": False,
                "reason": "relationship_type_does_not_assert_direction"}
    if design["supports_temporal_order"]:
        caveat = _CAVEATS.get(design["temporal_class"])
        return {**base, "status": "temporal_order_supported_by_design",
                "directional_support": True, "reason": "design_establishes_exposure_before_outcome",
                "caveats": [caveat] if caveat else []}
    if design["temporal_class"] == "simultaneous_measurement":
        evidence = edge.get("temporal_evidence")
        if isinstance(evidence, dict):
            quote = _text(evidence.get("exact_quote"))
            evidence_id = _text(evidence.get("evidence_id") or edge.get("evidence_id"))
            hedged, negated = _hedged_or_negated(quote)
            if (_verified_quote(quote, evidence_id, edge, source_texts)
                    and _PRECEDENCE_LANGUAGE.search(quote) and not hedged and not negated
                    and not _NEGATED_PRECEDENCE.search(quote)):
                return {**base, "status": "temporal_order_supported_by_explicit_evidence",
                        "directional_support": True,
                        "reason": "cross_sectional_with_quoted_exposure_precedence",
                        "caveats": ["cross_sectional_design_exposure_precedence_asserted_by_source"],
                        "temporal_evidence_quote": quote}
            return {**base, "status": "cross_sectional_cannot_establish_temporal_order",
                    "directional_support": False,
                    "reason": "temporal_evidence_unverified_hedged_or_not_precedence"}
        return {**base, "status": "cross_sectional_cannot_establish_temporal_order",
                "directional_support": False,
                "reason": "exposure_and_outcome_measured_simultaneously"}
    if design["temporal_class"] == "conflicting_design_metadata":
        return {**base, "status": "temporal_order_unverified_conflicting_design",
                "directional_support": False, "reason": "design_metadata_contradictory"}
    if design["temporal_class"] == "not_primary_design":
        return {**base, "status": "temporal_order_unverified_non_primary_design",
                "directional_support": False,
                "reason": "design_does_not_itself_establish_temporal_order"}
    return {**base, "status": "temporal_order_unverified_missing_design",
            "directional_support": False, "reason": "study_design_missing_or_unrecognized"}


def _edges_by_key(graph: dict[str, Any]) -> tuple[dict[str, dict], dict[str, str]]:
    nodes = {n["id"]: n for n in graph["nodes"]}
    by_key = {n["normalized_key"]: n["id"] for n in graph["nodes"]}
    return nodes, by_key


def assess_directional_claim(graph: dict[str, Any], cause: str, effect: str, *,
                             source_texts: dict[str, str] | None = None) -> dict[str, Any]:
    """Summarize forward and reverse causal claims for cause -> effect.

    Cross-sectional or design-unknown claims alone yield
    ``direction_claimed_without_temporal_support``. Forward and reverse claims are
    both returned and never cancelled against each other.
    """
    _require_valid(graph)
    _, by_key = _edges_by_key(graph)
    a, b = by_key.get(_entity_key(cause)), by_key.get(_entity_key(effect))
    forward, reverse, explicit_reverse = [], [], []
    for edge in graph["edges"]:
        pair = (edge["source"], edge["target"])
        if a is None or b is None:
            break
        if edge["relationship_type"] in CAUSAL_RELATIONSHIPS:
            if pair == (a, b):
                forward.append(assess_edge_temporal_support(edge, source_texts=source_texts))
            elif pair == (b, a):
                reverse.append(assess_edge_temporal_support(edge, source_texts=source_texts))
        elif edge["relationship_type"] == "reverse_direction" and {a, b} == set(pair):
            explicit_reverse.append(edge["id"])
    fwd_supported = [x for x in forward if x["directional_support"]]
    rev_supported = [x for x in reverse if x["directional_support"]]
    if not forward and not reverse:
        status = "no_directional_claims"
    elif forward and reverse:
        status = "conflicting_direction_claims"
    elif forward:
        status = ("direction_supported_by_temporally_ordered_claims" if fwd_supported
                  else "direction_claimed_without_temporal_support")
    else:
        status = ("reverse_direction_supported_by_temporally_ordered_claims" if rev_supported
                  else "reverse_direction_claimed_without_temporal_support")
    key = lambda x: (str(x["edge_id"]),)
    return {"status": status, "cause": cause, "effect": effect,
            "forward_claims": sorted(forward, key=key), "reverse_claims": sorted(reverse, key=key),
            "explicit_reverse_direction_edges": sorted(explicit_reverse),
            "explicit_reverse_or_bidirectional_language": bool(explicit_reverse),
            "warning": "Temporal precedence is necessary but not sufficient for causation."}


def detect_direction_conflicts(graph: dict[str, Any]) -> list[dict[str, Any]]:
    """Report entity pairs with causal claims in both directions (kept distinct)."""
    _require_valid(graph)
    pairs: dict[tuple[str, str], list[str]] = {}
    for edge in graph["edges"]:
        if edge["relationship_type"] in CAUSAL_RELATIONSHIPS and edge["source"] != edge["target"]:
            pairs.setdefault((edge["source"], edge["target"]), []).append(edge["id"])
    conflicts = []
    for (s, t), ids in sorted(pairs.items()):
        if s < t and (t, s) in pairs:
            conflicts.append({"entity_a": s, "entity_b": t,
                              "a_to_b_edge_ids": sorted(ids),
                              "b_to_a_edge_ids": sorted(pairs[(t, s)]),
                              "status": "reverse_direction_claims_coexist_unresolved"})
    return conflicts


# ---------------------------------------------------------------------------
# Cycles / feedback structures
# ---------------------------------------------------------------------------

class CyclicCausalGraphError(ValueError):
    """Raised by DAG-only consumers when the claim graph contains feedback structures."""

    def __init__(self, report: dict[str, Any]):
        self.report = report
        super().__init__("causal claim graph contains reported feedback structures; "
                         "refusing DAG-only operation (use on_cycle='condense')")


def _require_valid(graph: dict[str, Any]) -> None:
    check = validate_graph(graph)
    if not check["valid"]:
        raise ValueError("invalid causal graph: " + ", ".join(check["errors"]))


def _selected_edges(graph: dict[str, Any], relationship_types: Iterable[str]) -> tuple[list, list]:
    wanted = {_text(x).casefold() for x in relationship_types}
    unknown = wanted - (CAUSAL_RELATIONSHIPS | NON_CAUSAL_RELATIONSHIPS)
    if not wanted or unknown:
        raise ValueError("relationship_types must be a non-empty set of known relationship types")
    selected = sorted((e for e in graph["edges"] if e["relationship_type"] in wanted),
                      key=lambda e: e["id"])
    excluded = sorted((e for e in graph["edges"] if e["relationship_type"] not in wanted),
                      key=lambda e: e["id"])
    return selected, excluded


def _strongly_connected_components(node_ids: list[str], adjacency: dict[str, list[str]]) -> list[list[str]]:
    """Iterative Tarjan; deterministic for sorted inputs."""
    index_of: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    components: list[list[str]] = []
    counter = 0
    for root in node_ids:
        if root in index_of:
            continue
        work = [(root, 0)]
        index_of[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        while work:
            node, i = work[-1]
            neighbours = adjacency.get(node, [])
            if i < len(neighbours):
                work[-1] = (node, i + 1)
                nxt = neighbours[i]
                if nxt not in index_of:
                    index_of[nxt] = low[nxt] = counter
                    counter += 1
                    stack.append(nxt)
                    on_stack.add(nxt)
                    work.append((nxt, 0))
                elif nxt in on_stack:
                    low[node] = min(low[node], index_of[nxt])
            else:
                work.pop()
                if work:
                    parent = work[-1][0]
                    low[parent] = min(low[parent], low[node])
                if low[node] == index_of[node]:
                    component = []
                    while True:
                        member = stack.pop()
                        on_stack.discard(member)
                        component.append(member)
                        if member == node:
                            break
                    components.append(sorted(component))
    return sorted(components)


def _elementary_cycles(members: list[str], adjacency: dict[str, list[str]], *,
                       max_cycles: int, max_length: int) -> tuple[list[list[str]], bool]:
    """Bounded enumeration of simple node cycles within one SCC, canonical rotation."""
    member_set = set(members)
    cycles: list[list[str]] = []
    truncated = False
    budget = 200000  # bounded DFS expansions; exceeding it is reported as truncation
    for start in members:  # members sorted; only visit nodes >= start
        stack = [(start, iter([n for n in adjacency.get(start, []) if n in member_set and n >= start]), [start])]
        on_path = {start}
        while stack:
            node, it, path = stack[-1]
            nxt = next(it, None)
            if nxt is None:
                stack.pop()
                on_path.discard(node)
                continue
            if nxt == start:
                cycles.append(list(path))
                if len(cycles) >= max_cycles:
                    return cycles, True
            elif nxt not in on_path:
                budget -= 1
                if budget <= 0:
                    return cycles, True
                if len(path) >= max_length:
                    truncated = True
                    continue
                on_path.add(nxt)
                stack.append((nxt, iter([n for n in adjacency.get(nxt, [])
                                         if n in member_set and n >= start]), path + [nxt]))
    return cycles, truncated


def detect_feedback_structures(
    graph: dict[str, Any], *, relationship_types: Iterable[str] = CAUSAL_RELATIONSHIPS,
    max_cycles: int = 1000, max_cycle_length: int = 12,
) -> dict[str, Any]:
    """Report every cyclic strongly connected component (complete) and bounded cycles.

    Feedback loops are reported as structures in the claim graph; they are not
    resolved, broken, or reduced to a single direction.
    """
    _require_valid(graph)
    for name, value, hi in (("max_cycles", max_cycles, 100000), ("max_cycle_length", max_cycle_length, 64)):
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= hi:
            raise ValueError(f"{name} must be an integer between 1 and {hi}")
    selected, excluded = _selected_edges(graph, relationship_types)
    node_ids = sorted(n["id"] for n in graph["nodes"])
    adjacency: dict[str, list[str]] = {}
    for edge in selected:
        adjacency.setdefault(edge["source"], [])
        if edge["target"] not in adjacency[edge["source"]]:
            adjacency[edge["source"]].append(edge["target"])
    for key in adjacency:
        adjacency[key].sort()
    components = _strongly_connected_components(node_ids, adjacency)
    structures = []
    any_truncated = False
    for members in components:
        member_set = set(members)
        internal = [e for e in selected if e["source"] in member_set and e["target"] in member_set]
        if len(members) == 1 and not internal:
            continue
        node_cycles, truncated = _elementary_cycles(
            members, adjacency, max_cycles=max_cycles, max_length=max_cycle_length)
        any_truncated = any_truncated or truncated
        cycles = []
        for cyc in node_cycles:
            hops = list(zip(cyc, cyc[1:] + cyc[:1]))
            cycles.append({"node_ids": cyc, "length": len(cyc),
                           "edge_ids_per_hop": [sorted(e["id"] for e in internal
                                                       if (e["source"], e["target"]) == hop)
                                                for hop in hops]})
        if len(members) == 1:
            kind = "self_loop"
        elif len(members) == 2:
            kind = "two_cycle_reciprocal_claims"
        else:
            kind = "feedback_loop"
        structures.append({
            "component_id": _stable_id("scc", *members), "kind": kind,
            "node_ids": members, "edge_ids": sorted(e["id"] for e in internal),
            "paper_ids": sorted({e["paper_id"] for e in internal}),
            "cycles": cycles, "cycle_enumeration_truncated": truncated,
            "status": "reported_feedback_structure_not_resolved",
        })
    return {"acyclic": not structures, "feedback_structures": structures,
            "relationship_types": sorted({_text(x).casefold() for x in relationship_types}),
            "considered_edge_count": len(selected),
            "excluded_edge_ids_by_relationship_type": _group_ids(excluded),
            "cycle_enumeration_truncated": any_truncated,
            "completeness": "every cyclic strongly connected component is reported; "
                            "elementary cycle listing is bounded by max_cycles/max_cycle_length"}


def _group_ids(edges: list[dict[str, Any]]) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {}
    for edge in edges:
        grouped.setdefault(edge["relationship_type"], []).append(edge["id"])
    return {k: sorted(v) for k, v in sorted(grouped.items())}


def condense_causal_graph(graph: dict[str, Any], *,
                          relationship_types: Iterable[str] = CAUSAL_RELATIONSHIPS) -> dict[str, Any]:
    """Explicit SCC condensation; every considered edge is accounted for exactly once."""
    _require_valid(graph)
    selected, excluded = _selected_edges(graph, relationship_types)
    adjacency: dict[str, list[str]] = {}
    for edge in selected:
        adjacency.setdefault(edge["source"], []).append(edge["target"])
    for key in adjacency:
        adjacency[key] = sorted(set(adjacency[key]))
    components = _strongly_connected_components(sorted(n["id"] for n in graph["nodes"]), adjacency)
    component_of = {}
    comp_records = []
    for members in components:
        cid = _stable_id("scc", *members)
        for m in members:
            component_of[m] = cid
        comp_records.append({"component_id": cid, "node_ids": members, "internal_edge_ids": []})
    by_id = {c["component_id"]: c for c in comp_records}
    super_edges: dict[tuple[str, str], list[str]] = {}
    for edge in selected:
        a, b = component_of[edge["source"]], component_of[edge["target"]]
        if a == b:
            by_id[a]["internal_edge_ids"].append(edge["id"])
        else:
            super_edges.setdefault((a, b), []).append(edge["id"])
    for c in comp_records:
        c["internal_edge_ids"].sort()
        c["cyclic"] = len(c["node_ids"]) > 1 or bool(c["internal_edge_ids"])
    edges_out = [{"source_component": a, "target_component": b, "edge_ids": sorted(ids)}
                 for (a, b), ids in sorted(super_edges.items())]
    accounted = sum(len(c["internal_edge_ids"]) for c in comp_records) + sum(len(e["edge_ids"]) for e in edges_out)
    if accounted != len(selected):  # pragma: no cover - invariant guard
        raise AssertionError("condensation lost edges")
    return {"status": "explicit_condensation_of_claim_graph",
            "components": sorted(comp_records, key=lambda c: c["component_id"]),
            "component_edges": edges_out, "considered_edge_count": len(selected),
            "accounted_edge_count": accounted,
            "excluded_edge_ids_by_relationship_type": _group_ids(excluded),
            "warning": "Cyclic components are collapsed for DAG-only consumers; the feedback "
                       "edges remain listed under internal_edge_ids and are not resolved."}


def causal_topological_order(graph: dict[str, Any], *, on_cycle: str = "refuse",
                             relationship_types: Iterable[str] = CAUSAL_RELATIONSHIPS) -> dict[str, Any]:
    """Deterministic topological order for DAG-only consumers.

    ``on_cycle='refuse'`` raises :class:`CyclicCausalGraphError` carrying the
    feedback report. ``on_cycle='condense'`` orders the explicit condensation.
    """
    if on_cycle not in {"refuse", "condense"}:
        raise ValueError("on_cycle must be 'refuse' or 'condense'")
    relationship_types = tuple(relationship_types)
    report = detect_feedback_structures(graph, relationship_types=relationship_types)
    if not report["acyclic"] and on_cycle == "refuse":
        raise CyclicCausalGraphError(report)
    condensed = condense_causal_graph(graph, relationship_types=relationship_types)
    indegree = {c["component_id"]: 0 for c in condensed["components"]}
    out: dict[str, list[str]] = {}
    for e in condensed["component_edges"]:
        indegree[e["target_component"]] += 1
        out.setdefault(e["source_component"], []).append(e["target_component"])
    heap = sorted(k for k, v in indegree.items() if v == 0)
    heapq.heapify(heap)
    order = []
    while heap:
        cid = heapq.heappop(heap)
        order.append(cid)
        for nxt in sorted(out.get(cid, [])):
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                heapq.heappush(heap, nxt)
    members = {c["component_id"]: c["node_ids"] for c in condensed["components"]}
    if report["acyclic"]:
        return {"status": "acyclic_topological_order",
                "node_order": [members[c][0] for c in order], "feedback_report": report}
    return {"status": "condensed_topological_order", "component_order": order,
            "condensation": condensed, "feedback_report": report}


# ---------------------------------------------------------------------------
# Mediation and moderation claims
# ---------------------------------------------------------------------------

_MEDIATION_TERMS = re.compile(
    r"\bmediat(?:e|es|ed|ing|ion|or|ors)\b|\bindirect (?:effect|pathway)\b|"
    r"\bproportion mediated\b|\bnatural (?:in)?direct effect\b", re.IGNORECASE)
_MEDIATION_NEGATION = re.compile(
    r"\b(?:did|does|do) not mediate\b|\bnot (?:a )?(?:significant )?mediat\w*\b|"
    r"\bno (?:significant |evidence (?:of|for) (?:a )?|statistically significant )?"
    r"(?:mediation|mediating|indirect effect)\b|\bwas not mediated\b|\bfailed to mediate\b|"
    r"\bnull indirect effect\b|\bnot explained by\b|"
    # DEFECT-3: an intervening adverb ("did not significantly mediate") or a
    # contraction must not defeat the negation.
    r"\b(?:(?:did|does|do|was|were|is|are|has|have|had)\s+not|(?:did|does|do|was|were|is|are|has|have|had)n[\u2019']t"
    r"|failed\s+to|cannot|could\s+not)\s+(?:be\s+)?(?:(?:significantly|statistically|substantially|"
    r"meaningfully|appreciably|materially|independently|further|reliably|detectably)\s+){1,2}"
    r"(?:mediat\w*|explain\w*)\b", re.IGNORECASE)

_MODERATION_TERMS = re.compile(
    r"\bmoderat(?:ed|es|ing|ion|or|ors)\b|"
    # bare "moderate" is usually an adjective ("moderate exercise"); count it only
    # in verbal position after a modal/negation/infinitive marker.
    r"\b(?:may|might|could|would|can|to|not|did not|does not)\s+moderate\b|\beffect modif\w*|\bmodified by\b|\bmodifies\b|"
    r"\binteraction\b|\binteracted with\b|\bdiffered by\b|\bvaried by\b|\bdepend(?:s|ed)? on\b|"
    r"\b(?:stronger|weaker|larger|smaller|greater|attenuated|only) (?:among|in)\b|"
    r"\bheterogeneity (?:by|across)\b|\bsubgroups? defined by\b", re.IGNORECASE)
_MODERATION_NEGATION = re.compile(
    r"\bno (?:significant |evidence (?:of|for) (?:an? )?|statistically significant )?"
    r"(?:effect modification|interaction|moderation|heterogeneity)\b|"
    r"\bnot (?:significantly )?(?:modified|moderated)\b|\b(?:did|does|do) not moderate\b|\bdid not (?:differ|vary|depend)\b|"
    r"\bdoes not (?:differ|vary|depend)\b|\bwas not moderated\b|\bconsistent across\b|"
    r"\bsimilar across\b|"
    # DEFECT-4: intervening adverb or contraction before the negated modification verb.
    r"\b(?:(?:did|does|do|was|were|is|are)\s+not|(?:did|does|do|was|were|is|are)n[\u2019']t|failed\s+to)\s+"
    r"(?:be\s+)?(?:(?:significantly|statistically|substantially|meaningfully|appreciably|materially|"
    r"reliably|detectably)\s+){1,2}(?:moderat\w*|modif\w*|interact\w*|differ\w*|var(?:y|ied|ies)|depend\w*)\b",
    re.IGNORECASE)

# Significance-null markers (DEFECT-3/4). A marker negates the relation only when it is
# attributed to the relation language: the nearest preceding effect reference in the
# same clause is a relation term, the marker is followed closely by a relation term
# ("ruled out mediation"), or the clause is an anaphoric follow-up ("..., but this was
# not significant") of a clause carrying the relation. A marker about another effect
# ("the direct effect became non-significant", "the main effect of sex was not
# significant") or about one subgroup ("non-significant in men") is not a null result
# for the mediation/moderation statement itself.
_SIGNIFICANCE_NULL = re.compile(
    r"\bnon[- ]?significant(?:ly)?\b|\binsignificant\b|\bnot\s+(?:statistically\s+)?significant(?:ly)?\b|"
    r"\bdid\s+not\s+(?:reach|achieve|attain)\s+(?:statistical\s+)?significance\b|"
    r"\bnot\s+(?:statistically\s+)?(?:distinguishable|different)\s+from\s+(?:zero|0|the\s+null|null)\b|"
    r"\b(?:ci|confidence\s+intervals?)\b[^.;]{0,60}?\b(?:included|includes|include|crossed|crosses|cross|spanned|spans|span|"
    r"contained|contains|contain)\s+(?:zero|0|1|one|the\s+null(?:\s+value)?)\b|"
    r"\bruled\s+out\b|\bnull\s+(?:finding|result)s?\b|"
    r"\bp[\s-]*(?:values?\s*)?(?:(?:for|of)\s+(?:the\s+)?(?:interaction|heterogeneity|effect\s+modification|"
    r"indirect\s+effect|mediation)\s*)?(?:=|>|\u2265|>=)\s*0?\.(?:0[5-9]|[1-9])\d*", re.IGNORECASE)
_OTHER_EFFECT_REFERENCE = re.compile(
    r"\bnatural\s+direct\s+effects?\b|\b(?:controlled\s+)?direct\s+(?:effects?|paths?|associations?)\b|"
    r"\btotal\s+effects?\b|\bmain\s+effects?\b|\boverall\s+(?:effects?|associations?)\b|"
    r"\b(?:the|an?|this)\s+association\b", re.IGNORECASE)
# A p-value "for interaction / heterogeneity / effect modification" is itself the
# moderation test, so a non-significant one is a null moderation result.
_INTERACTION_TEST_TERMS = re.compile(
    r"\binteraction\b|\bheterogeneity\b|\beffect\s+modification\b|\bmoderation\b", re.IGNORECASE)
_SUBGROUP_SCOPED_NULL = re.compile(r"^\s*(?:\([^)]*\)\s*)?(?:in|among|for|within)\b", re.IGNORECASE)
_ANAPHORIC_CLAUSE = re.compile(
    r"^\W*(?:and\s+)?(?:this|it|which|that|these|the\s+(?:latter|former|estimate|finding|result|effect))\b",
    re.IGNORECASE)
_NULL_OBJECT_LEAD = re.compile(
    r"\s*(?:(?:any|a|an|the|possible|potential|significant|meaningful|important)\s+){0,2}", re.IGNORECASE)
_SENTENCE_SPLIT = re.compile(r"[.;]\s+|[.;]$")
_CONTRAST_SPLIT = re.compile(r":|\b(?:although|though|but|however|whereas|while|yet)\b", re.IGNORECASE)


def _significance_null_for(value: str, terms: re.Pattern, *,
                           direct_terms: re.Pattern | None = None) -> bool:
    """True when a significance-null marker is attributed to the relation language."""
    for sentence in _SENTENCE_SPLIT.split(value):
        clauses = _CONTRAST_SPLIT.split(sentence)
        for index, clause in enumerate(clauses):
            for marker in _SIGNIFICANCE_NULL.finditer(clause):
                if direct_terms is not None and direct_terms.search(marker.group(0)):
                    return True  # e.g. "p for interaction = 0.40"
                if _SUBGROUP_SCOPED_NULL.search(clause[marker.end():]):
                    continue
                prefix = clause[:marker.start()]
                refs = [(m.end(), "relation") for m in terms.finditer(prefix)]
                refs += [(m.end(), "other") for m in _OTHER_EFFECT_REFERENCE.finditer(prefix)]
                if refs:
                    end = max(r[0] for r in refs)
                    # "natural direct effect" is both a relation term and another effect;
                    # the other-effect reading wins at equal end positions.
                    kinds = {k for e, k in refs if e == end}
                    if kinds == {"relation"}:
                        return True
                    continue
                after = clause[marker.end():]
                lead = _NULL_OBJECT_LEAD.match(after)
                if terms.match(after, lead.end()) and not _OTHER_EFFECT_REFERENCE.match(after, lead.end()):
                    return True  # "ruled out mediation", "non-significant indirect effect"
                if (index > 0 and _ANAPHORIC_CLAUSE.search(clause)
                        and terms.search(clauses[index - 1])):
                    return True
    return False
_ADJUSTMENT_TERMS = r"(?:adjust\w* for|controll?\w* for|account\w* for|confound\w*|covariates?)"


_CLAUSE_SPLIT = re.compile(r"[.;:]|\b(?:although|though|but|however|whereas|while|yet)\b",
                           re.IGNORECASE)


def _hedged_in_clauses_with(value: str, terms: re.Pattern) -> bool:
    """Hedging counts when it is in a clause that carries the relation language.

    A caveat in a separate contrastive clause ("..., although residual confounding
    may exist") is a caveat, not a hedge on the mediation/moderation statement.
    """
    clauses = [c for c in _CLAUSE_SPLIT.split(value) if c and terms.search(c)]
    return any(_hedged_or_negated(c)[0] for c in clauses)


def classify_mediation_text(text: Any) -> dict[str, Any]:
    """Lexical guardrail for mediation language; never upgrades hedged/negated text."""
    value = _text(text)
    _, negated_relationship = _hedged_or_negated(value)
    hedged = _hedged_in_clauses_with(value, _MEDIATION_TERMS)
    significance_null = _significance_null_for(value, _MEDIATION_TERMS, direct_terms=_MEDIATION_TERMS)
    negated = bool(_MEDIATION_NEGATION.search(value)) or significance_null
    has_terms = bool(_MEDIATION_TERMS.search(value))
    if not value:
        label = "no_mediation_language"
    elif negated:
        label = "negated_or_null_mediation"
    elif not has_terms:
        label = "no_mediation_language"
    elif hedged:
        label = "hedged_mediation"
    elif negated_relationship:
        label = "negated_or_null_mediation"
    else:
        label = "explicit_mediation"
    return {"classification": label, "hedged": hedged, "negated": negated or negated_relationship,
            "mediation_terms_present": has_terms,
            "note": "Lexical guardrail only; does not validate the mediation analysis."}


def _moderator_in_adjustment(value: str, moderator: str) -> bool:
    if not moderator:
        return False
    mod = re.escape(moderator)
    return bool(re.search(_ADJUSTMENT_TERMS + r"[^.;]{0,160}\b" + mod + r"\b", value, re.IGNORECASE)
                or re.search(r"\b" + mod + r"\b[^.;]{0,60}\b(?:as )?(?:an? )?(?:confounder|covariate)s?\b",
                             value, re.IGNORECASE)
                # passive voice: "sex was adjusted for", "age and sex were controlled for"
                or re.search(r"\b" + mod + r"\b[^.;]{0,40}\b(?:adjusted|controll?ed|accounted) for\b",
                             value, re.IGNORECASE))


def _moderator_in_modification(value: str, moderator: str) -> bool:
    mod = re.escape(moderator)
    return bool(re.search(
        r"\b(?:moderat\w*|modif\w*|differ\w*|varied|vary|varies|stratif\w*|heterogeneity|"
        r"interact\w*|depend\w*)\s+(?:by|with|on|across|between|according to)\s+"
        r"(?:[\w'-]+\s+){0,3}?" + mod + r"\b", value, re.IGNORECASE)
        or re.search(r"\b" + mod + r"\b\s+(?:(?:was|is|acted as|emerged as)\s+)?(?:an?\s+)?"
                     r"(?:significant\s+|important\s+|significantly\s+|strongly\s+)?(?:(?:may|might|could)\s+)?(?:moderat\w*|modif\w*|interact\w*|"
                     r"effect modifier)", value, re.IGNORECASE))


def classify_moderation_text(text: Any, moderator: str | None = None) -> dict[str, Any]:
    """Lexical guardrail for effect-modification language.

    A moderator mentioned only as an adjustment variable/confounder is classified
    ``confounding_adjustment_not_moderation``.
    """
    value = _text(text)
    hedged = _hedged_in_clauses_with(value, _MODERATION_TERMS)
    significance_null = _significance_null_for(value, _MODERATION_TERMS, direct_terms=_INTERACTION_TEST_TERMS)
    negated = bool(_MODERATION_NEGATION.search(value)) or significance_null
    has_terms = bool(_MODERATION_TERMS.search(value))
    mod = _text(moderator)
    adjustment = _moderator_in_adjustment(value, mod) if mod else bool(
        re.search(_ADJUSTMENT_TERMS, value, re.IGNORECASE))
    tied = _moderator_in_modification(value, mod) if mod else has_terms
    if not value:
        label = "no_moderation_language"
    elif negated:
        label = "negated_or_null_moderation"
    elif adjustment and not (has_terms and tied):
        label = "confounding_adjustment_not_moderation"
    elif not has_terms:
        label = "no_moderation_language"
    elif mod and not tied:
        label = "moderation_language_not_tied_to_moderator"
    elif hedged:
        label = "hedged_moderation"
    else:
        label = "explicit_moderation"
    return {"classification": label, "hedged": hedged, "negated": negated,
            "moderation_terms_present": has_terms, "adjustment_mention": adjustment,
            "note": "Lexical guardrail only; does not validate the interaction analysis."}


def _mask_entities(text: str, labels: Iterable[str]) -> str:
    """Replace entity labels with a neutral token before lexical classification.

    Entity names can contain the very vocabulary the guardrail looks for (e.g. an
    entity called "inflammatory mediators" or "drug interaction score"); the
    relation language must come from the claim text, not from the labels.
    """
    value = _text(text)
    for label in sorted({_text(x) for x in labels if _text(x)}, key=len, reverse=True):
        value = re.sub(r"(?<!\w)" + re.escape(label) + r"(?!\w)", " ENTITY ", value,
                       flags=re.IGNORECASE)
    return _text(value)


_MEDIATOR_TOKEN = "MEDIATORENTITY"
_MEDIATION_HEAD = re.compile(
    r"\b(?:mediat\w*|indirect\s+(?:effects?|pathways?|paths?|associations?)|proportion\s+mediated)\b",
    re.IGNORECASE)
_MEDIATOR_REFERENCE_NEGATOR = re.compile(
    r"\b(?:not|nor|neither|rather\s+than|instead\s+of|except|other\s+than|apart\s+from|"
    r"independent(?:ly)?\s+of|beyond)\b", re.IGNORECASE)


def _mask_roles(text: str, roles: Iterable[tuple[str, str]]) -> str:
    """Replace each entity label with its role token, longest label first."""
    value = _text(text)
    for label, token in sorted(((_text(l), t) for l, t in roles if _text(l)),
                               key=lambda item: len(item[0]), reverse=True):
        value = re.sub(r"(?<!\w)" + re.escape(label) + r"(?!\w)", f" {token} ", value,
                       flags=re.IGNORECASE)
    return _text(value)


def _mediator_in_mediation(quote: str, exposure: str, mediator: str, outcome: str) -> bool:
    """True when the quoted mediation language is about the record's mediator.

    Mirrors :func:`_moderator_in_modification` (DEFECT-5): the mediator must be the
    object of the mediation phrase ("mediated by / through / via M", "indirect effect
    ... via M", "the mediating role of M") or its subject ("M mediated", "M acted as a
    mediator") in the same clause; a mention elsewhere in the quote, or a negated
    reference ("mediated by income, not by M"), does not tie the statement to M.
    """
    value = _mask_roles(quote, ((mediator, _MEDIATOR_TOKEN), (exposure, "ENTITY"),
                                (outcome, "ENTITY")))
    med = _MEDIATOR_TOKEN
    for clause in re.split(r"[.;:]", value):
        for head in _MEDIATION_HEAD.finditer(clause):
            tail = clause[head.end():]
            obj = re.match(r"\s+(?:[\w'%()-]+\s+){0,6}?(?:by|through|via|of|in|from)\s+"
                           r"(?:the\s+|a\s+|an\s+)?(?:[\w'-]+\s+){0,3}?" + med + r"\b",
                           tail, re.IGNORECASE)
            if obj and not _MEDIATOR_REFERENCE_NEGATOR.search(obj.group(0)) and "," not in obj.group(0):
                return True
        subject = re.search(med + r"\s+(?:(?:was|is|were|acted\s+as|emerged\s+as|served\s+as|"
                                  r"functioned\s+as)\s+)?(?:an?\s+|the\s+)?(?:(?:significant|important|"
                                  r"partial|full|key|major|significantly|partially|partly|fully|"
                                  r"largely|substantially)\s+){0,2}(?:mediat\w*)\b", clause, re.IGNORECASE)
        if subject and not re.search(r"\b(?:not|nor|rather\s+than|instead\s+of)\s+(?:\w+\s+){0,2}" + med
                                     + r"\b", clause, re.IGNORECASE):
            return True
    return False


def _structural_quote_source_check(record: dict[str, Any],
                                   source_texts: dict[str, str] | None) -> str | None:
    """Verify a structural record's quote against supplied source text (DEFECT-6).

    Reuses the proposition pipeline's exact-quotation check
    (:func:`causal_propositions.validate_source_span`). ``None`` when no sources
    were supplied (caller-verified input, the documented contract); a hard reason
    when the cited source is present but lacks the quote; a soft reason when
    sources were supplied but not for this record's evidence id.
    """
    if source_texts is None:
        return None
    quote = _text(record.get("exact_quote"))
    evidence_id = _text(record.get("evidence_id"))
    if not quote or not evidence_id:
        return None  # already a hard provenance failure
    if not isinstance(source_texts, dict) or evidence_id not in source_texts:
        return "structural_quote_unverified"
    source = source_texts[evidence_id]
    if not isinstance(source, str):
        return "structural_quote_not_found_in_source"
    raw_quote = record["exact_quote"] if isinstance(record.get("exact_quote"), str) else quote
    span = SourceSpan(paper_id=_text(record.get("paper_id")) or "structural-claim",
                      source_field=evidence_id, quote=raw_quote)
    if not validate_source_span(span, source)["valid"]:
        return "structural_quote_not_found_in_source"
    return None


def _record_provenance_ok(record: dict[str, Any]) -> bool:
    return bool(_text(record.get("exact_quote")) and _text(record.get("evidence_id"))
                and re.fullmatch(r"[0-9a-fA-F]{64}", _text(record.get("source_sha256"))))


def _leg(graph_edges: list[dict], a: str | None, b: str | None, temporal: dict[str, dict]) -> dict[str, Any]:
    if a is None or b is None:
        return {"status": "missing", "edge_ids": [], "temporally_supported_edge_ids": []}
    forward = [e for e in graph_edges if (e["source"], e["target"]) == (a, b)]
    causal = sorted(e["id"] for e in forward if e["relationship_type"] in CAUSAL_RELATIONSHIPS)
    reverse = [e for e in graph_edges if (e["source"], e["target"]) == (b, a)
               and e["relationship_type"] in CAUSAL_RELATIONSHIPS]
    supported = sorted(i for i in causal if temporal[i]["directional_support"])
    if causal:
        status = "causal_leg_present"
    elif forward:
        status = "non_causal_only"
    elif reverse:
        status = "reversed_only"
    else:
        status = "missing"
    return {"status": status, "edge_ids": causal,
            "non_causal_edge_ids": sorted(e["id"] for e in forward if e["id"] not in causal),
            "reverse_edge_ids": sorted(e["id"] for e in reverse),
            "temporally_supported_edge_ids": supported,
            "claim_ids": sorted({e["claim_id"] for e in forward if e["id"] in causal})}


def validate_mediation_claim(record: Any, graph: dict[str, Any], *,
                             source_texts: dict[str, str] | None = None,
                             _temporal: dict[str, dict] | None = None) -> dict[str, Any]:
    """Validate an explicit X -> M -> Y mediation claim against the claim graph.

    Requirements (all reported, fail closed): reviewed provenance; explicit,
    unhedged, non-negated mediation analysis language; distinct entities; reviewed
    causal evidence for X->M and M->Y; temporal ordering support for both legs.
    Two edges without the explicit mediation claim never yield a mediation result.
    """
    _require_valid(graph)
    temporal = _temporal or {e["id"]: assess_edge_temporal_support(e, source_texts=source_texts)
                             for e in graph["edges"]}
    if not isinstance(record, dict):
        return {"claim_kind": "mediation", "status": "rejected", "reasons": ["structural_claim_not_object"]}
    claim_id = _text(record.get("claim_id") or record.get("proposition_id"))
    out = {"claim_kind": "mediation", "claim_id": claim_id,
           "exposure": _text(record.get("exposure")), "mediator": _text(record.get("mediator")),
           "outcome": _text(record.get("outcome"))}
    hard, soft = [], []
    if _text(record.get("claim_kind")).casefold() != "mediation":
        hard.append("claim_kind_not_mediation")
    keys = [_entity_key(out[k]) for k in ("exposure", "mediator", "outcome")]
    if not claim_id:
        hard.append("structural_claim_id_missing")
    if not all(keys):
        hard.append("mediation_entities_missing")
    elif len(set(keys)) != 3:
        hard.append("mediation_entities_not_distinct")
    if not _record_provenance_ok(record):
        hard.append("missing_entity_or_source_provenance")
    if not _reviewed_claim(record):
        hard.append("not_eligible_gatekeeper_review")
    source_check = _structural_quote_source_check(record, source_texts)
    if source_check == "structural_quote_not_found_in_source":
        hard.append(source_check)
    elif source_check:
        soft.append(source_check)
    language = classify_mediation_text(_mask_entities(
        record.get("exact_quote"), (out["exposure"], out["mediator"], out["outcome"])))
    if language["classification"] == "hedged_mediation":
        hard.append("mediation_language_hedged")
    elif language["classification"] == "negated_or_null_mediation":
        hard.append("mediation_language_negated_or_null")
    elif language["classification"] == "no_mediation_language":
        hard.append("explicit_mediation_analysis_claim_missing")
    if out["mediator"] and not re.search(r"(?<!\w)" + re.escape(out["mediator"]) + r"(?!\w)",
                                         _text(record.get("exact_quote")), re.IGNORECASE):
        # Generic "the effect was mediated" text cannot be attached to an arbitrary
        # mediator node; the quoted analysis must name the mediator it reports.
        hard.append("mediation_quote_does_not_name_mediator")
    elif out["mediator"] and language["classification"] == "explicit_mediation" and not \
            _mediator_in_mediation(_text(record.get("exact_quote")), out["exposure"],
                                   out["mediator"], out["outcome"]):
        # Naming the mediator somewhere is not enough: the mediation statement itself
        # must be about it (DEFECT-5).
        hard.append("mediation_statement_not_tied_to_mediator")
    _, by_key = _edges_by_key(graph)
    x, m, y = (by_key.get(k) if k else None for k in keys)
    legs = {"exposure_to_mediator": _leg(graph["edges"], x, m, temporal),
            "mediator_to_outcome": _leg(graph["edges"], m, y, temporal)}
    for name, leg in legs.items():
        if leg["status"] == "missing":
            soft.append(f"{name}_leg_missing")
        elif leg["status"] == "non_causal_only":
            soft.append(f"{name}_leg_not_causal")
        elif leg["status"] == "reversed_only":
            soft.append(f"{name}_leg_reversed")
        elif not leg["temporally_supported_edge_ids"]:
            soft.append(f"{name}_leg_temporal_order_unverified")
    declared = record.get("leg_claim_ids")
    if declared is not None:
        if not isinstance(declared, dict):
            hard.append("declared_leg_claim_ids_invalid")
        else:
            for name, leg in legs.items():
                want = declared.get(name)
                if want is not None and _text(want) not in leg.get("claim_ids", []):
                    soft.append(f"declared_{name}_leg_claim_not_found")
    if hard:
        status = "rejected"
    elif soft:
        status = "mediation_claim_incomplete"
    else:
        status = "mediation_supported_at_claim_level"
    return {**out, "status": status, "reasons": sorted(set(hard + soft)),
            "language": language, "legs": legs,
            "evidence_id": _text(record.get("evidence_id")),
            "exact_quote": _text(record.get("exact_quote")),
            "warning": "Claim-level consistency only; mediation identification assumptions "
                       "(no unmeasured exposure-mediator, mediator-outcome or exposure-induced "
                       "confounding) are not assessed."}


def validate_moderation_claim(record: Any, graph: dict[str, Any], *,
                              source_texts: dict[str, str] | None = None,
                              _temporal: dict[str, dict] | None = None) -> dict[str, Any]:
    """Validate an explicit effect-modification claim (X -> Y differs by Z)."""
    _require_valid(graph)
    temporal = _temporal or {e["id"]: assess_edge_temporal_support(e, source_texts=source_texts)
                             for e in graph["edges"]}
    if not isinstance(record, dict):
        return {"claim_kind": "moderation", "status": "rejected", "reasons": ["structural_claim_not_object"]}
    claim_id = _text(record.get("claim_id") or record.get("proposition_id"))
    out = {"claim_kind": "moderation", "claim_id": claim_id,
           "exposure": _text(record.get("exposure")), "moderator": _text(record.get("moderator")),
           "outcome": _text(record.get("outcome"))}
    hard, soft, caveats = [], [], []
    if _text(record.get("claim_kind")).casefold() != "moderation":
        hard.append("claim_kind_not_moderation")
    keys = [_entity_key(out[k]) for k in ("exposure", "moderator", "outcome")]
    if not claim_id:
        hard.append("structural_claim_id_missing")
    if not all(keys):
        hard.append("moderation_entities_missing")
    elif len(set(keys)) != 3:
        hard.append("moderation_entities_not_distinct")
    if not _record_provenance_ok(record):
        hard.append("missing_entity_or_source_provenance")
    if not _reviewed_claim(record):
        hard.append("not_eligible_gatekeeper_review")
    source_check = _structural_quote_source_check(record, source_texts)
    if source_check == "structural_quote_not_found_in_source":
        hard.append(source_check)
    elif source_check:
        soft.append(source_check)
    language = classify_moderation_text(_mask_entities(
        record.get("exact_quote"), (out["exposure"], out["outcome"])), out["moderator"])
    reason_for = {
        "hedged_moderation": "moderation_language_hedged",
        "negated_or_null_moderation": "moderation_language_negated_or_null",
        "confounding_adjustment_not_moderation": "moderator_text_describes_confounding_adjustment",
        "no_moderation_language": "explicit_moderation_claim_missing",
        "moderation_language_not_tied_to_moderator": "moderation_language_not_tied_to_moderator",
    }
    if language["classification"] in reason_for:
        hard.append(reason_for[language["classification"]])
    _, by_key = _edges_by_key(graph)
    x, z, y = (by_key.get(k) if k else None for k in keys)
    base = [e for e in graph["edges"] if x and y and (e["source"], e["target"]) == (x, y)
            and e["relationship_type"] != "null_no_effect"]
    null_base = [e for e in graph["edges"] if x and y and (e["source"], e["target"]) == (x, y)
                 and e["relationship_type"] == "null_no_effect"]
    if not base and not null_base:
        soft.append("exposure_outcome_base_relation_missing")
    if null_base and not base:
        caveats.append("overall_null_relation_with_subgroup_difference_claim")
    causal_base = any(e["relationship_type"] in CAUSAL_RELATIONSHIPS for e in base)
    if x and z and y and any((e["source"], e["target"]) == (x, z) for e in graph["edges"]
                             if e["relationship_type"] in CAUSAL_RELATIONSHIPS) and any(
            (e["source"], e["target"]) == (z, y) for e in graph["edges"]
            if e["relationship_type"] in CAUSAL_RELATIONSHIPS):
        caveats.append("moderator_also_lies_on_claimed_causal_path_possible_mediator")
    if hard:
        status = "rejected"
    elif soft:
        status = "moderation_claim_incomplete"
    else:
        status = "moderation_supported_at_claim_level"
    return {**out, "status": status, "reasons": sorted(set(hard + soft)), "caveats": caveats,
            "language": language,
            "moderated_relationship_class": "causal" if causal_base else (
                "non_causal" if base or null_base else "none"),
            "base_edge_ids": sorted(e["id"] for e in base + null_base),
            "evidence_id": _text(record.get("evidence_id")),
            "exact_quote": _text(record.get("exact_quote")),
            "warning": "Effect modification is scale-dependent and is not interpreted as causal "
                       "interaction; a moderated association remains an association."}


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def analyze_causal_structure(
    graph: dict[str, Any], *, structural_claims: Iterable[Any] = (),
    source_texts: dict[str, str] | None = None,
    max_cycles: int = 1000, max_cycle_length: int = 12,
) -> dict[str, Any]:
    """Single deterministic report: temporal support, direction conflicts, cycles,
    condensation and structural (mediation/moderation) claim validation.

    Invalid graphs raise ``ValueError`` (fail closed). Results are invariant to the
    order of edges and structural claims. Every graph edge appears in
    ``temporal_assessments`` and in ``edge_accounting``.
    """
    _require_valid(graph)
    temporal = {e["id"]: assess_edge_temporal_support(e, source_texts=source_texts)
                for e in graph["edges"]}
    feedback = detect_feedback_structures(graph, max_cycles=max_cycles,
                                          max_cycle_length=max_cycle_length)
    condensation = condense_causal_graph(graph)
    raw = list(structural_claims or [])
    by_id: dict[str, list[str]] = {}
    for item in raw:
        if isinstance(item, dict):
            cid = _text(item.get("claim_id") or item.get("proposition_id"))
            by_id.setdefault(cid, []).append(_canonical(item))
    mediation, moderation, rejected = [], [], []
    seen: set[str] = set()
    for item in sorted(raw, key=_canonical):
        if not isinstance(item, dict):
            rejected.append({"claim_id": "", "status": "rejected", "reasons": ["structural_claim_not_object"]})
            continue
        cid = _text(item.get("claim_id") or item.get("proposition_id"))
        canonical = _canonical(item)
        if len(set(by_id.get(cid, []))) > 1:
            rejected.append({"claim_id": cid, "status": "rejected",
                             "reasons": ["duplicate_structural_claim_id_conflicting_content"]})
            continue
        if canonical in seen:
            continue  # exact duplicate record: idempotent
        seen.add(canonical)
        kind = _text(item.get("claim_kind")).casefold()
        if kind == "mediation":
            mediation.append(validate_mediation_claim(item, graph, source_texts=source_texts,
                                                      _temporal=temporal))
        elif kind == "moderation":
            moderation.append(validate_moderation_claim(item, graph, source_texts=source_texts,
                                                       _temporal=temporal))
        else:
            rejected.append({"claim_id": cid, "status": "rejected",
                             "reasons": ["unknown_structural_claim_kind"]})
    key = lambda r: (r.get("claim_id") or "", _canonical(r))
    status_counts: dict[str, int] = {}
    for row in temporal.values():
        status_counts[row["status"]] = status_counts.get(row["status"], 0) + 1
    return {
        "schema_version": SCHEMA_VERSION,
        "graph_schema_version": graph.get("schema_version"),
        "temporal_assessments": [temporal[k] for k in sorted(temporal)],
        "temporal_status_counts": dict(sorted(status_counts.items())),
        "direction_conflicts": detect_direction_conflicts(graph),
        "feedback": feedback,
        "condensation": condensation,
        "mediation_claims": sorted(mediation, key=key),
        "moderation_claims": sorted(moderation, key=key),
        "rejected_structural_claims": sorted(rejected, key=key),
        "edge_accounting": {
            "graph_edge_count": len(graph["edges"]),
            "temporally_assessed_edge_count": len(temporal),
            "condensation_accounted_edge_count": condensation["accounted_edge_count"]
                + sum(len(v) for v in condensation["excluded_edge_ids_by_relationship_type"].values()),
            "edges_dropped": len(graph["edges"]) - len(temporal),
        },
        "limitations": [
            "Claim-level representation and consistency checks; not causal inference or effect estimation.",
            "Temporal class is derived from reported study-design labels; precedence is necessary, not sufficient.",
            "Mediation/moderation checks are lexical and structural; identification assumptions are not assessed.",
            "Feedback structures are reported, not solved; no equilibrium or dynamic analysis is performed.",
            "Entity identity uses exact normalized labels; synonym-split cycles or legs can be missed.",
        ],
    }
