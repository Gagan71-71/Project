"""Shared cross-facet contract: identifiers, access, licence and typed relationships.

Every classifier here works from explicit evidence only. A missing field stays
``unknown``; a free-to-read landing page is not a licence; a registry hit is not
a verified claim; a title or name that looks similar is never a relationship.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping
import hashlib
import json
import re

# ---------------------------------------------------------------------------
# Access and licence classifications (directive section 6)
# ---------------------------------------------------------------------------

ACCESS_METADATA_ONLY = "metadata_only"
ACCESS_ABSTRACT_AVAILABLE = "abstract_available"
ACCESS_OPEN_FULL_TEXT = "lawful_open_full_text"
ACCESS_RESTRICTED_LOGIN = "institution_or_login_restricted"
ACCESS_PAYWALLED = "paywalled"
ACCESS_EMBARGOED = "embargoed"
ACCESS_UNKNOWN = "unknown_access"

ACCESS_CLASSES = frozenset({
    ACCESS_METADATA_ONLY, ACCESS_ABSTRACT_AVAILABLE, ACCESS_OPEN_FULL_TEXT,
    ACCESS_RESTRICTED_LOGIN, ACCESS_PAYWALLED, ACCESS_EMBARGOED, ACCESS_UNKNOWN,
})
# Records in these classes must not appear in the main result list.
RESTRICTED_ACCESS_CLASSES = frozenset({ACCESS_RESTRICTED_LOGIN, ACCESS_PAYWALLED, ACCESS_EMBARGOED})

LICENCE_UNKNOWN = "licence_unknown"
LICENCE_DECLARED = "licence_declared_by_source"
LICENCE_PUBLIC_DOMAIN_DECLARED = "public_domain_declared_by_source"
LICENCE_CLASSES = frozenset({LICENCE_UNKNOWN, LICENCE_DECLARED, LICENCE_PUBLIC_DOMAIN_DECLARED})

# SPDX-like identifiers for licences that sources commonly declare. The mapping
# is only applied to an explicit licence statement from the source record.
_KNOWN_LICENCE_URIS = {
    "creativecommons.org/licenses/by/4.0": "CC-BY-4.0",
    "creativecommons.org/licenses/by/3.0": "CC-BY-3.0",
    "creativecommons.org/licenses/by-sa/4.0": "CC-BY-SA-4.0",
    "creativecommons.org/licenses/by-nc/4.0": "CC-BY-NC-4.0",
    "creativecommons.org/licenses/by-nc-sa/4.0": "CC-BY-NC-SA-4.0",
    "creativecommons.org/licenses/by-nd/4.0": "CC-BY-ND-4.0",
    "creativecommons.org/licenses/by-nc-nd/4.0": "CC-BY-NC-ND-4.0",
    "creativecommons.org/publicdomain/zero/1.0": "CC0-1.0",
    "opendatacommons.org/licenses/odbl": "ODbL-1.0",
    "opensource.org/licenses/mit": "MIT",
}
_PUBLIC_DOMAIN_IDS = frozenset({"CC0-1.0", "PDDL-1.0", "PUBLIC-DOMAIN"})


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def classify_licence(statements: Iterable[Mapping[str, Any] | str] | None, *,
                     source: str) -> dict[str, Any]:
    """Return a licence classification grounded in explicit source statements.

    ``statements`` are licence entries exactly as the source returned them
    (strings, or mappings with ``uri``/``id``/``name``). Nothing is inferred from
    access, price or a landing page. The result always carries its evidence.
    """
    evidence: list[dict[str, str]] = []
    identifiers: list[str] = []
    for raw in statements or []:
        if isinstance(raw, str):
            entry = {"text": raw.strip()}
        elif isinstance(raw, Mapping):
            entry = {k: str(v).strip() for k, v in raw.items()
                     if k in {"uri", "url", "id", "identifier", "name", "rights", "type", "text"} and v}
        else:
            continue
        if not any(entry.values()):
            continue
        evidence.append(entry)
        joined = " ".join(entry.values()).lower()
        matched = ""
        for fragment, spdx in _KNOWN_LICENCE_URIS.items():
            if fragment in joined:
                matched = spdx
                break
        if not matched:
            raw_id = entry.get("id") or entry.get("identifier") or entry.get("type") or ""
            normalized = raw_id.strip().upper().replace(" ", "-")
            if re.fullmatch(r"CC-?BY(?:-[A-Z]{2})*(?:-\d\.\d)?|CC0(?:-1\.0)?|MIT|ODBL(?:-1\.0)?|PDDL(?:-1\.0)?", normalized):
                matched = normalized.replace("CCBY", "CC-BY")
                if matched == "CC0":
                    matched = "CC0-1.0"
        if matched:
            identifiers.append(matched)
    if not evidence:
        return {"status": LICENCE_UNKNOWN, "identifiers": [], "evidence": [],
                "source": source, "note": "The source record carries no licence statement."}
    status = LICENCE_DECLARED
    if identifiers and all(x in _PUBLIC_DOMAIN_IDS for x in identifiers):
        status = LICENCE_PUBLIC_DOMAIN_DECLARED
    return {"status": status, "identifiers": sorted(set(identifiers)), "evidence": evidence,
            "source": source,
            "note": "Declared by the source record; reuse rights are as stated there and are not independently verified."}


def classify_access(*, has_abstract: bool = False, open_full_text_url: str = "",
                    open_full_text_evidence: str = "", restricted: bool = False,
                    paywalled: bool = False, embargo_until: str = "",
                    metadata_present: bool = True) -> dict[str, Any]:
    """Return an access class from explicit signals.

    ``open_full_text_url`` only counts when ``open_full_text_evidence`` names the
    source statement that the copy is open (for example ``access_right=open``).
    A landing page URL alone never makes a record full-text accessible.
    """
    if embargo_until:
        status = ACCESS_EMBARGOED
    elif paywalled:
        status = ACCESS_PAYWALLED
    elif restricted:
        status = ACCESS_RESTRICTED_LOGIN
    elif open_full_text_url and open_full_text_evidence:
        status = ACCESS_OPEN_FULL_TEXT
    elif has_abstract:
        status = ACCESS_ABSTRACT_AVAILABLE
    elif metadata_present:
        status = ACCESS_METADATA_ONLY
    else:
        status = ACCESS_UNKNOWN
    return {"status": status, "open_full_text_url": open_full_text_url if status == ACCESS_OPEN_FULL_TEXT else "",
            "evidence": open_full_text_evidence or ("embargo until " + embargo_until if embargo_until else ""),
            "decided_at": _now()}


# ---------------------------------------------------------------------------
# Identifier normalization
# ---------------------------------------------------------------------------

_DOI_RE = re.compile(r"^10\.\d{4,9}/[^\s]+$", re.I)


def normalize_doi(value: Any) -> str:
    """Return a lower-cased bare DOI or ``""`` when the value is not a DOI."""
    text = str(value or "").strip()
    text = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", text, flags=re.I)
    text = text.rstrip(".,;)")
    return text.lower() if _DOI_RE.match(text) else ""


def issn_check_digit_valid(issn: str) -> bool:
    digits = issn.replace("-", "")
    if not re.fullmatch(r"\d{7}[\dX]", digits):
        return False
    total = sum(int(d) * w for d, w in zip(digits[:7], range(8, 1, -1)))
    check = (11 - total % 11) % 11
    expected = "X" if check == 10 else str(check)
    return digits[7] == expected


def normalize_issn(value: Any) -> str:
    """Return ``NNNN-NNNC`` only when the ISSN checksum is valid."""
    text = re.sub(r"[^0-9Xx]", "", str(value or "")).upper()
    if len(text) != 8:
        return ""
    candidate = f"{text[:4]}-{text[4:]}"
    return candidate if issn_check_digit_valid(candidate) else ""


_NCT_RE = re.compile(r"^NCT\d{8}$")


def normalize_nct(value: Any) -> str:
    text = str(value or "").strip().upper()
    return text if _NCT_RE.match(text) else ""


def normalize_patent_number(value: Any, *, jurisdiction: str = "") -> dict[str, str]:
    """Split a patent publication number into jurisdiction, number and kind code.

    Returns ``{}`` when the value does not look like a publication number. Kind
    codes are preserved exactly: an application publication (US ...A1) must
    never be merged with a granted patent (US ...B1/B2).
    """
    text = re.sub(r"[\s,/-]", "", str(value or "").upper())
    if not text:
        return {}
    match = re.fullmatch(r"([A-Z]{2})?(\d{4,12}|[A-Z]{1,2}\d{4,9}|RE\d{4,6}|D\d{5,7}|PP\d{4,6})([A-Z]\d?)?", text)
    if not match:
        return {}
    cc = match.group(1) or jurisdiction.upper()
    number = match.group(2).lstrip("0") if match.group(2).isdigit() else match.group(2)
    kind = match.group(3) or ""
    if not cc:
        return {}
    return {"jurisdiction": cc, "number": number, "kind_code": kind,
            "normalized": f"{cc}{number}{kind}"}


# US kind codes that denote granted documents versus pre-grant publications.
US_GRANT_KIND_CODES = frozenset({"B1", "B2", "E", "E1", "S", "S1", "P2", "P3", "H", "H1"})
US_APPLICATION_KIND_CODES = frozenset({"A1", "A2", "A9", "P1", "P4", "P9"})


def patent_document_status(kind_code: str, *, jurisdiction: str, source_kind: str = "") -> str:
    """Return ``granted_patent``, ``patent_application`` or ``unknown_document_status``.

    ``source_kind`` is the source's own statement (for example the PatentsView
    ``patent`` endpoint only serves grants). Legal status such as in force or
    lapsed is never derived here; it requires an authoritative register.
    """
    kind = (kind_code or "").upper()
    if source_kind == "grant":
        return "granted_patent"
    if source_kind == "application":
        return "patent_application"
    if jurisdiction.upper() == "US":
        if kind in US_GRANT_KIND_CODES:
            return "granted_patent"
        if kind in US_APPLICATION_KIND_CODES:
            return "patent_application"
    if jurisdiction.upper() in {"EP", "WO"} and kind.startswith("A"):
        return "patent_application"
    if jurisdiction.upper() == "EP" and kind.startswith("B"):
        return "granted_patent"
    return "unknown_document_status"


# ---------------------------------------------------------------------------
# Typed relationships (directive section 4.2)
# ---------------------------------------------------------------------------

RELATION_TYPES = frozenset({
    "article_uses_dataset", "article_published_in_journal", "article_cites_patent",
    "patent_cites_article", "patent_has_inventor", "dataset_supplements_article",
    "dataset_part_of_project", "primary_source_addresses_claim",
    "source_supports_claim", "source_contradicts_claim", "same_record_as",
    "patent_family_member",
})
# Accepted origins. "title_similarity" is deliberately absent: similar names or
# titles never create a relationship.
RELATION_ORIGINS = frozenset({
    "source_declared",          # the provider record states the link explicitly
    "identifier_match",         # exact persistent-identifier match
    "user_asserted",            # the user created the link
    "evidence_assessment",      # produced by a claim assessment with locators
})
RELATION_VERIFICATION = frozenset({"verified_identifier", "source_declared_unverified",
                                   "user_asserted_unverified", "unverified"})


@dataclass(frozen=True)
class TypedRelationship:
    relation: str
    source_record_id: str
    target_record_id: str
    origin: str
    verification: str = "unverified"
    evidence: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=_now)

    def __post_init__(self):
        if self.relation not in RELATION_TYPES:
            raise ValueError(f"Unsupported relationship type: {self.relation}")
        if self.origin not in RELATION_ORIGINS:
            raise ValueError("Relationship origin must be explicit (source_declared, identifier_match, "
                             "user_asserted or evidence_assessment); similarity is not an origin.")
        if self.verification not in RELATION_VERIFICATION:
            raise ValueError(f"Unsupported verification status: {self.verification}")
        if not self.source_record_id or not self.target_record_id:
            raise ValueError("Relationships need both endpoints.")
        if self.source_record_id == self.target_record_id:
            raise ValueError("A record cannot relate to itself.")
        if self.verification == "verified_identifier" and self.origin != "identifier_match":
            raise ValueError("Only an exact identifier match can be marked verified_identifier.")
        if self.origin in {"source_declared", "identifier_match"} and not self.evidence:
            raise ValueError("Source-declared and identifier-matched relationships must carry evidence.")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def stable_record_id(facet: str, provider: str, identifiers: Mapping[str, Any], title: str) -> str:
    identity = {k: str(v).strip() for k, v in identifiers.items() if str(v or "").strip()}
    seed = json.dumps([facet, provider, identity, "" if identity else title], sort_keys=True, ensure_ascii=False)
    return "uri_" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:20]


def provenance(provider: str, endpoint: str, *, retrieved_at: str | None = None,
               native_id: str = "", query: str = "") -> dict[str, Any]:
    return {"provider": provider, "endpoint": endpoint, "native_id": native_id,
            "query": query, "retrieved_at": retrieved_at or _now(),
            "retrieval_method": "provider_api"}
