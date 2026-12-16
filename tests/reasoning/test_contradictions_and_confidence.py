"""PI-08 contradiction tracking across source types; PI-09 per-facet confidence and abstention."""
import pytest

from sycophancy_search.facet_reasoning import EvidenceRef
from sycophancy_search.facet_semantics import (AttributeAssertion, ConfidenceInput, Endpoint, build_relationship,
                                               derive_profile, fragment_from_quote, record_endpoint, record_inputs,
                                               relationship_inputs, track_contradictions)


def status_assertion(item, kind, quote, value, as_of=None, subject="NCT01234567", attribute="overall_status"):
    frag = fragment_from_quote(item, quote) or EvidenceRef(item.record_id, "summary", quote)
    return AttributeAssertion(item.record_id, kind, subject, attribute, value, frag, as_of)


# ---- PI-08 -----------------------------------------------------------------

def test_registry_vs_article_status_conflict_keeps_both_sides_and_why(corpus):
    a = status_assertion(corpus["trial"], "clinical_trial_record", "Overall status: terminated", "terminated")
    b = status_assertion(corpus["rct"], "article", "the trial was completed in 2020", "completed")
    report = track_contradictions(assertions=[a, b], records=corpus.values())
    (con,) = report.contradictions
    assert con.kind == "value_conflict" and con.status == "unresolved"
    assert {s.value for s in con.sides} == {"terminated", "completed"}
    assert {s.source_kind for s in con.sides} == {"clinical_trial_record", "article"}
    assert "clinical_trial_record" in con.why and "article" in con.why
    assert "clinical trial record issues overall_status" in con.authority_note  # shown, not used to resolve
    assert all(s.fragment.value for s in con.sides)
    assert "terminated" in report.to_dict()["lines"][0] and "completed" in report.to_dict()["lines"][0]


def test_dated_time_varying_values_are_possibly_superseded_not_conflict(corpus):
    a = status_assertion(corpus["trial"], "clinical_trial_record", "Overall status: terminated", "terminated",
                         as_of="2024-01-01")
    b = status_assertion(corpus["rct"], "article", "the trial was completed in 2020", "completed", as_of="2021-06-01")
    (con,) = track_contradictions(assertions=[a, b], records=corpus.values()).contradictions
    assert con.kind == "possibly_superseded" and "2021-06-01" in con.why and "2024-01-01" in con.why


def test_same_value_from_two_sources_is_not_a_conflict(corpus):
    a = status_assertion(corpus["court"], "court_record", "Case status: dismissed", "dismissed",
                         subject="1:22-cv-01234", attribute="case_status")
    b = status_assertion(corpus["court"], "court_record", "Case status: dismissed", "Dismissed",
                         subject="1:22-CV-01234", attribute="case_status")
    assert track_contradictions(assertions=[a, b], records=corpus.values()).contradictions == ()


def test_adversarial_unverifiable_assertion_is_excluded_not_a_conflict(corpus):
    real = status_assertion(corpus["trial"], "clinical_trial_record", "Overall status: terminated", "terminated")
    fake = AttributeAssertion(corpus["cohort"].record_id, "article", "NCT01234567", "overall_status", "completed",
                              EvidenceRef(corpus["cohort"].record_id, "summary", "The trial completed."))
    wrong_value = AttributeAssertion(corpus["rct"].record_id, "article", "NCT01234567", "overall_status",
                                     "withdrawn", EvidenceRef(corpus["rct"].record_id, "full_text",
                                                              "the trial was completed in 2020"))
    report = track_contradictions(assertions=[real, fake, wrong_value], records=corpus.values())
    assert report.contradictions == ()
    assert len(report.excluded) == 2
    assert any("does not state the value" in x["reason"] for x in report.excluded)


def _claim_rel(corpus, key, relation, quote):
    item = corpus[key]
    return build_relationship(relation, record_endpoint(item), Endpoint("claim", "c-hba1c"),
                              fragments=[fragment_from_quote(item, quote)], origin="evidence_statement",
                              records=corpus.values(), claim_scope="scientific_finding")


def test_stance_conflict_across_records_keeps_quotes(corpus):
    pro = _claim_rel(corpus, "rct", "source_supports_claim", "metformin reduced HbA1c compared with placebo")
    con = _claim_rel(corpus, "null_rct", "source_contradicts_claim", "metformin did not reduce HbA1c")
    (c,) = track_contradictions(relationships=[pro, con]).contradictions
    assert c.kind == "stance_conflict" and c.subject == "c-hba1c"
    assert {s.fragment.value for s in c.sides} == {"metformin reduced HbA1c compared with placebo",
                                                   "metformin did not reduce HbA1c"}


def test_stance_conflict_with_different_populations_is_not_comparable(corpus):
    pro = _claim_rel(corpus, "rct", "source_supports_claim", "metformin reduced HbA1c compared with placebo")
    con = _claim_rel(corpus, "null_rct", "source_contradicts_claim", "metformin did not reduce HbA1c")
    base = dict(intervention="metformin", comparator="placebo", outcome="HbA1c", timeframe="12w", design="rct",
                measurement="lab")
    findings = {pro.source.id: dict(base, study_id="s1", finding="x", direction="positive", population="adults"),
                con.source.id: dict(base, study_id="s2", finding="y", direction="null", population="children")}
    (c,) = track_contradictions(relationships=[pro, con], findings=findings).contradictions
    assert c.kind == "not_comparable" and c.comparability["classification"] == "contextual_divergence"


def test_hypotheses_and_abstentions_never_create_stance_conflicts(corpus):
    pro = _claim_rel(corpus, "rct", "source_supports_claim", "metformin reduced HbA1c compared with placebo")
    item = corpus["null_rct"]
    proposed = build_relationship("source_contradicts_claim", record_endpoint(item), Endpoint("claim", "c-hba1c"),
                                  fragments=[fragment_from_quote(item, "metformin did not reduce HbA1c")],
                                  origin="model_proposed", records=corpus.values())
    assert proposed.status == "hypothesis"
    assert track_contradictions(relationships=[pro, proposed]).contradictions == ()


# ---- PI-09 -----------------------------------------------------------------

def test_profile_has_inputs_and_no_numeric_score(corpus):
    rel = _claim_rel(corpus, "rct", "source_supports_claim", "metformin reduced HbA1c compared with placebo")
    data = rel.confidence.to_dict()
    assert data["level"] in {"high", "moderate", "low"}
    assert "score" not in data and not any(isinstance(v, float) for v in data.values())
    assert all(i["explanation"] for i in data["inputs"])
    assert data["explanation"].startswith("base high")


@pytest.mark.parametrize("key,scope,name,effect", [
    ("journal", "scientific_finding", "ineligible_scope", "blocks"),
    ("patent", "scientific_finding", "ineligible_scope", "blocks"),
    ("dataset", "dataset_contents", "contents_known_from_declared_metadata_only", "caps"),
    ("court", None, "mirror_not_issuing_body", "lowers"),
])
def test_per_facet_inputs(corpus, key, scope, name, effect):
    inputs = {i.name: i for i in record_inputs(corpus[key], scope=scope)}
    assert inputs[name].effect == effect and inputs[name].explanation


def test_retracted_article_blocks(make_record):
    art = make_record("articles", "R", doi="10.1/r", abstract="X reduces Y.", extension={"is_retracted": True})
    profile = derive_profile("evidence_statement", record_inputs(art))
    assert profile.abstained and "retracted" in profile.explanation


def test_rules_are_ordered_and_explained():
    inputs = [ConfidenceInput("a", "caps", "cap", cap="moderate"), ConfidenceInput("b", "lowers", "down"),
              ConfidenceInput("c", "notes", "fyi")]
    profile = derive_profile("identifier_match", inputs)
    assert profile.level == "low"
    assert profile.explanation == "base high from origin identifier_match; capped at moderate by a; lowered to low by b."
    assert derive_profile("source_declared", [ConfidenceInput("d", "lowers", "x")] * 5).level == "low"  # floor
    blocked = derive_profile("identifier_match", inputs + [ConfidenceInput("e", "blocks", "no evidence")])
    assert blocked.level == "abstain" and blocked.abstention_reasons == ("e: no evidence",)


def test_relationship_level_inputs():
    names = {i.name: i for i in relationship_inputs(verified_fragments=0, temporal_status="violation",
                                                    open_contradictions=2, causal_supported=False,
                                                    identifier_anchor=False)}
    assert names["no_verified_fragment"].effect == "blocks"
    assert names["temporal_violation"].cap == "low" and names["open_contradiction"].cap == "low"
    assert names["causal_level_not_reached"].effect == "blocks"


def test_open_contradiction_caps_relationship(corpus):
    item = corpus["rct"]
    rel = build_relationship("source_supports_claim", record_endpoint(item), Endpoint("claim", "c"),
                             fragments=[fragment_from_quote(item, "metformin reduced HbA1c")],
                             origin="evidence_statement", records=corpus.values(), open_contradictions=1)
    assert rel.confidence.level == "low"


def test_causal_claim_without_causal_level_evidence_abstains(corpus):
    item = corpus["cohort"]
    rel = build_relationship("source_supports_claim", record_endpoint(item), Endpoint("claim", "c-causal"),
                             fragments=[fragment_from_quote(item, "associated with lower HbA1c")],
                             origin="evidence_statement", records=corpus.values(), causal_supported=False,
                             causal_explanation="Correlation cannot support a causal_inference claim.")
    assert rel.status == "abstained"
    assert any("Correlation cannot support" in m for m in rel.missing_evidence)


def test_invalid_inputs_rejected():
    with pytest.raises(ValueError):
        ConfidenceInput("x", "boosts", "nope")
    with pytest.raises(ValueError):
        ConfidenceInput("x", "caps", "no ceiling")
    with pytest.raises(ValueError):
        ConfidenceInput("x", "notes", " ")
