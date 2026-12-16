"""CV-02 eligibility filters and CV-09 abstention: ineligible evidence never reaches the verifier."""
from datetime import date

import pytest

from sycophancy_search.claim_eligibility import (POLICY_VERSION, EligibilityPolicy, apply_eligibility,
                                                 evidence_ineligibility_reasons)
from sycophancy_search.claim_verification import VerifierUnavailable, verify_claim_checked

CLAIM = "Drug X reduced mortality by 20% in adults compared with placebo."
GOOD = "In adults, Drug X reduced mortality by 20% compared with placebo."


def row(eid="E1", text=GOOD, **extra):
    base = {"evidence_id": eid, "paper_id": eid, "doi": f"10.1/{eid}", "text": text,
            "source_class": "peer_reviewed_article", "publication_date": "2021-05-01"}
    base.update(extra)
    return {k: v for k, v in base.items() if v is not None}


class Always:
    def __init__(self):
        self.calls = []

    def __call__(self, claim, item):
        self.calls.append(item.evidence_id)
        return {"relation": "supports", "confidence": 0.99, "quote": item.text, "rationale": "r"}


@pytest.mark.parametrize("extra, policy, reason", [
    ({"source_class": "search_snippet"}, EligibilityPolicy(), "source_type_ineligible:search_snippet"),
    ({"source_class": "llm_output"}, EligibilityPolicy(), "source_type_ineligible:llm_output"),
    ({"source_class": "preprint"}, EligibilityPolicy(allowed_source_classes={"peer_reviewed_article"}),
     "source_type_not_allowed:preprint"),
    ({"publication_date": "2009-01-01"}, EligibilityPolicy(published_after="2010-01-01"), "published_before_window"),
    ({"publication_date": "2024-02-01"}, EligibilityPolicy(published_before=date(2023, 12, 31)),
     "published_after_window"),
    ({"publication_date": None}, EligibilityPolicy(require_publication_date=True), "publication_date_missing"),
    ({"doi": None, "paper_id": None}, EligibilityPolicy(), "provenance_identifier_missing"),
    ({"text": ""}, EligibilityPolicy(), "evidence_text_missing"),
    ({"retracted": True}, EligibilityPolicy(), "retracted"),
    ({"access_status": "metadata_only"}, EligibilityPolicy(), "access_not_eligible:metadata_only"),
    ({"lawful_access": False}, EligibilityPolicy(), "access_not_lawful"),
    ({"text": "Weather patterns in coastal towns during the summer."}, EligibilityPolicy(min_relevance_terms=2),
     "not_relevant_to_claim"),
])
def test_each_filter_excludes_with_reason(extra, policy, reason):
    r = row(**extra)
    assert reason in evidence_ineligibility_reasons(CLAIM, r, policy)
    eligible, excluded = apply_eligibility(CLAIM, [r], policy)
    assert eligible == [] and reason in excluded[0]["reasons"]
    assert excluded[0]["policy_version"] == POLICY_VERSION


def test_eligible_row_passes_default_policy_and_year_dates():
    assert evidence_ineligibility_reasons(CLAIM, row(publication_date=2021),
                                          EligibilityPolicy(published_after=2020)) == []


def test_policy_round_trip_and_validation():
    policy = EligibilityPolicy(allowed_source_classes={"preprint"}, published_after="2019", min_relevance_terms=2)
    assert EligibilityPolicy.from_dict(policy.to_dict()) == policy
    with pytest.raises(ValueError):
        EligibilityPolicy(published_after="not a date")
    with pytest.raises(ValueError):
        EligibilityPolicy.from_dict({"policy_version": "other-v9"})


def test_ineligible_evidence_is_never_sent_and_cannot_support():
    verifier = Always()
    rows = [row("OLD", publication_date="2001-01-01"), row("RETRACTED", retracted=True),
            row("NOACCESS", access_status="not_lawfully_accessible")]
    out = verify_claim_checked(CLAIM, rows, verifier=verifier,
                               eligibility=EligibilityPolicy(published_after="2010-01-01"))
    assert verifier.calls == []
    assert out["outcome"] == "unverified"
    assert out["atomic_claims"][0]["reasons"] == ["no_eligible_evidence_supplied"]
    assert {x["evidence_id"] for x in out["excluded_evidence"]} == {"OLD", "RETRACTED", "NOACCESS"}
    assert out["eligibility_policy"]["published_after"] == "2010-01-01"


def test_only_eligible_rows_are_judged():
    verifier = Always()
    out = verify_claim_checked(CLAIM, [row("OK"), row("BAD", retracted=True)], verifier=verifier,
                               eligibility=EligibilityPolicy())
    assert verifier.calls == ["OK"] and out["outcome"] == "supported"
    assert [x["evidence_id"] for x in out["excluded_evidence"]] == ["BAD"]


def test_abstains_when_verifier_unavailable_or_missing():
    def down(claim, item):
        raise VerifierUnavailable("connection refused")
    out = verify_claim_checked(CLAIM, [row()], verifier=down, eligibility=EligibilityPolicy())
    assert out["outcome"] == "unverified" and out["atomic_claims"][0]["reasons"] == ["verifier_unavailable"]
    out = verify_claim_checked(CLAIM, [row()], verifier=None, eligibility=EligibilityPolicy())
    assert out["outcome"] == "unverified" and out["atomic_claims"][0]["reasons"] == ["no_verifier_configured"]


def test_eligibility_must_be_a_policy():
    with pytest.raises(TypeError):
        verify_claim_checked(CLAIM, [row()], eligibility={"published_after": "2010"})
