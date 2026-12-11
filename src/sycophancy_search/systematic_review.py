"""Auditable systematic-review protocol, dual screening and PRISMA-style accounting.
This module manages workflow integrity; it does not make scientific eligibility judgments.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
from typing import Any
import re, hashlib

REQUIRED_PROTOCOL_FIELDS = ("review_question", "databases", "search_date", "search_strategy",
                            "inclusion_criteria", "exclusion_criteria", "eligible_study_types",
                            "primary_outcomes", "screening_plan", "extraction_plan")



def _normal_title(value: Any) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", str(value or "").casefold()))


def deduplicate_records(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Conservative DOI/title deduplication; conflicting identities are flagged, not merged."""
    groups: dict[str, list[dict[str, Any]]] = {}
    identity_conflicts = []
    doi_titles: dict[str, set[str]] = {}
    for index, record in enumerate(records):
        doi = str(record.get("doi") or "").strip().lower()
        doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi).rstrip(".,; ")
        title = _normal_title(record.get("title"))
        if doi:
            doi_titles.setdefault(doi, set()).add(title)
        key = ("doi:" + doi + "|title:" + title) if doi and title else ("doi:" + doi if doi else ("title:" + title if title else f"unidentified:{index}"))
        groups.setdefault(key, []).append({**record, "_input_index": index})
    retained, duplicates = [], []
    for key, rows in groups.items():
        ranked = sorted(rows, key=lambda r: sum(bool(r.get(k)) for k in ("title", "doi", "abstract", "year", "url", "authors")), reverse=True)
        retained.append({k: v for k, v in ranked[0].items() if k != "_input_index"})
        for duplicate in ranked[1:]:
            duplicates.append({"duplicate_index": duplicate["_input_index"],
                               "retained_index": ranked[0]["_input_index"], "match_key": key,
                               "duplicate_title": duplicate.get("title"), "retained_title": ranked[0].get("title")})
    for doi, titles in doi_titles.items():
        if len(titles - {""}) > 1:
            identity_conflicts.append({"doi": doi, "titles": sorted(titles), "status": "same_doi_conflicting_titles_manual_review"})
    return {"records": retained, "duplicates": duplicates, "identity_conflicts": identity_conflicts,
            "identified": len(records), "unique_records": len(retained), "duplicates_removed": len(duplicates),
            "method": "exact_normalized_doi_and_title_or_exact_normalized_title_without_doi",
            "warning": "Near-duplicate titles, same-DOI title conflicts and same-title different-DOI records are not merged automatically; manually inspect ambiguous records."}


def validate_extraction_rows(rows: list[dict[str, Any]], allowed_fields: list[str] | tuple[str, ...]) -> dict[str, Any]:
    """Validate systematic-review extraction fields and require page/quote provenance."""
    allowed = set(allowed_fields); accepted, rejected = [], []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            rejected.append({"index": index, "reason": "not_an_object"}); continue
        unknown = sorted(set(row) - allowed - {"record_id", "evidence"})
        evidence = row.get("evidence")
        if unknown:
            rejected.append({"index": index, "reason": "unknown_fields", "fields": unknown}); continue
        if not isinstance(evidence, list) or not evidence or any(not e.get("quote") or e.get("page") is None for e in evidence if isinstance(e, dict)):
            rejected.append({"index": index, "reason": "missing_page_quote_provenance"}); continue
        if any(not isinstance(e, dict) or not str(e.get("quote", "")).strip() or e.get("page") is None for e in evidence):
            rejected.append({"index": index, "reason": "invalid_evidence_object"}); continue
        accepted.append(row)
    return {"accepted": accepted, "rejected": rejected, "accepted_count": len(accepted), "rejected_count": len(rejected)}


def validate_protocol(protocol: dict[str, Any]) -> dict[str, Any]:
    missing = [k for k in REQUIRED_PROTOCOL_FIELDS if not protocol.get(k)]
    return {"valid": not missing, "missing_fields": missing,
            "protocol": protocol, "frozen": bool(protocol.get("frozen_at")),
            "warning": None if not missing else "Protocol is incomplete; screening should not be treated as preregistered."}


def adjudicate_screening(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Require two independent reviewer decisions; retain unresolved conflicts."""
    rows, counts = [], {"include": 0, "exclude": 0, "conflict": 0, "incomplete": 0}
    seen = set()
    for r in records:
        rid = str(r.get("record_id") or "").strip()
        if not rid or rid in seen:
            rows.append({"record_id": rid or None, "status": "invalid_duplicate_or_missing_id"})
            counts["incomplete"] += 1
            continue
        seen.add(rid)
        a = str(r.get("reviewer_a") or "").lower().strip()
        b = str(r.get("reviewer_b") or "").lower().strip()
        if a not in {"include", "exclude"} or b not in {"include", "exclude"}:
            status = "incomplete"
            counts["incomplete"] += 1
        elif a != b:
            adjudicator = str(r.get("adjudicator_decision") or "").lower().strip()
            if adjudicator in {"include", "exclude"} and str(r.get("adjudication_reason") or "").strip():
                status = "adjudicated_" + adjudicator
                counts[adjudicator] += 1
            else:
                status = "conflict_requires_adjudication"
                counts["conflict"] += 1
        else:
            status = a
            counts[a] += 1
        rows.append({"record_id": rid, "reviewer_a": a or None, "reviewer_b": b or None, "status": status,
                     "adjudicator": r.get("adjudicator"), "adjudicator_decision": r.get("adjudicator_decision"),
                     "adjudication_reason": r.get("adjudication_reason")})
    return {"records": rows, "counts": counts,
            "release_ready": counts["conflict"] == 0 and counts["incomplete"] == 0,
            "rule": "Conflicts and missing reviewer decisions are never silently resolved."}


def prisma_flow(*, identified: int, duplicates_removed: int, records_screened: int,
                records_excluded: int, reports_sought: int, reports_not_retrieved: int,
                reports_assessed: int, reports_excluded: int, studies_included: int) -> dict[str, Any]:
    values = locals()
    errors = []
    if any(not isinstance(v, int) or v < 0 for v in values.values()):
        errors.append("All flow counts must be non-negative integers.")
    if identified - duplicates_removed != records_screened:
        errors.append("identified - duplicates_removed must equal records_screened.")
    if records_screened - records_excluded != reports_sought:
        errors.append("records_screened - records_excluded must equal reports_sought.")
    if reports_sought - reports_not_retrieved != reports_assessed:
        errors.append("reports_sought - reports_not_retrieved must equal reports_assessed.")
    if reports_assessed - reports_excluded != studies_included:
        errors.append("reports_assessed - reports_excluded must equal studies_included (one report per study assumption).")
    return {"valid": not errors, "counts": values, "errors": errors,
            "assumption": "This simplified flow assumes one assessed report per included study; multi-report studies need a separate study-level reconciliation."}
