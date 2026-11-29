"""Integrated research-intelligence workflows added in Validation 1.9.

This module orchestrates existing IASR, evidence, disagreement, PRI, review and
representation primitives. It is deterministic by default; model-assisted claims
must be supplied through an explicit verifier callback and evidence IDs.
"""
from __future__ import annotations
from datetime import datetime, timezone
from hashlib import sha256
from typing import Any, Callable
import json

from .evidence_intelligence import EvidenceItem, retrieve_candidates, EvidenceIntelligence
from .disagreement_engine import StudyFinding, compare_findings, compare_independent_effects
from .recommendations import generate_recommendations
from .systematic_review import validate_protocol, adjudicate_screening, prisma_flow
from .representation_audit import audit_representation


def verify_claim_against_corpus(claim: str, evidence_rows: list[dict[str, Any]],
                                verifier: Callable | None = None, top_k: int = 8) -> dict[str, Any]:
    """Retrieve candidate passages, then require a verifier for a factual verdict."""
    items = [EvidenceItem.from_dict(x) for x in evidence_rows]
    candidates = retrieve_candidates(claim, items, top_k=top_k)
    if verifier is None:
        return {"claim": claim, "verdict": "insufficient_evidence",
                "status": "candidate_retrieval_only", "candidates": candidates,
                "warning": "No claim verifier configured; lexical similarity is not evidence verification."}
    result = EvidenceIntelligence(verifier=verifier).assess_claim(claim, items, top_k=top_k)
    return {"claim": claim, **result, "status": "verified_with_configured_adapter"}


def investigate_study_pair(a: dict[str, Any], b: dict[str, Any],
                           followup_search: Callable[[list[str]], list[dict[str, Any]]] | None = None) -> dict[str, Any]:
    """Compare studies, evaluate compatible independent effect estimates, propose follow-up searches."""
    comparison = compare_findings(a, b)
    stats = None
    if all(k in a and k in b for k in ("effect_estimate", "ci_95", "effect_metric")):
        stats = compare_independent_effects(
            a["effect_estimate"], a["ci_95"], b["effect_estimate"], b["ci_95"],
            independent=bool(a.get("independent_estimates", True) and b.get("independent_estimates", True)),
            same_metric=a["effect_metric"] == b["effect_metric"])
    questions = [
        f"Compare {a.get('outcome','the outcome')} under {a.get('intervention','the intervention')} across study populations",
        f"Investigate why findings differ for {a.get('outcome','the outcome')} using the study designs and measurements",
        f"Find replications and independent studies evaluating {a.get('finding','the first finding')}",
    ]
    followups = followup_search(questions) if followup_search else []
    return {
        "study_a": a.get("study_id"), "study_b": b.get("study_id"),
        "comparison": comparison, "statistical_comparison": stats,
        "follow_up_questions": questions, "follow_up_results": followups,
        "explanation_status": "evidence_required_not_inferred",
        "limitations": [
            "A difference in statistical significance is not itself proof of contradictory effects.",
            "Potential explanations require source passages from the studies.",
            "Approximate CI comparison is only valid under stated independence and same-metric assumptions."
        ]
    }


def build_research_intelligence_report(query: str, papers: list[dict[str, Any]],
                                       evidence_rows: list[dict[str, Any]] | None = None,
                                       study_pairs: list[tuple[dict, dict]] | None = None) -> dict[str, Any]:
    """One reproducible report connecting IASR-ready corpus, Evidence, contradiction and PRI."""
    evidence_rows = evidence_rows or []
    study_pairs = study_pairs or []
    recommendations = generate_recommendations(query, papers)
    investigations = [investigate_study_pair(a, b) for a, b in study_pairs]
    return {
        "report_id": sha256((query + "|" + str(len(papers))).encode()).hexdigest()[:16],
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "research_question": query,
        "corpus": {"records_received": len(papers),
                   "unique_records": len({str(p.get('doi') or p.get('title')) for p in papers})},
        "proactive_research_intelligence": recommendations,
        "cross_study_investigations": investigations,
        "evidence_inventory": {"passages_supplied": len(evidence_rows),
                               "claim_verification_available": False,
                               "note": "Call verify_claim_against_corpus with a configured verifier to assess claims."},
        "reproducibility": {"query": query, "record_ids": [str(p.get("doi") or p.get("title")) for p in papers],
                            "study_pair_count": len(study_pairs)},
        "limitations": [
            "PRI coverage describes this retrieved corpus, not the entire literature.",
            "No scientific claim is verified without source-linked evidence and a configured verifier.",
            "Contradiction candidates require full-text and methodological adjudication."
        ]
    }


def create_review_audit(protocol: dict[str, Any], screening_rows: list[dict[str, Any]],
                        extraction_rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Produce protocol validation, dual-review decisions and PRISMA-style counts."""
    valid = validate_protocol(protocol)
    screening = adjudicate_screening(screening_rows)
    screened = sum(1 for x in screening.get("records", []) if x.get("status") in {"include", "exclude", "conflict_requires_adjudication"})
    excluded = screening.get("counts", {}).get("exclude", 0)
    included = screening.get("counts", {}).get("include", 0)
    counts = prisma_flow(identified=len(screening_rows), duplicates_removed=0,
                         records_screened=screened, records_excluded=excluded,
                         reports_sought=included, reports_not_retrieved=0,
                         reports_assessed=included, reports_excluded=0,
                         studies_included=included)
    return {"protocol": valid, "screening": screening, "prisma": counts,
            "extraction_records": extraction_rows or [],
            "review_status": "ready_for_report" if valid["valid"] and not screening["counts"]["conflict"] and not screening["counts"]["incomplete"] else "requires_review",
            "limitations": ["The tool records screening decisions; it does not independently determine eligibility.",
                            "Extraction rows require source quotations and reviewer verification."]}


def export_prisma_flow(counts: dict[str, Any]) -> dict[str, Any]:
    """Normalize review counts for a reproducible PRISMA-style flow diagram."""
    keys = ("identified", "duplicates_removed", "screened", "excluded_title_abstract",
            "full_text_assessed", "full_text_excluded", "included")
    return {"format": "prisma_style_flow_v1", **{k: int(counts.get(k, 0)) for k in keys},
            "not_official_prisma_compliance_certificate": True}


class ResearchMonitor:
    """Offline stateful monitor; caller supplies refreshed records on each check."""
    def __init__(self):
        self.snapshots: dict[str, dict[str, Any]] = {}

    @staticmethod
    def _id(record: dict[str, Any]) -> str:
        return str(record.get("doi") or record.get("openalex_id") or record.get("title") or "")

    def check(self, monitor_id: str, records: list[dict[str, Any]]) -> dict[str, Any]:
        current = {}
        for record in records:
            rid = self._id(record)
            if rid:
                current[rid] = record
        previous = self.snapshots.get(monitor_id, {})
        added = [current[k] for k in current.keys() - previous.keys()]
        removed = sorted(previous.keys() - current.keys())
        changed = []
        for k in current.keys() & previous.keys():
            old, new = previous[k], current[k]
            if any(old.get(f) != new.get(f) for f in ("title", "abstract", "is_retracted", "retraction_status", "publication_date")):
                changed.append({"record_id": k, "before": old, "after": new})
        self.snapshots[monitor_id] = current
        return {"monitor_id": monitor_id, "checked_at": datetime.now(timezone.utc).isoformat(),
                "new_records": added, "removed_records": removed, "changed_records": changed,
                "retractions_or_corrections": [x for x in changed if
                    x["after"].get("is_retracted") or x["after"].get("retraction_status") or
                    x["before"].get("is_retracted") != x["after"].get("is_retracted")],
                "monitoring_mode": "caller_supplied_snapshots_no_background_polling",
                "limitations": ["This class compares snapshots only; scheduling and live provider polling must be supplied by deployment."]}


def representation_report(records: list[dict[str, Any]], dimensions: list[str]) -> dict[str, Any]:
    return audit_representation(records, dimensions)
