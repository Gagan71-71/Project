from sycophancy_search.causal_graph import (
    build_causal_graph, find_causal_paths, graph_from_json, graph_to_json, validate_graph,
)


def claim(**overrides):
    base = {
        "proposition_id": "claim-1", "cause": "caffeine", "effect": "sleep disruption",
        "relationship_type": "direct_causal", "evidence_tier": "tier_2_strong_empirical",
        "evidence_id": "page-2", "exact_quote": "Caffeine exposure disrupted sleep.",
        "page": 2, "section": "results", "source_sha256": "a" * 64,
        "gatekeeper_status": "model_adjudicated_not_expert_validated",
        "gatekeeper_assessment": {
            "hedging_detected": False, "negation_detected": False,
            "reverse_direction_detected": False,
        },
    }
    return {**base, **overrides}


def test_graph_projection_preserves_evidence_provenance_and_is_deterministic():
    claims = [claim()]
    first = build_causal_graph(claims, paper_id="doi:10.1000/a", source_sha256="b" * 64)
    second = build_causal_graph(claims, paper_id="doi:10.1000/a", source_sha256="b" * 64)
    assert first == second
    assert validate_graph(first)["valid"]
    edge = first["edges"][0]
    assert edge["exact_quote"] == claims[0]["exact_quote"]
    assert edge["evidence_id"] == "page-2"
    assert edge["paper_id"] == "doi:10.1000/a"
    assert edge["source_sha256"] == "a" * 64


def test_pending_unreviewed_hedged_negated_and_reverse_ambiguous_claims_are_rejected():
    variants = [
        claim(gatekeeper_status="pending_or_failed"),
        claim(gatekeeper_status="not_reviewed"),
        claim(gatekeeper_assessment={"hedging_detected": True}),
        claim(gatekeeper_assessment={"negation_detected": True}),
        claim(gatekeeper_assessment={"reverse_direction_detected": True}),
    ]
    graph = build_causal_graph(variants, paper_id="paper-1")
    assert graph["edges"] == []
    assert len(graph["rejected_claims"]) == len(variants)


def test_association_is_stored_but_not_treated_as_causal_path():
    graph = build_causal_graph([
        claim(proposition_id="assoc", relationship_type="association_correlation")
    ], paper_id="paper-1")
    assert graph["edges"][0]["edge_class"] == "non_causal"
    assert find_causal_paths(graph, "caffeine", "sleep disruption") == []
    assert len(find_causal_paths(
        graph, "caffeine", "sleep disruption",
        relationship_types={"association_correlation"},
    )) == 1


def test_multihop_paths_preserve_direction_and_claim_evidence():
    graph = build_causal_graph([
        claim(proposition_id="a", cause="caffeine", effect="adenosine receptor activity",
              exact_quote="Caffeine blocks adenosine receptors.", evidence_id="p1"),
        claim(proposition_id="b", cause="adenosine receptor activity", effect="sleep disruption",
              exact_quote="Adenosine signaling regulates sleep.", evidence_id="p2"),
    ], paper_id="paper-1")
    paths = find_causal_paths(graph, "caffeine", "sleep disruption", max_hops=2)
    assert len(paths) == 1
    assert paths[0]["hop_count"] == 2
    assert [e["evidence_id"] for e in paths[0]["edges"]] == ["p1", "p2"]


def test_graph_round_trip_is_stable_and_validated():
    graph = build_causal_graph([claim()], paper_id="paper-1")
    encoded = graph_to_json(graph)
    assert graph_from_json(encoded) == graph
    assert graph_to_json(graph_from_json(encoded)) == encoded


def test_invalid_hop_bounds_and_graph_schema_fail_closed():
    graph = build_causal_graph([claim()], paper_id="paper-1")
    for value in (0, 9, True, 1.5):
        try:
            find_causal_paths(graph, "caffeine", "sleep disruption", max_hops=value)
        except ValueError:
            pass
        else:
            raise AssertionError(f"invalid max_hops accepted: {value}")
    assert validate_graph({"schema_version": "old", "nodes": [], "edges": []})["valid"] is False


def test_missing_source_lineage_is_rejected():
    graph = build_causal_graph([claim(evidence_id="", exact_quote="")], paper_id="paper-1")
    assert graph["edges"] == []
    assert graph["rejected_claims"][0]["reason"] == "missing_entity_or_source_provenance"


def test_missing_source_hash_is_rejected_even_when_quote_and_evidence_id_exist():
    graph = build_causal_graph([claim(source_sha256="")], paper_id="paper-1")
    assert graph["edges"] == []
    assert graph["rejected_claims"][0]["reason"] == "missing_entity_or_source_provenance"


def test_invalid_source_hash_is_rejected():
    graph = build_causal_graph([claim(source_sha256="not-a-sha256")], paper_id="paper-1")
    assert graph["edges"] == []
    assert graph["rejected_claims"][0]["reason"] == "missing_entity_or_source_provenance"


def test_path_result_limit_is_validated_and_enforced():
    graph = build_causal_graph([
        claim(proposition_id="one", cause="A", effect="B"),
        claim(proposition_id="two", cause="A", effect="B"),
    ], paper_id="paper-1")
    assert len(find_causal_paths(graph, "A", "B", max_paths=1)) == 1
    for value in (0, 1001, True, 1.5):
        try:
            find_causal_paths(graph, "A", "B", max_paths=value)
        except ValueError:
            pass
        else:
            raise AssertionError(f"invalid max_paths accepted: {value}")



def test_multi_paper_graph_merge_preserves_each_edge_provenance_and_paths():
    from sycophancy_search.causal_graph import merge_causal_graphs

    first = build_causal_graph([claim(
        proposition_id="paper-a-claim", cause="caffeine", effect="adenosine receptor activity",
        evidence_id="page-a", source_sha256="a" * 64,
    )], paper_id="doi:10.1000/a")
    second = build_causal_graph([claim(
        proposition_id="paper-b-claim", cause="adenosine receptor activity", effect="sleep disruption",
        evidence_id="page-b", source_sha256="b" * 64,
    )], paper_id="doi:10.1000/b")
    merged = merge_causal_graphs([first, second])
    paths = find_causal_paths(merged, "caffeine", "sleep disruption", max_hops=2)
    assert len(paths) == 1
    assert {edge["paper_id"] for edge in paths[0]["edges"]} == {"doi:10.1000/a", "doi:10.1000/b"}
    assert {edge["source_sha256"] for edge in paths[0]["edges"]} == {"a" * 64, "b" * 64}
