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


# ---------------------------------------------------------------------------
# P2 systematic-review workflow (2026-12-13)
#
# Protocol registration/freeze with versioned amendments, auditable
# deduplication with human decisions for uncertain pairs, two-stage dual
# screening with labelled AI reviewers and distinct human adjudicators,
# provenance-checked extraction with a correction trail, PRISMA 2020 flow
# counts reconciled from a per-record ledger, and a reproducible JSON/CSV
# export with a run manifest. Workflow integrity only: no step here decides
# whether a study is scientifically eligible.
# ---------------------------------------------------------------------------
import copy as _copy
import csv as _csv
import difflib as _difflib
import io as _io
import json as _json
from urllib.parse import unquote as _unquote

from .dataset_provenance import _timestamp as _valid_timestamp
from .scientific_assurance import (
    _canonical_doi,
    _safe_metadata as _strip_secret_keys,
    adjudicate_reviewer_labels,
    build_reproducibility_manifest,
    validate_claim_provenance,
    verify_reproducibility_manifest,
)
from .secret_redaction import redact_text as _redact_text

PROTOCOL_SCHEMA_VERSION = "formidable-systematic-review-protocol-v1"
WORKFLOW_SCHEMA_VERSION = "formidable-systematic-review-workflow-v1"
SCREENING_STAGES = ("title_abstract", "full_text")
DECISIONS = frozenset({"include", "exclude"})
REVIEWER_TYPES = frozenset({"human", "ai"})
_AI_PROVENANCE_KEYS = ("model", "model_id", "model_name", "model_version", "prompt", "prompt_sha256",
                       "llm", "generated_by_ai", "ai_generated")
NEAR_DUPLICATE_TITLE_RATIO = 0.90


class SystematicReviewError(ValueError):
    """Raised when a workflow input would otherwise be silently dropped or corrupted."""


def _cjson(value: Any) -> str:
    return _json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _h(value: Any) -> str:
    raw = value if isinstance(value, str) else _cjson(value)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _norm_text(value: Any) -> str:
    return " ".join(str(value or "").split()).casefold()


def _norm_id(value: Any) -> str:
    return " ".join(str(value or "").split()).casefold()


# ----------------------------- protocol ------------------------------------

def _protocol_content_errors(content: Any) -> list[str]:
    if not isinstance(content, dict):
        return ["protocol_not_object"]
    errors = [f"missing_field:{k}" for k in REQUIRED_PROTOCOL_FIELDS if not content.get(k)]
    for key in ("inclusion_criteria", "exclusion_criteria"):
        value = content.get(key)
        if value and (not isinstance(value, list) or not all(isinstance(x, str) and x.strip() for x in value)):
            errors.append(f"{key}_must_be_list_of_non_empty_strings")
        elif isinstance(value, list):
            normalized = [_norm_text(x) for x in value]
            if len(set(normalized)) != len(normalized):
                errors.append(f"{key}_contains_duplicates")
    try:
        _cjson(content)
    except (TypeError, ValueError):
        errors.append("protocol_not_json_serializable")
    return errors


def _version_entry(content: dict[str, Any], *, version: int, previous_entry_sha256: str | None,
                   frozen_at: str, actor: str, change_type: str, rationale: str | None,
                   changed_fields: list[str]) -> dict[str, Any]:
    entry = {"version": version, "content": _copy.deepcopy(content), "content_sha256": _h(content),
             "previous_entry_sha256": previous_entry_sha256, "frozen_at": frozen_at, "actor": actor,
             "change_type": change_type, "rationale": rationale, "changed_fields": changed_fields}
    entry["entry_sha256"] = _h({k: v for k, v in entry.items() if k != "content"})
    return entry


def register_protocol(protocol: dict[str, Any], *, registered_at: str, registered_by: str) -> dict[str, Any]:
    """Freeze a complete protocol as content-hashed version 1. Raises if incomplete."""
    errors = _protocol_content_errors(protocol)
    if errors:
        raise SystematicReviewError("protocol cannot be registered: " + ", ".join(errors))
    if not _valid_timestamp(registered_at):
        raise SystematicReviewError("registered_at must be a timezone-aware ISO-8601 timestamp")
    if not str(registered_by or "").strip():
        raise SystematicReviewError("registered_by is required")
    content = {k: v for k, v in protocol.items() if k != "frozen_at"}
    entry = _version_entry(content, version=1, previous_entry_sha256=None, frozen_at=registered_at,
                           actor=str(registered_by).strip(), change_type="registration",
                           rationale=None, changed_fields=[])
    return {"schema_version": PROTOCOL_SCHEMA_VERSION, "protocol_id": entry["content_sha256"][:16],
            "versions": [entry], "active_version": 1, "active_sha256": entry["content_sha256"],
            "rule": "Protocol content is frozen; changes are appended as versioned amendments with rationale."}


def verify_protocol_record(record: Any) -> dict[str, Any]:
    """Recompute every content and chain hash; any silent edit fails verification."""
    if not isinstance(record, dict) or record.get("schema_version") != PROTOCOL_SCHEMA_VERSION:
        return {"valid": False, "reason": "not_a_registered_protocol"}
    versions = record.get("versions")
    if not isinstance(versions, list) or not versions:
        return {"valid": False, "reason": "protocol_versions_missing"}
    previous_entry = None
    previous_time = None
    for position, entry in enumerate(versions, start=1):
        if not isinstance(entry, dict) or entry.get("version") != position:
            return {"valid": False, "reason": "protocol_version_sequence_broken", "version": position}
        if _protocol_content_errors(entry.get("content")):
            return {"valid": False, "reason": "protocol_version_content_invalid", "version": position}
        if _h(entry["content"]) != entry.get("content_sha256"):
            return {"valid": False, "reason": "protocol_edited_after_freeze", "version": position}
        if _h({k: v for k, v in entry.items() if k not in {"content", "entry_sha256"}}) != entry.get("entry_sha256"):
            return {"valid": False, "reason": "protocol_version_metadata_edited", "version": position}
        if entry.get("previous_entry_sha256") != previous_entry:
            return {"valid": False, "reason": "protocol_amendment_chain_broken", "version": position}
        if position > 1 and (entry.get("change_type") != "amendment" or not str(entry.get("rationale") or "").strip()):
            return {"valid": False, "reason": "amendment_without_rationale", "version": position}
        if not _valid_timestamp(entry.get("frozen_at")):
            return {"valid": False, "reason": "protocol_timestamp_invalid", "version": position}
        stamp = _parse_ts(entry["frozen_at"])
        if previous_time is not None and stamp < previous_time:
            return {"valid": False, "reason": "amendment_backdated", "version": position}
        previous_entry, previous_time = entry["entry_sha256"], stamp
    last = versions[-1]
    if record.get("active_version") != last["version"] or record.get("active_sha256") != last["content_sha256"]:
        return {"valid": False, "reason": "active_version_pointer_mismatch"}
    if record.get("protocol_id") != versions[0]["content_sha256"][:16]:
        return {"valid": False, "reason": "protocol_id_mismatch"}
    return {"valid": True, "reason": "protocol_hash_chain_verified", "active_version": last["version"],
            "active_sha256": last["content_sha256"], "amendment_count": len(versions) - 1}


def _parse_ts(value: str):
    from datetime import datetime
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _require_verified_protocol(record: Any) -> dict[str, Any]:
    check = verify_protocol_record(record)
    if not check["valid"]:
        raise SystematicReviewError("protocol record failed verification: " + check["reason"])
    return record["versions"][-1]


def amend_protocol(record: dict[str, Any], changes: dict[str, Any], *, rationale: str,
                   amended_at: str, amended_by: str) -> dict[str, Any]:
    """Append a versioned amendment; the input record is never mutated."""
    active = _require_verified_protocol(record)
    if not isinstance(changes, dict) or not changes:
        raise SystematicReviewError("amendment changes must be a non-empty object")
    if not str(rationale or "").strip():
        raise SystematicReviewError("an amendment requires a rationale")
    if not str(amended_by or "").strip():
        raise SystematicReviewError("amended_by is required")
    if not _valid_timestamp(amended_at):
        raise SystematicReviewError("amended_at must be a timezone-aware ISO-8601 timestamp")
    if _parse_ts(amended_at) < _parse_ts(active["frozen_at"]):
        raise SystematicReviewError("amendment cannot be dated before the version it amends")
    content = _copy.deepcopy(active["content"])
    content.update(_copy.deepcopy(changes))
    changed = sorted(k for k in changes if active["content"].get(k) != content.get(k))
    if not changed:
        raise SystematicReviewError("amendment does not change the protocol")
    errors = _protocol_content_errors(content)
    if errors:
        raise SystematicReviewError("amended protocol is invalid: " + ", ".join(errors))
    entry = _version_entry(content, version=active["version"] + 1, previous_entry_sha256=active["entry_sha256"],
                           frozen_at=amended_at, actor=str(amended_by).strip(), change_type="amendment",
                           rationale=str(rationale).strip(), changed_fields=changed)
    new = _copy.deepcopy(record)
    new["versions"].append(entry)
    new["active_version"], new["active_sha256"] = entry["version"], entry["content_sha256"]
    return new


def protocol_exclusion_reasons(record: dict[str, Any]) -> list[str]:
    return list(_require_verified_protocol(record)["content"]["exclusion_criteria"])


# ----------------------------- deduplication --------------------------------

def _dedup_doi(value: Any) -> str:
    doi = _canonical_doi(_unquote(str(value or "")))
    doi = re.sub(r"^https?://(?:www\.)?(?:dx\.)?doi\.org/", "", doi)
    doi = re.sub(r"\s+", "", doi).rstrip(".,;")
    return doi


def _year(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    match = re.search(r"\b(1[5-9]\d\d|20\d\d|21\d\d)\b", str(value if value is not None else ""))
    return int(match.group(1)) if match else None


def _completeness(record: dict[str, Any]) -> int:
    return sum(bool(record.get(k)) for k in ("title", "doi", "abstract", "year", "url", "authors"))


def _canonical_record_hash(record: dict[str, Any]) -> str:
    return _h({str(k): v for k, v in record.items()})


def _union_find(n: int):
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    return find, union


def deduplicate_records(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Conservative, order-independent deduplication with a per-record audit log.

    Auto-merge only on exact normalized DOI (with no conflicting title) or exact
    normalized title with equal/both-absent year and no DOI conflict. Near-duplicate
    titles, same title with different DOIs or years, and same DOI with conflicting
    titles are flagged for a human decision and never merged automatically.
    """
    if not isinstance(records, list):
        raise SystematicReviewError("records must be a list")
    bad = [i for i, r in enumerate(records) if not isinstance(r, dict)]
    if bad:
        raise SystematicReviewError(f"records at input indices {bad} are not objects; refusing to drop them")
    unhashable = []
    for i, record in enumerate(records):
        try:
            _cjson({str(k): v for k, v in record.items()})
        except (TypeError, ValueError):
            unhashable.append(i)
    if unhashable:
        raise SystematicReviewError(
            f"records at input indices {unhashable} contain non-JSON values (e.g. sets, NaN, objects); "
            "their identity hash would not be reproducible")
    n = len(records)
    keys = []
    for record in records:
        keys.append({"doi": _dedup_doi(record.get("doi")), "title": _normal_title(record.get("title")),
                     "year": _year(record.get("year")), "hash": _canonical_record_hash(record)})
    find, union = _union_find(n)
    rule: dict[tuple[int, int], str] = {}
    doi_titles: dict[str, set[str]] = {}
    for k in keys:
        if k["doi"]:
            doi_titles.setdefault(k["doi"], set()).add(k["title"])
    conflicting_dois = {d for d, t in doi_titles.items() if len(t - {""}) > 1}
    by_doi: dict[str, list[int]] = {}
    by_title: dict[str, list[int]] = {}
    for i, k in enumerate(keys):
        if k["doi"]:
            by_doi.setdefault(k["doi"], []).append(i)
        if k["title"]:
            by_title.setdefault(k["title"], []).append(i)
    # Rule 0: byte-identical records (after canonical JSON) are the same export row seen twice.
    by_hash: dict[str, list[int]] = {}
    for i, k in enumerate(keys):
        by_hash.setdefault(k["hash"], []).append(i)
    for idx in by_hash.values():
        for b in idx[1:]:
            union(idx[0], b); rule[(idx[0], b)] = "identical_record_content"
    # Rule 1: exact DOI. Same-DOI records whose titles conflict are merged only with an identical title.
    for doi, idx in by_doi.items():
        for a in idx:
            for b in idx:
                if a < b and (doi not in conflicting_dois or keys[a]["title"] == keys[b]["title"]):
                    union(a, b); rule[(a, b)] = "doi_exact"
    # Rule 2: exact normalized title + equal year (or both absent) when DOIs do not conflict.
    uncertain: dict[tuple[int, int], set[str]] = {}
    for title, idx in by_title.items():
        for a in idx:
            for b in idx:
                if a >= b:
                    continue
                ka, kb = keys[a], keys[b]
                if ka["doi"] and kb["doi"] and ka["doi"] != kb["doi"]:
                    uncertain.setdefault((a, b), set()).add("same_title_different_doi")
                elif ka["year"] != kb["year"]:
                    uncertain.setdefault((a, b), set()).add(
                        "same_title_year_missing_on_one" if None in (ka["year"], kb["year"]) else "same_title_different_year")
                elif find(a) != find(b):
                    union(a, b); rule.setdefault((a, b), "title_year_exact")
    # Rule 3: near-duplicate titles (flag only). Compared once per distinct normalized title pair that
    # shares a token, with cheap exact upper bounds (length, character multiset) before difflib.
    for ta, tb in _near_duplicate_title_pairs(sorted(by_title)):
        for a in by_title[ta]:
            for b in by_title[tb]:
                # Two different DOIs are two publications (same-study reports are collated via study_id).
                if keys[a]["doi"] and keys[b]["doi"] and keys[a]["doi"] != keys[b]["doi"]:
                    continue
                uncertain.setdefault((min(a, b), max(a, b)), set()).add("near_duplicate_title")
    for doi in conflicting_dois:
        idx = by_doi[doi]
        for a in idx:
            for b in idx:
                if a < b and keys[a]["title"] != keys[b]["title"]:
                    uncertain.setdefault((a, b), set()).add("same_doi_conflicting_titles")
    # Transitive closure must not merge records carrying two different DOIs.
    clusters: dict[int, list[int]] = {}
    for i in range(n):
        clusters.setdefault(find(i), []).append(i)
    final_clusters: list[list[int]] = []
    for members in clusters.values():
        dois = {keys[i]["doi"] for i in members if keys[i]["doi"]}
        if len(dois) > 1:
            # Split back to DOI-anchored groups; DOI-less members stay separate and are flagged.
            for doi in sorted(dois):
                final_clusters.append(sorted(i for i in members if keys[i]["doi"] == doi))
            loose = [i for i in members if not keys[i]["doi"]]
            for i in loose:
                final_clusters.append([i])
                for j in members:
                    if j != i:
                        uncertain.setdefault((min(i, j), max(i, j)), set()).add("transitive_match_across_different_dois")
        else:
            final_clusters.append(sorted(members))
    cluster_of: dict[int, int] = {}
    cluster_rows = []
    for members in final_clusters:
        ranked = sorted(members, key=lambda i: (-_completeness(records[i]), keys[i]["hash"]))
        member_hashes = sorted(keys[i]["hash"] for i in members)
        cluster_rows.append((ranked, "SR-" + _h(member_hashes)[:16]))
    # Identical-content records always share a cluster, so ids cannot collide. Output order follows
    # first appearance (backward compatible); membership, ids and retained content are order-independent.
    cluster_rows.sort(key=lambda row: min(row[0]))
    if len({rid for _, rid in cluster_rows}) != len(cluster_rows):  # pragma: no cover - guarded by rule 0
        raise SystematicReviewError("record id collision during deduplication")
    retained, duplicates, log = [], [], []
    record_id_of_index: dict[int, str] = {}
    for ranked, record_id in cluster_rows:
        keep = ranked[0]
        row = dict(records[keep])
        if "record_id" in row and row["record_id"] != record_id:
            row["source_record_id"] = row["record_id"]
        row["record_id"] = record_id
        retained.append(row)
        for i in ranked:
            record_id_of_index[i] = record_id
            cluster_of[i] = keep
        for i in ranked[1:]:
            pair = (min(i, keep), max(i, keep))
            match_rule = rule.get(pair) or ("identical_record_content" if keys[i]["hash"] == keys[keep]["hash"] else
                                            "doi_exact" if keys[i]["doi"] and keys[i]["doi"] == keys[keep]["doi"] else "title_year_exact")
            notes = []
            if keys[i]["year"] != keys[keep]["year"]:
                notes.append("year_differs_between_merged_records")
            if keys[i]["title"] != keys[keep]["title"]:
                notes.append("title_differs_between_merged_records")
            duplicates.append({"duplicate_index": i, "retained_index": keep, "record_id": record_id,
                               "match_key": match_rule, "rule": match_rule, "notes": notes,
                               "duplicate_title": records[i].get("title"), "retained_title": records[keep].get("title")})
    for i in range(n):
        keep = cluster_of[i]
        log.append({"input_index": i, "record_id": record_id_of_index[i],
                    "disposition": "retained" if i == keep else "duplicate_removed",
                    "retained_index": keep, "source": records[i].get("source") or records[i].get("database"),
                    "content_sha256": keys[i]["hash"], "normalized_doi": keys[i]["doi"] or None,
                    "normalized_title": keys[i]["title"] or None, "year": keys[i]["year"]})
    uncertain_rows = {}
    for (a, b), reasons in uncertain.items():
        ra, rb = record_id_of_index[a], record_id_of_index[b]
        if ra == rb:
            continue
        pair = tuple(sorted((ra, rb)))
        pair_id = "DUP-" + _h(list(pair))[:12]
        row = uncertain_rows.setdefault(pair_id, {"pair_id": pair_id, "record_ids": list(pair), "reasons": set(),
                                                  "status": "pending_human_decision"})
        row["reasons"].update(reasons)
    uncertain_list = [{**row, "reasons": sorted(row["reasons"])} for _, row in sorted(uncertain_rows.items())]
    duplicates.sort(key=lambda d: (d["record_id"], d["duplicate_index"]))
    identity_conflicts = [{"doi": doi, "titles": sorted(doi_titles[doi]),
                           "status": "same_doi_conflicting_titles_manual_review"} for doi in sorted(conflicting_dois)]
    result = {"records": retained, "duplicates": duplicates, "identity_conflicts": identity_conflicts,
              "uncertain_duplicates": uncertain_list, "dedup_log": log, "human_decisions": [],
              "identified": n, "unique_records": len(retained), "duplicates_removed": len(duplicates),
              "method": "exact_normalized_doi_or_exact_normalized_title_and_year; near-duplicates flagged",
              "warning": "Near-duplicate titles, same-DOI title conflicts and same-title different-DOI records are not merged automatically; manually inspect ambiguous records."}
    result["reconciled"] = result["identified"] == result["unique_records"] + result["duplicates_removed"]
    if not result["reconciled"]:  # pragma: no cover - defensive invariant
        raise SystematicReviewError("deduplication accounting does not reconcile")
    return result


def _near_duplicate_title_pairs(titles: list[str]) -> list[tuple[str, str]]:
    """Distinct normalized titles whose difflib ratio >= NEAR_DUPLICATE_TITLE_RATIO.

    Titles whose numeric tokens differ (part/phase/trial numbers) are treated as distinct records.
    Worst case remains quadratic in the number of distinct titles sharing a token.
    """
    from collections import Counter
    info = [(t, len(t), sorted(re.findall(r"\d+", t)), Counter(t)) for t in titles]
    token_index: dict[tuple[tuple[str, ...], str], list[int]] = {}
    for i, (title, _length, numbers, _counter) in enumerate(info):
        for token in set(title.split()):
            if len(token) > 3:  # blocked by numeric signature, which must match anyway
                token_index.setdefault((tuple(numbers), token), []).append(i)
    threshold = NEAR_DUPLICATE_TITLE_RATIO
    seen: set[tuple[int, int]] = set()
    out = []
    for members in token_index.values():
        for x, a in enumerate(members):
            ta, la, na, ca = info[a]
            for b in members[x + 1:]:
                if (a, b) in seen:
                    continue
                seen.add((a, b))
                tb, lb, nb, cb = info[b]
                if na != nb or 2 * min(la, lb) / (la + lb) < threshold:
                    continue
                if 2 * sum((ca & cb).values()) / (la + lb) < threshold:
                    continue  # character-multiset bound is an upper bound on ratio
                if _difflib.SequenceMatcher(None, ta, tb, autojunk=False).ratio() >= threshold:
                    out.append((ta, tb))
    return sorted(out)


def validate_reviewer_registry(reviewers: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Normalize the reviewer registry; AI reviewers must be declared as AI with a model id."""
    if not isinstance(reviewers, dict) or not reviewers:
        raise SystematicReviewError("a non-empty reviewer registry is required")
    registry: dict[str, dict[str, Any]] = {}
    for raw_id, meta in reviewers.items():
        rid = _norm_id(raw_id)
        if not rid:
            raise SystematicReviewError("reviewer ids must be non-empty")
        if rid in registry:
            raise SystematicReviewError(f"reviewer id {raw_id!r} is registered twice (case/space-insensitive)")
        if not isinstance(meta, dict) or meta.get("type") not in REVIEWER_TYPES:
            raise SystematicReviewError(f"reviewer {raw_id!r} must declare type 'human' or 'ai'")
        if meta["type"] == "ai" and not str(meta.get("model") or "").strip():
            raise SystematicReviewError(f"AI reviewer {raw_id!r} must declare its model identifier")
        if meta["type"] == "human" and any(meta.get(k) for k in _AI_PROVENANCE_KEYS):
            raise SystematicReviewError(f"reviewer {raw_id!r} is declared human but carries AI model metadata")
        registry[rid] = {"reviewer_id": str(raw_id).strip(), "type": meta["type"],
                         "model": meta.get("model") if meta["type"] == "ai" else None}
    return registry


def apply_duplicate_decisions(dedup: dict[str, Any], decisions: dict[str, dict[str, Any]],
                              reviewers: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Apply human merge/keep-separate decisions to flagged pairs; returns a new result."""
    registry = validate_reviewer_registry(reviewers)
    pairs = {row["pair_id"]: row for row in dedup.get("uncertain_duplicates", [])}
    unknown = sorted(set(decisions) - set(pairs))
    if unknown:
        raise SystematicReviewError(f"decisions reference unknown duplicate pairs: {unknown}")
    already = sorted(pid for pid in decisions if pairs[pid].get("status") != "pending_human_decision")
    if already:
        raise SystematicReviewError(f"duplicate pairs already decided (append-only, no silent re-decision): {already}")
    result = _copy.deepcopy(dedup)
    by_id = {r["record_id"]: r for r in result["records"]}
    parent = {rid: rid for rid in by_id}

    def find(x: str) -> str:
        while parent[x] != x:
            x = parent[x]
        return x
    applied = []
    for pair_id in sorted(decisions):
        decision = decisions[pair_id] or {}
        reviewer = registry.get(_norm_id(decision.get("reviewer_id")))
        if reviewer is None or reviewer["type"] != "human":
            raise SystematicReviewError(f"duplicate pair {pair_id} must be decided by a registered human reviewer")
        if any(decision.get(k) for k in _AI_PROVENANCE_KEYS):
            raise SystematicReviewError(f"duplicate decision {pair_id} carries AI provenance but claims a human reviewer")
        verdict = decision.get("decision")
        if verdict not in {"merge", "keep_separate"} or not str(decision.get("rationale") or "").strip():
            raise SystematicReviewError(f"duplicate pair {pair_id} needs decision merge|keep_separate and a rationale")
        a, b = pairs[pair_id]["record_ids"]
        if verdict == "merge":
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[max(ra, rb)] = min(ra, rb)
        applied.append({"pair_id": pair_id, "record_ids": [a, b], "decision": verdict,
                        "reviewer_id": reviewer["reviewer_id"], "reviewer_type": "human",
                        "rationale": str(decision["rationale"]).strip()})
    groups: dict[str, list[str]] = {}
    for rid in by_id:
        groups.setdefault(find(rid), []).append(rid)
    removed: dict[str, str] = {}
    for members in groups.values():
        if len(members) < 2:
            continue
        ranked = sorted(members, key=lambda r: (-_completeness(by_id[r]), _canonical_record_hash(by_id[r])))
        for loser in ranked[1:]:
            removed[loser] = ranked[0]
    index_of = {row["record_id"]: row["input_index"] for row in result["dedup_log"] if row["disposition"] == "retained"}
    for loser, keeper in sorted(removed.items()):
        result["duplicates"].append({"duplicate_index": index_of[loser], "retained_index": index_of[keeper],
                                     "record_id": keeper, "match_key": "human_confirmed_duplicate",
                                     "rule": "human_confirmed_duplicate",
                                     "duplicate_title": by_id[loser].get("title"), "retained_title": by_id[keeper].get("title")})
    for row in result["dedup_log"]:
        if row["record_id"] in removed:
            keeper = removed[row["record_id"]]
            row.update({"disposition": "duplicate_removed", "merged_into_record_id": keeper,
                        "retained_index": index_of[keeper], "rule": "human_confirmed_duplicate"})
    result["records"] = [r for r in result["records"] if r["record_id"] not in removed]
    decided = set(decisions)
    result["uncertain_duplicates"] = [{**row, "status": ("human_decided_" + decisions[row["pair_id"]]["decision"])
                                       if row["pair_id"] in decided else row["status"]}
                                      for row in result["uncertain_duplicates"]]
    result["human_decisions"] = result.get("human_decisions", []) + applied
    result["unique_records"] = len(result["records"])
    result["duplicates_removed"] = len(result["duplicates"])
    result["reconciled"] = result["identified"] == result["unique_records"] + result["duplicates_removed"]
    if not result["reconciled"]:
        raise SystematicReviewError("deduplication accounting does not reconcile after human decisions")
    return result


# ----------------------------- screening -----------------------------------

def _decision_error(row: dict[str, Any], registry: dict[str, dict[str, Any]], *, reasons: list[str],
                    protocol_sha256: str, eligible: set[str], not_retrieved: set[str]) -> str | None:
    rid = str(row.get("record_id") or "")
    if rid in not_retrieved:
        return "record_marked_not_retrieved"
    if rid not in eligible:
        return "record_not_eligible_for_stage"
    reviewer = registry.get(_norm_id(row.get("reviewer_id")))
    if reviewer is None:
        return "unregistered_reviewer"
    claimed = row.get("reviewer_type")
    if claimed is not None and claimed != reviewer["type"]:
        return "reviewer_type_mismatch"
    if reviewer["type"] == "human" and any(row.get(k) for k in _AI_PROVENANCE_KEYS):
        return "ai_provenance_on_human_decision"
    role = row.get("role", "primary")
    if role not in {"primary", "adjudicator"}:
        return "invalid_role"
    if role == "adjudicator" and reviewer["type"] != "human":
        return "ai_cannot_adjudicate"
    if row.get("protocol_sha256") != protocol_sha256:
        return "decision_not_made_under_active_protocol_version"
    decision = str(row.get("decision") or "").strip().lower()
    if decision not in DECISIONS:
        return "invalid_decision_value"
    if decision == "exclude":
        normalized = {_norm_text(r): r for r in reasons}
        if _norm_text(row.get("exclusion_reason")) not in normalized:
            return "exclusion_reason_not_in_protocol"
    elif row.get("exclusion_reason"):
        return "exclusion_reason_on_include_decision"
    if role == "adjudicator" and not str(row.get("adjudication_reason") or "").strip():
        return "adjudication_without_rationale"
    return None


def _resolve_screening_status(rows: list[dict[str, Any]], stage: str, *, blocked_invalid: bool,
                              reasons: list[str] | None) -> tuple[str, dict[str, Any]]:
    """Derive one record's status from its accepted decisions under the dual-review rule.

    Single source of truth for both :func:`screen_stage` and the integrity check
    that PRISMA and the export run (:func:`verify_screening_stage`), so a stored
    ``status`` can always be re-derived from the recorded ``decisions``.
    Returns ``(status, fields)`` where ``fields`` holds final_decision,
    exclusion_reason, resolved_by and (when applicable) exclusion_reasons_recorded
    and adjudicator_id.
    """
    order = (lambda r: reasons.index(r) if reasons and r in reasons else len(reasons or ())) if reasons else str
    fields: dict[str, Any] = {"final_decision": None, "exclusion_reason": None, "resolved_by": None}
    primaries = [r for r in rows if r.get("role") == "primary"]
    adjudicators = [r for r in rows if r.get("role") == "adjudicator"]
    primary_keys = [r.get("reviewer_key") for r in primaries]
    if blocked_invalid:
        return "blocked_invalid_decision", fields
    if len(primary_keys) != len(set(primary_keys)):
        return "blocked_same_reviewer_repeated", fields
    if len(primaries) < 2:
        return ("awaiting_screening" if not primaries else "awaiting_second_reviewer"), fields
    if not any(r.get("reviewer_type") == "human" for r in primaries):
        return "requires_human_primary_reviewer", fields
    if any(r.get("reviewer_key") in set(primary_keys) for r in adjudicators):
        return "blocked_adjudicator_not_independent", fields
    fields["_dual_reviewed"] = True
    votes = {r.get("decision") for r in primaries}
    primary_reasons = {r.get("exclusion_reason") for r in primaries if r.get("decision") == "exclude"}
    needs_adjudication = len(votes) > 1 or (stage == "full_text" and votes == {"exclude"} and len(primary_reasons) > 1)
    if not needs_adjudication:
        final = next(iter(votes))
        if final not in DECISIONS:
            return "blocked_invalid_decision", {k: v for k, v in fields.items() if k != "_dual_reviewed"}
        fields.update(final_decision=final, resolved_by="dual_review_agreement")
        if final == "exclude":
            ordered = sorted(primary_reasons, key=order)
            fields["exclusion_reason"] = ordered[0] if len(primary_reasons) == 1 else None
            fields["exclusion_reasons_recorded"] = ordered
        return final, fields
    adjudicator_votes = {(r.get("decision"), r.get("exclusion_reason")) for r in adjudicators}
    if not adjudicators:
        return ("conflict_requires_adjudication" if len(votes) > 1
                else "exclusion_reason_conflict_requires_adjudication"), fields
    if len({r.get("reviewer_key") for r in adjudicators}) != len(adjudicators) or len(adjudicator_votes) != 1:
        return "blocked_adjudicators_disagree", fields
    final, reason = adjudicator_votes.pop()
    if final not in DECISIONS:
        return "blocked_invalid_decision", {k: v for k, v in fields.items() if k != "_dual_reviewed"}
    fields.update(final_decision=final, exclusion_reason=reason, resolved_by="third_reviewer_adjudication",
                  adjudicator_id=adjudicators[0].get("reviewer_id"))
    return final, fields


def verify_screening_stage(screen: dict[str, Any]) -> list[str]:
    """Re-derive every record's status from its recorded decisions; return mismatches (empty = consistent).

    Screening output is plain JSON that can be edited between ``screen_stage`` and
    PRISMA/export. Statuses are therefore never trusted as given: each one must
    follow from that row's ``decisions`` under the same dual-review rule, and the
    stage's ``counts``/``eligible_record_ids`` must agree with the rows.
    """
    errors: list[str] = []
    if not isinstance(screen, dict):
        return ["screening stage is not an object"]
    stage = screen.get("stage")
    if stage not in SCREENING_STAGES:
        return [f"screening stage name {stage!r} is not one of {SCREENING_STAGES}"]
    rows = screen.get("records")
    if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
        return [f"{stage}: records must be a list of objects"]
    ids = [str(r.get("record_id")) for r in rows]
    if len(ids) != len(set(ids)):
        errors.append(f"{stage}: a record appears more than once")
    if sorted(ids) != sorted(map(str, screen.get("eligible_record_ids") or [])):
        errors.append(f"{stage}: screening rows do not cover exactly the eligible records")
    invalid_records = {str(r.get("record_id")) for r in screen.get("invalid_decisions") or []
                       if isinstance(r, dict) and r.get("record_id") is not None}
    counts = {"include": 0, "exclude": 0, "not_retrieved": 0, "pending": 0}
    for row in rows:
        rid, recorded = str(row.get("record_id")), row.get("status")
        decisions = row.get("decisions")
        if not isinstance(decisions, list) or any(not isinstance(d, dict) for d in decisions):
            errors.append(f"{stage}: record {rid} has no decision list")
            continue
        if any(d.get("role") not in {"primary", "adjudicator"} for d in decisions):
            errors.append(f"{stage}: record {rid} has a decision with an invalid role")
            continue
        if recorded == "not_retrieved":
            if stage != "full_text" or decisions or not str(row.get("not_retrieved_reason") or "").strip():
                errors.append(f"{stage}: record {rid} is marked not_retrieved without a full-text "
                              "not-retrieved report and reason (or with screening decisions)")
            counts["not_retrieved"] += 1
            continue
        derived, fields = _resolve_screening_status(decisions, stage, blocked_invalid=rid in invalid_records,
                                                    reasons=None)
        fields.pop("_dual_reviewed", None)
        if recorded != derived:
            errors.append(f"{stage}: record {rid} has status {recorded!r} but its {len(decisions)} recorded "
                          f"decision(s) resolve to {derived!r}")
        else:
            for key in ("final_decision", "exclusion_reason", "resolved_by", "adjudicator_id"):
                if row.get(key) != fields.get(key):
                    errors.append(f"{stage}: record {rid} field {key!r} does not follow from its decisions")
                    break
            else:
                if "exclusion_reasons_recorded" in fields and \
                        sorted(map(str, row.get("exclusion_reasons_recorded") or [])) != sorted(map(str, fields["exclusion_reasons_recorded"])):
                    errors.append(f"{stage}: record {rid} exclusion reasons do not follow from its decisions")
        counts[derived if derived in {"include", "exclude"} else "pending"] += 1
    if screen.get("counts") != counts:
        errors.append(f"{stage}: stage counts {screen.get('counts')!r} do not match counts re-derived from "
                      f"decisions {counts!r}")
    return errors


def _require_consistent_screening(*stages: dict[str, Any] | None) -> None:
    errors = [e for stage in stages if stage is not None for e in verify_screening_stage(stage)]
    if errors:
        shown = "; ".join(errors[:5]) + (f"; ... (+{len(errors) - 5} more)" if len(errors) > 5 else "")
        raise SystematicReviewError("screening results are not consistent with recorded reviewer decisions "
                                    "(statuses are re-derived, never trusted as given): " + shown)


def screen_stage(protocol_record: dict[str, Any], stage: str, eligible_record_ids: list[str],
                 decisions: list[dict[str, Any]], reviewers: dict[str, dict[str, Any]], *,
                 not_retrieved: dict[str, str] | None = None) -> dict[str, Any]:
    """Resolve one screening stage under dual review; never silently resolves or drops a record."""
    if stage not in SCREENING_STAGES:
        raise SystematicReviewError(f"stage must be one of {SCREENING_STAGES}")
    active = _require_verified_protocol(protocol_record)
    registry = validate_reviewer_registry(reviewers)
    if not isinstance(eligible_record_ids, list) or len(set(map(str, eligible_record_ids))) != len(eligible_record_ids):
        raise SystematicReviewError("eligible_record_ids must be a list of unique record ids")
    if any(not isinstance(rid, str) or not rid.strip() for rid in eligible_record_ids):
        raise SystematicReviewError("record ids must be non-empty strings (as assigned by deduplicate_records)")
    if not isinstance(decisions, list):
        raise SystematicReviewError("decisions must be a list")
    not_retrieved = dict(not_retrieved or {})
    if not_retrieved and stage != "full_text":
        raise SystematicReviewError("not_retrieved applies only to the full_text stage")
    eligible = set(eligible_record_ids)
    stray = sorted(set(not_retrieved) - eligible)
    if stray:
        raise SystematicReviewError(f"not_retrieved references records not eligible for full text: {stray}")
    if any(not str(reason or "").strip() for reason in not_retrieved.values()):
        raise SystematicReviewError("every not-retrieved report needs a reason")
    reasons = list(active["content"]["exclusion_criteria"])
    canonical_reason = {_norm_text(r): r for r in reasons}
    by_record: dict[str, list[dict[str, Any]]] = {rid: [] for rid in eligible_record_ids}
    invalid = []
    for position, row in enumerate(decisions):
        if not isinstance(row, dict):
            invalid.append({"decision_index": position, "record_id": None, "error": "decision_not_object"}); continue
        error = _decision_error(row, registry, reasons=reasons, protocol_sha256=active["content_sha256"],
                                eligible=eligible, not_retrieved=set(not_retrieved))
        rid = str(row.get("record_id") or "")
        if error:
            invalid.append({"decision_index": position, "record_id": rid or None, "error": error,
                            "reviewer_id": row.get("reviewer_id")})
            continue
        reviewer = registry[_norm_id(row["reviewer_id"])]
        decision = str(row["decision"]).strip().lower()
        by_record[rid].append({"decision_index": position, "reviewer_key": _norm_id(row["reviewer_id"]),
                               "reviewer_id": reviewer["reviewer_id"], "reviewer_type": reviewer["type"],
                               "ai_model": reviewer["model"], "role": row.get("role", "primary"), "decision": decision,
                               "exclusion_reason": canonical_reason.get(_norm_text(row.get("exclusion_reason"))) if decision == "exclude" else None,
                               "adjudication_reason": row.get("adjudication_reason")})
    invalid_records = {row["record_id"] for row in invalid if row["record_id"] in eligible}
    out_rows = []
    counts = {"include": 0, "exclude": 0, "not_retrieved": 0, "pending": 0}
    agreement_input = []
    for rid in sorted(eligible_record_ids):
        rows = by_record[rid]
        primaries = [r for r in rows if r["role"] == "primary"]
        adjudicators = [r for r in rows if r["role"] == "adjudicator"]
        base = {"record_id": rid, "stage": stage, "decisions": rows,
                "ai_decision_count": sum(r["reviewer_type"] == "ai" for r in rows),
                "final_decision": None, "exclusion_reason": None, "resolved_by": None}
        if rid in not_retrieved:
            status = "not_retrieved"
            base.update(status=status, not_retrieved_reason=str(not_retrieved[rid]).strip())
            counts["not_retrieved"] += 1
            out_rows.append(base); continue
        status, resolution = _resolve_screening_status(rows, stage, blocked_invalid=rid in invalid_records,
                                                       reasons=reasons)
        base.update(resolution)
        if resolution.get("_dual_reviewed"):
            for r in primaries:
                agreement_input.append({"case_id": rid, "reviewer_id": r["reviewer_key"], "label": r["decision"]})
        base.pop("_dual_reviewed", None)
        base["status"] = status
        if status in {"include", "exclude"}:
            counts[status] += 1
        else:
            counts["pending"] += 1
        out_rows.append(base)
    agreement = adjudicate_reviewer_labels(agreement_input)["reviewer_agreement"] if agreement_input else None
    return {"schema_version": WORKFLOW_SCHEMA_VERSION, "stage": stage,
            "protocol_version": active["version"], "protocol_sha256": active["content_sha256"],
            "eligible_record_ids": sorted(eligible_record_ids), "records": out_rows, "counts": counts,
            "invalid_decisions": invalid, "reviewer_agreement": agreement,
            "ai_decision_count": sum(r["ai_decision_count"] for r in out_rows),
            "ai_label": "AI decisions are labelled reviewer_type='ai', never count as the human reviewer and cannot adjudicate.",
            "release_ready": counts["pending"] == 0 and not invalid,
            "rule": "Two distinct primary reviewers (at least one human) are required; disagreements need a distinct human adjudicator with a rationale."}


def included_record_ids(screen: dict[str, Any]) -> list[str]:
    return sorted(r["record_id"] for r in screen.get("records", []) if r.get("status") == "include")


# ----------------------------- extraction ----------------------------------

EXTRACTION_FIELD_TYPES = frozenset({"text", "number", "integer", "boolean", "category"})


def validate_extraction_schema(schema: dict[str, Any]) -> dict[str, Any]:
    fields = schema.get("fields") if isinstance(schema, dict) else None
    if not isinstance(fields, list) or not fields:
        raise SystematicReviewError("extraction schema needs a non-empty 'fields' list")
    normalized, names = [], set()
    for field in fields:
        if not isinstance(field, dict) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", str(field.get("name") or "")):
            raise SystematicReviewError("each field needs a snake_case name")
        if field["name"] in names or field["name"] in {"record_id", "extractor_id"}:
            raise SystematicReviewError(f"duplicate or reserved field name {field['name']!r}")
        ftype = field.get("type", "text")
        if ftype not in EXTRACTION_FIELD_TYPES:
            raise SystematicReviewError(f"field {field['name']!r} has unsupported type {ftype!r}")
        categories = field.get("categories")
        if ftype == "category" and (not isinstance(categories, list) or not categories):
            raise SystematicReviewError(f"category field {field['name']!r} needs categories")
        names.add(field["name"])
        normalized.append({"name": field["name"], "type": ftype, "required": field.get("required", True) is True,
                           "categories": list(categories) if ftype == "category" else None})
    body = {"fields": normalized}
    return {**body, "schema_sha256": _h(body)}


def _value_error(field: dict[str, Any], value: Any) -> str | None:
    t = field["type"]
    if t == "text" and (not isinstance(value, str) or not value.strip()):
        return "value_not_text"
    if t == "number" and (isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or value in (float("inf"), float("-inf"))):
        return "value_not_number"
    if t == "integer" and (isinstance(value, bool) or not isinstance(value, int)):
        return "value_not_integer"
    if t == "boolean" and not isinstance(value, bool):
        return "value_not_boolean"
    if t == "category" and value not in field["categories"]:
        return "value_not_in_categories"
    return None


def _validate_cell(field: dict[str, Any], cell: Any, evidence_by_id: dict[str, dict[str, Any]]) -> tuple[dict[str, Any] | None, str | None]:
    if not isinstance(cell, dict):
        return None, "cell_not_object"
    if cell.get("not_reported") is True:
        if cell.get("value") is not None:
            return None, "not_reported_cell_has_value"
        return {"not_reported": True, "value": None}, None
    error = _value_error(field, cell.get("value"))
    if error:
        return None, error
    claim = {k: cell.get(k) for k in ("evidence_id", "doi", "exact_quote", "source_sha256", "page", "section",
                                         "char_start", "char_end")}
    if claim["exact_quote"] is None and isinstance(cell.get("quote"), str):
        claim["exact_quote"] = cell["quote"]
    source = evidence_by_id.get(str(claim.get("evidence_id") or ""))
    if source and isinstance(claim["exact_quote"], str) and claim["char_start"] is None and claim["char_end"] is None:
        text = str(source.get("text") or source.get("passage") or "")
        if claim["exact_quote"] and text.count(claim["exact_quote"]) == 1:
            claim["char_start"] = text.find(claim["exact_quote"])
            claim["char_end"] = claim["char_start"] + len(claim["exact_quote"])
        elif claim["exact_quote"] and text.count(claim["exact_quote"]) > 1:
            return None, "quote_ambiguous_character_offsets_required"
    check = validate_claim_provenance(claim, evidence_by_id, full_text_available=True, analysis_scope="full_text")
    if not check["valid"]:
        return None, "provenance:" + check["reason"]
    return {"value": cell["value"], **claim}, None


def extract_records(schema: dict[str, Any], rows: list[dict[str, Any]], evidence_by_id: dict[str, dict[str, Any]],
                    reviewers: dict[str, dict[str, Any]], *, included_ids: list[str]) -> dict[str, Any]:
    """Validate extraction rows against the schema; every cell needs verified quote/page/section provenance."""
    normalized = validate_extraction_schema(schema)
    registry = validate_reviewer_registry(reviewers)
    fields = {f["name"]: f for f in normalized["fields"]}
    included = set(included_ids)
    cells, rejected = {}, []
    seen = set()
    for index, row in enumerate(rows if isinstance(rows, list) else []):
        if not isinstance(row, dict):
            rejected.append({"row_index": index, "reason": "row_not_object"}); continue
        rid = str(row.get("record_id") or "")
        reviewer = registry.get(_norm_id(row.get("extractor_id")))
        if rid not in included:
            rejected.append({"row_index": index, "record_id": rid or None, "reason": "record_not_included_in_review"}); continue
        if reviewer is None:
            rejected.append({"row_index": index, "record_id": rid, "reason": "unregistered_extractor"}); continue
        if reviewer["type"] == "human" and any(row.get(k) for k in _AI_PROVENANCE_KEYS):
            rejected.append({"row_index": index, "record_id": rid, "reason": "ai_provenance_on_human_extraction"}); continue
        if rid in seen:
            rejected.append({"row_index": index, "record_id": rid, "reason": "duplicate_extraction_row_use_correction_trail"}); continue
        seen.add(rid)
        row_cells = row.get("cells") if isinstance(row.get("cells"), dict) else {}
        for name in sorted(set(row_cells) - set(fields)):
            rejected.append({"row_index": index, "record_id": rid, "field": name, "reason": "field_not_in_schema"})
        for name, field in fields.items():
            if name not in row_cells:
                continue
            value, error = _validate_cell(field, row_cells[name], evidence_by_id)
            if error:
                rejected.append({"row_index": index, "record_id": rid, "field": name, "reason": error})
                continue
            cells[f"{rid}::{name}"] = {"record_id": rid, "field": name, "cell": value,
                                       "extractor_id": reviewer["reviewer_id"], "extractor_type": reviewer["type"],
                                       "ai_model": reviewer["model"], "human_verified": reviewer["type"] == "human"}
    result = {"schema": normalized, "cells": dict(sorted(cells.items())), "rejected": rejected,
              "corrections": [], "included_record_ids": sorted(included)}
    return _extraction_status(result)


def _extraction_status(result: dict[str, Any]) -> dict[str, Any]:
    missing = []
    for rid in result["included_record_ids"]:
        for field in result["schema"]["fields"]:
            if field["required"] and f"{rid}::{field['name']}" not in result["cells"]:
                missing.append({"record_id": rid, "field": field["name"]})
    unverified = sorted(k for k, v in result["cells"].items() if not v["human_verified"])
    result["missing_required_cells"] = missing
    result["unverified_ai_cells"] = unverified
    result["release_ready"] = not missing and not unverified and not result["rejected"]
    return result


def correct_extraction_cell(extraction: dict[str, Any], record_id: str, field: str, *, action: str,
                            reviewer_id: str, reviewers: dict[str, dict[str, Any]], reason: str,
                            corrected_at: str, evidence_by_id: dict[str, dict[str, Any]] | None = None,
                            new_cell: dict[str, Any] | None = None) -> dict[str, Any]:
    """Human confirm/correct with an append-only trail; prior values are kept, never overwritten silently."""
    registry = validate_reviewer_registry(reviewers)
    reviewer = registry.get(_norm_id(reviewer_id))
    if reviewer is None or reviewer["type"] != "human":
        raise SystematicReviewError("extraction corrections require a registered human reviewer")
    if action not in {"confirm", "correct"}:
        raise SystematicReviewError("action must be confirm or correct")
    if not str(reason or "").strip() or not _valid_timestamp(corrected_at):
        raise SystematicReviewError("a correction needs a reason and a timezone-aware timestamp")
    fields = {f["name"]: f for f in extraction["schema"]["fields"]}
    if field not in fields or record_id not in extraction["included_record_ids"]:
        raise SystematicReviewError("unknown record or field")
    key = f"{record_id}::{field}"
    result = _copy.deepcopy(extraction)
    before = result["cells"].get(key)
    if action == "confirm":
        if before is None:
            raise SystematicReviewError("cannot confirm a cell that does not exist")
        after = {**before, "human_verified": True, "verified_by": reviewer["reviewer_id"]}
    else:
        value, error = _validate_cell(fields[field], new_cell, evidence_by_id or {})
        if error:
            raise SystematicReviewError("corrected cell rejected: " + error)
        after = {"record_id": record_id, "field": field, "cell": value, "extractor_id": reviewer["reviewer_id"],
                 "extractor_type": "human", "ai_model": None, "human_verified": True,
                 "verified_by": reviewer["reviewer_id"]}
    result["cells"][key] = after
    result["corrections"].append({"sequence": len(result["corrections"]) + 1, "record_id": record_id, "field": field,
                                  "action": action, "reviewer_id": reviewer["reviewer_id"], "reason": str(reason).strip(),
                                  "corrected_at": corrected_at, "before": before,
                                  "before_sha256": _h(before) if before is not None else None,
                                  "after_sha256": _h(after)})
    result["cells"] = dict(sorted(result["cells"].items()))
    return _extraction_status(result)


# ----------------------------- PRISMA 2020 ---------------------------------

def build_prisma_2020_flow(dedup: dict[str, Any], title_abstract: dict[str, Any] | None,
                           full_text: dict[str, Any] | None = None) -> dict[str, Any]:
    """Derive PRISMA 2020 counts from a per-input-record ledger; every record has exactly one disposition."""
    log = dedup.get("dedup_log")
    if not isinstance(log, list) or len(log) != dedup.get("identified"):
        raise SystematicReviewError("dedup result lacks a complete per-record log")
    retained = sorted(r["record_id"] for r in dedup["records"])
    ta_rows = {r["record_id"]: r for r in (title_abstract or {}).get("records", [])}
    if title_abstract is not None and sorted(title_abstract.get("eligible_record_ids", [])) != retained:
        raise SystematicReviewError("title/abstract screening does not cover exactly the deduplicated records")
    _require_consistent_screening(title_abstract)
    ta_included = sorted(rid for rid, r in ta_rows.items() if r["status"] == "include")
    ft_rows = {r["record_id"]: r for r in (full_text or {}).get("records", [])}
    if full_text is not None:
        if title_abstract is None:
            raise SystematicReviewError("full-text screening requires a title/abstract stage")
        if sorted(full_text.get("eligible_record_ids", [])) != ta_included:
            raise SystematicReviewError("full-text screening does not cover exactly the title/abstract inclusions")
        if full_text.get("protocol_sha256") != title_abstract.get("protocol_sha256"):
            raise SystematicReviewError("screening stages were run under different protocol versions")
    # Never trust a stored status: each must re-derive from the row's recorded decisions.
    _require_consistent_screening(full_text)
    ledger = []
    for row in sorted(log, key=lambda r: r["input_index"]):
        rid = row["record_id"]
        if row["disposition"] == "duplicate_removed":
            state = "duplicate_removed"
        elif title_abstract is None or ta_rows.get(rid, {}).get("status") not in {"include", "exclude"}:
            state = "pending_title_abstract"
        elif ta_rows[rid]["status"] == "exclude":
            state = "excluded_title_abstract"
        elif full_text is None:
            state = "pending_full_text"
        else:
            status = ft_rows.get(rid, {}).get("status")
            state = {"include": "included", "exclude": "excluded_full_text",
                     "not_retrieved": "report_not_retrieved"}.get(status, "pending_full_text")
        entry = {"input_index": row["input_index"], "record_id": rid, "state": state, "source": row.get("source")}
        if state == "excluded_full_text":
            entry["exclusion_reason"] = ft_rows[rid].get("exclusion_reason")
        ledger.append(entry)
    retained_ledger = [e for e in ledger if e["state"] != "duplicate_removed"]
    state_count = {s: sum(e["state"] == s for e in retained_ledger) for s in (
        "pending_title_abstract", "excluded_title_abstract", "pending_full_text",
        "excluded_full_text", "report_not_retrieved", "included")}
    by_source: dict[str, int] = {}
    for row in log:
        key = str(row.get("source") or "unspecified")
        by_source[key] = by_source.get(key, 0) + 1
    reasons: dict[str, int] = {}
    for e in retained_ledger:
        if e["state"] == "excluded_full_text":
            reasons[e["exclusion_reason"] or "unspecified"] = reasons.get(e["exclusion_reason"] or "unspecified", 0) + 1
    included_records = [r for r in dedup["records"] if r["record_id"] in ft_rows and ft_rows[r["record_id"]]["status"] == "include"]
    studies = sorted({str(r.get("study_id") or r["record_id"]) for r in included_records})
    identified = len(log)
    duplicates_removed = sum(r["disposition"] == "duplicate_removed" for r in log)
    screened = len(retained)
    excluded_ta = state_count["excluded_title_abstract"]
    sought = len(ta_included)
    not_retrieved = state_count["report_not_retrieved"]
    assessed = sought - not_retrieved - (state_count["pending_full_text"] if full_text is not None else sought)
    counts = {"identified": identified, "identified_by_source": dict(sorted(by_source.items())),
              "duplicates_removed": duplicates_removed, "records_screened": screened,
              "records_excluded": excluded_ta, "records_pending_title_abstract": state_count["pending_title_abstract"],
              "reports_sought": sought, "reports_not_retrieved": not_retrieved,
              "reports_pending_full_text": state_count["pending_full_text"],
              "reports_assessed": max(assessed, 0), "reports_excluded": state_count["excluded_full_text"],
              "reports_excluded_by_reason": dict(sorted(reasons.items())),
              "reports_of_included_studies": state_count["included"], "studies_included": len(studies)}
    errors = []
    terminal = duplicates_removed + sum(state_count.values())
    if terminal != identified:
        errors.append("ledger_total_does_not_equal_identified")
    if sum(by_source.values()) != identified:
        errors.append("source_counts_do_not_sum_to_identified")
    if screened != identified - duplicates_removed:
        errors.append("screened_not_identified_minus_duplicates")
    if screened != excluded_ta + state_count["pending_title_abstract"] + sought:
        errors.append("screening_counts_do_not_reconcile")
    if sum(reasons.values()) != counts["reports_excluded"]:
        errors.append("exclusion_reasons_do_not_sum")
    blockers = []
    pending_dups = [p for p in dedup.get("uncertain_duplicates", []) if p.get("status") == "pending_human_decision"]
    if pending_dups:
        blockers.append(f"uncertain_duplicates_pending_human_decision:{len(pending_dups)}")
    for name in ("pending_title_abstract", "pending_full_text"):
        if state_count[name]:
            blockers.append(f"{name}:{state_count[name]}")
    if full_text is None:
        blockers.append("full_text_stage_not_run")
    if "unspecified" in reasons:
        blockers.append("full_text_exclusion_without_single_reason")
    complete = not blockers and not errors
    arithmetic = None
    if complete:
        arithmetic = prisma_flow(identified=identified, duplicates_removed=duplicates_removed,
                                 records_screened=screened, records_excluded=excluded_ta, reports_sought=sought,
                                 reports_not_retrieved=not_retrieved, reports_assessed=counts["reports_assessed"],
                                 reports_excluded=counts["reports_excluded"],
                                 studies_included=counts["reports_of_included_studies"])
        if not arithmetic["valid"]:
            errors.extend(arithmetic["errors"])
            complete = False
    return {"schema_version": WORKFLOW_SCHEMA_VERSION, "format": "prisma_2020_flow_counts",
            "counts": counts, "ledger": ledger, "reconciled": not errors, "errors": errors,
            "complete": complete, "blockers": blockers, "arithmetic_check": arithmetic,
            "notes": ["Every identified record appears exactly once in the ledger with one disposition.",
                      "Reports and studies are counted separately; study_id collates multiple reports of one study.",
                      "Counts are workflow accounting, not an official PRISMA compliance certificate."]}


# ----------------------------- export --------------------------------------

def _csv_safe(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        value = _cjson(_strip_secret_keys(value))
    text = _redact_text(str(value))
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        text = "'" + text
    return text


def _to_csv(header: list[str], rows: list[list[Any]]) -> str:
    buffer = _io.StringIO()
    writer = _csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow([_csv_safe(v) for v in row])
    return buffer.getvalue()


def export_systematic_review(*, protocol_record: dict[str, Any], dedup: dict[str, Any],
                             title_abstract: dict[str, Any] | None, full_text: dict[str, Any] | None,
                             extraction: dict[str, Any] | None, code_revision: str | None = None,
                             software_versions: dict[str, Any] | None = None) -> dict[str, Any]:
    """Deterministic JSON + CSV export with a content-addressed run manifest. Fails closed."""
    check = verify_protocol_record(protocol_record)
    if not check["valid"]:
        raise SystematicReviewError("cannot export: protocol " + check["reason"])
    for stage in (title_abstract, full_text):
        if stage is not None and stage.get("protocol_sha256") != check["active_sha256"]:
            raise SystematicReviewError("cannot export: screening was not run under the active protocol version")
    try:
        _require_consistent_screening(title_abstract, full_text)
    except SystematicReviewError as exc:
        raise SystematicReviewError("cannot export: " + str(exc)) from None
    prisma = build_prisma_2020_flow(dedup, title_abstract, full_text)
    if not prisma["reconciled"]:
        raise SystematicReviewError("cannot export: PRISMA counts do not reconcile: " + ", ".join(prisma["errors"]))
    if extraction is not None and full_text is not None and \
            sorted(extraction["included_record_ids"]) != included_record_ids(full_text):
        raise SystematicReviewError("cannot export: extraction does not cover exactly the included records")
    screening_rows = []
    for stage in (title_abstract, full_text):
        for record in (stage or {}).get("records", []):
            for d in record["decisions"]:
                screening_rows.append([stage["stage"], record["record_id"], d["reviewer_id"], d["reviewer_type"],
                                       d["ai_model"], d["role"], d["decision"], d["exclusion_reason"],
                                       d["adjudication_reason"], record["status"]])
    extraction_rows = []
    for cell in ((extraction or {}).get("cells") or {}).values():
        c = cell["cell"]
        extraction_rows.append([cell["record_id"], cell["field"], c.get("value"), c.get("not_reported", False),
                                c.get("exact_quote"), c.get("page"), c.get("section"), c.get("evidence_id"),
                                cell["extractor_id"], cell["extractor_type"], cell["human_verified"]])
    csv_files = {
        "dedup_log.csv": _to_csv(["input_index", "record_id", "disposition", "retained_index", "source",
                                  "normalized_doi", "normalized_title", "year", "content_sha256"],
                                 [[r["input_index"], r["record_id"], r["disposition"], r["retained_index"], r.get("source"),
                                   r["normalized_doi"], r["normalized_title"], r["year"], r["content_sha256"]]
                                  for r in sorted(dedup["dedup_log"], key=lambda r: r["input_index"])]),
        "uncertain_duplicates.csv": _to_csv(["pair_id", "record_id_a", "record_id_b", "reasons", "status"],
                                            [[p["pair_id"], p["record_ids"][0], p["record_ids"][1], ";".join(p["reasons"]), p["status"]]
                                             for p in dedup.get("uncertain_duplicates", [])]),
        "screening_decisions.csv": _to_csv(["stage", "record_id", "reviewer_id", "reviewer_type", "ai_model", "role",
                                            "decision", "exclusion_reason", "adjudication_reason", "record_status"],
                                           sorted(screening_rows, key=lambda r: [str(x) for x in r])),
        "extraction.csv": _to_csv(["record_id", "field", "value", "not_reported", "quote", "page", "section",
                                   "evidence_id", "extractor_id", "extractor_type", "human_verified"],
                                  sorted(extraction_rows, key=lambda r: (r[0], r[1]))),
        "prisma_ledger.csv": _to_csv(["input_index", "record_id", "state", "source", "exclusion_reason"],
                                     [[e["input_index"], e["record_id"], e["state"], e.get("source"), e.get("exclusion_reason")]
                                      for e in prisma["ledger"]]),
        "prisma_counts.csv": _to_csv(["count", "value"],
                                     [[k, v] for k, v in sorted(prisma["counts"].items()) if not isinstance(v, dict)]
                                     + [[f"identified_by_source:{k}", v] for k, v in prisma["counts"]["identified_by_source"].items()]
                                     + [[f"reports_excluded_by_reason:{k}", v] for k, v in prisma["counts"]["reports_excluded_by_reason"].items()]),
    }
    payload = {"schema_version": WORKFLOW_SCHEMA_VERSION, "protocol": protocol_record,
               "protocol_verification": check, "deduplication": dedup, "title_abstract_screening": title_abstract,
               "full_text_screening": full_text, "extraction": extraction, "prisma_2020": prisma}
    # Credential-named keys are dropped and secret-shaped values (URL userinfo, access_token=,
    # JWTs, provider tokens) are scrubbed by the shared helper before anything is serialised.
    payload = _strip_secret_keys(payload)
    json_text = _cjson(payload)
    file_hashes = {name: _h(text) for name, text in sorted(csv_files.items())}
    file_hashes["review.json"] = _h(json_text)
    manifest = build_reproducibility_manifest(
        research_question=str(protocol_record["versions"][-1]["content"]["review_question"]),
        papers=dedup["records"], parameters={"protocol_sha256": check["active_sha256"],
                                             "protocol_version": check["active_version"],
                                             "export_file_sha256": file_hashes,
                                             "prisma_complete": prisma["complete"]},
        software_versions=software_versions, code_revision=code_revision)
    verification = verify_reproducibility_manifest(manifest)
    if not verification["valid"]:  # pragma: no cover - defensive
        raise SystematicReviewError("run manifest failed self-verification")
    status = "complete" if prisma["complete"] and (extraction is None or extraction["release_ready"]) else "in_progress"
    return {"status": status, "json": payload, "json_text": json_text, "csv": csv_files,
            "file_sha256": file_hashes, "manifest": manifest,
            "limitations": ["Export reproduces recorded workflow decisions; it does not validate eligibility judgments.",
                            "Manifest generated_at is excluded from the content digest."]}
