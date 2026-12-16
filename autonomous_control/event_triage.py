"""Ledger -> triage wiring: one integrity-checked record and one deterministic triage per event.

Called by the event-ledger workflow after the normalized event has been written
to the ``autonomous-ledger`` branch. It needs no model, no Mac and no secret:

1. bounded, redacted evidence is cut from the failed-job log (if there is one);
2. ``event_ledger.LocalEventLedger.record`` stores the event with its content
   hashes and the deterministic failure class (a redelivered event is a
   duplicate of the same record, never a second one);
3. the ``triage`` consumer marker gives replay protection: an event that was
   already triaged is ignored, not triaged twice;
4. a ``project.triage-record/v1`` is built and validated by ``rca_contract``
   and bound to the immutable record with ``event_ledger.bind_diagnosis``.

The classifier may abstain (``unclassified``). An RCA is *not* produced here: the
contract requires evidence-backed hypotheses, which today only the local Ollama
reviewer on the Mac could draft. The result says so explicitly
(``rca.status = not_started``, ``local_model_used = false``) instead of
pretending that model work happened. Nothing here can authorize repair, merge
or deploy, and nothing read from a log can change that: log text is only ever
evidence (redacted, truncated), never an instruction.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

from . import event_ledger, rca_contract
from .event_contract import EventContractError
from .event_normalizer import normalize_workflow_run

CONSUMER = "triage"
MAX_LOG_ITEMS = 40
MAX_LOG_BYTES = 1_000_000
EVENT_EVIDENCE_ID = "EVID-EVENT"
_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z\s?")
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|\[(?:\d{1,3};)*\d{1,3}m")
_INTERESTING = re.compile(
    r"##\[error\]|::error|\bERROR\b|\bFAILED\b|Traceback|\b[A-Z][A-Za-z]+Error\b|Exception\b|"
    r"exit code [1-9]|exceeded the maximum execution time|No space left|Could not resolve host|"
    r"Resource not accessible|Bad credentials|No matching distribution|ModuleNotFoundError|"
    r"has not completed yet|shutdown signal|lost communication|"
    r"(?:^|[\s\"'])src/\S+\.py:\d+", re.I)  # product source frames decide product vs test defect
# Deterministic class (event_ledger.classify_failure) -> triage contract class.
TRIAGE_CLASS = {"cancelled": "cancelled", "timeout": "timeout",
                "configuration_permission": "configuration_permission",
                "infrastructure_transient": "infrastructure_transient",
                "dependency_environment": "dependency_environment",
                "product_code_defect": "product_code_defect", "test_defect": "test_defect",
                "unclassified": "unclassified"}
NO_AUTHORITY = {"repair_authorized": False, "merge_authorized": False, "deploy_authorized": False}


def evidence_from_log(text: str, *, max_items: int = MAX_LOG_ITEMS) -> list[dict[str, Any]]:
    """Pick the most diagnostic log lines (the last ``max_items`` that look like errors)."""
    picked: list[tuple[int, str]] = []
    seen: set[str] = set()
    for number, raw in enumerate(text[-MAX_LOG_BYTES:].splitlines(), 1):
        line = _ANSI.sub("", _TIMESTAMP.sub("", raw.split("\t")[-1])).strip()
        if not line or not _INTERESTING.search(line) or line in seen:
            continue
        seen.add(line)
        picked.append((number, line))
    picked = picked[-max_items:]
    return [{"evidence_id": f"LOG-{i:04d}", "source": "failed-job log", "text": line, "line_number": number}
            for i, (number, line) in enumerate(picked, 1)]


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def contract_evidence(record: dict[str, Any]) -> list[dict[str, Any]]:
    """Evidence records in the ``rca_contract`` shape, each with the hash of its content."""
    items = [{"evidence_id": EVENT_EVIDENCE_ID, "kind": "event_record", "sha256": record["event_sha256"]}]
    items += [{"evidence_id": e["evidence_id"], "kind": "log_excerpt", "sha256": _sha(e["text"])}
              for e in record["evidence"]]
    return items


def _summary(record: dict[str, Any], classification: str, cited: list[str]) -> str:
    event = record["event"]
    head = (f"{event['workflow_name']} run {event['run_id']} attempt {event['run_attempt']} concluded "
            f"{event['conclusion']} at {event['head_sha'][:12]}.")
    if classification == "unclassified":
        return head + (" Deterministic classifier abstained: no known failure signature in "
                       f"{len(cited) - 1} log excerpt(s). Needs an evidence-backed RCA or a human.")
    return head + f" Deterministic class {classification} from {len(cited) - 1} log excerpt(s); provisional."


def triage_event(ledger: event_ledger.LocalEventLedger, raw_event: Any, *, log_text: str | None,
                 run_key: str, now: int | None = None, expected_head_sha: str | None = None) -> dict[str, Any]:
    """Record the event and triage it once.

    A replay is ignored and an event that cannot be recorded as is (stale or
    mismatched SHA, conflict, invalid) is quarantined; neither raises. A corrupt
    store raises ``LedgerIntegrityError``.
    """
    now = int(time.time()) if now is None else int(now)
    evidence = evidence_from_log(log_text) if log_text else []
    stored = ledger.admit(raw_event, evidence=evidence, expected_head_sha=expected_head_sha, now=now)
    if stored["quarantined"]:
        return {"status": "quarantined", "reason": stored["reason"], "quarantine_id": stored["quarantine_id"],
                "triage": None, "local_model_used": False, **NO_AUTHORITY}
    record = stored["record"]
    base = {"event_id": record["event_id"], "record_created": stored["created"],
            "record_sha256": record["record_sha256"], "event_record_sha256": record["event_sha256"],
            "failure_class": record["failure_class"], "local_model_used": False, **NO_AUTHORITY}
    try:
        mode = ledger.begin(record["event_id"], CONSUMER, run_key, now=now)
    except event_ledger.ReplayRejected as exc:
        return base | {"status": "replay_ignored", "detail": str(exc)}
    if record["failure_class"] == "none":
        result = base | {"status": "no_failure", "triage": None,
                         "rca": {"status": "not_applicable", "reason": "the run did not fail"}}
    else:
        classification = TRIAGE_CLASS[record["failure_class"]]
        cited = [EVENT_EVIDENCE_ID] + [e["evidence_id"] for e in record["evidence"]]
        triage = rca_contract.validate_triage({
            "schema": rca_contract.TRIAGE_SCHEMA, "event_id": record["event_id"],
            "source_sha": record["event"]["head_sha"], "event_record_sha256": record["event_sha256"],
            "classification": classification, "severity": "undetermined", "evidence_ids": cited,
            "summary": _summary(record, classification, cited)}, contract_evidence(record))
        binding = event_ledger.bind_diagnosis(record, triage, extra_evidence_ids=[EVENT_EVIDENCE_ID])
        result = base | {
            "status": "abstained" if classification == "unclassified" else "triaged",
            "triage": triage, "triage_sha256": rca_contract.triage_sha256(triage), "binding": binding,
            "rca": {"status": "not_started",
                    "reason": "An evidence-backed RCA (project.rca-report/v1) needs the local Ollama "
                              "reviewer on the Mac, which the cloud runner cannot reach. No model output "
                              "was produced; this triage is deterministic and provisional."}}
    result["consumer_mode"] = mode
    ledger.complete(record["event_id"], CONSUMER, run_key, now=now,
                    result_sha256=hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest())
    return result


def _load_event(path: Path, repository: str) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and data.get("action") == "completed" and "workflow_run" in data:
        return normalize_workflow_run(data, expected_repository=repository)
    return data


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--event-file", type=Path, required=True, help="normalized event or webhook payload")
    p.add_argument("--log-file", type=Path)
    p.add_argument("--ledger-dir", type=Path, required=True)
    p.add_argument("--run-key", required=True)
    p.add_argument("--repository", default="Gagan71-71/Project")
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args(argv)
    try:
        event = _load_event(a.event_file, a.repository)
        log_text = a.log_file.read_text(encoding="utf-8", errors="replace") \
            if a.log_file and a.log_file.is_file() else None
        result = triage_event(event_ledger.LocalEventLedger(a.ledger_dir, repository=a.repository), event,
                              log_text=log_text, run_key=a.run_key)
    except (EventContractError, event_ledger.EventLedgerError, rca_contract.RCARejected,
            json.JSONDecodeError) as exc:
        print(f"::error::event triage refused: {exc}", file=sys.stderr)
        return 1
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({k: result.get(k) for k in ("event_id", "status", "failure_class", "local_model_used")}))
    if result["status"] == "quarantined":
        print(f"::warning::event quarantined: {result['reason']}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
