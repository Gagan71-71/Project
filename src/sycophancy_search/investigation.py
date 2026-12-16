"""Durable investigation records in the workspace store (M2 investigation journey).

An investigation is the unit a researcher works in: one question, its scope and
settings, and an append-only event log of everything done for it (claim
audits recorded, syntheses produced, documents ingested, notes). It is stored
as a project artefact of type ``investigation`` in :class:`WorkspaceStore`, so it
survives restarts, is included in workspace backups, and every update keeps the
previous payload as a revision.

The event log is hash-chained: each event carries the digest of the previous
event, so a log that was edited, reordered or truncated in the middle no longer
verifies (:func:`verify_investigation_log`). This detects accidental or
careless edits; it is not a signature and does not prove who wrote an event.

Settings and event data are scrubbed of credential-named keys and secret-shaped
values before they are stored.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
from typing import Any, Callable
import json
import re
import uuid

from .secret_redaction import redact_secrets

INVESTIGATION_SCHEMA = "formidable-investigation"
INVESTIGATION_SCHEMA_VERSION = 1
INVESTIGATION_ARTIFACT_TYPE = "investigation"
SYNTHESIS_ARTIFACT_TYPE = "investigation_synthesis"
EVENT_TYPES = frozenset({
    "investigation_created", "scope_updated", "settings_updated", "search_recorded", "document_ingested",
    "claim_audit_recorded", "synthesis_recorded", "note_added", "investigation_closed",
})
_ID = re.compile(r"investigation_[0-9a-f]{12}")
_GENESIS = "0" * 64


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(value: Any) -> str:
    return sha256(_canonical(value).encode("utf-8")).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean(value: Any) -> Any:
    cleaned = redact_secrets(value, drop_secret_keys=True)
    _canonical(cleaned)  # must be JSON-serialisable
    return cleaned


def _event(previous_sha256: str, sequence: int, event_type: str, data: dict[str, Any], at: str) -> dict[str, Any]:
    if event_type not in EVENT_TYPES:
        raise ValueError(f"unknown investigation event type: {event_type}")
    body = {"sequence": sequence, "type": event_type, "at": at, "data": _clean(data or {}),
            "previous_event_sha256": previous_sha256}
    return {**body, "event_sha256": _digest(body)}


def _locked(store: Any):
    # WorkspaceStore's lock is re-entrant and process-wide; holding it makes the
    # read-modify-write of one investigation atomic with respect to other writers.
    return store._lock


def create_investigation(store: Any, project_id: str, question: str, *, scope: dict[str, Any] | None = None,
                         settings: dict[str, Any] | None = None, clock: Callable[[], str] = _now) -> dict[str, Any]:
    """Create and persist a new investigation; returns its payload (with ``artifact_id``)."""
    if not isinstance(question, str) or not question.strip():
        raise ValueError("an investigation needs a question")
    scope, settings = _clean(scope or {}), _clean(settings or {})
    created = clock()
    payload = {
        "schema": INVESTIGATION_SCHEMA, "schema_version": INVESTIGATION_SCHEMA_VERSION,
        "investigation_id": f"investigation_{uuid.uuid4().hex[:12]}",
        "question": " ".join(question.split()), "scope": scope, "settings": settings,
        "settings_sha256": _digest(settings), "created_at": created, "status": "open", "events": [],
    }
    payload["events"].append(_event(_GENESIS, 1, "investigation_created",
                                     {"question_sha256": _digest(payload["question"]),
                                      "settings_sha256": payload["settings_sha256"]}, created))
    with _locked(store):
        artifact = store.add_artifact(project_id, INVESTIGATION_ARTIFACT_TYPE, payload["question"][:120], payload,
                                      source_refs=[payload["investigation_id"]])
    return {**payload, "artifact_id": artifact["id"]}


def _find(project: dict[str, Any], investigation_id: str) -> dict[str, Any]:
    if not isinstance(investigation_id, str) or not _ID.fullmatch(investigation_id):
        raise ValueError("invalid investigation identifier")
    for artifact in project.get("artifacts", []):
        payload = artifact.get("payload")
        if artifact.get("type") == INVESTIGATION_ARTIFACT_TYPE and isinstance(payload, dict) \
                and payload.get("investigation_id") == investigation_id:
            return artifact
    raise KeyError(f"investigation not found: {investigation_id}")


def get_investigation(store: Any, project_id: str, investigation_id: str) -> dict[str, Any]:
    artifact = _find(store.get_project(project_id), investigation_id)
    return {**artifact["payload"], "artifact_id": artifact["id"]}


def list_investigations(store: Any, project_id: str) -> list[dict[str, Any]]:
    project = store.get_project(project_id)
    return [{"investigation_id": a["payload"]["investigation_id"], "question": a["payload"]["question"],
             "status": a["payload"].get("status"), "created_at": a["payload"].get("created_at"),
             "event_count": len(a["payload"].get("events", [])), "artifact_id": a["id"]}
            for a in project.get("artifacts", [])
            if a.get("type") == INVESTIGATION_ARTIFACT_TYPE and isinstance(a.get("payload"), dict)]


def record_event(store: Any, project_id: str, investigation_id: str, event_type: str,
                 data: dict[str, Any] | None = None, *, clock: Callable[[], str] = _now) -> dict[str, Any]:
    """Append one hash-chained event and persist (the previous payload is kept as a revision)."""
    with _locked(store):
        artifact = _find(store.get_project(project_id), investigation_id)
        payload = json.loads(_canonical(artifact["payload"]))
        if payload.get("status") == "closed":
            raise ValueError("investigation is closed")
        check = verify_investigation_log(payload)
        if not check["valid"]:
            raise ValueError(f"refusing to append to a log that fails verification: {check['reason']}")
        events = payload["events"]
        event = _event(events[-1]["event_sha256"], len(events) + 1, event_type, data or {}, clock())
        events.append(event)
        if event_type == "scope_updated":
            payload["scope"] = event["data"].get("scope", payload["scope"])
        elif event_type == "settings_updated":
            payload["settings"] = event["data"].get("settings", payload["settings"])
            payload["settings_sha256"] = _digest(payload["settings"])
        elif event_type == "investigation_closed":
            payload["status"] = "closed"
        store.update_artifact(project_id, artifact["id"], payload, event_type="investigation_event_recorded")
    return event


def verify_investigation_log(investigation: dict[str, Any]) -> dict[str, Any]:
    """Recompute the event chain; any edit, reorder or gap makes it invalid."""
    events = investigation.get("events") if isinstance(investigation, dict) else None
    if not isinstance(events, list) or not events:
        return {"valid": False, "reason": "event_log_missing"}
    previous = _GENESIS
    for index, event in enumerate(events, start=1):
        if not isinstance(event, dict):
            return {"valid": False, "reason": "event_not_object", "sequence": index}
        body = {k: event.get(k) for k in ("sequence", "type", "at", "data", "previous_event_sha256")}
        if event.get("sequence") != index:
            return {"valid": False, "reason": "sequence_gap_or_reorder", "sequence": index}
        if event.get("previous_event_sha256") != previous:
            return {"valid": False, "reason": "chain_broken", "sequence": index}
        if _digest(body) != event.get("event_sha256"):
            return {"valid": False, "reason": "event_digest_mismatch", "sequence": index}
        previous = event["event_sha256"]
    if events[0].get("type") != "investigation_created":
        return {"valid": False, "reason": "first_event_not_creation"}
    return {"valid": True, "reason": "chain_verified", "event_count": len(events), "head_sha256": previous}


def attach_claim_audit(store: Any, project_id: str, investigation_id: str, record: dict[str, Any], *,
                       clock: Callable[[], str] = _now) -> dict[str, Any]:
    """Save a claim audit record and log it on the investigation."""
    from .claim_audit import save_claim_audit
    with _locked(store):
        artifact = save_claim_audit(store, project_id, record)
        event = record_event(store, project_id, investigation_id, "claim_audit_recorded",
                             {"artifact_id": artifact["id"], "record_sha256": record["record_sha256"],
                              "outcome": record["output"]["outcome"]}, clock=clock)
    return {"artifact_id": artifact["id"], "event": event}


def attach_synthesis(store: Any, project_id: str, investigation_id: str, synthesis: dict[str, Any], *,
                     clock: Callable[[], str] = _now) -> dict[str, Any]:
    """Save a synthesis and log it (with its content and input digests) on the investigation."""
    from .investigation_synthesis import verify_synthesis
    check = verify_synthesis(synthesis)
    if not check["valid"]:
        raise ValueError(f"refusing to save a synthesis that fails its check: {check['reason']}")
    with _locked(store):
        artifact = store.add_artifact(project_id, SYNTHESIS_ARTIFACT_TYPE, "Synthesis: " + synthesis["question"][:80],
                                      synthesis, source_refs=[synthesis["content_sha256"]])
        event = record_event(store, project_id, investigation_id, "synthesis_recorded",
                             {"artifact_id": artifact["id"], "content_sha256": synthesis["content_sha256"],
                              "inputs_sha256": synthesis["run_metadata"]["inputs_sha256"],
                              "config_sha256": synthesis["run_metadata"]["config_sha256"]}, clock=clock)
    return {"artifact_id": artifact["id"], "event": event}
