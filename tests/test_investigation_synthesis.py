"""M2 investigation journey (steps 1, 6, 7, 8) and gate G8 repeatability, offline with mock verifiers.

Step 1: a durable investigation (question, scope, settings, event log) in the workspace store.
Step 6: claim checks recorded as replayable audit records on the investigation.
Step 7: a structured synthesis separating facts, interpretations, uncertainty, contradictions, missing evidence.
Step 8: the synthesis is persisted, verified, and a re-run on frozen inputs is compared (G8).
"""
import copy

import pytest

from sycophancy_search.claim_audit import run_audited_claim_check
from sycophancy_search.claim_eligibility import EligibilityPolicy
from sycophancy_search.claim_verification import verify_claim_checked
from sycophancy_search.investigation import (attach_claim_audit, attach_synthesis, create_investigation,
                                             get_investigation, list_investigations, record_event,
                                             verify_investigation_log)
from sycophancy_search.investigation_synthesis import (SECTIONS, build_synthesis, compare_syntheses,
                                                       verify_synthesis)
from sycophancy_search.workspace_store import WorkspaceStore

QUESTION = "Does Drug X reduce mortality in adults?"
CLAIM_A = "Drug X reduced mortality by 20% in adults compared with placebo."
CLAIM_B = "Drug X reduced hospital admissions in adults."
SUPPORT = "In adults, Drug X reduced mortality by 20% compared with placebo."
AGAINST = "In adults, Drug X did not reduce mortality compared with placebo."
FIXED = "2026-12-16T00:00:00+00:00"


def row(eid, text, **extra):
    return {"evidence_id": eid, "paper_id": eid, "doi": f"10.1/{eid}", "text": text, "page": 3,
            "source_class": "peer_reviewed_article", "publication_date": "2022", **extra}


class Mock:
    def __init__(self, table, model="mock-7b"):
        self.table, self.model = table, model

    def describe(self):
        return {"verifier": "mock", "model": self.model, "model_digest": "sha256:" + "c" * 64,
                "prompt_version": "mock-prompt-v1"}

    def __call__(self, claim, item):
        return dict(self.table.get(item.evidence_id, {"relation": "neutral", "confidence": 0.9, "quote": "",
                                                      "rationale": "n/a"}))


def j(relation, quote):
    return {"relation": relation, "confidence": 0.97, "quote": quote, "rationale": "mock"}


def audits(model="mock-7b", min_confidence=0.65):
    v = Mock({"S": j("supports", SUPPORT), "C": j("contradicts", AGAINST)}, model=model)
    a = run_audited_claim_check(CLAIM_A, [row("S", SUPPORT), row("C", AGAINST), row("OLD", SUPPORT,
                                publication_date="1999")], verifier=v, min_confidence=min_confidence,
                                eligibility=EligibilityPolicy(published_after="2010"), clock=lambda: FIXED)
    b = run_audited_claim_check(CLAIM_B, [], verifier=v, min_confidence=min_confidence, clock=lambda: FIXED)
    return [a, b]


DOCUMENT = {"file_name": "scan.pdf", "document_sha256": "d" * 64, "record_sha256": "e" * 64,
            "ingestion_version": "formidable-document-ingestion-v1", "status": "ingested_with_warnings",
            "pages": [{"page": 1, "text_status": "extracted", "ocr_status": "not_needed"},
                      {"page": 2, "text_status": "no_text", "ocr_status": "unavailable"}]}


def synth(**kw):
    return build_synthesis(QUESTION, kw.pop("results", None) or audits(), documents=[DOCUMENT],
                           settings={"max_claims": 5}, clock=lambda: FIXED, **kw)


# ---- step 7: sections, citations, run metadata

def test_sections_separate_facts_interpretation_uncertainty_contradiction_and_missing():
    s = synth()
    assert set(s["sections"]) == set(SECTIONS)
    facts = s["sections"]["observed_facts"]
    assert {(f["statement"], f["relation_to_claim_part"]) for f in facts} == {(SUPPORT, "supports"),
                                                                             (AGAINST, "contradicts")}
    assert all(f["kind"] == "verbatim_source_statement" and f["citations"][0]["quote_verified"] for f in facts)
    interp = s["sections"]["interpretations"]
    assert [i["outcome"] for i in interp] == ["conflicting"]
    assert {c["source_id"] for c in interp[0]["citations"]} == {"S", "C"}
    assert [u["outcome"] for u in s["sections"]["uncertainty"]] == ["conflicting"]
    contra = s["sections"]["contradictory_evidence"][0]
    assert contra["sources_disagree"] is True
    assert [c["source_id"] for c in contra["supporting_citations"]] == ["S"]
    assert [c["source_id"] for c in contra["contradicting_citations"]] == ["C"]
    missing = {m["kind"] for m in s["sections"]["missing_evidence"]}
    assert missing == {"claim_part_not_checked", "evidence_excluded", "document_page_without_usable_text"}
    excluded = next(m for m in s["sections"]["missing_evidence"] if m["kind"] == "evidence_excluded")
    assert excluded["evidence_id"] == "OLD" and "published_before_window" in excluded["reasons"]
    assert excluded["citations"][0]["identifier"] == "10.1/OLD"
    page = next(m for m in s["sections"]["missing_evidence"] if m["kind"] == "document_page_without_usable_text")
    assert page["citations"][0]["locator"] == {"page": 2} and "ocr:unavailable" in page["reasons"]
    for name in SECTIONS:
        assert all("citations" in item and "item_id" in item for item in s["sections"][name])


def test_run_metadata_records_config_versions_and_input_digests():
    s = synth()
    meta = s["run_metadata"]
    assert meta["config"]["settings"] == {"max_claims": 5}
    assert meta["config"]["claims"][0]["verifier"]["model"] == "mock-7b"
    assert meta["versions"]["check_policy_versions"] == ["formidable-claim-checks-v2"]
    assert meta["versions"]["ingestion_versions"] == ["formidable-document-ingestion-v1"]
    assert len(meta["inputs"]["claims"]) == 2 and all(len(c["evidence_set_sha256"]) == 64
                                                      for c in meta["inputs"]["claims"])
    assert all(len(x) == 64 for x in meta["upstream_audit_records"])
    assert meta["inputs"]["documents"] == [{"document_sha256": "d" * 64, "record_sha256": "e" * 64}]
    assert len(meta["reproducibility_manifest_sha256"]) == 64
    assert verify_synthesis(s)["valid"]


def test_accepts_bare_verification_outputs():
    out = verify_claim_checked(CLAIM_A, [row("S", SUPPORT)], verifier=Mock({"S": j("supports", SUPPORT)}))
    s = build_synthesis(QUESTION, [out], clock=lambda: FIXED)
    assert [i["outcome"] for i in s["sections"]["interpretations"]] == ["supported"]
    assert s["run_metadata"]["upstream_audit_records"] == [None]
    with pytest.raises(ValueError):
        build_synthesis(QUESTION, [{"not": "a result"}])
    with pytest.raises(ValueError):
        build_synthesis(" ", [out])


def test_tampered_synthesis_or_audit_input_is_rejected():
    s = synth()
    bad = copy.deepcopy(s)
    bad["sections"]["interpretations"][0]["outcome"] = "supported"
    assert verify_synthesis(bad)["reason"] == "item_digest_mismatch"
    bad = copy.deepcopy(s)
    bad["run_metadata"]["config"]["settings"]["max_claims"] = 50
    assert verify_synthesis(bad)["reason"] == "config_digest_mismatch"
    results = audits()
    results[0]["output"]["outcome"] = "supported"
    with pytest.raises(ValueError):
        build_synthesis(QUESTION, results)


# ---- G8 repeatability

def test_g8_same_frozen_inputs_give_identical_comparable_output():
    a, b = synth(), build_synthesis(QUESTION, audits(), documents=[DOCUMENT], settings={"max_claims": 5},
                                    clock=lambda: "2027-03-01T00:00:00+00:00")
    assert a["content_sha256"] == b["content_sha256"] and a["synthesis_sha256"] == b["synthesis_sha256"]
    cmp = compare_syntheses(a, b)
    assert cmp["verdict"] == "repeatable" and cmp["comparable"] and cmp["explanations"] == []


def test_g8_config_change_is_explained():
    a = synth()
    b = build_synthesis(QUESTION, audits(min_confidence=0.99), documents=[DOCUMENT], settings={"max_claims": 5},
                        clock=lambda: FIXED)
    cmp = compare_syntheses(a, b)
    causes = {e["cause"] for e in cmp["explanations"]}
    assert "configuration_changed" in causes
    changed = next(e for e in cmp["explanations"] if e["cause"] == "configuration_changed")["changed"]
    assert any(k.endswith("min_confidence") for k in changed)
    assert cmp["verdict"] == "explained_difference" and cmp["comparable"] is True


def test_g8_input_and_model_change_is_explained_with_section_diff():
    a = synth()
    b = build_synthesis(QUESTION, audits(model="mock-8b")[:1], documents=[DOCUMENT], settings={"max_claims": 5},
                        clock=lambda: FIXED)
    cmp = compare_syntheses(a, b)
    assert cmp["verdict"] == "explained_difference" and not cmp["comparable"]
    causes = {e["cause"] for e in cmp["explanations"]}
    assert {"inputs_changed", "configuration_changed"} <= causes
    assert "missing_evidence" in cmp["section_differences"]


def test_g8_verifier_output_change_is_explained():
    a = synth()
    flaky = Mock({"S": j("neutral", ""), "C": j("contradicts", AGAINST)})
    rec = run_audited_claim_check(CLAIM_A, [row("S", SUPPORT), row("C", AGAINST), row("OLD", SUPPORT,
                                  publication_date="1999")], verifier=flaky,
                                  eligibility=EligibilityPolicy(published_after="2010"), clock=lambda: FIXED)
    b = synth(results=[rec, audits()[1]])
    cmp = compare_syntheses(a, b)
    assert cmp["comparable"] and cmp["same_config"] and cmp["verdict"] == "explained_difference"
    assert [e["cause"] for e in cmp["explanations"]] == ["verifier_outputs_changed"]


def test_g8_unexplained_difference_is_flagged():
    a = synth()
    b = copy.deepcopy(a)
    b["sections"]["observed_facts"] = b["sections"]["observed_facts"][:1]
    from sycophancy_search.investigation_synthesis import _digest
    b["content_sha256"] = _digest(b["sections"])
    b["synthesis_sha256"] = _digest({k: b[k] for k in ("schema", "schema_version", "question", "sections",
                                                       "run_metadata")})
    cmp = compare_syntheses(a, b)
    assert cmp["verdict"] == "unexplained_difference"
    assert cmp["explanations"][0]["cause"] == "unexplained"


# ---- steps 1, 6, 8: durable investigation with hash-chained event log

def test_investigation_journey_persists_across_reopen(tmp_path):
    store = WorkspaceStore(tmp_path / "ws")
    project = store.create_project("Drug X review")
    inv = create_investigation(store, project["id"], QUESTION, scope={"population": "adults"},
                               settings={"verifier": "mock", "api_key": "sk-should-not-be-stored-123456"},
                               clock=lambda: FIXED)
    assert inv["investigation_id"].startswith("investigation_") and inv["created_at"] == FIXED
    assert "api_key" not in inv["settings"]
    results = audits()
    for rec in results:
        attach_claim_audit(store, project["id"], inv["investigation_id"], rec, clock=lambda: FIXED)
    s = synth(results=results)
    saved = attach_synthesis(store, project["id"], inv["investigation_id"], s, clock=lambda: FIXED)
    record_event(store, project["id"], inv["investigation_id"], "note_added", {"text": "Needs human review."},
                 clock=lambda: FIXED)

    reopened = WorkspaceStore(tmp_path / "ws")
    loaded = get_investigation(reopened, project["id"], inv["investigation_id"])
    assert loaded["question"] == QUESTION and loaded["scope"] == {"population": "adults"}
    assert [e["type"] for e in loaded["events"]] == ["investigation_created", "claim_audit_recorded",
                                                     "claim_audit_recorded", "synthesis_recorded", "note_added"]
    assert verify_investigation_log(loaded)["valid"]
    synth_event = loaded["events"][3]["data"]
    assert synth_event["content_sha256"] == s["content_sha256"] and synth_event["artifact_id"] == saved["artifact_id"]
    stored = next(a for a in reopened.get_project(project["id"])["artifacts"] if a["id"] == saved["artifact_id"])
    assert verify_synthesis(stored["payload"])["valid"]
    assert list_investigations(reopened, project["id"])[0]["event_count"] == 5


def test_event_log_tampering_is_detected_and_blocks_appends(tmp_path):
    store = WorkspaceStore(tmp_path / "ws")
    project = store.create_project("P")
    inv = create_investigation(store, project["id"], QUESTION, clock=lambda: FIXED)
    record_event(store, project["id"], inv["investigation_id"], "note_added", {"text": "one"}, clock=lambda: FIXED)
    loaded = get_investigation(store, project["id"], inv["investigation_id"])
    bad = copy.deepcopy(loaded)
    bad["events"][1]["data"]["text"] = "edited"
    assert verify_investigation_log(bad)["reason"] == "event_digest_mismatch"
    bad = copy.deepcopy(loaded)
    bad["events"] = bad["events"][1:]
    assert not verify_investigation_log(bad)["valid"]
    # Persist a tampered log, then appending must refuse.
    p = store.get_project(project["id"])
    art = next(a for a in p["artifacts"] if a["id"] == inv["artifact_id"])
    art["payload"]["events"][1]["data"]["text"] = "edited"
    store.update_project(p)
    with pytest.raises(ValueError):
        record_event(store, project["id"], inv["investigation_id"], "note_added", {"text": "two"})


def test_settings_scope_update_close_and_validation(tmp_path):
    store = WorkspaceStore(tmp_path / "ws")
    project = store.create_project("P")
    inv = create_investigation(store, project["id"], QUESTION, settings={"top_k": 10})
    record_event(store, project["id"], inv["investigation_id"], "settings_updated", {"settings": {"top_k": 5}})
    record_event(store, project["id"], inv["investigation_id"], "scope_updated", {"scope": {"years": "2010-2024"}})
    loaded = get_investigation(store, project["id"], inv["investigation_id"])
    assert loaded["settings"] == {"top_k": 5} and loaded["settings_sha256"] != inv["settings_sha256"]
    assert loaded["scope"] == {"years": "2010-2024"}
    record_event(store, project["id"], inv["investigation_id"], "investigation_closed", {})
    with pytest.raises(ValueError):
        record_event(store, project["id"], inv["investigation_id"], "note_added", {"text": "late"})
    with pytest.raises(ValueError):
        record_event(store, project["id"], inv["investigation_id"], "made_up_event", {})
    with pytest.raises(ValueError):
        create_investigation(store, project["id"], "  ")
    with pytest.raises(ValueError):
        get_investigation(store, project["id"], "../../etc")
    with pytest.raises(KeyError):
        get_investigation(store, project["id"], "investigation_000000000000")
