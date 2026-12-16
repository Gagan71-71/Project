"""Structured, repeatable synthesis for an investigation (M2 journey step 7, gate G8).

:func:`build_synthesis` turns claim-verification results (preferably the audit
records from :mod:`claim_audit`) and optional document-ingestion records into a
synthesis with five separate sections:

``observed_facts``
    Verbatim statements found in the sources (verified quotes), with the claim
    part they bear on. These are what the sources *say*, not findings.
``interpretations``
    The automated outcome for each claim part that evidence took a position on
    (supported, partially supported, contradicted, conflicting), with the
    reasons and citations behind it. Advisory, not a scientific conclusion.
``uncertainty``
    Parts whose support was restricted or that evidence did not settle, with the
    restrictions that capped them.
``contradictory_evidence``
    Parts where sources disagree or a source contradicts the claim, with both
    sides cited, plus verifier positions the deterministic checks overrode.
``missing_evidence``
    Parts nobody could check, evidence excluded by eligibility (with reasons),
    snippets kept as context only, and document pages with no usable text.

Every item carries ``citations`` (source id, identifier, locator, quote,
provenance digests) or, where nothing could be cited, the identifiers of what
was missing. ``run_metadata`` records a configuration digest, software and
policy versions, and input digests (question, claims, evidence sets,
documents), plus the digest of a reproducibility manifest built with
:func:`scientific_assurance.build_reproducibility_manifest`.

``content_sha256`` covers the sections only, so the same frozen inputs and
configuration give the same digest; :func:`compare_syntheses` reports whether
two syntheses are comparable and explains every difference by input, config or
version change, or flags it as unexplained.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
from typing import Any, Callable, Iterable
import json

from . import __version__ as PACKAGE_VERSION
from .claim_audit import AUDIT_SCHEMA, verify_audit_record
from .scientific_assurance import build_reproducibility_manifest

SYNTHESIS_SCHEMA = "formidable-investigation-synthesis"
SYNTHESIS_SCHEMA_VERSION = 1
SECTIONS = ("observed_facts", "interpretations", "uncertainty", "contradictory_evidence", "missing_evidence")
_POSITION = {"supported", "partially_supported", "contradicted", "conflicting"}
_UNCERTAIN = {"partially_supported", "insufficient_evidence", "conflicting"}


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(value: Any) -> str:
    return sha256((value if isinstance(value, str) else _canonical(value)).encode("utf-8")).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _with_id(item: dict[str, Any]) -> dict[str, Any]:
    return {"item_id": _digest(item)[:16], **item}


def _citation(ref: dict[str, Any]) -> dict[str, Any]:
    return {k: ref.get(k) for k in ("source_id", "identifier", "source_class", "text_scope", "locator", "quote",
                                    "quote_verified", "provenance")}


def _normalise_input(entry: dict[str, Any]) -> dict[str, Any]:
    """Accept an audit record or a bare verify_claim_checked output."""
    if not isinstance(entry, dict):
        raise TypeError("claim results must be mappings")
    if entry.get("schema") == AUDIT_SCHEMA:
        check = verify_audit_record(entry)
        if not check["valid"]:
            raise ValueError(f"claim audit record failed its check: {check['reason']}")
        return {"output": entry["output"], "claim_sha256": entry["claim_input"]["sha256"],
                "evidence_set_sha256": entry["evidence_set"]["set_sha256"], "audit_sha256": entry["record_sha256"],
                "config": entry["config"], "evidence_rows": entry["evidence_set"]["rows"]}
    if "atomic_claims" not in entry or "claim" not in entry:
        raise ValueError("claim result is neither an audit record nor a verification output")
    config = {"check_policy_version": entry.get("check_policy_version"),
              "eligibility_policy": entry.get("eligibility_policy"),
              "verifier": {k: v for k, v in (entry.get("verifier") or {}).items() if k != "status"} or None}
    return {"output": entry, "claim_sha256": _digest(entry["claim"]), "evidence_set_sha256": None,
            "audit_sha256": None, "config": config, "evidence_rows": []}


def _restrictions(part: dict[str, Any]) -> list[str]:
    out = set()
    for j in part.get("judgments", []):
        out.update(r for r in j.get("restrictions", []) if r not in {"capped_by_deterministic_check",
                                                                    "overridden_by_deterministic_check"})
    return sorted(out)


def _sections(inputs: list[dict[str, Any]], documents: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    sections: dict[str, list[dict[str, Any]]] = {name: [] for name in SECTIONS}
    seen_facts: set[tuple[str, str]] = set()
    for entry in inputs:
        out = entry["output"]
        rows = {str(r.get("evidence_id")): r for r in entry["evidence_rows"]}
        verifier_status = (out.get("verifier") or {}).get("status")
        for part in out.get("atomic_claims", []):
            support = [_citation(r) for r in part.get("supporting_evidence", [])]
            contra = [_citation(r) for r in part.get("contradicting_evidence", [])]
            for relation, refs in (("supports", support), ("contradicts", contra)):
                for ref in refs:
                    key = (str(ref["source_id"]), str(ref.get("quote") or ""))
                    if ref.get("quote_verified") and ref.get("quote") and key not in seen_facts:
                        seen_facts.add(key)
                        sections["observed_facts"].append(_with_id({
                            "kind": "verbatim_source_statement", "statement": ref["quote"],
                            "claim_part": part["text"], "relation_to_claim_part": relation, "citations": [ref]}))
            outcome = part["outcome"]
            if outcome in _POSITION:
                sections["interpretations"].append(_with_id({
                    "claim": out["claim"], "claim_part": part["text"], "outcome": outcome,
                    "outcome_label": part.get("outcome_label"), "reasons": part.get("reasons", []),
                    "basis": "automated deterministic checks and verifier judgment; advisory, needs human review",
                    "citations": support + contra}))
            if outcome in _UNCERTAIN:
                sections["uncertainty"].append(_with_id({
                    "claim_part": part["text"], "outcome": outcome, "reasons": part.get("reasons", []),
                    "restrictions": _restrictions(part), "citations": support + contra}))
            disagreement = part.get("disagreement") or {}
            if outcome in {"contradicted", "conflicting"} or disagreement.get("overridden_positions"):
                sections["contradictory_evidence"].append(_with_id({
                    "claim_part": part["text"], "outcome": outcome,
                    "sources_disagree": bool(disagreement.get("sources_disagree")),
                    "supporting_citations": support, "contradicting_citations": contra,
                    "overridden_positions": disagreement.get("overridden_positions", []),
                    "citations": support + contra}))
            if outcome == "unverified":
                sections["missing_evidence"].append(_with_id({
                    "kind": "claim_part_not_checked", "claim_part": part["text"], "reasons": part.get("reasons", []),
                    "verifier_status": verifier_status, "citations": [],
                    "missing": "no eligible evidence was checked by an available verifier"}))
        for ex in out.get("excluded_evidence", []):
            row = rows.get(str(ex.get("evidence_id")), {})
            sections["missing_evidence"].append(_with_id({
                "kind": "evidence_excluded", "claim": out["claim"], "evidence_id": ex.get("evidence_id"),
                "reasons": ex.get("reasons") or [ex.get("reason")],
                "citations": [{"source_id": ex.get("evidence_id"),
                               "identifier": str(row.get("doi") or row.get("pmid") or row.get("url") or
                                                 row.get("paper_id") or "") or None}]}))
        for ctx in out.get("context_only_evidence", []):
            sections["missing_evidence"].append(_with_id({
                "kind": "context_only_snippet", "claim": out["claim"], "evidence_id": ctx.get("source_id"),
                "reasons": [ctx.get("reason")], "citations": [{"source_id": ctx.get("source_id")}]}))
    for doc in documents:
        for page in doc.get("pages", []):
            if page.get("text_status") not in {None, "extracted"}:
                sections["missing_evidence"].append(_with_id({
                    "kind": "document_page_without_usable_text", "document": doc.get("file_name"),
                    "reasons": [page.get("text_status"), "ocr:" + str(page.get("ocr_status"))],
                    "citations": [{"document_sha256": doc.get("document_sha256"),
                                   "locator": {"page": page.get("page")}}]}))
        if doc.get("status") not in {None, "ingested", "ingested_with_warnings"}:
            sections["missing_evidence"].append(_with_id({
                "kind": "document_not_ingested", "document": doc.get("file_name"),
                "reasons": [doc.get("status")] + list(doc.get("reasons", [])),
                "citations": [{"document_sha256": doc.get("document_sha256")}]}))
    return sections


def _versions(inputs: list[dict[str, Any]], documents: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "synthesis_schema_version": SYNTHESIS_SCHEMA_VERSION, "package_version": PACKAGE_VERSION,
        "check_policy_versions": sorted({str(e["config"].get("check_policy_version")) for e in inputs}),
        "eligibility_policy_versions": sorted({str((e["config"].get("eligibility_policy") or {}).get(
            "policy_version")) for e in inputs}),
        "ingestion_versions": sorted({str(d.get("ingestion_version")) for d in documents}),
    }


def build_synthesis(question: str, claim_results: Iterable[dict[str, Any]], *,
                    documents: Iterable[dict[str, Any]] | None = None, settings: dict[str, Any] | None = None,
                    clock: Callable[[], str] = _now) -> dict[str, Any]:
    """Build a sectioned, cited synthesis with run metadata for repeatability checks."""
    if not isinstance(question, str) or not question.strip():
        raise ValueError("a synthesis needs the investigation question")
    question = " ".join(question.split())
    inputs = [_normalise_input(e) for e in claim_results]
    docs = [d for d in (documents or []) if isinstance(d, dict)]
    sections = _sections(inputs, docs)
    config = {"settings": settings or {}, "claims": [e["config"] for e in inputs]}
    versions = _versions(inputs, docs)
    input_digests = {
        "question_sha256": _digest(question),
        "claims": [{"claim_sha256": e["claim_sha256"], "evidence_set_sha256": e["evidence_set_sha256"]}
                   for e in inputs],
        "documents": [{"document_sha256": d.get("document_sha256"), "record_sha256": d.get("record_sha256")}
                      for d in docs],
    }
    verifiers = [e["config"].get("verifier") for e in inputs if e["config"].get("verifier")]
    manifest = build_reproducibility_manifest(
        research_question=question, papers=[],
        evidence_rows=[r for e in inputs for r in e["evidence_rows"]],
        source_documents=[{"document_id": d.get("file_name"), "sha256": d.get("document_sha256")} for d in docs],
        model={"verifiers": verifiers}, parameters=config, software_versions=versions)
    run_metadata = {
        "config": config, "config_sha256": _digest(config), "versions": versions,
        "versions_sha256": _digest(versions), "inputs": input_digests, "inputs_sha256": _digest(input_digests),
        "reproducibility_manifest_sha256": manifest["manifest_sha256"],
        # Audit records include the recorded verifier outputs; they are upstream
        # results, not frozen inputs, so they are kept apart from inputs_sha256.
        "upstream_audit_records": [e["audit_sha256"] for e in inputs],
    }
    run_metadata["upstream_audit_records_sha256"] = _digest(run_metadata["upstream_audit_records"])
    synthesis = {
        "schema": SYNTHESIS_SCHEMA, "schema_version": SYNTHESIS_SCHEMA_VERSION, "question": question,
        "sections": sections, "counts": {k: len(v) for k, v in sections.items()},
        "content_sha256": _digest(sections), "run_metadata": run_metadata,
        "notes": ["Observed facts are verbatim source statements, not verified findings.",
                  "Interpretations are automated and advisory; human review is required before relying on them.",
                  "Missing evidence is not evidence of absence."],
    }
    synthesis["synthesis_sha256"] = _digest({k: synthesis[k] for k in ("schema", "schema_version", "question",
                                                                       "sections", "run_metadata")})
    synthesis["created_at"] = clock()
    return synthesis


def verify_synthesis(synthesis: Any) -> dict[str, Any]:
    """Recompute item ids and digests; any edit to a section or metadata invalidates the synthesis."""
    if not isinstance(synthesis, dict) or synthesis.get("schema") != SYNTHESIS_SCHEMA:
        return {"valid": False, "reason": "unsupported_schema"}
    try:
        sections, meta = synthesis["sections"], synthesis["run_metadata"]
        if set(sections) != set(SECTIONS):
            return {"valid": False, "reason": "sections_missing_or_extra"}
        for name in SECTIONS:
            for item in sections[name]:
                body = {k: v for k, v in item.items() if k != "item_id"}
                if _digest(body)[:16] != item.get("item_id"):
                    return {"valid": False, "reason": "item_digest_mismatch", "section": name}
                if "citations" not in item:
                    return {"valid": False, "reason": "item_without_citations", "section": name}
        if _digest(sections) != synthesis["content_sha256"]:
            return {"valid": False, "reason": "content_digest_mismatch"}
        for key, digest_key in (("config", "config_sha256"), ("versions", "versions_sha256"),
                                ("inputs", "inputs_sha256"), ("upstream_audit_records",
                                                              "upstream_audit_records_sha256")):
            if _digest(meta[key]) != meta[digest_key]:
                return {"valid": False, "reason": f"{key}_digest_mismatch"}
        whole = _digest({k: synthesis[k] for k in ("schema", "schema_version", "question", "sections",
                                                   "run_metadata")})
        if whole != synthesis["synthesis_sha256"]:
            return {"valid": False, "reason": "synthesis_digest_mismatch"}
    except (KeyError, TypeError, ValueError):
        return {"valid": False, "reason": "malformed_synthesis"}
    return {"valid": True, "reason": "digests_match", "content_sha256": synthesis["content_sha256"]}


def _flatten(value: Any, prefix: str = "") -> dict[str, Any]:
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            out.update(_flatten(v, f"{prefix}.{k}" if prefix else str(k)))
        return out
    if isinstance(value, list):
        out = {}
        for i, v in enumerate(value):
            out.update(_flatten(v, f"{prefix}[{i}]"))
        return out or {prefix: []}
    return {prefix: value}


def _changed_keys(a: Any, b: Any) -> list[str]:
    fa, fb = _flatten(a), _flatten(b)
    return sorted(k for k in set(fa) | set(fb) if fa.get(k, "<absent>") != fb.get(k, "<absent>"))


def compare_syntheses(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """Repeatability check (G8): are two syntheses comparable, identical, and are differences explained?"""
    for label, s in (("first", a), ("second", b)):
        check = verify_synthesis(s)
        if not check["valid"]:
            raise ValueError(f"{label} synthesis failed its check: {check['reason']}")
    ma, mb = a["run_metadata"], b["run_metadata"]
    same_inputs = ma["inputs_sha256"] == mb["inputs_sha256"]
    same_config = ma["config_sha256"] == mb["config_sha256"]
    same_versions = ma["versions_sha256"] == mb["versions_sha256"]
    identical = a["content_sha256"] == b["content_sha256"]
    explanations = []
    if not same_inputs:
        explanations.append({"cause": "inputs_changed", "changed": _changed_keys(ma["inputs"], mb["inputs"])})
    if not same_config:
        explanations.append({"cause": "configuration_changed", "changed": _changed_keys(ma["config"], mb["config"])})
    if not same_versions:
        explanations.append({"cause": "versions_changed", "changed": _changed_keys(ma["versions"], mb["versions"])})
    if same_inputs and same_config and same_versions \
            and ma["upstream_audit_records_sha256"] != mb["upstream_audit_records_sha256"]:
        explanations.append({"cause": "verifier_outputs_changed",
                             "detail": "same inputs and configuration, but the recorded verifier outputs differ; "
                                       "compare the claim audit records' verifier_calls",
                             "changed": _changed_keys(ma["upstream_audit_records"], mb["upstream_audit_records"])})
    section_diff = {}
    for name in SECTIONS:
        ids_a = {i["item_id"] for i in a["sections"][name]}
        ids_b = {i["item_id"] for i in b["sections"][name]}
        if ids_a != ids_b:
            section_diff[name] = {"only_in_first": sorted(ids_a - ids_b), "only_in_second": sorted(ids_b - ids_a)}
    if identical:
        verdict = "repeatable" if same_inputs and same_config and same_versions else "identical_output"
    elif explanations:
        verdict = "explained_difference"
    else:
        verdict = "unexplained_difference"
        explanations.append({"cause": "unexplained",
                             "detail": "same frozen inputs, configuration and versions gave different output"})
    return {"comparable": same_inputs, "identical_output": identical, "same_inputs": same_inputs,
            "same_config": same_config, "same_versions": same_versions, "verdict": verdict,
            "explanations": explanations, "section_differences": section_diff}
