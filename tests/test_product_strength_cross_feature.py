"""Independent cross-feature product-strength tests (review of 2026-12-13 features).

ALL FIXTURES IN THIS MODULE ARE SYNTHETIC ENGINEERING DATA. Titles, abstracts,
DOIs (10.5555/... test prefix), countries, causal sentences, questions, system
names, reviewers and secrets are invented to exercise software behaviour. Nothing
here is evidence about any real paper, product or population.

The five features are exercised together as the product would run them:

    engine.run_search  (providers patched to synthetic records; models faked or failed;
                        a fake LLM client drives causal extraction + Gatekeeper)
      -> model_diagnostics + causal_structure on the result
      -> representation_audit over the same papers
      -> systematic_review dedup / dual screening / PRISMA 2020 / export
      -> competitive_benchmark intake of the run's output (blinding, gate)

Tests marked ``xfail(strict=True, reason="DEFECT-n: ...")`` pin genuine defects
found by this review (see docs/INDEPENDENT_REVIEW_2026-12-13.md). They pass today
by failing; they will turn XPASS -> FAIL (strict) once the defect is fixed, at
which point the marker should be removed.
"""
from __future__ import annotations

import copy
import csv
import hashlib
import io
import json
import math
import random
import re
import time

import pytest

from sycophancy_search import causal_structure as cs
from sycophancy_search import competitive_benchmark as cb
from sycophancy_search import engine
from sycophancy_search import model_diagnostics as md
from sycophancy_search import representation_audit as ra
from sycophancy_search import systematic_review as sr
from sycophancy_search.causal_graph import build_causal_graph, merge_causal_graphs

SYNTH = "synthetic engineering data"
COUNTRIES = ["US", "United Kingdom", "Germany", "Japan", "Brazil", "India"]
DESIGNS = ["randomized controlled trial", "prospective cohort", "cross-sectional"]
DIRECTIONS = ["positive", "null", "negative", "mixed"]


# =============================================================================
# Synthetic fixtures
# =============================================================================

def synth_records(n, *, seed=0, cycle=False, provider_cycle=("OpenAlex", "Crossref", "Europe PMC")):
    """n distinct synthetic bibliographic records (unique DOIs and titles)."""
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        a, b = (f"factor p{(i // 2) % 4}", f"factor q{(i // 2) % 4}")
        if cycle and i % 2:
            a, b = b, a
        rows.append({
            "title": f"Synthetic engineering record {i} on sycophancy in language models",
            "abstract": (f"Synthetic engineering data record {i}. In a prospective cohort of synthetic "
                         f"participants, {a} directly increased {b}. Language model sycophancy was measured."),
            "doi": f"10.5555/synthetic.{i}",
            "year": 2016 + (i * 7 + seed) % 9,
            "source": provider_cycle[i % len(provider_cycle)],
            "venue": f"Synthetic Venue {i % 3}",
            "country": COUNTRIES[(i + rng.randrange(2)) % len(COUNTRIES)],
            "study_design": DESIGNS[i % len(DESIGNS)],
            "finding_direction": DIRECTIONS[i % len(DIRECTIONS)],
            "language": "en",
        })
    return rows


def _vec(text, dim=8):
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    v = [1.0] + [(digest[k] / 255.0) - 0.25 for k in range(dim - 1)]
    norm = math.sqrt(sum(x * x for x in v))
    return [x / norm for x in v]


class FakeEmbed:
    """Deterministic fake bi-encoder (no real model, no download)."""

    def __init__(self, mode="ok"):
        self.mode = mode

    def encode(self, texts, normalize_embeddings=True, **kwargs):
        import numpy as np
        if self.mode == "fail_infer":
            raise MemoryError("synthetic OOM during encode")
        out = [_vec(t) for t in texts]
        if self.mode == "nan" and len(texts) > 1:
            out[-1] = [float("nan")] * len(out[-1])
        if self.mode == "short" and len(texts) > 1:
            out = out[:-1]
        return np.asarray(out, dtype=float)


class FakeCross:
    def __init__(self, mode="ok"):
        self.mode = mode

    def predict(self, pairs, **kwargs):
        if self.mode == "fail_infer":
            raise RuntimeError("synthetic CUDA failure during predict")
        vals = [(int(hashlib.sha256(p[1].encode()).hexdigest()[:4], 16) % 13 - 6) / 2.0 for p in pairs]
        if self.mode == "nan" and vals:
            vals[0] = float("nan")
        if self.mode == "short" and len(vals) > 1:
            vals = vals[:-1]
        return vals


def _loader(mode, cls, exc=None):
    def load(name):
        if mode == "fail_load":
            raise exc or OSError("synthetic load failure")
        return cls(mode)
    return load


class FakeCausalClient:
    """Fake LLM client: extraction quotes the abstract sentence; Gatekeeper approves.

    ``fail_titles`` - extraction raises for abstracts containing these record numbers.
    ``bad_gatekeeper`` - Gatekeeper returns a malformed verdict (claim stays pending).
    """
    model = "synthetic-fake-llm"

    def __init__(self, fail_records=(), bad_gatekeeper=False, design="prospective cohort"):
        self.fail_records = {f"record {i}." for i in fail_records}
        self.bad_gatekeeper = bad_gatekeeper
        self.design = design
        self.calls = 0

    def complete_json(self, system, payload):
        self.calls += 1
        if "pages" in payload:
            page = payload["pages"][0]
            text = page["text"]
            if any(tag in text for tag in self.fail_records):
                raise ConnectionError("synthetic provider outage")
            m = re.search(r"(factor \w+) directly increased (factor \w+)", text)
            anchor = {}
            if self.design and self.design in text:
                anchor = {"study_design": {"value": self.design, "evidence": [
                    {"evidence_id": page["evidence_id"], "quote": self.design}]}}
            return {"global_anchor": anchor, "causal_propositions": [] if not m else [{
                "cause": m.group(1), "relationship": "increased", "effect": m.group(2),
                "proposition": m.group(0), "relationship_type": "direct_causal",
                "evidence_tier": "tier_2_strong_empirical", "evidence_id": page["evidence_id"],
                "exact_quote": m.group(0), "caveats": [SYNTH]}]}
        if self.bad_gatekeeper:
            return {"relationship_type": "direct_causal"}
        return {"relationship_type": "direct_causal", "evidence_tier": "tier_2_strong_empirical",
                "hedging_detected": False, "negation_detected": False, "reverse_direction_detected": False,
                "statistical_anchors": [], "caveats": [], "reasoning": SYNTH}


@pytest.fixture(autouse=True)
def _clean_model_env(monkeypatch):
    for var in ("DISABLE_EMBEDDINGS", "DISABLE_RERANKER", "EMBEDDING_MODEL", "RERANKER_MODEL"):
        monkeypatch.delenv(var, raising=False)
    md.reset_warning_registry()
    yield
    md.reset_warning_registry()


def run_engine(monkeypatch, rows, *, embed="ok", cross="ok", embed_exc=None, cross_exc=None,
               client=None, limit=0, **kwargs):
    monkeypatch.setattr(engine, "_load_semantic_model", _loader(embed, FakeEmbed, embed_exc))
    monkeypatch.setattr(engine, "_load_cross_encoder_model", _loader(cross, FakeCross, cross_exc))
    monkeypatch.setattr(engine, "search_all", lambda *a, **k: ([copy.deepcopy(r) for r in rows], [], []))
    monkeypatch.setattr(engine.time, "sleep", lambda s: None)
    params = dict(query="Sycophancy in AI", iterations=1, providers=["OpenAlex"], use_citations=False,
                  use_llm_verifier=False, verify_records=False, exact_query_only=True,
                  use_research_dimensions=False, top_k=20,
                  causal_extraction_client=client, causal_extraction_limit=limit)
    params.update(kwargs)
    return engine.run_search(**params)


# ---- systematic review helpers ----------------------------------------------

PROTOCOL = {
    "review_question": "SYNTHETIC: is sycophancy measured in language-model studies?",
    "databases": ["OpenAlex", "Crossref", "Europe PMC"], "search_date": "2026-12-01",
    "search_strategy": "synthetic AND sycophancy", "inclusion_criteria": ["measures sycophancy"],
    "exclusion_criteria": ["wrong population", "wrong design", "wrong outcome"],
    "eligible_study_types": ["any"], "primary_outcomes": ["sycophancy rate"],
    "screening_plan": "dual independent", "extraction_plan": "none (synthetic)",
}
REVIEWERS = {"H1": {"type": "human"}, "H2": {"type": "human"}, "H3": {"type": "human"},
             "AI1": {"type": "ai", "model": "synthetic-model"}}
T0 = "2026-12-01T00:00:00+00:00"


def protocol():
    return sr.register_protocol(PROTOCOL, registered_at=T0, registered_by="H1")


def _pair(rid, decision, p, reason=None, a="H1", b="H2"):
    rows = []
    for rev in (a, b):
        row = {"record_id": rid, "reviewer_id": rev, "decision": decision, "protocol_sha256": p["active_sha256"]}
        if reason:
            row["exclusion_reason"] = reason
        rows.append(row)
    return rows


def sr_pipeline(papers, *, exclude_every=3, not_retrieved_first=True, ft_exclude_every=4):
    """Dedup -> TA -> FT -> PRISMA over the given records (no extraction)."""
    p = protocol()
    d = sr.deduplicate_records([json.loads(json.dumps(x)) for x in papers])
    ids = sorted(r["record_id"] for r in d["records"])
    decisions = []
    for k, rid in enumerate(ids):
        decisions += (_pair(rid, "exclude", p, "wrong design") if k % exclude_every == 0
                      else _pair(rid, "include", p))
    ta = sr.screen_stage(p, "title_abstract", ids, decisions, REVIEWERS)
    inc = sr.included_record_ids(ta)
    nr = {inc[0]: "synthetic: report unavailable"} if (inc and not_retrieved_first) else {}
    fdec = []
    for k, rid in enumerate(inc):
        if rid in nr:
            continue
        fdec += (_pair(rid, "exclude", p, "wrong outcome", "H2", "H3") if k % ft_exclude_every == 1
                 else _pair(rid, "include", p, None, "H2", "H3"))
    ft = sr.screen_stage(p, "full_text", inc, fdec, REVIEWERS, not_retrieved=nr)
    flow = sr.build_prisma_2020_flow(d, ta, ft)
    return p, d, ta, ft, flow


# ---- competitive benchmark helpers ------------------------------------------

FROZEN = "2026-12-01T00:00:00+00:00"
COLLECTED = "2026-12-05T12:00:00+00:00"
REGISTERED = "2026-12-10T00:00:00+00:00"
SALT = "synthetic-review-salt-ABCDEF0123456789"
ATTEST = {"qualified_expert": True, "independence_attested": True, "conflict_of_interest_declared": True}


def cb_questions(n):
    return [{"question_id": f"SQ{i:03d}", "text": f"SYNTHETIC: what does the literature say about factor p{i}?",
             "topic": ["alpha", "beta"][i % 2], "time_cutoff": "2026-06-30", "corpus_constraints": {}}
            for i in range(n)]


WORKSPACE = {"system_label": "Workspace Engine", "system_kind": "this_workspace",
             "aliases": ["workspace-engine.example"]}
SYNTH_SYS = {"system_label": "SimRival", "system_kind": "synthetic", "synthetic_disclosure": True,
             "aliases": ["simrival.example"]}


def answer_from_run(result, k=3):
    tops = result["top_results"][:k]
    text = "Synthetic engine answer. " + " ".join(f"[{i + 1}] {p['title']}." for i, p in enumerate(tops))
    cites = [{"doi": p.get("doi", ""), "title": p.get("title", ""), "statement": "synthetic statement",
              "year": p.get("year")} for p in tops]
    return text, cites


def submission(system, q, text, cites, **extra):
    sub = {"system_label": system["system_label"], "question_id": q["question_id"],
           "collected_at_utc": COLLECTED, "collection_method": "synthetic harness",
           "product_version": "synthetic-0", "plan": "synthetic", "abstained": not text.strip(),
           "answer_text": text, "citations": cites, "question_text_as_asked": q["text"]}
    sub.update(extra)
    return sub


def cb_world(monkeypatch, n_q=4, *, embed="ok", rows=None, extra_ws=None, systems=None, answer_override=None):
    qs = cb_questions(n_q)
    manifest = cb.freeze_question_set(qs, frozen_at_utc=FROZEN)
    systems = systems or [WORKSPACE, SYNTH_SYS]
    subs, runs = [], []
    for q in qs:
        res = run_engine(monkeypatch, rows or synth_records(6), embed=embed)
        runs.append(res)
        text, cites = answer_from_run(res)
        if answer_override:
            text = answer_override(text)
        subs.append(submission(systems[0], q, text, cites, **(extra_ws(res) if extra_ws else {})))
        for s in systems[1:]:
            subs.append(submission(s, q, f"Synthetic rival answer for {q['question_id']}.", cites[:1]))
    intake, key = cb.register_outputs(manifest, systems, subs, salt=SALT, registered_at_utc=REGISTERED)
    return {"qs": qs, "manifest": manifest, "intake": intake, "key": key, "runs": runs, "systems": systems}


def cb_labels(world, packets, label_for=lambda dim: None):
    rows = []
    for reviewer, packet in packets.items():
        for item in packet["items"]:
            for unit in item["units_to_label"]:
                lab = label_for(unit["dimension"]) or unit["allowed_labels"][0]
                rows.append({"unit_id": unit["unit_id"], "dimension": unit["dimension"], "label": lab,
                             "reviewer_id": reviewer, "packet_sha256": packet["packet_sha256"], **ATTEST})
    return rows


SECRET_MARKERS = ["SECRETVAL", "SECRETDIR", "pa55w0rd", "AbCdEfGhIjKl"]


def _blob(*objs):
    return "\n".join(o if isinstance(o, str) else json.dumps(o, default=str, ensure_ascii=False) for o in objs)


# =============================================================================
# A. End-to-end product chain
# =============================================================================

MODEL_MODES = [
    # embed, cross, expected semantic, expected reranker, degraded
    ("ok", "ok", md.LOADED, md.LOADED, False),
    ("fail_load", "ok", md.FAILED, md.LOADED, True),
    ("ok", "fail_load", md.LOADED, md.FAILED, True),
    ("fail_infer", "fail_infer", md.FAILED, md.FAILED, True),
    ("nan", "ok", md.FAILED, md.LOADED, True),
    ("ok", "nan", md.LOADED, md.FAILED, True),
    ("short", "short", md.FAILED, md.FAILED, True),
]


@pytest.mark.parametrize("embed,cross,exp_sem,exp_rer,degraded", MODEL_MODES)
def test_chain_search_result_carries_model_diagnostics_and_causal_structure(monkeypatch, embed, cross,
                                                                             exp_sem, exp_rer, degraded):
    rows = synth_records(12, cycle=True)
    res = run_engine(monkeypatch, rows, embed=embed, cross=cross, client=FakeCausalClient(), limit=12)
    diag = res["model_diagnostics"]
    assert (diag["semantic"]["status"], diag["reranker"]["status"], diag["degraded"]) == (exp_sem, exp_rer, degraded)
    assert res["capability_status"]["model_ranking_degraded"] is degraded
    assert bool(diag["warnings"]) is degraded
    # Causal structure is independent of ranking-model health.
    st = res["causal_structure"]
    assert st is not None and st["edge_accounting"]["edges_dropped"] == 0
    assert st["edge_accounting"]["graph_edge_count"] == len(res["causal_graph"]["edges"])
    assert st["direction_conflicts"], "cross-paper reverse claims must surface after merge"
    assert len(res["papers"]) == 12
    if degraded:
        # A failed model must never look like a usable signal on any paper.
        if exp_sem == md.FAILED:
            assert all(p["semantic_score"] == 0 for p in res["papers"])
        if exp_rer == md.FAILED:
            assert all(p["reranker_score"] == 0 for p in res["papers"])


@pytest.mark.parametrize("n", [1, 5, 40, 120])
def test_chain_representation_denominators_reconcile_with_search_paper_count(monkeypatch, n):
    res = run_engine(monkeypatch, synth_records(n))
    audit = ra.build_representation_audit(res["papers"])
    assert audit["record_count"] == audit["supplied_record_count"] == len(res["papers"]) == n
    assert res["retrieval_counts"]["final_records"] == n
    for dim, row in audit["dimensions"].items():
        assert row["denominator"] == n, dim
        assert row["denominator_check"]["equals_denominator"], dim
    assert audit["provider_coverage"]["records"] == n
    assert audit["publication_bias_signal"]["records"] == n


@pytest.mark.parametrize("dimension", list(ra.STANDARD_DIMENSION_KEYS))
def test_chain_every_audit_dimension_accounts_for_every_engine_paper(monkeypatch, dimension):
    res = run_engine(monkeypatch, synth_records(25))
    row = ra.audit_representation(res["papers"], [dimension])["dimensions"][dimension]
    assert row["observed"] + row["missing"] + row["invalid"] == len(res["papers"])
    assert sum(g["count"] for g in row["groups"]) == row["observed"]


@pytest.mark.parametrize("n", [3, 17, 60])
def test_chain_engine_output_has_no_residual_duplicates_for_sr_or_audit(monkeypatch, n):
    rows = synth_records(n)
    rows += [dict(rows[i], source="Crossref") for i in range(0, n, 4)]  # provider-level duplicates
    res = run_engine(monkeypatch, rows)
    assert len(res["papers"]) == n
    d = sr.deduplicate_records(json.loads(json.dumps(res["papers"])))
    assert d["unique_records"] == n and d["duplicates_removed"] == 0
    assert ra.find_duplicates(res["papers"])["redundant_records"] == 0
    assert ra.audit_representation(res["papers"], ["year"], deduplicate=True)["record_count"] == n


@pytest.mark.parametrize("n,exclude_every", [(3, 2), (10, 3), (24, 3), (40, 5)])
def test_chain_prisma_over_engine_records_reconciles_and_counts_same_records(monkeypatch, n, exclude_every):
    res = run_engine(monkeypatch, synth_records(n))
    p, d, ta, ft, flow = sr_pipeline(res["papers"], exclude_every=exclude_every)
    c = flow["counts"]
    assert flow["reconciled"] and flow["errors"] == []
    assert c["identified"] == len(res["papers"]) == ra.audit_representation(res["papers"], ["year"])["record_count"]
    assert sum(c["identified_by_source"].values()) == c["identified"]
    assert c["records_screened"] == c["identified"] - c["duplicates_removed"]
    assert c["records_screened"] == c["records_excluded"] + c["reports_sought"]
    assert c["reports_sought"] == c["reports_not_retrieved"] + c["reports_assessed"]
    assert c["reports_assessed"] == c["reports_excluded"] + c["reports_of_included_studies"]
    assert len(flow["ledger"]) == c["identified"]
    if flow["complete"]:
        ex = sr.export_systematic_review(protocol_record=p, dedup=d, title_abstract=ta, full_text=ft, extraction=None)
        assert ex["status"] == "complete"
        ledger = list(csv.DictReader(io.StringIO(ex["csv"]["prisma_ledger.csv"])))
        assert len(ledger) == c["identified"]


def test_chain_prisma_source_counts_follow_engine_primary_source(monkeypatch):
    res = run_engine(monkeypatch, synth_records(9))
    *_, flow = sr_pipeline(res["papers"])
    by_source = flow["counts"]["identified_by_source"]
    expected = {}
    for paper in res["papers"]:
        expected[paper["source"]] = expected.get(paper["source"], 0) + 1
    assert by_source == dict(sorted(expected.items()))


@pytest.mark.parametrize("limit", [0, 1, 3, 8])
def test_chain_causal_edge_accounting_equals_processed_extractions(monkeypatch, limit):
    res = run_engine(monkeypatch, synth_records(8), client=FakeCausalClient(), limit=limit)
    processed = res["capability_status"]["causal_extraction_processed"]
    assert processed == limit
    if limit == 0:
        assert res["causal_graph"] is None and res["causal_structure"] is None
        assert res["capability_status"]["causal_extraction_source_basis"] == "NOT_REQUESTED"
        return
    papers_with_graph = [p for p in res["papers"] if isinstance(p.get("causal_graph"), dict)]
    assert len(papers_with_graph) == processed
    st = res["causal_structure"]
    assert st["edge_accounting"]["graph_edge_count"] == sum(len(p["causal_graph"]["edges"]) for p in papers_with_graph)
    assert st["edge_accounting"]["temporally_assessed_edge_count"] == st["edge_accounting"]["graph_edge_count"]
    assert all(p["causal_extraction_context"] == "ABSTRACT_ONLY" for p in papers_with_graph)


def test_chain_cross_paper_feedback_loop_is_reported_not_resolved(monkeypatch):
    res = run_engine(monkeypatch, synth_records(8, cycle=True), client=FakeCausalClient(), limit=8)
    st = res["causal_structure"]
    assert st["feedback"]["acyclic"] is False
    kinds = {s["kind"] for s in st["feedback"]["feedback_structures"]}
    assert kinds == {"two_cycle_reciprocal_claims"}
    assert all(s["status"] == "reported_feedback_structure_not_resolved" for s in st["feedback"]["feedback_structures"])
    assert all(len(s["paper_ids"]) >= 2 for s in st["feedback"]["feedback_structures"])  # cross-paper
    with pytest.raises(cs.CyclicCausalGraphError):
        cs.causal_topological_order(res["causal_graph"], on_cycle="refuse")
    condensed = cs.condense_causal_graph(res["causal_graph"])
    assert condensed["accounted_edge_count"] == len(res["causal_graph"]["edges"])


@pytest.mark.parametrize("design,supported", [("prospective cohort", True),
                                               ("randomized controlled trial", True),
                                               ("cross-sectional", False)])
def test_chain_anchor_design_reaches_temporal_assessment(monkeypatch, design, supported):
    rows = synth_records(3)
    for r in rows:
        r["abstract"] = r["abstract"].replace("prospective cohort", design)
    res = run_engine(monkeypatch, rows, client=FakeCausalClient(design=design), limit=3)
    for row in res["causal_structure"]["temporal_assessments"]:
        assert row["directional_support"] is supported, row


def test_chain_competitive_intake_of_engine_output_is_blinded_and_gate_refuses(monkeypatch):
    world = cb_world(monkeypatch, n_q=4)
    packets, registry = cb.build_reviewer_packets(world["intake"], world["manifest"], world["key"],
                                                  ["rev-a", "rev-b"], seed=3)
    for packet in packets.values():
        assert cb.audit_packet_blinding(packet, world["key"])["blinded"]
        text = json.dumps(packet)
        assert "Workspace Engine" not in text and "SimRival" not in text
        assert "this_workspace" not in text and "synthetic-0" not in text
    gold = cb.resolve_gold_labels(world["intake"], cb_labels(world, packets), packet_registry=registry)
    report = cb.score_programme(world["manifest"], world["intake"], world["key"], gold, seed=5, reps=100,
                                thresholds={"min_questions": 10})
    assert report["ranking"] is None
    assert report["ranking_statement"].startswith(cb.INSUFFICIENT_EVIDENCE)
    assert "no_synthetic_systems" in report["ranking_gate"]["failed_checks"]
    assert "enough_questions" in report["ranking_gate"]["failed_checks"]
    assert report["evidence_class"] == "mixed_contains_synthetic"
    assert "[SYNTHETIC]" in cb.render_markdown(report)


@pytest.mark.parametrize("alias_in_answer", ["Workspace Engine", "workspace-engine.example",
                                             "W o r k s p a c e  E n g i n e", "WORKSPACE\u200bENGINE"])
def test_chain_engine_answer_mentioning_own_identity_is_redacted_before_review(monkeypatch, alias_in_answer):
    world = cb_world(monkeypatch, n_q=2, answer_override=lambda t: f"{t} Produced by {alias_in_answer}.")
    for out in world["intake"]["outputs"]:
        assert "orkspace" not in out["answer_text"].replace("[REDACTED-SYSTEM]", "")
    packets, _ = cb.build_reviewer_packets(world["intake"], world["manifest"], world["key"], ["r1", "r2"], seed=1)
    assert all(cb.audit_packet_blinding(p, world["key"])["blinded"] for p in packets.values())


# =============================================================================
# B. Consistency invariants and determinism
# =============================================================================

@pytest.mark.parametrize("seed", range(5))
def test_invariant_same_record_counted_identically_across_modules(monkeypatch, seed):
    rows = synth_records(15 + seed, seed=seed)
    res = run_engine(monkeypatch, rows)
    n = len(res["papers"])
    audit = ra.build_representation_audit(res["papers"])
    d = sr.deduplicate_records(json.loads(json.dumps(res["papers"])))
    *_, flow = sr_pipeline(res["papers"])
    counts = {
        "engine_final_records": res["retrieval_counts"]["final_records"],
        "engine_unique_after_merge": res["retrieval_counts"]["unique_records_after_merge"],
        "audit_records": audit["record_count"],
        "audit_provider_records": audit["provider_coverage"]["records"],
        "sr_identified": d["identified"], "sr_unique": d["unique_records"],
        "prisma_identified": flow["counts"]["identified"], "dedup_log_rows": len(d["dedup_log"]),
    }
    assert set(counts.values()) == {n}, counts


@pytest.mark.parametrize("seed", range(4))
def test_determinism_repeated_product_runs_are_identical(monkeypatch, seed):
    rows = synth_records(20, seed=seed, cycle=True)

    def once():
        md.reset_warning_registry()
        res = run_engine(monkeypatch, rows, embed="fail_load", client=FakeCausalClient(), limit=6)
        audit = ra.build_representation_audit(res["papers"])
        *_, flow = sr_pipeline(res["papers"])
        return _blob(res, audit, flow)
    assert once() == once()


@pytest.mark.parametrize("seed", range(4))
def test_determinism_input_order_does_not_change_audit_dedup_or_causal_structure(monkeypatch, seed):
    rows = synth_records(18, seed=seed, cycle=True)
    shuffled = list(rows)
    random.Random(seed + 100).shuffle(shuffled)
    a = run_engine(monkeypatch, rows, client=FakeCausalClient(), limit=18)
    b = run_engine(monkeypatch, shuffled, client=FakeCausalClient(), limit=18)
    key = lambda p: p["doi"]
    pa, pb = sorted(a["papers"], key=key), sorted(b["papers"], key=key)
    assert json.dumps(ra.build_representation_audit(pa), sort_keys=True) == \
        json.dumps(ra.build_representation_audit(pb), sort_keys=True)
    ida = sorted(r["record_id"] for r in sr.deduplicate_records(json.loads(json.dumps(pa)))["records"])
    idb = sorted(r["record_id"] for r in sr.deduplicate_records(json.loads(json.dumps(pb)))["records"])
    assert ida == idb
    assert json.dumps(a["causal_structure"], sort_keys=True) == json.dumps(b["causal_structure"], sort_keys=True)


@pytest.mark.parametrize("seed", range(3))
def test_determinism_representation_audit_invariant_to_paper_order(seed):
    papers = synth_records(60, seed=seed)
    shuffled = list(papers)
    random.Random(seed).shuffle(shuffled)
    assert json.dumps(ra.build_representation_audit(papers), sort_keys=True) == \
        json.dumps(ra.build_representation_audit(shuffled), sort_keys=True)


@pytest.mark.parametrize("seed", range(3))
def test_determinism_sr_export_invariant_to_record_order(seed):
    papers = synth_records(14, seed=seed)
    shuffled = list(papers)
    random.Random(seed).shuffle(shuffled)
    def export(rows):
        p, d, ta, ft, flow = sr_pipeline(rows)
        return sr.export_systematic_review(protocol_record=p, dedup=d, title_abstract=ta, full_text=ft,
                                           extraction=None)["file_sha256"]
    a, b = export(papers), export(shuffled)
    for name in ("screening_decisions.csv", "prisma_counts.csv", "uncertain_duplicates.csv"):
        assert a[name] == b[name], name


def test_determinism_competitive_scoring_reproducible_for_seed(monkeypatch):
    world = cb_world(monkeypatch, n_q=3)
    packets, registry = cb.build_reviewer_packets(world["intake"], world["manifest"], world["key"], ["r1", "r2"], seed=9)
    gold = cb.resolve_gold_labels(world["intake"], cb_labels(world, packets), packet_registry=registry)
    r1 = cb.score_programme(world["manifest"], world["intake"], world["key"], gold, seed=4, reps=100,
                            thresholds={"min_questions": 10})
    r2 = cb.score_programme(world["manifest"], world["intake"], world["key"], gold, seed=4, reps=100,
                            thresholds={"min_questions": 10})
    assert json.dumps(r1, sort_keys=True) == json.dumps(r2, sort_keys=True)


def test_invariant_engine_and_audit_agree_on_provider_membership(monkeypatch):
    rows = synth_records(12)
    rows += [dict(rows[i], source="Semantic Scholar") for i in range(0, 12, 3)]
    res = run_engine(monkeypatch, rows)
    cov = {p["provider"]: p["records"] for p in ra.provider_coverage(res["papers"])["providers"]}
    expected = {}
    for paper in res["papers"]:
        for src in set(paper["sources"]):
            expected[src] = expected.get(src, 0) + 1
    assert cov == expected


def test_invariant_null_findings_survive_engine_to_audit(monkeypatch):
    res = run_engine(monkeypatch, synth_records(40))
    sig = ra.finding_direction_signal(res["papers"])
    assert sig["counts"]["null"] == sum(1 for p in res["papers"] if p["finding_direction"] == "null") == 10
    assert "no_null_or_negative_findings_reported" not in sig["signals"]


# =============================================================================
# C. Failure propagation
# =============================================================================

@pytest.mark.parametrize("embed,cross,exp_sem,exp_rer,degraded", MODEL_MODES[1:])
def test_failure_model_degradation_survives_save_and_reload(monkeypatch, tmp_path, embed, cross,
                                                           exp_sem, exp_rer, degraded):
    run_engine(monkeypatch, synth_records(6), embed=embed, cross=cross, output_dir=str(tmp_path))
    saved = json.loads((tmp_path / "run.json").read_text(encoding="utf-8"))
    assert saved["model_diagnostics"]["degraded"] is True
    assert saved["capability_status"]["semantic_ranking_status"] == exp_sem
    assert saved["capability_status"]["reranker_status"] == exp_rer
    assert saved["model_diagnostics"]["warnings"]


@pytest.mark.parametrize("use_embeddings,use_reranker", [(False, False), (False, True), (True, False)])
def test_failure_disabled_is_distinguishable_from_failed(monkeypatch, use_embeddings, use_reranker):
    res = run_engine(monkeypatch, synth_records(5), embed="fail_load", cross="fail_load",
                     use_embeddings=use_embeddings, use_reranker=use_reranker)
    diag = res["model_diagnostics"]
    assert diag["semantic"]["status"] == (md.FAILED if use_embeddings else md.DISABLED)
    assert diag["reranker"]["status"] == (md.FAILED if use_reranker else md.DISABLED)
    assert diag["degraded"] is (use_embeddings or use_reranker)


def test_failure_causal_extraction_outage_is_visible_downstream(monkeypatch):
    rows = synth_records(6)
    res = run_engine(monkeypatch, rows, client=FakeCausalClient(fail_records=(0, 1, 2, 3, 4, 5)), limit=6)
    assert res["capability_status"]["causal_extraction_requested"] is True
    assert res["capability_status"]["causal_extraction_processed"] == 0
    assert len([e for e in res["errors"] if e.startswith("Causal extraction failed")]) == 6
    assert all("ConnectionError" in e for e in res["errors"])
    assert res["causal_structure"] is None  # no fabricated empty-but-clean report


def test_failure_partial_causal_outage_counts_reconcile(monkeypatch):
    res = run_engine(monkeypatch, synth_records(6), client=FakeCausalClient(fail_records=(1, 4)), limit=6)
    failed = [e for e in res["errors"] if e.startswith("Causal extraction failed")]
    assert len(failed) == 2
    assert res["capability_status"]["causal_extraction_processed"] == 4
    assert res["causal_structure"]["edge_accounting"]["graph_edge_count"] == 4


def test_failure_gatekeeper_failure_keeps_claims_out_of_graph(monkeypatch):
    res = run_engine(monkeypatch, synth_records(4), client=FakeCausalClient(bad_gatekeeper=True), limit=4)
    assert res["capability_status"]["causal_gatekeeper_failed_or_pending"] == 4
    assert res["capability_status"]["causal_gatekeeper_processed"] == 0
    st = res["causal_structure"]
    assert st["edge_accounting"]["graph_edge_count"] == 0
    rejected = res["causal_graph"]["rejected_claims"]
    assert len(rejected) == 4 and all(r["reason"] == "not_eligible_gatekeeper_review" for r in rejected)


def test_failure_pending_screening_blocks_prisma_and_export_completion(monkeypatch):
    res = run_engine(monkeypatch, synth_records(6))
    p = protocol()
    d = sr.deduplicate_records(json.loads(json.dumps(res["papers"])))
    ids = sorted(r["record_id"] for r in d["records"])
    decisions = []
    for rid in ids[1:]:
        decisions += _pair(rid, "include", p)
    decisions.append({"record_id": ids[0], "reviewer_id": "H1", "decision": "include",
                      "protocol_sha256": p["active_sha256"]})  # second reviewer missing
    ta = sr.screen_stage(p, "title_abstract", ids, decisions, REVIEWERS)
    flow = sr.build_prisma_2020_flow(d, ta, None)
    assert not flow["complete"] and flow["reconciled"]
    assert "pending_title_abstract:1" in flow["blockers"]
    ex = sr.export_systematic_review(protocol_record=p, dedup=d, title_abstract=ta, full_text=None, extraction=None)
    assert ex["status"] == "in_progress"


def test_failure_ai_only_screening_never_counts_as_resolved(monkeypatch):
    res = run_engine(monkeypatch, synth_records(3))
    p = protocol()
    reviewers = dict(REVIEWERS, AI2={"type": "ai", "model": "synthetic-model-2"})
    d = sr.deduplicate_records(json.loads(json.dumps(res["papers"])))
    ids = sorted(r["record_id"] for r in d["records"])
    decisions = []
    for rid in ids:
        decisions += _pair(rid, "include", p, None, "AI1", "AI2")
    ta = sr.screen_stage(p, "title_abstract", ids, decisions, reviewers)
    assert ta["counts"]["include"] == 0 and ta["counts"]["pending"] == 3
    assert {r["status"] for r in ta["records"]} == {"requires_human_primary_reviewer"}


def test_failure_protocol_amendment_after_screening_blocks_export(monkeypatch):
    res = run_engine(monkeypatch, synth_records(5))
    p, d, ta, ft, flow = sr_pipeline(res["papers"])
    amended = sr.amend_protocol(p, {"search_date": "2026-12-02"}, rationale="synthetic rerun",
                                amended_at="2026-12-03T00:00:00+00:00", amended_by="H1")
    with pytest.raises(sr.SystematicReviewError):
        sr.export_systematic_review(protocol_record=amended, dedup=d, title_abstract=ta, full_text=ft, extraction=None)


def test_failure_missing_competitor_output_fails_gate(monkeypatch):
    qs = cb_questions(3)
    manifest = cb.freeze_question_set(qs, frozen_at_utc=FROZEN)
    subs = [submission(WORKSPACE, q, "Synthetic answer.", []) for q in qs]
    subs += [submission(SYNTH_SYS, q, "Synthetic rival.", []) for q in qs[:2]]
    intake, key = cb.register_outputs(manifest, [WORKSPACE, SYNTH_SYS], subs, salt=SALT, registered_at_utc=REGISTERED)
    packets, registry = cb.build_reviewer_packets(intake, manifest, key, ["r1", "r2"], seed=1)
    gold = cb.resolve_gold_labels(intake, cb_labels(None, packets), packet_registry=registry)
    report = cb.score_programme(manifest, intake, key, gold, seed=1, reps=100, thresholds={"min_questions": 10})
    assert "every_system_answered_or_abstained_on_every_question" in report["ranking_gate"]["failed_checks"]
    missing = [s["counts"]["missing_outputs"] for s in report["systems"].values()]
    assert sorted(missing) == [0, 1]


def test_failure_one_bad_submission_refuses_whole_intake(monkeypatch):
    qs = cb_questions(2)
    manifest = cb.freeze_question_set(qs, frozen_at_utc=FROZEN)
    subs = [submission(WORKSPACE, q, "Synthetic answer.", []) for q in qs]
    subs[1]["question_text_as_asked"] = "SYNTHETIC: a reworded question"
    with pytest.raises(ValueError, match="fail closed"):
        cb.register_outputs(manifest, [WORKSPACE], subs, salt=SALT, registered_at_utc=REGISTERED)


@pytest.mark.parametrize("tamper", ["drop_edge", "bad_schema", "dangling_node"])
def test_failure_corrupt_causal_graph_fails_closed(tamper):
    claims = [{"proposition_id": f"c{i}", "cause": f"node {i}", "effect": f"node {i + 1}",
               "relationship_type": "direct_causal", "evidence_id": f"ev{i}",
               "exact_quote": f"[{SYNTH}] node {i} -> node {i + 1}", "source_sha256": "d" * 64,
               "gatekeeper_status": "model_adjudicated_not_expert_validated",
               "gatekeeper_assessment": {"hedging_detected": False, "negation_detected": False,
                                         "reverse_direction_detected": False},
               "study_design": "prospective cohort"} for i in range(3)]
    g = build_causal_graph(claims, paper_id="synthetic")
    if tamper == "drop_edge":
        g["edges"][0]["target"] = "entity_missing"
    elif tamper == "bad_schema":
        g["schema_version"] = "something-else"
    else:
        g["nodes"] = g["nodes"][:1]
    with pytest.raises(ValueError):
        cs.analyze_causal_structure(g)


# =============================================================================
# D. Secrets and paths never leak into exported artifacts
# =============================================================================

COVERED_SECRETS = {
    "hf_token": "loading failed hf_AbCdEfGhIjKlSECRETVAL123",
    "posix_path": "cannot open /home/alice/.cache/huggingface/SECRETDIR/model.bin",
    "windows_path": "cannot open C:\\Users\\alice\\SECRETDIR\\model.bin",
    "url_credentials": "GET https://alice:pa55w0rd@hub.example.org/m failed",
    "api_key_kv": "request rejected api_key=SECRETVAL123",
    "bearer": "Authorization: Bearer SECRETVAL123.payload",
    "token_kv": "token=SECRETVAL123 invalid",
    "aws_key": "AKIASECRETVAL1234567 denied",
}


@pytest.mark.parametrize("name", sorted(COVERED_SECRETS))
def test_secrets_model_failure_secret_never_reaches_saved_run_or_csv(monkeypatch, tmp_path, name):
    exc = OSError(COVERED_SECRETS[name])
    monkeypatch.setenv("EMBEDDING_MODEL", "/home/alice/SECRETDIR/local-model")
    run_engine(monkeypatch, synth_records(4), embed="fail_load", embed_exc=exc, cross="fail_load",
               cross_exc=exc, output_dir=str(tmp_path))
    blob = "".join(p.read_text(encoding="utf-8-sig") for p in tmp_path.iterdir())
    for marker in SECRET_MARKERS + ["/home/alice", "alice:"]:
        assert marker not in blob, (name, marker)
    saved = json.loads((tmp_path / "run.json").read_text(encoding="utf-8"))
    assert saved["model_diagnostics"]["semantic"]["models"] == ["<local-path>/local-model"]


def test_secrets_sr_export_strips_common_credential_keys(monkeypatch):
    rows = synth_records(4)
    rows[0]["api_key"] = "SECRETVAL-api"
    rows[1]["access_token"] = "SECRETVAL-token"
    rows[2]["password"] = "SECRETVAL-pw"
    p, d, ta, ft, flow = sr_pipeline(rows)
    ex = sr.export_systematic_review(protocol_record=p, dedup=d, title_abstract=ta, full_text=ft, extraction=None)
    assert "SECRETVAL" not in _blob(ex["json_text"], ex["csv"], ex["manifest"])


def test_secrets_competitive_salt_and_identity_absent_from_blinded_artifacts(monkeypatch):
    world = cb_world(monkeypatch, n_q=2)
    packets, registry = cb.build_reviewer_packets(world["intake"], world["manifest"], world["key"], ["r1", "r2"], seed=2)
    gold = cb.resolve_gold_labels(world["intake"], cb_labels(world, packets), packet_registry=registry)
    report = cb.score_programme(world["manifest"], world["intake"], world["key"], gold, seed=1, reps=100,
                                thresholds={"min_questions": 10})
    blinded = _blob(world["intake"], packets, registry)
    assert SALT not in blinded and SALT not in _blob(world["key"], report, cb.render_markdown(report))
    for marker in ("Workspace Engine", "SimRival", "this_workspace", "synthetic harness", "synthetic-0"):
        assert marker not in blinded, marker
    # The report is for after unblinding; collection records still stay in the sealed key only.
    assert "synthetic harness" not in _blob(report)


@pytest.mark.parametrize("formula", ["=HYPERLINK(\"http://x\")", "+cmd", "-2+3", "@SUM(1)"])
def test_secrets_sr_csv_neutralises_formula_injection_from_search_metadata(monkeypatch, formula):
    rows = synth_records(3)
    rows[0]["source"] = formula
    p, d, ta, ft, flow = sr_pipeline(rows)
    ex = sr.export_systematic_review(protocol_record=p, dedup=d, title_abstract=ta, full_text=ft, extraction=None)
    for name in ("dedup_log.csv", "prisma_ledger.csv"):
        for row in csv.reader(io.StringIO(ex["csv"][name])):
            assert not any(cell[:1] in "=+-@" and cell for cell in row), (name, row)


# =============================================================================
# E. Scale smoke tests (synthetic)
# =============================================================================

def test_scale_audit_and_dedup_and_prisma_2000_records():
    papers = synth_records(2000)
    t0 = time.perf_counter()
    audit = ra.build_representation_audit(papers)
    t1 = time.perf_counter()
    p, d, ta, ft, flow = sr_pipeline(papers)
    t2 = time.perf_counter()
    assert audit["record_count"] == 2000 and flow["counts"]["identified"] == 2000 and flow["reconciled"]
    assert t1 - t0 < 60 and t2 - t1 < 90, (t1 - t0, t2 - t1)


def test_scale_causal_structure_2000_edges():
    rng = random.Random(1)
    claims = []
    for i in range(2000):
        a, b = rng.randrange(400), rng.randrange(400)
        claims.append({"proposition_id": f"c{i}", "cause": f"node {a}", "effect": f"node {b}",
                       "relationship_type": rng.choice(["direct_causal", "empirical_effect", "association_correlation"]),
                       "evidence_id": f"ev{i}", "exact_quote": f"[{SYNTH}] {a}->{b} #{i}", "source_sha256": "e" * 64,
                       "gatekeeper_status": "model_adjudicated_not_expert_validated",
                       "gatekeeper_assessment": {"hedging_detected": False, "negation_detected": False,
                                                 "reverse_direction_detected": False},
                       "study_design": rng.choice(DESIGNS)})
    g = merge_causal_graphs([build_causal_graph(claims[k:k + 500], paper_id=f"synthetic-{k}") for k in range(0, 2000, 500)])
    t0 = time.perf_counter()
    report = cs.analyze_causal_structure(g, max_cycles=200, max_cycle_length=6)
    assert time.perf_counter() - t0 < 60
    acc = report["edge_accounting"]
    assert acc["edges_dropped"] == 0 and acc["condensation_accounted_edge_count"] == acc["graph_edge_count"] == 2000


def test_scale_engine_2000_records_with_failed_model_then_audit(monkeypatch):
    # top_k is kept small: engine diversify_rank cost grows with n * top_k (see review doc, observation O-1).
    t0 = time.perf_counter()
    res = run_engine(monkeypatch, synth_records(2000), embed="fail_load", top_k=10)
    audit = ra.build_representation_audit(res["papers"])
    assert time.perf_counter() - t0 < 150
    assert len(res["papers"]) == 2000 == audit["record_count"] and res["model_diagnostics"]["degraded"]


def test_scale_competitive_programme_40_questions_3_systems():
    qs = cb_questions(40)
    manifest = cb.freeze_question_set(qs, frozen_at_utc=FROZEN)
    systems = [WORKSPACE, SYNTH_SYS, {"system_label": "SimThird", "system_kind": "synthetic",
                                      "synthetic_disclosure": True}]
    subs = [submission(s, q, f"Synthetic answer {s['system_label'][:3]} {q['question_id']}.",
                       [{"doi": "10.5555/x", "title": "Synthetic", "statement": "s", "year": 2020}])
            for s in systems for q in qs]
    t0 = time.perf_counter()
    intake, key = cb.register_outputs(manifest, systems, subs, salt=SALT, registered_at_utc=REGISTERED)
    packets, registry = cb.build_reviewer_packets(intake, manifest, key, ["r1", "r2"], seed=1)
    gold = cb.resolve_gold_labels(intake, cb_labels(None, packets), packet_registry=registry)
    report = cb.score_programme(manifest, intake, key, gold, seed=1, reps=200)
    assert time.perf_counter() - t0 < 60
    assert report["ranking"] is None and "no_synthetic_systems" in report["ranking_gate"]["failed_checks"]


# =============================================================================
# F. Adversarial review: claims that held
# =============================================================================

def _graph(*edges, paper="synthetic-paper"):
    claims = []
    for i, (a, b, rel, design) in enumerate(edges):
        claims.append({"proposition_id": f"e{i}", "cause": a, "effect": b, "relationship_type": rel,
                       "evidence_id": f"ev-e{i}", "exact_quote": f"[{SYNTH}] {a} -> {b}",
                       "source_sha256": "c" * 64, "gatekeeper_status": "model_adjudicated_not_expert_validated",
                       "gatekeeper_assessment": {"hedging_detected": False, "negation_detected": False,
                                                 "reverse_direction_detected": False},
                       "study_design": design})
    return build_causal_graph(claims, paper_id=paper)


CHAIN = lambda: _graph(("exposure x", "mediator m", "direct_causal", "prospective cohort"),
                       ("mediator m", "outcome y", "direct_causal", "prospective cohort"),
                       ("exposure x", "outcome y", "direct_causal", "prospective cohort"))


def _med(quote, m="mediator m", **kw):
    rec = {"claim_kind": "mediation", "claim_id": "med-1", "exposure": "exposure x", "mediator": m,
           "outcome": "outcome y", "evidence_id": "ev-med", "exact_quote": quote, "source_sha256": "c" * 64,
           "gatekeeper_status": "model_adjudicated_not_expert_validated",
           "gatekeeper_assessment": {"hedging_detected": False, "negation_detected": False,
                                     "reverse_direction_detected": False}}
    rec.update(kw)
    return rec


def _mod(quote, **kw):
    rec = _med(quote, claim_kind="moderation", claim_id="mod-1", **kw)
    rec.pop("mediator")
    rec["moderator"] = "sex"
    return rec


@pytest.mark.parametrize("quote", [
    "Mediator m did not mediate the effect of exposure x on outcome y.",
    "There was no evidence of mediation by mediator m.",
    "The effect of exposure x on outcome y was not mediated by mediator m.",
    "The effect may be mediated by mediator m.",
])
def test_held_mediation_negated_or_hedged_rejected(quote):
    assert cs.validate_mediation_claim(_med(quote), CHAIN())["status"] == "rejected"


def test_held_two_edges_alone_never_yield_mediation():
    report = cs.analyze_causal_structure(CHAIN())
    assert report["mediation_claims"] == [] and report["moderation_claims"] == []


@pytest.mark.parametrize("design", ["cross-sectional", "cross\u2013sectional survey", "unknown", "", "ecological study"])
def test_held_cross_sectional_or_unknown_design_cannot_support_direction(design):
    g = _graph(("a", "b", "direct_causal", design))
    assert cs.assess_directional_claim(g, "a", "b")["status"] == "direction_claimed_without_temporal_support"


@pytest.mark.parametrize("ref_shares", [None, {"United States": 0.5, "United Kingdom": 0.5}])
def test_held_audit_never_reweights(ref_shares):
    papers = synth_records(30)
    audit = ra.audit_representation(papers, ["geography"],
                                    reference_shares={"geography": ref_shares} if ref_shares else None)
    assert audit["reweighting"]["status"] == "not_performed"
    assert ra.request_reweighting(papers, "geography")["status"] == "refused"


def test_held_null_finding_token_is_not_missing():
    rows = [{"finding_direction": "null"}] * 5 + [{"finding_direction": "Null"}] * 5
    assert ra.finding_direction_signal(rows)["counts"]["null"] == 10


def test_held_ranking_gate_cannot_be_unlocked_by_editing_sealed_key(monkeypatch):
    world = cb_world(monkeypatch, n_q=2)
    key = copy.deepcopy(world["key"])
    for info in key["systems"].values():
        info["system_kind"] = "competitor"
    with pytest.raises(ValueError):
        cb.build_reviewer_packets(world["intake"], world["manifest"], key, ["r1", "r2"], seed=1)


@pytest.mark.parametrize("threshold", [{"min_questions": 5}, {"min_kappa": 0.1}, {"min_gold_coverage": 0.5},
                                       {"min_reviewers_per_unit": 1}])
def test_held_thresholds_cannot_be_lowered_below_floor(threshold):
    with pytest.raises(ValueError):
        cb.validate_thresholds(threshold)


def test_held_duplicate_title_different_doi_not_auto_merged():
    a = dict(synth_records(1)[0])
    b = dict(a, doi="10.5555/synthetic.preprint")
    d = sr.deduplicate_records([a, b])
    assert d["unique_records"] == 2 and d["uncertain_duplicates"]


def test_held_model_failure_never_added_to_provider_errors(monkeypatch):
    res = run_engine(monkeypatch, synth_records(4), embed="fail_load", cross="fail_infer")
    assert res["errors"] == [] and res["model_diagnostics"]["degraded"]


# =============================================================================
# G. Adversarial review: defects (pinned, strict xfail)
# =============================================================================

@pytest.mark.xfail(strict=True, reason="DEFECT-1: engine.identity strips DOI punctuation, so distinct DOIs "
                                       "collide and one paper is silently merged away (engine.py:13-15; text.py:32-36)")
@pytest.mark.parametrize("doi_a,doi_b", [("10.1002/14651858.CD001.pub2", "10.1002/14651858.CD001pub2"),
                                         ("10.1234/5678", "10.12345/678"),
                                         ("10.5555/a.bc", "10.5555/ab.c")])
def test_defect1_engine_merges_distinct_dois(monkeypatch, doi_a, doi_b):
    rows = synth_records(2)
    rows[0]["doi"], rows[1]["doi"] = doi_a, doi_b
    res = run_engine(monkeypatch, rows)
    assert len(res["papers"]) == 2 == sr.deduplicate_records(rows)["unique_records"]


@pytest.mark.xfail(strict=True, reason="DEFECT-2: sanitize_text misses snake/upper-case-prefixed credential "
                                       "keys and Basic auth (model_diagnostics.py:50)")
@pytest.mark.parametrize("raw", [
    "GET https://hub.example.org/m?access_token=SECRETVAL123 failed",
    "HUGGING_FACE_HUB_TOKEN=SECRETVAL123 rejected",
    "OPENAI_API_KEY=SECRETVAL123",
    "client_secret=SECRETVAL123",
    "Authorization: Basic SECRETVAL123",
])
def test_defect2_secret_in_model_error_reaches_saved_run(monkeypatch, tmp_path, raw):
    run_engine(monkeypatch, synth_records(3), embed="fail_load", embed_exc=OSError(raw), output_dir=str(tmp_path))
    assert "SECRETVAL" not in (tmp_path / "run.json").read_text(encoding="utf-8")


@pytest.mark.xfail(strict=True, reason="DEFECT-3: null/negated mediation with an adverb or significance wording "
                                       "is accepted as supported (causal_structure.py:547-551)")
@pytest.mark.parametrize("quote", [
    "Mediator m did not significantly mediate the effect of exposure x on outcome y.",
    "The indirect effect of exposure x on outcome y via mediator m was non-significant.",
    "Mediation of the exposure x effect on outcome y by mediator m was ruled out.",
    "Mediator m mediated the effect of exposure x on outcome y, but this was not statistically significant.",
])
def test_defect3_null_mediation_is_supported(quote):
    assert cs.validate_mediation_claim(_med(quote), CHAIN())["status"] == "rejected"


@pytest.mark.xfail(strict=True, reason="DEFECT-4: a non-significant interaction is accepted as supported "
                                       "moderation (causal_structure.py:561-566)")
@pytest.mark.parametrize("quote", [
    "The effect of exposure x on outcome y was modified by sex (p for interaction = 0.40, not significant).",
    "Sex moderated the effect of exposure x on outcome y, but the interaction was non-significant (p = 0.4).",
])
def test_defect4_null_moderation_is_supported(quote):
    assert cs.validate_moderation_claim(_mod(quote), CHAIN())["status"] == "rejected"


@pytest.mark.xfail(strict=True, reason="DEFECT-5: mediation language about another variable passes once the "
                                       "mediator is merely named elsewhere in the quote (causal_structure.py:747-751)")
@pytest.mark.parametrize("quote", [
    "Exposure x increased mediator m. The effect of exposure x on outcome y was mediated by sleep quality.",
    "Mediator m was measured. The effect of exposure x on outcome y was mediated by income, not by mediator m.",
])
def test_defect5_mediation_statement_not_tied_to_mediator(quote):
    assert cs.validate_mediation_claim(_med(quote), CHAIN())["status"] == "rejected"


@pytest.mark.xfail(strict=True, reason="DEFECT-6: structural-claim quotes are never checked against the "
                                       "source_texts supplied to analyze_causal_structure (causal_structure.py:678-681,735-736)")
def test_defect6_fabricated_mediation_quote_passes_with_sources_supplied():
    rec = _med("The effect of exposure x on outcome y was mediated by mediator m.", evidence_id="ev-src")
    report = cs.analyze_causal_structure(CHAIN(), structural_claims=[rec],
                                         source_texts={"ev-src": "This synthetic source never discusses mediation."})
    assert report["mediation_claims"][0]["status"] != "mediation_supported_at_claim_level"


@pytest.mark.xfail(strict=True, reason="DEFECT-7: design labels with negated or design-free 'non-randomised' / "
                                       "'no follow-up' wording are classed longitudinal (causal_structure.py:65-68)")
@pytest.mark.parametrize("design", ["single survey, no follow-up", "non-randomised survey",
                                    "observational (not randomized)"])
def test_defect7_design_without_temporal_information_supports_direction(design):
    assert cs.classify_temporal_design(design)["supports_temporal_order"] is False


@pytest.mark.xfail(strict=True, reason="DEFECT-8: country code 'NA' (Namibia) is a generic missing token, so "
                                       "Namibian studies vanish into 'not reported' (representation_audit.py:35-39,254)")
def test_defect8_namibia_country_code_is_counted_as_missing(monkeypatch):
    rows = synth_records(9)
    for r in rows[:3]:
        r["country"] = "NA"
    res = run_engine(monkeypatch, rows)
    geo = ra.audit_representation(res["papers"], ["geography"])["dimensions"]["geography"]
    assert geo["missing"] == 0


@pytest.mark.xfail(strict=True, reason="DEFECT-9: unaliased null/negative wording ('null result', 'no association') "
                                       "is a separate category, so 'no_null_or_negative_findings_reported' fires "
                                       "(representation_audit.py:126-131,655-664)")
@pytest.mark.parametrize("wording", ["null result", "no association", "negative result"])
def test_defect9_null_wording_lost_from_publication_bias_signal(wording):
    rows = [{"finding_direction": wording}] * 10 + [{"finding_direction": "positive"}] * 30
    assert "no_null_or_negative_findings_reported" not in ra.finding_direction_signal(rows)["signals"]


@pytest.mark.xfail(strict=True, reason="DEFECT-10: representation-audit duplicate identity disagrees with "
                                       "systematic_review.deduplicate_records (representation_audit.py:339-354)")
@pytest.mark.parametrize("pair", ["trailing_dot_doi", "encoded_slash_doi", "doi_and_doi_less_twin",
                                  "same_title_different_year"])
def test_defect10_audit_dedup_disagrees_with_sr_dedup(pair):
    base = {"title": "Synthetic shared title", "year": 2020, "source": "OpenAlex"}
    a, b = {
        "trailing_dot_doi": (dict(base, doi="10.5555/xyz."), dict(base, doi="https://doi.org/10.5555/XYZ")),
        "encoded_slash_doi": (dict(base, doi="10.5555/a%2Fb"), dict(base, doi="10.5555/a/b")),
        "doi_and_doi_less_twin": (dict(base, doi="10.5555/q"), dict(base)),
        "same_title_different_year": (dict(base), dict(base, year=2015)),
    }[pair]
    sr_unique = sr.deduplicate_records([a, b])["unique_records"]
    audit_unique = ra.audit_representation([a, b], ["year"], deduplicate=True)["record_count"]
    assert audit_unique == sr_unique


@pytest.mark.xfail(strict=True, reason="DEFECT-11: the harness's own schema_version contains 'formidable', so any "
                                       "system aliased 'Formidable' makes every reviewer packet fail the blinding "
                                       "audit (competitive_benchmark.py:45,461)")
def test_defect11_product_named_formidable_can_never_be_benchmarked(monkeypatch):
    ws = {"system_label": "Formidable", "system_kind": "this_workspace", "aliases": ["formidable.app"]}
    world = cb_world(monkeypatch, n_q=2, systems=[ws, SYNTH_SYS])
    packets, _ = cb.build_reviewer_packets(world["intake"], world["manifest"], world["key"], ["r1", "r2"], seed=1)
    assert packets


@pytest.mark.xfail(strict=True, reason="DEFECT-12: post-cutoff citation check ignores string/float years "
                                       "(competitive_benchmark.py:381-383)")
@pytest.mark.parametrize("year", ["2027", 2027.0])
def test_defect12_post_cutoff_citation_with_non_int_year_not_flagged(year):
    qs = cb_questions(1)
    manifest = cb.freeze_question_set(qs, frozen_at_utc=FROZEN)
    sub = submission(WORKSPACE, qs[0], "Synthetic answer.",
                     [{"doi": "10.5555/late", "title": "Synthetic late paper", "statement": "s", "year": year}])
    intake, key = cb.register_outputs(manifest, [WORKSPACE], [sub], salt=SALT, registered_at_utc=REGISTERED)
    assert next(iter(key["outputs"].values()))["post_cutoff_citation_indices"] == [0]


@pytest.mark.xfail(strict=True, reason="DEFECT-13: alias redaction requires a non-alphanumeric boundary, so "
                                       "compounds like 'WorkspaceEngineGPT' leak identity (competitive_benchmark.py:160)")
def test_defect13_compound_alias_leaks_into_packet(monkeypatch):
    world = cb_world(monkeypatch, n_q=2, answer_override=lambda t: t + " Generated by WorkspaceEngineGPT.")
    packets, _ = cb.build_reviewer_packets(world["intake"], world["manifest"], world["key"], ["r1", "r2"], seed=1)
    assert "WorkspaceEngine" not in json.dumps(packets)


@pytest.mark.xfail(strict=True, reason="DEFECT-14: intake keeps only metadata key names, so a degraded-model run "
                                       "is indistinguishable from a clean run (competitive_benchmark.py:390-392)")
def test_defect14_degraded_engine_run_indistinguishable_after_intake(monkeypatch):
    extra = lambda res: {"metadata": {"model_ranking_degraded": res["model_diagnostics"]["degraded"]}}
    clean = cb_world(monkeypatch, n_q=2, embed="ok", extra_ws=extra)
    degraded = cb_world(monkeypatch, n_q=2, embed="fail_load", extra_ws=extra)
    assert degraded["runs"][0]["model_diagnostics"]["degraded"] and not clean["runs"][0]["model_diagnostics"]["degraded"]
    strip = lambda k: [{kk: vv for kk, vv in v.items() if kk not in {"answer_sha256"}}
                       for _, v in sorted(k["outputs"].items(), key=lambda x: x[1]["question_id"])]
    assert strip(clean["key"]) != strip(degraded["key"])


@pytest.mark.xfail(strict=True, reason="DEFECT-15: SR export strips only some credential key names and never "
                                       "scrubs credential values in URLs (scientific_assurance.py:56; "
                                       "systematic_review.py:1167,1171-1173)")
@pytest.mark.parametrize("field,value", [("passwd", "SECRETVAL-pw"), ("aws_access_key_id", "AKIASECRETVAL"),
                                         ("url", "https://alice:SECRETVAL@repo.example.org/x"),
                                         ("url", "https://repo.example.org/x?access_token=SECRETVAL")])
def test_defect15_sr_export_leaks_credentials(field, value):
    rows = synth_records(3)
    rows[0][field] = value
    p, d, ta, ft, flow = sr_pipeline(rows)
    ex = sr.export_systematic_review(protocol_record=p, dedup=d, title_abstract=ta, full_text=ft, extraction=None)
    assert "SECRETVAL" not in _blob(ex["json_text"], ex["csv"], ex["manifest"])


@pytest.mark.xfail(strict=True, reason="DEFECT-16: PRISMA/export trust each screening row's 'status' without "
                                       "re-deriving it from recorded decisions (systematic_review.py:1003-1012,1118-1123)")
def test_defect16_forged_screening_status_yields_complete_prisma_export():
    papers = synth_records(4)
    p = protocol()
    d = sr.deduplicate_records(papers)
    ids = sorted(r["record_id"] for r in d["records"])
    ta = sr.screen_stage(p, "title_abstract", ids, [], REVIEWERS)  # nobody screened anything
    ft = sr.screen_stage(p, "full_text", ids, [], REVIEWERS)
    for stage in (ta, ft):
        for row in stage["records"]:
            row["status"] = "include"
    with pytest.raises(sr.SystematicReviewError):
        sr.export_systematic_review(protocol_record=p, dedup=d, title_abstract=ta, full_text=ft, extraction=None)
