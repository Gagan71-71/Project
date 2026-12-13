"""Competitive benchmark programme (P4): frozen questions, blinded intake, reviewer
gold labels, abstention-aware metrics with bootstrap CIs, and a hard ranking gate.

The harness never produces evidence on its own. It refuses to emit a ranking claim
unless a frozen question set, complete blinded output intake, independent
double-reviewed gold labels with reported agreement, and sample-size thresholds are
all satisfied, and it labels every artefact that involves a synthetic or simulated
system. Competitor outputs are collected manually by people; the harness only
stores and scores what it is given.

Pipeline (each step fails closed with ``ValueError`` on integrity violations):

1. ``freeze_question_set``   content-hashes questions, topics, time cutoffs and
   corpus constraints at an explicit freeze time.
2. ``register_outputs``      checks every output was collected strictly after the
   freeze against the unchanged question, assigns opaque output IDs (HMAC with a
   secret salt), redacts declared system aliases and returns a blinded *intake*
   plus a separately stored *sealed key* (the only place identity lives).
3. ``build_reviewer_packets`` writes allow-listed, per-reviewer shuffled packets and
   audits them for identity leaks before returning them.
4. ``resolve_gold_labels``   validates reviewer labels against issued packets,
   excludes labels from unblinded reviewers, requires two distinct reviewers (plus
   an independent adjudicator for disagreement) via
   ``scientific_assurance.adjudicate_reviewer_labels``, and reports Cohen's and
   Fleiss' kappa per label dimension.
5. ``score_programme``       computes abstention-aware metrics with percentile
   bootstrap CIs over questions, paired differences, per-topic slices, failure
   examples and the ranking gate.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
import hashlib
import hmac
import json
import math
import random
import re
from typing import Any, Iterable
import unicodedata

from .scientific_assurance import _canonical_json, _sha256, adjudicate_reviewer_labels

# Harness identifiers are product-neutral on purpose (DEFECT-11): a declared system alias
# such as the product's own name must never collide with the harness's own metadata.
# v2: the sealed key also records citation-year status and per-output run health.
SCHEMA_VERSION = "competitive-benchmark-v2"
INSUFFICIENT_EVIDENCE = "insufficient evidence for a ranking claim"
SYNTHETIC_NOTICE = (
    "SYNTHETIC/SIMULATED SYSTEMS PRESENT: results involving systems marked [SYNTHETIC] are "
    "software validation only and are not evidence about any real product."
)
SYSTEM_KINDS = frozenset({"this_workspace", "competitor", "synthetic"})
REQUIRED_COLLECTION_FIELDS = {
    "competitor": ("collected_at_utc", "product_version", "plan", "collection_method"),
    "this_workspace": ("collected_at_utc", "product_version", "collection_method"),
    "synthetic": ("collected_at_utc", "collection_method"),
}
OUTPUT_DIMENSIONS: dict[str, tuple[str, ...]] = {
    "relevance": ("0", "1", "2"),
    "finding_extraction": ("correct", "partially_correct", "incorrect"),
    "contradiction_detection": ("correct", "missed_contradiction", "false_contradiction", "not_applicable"),
    "missing_key_evidence": ("none_missing", "some_missing", "key_missing"),
}
CITATION_DIMENSION = "citation_correctness"
CITATION_LABELS = ("exists_and_supports", "exists_not_supporting", "does_not_exist", "unverifiable")
DIMENSIONS: dict[str, tuple[str, ...]] = {**OUTPUT_DIMENSIONS, CITATION_DIMENSION: CITATION_LABELS}
# Keys that must never appear anywhere in a reviewer packet.
FORBIDDEN_PACKET_KEYS = frozenset({
    "system", "system_id", "system_label", "system_kind", "system_name", "product", "product_version",
    "plan", "collection_method", "collected_at_utc", "metadata", "model", "vendor", "url", "aliases",
    "operator", "provider",
})
# Floors that configuration cannot lower (it may raise them).
THRESHOLD_FLOORS = {"min_questions": 10, "min_gold_coverage": 0.8, "min_reviewers_per_unit": 2,
                    "min_kappa": 0.2, "min_systems": 2}
DEFAULT_THRESHOLDS = {"min_questions": 30, "min_gold_coverage": 0.9, "min_reviewers_per_unit": 2,
                      "min_kappa": 0.4, "min_systems": 2}
METRICS = (
    "correct_rate", "partially_correct_rate", "incorrect_rate", "abstention_rate",
    "correct_given_attempted", "relevance_mean", "contradiction_accuracy",
    "missing_key_evidence_rate", "citation_support_precision", "fabricated_citation_rate",
)
HIGHER_IS_BETTER = {
    "correct_rate": True, "partially_correct_rate": True, "incorrect_rate": False,
    "abstention_rate": False, "correct_given_attempted": True, "relevance_mean": True,
    "contradiction_accuracy": True, "missing_key_evidence_rate": False,
    "citation_support_precision": True, "fabricated_citation_rate": False,
}
_ALNUM = "A-Za-z0-9"
PACKET_INSTRUCTIONS = (
    "Label each unit independently. System identity is withheld; do not try to infer it. "
    "Abstained items need no labels. Check every citation: does the paper exist and does "
    "it support the statement?")
REDACTION_PLACEHOLDER = "[REDACTED-SYSTEM]"
# Key names the harness itself writes into a reviewer packet. They are harness vocabulary,
# not reviewer-visible content, so the alias scan ignores them as *names*; their values
# are still scanned (except the verified harness constants below). Unknown keys are
# scanned as content. FORBIDDEN_PACKET_KEYS are checked separately and always.
_PACKET_HARNESS_KEYS = frozenset({
    "schema_version", "artifact", "reviewer_id", "blinded", "instructions", "synthetic_notice", "items",
    "item_id", "question_id", "question_text", "topic", "time_cutoff", "corpus_constraints", "abstained",
    "answer_text", "citations", "citation_index", "doi", "title", "statement", "units_to_label", "unit_id",
    "dimension", "allowed_labels", "packet_sha256",
})
# Values of these keys are skipped by the alias scan ONLY when they equal the harness
# constant exactly; any other value (tampered or injected) is scanned like content.
_PACKET_HARNESS_CONSTANTS: dict[str, frozenset[Any]] = {
    "schema_version": frozenset({SCHEMA_VERSION}),
    "artifact": frozenset({"blinded_reviewer_packet"}),
    "instructions": frozenset({PACKET_INSTRUCTIONS}),
    "synthetic_notice": frozenset({SYNTHETIC_NOTICE}),
    "dimension": frozenset(DIMENSIONS),
}
_ALLOWED_LABEL_LISTS = [list(v) for v in DIMENSIONS.values()]
# Run health (DEFECT-14). Signals are read from a submission's ``run_health`` object and,
# for compatibility with engine-produced metadata, from ``metadata``. Only these keys'
# values are kept (sanitised), and only in the sealed key.
RUN_HEALTH_FLAG_KEYS = ("model_ranking_degraded", "degraded")
RUN_HEALTH_STATUS_KEYS = ("semantic_ranking_status", "reranker_status")
RUN_HEALTH_FAILED_STATUSES = frozenset({"failed"})
RUN_HEALTH_KNOWN_STATUSES = frozenset({"loaded", "disabled", "failed", "not_run", "not_requested"})
RUN_HEALTH_NOT_CLEAN = frozenset({"degraded", "unverifiable"})


# ---------------------------------------------------------------------------- utils

def _parse_utc(value: Any, field: str) -> datetime:
    """Parse an ISO-8601 timestamp that carries an explicit UTC offset."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty ISO-8601 timestamp with a UTC offset")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{field} is not ISO-8601: {value!r}") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone offset (naive timestamps are ambiguous): {value!r}")
    return parsed


def _parse_date(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO date (YYYY-MM-DD)")
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date().isoformat()
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO date (YYYY-MM-DD): {value!r}") from exc


def normalize_reviewer_id(value: Any) -> str:
    """Case/whitespace-insensitive reviewer identity so one person cannot count twice."""
    return " ".join(str(value or "").split()).casefold()


def _hmac_id(salt: str, prefix: str, payload: str, length: int) -> str:
    return prefix + hmac.new(salt.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()[:length]


# Cross-script look-alikes that NFKC does not fold (Cyrillic/Greek letters that render
# like Latin ones). Each maps to exactly one ASCII character so text positions survive.
_CONFUSABLES = str.maketrans({
    **dict(zip("АВЕКМНОРСТХУаеорсухіјѕІЈЅԁԛԝһӏ", "ABEKMHOPCTXYaeopcyxijsIJSdqwhl")),
    **dict(zip("ΑΒΕΖΗΙΚΜΝΟΡΤΥΧοαικνρτυ", "ABEZHIKMNOPTYXoaikvptu")),
})


def _fold_char(ch: str) -> str:
    if ch.isascii():
        return ch
    mapped = ch.translate(_CONFUSABLES)
    if mapped != ch:
        return mapped
    for form in ("NFKC", "NFKD"):
        norm = unicodedata.normalize(form, ch)
        if norm and norm[0].isascii() and norm[0].isalnum():
            return norm[0]
    return ch


def fold_confusables(text: str) -> str:
    """Length-preserving fold of fullwidth, accented and cross-script look-alike letters to ASCII."""
    return "".join(_fold_char(ch) for ch in text)


# Token boundaries for alias matching (DEFECT-13). An alias matches case-insensitively,
# but only where it starts and ends at a boundary. A boundary is either
#   * a non-alphanumeric character or the edge of the text (as before), or
#   * a compound/camel-case seam in the TEXT: lowercase->Uppercase ("PoweredByX",
#     "WorkspaceEngineGPT") or a letter<->digit transition ("Elicit2", "v2Elicit").
# The case test is scoped case-sensitive ((?-i:...)) so it looks at the real letters.
# Ordinary words that merely contain an alias ("elicited", "unconsensual") have no seam
# and are not matched. Limits (documented): an all-lowercase or all-uppercase fusion
# with no seam ("workspaceenginegpt", "SIMSYSAGPT") is not detected.
_LEFT_BOUNDARY = (r"(?:(?<![A-Za-z0-9])|(?-i:(?<=[a-z])(?=[A-Z]))"
                  r"|(?<=[A-Za-z])(?=[0-9])|(?<=[0-9])(?=[A-Za-z]))")
_RIGHT_BOUNDARY = (r"(?:(?![A-Za-z0-9])|(?-i:(?<=[a-z])(?=[A-Z]))"
                   r"|(?<=[A-Za-z])(?=[0-9])|(?<=[0-9])(?=[A-Za-z]))")


def _alias_pattern(alias: str) -> re.Pattern[str] | None:
    """Match an alias even when its characters are split by punctuation, spaces or
    zero-width characters ("C o n s e n s u s", "consensus.app"), at token boundaries
    or camel-case/letter-digit compound seams ("ConsensusGPT", "PoweredByConsensus")."""
    chars = re.sub(rf"[^{_ALNUM}]", "", fold_confusables(alias))
    if len(chars) < 3:
        return None
    body = r"[^A-Za-z0-9]*".join(re.escape(c) for c in chars)
    return re.compile(rf"{_LEFT_BOUNDARY}{body}{_RIGHT_BOUNDARY}", re.IGNORECASE)


def _alias_patterns(aliases: Iterable[str]) -> list[re.Pattern[str]]:
    unique = sorted({a.strip() for a in aliases if isinstance(a, str) and a.strip()}, key=lambda a: (-len(a), a))
    return [p for p in (_alias_pattern(a) for a in unique) if p is not None]


def _redact(text: str, patterns: list[re.Pattern[str]]) -> tuple[str, int]:
    """Redact alias matches found on the confusable-folded text, splicing the original."""
    count = 0
    for pattern in patterns:
        spans = [m.span() for m in pattern.finditer(fold_confusables(text))]
        for start, end in reversed(spans):
            text = text[:start] + REDACTION_PLACEHOLDER + text[end:]
        count += len(spans)
    return text, count


# ------------------------------------------------------------- citation years

_YEAR_RE = re.compile(r"^(\d{4})(?:\.0+)?$")
_ISO_DATE_RE = re.compile(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?(?:[T ].*)?$")
YEAR_MIN, YEAR_MAX = 1000, 2999


def citation_year_status(value: Any, time_cutoff: str) -> str:
    """Classify a citation's publication year against a question's ISO time cutoff.

    Accepts int, integral float, numeric string ("2027", "2027.0") and ISO date strings
    ("2027", "2027-03", "2026-09-01", "2026-09-01T00:00:00Z"). Returns one of
    ``after_cutoff``, ``within_cutoff``, ``year_not_reported`` (missing/blank) or
    ``year_unverifiable`` (present but unparseable / implausible). Never silently "ok"
    (DEFECT-12). A full date is compared to the full cutoff date; a bare year or
    year-month only when it is unambiguous.
    """
    if value is None or (isinstance(value, str) and not value.strip()):
        return "year_not_reported"
    year = month = day = None
    if isinstance(value, bool):
        return "year_unverifiable"
    if isinstance(value, int):
        year = value
    elif isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            return "year_unverifiable"
        year = int(value)
    elif isinstance(value, str):
        text = value.strip()
        m = _YEAR_RE.match(text)
        if m:
            year = int(m.group(1))
        else:
            m = _ISO_DATE_RE.match(text)
            if not m:
                return "year_unverifiable"
            year = int(m.group(1))
            month = int(m.group(2)) if m.group(2) else None
            day = int(m.group(3)) if m.group(3) else None
            try:
                if day is not None:
                    datetime(year, month, day)
                elif month is not None and not 1 <= month <= 12:
                    raise ValueError
            except ValueError:
                return "year_unverifiable"
    else:
        return "year_unverifiable"
    if not YEAR_MIN <= year <= YEAR_MAX:
        return "year_unverifiable"
    c_year, c_month, c_day = (int(x) for x in time_cutoff.split("-"))
    if day is not None:
        return "after_cutoff" if (year, month, day) > (c_year, c_month, c_day) else "within_cutoff"
    if month is not None:
        return "after_cutoff" if (year, month) > (c_year, c_month) else "within_cutoff"
    return "after_cutoff" if year > c_year else "within_cutoff"


# ----------------------------------------------------------------- run health

def _health_flag(value: Any) -> bool | None | str:
    """True/False for a recognisable flag, None when absent, "unparseable" otherwise."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().casefold() in {"true", "yes", "1"}:
        return True
    if isinstance(value, str) and value.strip().casefold() in {"false", "no", "0"}:
        return False
    return "unparseable"


def _health_status(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip().casefold()
    return text if text in RUN_HEALTH_KNOWN_STATUSES else "unrecognised"


def run_health_record(submission: dict[str, Any]) -> dict[str, Any]:
    """Derive a sanitised run-health record from a submission (DEFECT-14).

    Reads ``run_health`` (preferred) and ``metadata``; a nested ``model_diagnostics``
    object as emitted by the engine is understood too. Only whitelisted keys are kept,
    and string values are reduced to a fixed vocabulary so nothing free-form (model
    names, vendor strings) is carried. ``status`` is ``degraded`` if any signal says so,
    ``unverifiable`` if a signal is present but unreadable, ``healthy`` if signals are
    present and clean, and ``not_reported`` when no signal was supplied.
    """
    signals: dict[str, Any] = {}
    for source_name in ("metadata", "run_health"):  # run_health wins on conflicts
        source = submission.get(source_name)
        if not isinstance(source, dict):
            continue
        diag = source.get("model_diagnostics")
        if isinstance(diag, dict):
            signals["model_diagnostics.degraded"] = _health_flag(diag.get("degraded"))
            for comp, key in (("semantic", "semantic_ranking_status"), ("reranker", "reranker_status")):
                inner = diag.get(comp)
                if isinstance(inner, dict):
                    signals[key] = _health_status(inner.get("status"))
        for key in RUN_HEALTH_FLAG_KEYS:
            if key in source:
                signals[key] = _health_flag(source.get(key))
        for key in RUN_HEALTH_STATUS_KEYS:
            if key in source:
                signals[key] = _health_status(source.get(key))
    signals = {k: v for k, v in sorted(signals.items()) if v is not None}
    if not signals:
        status = "not_reported"
    elif any(v is True or v in RUN_HEALTH_FAILED_STATUSES for v in signals.values()):
        status = "degraded"
    elif any(v in {"unparseable", "unrecognised"} for v in signals.values()):
        status = "unverifiable"
    else:
        status = "healthy"
    return {"status": status, "signals": signals}


# --------------------------------------------------------------------- 1. freeze

def _question_record(q: dict[str, Any]) -> dict[str, Any]:
    qid = str(q.get("question_id") or "").strip()
    text = str(q.get("text") or "").strip()
    topic = str(q.get("topic") or "").strip()
    if not qid or not text or not topic:
        raise ValueError("every question needs non-empty question_id, text and topic")
    constraints = q.get("corpus_constraints")
    if not isinstance(constraints, dict):
        raise ValueError(f"question {qid}: corpus_constraints must be an object (use {{}} for none)")
    return {"question_id": qid, "text": text, "topic": topic,
            "time_cutoff": _parse_date(q.get("time_cutoff"), f"question {qid} time_cutoff"),
            "corpus_constraints": json.loads(_canonical_json(constraints))}


def question_hash(record: dict[str, Any]) -> str:
    return _sha256(_canonical_json(_question_record(record)))


def _manifest_body_hash(manifest: dict[str, Any]) -> str:
    body = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
    return _sha256(_canonical_json(body))


def freeze_question_set(questions: list[dict[str, Any]], *, frozen_at_utc: str) -> dict[str, Any]:
    """Content-hash the question set. Freezing must precede any output collection."""
    frozen = _parse_utc(frozen_at_utc, "frozen_at_utc")
    if not isinstance(questions, list) or not questions:
        raise ValueError("a question set needs at least one question")
    records = [_question_record(q) for q in questions if isinstance(q, dict)]
    if len(records) != len(questions):
        raise ValueError("every question must be an object")
    ids = [r["question_id"] for r in records]
    if len(set(ids)) != len(ids):
        raise ValueError("question_id values must be unique")
    for r in records:
        if r["time_cutoff"] > frozen.date().isoformat():
            raise ValueError(f"question {r['question_id']}: time_cutoff is after the freeze date")
    hashes = {r["question_id"]: _sha256(_canonical_json(r)) for r in records}
    manifest = {
        "schema_version": SCHEMA_VERSION, "artifact": "frozen_question_set",
        "frozen_at_utc": frozen.isoformat(), "question_count": len(records),
        "questions": records, "question_sha256": hashes,
        "question_set_sha256": _sha256(_canonical_json(sorted(hashes.items()))),
    }
    manifest["manifest_sha256"] = _manifest_body_hash(manifest)
    return manifest


def verify_question_manifest(manifest: dict[str, Any],
                             current_questions: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Detect tampering with the manifest and edits to questions after the freeze."""
    reasons: list[str] = []
    if not isinstance(manifest, dict) or manifest.get("artifact") != "frozen_question_set":
        return {"valid": False, "reasons": ["not_a_frozen_question_set"]}
    if manifest.get("manifest_sha256") != _manifest_body_hash(manifest):
        reasons.append("manifest_hash_mismatch")
    try:
        _parse_utc(manifest.get("frozen_at_utc"), "frozen_at_utc")
        records = [_question_record(q) for q in manifest.get("questions") or []]
    except ValueError as exc:
        return {"valid": False, "reasons": [f"malformed_manifest: {exc}"]}
    hashes = {r["question_id"]: _sha256(_canonical_json(r)) for r in records}
    if hashes != manifest.get("question_sha256"):
        reasons.append("question_hash_mismatch")
    if manifest.get("question_set_sha256") != _sha256(_canonical_json(sorted(hashes.items()))):
        reasons.append("question_set_hash_mismatch")
    if current_questions is not None:
        try:
            current = {str(q.get("question_id")): question_hash(q) for q in current_questions}
        except (ValueError, AttributeError):
            reasons.append("current_questions_malformed")
        else:
            if set(current) != set(hashes):
                reasons.append("question_set_membership_changed_after_freeze")
            edited = sorted(q for q in current if q in hashes and current[q] != hashes[q])
            if edited:
                reasons.append("questions_edited_after_freeze:" + ",".join(edited))
    return {"valid": not reasons, "reasons": reasons}


def _require_valid_manifest(manifest: dict[str, Any]) -> None:
    check = verify_question_manifest(manifest)
    if not check["valid"]:
        raise ValueError("frozen question manifest failed verification: " + "; ".join(check["reasons"]))


# --------------------------------------------------------------------- 2. intake

def register_outputs(manifest: dict[str, Any], systems: list[dict[str, Any]],
                     submissions: list[dict[str, Any]], *, salt: str,
                     registered_at_utc: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Blind and register system outputs. Returns (intake, sealed_key).

    The whole intake is refused if any submission violates the protocol: dropping
    individual outputs silently would let selective collection bias the comparison.
    """
    _require_valid_manifest(manifest)
    if not isinstance(salt, str) or len(salt) < 16:
        raise ValueError("salt must be a secret string of at least 16 characters")
    frozen = _parse_utc(manifest["frozen_at_utc"], "frozen_at_utc")
    registered = _parse_utc(registered_at_utc, "registered_at_utc")
    if registered <= frozen:
        raise ValueError("intake registration must happen after the question set was frozen")
    questions = {q["question_id"]: q for q in manifest["questions"]}

    registry: dict[str, dict[str, Any]] = {}
    alias_owner: dict[str, str] = {}
    for system in systems:
        label = str(system.get("system_label") or "").strip()
        kind = system.get("system_kind")
        if not label or kind not in SYSTEM_KINDS:
            raise ValueError(f"system {label!r}: needs system_label and system_kind in {sorted(SYSTEM_KINDS)}")
        if label.casefold() in {k.casefold() for k in registry}:
            raise ValueError(f"system {label!r} declared twice")
        if kind == "synthetic" and system.get("synthetic_disclosure") is not True:
            raise ValueError(f"synthetic system {label!r} must set synthetic_disclosure: true")
        if kind != "synthetic" and system.get("synthetic_disclosure") is True:
            raise ValueError(f"system {label!r} declares synthetic_disclosure but kind is {kind!r}")
        aliases = sorted({label, *[str(a).strip() for a in system.get("aliases") or [] if str(a).strip()]})
        for alias in aliases:
            key = re.sub(rf"[^{_ALNUM}]", "", fold_confusables(alias)).casefold()
            if len(key) < 3:
                raise ValueError(f"system {label!r}: alias {alias!r} is too short to detect reliably")
            if alias_owner.get(key, label) != label:
                raise ValueError(f"alias {alias!r} is shared by two systems")
            alias_owner[key] = label
        declared = system.get("degraded_runs_declared", False)
        if not isinstance(declared, bool):
            raise ValueError(f"system {label!r}: degraded_runs_declared must be true or false")
        registry[label] = {"system_label": label, "system_kind": kind, "aliases": aliases,
                           "degraded_runs_declared": declared,
                           "system_id": _hmac_id(salt, "S-", "system\x1f" + label, 12)}
    if len(registry) < 1:
        raise ValueError("at least one system must be declared")
    all_patterns = _alias_patterns(a for s in registry.values() for a in s["aliases"])

    problems: list[str] = []
    seen: set[tuple[str, str]] = set()
    outputs: list[dict[str, Any]] = []
    sealed_outputs: dict[str, dict[str, Any]] = {}
    for index, sub in enumerate(submissions):
        where = f"submission {index}"
        if not isinstance(sub, dict):
            problems.append(f"{where}: not an object")
            continue
        label = str(sub.get("system_label") or "").strip()
        qid = str(sub.get("question_id") or "").strip()
        where = f"submission {index} ({label}/{qid})"
        system = registry.get(label)
        if system is None:
            problems.append(f"{where}: undeclared system")
            continue
        question = questions.get(qid)
        if question is None:
            problems.append(f"{where}: question not in frozen set")
            continue
        if (label, qid) in seen:
            problems.append(f"{where}: duplicate output for system/question")
            continue
        seen.add((label, qid))
        missing = [f for f in REQUIRED_COLLECTION_FIELDS[system["system_kind"]] if not str(sub.get(f) or "").strip()]
        if missing:
            problems.append(f"{where}: missing collection record fields {missing}")
            continue
        try:
            collected = _parse_utc(sub.get("collected_at_utc"), "collected_at_utc")
        except ValueError as exc:
            problems.append(f"{where}: {exc}")
            continue
        if collected <= frozen:
            problems.append(f"{where}: output collected before or at the question freeze")
            continue
        if collected > registered:
            problems.append(f"{where}: collected_at_utc is after intake registration")
            continue
        asked = sub.get("question_text_as_asked")
        if not isinstance(asked, str) or not asked.strip():
            problems.append(f"{where}: question_text_as_asked (the exact prompt used) must be recorded")
            continue
        if " ".join(asked.split()) != " ".join(question["text"].split()):
            problems.append(f"{where}: question text as asked differs from the frozen question")
            continue
        abstained = sub.get("abstained")
        if not isinstance(abstained, bool):
            problems.append(f"{where}: abstained must be true or false (abstention is recorded explicitly)")
            continue
        answer = str(sub.get("answer_text") or "")
        if not abstained and not answer.strip():
            problems.append(f"{where}: empty answer must be recorded as an abstention")
            continue
        if sub.get("run_health") is not None and not isinstance(sub.get("run_health"), dict):
            problems.append(f"{where}: run_health must be an object")
            continue
        raw_citations = sub.get("citations") or []
        if not isinstance(raw_citations, list) or not all(isinstance(c, dict) for c in raw_citations):
            problems.append(f"{where}: citations must be a list of objects")
            continue
        redacted_answer, redactions = _redact(answer, all_patterns)
        citations = []
        post_cutoff, year_unverifiable, year_missing = [], [], []
        for c_index, cite in enumerate(raw_citations):
            fields = {}
            for field in ("doi", "title", "statement"):
                value, n = _redact(str(cite.get(field) or ""), all_patterns)
                redactions += n
                fields[field] = value
            citations.append({"citation_index": c_index, **fields})
            year_status = citation_year_status(cite.get("year"), question["time_cutoff"])
            {"after_cutoff": post_cutoff, "year_unverifiable": year_unverifiable,
             "year_not_reported": year_missing}.get(year_status, []).append(c_index)
        output_id = _hmac_id(salt, "O-", "output\x1f" + label + "\x1f" + qid, 16)
        outputs.append({"output_id": output_id, "question_id": qid, "abstained": abstained,
                        "answer_text": redacted_answer if not abstained else "", "citations": citations if not abstained else []})
        sealed_outputs[output_id] = {
            "system_id": system["system_id"], "question_id": qid,
            "collected_at_utc": collected.isoformat(),
            "collection_record": {f: sub.get(f) for f in ("product_version", "plan", "collection_method", "collector") if sub.get(f) is not None},
            "redaction_count": redactions, "post_cutoff_citation_indices": post_cutoff,
            "year_unverifiable_citation_indices": year_unverifiable,
            "year_not_reported_citation_indices": year_missing,
            # Sealed only: run health can identify the system, so it never enters the intake.
            "run_health": run_health_record(sub),
            "answer_sha256": _sha256(answer), "dropped_unredacted_metadata": sorted(sub.get("metadata") or {}),
        }
    if problems:
        raise ValueError("intake refused (fail closed):\n  " + "\n  ".join(problems))
    if not outputs:
        raise ValueError("intake refused: no outputs supplied")
    outputs.sort(key=lambda o: o["output_id"])  # ID order carries no system information
    synthetic = any(s["system_kind"] == "synthetic" for s in registry.values())
    sealed_body = {
        "schema_version": SCHEMA_VERSION, "artifact": "sealed_unblinding_key",
        "warning": "Contains system identities. Never share with reviewers before labels are locked.",
        # Secret-derived nonce: the commitment below cannot be brute-forced from guessed labels.
        "commitment_nonce": _hmac_id(salt, "N-", "sealed-key-nonce", 32),
        "systems": {s["system_id"]: {k: s[k] for k in ("system_label", "system_kind", "aliases",
                                                         "degraded_runs_declared")}
                    for s in registry.values()},
        "outputs": sealed_outputs,
    }
    intake = {
        "schema_version": SCHEMA_VERSION, "artifact": "blinded_intake",
        "question_manifest_sha256": manifest["manifest_sha256"],
        "registered_at_utc": registered.isoformat(), "output_count": len(outputs),
        "contains_synthetic_systems": synthetic,
        "synthetic_notice": SYNTHETIC_NOTICE if synthetic else None,
        "sealed_key_commitment": _sha256(_canonical_json(sealed_body)),
        "outputs": outputs,
    }
    intake["intake_sha256"] = _sha256(_canonical_json({k: v for k, v in intake.items() if k != "intake_sha256"}))
    return intake, {**sealed_body, "intake_sha256": intake["intake_sha256"]}


def _verify_intake(intake: dict[str, Any], manifest: dict[str, Any], sealed_key: dict[str, Any]) -> None:
    _require_valid_manifest(manifest)
    if intake.get("artifact") != "blinded_intake":
        raise ValueError("not a blinded intake")
    body = {k: v for k, v in intake.items() if k != "intake_sha256"}
    if intake.get("intake_sha256") != _sha256(_canonical_json(body)):
        raise ValueError("intake hash mismatch (modified after registration)")
    if intake.get("question_manifest_sha256") != manifest.get("manifest_sha256"):
        raise ValueError("intake was registered against a different question manifest")
    if sealed_key.get("intake_sha256") != intake["intake_sha256"]:
        raise ValueError("sealed key does not belong to this intake")
    body = {k: v for k, v in sealed_key.items() if k != "intake_sha256"}
    if _sha256(_canonical_json(body)) != intake.get("sealed_key_commitment"):
        raise ValueError("sealed key was modified after intake (commitment mismatch)")
    systems = sealed_key.get("systems") or {}
    if intake.get("contains_synthetic_systems") is not any(
            s.get("system_kind") == "synthetic" for s in systems.values()):
        raise ValueError("sealed key synthetic labelling disagrees with the intake")
    if set(sealed_key.get("outputs") or {}) != {o["output_id"] for o in intake["outputs"]}:
        raise ValueError("sealed key and intake disagree on output IDs")


# -------------------------------------------------------------------- 3. packets

def _reviewer_visible_projection(value: Any, key: str | None = None) -> Any:
    """The packet as the alias scan sees it (DEFECT-11).

    Harness vocabulary is removed: known harness key *names*, harness constants whose
    value is exactly the harness's own (schema version, artifact name, instructions,
    synthetic notice, dimension names, allowed-label lists) and the redaction
    placeholder. Everything else - answers, citations, question text, topics, corpus
    constraints, reviewer IDs, unknown keys and any non-constant value of a harness
    key - stays, in the original order, so cross-field and split-character leaks are
    still caught exactly as before.
    """
    if key in _PACKET_HARNESS_CONSTANTS and isinstance(value, (str, type(None))) and (
            value is None or value in _PACKET_HARNESS_CONSTANTS[key]):
        return ""
    if key == "allowed_labels" and value in _ALLOWED_LABEL_LISTS:
        return ""
    if isinstance(value, dict):
        return [["" if str(k) in _PACKET_HARNESS_KEYS else str(k), _reviewer_visible_projection(v, str(k))]
                for k, v in value.items()]
    if isinstance(value, list):
        return [_reviewer_visible_projection(v) for v in value]
    if isinstance(value, str):
        return value.replace(REDACTION_PLACEHOLDER, " ")
    return value


def audit_packet_blinding(packet: Any, sealed_key: dict[str, Any]) -> dict[str, Any]:
    """Scan a packet for system identity: forbidden keys, aliases, opaque system IDs.

    The forbidden-key walk and the opaque-ID scan cover the whole packet. The alias scan
    covers reviewer-visible content only (see ``_reviewer_visible_projection``), so a
    system may carry any name - including the product's own - without colliding with
    harness metadata, while every piece of output content is scanned as strictly as before.
    """
    findings: list[str] = []

    def walk(value: Any, path: str) -> None:
        if isinstance(value, dict):
            for key, inner in value.items():
                if str(key).casefold() in FORBIDDEN_PACKET_KEYS:
                    findings.append(f"forbidden_key:{path}/{key}")
                walk(inner, f"{path}/{key}")
        elif isinstance(value, list):
            for i, inner in enumerate(value):
                walk(inner, f"{path}[{i}]")

    walk(packet, "")
    full_text = json.dumps(packet, ensure_ascii=False, sort_keys=True)
    text = fold_confusables(json.dumps(_reviewer_visible_projection(packet), ensure_ascii=False))
    systems = sealed_key.get("systems") or {}
    for system_id, info in systems.items():
        if system_id in full_text:
            findings.append("opaque_system_id_present")
        for pattern in _alias_patterns(info.get("aliases") or [info.get("system_label", "")]):
            if pattern.search(text):
                findings.append("system_alias_present")
                break
    return {"blinded": not findings, "findings": sorted(set(findings))}


def build_reviewer_packets(intake: dict[str, Any], manifest: dict[str, Any], sealed_key: dict[str, Any],
                           reviewer_ids: list[str], *, seed: int) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Return ({reviewer_id: packet}, packet_registry). Refuses to emit leaky packets."""
    _verify_intake(intake, manifest, sealed_key)
    normalized = [normalize_reviewer_id(r) for r in reviewer_ids]
    if not normalized or "" in normalized or len(set(normalized)) != len(normalized):
        raise ValueError("reviewer IDs must be non-empty and distinct (case/whitespace-insensitive)")
    if len(normalized) < THRESHOLD_FLOORS["min_reviewers_per_unit"]:
        raise ValueError("at least two independent reviewers are required")
    questions = {q["question_id"]: q for q in manifest["questions"]}
    items = []
    for output in intake["outputs"]:
        q = questions[output["question_id"]]
        units = [] if output["abstained"] else [
            {"unit_id": output["output_id"], "dimension": d, "allowed_labels": list(OUTPUT_DIMENSIONS[d])}
            for d in OUTPUT_DIMENSIONS
        ] + [
            {"unit_id": f"{output['output_id']}#c{c['citation_index']}", "dimension": CITATION_DIMENSION,
             "allowed_labels": list(CITATION_LABELS)} for c in output["citations"]
        ]
        items.append({"item_id": output["output_id"], "question_id": q["question_id"], "question_text": q["text"],
                      "topic": q["topic"], "time_cutoff": q["time_cutoff"],
                      "corpus_constraints": q["corpus_constraints"], "abstained": output["abstained"],
                      "answer_text": output["answer_text"], "citations": output["citations"],
                      "units_to_label": units})
    packets: dict[str, dict[str, Any]] = {}
    registry: dict[str, Any] = {"schema_version": SCHEMA_VERSION, "artifact": "packet_registry",
                                "intake_sha256": intake["intake_sha256"], "packets": {}}
    for reviewer in sorted(normalized):
        order = list(items)
        random.Random(f"{seed}\x1f{reviewer}").shuffle(order)
        packet = {
            "schema_version": SCHEMA_VERSION, "artifact": "blinded_reviewer_packet",
            "reviewer_id": reviewer, "blinded": True,
            "instructions": PACKET_INSTRUCTIONS,
            "synthetic_notice": intake.get("synthetic_notice"),
            "items": order,
        }
        audit = audit_packet_blinding(packet, sealed_key)
        if not audit["blinded"]:
            raise ValueError(f"packet for {reviewer} refused: identity leak {audit['findings']}")
        packet["packet_sha256"] = _sha256(_canonical_json(packet))
        packets[reviewer] = packet
        registry["packets"][packet["packet_sha256"]] = {"reviewer_id": reviewer, "blinded": True,
                                                         "item_count": len(order)}
    return packets, registry


# ---------------------------------------------------------------- 4. gold labels

def fleiss_kappa(unit_labels: dict[str, list[str]]) -> dict[str, Any]:
    """Fleiss (1971) kappa over units that share the modal number of raters (>=2)."""
    counts = Counter(len(v) for v in unit_labels.values() if len(v) >= 2)
    if not counts:
        return {"fleiss_kappa": None, "units": 0, "raters_per_unit": None, "reason": "no_multiply_rated_units"}
    raters = max(counts, key=lambda m: (counts[m], m))
    units = [v for v in unit_labels.values() if len(v) == raters]
    categories = sorted({label for v in units for label in v})
    n_units = len(units)
    p_i = []
    totals = Counter()
    for labels in units:
        c = Counter(labels)
        totals.update(c)
        p_i.append((sum(x * x for x in c.values()) - raters) / (raters * (raters - 1)))
    p_bar = sum(p_i) / n_units
    p_e = sum((totals[k] / (n_units * raters)) ** 2 for k in categories)
    if math.isclose(p_e, 1.0):
        return {"fleiss_kappa": None, "units": n_units, "raters_per_unit": raters,
                "reason": "undefined_single_category_no_variance"}
    return {"fleiss_kappa": (p_bar - p_e) / (1 - p_e), "units": n_units, "raters_per_unit": raters,
            "observed_agreement": p_bar, "chance_agreement": p_e}


def resolve_gold_labels(intake: dict[str, Any], label_rows: list[dict[str, Any]], *,
                        packet_registry: dict[str, Any], adjudications: dict[str, Any] | None = None,
                        unblinded_reviewers: Iterable[str] = ()) -> dict[str, Any]:
    """Validate reviewer labels and reconcile them into gold labels per dimension."""
    if packet_registry.get("intake_sha256") != intake.get("intake_sha256"):
        raise ValueError("packet registry belongs to a different intake")
    exposed = {normalize_reviewer_id(r) for r in unblinded_reviewers}
    units: dict[str, str] = {}
    for output in intake["outputs"]:
        if output["abstained"]:
            continue
        for d in OUTPUT_DIMENSIONS:
            units[f"{output['output_id']}::{d}"] = d
        for c in output["citations"]:
            units[f"{output['output_id']}#c{c['citation_index']}::{CITATION_DIMENSION}"] = CITATION_DIMENSION
    abstained_ids = {o["output_id"] for o in intake["outputs"] if o["abstained"]}
    packets = packet_registry.get("packets") or {}
    excluded: list[dict[str, Any]] = []
    by_dimension: dict[str, list[dict[str, Any]]] = defaultdict(list)
    seen: set[tuple[str, str]] = set()
    for index, row in enumerate(label_rows):
        if not isinstance(row, dict):
            raise ValueError(f"label row {index} is not an object")
        reviewer = normalize_reviewer_id(row.get("reviewer_id"))
        unit = str(row.get("unit_id") or "").strip()
        dimension = str(row.get("dimension") or "").strip()
        label = str(row.get("label") if row.get("label") is not None else "").strip()
        if not reviewer or not unit or dimension not in DIMENSIONS:
            raise ValueError(f"label row {index}: needs reviewer_id, unit_id and a known dimension")
        key = f"{unit}::{dimension}"
        if key not in units:
            if unit.split("#", 1)[0] in abstained_ids:
                excluded.append({"row": index, "reason": "abstained_output_has_no_label_units"})
                continue
            raise ValueError(f"label row {index}: unknown unit {unit!r} for dimension {dimension!r}")
        if label not in DIMENSIONS[dimension]:
            raise ValueError(f"label row {index}: label {label!r} not allowed for {dimension}")
        if (key, reviewer) in seen:
            raise ValueError(f"label row {index}: reviewer {reviewer!r} labelled {key} more than once")
        seen.add((key, reviewer))
        packet = packets.get(str(row.get("packet_sha256") or ""))
        if packet is None or normalize_reviewer_id(packet.get("reviewer_id")) != reviewer or packet.get("blinded") is not True:
            excluded.append({"row": index, "reviewer_id": reviewer, "reason": "label_not_from_blinded_packet_issued_to_reviewer"})
            continue
        if reviewer in exposed:
            excluded.append({"row": index, "reviewer_id": reviewer, "reason": "reviewer_exposed_to_system_identity"})
            continue
        by_dimension[dimension].append({
            "case_id": key, "reviewer_id": reviewer, "label": label,
            "qualified_expert": row.get("qualified_expert") is True,
            "independence_attested": row.get("independence_attested") is True,
            "conflict_of_interest_declared": row.get("conflict_of_interest_declared") is True,
        })
    adjudication_map: dict[str, dict[str, Any]] = {}
    for key, value in (adjudications or {}).items():
        if isinstance(value, dict):
            reviewer = normalize_reviewer_id(value.get("reviewer_id"))
            if reviewer in exposed:
                excluded.append({"unit": key, "reason": "adjudicator_exposed_to_system_identity"})
                continue
            label = str(value.get("label") if value.get("label") is not None else "")
            dimension = key.rsplit("::", 1)[-1]
            if key not in units or label not in DIMENSIONS.get(dimension, ()):
                raise ValueError(f"adjudication for {key!r}: unknown unit or label {label!r}")
            adjudication_map[key] = {**value, "reviewer_id": reviewer, "label": label}
    gold: dict[str, str] = {}
    unresolved: list[dict[str, Any]] = []
    agreement: dict[str, Any] = {}
    attestation_complete = True
    reviewers_used: set[str] = set()
    primary_reviewer_counts: list[int] = []
    for dimension in DIMENSIONS:
        rows = by_dimension.get(dimension, [])
        result = adjudicate_reviewer_labels(
            rows, adjudications={k: v for k, v in adjudication_map.items() if units.get(k) == dimension})
        for row in result["adjudicated"]:
            gold[row["case_id"]] = row["gold_label"]
            reviewers_used.update(row["reviewer_ids"])
            primary_reviewer_counts.append(len(row["reviewer_labels"]))
            attestation_complete &= bool(row["reviewer_independence_attested"] and row["conflict_of_interest_declared"])
        unresolved.extend(result["unresolved"])
        unit_labels: dict[str, list[str]] = defaultdict(list)
        for row in rows:
            unit_labels[row["case_id"]].append(row["label"])
        fleiss = fleiss_kappa(unit_labels)
        agreement[dimension] = {"cohen_kappa_mean_pairwise": result["reviewer_agreement"]["cohen_kappa"],
                                "observed_agreement": result["reviewer_agreement"]["observed_agreement"],
                                "paired_unit_count": result["reviewer_agreement"]["paired_case_count"],
                                **fleiss}
    # Units nobody labelled are unresolved too (never silently treated as wrong or right).
    for key in sorted(units):
        if key not in gold and not any(u.get("case_id") == key for u in unresolved):
            unresolved.append({"case_id": key, "reason": "no_labels"})
    return {"intake_sha256": intake.get("intake_sha256"), "gold": gold, "unresolved": unresolved, "excluded_labels": excluded, "agreement": agreement,
            "required_units": units, "reviewer_attestations_complete": attestation_complete and bool(gold),
            "reviewers_used": sorted(reviewers_used),
            "min_primary_reviewers_per_resolved_unit": min(primary_reviewer_counts) if primary_reviewer_counts else None}


# ------------------------------------------------------------------ 5. scoring

def _quantile(sorted_values: list[float], q: float) -> float:
    """Hyndman-Fan type 7 (linear interpolation) quantile."""
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = (len(sorted_values) - 1) * q
    lo = math.floor(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def bootstrap_ci(values: list[float | None], indices: list[list[int]], *, alpha: float = 0.05) -> dict[str, Any]:
    """Percentile bootstrap of the mean over defined per-question values.

    ``indices`` are resamples of question positions shared across systems, so every
    system (and every paired difference) sees the same resampled question sets.
    """
    defined = [v for v in values if v is not None]
    point = _mean(defined)
    if point is None:
        return {"estimate": None, "ci_low": None, "ci_high": None, "n": 0}
    stats = []
    for sample in indices:
        picked = [values[i] for i in sample if values[i] is not None]
        if picked:
            stats.append(sum(picked) / len(picked))
    stats.sort()
    low, high = _quantile(stats, alpha / 2), _quantile(stats, 1 - alpha / 2)
    return {"estimate": point, "ci_low": low, "ci_high": high, "n": len(defined),
            "replicates_used": len(stats)}


def _resample_indices(n: int, reps: int, seed: Any) -> list[list[int]]:
    rng = random.Random(seed)
    return [[rng.randrange(n) for _ in range(n)] for _ in range(reps)]


def _per_question_values(output: dict[str, Any] | None, gold: dict[str, str]) -> dict[str, float | None]:
    values: dict[str, float | None] = {m: None for m in METRICS}
    if output is None:
        return values
    oid = output["output_id"]
    if output["abstained"]:
        values.update({"abstention_rate": 1.0, "correct_rate": 0.0, "partially_correct_rate": 0.0,
                       "incorrect_rate": 0.0})
        return values
    values["abstention_rate"] = 0.0
    finding = gold.get(f"{oid}::finding_extraction")
    if finding is not None:
        values["correct_rate"] = float(finding == "correct")
        values["partially_correct_rate"] = float(finding == "partially_correct")
        values["incorrect_rate"] = float(finding == "incorrect")
        values["correct_given_attempted"] = float(finding == "correct")
    relevance = gold.get(f"{oid}::relevance")
    if relevance is not None:
        values["relevance_mean"] = int(relevance) / 2
    contradiction = gold.get(f"{oid}::contradiction_detection")
    if contradiction is not None and contradiction != "not_applicable":
        values["contradiction_accuracy"] = float(contradiction == "correct")
    missing = gold.get(f"{oid}::missing_key_evidence")
    if missing is not None:
        values["missing_key_evidence_rate"] = float(missing == "key_missing")
    cites = [gold.get(f"{oid}#c{c['citation_index']}::{CITATION_DIMENSION}") for c in output["citations"]]
    verifiable = [c for c in cites if c is not None and c != "unverifiable"]
    if verifiable:
        values["citation_support_precision"] = sum(c == "exists_and_supports" for c in verifiable) / len(verifiable)
        values["fabricated_citation_rate"] = sum(c == "does_not_exist" for c in verifiable) / len(verifiable)
    return values


def validate_thresholds(thresholds: dict[str, Any] | None) -> dict[str, Any]:
    merged = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
    unknown = set(merged) - set(DEFAULT_THRESHOLDS)
    if unknown:
        raise ValueError(f"unknown ranking thresholds: {sorted(unknown)}")
    for key, floor in THRESHOLD_FLOORS.items():
        value = merged[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < floor:
            raise ValueError(f"threshold {key}={value!r} is below the non-negotiable floor {floor}")
    if merged["min_gold_coverage"] > 1 or merged["min_kappa"] > 1:
        raise ValueError("coverage and kappa thresholds cannot exceed 1")
    return merged


def evaluate_ranking_gate(*, question_count: int, system_count: int, synthetic_present: bool,
                          complete_outputs: bool, min_coverage: float | None,
                          kappas: dict[str, float | None], attestations_complete: bool,
                          thresholds: dict[str, Any], min_reviewers_seen: int | None,
                          undeclared_unhealthy_systems: Iterable[str] = ()) -> dict[str, Any]:
    """``undeclared_unhealthy_systems``: systems with a degraded or unverifiable run (or,
    for this workspace, a run without run health) that did not set
    ``degraded_runs_declared`` (DEFECT-14)."""
    t = validate_thresholds(thresholds)
    unhealthy = sorted(set(undeclared_unhealthy_systems))
    defined = [k for k in kappas.values()]
    checks = {
        "enough_questions": question_count >= t["min_questions"],
        "enough_systems": system_count >= t["min_systems"],
        "every_system_answered_or_abstained_on_every_question": bool(complete_outputs),
        "gold_coverage_met": min_coverage is not None and min_coverage >= t["min_gold_coverage"],
        "inter_rater_agreement_reported_and_sufficient": bool(defined) and all(
            k is not None and k >= t["min_kappa"] for k in defined),
        "reviewer_independence_and_conflicts_attested": bool(attestations_complete),
        "min_reviewers_per_unit_met": min_reviewers_seen is not None and min_reviewers_seen >= t["min_reviewers_per_unit"],
        "no_synthetic_systems": not synthetic_present,
        "no_undeclared_degraded_runs": not unhealthy,
    }
    failed = sorted(name for name, ok in checks.items() if not ok)
    return {"passed": not failed, "checks": checks, "failed_checks": failed, "thresholds": t,
            "undeclared_unhealthy_systems": unhealthy}


def _display(system_id: str, info: dict[str, Any]) -> str:
    return info["system_label"] + (" [SYNTHETIC]" if info["system_kind"] == "synthetic" else "")


def score_programme(manifest: dict[str, Any], intake: dict[str, Any], sealed_key: dict[str, Any],
                    gold_result: dict[str, Any], *, seed: int, reps: int = 2000,
                    thresholds: dict[str, Any] | None = None, primary_metric: str = "correct_rate",
                    max_failure_examples: int = 5) -> dict[str, Any]:
    """Score blinded outputs against resolved gold labels and apply the ranking gate."""
    _verify_intake(intake, manifest, sealed_key)
    if gold_result.get("intake_sha256") != intake["intake_sha256"]:
        raise ValueError("gold labels were resolved against a different intake")
    t = validate_thresholds(thresholds)
    if primary_metric not in METRICS:
        raise ValueError(f"primary_metric must be one of {METRICS}")
    if not isinstance(reps, int) or reps < 100:
        raise ValueError("reps must be an integer >= 100")
    questions = [q["question_id"] for q in manifest["questions"]]
    topic_of = {q["question_id"]: q["topic"] for q in manifest["questions"]}
    systems = sealed_key["systems"]
    gold = gold_result["gold"]
    required = gold_result["required_units"]
    by_sq: dict[tuple[str, str], dict[str, Any]] = {}
    for output in intake["outputs"]:
        sid = sealed_key["outputs"][output["output_id"]]["system_id"]
        by_sq[(sid, output["question_id"])] = output
    indices = _resample_indices(len(questions), reps, f"{seed}\x1fall")
    topics = sorted(set(topic_of.values()))
    topic_q = {topic: [i for i, q in enumerate(questions) if topic_of[q] == topic] for topic in topics}

    per_system: dict[str, Any] = {}
    values: dict[str, dict[str, list[float | None]]] = {}
    coverage: dict[str, Any] = {}
    failures: dict[str, list[dict[str, Any]]] = {}
    run_health: dict[str, dict[str, Any]] = {}
    complete = True
    for sid in sorted(systems):
        info = systems[sid]
        rows = [_per_question_values(by_sq.get((sid, q)), gold) for q in questions]
        values[sid] = {m: [r[m] for r in rows] for m in METRICS}
        outs = [by_sq.get((sid, q)) for q in questions]
        missing_outputs = sum(o is None for o in outs)
        complete &= missing_outputs == 0
        attempted = [o for o in outs if o is not None and not o["abstained"]]
        findings = Counter(gold.get(f"{o['output_id']}::finding_extraction", "unjudged") for o in attempted)
        dim_cov = {}
        own = {o["output_id"] for o in outs if o is not None}
        for dimension in DIMENSIONS:
            req = [k for k, d in required.items() if d == dimension and k.split("#", 1)[0].split("::", 1)[0] in own]
            dim_cov[dimension] = {"required": len(req), "resolved": sum(k in gold for k in req),
                                  "coverage": (sum(k in gold for k in req) / len(req)) if req else None}
        req_all = sum(v["required"] for v in dim_cov.values())
        res_all = sum(v["resolved"] for v in dim_cov.values())
        defined_cov = [v["coverage"] for v in dim_cov.values() if v["coverage"] is not None]
        coverage[sid] = {"by_dimension": dim_cov, "overall": (res_all / req_all) if req_all else None,
                         "min_dimension": min(defined_cov) if defined_cov else None}
        metrics = {m: bootstrap_ci(values[sid][m], indices) for m in METRICS}
        slices = {}
        for topic in topics:
            sub_values = {m: [values[sid][m][i] for i in topic_q[topic]] for m in METRICS}
            sub_idx = _resample_indices(len(topic_q[topic]), reps, f"{seed}\x1ftopic\x1f{topic}")
            slices[topic] = {"question_count": len(topic_q[topic]),
                             **{m: bootstrap_ci(sub_values[m], sub_idx) for m in METRICS}}
        sealed = sealed_key["outputs"]
        health = Counter((sealed[o["output_id"]].get("run_health") or {}).get("status", "not_reported")
                         for o in outs if o is not None)
        not_clean = sum(health[s] for s in RUN_HEALTH_NOT_CLEAN)
        if info["system_kind"] == "this_workspace":
            not_clean += health["not_reported"]  # we produce the diagnostics, so we must report them
        declared = info.get("degraded_runs_declared") is True
        run_health[sid] = {"status_counts": dict(sorted(health.items())),
                           "degraded_runs": health["degraded"], "unverifiable_runs": health["unverifiable"],
                           "not_reported_runs": health["not_reported"],
                           "degraded_runs_declared": declared,
                           "flagged": not_clean > 0,
                           "blocks_ranking": not_clean > 0 and not declared}
        per_system[sid] = {
            "system_id": sid, "display_name": _display(sid, info), "system_kind": info["system_kind"],
            "synthetic": info["system_kind"] == "synthetic",
            "counts": {"questions": len(questions), "outputs": len(questions) - missing_outputs,
                       "missing_outputs": missing_outputs,
                       "abstained": sum(1 for o in outs if o is not None and o["abstained"]),
                       "attempted": len(attempted),
                       "correct": findings["correct"], "partially_correct": findings["partially_correct"],
                       "incorrect": findings["incorrect"], "unjudged_attempted": findings["unjudged"],
                       "post_cutoff_citations": sum(len(sealed[o["output_id"]]["post_cutoff_citation_indices"])
                                                    for o in outs if o is not None),
                       "year_unverifiable_citations": sum(
                           len(sealed[o["output_id"]].get("year_unverifiable_citation_indices") or [])
                           for o in outs if o is not None),
                       "year_not_reported_citations": sum(
                           len(sealed[o["output_id"]].get("year_not_reported_citation_indices") or [])
                           for o in outs if o is not None),
                       "identity_redactions": sum(sealed[o["output_id"]]["redaction_count"] for o in outs if o is not None)},
            "run_health": run_health[sid],
            "metrics": metrics, "topic_slices": slices,
        }
        fails = []
        for o in attempted:
            oid = o["output_id"]
            reasons = []
            if gold.get(f"{oid}::finding_extraction") == "incorrect":
                reasons.append("incorrect_finding")
            if gold.get(f"{oid}::missing_key_evidence") == "key_missing":
                reasons.append("key_evidence_missing")
            if gold.get(f"{oid}::contradiction_detection") in {"missed_contradiction", "false_contradiction"}:
                reasons.append(gold[f"{oid}::contradiction_detection"])
            if any(gold.get(f"{oid}#c{c['citation_index']}::{CITATION_DIMENSION}") == "does_not_exist" for c in o["citations"]):
                reasons.append("fabricated_citation")
            if reasons:
                fails.append({"system": _display(sid, info), "question_id": o["question_id"], "item_id": oid,
                              "reasons": reasons, "answer_excerpt": o["answer_text"][:300]})
        fails.sort(key=lambda f: (questions.index(f["question_id"]), f["item_id"]))
        failures[sid] = fails[:max_failure_examples]

    sids = sorted(systems)
    paired = []
    for i, a in enumerate(sids):
        for b in sids[i + 1:]:
            diffs = [None if (x is None or y is None) else x - y
                     for x, y in zip(values[a][primary_metric], values[b][primary_metric])]
            ci = bootstrap_ci(diffs, indices)
            if ci["estimate"] is None:
                verdict = "not_comparable"
            elif ci["ci_low"] > 0 or ci["ci_high"] < 0:
                better = a if (ci["ci_low"] > 0) == HIGHER_IS_BETTER[primary_metric] else b
                verdict = f"{_display(better, systems[better])} better"
            else:
                verdict = "no detectable difference"
            paired.append({"system_a": _display(a, systems[a]), "system_b": _display(b, systems[b]),
                           "metric": primary_metric, "difference_a_minus_b": ci, "verdict": verdict})

    synthetic = any(info["system_kind"] == "synthetic" for info in systems.values())
    kappas = {d: a.get("fleiss_kappa") for d, a in gold_result["agreement"].items()
              if any(dd == d for dd in required.values())}
    covs = [c["min_dimension"] for c in coverage.values()]
    gate = evaluate_ranking_gate(
        question_count=len(questions), system_count=len(systems), synthetic_present=synthetic,
        complete_outputs=complete, min_coverage=None if (not covs or None in covs) else min(covs),
        kappas=kappas, attestations_complete=gold_result.get("reviewer_attestations_complete") is True,
        thresholds=t, min_reviewers_seen=gold_result.get("min_primary_reviewers_per_resolved_unit"),
        undeclared_unhealthy_systems=[_display(sid, systems[sid]) for sid in sids if run_health[sid]["blocks_ranking"]])
    ranking = None
    if gate["passed"]:
        ranking = _rank_tiers(sids, values, primary_metric, paired, systems)
        statement = f"Ranking claim permitted on {primary_metric} (tiers separated only where paired 95% CIs exclude zero)."
    else:
        statement = f"{INSUFFICIENT_EVIDENCE} (failed: {', '.join(gate['failed_checks'])})"
    report = {
        "schema_version": SCHEMA_VERSION, "artifact": "competitive_benchmark_report",
        "evidence_class": ("synthetic_simulation" if all(s["system_kind"] == "synthetic" for s in systems.values())
                           else "mixed_contains_synthetic" if synthetic else "real_collected_outputs"),
        "synthetic_notice": SYNTHETIC_NOTICE if synthetic else None,
        "question_manifest_sha256": manifest["manifest_sha256"], "intake_sha256": intake["intake_sha256"],
        "frozen_at_utc": manifest["frozen_at_utc"],
        "method": {"bootstrap": "percentile, resampling questions with replacement; shared resamples across systems (paired)",
                   "reps": reps, "seed": seed, "alpha": 0.05, "primary_metric": primary_metric,
                   "abstention": "abstained outputs count as neither correct nor incorrect; correct_rate and incorrect_rate use all answered-or-abstained questions",
                   "unjudged": "unresolved gold units are excluded from metric denominators and reported as coverage, never counted as wrong",
                   "run_health": ("degraded or unverifiable runs (and this-workspace runs without run health) are "
                                  "flagged per system and block ranking unless the system declared degraded_runs_declared")},
        "systems": per_system, "run_health": run_health, "gold_coverage": coverage, "agreement": gold_result["agreement"],
        "label_status": {"resolved_units": len(gold), "unresolved_units": len(gold_result["unresolved"]),
                         "excluded_label_rows": len(gold_result["excluded_labels"])},
        "paired_comparisons": paired, "failure_examples": failures,
        "ranking_gate": gate, "ranking_statement": statement, "ranking": ranking,
    }
    return report


def _rank_tiers(sids: list[str], values: dict[str, dict[str, list[float | None]]], metric: str,
                paired: list[dict[str, Any]], systems: dict[str, Any]) -> list[dict[str, Any]]:
    """Order by point estimate; start a new tier only when the paired CI separates neighbours."""
    sign = 1 if HIGHER_IS_BETTER[metric] else -1
    est = {s: _mean([v for v in values[s][metric] if v is not None]) for s in sids}
    order = sorted(sids, key=lambda s: (-(sign * est[s]) if est[s] is not None else math.inf, s))
    verdict = {}
    for row in paired:
        verdict[(row["system_a"], row["system_b"])] = row["verdict"]
        verdict[(row["system_b"], row["system_a"])] = row["verdict"]
    tiers: list[dict[str, Any]] = []
    tier = 1
    for i, s in enumerate(order):
        if i:
            prev = order[i - 1]
            v = verdict.get((_display(prev, systems[prev]), _display(s, systems[s])), "")
            if v.endswith(" better"):
                tier += 1
        tiers.append({"tier": tier, "system": _display(s, systems[s]), "estimate": est[s]})
    return tiers


def render_markdown(report: dict[str, Any]) -> str:
    lines = ["# Competitive benchmark report", ""]
    if report.get("synthetic_notice"):
        lines += [f"> **{report['synthetic_notice']}**", ""]
    lines += [f"- Evidence class: `{report['evidence_class']}`",
              f"- Question manifest: `{report['question_manifest_sha256']}` (frozen {report['frozen_at_utc']})",
              f"- **Ranking statement:** {report['ranking_statement']}", "",
              "| System | Questions | Abstained | Correct | Incorrect | Unjudged | " + report["method"]["primary_metric"] + " (95% CI) |",
              "|---|---|---|---|---|---|---|"]
    for s in report["systems"].values():
        m = s["metrics"][report["method"]["primary_metric"]]
        ci = "n/a" if m["estimate"] is None else f"{m['estimate']:.3f} ({m['ci_low']:.3f}-{m['ci_high']:.3f})"
        c = s["counts"]
        lines.append(f"| {s['display_name']} | {c['questions']} | {c['abstained']} | {c['correct']} | "
                     f"{c['incorrect']} | {c['unjudged_attempted']} | {ci} |")
    flagged = [s for s in report["systems"].values() if (s.get("run_health") or {}).get("flagged")]
    if flagged:
        lines += ["", "Run health flags (degraded, unverifiable or unreported runs):"]
        for s in flagged:
            h = s["run_health"]
            lines.append(f"- {s['display_name']}: degraded={h['degraded_runs']}, unverifiable={h['unverifiable_runs']}, "
                         f"not_reported={h['not_reported_runs']}, declared={'yes' if h['degraded_runs_declared'] else 'no'}")
    lines += ["", "Failed ranking-gate checks: " + (", ".join(report["ranking_gate"]["failed_checks"]) or "none")]
    if report.get("synthetic_notice"):
        lines += ["", f"_{report['synthetic_notice']}_"]
    return "\n".join(lines) + "\n"
