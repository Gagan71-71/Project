"""Evidence-grounded causal graph projection.

This module creates a deterministic graph *projection* from already adjudicated
propositions. It is not a causal discovery algorithm and never infers edges from
co-occurring keywords. Every edge retains its source-paper and quotation lineage.
"""
from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass
import hashlib
import json
import re
from typing import Any, Iterable

SCHEMA_VERSION = "causal-evidence-graph-v1"
CAUSAL_RELATIONSHIPS = frozenset({"direct_causal", "empirical_effect"})
NON_CAUSAL_RELATIONSHIPS = frozenset({
    "association_correlation", "null_no_effect", "hypothesis_speculation",
    "reverse_direction", "insufficient_or_ambiguous",
})


def _text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _entity_key(value: str) -> str:
    # Conservative identity: normalize case/whitespace only. No fuzzy synonym merge.
    return _text(value).casefold()


def _stable_id(prefix: str, *parts: str) -> str:
    payload = "\x1f".join(parts).encode("utf-8")
    return prefix + "_" + hashlib.sha256(payload).hexdigest()[:24]


def _reviewed_claim(claim: dict[str, Any]) -> bool:
    if claim.get("gatekeeper_status") != "model_adjudicated_not_expert_validated":
        return False
    assessment = claim.get("gatekeeper_assessment")
    if not isinstance(assessment, dict):
        return False
    return not any(assessment.get(flag) is True for flag in (
        "hedging_detected", "negation_detected", "reverse_direction_detected"
    ))


def build_causal_graph(
    claims: Iterable[dict[str, Any]], *, paper_id: str,
    source_sha256: str | None = None, study_design: str | None = None,
) -> dict[str, Any]:
    """Build a deterministic graph from reviewed claims with exact evidence lineage.

    Association/null/hypothesis records are retained as non-causal edge types but
    are excluded from directed causal traversal by default. Pending, failed,
    unreviewed, hedged, negated, reverse-ambiguous and ungrounded claims are omitted.

    ``study_design`` (paper-level, e.g. from the quote-validated Global Anchor) and a
    per-claim ``study_design`` / ``temporal_evidence`` are carried onto edges verbatim
    so that :mod:`causal_structure` can assess temporal ordering. Missing design
    metadata is recorded as ``"unknown"``; it is never inferred.
    """
    if not _text(paper_id):
        raise ValueError("paper_id is required")
    nodes: dict[str, dict[str, Any]] = {}
    edges: dict[str, dict[str, Any]] = {}
    rejected: list[dict[str, str]] = []
    for index, claim in enumerate(claims or []):
        if not isinstance(claim, dict):
            rejected.append({"index": str(index), "reason": "claim_not_object"})
            continue
        cause, effect = _text(claim.get("cause")), _text(claim.get("effect"))
        quote = _text(claim.get("exact_quote"))
        evidence_id = _text(claim.get("evidence_id"))
        relationship = _text(claim.get("relationship_type")).casefold()
        claim_source_hash = _text(claim.get("source_sha256") or source_sha256)
        if (not cause or not effect or not quote or not evidence_id
                or not re.fullmatch(r"[0-9a-fA-F]{64}", claim_source_hash)):
            rejected.append({"index": str(index), "reason": "missing_entity_or_source_provenance"})
            continue
        if not _reviewed_claim(claim):
            rejected.append({"index": str(index), "reason": "not_eligible_gatekeeper_review"})
            continue
        if relationship not in CAUSAL_RELATIONSHIPS | NON_CAUSAL_RELATIONSHIPS:
            rejected.append({"index": str(index), "reason": "unknown_relationship_type"})
            continue
        cause_key, effect_key = _entity_key(cause), _entity_key(effect)
        if not cause_key or not effect_key:
            rejected.append({"index": str(index), "reason": "empty_entity"})
            continue
        cause_id = _stable_id("entity", cause_key)
        effect_id = _stable_id("entity", effect_key)
        nodes.setdefault(cause_id, {"id": cause_id, "label": cause, "normalized_key": cause_key})
        nodes.setdefault(effect_id, {"id": effect_id, "label": effect, "normalized_key": effect_key})
        claim_id = _text(claim.get("proposition_id") or claim.get("claim_id") or str(index))
        edge_id = _stable_id("edge", _text(paper_id), claim_id, evidence_id, quote)
        edges[edge_id] = {
            "id": edge_id, "source": cause_id, "target": effect_id,
            "relationship_type": relationship,
            "edge_class": "causal" if relationship in CAUSAL_RELATIONSHIPS else "non_causal",
            "claim_id": claim_id, "paper_id": _text(paper_id),
            "evidence_id": evidence_id, "exact_quote": quote,
            "page": claim.get("page"), "section": claim.get("section"),
            "source_sha256": claim_source_hash,
            "evidence_tier": claim.get("evidence_tier") or "unassessed",
            "gatekeeper_status": claim.get("gatekeeper_status"),
            # Context provenance (causal-source-context-v1); None for callers without a packet.
            "context_packet_id": claim.get("context_packet_id"),
            "target_relationships": list((claim.get("relationship_match") or {}).get("relationships") or []),
            "relationship_match_status": (claim.get("relationship_match") or {}).get("status"),
            "evidence_role": claim.get("evidence_role"),
            "design_category": claim.get("design_category"),
            "claim_context_classification": (claim.get("claim_context") or {}).get("classification"),
            "gatekeeper_assessment": dict(claim.get("gatekeeper_assessment") or {}),
            "caveats": list(claim.get("caveats") or []),
            "population": claim.get("population") or "unknown",
            "timeframe": claim.get("timeframe") or "unknown",
            "study_design": _text(claim.get("study_design") or study_design) or "unknown",
            "temporal_evidence": dict(claim["temporal_evidence"])
                if isinstance(claim.get("temporal_evidence"), dict) else None,
            "effect_measure": claim.get("effect_measure") or None,
            "effect_estimate": claim.get("effect_estimate") if isinstance(
                claim.get("effect_estimate"), (int, float)) else None,
            "confidence_interval": claim.get("confidence_interval")
                if isinstance(claim.get("confidence_interval"), (list, tuple)) else None,
        }
    return {
        "schema_version": SCHEMA_VERSION,
        "paper_id": _text(paper_id),
        "source_sha256": source_sha256,
        "nodes": sorted(nodes.values(), key=lambda x: x["id"]),
        "edges": sorted(edges.values(), key=lambda x: x["id"]),
        "rejected_claims": rejected,
        "limitations": [
            "Graph edges are projections of model-adjudicated claims, not proof of causality.",
            "Entity identity uses conservative case/whitespace normalization; aliases are not merged.",
            "Non-causal relationships are stored separately and excluded from causal traversal.",
            "Temporal ordering and effect estimates are retained only when explicitly supplied.",
        ],
    }


def validate_graph(graph: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(graph, dict) or graph.get("schema_version") != SCHEMA_VERSION:
        return {"valid": False, "errors": ["unsupported_graph_schema"]}
    nodes, edges = graph.get("nodes"), graph.get("edges")
    if not isinstance(nodes, list) or not isinstance(edges, list):
        return {"valid": False, "errors": ["nodes_and_edges_must_be_lists"]}
    ids = {n.get("id") for n in nodes if isinstance(n, dict)}
    errors = []
    if len(ids) != len(nodes):
        errors.append("duplicate_or_invalid_node_ids")
    edge_ids = set()
    for edge in edges:
        if not isinstance(edge, dict):
            errors.append("edge_not_object")
            continue
        if edge.get("id") in edge_ids:
            errors.append("duplicate_edge_id")
        edge_ids.add(edge.get("id"))
        if edge.get("source") not in ids or edge.get("target") not in ids:
            errors.append("edge_endpoint_missing")
        if not edge.get("paper_id") or not edge.get("evidence_id") or not edge.get("exact_quote"):
            errors.append("edge_missing_provenance")
        if not re.fullmatch(r"[0-9a-fA-F]{64}", str(edge.get("source_sha256") or "")):
            errors.append("edge_source_hash_invalid")
        expected = "causal" if edge.get("relationship_type") in CAUSAL_RELATIONSHIPS else "non_causal"
        if edge.get("edge_class") != expected:
            errors.append("edge_class_relationship_mismatch")
    return {"valid": not errors, "errors": sorted(set(errors)),
            "node_count": len(nodes), "edge_count": len(edges)}


def graph_to_json(graph: dict[str, Any]) -> str:
    result = validate_graph(graph)
    if not result["valid"]:
        raise ValueError("invalid causal graph: " + ", ".join(result["errors"]))
    return json.dumps(graph, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def graph_from_json(payload: str) -> dict[str, Any]:
    graph = json.loads(payload)
    result = validate_graph(graph)
    if not result["valid"]:
        raise ValueError("invalid causal graph: " + ", ".join(result["errors"]))
    return graph


def find_causal_paths(
    graph: dict[str, Any], start_entity: str, end_entity: str, *,
    max_hops: int = 3, relationship_types: Iterable[str] = CAUSAL_RELATIONSHIPS,
    max_paths: int = 100,
) -> list[dict[str, Any]]:
    """Return directed evidence paths; associations are excluded unless explicitly requested."""
    validation = validate_graph(graph)
    if not validation["valid"]:
        raise ValueError("invalid causal graph: " + ", ".join(validation["errors"]))
    if isinstance(max_hops, bool) or not isinstance(max_hops, int) or not 1 <= max_hops <= 8:
        raise ValueError("max_hops must be an integer between 1 and 8")
    if isinstance(max_paths, bool) or not isinstance(max_paths, int) or not 1 <= max_paths <= 1000:
        raise ValueError("max_paths must be an integer between 1 and 1000")
    wanted = {_text(x).casefold() for x in relationship_types}
    by_key = {n["normalized_key"]: n["id"] for n in graph["nodes"]}
    start = by_key.get(_entity_key(start_entity))
    target = by_key.get(_entity_key(end_entity))
    if not start or not target:
        return []
    adjacency: dict[str, list[dict[str, Any]]] = {}
    for edge in graph["edges"]:
        if edge["relationship_type"] in wanted:
            adjacency.setdefault(edge["source"], []).append(edge)
    paths, queue = [], deque([(start, [], {start})])
    while queue:
        node, path, visited = queue.popleft()
        if len(path) >= max_hops:
            continue
        for edge in adjacency.get(node, []):
            nxt = edge["target"]
            if nxt in visited:
                continue
            next_path = path + [edge]
            if nxt == target:
                paths.append({"nodes": [start] + [e["target"] for e in next_path],
                              "edges": next_path, "hop_count": len(next_path)})
                if len(paths) >= max_paths:
                    return paths
            else:
                queue.append((nxt, next_path, visited | {nxt}))
    return paths



def merge_causal_graphs(graphs: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Merge per-paper graph projections without dropping edge-level provenance."""
    nodes: dict[str, dict[str, Any]] = {}
    edges: dict[str, dict[str, Any]] = {}
    rejected: list[dict[str, str]] = []
    for index, graph in enumerate(graphs or []):
        check = validate_graph(graph)
        if not check["valid"]:
            rejected.append({"graph_index": str(index), "reason": "invalid_graph:" + ",".join(check["errors"])})
            continue
        for node in graph["nodes"]:
            existing = nodes.get(node["id"])
            if existing and existing["normalized_key"] != node["normalized_key"]:
                rejected.append({"graph_index": str(index), "reason": "entity_id_collision"})
                continue
            nodes[node["id"]] = existing or dict(node)
        for edge in graph["edges"]:
            existing = edges.get(edge["id"])
            if existing and existing != edge:
                rejected.append({"graph_index": str(index), "reason": "edge_id_collision"})
                continue
            edges[edge["id"]] = existing or dict(edge)
        rejected.extend({"graph_index": str(index), **item} for item in graph.get("rejected_claims", []))
    merged = {
        "schema_version": SCHEMA_VERSION, "paper_id": "multi-paper",
        "source_sha256": None,
        "nodes": sorted(nodes.values(), key=lambda x: x["id"]),
        "edges": sorted(edges.values(), key=lambda x: x["id"]),
        "rejected_claims": rejected,
        "limitations": [
            "Merged graph combines evidence projections; it does not establish cross-paper causal validity.",
            "Every edge retains its own paper and source provenance.",
            "Entity identity is exact normalized-label matching, not ontology-backed alias resolution.",
        ],
    }
    check = validate_graph(merged)
    if not check["valid"]:
        raise ValueError("merged graph failed validation: " + ", ".join(check["errors"]))
    return merged
