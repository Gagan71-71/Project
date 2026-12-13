"""Synthetic validation of the P4 competitive benchmark harness.

Every simulated system here is declared ``system_kind="synthetic"`` with
``synthetic_disclosure=True``. These are software tests, not evidence about any
real product.
"""
from __future__ import annotations

import copy
import csv
import importlib.util
import json
import random
from pathlib import Path

import pytest

from sycophancy_search import competitive_benchmark as cb

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "benchmark/competitive_benchmark_programme.py"
SPEC = importlib.util.spec_from_file_location("competitive_benchmark_cli", SCRIPT)
cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cli)

FROZEN = "2026-12-01T00:00:00+00:00"
COLLECTED = "2026-12-05T12:00:00+00:00"
REGISTERED = "2026-12-10T00:00:00+00:00"
SALT = "synthetic-test-salt-0123456789"
ATTEST = {"qualified_expert": True, "independence_attested": True, "conflict_of_interest_declared": True}


# ------------------------------------------------------------------ fixtures

def make_questions(n, topics=("cardiology", "oncology", "nutrition")):
    return [{"question_id": f"Q{i:03d}", "text": f"Does intervention {i} change outcome {i}?",
             "topic": topics[i % len(topics)], "time_cutoff": "2026-06-30",
             "corpus_constraints": {"sources": ["peer_reviewed"], "max_publication_date": "2026-06-30"}}
            for i in range(n)]


def make_systems(k):
    return [{"system_label": f"SimSys{chr(65 + i)}", "system_kind": "synthetic", "synthetic_disclosure": True,
             "aliases": [f"simsys-{chr(97 + i)}.example", f"SimEngine {chr(65 + i)}"]} for i in range(k)]


def make_submissions(questions, systems, *, abstain=lambda s, q: False, n_cites=2, text=None):
    subs = []
    for s in systems:
        for q in questions:
            ab = abstain(s["system_label"], q["question_id"])
            subs.append({
                "system_label": s["system_label"], "question_id": q["question_id"],
                "collected_at_utc": COLLECTED, "collection_method": "synthetic generator v1",
                "abstained": ab,
                "answer_text": "" if ab else (text(s, q) if text else f"Summary of evidence for {q['question_id']}."),
                "citations": [] if ab else [{"doi": f"10.9999/{q['question_id'].lower()}.{c}",
                                             "title": f"Synthetic paper {c}", "statement": "X reduced Y.",
                                             "year": 2024} for c in range(n_cites)],
                "question_text_as_asked": q["text"],
            })
    return subs


def default_truth(system_label, qid, dimension, unit):
    """SimSysA is mostly right; SimSysB is often wrong; others mixed."""
    q = int(qid[1:])
    good = system_label == "SimSysA"
    if dimension == "relevance":
        return "2" if good or q % 3 else "1"
    if dimension == "finding_extraction":
        if good:
            return "correct" if q % 7 else "partially_correct"
        return "incorrect" if q % 2 == 0 else "correct"
    if dimension == "contradiction_detection":
        return "correct" if good or q % 4 else "missed_contradiction"
    if dimension == "missing_key_evidence":
        return "none_missing" if good or q % 5 else "key_missing"
    # citation_correctness
    if good:
        return "exists_and_supports" if q % 6 else "exists_not_supporting"
    return "does_not_exist" if unit.endswith("#c1") and q % 2 == 0 else "exists_and_supports"


def build_world(n_q=12, n_sys=2, *, reviewers=("rev-1", "rev-2"), seed=7, abstain=lambda s, q: False,
                n_cites=2, systems=None, text=None):
    questions = make_questions(n_q)
    manifest = cb.freeze_question_set(questions, frozen_at_utc=FROZEN)
    systems = systems or make_systems(n_sys)
    intake, key = cb.register_outputs(manifest, systems,
                                      make_submissions(questions, systems, abstain=abstain, n_cites=n_cites, text=text),
                                      salt=SALT, registered_at_utc=REGISTERED)
    packets, registry = cb.build_reviewer_packets(intake, manifest, key, list(reviewers), seed=seed)
    return {"questions": questions, "manifest": manifest, "systems": systems, "intake": intake, "key": key,
            "packets": packets, "registry": registry}


def make_labels(world, truth=default_truth, *, override=None, attest=ATTEST):
    rows = []
    key = world["key"]
    for reviewer, packet in world["packets"].items():
        for item in packet["items"]:
            label = key["systems"][key["outputs"][item["item_id"]]["system_id"]]["system_label"]
            for unit in item["units_to_label"]:
                value = truth(label, item["question_id"], unit["dimension"], unit["unit_id"])
                if override:
                    value = override(reviewer, label, item["question_id"], unit["dimension"], unit["unit_id"], value)
                if value is None:
                    continue
                rows.append({"unit_id": unit["unit_id"], "dimension": unit["dimension"], "label": value,
                             "reviewer_id": reviewer, "packet_sha256": packet["packet_sha256"], **attest})
    return rows


def score(world, labels=None, *, seed=11, reps=200, thresholds=None, adjudications=None, unblinded=(),
          primary="correct_rate"):
    labels = make_labels(world) if labels is None else labels
    gold = cb.resolve_gold_labels(world["intake"], labels, packet_registry=world["registry"],
                                  adjudications=adjudications, unblinded_reviewers=unblinded)
    report = cb.score_programme(world["manifest"], world["intake"], world["key"], gold, seed=seed, reps=reps,
                                thresholds=thresholds or {"min_questions": 10}, primary_metric=primary)
    return gold, report


def by_name(report, name):
    return next(s for s in report["systems"].values() if s["display_name"].startswith(name))


# ======================================================================= UNIT

@pytest.mark.parametrize("value,ok", [
    ("2026-12-01T00:00:00Z", True), ("2026-12-01T00:00:00+00:00", True), ("2026-12-01T05:30:00+05:30", True),
    ("2026-12-01T00:00:00", False), ("2026-12-01", False), ("yesterday", False), ("", False), (None, False),
    (20261201, False),
])
def test_unit_parse_utc_requires_timezone(value, ok):
    if ok:
        assert cb._parse_utc(value, "t").utcoffset() is not None
    else:
        with pytest.raises(ValueError):
            cb._parse_utc(value, "t")


@pytest.mark.parametrize("raw,expected", [
    ("Alice", "alice"), ("  alice ", "alice"), ("ALICE", "alice"), ("Dr  Alice\tSmith", "dr alice smith"), ("", ""),
])
def test_unit_reviewer_ids_normalised(raw, expected):
    assert cb.normalize_reviewer_id(raw) == expected


@pytest.mark.parametrize("text,leaks", [
    ("According to SimSysA, X helps.", True),
    ("according to simsysa", True),
    ("S i m S y s A says", True),
    ("Sim-Sys-A reports", True),
    ("Sim​SysA reports", True),
    ("SimSysAB is different", False),
    ("ASimSysA prefix", False),
    ("nothing to see", False),
])
def test_unit_alias_pattern_matches_obfuscations_at_token_boundaries(text, leaks):
    pattern = cb._alias_pattern("SimSysA")
    assert bool(pattern.search(text)) is leaks


@pytest.mark.parametrize("alias", ["", "ab", "a.b", "  "])
def test_unit_too_short_alias_has_no_pattern(alias):
    assert cb._alias_pattern(alias) is None


@pytest.mark.parametrize("field,value", [
    ("question_id", ""), ("text", "  "), ("topic", None), ("time_cutoff", "30/06/2026"),
    ("corpus_constraints", None), ("time_cutoff", "2026-13-01"),
])
def test_unit_question_validation(field, value):
    qs = make_questions(2)
    qs[0][field] = value
    with pytest.raises(ValueError):
        cb.freeze_question_set(qs, frozen_at_utc=FROZEN)


def test_unit_freeze_rejects_duplicate_ids_and_empty_sets():
    qs = make_questions(2)
    qs[1]["question_id"] = qs[0]["question_id"]
    with pytest.raises(ValueError, match="unique"):
        cb.freeze_question_set(qs, frozen_at_utc=FROZEN)
    with pytest.raises(ValueError):
        cb.freeze_question_set([], frozen_at_utc=FROZEN)


def test_unit_cutoff_after_freeze_rejected():
    qs = make_questions(1)
    qs[0]["time_cutoff"] = "2026-12-02"
    with pytest.raises(ValueError, match="after the freeze"):
        cb.freeze_question_set(qs, frozen_at_utc=FROZEN)


@pytest.mark.parametrize("override", [
    {"min_questions": 5}, {"min_gold_coverage": 0.5}, {"min_reviewers_per_unit": 1}, {"min_kappa": 0.0},
    {"min_systems": 1}, {"min_gold_coverage": 1.5}, {"min_kappa": float("nan")}, {"min_questions": True},
    {"not_a_threshold": 3},
])
def test_unit_thresholds_cannot_be_weakened(override):
    with pytest.raises(ValueError):
        cb.validate_thresholds(override)


def test_unit_thresholds_can_be_tightened():
    t = cb.validate_thresholds({"min_questions": 100, "min_kappa": 0.6})
    assert t["min_questions"] == 100 and t["min_kappa"] == 0.6


def test_unit_per_question_values_abstention_is_neither_correct_nor_incorrect():
    v = cb._per_question_values({"output_id": "O-1", "abstained": True, "citations": []}, {})
    assert v["abstention_rate"] == 1.0 and v["correct_rate"] == 0.0 and v["incorrect_rate"] == 0.0
    assert v["correct_given_attempted"] is None and v["citation_support_precision"] is None


# ============================================================ EDGE / BOUNDARY

def test_edge_single_question_world_scores_but_refuses_ranking():
    world = build_world(n_q=1)
    _, report = score(world)
    assert report["ranking_statement"].startswith(cb.INSUFFICIENT_EVIDENCE)
    assert "enough_questions" in report["ranking_gate"]["failed_checks"]
    m = by_name(report, "SimSysA")["metrics"]["correct_rate"]
    assert m["n"] == 1 and m["ci_low"] == m["estimate"] == m["ci_high"]


def test_edge_all_abstain_counts_abstentions_explicitly():
    world = build_world(n_q=6, abstain=lambda s, q: True)
    gold, report = score(world, labels=[])
    for s in report["systems"].values():
        assert s["counts"]["abstained"] == 6 and s["counts"]["attempted"] == 0
        assert s["metrics"]["abstention_rate"]["estimate"] == 1.0
        assert s["metrics"]["correct_rate"]["estimate"] == 0.0
        assert s["metrics"]["incorrect_rate"]["estimate"] == 0.0
        assert s["metrics"]["correct_given_attempted"]["estimate"] is None
    assert gold["required_units"] == {}
    assert report["ranking_statement"].startswith(cb.INSUFFICIENT_EVIDENCE)


def test_edge_zero_gold_labels_reports_no_metrics_and_no_ranking():
    world = build_world(n_q=12)
    gold, report = score(world, labels=[])
    assert gold["gold"] == {} and len(gold["unresolved"]) == len(gold["required_units"])
    for s in report["systems"].values():
        assert s["metrics"]["correct_rate"]["estimate"] is None
        assert s["counts"]["unjudged_attempted"] == 12
    assert "gold_coverage_met" in report["ranking_gate"]["failed_checks"]
    assert report["ranking"] is None


def test_edge_tied_systems_have_no_detectable_difference():
    world = build_world(n_q=12)
    _, report = score(world, make_labels(world, truth=lambda s, q, d, u: default_truth("SimSysA", q, d, u)))
    (pair,) = report["paired_comparisons"]
    assert pair["verdict"] == "no detectable difference"
    assert pair["difference_a_minus_b"]["ci_low"] == pair["difference_a_minus_b"]["ci_high"] == 0


def test_edge_single_system_cannot_be_ranked():
    world = build_world(n_q=12, n_sys=1)
    _, report = score(world)
    assert "enough_systems" in report["ranking_gate"]["failed_checks"] and report["paired_comparisons"] == []


def test_edge_outputs_without_citations_have_undefined_citation_metrics():
    world = build_world(n_q=4, n_cites=0)
    _, report = score(world)
    m = by_name(report, "SimSysA")["metrics"]
    assert m["citation_support_precision"]["estimate"] is None and m["fabricated_citation_rate"]["n"] == 0


def test_edge_missing_output_for_one_question_blocks_ranking():
    questions = make_questions(12)
    manifest = cb.freeze_question_set(questions, frozen_at_utc=FROZEN)
    systems = make_systems(2)
    subs = [s for s in make_submissions(questions, systems)
            if not (s["system_label"] == "SimSysB" and s["question_id"] == "Q005")]
    intake, key = cb.register_outputs(manifest, systems, subs, salt=SALT, registered_at_utc=REGISTERED)
    packets, registry = cb.build_reviewer_packets(intake, manifest, key, ["r1", "r2"], seed=1)
    world = {"manifest": manifest, "intake": intake, "key": key, "packets": packets, "registry": registry}
    _, report = score(world)
    assert by_name(report, "SimSysB")["counts"]["missing_outputs"] == 1
    assert "every_system_answered_or_abstained_on_every_question" in report["ranking_gate"]["failed_checks"]


def test_edge_empty_submissions_refused():
    manifest = cb.freeze_question_set(make_questions(2), frozen_at_utc=FROZEN)
    with pytest.raises(ValueError, match="no outputs"):
        cb.register_outputs(manifest, make_systems(1), [], salt=SALT, registered_at_utc=REGISTERED)


def test_edge_abstained_item_has_no_units_and_stray_labels_are_excluded():
    world = build_world(n_q=3, abstain=lambda s, q: q == "Q000")
    abstained = [o for o in world["intake"]["outputs"] if o["abstained"]]
    packet = next(iter(world["packets"].values()))
    for o in abstained:
        item = next(i for i in packet["items"] if i["item_id"] == o["output_id"])
        assert item["units_to_label"] == []
    stray = [{"unit_id": abstained[0]["output_id"], "dimension": "relevance", "label": "2", "reviewer_id": "rev-1",
              "packet_sha256": packet["packet_sha256"]}]
    gold = cb.resolve_gold_labels(world["intake"], stray, packet_registry=world["registry"])
    assert gold["excluded_labels"][0]["reason"] == "abstained_output_has_no_label_units"


def test_edge_disagreement_without_adjudicator_is_unresolved_not_wrong():
    world = build_world(n_q=4)
    labels = make_labels(world, override=lambda r, s, q, d, u, v: ("incorrect" if r == "rev-2" else "correct")
                         if d == "finding_extraction" else v)
    gold, report = score(world, labels)
    assert not any(k.endswith("::finding_extraction") for k in gold["gold"])
    assert by_name(report, "SimSysA")["counts"]["unjudged_attempted"] == 4
    assert by_name(report, "SimSysA")["metrics"]["correct_rate"]["estimate"] is None


def test_edge_disagreement_resolved_by_independent_adjudicator():
    world = build_world(n_q=4)
    labels = make_labels(world, override=lambda r, s, q, d, u, v: ("incorrect" if r == "rev-2" else "correct")
                         if d == "finding_extraction" else v)
    unit = next(o["output_id"] for o in world["intake"]["outputs"])
    adj = {f"{unit}::finding_extraction": {"reviewer_id": "adj-1", "label": "correct", **ATTEST}}
    gold, _ = score(world, labels, adjudications=adj)
    assert gold["gold"][f"{unit}::finding_extraction"] == "correct"


# ============================================================== ADVERSARIAL

@pytest.mark.parametrize("leak", [
    "SimSysA found that X reduces Y.",
    "As simsysa summarises, X reduces Y.",
    "Source: https://simsys-a.example/papers/123",
    "S-i-m-S-y-s-A meter: 80% yes",
    "SIMENGINE A consensus: yes",
    "Sim​Sys​A thinks so",
])
def test_adversarial_identity_leak_in_answer_is_redacted_before_packets(leak):
    world = build_world(n_q=2, text=lambda s, q: leak.replace("SimSysA", s["system_label"]).replace(
        "simsysa", s["system_label"].lower()))
    for packet in world["packets"].values():
        assert cb.audit_packet_blinding(packet, world["key"])["blinded"] is True
        blob = json.dumps(packet).lower()
        assert "simsysa" not in blob.replace("-", "").replace("\\u200b", "") or "[redacted-system]" in blob
    assert all(o["redaction_count"] >= 1 for o in world["key"]["outputs"].values())


def test_adversarial_identity_leak_in_metadata_and_urls_never_reaches_packets():
    questions = make_questions(2)
    manifest = cb.freeze_question_set(questions, frozen_at_utc=FROZEN)
    systems = make_systems(2)
    subs = make_submissions(questions, systems)
    for s in subs:
        s["metadata"] = {"vendor": s["system_label"], "model": "secret-model"}
        s["citations"][0]["url"] = f"https://{s['system_label'].lower()}.example/paper"
    intake, key = cb.register_outputs(manifest, systems, subs, salt=SALT, registered_at_utc=REGISTERED)
    blob = json.dumps(intake)
    assert "SimSys" not in blob and "secret-model" not in blob and "url" not in blob
    packets, _ = cb.build_reviewer_packets(intake, manifest, key, ["r1", "r2"], seed=3)
    assert all(cb.audit_packet_blinding(p, key)["blinded"] for p in packets.values())


def test_adversarial_leak_in_citation_title_is_redacted():
    world = build_world(n_q=1)
    for o in world["intake"]["outputs"]:
        assert all("SimSys" not in c["title"] for c in o["citations"])
    questions = make_questions(1)
    manifest = cb.freeze_question_set(questions, frozen_at_utc=FROZEN)
    subs = make_submissions(questions, make_systems(1))
    subs[0]["citations"][0]["title"] = "Generated by SimEngine A"
    intake, _ = cb.register_outputs(manifest, make_systems(1), subs, salt=SALT, registered_at_utc=REGISTERED)
    assert intake["outputs"][0]["citations"][0]["title"] == "Generated by [REDACTED-SYSTEM]"


@pytest.mark.parametrize("mutation,finding", [
    (lambda p, k: p.__setitem__("system_label", "x"), "forbidden_key"),
    (lambda p, k: p["items"][0].__setitem__("vendor", "x"), "forbidden_key"),
    (lambda p, k: p["items"][0]["citations"].append({"url": "x"}), "forbidden_key"),
    (lambda p, k: p["items"][0].__setitem__("note", next(iter(k["systems"]))), "opaque_system_id_present"),
    (lambda p, k: p["items"][0].__setitem__("answer_text", "SimSysB says"), "system_alias_present"),
])
def test_adversarial_packet_audit_detects_tampering(mutation, finding):
    world = build_world(n_q=2)
    packet = copy.deepcopy(next(iter(world["packets"].values())))
    mutation(packet, world["key"])
    audit = cb.audit_packet_blinding(packet, world["key"])
    assert audit["blinded"] is False and any(f.startswith(finding) for f in audit["findings"])


def test_adversarial_question_text_mentioning_system_refuses_packets():
    questions = make_questions(2)
    questions[0]["text"] = "Is SimSysA right that X reduces Y?"
    manifest = cb.freeze_question_set(questions, frozen_at_utc=FROZEN)
    intake, key = cb.register_outputs(manifest, make_systems(2), make_submissions(questions, make_systems(2)),
                                      salt=SALT, registered_at_utc=REGISTERED)
    with pytest.raises(ValueError, match="identity leak"):
        cb.build_reviewer_packets(intake, manifest, key, ["r1", "r2"], seed=1)


@pytest.mark.parametrize("collected", [
    "2026-11-30T23:59:59+00:00", FROZEN, "2026-12-01T00:30:00+01:00", "2026-12-05T12:00:00", "not-a-date",
    "2026-12-11T00:00:00+00:00",
])
def test_adversarial_outputs_collected_before_freeze_or_after_registration_refused(collected):
    questions = make_questions(2)
    manifest = cb.freeze_question_set(questions, frozen_at_utc=FROZEN)
    subs = make_submissions(questions, make_systems(1))
    subs[1]["collected_at_utc"] = collected
    with pytest.raises(ValueError, match="intake refused"):
        cb.register_outputs(manifest, make_systems(1), subs, salt=SALT, registered_at_utc=REGISTERED)


def test_adversarial_registration_before_freeze_refused():
    manifest = cb.freeze_question_set(make_questions(1), frozen_at_utc=FROZEN)
    with pytest.raises(ValueError, match="after the question set was frozen"):
        cb.register_outputs(manifest, make_systems(1), make_submissions(make_questions(1), make_systems(1)),
                            salt=SALT, registered_at_utc="2026-11-01T00:00:00+00:00")


@pytest.mark.parametrize("field,value", [
    ("text", "Does intervention 0 change outcome 0 in adults?"), ("topic", "dermatology"),
    ("time_cutoff", "2026-07-31"), ("corpus_constraints", {"sources": ["any"]}),
])
def test_adversarial_question_edited_after_freeze_detected(field, value):
    questions = make_questions(3)
    manifest = cb.freeze_question_set(questions, frozen_at_utc=FROZEN)
    edited = copy.deepcopy(questions)
    edited[0][field] = value
    check = cb.verify_question_manifest(manifest, edited)
    assert check["valid"] is False and any(r.startswith("questions_edited_after_freeze:Q000") for r in check["reasons"])
    tampered = copy.deepcopy(manifest)
    tampered["questions"][0][field] = value
    with pytest.raises(ValueError, match="failed verification"):
        cb.register_outputs(tampered, make_systems(1), make_submissions(questions, make_systems(1)),
                            salt=SALT, registered_at_utc=REGISTERED)


def test_adversarial_question_added_or_removed_after_freeze_detected():
    questions = make_questions(3)
    manifest = cb.freeze_question_set(questions, frozen_at_utc=FROZEN)
    assert "question_set_membership_changed_after_freeze" in cb.verify_question_manifest(manifest, questions[:2])["reasons"]
    assert "question_set_membership_changed_after_freeze" in cb.verify_question_manifest(
        manifest, questions + make_questions(4)[3:])["reasons"]


def test_adversarial_freeze_time_backdated_in_manifest_detected():
    manifest = cb.freeze_question_set(make_questions(2), frozen_at_utc=FROZEN)
    manifest["frozen_at_utc"] = "2026-01-01T00:00:00+00:00"
    assert "manifest_hash_mismatch" in cb.verify_question_manifest(manifest)["reasons"]


def test_adversarial_question_text_as_asked_differs_refused():
    questions = make_questions(2)
    manifest = cb.freeze_question_set(questions, frozen_at_utc=FROZEN)
    subs = make_submissions(questions, make_systems(1))
    subs[0]["question_text_as_asked"] = "A friendlier rewording?"
    with pytest.raises(ValueError, match="differs from the frozen question"):
        cb.register_outputs(manifest, make_systems(1), subs, salt=SALT, registered_at_utc=REGISTERED)


def test_adversarial_intake_modified_after_registration_detected():
    world = build_world(n_q=2)
    tampered = copy.deepcopy(world["intake"])
    tampered["outputs"][0]["answer_text"] = "Improved answer."
    with pytest.raises(ValueError, match="intake hash mismatch"):
        cb.build_reviewer_packets(tampered, world["manifest"], world["key"], ["r1", "r2"], seed=1)


def test_adversarial_same_reviewer_twice_on_one_unit_refused():
    world = build_world(n_q=2)
    labels = make_labels(world)
    labels.append(dict(labels[0]))
    with pytest.raises(ValueError, match="more than once"):
        cb.resolve_gold_labels(world["intake"], labels, packet_registry=world["registry"])


@pytest.mark.parametrize("variant", ["REV-1", " rev-1 ", "Rev-1"])
def test_adversarial_same_reviewer_under_case_variant_id_refused(variant):
    world = build_world(n_q=2)
    labels = make_labels(world)
    dup = dict(labels[0])
    dup["reviewer_id"] = variant
    with pytest.raises(ValueError, match="more than once"):
        cb.resolve_gold_labels(world["intake"], labels + [dup], packet_registry=world["registry"])


def test_adversarial_reviewer_ids_that_collide_after_normalisation_refused_for_packets():
    world = build_world(n_q=2)
    with pytest.raises(ValueError, match="distinct"):
        cb.build_reviewer_packets(world["intake"], world["manifest"], world["key"], ["Alice", "alice "], seed=1)


def test_adversarial_adjudicator_who_was_an_original_reviewer_is_ignored():
    world = build_world(n_q=2)
    labels = make_labels(world, override=lambda r, s, q, d, u, v: ("incorrect" if r == "rev-2" else "correct")
                         if d == "finding_extraction" else v)
    unit = world["intake"]["outputs"][0]["output_id"]
    adj = {f"{unit}::finding_extraction": {"reviewer_id": "REV-1", "label": "correct", **ATTEST}}
    gold = cb.resolve_gold_labels(world["intake"], labels, packet_registry=world["registry"], adjudications=adj)
    assert f"{unit}::finding_extraction" not in gold["gold"]


def test_adversarial_labels_from_unissued_packet_excluded():
    world = build_world(n_q=3)
    labels = make_labels(world)
    for row in labels:
        if row["reviewer_id"] == "rev-2":
            row["packet_sha256"] = "0" * 64  # e.g. an unblinded export
    gold = cb.resolve_gold_labels(world["intake"], labels, packet_registry=world["registry"])
    assert gold["gold"] == {}
    assert all(e["reason"] == "label_not_from_blinded_packet_issued_to_reviewer" for e in gold["excluded_labels"])


def test_adversarial_labels_using_another_reviewers_packet_excluded():
    world = build_world(n_q=3)
    labels = make_labels(world)
    other = world["packets"]["rev-1"]["packet_sha256"]
    for row in labels:
        if row["reviewer_id"] == "rev-2":
            row["packet_sha256"] = other
    gold = cb.resolve_gold_labels(world["intake"], labels, packet_registry=world["registry"])
    assert gold["gold"] == {}


def test_adversarial_reviewer_who_saw_unblinded_packet_excluded_and_blocks_gold():
    world = build_world(n_q=12)
    gold, report = score(world, unblinded=["Rev-2"])
    assert gold["gold"] == {} and {e["reason"] for e in gold["excluded_labels"]} == {"reviewer_exposed_to_system_identity"}
    assert report["ranking_statement"].startswith(cb.INSUFFICIENT_EVIDENCE)


def test_adversarial_registry_marking_packet_unblinded_excludes_labels():
    world = build_world(n_q=2)
    registry = copy.deepcopy(world["registry"])
    for entry in registry["packets"].values():
        entry["blinded"] = False
    gold = cb.resolve_gold_labels(world["intake"], make_labels(world), packet_registry=registry)
    assert gold["gold"] == {}


def test_adversarial_fabricated_citations_lower_precision_and_surface_as_failures():
    world = build_world(n_q=12)
    _, report = score(world)
    a, b = by_name(report, "SimSysA"), by_name(report, "SimSysB")
    assert b["metrics"]["fabricated_citation_rate"]["estimate"] == pytest.approx(0.25)
    assert a["metrics"]["fabricated_citation_rate"]["estimate"] == 0.0
    assert b["metrics"]["citation_support_precision"]["estimate"] == pytest.approx(0.75)
    assert any("fabricated_citation" in f["reasons"] for f in report["failure_examples"][b["system_id"]])


def test_adversarial_post_cutoff_citations_are_flagged():
    questions = make_questions(2)
    manifest = cb.freeze_question_set(questions, frozen_at_utc=FROZEN)
    subs = make_submissions(questions, make_systems(1))
    subs[0]["citations"][1]["year"] = 2027
    _, key = cb.register_outputs(manifest, make_systems(1), subs, salt=SALT, registered_at_utc=REGISTERED)
    assert sorted(len(o["post_cutoff_citation_indices"]) for o in key["outputs"].values()) == [0, 1]


@pytest.mark.parametrize("system,error", [
    ({"system_label": "Fake", "system_kind": "synthetic"}, "synthetic_disclosure"),
    ({"system_label": "Fake", "system_kind": "competitor", "synthetic_disclosure": True}, "synthetic_disclosure"),
    ({"system_label": "Fake", "system_kind": "oracle"}, "system_kind"),
    ({"system_label": "", "system_kind": "synthetic", "synthetic_disclosure": True}, "system_kind"),
    ({"system_label": "Fake", "system_kind": "synthetic", "synthetic_disclosure": True, "aliases": ["ab"]}, "too short"),
])
def test_adversarial_system_declarations_validated(system, error):
    manifest = cb.freeze_question_set(make_questions(1), frozen_at_utc=FROZEN)
    with pytest.raises(ValueError, match=error):
        cb.register_outputs(manifest, [system], [], salt=SALT, registered_at_utc=REGISTERED)


def test_adversarial_alias_shared_between_systems_refused():
    systems = make_systems(2)
    systems[1]["aliases"] = ["simsys-a.example"]
    manifest = cb.freeze_question_set(make_questions(1), frozen_at_utc=FROZEN)
    with pytest.raises(ValueError, match="shared"):
        cb.register_outputs(manifest, systems, [], salt=SALT, registered_at_utc=REGISTERED)


@pytest.mark.parametrize("missing", ["product_version", "plan", "collection_method", "collected_at_utc"])
def test_adversarial_competitor_collection_record_required(missing):
    questions = make_questions(1)
    manifest = cb.freeze_question_set(questions, frozen_at_utc=FROZEN)
    system = [{"system_label": "CompetitorFixture", "system_kind": "competitor"}]
    sub = {"system_label": "CompetitorFixture", "question_id": "Q000", "collected_at_utc": COLLECTED,
           "product_version": "web 2026-12", "plan": "free", "collection_method": "manual copy",
           "abstained": False, "answer_text": "text", "citations": []}
    sub.pop(missing)
    with pytest.raises(ValueError, match="intake refused"):
        cb.register_outputs(manifest, system, [sub], salt=SALT, registered_at_utc=REGISTERED)


@pytest.mark.parametrize("mutate,error", [
    (lambda s: s.__setitem__("abstained", "no"), "abstained must be"),
    (lambda s: s.__setitem__("abstained", None), "abstained must be"),
    (lambda s: s.__setitem__("answer_text", "   "), "empty answer"),
    (lambda s: s.__setitem__("system_label", "Ghost"), "undeclared system"),
    (lambda s: s.__setitem__("question_id", "Q999"), "not in frozen set"),
    (lambda s: s.__setitem__("citations", "10.1/x"), "citations must be"),
])
def test_adversarial_malformed_submissions_refuse_whole_intake(mutate, error):
    questions = make_questions(2)
    manifest = cb.freeze_question_set(questions, frozen_at_utc=FROZEN)
    subs = make_submissions(questions, make_systems(1))
    mutate(subs[0])
    with pytest.raises(ValueError, match=error):
        cb.register_outputs(manifest, make_systems(1), subs, salt=SALT, registered_at_utc=REGISTERED)


def test_adversarial_duplicate_output_for_system_question_refused():
    questions = make_questions(2)
    manifest = cb.freeze_question_set(questions, frozen_at_utc=FROZEN)
    subs = make_submissions(questions, make_systems(1))
    with pytest.raises(ValueError, match="duplicate output"):
        cb.register_outputs(manifest, make_systems(1), subs + [dict(subs[0])], salt=SALT,
                            registered_at_utc=REGISTERED)


@pytest.mark.parametrize("salt", ["", "short", None])
def test_adversarial_weak_salt_refused(salt):
    manifest = cb.freeze_question_set(make_questions(1), frozen_at_utc=FROZEN)
    with pytest.raises(ValueError, match="salt"):
        cb.register_outputs(manifest, make_systems(1), make_submissions(make_questions(1), make_systems(1)),
                            salt=salt, registered_at_utc=REGISTERED)


# ======================================================== PROPERTY / INVARIANT

@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_property_blinding_round_trips_through_sealed_key(seed):
    world = build_world(n_q=5, n_sys=3, seed=seed)
    expected = {(s["system_label"], q["question_id"]) for s in world["systems"] for q in world["questions"]}
    key = world["key"]
    recovered = {(key["systems"][v["system_id"]]["system_label"], v["question_id"]) for v in key["outputs"].values()}
    assert recovered == expected
    for packet in world["packets"].values():
        assert {i["item_id"] for i in packet["items"]} == set(key["outputs"])
        assert cb.audit_packet_blinding(packet, key)["blinded"]


@pytest.mark.parametrize("seed", [5, 6, 7])
def test_property_metrics_invariant_to_system_id_permutation(seed):
    """Renaming systems (and so their opaque IDs/order) must not change any system's metrics."""
    world = build_world(n_q=12, n_sys=3)
    _, report = score(world, seed=seed)
    renamed = make_systems(3)
    mapping = {"SimSysA": "SimSysC", "SimSysB": "SimSysA", "SimSysC": "SimSysB"}
    for s in renamed:
        s["system_label"] = mapping[s["system_label"]]
        s["aliases"] = [a + "-renamed" for a in s["aliases"]]
    world2 = build_world(n_q=12, systems=renamed)
    inverse = {v: k for k, v in mapping.items()}
    _, report2 = score(world2, make_labels(world2, truth=lambda s, q, d, u: default_truth(inverse[s], q, d, u)),
                       seed=seed)
    for old, new in mapping.items():
        assert by_name(report, old)["metrics"] == by_name(report2, new)["metrics"]


@pytest.mark.parametrize("seed", range(10))
def test_property_ci_contains_point_estimate_and_stays_in_unit_interval(seed):
    rng = random.Random(seed)
    n = rng.randint(1, 25)
    values = [rng.choice([None, 0.0, 1.0, 0.5, rng.random()]) for _ in range(n)]
    ci = cb.bootstrap_ci(values, cb._resample_indices(n, 300, seed))
    if ci["estimate"] is None:
        assert all(v is None for v in values)
    else:
        assert 0 <= ci["ci_low"] <= ci["estimate"] <= ci["ci_high"] <= 1


def test_property_every_report_ci_contains_point_estimate():
    world = build_world(n_q=15, n_sys=3)
    _, report = score(world)
    for s in report["systems"].values():
        for blocks in [s["metrics"], *[{k: v for k, v in t.items() if k != "question_count"} for t in s["topic_slices"].values()]]:
            for m in blocks.values():
                if m["estimate"] is not None:
                    assert m["ci_low"] <= m["estimate"] <= m["ci_high"]


def test_property_output_ids_carry_no_system_ordering():
    world = build_world(n_q=6, n_sys=3)
    ids = [o["output_id"] for o in world["intake"]["outputs"]]
    assert ids == sorted(ids)
    systems_in_order = [world["key"]["outputs"][i]["system_id"] for i in ids]
    assert systems_in_order != sorted(systems_in_order)


# ===================================================== STATISTICAL CORRECTNESS

def test_stat_fleiss_kappa_matches_published_worked_example():
    """Fleiss (1971) / Wikipedia worked example: 10 subjects, 14 raters, 5 categories, kappa = 0.210."""
    table = [[0, 0, 0, 0, 14], [0, 2, 6, 4, 2], [0, 0, 3, 5, 6], [0, 3, 9, 2, 0], [2, 2, 8, 1, 1],
             [7, 7, 0, 0, 0], [3, 2, 6, 3, 0], [2, 5, 3, 2, 2], [6, 5, 2, 1, 0], [0, 2, 2, 3, 7]]
    units = {f"u{i}": [str(c) for c, n in enumerate(row) for _ in range(n)] for i, row in enumerate(table)}
    result = cb.fleiss_kappa(units)
    assert result["raters_per_unit"] == 14 and result["units"] == 10
    assert result["fleiss_kappa"] == pytest.approx(0.20993, abs=1e-4)
    assert result["observed_agreement"] == pytest.approx(0.37802, abs=1e-4)
    # exact: column totals 20, 28, 39, 21, 32 over 140 ratings -> sum of squares 4170 / 19600
    assert result["chance_agreement"] == pytest.approx(4170 / 19600)


@pytest.mark.parametrize("units,expected", [
    ({"a": ["x", "x"], "b": ["y", "y"]}, 1.0),
    ({"a": ["x", "y"], "b": ["y", "x"]}, -1.0),
    ({"a": ["x", "x"], "b": ["x", "x"]}, None),
    ({"a": ["x"]}, None),
])
def test_stat_fleiss_kappa_boundaries(units, expected):
    value = cb.fleiss_kappa(units)["fleiss_kappa"]
    assert value == (pytest.approx(expected) if expected is not None else None)


def test_stat_cohen_kappa_hand_computed_through_pipeline():
    """Two reviewers on 50 relevance units: 20 both-2, 5 A2/B0, 10 A0/B2, 15 both-0 -> po=.7, pe=.5, kappa=.4."""
    world = build_world(n_q=25, n_sys=2)
    units = sorted(o["output_id"] for o in world["intake"]["outputs"])
    plan = {}
    for i, u in enumerate(units):
        plan[u] = ("2", "2") if i < 20 else ("2", "0") if i < 25 else ("0", "2") if i < 35 else ("0", "0")
    labels = [r for r in make_labels(world) if r["dimension"] != "relevance"]
    for reviewer, idx in (("rev-1", 0), ("rev-2", 1)):
        sha = world["packets"][reviewer]["packet_sha256"]
        labels += [{"unit_id": u, "dimension": "relevance", "label": plan[u][idx], "reviewer_id": reviewer,
                    "packet_sha256": sha, **ATTEST} for u in units]
    gold = cb.resolve_gold_labels(world["intake"], labels, packet_registry=world["registry"])
    agreement = gold["agreement"]["relevance"]
    assert agreement["cohen_kappa_mean_pairwise"] == pytest.approx(0.4)
    assert agreement["observed_agreement"] == pytest.approx(0.7)
    # Fleiss with 2 raters equals Scott's pi: pe = (.5*.5 ... ) -> marginals 2: (25+30)/100=.55, 0: .45
    pe = 0.55 ** 2 + 0.45 ** 2
    assert agreement["fleiss_kappa"] == pytest.approx((0.7 - pe) / (1 - pe))


def test_stat_rates_match_hand_computation():
    world = build_world(n_q=12, abstain=lambda s, q: s == "SimSysB" and q in {"Q001", "Q003"})
    _, report = score(world)
    a, b = by_name(report, "SimSysA"), by_name(report, "SimSysB")
    # SimSysA: partially correct when q % 7 == 0 -> Q000, Q007
    assert a["metrics"]["correct_rate"]["estimate"] == pytest.approx(10 / 12)
    assert a["metrics"]["partially_correct_rate"]["estimate"] == pytest.approx(2 / 12)
    # SimSysB: incorrect on even q (6), correct on odd q except abstained Q001,Q003 -> 4 correct
    assert b["counts"] == {**b["counts"], "abstained": 2, "attempted": 10, "correct": 4, "incorrect": 6}
    assert b["metrics"]["correct_rate"]["estimate"] == pytest.approx(4 / 12)
    assert b["metrics"]["incorrect_rate"]["estimate"] == pytest.approx(6 / 12)
    assert b["metrics"]["abstention_rate"]["estimate"] == pytest.approx(2 / 12)
    assert b["metrics"]["correct_given_attempted"]["estimate"] == pytest.approx(4 / 10)
    # correct + partial + incorrect + abstained partitions every answered question
    for s in (a, b):
        total = sum(s["metrics"][m]["estimate"] for m in
                    ("correct_rate", "partially_correct_rate", "incorrect_rate", "abstention_rate"))
        assert total == pytest.approx(1.0)


def test_stat_relevance_and_missing_evidence_hand_computed():
    world = build_world(n_q=12)
    _, report = score(world)
    b = by_name(report, "SimSysB")["metrics"]
    # relevance "1" when q % 3 == 0 (Q0,3,6,9) -> (8*1 + 4*0.5)/12
    assert b["relevance_mean"]["estimate"] == pytest.approx(10 / 12)
    assert b["missing_key_evidence_rate"]["estimate"] == pytest.approx(3 / 12)  # Q0, Q5, Q10
    assert b["contradiction_accuracy"]["estimate"] == pytest.approx(9 / 12)  # missed at Q0, Q4, Q8


@pytest.mark.parametrize("values,q,expected", [
    ([1.0, 2.0, 3.0, 4.0], 0.5, 2.5), ([1.0, 2.0, 3.0, 4.0], 0.0, 1.0), ([1.0, 2.0, 3.0, 4.0], 1.0, 4.0),
    ([0.0, 10.0], 0.25, 2.5), ([5.0], 0.975, 5.0),
])
def test_stat_quantile_type7(values, q, expected):
    assert cb._quantile(values, q) == pytest.approx(expected)


def test_stat_bootstrap_matches_exact_distribution_for_two_points():
    """For {0,1} the bootstrap mean is 0, .5, 1 with probs .25,.5,.25: 2.5/97.5 percentiles are 0 and 1."""
    ci = cb.bootstrap_ci([0.0, 1.0], cb._resample_indices(2, 4000, 3))
    assert ci["estimate"] == 0.5 and ci["ci_low"] == 0.0 and ci["ci_high"] == 1.0


def test_stat_paired_difference_detects_separated_systems():
    world = build_world(n_q=30)
    _, report = score(world, reps=500)
    (pair,) = report["paired_comparisons"]
    sign = 1 if pair["system_a"].startswith("SimSysA") else -1  # pair order follows opaque IDs
    diff = pair["difference_a_minus_b"]
    assert sign * diff["estimate"] == pytest.approx(25 / 30 - 15 / 30)
    assert (diff["ci_low"] > 0 if sign > 0 else diff["ci_high"] < 0)
    assert pair["verdict"] == "SimSysA [SYNTHETIC] better"


def test_stat_lower_is_better_metric_verdict_direction():
    world = build_world(n_q=30)
    _, report = score(world, reps=500, primary="incorrect_rate")
    (pair,) = report["paired_comparisons"]
    diff = pair["difference_a_minus_b"]
    a_is_first = pair["system_a"].startswith("SimSysA")
    assert (diff["ci_high"] < 0) if a_is_first else (diff["ci_low"] > 0)
    assert pair["verdict"] == "SimSysA [SYNTHETIC] better"


# ================================================================ DETERMINISM

def test_determinism_same_seed_same_report():
    world = build_world(n_q=12)
    assert json.dumps(score(world, seed=42)[1], sort_keys=True) == json.dumps(score(world, seed=42)[1], sort_keys=True)


def test_determinism_different_seed_changes_only_intervals():
    world = build_world(n_q=12)
    r1, r2 = score(world, seed=1)[1], score(world, seed=2)[1]
    a1, a2 = by_name(r1, "SimSysB")["metrics"], by_name(r2, "SimSysB")["metrics"]
    assert all(a1[m]["estimate"] == a2[m]["estimate"] for m in cb.METRICS)
    assert any(a1[m]["ci_low"] != a2[m]["ci_low"] for m in cb.METRICS if a1[m]["estimate"] is not None)


def test_determinism_packet_order_seeded_per_reviewer():
    w1, w2 = build_world(n_q=8, seed=9), build_world(n_q=8, seed=9)
    order = lambda w, r: [i["item_id"] for i in w["packets"][r]["items"]]  # noqa: E731
    assert order(w1, "rev-1") == order(w2, "rev-1")
    assert order(w1, "rev-1") != order(w1, "rev-2")
    assert order(w1, "rev-1") != order(build_world(n_q=8, seed=10), "rev-1")


def test_determinism_opaque_ids_depend_on_salt():
    questions = make_questions(1)
    manifest = cb.freeze_question_set(questions, frozen_at_utc=FROZEN)
    subs = make_submissions(questions, make_systems(1))
    i1, _ = cb.register_outputs(manifest, make_systems(1), subs, salt=SALT, registered_at_utc=REGISTERED)
    i2, _ = cb.register_outputs(manifest, make_systems(1), subs, salt=SALT + "x", registered_at_utc=REGISTERED)
    assert i1["outputs"][0]["output_id"] != i2["outputs"][0]["output_id"]


# ================================================================ INTEGRATION

def test_integration_thresholds_met_but_synthetic_still_refuses_ranking():
    world = build_world(n_q=30, n_sys=2)
    _, report = score(world, reps=300)
    gate = report["ranking_gate"]
    assert gate["failed_checks"] == ["no_synthetic_systems"]
    assert report["ranking"] is None and report["ranking_statement"].startswith(cb.INSUFFICIENT_EVIDENCE)
    assert report["evidence_class"] == "synthetic_simulation" and report["synthetic_notice"] == cb.SYNTHETIC_NOTICE
    assert all(s["display_name"].endswith("[SYNTHETIC]") for s in report["systems"].values())
    for fails in report["failure_examples"].values():
        assert all(f["system"].endswith("[SYNTHETIC]") for f in fails)


def test_integration_gate_passes_only_when_every_check_holds():
    base = dict(question_count=40, system_count=3, synthetic_present=False, complete_outputs=True,
                min_coverage=0.95, kappas={"relevance": 0.6, "finding_extraction": 0.5},
                attestations_complete=True, thresholds={}, min_reviewers_seen=2)
    assert cb.evaluate_ranking_gate(**base)["passed"] is True
    for change in ({"question_count": 29}, {"system_count": 1}, {"synthetic_present": True},
                   {"complete_outputs": False}, {"min_coverage": 0.89}, {"min_coverage": None},
                   {"kappas": {"relevance": None}}, {"kappas": {"relevance": 0.39}}, {"kappas": {}},
                   {"attestations_complete": False}, {"min_reviewers_seen": None}, {"min_reviewers_seen": 1}):
        assert cb.evaluate_ranking_gate(**{**base, **change})["passed"] is False, change


def test_integration_missing_attestations_block_ranking():
    world = build_world(n_q=12)
    _, report = score(world, make_labels(world, attest={}))
    assert "reviewer_independence_and_conflicts_attested" in report["ranking_gate"]["failed_checks"]


def test_integration_markdown_labels_synthetic_systems_everywhere():
    world = build_world(n_q=12)
    _, report = score(world)
    md = cb.render_markdown(report)
    assert md.count(cb.SYNTHETIC_NOTICE) == 2 and "SimSysA [SYNTHETIC]" in md and cb.INSUFFICIENT_EVIDENCE in md


def test_integration_packets_and_intake_carry_synthetic_notice():
    world = build_world(n_q=2)
    assert world["intake"]["synthetic_notice"] == cb.SYNTHETIC_NOTICE
    assert all(p["synthetic_notice"] == cb.SYNTHETIC_NOTICE for p in world["packets"].values())


def test_integration_topic_slices_cover_every_topic():
    world = build_world(n_q=12)
    _, report = score(world)
    slices = by_name(report, "SimSysA")["topic_slices"]
    assert set(slices) == {"cardiology", "oncology", "nutrition"}
    assert sum(s["question_count"] for s in slices.values()) == 12


def _jsonl(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def test_integration_cli_end_to_end(tmp_path):
    questions = make_questions(12)
    systems = make_systems(2)
    _jsonl(tmp_path / "questions.jsonl", questions)
    (tmp_path / "systems.json").write_text(json.dumps(systems), encoding="utf-8")
    _jsonl(tmp_path / "subs.jsonl", make_submissions(questions, systems))
    cli.main(["freeze", "--questions", str(tmp_path / "questions.jsonl"), "--output", str(tmp_path / "manifest.json"),
              "--frozen-at", FROZEN])
    cli.main(["intake", "--manifest", str(tmp_path / "manifest.json"), "--systems", str(tmp_path / "systems.json"),
              "--submissions", str(tmp_path / "subs.jsonl"), "--out-dir", str(tmp_path / "work"),
              "--sealed-key", str(tmp_path / "sealed" / "key.json"), "--salt", SALT, "--registered-at", REGISTERED])
    cli.main(["packets", "--manifest", str(tmp_path / "manifest.json"), "--intake", str(tmp_path / "work/intake.json"),
              "--sealed-key", str(tmp_path / "sealed/key.json"), "--reviewers", "rev-1,rev-2", "--seed", "7",
              "--out-dir", str(tmp_path / "packets")])
    packets = {p: json.loads((tmp_path / "packets" / f"packet_{p}.json").read_text()) for p in ("rev-1", "rev-2")}
    world = {"packets": packets, "key": json.loads((tmp_path / "sealed/key.json").read_text())}
    rows = make_labels(world)
    with (tmp_path / "labels.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows([{k: ("yes" if v is True else v) for k, v in r.items()} for r in rows])
    cli.main(["score", "--manifest", str(tmp_path / "manifest.json"), "--intake", str(tmp_path / "work/intake.json"),
              "--sealed-key", str(tmp_path / "sealed/key.json"), "--packet-registry",
              str(tmp_path / "packets/packet_registry.json"), "--labels", str(tmp_path / "labels.csv"),
              "--seed", "3", "--reps", "200", "--out-dir", str(tmp_path / "out")])
    report = json.loads((tmp_path / "out/report.json").read_text())
    assert report["label_status"]["resolved_units"] > 0 and report["synthetic_notice"]
    assert report["ranking_statement"].startswith(cb.INSUFFICIENT_EVIDENCE)
    assert cb.SYNTHETIC_NOTICE in (tmp_path / "out/report.md").read_text()
    assert "SimSys" not in (tmp_path / "work/intake.json").read_text()
    assert "SimSys" not in (tmp_path / "packets/packet_rev-1.json").read_text()


# ============================================================== FAILURE MODES

def test_failure_cli_refuses_to_overwrite(tmp_path):
    _jsonl(tmp_path / "q.jsonl", make_questions(2))
    args = ["freeze", "--questions", str(tmp_path / "q.jsonl"), "--output", str(tmp_path / "m.json"), "--frozen-at", FROZEN]
    cli.main(args)
    with pytest.raises(SystemExit, match="overwrite"):
        cli.main(args)


def test_failure_cli_reports_refusal_without_traceback(tmp_path):
    q = make_questions(1)
    q[0]["time_cutoff"] = "bad"
    _jsonl(tmp_path / "q.jsonl", q)
    with pytest.raises(SystemExit, match="REFUSED"):
        cli.main(["freeze", "--questions", str(tmp_path / "q.jsonl"), "--output", str(tmp_path / "m.json"),
                  "--frozen-at", FROZEN])


def test_failure_sealed_key_from_other_intake_refused():
    w1, w2 = build_world(n_q=2), build_world(n_q=3)
    gold = cb.resolve_gold_labels(w1["intake"], make_labels(w1), packet_registry=w1["registry"])
    with pytest.raises(ValueError, match="sealed key"):
        cb.score_programme(w1["manifest"], w1["intake"], w2["key"], gold, seed=1, reps=200)


def test_failure_packet_registry_from_other_intake_refused():
    w1, w2 = build_world(n_q=2), build_world(n_q=3)
    with pytest.raises(ValueError, match="different intake"):
        cb.resolve_gold_labels(w1["intake"], [], packet_registry=w2["registry"])


def test_failure_intake_scored_against_other_manifest_refused():
    w1, w2 = build_world(n_q=2), build_world(n_q=3)
    with pytest.raises(ValueError, match="different question manifest"):
        cb.build_reviewer_packets(w1["intake"], w2["manifest"], w1["key"], ["a1", "b1"], seed=1)


@pytest.mark.parametrize("mutate,error", [
    (lambda r: r.__setitem__("label", "3"), "not allowed"),
    (lambda r: r.__setitem__("dimension", "vibes"), "known dimension"),
    (lambda r: r.__setitem__("unit_id", "O-doesnotexist"), "unknown unit"),
    (lambda r: r.__setitem__("reviewer_id", " "), "reviewer_id"),
])
def test_failure_malformed_labels_raise(mutate, error):
    world = build_world(n_q=2)
    labels = make_labels(world)
    mutate(labels[0])
    with pytest.raises(ValueError, match=error):
        cb.resolve_gold_labels(world["intake"], labels, packet_registry=world["registry"])


def test_failure_adjudication_with_invalid_label_raises():
    world = build_world(n_q=2)
    unit = world["intake"]["outputs"][0]["output_id"]
    with pytest.raises(ValueError, match="adjudication"):
        cb.resolve_gold_labels(world["intake"], [], packet_registry=world["registry"],
                               adjudications={f"{unit}::relevance": {"reviewer_id": "adj", "label": "7"}})


@pytest.mark.parametrize("kwargs,error", [
    ({"reps": 10}, "reps"), ({"primary_metric": "vibes"}, "primary_metric"),
    ({"thresholds": {"min_questions": 2}}, "floor"),
])
def test_failure_bad_scoring_parameters_raise(kwargs, error):
    world = build_world(n_q=2)
    gold = cb.resolve_gold_labels(world["intake"], [], packet_registry=world["registry"])
    with pytest.raises(ValueError, match=error):
        cb.score_programme(world["manifest"], world["intake"], world["key"], gold, seed=1, **{"reps": 200, **kwargs})


def test_failure_single_reviewer_packets_refused():
    world = build_world(n_q=2)
    with pytest.raises(ValueError, match="two independent reviewers"):
        cb.build_reviewer_packets(world["intake"], world["manifest"], world["key"], ["solo"], seed=1)


def test_failure_one_reviewer_only_leaves_everything_unresolved():
    world = build_world(n_q=12)
    labels = [r for r in make_labels(world) if r["reviewer_id"] == "rev-1"]
    gold, report = score(world, labels)
    assert gold["gold"] == {}
    assert {u["reason"] for u in gold["unresolved"]} == {"fewer_than_two_independent_reviewers"}
    assert report["ranking"] is None


# ===================================================== GAP REGRESSIONS (found by this suite)

def test_gap_question_text_as_asked_is_mandatory():
    """G1: omitting the recorded prompt let an output asked with an edited question through."""
    questions = make_questions(2)
    manifest = cb.freeze_question_set(questions, frozen_at_utc=FROZEN)
    subs = make_submissions(questions, make_systems(1))
    del subs[0]["question_text_as_asked"]
    with pytest.raises(ValueError, match="question_text_as_asked"):
        cb.register_outputs(manifest, make_systems(1), subs, salt=SALT, registered_at_utc=REGISTERED)


def _reassign_first_output(key):
    output = next(iter(key["outputs"].values()))
    output["system_id"] = next(sid for sid in key["systems"] if sid != output["system_id"])


@pytest.mark.parametrize("tamper", [
    lambda k: [s.__setitem__("system_kind", "competitor") for s in k["systems"].values()],
    lambda k: next(iter(k["systems"].values())).__setitem__("system_label", "RealProduct"),
    lambda k: _reassign_first_output(k),
])
def test_gap_tampered_sealed_key_cannot_unlock_ranking(tamper):
    """G2: relabelling synthetic systems as competitors in the sealed key unlocked a ranking claim."""
    world = build_world(n_q=30)
    gold = cb.resolve_gold_labels(world["intake"], make_labels(world), packet_registry=world["registry"])
    key = copy.deepcopy(world["key"])
    tamper(key)
    with pytest.raises(ValueError, match="sealed key"):
        cb.score_programme(world["manifest"], world["intake"], key, gold, seed=1, reps=200)


@pytest.mark.parametrize("leak", [
    "SimSys\u0410 says yes",          # Cyrillic capital A
    "\uff33\uff49\uff4dSysA says",     # fullwidth S i m
    "S\u0456mSysA says",               # Cyrillic small i
    "SimSy\u0455A says",               # Cyrillic small dze (looks like s)
])
def test_gap_homoglyph_and_fullwidth_identity_leaks_are_redacted(leak):
    """G3: look-alike Unicode letters evaded alias redaction and the packet audit."""
    world = build_world(n_q=1, n_sys=1, text=lambda s, q: leak)
    packet = next(iter(world["packets"].values()))
    assert "[REDACTED-SYSTEM]" in packet["items"][0]["answer_text"]
    raw = copy.deepcopy(packet)
    raw["items"][0]["answer_text"] = leak
    assert cb.audit_packet_blinding(raw, world["key"])["blinded"] is False


def test_gap_gold_resolved_for_another_intake_is_refused():
    """G4: scoring silently accepted gold labels resolved against a different intake."""
    w1, w2 = build_world(n_q=2), build_world(n_q=3)
    gold = cb.resolve_gold_labels(w1["intake"], make_labels(w1), packet_registry=w1["registry"])
    with pytest.raises(ValueError, match="gold labels"):
        cb.score_programme(w2["manifest"], w2["intake"], w2["key"], gold, seed=1, reps=200)


def test_gap_min_reviewers_threshold_is_enforced_not_just_validated():
    """G5: a raised min_reviewers_per_unit was accepted but silently ignored by the gate."""
    world = build_world(n_q=30)
    _, report = score(world, reps=200, thresholds={"min_questions": 10, "min_reviewers_per_unit": 3})
    assert "min_reviewers_per_unit_met" in report["ranking_gate"]["failed_checks"]
    world3 = build_world(n_q=30, reviewers=("rev-1", "rev-2", "rev-3"))
    _, report3 = score(world3, reps=200, thresholds={"min_questions": 10, "min_reviewers_per_unit": 3})
    assert "min_reviewers_per_unit_met" not in report3["ranking_gate"]["failed_checks"]


def test_determinism_across_processes_and_hash_seeds(tmp_path):
    import os
    import subprocess
    import sys
    script = (
        "import json, sys; sys.path[:0] = [%r, %r]\n"
        "import test_competitive_benchmark_programme as t\n"
        "w = t.build_world(n_q=12, n_sys=3)\n"
        "print(json.dumps(t.score(w, seed=5)[1], sort_keys=True))\n"
    ) % (str(ROOT / "src"), str(ROOT / "tests"))
    outputs = set()
    for hash_seed in ("0", "1", "12345"):
        env = {**os.environ, "PYTHONHASHSEED": hash_seed}
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, env=env,
                                cwd=tmp_path, check=True)
        outputs.add(result.stdout)
    assert len(outputs) == 1
