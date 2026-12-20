from sycophancy_search import causal_paper_ranking as ranking
from sycophancy_search.disagreement_engine import adjudicate_study_synthesis


class FakeClient:
    def __init__(self, response):
        self.response = response
        self.payloads = []

    def complete_json(self, system, payload):
        self.payloads.append(payload)
        return self.response


def test_ranking_payload_contains_full_packet_and_quote_matched_claim_reading():
    paper = {
        "id": "P1", "title": "Study", "design": "randomised controlled trial",
        "abstract": ("We randomised 9,000 adults with hypertension to zelvoratide or placebo for 4 years. "
                     "Stroke occurred in 2.1% and 3.0% (hazard ratio 0.70, 95% CI 0.58 to 0.84)."),
        "causal_context_packet": {"packet_id": "packet-1", "validation": {"status": "valid"}},
        "causal_propositions": [{
            "exact_quote": "Stroke occurred in 2.1% and 3.0% (hazard ratio 0.70, 95% CI 0.58 to 0.84).",
            "claim_context_reading": {"status": "ok", "direction": "decrease", "abstained": False}
        }]
    }
    fake = FakeClient({"order": ["P1"], "causal_status": "SUPPORTED", "direction": "decrease",
                       "reasons": [{"paper_id": "P1", "sentence_ids": ["P1:s1"], "reason": "verified"}]})
    ranking.adjudicate_ranked([paper], "zelvoratide stroke", {
        "population": "adults with hypertension", "exposure": "zelvoratide",
        "comparator": "placebo", "outcome": "stroke", "direction": "decrease"
    }, top_k=1, client=fake)
    sent = fake.payloads[0]["papers"][0]
    assert sent["causal_context_packet"]["packet_id"] == "packet-1"
    assert sent["claim_transformer_readings"][0]["reading"]["direction"] == "decrease"


def _finding(study_id, direction, cohort, quote):
    return {
        "study_id": study_id, "finding": quote, "direction": direction,
        "population": "adults", "intervention": "treatment", "comparator": "placebo",
        "outcome": "stroke", "timeframe": "4 years", "design": "randomised trial",
        "measurement": "hazard ratio", "cohort_id": cohort,
        "source": "journal article", "report_id": study_id + "-report", "evidence_text": quote
    }


def test_cross_study_claude_runs_only_after_deterministic_eligible_comparison():
    fake = FakeClient({"assessments": [{
        "study_a": "S1", "study_b": "S2", "assessment": "supports_candidate",
        "evidence_ids": ["S1:e1", "S2:e1"], "reason": "quotes support opposite directions"
    }]})
    result = adjudicate_study_synthesis([
        _finding("S1", "positive", "cohort-a", "Treatment increased stroke risk."),
        _finding("S2", "negative", "cohort-b", "Treatment decreased stroke risk.")
    ], fake)
    assert result["claude_adjudication"]["status"] == "completed"
    assert result["pairwise_comparisons"][0]["classification"] == "direct_conflict_candidate"
    assert result["claude_adjudication"]["assessments"][0]["assessment"] == "supports_candidate"


def test_unknown_cohort_identity_abstains_without_calling_claude():
    fake = FakeClient({"assessments": []})
    result = adjudicate_study_synthesis([
        _finding("S1", "positive", "unknown", "Treatment increased stroke risk."),
        _finding("S2", "negative", "cohort-b", "Treatment decreased stroke risk.")
    ], fake)
    assert result["claude_adjudication"]["status"] == "abstained"
    assert not fake.payloads


def test_no_claude_client_is_explicit_abstention():
    result = adjudicate_study_synthesis([
        _finding("S1", "positive", "cohort-a", "Treatment increased stroke risk."),
        _finding("S2", "negative", "cohort-b", "Treatment decreased stroke risk.")
    ])
    assert result["claude_adjudication"] == {
        "status": "abstained", "reason": "claude_client_unavailable"
    }
