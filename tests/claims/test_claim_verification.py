import pytest

from sycophancy_search.claim_verification import (OUTCOMES, decompose_claim, split_eligible_evidence,
                                                  verify_claim)


def ev(eid, text, source_class, paper=None):
    return {"evidence_id": eid, "paper_id": paper or eid, "text": text, "source": "passage",
            "source_class": source_class}


def table_verifier(table):
    """Deterministic stand-in for an entailment model: (claim keyword, evidence id) -> relation."""
    def run(claim, item):
        for (keyword, eid), relation in table.items():
            if keyword in claim.lower() and item.evidence_id == eid:
                return {"relation": relation, "evidence_ids": [eid], "confidence": 0.9, "rationale": "table"}
        return {"relation": "neutral", "evidence_ids": [item.evidence_id], "confidence": 0.9, "rationale": "table"}
    return run


def test_decomposition_splits_compound_claims_and_records_qualifiers():
    atoms = decompose_claim("Drug X reduced mortality by 20% in 2019, and it was approved by the FDA. "
                            "The CEO said sales doubled.")
    assert [a.text for a in atoms] == ["Drug X reduced mortality by 20% in 2019.",
                                       "it was approved by the FDA.", "The CEO said sales doubled."]
    assert atoms[0].kind == "causal" and atoms[0].qualifiers == {"numbers": ["20%"], "years": ["2019"]}
    assert atoms[2].kind == "attribution"
    assert decompose_claim("Coffee may improve focus.")[0].hedged is True
    assert len({a.claim_id for a in atoms}) == 3
    with pytest.raises(ValueError):
        decompose_claim("   ")


def test_snippets_and_model_output_are_never_evidence():
    eligible, excluded = split_eligible_evidence([ev("1", "x", "search_snippet"), ev("2", "y", "llm_output"),
                                                  ev("3", "z", "peer_reviewed_article")])
    assert [e["evidence_id"] for e in eligible] == ["3"]
    assert {x["source_class"] for x in excluded} == {"search_snippet", "llm_output"}
    with pytest.raises(ValueError, match="Unknown evidence source_class"):
        split_eligible_evidence([ev("4", "x", "vibes")])


def test_no_evidence_is_unverified_never_contradicted():
    out = verify_claim("Drug X reduced mortality.", [], verifier=table_verifier({}))
    assert out["outcome"] == "Unverified"
    assert out["atomic_claims"][0]["reasons"] == ["no_eligible_evidence_supplied"]
    only_snippets = verify_claim("Drug X reduced mortality.", [ev("s", "Drug X reduced mortality", "search_snippet")],
                                 verifier=table_verifier({("mortality", "s"): "supports"}))
    assert only_snippets["outcome"] == "Unverified" and only_snippets["excluded_evidence"][0]["evidence_id"] == "s"


def test_without_verifier_nothing_is_decided():
    out = verify_claim("Drug X reduced mortality.", [ev("p", "Drug X reduced mortality", "peer_reviewed_article")])
    assert out["outcome"] == "Unverified" and out["atomic_claims"][0]["reasons"] == ["no_verifier_configured"]


def test_neutral_evidence_is_insufficient_not_false():
    out = verify_claim("Drug X reduced mortality.", [ev("p", "Drug X was studied in adults", "peer_reviewed_article")],
                       verifier=table_verifier({}))
    assert out["outcome"] == "Insufficient evidence"


def test_supported_requires_primary_or_peer_reviewed_source():
    claim = "Drug X reduced mortality."
    secondary = verify_claim(claim, [ev("n", "Drug X reduced mortality, a newspaper reports", "secondary_report")],
                             verifier=table_verifier({("mortality", "n"): "supports"}))
    assert secondary["outcome"] == "Partially supported"
    assert "support_from_secondary_sources_only" in secondary["atomic_claims"][0]["reasons"]
    primary = verify_claim(claim, [ev("p", "Drug X reduced mortality in the trial", "peer_reviewed_article")],
                           verifier=table_verifier({("mortality", "p"): "supports"}))
    assert primary["outcome"] == "Supported"
    assert primary["atomic_claims"][0]["support_evidence_ids"] == ["p"]


def test_contradicted_and_misleading():
    evidence = [ev("p1", "Drug X reduced mortality in the trial", "peer_reviewed_article"),
                ev("p2", "The FDA has not approved Drug X", "primary_record")]
    contradicted = verify_claim("It was approved by the FDA in 2020.", evidence,
                                verifier=table_verifier({("approved", "p2"): "contradicts"}))
    assert contradicted["outcome"] == "Contradicted"
    misleading = verify_claim("Drug X reduced mortality, and it was approved by the FDA.", evidence,
                              verifier=table_verifier({("mortality", "p1"): "supports",
                                                       ("approved", "p2"): "contradicts"}))
    assert misleading["outcome"] == "Misleading"
    # The FDA passage does not address mortality, so the engine keeps it as unresolved
    # evidence and the first part stays conservatively "Partially supported".
    assert [p["outcome"] for p in misleading["atomic_claims"]] == ["Partially supported", "Contradicted"]
    assert "unresolved_evidence" in misleading["atomic_claims"][0]["reasons"]


def test_conflicting_evidence_withholds_a_verdict():
    evidence = [ev("a", "Drug X reduced mortality", "peer_reviewed_article"),
                ev("b", "Drug X did not reduce mortality", "peer_reviewed_article")]
    out = verify_claim("Drug X reduced mortality.", evidence,
                       verifier=table_verifier({("mortality", "a"): "supports", ("mortality", "b"): "contradicts"}))
    assert out["outcome"] == "Insufficient evidence"
    assert "evidence_conflicts" in out["atomic_claims"][0]["reasons"]


def test_partial_support_across_parts():
    evidence = [ev("p1", "Drug X reduced mortality in the trial", "peer_reviewed_article")]
    out = verify_claim("Drug X reduced mortality, and it was approved by the FDA.", evidence,
                       verifier=table_verifier({("mortality", "p1"): "supports"}))
    assert out["outcome"] == "Partially supported"
    assert out["outcome"] in OUTCOMES
