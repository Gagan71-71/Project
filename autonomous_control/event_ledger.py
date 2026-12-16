"""Immutable, integrity-checked event records with replay protection and recovery.

``github_ledger`` persists the normalized event itself on the ``autonomous-ledger``
branch. This module adds the record that downstream stages (triage, RCA, repair)
are bound to:

* the exact event (``validate_event``: full 40-hex source SHA, repository) plus a
  workflow allowlist check, so a diagnosis can never be about "latest main";
* bounded, redacted evidence and a deterministic failure classification;
* a content hash (``event_sha256``) that equals the SHA-256 of the exact bytes the
  GitHub ledger stores, plus a record hash over the whole envelope;
* run id + attempt identity: re-recording the same content is a duplicate,
  different content under the same identity is a conflict;
* per-consumer processing markers: a completed event cannot be processed again
  (replay), an in-progress one can only be resumed by its own run or after its
  processing lease expires;
* ``recover()`` after a restart verifies every record and lists unfinished work;
* ``admit()`` quarantines an event that cannot be recorded as is (a ref or short
  SHA instead of the exact commit, a SHA that differs from the one the caller
  expected, a conflicting re-delivery, a non-allowlisted workflow): only the
  payload digest, the reason and the claimed identity are kept, never the payload.

Writes are atomic and exclusive (temp file + hard link), so a crash never leaves
a half-written record and two writers can never both create the same record.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any, Iterable

from .event_contract import EXPECTED_REPOSITORY, EventContractError, validate_event
from .event_normalizer import WORKFLOW_ALLOWLIST
from .gateway_client import redact
from .prompt_intake import find_credentials, redact_credentials

RECORD_SCHEMA = "project.event-record/v1"
MARKER_SCHEMA = "project.event-consumer/v1"
QUARANTINE_SCHEMA = "project.event-quarantine/v1"
MAX_RECORD_BYTES = 65_536
MAX_EVIDENCE_ITEMS = 80
MAX_EVIDENCE_TEXT = 1_500
PROCESSING_LEASE_SECONDS = 3600
EVIDENCE_ID_RE = re.compile(r"^(?:LOG|EVID)-[A-Z0-9_-]{1,32}$")
CONSUMER_RE = re.compile(r"^[a-z][a-z0-9_-]{1,39}$")
SHA40 = re.compile(r"^[0-9a-f]{40}$")
FAILURE_CLASSES = ("none", "cancelled", "timeout", "configuration_permission", "infrastructure_transient",
                   "dependency_environment", "product_code_defect", "test_defect", "unclassified")

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("configuration_permission", re.compile(
        r"Resource not accessible by integration|Bad credentials|HTTP 40[13]\b|Permission denied \(publickey\)|"
        r"secret [A-Z_]+ is not set|Invalid workflow file|workflow is not valid|spending limit", re.I)),
    ("infrastructure_transient", re.compile(
        r"runner has received a shutdown signal|lost communication with the server|ECONNRESET|"
        r"Connection reset by peer|\b50[234] (?:Bad Gateway|Service Unavailable|Gateway Time-?out)|"
        r"Temporary failure in name resolution|Could not resolve host|No space left on device|"
        r"Failed to download action", re.I)),
    ("dependency_environment", re.compile(
        r"No matching distribution found|ResolutionImpossible|Could not find a version that satisfies|"
        r"E: Unable to locate package|ModuleNotFoundError: No module named '(?!sycophancy_search)", re.I)),
)
_TIMEOUT = re.compile(r"has exceeded the maximum execution time", re.I)
_PYTEST_FAILED = re.compile(r"(?:^|\s)(?:FAILED|ERROR)\s+(tests/\S+)", re.M)
_SRC_FRAME = re.compile(r"(?:^|[\s\"'])src/\S+\.py:\d+", re.M)


class EventLedgerError(ValueError):
    """The record cannot be accepted."""


class LedgerConflict(EventLedgerError):
    """An event identity already exists with different content."""


class LedgerIntegrityError(EventLedgerError):
    """A stored record no longer matches its content hash."""


class ReplayRejected(EventLedgerError):
    """The event was already processed (or is being processed) by this consumer."""


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def canonical_event_bytes(event: dict[str, Any]) -> bytes:
    """The exact bytes ``GitHubContentsLedger`` stores for an event."""
    return (json.dumps(event, sort_keys=True, indent=2) + "\n").encode("utf-8")


def event_record_sha256(event: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_event_bytes(event)).hexdigest()


def classify_failure(event: dict[str, Any], evidence_texts: Iterable[str] = ()) -> str:
    """Deterministic class from the conclusion and evidence (no model involved).

    Category names match ``.github/ci/failure_debugger.py``; ``none`` and
    ``cancelled`` cover non-failure conclusions.
    """
    text = "\n".join(evidence_texts)
    conclusion = event.get("conclusion")
    if conclusion in ("success", "neutral", "skipped"):
        return "none"
    if conclusion == "timed_out" or _TIMEOUT.search(text):
        return "timeout"
    if conclusion in ("cancelled", "stale"):
        return "cancelled"
    if conclusion == "action_required":
        return "configuration_permission"
    for name, pattern in _PATTERNS:
        if pattern.search(text):
            return name
    if _PYTEST_FAILED.search(text):
        return "product_code_defect" if _SRC_FRAME.search(text) else "test_defect"
    return "unclassified"


def _evidence(items: Any) -> list[dict[str, Any]]:
    if items is None:
        return []
    if not isinstance(items, list) or len(items) > MAX_EVIDENCE_ITEMS:
        raise EventLedgerError(f"evidence must be a list of at most {MAX_EVIDENCE_ITEMS} items")
    seen, out = set(), []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("evidence_id"), str) \
                or not EVIDENCE_ID_RE.fullmatch(item["evidence_id"]) or item["evidence_id"] in seen:
            raise EventLedgerError("each evidence item needs a unique LOG-/EVID- evidence_id")
        if not isinstance(item.get("text"), str):
            raise EventLedgerError("evidence text must be a string")
        seen.add(item["evidence_id"])
        text = redact_credentials(redact(item["text"]))[:MAX_EVIDENCE_TEXT]
        entry = {"evidence_id": item["evidence_id"], "source": str(item.get("source", "log"))[:80], "text": text}
        if isinstance(item.get("line_number"), int):
            entry["line_number"] = item["line_number"]
        out.append(entry)
    return out


def assert_exact_source(record: dict[str, Any], source_sha: Any) -> str:
    """Refuse anything but the recorded full commit SHA (never a branch name or HEAD)."""
    if not isinstance(source_sha, str) or not SHA40.fullmatch(source_sha):
        raise EventLedgerError("source must be a full 40-character commit SHA, not a ref")
    if source_sha != record["event"]["head_sha"]:
        raise EventLedgerError("source SHA differs from the immutable event record")
    return source_sha


def bind_diagnosis(record: dict[str, Any], diagnosis: dict[str, Any], *,
                   extra_evidence_ids: Iterable[str] = ()) -> dict[str, Any]:
    """Check that a triage/RCA/diagnosis refers to exactly this immutable record.

    ``extra_evidence_ids`` are evidence records produced after the event (file
    inspections, command runs) that the caller holds and has validated itself.
    """
    if not isinstance(diagnosis, dict):
        raise EventLedgerError("diagnosis must be an object")
    if diagnosis.get("event_id") != record["event_id"]:
        raise EventLedgerError("diagnosis refers to a different event")
    assert_exact_source(record, diagnosis.get("source_sha"))
    if diagnosis.get("event_record_sha256") != record["event_sha256"]:
        raise EventLedgerError("diagnosis is not bound to the immutable event record hash")
    known = {e["evidence_id"] for e in record["evidence"]} | set(extra_evidence_ids)
    cited = set(re.findall(r"\b(?:LOG|EVID)-[A-Z0-9_-]{1,32}\b", json.dumps(diagnosis)))
    unknown = cited - known
    if unknown:
        raise EventLedgerError(f"diagnosis cites evidence not in the record: {sorted(unknown)}")
    return {"event_id": record["event_id"], "source_sha": record["event"]["head_sha"],
            "event_record_sha256": record["event_sha256"], "record_sha256": record["record_sha256"],
            "cited_evidence": sorted(cited)}


class LocalEventLedger:
    """File-backed ledger; the directory is the durable store (e.g. a state worktree)."""

    def __init__(self, root: Path, *, repository: str = EXPECTED_REPOSITORY,
                 workflow_allowlist: dict[str, str] | None = None):
        self.root = Path(root)
        self.repository = repository
        self.allowlist = WORKFLOW_ALLOWLIST if workflow_allowlist is None else workflow_allowlist
        (self.root / "records").mkdir(parents=True, exist_ok=True)
        (self.root / "consumers").mkdir(parents=True, exist_ok=True)
        (self.root / "quarantine").mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ records
    def _path(self, event_id: str) -> Path:
        repo, run_id, attempt = event_id.rsplit(":", 2)
        if repo != self.repository or not run_id.isdigit() or not attempt.isdigit():
            raise EventLedgerError("event_id is outside this ledger")
        return self.root / "records" / f"{run_id}-{attempt}.json"

    def _exclusive_write(self, path: Path, data: bytes) -> bool:
        """Create ``path`` atomically; False if it already exists."""
        fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            try:
                os.link(temp, path)
            except FileExistsError:
                return False
            return True
        finally:
            os.unlink(temp)

    def record(self, raw_event: Any, *, evidence: Any = None, now: int | None = None) -> dict[str, Any]:
        try:
            event = validate_event(raw_event, expected_repository=self.repository)
        except EventContractError as exc:
            raise EventLedgerError(f"invalid event: {exc}") from exc
        if self.allowlist.get(event["workflow_path"]) != event["workflow_name"]:
            raise EventLedgerError("workflow is not allowlisted")
        if find_credentials([json.dumps(event)]):
            raise EventLedgerError("event fields contain credential-like material")
        items = _evidence(evidence)
        envelope = {
            "schema": RECORD_SCHEMA, "event_id": event["event_id"], "event": event,
            "event_sha256": event_record_sha256(event),
            "evidence": items, "evidence_sha256": hashlib.sha256(_canonical(items)).hexdigest(),
            "failure_class": classify_failure(event, [i["text"] for i in items]),
            "recorded_at": int(time.time()) if now is None else int(now),
        }
        envelope["record_sha256"] = hashlib.sha256(_canonical(envelope)).hexdigest()
        data = (json.dumps(envelope, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        if len(data) > MAX_RECORD_BYTES:
            raise EventLedgerError("event record exceeds the 64 KiB limit")
        path = self._path(event["event_id"])
        if self._exclusive_write(path, data):
            return {"created": True, "duplicate": False, "record": envelope}
        existing = self.get(event["event_id"])
        if (existing["event_sha256"], existing["evidence_sha256"]) != (envelope["event_sha256"],
                                                                       envelope["evidence_sha256"]):
            raise LedgerConflict(f"event {event['event_id']} already recorded with different content")
        return {"created": False, "duplicate": True, "record": existing}

    def admit(self, raw_event: Any, *, evidence: Any = None, expected_head_sha: str | None = None,
              now: int | None = None) -> dict[str, Any]:
        """Record the event, or quarantine it (stale/mismatched SHA, conflict, invalid)."""
        now = int(time.time()) if now is None else int(now)
        reason = None
        if expected_head_sha is not None:
            claimed = raw_event.get("head_sha") if isinstance(raw_event, dict) else None
            if not isinstance(expected_head_sha, str) or not SHA40.fullmatch(expected_head_sha):
                reason = "the expected source is not a full 40-character SHA"
            elif claimed != expected_head_sha:
                reason = "event head SHA differs from the expected exact source (stale or mismatched)"
        if reason is None:
            try:
                return {"admitted": True, "quarantined": False, **self.record(raw_event, evidence=evidence, now=now)}
            except LedgerIntegrityError:
                raise                      # a corrupt store is never hidden in quarantine
            except EventLedgerError as exc:
                reason = str(exc)[:300]
        return {"admitted": False, "quarantined": True, "reason": reason,
                "quarantine_id": self._quarantine(raw_event, reason, now)}

    def _quarantine(self, raw_event: Any, reason: str, now: int) -> str:
        digest = hashlib.sha256(_canonical(raw_event if isinstance(raw_event, (dict, list, str, int)) else
                                           repr(raw_event))).hexdigest()
        identity = {}
        if isinstance(raw_event, dict):
            for key in ("event_id", "run_id", "run_attempt", "head_sha", "workflow_path"):
                value = raw_event.get(key)
                if isinstance(value, (str, int)) and not isinstance(value, bool) and len(str(value)) <= 200:
                    identity[key] = redact_credentials(str(value)) if isinstance(value, str) else value
        entry = {"schema": QUARANTINE_SCHEMA, "payload_sha256": digest, "reason": redact_credentials(reason),
                 "claimed_identity": identity, "quarantined_at": now}
        self._exclusive_write(self.root / "quarantine" / f"{digest}.json",
                              (json.dumps(entry, sort_keys=True) + "\n").encode("utf-8"))
        return digest

    def quarantined(self) -> list[dict[str, Any]]:
        return [json.loads(p.read_text(encoding="utf-8"))
                for p in sorted((self.root / "quarantine").glob("*.json"))]

    def get(self, event_id: str) -> dict[str, Any]:
        path = self._path(event_id)
        if not path.is_file():
            raise EventLedgerError(f"no record for {event_id}")
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise LedgerIntegrityError(f"record {event_id} is unreadable") from exc
        self._verify(record, event_id)
        return record

    def _verify(self, record: Any, event_id: str) -> None:
        if not isinstance(record, dict) or record.get("schema") != RECORD_SCHEMA:
            raise LedgerIntegrityError(f"record {event_id} has an unknown schema")
        body = {k: v for k, v in record.items() if k != "record_sha256"}
        if record.get("record_sha256") != hashlib.sha256(_canonical(body)).hexdigest():
            raise LedgerIntegrityError(f"record {event_id} content hash mismatch")
        event = record.get("event")
        if not isinstance(event, dict) or record.get("event_sha256") != event_record_sha256(event):
            raise LedgerIntegrityError(f"record {event_id} event hash mismatch")
        if record.get("evidence_sha256") != hashlib.sha256(_canonical(record.get("evidence"))).hexdigest():
            raise LedgerIntegrityError(f"record {event_id} evidence hash mismatch")
        if record.get("event_id") != event_id or event.get("event_id") != event_id:
            raise LedgerIntegrityError(f"record {event_id} is filed under the wrong identity")
        try:
            validate_event(event, expected_repository=self.repository)
        except EventContractError as exc:
            raise LedgerIntegrityError(f"record {event_id} no longer satisfies the event contract") from exc

    # ------------------------------------------------------------- processing
    def _marker(self, event_id: str, consumer: str) -> Path:
        if not CONSUMER_RE.fullmatch(consumer):
            raise EventLedgerError("consumer name is invalid")
        folder = self.root / "consumers" / consumer
        folder.mkdir(parents=True, exist_ok=True)
        return folder / self._path(event_id).name

    def begin(self, event_id: str, consumer: str, run_key: str, *, now: int | None = None,
              lease_seconds: int = PROCESSING_LEASE_SECONDS) -> str:
        """Start or resume processing. Returns 'new' or 'resume'; raises ReplayRejected."""
        record = self.get(event_id)
        now = int(time.time()) if now is None else int(now)
        path = self._marker(event_id, consumer)
        marker = {"schema": MARKER_SCHEMA, "event_id": event_id, "consumer": consumer,
                  "run_key": str(run_key)[:120], "status": "started", "started_at": now,
                  "expires_at": now + lease_seconds, "record_sha256": record["record_sha256"]}
        data = (json.dumps(marker, sort_keys=True) + "\n").encode("utf-8")
        if self._exclusive_write(path, data):
            return "new"
        current = json.loads(path.read_text(encoding="utf-8"))
        if current.get("record_sha256") != record["record_sha256"]:
            raise LedgerIntegrityError("processing marker is bound to a different record")
        if current.get("status") == "completed":
            raise ReplayRejected(f"{consumer} already processed {event_id}")
        if current.get("run_key") != marker["run_key"] and current.get("expires_at", 0) > now:
            raise ReplayRejected(f"{consumer} is processing {event_id} in another run")
        current.update({"run_key": marker["run_key"], "expires_at": now + lease_seconds,
                        "resumed_at": now, "resumes": int(current.get("resumes", 0)) + 1})
        self._replace(path, current)
        return "resume"

    def complete(self, event_id: str, consumer: str, run_key: str, *, result_sha256: str,
                 now: int | None = None) -> None:
        path = self._marker(event_id, consumer)
        if not path.is_file():
            raise EventLedgerError("processing was never started")
        current = json.loads(path.read_text(encoding="utf-8"))
        if current.get("run_key") != str(run_key)[:120] or current.get("status") != "started":
            raise ReplayRejected("only the run that holds the processing marker can complete it")
        if not re.fullmatch(r"[0-9a-f]{64}", result_sha256 or ""):
            raise EventLedgerError("result_sha256 must be a SHA-256 hex digest")
        current.update({"status": "completed", "completed_at": int(time.time()) if now is None else int(now),
                        "result_sha256": result_sha256})
        self._replace(path, current)

    def _replace(self, path: Path, value: dict[str, Any]) -> None:
        fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(value, sort_keys=True) + "\n")
        os.replace(temp, path)

    # ---------------------------------------------------------------- recovery
    def recover(self) -> dict[str, Any]:
        """Verify every record after a restart; report corrupt records and unfinished work."""
        good, corrupt = [], []
        for path in sorted((self.root / "records").glob("*.json")):
            run_id, _, attempt = path.stem.partition("-")
            event_id = f"{self.repository}:{run_id}:{attempt}"
            try:
                self.get(event_id)
                good.append(event_id)
            except EventLedgerError as exc:
                corrupt.append({"event_id": event_id, "error": str(exc)[:200]})
        in_progress = []
        for marker in sorted((self.root / "consumers").glob("*/*.json")):
            try:
                data = json.loads(marker.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                corrupt.append({"marker": f"{marker.parent.name}/{marker.name}", "error": "unreadable"})
                continue
            if data.get("status") == "started":
                in_progress.append({"event_id": data.get("event_id"), "consumer": data.get("consumer"),
                                    "run_key": data.get("run_key"), "expires_at": data.get("expires_at")})
        for leftover in (self.root / "records").glob(".tmp-*"):
            leftover.unlink()  # an interrupted write never became a record
        return {"records": good, "corrupt": corrupt, "in_progress": in_progress}
