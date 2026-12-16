"""CV-01 verifier integration metadata, CV-07 visible disagreement, CV-08 quote provenance,
CV-10 persisted, replayable audit records (mock verifiers only; no model is called)."""
import copy

import pytest

from sycophancy_search.claim_audit import (AUDIT_ARTIFACT_TYPE, ClaimAuditError, ReplayVerifier, load_claim_audit,
                                           replay_claim_audit, run_audited_claim_check, save_claim_audit,
                                           verifier_input_digest, verify_audit_record)
from sycophancy_search.claim_eligibility import EligibilityPolicy
from sycophancy_search.claim_verification import VerifierUnavailable, verify_claim_checked
from sycophancy_search.evidence_intelligence import EvidenceItem
from sycophancy_search.workspace_store import WorkspaceStore

CLAIM = "Drug X reduced mortality by 20% in adults compared with placebo."
GOOD = "In adults, Drug X reduced mortality by 20% compared with placebo."
AGAINST = "In adults, Drug X did not reduce mortality compared with placebo."
DOC = "a" * 64


def row(eid, text, **extra):
    return {"evidence_id": eid, "paper_id": eid, "doi": f"10.1/{eid}", "text": text, "page": 4,
            "section": "Results", "source_class": "peer_reviewed_article", "document_sha256": DOC,
            "retrieval_version": "index-2026-12-01", "retrieved_at": "2026-12-15T10:00:00+00:00", **extra}


class Mock:
    """Deterministic mock verifier with model metadata; table maps evidence id -> judgment."""

    def __init__(self, table, model="mock-7b"):
        self.table, self.model, self.calls = table, model, 0

    def describe(self):
        return {"verifier": "mock", "model": self.model, "model_digest": "sha256:" + "b" * 64,
                "prompt_version": "mock-prompt-v1"}

    def __call__(self, claim, item):
        self.calls += 1
        value = self.table[item.evidence_id]
        if isinstance(value, Exception):
            raise value
        return dict(value)


def j(relation, quote, confidence=0.97):
    return {"relation": relation, "confidence": confidence, "quote": quote, "rationale": "mock"}


FIXED = "2026-12-16T00:00:00+00:00"


def audited(table=None, rows=None, **kw):
    rows = rows or [row("E1", GOOD)]
    table = table or {"E1": j("supports", GOOD)}
    return run_audited_claim_check(CLAIM, rows, verifier=Mock(table), clock=lambda: FIXED, **kw)


def test_cv01_records_model_version_config_and_exact_inputs():
    rec = audited()
    assert rec["config"]["verifier"] == {"verifier": "mock", "model": "mock-7b", "model_digest": "sha256:" + "b" * 64,
                                         "prompt_version": "mock-prompt-v1"}
    assert rec["config"]["min_confidence"] == 0.65 and rec["config"]["top_k"] == 10
    assert rec["config"]["check_policy_version"] == "formidable-claim-checks-v2"
    assert rec["config"]["eligibility_policy"]["policy_version"] == "formidable-evidence-eligibility-v1"
    call = rec["verifier_calls"][0]
    item = EvidenceItem.from_dict(row("E1", GOOD))
    assert call["evidence_id"] == "E1" and call["claim_part"] == CLAIM and call["status"] == "ok"
    assert call["input_sha256"] == verifier_input_digest(CLAIM, item)
    assert call["output"]["relation"] == "supports"
    assert rec["evidence_set"]["rows"] == [row("E1", GOOD)]
    assert rec["output"]["outcome"] == "supported" and rec["created_at"] == FIXED


def test_cv08_quote_level_provenance_in_references():
    ref = audited()["output"]["atomic_claims"][0]["supporting_evidence"][0]
    assert ref["quote"] == GOOD and ref["quote_verified"] is True
    assert ref["identifier"] == "10.1/E1"
    assert ref["locator"]["page"] == 4 and ref["locator"]["section"] == "Results"
    assert ref["locator"]["char_start"] == 0 and ref["locator"]["char_end"] == len(GOOD)
    prov = ref["provenance"]
    assert prov["document_sha256"] == DOC and len(prov["checked_text_sha256"]) == 64
    assert prov["retrieval"] == {"retrieval_version": "index-2026-12-01", "retrieved_at": "2026-12-15T10:00:00+00:00"}


def test_cv07_source_disagreement_stays_visible():
    rec = audited({"E1": j("supports", GOOD), "E2": j("contradicts", AGAINST)},
                  [row("E1", GOOD), row("E2", AGAINST)])
    part = rec["output"]["atomic_claims"][0]
    assert part["outcome"] == "conflicting"
    assert part["disagreement"]["supporting_sources"] == ["E1"]
    assert part["disagreement"]["contradicting_sources"] == ["E2"]
    assert part["disagreement"]["sources_disagree"] is True
    assert [r["source_id"] for r in part["contradicting_evidence"]] == ["E2"]


def test_cv07_overridden_verifier_positions_are_listed():
    wrong = "In children, Drug X reduced mortality by 20% compared with placebo."
    out = verify_claim_checked(CLAIM, [row("E1", wrong)], verifier=Mock({"E1": j("supports", wrong)}))
    overridden = out["atomic_claims"][0]["disagreement"]["overridden_positions"]
    assert overridden[0]["source_id"] == "E1" and overridden[0]["verifier_relation"] == "supports"
    assert "population_mismatch" in overridden[0]["restrictions"]


def test_cv09_unavailable_verifier_is_recorded_and_unverified():
    rec = audited({"E1": VerifierUnavailable("timeout")})
    assert rec["output"]["outcome"] == "unverified"
    assert rec["verifier_calls"][0]["status"] == "unavailable"
    rec = run_audited_claim_check(CLAIM, [row("E1", GOOD)], verifier=None, clock=lambda: FIXED)
    assert rec["output"]["outcome"] == "unverified" and rec["config"]["verifier"] is None


def test_cv10_record_digest_is_stable_and_tamper_evident():
    a, b = audited(), run_audited_claim_check(CLAIM, [row("E1", GOOD)], verifier=Mock({"E1": j("supports", GOOD)}),
                                              clock=lambda: "2027-01-01T00:00:00+00:00")
    assert a["record_sha256"] == b["record_sha256"]  # timestamp is outside the digest
    assert verify_audit_record(a)["valid"]
    for path, value in ((("output", "outcome"), "contradicted"), (("claim_input", "text"), "Other claim."),
                        (("config", "min_confidence"), 0.1)):
        bad = copy.deepcopy(a)
        bad[path[0]][path[1]] = value
        assert not verify_audit_record(bad)["valid"]
    bad = copy.deepcopy(a)
    bad["evidence_set"]["rows"][0]["text"] = "edited"
    assert verify_audit_record(bad)["reason"] == "evidence_digest_mismatch"
    assert not verify_audit_record({"schema": "x"})["valid"]


def test_cv10_replay_without_model_reproduces_outcome():
    rec = audited({"E1": j("supports", GOOD), "E2": j("contradicts", AGAINST)},
                  [row("E1", GOOD), row("E2", AGAINST)])
    replay = replay_claim_audit(rec)
    assert replay["mode"] == "recorded_verifier_outputs"
    assert replay["reproduced"] is True and replay["differences"] == []
    assert replay["replayed_output"]["verifier"]["replay"] is True


def test_cv10_replay_with_live_verifier_reports_differences():
    rec = audited()
    replay = replay_claim_audit(rec, verifier=Mock({"E1": j("neutral", "")}, model="mock-8b"))
    assert replay["reproduced"] is False and replay["mode"] == "live_verifier"
    fields = {(d["scope"], d["field"]) for d in replay["differences"]}
    assert ("claim", "outcome") in fields and ("part", "outcome") in fields


def test_cv10_replay_refuses_tampered_record_and_unknown_inputs():
    rec = audited()
    bad = copy.deepcopy(rec)
    bad["output"]["outcome"] = "contradicted"
    with pytest.raises(ClaimAuditError):
        replay_claim_audit(bad)
    with pytest.raises(VerifierUnavailable):
        ReplayVerifier(rec["verifier_calls"])("A different claim.", EvidenceItem.from_dict(row("E1", GOOD)))


def test_cv10_eligibility_policy_is_replayed():
    rec = audited(rows=[row("E1", GOOD), row("OLD", GOOD, publication_date="2001")],
                  table={"E1": j("supports", GOOD), "OLD": j("supports", GOOD)},
                  eligibility=EligibilityPolicy(published_after="2010"))
    assert [x["evidence_id"] for x in rec["output"]["excluded_evidence"]] == ["OLD"]
    assert replay_claim_audit(rec)["reproduced"] is True


def test_cv10_persisted_in_workspace_and_loaded(tmp_path):
    store = WorkspaceStore(tmp_path / "ws")
    project = store.create_project("Claims")
    rec = audited()
    artifact = save_claim_audit(store, project["id"], rec)
    assert artifact["type"] == AUDIT_ARTIFACT_TYPE
    reopened = WorkspaceStore(tmp_path / "ws")
    loaded = load_claim_audit(reopened, project["id"], artifact["id"])
    assert loaded["record_sha256"] == rec["record_sha256"]
    assert replay_claim_audit(loaded)["reproduced"] is True
    bad = copy.deepcopy(rec)
    bad["output"]["outcome"] = "supported!"
    with pytest.raises(ClaimAuditError):
        save_claim_audit(store, project["id"], bad)


def test_evidence_must_be_serialisable_rows():
    with pytest.raises(TypeError):
        run_audited_claim_check(CLAIM, "not a list")
    with pytest.raises(ClaimAuditError):
        run_audited_claim_check(CLAIM, [row("E1", GOOD, extra=object())])
