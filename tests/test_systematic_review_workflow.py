"""P2 systematic-review workflow: synthetic validation suite.

ALL FIXTURES IN THIS MODULE ARE SYNTHETIC ENGINEERING DATA. Titles, DOIs
(10.5555/synthetic-* prefix), reviewers, models and quotes are invented to
exercise workflow integrity. Passing these tests says nothing about the
quality of any real systematic review.
"""
from __future__ import annotations

import copy
import hashlib
import json
import random

import pytest

from sycophancy_search.research_intelligence_workflows import create_review_audit
from sycophancy_search.systematic_review import (
    SystematicReviewError,
    amend_protocol,
    apply_duplicate_decisions,
    build_prisma_2020_flow,
    correct_extraction_cell,
    deduplicate_records,
    export_systematic_review,
    extract_records,
    included_record_ids,
    prisma_flow,
    protocol_exclusion_reasons,
    register_protocol,
    screen_stage,
    validate_extraction_schema,
    validate_protocol,
    validate_reviewer_registry,
    verify_protocol_record,
)
from sycophancy_search.scientific_assurance import verify_reproducibility_manifest

SYNTHETIC = "synthetic engineering data"
T0 = "2026-01-01T00:00:00+00:00"
T1 = "2026-02-01T00:00:00+00:00"
PROTOCOL = {
    "review_question": "SYNTHETIC: does intervention X change outcome Y?",
    "databases": ["synthetic-db-a", "synthetic-db-b"], "search_date": "2026-01-01",
    "search_strategy": "synthetic AND query", "inclusion_criteria": ["randomized design", "adult population"],
    "exclusion_criteria": ["wrong population", "wrong design", "wrong outcome"],
    "eligible_study_types": ["RCT"], "primary_outcomes": ["outcome Y"],
    "screening_plan": "dual independent, third-reviewer adjudication", "extraction_plan": "schema v1",
}
REVIEWERS = {"H1": {"type": "human"}, "H2": {"type": "human"}, "H3": {"type": "human"},
             "AI1": {"type": "ai", "model": "synthetic-model-x"}, "AI2": {"type": "ai", "model": "synthetic-model-y"}}


def proto():
    return register_protocol(PROTOCOL, registered_at=T0, registered_by="H1")


def rec(i, **kw):
    row = {"title": f"Synthetic trial number {i} of intervention {i * 7}", "doi": f"10.5555/synthetic-{i}",
           "year": 2020, "source": "synthetic-db-a", "note": SYNTHETIC}
    row.update(kw)
    return row


def dec(rid, reviewer, decision, p, reason=None, role="primary", **kw):
    row = {"record_id": rid, "reviewer_id": reviewer, "decision": decision, "role": role,
           "protocol_sha256": p["active_sha256"]}
    if reason:
        row["exclusion_reason"] = reason
    if role == "adjudicator":
        row.setdefault("adjudication_reason", "synthetic adjudication rationale")
    row.update(kw)
    return row


def ta(p, ids, decisions, **kw):
    return screen_stage(p, "title_abstract", list(ids), decisions, REVIEWERS, **kw)


def both(rid, reviewer_a, reviewer_b, decision, p, reason=None):
    return [dec(rid, reviewer_a, decision, p, reason), dec(rid, reviewer_b, decision, p, reason)]


def record_status(screen, rid):
    return next(r for r in screen["records"] if r["record_id"] == rid)["status"]


SOURCE_TEXT = "Synthetic methods. Adults aged 40 were randomized. Outcome Y fell by 12%. Adults aged 40 again."
SRC_HASH = hashlib.sha256(b"synthetic-source").hexdigest()


def evidence(doi="10.5555/synthetic-1"):
    return {"ev-1": {"evidence_id": "ev-1", "doi": doi, "text": SOURCE_TEXT, "source_sha256": SRC_HASH,
                     "page": 3, "section": "methods"}}


SCHEMA = {"fields": [{"name": "population", "type": "text"}, {"name": "effect_pct", "type": "number"},
                     {"name": "design", "type": "category", "categories": ["RCT", "cohort"]},
                     {"name": "sample_size", "type": "integer", "required": False}]}


def cell(value, quote="Outcome Y fell by 12%.", **kw):
    row = {"value": value, "evidence_id": "ev-1", "doi": "10.5555/synthetic-1", "exact_quote": quote,
           "source_sha256": SRC_HASH, "page": 3, "section": "methods"}
    row.update(kw)
    return row


def full_cells():
    return {"population": cell("adults", quote="were randomized"), "effect_pct": cell(12.0),
            "design": cell("RCT", quote="randomized")}


def pipeline(n=6, seed=0, extract=True):
    """Synthetic end-to-end run: dedup -> TA -> FT -> extraction."""
    rng = random.Random(seed)
    records = [rec(i) for i in range(n)]
    records += [dict(records[i], doi="https://doi.org/" + records[i]["doi"].upper(), source="synthetic-db-b")
                for i in range(0, n, 3)]
    rng.shuffle(records)
    p = proto()
    d = deduplicate_records(records)
    ids = [r["record_id"] for r in d["records"]]
    decisions = []
    for k, rid in enumerate(sorted(ids)):
        decisions += both(rid, "H1", "H2", "exclude", p, "wrong design") if k % 3 == 0 else both(rid, "H1", "AI1", "include", p)
    s1 = ta(p, ids, decisions)
    inc = included_record_ids(s1)
    nr = {inc[0]: "synthetic: report unavailable"} if len(inc) > 2 else {}
    fdec = []
    for k, rid in enumerate(inc):
        if rid in nr:
            continue
        fdec += both(rid, "H2", "H3", "exclude", p, "wrong outcome") if k % 2 else both(rid, "H2", "H3", "include", p)
    s2 = screen_stage(p, "full_text", inc, fdec, REVIEWERS, not_retrieved=nr)
    ex = None
    if extract:
        final = included_record_ids(s2)
        ex = extract_records(SCHEMA, [{"record_id": rid, "extractor_id": "H1", "cells": full_cells()} for rid in final],
                             evidence(), REVIEWERS, included_ids=final)
    return p, d, s1, s2, ex


# =============================== UNIT: protocol ===============================

def test_register_protocol_creates_frozen_hashed_version_one():
    p = proto()
    assert p["active_version"] == 1 and len(p["active_sha256"]) == 64 and p["versions"][0]["frozen_at"] == T0


def test_registered_protocol_verifies():
    assert verify_protocol_record(proto())["valid"]


@pytest.mark.parametrize("field", list(PROTOCOL))
def test_register_rejects_protocol_missing_any_required_field(field):
    with pytest.raises(SystematicReviewError, match=field):
        register_protocol({k: v for k, v in PROTOCOL.items() if k != field}, registered_at=T0, registered_by="H1")


@pytest.mark.parametrize("stamp", ["2026-01-01T00:00:00", "", "not-a-date", None])
def test_register_requires_timezone_aware_timestamp(stamp):
    with pytest.raises(SystematicReviewError):
        register_protocol(PROTOCOL, registered_at=stamp, registered_by="H1")


def test_register_requires_actor():
    with pytest.raises(SystematicReviewError):
        register_protocol(PROTOCOL, registered_at=T0, registered_by="  ")


def test_register_rejects_duplicate_exclusion_reasons():
    with pytest.raises(SystematicReviewError, match="duplicates"):
        register_protocol({**PROTOCOL, "exclusion_criteria": ["wrong design", "Wrong  design"]},
                          registered_at=T0, registered_by="H1")


def test_amendment_is_versioned_with_rationale_and_changed_fields():
    p = proto()
    p2 = amend_protocol(p, {"exclusion_criteria": PROTOCOL["exclusion_criteria"] + ["duplicate cohort"]},
                        rationale="synthetic: overlapping cohorts found", amended_at=T1, amended_by="H2")
    assert p2["active_version"] == 2 and p2["versions"][1]["changed_fields"] == ["exclusion_criteria"]
    assert p2["versions"][1]["previous_entry_sha256"] == p2["versions"][0]["entry_sha256"]
    assert verify_protocol_record(p2)["amendment_count"] == 1
    assert "duplicate cohort" in protocol_exclusion_reasons(p2)


def test_amendment_does_not_mutate_input_record():
    p = proto(); snapshot = copy.deepcopy(p)
    amend_protocol(p, {"search_date": "2026-01-15"}, rationale="r", amended_at=T1, amended_by="H2")
    assert p == snapshot


@pytest.mark.parametrize("kwargs, match", [
    ({"rationale": " ", "amended_at": T1, "amended_by": "H2"}, "rationale"),
    ({"rationale": "r", "amended_at": "2025-12-31T00:00:00+00:00", "amended_by": "H2"}, "before"),
    ({"rationale": "r", "amended_at": "2026-02-01", "amended_by": "H2"}, "timezone"),
    ({"rationale": "r", "amended_at": T1, "amended_by": ""}, "amended_by"),
])
def test_amendment_preconditions_fail_closed(kwargs, match):
    with pytest.raises(SystematicReviewError, match=match):
        amend_protocol(proto(), {"search_date": "2026-01-15"}, **kwargs)


def test_noop_amendment_rejected():
    with pytest.raises(SystematicReviewError, match="does not change"):
        amend_protocol(proto(), {"search_date": PROTOCOL["search_date"]}, rationale="r", amended_at=T1, amended_by="H2")


def test_amendment_cannot_blank_required_field():
    with pytest.raises(SystematicReviewError, match="invalid"):
        amend_protocol(proto(), {"exclusion_criteria": []}, rationale="r", amended_at=T1, amended_by="H2")


def test_legacy_validate_protocol_still_accepts_registered_content():
    assert validate_protocol(proto()["versions"][0]["content"])["valid"]


# ======================= ADVERSARIAL: protocol tampering ======================

@pytest.mark.parametrize("mutate", [
    lambda c: c["exclusion_criteria"].append("silently added reason"),
    lambda c: c["inclusion_criteria"].__setitem__(0, "any design"),
    lambda c: c.__setitem__("review_question", "SYNTHETIC: a different question"),
    lambda c: c.__setitem__("search_date", "2026-06-01"),
    lambda c: c.__setitem__("primary_outcomes", ["outcome Z"]),
])
def test_silent_edit_after_freeze_is_detected(mutate):
    p = proto(); mutate(p["versions"][0]["content"])
    assert verify_protocol_record(p)["reason"] == "protocol_edited_after_freeze"


def test_silent_edit_of_amended_version_detected():
    p = amend_protocol(proto(), {"search_date": "2026-01-15"}, rationale="r", amended_at=T1, amended_by="H2")
    p["versions"][1]["content"]["exclusion_criteria"] = ["anything"]
    assert verify_protocol_record(p)["reason"] == "protocol_edited_after_freeze"


def test_metadata_edit_detected():
    p = proto(); p["versions"][0]["actor"] = "someone else"
    assert verify_protocol_record(p)["reason"] == "protocol_version_metadata_edited"


def test_dropping_an_amendment_detected():
    p = amend_protocol(proto(), {"search_date": "2026-01-15"}, rationale="r", amended_at=T1, amended_by="H2")
    p["versions"].pop()
    assert verify_protocol_record(p)["reason"] == "active_version_pointer_mismatch"


def test_rewritten_version_one_changes_protocol_id():
    p = proto(); original_id = p["protocol_id"]
    forged = register_protocol({**PROTOCOL, "review_question": "SYNTHETIC: forged"}, registered_at=T0, registered_by="H1")
    forged["protocol_id"] = original_id
    assert verify_protocol_record(forged)["reason"] == "protocol_id_mismatch"


def test_amending_a_tampered_record_fails_closed():
    p = proto(); p["versions"][0]["content"]["search_date"] = "2030-01-01"
    with pytest.raises(SystematicReviewError, match="protocol_edited_after_freeze"):
        amend_protocol(p, {"search_strategy": "x"}, rationale="r", amended_at=T1, amended_by="H2")


@pytest.mark.parametrize("bad", [None, {}, {"schema_version": "other"}, [1, 2]])
def test_verify_rejects_non_protocol_objects(bad):
    assert not verify_protocol_record(bad)["valid"]


# =============================== UNIT/ADVERSARIAL: dedup ===============================

@pytest.mark.parametrize("variant", [
    "10.5555/SYNTHETIC-1", "https://doi.org/10.5555/synthetic-1", "http://dx.doi.org/10.5555/synthetic-1",
    "doi:10.5555/synthetic-1", "DOI: 10.5555/synthetic-1", " 10.5555/synthetic-1. ",
    "https://doi.org/10.5555%2Fsynthetic-1", "https://www.doi.org/10.5555/synthetic-1",
])
def test_doi_variants_merge_as_exact_duplicates(variant):
    d = deduplicate_records([rec(1), rec(1, doi=variant, source="synthetic-db-b")])
    assert d["unique_records"] == 1 and d["duplicates"][0]["rule"] == "doi_exact"


@pytest.mark.parametrize("title", ["SYNTHETIC TRIAL NUMBER 1 OF INTERVENTION 7", "Synthetic trial: number 1, of intervention 7!",
                                   "  synthetic   trial number 1 of intervention 7 "])
def test_normalized_title_and_year_merge_without_doi(title):
    d = deduplicate_records([rec(1, doi=None), rec(1, doi=None, title=title)])
    assert d["unique_records"] == 1 and d["duplicates"][0]["rule"] == "title_year_exact"


def test_title_match_merges_doi_record_with_doi_less_record():
    assert deduplicate_records([rec(1), rec(1, doi="")])["unique_records"] == 1


@pytest.mark.parametrize("second, reason", [
    ({"year": 2021, "doi": None}, "same_title_different_year"),
    ({"year": None, "doi": None}, "same_title_year_missing_on_one"),
    ({"doi": "10.5555/synthetic-other"}, "same_title_different_doi"),
])
def test_ambiguous_same_title_is_flagged_not_merged(second, reason):
    first = rec(1, doi=None) if second.get("doi", "x") is None else rec(1)
    d = deduplicate_records([first, rec(1, **second)])
    assert d["unique_records"] == 2 and d["duplicates_removed"] == 0
    assert reason in d["uncertain_duplicates"][0]["reasons"]
    assert d["uncertain_duplicates"][0]["status"] == "pending_human_decision"


@pytest.mark.parametrize("near", [
    "Synthetic trial number 1 of intervention 7s",          # plural typo
    "Synthetic trail number 1 of intervention 7",           # transposition typo
    "Synthetic trial number 1 of the intervention 7",       # inserted word
    "Synthetic trial numbr 1 of intervention 7",            # deletion
])
def test_near_duplicate_titles_flagged_for_human(near):
    d = deduplicate_records([rec(1, doi=None), rec(1, doi=None, title=near)])
    assert d["unique_records"] == 2
    assert d["uncertain_duplicates"] and "near_duplicate_title" in d["uncertain_duplicates"][0]["reasons"]


@pytest.mark.parametrize("a, b", [
    ("Effects of exercise on sleep in adults", "Effects of diet on mood in children"),
    ("Synthetic cohort A", "Unrelated synthetic registry analysis"),
    ("Vitamin D and fracture risk", "Vitamin K and bleeding risk in older adults"),
])
def test_clearly_distinct_titles_not_flagged(a, b):
    d = deduplicate_records([{"title": a}, {"title": b}])
    assert d["unique_records"] == 2 and d["uncertain_duplicates"] == []


def test_same_doi_conflicting_titles_flagged_not_merged():
    d = deduplicate_records([rec(1), rec(1, title="A completely different synthetic article")])
    assert d["unique_records"] == 2 and d["identity_conflicts"]
    assert "same_doi_conflicting_titles" in d["uncertain_duplicates"][0]["reasons"]


def test_transitive_title_match_cannot_merge_two_different_dois():
    d = deduplicate_records([rec(1), rec(1, doi=None), rec(1, doi="10.5555/synthetic-other")])
    dois = sorted(r.get("doi") or "" for r in d["records"])
    assert "10.5555/synthetic-1" in dois and "10.5555/synthetic-other" in dois
    assert d["identified"] == d["unique_records"] + d["duplicates_removed"]
    assert any("transitive_match_across_different_dois" in u["reasons"] or "same_title_different_doi" in u["reasons"]
               for u in d["uncertain_duplicates"])


def test_same_doi_different_year_merges_with_audited_note():
    d = deduplicate_records([rec(1), rec(1, year=2021)])
    assert d["unique_records"] == 1 and d["duplicates"][0]["notes"] == ["year_differs_between_merged_records"]


@pytest.mark.parametrize("a, b", [
    ("Synthetic trial number 1 of intervention 7", "Synthetic trial number 2 of intervention 14"),
    ("Phase 2 synthetic trial of drug X", "Phase 3 synthetic trial of drug X"),
    ("Synthetic cohort study part 1", "Synthetic cohort study part 2"),
])
def test_regression_numbered_series_titles_not_flagged_as_near_duplicates(a, b):
    d = deduplicate_records([{"title": a}, {"title": b}])
    assert d["uncertain_duplicates"] == []


def test_regression_near_duplicate_titles_with_distinct_dois_not_flagged():
    d = deduplicate_records([rec(1), rec(1, doi="10.5555/synthetic-x", title=rec(1)["title"] + "s")])
    assert d["uncertain_duplicates"] == [] and d["unique_records"] == 2


def test_most_complete_record_is_retained():
    d = deduplicate_records([rec(1, abstract=None), rec(1, abstract="synthetic abstract", url="https://example.org/1")])
    assert d["records"][0]["abstract"] == "synthetic abstract"


def test_records_without_identity_are_kept_separately():
    d = deduplicate_records([{"source": "x"}, {"source": "y"}])
    assert d["unique_records"] == 2


def test_dedup_log_has_one_entry_per_input():
    records = [rec(1), rec(1, doi="10.5555/SYNTHETIC-1"), rec(2)]
    d = deduplicate_records(records)
    assert sorted(e["input_index"] for e in d["dedup_log"]) == [0, 1, 2]
    assert sum(e["disposition"] == "duplicate_removed" for e in d["dedup_log"]) == 1


def test_source_record_id_preserved():
    d = deduplicate_records([rec(1, record_id="my-id")])
    assert d["records"][0]["source_record_id"] == "my-id" and d["records"][0]["record_id"].startswith("SR-")


@pytest.mark.parametrize("bad", [[rec(1), "not a record"], [None], "not a list"])
def test_dedup_fails_closed_on_malformed_input(bad):
    with pytest.raises(SystematicReviewError):
        deduplicate_records(bad)


def test_human_merge_decision_applies_and_is_audited():
    d = deduplicate_records([rec(1, doi=None), rec(1, doi=None, title="Synthetic trail number 1 of intervention 7")])
    pair = d["uncertain_duplicates"][0]["pair_id"]
    d2 = apply_duplicate_decisions(d, {pair: {"decision": "merge", "reviewer_id": "H1", "rationale": "typo"}}, REVIEWERS)
    assert d2["unique_records"] == 1 and d2["duplicates"][-1]["rule"] == "human_confirmed_duplicate"
    assert d2["uncertain_duplicates"][0]["status"] == "human_decided_merge" and d2["reconciled"]
    assert d["unique_records"] == 2  # input not mutated


def test_human_keep_separate_decision():
    d = deduplicate_records([rec(1, doi=None), rec(1, doi=None, year=2021)])
    pair = d["uncertain_duplicates"][0]["pair_id"]
    d2 = apply_duplicate_decisions(d, {pair: {"decision": "keep_separate", "reviewer_id": "H2", "rationale": "two cohorts"}}, REVIEWERS)
    assert d2["unique_records"] == 2 and d2["uncertain_duplicates"][0]["status"] == "human_decided_keep_separate"


@pytest.mark.parametrize("decision", [
    {"decision": "merge", "reviewer_id": "AI1", "rationale": "model says so"},
    {"decision": "merge", "reviewer_id": "H1", "rationale": "x", "model": "synthetic-model-x"},
    {"decision": "merge", "reviewer_id": "H1", "rationale": ""},
    {"decision": "probably", "reviewer_id": "H1", "rationale": "x"},
    {"decision": "merge", "reviewer_id": "nobody", "rationale": "x"},
])
def test_duplicate_decisions_require_valid_human(decision):
    d = deduplicate_records([rec(1, doi=None), rec(1, doi=None, year=2021)])
    with pytest.raises(SystematicReviewError):
        apply_duplicate_decisions(d, {d["uncertain_duplicates"][0]["pair_id"]: decision}, REVIEWERS)


def test_duplicate_decision_for_unknown_pair_rejected():
    with pytest.raises(SystematicReviewError, match="unknown"):
        apply_duplicate_decisions(deduplicate_records([rec(1)]), {"DUP-x": {}}, REVIEWERS)


# ======================== PROPERTY: dedup invariants ========================

def _random_records(seed):
    rng = random.Random(seed)
    base = [rec(i, year=2015 + rng.randint(0, 5)) for i in range(rng.randint(0, 12))]
    out = list(base)
    for r in base:
        roll = rng.random()
        if roll < 0.3:
            out.append(dict(r, doi="https://doi.org/" + r["doi"].upper()))
        elif roll < 0.45:
            out.append(dict(r, doi=None))
        elif roll < 0.55:
            out.append(dict(r, title=r["title"] + "s", doi=None))
        elif roll < 0.6:
            out.append(dict(r, doi=r["doi"] + "-v2"))
    rng.shuffle(out)
    return out


def _signature(d):
    return (sorted((r["record_id"], hashlib.sha256(json.dumps(r, sort_keys=True).encode()).hexdigest()) for r in d["records"]),
            sorted((u["pair_id"], tuple(u["reasons"])) for u in d["uncertain_duplicates"]),
            d["duplicates_removed"])


@pytest.mark.parametrize("seed", range(12))
def test_dedup_is_order_independent(seed):
    records = _random_records(seed)
    shuffled = list(records); random.Random(seed + 100).shuffle(shuffled)
    assert _signature(deduplicate_records(records)) == _signature(deduplicate_records(shuffled))


@pytest.mark.parametrize("seed", range(12))
def test_dedup_accounting_always_reconciles(seed):
    records = _random_records(seed)
    d = deduplicate_records(records)
    assert d["identified"] == len(records) == d["unique_records"] + d["duplicates_removed"] == len(d["dedup_log"])
    retained_ids = {r["record_id"] for r in d["records"]}
    assert {e["record_id"] for e in d["dedup_log"]} == retained_ids
    assert len(retained_ids) == len(d["records"])


# ============================ UNIT/ADVERSARIAL: screening ============================

def test_dual_human_agreement_include():
    p = proto(); s = ta(p, ["R1"], both("R1", "H1", "H2", "include", p))
    assert record_status(s, "R1") == "include" and s["release_ready"]


def test_dual_agreement_exclude_records_protocol_reason():
    p = proto(); s = ta(p, ["R1"], both("R1", "H1", "H2", "exclude", p, "Wrong  Population"))
    row = s["records"][0]
    assert row["status"] == "exclude" and row["exclusion_reason"] == "wrong population"


def test_human_ai_pair_is_valid_and_labelled():
    p = proto(); s = ta(p, ["R1"], both("R1", "H1", "AI1", "include", p))
    assert s["records"][0]["status"] == "include" and s["ai_decision_count"] == 1
    ai_row = [d for d in s["records"][0]["decisions"] if d["reviewer_type"] == "ai"][0]
    assert ai_row["ai_model"] == "synthetic-model-x"


def test_two_ai_primaries_do_not_make_dual_review():
    p = proto(); s = ta(p, ["R1"], both("R1", "AI1", "AI2", "include", p))
    assert record_status(s, "R1") == "requires_human_primary_reviewer" and not s["release_ready"]


def test_disagreement_stays_open_without_adjudicator():
    p = proto(); s = ta(p, ["R1"], [dec("R1", "H1", "include", p), dec("R1", "H2", "exclude", p, "wrong design")])
    assert record_status(s, "R1") == "conflict_requires_adjudication" and not s["release_ready"]


def test_disagreement_resolved_by_distinct_human_third_reviewer():
    p = proto()
    s = ta(p, ["R1"], [dec("R1", "H1", "include", p), dec("R1", "AI1", "exclude", p, "wrong design"),
                       dec("R1", "H3", "include", p, role="adjudicator")])
    row = s["records"][0]
    assert row["status"] == "include" and row["resolved_by"] == "third_reviewer_adjudication" and row["adjudicator_id"] == "H3"


@pytest.mark.parametrize("adjudicator", ["H1", "h1", " H1 "])
def test_primary_reviewer_cannot_adjudicate_own_conflict(adjudicator):
    p = proto()
    s = ta(p, ["R1"], [dec("R1", "H1", "include", p), dec("R1", "H2", "exclude", p, "wrong design"),
                       dec("R1", adjudicator, "include", p, role="adjudicator")])
    assert record_status(s, "R1") == "blocked_adjudicator_not_independent"


def test_ai_cannot_adjudicate():
    p = proto()
    s = ta(p, ["R1"], [dec("R1", "H1", "include", p), dec("R1", "H2", "exclude", p, "wrong design"),
                       dec("R1", "AI1", "include", p, role="adjudicator")])
    assert s["invalid_decisions"][0]["error"] == "ai_cannot_adjudicate" and record_status(s, "R1") == "blocked_invalid_decision"


def test_adjudication_requires_rationale():
    p = proto()
    s = ta(p, ["R1"], [dec("R1", "H1", "include", p), dec("R1", "H2", "exclude", p, "wrong design"),
                       dec("R1", "H3", "include", p, role="adjudicator", adjudication_reason=" ")])
    assert s["invalid_decisions"][0]["error"] == "adjudication_without_rationale"


def test_disagreeing_adjudicators_block():
    p = proto()
    s = ta(p, ["R1"], [dec("R1", "H1", "include", p), dec("R1", "AI1", "exclude", p, "wrong design"),
                       dec("R1", "H2", "include", p, role="adjudicator"),
                       dec("R1", "H3", "exclude", p, "wrong design", role="adjudicator")])
    assert record_status(s, "R1") == "blocked_adjudicators_disagree"


@pytest.mark.parametrize("second", ["H1", "h1", "  H1", "H1 "])
def test_same_reviewer_as_both_primaries_blocked(second):
    p = proto(); s = ta(p, ["R1"], [dec("R1", "H1", "include", p), dec("R1", second, "include", p)])
    assert record_status(s, "R1") == "blocked_same_reviewer_repeated" and not s["release_ready"]


def test_ai_posing_as_human_via_reviewer_type_rejected():
    p = proto(); s = ta(p, ["R1"], [dec("R1", "H1", "include", p), dec("R1", "AI1", "include", p, reviewer_type="human")])
    assert s["invalid_decisions"][0]["error"] == "reviewer_type_mismatch" and record_status(s, "R1") == "blocked_invalid_decision"


@pytest.mark.parametrize("key", ["model", "model_id", "prompt", "generated_by_ai"])
def test_ai_output_submitted_under_human_id_rejected(key):
    p = proto(); s = ta(p, ["R1"], [dec("R1", "H1", "include", p), dec("R1", "H2", "include", p, **{key: "synthetic-model-x"})])
    assert s["invalid_decisions"][0]["error"] == "ai_provenance_on_human_decision"


@pytest.mark.parametrize("registry, match", [
    ({"H1": {"type": "human", "model": "synthetic-model-x"}}, "AI model metadata"),
    ({"AI1": {"type": "ai"}}, "model identifier"),
    ({"X": {"type": "robot"}}, "type"),
    ({"H1": {"type": "human"}, "h1 ": {"type": "human"}}, "twice"),
    ({}, "non-empty"),
])
def test_reviewer_registry_fails_closed(registry, match):
    with pytest.raises(SystematicReviewError, match=match):
        validate_reviewer_registry(registry)


@pytest.mark.parametrize("bad, error", [
    (dict(reviewer_id="ghost"), "unregistered_reviewer"),
    (dict(decision="maybe"), "invalid_decision_value"),
    (dict(decision="exclude", exclusion_reason="not relevant enough"), "exclusion_reason_not_in_protocol"),
    (dict(decision="exclude"), "exclusion_reason_not_in_protocol"),
    (dict(exclusion_reason="wrong design"), "exclusion_reason_on_include_decision"),
    (dict(role="observer"), "invalid_role"),
    (dict(protocol_sha256="0" * 64), "decision_not_made_under_active_protocol_version"),
    (dict(record_id="R-unknown"), "record_not_eligible_for_stage"),
])
def test_invalid_decisions_are_reported_and_block(bad, error):
    p = proto()
    row = {**dec("R1", "H2", "include", p), **bad}
    s = ta(p, ["R1"], [dec("R1", "H1", "include", p), row])
    assert s["invalid_decisions"][0]["error"] == error and not s["release_ready"]


def test_decision_made_under_superseded_protocol_is_rejected():
    p1 = proto()
    p2 = amend_protocol(p1, {"exclusion_criteria": ["wrong population"]}, rationale="synthetic narrowing",
                        amended_at=T1, amended_by="H2")
    s = ta(p2, ["R1"], both("R1", "H1", "H2", "include", p1))
    assert {e["error"] for e in s["invalid_decisions"]} == {"decision_not_made_under_active_protocol_version"}


def test_reason_removed_by_amendment_no_longer_accepted():
    p2 = amend_protocol(proto(), {"exclusion_criteria": ["wrong population"]}, rationale="r", amended_at=T1, amended_by="H2")
    s = ta(p2, ["R1"], both("R1", "H1", "H2", "exclude", p2, "wrong design"))
    assert s["invalid_decisions"][0]["error"] == "exclusion_reason_not_in_protocol"


def test_tampered_protocol_blocks_screening():
    p = proto(); p["versions"][0]["content"]["exclusion_criteria"].append("injected")
    with pytest.raises(SystematicReviewError, match="protocol_edited_after_freeze"):
        ta(p, ["R1"], [])


def test_unscreened_records_are_never_dropped():
    p = proto(); s = ta(p, ["R1", "R2", "R3"], both("R1", "H1", "H2", "include", p) + [dec("R2", "H1", "include", p)])
    assert [r["status"] for r in s["records"]] == ["include", "awaiting_second_reviewer", "awaiting_screening"]
    assert s["counts"] == {"include": 1, "exclude": 0, "not_retrieved": 0, "pending": 2}


def test_full_text_reason_conflict_requires_adjudication():
    p = proto()
    s = screen_stage(p, "full_text", ["R1"], [dec("R1", "H1", "exclude", p, "wrong design"),
                                              dec("R1", "H2", "exclude", p, "wrong outcome")], REVIEWERS)
    assert record_status(s, "R1") == "exclusion_reason_conflict_requires_adjudication"


def test_full_text_reason_conflict_resolved_by_adjudicator():
    p = proto()
    s = screen_stage(p, "full_text", ["R1"], [dec("R1", "H1", "exclude", p, "wrong design"),
                                              dec("R1", "H2", "exclude", p, "wrong outcome"),
                                              dec("R1", "H3", "exclude", p, "wrong outcome", role="adjudicator")], REVIEWERS)
    assert s["records"][0]["exclusion_reason"] == "wrong outcome"


def test_title_abstract_reason_difference_does_not_block_exclusion():
    p = proto()
    s = ta(p, ["R1"], [dec("R1", "H1", "exclude", p, "wrong design"), dec("R1", "H2", "exclude", p, "wrong outcome")])
    assert record_status(s, "R1") == "exclude" and s["records"][0]["exclusion_reasons_recorded"] == ["wrong design", "wrong outcome"]


def test_not_retrieved_reports_are_counted_not_dropped():
    p = proto()
    s = screen_stage(p, "full_text", ["R1", "R2"], both("R2", "H1", "H2", "include", p), REVIEWERS,
                     not_retrieved={"R1": "synthetic: paywalled"})
    assert s["counts"]["not_retrieved"] == 1 and record_status(s, "R1") == "not_retrieved"


@pytest.mark.parametrize("stage, eligible, nr", [
    ("title_abstract", ["R1"], {"R1": "x"}),
    ("full_text", ["R1"], {"R9": "x"}),
    ("full_text", ["R1"], {"R1": " "}),
    ("abstract_only", ["R1"], None),
    ("title_abstract", ["R1", "R1"], None),
])
def test_screening_configuration_errors_fail_closed(stage, eligible, nr):
    with pytest.raises(SystematicReviewError):
        screen_stage(proto(), stage, eligible, [], REVIEWERS, not_retrieved=nr)


def test_decision_on_not_retrieved_report_rejected():
    p = proto()
    s = screen_stage(p, "full_text", ["R1"], [dec("R1", "H1", "include", p)], REVIEWERS, not_retrieved={"R1": "x"})
    assert s["invalid_decisions"][0]["error"] == "record_marked_not_retrieved"


def test_reviewer_agreement_reuses_kappa_adjudication():
    p = proto()
    decisions = both("A", "H1", "H2", "include", p) + both("B", "H1", "H2", "exclude", p, "wrong design") + \
        [dec("C", "H1", "include", p), dec("C", "H2", "exclude", p, "wrong design")]
    s = ta(p, ["A", "B", "C"], decisions)
    assert s["reviewer_agreement"]["paired_case_count"] == 3
    assert s["reviewer_agreement"]["observed_agreement"] == pytest.approx(2 / 3)


def test_non_object_decision_reported():
    p = proto(); s = ta(p, ["R1"], ["include"])
    assert s["invalid_decisions"][0]["error"] == "decision_not_object"


# ============================ extraction ============================

def _extract(cells, extractor="H1", ev=None):
    return extract_records(SCHEMA, [{"record_id": "R1", "extractor_id": extractor, "cells": cells}],
                           ev or evidence(), REVIEWERS, included_ids=["R1"])


def test_extraction_with_verified_provenance_is_release_ready():
    e = _extract(full_cells())
    assert e["release_ready"] and e["cells"]["R1::effect_pct"]["cell"]["page"] == 3


@pytest.mark.parametrize("override, reason", [
    ({"exact_quote": "Outcome Y fell by 50%."}, "provenance:exact_quote_not_found"),
    ({"page": 4}, "provenance:page_locator_mismatch"),
    ({"section": "results"}, "provenance:section_locator_mismatch"),
    ({"doi": "10.5555/synthetic-2"}, "provenance:source_doi_mismatch"),
    ({"source_sha256": "b" * 64}, "provenance:source_hash_mismatch"),
    ({"evidence_id": "ev-404"}, "provenance:unknown_evidence_id"),
    ({"exact_quote": "Adults aged 40"}, "quote_ambiguous_character_offsets_required"),
    ({"char_start": 0, "char_end": 5}, "provenance:character_span_mismatch"),
    ({"page": None}, "provenance:claim_page_missing_or_invalid"),
])
def test_extraction_cell_provenance_failures(override, reason):
    e = _extract({**full_cells(), "effect_pct": cell(12.0, **override)})
    assert any(r["reason"] == reason and r["field"] == "effect_pct" for r in e["rejected"]) and not e["release_ready"]


def test_ambiguous_quote_accepted_with_explicit_offsets():
    start = SOURCE_TEXT.rfind("Adults aged 40")
    e = _extract({**full_cells(), "population": cell("adults", quote="Adults aged 40", char_start=start,
                                                    char_end=start + len("Adults aged 40"))})
    assert e["release_ready"]


@pytest.mark.parametrize("field, value, reason", [
    ("effect_pct", "twelve", "value_not_number"),
    ("effect_pct", True, "value_not_number"),
    ("effect_pct", float("nan"), "value_not_number"),
    ("sample_size", 10.5, "value_not_integer"),
    ("design", "case series", "value_not_in_categories"),
    ("population", "", "value_not_text"),
])
def test_extraction_type_validation(field, value, reason):
    e = _extract({**full_cells(), field: cell(value)})
    assert any(r["reason"] == reason for r in e["rejected"])


def test_not_reported_cell_accepted_without_quote():
    e = _extract({**full_cells(), "effect_pct": {"not_reported": True}})
    assert e["cells"]["R1::effect_pct"]["cell"]["not_reported"] and e["release_ready"]


def test_unknown_field_rejected():
    e = _extract({**full_cells(), "fabricated_field": cell("x")})
    assert any(r["reason"] == "field_not_in_schema" for r in e["rejected"])


def test_missing_required_cell_blocks_release():
    cells = full_cells(); cells.pop("population")
    e = _extract(cells)
    assert e["missing_required_cells"] == [{"record_id": "R1", "field": "population"}] and not e["release_ready"]


def test_ai_extraction_is_labelled_and_needs_human_verification():
    e = _extract(full_cells(), extractor="AI1")
    assert e["cells"]["R1::population"]["extractor_type"] == "ai" and len(e["unverified_ai_cells"]) == 3
    assert not e["release_ready"]
    for f in ("population", "effect_pct", "design"):
        e = correct_extraction_cell(e, "R1", f, action="confirm", reviewer_id="H2", reviewers=REVIEWERS,
                                    reason="checked against source", corrected_at=T1)
    assert e["release_ready"] and len(e["corrections"]) == 3


def test_correction_trail_keeps_prior_value():
    e = _extract(full_cells())
    e2 = correct_extraction_cell(e, "R1", "effect_pct", action="correct", reviewer_id="H2", reviewers=REVIEWERS,
                                 reason="synthetic transcription error", corrected_at=T1, evidence_by_id=evidence(),
                                 new_cell=cell(12.5))
    trail = e2["corrections"][0]
    assert trail["before"]["cell"]["value"] == 12.0 and e2["cells"]["R1::effect_pct"]["cell"]["value"] == 12.5
    assert e["cells"]["R1::effect_pct"]["cell"]["value"] == 12.0  # original object untouched


@pytest.mark.parametrize("kwargs", [
    dict(action="confirm", reviewer_id="AI1", reason="r", corrected_at=T1),
    dict(action="confirm", reviewer_id="H2", reason=" ", corrected_at=T1),
    dict(action="confirm", reviewer_id="H2", reason="r", corrected_at="yesterday"),
    dict(action="overwrite", reviewer_id="H2", reason="r", corrected_at=T1),
    dict(action="correct", reviewer_id="H2", reason="r", corrected_at=T1, new_cell=cell(1.0, exact_quote="not in source")),
])
def test_correction_preconditions_fail_closed(kwargs):
    with pytest.raises(SystematicReviewError):
        correct_extraction_cell(_extract(full_cells()), "R1", "effect_pct", reviewers=REVIEWERS,
                                evidence_by_id=evidence(), **kwargs)


def test_extraction_for_non_included_record_rejected():
    e = extract_records(SCHEMA, [{"record_id": "R9", "extractor_id": "H1", "cells": full_cells()}], evidence(),
                        REVIEWERS, included_ids=["R1"])
    assert e["rejected"][0]["reason"] == "record_not_included_in_review"


def test_human_extraction_with_ai_provenance_rejected():
    e = extract_records(SCHEMA, [{"record_id": "R1", "extractor_id": "H1", "model": "synthetic-model-x",
                                  "cells": full_cells()}], evidence(), REVIEWERS, included_ids=["R1"])
    assert e["rejected"][0]["reason"] == "ai_provenance_on_human_extraction"


def test_duplicate_extraction_row_must_use_correction_trail():
    rows = [{"record_id": "R1", "extractor_id": "H1", "cells": full_cells()}] * 2
    e = extract_records(SCHEMA, rows, evidence(), REVIEWERS, included_ids=["R1"])
    assert e["rejected"][0]["reason"] == "duplicate_extraction_row_use_correction_trail"


@pytest.mark.parametrize("schema", [
    {}, {"fields": []}, {"fields": [{"name": "Bad Name"}]}, {"fields": [{"name": "a"}, {"name": "a"}]},
    {"fields": [{"name": "a", "type": "date"}]}, {"fields": [{"name": "a", "type": "category"}]},
    {"fields": [{"name": "record_id"}]},
])
def test_extraction_schema_validation(schema):
    with pytest.raises(SystematicReviewError):
        validate_extraction_schema(schema)


def test_extraction_schema_hash_is_stable():
    assert validate_extraction_schema(SCHEMA)["schema_sha256"] == validate_extraction_schema(copy.deepcopy(SCHEMA))["schema_sha256"]


# ============================ PRISMA 2020 ============================

def test_full_pipeline_prisma_reconciles_and_is_complete():
    p, d, s1, s2, ex = pipeline()
    flow = build_prisma_2020_flow(d, s1, s2)
    c = flow["counts"]
    assert flow["reconciled"] and flow["complete"] and flow["arithmetic_check"]["valid"]
    assert c["identified"] == 8 and c["duplicates_removed"] == 2 and c["records_screened"] == 6
    assert c["identified_by_source"] == {"synthetic-db-a": 6, "synthetic-db-b": 2}
    assert c["reports_sought"] - c["reports_not_retrieved"] == c["reports_assessed"]
    assert c["reports_assessed"] - c["reports_excluded"] == c["reports_of_included_studies"]


def test_empty_search_reconciles_to_zero():
    p = proto(); d = deduplicate_records([])
    s1 = ta(p, [], []); s2 = screen_stage(p, "full_text", [], [], REVIEWERS)
    flow = build_prisma_2020_flow(d, s1, s2)
    assert flow["complete"] and all(v == 0 for v in flow["counts"].values() if isinstance(v, int))


def test_all_records_excluded_at_title_abstract():
    p = proto(); d = deduplicate_records([rec(i) for i in range(4)])
    ids = [r["record_id"] for r in d["records"]]
    s1 = ta(p, ids, [x for rid in ids for x in both(rid, "H1", "H2", "exclude", p, "wrong population")])
    s2 = screen_stage(p, "full_text", [], [], REVIEWERS)
    flow = build_prisma_2020_flow(d, s1, s2)
    assert flow["complete"] and flow["counts"]["records_excluded"] == 4 and flow["counts"]["studies_included"] == 0


def test_single_record_included():
    p = proto(); d = deduplicate_records([rec(1)]); rid = d["records"][0]["record_id"]
    s1 = ta(p, [rid], both(rid, "H1", "AI1", "include", p))
    s2 = screen_stage(p, "full_text", [rid], both(rid, "H1", "H2", "include", p), REVIEWERS)
    assert build_prisma_2020_flow(d, s1, s2)["counts"]["studies_included"] == 1


def test_multiple_reports_of_one_study_collated():
    p = proto(); d = deduplicate_records([rec(1, study_id="STUDY-A"), rec(2, study_id="STUDY-A"), rec(3)])
    ids = [r["record_id"] for r in d["records"]]
    s1 = ta(p, ids, [x for rid in ids for x in both(rid, "H1", "H2", "include", p)])
    s2 = screen_stage(p, "full_text", ids, [x for rid in ids for x in both(rid, "H1", "H2", "include", p)], REVIEWERS)
    c = build_prisma_2020_flow(d, s1, s2)["counts"]
    assert c["reports_of_included_studies"] == 3 and c["studies_included"] == 2


def test_pending_work_reported_as_blockers_but_still_reconciles():
    p = proto(); d = deduplicate_records([rec(1), rec(2)]); ids = [r["record_id"] for r in d["records"]]
    flow = build_prisma_2020_flow(d, ta(p, ids, both(ids[0], "H1", "H2", "include", p)), None)
    assert flow["reconciled"] and not flow["complete"]
    assert "pending_title_abstract:1" in flow["blockers"] and "full_text_stage_not_run" in flow["blockers"]


def test_uncertain_duplicates_block_completion():
    p = proto(); d = deduplicate_records([rec(1, doi=None), rec(1, doi=None, year=2021)]); ids = [r["record_id"] for r in d["records"]]
    s1 = ta(p, ids, [x for rid in ids for x in both(rid, "H1", "H2", "exclude", p, "wrong design")])
    flow = build_prisma_2020_flow(d, s1, screen_stage(p, "full_text", [], [], REVIEWERS))
    assert flow["reconciled"] and not flow["complete"]
    assert flow["blockers"] == ["uncertain_duplicates_pending_human_decision:1"]


def test_screening_that_omits_a_record_fails_closed():
    p = proto(); d = deduplicate_records([rec(1), rec(2)]); ids = [r["record_id"] for r in d["records"]]
    with pytest.raises(SystematicReviewError, match="exactly the deduplicated"):
        build_prisma_2020_flow(d, ta(p, ids[:1], []), None)


def test_full_text_set_mismatch_fails_closed():
    p, d, s1, s2, _ = pipeline()
    s2 = copy.deepcopy(s2); s2["eligible_record_ids"] = s2["eligible_record_ids"][1:]
    with pytest.raises(SystematicReviewError, match="title/abstract inclusions"):
        build_prisma_2020_flow(d, s1, s2)


def test_stages_under_different_protocol_versions_fail_closed():
    p, d, s1, s2, _ = pipeline()
    s2 = copy.deepcopy(s2); s2["protocol_sha256"] = "f" * 64
    with pytest.raises(SystematicReviewError, match="different protocol"):
        build_prisma_2020_flow(d, s1, s2)


def test_dedup_without_log_fails_closed():
    with pytest.raises(SystematicReviewError, match="log"):
        build_prisma_2020_flow({"identified": 1, "records": []}, None)


@pytest.mark.parametrize("seed", range(15))
def test_property_prisma_ledger_accounts_for_every_record(seed):
    n = 2 + seed % 9
    p, d, s1, s2, _ = pipeline(n=n, seed=seed, extract=False)
    flow = build_prisma_2020_flow(d, s1, s2)
    assert flow["reconciled"] and flow["complete"]
    assert sorted(e["input_index"] for e in flow["ledger"]) == list(range(d["identified"]))
    c = flow["counts"]
    assert c["identified"] == (c["duplicates_removed"] + c["records_excluded"] + c["reports_not_retrieved"]
                               + c["reports_excluded"] + c["reports_of_included_studies"])
    assert sum(c["reports_excluded_by_reason"].values()) == c["reports_excluded"]


def test_legacy_prisma_flow_still_validates_arithmetic():
    assert not prisma_flow(identified=3, duplicates_removed=1, records_screened=1, records_excluded=0, reports_sought=1,
                           reports_not_retrieved=0, reports_assessed=1, reports_excluded=0, studies_included=1)["valid"]


# ============================ export / determinism ============================

def _export(p, d, s1, s2, ex, **kw):
    return export_systematic_review(protocol_record=p, dedup=d, title_abstract=s1, full_text=s2, extraction=ex,
                                    code_revision="synthetic-rev", **kw)


def test_export_is_complete_and_manifest_verifies():
    out = _export(*pipeline())
    assert out["status"] == "complete" and verify_reproducibility_manifest(out["manifest"])["valid"]
    assert set(out["csv"]) == {"dedup_log.csv", "uncertain_duplicates.csv", "screening_decisions.csv",
                               "extraction.csv", "prisma_ledger.csv", "prisma_counts.csv"}
    assert out["manifest"]["parameters"]["export_file_sha256"] == out["file_sha256"]


def test_export_is_byte_deterministic_across_runs():
    a, b = _export(*pipeline(seed=3)), _export(*pipeline(seed=3))
    assert a["json_text"] == b["json_text"] and a["csv"] == b["csv"]
    assert a["manifest"]["manifest_sha256"] == b["manifest"]["manifest_sha256"]


def test_export_independent_of_input_record_order():
    a, b = _export(*pipeline(seed=1)), _export(*pipeline(seed=2))
    assert a["csv"]["screening_decisions.csv"] == b["csv"]["screening_decisions.csv"]
    assert a["csv"]["extraction.csv"] == b["csv"]["extraction.csv"]
    assert a["csv"]["prisma_counts.csv"] == b["csv"]["prisma_counts.csv"]


def test_export_json_round_trips():
    out = _export(*pipeline())
    assert json.loads(out["json_text"])["prisma_2020"]["counts"] == out["json"]["prisma_2020"]["counts"]


@pytest.mark.parametrize("payload", ["=HYPERLINK(\"http://x\")", "+1+1", "-2+3", "@SUM(A1)"])
def test_csv_export_neutralizes_formula_injection(payload):
    p = proto(); d = deduplicate_records([rec(1, source=payload)])
    out = export_systematic_review(protocol_record=p, dedup=d, title_abstract=None, full_text=None, extraction=None)
    assert "'" + payload.replace('"', '""') in out["csv"]["dedup_log.csv"]
    assert out["status"] == "in_progress"


def test_export_refuses_tampered_protocol():
    p, d, s1, s2, ex = pipeline(); p["versions"][0]["content"]["exclusion_criteria"].append("x")
    with pytest.raises(SystematicReviewError, match="protocol_edited_after_freeze"):
        _export(p, d, s1, s2, ex)


def test_export_refuses_screening_under_superseded_protocol():
    p, d, s1, s2, ex = pipeline()
    p2 = amend_protocol(p, {"search_date": "2026-01-20"}, rationale="r", amended_at=T1, amended_by="H2")
    with pytest.raises(SystematicReviewError, match="active protocol"):
        _export(p2, d, s1, s2, ex)


def test_export_refuses_extraction_that_misses_included_records():
    p, d, s1, s2, ex = pipeline()
    ex = copy.deepcopy(ex); ex["included_record_ids"] = ex["included_record_ids"][1:]
    with pytest.raises(SystematicReviewError, match="extraction"):
        _export(p, d, s1, s2, ex)


def test_export_in_progress_when_ai_cells_unverified():
    p, d, s1, s2, _ = pipeline(extract=False)
    final = included_record_ids(s2)
    ex = extract_records(SCHEMA, [{"record_id": rid, "extractor_id": "AI1", "cells": full_cells()} for rid in final],
                         evidence(), REVIEWERS, included_ids=final)
    assert _export(p, d, s1, s2, ex)["status"] == "in_progress"


def test_export_labels_ai_decisions_in_csv():
    out = _export(*pipeline())
    assert ",AI1,ai,synthetic-model-x," in out["csv"]["screening_decisions.csv"]


# ============================ integration with existing modules ============================

def test_existing_review_audit_still_works_with_registered_content():
    audit = create_review_audit(proto()["versions"][0]["content"],
                                [{"record_id": "1", "reviewer_a": "include", "reviewer_b": "include"}])
    assert audit["review_status"] == "ready_for_report"


def test_dedup_output_keeps_keys_used_by_app():
    d = deduplicate_records([{"title": "Paper One", "doi": "10.1234/one"}, {"title": "Paper One", "doi": "https://doi.org/10.1234/ONE"},
                             {"title": "Paper Two", "doi": "10.1234/two"}])
    assert (d["identified"], d["unique_records"], d["duplicates_removed"]) == (3, 2, 1)
    assert {"records", "duplicates", "identity_conflicts", "method", "warning"} <= set(d)


def test_screening_feeds_reproducibility_manifest_reuse():
    out = _export(*pipeline())
    assert out["manifest"]["research_question"] == PROTOCOL["review_question"]
    assert len(out["manifest"]["papers"]) == out["json"]["deduplication"]["unique_records"]


# ============================ regressions for gaps found during validation ============================

def test_regression_identical_identifier_less_records_get_unique_ids_and_merge():
    d = deduplicate_records([{"source": "synthetic-db-a"}, {"source": "synthetic-db-a"}, {"source": "synthetic-db-b"}])
    ids = [r["record_id"] for r in d["records"]]
    assert len(ids) == len(set(ids)) == 2 and d["duplicates"][0]["rule"] == "identical_record_content"


def test_regression_redeciding_a_duplicate_pair_is_rejected_not_crashing():
    d = deduplicate_records([rec(1, doi=None), rec(1, doi=None, year=2021)])
    decision = {d["uncertain_duplicates"][0]["pair_id"]: {"decision": "merge", "reviewer_id": "H1", "rationale": "x"}}
    d2 = apply_duplicate_decisions(d, decision, REVIEWERS)
    with pytest.raises(SystematicReviewError, match="already decided"):
        apply_duplicate_decisions(d2, decision, REVIEWERS)


@pytest.mark.parametrize("value", [{"a", "b"}, float("nan"), object()])
def test_regression_non_json_record_values_rejected_for_reproducible_ids(value):
    with pytest.raises(SystematicReviewError, match="non-JSON"):
        deduplicate_records([{"title": "Synthetic", "extra": value}])


def test_regression_numbered_titles_scale_without_quadratic_blowup():
    import time
    records = [{"title": f"Synthetic study of topic {i} with randomized adults"} for i in range(3000)]
    start = time.perf_counter()
    d = deduplicate_records(records)
    assert d["uncertain_duplicates"] == [] and time.perf_counter() - start < 15


@pytest.mark.parametrize("ids", [[1, 2], ["R1", ""], ["R1", None]])
def test_regression_non_string_record_ids_rejected(ids):
    with pytest.raises(SystematicReviewError):
        screen_stage(proto(), "title_abstract", ids, [], REVIEWERS)


def test_regression_export_strips_credential_like_metadata():
    p = proto(); d = deduplicate_records([rec(1, api_key="synthetic-not-a-real-key", access_token="synthetic")])
    out = export_systematic_review(protocol_record=p, dedup=d, title_abstract=None, full_text=None, extraction=None)
    assert "synthetic-not-a-real-key" not in out["json_text"] and "api_key" not in out["json_text"]


def test_regression_human_merge_after_screening_invalidates_screening():
    p = proto(); d = deduplicate_records([rec(1, doi=None), rec(1, doi=None, year=2021)])
    ids = [r["record_id"] for r in d["records"]]
    s1 = ta(p, ids, [x for rid in ids for x in both(rid, "H1", "H2", "include", p)])
    d2 = apply_duplicate_decisions(d, {d["uncertain_duplicates"][0]["pair_id"]:
                                       {"decision": "merge", "reviewer_id": "H3", "rationale": "same report"}}, REVIEWERS)
    with pytest.raises(SystematicReviewError, match="exactly the deduplicated"):
        build_prisma_2020_flow(d2, s1, None)
