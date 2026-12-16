"""PI-10 traced explanations and synthesis; PI-05 provenance visible; PI-07 end to end."""
from sycophancy_search.facet_reasoning import EvidenceRef, build_cross_facet_relationships
from sycophancy_search.facet_semantics import (AttributeAssertion, Endpoint, build_claim_relationship,
                                               build_relationship, build_synthesis, explain, fragment_from_quote,
                                               from_atomic, record_endpoint, track_contradictions)
from sycophancy_search.facet_semantics.fragments import records_by_id


def test_explain_traces_or_reports_why_not(corpus):
    records = records_by_id(corpus.values())
    rct = corpus["rct"]
    ok = explain("s", [EvidenceRef(rct.record_id, "summary", "metformin reduced HbA1c")], ["step"], records)
    assert ok.traced and ok.untraced_reasons == ()
    bad = explain("s", [EvidenceRef(rct.record_id, "summary", "metformin cured diabetes")], ["step"], records)
    assert not bad.traced and bad.untraced_reasons
    empty = explain("s", [], [], records)
    assert not empty.traced and empty.untraced_reasons == ("No source fragment was supplied.",)
    nested = explain("s", [EvidenceRef(corpus["patent"].record_id, "extension.claims[1].text", "taken once daily")],
                     [], records)
    assert nested.traced


def test_causal_claim_end_to_end_never_upgrades_correlation(corpus):
    records = corpus.values()
    cohort = build_claim_relationship(corpus["cohort"], "c-causal", "Metformin use was associated with lower HbA1c",
                                      stance="supports", records=records, claim_level="causal_inference")
    assertion = build_claim_relationship(corpus["assertion"], "c-causal", "Metformin reduces HbA1c in our registry",
                                         stance="supports", records=records, claim_level="causal_inference")
    rct = build_claim_relationship(corpus["rct"], "c-causal", "metformin reduced HbA1c compared with placebo",
                                   stance="supports", records=records, claim_level="causal_inference")
    assert cohort.status == "abstained" and cohort.causal_level is None
    assert any("reach only: correlation" in m for m in cohort.missing_evidence)
    assert assertion.status == "abstained"  # an author's assertion is not a causal inference
    assert rct.status == "verified" and rct.causal_level == "causal_inference"
    corr = build_claim_relationship(corpus["cohort"], "c-assoc", "Metformin use was associated with lower HbA1c",
                                    stance="supports", records=records, claim_level="correlation")
    assert corr.status == "verified" and corr.causal_level == "correlation"


def test_synthesis_emits_only_traced_statements_with_provenance(corpus):
    records = list(corpus.values())
    typed = [from_atomic(r, records) for r in build_cross_facet_relationships(records).relationships]
    court = corpus["court"]
    typed.append(build_relationship("court_record_mentions_entity", record_endpoint(court),
                                    Endpoint("entity", "org-acme", label="Acme Pharma"),
                                    fragments=[fragment_from_quote(court, "Acme Pharma marketed")],
                                    origin="evidence_statement", records=records))
    typed.append(build_claim_relationship(corpus["cohort"], "c-causal", "associated with lower HbA1c",
                                          stance="supports", records=records, claim_level="causal_inference"))
    typed.append(build_relationship("dataset_supports_publication", record_endpoint(corpus["dataset"]),
                                    record_endpoint(corpus["cohort"]),
                                    fragments=[EvidenceRef(corpus["dataset"].record_id, "summary", "120 adults")],
                                    origin="model_proposed", asserted_by="fixture-model", records=records))
    contradictions = track_contradictions(assertions=[
        AttributeAssertion(corpus["trial"].record_id, "clinical_trial_record", "NCT01234567", "overall_status",
                           "terminated", fragment_from_quote(corpus["trial"], "Overall status: terminated")),
        AttributeAssertion(corpus["rct"].record_id, "article", "NCT01234567", "overall_status", "completed",
                           fragment_from_quote(corpus["rct"], "the trial was completed in 2020"))],
        records=records)
    out = build_synthesis(records, typed, contradictions)
    assert out["statements"]
    for statement in out["statements"]:
        assert statement["explanation"]["traced"] is True
        assert statement["explanation"]["fragments"], statement["text"]
        for frag in statement["explanation"]["fragments"]:
            assert frag["value"] in statement["text"] or statement["kind"] == "contradiction"
    court_statement = next(s for s in out["statements"] if "court_record_mentions_entity" in s["text"].replace(" ", "_"))
    assert any("1:22-cv-01234" in line and "mirror" in line for line in court_statement["provenance_lines"])
    contradiction = next(s for s in out["statements"] if s["kind"] == "contradiction")
    assert contradiction["confidence"] == "unresolved"
    assert any("NCT01234567" in line for line in contradiction["provenance_lines"])
    assert out["hypotheses"] and all(h["is_evidence"] is False for h in out["hypotheses"])
    assert any(a.get("relation") == "source_supports_claim" for a in out["abstentions"])
    # No emitted statement rests on the hypothesis or the abstention.
    texts = " ".join(s["text"] for s in out["statements"])
    assert "120 adults" not in texts and "associated with lower HbA1c" not in texts


def test_synthesis_lists_incomplete_primary_provenance(make_record):
    item = make_record("primary_sources", "Case", record_type="court_record", identifiers={"docket_id": "9:9"},
                       source_url="https://www.courtlistener.com/x/", extension={"source_class": "court_record"})
    out = build_synthesis([item])
    assert item.record_id in out["contract_problems"]
    assert out["statements"] == []


def test_synthesis_with_nothing_verified_abstains_rather_than_inventing(corpus):
    rel = build_relationship("dataset_supports_publication", record_endpoint(corpus["dataset"]),
                             record_endpoint(corpus["cohort"]), fragments=[], origin="source_declared",
                             records=corpus.values())
    out = build_synthesis(corpus.values(), [rel])
    assert out["statements"] == [] and len(out["abstentions"]) == 1
