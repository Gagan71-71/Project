"""Deterministic, facet-specific PRI contracts and IASR atomic relationships.

The repository's PRI (corpus-grounded research directions) and IASR
(interpretation alignment) were written for scholarly papers. This module gives
every facet its own grounding contract and a typed relationship layer, so a
journal, patent, dataset or primary source is never reasoned about as if it
were a paper:

* :func:`build_pri_contract` answers, for one record, *who issued it, what kind
  of authority it carries, which claims it may evidence, how complete and how
  accessible it is*, each decision with explicit reasons;
* :func:`build_cross_facet_relationships` links records only through exact
  identifiers or relations the records themselves state (DataCite
  relatedIdentifiers, Crossref references, trial-registry ids, ISSNs, priority
  claims). Titles, keywords and names are never read;
* :func:`assess_claim_relationship` decides ``supports`` / ``contradicts``
  only from a verbatim evidence statement found in the record, after the
  facet's eligibility and a temporal check. Causal direction comes only from an
  explicit statement whose quote names both cause and effect.

Nothing here calls a model or summarizes evidence. A decision that the record
cannot ground is an abstention that names the missing evidence.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any, Iterable, Mapping
import re

from .causal_propositions import classify_relationship_text
from .facets.schema import (RESTRICTED_ACCESS_CLASSES, normalize_doi, normalize_issn, normalize_nct,
                            normalize_patent_number, patent_document_status)

FACET_KEYS = {"articles": "article", "datasets": "dataset", "journals": "journal",
              "patents_ip": "patent", "primary_sources": "primary_source"}

# --------------------------------------------------------------------------
# Claim scopes: what kind of statement a record may be evidence for.
# --------------------------------------------------------------------------
SCOPE_RECORD_EXISTS = "record_existence"
SCOPE_BIBLIOGRAPHIC = "bibliographic_fact"
SCOPE_SCIENTIFIC = "scientific_finding"
SCOPE_DATASET_CONTENTS = "dataset_contents"
SCOPE_VENUE = "venue_metadata"
SCOPE_PATENT_FILING = "what_was_claimed_or_filed"
SCOPE_INVENTION_WORKS = "invention_works"
SCOPE_LEGAL_STATUS = "patent_legal_status"
SCOPE_REGULATORY = "regulatory_action"
SCOPE_OFFICIAL_STATEMENT = "official_statement"
SCOPE_TRIAL_REGISTRATION = "trial_registration"
SCOPE_TRIAL_RESULTS = "sponsor_reported_trial_results"
SCOPE_COURT = "court_record_content"
SCOPE_ARTICLE_QUALITY = "article_or_venue_quality"
CLAIM_SCOPES = frozenset({
    SCOPE_RECORD_EXISTS, SCOPE_BIBLIOGRAPHIC, SCOPE_SCIENTIFIC, SCOPE_DATASET_CONTENTS, SCOPE_VENUE,
    SCOPE_PATENT_FILING, SCOPE_INVENTION_WORKS, SCOPE_LEGAL_STATUS, SCOPE_REGULATORY,
    SCOPE_OFFICIAL_STATEMENT, SCOPE_TRIAL_REGISTRATION, SCOPE_TRIAL_RESULTS, SCOPE_COURT,
    SCOPE_ARTICLE_QUALITY,
})

# Primary sources: eligible scopes and the reason scientific findings are not.
_PRIMARY_SCOPES = {
    "regulatory_record": ((SCOPE_REGULATORY, SCOPE_OFFICIAL_STATEMENT),
                          "A regulatory record evidences the regulatory action and the agency's statements, "
                          "not the underlying science."),
    "official_government_publication": ((SCOPE_OFFICIAL_STATEMENT, SCOPE_REGULATORY),
                                        "An official publication evidences what the government published or "
                                        "stated, not independent scientific findings."),
    "official_institutional_publication": ((SCOPE_OFFICIAL_STATEMENT,),
                                           "An institutional publication evidences the institution's statement."),
    "clinical_trial_registry_record": ((SCOPE_TRIAL_REGISTRATION,),
                                       "A registry entry is sponsor-submitted; the registry does not verify its "
                                       "scientific content."),
    "court_record": ((SCOPE_COURT,),
                     "A court record evidences what was filed or decided, not scientific truth."),
    "company_disclosure": ((SCOPE_OFFICIAL_STATEMENT,),
                           "A company disclosure evidences what the company stated."),
    "patent_office_record": ((SCOPE_PATENT_FILING,),
                             "A patent-office record evidences what was claimed or filed."),
    "official_dataset": ((SCOPE_DATASET_CONTENTS,),
                         "An official dataset evidences only its own contents."),
    "original_research": ((SCOPE_SCIENTIFIC,), ""),
    "secondary_reporting": ((), "Secondary reporting points to sources; it is not itself primary evidence."),
    "commentary_or_opinion": ((), "Commentary is opinion, not evidence for a factual claim."),
    "unknown_source_class": ((), "The source class is unknown, so no evidential authority is assumed."),
}

_REQUIRED_FIELDS = {
    "article": ("persistent_identifier", "published_date", "passage_text", "people"),
    "dataset": ("dataset_doi", "version", "repository", "licence_statement", "formats", "published_date"),
    "journal": ("valid_issn", "publisher", "subjects"),
    "patent": ("patent_number", "kind_code", "filed_date", "claims", "family_id", "legal_status", "priority_date"),
    "primary_source": ("document_identifier", "issuer", "document_date", "exact_locator", "source_url"),
}


@dataclass(frozen=True)
class Reason:
    code: str
    detail: str


@dataclass(frozen=True)
class ProvenanceIdentity:
    record_id: str
    facet: str
    record_type: str
    provider: str
    identifiers: dict[str, str]             # exactly as the record carries them
    match_keys: dict[str, str]              # normalized copies used only for exact matching
    persistent_identifier_present: bool


@dataclass(frozen=True)
class ProvenanceStep:
    step: str
    actor: str
    detail: str
    at: str | None = None


@dataclass(frozen=True)
class EvidenceEligibility:
    eligible_scopes: tuple[str, ...]
    ineligible_scopes: tuple[str, ...]
    may_support_scientific_claim: bool
    scope_note: str


@dataclass(frozen=True)
class FacetPRIContract:
    facet: str
    identity: ProvenanceIdentity
    authority_category: str
    eligibility: EvidenceEligibility
    provenance_chain: tuple[ProvenanceStep, ...]
    completeness: str                       # complete | partial | identity_missing
    missing_fields: tuple[str, ...]
    access_state: str
    licence_state: str
    licence_identifiers: tuple[str, ...]
    quality_limitations: tuple[str, ...]
    reasons: tuple[Reason, ...]
    method: str = "deterministic_rules"

    def to_dict(self) -> dict[str, Any]:
        return _jsonable(asdict(self))


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def _attr(item: Any, name: str, default: Any = None) -> Any:
    if isinstance(item, Mapping):
        return item.get(name, default)
    return getattr(item, name, default)


def _facet_key(item: Any) -> str:
    facet = str(_attr(item, "facet", "") or "")
    if facet not in FACET_KEYS:
        raise ValueError("Facet reasoning needs a record with one of the facets: " + ", ".join(sorted(FACET_KEYS)))
    return FACET_KEYS[facet]


# --------------------------------------------------------------------------
# Identifier match keys (exact, normalized copies; originals kept verbatim)
# --------------------------------------------------------------------------

def _openalex_key(value: Any) -> str:
    tail = str(value or "").strip().rstrip("/").rsplit("/", 1)[-1].upper()
    return tail if re.fullmatch(r"[WSAIPC]\d+", tail) else ""


def _application_key(value: Any) -> str:
    text = re.sub(r"[\s,/.-]", "", str(value or "").upper())
    return text if re.fullmatch(r"[A-Z]{0,2}\d{5,14}", text) else ""


def match_keys(identifiers: Mapping[str, Any]) -> dict[str, str]:
    """Normalized identifier keys for exact matching; invalid values produce no key."""
    keys: dict[str, str] = {}
    for name in ("doi", "dataset_doi"):
        doi = normalize_doi(identifiers.get(name))
        if doi:
            keys["doi"] = doi
    if re.fullmatch(r"\d{1,9}", str(identifiers.get("pmid") or "").strip()):
        keys["pmid"] = str(identifiers["pmid"]).strip()
    nct = normalize_nct(identifiers.get("nct_id"))
    if nct:
        keys["nct"] = nct
    issns = []
    for name in ("issn_print", "issn_electronic", "issn_other", "issn"):
        issns += [normalize_issn(part) for part in str(identifiers.get(name) or "").split(",")]
    issns = sorted({x for x in issns if x})
    if issns:
        keys["issn"] = ",".join(issns)
    patent = normalize_patent_number(identifiers.get("patent_number"))
    if patent:
        keys["patent_number"] = patent["normalized"]
    app = _application_key(identifiers.get("application_number"))
    if app:
        keys["application_number"] = app
    oa = _openalex_key(identifiers.get("openalex_id"))
    if oa:
        keys["openalex"] = oa
    for name in ("docket_id", "document_id", "zenodo_id"):
        value = str(identifiers.get(name) or "").strip()
        if value:
            keys[name] = value
    return keys


# --------------------------------------------------------------------------
# PRI contract
# --------------------------------------------------------------------------

def _passage_fields(item: Any) -> dict[str, str]:
    """Text fields that may hold evidence. The title is deliberately excluded."""
    fields = {}
    for name in ("summary", "full_text"):
        text = str(_attr(item, name, "") or "")
        if text.strip():
            fields[name] = text
    for index, chunk in enumerate(_attr(item, "evidence_chunks", []) or []):
        if isinstance(chunk, Mapping):
            text = str(chunk.get("text") or chunk.get("quote") or "")
            if text.strip():
                fields[f"evidence_chunks[{index}]"] = text
    claims = (_attr(item, "extension", {}) or {}).get("claims")
    if isinstance(claims, list):
        for index, claim in enumerate(claims):
            text = claim.get("text", "") if isinstance(claim, Mapping) else str(claim or "")
            if str(text).strip():
                fields[f"extension.claims[{index}]"] = str(text)
    return fields


def _provenance_chain(item: Any) -> tuple[ProvenanceStep, ...]:
    prov = dict(_attr(item, "provenance", {}) or {})
    verification = dict(_attr(item, "verification", {}) or {})
    ext = dict(_attr(item, "extension", {}) or {})
    steps = [ProvenanceStep("retrieved", str(prov.get("provider") or _attr(item, "provider", "") or "unknown"),
                            "endpoint=" + str(prov.get("endpoint") or "unknown")
                            + ("; native_id=" + str(prov["native_id"]) if prov.get("native_id") else ""),
                            prov.get("retrieved_at"))]
    if verification.get("status"):
        steps.append(ProvenanceStep("verification", "source_record", str(verification["status"])
                                    + ("; identifier=" + str(verification["identifier"]) if verification.get("identifier") else "")))
    if ext.get("mirror_note"):
        steps.append(ProvenanceStep("mirror", str(prov.get("provider") or "unknown"), str(ext["mirror_note"])))
    lic = dict(_attr(item, "license_evidence", {}) or {})
    if lic.get("source"):
        steps.append(ProvenanceStep("licence_statement", str(lic["source"]), str(lic.get("status") or "unknown")))
    return tuple(steps)


def _date_present(item: Any, *names: str) -> bool:
    dates = dict(_attr(item, "dates", {}) or {})
    return any(dates.get(n) for n in names)


def _missing(facet: str, item: Any, keys: dict[str, str], passages: dict[str, str]) -> list[str]:
    ext = dict(_attr(item, "extension", {}) or {})
    ids = dict(_attr(item, "identifiers", {}) or {})
    lic = str(_attr(item, "license_status", "") or "")
    present = {
        "persistent_identifier": bool(set(keys) & {"doi", "pmid", "openalex"}),
        "published_date": _date_present(item, "published"),
        "passage_text": bool(passages),
        "people": bool(_attr(item, "people", [])),
        "dataset_doi": "doi" in keys,
        "version": bool(ext.get("version")),
        "repository": ext.get("repository") not in (None, "", "unknown"),
        "licence_statement": lic not in ("", "unknown", "licence_unknown"),
        "formats": bool(ext.get("formats")),
        "valid_issn": "issn" in keys,
        "publisher": ext.get("publisher") not in (None, "", "unknown"),
        "subjects": bool(ext.get("subjects") or _attr(item, "classifications", [])),
        "patent_number": "patent_number" in keys,
        "kind_code": bool(_patent_kind(item)[0]) if facet == "patent" else False,
        "filed_date": _date_present(item, "filed"),
        "claims": bool(ext.get("claims")),
        "family_id": bool(ext.get("family_id")),
        "legal_status": ext.get("legal_status") not in (None, "", "unknown"),
        "priority_date": bool(ext.get("priority_date")) or _date_present(item, "priority"),
        "document_identifier": bool(ids),
        "issuer": ext.get("publisher_identity") not in (None, "", "unknown"),
        "document_date": _date_present(item, "published", "decided", "first_posted", "start", "effective"),
        "exact_locator": bool(ext.get("exact_locator")),
        "source_url": bool(_attr(item, "source_url", "")),
    }
    return [name for name in _REQUIRED_FIELDS[facet] if not present[name]]


def _article_rules(item: Any, passages: dict[str, str]):
    ext = dict(_attr(item, "extension", {}) or {})
    pub_type = (str(ext.get("publication_type") or "") + " " + str(_attr(item, "record_type", ""))).lower()
    eligible = [SCOPE_RECORD_EXISTS, SCOPE_BIBLIOGRAPHIC]
    reasons, limits = [], []
    category = "preprint" if "preprint" in pub_type or "posted-content" in pub_type else "scholarly_publication"
    if ext.get("is_retracted") is True:
        reasons.append(Reason("retracted", "The source marks this article as retracted; it cannot evidence findings."))
        limits.append("retracted")
    elif not passages:
        reasons.append(Reason("title_only", "No abstract, full text or evidence passage; a title cannot evidence a claim."))
    else:
        eligible.append(SCOPE_SCIENTIFIC)
        reasons.append(Reason("passage_text_present", "Findings may be evidenced only by verbatim passages from this record."))
    if category == "preprint":
        limits.append("preprint_not_peer_reviewed")
        reasons.append(Reason("preprint", "Preprint: not peer reviewed."))
    else:
        limits.append("peer_review_status_not_verified")
    return category, eligible, reasons, limits, "Article passages may evidence the findings they state."


def _dataset_rules(item: Any, passages: dict[str, str]):
    ext = dict(_attr(item, "extension", {}) or {})
    reasons = [Reason("dataset_scope", "A dataset supports claims only about its own contents; findings drawn from "
                                      "it need the analysis that used it.")]
    limits = []
    if not ext.get("ingested"):
        limits.append("contents_known_from_declared_metadata_only")
        reasons.append(Reason("not_ingested", "Files were not ingested; only declared metadata (variables, coverage, "
                                              "formats) can be cited, not values."))
    if not ext.get("version"):
        limits.append("version_not_stated")
        reasons.append(Reason("no_version", "No version is stated, so a claim cannot be pinned to a dataset version."))
    return ("data_repository_record", [SCOPE_RECORD_EXISTS, SCOPE_BIBLIOGRAPHIC, SCOPE_DATASET_CONTENTS], reasons,
            limits, "Dataset contents only (variables, coverage, version, files).")


def _journal_rules(item: Any, passages: dict[str, str]):
    ext = dict(_attr(item, "extension", {}) or {})
    verification = dict(_attr(item, "verification", {}) or {})
    reasons = [Reason("venue_not_evidence", "A journal record describes a venue; it is never itself evidence for a "
                                            "scientific claim."),
               Reason("indexing_not_quality", "Indexing and open-access status are statements by the indexer, not a "
                                              "quality verdict on the journal or its articles.")]
    limits = []
    if ext.get("doaj_status") in (None, "", "unknown"):
        limits.append("doaj_status_unknown_not_a_verdict")
    if verification.get("rejected_issn_values"):
        limits.append("invalid_issn_values_rejected")
        reasons.append(Reason("rejected_issn", "Checksum-invalid ISSN values were dropped: "
                              + ", ".join(map(str, verification["rejected_issn_values"]))))
    return ("venue_registry_record", [SCOPE_RECORD_EXISTS, SCOPE_VENUE], reasons, limits,
            "Venue metadata (ISSN, publisher, scope, indexing as stated by the indexer).")


def _patent_kind(item: Any) -> tuple[str, str]:
    """Kind code and jurisdiction from the extension, else from the exact publication number."""
    ext = dict(_attr(item, "extension", {}) or {})
    parsed = normalize_patent_number((_attr(item, "identifiers", {}) or {}).get("patent_number"))
    kind = ext.get("kind_code") if ext.get("kind_code") not in (None, "", "unknown") else parsed.get("kind_code", "")
    return str(kind or ""), str(ext.get("jurisdiction") or parsed.get("jurisdiction") or "")


def _patent_rules(item: Any, passages: dict[str, str]):
    ext = dict(_attr(item, "extension", {}) or {})
    eligible = [SCOPE_RECORD_EXISTS, SCOPE_BIBLIOGRAPHIC, SCOPE_PATENT_FILING]
    reasons = [Reason("patent_scope", "A patent is evidence of what was claimed and filed, not that the invention "
                                      "works or is safe.")]
    limits = []
    kind, jurisdiction = _patent_kind(item)
    status = str(ext.get("document_status") or patent_document_status(kind, jurisdiction=jurisdiction))
    if status == "patent_application":
        limits.append("application_not_granted")
        reasons.append(Reason("application", "Pre-grant application: claims may change and no right was granted."))
    elif status != "granted_patent":
        limits.append("document_status_unknown")
    if ext.get("legal_status") not in (None, "", "unknown") and ext.get("legal_status_source"):
        eligible.append(SCOPE_LEGAL_STATUS)
        reasons.append(Reason("legal_status_sourced", "Legal status stated by " + str(ext["legal_status_source"]) + "."))
    else:
        limits.append("legal_status_unknown")
        reasons.append(Reason("no_legal_status", "No authoritative register statement; a grant date is not evidence "
                                                 "that the patent is in force."))
    if not ext.get("claims"):
        limits.append("claims_not_retrieved")
    return ("patent_office_record", eligible, reasons, limits, "What was claimed or filed, by whom and when.")


def _primary_rules(item: Any, passages: dict[str, str]):
    ext = dict(_attr(item, "extension", {}) or {})
    verification = dict(_attr(item, "verification", {}) or {})
    source_class = str(ext.get("source_class") or _attr(item, "record_type", "") or "unknown_source_class")
    if source_class not in _PRIMARY_SCOPES:
        source_class = "unknown_source_class"
    scopes, note = _PRIMARY_SCOPES[source_class]
    eligible = [SCOPE_RECORD_EXISTS, *scopes]
    reasons = [Reason("source_class", f"Source class {source_class}. " + (note or "Original research record."))]
    limits = []
    if source_class == "clinical_trial_registry_record" and ext.get("has_results") is True:
        eligible.append(SCOPE_TRIAL_RESULTS)
        reasons.append(Reason("registry_results", "Results are posted by the sponsor; they are not peer reviewed."))
        limits.append("sponsor_reported_not_peer_reviewed")
    status = str(verification.get("status") or "unverified")
    if status == "mirror_record_retrieved":
        limits.append("mirror_not_issuing_body")
        reasons.append(Reason("mirror", "Retrieved from a mirror, not the issuing body."))
    elif status != "registry_record_retrieved":
        limits.append("identity_not_verified_at_issuer")
        reasons.append(Reason("unverified", f"Verification status {status}: the document was not fetched from its issuer."))
    return source_class, eligible, reasons, limits, note or "Original research record."


_RULES = {"article": _article_rules, "dataset": _dataset_rules, "journal": _journal_rules,
          "patent": _patent_rules, "primary_source": _primary_rules}


def build_pri_contract(item: Any) -> FacetPRIContract:
    """Return the facet-specific grounding contract for one normalized record."""
    facet = _facet_key(item)
    identifiers = {str(k): str(v) for k, v in dict(_attr(item, "identifiers", {}) or {}).items()}
    keys = match_keys(identifiers)
    passages = _passage_fields(item)
    category, eligible, reasons, limits, note = _RULES[facet](item, passages)
    eligible = list(dict.fromkeys(eligible))
    ineligible = sorted(CLAIM_SCOPES - set(eligible))
    identity = ProvenanceIdentity(
        record_id=str(_attr(item, "record_id", "") or ""), facet=facet,
        record_type=str(_attr(item, "record_type", "") or ""), provider=str(_attr(item, "provider", "") or ""),
        identifiers=identifiers, match_keys=keys, persistent_identifier_present=bool(keys))
    missing = _missing(facet, item, keys, passages)
    completeness = "identity_missing" if not keys else ("partial" if missing else "complete")
    if not keys:
        reasons.append(Reason("no_persistent_identifier", "No exact identifier; the record cannot be linked to others."))
    access = str(_attr(item, "access_status", "") or "unknown")
    licence = str(_attr(item, "license_status", "") or "unknown")
    if access in RESTRICTED_ACCESS_CLASSES:
        limits.append("restricted_access_metadata_only")
        reasons.append(Reason("restricted", f"Access {access}: text must not be reconstructed; route to the restricted tab."))
    if licence in ("unknown", "licence_unknown", ""):
        limits.append("licence_unknown")
        reasons.append(Reason("licence_unknown", "No licence statement; reuse permission is not established."))
    if missing:
        reasons.append(Reason("missing_fields", "Not stated by the source: " + ", ".join(missing)))
    lic_ids = tuple((_attr(item, "license_evidence", {}) or {}).get("identifiers") or ())
    return FacetPRIContract(
        facet=facet, identity=identity, authority_category=category,
        eligibility=EvidenceEligibility(tuple(eligible), tuple(ineligible), SCOPE_SCIENTIFIC in eligible, note),
        provenance_chain=_provenance_chain(item), completeness=completeness, missing_fields=tuple(missing),
        access_state=access, licence_state=licence, licence_identifiers=lic_ids,
        quality_limitations=tuple(dict.fromkeys(limits)), reasons=tuple(reasons))


# --------------------------------------------------------------------------
# IASR atomic relationships
# --------------------------------------------------------------------------
RELATIONSHIP_TYPES = frozenset({
    "supports", "contradicts", "cites", "uses_dataset", "describes_same_work", "published_in",
    "claims_priority_to", "regulates", "registers_trial", "supplements", "is_version_of",
    "derived_from", "part_of",
})
SYMMETRIC_TYPES = frozenset({"describes_same_work"})
CLAIM_TARGET_TYPES = frozenset({"supports", "contradicts"})
ALLOWED_BASES = frozenset({"identifier_match", "source_declared", "evidence_statement"})
# Named so the guard can say exactly why a basis is refused.
FORBIDDEN_BASES = frozenset({"title_similarity", "keyword_overlap", "shared_keywords", "embedding_similarity",
                             "name_similarity", "shared_author", "co_occurrence"})
CONFIDENCE_DESCRIPTORS = frozenset({"exact_identifier_match", "source_declared_relation", "verbatim_quote_verified",
                                    "abstained"})
SAME_WORK_KEYS = frozenset({"doi", "pmid", "nct", "issn", "patent_number", "openalex", "document_id", "zenodo_id"})
TEMPORAL_STATES = frozenset({"consistent", "violation", "indeterminate", "not_applicable", "unknown"})

# Facet constraints per relation (source facets, target facets); None = any.
_FACET_CONSTRAINTS = {
    "published_in": (None, {"journal"}),
    "uses_dataset": ({"article", "patent", "primary_source"}, {"dataset"}),
    "registers_trial": ({"primary_source"}, {"article", "dataset"}),
    "claims_priority_to": ({"patent"}, {"patent"}),
    "regulates": ({"primary_source"}, None),
}

DEFAULT_ALTERNATIVE_EXPLANATIONS = (
    "unmeasured confounding", "reverse causation", "selection or attrition bias",
    "measurement error", "chance finding",
)


@dataclass(frozen=True)
class EvidenceRef:
    record_id: str
    field: str
    value: str          # verbatim value or quote as the record holds it


@dataclass(frozen=True)
class TemporalCheck:
    status: str
    source_date: str | None = None
    target_date: str | None = None
    detail: str = ""

    def __post_init__(self):
        if self.status not in TEMPORAL_STATES:
            raise ValueError(f"Unsupported temporal status: {self.status}")


@dataclass(frozen=True)
class CausalAssessment:
    cause: str
    effect: str
    direction: str                       # always "cause_to_effect" as stated by the source
    statement_quote: str
    statement_field: str
    lexical_relationship_type: str
    alternative_explanations: tuple[str, ...]

    def __post_init__(self):
        if not self.statement_quote.strip():
            raise ValueError("Causal direction requires an explicit evidence statement.")
        if not self.alternative_explanations:
            raise ValueError("A causal relationship must list alternative explanations.")


@dataclass(frozen=True)
class AtomicRelationship:
    relation: str
    source_record_id: str
    target_record_id: str | None
    basis: str
    direction: str                       # directed | symmetric
    evidence: tuple[EvidenceRef, ...] = ()
    temporal: TemporalCheck = field(default_factory=lambda: TemporalCheck("not_applicable"))
    target_claim_id: str | None = None
    population: str | None = None
    intervention: str | None = None
    comparator: str | None = None
    outcome: str | None = None
    confidence: str = "abstained"
    causal: CausalAssessment | None = None
    abstained: bool = False
    missing_evidence: tuple[str, ...] = ()
    reasons: tuple[Reason, ...] = ()

    def __post_init__(self):
        if self.relation not in RELATIONSHIP_TYPES:
            raise ValueError(f"Unsupported relationship type: {self.relation}")
        if self.basis in FORBIDDEN_BASES:
            raise ValueError(f"{self.basis} is not evidence of a relationship; only exact identifiers, "
                             "source-declared relations or verified evidence statements are.")
        if self.basis not in ALLOWED_BASES:
            raise ValueError(f"Unsupported relationship basis: {self.basis}")
        if self.confidence not in CONFIDENCE_DESCRIPTORS:
            raise ValueError(f"Unsupported confidence descriptor: {self.confidence}")
        if not self.source_record_id:
            raise ValueError("A relationship needs a source record.")
        if self.relation in CLAIM_TARGET_TYPES and not self.target_claim_id:
            raise ValueError("supports/contradicts must target a claim.")
        if self.abstained:
            if not self.missing_evidence:
                raise ValueError("An abstention must name the missing evidence.")
            if self.confidence != "abstained" or self.causal is not None:
                raise ValueError("An abstention carries no confidence and no causal direction.")
        else:
            if not self.evidence:
                raise ValueError("A relationship must carry the evidence it rests on.")
            if self.relation in CLAIM_TARGET_TYPES and self.basis != "evidence_statement":
                raise ValueError("supports/contradicts rest only on a verified evidence statement.")
            if self.relation not in CLAIM_TARGET_TYPES and not self.target_record_id:
                raise ValueError("Record-to-record relationships need a target record.")
        if self.causal is not None and self.basis != "evidence_statement":
            raise ValueError("Causal direction comes only from an explicit evidence statement.")
        if self.target_record_id and self.target_record_id == self.source_record_id:
            raise ValueError("A record cannot relate to itself.")

    def to_dict(self) -> dict[str, Any]:
        return _jsonable(asdict(self))


# ---- dates -----------------------------------------------------------------

_MONTHS = {m: i for i, m in enumerate(("january", "february", "march", "april", "may", "june", "july", "august",
                                        "september", "october", "november", "december"), 1)}


def parse_date(value: Any) -> tuple[tuple[int, ...], str] | None:
    """Parse ``YYYY``, ``YYYY-MM``, ``YYYY-MM-DD`` (or ``Month D, YYYY``) into a tuple and its text."""
    text = str(value or "").strip()
    if not text:
        return None
    m = re.match(r"^(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?", text)
    if m:
        parts = tuple(int(x) for x in m.groups() if x)
    else:
        m = re.match(r"^([A-Za-z]+)\s+(?:(\d{1,2}),\s*)?(\d{4})$", text)
        if not m or m.group(1).lower() not in _MONTHS:
            return None
        parts = (int(m.group(3)), _MONTHS[m.group(1).lower()]) + ((int(m.group(2)),) if m.group(2) else ())
    try:
        date(parts[0], parts[1] if len(parts) > 1 else 1, parts[2] if len(parts) > 2 else 1)
    except ValueError:
        return None
    return parts, text


def _record_date(item: Any, *names: str) -> tuple[tuple[int, ...], str] | None:
    dates = dict(_attr(item, "dates", {}) or {})
    for name in names or ("published", "granted", "decided", "first_posted", "effective", "created", "registered",
                          "start"):
        parsed = parse_date(dates.get(name))
        if parsed:
            return parsed
    if names:
        return None
    native = dict(_attr(item, "native_payload", None) or {})
    return parse_date(_attr(item, "year", None) or native.get("year"))


def compare_dates(earlier: tuple[tuple[int, ...], str] | None, later: tuple[tuple[int, ...], str] | None,
                  rule: str) -> TemporalCheck:
    """Check that ``earlier`` is not after ``later`` at their common precision."""
    if not earlier or not later:
        return TemporalCheck("unknown", earlier[1] if earlier else None, later[1] if later else None,
                             "A date is missing; the order cannot be checked. " + rule)
    n = min(len(earlier[0]), len(later[0]))
    a, b = earlier[0][:n], later[0][:n]
    if a < b:
        return TemporalCheck("consistent", earlier[1], later[1], rule)
    if a == b:
        status = "consistent" if len(earlier[0]) == len(later[0]) == 3 else "indeterminate"
        return TemporalCheck(status, earlier[1], later[1],
                             rule + ("" if status == "consistent" else " Same period at the available precision."))
    return TemporalCheck("violation", earlier[1], later[1], rule)


# ---- cross-facet builder ---------------------------------------------------

_DATACITE_MAP = {  # relationType -> (relation, holder_is_source)
    "cites": ("cites", True), "references": ("cites", True),
    "iscitedby": ("cites", False), "isreferencedby": ("cites", False),
    "issupplementto": ("supplements", True), "issupplementedby": ("supplements", False),
    "isidenticalto": ("describes_same_work", True),
    "isversionof": ("is_version_of", True), "isnewversionof": ("is_version_of", True),
    "hasversion": ("is_version_of", False), "ispreviousversionof": ("is_version_of", False),
    "isderivedfrom": ("derived_from", True), "issourceof": ("derived_from", False),
    "ispublishedin": ("published_in", True),
    "ispartof": ("part_of", True), "haspart": ("part_of", False),
}
_DOI_IN_TEXT = re.compile(r"10\.\d{4,9}/[^\s\"<>,;]+", re.I)


def _identifier_key(identifier: Any, identifier_type: str = "") -> tuple[str, str] | None:
    """Turn a declared identifier into one exact match key, or ``None``."""
    raw = str(identifier or "").strip()
    kind = str(identifier_type or "").strip().lower()
    if kind in {"issn", "eissn", "lissn"}:
        issn = normalize_issn(raw)
        return ("issn", issn) if issn else None
    if kind == "pmid":
        return ("pmid", raw) if re.fullmatch(r"\d{1,9}", raw) else None
    if kind in {"nct", "nct_id", "clinicaltrials.gov"} or raw.upper().startswith("NCT"):
        nct = normalize_nct(raw)
        return ("nct", nct) if nct else None
    if kind in {"openalex", "openalex_id"} or "openalex.org/" in raw.lower():
        key = _openalex_key(raw)
        return ("openalex", key) if key else None
    if kind in {"patent_number", "patent"}:
        p = normalize_patent_number(raw)
        return ("patent_number", p["normalized"]) if p else None
    if kind in {"application_number"}:
        app = _application_key(raw)
        return ("application_number", app) if app else None
    doi = normalize_doi(raw)
    if doi and kind in {"", "doi", "url"}:
        return ("doi", doi)
    return None


def _explicit_links(item: Any) -> list[dict[str, Any]]:
    """Every relation the record itself states, with the field it came from."""
    ext = dict(_attr(item, "extension", {}) or {})
    native = dict(_attr(item, "native_payload", None) or (item if isinstance(item, Mapping) else {}))
    out: list[dict[str, Any]] = []

    def add(relation, holder_is_source, key, field_name, value, origin="source_declared"):
        out.append({"relation": relation, "holder_is_source": holder_is_source, "key": key,
                    "field": field_name, "value": str(value), "origin": origin})

    for i, rel in enumerate(ext.get("related_identifiers") or []):
        if not isinstance(rel, Mapping):
            continue
        kind = str(rel.get("relation_type") or "")
        key = _identifier_key(rel.get("identifier"), str(rel.get("identifier_type") or ""))
        mapped = _DATACITE_MAP.get(kind.replace(" ", "").lower())
        field_name = f"extension.related_identifiers[{i}]"
        if mapped is None:
            out.append({"unmapped": True, "field": field_name, "value": f"{kind} {rel.get('identifier')}"})
        elif key:
            add(mapped[0], mapped[1], key, field_name, f"{kind} {rel.get('identifier')}")
    for i, ref in enumerate(native.get("reference") or []):          # Crossref works references
        if isinstance(ref, Mapping) and ref.get("DOI"):
            key = _identifier_key(ref["DOI"], "doi")
            if key:
                add("cites", True, key, f"native.reference[{i}].DOI", ref["DOI"])
    for i, edge in enumerate(_attr(item, "citation_edges", []) or []):
        if isinstance(edge, Mapping):
            key = _identifier_key(edge.get("doi") or edge.get("identifier"), str(edge.get("identifier_type") or ""))
            if key:
                add("cites", True, key, f"citation_edges[{i}]", edge.get("doi") or edge.get("identifier"))
    for i, work in enumerate(native.get("referenced_works") or []):  # OpenAlex referenced_works
        key = _identifier_key(work, "openalex")
        if key:
            add("cites", True, key, f"native.referenced_works[{i}]", work)
    issns = list(native.get("ISSN") or []) + ([native["issn"]] if isinstance(native.get("issn"), str) else
                                              list(native.get("issn") or []))
    if ext.get("venue_issn"):
        issns.append(ext["venue_issn"])
    if _facet_key(item) in {"article", "dataset"}:
        for value in dict.fromkeys(str(x) for x in issns):
            key = _identifier_key(value, "issn")
            if key:
                add("published_in", True, key, "native.ISSN", value)
    trials = list(native.get("clinical-trial-number") or []) + list(native.get("clinical_trial_numbers") or []) \
        + list(native.get("trial_registration_ids") or []) + list(ext.get("trial_registry_ids") or [])
    for value in trials:
        raw = value.get("clinical-trial-number") if isinstance(value, Mapping) else value
        key = _identifier_key(raw, "nct")
        if key:
            add("registers_trial", False, key, "trial registry id in record metadata", raw)
    for value in list(ext.get("dataset_identifiers") or []) + list(native.get("datasets_used") or []):
        key = _identifier_key(value, "doi")
        if key:
            add("uses_dataset", True, key, "extension.dataset_identifiers", value)
    for claim in ext.get("priority_claims") or []:
        raw = claim.get("application_number") or claim.get("number") if isinstance(claim, Mapping) else claim
        key = _identifier_key(raw, "application_number") or _identifier_key(raw, "patent_number")
        if key:
            add("claims_priority_to", True, key, "extension.priority_claims", raw)
    for citation in ext.get("non_patent_citations") or []:
        for raw in _DOI_IN_TEXT.findall(str(citation or "")):
            key = _identifier_key(raw, "doi")
            if key:
                add("cites", True, key, "extension.non_patent_citations", citation)
    for raw in ext.get("patent_citations") or []:
        key = _identifier_key(raw, "patent_number")
        if key:
            add("cites", True, key, "extension.patent_citations", raw)
    for i, edge in enumerate(_attr(item, "entity_edges", []) or []):
        if not isinstance(edge, Mapping) or edge.get("origin", "source_declared") != "source_declared":
            continue
        relation = str(edge.get("relation") or "")
        key = _identifier_key(edge.get("identifier"), str(edge.get("identifier_type") or ""))
        if relation in RELATIONSHIP_TYPES - CLAIM_TARGET_TYPES and key:
            add(relation, True, key, f"entity_edges[{i}]", edge.get("identifier"))
        elif relation in CLAIM_TARGET_TYPES:
            out.append({"refused": True, "field": f"entity_edges[{i}]", "value": relation,
                        "reason": "supports/contradicts need a verified evidence statement, not a declared edge."})
    return out


def _temporal_for(relation: str, source: Any, target: Any) -> TemporalCheck:
    if relation == "cites":
        return compare_dates(_record_date(target), _record_date(source),
                             "A record cannot cite a record published after it.")
    if relation == "claims_priority_to":
        return compare_dates(_record_date(target, "filed", "priority", "published"),
                             _record_date(source, "filed", "priority", "published"),
                             "A priority document must be filed no later than the claiming document.")
    if relation == "is_version_of":
        return compare_dates(_record_date(target), _record_date(source),
                             "A new version cannot predate the version it revises.")
    return TemporalCheck("not_applicable", detail=f"No date order is implied by {relation}.")


def _facet_ok(relation: str, source: Any, target: Any) -> str:
    allowed_src, allowed_tgt = _FACET_CONSTRAINTS.get(relation, (None, None))
    sf, tf = _facet_key(source), _facet_key(target)
    if allowed_src and sf not in allowed_src:
        return f"{relation} cannot start at a {sf} record."
    if allowed_tgt and tf not in allowed_tgt:
        return f"{relation} cannot end at a {tf} record."
    if relation == "registers_trial" and _attr(source, "record_type", "") != "clinical_trial_registry_record":
        return "registers_trial must start at a clinical-trial registry record."
    if relation == "published_in" and sf == "journal":
        return "A journal is not published in another journal."
    return ""


@dataclass(frozen=True)
class RelationshipReport:
    relationships: tuple[AtomicRelationship, ...]
    unresolved: tuple[AtomicRelationship, ...]
    refused: tuple[dict[str, str], ...]
    method: str = "exact_identifier_or_source_declared_only"

    def to_dict(self) -> dict[str, Any]:
        return {"relationships": [r.to_dict() for r in self.relationships],
                "unresolved": [r.to_dict() for r in self.unresolved],
                "refused": [dict(x) for x in self.refused], "method": self.method,
                "note": "Titles, keywords, names and embeddings are never used to link records."}


def build_cross_facet_relationships(items: Iterable[Any]) -> RelationshipReport:
    """Link records only by exact identifiers or relations stated in the records."""
    records = [x for x in items]
    index: dict[tuple[str, str], list[Any]] = {}
    for item in records:
        _facet_key(item)
        for name, value in match_keys(dict(_attr(item, "identifiers", {}) or {})).items():
            for part in (value.split(",") if name == "issn" else [value]):
                index.setdefault((name, part), []).append(item)
    rels: dict[tuple, AtomicRelationship] = {}
    unresolved: list[AtomicRelationship] = []
    refused: list[dict[str, str]] = []

    def rid(x):
        return str(_attr(x, "record_id", ""))

    # 1. Exact shared identifiers: the same work described by two records. A
    # shared docket or application number links related documents, not one work.
    for (name, value), members in index.items():
        if name not in SAME_WORK_KEYS:
            continue
        if name == "issn":
            members = [m for m in members if _facet_key(m) == "journal"]
        for i, a in enumerate(members):
            for b in members[i + 1:]:
                if rid(a) == rid(b):
                    continue
                pair = tuple(sorted((rid(a), rid(b))))
                rels.setdefault(("describes_same_work", *pair), AtomicRelationship(
                    relation="describes_same_work", source_record_id=pair[0], target_record_id=pair[1],
                    basis="identifier_match", direction="symmetric", confidence="exact_identifier_match",
                    evidence=(EvidenceRef(rid(a), f"identifiers ({name})", value),
                              EvidenceRef(rid(b), f"identifiers ({name})", value)),
                    reasons=(Reason("exact_identifier", f"Both records carry {name} {value}."),)))
    # 2. Relations the records state.
    for holder in records:
        for link in _explicit_links(holder):
            if link.get("unmapped"):
                refused.append({"record_id": rid(holder), "field": link["field"], "value": link["value"],
                                "reason": "Relation type has no IASR mapping; kept verbatim, no link made."})
                continue
            if link.get("refused"):
                refused.append({"record_id": rid(holder), "field": link["field"], "value": link["value"],
                                "reason": link["reason"]})
                continue
            targets = [t for t in index.get(link["key"], []) if rid(t) != rid(holder)]
            relation = link["relation"]
            if not targets:
                unresolved.append(AtomicRelationship(
                    relation=relation, source_record_id=rid(holder), target_record_id=None, basis="source_declared",
                    direction="directed", abstained=True,
                    missing_evidence=(f"No record in this corpus carries {link['key'][0]} {link['key'][1]}.",),
                    evidence=(EvidenceRef(rid(holder), link["field"], link["value"]),),
                    reasons=(Reason("target_not_in_corpus", "The declared target was not retrieved."),)))
                continue
            for target in targets:
                src, tgt = (holder, target) if link["holder_is_source"] else (target, holder)
                problem = _facet_ok(relation, src, tgt)
                if problem:
                    refused.append({"record_id": rid(holder), "field": link["field"], "value": link["value"],
                                    "reason": problem})
                    continue
                direction = "symmetric" if relation in SYMMETRIC_TYPES else "directed"
                ends = tuple(sorted((rid(src), rid(tgt)))) if direction == "symmetric" else (rid(src), rid(tgt))
                temporal = _temporal_for(relation, src, tgt)
                reasons = [Reason("source_declared", f"{rid(holder)} states {link['value']} in {link['field']}.")]
                if temporal.status == "violation":
                    reasons.append(Reason("temporal_conflict", temporal.detail + " The stated link is kept but "
                                          "flagged; check the source dates."))
                key = (relation, *ends)
                if key in rels:
                    continue
                rels[key] = AtomicRelationship(
                    relation=relation, source_record_id=ends[0], target_record_id=ends[1], basis="source_declared",
                    direction=direction, temporal=temporal, confidence="source_declared_relation",
                    evidence=(EvidenceRef(rid(holder), link["field"], link["value"]),), reasons=tuple(reasons))
    return RelationshipReport(tuple(rels.values()), tuple(unresolved), tuple(refused))


# ---- claim relationships (supports / contradicts) --------------------------

@dataclass(frozen=True)
class ClaimSpec:
    claim_id: str
    text: str
    scope: str = SCOPE_SCIENTIFIC
    event_date: str | None = None       # when the events the claim is about happened
    population: str | None = None
    intervention: str | None = None
    comparator: str | None = None
    outcome: str | None = None
    cause: str | None = None            # set both only for a causal claim
    effect: str | None = None

    def __post_init__(self):
        if not self.claim_id.strip() or not self.text.strip():
            raise ValueError("A claim needs an id and text.")
        if self.scope not in CLAIM_SCOPES:
            raise ValueError(f"Unsupported claim scope: {self.scope}")
        if bool(self.cause) != bool(self.effect):
            raise ValueError("A causal claim needs both cause and effect.")


@dataclass(frozen=True)
class EvidenceStatement:
    record_id: str
    quote: str
    stance: str                          # supports | contradicts
    population: str | None = None
    intervention: str | None = None
    comparator: str | None = None
    outcome: str | None = None
    cause: str | None = None             # explicit only; never inferred
    effect: str | None = None

    def __post_init__(self):
        if self.stance not in CLAIM_TARGET_TYPES:
            raise ValueError("stance must be supports or contradicts")


def _norm(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().casefold()


def locate_quote(item: Any, quote: str) -> str | None:
    """Return the passage field holding ``quote`` verbatim (whitespace/case-insensitive), else None."""
    needle = _norm(quote)
    if not needle:
        return None
    for name, text in _passage_fields(item).items():
        if needle in _norm(text):
            return name
    return None


_PASSIVE = re.compile(r"\b(?:caused|induced|triggered|driven|produced) by\b|\b(?:result|consequence) of\b|\bdue to\b")


def causal_direction_from_statement(statement: EvidenceStatement, field_name: str) -> tuple[CausalAssessment | None, str]:
    """Return a causal assessment only when the quote itself states cause and effect.

    Shared keywords, similar titles or co-mentions never produce a direction:
    both terms must appear in the verbatim quote, the quote must use causal
    (not associational, null or hedged) language, and the stated order must
    match the quote.
    """
    if not (statement.cause and statement.effect):
        return None, "The statement does not name an explicit cause and effect."
    quote = _norm(statement.quote)
    cause, effect = _norm(statement.cause), _norm(statement.effect)
    ci, ei = quote.find(cause), quote.find(effect)
    if ci < 0 or ei < 0:
        return None, "Cause and effect must both appear verbatim in the quoted statement."
    lexical = classify_relationship_text(statement.quote)["relationship_type"]
    if lexical not in {"direct_causal", "empirical_effect"}:
        return None, f"The quote's language is {lexical}, not a causal statement; no direction is drawn."
    passive = bool(_PASSIVE.search(quote[min(ci, ei):max(ci, ei)]))
    if (ci < ei) == passive:
        return None, "The stated direction does not match the order of cause and effect in the quote."
    return CausalAssessment(statement.cause, statement.effect, "cause_to_effect", statement.quote, field_name,
                            lexical, DEFAULT_ALTERNATIVE_EXPLANATIONS), ""


def _context_conflict(claim_value: str | None, statement_value: str | None) -> bool:
    if not claim_value or not statement_value:
        return False
    a, b = _norm(claim_value), _norm(statement_value)
    return a not in b and b not in a


def assess_claim_relationship(item: Any, claim: ClaimSpec,
                              statement: EvidenceStatement | None) -> AtomicRelationship:
    """Decide supports/contradicts for one record and claim, or abstain with the missing evidence."""
    contract = build_pri_contract(item)
    record_id = contract.identity.record_id
    relation = statement.stance if statement else "supports"
    base = dict(relation=relation, source_record_id=record_id, target_record_id=None, target_claim_id=claim.claim_id,
                basis="evidence_statement", direction="directed", population=claim.population,
                intervention=claim.intervention, comparator=claim.comparator, outcome=claim.outcome)

    def abstain(missing: str, *reasons: Reason, temporal: TemporalCheck | None = None, evidence=()):
        return AtomicRelationship(**base, abstained=True, missing_evidence=(missing,), reasons=tuple(reasons),
                                  temporal=temporal or TemporalCheck("not_applicable"), evidence=tuple(evidence))

    if claim.scope not in contract.eligibility.eligible_scopes:
        why = [r for r in contract.reasons if r.code in {"venue_not_evidence", "patent_scope", "dataset_scope",
                                                         "source_class", "retracted", "title_only"}]
        return abstain(f"A source eligible for {claim.scope}; this {contract.facet} record "
                       f"({contract.authority_category}) is not.", Reason("ineligible_scope",
                       f"{claim.scope} is outside this record's eligible scopes."), *why)
    if statement is None:
        return abstain("A verbatim evidence statement from this record.",
                       Reason("no_statement", "No statement was supplied; no stance is inferred."))
    if statement.record_id != record_id:
        return abstain("A statement taken from this record.",
                       Reason("statement_record_mismatch", "The statement belongs to another record."))
    field_name = locate_quote(item, statement.quote)
    if field_name is None:
        return abstain("The quoted text verbatim in this record's abstract, full text, passages or claims.",
                       Reason("quote_not_found", "The quote is not in the record's passage text (titles never count)."))
    evidence = (EvidenceRef(record_id, field_name, statement.quote),)
    temporal = TemporalCheck("not_applicable", detail="The claim states no event date.")
    if claim.event_date:
        temporal = compare_dates(parse_date(claim.event_date), _record_date(item),
                                 "A source cannot evidence events after its own date.")
        if temporal.status == "violation":
            return abstain(f"A source dated on or after {claim.event_date}.",
                           Reason("temporal_violation", f"The record is dated {temporal.target_date}, before the "
                                                        f"claimed events ({claim.event_date})."),
                           temporal=temporal, evidence=evidence)
    for name in ("population", "intervention", "comparator", "outcome"):
        if _context_conflict(getattr(claim, name), getattr(statement, name)):
            return abstain(f"Evidence about the claimed {name} ({getattr(claim, name)}).",
                           Reason(f"{name}_mismatch", f"The statement concerns {getattr(statement, name)}."),
                           temporal=temporal, evidence=evidence)
    causal = None
    reasons = [Reason("quote_verified", f"Quote found verbatim in {field_name}.")]
    if claim.cause:
        causal, why = causal_direction_from_statement(statement, field_name)
        if causal is None:
            return abstain("An explicit causal statement naming the claimed cause and effect.",
                           Reason("no_explicit_causal_statement", why), temporal=temporal, evidence=evidence)
        if _norm(causal.cause) != _norm(claim.cause) or _norm(causal.effect) != _norm(claim.effect):
            return abstain("A causal statement in the claimed direction.",
                           Reason("causal_direction_mismatch", "The statement's cause/effect differ from the claim's."),
                           temporal=temporal, evidence=evidence)
        reasons.append(Reason("source_stated_direction", "Direction is the source's own statement; alternatives "
                                                         "are listed, causality is not established here."))
    reasons += [Reason("limitation", x) for x in contract.quality_limitations]
    return AtomicRelationship(**base, evidence=evidence, temporal=temporal, confidence="verbatim_quote_verified",
                              causal=causal, reasons=tuple(reasons))


# --------------------------------------------------------------------------
# Report and integration helpers used by model_orchestration
# --------------------------------------------------------------------------

def facet_reasoning_report(items: Iterable[Any], claims: Iterable[ClaimSpec] = (),
                           statements: Iterable[EvidenceStatement] = ()) -> dict[str, Any]:
    """Contracts for every record, cross-facet relationships and claim assessments."""
    records = list(items)
    contracts = [build_pri_contract(item) for item in records]
    report = build_cross_facet_relationships(records)
    by_id = {str(_attr(item, "record_id", "")): item for item in records}
    stmts = list(statements)
    assessments = []
    for claim in claims:
        for record_id, item in by_id.items():
            matching = [s for s in stmts if s.record_id == record_id] or [None]
            for statement in matching:
                assessments.append(assess_claim_relationship(item, claim, statement).to_dict())
    return {"contracts": [c.to_dict() for c in contracts], **report.to_dict(), "claim_assessments": assessments,
            "status": "deterministic_facet_reasoning",
            "warning": "Contracts and links are rule-based and evidence-bound; they do not judge scientific "
                       "validity, and absent links are not evidence of absent relationships."}


def _row_identity(row: Mapping[str, Any], index: int) -> str:
    """Mirror the paper-id expression used inside model_assisted_pri/iasr."""
    return str(row.get("doi") or row.get("openalex_id") or row.get("id") or f"record-{index+1}")


def _grounding(contract: FacetPRIContract) -> dict[str, Any]:
    return {"record_id": contract.identity.record_id, "facet": contract.facet,
            "authority_category": contract.authority_category,
            "eligible_claim_scopes": list(contract.eligibility.eligible_scopes),
            "may_support_scientific_claim": contract.eligibility.may_support_scientific_claim,
            "quality_limitations": list(contract.quality_limitations)}


def _contracts_by_paper_id(items: list[Any], rows: list[Mapping[str, Any]]) -> dict[str, FacetPRIContract]:
    return {_row_identity(row, i): build_pri_contract(item) for i, (item, row) in enumerate(zip(items, rows))}


def apply_to_iasr(result: dict[str, Any], items: list[Any], rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Attach facet grounding to IASR rows; scope-limited records cannot hold a scientific stance."""
    contracts = _contracts_by_paper_id(items, rows)
    downgraded = 0
    for evaluation in result.get("evaluations", []):
        for row in evaluation.get("papers", []):
            contract = contracts.get(str(row.get("paper_id")))
            if contract is None:
                continue
            row["facet_grounding"] = _grounding(contract)
            if (row.get("evidence_status") in {"supported", "partially_supported", "contradicted"}
                    and not contract.eligibility.may_support_scientific_claim):
                row["scope_limited_model_status"] = row["evidence_status"]
                row["evidence_status"] = "insufficient_evidence"
                row["facet_downgrade_reason"] = (f"A {contract.facet} record ({contract.authority_category}) may "
                                                 "evidence only: " + ", ".join(contract.eligibility.eligible_scopes)
                                                 + ". It cannot hold a scientific stance.")
                downgraded += 1
    result["facet_reasoning"] = facet_reasoning_report(items)
    result["facet_scope_downgrades"] = downgraded
    result["output_shape"] = "facet_specific"
    return result


def apply_to_pri(result: dict[str, Any], items: list[Any], rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Attach facet grounding to PRI directions and flag directions with no finding-capable support."""
    contracts = _contracts_by_paper_id(items, rows)
    for direction in result.get("directions", []):
        grounding = [{"paper_id": pid, **_grounding(contracts[pid])}
                     for pid in direction.get("supporting_paper_ids", []) if pid in contracts]
        direction["supporting_records"] = grounding
        if grounding and not any(g["may_support_scientific_claim"] for g in grounding):
            direction["grounding_note"] = ("Every supporting record is scope-limited (for example a patent, "
                                           "journal, dataset or registry entry); read this as a landscape "
                                           "observation, not a finding-based direction.")
    result["facet_reasoning"] = facet_reasoning_report(items)
    result["output_shape"] = "facet_specific"
    return result
