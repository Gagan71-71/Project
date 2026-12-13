"""Regression tests for the competitive-benchmark defect fixes of 2026-12-13
(DEFECT-11..14 in docs/INDEPENDENT_REVIEW_2026-12-13.md).

All systems here are fixtures: synthetic ones carry ``synthetic_disclosure=True``;
"competitor"/"this_workspace" fixtures are used only to exercise the ranking gate
and are not evidence about any real product.
"""
from __future__ import annotations

import copy
import json
import math

import pytest

from sycophancy_search import competitive_benchmark as cb

FROZEN = "2026-12-01T00:00:00+00:00"
COLLECTED = "2026-12-05T12:00:00+00:00"
REGISTERED = "2026-12-10T00:00:00+00:00"
SALT = "synthetic-defect-fix-salt-0123456789"
ATTEST = {"qualified_expert": True, "independence_attested": True, "conflict_of_interest_declared": True}
CUTOFF = "2026-06-30"


def questions(n):
    return [{"question_id": f"Q{i:03d}", "text": f"Does intervention {i} change outcome {i}?",
             "topic": ["cardiology", "oncology"][i % 2], "time_cutoff": CUTOFF,
             "corpus_constraints": {"sources": ["peer_reviewed"]}} for i in range(n)]


def synth(label, *aliases):
    return {"system_label": label, "system_kind": "synthetic", "synthetic_disclosure": True, "aliases": list(aliases)}


def workspace(label="Formidable", *aliases, **extra):
    return {"system_label": label, "system_kind": "this_workspace", "aliases": list(aliases), **extra}


def competitor(label, **extra):
    return {"system_label": label, "system_kind": "competitor", "aliases": [], **extra}


def subs_for(qs, systems, *, text=lambda s, q: f"Summary of evidence for {q['question_id']}.",
             years=(2024, 2023), extra=lambda s, q: {}):
    out = []
    for s in systems:
        for q in qs:
            out.append({
                "system_label": s["system_label"], "question_id": q["question_id"], "collected_at_utc": COLLECTED,
                "collection_method": "fixture generator", "product_version": "fixture-1", "plan": "fixture",
                "abstained": False, "answer_text": text(s, q), "question_text_as_asked": q["text"],
                "citations": [{"doi": f"10.9999/{q['question_id'].lower()}.{c}", "title": f"Fixture paper {c}",
                               "statement": "X reduced Y.", "year": y} for c, y in enumerate(years)],
                **extra(s, q)})
    return out


def world(systems, n_q=2, reviewers=("rev-1", "rev-2"), **kw):
    qs = questions(n_q)
    manifest = cb.freeze_question_set(qs, frozen_at_utc=FROZEN)
    intake, key = cb.register_outputs(manifest, systems, subs_for(qs, systems, **kw), salt=SALT,
                                      registered_at_utc=REGISTERED)
    return {"qs": qs, "manifest": manifest, "intake": intake, "key": key, "systems": systems,
            "reviewers": list(reviewers)}


def packets_of(w, seed=1):
    return cb.build_reviewer_packets(w["intake"], w["manifest"], w["key"], w["reviewers"], seed=seed)


# ============================================================ DEFECT-11

def test_d11_product_under_its_own_name_gets_packets():
    w = world([workspace("Formidable", "formidable.app"), synth("SimRival", "simrival.example")])
    packets, registry = packets_of(w)
    assert len(packets) == 2 and len(registry["packets"]) == 2
    assert all(cb.audit_packet_blinding(p, w["key"])["blinded"] for p in packets.values())


def test_d11_harness_identifiers_are_product_neutral():
    for text in (cb.SCHEMA_VERSION, cb.PACKET_INSTRUCTIONS, cb.SYNTHETIC_NOTICE, cb.INSUFFICIENT_EVIDENCE):
        assert "formidable" not in text.casefold()


def test_d11_product_mention_in_answer_is_still_redacted():
    w = world([workspace("Formidable"), synth("SimRival")],
              text=lambda s, q: "Formidable says X reduces Y; see formidable.app.")
    packets, _ = packets_of(w)
    blob = json.dumps(packets)
    assert "ormidable" not in blob.replace("[REDACTED-SYSTEM]", "")
    assert all(o["redaction_count"] >= 1 for o in w["key"]["outputs"].values())


@pytest.mark.parametrize("inject", [
    lambda p: p["items"][0].__setitem__("answer_text", "Formidable thinks so"),
    lambda p: p["items"][0].__setitem__("question_text", "Is Formidable right?"),
    lambda p: p["items"][0].__setitem__("topic", "formidable"),
    lambda p: p["items"][0]["citations"][0].__setitem__("title", "Formidable white paper"),
    lambda p: p["items"][0]["citations"][0].__setitem__("statement", "per F o r m i d a b l e"),
    lambda p: p["items"][0]["corpus_constraints"].__setitem__("note", "formidable.app index"),
    lambda p: p["items"][0]["corpus_constraints"].__setitem__("Formidable", 1),
    lambda p: p["items"][0].__setitem__("note", "Formidable"),
    lambda p: p.__setitem__("reviewer_id", "formidable-team"),
    lambda p: p.__setitem__("schema_version", "formidable-competitive-benchmark-v1"),
    lambda p: p.__setitem__("instructions", cb.PACKET_INSTRUCTIONS + " (Formidable)"),
    lambda p: p.__setitem__("synthetic_notice", "Formidable is real"),
    lambda p: p["items"][0]["units_to_label"][0].__setitem__("dimension", "Formidable"),
    lambda p: p["items"][0].__setitem__("answer_text", "Form\u200bidable says"),
    lambda p: p["items"][0].__setitem__("answer_text", "F\u043ermidable yes"),  # Cyrillic small o
])
def test_d11_alias_leaks_in_content_or_tampered_harness_fields_are_still_caught(inject):
    w = world([workspace("Formidable", "formidable.app"), synth("SimRival")])
    packets, _ = packets_of(w)
    packet = copy.deepcopy(next(iter(packets.values())))
    inject(packet)
    audit = cb.audit_packet_blinding(packet, w["key"])
    assert audit["blinded"] is False and "system_alias_present" in audit["findings"]


@pytest.mark.parametrize("label", ["Relevance", "Statement", "Citations", "Dimension", "Blinded", "Artifact"])
def test_d11_systems_named_like_harness_vocabulary_are_benchmarkable(label):
    w = world([synth(label), synth("SimRival")])
    packets, _ = packets_of(w)
    assert all(cb.audit_packet_blinding(p, w["key"])["blinded"] for p in packets.values())


@pytest.mark.parametrize("where", ["schema_version", "instructions", "artifact"])
def test_d11_opaque_system_id_is_still_caught_anywhere(where):
    w = world([workspace("Formidable"), synth("SimRival")])
    packets, _ = packets_of(w)
    packet = copy.deepcopy(next(iter(packets.values())))
    packet[where] = next(iter(w["key"]["systems"]))
    assert "opaque_system_id_present" in cb.audit_packet_blinding(packet, w["key"])["findings"]


@pytest.mark.parametrize("key", ["system_label", "product_version", "metadata", "vendor"])
def test_d11_forbidden_key_walk_still_covers_whole_packet(key):
    w = world([workspace("Formidable"), synth("SimRival")])
    packets, _ = packets_of(w)
    packet = copy.deepcopy(next(iter(packets.values())))
    packet["items"][0][key] = "x"
    assert any(f.startswith("forbidden_key") for f in cb.audit_packet_blinding(packet, w["key"])["findings"])


def test_d11_question_mentioning_product_still_refuses_packets():
    qs = questions(2)
    qs[0]["text"] = "Is Formidable right that X reduces Y?"
    manifest = cb.freeze_question_set(qs, frozen_at_utc=FROZEN)
    systems = [workspace("Formidable"), synth("SimRival")]
    intake, key = cb.register_outputs(manifest, systems, subs_for(qs, systems), salt=SALT,
                                      registered_at_utc=REGISTERED)
    with pytest.raises(ValueError, match="identity leak"):
        cb.build_reviewer_packets(intake, manifest, key, ["r1", "r2"], seed=1)


# ============================================================ DEFECT-12

@pytest.mark.parametrize("value,expected", [
    (2027, "after_cutoff"), ("2027", "after_cutoff"), (2027.0, "after_cutoff"), ("2027.0", "after_cutoff"),
    (" 2027 ", "after_cutoff"), ("2026-09-01", "after_cutoff"), ("2026-09-01T00:00:00Z", "after_cutoff"),
    ("2026-07", "after_cutoff"), ("2026-07-01", "after_cutoff"),
    (2026, "within_cutoff"), ("2026", "within_cutoff"), (2026.0, "within_cutoff"), ("2026-06-30", "within_cutoff"),
    ("2026-06", "within_cutoff"), ("2019", "within_cutoff"), (1998, "within_cutoff"), ("2024-01-15", "within_cutoff"),
    (None, "year_not_reported"), ("", "year_not_reported"), ("   ", "year_not_reported"),
    ("n.d.", "year_unverifiable"), ("in press", "year_unverifiable"), ("forthcoming 2027", "year_unverifiable"),
    (2026.5, "year_unverifiable"), (float("nan"), "year_unverifiable"), (math.inf, "year_unverifiable"),
    (True, "year_unverifiable"), (False, "year_unverifiable"), ("2026-13", "year_unverifiable"),
    ("2026-02-30", "year_unverifiable"), (99, "year_unverifiable"), ("10000", "year_unverifiable"),
    ([2027], "year_unverifiable"), ({"year": 2027}, "year_unverifiable"), ("27", "year_unverifiable"),
])
def test_d12_citation_year_status(value, expected):
    assert cb.citation_year_status(value, CUTOFF) == expected


@pytest.mark.parametrize("year", ["2027", 2027.0, "2027-01-02", "2026-12"])
def test_d12_non_int_post_cutoff_years_flagged_at_intake(year):
    w = world([synth("SimSysA")], n_q=1, years=(year,))
    out = next(iter(w["key"]["outputs"].values()))
    assert out["post_cutoff_citation_indices"] == [0] and out["year_unverifiable_citation_indices"] == []


@pytest.mark.parametrize("year", ["2024", 2024.0, 2026, "2026-06-30", "2010-05"])
def test_d12_valid_pre_cutoff_years_not_flagged(year):
    w = world([synth("SimSysA")], n_q=1, years=(year,))
    out = next(iter(w["key"]["outputs"].values()))
    assert out["post_cutoff_citation_indices"] == []
    assert out["year_unverifiable_citation_indices"] == [] and out["year_not_reported_citation_indices"] == []


def test_d12_mixed_years_are_classified_and_reported_without_reaching_reviewers():
    w = world([synth("SimSysA"), synth("SimSysB")], n_q=2, years=(2024, "2027", "n.d.", None, 2027.0))
    for out in w["key"]["outputs"].values():
        assert out["post_cutoff_citation_indices"] == [1, 4]
        assert out["year_unverifiable_citation_indices"] == [2]
        assert out["year_not_reported_citation_indices"] == [3]
    packets, registry = packets_of(w)
    assert "year_unverifiable" not in json.dumps(packets) and "post_cutoff" not in json.dumps(w["intake"])
    rows = [{"unit_id": u["unit_id"], "dimension": u["dimension"], "label": u["allowed_labels"][0],
             "reviewer_id": r, "packet_sha256": p["packet_sha256"], **ATTEST}
            for r, p in packets.items() for i in p["items"] for u in i["units_to_label"]]
    gold = cb.resolve_gold_labels(w["intake"], rows, packet_registry=registry)
    report = cb.score_programme(w["manifest"], w["intake"], w["key"], gold, seed=1, reps=100,
                                thresholds={"min_questions": 10})
    for s in report["systems"].values():
        assert s["counts"]["post_cutoff_citations"] == 4
        assert s["counts"]["year_unverifiable_citations"] == 2
        assert s["counts"]["year_not_reported_citations"] == 2


# ============================================================ DEFECT-13

ELICIT = synth("Elicit", "elicit.com")


@pytest.mark.parametrize("leak", ["ElicitGPT says yes", "PoweredByElicit", "Elicit2 agrees", "v2Elicit agrees",
                                  "useElicit today", "ElicitAI: yes", "askElicitNow", "ElicitPro summary",
                                  "the eLICIT tool", "ElicitGpt"])
def test_d13_compound_spellings_are_redacted(leak):
    red, n = cb._redact(leak, cb._alias_patterns(["Elicit", "elicit.com"]))
    assert n >= 1 and "[REDACTED-SYSTEM]" in red and "licit" not in red.replace("[REDACTED-SYSTEM]", "")


@pytest.mark.parametrize("word", ["elicited", "Elicited responses", "ELICITED", "unelicited", "elicitation",
                                  "Elicitation", "solicit", "illicit", "elicits", "selicitude"])
def test_d13_ordinary_words_containing_alias_are_not_redacted(word):
    red, n = cb._redact(word, cb._alias_patterns(["Elicit", "elicit.com"]))
    assert n == 0 and red == word


def test_d13_ordinary_words_do_not_block_packets():
    w = world([ELICIT, synth("SimRival")], text=lambda s, q: "Responses were elicited; elicitation was blinded.")
    packets, _ = packets_of(w)
    assert all("elicited" in i["answer_text"] for p in packets.values() for i in p["items"])
    assert all(o["redaction_count"] == 0 for o in w["key"]["outputs"].values())


@pytest.mark.parametrize("leak", ["Generated by WorkspaceEngineGPT.", "PoweredByWorkspaceEngine", "WorkspaceEngine2"])
def test_d13_compound_leak_never_reaches_packet(leak):
    w = world([synth("Workspace Engine", "workspace-engine.example"), synth("SimRival")],
              text=lambda s, q: f"Answer. {leak}")
    packets, _ = packets_of(w)
    assert "WorkspaceEngine" not in json.dumps(packets)


def test_d13_audit_catches_compound_injected_after_redaction():
    w = world([ELICIT, synth("SimRival")])
    packets, _ = packets_of(w)
    packet = copy.deepcopy(next(iter(packets.values())))
    packet["items"][0]["answer_text"] = "Summarised by ElicitGPT"
    assert "system_alias_present" in cb.audit_packet_blinding(packet, w["key"])["findings"]


def test_d13_standalone_word_matching_still_unchanged():
    red, n = cb._redact("SimSysA said; simsys-a.example too", cb._alias_patterns(["SimSysA", "simsys-a.example"]))
    assert n == 2 and "SimSys" not in red


# ============================================================ DEFECT-14

@pytest.mark.parametrize("sub,status", [
    ({"metadata": {"model_ranking_degraded": True}}, "degraded"),
    ({"metadata": {"model_ranking_degraded": False}}, "healthy"),
    ({"metadata": {"model_ranking_degraded": "true"}}, "degraded"),
    ({"metadata": {"model_ranking_degraded": "maybe"}}, "unverifiable"),
    ({"metadata": {"vendor": "x"}}, "not_reported"),
    ({}, "not_reported"),
    ({"run_health": {"model_diagnostics": {"degraded": True}}}, "degraded"),
    ({"run_health": {"semantic_ranking_status": "failed", "reranker_status": "loaded"}}, "degraded"),
    ({"run_health": {"semantic_ranking_status": "loaded", "reranker_status": "loaded"}}, "healthy"),
    ({"run_health": {"reranker_status": "sort of"}}, "unverifiable"),
    ({"run_health": {"model_diagnostics": {"degraded": False, "semantic": {"status": "failed"}}}}, "degraded"),
    ({"run_health": {"degraded": False}, "metadata": {"degraded": True}}, "healthy"),
    ({"run_health": {"degraded": 0.5}}, "unverifiable"),
])
def test_d14_run_health_record_status(sub, status):
    assert cb.run_health_record(sub)["status"] == status


def test_d14_run_health_keeps_no_free_form_values():
    rec = cb.run_health_record({"metadata": {"model": "secret-model-xyz", "model_ranking_degraded": True,
                                             "reranker_status": "Vendor-X failed hard"}})
    assert "secret-model-xyz" not in json.dumps(rec) and "Vendor-X" not in json.dumps(rec)
    assert rec["signals"]["reranker_status"] == "unrecognised"


def _health(flag):
    return lambda s, q: {"metadata": {"model_ranking_degraded": flag}}


def test_d14_degraded_and_clean_runs_differ_in_sealed_key_only():
    clean = world([synth("SimSysA")], extra=_health(False))
    degraded = world([synth("SimSysA")], extra=_health(True))
    assert clean["intake"]["outputs"] == degraded["intake"]["outputs"]
    assert {o["run_health"]["status"] for o in clean["key"]["outputs"].values()} == {"healthy"}
    assert {o["run_health"]["status"] for o in degraded["key"]["outputs"].values()} == {"degraded"}
    for w in (clean, degraded):
        packets, _ = packets_of(w)
        assert "run_health" not in json.dumps(packets) and "degraded" not in json.dumps(w["intake"])


def test_d14_non_object_run_health_refuses_intake():
    with pytest.raises(ValueError, match="run_health must be an object"):
        world([synth("SimSysA")], extra=lambda s, q: {"run_health": "fine"})


def test_d14_degraded_runs_declared_must_be_boolean():
    with pytest.raises(ValueError, match="degraded_runs_declared"):
        world([competitor("CompA", degraded_runs_declared="yes")])


def test_d14_tampering_with_run_health_breaks_commitment():
    w = world([synth("SimSysA"), synth("SimSysB")], extra=_health(True))
    packets, registry = packets_of(w)
    rows = [{"unit_id": u["unit_id"], "dimension": u["dimension"], "label": u["allowed_labels"][0],
             "reviewer_id": r, "packet_sha256": p["packet_sha256"], **ATTEST}
            for r, p in packets.items() for i in p["items"] for u in i["units_to_label"]]
    gold = cb.resolve_gold_labels(w["intake"], rows, packet_registry=registry)
    for tamper in (lambda k: next(iter(k["outputs"].values()))["run_health"].__setitem__("status", "healthy"),
                   lambda k: next(iter(k["systems"].values())).__setitem__("degraded_runs_declared", True)):
        key = copy.deepcopy(w["key"])
        tamper(key)
        with pytest.raises(ValueError, match="sealed key"):
            cb.score_programme(w["manifest"], w["intake"], key, gold, seed=1, reps=100)


def test_d14_gate_check_fails_on_undeclared_unhealthy_systems():
    base = dict(question_count=40, system_count=3, synthetic_present=False, complete_outputs=True,
                min_coverage=0.95, kappas={"relevance": 0.6}, attestations_complete=True, thresholds={},
                min_reviewers_seen=2)
    assert cb.evaluate_ranking_gate(**base)["passed"] is True
    gate = cb.evaluate_ranking_gate(**base, undeclared_unhealthy_systems=["CompA"])
    assert gate["passed"] is False and gate["failed_checks"] == ["no_undeclared_degraded_runs"]
    assert gate["undeclared_unhealthy_systems"] == ["CompA"]


def _truth(label, qid, dimension, unit_id):
    q = int(qid[1:])
    good = label == "CompA"
    return {"relevance": "2" if good or q % 3 else "1",
            "finding_extraction": ("correct" if q % 7 else "partially_correct") if good
            else ("incorrect" if q % 2 == 0 else "correct"),
            "contradiction_detection": "correct" if good or q % 4 else "missed_contradiction",
            "missing_key_evidence": "none_missing" if good or q % 5 else "key_missing",
            "citation_correctness": "exists_and_supports" if good or q % 2 else "does_not_exist"}[dimension]


def _score_real(systems, extra, n_q=30):
    w = world(systems, n_q=n_q, extra=extra)
    packets, registry = packets_of(w, seed=3)
    rows = []
    for r, p in packets.items():
        for item in p["items"]:
            label = w["key"]["systems"][w["key"]["outputs"][item["item_id"]]["system_id"]]["system_label"]
            for u in item["units_to_label"]:
                rows.append({"unit_id": u["unit_id"], "dimension": u["dimension"],
                             "label": _truth(label, item["question_id"], u["dimension"], u["unit_id"]),
                             "reviewer_id": r, "packet_sha256": p["packet_sha256"], **ATTEST})
    gold = cb.resolve_gold_labels(w["intake"], rows, packet_registry=registry)
    return cb.score_programme(w["manifest"], w["intake"], w["key"], gold, seed=5, reps=200)


def test_d14_healthy_competitor_runs_can_rank():
    report = _score_real([competitor("CompA"), competitor("CompB")],
                         lambda s, q: {"run_health": {"model_ranking_degraded": False}})
    assert report["ranking_gate"]["passed"] is True and report["ranking"] is not None
    assert not any(h["flagged"] for h in report["run_health"].values())


def test_d14_undeclared_degraded_system_blocks_ranking_and_is_reported():
    report = _score_real([competitor("CompA"), competitor("CompB")],
                         lambda s, q: {"metadata": {"model_ranking_degraded": s["system_label"] == "CompB"}})
    gate = report["ranking_gate"]
    assert gate["failed_checks"] == ["no_undeclared_degraded_runs"] and gate["undeclared_unhealthy_systems"] == ["CompB"]
    assert report["ranking"] is None and report["ranking_statement"].startswith(cb.INSUFFICIENT_EVIDENCE)
    b = next(s for s in report["systems"].values() if s["display_name"] == "CompB")
    assert b["run_health"]["degraded_runs"] == 30 and b["run_health"]["blocks_ranking"] is True
    assert "CompB: degraded=30" in cb.render_markdown(report)


def test_d14_declared_degraded_system_may_rank_but_stays_flagged():
    report = _score_real([competitor("CompA"), competitor("CompB", degraded_runs_declared=True)],
                         lambda s, q: {"metadata": {"model_ranking_degraded": s["system_label"] == "CompB"}})
    assert report["ranking_gate"]["passed"] is True and report["ranking"] is not None
    b = next(s for s in report["systems"].values() if s["display_name"] == "CompB")
    assert b["run_health"]["flagged"] is True and b["run_health"]["blocks_ranking"] is False
    assert "declared=yes" in cb.render_markdown(report)


def test_d14_workspace_runs_without_run_health_block_ranking():
    report = _score_real([workspace("Formidable"), competitor("CompA")], lambda s, q: {})
    assert report["ranking_gate"]["undeclared_unhealthy_systems"] == ["Formidable"]
    reported = _score_real([workspace("Formidable"), competitor("CompA")],
                           lambda s, q: {"run_health": {"model_ranking_degraded": False}}
                           if s["system_kind"] == "this_workspace" else {})
    assert reported["ranking_gate"]["passed"] is True


def test_d14_unverifiable_run_health_blocks_ranking():
    report = _score_real([competitor("CompA"), competitor("CompB")],
                         lambda s, q: {"run_health": {"reranker_status": "unclear"}})
    assert set(report["ranking_gate"]["undeclared_unhealthy_systems"]) == {"CompA", "CompB"}
