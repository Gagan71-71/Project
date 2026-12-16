"""Typed evidence contracts per record kind (PI-01..PI-05, PT-03).

``facet_reasoning.build_pri_contract`` says what a record *may ground*. This
module says what a well-formed record of each kind *must contain*, and keeps
facet semantics apart that are easy to blur:

* a dataset's description (provenance, population, variables, collection
  method, missingness, version, linked publications) stays separate from any
  analysis conclusion, which must cite the publication that drew it;
* a journal record carries identity, publisher, indexing and correction or
  retraction notices, and never an article stance or quality verdict;
* a patent keeps application, publication, grant and family apart, and keeps
  claims, inventors, assignees and legal status in their own fields. No
  infringement, validity, novelty or freedom-to-operate conclusion is accepted;
* government records, court records and clinical-trial records carry their
  jurisdiction, issuing body, docket or registry id, status and an
  authoritative-provenance line that synthesis must show.

``validate_contract`` rejects an object that is invalid or incomplete and
names every problem. A valid object keeps every valid optional field and every
unknown field (under ``extra``), so nothing the source stated is dropped.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Mapping
import re

from ..facet_reasoning import _attr, parse_date
from ..facets.primary_sources import classify_source_url
from ..facets.schema import (US_APPLICATION_KIND_CODES, US_GRANT_KIND_CODES, normalize_doi, normalize_issn,
                             normalize_nct, normalize_patent_number)

CONTRACT_KINDS = ("article", "dataset", "journal", "patent", "government_record", "court_record",
                  "clinical_trial_record")
PRIMARY_KINDS = ("government_record", "court_record", "clinical_trial_record")

PATENT_DOCUMENT_KINDS = ("application", "publication", "grant")
RETRACTION_NOTICE_TYPES = ("retraction", "correction", "expression_of_concern", "withdrawal")
ARTICLE_RETRACTION_STATES = ("none_known", "retracted", "expression_of_concern", "corrected", "withdrawn")
PEER_REVIEW_STATES = ("peer_reviewed", "preprint", "unknown")
TRIAL_STATUSES = ("not_yet_recruiting", "recruiting", "enrolling_by_invitation", "active_not_recruiting",
                  "completed", "suspended", "terminated", "withdrawn", "unknown")
LINKED_PUBLICATION_RELATIONS = ("described_by", "analysed_in", "cited_by", "supplement_to", "derived_from")

# Keys that would let a record of this kind pretend to carry evidence it cannot.
_FORBIDDEN_KEYS = {
    "journal": {"stance": "A journal record never takes a stance on a claim.",
                "supports": "A journal record never supports an article's claim.",
                "quality_score": "Indexing is not a quality verdict; no journal quality score is accepted.",
                "impact_override": "Journal signals never override article evidence."},
    "patent": {"infringes": "Similarity or claim text never establishes infringement.",
               "infringement": "Similarity or claim text never establishes infringement.",
               "is_valid": "Patent validity is a legal conclusion this system does not draw.",
               "validity": "Patent validity is a legal conclusion this system does not draw.",
               "freedom_to_operate": "Freedom to operate is a legal conclusion this system does not draw.",
               "novelty_conclusion": "Novelty is a legal conclusion this system does not draw.",
               "invention_works": "A patent is not evidence that the invention works."},
    "dataset": {"conclusions": "Put analysis conclusions in analysis_conclusions, citing the publication that drew them.",
                "findings": "Put analysis conclusions in analysis_conclusions, citing the publication that drew them."},
}

_CONCLUSION_LANGUAGE = re.compile(
    r"\b(?:proves?|demonstrates?|shows? that|confirms?|establish(?:es|ed)|caus(?:e|es|ed)|"
    r"leads? to|results? in|is effective|significantly (?:increase|reduce|decrease)[sd]?)\b", re.I)


@dataclass(frozen=True)
class ContractProblem:
    field: str
    code: str
    detail: str


@dataclass(frozen=True)
class ContractResult:
    kind: str
    valid: bool
    data: dict[str, Any]                 # the accepted object (empty when invalid)
    problems: tuple[ContractProblem, ...]
    warnings: tuple[ContractProblem, ...] = ()
    provenance_line: str = ""            # shown verbatim in synthesis for primary sources

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "valid": self.valid, "data": self.data,
                "problems": [p.__dict__ for p in self.problems], "warnings": [w.__dict__ for w in self.warnings],
                "provenance_line": self.provenance_line}


# ---- field validators: return (normalized_value, problem_detail or "") -------

Validator = Callable[[Any], tuple[Any, str]]


def _text(value: Any) -> tuple[Any, str]:
    return (value.strip(), "") if isinstance(value, str) and value.strip() else (None, "must be a non-empty string")


def _date(value: Any) -> tuple[Any, str]:
    return (str(value), "") if parse_date(value) else (None, "must be a date (YYYY, YYYY-MM or YYYY-MM-DD)")


def _bool(value: Any) -> tuple[Any, str]:
    return (value, "") if isinstance(value, bool) else (None, "must be true or false")


def _count(value: Any) -> tuple[Any, str]:
    ok = isinstance(value, int) and not isinstance(value, bool) and value >= 0
    return (value, "") if ok else (None, "must be a non-negative integer")


def _choice(options: tuple[str, ...]) -> Validator:
    def check(value: Any) -> tuple[Any, str]:
        return (value, "") if value in options else (None, "must be one of: " + ", ".join(options))
    return check


def _text_list(value: Any) -> tuple[Any, str]:
    if isinstance(value, list) and value and all(isinstance(v, str) and v.strip() for v in value):
        return [v.strip() for v in value], ""
    return None, "must be a non-empty list of non-empty strings"


def _mapping_with(*required: str, optional: tuple[str, ...] = ()) -> Validator:
    def check(value: Any) -> tuple[Any, str]:
        if not isinstance(value, Mapping):
            return None, "must be an object"
        missing = [k for k in required if not str(value.get(k) or "").strip()]
        if missing:
            return None, "missing " + ", ".join(missing)
        return dict(value), ""
    return check


def _list_of(item_check: Validator) -> Validator:
    def check(value: Any) -> tuple[Any, str]:
        if not isinstance(value, list) or not value:
            return None, "must be a non-empty list"
        out = []
        for index, entry in enumerate(value):
            normalized, why = item_check(entry)
            if why:
                return None, f"entry {index} {why}"
            out.append(normalized)
        return out, ""
    return check


def _persistent_ids(*accepted: str) -> Validator:
    def check(value: Any) -> tuple[Any, str]:
        if not isinstance(value, Mapping):
            return None, "must be an object of identifiers"
        out, bad = dict(value), []
        for name, raw in value.items():
            if name in ("doi", "dataset_doi") and not normalize_doi(raw):
                bad.append(f"{name} {raw!r} is not a DOI")
            elif name == "pmid" and not re.fullmatch(r"\d{1,9}", str(raw).strip()):
                bad.append(f"pmid {raw!r} is not numeric")
            elif name == "nct_id" and not normalize_nct(raw):
                bad.append(f"nct_id {raw!r} is not an NCT number")
        if bad:
            return None, "; ".join(bad)
        if not any(str(value.get(k) or "").strip() for k in accepted):
            return None, "needs at least one of: " + ", ".join(accepted)
        return out, ""
    return check


def _issns(value: Any) -> tuple[Any, str]:
    values = value if isinstance(value, list) else [value]
    normalized = [normalize_issn(v) for v in values]
    if not values or not all(normalized):
        return None, "every ISSN must pass the checksum"
    return sorted(set(normalized)), ""


def _variable(value: Any) -> tuple[Any, str]:
    return _mapping_with("name")(value)


def _linked_publication(value: Any) -> tuple[Any, str]:
    entry, why = _mapping_with("identifier", "relation")(value)
    if why:
        return None, why
    if entry["relation"] not in LINKED_PUBLICATION_RELATIONS:
        return None, "relation must be one of: " + ", ".join(LINKED_PUBLICATION_RELATIONS)
    return entry, ""


def _conclusion(value: Any) -> tuple[Any, str]:
    entry, why = _mapping_with("statement", "source_publication")(value)
    return (entry, "") if not why else (None, why + " (an analysis conclusion must cite the publication that drew it)")


def _missingness(value: Any) -> tuple[Any, str]:
    if not isinstance(value, Mapping) or not isinstance(value.get("documented"), bool):
        return None, "must be an object with documented: true/false"
    if value["documented"] and not str(value.get("description") or "").strip():
        return None, "documented missingness needs a description"
    return dict(value), ""


def _indexing(value: Any) -> tuple[Any, str]:
    return _mapping_with("indexer", "status")(value)


def _notice(value: Any) -> tuple[Any, str]:
    entry, why = _mapping_with("notice_type", "target_identifier")(value)
    if why:
        return None, why
    if entry["notice_type"] not in RETRACTION_NOTICE_TYPES:
        return None, "notice_type must be one of: " + ", ".join(RETRACTION_NOTICE_TYPES)
    if not normalize_doi(entry["target_identifier"]):
        return None, "target_identifier must be the DOI of the article the notice concerns"
    return entry, ""


def _claim(value: Any) -> tuple[Any, str]:
    if not isinstance(value, Mapping) or not _count(value.get("number"))[0] or not str(value.get("text") or "").strip():
        return None, "needs a positive number and text"
    if "depends_on" in value and value["depends_on"] is not None:
        dep = value["depends_on"]
        if not (_count(dep)[0] and dep < value["number"]):
            return None, "depends_on must be an earlier claim number"
    return dict(value), ""


def _party(value: Any) -> tuple[Any, str]:
    return _mapping_with("name")(value)


def _assignee(value: Any) -> tuple[Any, str]:
    entry, why = _mapping_with("name", "role")(value)
    if why:
        return None, why
    if entry["role"] not in ("original", "current"):
        return None, "role must be original or current (assignment history is kept, not merged)"
    return entry, ""


def _legal_status(value: Any) -> tuple[Any, str]:
    entry, why = _mapping_with("status", "source", "as_of")(value)
    if why:
        return None, why + " (legal status needs a named register source and date)"
    return entry, ""


def _provenance(value: Any) -> tuple[Any, str]:
    return _mapping_with("provider")(value)


def _nct(value: Any) -> tuple[Any, str]:
    n = normalize_nct(value)
    return (n, "") if n else (None, "must be an NCT number such as NCT01234567")


@dataclass(frozen=True)
class FieldSpec:
    name: str
    check: Validator
    required: bool = False
    description: str = ""


_COMMON = (FieldSpec("record_id", _text, True), FieldSpec("title", _text, True),
           FieldSpec("provenance", _provenance, True, "who returned the record (provider, endpoint)"))

SCHEMAS: dict[str, tuple[FieldSpec, ...]] = {
    "article": _COMMON + (
        FieldSpec("identifiers", _persistent_ids("doi", "pmid", "openalex_id", "arxiv_id"), True),
        FieldSpec("published_date", _date), FieldSpec("authors", _list_of(_party)),
        FieldSpec("venue_issn", lambda v: (normalize_issn(v), "") if normalize_issn(v) else (None, "invalid ISSN")),
        FieldSpec("abstract", _text), FieldSpec("publication_type", _text),
        FieldSpec("peer_review_status", _choice(PEER_REVIEW_STATES)),
        FieldSpec("retraction_status", _choice(ARTICLE_RETRACTION_STATES)),
    ),
    "dataset": _COMMON + (
        FieldSpec("identifiers", _persistent_ids("dataset_doi", "doi", "zenodo_id", "accession"), True),
        FieldSpec("repository", _text, True, "the repository that holds the data"),
        FieldSpec("version", _text), FieldSpec("population", _text), FieldSpec("variables", _list_of(_variable)),
        FieldSpec("collection_method", _text), FieldSpec("missingness", _missingness),
        FieldSpec("linked_publications", _list_of(_linked_publication)), FieldSpec("description", _text),
        FieldSpec("analysis_conclusions", _list_of(_conclusion)), FieldSpec("published_date", _date),
    ),
    "journal": _COMMON + (
        FieldSpec("issns", _issns, True, "checksum-valid ISSNs"), FieldSpec("publisher", _text),
        FieldSpec("indexing", _list_of(_indexing)), FieldSpec("corrections_retractions", _list_of(_notice)),
        FieldSpec("subjects", _text_list),
    ),
    "patent": _COMMON + (
        FieldSpec("document_kind", _choice(PATENT_DOCUMENT_KINDS), True),
        FieldSpec("jurisdiction", lambda v: (v.upper(), "") if isinstance(v, str) and re.fullmatch(r"[A-Za-z]{2}", v)
                  else (None, "must be a two-letter office code"), True),
        FieldSpec("application_number", _text), FieldSpec("publication_number", _text),
        FieldSpec("grant_number", _text), FieldSpec("family_id", _text), FieldSpec("filed_date", _date),
        FieldSpec("publication_date", _date), FieldSpec("grant_date", _date), FieldSpec("priority_date", _date),
        FieldSpec("claims", _list_of(_claim)), FieldSpec("inventors", _list_of(_party)),
        FieldSpec("assignees", _list_of(_assignee)), FieldSpec("legal_status", _legal_status),
    ),
    "government_record": _COMMON + (
        FieldSpec("jurisdiction", _text, True), FieldSpec("issuing_body", _text, True),
        FieldSpec("document_number", _text, True, "registry, docket or document number"),
        FieldSpec("source_url", _text, True), FieldSpec("status", _text), FieldSpec("document_type", _text),
        FieldSpec("published_date", _date), FieldSpec("effective_date", _date), FieldSpec("docket_ids", _text_list),
    ),
    "court_record": _COMMON + (
        FieldSpec("jurisdiction", _text, True), FieldSpec("court", _text, True),
        FieldSpec("docket_number", _text, True), FieldSpec("source_url", _text, True),
        FieldSpec("case_status", _text), FieldSpec("decision_date", _date), FieldSpec("parties", _list_of(_party)),
        FieldSpec("document_type", _text), FieldSpec("reporter_citations", _text_list),
    ),
    "clinical_trial_record": _COMMON + (
        FieldSpec("registry", _text, True), FieldSpec("registry_id", _text, True),
        FieldSpec("source_url", _text, True), FieldSpec("overall_status", _choice(TRIAL_STATUSES)),
        FieldSpec("phase", _text), FieldSpec("sponsor", _text), FieldSpec("conditions", _text_list),
        FieldSpec("interventions", _text_list), FieldSpec("has_results", _bool), FieldSpec("enrollment", _count),
        FieldSpec("start_date", _date), FieldSpec("primary_outcomes", _text_list),
    ),
}


# ---- facet-specific semantic checks -----------------------------------------

def _patent_semantics(data: dict[str, Any]) -> list[ContractProblem]:
    """PT-03: application, publication, grant and family stay distinct."""
    problems = []
    kind, office = data.get("document_kind"), data.get("jurisdiction", "")
    required = {"application": "application_number", "publication": "publication_number", "grant": "grant_number"}
    need = required.get(kind)
    if need and not data.get(need):
        problems.append(ContractProblem(need, "missing_number_for_document_kind",
                                        f"A {kind} record needs its own {need}."))
    if kind != "grant" and data.get("grant_number"):
        problems.append(ContractProblem("grant_number", "grant_number_on_non_grant",
                                        f"A {kind} record cannot carry a grant number; link the grant as its own record."))
    if kind == "application" and data.get("grant_date"):
        problems.append(ContractProblem("grant_date", "grant_date_on_application",
                                        "An application has no grant date; a granted patent is a separate document."))
    for name, expect in (("publication_number", "application"), ("grant_number", "grant")):
        parsed = normalize_patent_number(data.get(name), jurisdiction=office)
        code = parsed.get("kind_code", "") if parsed else ""
        if not code or office != "US":
            continue
        is_grant = code in US_GRANT_KIND_CODES
        is_app = code in US_APPLICATION_KIND_CODES
        if (expect == "application" and is_grant) or (expect == "grant" and is_app):
            problems.append(ContractProblem(name, "kind_code_conflict",
                                            f"{data[name]} has kind code {code}, which is a "
                                            f"{'grant' if is_grant else 'pre-grant publication'}; it cannot fill "
                                            f"{name}."))
    family = str(data.get("family_id") or "")
    if family and family in {str(data.get(k) or "") for k in required.values()}:
        problems.append(ContractProblem("family_id", "family_is_not_a_document",
                                        "A family id groups documents; it cannot equal one document's number."))
    numbers = [n for n in (data.get("claims") or [])]
    seen = {c["number"] for c in numbers}
    if len(seen) != len(numbers):
        problems.append(ContractProblem("claims", "duplicate_claim_number", "Claim numbers must be unique."))
    for claim in numbers:
        if claim.get("depends_on") is not None and claim["depends_on"] not in seen:
            problems.append(ContractProblem("claims", "dangling_dependency",
                                            f"Claim {claim['number']} depends on missing claim {claim['depends_on']}."))
    return problems


def _dataset_semantics(data: dict[str, Any]) -> tuple[list[ContractProblem], list[ContractProblem]]:
    """PI-02: a description describes data; conclusions live apart and cite their publication."""
    problems, warnings = [], []
    linked = {str(p["identifier"]).lower() for p in data.get("linked_publications") or []}
    for index, conclusion in enumerate(data.get("analysis_conclusions") or []):
        if str(conclusion["source_publication"]).lower() not in linked:
            problems.append(ContractProblem(f"analysis_conclusions[{index}]", "conclusion_without_linked_publication",
                                            "An analysis conclusion must cite one of the dataset's linked publications."))
    for name in ("description", "collection_method", "population"):
        text = str(data.get(name) or "")
        match = _CONCLUSION_LANGUAGE.search(text)
        if match:
            warnings.append(ContractProblem(name, "conclusion_language_in_description",
                                            f"'{match.group(0)}' reads as an analysis conclusion. It is kept as the "
                                            "source wrote it but is not evidence for a finding."))
    if not data.get("missingness"):
        warnings.append(ContractProblem("missingness", "missingness_not_documented",
                                        "The source does not document missing data."))
    if not data.get("version"):
        warnings.append(ContractProblem("version", "version_not_stated", "Claims cannot be pinned to a version."))
    return problems, warnings


def _primary_semantics(kind: str, data: dict[str, Any]) -> tuple[list[ContractProblem], list[ContractProblem], str]:
    """PI-05: authoritative provenance is computed from the URL host, never from self-description."""
    problems, warnings = [], []
    if kind == "clinical_trial_record" and "clinicaltrials.gov" in str(data.get("registry", "")).lower():
        if not normalize_nct(data.get("registry_id")):
            problems.append(ContractProblem("registry_id", "invalid_registry_id",
                                            "A ClinicalTrials.gov registry id must be an NCT number."))
    host = classify_source_url(str(data.get("source_url") or ""))
    retrieved = str((data.get("provenance") or {}).get("verification") or "")
    if host["verification"] == "unverified":
        authority = "unrecognized_host"
    elif retrieved == "mirror_record_retrieved" or host["reason"].startswith("Host is a recognized mirror"):
        authority = "mirror"
    elif retrieved == "registry_record_retrieved":
        authority = "issuer_retrieved"
    else:
        authority = "issuer_host_not_fetched"
    data["authoritative_provenance"] = {"host": host["host"], "authority": authority, "reason": host["reason"]}
    if authority != "issuer_retrieved":
        warnings.append(ContractProblem("source_url", f"provenance_{authority}",
                                        "Not retrieved from the issuing body: " + host["reason"]))
    ident = data.get("document_number") or data.get("docket_number") or data.get("registry_id")
    issuer = data.get("issuing_body") or data.get("court") or data.get("registry")
    status = data.get("status") or data.get("case_status") or data.get("overall_status") or "status not stated"
    line = (f"{kind.replace('_', ' ')} {ident} — issued by {issuer} ({data.get('jurisdiction', 'jurisdiction not stated')}); "
            f"status: {status}; provenance: {authority.replace('_', ' ')} via {host['host'] or 'no host'}")
    return problems, warnings, line


def validate_contract(kind: str, obj: Mapping[str, Any]) -> ContractResult:
    """Validate an evidence contract; invalid or incomplete objects are rejected with every problem named."""
    if kind not in SCHEMAS:
        raise ValueError("kind must be one of: " + ", ".join(CONTRACT_KINDS))
    if not isinstance(obj, Mapping):
        return ContractResult(kind, False, {}, (ContractProblem("", "not_an_object", "A contract must be an object."),))
    problems: list[ContractProblem] = []
    warnings: list[ContractProblem] = []
    data: dict[str, Any] = {}
    for spec in SCHEMAS[kind]:
        raw = obj.get(spec.name)
        if raw is None or raw == "" or raw == [] or raw == {}:
            if spec.required:
                problems.append(ContractProblem(spec.name, "missing_required", f"{spec.name} is required."
                                                + (f" ({spec.description})" if spec.description else "")))
            continue
        value, why = spec.check(raw)
        if why:
            problems.append(ContractProblem(spec.name, "invalid", f"{spec.name} {why}."))
        else:
            data[spec.name] = value
    for key, detail in _FORBIDDEN_KEYS.get(kind, {}).items():
        if key in obj:
            problems.append(ContractProblem(key, "forbidden_field", detail))
    known = {s.name for s in SCHEMAS[kind]} | set(_FORBIDDEN_KEYS.get(kind, {})) | {"kind"}
    extra = {k: v for k, v in obj.items() if k not in known}
    line = ""
    if kind == "patent":
        problems += _patent_semantics(data)
    elif kind == "dataset":
        more, warnings = _dataset_semantics(data)
        problems += more
    elif kind in PRIMARY_KINDS:
        more, warnings, line = _primary_semantics(kind, data)
        problems += more
    if problems:
        return ContractResult(kind, False, {}, tuple(problems), tuple(warnings))
    if extra:
        data["extra"] = extra
    data["kind"] = kind
    return ContractResult(kind, True, data, (), tuple(warnings), line)


# ---- building contracts from normalized UnifiedResearchItem records ---------

def contract_kind(item: Any) -> str:
    facet = str(_attr(item, "facet", "") or "")
    if facet == "primary_sources":
        source_class = str((_attr(item, "extension", {}) or {}).get("source_class") or _attr(item, "record_type", ""))
        return {"court_record": "court_record", "clinical_trial_registry_record": "clinical_trial_record"}.get(
            source_class, "government_record")
    return {"articles": "article", "datasets": "dataset", "journals": "journal", "patents_ip": "patent"}.get(facet, "")


# Jurisdiction fixed by what a provider publishes (the provider's own scope, not inferred per record).
_PROVIDER_JURISDICTION = {"Federal Register": "United States (federal)"}


def _set(out: dict[str, Any], key: str, value: Any) -> None:
    if value not in (None, "", [], {}, "unknown"):
        out[key] = value


def contract_object(item: Any) -> tuple[str, dict[str, Any]]:
    """Map a normalized record onto its contract fields. Only stated values are copied; nothing is inferred."""
    kind = contract_kind(item)
    if not kind:
        raise ValueError("The record's facet has no evidence contract.")
    ext = dict(_attr(item, "extension", {}) or {})
    ids = dict(_attr(item, "identifiers", {}) or {})
    dates = dict(_attr(item, "dates", {}) or {})
    prov = dict(_attr(item, "provenance", {}) or {})
    ver = dict(_attr(item, "verification", {}) or {})
    out: dict[str, Any] = {"record_id": _attr(item, "record_id", ""), "title": _attr(item, "title", ""),
                           "provenance": {**prov, **({"verification": ver["status"]} if ver.get("status") else {})}}
    if kind == "article":
        out["identifiers"] = ids
        _set(out, "published_date", dates.get("published"))
        _set(out, "abstract", _attr(item, "summary", ""))
        _set(out, "publication_type", ext.get("publication_type"))
        _set(out, "venue_issn", ext.get("venue_issn"))
        _set(out, "authors", [p for p in _attr(item, "people", []) or [] if isinstance(p, Mapping) and p.get("name")])
        if ext.get("is_retracted") is True:
            out["retraction_status"] = "retracted"
        _set(out, "peer_review_status", ext.get("peer_review_status"))
    elif kind == "dataset":
        out["identifiers"] = ids
        for key in ("repository", "version", "population", "variables", "collection_method", "missingness",
                    "linked_publications", "analysis_conclusions"):
            _set(out, key, ext.get(key))
        _set(out, "description", _attr(item, "summary", ""))
        _set(out, "published_date", dates.get("published"))
    elif kind == "journal":
        _set(out, "issns", sorted({v for k, v in ids.items() if k.startswith("issn") for v in str(v).split(",") if v}))
        for key in ("publisher", "indexing", "corrections_retractions", "subjects"):
            _set(out, key, ext.get(key))
    elif kind == "patent":
        status = str(ext.get("document_status") or "")
        _set(out, "document_kind", ext.get("document_kind") or {"granted_patent": "grant",
                                                                   "patent_application": "application"}.get(status))
        _set(out, "jurisdiction", ext.get("jurisdiction"))
        number = ids.get("patent_number")
        if out.get("document_kind") == "grant":
            _set(out, "grant_number", ext.get("grant_number") or number)
        else:
            _set(out, "publication_number", ext.get("publication_number") or number)
        _set(out, "application_number", ids.get("application_number") or ext.get("application_number"))
        for key in ("family_id", "claims", "inventors", "assignees", "priority_date"):
            _set(out, key, ext.get(key))
        if not out.get("inventors"):
            _set(out, "inventors", [p for p in _attr(item, "people", []) or []
                                    if isinstance(p, Mapping) and p.get("role") == "inventor" and p.get("name")])
        legal = ext.get("legal_status")
        if legal not in (None, "", "unknown") and ext.get("legal_status_source"):
            out["legal_status"] = {"status": legal, "source": ext["legal_status_source"],
                                   "as_of": ext.get("legal_status_as_of", "")}
        _set(out, "filed_date", dates.get("filed"))
        _set(out, "grant_date", dates.get("granted"))
        _set(out, "publication_date", dates.get("published") if out.get("document_kind") != "grant" else None)
    else:
        out["source_url"] = _attr(item, "source_url", "")
        issuer = ext.get("publisher_identity")
        _set(out, "jurisdiction", ext.get("jurisdiction") or _PROVIDER_JURISDICTION.get(str(_attr(item, "provider", ""))))
        if kind == "government_record":
            _set(out, "issuing_body", issuer)
            _set(out, "document_number", ids.get("document_id") or (ext.get("exact_locator") or {}).get("document_number"))
            _set(out, "status", ext.get("status"))
            _set(out, "document_type", ext.get("document_type"))
            _set(out, "published_date", dates.get("published"))
            _set(out, "effective_date", dates.get("effective"))
            _set(out, "docket_ids", ext.get("docket_ids"))
        elif kind == "court_record":
            _set(out, "court", issuer)
            _set(out, "docket_number", ids.get("docket_id"))
            _set(out, "case_status", ext.get("case_status"))
            _set(out, "decision_date", dates.get("decided"))
        else:
            _set(out, "registry", ext.get("registry") or ("ClinicalTrials.gov" if ids.get("nct_id") else None))
            _set(out, "registry_id", ids.get("nct_id"))
            raw_status = str(ext.get("overall_status") or "").strip().lower()
            _set(out, "overall_status", raw_status if raw_status in TRIAL_STATUSES else None)
            if isinstance(ext.get("has_results"), bool):
                out["has_results"] = ext["has_results"]
            _set(out, "sponsor", issuer)
            _set(out, "conditions", list(_attr(item, "classifications", []) or []))
            _set(out, "start_date", dates.get("start"))
    return kind, out


def contract_for_item(item: Any) -> ContractResult:
    kind, obj = contract_object(item)
    return validate_contract(kind, obj)


# ---- journal signals never override article evidence (PI-03) --------------

def apply_journal_context(article_assessment: Mapping[str, Any], journal: ContractResult,
                          article_doi: str = "") -> dict[str, Any]:
    """Attach journal context to an article-level assessment without changing its stance.

    The only journal-held fact that bears on an article is a notice that names
    that article's DOI. It is surfaced as an article-level flag for review; the
    stance itself is never rewritten by a journal signal.
    """
    out = dict(article_assessment)
    notes = []
    target = normalize_doi(article_doi)
    for notice in journal.data.get("corrections_retractions", []) if journal.valid else []:
        if target and normalize_doi(notice["target_identifier"]) == target:
            notes.append({"code": f"article_{notice['notice_type']}_notice",
                          "detail": f"The journal lists a {notice['notice_type']} notice for this article; re-check "
                                    "the article's own record before relying on it."})
    out["journal_context"] = {"journal_record_id": journal.data.get("record_id") if journal.valid else None,
                              "indexing": journal.data.get("indexing", []) if journal.valid else [],
                              "notes": notes,
                              "rule": "Journal signals annotate; they never change an article's stance."}
    return out
