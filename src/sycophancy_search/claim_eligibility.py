"""Evidence eligibility for claim verification (roadmap CV-02).

Before any evidence reaches a verifier it must pass an explicit, versioned
eligibility policy. Ineligible evidence is listed with every reason and is never
sent for a verdict, so it cannot support (or contradict) a claim.

Filters (all deterministic):

* **source type** - search snippets and model output are never eligible (as in
  :func:`claim_verification.split_eligible_evidence`); a policy may narrow the
  allowed source classes further.
* **date** - a publication date window; optionally a date is required.
* **provenance** - an identifier (DOI, PMID, URL, paper id) or a document digest
  must be present, and the passage text must be non-empty. Retracted records are
  excluded.
* **access** - records marked as metadata only, not retrieved, or not lawfully
  accessible are excluded; their text, if any, is not treated as evidence.
* **relevance** - the passage must share at least ``min_relevance_terms``
  content words with the claim.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable
import re

from .claim_checks import content_tokens

POLICY_VERSION = "formidable-evidence-eligibility-v1"
DENIED_ACCESS = frozenset({
    "metadata_only", "not_retrieved", "not_lawfully_accessible", "access_denied", "paywalled_not_retrieved",
    "restricted", "unavailable",
})
_INELIGIBLE_CLASSES = frozenset({"search_snippet", "llm_output"})
_DATE = re.compile(r"^\s*(\d{4})(?:-(\d{1,2})(?:-(\d{1,2}))?)?")


def _parse_date(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and 1000 <= value <= 9999:
        return date(value, 1, 1)
    if isinstance(value, str):
        m = _DATE.match(value)
        if m:
            try:
                return date(int(m.group(1)), int(m.group(2) or 1), int(m.group(3) or 1))
            except ValueError:
                return None
    return None


def _as_date(value: Any, name: str) -> date | None:
    if value is None:
        return None
    parsed = _parse_date(value)
    if parsed is None:
        raise ValueError(f"{name} must be a date, an ISO date string or a year")
    return parsed


@dataclass(frozen=True)
class EligibilityPolicy:
    """What evidence may be used to verify a claim. Defaults are conservative but permissive on dates."""
    allowed_source_classes: frozenset[str] | None = None
    published_after: date | None = None
    published_before: date | None = None
    require_publication_date: bool = False
    require_provenance: bool = True
    require_lawful_access: bool = True
    exclude_retracted: bool = True
    min_relevance_terms: int = 1

    def __post_init__(self) -> None:
        object.__setattr__(self, "published_after", _as_date(self.published_after, "published_after"))
        object.__setattr__(self, "published_before", _as_date(self.published_before, "published_before"))
        if self.allowed_source_classes is not None:
            object.__setattr__(self, "allowed_source_classes", frozenset(self.allowed_source_classes))
        if isinstance(self.min_relevance_terms, bool) or not isinstance(self.min_relevance_terms, int) \
                or self.min_relevance_terms < 0:
            raise ValueError("min_relevance_terms must be a non-negative integer")

    def to_dict(self) -> dict[str, Any]:
        return {
            "policy_version": POLICY_VERSION,
            "allowed_source_classes": sorted(self.allowed_source_classes) if self.allowed_source_classes else None,
            "published_after": self.published_after.isoformat() if self.published_after else None,
            "published_before": self.published_before.isoformat() if self.published_before else None,
            "require_publication_date": self.require_publication_date,
            "require_provenance": self.require_provenance,
            "require_lawful_access": self.require_lawful_access,
            "exclude_retracted": self.exclude_retracted,
            "min_relevance_terms": self.min_relevance_terms,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "EligibilityPolicy":
        if not isinstance(data, dict):
            raise TypeError("eligibility policy must be a mapping")
        if data.get("policy_version") not in (None, POLICY_VERSION):
            raise ValueError(f"unsupported eligibility policy version: {data.get('policy_version')!r}")
        classes = data.get("allowed_source_classes")
        return cls(allowed_source_classes=frozenset(classes) if classes else None,
                   published_after=data.get("published_after"), published_before=data.get("published_before"),
                   require_publication_date=bool(data.get("require_publication_date", False)),
                   require_provenance=bool(data.get("require_provenance", True)),
                   require_lawful_access=bool(data.get("require_lawful_access", True)),
                   exclude_retracted=bool(data.get("exclude_retracted", True)),
                   min_relevance_terms=int(data.get("min_relevance_terms", 1)))


def _row_text(row: dict[str, Any]) -> str:
    for key in ("full_text", "text", "abstract"):
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def _row_date(row: dict[str, Any]) -> date | None:
    for key in ("publication_date", "published_date", "published", "date", "year", "publication_year"):
        if row.get(key) is not None:
            return _parse_date(row.get(key))
    return None


def evidence_ineligibility_reasons(claim: str, row: dict[str, Any], policy: EligibilityPolicy) -> list[str]:
    """Every reason this row may not be used to verify ``claim`` (empty list = eligible)."""
    reasons: list[str] = []
    klass = str(row.get("source_class") or "unknown")
    if klass in _INELIGIBLE_CLASSES:
        reasons.append(f"source_type_ineligible:{klass}")
    elif policy.allowed_source_classes is not None and klass not in policy.allowed_source_classes:
        reasons.append(f"source_type_not_allowed:{klass}")
    published = _row_date(row)
    if published is None:
        if policy.require_publication_date:
            reasons.append("publication_date_missing")
    else:
        if policy.published_after and published < policy.published_after:
            reasons.append("published_before_window")
        if policy.published_before and published > policy.published_before:
            reasons.append("published_after_window")
    if policy.require_provenance:
        identifier = any(isinstance(row.get(k), (str, int)) and not isinstance(row.get(k), bool)
                         and str(row.get(k)).strip() and str(row.get(k)).strip() != "unknown"
                         for k in ("doi", "pmid", "pmcid", "url", "paper_id", "document_sha256", "file_sha256"))
        if not identifier:
            reasons.append("provenance_identifier_missing")
    text = _row_text(row)
    if not text.strip():
        reasons.append("evidence_text_missing")
    if policy.exclude_retracted and (row.get("retracted") is True
                                     or str(row.get("retraction_status") or "").lower() == "retracted"):
        reasons.append("retracted")
    if policy.require_lawful_access:
        access = str(row.get("access_status") or "").strip().lower()
        if access in DENIED_ACCESS:
            reasons.append(f"access_not_eligible:{access}")
        if row.get("lawful_access") is False:
            reasons.append("access_not_lawful")
    if policy.min_relevance_terms and text.strip():
        want = content_tokens(claim)
        needed = min(policy.min_relevance_terms, len(want)) if want else 0
        if needed and len(want & content_tokens(text)) < needed:
            reasons.append("not_relevant_to_claim")
    return reasons


def apply_eligibility(claim: str, evidence: Iterable[dict[str, Any]],
                      policy: EligibilityPolicy | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split evidence rows into (eligible, excluded-with-reasons) under ``policy``."""
    policy = policy or EligibilityPolicy()
    eligible, excluded = [], []
    for row in evidence:
        if not isinstance(row, dict):
            raise TypeError("Evidence rows must be mappings")
        reasons = evidence_ineligibility_reasons(claim, row, policy)
        if reasons:
            excluded.append({"evidence_id": row.get("evidence_id"),
                             "source_class": str(row.get("source_class") or "unknown"),
                             "reasons": reasons, "reason": reasons[0], "policy_version": POLICY_VERSION})
        else:
            eligible.append(row)
    return eligible, excluded
