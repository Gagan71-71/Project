"""Deterministic tests for scripts/ops/causal_evidence_run.py (no network, no real model)."""
from __future__ import annotations

import importlib.util
import types
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("causal_evidence_run", ROOT / "scripts/ops/causal_evidence_run.py")
cer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cer)

PROXY = "http://proxy.example.test:3128"
ARGS = types.SimpleNamespace(per_provider=5, extract_per_query=6, model_timeout=5)
CONFIGURED = {"configured": True, "endpoint_host": "model.example.test", "reason": "", "variables_present": {}}
NOT_CONFIGURED = {"configured": False, "endpoint_host": None, "reason": "missing: RESEARCH_LLM_ENDPOINT",
                  "variables_present": {}}

# Fixture abstracts are realistic in length (the targeted run needs at least 120 characters)
# and state their design, because the design decides whether a causal label can stand.
ABSTRACTS = {
    "10.1/htn-stroke": ("Blood pressure and stroke: a Mendelian randomization study",
                        "In this Mendelian randomization study of 400,000 adults, sustained hypertension increases "
                        "the risk of stroke, with genetically predicted systolic blood pressure as the instrument."),
    "10.1/svd-null": ("Small vessel disease and recurrent stroke: a prospective cohort",
                      "In a prospective cohort of 1,204 patients followed for five years, cerebral small vessel "
                      "disease was not associated with recurrent stroke in this sample."),
    "10.1/mediation": ("Hypertension, white matter hyperintensities and stroke: a cohort study",
                       "In a population-based cohort of 3,100 adults, the effect of hypertension on stroke was "
                       "mediated by white matter hyperintensities in mediation analysis."),
    "10.1/chain-a": ("Arterial remodeling in spontaneously hypertensive rats",
                     "In spontaneously hypertensive rats compared with normotensive controls, hypertension causes "
                     "arterial remodeling in resistance arteries over twelve weeks of follow-up."),
    "10.1/chain-b": ("Arterial remodeling and lacunar infarcts: a Mendelian randomization analysis",
                     "In this Mendelian randomization analysis of 250,000 adults, genetically proxied arterial "
                     "remodeling leads to lacunar infarcts in older adults with vascular risk factors."),
    "10.1/cohort-htn": ("Systolic blood pressure and incident stroke: a prospective cohort",
                        "In a prospective cohort of 12,000 adults followed for 15 years, higher systolic blood "
                        "pressure increased the risk of incident stroke after adjustment for age and sex."),
    "10.1/pah": ("Pulmonary arterial hypertension and right ventricular remodeling",
                 "Pulmonary arterial hypertension causes pulmonary vascular remodeling and right ventricular "
                 "failure; we followed 120 patients with PAH for two years and measured pulmonary artery pressure."),
}
CLAIMS = {  # doi -> (cause, effect, relationship_type, negation)
    "10.1/htn-stroke": ("hypertension", "stroke", "direct_causal", False),
    "10.1/svd-null": ("cerebral small vessel disease", "recurrent stroke", "null_no_effect", True),
    "10.1/mediation": ("hypertension", "stroke", "direct_causal", False),
    "10.1/chain-a": ("hypertension", "arterial remodeling", "direct_causal", False),
    "10.1/chain-b": ("arterial remodeling", "lacunar infarcts", "direct_causal", False),
    "10.1/cohort-htn": ("higher systolic blood pressure", "incident stroke", "direct_causal", False),
    "10.1/pah": ("pulmonary arterial hypertension", "pulmonary vascular remodeling", "direct_causal", False),
}
CORE = ["10.1/htn-stroke", "10.1/svd-null", "10.1/mediation", "10.1/chain-a", "10.1/chain-b"]


class FakeClient:
    model = "deterministic-test-model"

    def complete_json(self, system, payload):
        if payload.get("task") == "evaluate_claim_without_overstating_causality":
            prop = payload["proposition"]
            neg = prop.get("relationship_type") == "null_no_effect"
            return {"relationship_type": prop.get("relationship_type"), "evidence_tier": "tier_2_strong_empirical",
                    "hedging_detected": False, "negation_detected": neg, "reverse_direction_detected": False,
                    "statistical_anchors": [], "caveats": ["abstract only"],
                    "reasoning": "Deterministic test verdict grounded in the supplied quote."}
        page = payload["pages"][0]
        doi = payload["paper_id"].split(":", 1)[1]
        cause, effect, kind, _ = CLAIMS[doi]
        return {"global_anchor": {}, "causal_propositions": [{
            "cause": cause, "relationship": "affects", "effect": effect, "proposition": f"{cause} -> {effect}",
            "relationship_type": kind, "evidence_tier": "tier_2_strong_empirical",
            "evidence_id": page["evidence_id"], "exact_quote": page["text"], "caveats": ["abstract only"]}]}


def fake_search_all(dois):
    def _search_all(q, per_provider=50, providers=None, return_diagnostics=False):
        rows = [{"title": ABSTRACTS[d][0], "doi": d, "abstract": ABSTRACTS[d][1], "source": "Europe PMC",
                 "pmid": "1" + str(i), "year": 2020} for i, d in enumerate(dois)]
        stats = [{"provider": name, "records_returned": len(rows) if name == "Europe PMC" else 1,
                  "status": "success", "http_statuses": [200], "cache_hits": 0} for name in providers]
        return rows, [], stats
    return _search_all


def run_with(dois, *, client, model, env=PROXY):
    with patch.dict("os.environ", {"SYCO_PUBLIC_EGRESS_PROXY": env}, clear=False), \
            patch("sycophancy_search.runtime_config.DEFAULT_ENV_FILE", ROOT / "no-such.env"), \
            patch("sycophancy_search.engine.search_all", side_effect=fake_search_all(dois)):
        return cer.run(ARGS, client=client, model=model)


def rel(report, rid):
    return next(r for r in report["relationships"] if r["id"] == rid)


def test_no_proxy_makes_no_request():
    called = []
    with patch.dict("os.environ", {"SYCO_PUBLIC_EGRESS_PROXY": ""}, clear=False), \
            patch("sycophancy_search.runtime_config.DEFAULT_ENV_FILE", ROOT / "no-such.env"):
        report = cer.run(ARGS, run_search=lambda *a, **k: called.append(1))
    assert report["result"] == "BLOCKED_PROXY_NOT_CONFIGURED"
    assert called == []


def test_without_model_every_relationship_abstains_and_triage_is_not_evidence():
    report = run_with(list(ABSTRACTS), client=None, model=NOT_CONFIGURED)
    assert report["retrieval"]["status"] == "PASS"
    assert report["extraction"]["status"] == "NOT_RUN_MODEL_NOT_CONFIGURED"
    for r in report["relationships"]:
        assert r["verdict"] == "ABSTAIN_NOT_ADJUDICATED"
        assert r["validated_edges"] == []
    cand = rel(report, "R4")["lexical_candidates_not_evidence"]
    assert cand and all(c["exact_sentence"] in ABSTRACTS[c["paper"].split(":", 1)[1]][1] for c in cand)
    assert report["mediation"]["verdict"] == "ABSTAIN_NOT_ADJUDICATED"
    assert report["scientific_validity"].startswith("NOT_ASSESSED")


def test_model_run_keeps_causal_null_and_mediation_separate():
    report = run_with(CORE, client=FakeClient(), model=CONFIGURED)
    assert report["extraction"]["status"] == "RAN"
    assert report["scientific_validity"].startswith("NOT_INDEPENDENTLY_VALIDATED")
    r4 = rel(report, "R4")
    assert r4["verdict"] == "CAUSAL_CLAIMS_FOUND_IN_LITERATURE"
    assert all(e["exact_quote"] in {v[1] for v in ABSTRACTS.values()} for e in r4["validated_edges"])
    r3 = rel(report, "R3")  # the null finding is negated, so it is not a graph edge but must still be recorded
    assert r3["verdict"] == "NULL_CLAIMS_ONLY"
    assert any("negation_detected" in c["gatekeeper_flags"] for c in r3["reviewed_claims_incl_null_and_hedged"])
    assert report["mediation"]["verdict"] == "EXPLICIT_MEDIATION_CLAIMS_FOUND"
    assert any(q["paper"] == "doi:10.1/mediation" for q in report["mediation"]["validated_mediation_quotes"])


def test_connected_edges_are_never_treated_as_mediation():
    report = run_with(["10.1/chain-a", "10.1/chain-b", "10.1/htn-stroke"], client=FakeClient(), model=CONFIGURED)
    assert rel(report, "R1")["verdict"] == "CAUSAL_CLAIMS_FOUND_IN_LITERATURE"
    assert rel(report, "R4")["verdict"] == "CAUSAL_CLAIMS_FOUND_IN_LITERATURE"
    assert report["mediation"]["verdict"] == "ABSTAIN_NO_EXPLICIT_MEDIATION_CLAIM"
    assert report["mediation"]["validated_mediation_quotes"] == []


def test_model_status_never_reports_the_key():
    status = cer.model_status({"RESEARCH_LLM_ENDPOINT": "https://your-approved-provider.example/v1/chat/completions",
                               "RESEARCH_LLM_API_KEY": "sk-SENTINEL-123", "RESEARCH_LLM_MODEL": "m"})
    assert status["configured"] is False and "placeholder" in status["reason"]
    assert "SENTINEL" not in repr(status)
    missing = cer.model_status({})
    assert missing["configured"] is False and "RESEARCH_LLM_API_KEY" in missing["reason"]


class LimitedClient(FakeClient):
    """Answers two model calls, then reports the subscription limit like ClaudeCodeClient."""

    def __init__(self):
        self.calls, self.limit = 0, None

    def complete_json(self, system, payload):
        from sycophancy_search.claude_code_client import UsageLimitReached
        if self.calls >= 2:
            self.limit = "Claude reported a usage or rate limit"
            raise UsageLimitReached(self.limit)
        self.calls += 1
        return super().complete_json(system, payload)

    def usage_summary(self):
        return {"backend": "claude-code", "model_calls": self.calls, "cache_hits": 0, "call_budget": 60,
                "budget_used_pct": 3.3, "input_tokens": 0, "output_tokens": 0, "limit_reached": self.limit}


def test_limit_mid_run_pauses_with_a_resume_note_and_keeps_what_finished():
    args = types.SimpleNamespace(**vars(ARGS), max_model_calls=60, model_cache="outputs/x.jsonl")
    with patch.dict("os.environ", {"SYCO_PUBLIC_EGRESS_PROXY": PROXY}, clear=False), \
            patch("sycophancy_search.runtime_config.DEFAULT_ENV_FILE", ROOT / "no-such.env"), \
            patch("sycophancy_search.engine.search_all", side_effect=fake_search_all(CORE)):
        report = cer.run(args, client=LimitedClient(), model=CONFIGURED)
    assert report["retrieval"]["status"] == "PASS"
    assert report["handoff"]["status"] == "PAUSED_AT_LIMIT"
    assert "x.jsonl" in report["handoff"]["resume"]
    assert report["model_usage"]["limit_reached"]


def test_cohort_causal_wording_is_reported_as_association_not_causation():
    report = run_with(["10.1/cohort-htn"], client=FakeClient(), model=CONFIGURED)
    r4 = rel(report, "R4")
    assert r4["verdict"] == "ASSOCIATION_ONLY"
    edge = r4["validated_edges"][0]
    assert edge["relationship_type"] == "association_correlation"
    assert edge["design_category"] == "observational_study"
    claim = r4["reviewed_claims_incl_null_and_hedged"][0]
    assert any("causal label lowered" in c for c in claim["caveats"])
    assert edge["evidence_tier"] == "tier_3_correlational_exploratory"  # capped, never raised


def test_pulmonary_hypertension_is_excluded_before_any_model_call():
    client = FakeClient()
    calls = []
    original = client.complete_json
    client.complete_json = lambda system, payload: (calls.append(payload), original(system, payload))[1]
    report = run_with(["10.1/pah", "10.1/htn-stroke"], client=client, model=CONFIGURED)
    sel = report["selection"]
    pah = next(r for r in sel["per_paper"] if r["paper"] == "doi:10.1/pah")
    assert pah["decision"] == "excluded"
    assert any(r.startswith("non_systemic_hypertension_only") for r in pah["reasons"])
    assert all(p.get("paper_id") != "doi:10.1/pah" for p in calls if "pages" in p)
    assert sel["irrelevant_or_excluded"] == 1 and sel["relevant_eligible"] == 1
    assert sel["eligible_by_relationship"]["R4"] == 1


def test_report_shows_context_consumed_downstream_and_source_hashes():
    report = run_with(CORE, client=FakeClient(), model=CONFIGURED)
    ctx = report["context_transformer"]
    assert ctx["integration_status"] == "CONTEXT_CONSUMED_DOWNSTREAM"
    c = ctx["counts"]
    assert c["packets_valid"] == c["passed_to_extraction"] == c["passed_to_gatekeeper"] == len(CORE)
    assert report["extraction"]["causal_extraction_processed"] == len(CORE)  # each paper once across six queries
    hashes = report["reproducibility"]["source_hashes"]
    assert {h["paper"] for h in hashes} == {f"doi:{d}" for d in CORE}
    for edge in (e for r in report["relationships"] for e in r["validated_edges"]):
        assert edge["context_packet_id"].startswith("ctx-")


def test_limit_on_first_call_still_assesses_every_query_without_more_calls():
    class LimitAtOnce(LimitedClient):
        def __init__(self):
            super().__init__()
            self.attempts = 0

        def complete_json(self, system, payload):
            from sycophancy_search.claude_code_client import UsageLimitReached
            self.attempts += 1
            self.limit = "Claude reported a usage or rate limit"
            raise UsageLimitReached(self.limit)
    client = LimitAtOnce()
    args = types.SimpleNamespace(**vars(ARGS), max_model_calls=15, model_cache="outputs/x.jsonl")
    with patch.dict("os.environ", {"SYCO_PUBLIC_EGRESS_PROXY": PROXY}, clear=False), \
            patch("sycophancy_search.runtime_config.DEFAULT_ENV_FILE", ROOT / "no-such.env"), \
            patch("sycophancy_search.engine.search_all", side_effect=fake_search_all(CORE)):
        report = cer.run(args, client=client, model=CONFIGURED)
    assert client.attempts == 1                                   # stopped after the first refusal
    sel = report["selection"]
    assert sel["papers_assessed"] == len(CORE)                    # later queries were still assessed
    assert sel["eligible_by_relationship"]["R4"] >= 2
    assert sel["exclusion_and_skip_reasons"].get("stopped:usage_limit_reached", 0) >= 1
    assert report["extraction"]["stop_reason"] == "usage_limit_reached"
    assert report["handoff"]["status"] == "PAUSED_AT_LIMIT"
