"""Replayable audit records for claim verification (roadmap CV-01, CV-09, CV-10).

:func:`run_audited_claim_check` wraps :func:`claim_verification.verify_claim_checked`
and returns one self-contained record that a reviewer can store, verify and
replay later:

* **claim input** - the exact claim text and its SHA-256;
* **evidence set** - every evidence row exactly as supplied, each row's digest and
  a digest of the whole set;
* **verifier configuration** - model, model digest, prompt version (when the
  verifier reports them), ``min_confidence``, ``top_k``, check-policy version and
  the eligibility policy;
* **verifier calls** - for every call, the claim part, evidence id, a digest of
  the exact passage sent, the digest of the full input, and the raw output (or
  the failure kind). This is what lets a reviewer replay the run without the
  model;
* **output** - the full verification result;
* **timestamp** - ``created_at`` (excluded from ``record_sha256`` so that the same
  inputs and outputs give the same digest).

:func:`replay_claim_audit` re-runs the checks on the stored inputs. By default it
feeds the recorded verifier outputs back (:class:`ReplayVerifier`), so the replay
needs no model and checks that the deterministic part of the pipeline still
reaches the same outcome. A live verifier may be passed instead; differences are
then reported per claim part rather than hidden.

This module records and replays; it does not make any outcome more trustworthy.
Outcomes stay automated and advisory.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
from typing import Any, Callable
import json

from .claim_eligibility import EligibilityPolicy
from .claim_verification import (CHECK_POLICY_VERSION, VerifierOutputError, VerifierUnavailable,
                                 verifier_metadata, verify_claim_checked)
from .evidence_intelligence import EvidenceItem

AUDIT_SCHEMA = "formidable-claim-audit"
AUDIT_SCHEMA_VERSION = 1
AUDIT_ARTIFACT_TYPE = "claim_audit"
_HASHED_FIELDS = ("schema", "schema_version", "claim_input", "evidence_set", "config", "verifier_calls", "output")


class ClaimAuditError(ValueError):
    """An audit record is malformed or fails its integrity check."""


def canonical_json(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ClaimAuditError("audit content must be JSON-serialisable without NaN/Infinity") from exc


def digest(value: Any) -> str:
    raw = value if isinstance(value, str) else canonical_json(value)
    return sha256(raw.encode("utf-8")).hexdigest()


def verifier_input_digest(claim_part: str, item: EvidenceItem) -> str:
    """Digest of exactly what a verifier is asked: the claim part, evidence id and passage text."""
    return digest({"claim_part": claim_part, "evidence_id": item.evidence_id, "passage": item.text})


class RecordingVerifier:
    """Pass-through wrapper that records every call and its raw result or failure kind."""

    def __init__(self, inner: Callable[[str, EvidenceItem], dict[str, Any]]):
        self.inner = inner
        self.calls: list[dict[str, Any]] = []

    def describe(self) -> dict[str, Any]:
        return verifier_metadata(self.inner)

    def __call__(self, claim: str, item: EvidenceItem) -> dict[str, Any]:
        call = {"sequence": len(self.calls) + 1, "claim_part": claim, "evidence_id": item.evidence_id,
                "passage_sha256": sha256(item.text.encode("utf-8")).hexdigest(),
                "input_sha256": verifier_input_digest(claim, item)}
        try:
            output = self.inner(claim, item)
        except VerifierUnavailable as exc:
            self.calls.append({**call, "status": "unavailable", "error": str(exc)[:200]})
            raise
        except Exception as exc:
            self.calls.append({**call, "status": "error", "error": f"{type(exc).__name__}: {str(exc)[:200]}"})
            raise
        try:
            canonical_json(output)
            recorded = output
        except ClaimAuditError:
            recorded = {"unserialisable_output": repr(output)[:500]}
        self.calls.append({**call, "status": "ok", "output": recorded})
        return output


class ReplayVerifier:
    """Answers from recorded verifier calls; an input that was never recorded is 'unavailable'."""

    def __init__(self, calls: list[dict[str, Any]], metadata: dict[str, Any] | None = None):
        self._by_input: dict[str, dict[str, Any]] = {}
        for call in calls:
            self._by_input.setdefault(call["input_sha256"], call)
        self._metadata = dict(metadata or {})

    def describe(self) -> dict[str, Any]:
        return {**{k: v for k, v in self._metadata.items() if k != "status"}, "replay": True}

    def __call__(self, claim: str, item: EvidenceItem) -> dict[str, Any]:
        call = self._by_input.get(verifier_input_digest(claim, item))
        if call is None:
            raise VerifierUnavailable("no recorded verifier output for this exact input")
        if call["status"] == "unavailable":
            raise VerifierUnavailable("recorded verifier was unavailable for this input")
        if call["status"] != "ok":
            raise VerifierOutputError("recorded verifier call failed: " + str(call.get("error", ""))[:200])
        output = call["output"]
        return json.loads(json.dumps(output)) if isinstance(output, (dict, list)) else output


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def run_audited_claim_check(claim: str, evidence: list[dict[str, Any]], *, verifier: Any = None,
                            eligibility: EligibilityPolicy | None = None, min_confidence: float = 0.65,
                            top_k: int = 10, clock: Callable[[], str] = _now) -> dict[str, Any]:
    """Verify a claim and return a replayable, integrity-checked audit record.

    ``eligibility`` defaults to :class:`EligibilityPolicy()`; pass a policy to
    narrow it. With no verifier, or one that is unavailable, the output stays
    ``unverified`` (CV-09); the record says why.
    """
    if not isinstance(evidence, list) or not all(isinstance(r, dict) for r in evidence):
        raise TypeError("evidence must be a list of mappings")
    policy = eligibility if eligibility is not None else EligibilityPolicy()
    rows = json.loads(canonical_json(evidence))  # frozen copy, proves serialisability
    recorder = RecordingVerifier(verifier) if verifier is not None else None
    output = verify_claim_checked(claim, rows, verifier=recorder, min_confidence=min_confidence, top_k=top_k,
                                  eligibility=policy)
    record = {
        "schema": AUDIT_SCHEMA, "schema_version": AUDIT_SCHEMA_VERSION,
        "claim_input": {"text": claim, "sha256": digest(claim)},
        "evidence_set": {"rows": rows, "row_sha256": [digest(r) for r in rows], "set_sha256": digest(rows)},
        "config": {"min_confidence": min_confidence, "top_k": top_k, "check_policy_version": CHECK_POLICY_VERSION,
                   "eligibility_policy": policy.to_dict(),
                   "verifier": verifier_metadata(verifier) if verifier is not None else None},
        "verifier_calls": recorder.calls if recorder is not None else [],
        "output": json.loads(canonical_json(output)),
    }
    record["config_sha256"] = digest(record["config"])
    record["record_sha256"] = digest({k: record[k] for k in _HASHED_FIELDS})
    record["created_at"] = clock()
    return record


def verify_audit_record(record: Any) -> dict[str, Any]:
    """Check structure and digests of a stored audit record (no re-run)."""
    if not isinstance(record, dict):
        return {"valid": False, "reason": "record_not_object"}
    if record.get("schema") != AUDIT_SCHEMA or record.get("schema_version") != AUDIT_SCHEMA_VERSION:
        return {"valid": False, "reason": "unsupported_schema"}
    missing = [k for k in _HASHED_FIELDS + ("record_sha256", "created_at") if k not in record]
    if missing:
        return {"valid": False, "reason": "fields_missing", "fields": missing}
    try:
        claim = record["claim_input"]
        if digest(claim["text"]) != claim["sha256"]:
            return {"valid": False, "reason": "claim_digest_mismatch"}
        ev = record["evidence_set"]
        if [digest(r) for r in ev["rows"]] != ev["row_sha256"] or digest(ev["rows"]) != ev["set_sha256"]:
            return {"valid": False, "reason": "evidence_digest_mismatch"}
        if digest(record["config"]) != record.get("config_sha256"):
            return {"valid": False, "reason": "config_digest_mismatch"}
        if digest({k: record[k] for k in _HASHED_FIELDS}) != record["record_sha256"]:
            return {"valid": False, "reason": "record_digest_mismatch"}
    except (KeyError, TypeError, ClaimAuditError):
        return {"valid": False, "reason": "malformed_record"}
    return {"valid": True, "reason": "digests_match", "record_sha256": record["record_sha256"]}


def _part_signature(part: dict[str, Any]) -> dict[str, Any]:
    refs = lambda key: sorted((r["source_id"], r.get("quote") or "") for r in part.get(key, []))  # noqa: E731
    return {"outcome": part["outcome"], "reasons": part.get("reasons", []),
            "supporting": refs("supporting_evidence"), "contradicting": refs("contradicting_evidence")}


def compare_outputs(original: dict[str, Any], replayed: dict[str, Any]) -> list[dict[str, Any]]:
    """Differences between two verification outputs, per claim part (verifier metadata excluded)."""
    diffs = []
    if original.get("outcome") != replayed.get("outcome"):
        diffs.append({"scope": "claim", "field": "outcome", "original": original.get("outcome"),
                      "replayed": replayed.get("outcome")})
    a, b = original.get("atomic_claims", []), replayed.get("atomic_claims", [])
    if [p["text"] for p in a] != [p["text"] for p in b]:
        diffs.append({"scope": "claim", "field": "atomic_claims", "original": [p["text"] for p in a],
                      "replayed": [p["text"] for p in b]})
        return diffs
    for pa, pb in zip(a, b):
        sa, sb = _part_signature(pa), _part_signature(pb)
        for key in sa:
            if sa[key] != sb[key]:
                diffs.append({"scope": "part", "part": pa["text"], "field": key, "original": sa[key],
                              "replayed": sb[key]})
    ex_a = sorted(str(x.get("evidence_id")) for x in original.get("excluded_evidence", []))
    ex_b = sorted(str(x.get("evidence_id")) for x in replayed.get("excluded_evidence", []))
    if ex_a != ex_b:
        diffs.append({"scope": "claim", "field": "excluded_evidence", "original": ex_a, "replayed": ex_b})
    return diffs


def replay_claim_audit(record: dict[str, Any], *, verifier: Any = None) -> dict[str, Any]:
    """Re-run a stored audit on its own inputs and report whether the outcome is reproduced.

    With ``verifier=None`` the recorded verifier outputs are replayed, so no model
    is needed. A live ``verifier`` re-asks the model; its differences are listed.
    """
    check = verify_audit_record(record)
    if not check["valid"]:
        raise ClaimAuditError(f"audit record failed integrity check: {check['reason']}")
    config = record["config"]
    mode = "live_verifier" if verifier is not None else (
        "recorded_verifier_outputs" if config.get("verifier") is not None else "no_verifier")
    if verifier is None and config.get("verifier") is not None:
        verifier = ReplayVerifier(record["verifier_calls"], config["verifier"])
    replayed = verify_claim_checked(record["claim_input"]["text"], json.loads(canonical_json(
        record["evidence_set"]["rows"])), verifier=verifier, min_confidence=config["min_confidence"],
        top_k=config["top_k"], eligibility=EligibilityPolicy.from_dict(config["eligibility_policy"]))
    replayed = json.loads(canonical_json(replayed))
    diffs = compare_outputs(record["output"], replayed)
    notes = []
    if replayed.get("check_policy_version") != config.get("check_policy_version"):
        notes.append(f"check policy changed: recorded {config.get('check_policy_version')}, "
                     f"now {replayed.get('check_policy_version')}")
    return {"reproduced": not diffs, "mode": mode, "differences": diffs, "notes": notes,
            "record_sha256": record["record_sha256"], "replayed_output": replayed}


def save_claim_audit(store: Any, project_id: str, record: dict[str, Any]) -> dict[str, Any]:
    """Persist an audit record as a project artefact in the workspace store."""
    check = verify_audit_record(record)
    if not check["valid"]:
        raise ClaimAuditError(f"refusing to save an audit record that fails its check: {check['reason']}")
    title = "Claim audit: " + record["claim_input"]["text"][:80]
    return store.add_artifact(project_id, AUDIT_ARTIFACT_TYPE, title, record,
                              source_refs=[record["record_sha256"], record["evidence_set"]["set_sha256"]])


def load_claim_audit(store: Any, project_id: str, artifact_id: str) -> dict[str, Any]:
    """Load a stored audit record and verify its digests before returning it."""
    project = store.get_project(project_id)
    for artifact in project.get("artifacts", []):
        if artifact.get("id") == artifact_id and artifact.get("type") == AUDIT_ARTIFACT_TYPE:
            record = artifact.get("payload")
            check = verify_audit_record(record)
            if not check["valid"]:
                raise ClaimAuditError(f"stored audit record failed its check: {check['reason']}")
            return record
    raise KeyError(f"claim audit not found: {artifact_id}")
