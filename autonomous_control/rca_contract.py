"""Evidence-grounded RCA contract (``project.rca-report/v1``), separate from triage.

Triage answers "what kind of failure is this" (class, severity, cited evidence).
RCA answers "why did it happen and how do we know": observed facts, a primary
hypothesis, its mechanism, alternatives, supporting/contradicting/missing
evidence, a confidence descriptor, an ordered verification plan and a
recommended action. The two records have disjoint fields; an RCA only references
the triage record by hash.

Evidence discipline: every fact, hypothesis and alternative cites evidence
records, and any claim of having inspected a file or run a command must be backed
by an evidence record of the matching kind (``file_inspection`` with the same
path, ``command_execution`` with the same command and an exit code). Free text
that says "inspected src/x.py" or "ran `pytest ...`" without such a claim is
rejected, so an RCA cannot assert work that left no evidence.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

RCA_SCHEMA = "project.rca-report/v1"
TRIAGE_SCHEMA = "project.triage-record/v1"
CONFIDENCE_LEVELS = ("insufficient", "low", "moderate", "high")
ACTIONS = ("no_action", "rerun", "escalate_to_human", "repair_candidate", "fix_configuration",
           "update_dependency", "quarantine_flaky_test")
EVIDENCE_KINDS = ("log_excerpt", "event_record", "ci_annotation", "file_inspection",
                  "command_execution", "model_output")
TRIAGE_CLASSES = ("product_code_defect", "test_defect", "dependency_environment", "infrastructure_transient",
                  "configuration_permission", "timeout", "cancelled", "security_failure",
                  "flaky_test", "unclassified")
SEVERITIES = ("critical", "high", "medium", "low", "undetermined")
EVIDENCE_ID_RE = re.compile(r"^(?:LOG|EVID)-[A-Z0-9_-]{1,32}$")
SHA40 = re.compile(r"^[0-9a-f]{40}$")
SHA64 = re.compile(r"^[0-9a-f]{64}$")
RCA_KEYS = {"schema", "event_id", "source_sha", "event_record_sha256", "triage_ref", "observed_facts",
            "primary_hypothesis", "mechanism", "alternatives", "evidence", "confidence",
            "verification_plan", "recommended_action", "claims"}
TRIAGE_KEYS = {"schema", "event_id", "source_sha", "event_record_sha256", "classification", "severity",
               "evidence_ids", "summary"}
MAX_TEXT = 2_000

# Phrases that assert investigative work. Matching targets must appear in ``claims``.
_FILE_CLAIM = re.compile(
    r"\b(?:inspected|opened|examined|reviewed|read)\s+(?:the\s+)?(?:file\s+)?`?"
    r"((?:[\w.-]+/)*[\w.-]+\.(?:py|toml|ya?ml|json|txt|cfg|ini|md|sh|js|ts|lock))`?", re.I)
_COMMAND_CLAIM = re.compile(r"\b(?:ran|executed|re-ran|reran|running)\s+(?:the\s+command\s+)?`([^`]{1,300})`", re.I)


class RCARejected(ValueError):
    """The record violates the triage/RCA contract."""


def _sha(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def _text(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT:
        raise RCARejected(f"{where} must be a non-empty string of at most {MAX_TEXT} characters")
    return value


def _ids(value: Any, known: dict[str, dict[str, Any]], where: str, *, required: bool = True) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
        raise RCARejected(f"{where}: evidence_ids must be a list of strings")
    if required and not value:
        raise RCARejected(f"{where}: must cite at least one evidence record")
    unknown = [x for x in value if x not in known]
    if unknown:
        raise RCARejected(f"{where}: cites unknown evidence {unknown}")
    return value


def validate_evidence_records(records: Any) -> dict[str, dict[str, Any]]:
    """Evidence records are what was actually observed or executed, each content-hashed."""
    if not isinstance(records, list) or not records:
        raise RCARejected("evidence records are required")
    out: dict[str, dict[str, Any]] = {}
    for item in records:
        if not isinstance(item, dict):
            raise RCARejected("evidence record must be an object")
        eid = item.get("evidence_id")
        if not isinstance(eid, str) or not EVIDENCE_ID_RE.fullmatch(eid) or eid in out:
            raise RCARejected("evidence records need unique LOG-/EVID- ids")
        if item.get("kind") not in EVIDENCE_KINDS:
            raise RCARejected(f"{eid}: unknown evidence kind")
        if not isinstance(item.get("sha256"), str) or not SHA64.fullmatch(item["sha256"]):
            raise RCARejected(f"{eid}: evidence must carry the SHA-256 of its content")
        if item["kind"] == "file_inspection":
            path = item.get("path")
            if not isinstance(path, str) or not path or path.startswith("/") or ".." in path.split("/"):
                raise RCARejected(f"{eid}: file_inspection needs a repository-relative path")
        if item["kind"] == "command_execution":
            if not isinstance(item.get("command"), str) or not item["command"].strip():
                raise RCARejected(f"{eid}: command_execution needs the exact command")
            if not isinstance(item.get("exit_code"), int) or isinstance(item.get("exit_code"), bool):
                raise RCARejected(f"{eid}: command_execution needs the observed exit code")
        out[eid] = item
    return out


def _identity(record: dict[str, Any]) -> None:
    if not isinstance(record.get("event_id"), str) or not record["event_id"]:
        raise RCARejected("event_id is required")
    if not isinstance(record.get("source_sha"), str) or not SHA40.fullmatch(record["source_sha"]):
        raise RCARejected("source_sha must be the exact 40-character commit SHA")
    if not isinstance(record.get("event_record_sha256"), str) or not SHA64.fullmatch(record["event_record_sha256"]):
        raise RCARejected("event_record_sha256 must bind the record to the immutable event")


def validate_triage(raw: Any, evidence: Any) -> dict[str, Any]:
    known = validate_evidence_records(evidence)
    if not isinstance(raw, dict) or set(raw) != TRIAGE_KEYS:
        raise RCARejected("triage must have exactly the triage keys (no RCA fields)")
    if raw["schema"] != TRIAGE_SCHEMA:
        raise RCARejected(f"triage schema must be {TRIAGE_SCHEMA}")
    _identity(raw)
    if raw["classification"] not in TRIAGE_CLASSES or raw["severity"] not in SEVERITIES:
        raise RCARejected("triage classification or severity is outside the contract")
    _ids(raw["evidence_ids"], known, "triage")
    _text(raw["summary"], "triage summary")
    return dict(raw)


def triage_sha256(triage: dict[str, Any]) -> str:
    return _sha(triage)


def _claimed_targets(texts: list[str]) -> tuple[set[str], set[str]]:
    files, commands = set(), set()
    for text in texts:
        files |= {m.group(1) for m in _FILE_CLAIM.finditer(text)}
        commands |= {m.group(1).strip() for m in _COMMAND_CLAIM.finditer(text)}
    return files, commands


def _all_text(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [t for k, v in value.items() if k != "claims" for t in _all_text(v)]
    if isinstance(value, list):
        return [t for v in value for t in _all_text(v)]
    return []


def validate_rca(raw: Any, evidence: Any, *, triage: dict[str, Any] | None = None) -> dict[str, Any]:
    """Validate an RCA report against the evidence records (and its triage, if given)."""
    known = validate_evidence_records(evidence)
    if not isinstance(raw, dict) or set(raw) != RCA_KEYS:
        missing, extra = sorted(RCA_KEYS - set(raw or {})), sorted(set(raw or {}) - RCA_KEYS)
        raise RCARejected(f"RCA keys mismatch (triage fields are not allowed); missing={missing}, extra={extra}")
    if raw["schema"] != RCA_SCHEMA:
        raise RCARejected(f"RCA schema must be {RCA_SCHEMA}")
    _identity(raw)
    ref = raw["triage_ref"]
    if not isinstance(ref, dict) or set(ref) != {"classification", "triage_sha256"} \
            or ref["classification"] not in TRIAGE_CLASSES or not SHA64.fullmatch(str(ref["triage_sha256"])):
        raise RCARejected("triage_ref must name the triage classification and hash only")
    if triage is not None:
        if ref["triage_sha256"] != triage_sha256(triage) or ref["classification"] != triage["classification"]:
            raise RCARejected("triage_ref does not match the triage record")
        if (triage["event_id"], triage["source_sha"], triage["event_record_sha256"]) != (
                raw["event_id"], raw["source_sha"], raw["event_record_sha256"]):
            raise RCARejected("triage and RCA are bound to different events")

    facts = raw["observed_facts"]
    if not isinstance(facts, list) or not facts:
        raise RCARejected("observed_facts must list at least one fact")
    for i, fact in enumerate(facts, 1):
        if not isinstance(fact, dict) or set(fact) != {"fact", "evidence_ids"}:
            raise RCARejected(f"observed fact {i} is malformed")
        _text(fact["fact"], f"observed fact {i}")
        _ids(fact["evidence_ids"], known, f"observed fact {i}")
    hyp = raw["primary_hypothesis"]
    if not isinstance(hyp, dict) or set(hyp) != {"statement", "evidence_ids"}:
        raise RCARejected("primary_hypothesis must have statement and evidence_ids")
    _text(hyp["statement"], "primary hypothesis")
    _ids(hyp["evidence_ids"], known, "primary hypothesis")
    _text(raw["mechanism"], "mechanism")
    alts = raw["alternatives"]
    if not isinstance(alts, list) or not alts:
        raise RCARejected("alternatives must list at least one competing hypothesis")
    for i, alt in enumerate(alts, 1):
        if not isinstance(alt, dict) or set(alt) != {"hypothesis", "status", "reason", "evidence_ids"} \
                or alt["status"] not in ("rejected", "open"):
            raise RCARejected(f"alternative {i} is malformed")
        _text(alt["hypothesis"], f"alternative {i}")
        _text(alt["reason"], f"alternative {i} reason")
        _ids(alt["evidence_ids"], known, f"alternative {i}", required=alt["status"] == "rejected")

    ev = raw["evidence"]
    if not isinstance(ev, dict) or set(ev) != {"supporting", "contradicting", "missing"}:
        raise RCARejected("evidence must have supporting, contradicting and missing")
    supporting = _ids(ev["supporting"], known, "supporting evidence")
    contradicting = _ids(ev["contradicting"], known, "contradicting evidence", required=False)
    if set(supporting) & set(contradicting):
        raise RCARejected("one evidence record cannot both support and contradict the hypothesis")
    missing = ev["missing"]
    if not isinstance(missing, list) or any(
            not isinstance(m, dict) or set(m) != {"description", "how_to_obtain"} for m in missing):
        raise RCARejected("missing evidence entries need description and how_to_obtain")
    for m in missing:
        _text(m["description"], "missing evidence"), _text(m["how_to_obtain"], "missing evidence")

    conf = raw["confidence"]
    if not isinstance(conf, dict) or set(conf) != {"level", "rationale"} or conf["level"] not in CONFIDENCE_LEVELS:
        raise RCARejected("confidence must be a descriptor with level and rationale")
    _text(conf["rationale"], "confidence rationale")
    if conf["level"] == "high" and (missing or contradicting or len(supporting) < 2):
        raise RCARejected("high confidence requires two supporting records and no missing or contradicting evidence")

    plan = raw["verification_plan"]
    if not isinstance(plan, list) or not plan:
        raise RCARejected("verification_plan must contain ordered steps")
    for i, step in enumerate(plan, 1):
        if not isinstance(step, dict) or set(step) != {"order", "step", "expected_observation"}:
            raise RCARejected(f"verification step {i} is malformed")
        if step["order"] != i:
            raise RCARejected("verification steps must be ordered 1..n without gaps")
        _text(step["step"], f"verification step {i}"), _text(step["expected_observation"], f"verification step {i}")

    action = raw["recommended_action"]
    if not isinstance(action, dict) or set(action) != {"action", "rationale"} or action["action"] not in ACTIONS:
        raise RCARejected("recommended_action must name an allowlisted action with a rationale")
    _text(action["rationale"], "recommended action rationale")
    if action["action"] == "repair_candidate" and conf["level"] not in ("moderate", "high"):
        raise RCARejected("repair_candidate requires moderate or high confidence")
    if conf["level"] == "insufficient" and action["action"] not in ("escalate_to_human", "no_action", "rerun"):
        raise RCARejected("insufficient confidence can only escalate, rerun or take no action")

    claims = raw["claims"]
    if not isinstance(claims, list):
        raise RCARejected("claims must be a list")
    backed_files, backed_commands = set(), set()
    for i, claim in enumerate(claims, 1):
        if not isinstance(claim, dict) or set(claim) != {"type", "target", "evidence_id"} \
                or claim["type"] not in ("inspected_file", "ran_command"):
            raise RCARejected(f"claim {i} is malformed")
        record = known.get(claim["evidence_id"])
        kind = "file_inspection" if claim["type"] == "inspected_file" else "command_execution"
        if record is None or record["kind"] != kind:
            raise RCARejected(f"claim {i} ({claim['type']} {claim['target']!r}) has no {kind} evidence record")
        if record.get("path" if kind == "file_inspection" else "command") != claim["target"]:
            raise RCARejected(f"claim {i} target does not match its evidence record")
        (backed_files if kind == "file_inspection" else backed_commands).add(claim["target"])
    files, commands = _claimed_targets(_all_text(raw))
    unbacked = sorted(files - backed_files) + sorted(commands - backed_commands)
    if unbacked:
        raise RCARejected(f"text claims work without an evidence-backed claim: {unbacked}")
    return dict(raw)


def is_repair_candidate(rca: dict[str, Any]) -> bool:
    return rca["recommended_action"]["action"] == "repair_candidate" and \
        rca["confidence"]["level"] in ("moderate", "high")
