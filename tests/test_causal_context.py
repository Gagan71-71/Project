"""Offline tests for the causal source-context contract and its integration (causal_context.py).

All fixtures are synthetic text written for these tests; no network and no real model.
"""
from __future__ import annotations

import copy
import hashlib
from datetime import date
from unittest.mock import patch

import pytest

from sycophancy_search import causal_context as cc
from sycophancy_search import scientific_context as sc
from sycophancy_search.causal_ingestion import adjudicate_causal_propositions, extract_causal_propositions
from sycophancy_search.claude_code_client import ClaudeCodeError, UsageLimitReached
from sycophancy_search.engine import run_search

TODAY = date(2026, 12, 20)
REL = cc.RELATIONSHIPS

JATS = ("<jats:title>Abstract</jats:title><jats:sec><jats:title>Background</jats:title><jats:p>Hypertension is a "
        "major risk factor for stroke and cerebral small vessel disease.</jats:p></jats:sec><jats:sec><jats:title>"
        "Methods</jats:title><jats:p>In a prospective cohort of 4,512 adults followed for 10 years we measured "
        "office blood pressure.</jats:p></jats:sec><jats:sec><jats:title>Results</jats:title><jats:p>Each 10 mmHg "
        "higher systolic blood pressure was associated with higher stroke risk (HR 1.32, 95% CI 1.18&#8211;1.47; "
        "<jats:italic>p</jats:italic>&lt;0.001) and larger white matter hyperintensity volume (cm<jats:sup>3"
        "</jats:sup>).</jats:p></jats:sec>")
PLAIN = ("In a prospective cohort of 4,512 adults followed for 10 years, each 10 mmHg higher systolic blood "
         "pressure was associated with higher stroke risk (HR 1.32, 95% CI 1.18-1.47). Residual confounding "
         "cannot be excluded.")


def rec(abstract, title="Blood pressure and stroke in a cohort", year=2021, **kw):
    return {"title": title, "abstract": abstract, "year": year, "doi": "10.5555/test." + hashlib.md5(
        (title + abstract).encode()).hexdigest()[:8], "source": "Europe PMC", **kw}


# ---------------------------------------------------------------- normalization
def test_markup_is_removed_without_changing_scientific_text():
    n = cc.normalize_source_text(JATS)
    t = n["text"]
    assert "<" not in t.replace("p<0.001", "") and "&#" not in t
    assert "HR 1.32, 95% CI 1.18–1.47; p<0.001" in t          # entity decoded, italics dropped, values kept
    assert "(cm³)" in t                                         # superscript kept as a superscript, no '^' invented
    assert n["headings"] == ["Abstract", "Background", "Methods", "Results"]
    assert n["normalized_sha256"] == hashlib.sha256(t.encode()).hexdigest()
    assert n["original_sha256"] == hashlib.sha256(JATS.encode()).hexdigest()


def test_sections_never_merge_into_one_sentence():
    t = cc.normalize_source_text(JATS)["text"]
    sentences = [t[a:b] for a, b in cc.segment_sentences(t)]
    assert "Background" in sentences and "Methods" in sentences   # a heading is its own segment
    assert not any("Background" in s and "Hypertension" in s for s in sentences)


def test_offset_map_points_back_to_the_original_markup():
    n = cc.normalize_source_text(JATS)
    quote = "office blood pressure"
    start = n["text"].index(quote)
    a, b = cc.original_span(n, start, start + len(quote))
    assert JATS[a:b] == quote
    hr = "HR 1.32, 95% CI 1.18–1.47"
    s = n["text"].index(hr)
    a, b = cc.original_span(n, s, s + len(hr))
    assert JATS[a:b] == "HR 1.32, 95% CI 1.18&#8211;1.47"     # the entity span, exactly


def test_plain_text_is_unchanged():
    n = cc.normalize_source_text(PLAIN)
    assert n["text"] == PLAIN and n["changed"] is False and n["markup_removed"] == {}


# ---------------------------------------------------------------- eligibility
@pytest.mark.parametrize("title,abstract,reason", [
    ("Pulmonary arterial hypertension outcomes",
     "Pulmonary arterial hypertension (PAH) leads to pulmonary vascular remodeling and right ventricular failure "
     "in a registry of 300 patients followed for three years with repeated catheterisation.",
     "non_systemic_hypertension_only (pulmonary/portal/intracranial/ocular)"),
    ("Anticoagulation in atrial fibrillation",
     "In a cohort of 9,000 patients with atrial fibrillation, oral anticoagulation reduced ischaemic stroke "
     "compared with no treatment over four years of follow-up in routine practice.",
     "not_relevant_to_any_target_relationship"),
    ("Intensive blood pressure reduction in acute intracerebral haemorrhage",
     "In this randomised trial, intensive blood pressure lowering in acute intracerebral haemorrhage within 6 "
     "hours of onset was compared with guideline treatment among 2,839 patients with stroke.",
     "acute_bp_lowering_intervention_not_hypertension_exposure"),
    ("Stroke volume in athletes",
     "Left ventricular stroke volume and cardiac output were measured by echocardiography in 80 endurance "
     "athletes and 40 sedentary controls during graded exercise testing.",
     "not_relevant_to_any_target_relationship"),
])
def test_irrelevant_records_are_excluded_with_a_reason(title, abstract, reason):
    e = cc.classify_eligibility(rec(abstract, title), today=TODAY, relationships=REL)
    assert e["eligible"] is False and reason in e["exclusion_reasons"]


def test_systemic_hypertension_and_svd_studies_are_eligible():
    abstract = ("In a population-based cohort of 2,100 adults with hypertension followed for 8 years, higher "
                "systolic blood pressure was associated with progression of white matter hyperintensities and "
                "incident lacunar stroke on MRI.")
    e = cc.classify_eligibility(rec(abstract, "Hypertension and small vessel disease"), today=TODAY, relationships=REL)
    assert e["eligible"] and set(e["eligible_relationships"]) >= {"R3", "R4"}
    assert e["design_category"] == "observational_study" and e["exposure_kind"] == "hypertension_exposure"


def test_missing_abstract_and_invalid_dates_are_excluded():
    assert "no_usable_abstract" in cc.classify_eligibility(rec(""), today=TODAY, relationships=REL)["exclusion_reasons"]
    future = cc.classify_eligibility(rec(PLAIN, year=2031), today=TODAY, relationships=REL)
    assert "publication_year_in_future" in future["exclusion_reasons"]
    missing = cc.classify_eligibility(rec(PLAIN, year=None), today=TODAY, relationships=REL)
    assert "publication_year_missing" in missing["exclusion_reasons"]
    assert "retracted" in cc.classify_eligibility(rec(PLAIN, is_retracted=True), today=TODAY,
                                                  relationships=REL)["exclusion_reasons"]


@pytest.mark.parametrize("title,abstract,pubtype,category,role", [
    ("BP lowering and stroke", "Patients were randomly assigned to intensive or standard blood pressure targets.",
     "", "randomized_controlled_trial", "primary"),
    ("Genetic BP and stroke", "Using Mendelian randomization, genetically predicted blood pressure raised stroke.",
     "", "mendelian_randomization", "primary"),
    ("BP and stroke", "We pooled 40 trials in a meta-analysis of blood pressure lowering and stroke.", "",
     "systematic_review_or_meta_analysis", "synthesis"),
    ("Hypertension and the brain", "In this review we summarise current evidence on hypertension and stroke.",
     "review", "narrative_or_scoping_review", "secondary"),
    ("Arteries in SHR", "In spontaneously hypertensive rats arterial remodeling increased with age.", "",
     "animal_or_preclinical", "primary_preclinical"),
    ("Guideline", "This guideline gives recommendations on hypertension management for stroke prevention.", "",
     "guideline_or_consensus", "secondary"),
    ("Hypertension and stroke", "Hypertension and stroke are discussed.", "", "other_or_insufficiently_classified",
     "unclassified"),
])
def test_design_categories_are_distinct_evidence_roles(title, abstract, pubtype, category, role):
    e = cc.classify_eligibility(rec(abstract, title, publication_type=pubtype), today=TODAY)
    assert e["design_category"] == category and e["evidence_role"] == role


# ---------------------------------------------------------------- packet contract
def packet_for(abstract, title="Blood pressure and stroke in a cohort", **kw):
    r = rec(abstract, title, **kw)
    n = cc.normalize_source_text(abstract)
    e = cc.classify_eligibility(r, n, today=TODAY, relationships=REL)
    return r, n, e, cc.build_source_packet(r, eligibility=e, normalized=n, question="q")


def test_packet_is_valid_versioned_and_every_locator_verifies():
    r, n, e, p = packet_for(JATS)
    assert p["schema_version"] == cc.SCHEMA_VERSION and p["validation"]["status"] == "valid"
    assert p["source"]["doi"] == r["doi"] and p["source"]["publication_year"] == 2021
    assert p["text"]["normalized_sha256"] == n["normalized_sha256"]
    src = cc.source_record(r, n)
    for name in ("population", "statistical_anchors", "sample_size", "limitations", "comparator"):
        for loc in (p[name].get("locators") or []):
            assert sc.verify_locator(loc, src)              # no unsupported fact: every value is a quote in the text
    effect = p["statistical_anchors"]["value"][0]
    assert effect["estimate"] == 1.32 and effect["confidence_interval"]["low"] == 1.18


def test_missing_fields_stay_missing():
    _, _, _, p = packet_for("In a cohort of adults, systolic blood pressure was associated with stroke over a "
                            "decade of follow-up in primary care records across three regions.")
    assert p["statistical_anchors"] == {"status": "not_reported"}
    assert p["comparator"] == {"status": "not_reported"}
    assert "statistical_anchors" in p["validation"]["missing_fields"]
    assert "full_text" in p["missing_information"]
    assert all(i["label"] == "inference_not_source_finding" for i in p["inferences"])


def test_validation_detects_version_hash_and_locator_tampering():
    r, n, _, p = packet_for(JATS)
    bad = copy.deepcopy(p); bad["schema_version"] = "causal-source-context-v0"
    assert cc.validate_source_packet(bad, n["text"])["status"] == "invalid"
    assert "source_hash_mismatch" in cc.validate_source_packet(p, n["text"] + " ")["provenance_failures"]
    moved = copy.deepcopy(p)
    moved["statistical_anchors"]["locators"][0]["char_start"] += 1
    assert any(f.startswith("locator_mismatch") for f in
               cc.validate_source_packet(moved, n["text"], cc.source_record(r, n))["provenance_failures"])


def test_guards_lower_never_raise():
    assert cc.cap_evidence_tier("tier_1_direct_mechanism", "tier_3_correlational_exploratory") == \
        ("tier_3_correlational_exploratory", True)
    assert cc.cap_evidence_tier("tier_3_correlational_exploratory", "tier_2_strong_empirical") == \
        ("tier_3_correlational_exploratory", False)
    _, _, _, p = packet_for(PLAIN)
    assert cc.guard_relationship_type("direct_causal", p)[0] == "association_correlation"
    assert cc.guard_relationship_type("association_correlation", p)[0] == "association_correlation"
    assert cc.guard_relationship_type("null_no_effect", p)[0] == "null_no_effect"


def test_relationship_matching_uses_exposure_outcome_and_eligibility():
    _, _, _, p = packet_for(PLAIN)
    assert cc.match_claim_relationship({"cause": "systolic blood pressure", "effect": "stroke"}, p)["relationships"] == ["R4"]
    assert cc.match_claim_relationship({"cause": "stroke", "effect": "hypertension"}, p)["status"] == "reverse_direction"
    assert cc.match_claim_relationship({"cause": "smoking", "effect": "stroke"}, p)["status"] == "off_target"
    pulmonary = {"cause": "pulmonary arterial hypertension", "effect": "pulmonary vascular remodeling"}
    assert cc.match_claim_relationship(pulmonary, p)["status"] == "off_target"


# ---------------------------------------------------------------- extraction + gatekeeper
class Client:
    model = "fake"

    def __init__(self, claims, verdict=None, gk_error=None):
        self.claims, self.verdict, self.gk_error, self.payloads = claims, verdict, gk_error, []

    def complete_json(self, system, payload):
        self.payloads.append(payload)
        if "pages" in payload:
            page = payload["pages"][0]
            return {"global_anchor": {}, "causal_propositions": [
                {"evidence_id": page["evidence_id"], **c} for c in self.claims]}
        if self.gk_error:
            raise self.gk_error
        return self.verdict(payload) if callable(self.verdict) else dict(self.verdict)


def claim(quote, cause, effect, kind="association_correlation", tier="tier_2_strong_empirical"):
    return {"cause": cause, "relationship": "r", "effect": effect, "proposition": f"{cause}->{effect}",
            "relationship_type": kind, "evidence_tier": tier, "exact_quote": quote, "caveats": []}


VERDICT = {"relationship_type": "direct_causal", "evidence_tier": "tier_1_direct_mechanism", "hedging_detected": False,
           "negation_detected": False, "reverse_direction_detected": False, "statistical_anchors": [],
           "caveats": [], "reasoning": "grounded in the quote"}


def run_pipeline(abstract, claims, verdict=VERDICT, gk_error=None, title="Blood pressure and stroke in a cohort"):
    r, n, e, p = packet_for(abstract, title)
    client = Client(claims, verdict, gk_error)
    eid = p["text"]["evidence_id"]
    ex = extract_causal_propositions(client, [{"evidence_id": eid, "section": "abstract", "text": n["text"]}],
                                     p["paper_id"], context=cc.extraction_context(p))
    out = adjudicate_causal_propositions(client, ex, {eid: n["text"]}, paper_id=p["paper_id"],
                                         context_packet=p, record_src=cc.source_record(r, n))
    return out, client, p


QUOTE = "each 10 mmHg higher systolic blood pressure was associated with higher stroke risk (HR 1.32, 95% CI 1.18-1.47)"


def test_gatekeeper_receives_quote_context_and_limitations():
    out, client, p = run_pipeline(PLAIN, [claim(QUOTE, "systolic blood pressure", "stroke")])
    gk = [x for x in client.payloads if x.get("task")][0]
    assert gk["proposition"]["source"]["quote"] == QUOTE
    ctx = gk["study_context"]
    assert ctx["packet_id"] == p["packet_id"] and ctx["study_design_category"] == "observational_study"
    assert ctx["limitations_quoted"] != "not_reported"
    assert ctx["claim_context_reading"]["classification"]
    extraction_payload = client.payloads[0]
    assert extraction_payload["source_context"]["target_relationships"] == {"R4": REL["R4"]["label"]}
    row = out["causal_propositions"][0]
    # the model said direct_causal / tier 1 for a cohort: lowered to association / tier 3, with the reason
    assert row["relationship_type"] == "association_correlation"
    assert row["evidence_tier"] == "tier_3_correlational_exploratory"
    assert row["gatekeeper_assessment"]["relationship_type_proposed"] == "direct_causal"
    assert row["context_packet_id"] == p["packet_id"] and row["claim_context"]["status"] == "ok"
    assert out["causal_graph"]["edges"][0]["target_relationships"] == ["R4"]


RCT = ("In this randomised controlled trial, 9,361 adults with hypertension were randomly assigned to intensive or "
       "standard blood pressure control. Intensive control reduced the risk of stroke (HR 0.89, 95% CI 0.63-1.25).")


def test_direct_causal_from_a_trial_is_kept():
    q = "Intensive control reduced the risk of stroke (HR 0.89, 95% CI 0.63-1.25)"
    out, _, _ = run_pipeline(RCT, [claim(q, "intensive blood pressure control", "stroke", "empirical_effect")],
                             verdict={**VERDICT, "relationship_type": "empirical_effect",
                                      "evidence_tier": "tier_2_strong_empirical"}, title="SBP targets: a trial")
    row = out["causal_propositions"][0]
    assert row["relationship_type"] == "empirical_effect" and row["gatekeeper_outcome"] == "valid_direct_causal_evidence"


@pytest.mark.parametrize("kind,neg,outcome", [
    ("null_no_effect", True, "valid_null_or_contradictory"),
    ("hypothesis_speculation", False, "hypothesis_only"),
    ("association_correlation", False, "valid_qualified_association"),
])
def test_null_hedged_and_associational_claims_are_preserved(kind, neg, outcome):
    out, _, _ = run_pipeline(PLAIN, [claim(QUOTE, "systolic blood pressure", "stroke", kind)],
                             verdict={**VERDICT, "relationship_type": kind, "negation_detected": neg,
                                      "hedging_detected": kind == "hypothesis_speculation",
                                      "evidence_tier": "tier_3_correlational_exploratory"})
    row = out["causal_propositions"][0]
    assert row["gatekeeper_status"] == "model_adjudicated_not_expert_validated" and row["gatekeeper_outcome"] == outcome


def test_off_target_claim_is_rejected_without_a_model_call():
    q = "Residual confounding cannot be excluded."
    out, client, _ = run_pipeline(PLAIN, [claim(q, "smoking", "lung function")])
    assert out["causal_propositions"][0]["gatekeeper_status"] == "rejected_relationship_mismatch"
    assert not [x for x in client.payloads if x.get("task")]
    assert out["causal_graph"]["edges"] == []


@pytest.mark.parametrize("error,reason", [
    (ClaudeCodeError("Claude Code timed out after 180s"), "timeout"),
    (ClaudeCodeError("Claude Code answer was not a JSON object"), "invalid_structured_response"),
    (ClaudeCodeError("Claude Code failed (exit 1)"), "model_call_failure"),
    (UsageLimitReached("limit"), "usage_limit_reached"),
])
def test_gatekeeper_model_failures_keep_a_specific_reason(error, reason):
    out, _, _ = run_pipeline(PLAIN, [claim(QUOTE, "systolic blood pressure", "stroke")], gk_error=error)
    row = out["causal_propositions"][0]
    assert row["gatekeeper_status"] == "pending_or_failed" and row["gatekeeper_failure_reason"] == reason
    assert out["gatekeeper_summary"]["failure_reasons"] == {reason: 1}
    assert out["causal_graph"]["edges"] == []


def test_invalid_verdict_schema_is_a_schema_failure():
    out, _, _ = run_pipeline(PLAIN, [claim(QUOTE, "systolic blood pressure", "stroke")],
                             verdict={"relationship_type": "direct_causal"})
    assert out["causal_propositions"][0]["gatekeeper_failure_reason"] == "schema_validation_failure"


def test_usage_limit_stops_remaining_reviews():
    claims = [claim(QUOTE, "systolic blood pressure", "stroke"), claim(QUOTE, "blood pressure", "stroke risk")]
    out, client, _ = run_pipeline(PLAIN, claims, gk_error=UsageLimitReached("limit"))
    reasons = [c["gatekeeper_failure_reason"] for c in out["causal_propositions"]]
    assert reasons == ["usage_limit_reached", "not_attempted_after_usage_limit_reached"]
    assert len([x for x in client.payloads if x.get("task")]) == 1
    assert out["gatekeeper_summary"]["stop_reason"] == "usage_limit_reached"


def test_quote_hash_and_offset_mismatches_are_named():
    r, n, e, p = packet_for(PLAIN)
    eid = p["text"]["evidence_id"]
    ex = extract_causal_propositions(Client([claim(QUOTE, "systolic blood pressure", "stroke")]),
                                     [{"evidence_id": eid, "section": "abstract", "text": n["text"]}], p["paper_id"])
    for mutate, reason in [(lambda c: c.update(exact_quote="not in the text"), "evidence_quotation_mismatch"),
                           (lambda c: c.update(source_sha256="0" * 64), "source_hash_mismatch"),
                           (lambda c: c.update(char_start=c["char_start"] + 1), "source_offset_mismatch")]:
        bad = copy.deepcopy(ex); mutate(bad["causal_propositions"][0])
        out = adjudicate_causal_propositions(Client([], VERDICT), bad, {eid: n["text"]}, paper_id=p["paper_id"],
                                             context_packet=p, record_src=cc.source_record(r, n))
        assert out["causal_propositions"][0]["gatekeeper_failure_reason"] == reason


def test_invalid_extraction_output_is_rejected_not_repaired():
    r, n, e, p = packet_for(PLAIN)
    eid = p["text"]["evidence_id"]

    class Bad:
        def complete_json(self, system, payload):
            return {"causal_propositions": [{"evidence_id": eid, "exact_quote": "invented sentence",
                                             "relationship_type": "direct_causal", "evidence_tier": "unassessed"},
                                            "not an object"]}
    ex = extract_causal_propositions(Bad(), [{"evidence_id": eid, "section": "abstract", "text": n["text"]}], p["paper_id"])
    assert ex["causal_propositions"] == []
    assert {x["reason"] for x in ex["rejected_claims"]} == {"exact_quote_not_found", "claim_not_object"}


def test_unavailable_transformer_reading_is_reported_not_invented():
    assert cc.claim_context({"title": "t", "abstract": "x"}, "")["status"] == "transformer_failed"


# ---------------------------------------------------------------- end to end through engine.run_search
E2E_ROWS = [
    {"title": "Systolic blood pressure, white matter hyperintensities and stroke: a cohort study",
     "doi": "10.5555/e2e.cohort", "year": 2022, "source": "Crossref", "abstract": JATS},
    {"title": "Pulmonary arterial hypertension and right ventricular remodeling",
     "doi": "10.5555/e2e.pah", "year": 2022, "source": "Europe PMC",
     "abstract": "Pulmonary arterial hypertension (PAH) causes pulmonary vascular remodeling and right ventricular "
                 "failure; 120 patients with PAH were followed for two years with catheterisation."},
    {"title": "Hypertension and stroke", "doi": "10.5555/e2e.noabstract", "year": 2022, "source": "Crossref",
     "abstract": ""},
    {"title": "Blood pressure trajectories and stroke", "doi": "10.5555/e2e.future", "year": 2031,
     "source": "Crossref", "abstract": PLAIN},
]


class E2EClient:
    model = "fake-e2e"

    def __init__(self):
        self.payloads = []

    def complete_json(self, system, payload):
        self.payloads.append(payload)
        if "pages" in payload:
            page = payload["pages"][0]
            text = page["text"]
            q1 = "Each 10 mmHg higher systolic blood pressure was associated with higher stroke risk"
            q2 = "Hypertension is a major risk factor for stroke and cerebral small vessel disease."
            return {"global_anchor": {}, "causal_propositions": [
                {**claim(q1, "systolic blood pressure", "stroke risk", "direct_causal"), "evidence_id": page["evidence_id"]},
                {**claim(q2, "hypertension", "stroke"), "evidence_id": page["evidence_id"]},
                {**claim("cm³", "hypertension", "white matter hyperintensity volume"), "evidence_id": page["evidence_id"]},
            ] if q1 in text else []}
        return {**VERDICT, "relationship_type": payload["proposition"]["relationship_type"]}


def test_end_to_end_paper_flows_from_retrieval_to_report():
    client = E2EClient()
    with patch("sycophancy_search.engine.search_all", return_value=([copy.deepcopy(r) for r in E2E_ROWS], [], [])):
        res = run_search(query="hypertension stroke", iterations=1, providers=["Crossref"], use_citations=False,
                         use_embeddings=False, use_reranker=False, use_llm_verifier=False, verify_records=False,
                         exact_query_only=True, use_research_dimensions=False, top_k=10,
                         causal_extraction_client=client, causal_extraction_limit=5,
                         causal_question="Does hypertension cause stroke?", causal_relationships=REL)
    decisions = {row["paper"]: row for row in res["causal_selection"]}
    assert decisions["doi:10.5555/e2e.cohort"]["decision"] == "processed"
    assert decisions["doi:10.5555/e2e.pah"]["decision"] == "excluded"
    assert "no_usable_abstract" in decisions["doi:10.5555/e2e.noabstract"]["reasons"]
    assert "publication_year_in_future" in decisions["doi:10.5555/e2e.future"]["reasons"]
    extraction_calls = [p for p in client.payloads if "pages" in p]
    assert len(extraction_calls) == 1                                # only the eligible paper reached the model
    sent = extraction_calls[0]["pages"][0]["text"]
    assert "<jats" not in sent and "HR 1.32" in sent                 # normalized text, not markup
    paper = next(p for p in res["papers"] if p["doi"] == "10.5555/e2e.cohort")
    packet = paper["causal_context_packet"]
    assert extraction_calls[0]["source_context"]["packet_id"] == packet["packet_id"]
    assert packet["text"]["original_sha256"] == hashlib.sha256(JATS.encode()).hexdigest()
    gk_calls = [p for p in client.payloads if p.get("task")]
    assert gk_calls and all(p["study_context"]["packet_id"] == packet["packet_id"] for p in gk_calls)
    edges = res["causal_graph"]["edges"]
    assert edges and all(e["context_packet_id"] == packet["packet_id"] for e in edges)
    for e in edges:  # every edge quote is in the normalized text and maps back to the original markup
        start = sent.index(e["exact_quote"])
        a, b = cc.original_span(cc.normalize_source_text(JATS), start, start + len(e["exact_quote"]))
        assert a is not None and b > a
    r4 = [e for e in edges if "R4" in e["target_relationships"]]
    assert r4 and all(e["relationship_type"] == "association_correlation" for e in r4)   # cohort: never causal
    tel = res["causal_context_telemetry"]
    assert tel["integration_status"] == "CONTEXT_CONSUMED_DOWNSTREAM"
    assert tel["counts"]["entered_transformation"] == 4 and tel["counts"]["passed_to_extraction"] == 1


def test_conflicting_findings_stay_visible_in_the_report():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("cer", Path(__file__).resolve().parents[1] / "scripts/ops/causal_evidence_run.py")
    cer = importlib.util.module_from_spec(spec); spec.loader.exec_module(cer)
    rel = {"id": "R4"}
    edges = [{"paper": "a", "relationship_type": "direct_causal"}]
    claims = [{"paper": "b", "relationship_type": "null_no_effect", "gatekeeper_flags": ["negation_detected"]}]
    v = cer.verdict(edges, claims, True)
    assert v["verdict"] == "CONFLICTING_CLAIMS" and v["papers_with_null_claims"] == 1


def test_telemetry_distinguishes_each_failure_mode():
    t = cc.ContextTelemetry()
    assert t.integration_status() == "TRANSFORMER_NOT_INVOKED"
    t.add("entered_transformation")
    assert t.integration_status() == "TRANSFORMER_INVOKED_BUT_FAILED"
    t.record_packet({"validation": {"status": "invalid"}})
    assert t.integration_status() == "NO_VALID_CONTEXT_PACKET"
    t.record_packet({"validation": {"status": "valid"}})
    assert t.integration_status() == "VALID_PACKETS_NOT_PROPAGATED"
    t.add("passed_to_extraction")
    assert t.integration_status() == "CONSUMED_BY_EXTRACTION_ONLY"
    t.add("passed_to_gatekeeper"); t.add("passed_to_relationship_matching")
    assert t.integration_status() == "CONTEXT_CONSUMED_DOWNSTREAM"


# ---------------------------------------------------------------- patterns found in the live replay (synthetic text)
def test_cteph_paper_with_bare_hypertension_is_not_systemic():
    abstract = ("<h4>Background</h4>Chronic thromboembolic pulmonary hypertension (CTEPH) follows unresolved "
                "pulmonary embolism. Microvascular disease and vascular remodeling are common, and the course of "
                "the hypertension varies between centres treating these patients.")
    e = cc.classify_eligibility(rec(abstract, "Chronic thromboembolic pulmonary hypertension: a framework"),
                                today=TODAY, relationships=REL)
    assert e["eligible"] is False and e["concepts"]["hypertension"] is False


@pytest.mark.parametrize("title", [
    "Effect of blood pressure lowering in early ischemic stroke: a meta-analysis",
    "Prehospital blood pressure lowering in patients with ischemic stroke: a systematic review",
    "Early intensive blood pressure lowering within 6 hours of intracerebral haemorrhage",
    "Blood pressure management after reperfusion therapy in acute ischemic stroke",
])
def test_acute_stroke_bp_lowering_is_not_hypertension_exposure(title):
    abstract = ("We pooled randomised trials of blood pressure reduction and assessed functional outcome, death "
                "and recurrent haemorrhage across 12 trials including 9,000 patients with stroke.")
    abstract = abstract.replace("recurrent haemorrhage", "haematoma growth")
    e = cc.classify_eligibility(rec(abstract, title), today=TODAY, relationships=REL)
    assert e["exposure_kind"] == "acute_bp_intervention" and "R4" not in e["eligible_relationships"]


def test_secondary_prevention_bp_lowering_after_stroke_stays_eligible():
    abstract = ("In this randomised trial of 6,105 patients with prior stroke, a blood pressure-lowering regimen "
                "for secondary prevention reduced recurrent stroke over four years compared with placebo.")
    e = cc.classify_eligibility(rec(abstract, "Blood pressure lowering after stroke: a randomised trial"),
                                today=TODAY, relationships=REL)
    assert e["eligible"] and e["exposure_kind"] == "chronic_bp_lowering_treatment" and "R4" in e["eligible_relationships"]


def test_entity_escaped_tags_are_removed_and_mapped():
    raw = "&lt;i&gt;NOTCH3&lt;/i&gt; variant carriers had more lacunes (OR 2.1) in 1,800 adults."
    n = cc.normalize_source_text(raw)
    assert n["text"] == "NOTCH3 variant carriers had more lacunes (OR 2.1) in 1,800 adults."
    a, b = cc.original_span(n, 0, 6)
    assert raw[a:b] == "NOTCH3" and n["markup_removed"]["escaped_tag"] == 2
    p = cc.build_source_packet(rec(raw, "&lt;i&gt;NOTCH3&lt;/i&gt; and small vessel disease"), question="q")
    assert p["source"]["title"] == "NOTCH3 and small vessel disease"


def test_structured_review_is_not_classified_by_the_designs_it_discusses():
    abstract = ("Purpose of review: Mendelian randomization and randomized trials link blood pressure to stroke "
                "and white matter injury. Recent findings: we summarise imaging studies. Summary: prevention matters.")
    e = cc.classify_eligibility(rec(abstract, "Cognition in cardiovascular disease"), today=TODAY)
    assert e["design_category"] == "narrative_or_scoping_review" and e["evidence_role"] == "secondary"


def test_acute_trial_with_recurrence_outcome_and_antihypertensive_wording_stays_acute():
    abstract = ("Randomised trials compared early versus delayed antihypertensive therapy in acute ischemic stroke; "
                "outcomes were death, recurrent stroke and long-term disability among 8,000 patients.")
    e = cc.classify_eligibility(rec(abstract, "Early versus delayed antihypertensive therapy in acute ischemic stroke"),
                                today=TODAY, relationships=REL)
    assert e["exposure_kind"] == "acute_bp_intervention" and e["eligible"] is False


def test_no_claims_means_gatekeeper_and_matching_did_not_consume_context():
    class NoClaims:
        model = "none"
        def complete_json(self, system, payload):
            return {"global_anchor": {}, "causal_propositions": []}
    with patch("sycophancy_search.engine.search_all", return_value=([copy.deepcopy(E2E_ROWS[0])], [], [])):
        res = run_search(query="q", iterations=1, providers=["Crossref"], use_citations=False, use_embeddings=False,
                         use_reranker=False, use_llm_verifier=False, verify_records=False, exact_query_only=True,
                         use_research_dimensions=False, top_k=5, causal_extraction_client=NoClaims(),
                         causal_extraction_limit=2, causal_relationships=REL)
    tel = res["causal_context_telemetry"]
    assert tel["counts"]["passed_to_extraction"] == 1 and tel["counts"]["passed_to_gatekeeper"] == 0
    assert tel["integration_status"] == "CONSUMED_BY_EXTRACTION_ONLY"
